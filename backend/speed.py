"""
Point-to-point (average) speed between two cameras - how expressways enforce speed limits.

A "segment" = camera A -> camera B, distance in km, speed limit in km/h.
Every time a vehicle is saved at camera B, we look for the same plate at camera A shortly before:
    average speed = distance / travel time
If it's above the limit -> "over-speed" alert (and Telegram, like any other alert).

Works with every source: backend camera streams, the browser live camera, and video files
(give the video its real recording start time so its sightings carry real timestamps).
"""
import time

import db
import notify

SCHEMA = """
CREATE TABLE IF NOT EXISTS segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  cam_a TEXT NOT NULL,                 -- camera name where vehicles enter the section
  cam_b TEXT NOT NULL,                 -- camera name where they leave
  distance_km REAL NOT NULL,
  limit_kmh REAL NOT NULL,
  both_directions INTEGER DEFAULT 0,
  enabled INTEGER DEFAULT 1,
  created_ts REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS speed_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  segment_id INTEGER REFERENCES segments(id) ON DELETE CASCADE,
  plate_enc BLOB NOT NULL,
  plate_hash TEXT NOT NULL,
  from_cam TEXT, to_cam TEXT,
  sighting_a INTEGER, sighting_b INTEGER,
  ts_a REAL, ts_b REAL,
  seconds REAL NOT NULL,
  speed_kmh REAL NOT NULL,
  limit_kmh REAL NOT NULL,
  over INTEGER NOT NULL,
  UNIQUE(segment_id, sighting_b)
);
CREATE INDEX IF NOT EXISTS ix_se_ts ON speed_events(ts);
"""
MAX_PLAUSIBLE_KMH = 300          # faster than this = misread / clock problem, ignored
MIN_SECONDS = 1.0


def init():
    with db._lock, db.conn() as c:
        c.executescript(SCHEMA)


def segments(enabled_only=False):
    rows = db.read("SELECT * FROM segments" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY name")
    return [dict(id=r["id"], name=r["name"], cam_a=r["cam_a"], cam_b=r["cam_b"], distance_km=r["distance_km"],
                 limit_kmh=r["limit_kmh"], both_directions=bool(r["both_directions"]), enabled=bool(r["enabled"]),
                 created_ts=r["created_ts"]) for r in rows]


def fmt_dur(s):
    s = int(round(s)); return f"{s // 60}m {s % 60:02d}s" if s >= 60 else f"{s}s"


def check_sighting(sid, plate):
    """Called after every saved sighting. Returns the speed events created (with any alerts)."""
    r = db.read("SELECT id, ts, plate_hash, COALESCE(camera, source) cam, frame_enc FROM sightings WHERE id=?", (sid,))
    if not r: return []
    s = r[0]; out = []
    for seg in segments(enabled_only=True):
        if s["cam"] == seg["cam_b"]: other, frm, to = seg["cam_a"], seg["cam_a"], seg["cam_b"]
        elif seg["both_directions"] and s["cam"] == seg["cam_a"]: other, frm, to = seg["cam_b"], seg["cam_b"], seg["cam_a"]
        else: continue
        # how far back to look: as slow as 5 km/h, at least 10 min, at most 6 h
        window = min(6 * 3600, max(600, seg["distance_km"] / 5 * 3600))
        prev = db.read("""SELECT id, ts FROM sightings WHERE plate_hash=? AND COALESCE(camera, source)=? AND ts<? AND ts>=?
                          ORDER BY ts DESC LIMIT 1""", (s["plate_hash"], other, s["ts"], s["ts"] - window))
        if not prev: continue
        secs = s["ts"] - prev[0]["ts"]
        if secs < MIN_SECONDS: continue
        kmh = seg["distance_km"] / (secs / 3600)
        if kmh > MAX_PLAUSIBLE_KMH: continue
        over = kmh > seg["limit_kmh"]
        try:
            eid, _ = db.write("""INSERT INTO speed_events(ts,segment_id,plate_enc,plate_hash,from_cam,to_cam,sighting_a,sighting_b,
                                 ts_a,ts_b,seconds,speed_kmh,limit_kmh,over) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (time.time(), seg["id"], db.enc(plate), s["plate_hash"], frm, to, prev[0]["id"], sid,
                               prev[0]["ts"], s["ts"], secs, kmh, seg["limit_kmh"], int(over)))
        except Exception:
            continue                                             # already recorded for this sighting
        ev = dict(id=eid, segment=seg["name"], plate=plate, speed_kmh=round(kmh, 1), limit_kmh=seg["limit_kmh"],
                  seconds=round(secs, 1), over=over, alert=None)
        if over:
            sev = "high" if kmh >= seg["limit_kmh"] * 1.25 else "medium"
            msg = (f"{plate} averaged {kmh:.0f} km/h on {seg['name']} ({frm} → {to}, {seg['distance_km']:g} km in "
                   f"{fmt_dur(secs)}) — limit {seg['limit_kmh']:g} km/h")
            aid, _ = db.write("INSERT INTO alerts(ts,sighting_id,watch_id,kind,severity,message_enc) VALUES(?,?,?,?,?,?)",
                              (time.time(), sid, None, "speed", sev, db.enc(msg)))
            ev["alert"] = dict(id=aid, kind="speed", severity=sev, message=msg, sighting_id=sid)
            photo = db.dec(s["frame_enc"], as_text=False) if s["frame_enc"] else None
            notify.enqueue_alert(ev["alert"], plate, to, "camera", photo)
        out.append(ev)
    return out


def events(segment_id=0, over_only=False, since=0, limit=200):
    where, args = ["1=1"], []
    if segment_id: where.append("e.segment_id=?"); args.append(segment_id)
    if over_only: where.append("e.over=1")
    if since: where.append("e.ts_b>=?"); args.append(since)
    rows = db.read(f"""SELECT e.*, s.name seg_name, s.distance_km FROM speed_events e LEFT JOIN segments s ON s.id=e.segment_id
                       WHERE {' AND '.join(where)} ORDER BY e.ts_b DESC LIMIT ?""", args + [limit])
    return [dict(id=r["id"], segment_id=r["segment_id"], segment=r["seg_name"], plate=db.dec(r["plate_enc"]),
                 from_cam=r["from_cam"], to_cam=r["to_cam"], ts_a=r["ts_a"], ts_b=r["ts_b"], seconds=round(r["seconds"], 1),
                 distance_km=r["distance_km"], speed_kmh=round(r["speed_kmh"], 1), limit_kmh=r["limit_kmh"],
                 over=bool(r["over"]), sighting_a=r["sighting_a"], sighting_b=r["sighting_b"]) for r in rows]


def summary(since=0):
    out = []
    for seg in segments():
        rows = db.read("SELECT speed_kmh, over FROM speed_events WHERE segment_id=? AND ts_b>=?", (seg["id"], since))
        sp = sorted(r["speed_kmh"] for r in rows)
        out.append(dict(seg, vehicles=len(sp), over=sum(r["over"] for r in rows),
                        avg_kmh=round(sum(sp) / len(sp), 1) if sp else None, max_kmh=round(sp[-1], 1) if sp else None,
                        p85_kmh=round(sp[int(0.85 * (len(sp) - 1))], 1) if sp else None,
                        histogram=[sum(1 for v in sp if lo <= v < lo + 20) for lo in range(0, 200, 20)]))
    return out
