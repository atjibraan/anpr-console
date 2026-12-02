# ANPR Console — traffic & security

Indian number-plate recognition with a desktop app: photos, live camera, video files, watchlist alerts,
vehicle profiles, review queue and dashboards.

## Option A — Desktop app (double-click, no servers to start)
1. Copy your trained model to `backend\models\best.pt`
2. Double-click **`build_exe.bat`** (one time, ~10–20 min; needs Python 3.10–3.12 and Node.js)
3. Double-click **ANPR Console** on your desktop

The app opens in its own window; closing the window stops everything.
To use it on another PC, zip `backend\dist\ANPR Console` and unzip it there — nothing else to install
(Windows 10/11 already include the WebView2 component the window uses).

## Option B — Quick start (no .exe)
Double-click **`start_anpr.bat`**. Uses your installed Python packages (`pip install -r backend\requirements.txt`).

## First start: accounts & roles
The first time the app opens it asks you to **create the admin account**. Then add people under **Admin → Users**:

| Role | Can do |
|---|---|
| **admin** | everything + users, settings, audit log, watchlist edits, training-data export |
| **operator** | photos, live camera, videos, review queue, acknowledge alerts, notes |
| **viewer** | read-only dashboards, search, alerts, Ask — plates masked (MH12••••34), photos hidden |

Every sign-in, search, export, watchlist and settings change is recorded in **Admin → Audit log** (details encrypted).
Forgot the admin password? On the PC running the app: `python backend\reset_password.py admin NewPassword123`
(`--list` shows users). Five wrong passwords lock an account for 5 minutes.

## Telegram alerts
**Admin → Settings → Telegram**: create a bot with @BotFather, paste the token, *Find chats*, tick the chats, *Save*, *Send test*.
Watchlist alerts then arrive on phones with the photo. Options: minimum severity, attach photo, mask plates, no-repeat window.

## Ask in plain English
**Ask** page: e.g. *"Which Karnataka cars came after 10 pm this week?"*, *"Vehicles seen at both Gate 1 and Highway cam within
10 minutes"*. Works out of the box with a built-in parser. For better understanding of free-form questions install the
**local AI model** (nothing leaves the PC): install Ollama from ollama.com, then run `ollama pull qwen2.5:3b`.
The AI only fills in a fixed filter — it never writes SQL or changes data — and every answer shows how it was understood.

## Cameras (24/7, no browser needed)
**Cameras** page → *+ Add camera* → paste a stream URL → *Test connection* → *Add camera*.
- Android phone: install **IP Webcam**, tap *Start server*, use `http://PHONE_IP:8080/video`
- DroidCam: `http://PHONE_IP:4747/video` · USB/laptop webcam: `0`, `1` …
- CCTV (RTSP): Tapo `rtsp://user:pass@IP:554/stream1` · Hikvision `rtsp://user:pass@IP:554/Streaming/Channels/101`
Phones/cameras must be on the same Wi-Fi as the PC. Each passing vehicle is tracked across frames and logged once
(plate decided by voting); cameras reconnect automatically; passwords in URLs are stored encrypted.

## Section speed (point-to-point)
**Section speed** → *+ Add section*: from camera → to camera, distance (km), speed limit.
Average speed = distance ÷ travel time between the two cameras; over the limit → **Over-speed** alert + Telegram.
Works with camera streams, the browser camera and video files (set *Recording started at* when uploading two clips).
Home demo: two phones a few metres apart, section distance 0.1 km, limit 50 → moving a printed plate from one
phone to the other in 5 s reads as 72 km/h → over-speed alert.

## Over-the-air updates (no reinstall)
The desktop app has two layers: the **runtime** (exe, Python, libraries, models, ~1.2 GB, rarely changes) and the
**app** (our code + UI, ~150 KB). New features ship as small signed app updates via **GitHub Releases**.

**One-time setup**
1. Create a **public** GitHub repo, e.g. `github.com/atjibraan/anpr-console`, and set it in `backend/update_config.json`.
2. Push the code (`.gitignore` already keeps out data, models, and the signing key).
3. Install GitHub CLI (cli.github.com) and run `gh auth login`.
4. Run `build_exe.bat` once — it creates your signing key (`release_keys/update_private_key.pem`) and builds the
   exe with the matching public key inside. **Back up the private key** (USB / password manager). Never commit it.
5. Install that exe (desktop shortcut). From now on it can update itself.

**Publishing an update**
```
release.bat 1.4.0 "What changed"
```
Builds the UI, packages the app layer, signs it, and uploads it as GitHub release `v1.4.0`.
Installed apps: **Settings → Updates → Check for updates → Install & restart** (or they notice within a day).

**Safety:** updates must be signed with your key (tampered or foreign releases are refused); a new version that fails
to start is rolled back automatically; data, settings, cameras and your model are never touched.
If an update needs new Python packages, publish it with `--min-runtime` higher — apps then ask for the full installer.

## Where data lives
`%LOCALAPPDATA%\ANPR Console\data` — database (`anpr.db`), **encryption key (`secret.key`) — back it up**, and `anpr.log`.
On first launch, existing data from `backend\data` is copied there automatically.

## Developer mode (two terminals)
```
cd backend  && uvicorn app:app --port 8000
cd frontend && npm run dev          # http://localhost:5173
```
See `backend/README.md` for API settings and `frontend/README.md` for the UI.
