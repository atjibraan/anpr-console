"""
Forgot the admin password? Reset any user's password from the computer running ANPR Console.

    python reset_password.py admin NewPassword123
    python reset_password.py --list

Works for the desktop app (data in %LOCALAPPDATA%\\ANPR Console\\data) and the dev server (backend/data).
Set ANPR_DATA_DIR to point somewhere else. Also unlocks the account and re-enables it.
"""
import os, sys
from pathlib import Path

def find_data_dir():
    if os.getenv("ANPR_DATA_DIR"): return Path(os.getenv("ANPR_DATA_DIR"))
    if sys.platform.startswith("win"):
        desk = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "ANPR Console" / "data"
    elif sys.platform == "darwin":
        desk = Path.home() / "Library" / "Application Support" / "ANPR Console" / "data"
    else:
        desk = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "ANPR Console" / "data"
    local = Path(__file__).resolve().parent / "data"
    for d in (desk, local):
        if (d / "anpr.db").exists(): return d
    sys.exit("No ANPR database found. Set ANPR_DATA_DIR to the folder containing anpr.db.")

os.environ["ANPR_DATA_DIR"] = str(find_data_dir())
import db, auth                                  # noqa: E402  (needs ANPR_DATA_DIR first)
auth.init()
print(f"database: {db.DB_PATH}")
if len(sys.argv) == 2 and sys.argv[1] == "--list":
    for r in db.read("SELECT username, role, active FROM users ORDER BY username"):
        print(f"  {r['username']:<20} {r['role']:<9} {'active' if r['active'] else 'disabled'}")
    sys.exit(0)
if len(sys.argv) != 3:
    sys.exit(__doc__)
user, pw = sys.argv[1].lower(), sys.argv[2]
try:
    auth.validate_pw(pw)
except Exception as e:
    sys.exit(getattr(e, "detail", str(e)))
n = db.write("UPDATE users SET pw_hash=?, fails=0, locked_until=0, active=1 WHERE username=?", (auth.hash_pw(pw), user))[1]
if not n:
    sys.exit(f"No user called '{user}'. Use --list to see users.")
db.write("DELETE FROM sessions WHERE user_id=(SELECT id FROM users WHERE username=?)", (user,))
auth.audit({"username": "local-console", "role": "admin", "ip": "localhost"}, "password_reset_cli", {"username": user})
print(f"Password for '{user}' reset. Sign in with the new password.")
