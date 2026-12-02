"""
Over-the-air (OTA) updates - RUNTIME side. This file is part of the .exe and is never replaced by an update.

Two layers:
  runtime  = ANPR Console.exe + Python + libraries + models   (changes rarely -> full installer)
  app      = our Python code + the built web UI (~2 MB)        (changes often  -> OTA update)

Update bundle = anpr-app-<version>.zip + manifest.json, published as a GitHub Release.
The manifest is signed with an Ed25519 private key that only the publisher has; the matching PUBLIC key
is built into the exe (update_pubkey.pem). Bundles that don't verify are never installed.

Install flow:
  app layer downloads + verifies  ->  writes updates/pending.json  ->  asks the runtime to restart
  runtime on start:  verify AGAIN  ->  extract to <data>/app/<version>  ->  start it in "trial" mode
  healthy for 60 s -> version is kept.   Fails to start (twice) -> automatic rollback to the previous version.
"""
import base64, hashlib, json, os, shutil, sys, time, zipfile
from pathlib import Path

RUNTIME_VERSION = "2.0"            # bump when the exe itself changes in a way app updates depend on
SIGNED_FIELDS = ["app_version", "min_runtime", "asset", "sha256", "size", "notes", "published"]
APP_MODULES = ["app", "db", "anpr_engine", "video_jobs", "auth", "nlq", "notify", "cameras", "speed", "reset_password"]
RUNTIME_ONLY = {"desktop.py", "ota_runtime.py"}
MAX_BUNDLE_MB = 60


def vtuple(v):
    try: return tuple(int(x) for x in str(v).lstrip("v").split("."))
    except ValueError: return (0,)


# ------------------------------------------------------------------ signing
def canonical(manifest: dict) -> bytes:
    return json.dumps({k: manifest.get(k) for k in SIGNED_FIELDS}, sort_keys=True, separators=(",", ":")).encode()


def load_pubkey(*dirs):
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    for d in dirs:
        p = Path(d) / "update_pubkey.pem"
        if p.exists():
            return load_pem_public_key(p.read_bytes())
    return None


def verify(manifest: dict, blob: bytes, pubkey):
    """Raises ValueError if the bundle is not exactly what the publisher signed."""
    if pubkey is None:
        raise ValueError("No update public key in this installation - updates are disabled")
    from cryptography.exceptions import InvalidSignature
    try:
        pubkey.verify(base64.b64decode(manifest["signature"]), canonical(manifest))
    except (InvalidSignature, KeyError, ValueError):
        raise ValueError("Signature check failed - this update was not published by you. Not installed.")
    if len(blob) != manifest["size"] or hashlib.sha256(blob).hexdigest() != manifest["sha256"]:
        raise ValueError("Download is damaged or was changed (checksum mismatch). Not installed.")
    if vtuple(manifest["min_runtime"]) > vtuple(RUNTIME_VERSION):
        raise ValueError(f"This update needs runtime {manifest['min_runtime']} (you have {RUNTIME_VERSION}) - "
                         "install the full installer instead.")


# ------------------------------------------------------------------ layout
class Layer:
    """Where an app version lives: backend code folder + web folder + version."""
    def __init__(self, backend_dir, web_dir, source):
        self.backend, self.web, self.source = Path(backend_dir), Path(web_dir), source
        try: self.version = json.loads((self.backend / "version.json").read_text())["version"]
        except Exception: self.version = "0.0.0"

    def __repr__(self): return f"<app {self.version} from {self.source}>"


