"""
Telegram alerts: when an alert fires, send the plate photo + details to one or more Telegram chats.

Setup (in the app: Settings -> Telegram):
  1. In Telegram, talk to @BotFather -> /newbot -> copy the bot token
  2. Send any message to your new bot (or add it to a group and send a message there)
  3. Paste the token in Settings, press "Find chats", tick the chats to notify, Save, then "Send test"

Settings are stored encrypted in the database. Sending happens in a background thread so detection
never waits for the network.
"""
import json, os, queue, threading, time

import requests

import db

API = os.getenv("TELEGRAM_API", "https://api.telegram.org")
SEV_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3}
DEFAULTS = {"enabled": False, "token": "", "chats": [], "min_severity": "medium",
            "send_photo": True, "mask_plates": False, "quiet_seconds": 120}
EMOJI = {"high": "🚨", "medium": "⚠️", "low": "🔎", "info": "ℹ️"}

SCHEMA = "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value_enc BLOB NOT NULL);"


def init():
    with db._lock, db.conn() as c:
        c.executescript(SCHEMA)


# ------------------------------------------------------------------ settings (encrypted key/value)
def get_setting(key, default=None):
    r = db.read("SELECT value_enc FROM settings WHERE key=?", (key,))
    return json.loads(db.dec(r[0]["value_enc"])) if r else default


def set_setting(key, value):
    db.write("INSERT INTO settings(key,value_enc) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value_enc=excluded.value_enc",
             (key, db.enc(json.dumps(value))))


def telegram_config():
    cfg = dict(DEFAULTS); cfg.update(get_setting("telegram", {}) or {})
    return cfg


def public_config():
    """Config for the UI: never send the full token back."""
    c = telegram_config()
    t = c.get("token") or ""
    c["token"] = ("•" * 8 + t[-6:]) if t else ""
    c["has_token"] = bool(t)
    c["status"] = get_setting("telegram_status", {})
    return c


# ------------------------------------------------------------------ Telegram API
def _call(token, method, data=None, files=None, timeout=15):
    r = requests.post(f"{API}/bot{token}/{method}", data=data, files=files, timeout=timeout)
    try:
        j = r.json()
    except ValueError:
        raise RuntimeError(f"Telegram returned HTTP {r.status_code}")
    if not j.get("ok"):
        raise RuntimeError(j.get("description", "Telegram error"))
    return j["result"]


def check_token(token):
    me = _call(token, "getMe")
    return {"bot": me.get("username"), "name": me.get("first_name")}


def find_chats(token):
    """Chats that recently messaged the bot (user must send it a message first)."""
    upd = _call(token, "getUpdates", data={"timeout": 0})
    chats = {}
    for u in upd:
        m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        c = m.get("chat")
        if c:
            title = c.get("title") or " ".join(x for x in [c.get("first_name"), c.get("last_name")] if x) or c.get("username")
            chats[c["id"]] = {"id": c["id"], "title": title, "type": c.get("type")}
    return list(chats.values())


def send(token, chat_id, text, photo=None):
    if photo:
        return _call(token, "sendPhoto", data={"chat_id": chat_id, "caption": text[:1024], "parse_mode": "HTML"},
                     files={"photo": ("plate.jpg", photo, "image/jpeg")})
    return _call(token, "sendMessage", data={"chat_id": chat_id, "text": text, "parse_mode": "HTML"})


# ------------------------------------------------------------------ background sender
_q = queue.Queue(maxsize=500)
_recent = {}             # (plate, kind) -> last sent ts (avoid flooding when a car sits in front of a camera)


def _esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def enqueue_alert(alert, plate, camera, source, photo_jpeg=None):
    cfg = telegram_config()
    if not (cfg["enabled"] and cfg["token"] and cfg["chats"]):
        return
    if SEV_RANK.get(alert["severity"], 0) < SEV_RANK.get(cfg["min_severity"], 2):
        return
    key, now = (plate, alert["kind"]), time.time()
    if now - _recent.get(key, 0) < cfg["quiet_seconds"]:
        return
    _recent[key] = now
    if cfg["mask_plates"]:
        from auth import mask_plate, mask_obj
        msg, plate = mask_obj(alert["message"]), mask_plate(plate)
    else:
        msg = alert["message"]
    title = {"exact": "Watchlist vehicle", "possible": "Possible watchlist match", "frequent": "Frequent vehicle"}.get(alert["kind"], "Alert")
    text = (f"{EMOJI.get(alert['severity'], '')} <b>{_esc(title)}</b> ({_esc(alert['severity'])})\n"
            f"Plate: <code>{_esc(plate)}</code>\n{_esc(msg)}\n"
            f"Camera: {_esc(camera or source)}\nTime: {time.strftime('%d %b %Y, %H:%M:%S')}")
    try:
        _q.put_nowait((cfg["token"], list(cfg["chats"]), text, photo_jpeg if cfg["send_photo"] else None))
    except queue.Full:
        pass


def _worker():
    while True:
        token, chats, text, photo = _q.get()
        ok, err = 0, ""
        for chat in chats:
            for attempt in range(3):
                try:
                    send(token, chat, text, photo); ok += 1; break
                except Exception as e:
                    err = str(e); time.sleep(2 * (attempt + 1))
        set_setting("telegram_status", {"last_ts": time.time(), "sent": ok, "failed": len(chats) - ok, "error": err if ok < len(chats) else ""})


threading.Thread(target=_worker, daemon=True).start()
