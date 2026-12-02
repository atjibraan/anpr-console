# PyInstaller recipe for "ANPR Console" (run via build_exe.bat, or: pyinstaller anpr.spec --noconfirm)
#
# Two layers (for over-the-air updates, see ota_runtime.py):
#   runtime  -> inside the exe: Python, libraries, models, desktop.py, ota_runtime.py, the update PUBLIC key
#   app      -> plain files in _internal/app/: backend/*.py + web/  (replaced by OTA updates)
import glob, os
from PyInstaller.utils.hooks import collect_all

APP_MODULES = ["app", "db", "anpr_engine", "video_jobs", "auth", "nlq", "notify", "cameras", "speed", "reset_password"]

datas, binaries = [], []
hiddenimports = APP_MODULES + [          # app modules listed so their LIBRARIES get collected ...
    "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto", "uvicorn.lifespan.on", "multipart", "requests",
]
for pkg in ["torchvision", "ultralytics", "fast_alpr", "open_image_models", "fast_plate_ocr", "onnxruntime", "webview", "cryptography"]:
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h

# app layer as plain files (OTA replaces these)
for f in glob.glob("*.py"):
    if os.path.basename(f) not in ("desktop.py", "ota_runtime.py"):
        datas.append((f, "app/backend"))
datas += [("version.json", "app/backend"), ("update_config.json", "app/backend"), ("../frontend/dist", "app/web")]
# runtime files
datas += [("models", "models"), ("update_config.json", ".")]
if os.path.exists("update_pubkey.pem"):
    datas.append(("update_pubkey.pem", "."))

a = Analysis(
    ["desktop.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hiddenimports,
    excludes=["triton", "tensorflow", "paddle", "paddleocr", "paddlex", "IPython", "notebook", "jupyter", "pytest"],
)
# ... but the app modules themselves are NOT sealed into the exe: they load from app/backend (or an update)
a.pure = [m for m in a.pure if m[0] not in APP_MODULES]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ANPR Console",
          console=False, icon="icon.ico", upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="ANPR Console", upx=False)
