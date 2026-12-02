"""
ANPR Console - desktop launcher.

Double-click (or run `pythonw desktop.py`): starts the API + web UI in the background and opens it
in its own app window. Closing the window stops everything.

Options:
  --browser     open in the default web browser instead of an app window
  --port N      use a specific port (default 8765)
  --headless    start the server only (no window, no browser) - useful for testing / servers

Over-the-air updates (see ota_runtime.py): the app code + UI can be updated from GitHub Releases without
reinstalling. This launcher decides which app version runs, installs verified updates on restart and rolls
back automatically if a new version doesn't start.
"""
import argparse, json, os, shutil, socket, subprocess, sys, threading, time, urllib.request, webbrowser
from pathlib import Path

import ota_runtime as ota_rt

APP_NAME = "ANPR Console"

# ------------------------------------------------------------------ paths
# when frozen by PyInstaller, bundled files live in sys._MEIPASS
BUNDLE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
HERE = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def user_data_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    d = base / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def first(*paths):
    for p in paths:
        if p and Path(p).exists():
            return Path(p)
    return None


def migrate_old_data(target: Path):
    """First desktop launch: bring over history / watchlist / key from the old backend/data folder."""
    if (target / "anpr.db").exists():
        return
    for old in (Path(__file__).resolve().parent / "data", HERE / "data", HERE.parent.parent / "data"):
        if (old / "anpr.db").exists() and (old / "secret.key").exists():
            target.mkdir(parents=True, exist_ok=True)
            for f in old.iterdir():
                if f.is_file() and (f.name.startswith("anpr.db") or f.name == "secret.key"):
                    shutil.copy2(f, target / f.name)
            print(f"migrated existing data from {old}")
            return


def setup_environment():
    data = user_data_dir()
    if not os.getenv("ANPR_DATA_DIR"):
        migrate_old_data(data / "data")
    # keep data (database, encryption key, logs) in the user's profile, not next to the program
    os.environ.setdefault("ANPR_DATA_DIR", str(data / "data"))
    # your character model: next to the exe / script, or bundled
    model = first(HERE / "models" / "best.pt", BUNDLE / "models" / "best.pt")
    if model:
        os.environ.setdefault("CHAR_MODEL", str(model))
    # pretrained models bundled for offline use -> copy into the cache the libraries read from
    for name in ("open-image-models", "fast-plate-ocr"):
        src = first(HERE / "models" / "cache" / name, BUNDLE / "models" / "cache" / name)
        dst = Path.home() / ".cache" / name
        if src:
            for f in src.rglob("*"):
                if f.is_file():
                    t = dst / f.relative_to(src)
                    if not t.exists():
                        t.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, t)
    return data


def log_to_file(data: Path):
    # pythonw / windowed exe has no console: send output to a log file
    if sys.stdout is None or not sys.stdout.isatty():
        f = open(data / "anpr.log", "a", buffering=1, encoding="utf-8")
        sys.stdout = sys.stderr = f
        print(f"\n===== {time.ctime()} start =====")


# ------------------------------------------------------------------ app layer + OTA
FROZEN = getattr(sys, "frozen", False)
SRC = Path(__file__).resolve().parent


def bundled_layer():
    """The app version shipped inside this installation."""
    if FROZEN:
        return ota_rt.Layer(BUNDLE / "app" / "backend", BUNDLE / "app" / "web", "installer")
    return ota_rt.Layer(SRC, SRC.parent / "frontend" / "dist", "source folder")


def update_repo():
    for d in (HERE, BUNDLE, SRC):
        p = Path(d) / "update_config.json"
        if p.exists():
            try: return json.loads(p.read_text()).get("repo", "")
            except Exception: pass
    return ""


def choose_layer(data):
    """Pick the app version to run and tell it (via env vars) about the update system."""
    bundled = bundled_layer()
    use_ota = FROZEN or os.getenv("ANPR_OTA_FORCE") == "1"
    o = ota_rt.OTA(data, [HERE, BUNDLE, SRC]) if use_ota else None
    layer = bundled
    if o:
        o.apply_pending()
        layer = o.select(bundled)
    if FROZEN or o:
        sys.path.insert(0, str(layer.backend))
    os.environ["ANPR_WEB_DIR"] = str(layer.web)
    os.environ.update(ANPR_APP_VERSION=layer.version, ANPR_RUNTIME_VERSION=ota_rt.RUNTIME_VERSION,
                      ANPR_OTA="1" if o else "0", ANPR_OTA_ROOT=str(data), ANPR_UPDATE_REPO=update_repo(),
                      ANPR_OTA_KEYDIRS=os.pathsep.join(str(d) for d in (HERE, BUNDLE, SRC)))
    print(f"running {layer} | runtime {ota_rt.RUNTIME_VERSION} | updates {'on' if o else 'off (developer mode)'}")
    return layer, bundled, o


