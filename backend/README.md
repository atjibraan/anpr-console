# ANPR API — traffic & security

| Step | Model |
|---|---|
| Find plates | fast-alpr `yolo-v9-s-608-license-plate-end2end` (pretrained, auto-downloads) |
| Read text A | Your YOLO11s character model → `models/best.pt` |
| Read text B | fast-plate-ocr `cct-xs-v2-global-model` (pretrained, auto-downloads) |

## Run
```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000      # docs at http://localhost:8000/docs
```

## Data & privacy
- Everything is stored in `data/anpr.db` (SQLite). Plates, readings, notes and images are **encrypted**
  with the key in `data/secret.key` (created on first start). **Back up this key** — without it the data can't be read.
  Never commit `data/` to git. For production set the key via the `ANPR_KEY` environment variable instead.
- Sightings older than `RETENTION_DAYS` (default 30) are deleted automatically.

## Settings (environment variables)
| Variable | Default | Meaning |
|---|---|---|
| `RETENTION_DAYS` | 30 | delete sightings older than this |
| `DEDUPE_SEC` | 30 | live camera: same plate + same camera within this window = one sighting |
| `FREQUENT_N` | 5 | seen this many times in 24 h → "frequent vehicle" alert |
| `SMALL_PLATE_PX` | 110 | plates narrower than this are "distant" → pretrained OCR is trusted |
| `ANPR_DATA_DIR` | data | where the database and key live |
| `MAX_VIDEO_MB` | 500 | largest video upload accepted |
| `SESSION_HOURS` | 12 | how long a sign-in lasts |
| `OLLAMA_URL` | http://127.0.0.1:11434 | local AI server for Ask |
| `OLLAMA_MODEL` | qwen2.5:3b | model used for Ask (any Ollama model that supports JSON output) |
| `TELEGRAM_API` | https://api.telegram.org | Telegram API base (change only for testing) |

## Security
All endpoints except `/health` and `/auth/*` need a signed-in user (HttpOnly session cookie). Roles: admin > operator > viewer.
Viewers get plate numbers masked in every response and can't load photos. Audit log: `GET /audit` (admin).
Modules: `cameras.py` (stream workers: reader + processor threads, tracking & voting, auto-reconnect), `speed.py` (sections, point-to-point speed, over-speed alerts), `auth.py` (users, sessions, roles, audit, masking), `notify.py` (Telegram), `nlq.py` (Ask).

## Main endpoints
`POST /detect` · `GET /sightings` · `POST /sightings/{id}/review` · `GET /vehicles/{plate}` ·
`GET/POST/PATCH/DELETE /watchlist` · `GET /alerts` · `POST /alerts/{id}/ack` · `GET /stats` · `GET /export/training` ·
`POST /auth/setup|login|logout` · `/users` · `/audit` · `/settings/telegram` · `POST /ask` · `GET /ask/status` ·
`/cameras` (CRUD, `POST /cameras/test`, `GET /cameras/{id}/stream` MJPEG preview, `/snapshot`) · `/segments` · `GET /speed` ·
`POST /videos` (upload, `sample_fps`, `fast`, `camera`) · `GET /videos` · `GET /videos/{id}?detections=true` · `POST /videos/{id}/cancel`

## Video files
Frames are sampled (default 3 per second), each vehicle is **tracked** across frames and its plate is decided by
**confidence-weighted voting** over all its reads. One sighting is saved per vehicle. The uploaded file is deleted
as soon as processing finishes. Jobs are kept in memory, so the job list resets when the API restarts
(the saved sightings and alerts stay).
