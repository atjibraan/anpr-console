# ANPR Console (React)

Sign-in screen (first run creates the admin). Pages: **Overview** · **Ask** (plain-English questions) · (KPIs, charts, recent alerts & vehicles) · **Live camera** · **Detect photos** · **Video files**
(upload footage, progress bar, playback with synced plate boxes, vehicle timeline — click to jump) · **Search** ·
**Alerts** · **Watchlist** (stolen / wanted / blacklist / VIP / staff, bulk CSV import) · **Review** (corrections → training data). Admin: **Users**, **Settings** (Telegram, local AI), **Audit log**.
Menus and buttons adapt to the signed-in role.
Click any plate (or use the top search box) to open its **vehicle profile**: sighting history with photos,
time-of-day pattern, alerts, notes and watchlist status.

## Run
```bash
npm install
npm run dev        # http://localhost:5173  (backend must be running on :8000)
```
Backend elsewhere? Copy `.env.example` to `.env` and set `VITE_API_URL`.