class OTA:
    def __init__(self, data_dir: Path, key_dirs, log=print):
        self.root = Path(data_dir)
        self.updates, self.apps = self.root / "updates", self.root / "app"
        self.updates.mkdir(parents=True, exist_ok=True); self.apps.mkdir(parents=True, exist_ok=True)
        self.state_file, self.pending_file = self.updates / "state.json", self.updates / "pending.json"
        self.flag = self.updates / "restart.flag"
        self.pubkey = load_pubkey(*key_dirs)
        self.log = log

    # ---- state
    def state(self):
        try: return json.loads(self.state_file.read_text())
        except Exception: return {"current": None, "previous": None, "trial": None, "bad": [], "history": []}

    def save(self, st):
        tmp = self.state_file.with_suffix(".tmp"); tmp.write_text(json.dumps(st, indent=2)); tmp.replace(self.state_file)

    def layer(self, version):
        d = self.apps / version
        return Layer(d / "backend", d / "web", f"update {version}") if (d / "backend" / "version.json").exists() else None

    # ---- 1. on start: install a verified pending bundle
    def apply_pending(self):
        if not self.pending_file.exists():
            return None
        st = self.state()
        try:
            pend = json.loads(self.pending_file.read_text())
            manifest = pend["manifest"]; zpath = self.updates / pend["file"]
            blob = zpath.read_bytes()
            verify(manifest, blob, self.pubkey)                       # verify again: the runtime is the gatekeeper
            ver = manifest["app_version"]
            dest, tmp = self.apps / ver, self.apps / (ver + ".tmp")
            shutil.rmtree(tmp, ignore_errors=True); shutil.rmtree(dest, ignore_errors=True)
            with zipfile.ZipFile(zpath) as z:
                for n in z.namelist():                               # refuse paths escaping the folder
                    if n.startswith("/") or ".." in Path(n).parts: raise ValueError(f"unsafe path in bundle: {n}")
                z.extractall(tmp)
            if not (tmp / "backend" / "app.py").exists(): raise ValueError("bundle has no backend/app.py")
            tmp.rename(dest)
            if st.get("current") != ver:
                st["previous"] = st.get("current")
            st["current"] = ver
            st["trial"] = {"version": ver, "attempts": 0, "since": time.time()}
            st.setdefault("history", []).append({"ts": time.time(), "event": "installed", "version": ver})
            st["last_error"] = None
            self.log(f"[ota] installed app {ver}")
            return ver
        except Exception as e:
            st["last_error"] = f"Update not installed: {e}"
            st.setdefault("history", []).append({"ts": time.time(), "event": "install_failed", "error": str(e)})
            self.log(f"[ota] {st['last_error']}")
        finally:
            self.save(st)
            for f in (self.pending_file,): f.unlink(missing_ok=True)
            for z in self.updates.glob("*.zip"): z.unlink(missing_ok=True)

    # ---- 2. choose which app version to run (with trial / rollback)
    def select(self, bundled: Layer) -> Layer:
        st = self.state()
        cur = st.get("current")
        lay = self.layer(cur) if cur else None
        if lay and vtuple(bundled.version) >= vtuple(lay.version):
            self.log(f"[ota] the installed program ({bundled.version}) is newer than update {cur} - using it")
            st.update(current=None, trial=None); self.save(st); return bundled
        if not lay:
            if cur: st["current"] = None; self.save(st)
            return bundled
        tr = st.get("trial")
        if tr and tr.get("version") == cur:
            tr["attempts"] = tr.get("attempts", 0) + 1
            if tr["attempts"] > 2:
                return self.rollback(bundled, "it did not start correctly twice")
            self.save(st)
        return lay

    def mark_good(self):
        st = self.state()
        if st.get("trial"):
            self.log(f"[ota] app {st['trial']['version']} is healthy - keeping it")
            st["history"].append({"ts": time.time(), "event": "confirmed", "version": st["trial"]["version"]})
            st["trial"] = None; self.save(st)
        keep = {st.get("current"), st.get("previous")}
        for d in self.apps.iterdir():                                 # tidy up old versions
            if d.is_dir() and d.name not in keep: shutil.rmtree(d, ignore_errors=True)

    def rollback(self, bundled: Layer, reason: str):
        st = self.state()
        bad = st.get("current")
        prev = st.get("previous")
        st.setdefault("bad", []).append(bad)
        st["history"].append({"ts": time.time(), "event": "rolled_back", "version": bad, "reason": reason})
        st.update(current=prev if prev and self.layer(prev) else None, previous=None, trial=None,
                  last_error=f"Update {bad} was rolled back because {reason}.")
        self.save(st)
        self.log(f"[ota] rolled back {bad}: {reason}")
        return self.layer(st["current"]) if st["current"] else bundled

    def in_trial(self):
        return bool(self.state().get("trial"))

    # ---- restart handshake (app layer -> runtime)
    def request_restart(self):
        self.flag.write_text(str(time.time()))
