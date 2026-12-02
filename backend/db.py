"""
SQLite storage for the ANPR console.

Privacy: plate numbers, readings, notes and images are encrypted at rest (Fernet / AES).
A keyed hash (HMAC) of each plate is stored so the same plate can be found without
decrypting everything. Old sightings are deleted automatically after RETENTION_DAYS.
"""
import hashlib, hmac, json, os, sqlite3, threading, time
from pathlib import Path
from cryptography.fernet import Fernet

DATA_DIR = Path(os.getenv("ANPR_DATA_DIR", "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "anpr.db"
KEY_PATH = DATA_DIR / "secret.key"
RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "30"))

# ---------------------------------------------------------------- encryption
def _load_key() -> bytes:
    env = os.getenv("ANPR_KEY")
    if env:
        return env.encode()
    if not KEY_PATH.exists():
        KEY_PATH.write_bytes(Fernet.generate_key())
        try: os.chmod(KEY_PATH, 0o600)
        except OSError: pass
    return KEY_PATH.read_bytes().strip()

_KEY = _load_key()
_F = Fernet(_KEY)
_HKEY = hashlib.sha256(b"plate-hash:" + _KEY).digest()

def enc(text) -> bytes | None:
    if text is None: return None
    return _F.encrypt(text.encode() if isinstance(text, str) else text)

def dec(blob, as_text=True):
    if blob is None: return None
    raw = _F.decrypt(blob)
    return raw.decode() if as_text else raw

def plate_hash(plate: str) -> str:
    return hmac.new(_HKEY, plate.upper().encode(), hashlib.sha256).hexdigest()

# ---------------------------------------------------------------- connection
_lock = threading.Lock()

def conn():
    c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c

SCHEMA = """
CREATE TABLE IF NOT EXISTS sightings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  source TEXT NOT NULL,              -- upload / live / camera name
  camera TEXT,                       -- location label
  plate_enc BLOB NOT NULL,
  plate_hash TEXT NOT NULL,
  state TEXT,                        -- 2-letter state code (not sensitive on its own)
  status TEXT NOT NULL,              -- OK / CHECK / REVIEWED
  engine TEXT, confidence REAL, det_conf REAL, distant INTEGER DEFAULT 0,
  box TEXT,                          -- json [x1,y1,x2,y2]
  readings_enc BLOB,                 -- json of both readers' results
  original_enc BLOB,                 -- text before human correction
  crop_enc BLOB,                     -- jpeg of the plate
  frame_enc BLOB,                    -- small jpeg of the whole scene
  reviewed_ts REAL
);
CREATE INDEX IF NOT EXISTS ix_s_ts ON sightings(ts);
CREATE INDEX IF NOT EXISTS ix_s_hash ON sightings(plate_hash);
CREATE INDEX IF NOT EXISTS ix_s_status ON sightings(status);

CREATE TABLE IF NOT EXISTS watchlist (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  plate_enc BLOB NOT NULL,
  plate_hash TEXT NOT NULL UNIQUE,
  category TEXT NOT NULL,            -- stolen / wanted / blacklist / vip / staff
  reason_enc BLOB,
  created_ts REAL NOT NULL,
  active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  sighting_id INTEGER REFERENCES sightings(id) ON DELETE CASCADE,
  watch_id INTEGER REFERENCES watchlist(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                -- exact / possible / frequent
  severity TEXT NOT NULL,            -- high / medium / low / info
  message_enc BLOB,
  acknowledged INTEGER DEFAULT 0,
  ack_ts REAL
);
CREATE INDEX IF NOT EXISTS ix_a_ts ON alerts(ts);

CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  plate_hash TEXT NOT NULL,
  ts REAL NOT NULL,
  text_enc BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_n_hash ON notes(plate_hash);
"""

def init():
    with _lock, conn() as c:
        c.executescript(SCHEMA)
    purge_old()

def purge_old():
    cutoff = time.time() - RETENTION_DAYS * 86400
    with _lock, conn() as c:
        n = c.execute("DELETE FROM sightings WHERE ts < ?", (cutoff,)).rowcount
        c.execute("DELETE FROM alerts WHERE ts < ?", (cutoff,))
    return n

def write(sql, params=()):
    with _lock, conn() as c:
        cur = c.execute(sql, params)
        return cur.lastrowid, cur.rowcount

def read(sql, params=()):
    with conn() as c:
        return c.execute(sql, params).fetchall()

def jdump(o): return json.dumps(o, separators=(",", ":"))