def relaunch():
    """Start a fresh copy of this program, then exit (used after installing an update or a rollback)."""
    args = [a for a in sys.argv[1:] if a != "--after-update"] + ["--after-update"]
    cmd = [sys.executable] + ([] if FROZEN else [str(Path(__file__).resolve())]) + args
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, close_fds=True, creationflags=flags if os.name == "nt" else 0)
    print("restarting...", flush=True)
    os._exit(0)


def watch_restart(o):
    while True:
        if o.flag.exists():
            o.flag.unlink(missing_ok=True)
            relaunch()
        time.sleep(1)


def confirm_when_healthy(o, url, seconds=60):
    """A freshly installed version is kept only if it serves requests for a minute."""
    t0 = time.time()
    while time.time() - t0 < seconds:
        if not healthy(url, timeout=3):
            return
        time.sleep(5)
    o.mark_good()


# ------------------------------------------------------------------ server
def healthy(url, timeout=1.0):
    try:
        with urllib.request.urlopen(url + "/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def port_free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def start_server(port, state, ctx=None):
    try:
        if not FROZEN and str(SRC) not in sys.path:
            sys.path.append(str(SRC))
        import uvicorn
        import app as anpr_app          # loads the models (takes a few seconds)
        import numpy as np
        anpr_app.engine.read_plates(np.full((480, 640, 3), 127, np.uint8))   # warm-up: first real request is fast
        cfg = uvicorn.Config(anpr_app.app, host="127.0.0.1", port=port, log_level="warning", log_config=None)
        server = uvicorn.Server(cfg)
        state["server"] = server
        server.run()
    except Exception as e:
        import traceback; traceback.print_exc()
        state["error"] = str(e)
        if ctx and ctx[2] and ctx[2].in_trial():               # a new update broke startup -> go back
            ctx[2].rollback(ctx[1], f"it failed to start ({type(e).__name__}: {e})")
            relaunch()


SPLASH = """<!doctype html><html><body style="margin:0;height:100vh;display:grid;place-items:center;
background:#0b1220;color:#cbd5e1;font-family:Segoe UI,system-ui,sans-serif">
<div style="text-align:center"><div style="font-size:46px;color:#a5b4fc">&#9635;</div>
<div style="font-size:22px;font-weight:700;color:#fff;margin:8px 0">ANPR Console</div>
<div id="m">Starting the recognition engine&hellip;</div>
<div style="width:220px;height:4px;background:#1e293b;border-radius:2px;margin:18px auto;overflow:hidden">
<div style="width:40%;height:100%;background:#4f46e5;animation:a 1.2s infinite ease-in-out"></div></div>
<div style="font-size:12px;color:#64748b">First start can take up to a minute.</div></div>
<style>@keyframes a{0%{margin-left:-40%}100%{margin-left:100%}}</style></body></html>"""


def wait_ready(url, state, timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if healthy(url):
            return True
        if state.get("error"):
            return False
        time.sleep(0.4)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--headless", action="store_true")
    ap.add_argument("--port", type=int, default=int(os.getenv("ANPR_PORT", "8765")))
    ap.add_argument("--after-update", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()

    data = setup_environment()
    log_to_file(data)
    url = f"http://127.0.0.1:{a.port}"
    state = {}

    if a.after_update:                             # wait for the previous copy to release the port
        t0 = time.time()
        while not port_free(a.port) and time.time() - t0 < 20:
            time.sleep(0.3)

    if healthy(url) and not a.after_update:        # already running -> just show it
        print("already running, opening window")
    else:
        ctx = choose_layer(data)
        port = a.port
        while not port_free(port):
            port += 1
        url = f"http://127.0.0.1:{port}"
        threading.Thread(target=start_server, args=(port, state, ctx), daemon=True).start()
        if ctx[2]:
            threading.Thread(target=watch_restart, args=(ctx[2],), daemon=True).start()
            if ctx[2].in_trial():
                threading.Thread(target=lambda: wait_ready(url, state) and confirm_when_healthy(ctx[2], url), daemon=True).start()

    if a.headless:
        ok = wait_ready(url, state)
        print("ready" if ok else f"failed: {state.get('error')}", url, flush=True)
        while ok:
            time.sleep(3600)
        return

    try:
        if a.browser:
            raise ImportError
        import webview                              # pywebview: native window (WebView2 on Windows)
    except ImportError:
        if wait_ready(url, state):
            webbrowser.open(url)
            print("opened in browser:", url)
            while True:                             # keep the server alive
                time.sleep(3600)
        print("server failed:", state.get("error"))
        return

    win = webview.create_window(APP_NAME, html=SPLASH, width=1440, height=920, min_size=(1000, 650))

    def boot():
        if wait_ready(url, state):
            win.load_url(url)
        else:
            win.load_html(SPLASH.replace("Starting the recognition engine&hellip;",
                f"Could not start: {state.get('error', 'timeout')}<br>See log: {data / 'anpr.log'}"))

    webview.start(boot, private_mode=False, storage_path=str(data / "webview"))
    os._exit(0)                                     # window closed -> stop the server too


if __name__ == "__main__":
    main()
