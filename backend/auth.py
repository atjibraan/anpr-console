"""
Users, roles, sessions and the audit log.

Roles (each includes the ones below it):
  admin    - everything, plus users, settings, audit log, data exports, watchlist edits
  operator - day-to-day work: detect, live camera, videos, review queue, acknowledge alerts, notes
  viewer   - read-only dashboards/search/alerts; plate numbers are masked (MH12••••34) and photos hidden
Sessions use an HttpOnly cookie; passwords are hashed with scrypt.
"""
import hashlib, hmac, json, os, re, secrets, time
from fastapi import Depends, HTTPException, Request, Response

import db

ROLES = {"viewer": 1, "operator": 2, "admin": 3}
COOKIE = "anpr_session"
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "12"))
MAX_FAILS, LOCK_MIN = 5, 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  pw_hash TEXT NOT NULL,
  role TEXT NOT NULL,
  active INTEGER DEFAULT 1,
  created_ts REAL NOT NULL,
  last_login REAL,
  fails INTEGER DEFAULT 0,
  locked_until REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_ts REAL NOT NULL,
  expires_ts REAL NOT NULL,
  ip TEXT
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  username TEXT,
  role TEXT,
  action TEXT NOT NULL,
  detail_enc BLOB,
  ip TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit(ts);
"""


def init():
    with db._lock, db.conn() as c:
        c.executescript(SCHEMA)
        c.execute("DELETE FROM sessions WHERE expires_ts < ?", (time.time(),))


# ------------------------------------------------------------------ passwords
def hash_pw(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_pw(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def validate_pw(pw: str):
    if len(pw) < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        raise HTTPException(400, "Password must be at least 8 characters and contain letters and numbers")


def validate_username(u: str) -> str:
    u = (u or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,32}", u):
        raise HTTPException(400, "Username: 3-32 characters, letters/numbers/._- only")
    return u


# ------------------------------------------------------------------ users
def user_count():
    return db.read("SELECT COUNT(*) n FROM users")[0]["n"]


def public_user(r):
    return dict(id=r["id"], username=r["username"], role=r["role"], active=bool(r["active"]),
                created_ts=r["created_ts"], last_login=r["last_login"])


def create_user(username, password, role):
    if role not in ROLES:
        raise HTTPException(400, f"role must be one of {list(ROLES)}")
    username = validate_username(username); validate_pw(password)
    if db.read("SELECT 1 FROM users WHERE username=?", (username,)):
        raise HTTPException(409, "Username already exists")
    uid, _ = db.write("INSERT INTO users(username,pw_hash,role,created_ts) VALUES(?,?,?,?)",
                      (username, hash_pw(password), role, time.time()))
    return uid


# ------------------------------------------------------------------ sessions
def _th(token): return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request):
    return request.client.host if request.client else None


def start_session(response: Response, request: Request, user_id: int):
    token = secrets.token_urlsafe(32)
    now = time.time()
    db.write("INSERT INTO sessions(token_hash,user_id,created_ts,expires_ts,ip) VALUES(?,?,?,?,?)",
             (_th(token), user_id, now, now + SESSION_HOURS * 3600, client_ip(request)))
    db.write("UPDATE users SET last_login=?, fails=0, locked_until=0 WHERE id=?", (now, user_id))
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=SESSION_HOURS * 3600, path="/")


def end_session(request: Request, response: Response):
    tok = request.cookies.get(COOKIE)
    if tok:
        db.write("DELETE FROM sessions WHERE token_hash=?", (_th(tok),))
    response.delete_cookie(COOKIE, path="/")


def current_user(request: Request):
    tok = request.cookies.get(COOKIE)
    if not tok:
        return None
    r = db.read("""SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id
                   WHERE s.token_hash=? AND s.expires_ts>? AND u.active=1""", (_th(tok), time.time()))
    if not r:
        return None
    u = public_user(r[0]); u["ip"] = client_ip(request)
    return u


def require(min_role: str):
    """FastAPI dependency: the logged-in user, with at least `min_role`."""
    def dep(request: Request):
        u = current_user(request)
        if not u:
            raise HTTPException(401, "Please log in")
        if ROLES[u["role"]] < ROLES[min_role]:
            audit(u, "denied", f"{request.method} {request.url.path}")
            raise HTTPException(403, f"This needs the {min_role} role")
        return u
    return dep


viewer = Depends(require("viewer"))
operator = Depends(require("operator"))
admin = Depends(require("admin"))


def login(username, password, request, response):
    username = (username or "").strip().lower()
    r = db.read("SELECT * FROM users WHERE username=?", (username,))
    now = time.time()
    if r and r[0]["locked_until"] and r[0]["locked_until"] > now:
        audit({"username": username, "role": None, "ip": client_ip(request)}, "login_blocked", "account temporarily locked")
        raise HTTPException(429, f"Too many failed attempts. Try again in {LOCK_MIN} minutes.")
    if not r or not r[0]["active"] or not check_pw(password, r[0]["pw_hash"]):
        if r:
            fails = (r[0]["fails"] or 0) + 1
            db.write("UPDATE users SET fails=?, locked_until=? WHERE id=?",
                     (fails, now + LOCK_MIN * 60 if fails >= MAX_FAILS else 0, r[0]["id"]))
        audit({"username": username, "role": None, "ip": client_ip(request)}, "login_failed", "")
        raise HTTPException(401, "Wrong username or password")
    start_session(response, request, r[0]["id"])
    u = public_user(r[0]); u["ip"] = client_ip(request)
    audit(u, "login", "")
    return u


# ------------------------------------------------------------------ audit
def audit(user, action, detail=""):
    """Record who did what. Details can contain plate numbers, so they are encrypted."""
    if isinstance(detail, (dict, list)):
        detail = json.dumps(detail, ensure_ascii=False)
    db.write("INSERT INTO audit(ts,username,role,action,detail_enc,ip) VALUES(?,?,?,?,?,?)",
             (time.time(), (user or {}).get("username"), (user or {}).get("role"), action,
              db.enc(str(detail)[:2000]) if detail else None, (user or {}).get("ip")))


# ------------------------------------------------------------------ masking for viewers
_PLATE_RE = re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6,12}\b")


def mask_plate(p: str) -> str:
    if not p or len(p) < 6:
        return p
    return p[:4] + "•" * (len(p) - 6) + p[-2:]


def _mask_str(s: str) -> str:
    return _PLATE_RE.sub(lambda m: mask_plate(m.group(0)), s)


def mask_obj(o):
    if isinstance(o, str):
        return _mask_str(o)
    if isinstance(o, list):
        return [mask_obj(x) for x in o]
    if isinstance(o, dict):
        return {k: (v if k in ("id", "status", "engine", "kind", "severity", "category", "source", "role", "action")
                    else mask_obj(v)) for k, v in o.items()}
    return o


def out(user, obj):
    """Return obj, masked if the user is a viewer."""
    return mask_obj(obj) if user and user["role"] == "viewer" else obj
