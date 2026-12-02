"""ANPR API - traffic / security monitoring.

Models (see anpr_engine.py): plate detector + your YOLO character reader + pretrained OCR.
Storage (see db.py): SQLite, plates/images encrypted at rest, auto-deleted after RETENTION_DAYS.
"""
import base64, json, os, re, threading, time
from collections import Counter, defaultdict

import cv2, numpy as np, requests
from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

import anpr_engine as engine
import auth
import db
import nlq
import notify
import speed
import video_jobs
import cameras as camlib
from auth import out

DEDUPE_SEC = int(os.getenv("DEDUPE_SEC", "30"))         # same plate + same source within this window = one sighting
FREQUENT_N = int(os.getenv("FREQUENT_N", "5"))          # seen this many times in 24 h -> "frequent vehicle" alert
CATEGORIES = {                                           # category -> severity for an exact match
    "stolen": "high", "wanted": "high", "blacklist": "medium", "vip": "info", "staff": "info",
}
RISKY = {"stolen", "wanted", "blacklist"}
VALID = re.compile(r"^([A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{1,2})$")

app = FastAPI(title="ANPR API", version="0.3.0")
ENGINE_LOCK = threading.Lock()          # models are shared by uploads, live camera and video jobs
# dev UI (Vite on :5173) talks to the API with the login cookie; the desktop app is same-origin
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
db.init(); auth.init(); notify.init(); speed.init()


# ================================================================= helpers
def norm(p: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (p or "").upper())

def state_of(p: str) -> str:
    if re.match(r"^\d{2}BH", p): return "BH"
    return p[:2] if len(p) >= 2 and p[:2].isalpha() else "??"

def edit_distance(a: str, b: str) -> int:
    if abs(len(a) - len(b)) > 1: return 9
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]

def jpeg(img, max_w, q=85) -> bytes:
    h, w = img.shape[:2]
    if w > max_w:
        img = cv2.resize(img, (max_w, int(h * max_w / w)), interpolation=cv2.INTER_AREA)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()

def crop_plate(bgr, box):
    H, W = bgr.shape[:2]; x1, y1, x2, y2 = box
    pw, ph = x2 - x1, y2 - y1
    c = bgr[max(0, int(y1 - .2 * ph)):min(H, int(y2 + .2 * ph)), max(0, int(x1 - .08 * pw)):min(W, int(x2 + .08 * pw))]
    if c.size and c.shape[1] < 240:
        c = cv2.resize(c, None, fx=240 / c.shape[1], fy=240 / c.shape[1], interpolation=cv2.INTER_CUBIC)
    return c

# ---- watchlist cache (decrypted in memory, refreshed on change)
_wl_lock = threading.Lock()
_wl_cache = None

def watchlist_items(refresh=False):
    global _wl_cache
    with _wl_lock:
        if _wl_cache is None or refresh:
            rows = db.read("SELECT * FROM watchlist")
            _wl_cache = [dict(id=r["id"], plate=db.dec(r["plate_enc"]), hash=r["plate_hash"], category=r["category"],
                              reason=db.dec(r["reason_enc"]) or "", active=bool(r["active"]), created_ts=r["created_ts"])
                         for r in rows]
        return list(_wl_cache)

def check_watchlist(plate: str, sighting_id: int):
    """Create alerts for exact / possible (1 character off) watchlist matches and frequent vehicles."""
    alerts = []
    for w in watchlist_items():
        if not w["active"]: continue
        if w["plate"] == plate:
            sev = CATEGORIES.get(w["category"], "medium")
            msg = f"{w['category'].upper()} vehicle {plate} seen" + (f" - {w['reason']}" if w["reason"] else "")
            alerts.append(("exact", sev, w["id"], msg))
        elif w["category"] in RISKY and edit_distance(w["plate"], plate) == 1:
            msg = f"Possible {w['category']} match: read {plate}, watchlist has {w['plate']} (1 character different)"
            alerts.append(("possible", "medium" if w["category"] != "blacklist" else "low", w["id"], msg))
    # frequent vehicle (once per 24 h per plate)
    h = db.plate_hash(plate); since = time.time() - 86400
    n = db.read("SELECT COUNT(*) n FROM sightings WHERE plate_hash=? AND ts>=?", (h, since))[0]["n"]
    if n >= FREQUENT_N:
        already = db.read("""SELECT 1 FROM alerts a JOIN sightings s ON s.id=a.sighting_id
                             WHERE a.kind='frequent' AND s.plate_hash=? AND a.ts>=? LIMIT 1""", (h, since))
        if not already:
            alerts.append(("frequent", "low", None, f"{plate} seen {n} times in the last 24 hours"))
    out = []
    for kind, sev, wid, msg in alerts:
        aid, _ = db.write("INSERT INTO alerts(ts,sighting_id,watch_id,kind,severity,message_enc) VALUES(?,?,?,?,?,?)",
                          (time.time(), sighting_id, wid, kind, sev, db.enc(msg)))
        out.append(dict(id=aid, kind=kind, severity=sev, message=msg, sighting_id=sighting_id))
    if out:
        r = db.read("SELECT camera, source, frame_enc FROM sightings WHERE id=?", (sighting_id,))
        if r:
            photo = db.dec(r[0]["frame_enc"], as_text=False) if r[0]["frame_enc"] else None
            for a in out:
                notify.enqueue_alert(a, plate, r[0]["camera"], r[0]["source"], photo)
    return out

def sighting_dict(r):
    return dict(
        id=r["id"], ts=r["ts"], source=r["source"], camera=r["camera"], plate=db.dec(r["plate_enc"]),
        state=r["state"], status=r["status"], engine=r["engine"], confidence=r["confidence"],
        det_conf=r["det_conf"], distant=bool(r["distant"]), box=db.json.loads(r["box"] or "null"),
        readings=db.json.loads(db.dec(r["readings_enc"]) or "[]"),
        original=db.dec(r["original_enc"]), reviewed_ts=r["reviewed_ts"],
    )

def watch_info(plate):
    for w in watchlist_items():
        if w["plate"] == plate: return w
    return None


def save_sighting(bgr, p, source, camera, frame_jpg=None, ts=None):
    """Store one plate read (p needs plate/status/engine/confidence/plate_det_conf/box/readings). Returns (id, alerts)."""
    frame_jpg = frame_jpg or jpeg(bgr, 960, 70)
    sid, _ = db.write(
        """INSERT INTO sightings(ts,source,camera,plate_enc,plate_hash,state,status,engine,confidence,det_conf,
           distant,box,readings_enc,crop_enc,frame_enc) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (ts or time.time(), source, camera or None, db.enc(p["plate"]), db.plate_hash(p["plate"]), state_of(p["plate"]),
         p["status"], p["engine"], p["confidence"], p["plate_det_conf"], int(p.get("distant", False)), db.jdump(p["box"]),
         db.enc(db.jdump(p["readings"])), db.enc(jpeg(crop_plate(bgr, p["box"]), 400)), db.enc(frame_jpg)))
    alerts = check_watchlist(p["plate"], sid)
    for ev in speed.check_sighting(sid, p["plate"]):
        if ev["alert"]: alerts.append(ev["alert"])
    return sid, alerts


# ================================================================= detection
@app.get("/health")
def health():
    return {"status": "ok",
            "models": {"plate_detector": "yolo-v9-s-608 (fast-alpr)", "ocr_a": "YOLO11s chars (best.pt)",
                       "ocr_b": "cct-xs-v2-global (fast-plate-ocr)"},
            "retention_days": db.RETENTION_DAYS,
            "version": os.getenv("ANPR_APP_VERSION") or json.loads(open(os.path.join(os.path.dirname(__file__), "version.json")).read())["version"]}

@app.post("/detect")
async def detect(file: UploadFile = File(...), return_image: bool = False, fast: bool = False,
                 source: str = "upload", camera: str = "", save: bool = True, user=auth.operator):
    data = await file.read()
    bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise HTTPException(400, "Not a valid image")
    t = time.time()
    with ENGINE_LOCK:
        plates = engine.read_plates(bgr, fast=fast)
    frame_jpg = None
    new_alerts = []
    for p in plates:
        p["plate"] = norm(p["text"])
        p["watch"] = watch_info(p["plate"])
        if not save:
            continue
        h = db.plate_hash(p["plate"])
        if source != "upload":   # live/camera: don't log the same car every frame
            dup = db.read("SELECT id FROM sightings WHERE plate_hash=? AND source=? AND ts>=? ORDER BY ts DESC LIMIT 1",
                          (h, source, time.time() - DEDUPE_SEC))
            if dup:
                p["sighting_id"] = dup[0]["id"]; p["duplicate"] = True
                continue
        if frame_jpg is None:
            frame_jpg = jpeg(bgr, 960, 70)
        sid, a = save_sighting(bgr, p, source, camera, frame_jpg)
        p["sighting_id"] = sid
        p["alerts"] = a; new_alerts += a
    if source == "upload":
        auth.audit(user, "detect_photo", {"file": file.filename, "camera": camera, "plates": [p["plate"] for p in plates]})
    out = {"plates": plates, "count": len(plates), "alerts": new_alerts,
           "time_ms": int((time.time() - t) * 1000), "width": bgr.shape[1], "height": bgr.shape[0]}
    if return_image:
        ok, buf = cv2.imencode(".jpg", engine.annotate(bgr, plates))
        out["annotated_image"] = "data:image/jpeg;base64," + base64.b64encode(buf).decode()
    return out


# ================================================================= sightings
@app.get("/sightings")
def sightings(q: str = "", status: str = "", source: str = "", state: str = "", camera: str = "",
              since: float = 0, until: float = 0, limit: int = Query(100, le=1000), offset: int = 0, user=auth.viewer):
    where, args = ["1=1"], []
    if status: where.append("status=?"); args.append(status)
    if source: where.append("source=?"); args.append(source)
    if state: where.append("state=?"); args.append(state.upper())
    if camera: where.append("camera=?"); args.append(camera)
    if since: where.append("ts>=?"); args.append(since)
    if until: where.append("ts<=?"); args.append(until)
    rows = db.read(f"SELECT * FROM sightings WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT 20000", args)
    items = [sighting_dict(r) for r in rows]
    qn = norm(q)
    if qn:   # plates are encrypted, so partial search runs after decryption
        items = [s for s in items if qn in s["plate"]]
    wl = {w["plate"]: w for w in watchlist_items()}
    for s in items: s["watch"] = wl.get(s["plate"])
    if qn: auth.audit(user, "search", {"q": qn, "results": len(items)})
    return out(user, {"total": len(items), "items": items[offset:offset + limit]})

@app.get("/sightings/{sid}/crop")
def sighting_crop(sid: int, user=auth.operator):
    r = db.read("SELECT crop_enc FROM sightings WHERE id=?", (sid,))
    if not r or not r[0]["crop_enc"]: raise HTTPException(404)
    return Response(db.dec(r[0]["crop_enc"], as_text=False), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=3600"})

@app.get("/sightings/{sid}/frame")
def sighting_frame(sid: int, user=auth.operator):
    r = db.read("SELECT frame_enc FROM sightings WHERE id=?", (sid,))
    if not r or not r[0]["frame_enc"]: raise HTTPException(404)
    return Response(db.dec(r[0]["frame_enc"], as_text=False), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=3600"})

class ReviewIn(BaseModel):
    text: str

@app.post("/sightings/{sid}/review")
def review(sid: int, body: ReviewIn, user=auth.operator):
    r = db.read("SELECT * FROM sightings WHERE id=?", (sid,))
    if not r: raise HTTPException(404)
    new = norm(body.text)
    if len(new) < 4: raise HTTPException(400, "Plate text too short")
    old = db.dec(r[0]["plate_enc"])
    original = r[0]["original_enc"] or db.enc(old)
    db.write("""UPDATE sightings SET plate_enc=?, plate_hash=?, state=?, status='REVIEWED', original_enc=?, reviewed_ts=?
                WHERE id=?""", (db.enc(new), db.plate_hash(new), state_of(new), original, time.time(), sid))
    alerts = check_watchlist(new, sid) if new != old else []
    auth.audit(user, "review", {"sighting": sid, "from": old, "to": new})
    return {"ok": True, "plate": new, "changed": new != old, "alerts": alerts}

@app.delete("/sightings/{sid}")
def delete_sighting(sid: int, user=auth.admin):
    db.write("DELETE FROM sightings WHERE id=?", (sid,))
    auth.audit(user, "delete_sighting", {"sighting": sid})
    return {"ok": True}

@app.get("/export/training")
def export_training(user=auth.admin):
    rows = db.read("SELECT * FROM sightings WHERE status='REVIEWED' ORDER BY ts DESC")
    auth.audit(user, "export_training", {"rows": len(rows)})
    out = []
    for r in rows:
        s = sighting_dict(r)
        crop = db.dec(r["crop_enc"], as_text=False) if r["crop_enc"] else None
        out.append(dict(id=s["id"], text=s["plate"], model_said=s["original"], readings=s["readings"],
                        crop_jpeg="data:image/jpeg;base64," + base64.b64encode(crop).decode() if crop else None))
    return out


# ================================================================= vehicles
@app.get("/vehicles/{plate}")
def vehicle(plate: str, user=auth.viewer):
    p = norm(plate); h = db.plate_hash(p)
    auth.audit(user, "vehicle_view", {"plate": p})
    rows = db.read("SELECT * FROM sightings WHERE plate_hash=? ORDER BY ts DESC", (h,))
    items = [sighting_dict(r) for r in rows]
    notes = [dict(id=n["id"], ts=n["ts"], text=db.dec(n["text_enc"]))
             for n in db.read("SELECT * FROM notes WHERE plate_hash=? ORDER BY ts DESC", (h,))]
    alerts = [dict(id=a["id"], ts=a["ts"], kind=a["kind"], severity=a["severity"], message=db.dec(a["message_enc"]),
                   acknowledged=bool(a["acknowledged"]))
              for a in db.read("""SELECT a.* FROM alerts a JOIN sightings s ON s.id=a.sighting_id
                                  WHERE s.plate_hash=? ORDER BY a.ts DESC LIMIT 50""", (h,))]
    hours = Counter(time.localtime(s["ts"]).tm_hour for s in items)
    return out(user, dict(
        plate=p, state=state_of(p), valid_format=engine.is_valid(p), sightings=items, count=len(items),
        first_seen=items[-1]["ts"] if items else None, last_seen=items[0]["ts"] if items else None,
        sources=dict(Counter(s["source"] for s in items)), cameras=dict(Counter(s["camera"] or "-" for s in items)),
        by_hour=[hours.get(i, 0) for i in range(24)], watch=watch_info(p), notes=notes, alerts=alerts,
        similar=[w["plate"] for w in watchlist_items() if w["plate"] != p and edit_distance(w["plate"], p) == 1],
    ))

class NoteIn(BaseModel):
    text: str

@app.post("/vehicles/{plate}/notes")
def add_note(plate: str, body: NoteIn, user=auth.operator):
    if not body.text.strip(): raise HTTPException(400, "Empty note")
    nid, _ = db.write("INSERT INTO notes(plate_hash,ts,text_enc) VALUES(?,?,?)",
                      (db.plate_hash(norm(plate)), time.time(), db.enc(body.text.strip())))
    auth.audit(user, "add_note", {"plate": norm(plate)})
    return {"ok": True, "id": nid}

@app.delete("/notes/{nid}")
def delete_note(nid: int, user=auth.operator):
    db.write("DELETE FROM notes WHERE id=?", (nid,))
    auth.audit(user, "delete_note", {"note": nid})
    return {"ok": True}


# ================================================================= watchlist
class WatchIn(BaseModel):
    plate: str
    category: str = "wanted"
    reason: str = ""

@app.get("/watchlist")
def get_watchlist(user=auth.viewer):
    items = watchlist_items()
    for w in items:
        r = db.read("SELECT COUNT(*) n, MAX(ts) last FROM sightings WHERE plate_hash=?", (w["hash"],))[0]
        w["hits"], w["last_seen"] = r["n"], r["last"]
        w.pop("hash", None)
    return out(user, sorted(items, key=lambda w: (not w["active"], w["category"] not in RISKY, -(w["last_seen"] or 0))))

@app.post("/watchlist")
def add_watch(body: WatchIn, user=auth.admin):
    p = norm(body.plate)
    if len(p) < 4: raise HTTPException(400, "Plate text too short")
    if body.category not in CATEGORIES: raise HTTPException(400, f"category must be one of {list(CATEGORIES)}")
    h = db.plate_hash(p)
    if db.read("SELECT 1 FROM watchlist WHERE plate_hash=?", (h,)):
        db.write("UPDATE watchlist SET category=?, reason_enc=?, active=1 WHERE plate_hash=?",
                 (body.category, db.enc(body.reason), h))
    else:
        db.write("INSERT INTO watchlist(plate_enc,plate_hash,category,reason_enc,created_ts) VALUES(?,?,?,?,?)",
                 (db.enc(p), h, body.category, db.enc(body.reason), time.time()))
    watchlist_items(refresh=True)
    auth.audit(user, "watchlist_add", {"plate": p, "category": body.category, "reason": body.reason})
    return {"ok": True, "plate": p}

class WatchBulk(BaseModel):
    items: list[WatchIn]

@app.post("/watchlist/bulk")
def add_watch_bulk(body: WatchBulk, user=auth.admin):
    ok, bad = 0, []
    for it in body.items:
        try: add_watch(it, user); ok += 1
        except HTTPException as e: bad.append({"plate": it.plate, "error": e.detail})
    return {"added": ok, "errors": bad}

class WatchPatch(BaseModel):
    active: bool | None = None
    category: str | None = None
    reason: str | None = None

@app.patch("/watchlist/{wid}")
def patch_watch(wid: int, body: WatchPatch, user=auth.admin):
    if body.active is not None: db.write("UPDATE watchlist SET active=? WHERE id=?", (int(body.active), wid))
    if body.category in CATEGORIES: db.write("UPDATE watchlist SET category=? WHERE id=?", (body.category, wid))
    if body.reason is not None: db.write("UPDATE watchlist SET reason_enc=? WHERE id=?", (db.enc(body.reason), wid))
    watchlist_items(refresh=True)
    auth.audit(user, "watchlist_edit", {"id": wid, **body.model_dump(exclude_none=True)})
    return {"ok": True}

@app.delete("/watchlist/{wid}")
def delete_watch(wid: int, user=auth.admin):
    gone = [w["plate"] for w in watchlist_items() if w["id"] == wid]
    db.write("DELETE FROM watchlist WHERE id=?", (wid,))
    auth.audit(user, "watchlist_remove", {"id": wid, "plate": gone[0] if gone else None})
    watchlist_items(refresh=True)
    return {"ok": True}


# ================================================================= alerts
@app.get("/alerts")
def get_alerts(unack_only: bool = False, since_id: int = 0, limit: int = Query(100, le=1000), user=auth.viewer):
    where = "a.id > ?" + (" AND a.acknowledged=0" if unack_only else "")
    rows = db.read(f"""SELECT a.*, s.plate_enc, s.source, s.camera, w.category FROM alerts a
                       LEFT JOIN sightings s ON s.id=a.sighting_id LEFT JOIN watchlist w ON w.id=a.watch_id
                       WHERE {where} ORDER BY a.id DESC LIMIT ?""", (since_id, limit))
    unack = db.read("SELECT COUNT(*) n FROM alerts WHERE acknowledged=0")[0]["n"]
    return out(user, {"unacknowledged": unack, "items": [
        dict(id=r["id"], ts=r["ts"], kind=r["kind"], severity=r["severity"], message=db.dec(r["message_enc"]),
             sighting_id=r["sighting_id"], plate=db.dec(r["plate_enc"]), source=r["source"], camera=r["camera"],
             category=r["category"], acknowledged=bool(r["acknowledged"])) for r in rows]})

@app.post("/alerts/{aid}/ack")
def ack_alert(aid: int, user=auth.operator):
    db.write("UPDATE alerts SET acknowledged=1, ack_ts=? WHERE id=?", (time.time(), aid))
    auth.audit(user, "alert_ack", {"alert": aid})
    return {"ok": True}

@app.post("/alerts/ack-all")
def ack_all(user=auth.operator):
    _, n = db.write("UPDATE alerts SET acknowledged=1, ack_ts=? WHERE acknowledged=0", (time.time(),))
    auth.audit(user, "alert_ack_all", {"count": n})
    return {"ok": True, "acknowledged": n}


# ================================================================= stats
@app.get("/stats")
def stats(hours: int = Query(24, ge=1, le=24 * 90), tz_offset: int = 0, user=auth.viewer):
    """tz_offset: browser getTimezoneOffset() in minutes, so buckets line up with local hours / days."""
    now = time.time(); since = now - hours * 3600
    rows = db.read("SELECT id, ts, plate_hash, plate_enc, state, status, source, camera, distant, readings_enc "
                   "FROM sightings WHERE ts>=? ORDER BY ts", (since,))
    # time series: hourly buckets (daily if > 72 h)
    step = 3600 if hours <= 72 else 86400
    n_buckets = int(hours * 3600 / step)
    shift = -tz_offset * 60                                   # seconds to add to UTC to get local time
    start = (int((now + shift) // step) - n_buckets + 1) * step - shift
    series = [0] * n_buckets
    for r in rows:
        i = int((r["ts"] - start) // step)
        if 0 <= i < n_buckets: series[i] += 1
    status = Counter(r["status"] for r in rows)
    states = Counter(r["state"] for r in rows)
    sources = Counter(r["source"] for r in rows)
    by_hash = Counter(r["plate_hash"] for r in rows)
    plate_of = {}
    for r in rows:
        if r["plate_hash"] not in plate_of and by_hash[r["plate_hash"]] >= 2:
            plate_of[r["plate_hash"]] = db.dec(r["plate_enc"])
    agree = both = 0
    for r in rows[-3000:]:
        rd = db.json.loads(db.dec(r["readings_enc"]) or "[]")
        txt = [x["cleaned"] for x in rd if x.get("raw")]
        if len(txt) == 2:
            both += 1; agree += txt[0] == txt[1]
    al = db.read("SELECT severity, acknowledged FROM alerts WHERE ts>=?", (since,))
    wl = watchlist_items()
    return out(user, dict(
        hours=hours, step=step, series_start=start, series=series,
        total=len(rows), unique=len(by_hash), status=dict(status),
        states=states.most_common(12), sources=dict(sources),
        repeat=[dict(plate=plate_of[h], count=n) for h, n in by_hash.most_common(10) if n >= 2],
        distant_pct=round(100 * sum(r["distant"] for r in rows) / len(rows)) if rows else 0,
        agree_pct=round(100 * agree / both) if both else None,
        alerts=dict(total=len(al), unack=sum(1 for a in al if not a["acknowledged"]),
                    high=sum(1 for a in al if a["severity"] == "high")),
        watchlist=dict(total=len(wl), active=sum(w["active"] for w in wl),
                       risky=sum(1 for w in wl if w["active"] and w["category"] in RISKY)),
        review_pending=status.get("CHECK", 0),
    ))

@app.post("/admin/purge")
def purge(user=auth.admin):
    auth.audit(user, "purge", "")
    return {"deleted": db.purge_old(), "retention_days": db.RETENTION_DAYS}


# ================================================================= video files
MAX_VIDEO_MB = int(os.getenv("MAX_VIDEO_MB", "500"))

def _read_for_video(bgr, fast):
    with ENGINE_LOCK:
        plates = engine.read_plates(bgr, fast=fast)
    for p in plates:
        p["plate"] = norm(p["text"]); p["valid"] = engine.is_valid(p["plate"])
    return [p for p in plates if len(p["plate"]) >= 4]

def _finalize_vehicle(job, tr):
    text = tr.text
    if len(text) < 4: return None
    valid = engine.is_valid(text)                    # format + real state code
    if tr.reads == 1 and not valid: return None      # one-off garbage read (reflection, sign, partial plate)
    # same plate seen again shortly after (track broke, e.g. occluded): merge instead of a new vehicle
    for r in job.results:
        if r["plate"] == text and tr.first_t - r["last_t"] < 5:
            r["last_t"] = round(tr.last_t, 2); r["reads"] += tr.reads
            return None
    _, p_best, frame = tr.best
    status = "OK" if valid and ((tr.reads >= 2 and tr.agreement >= 0.6) or (tr.reads == 1 and p_best["status"] == "OK")) else "CHECK"
    alts = sorted(tr.votes.items(), key=lambda kv: -kv[1])[:3]
    tot = sum(tr.votes.values()) or 1
    res = dict(track=tr.id, plate=text, status=status, valid=valid, reads=tr.reads, agreement=round(tr.agreement, 2),
               first_t=round(tr.first_t, 2), last_t=round(tr.last_t, 2), box=p_best["box"],
               alternatives=[dict(text=k, share=round(v / tot, 2)) for k, v in alts], watch=watch_info(text),
               sighting_id=None, alerts=[])
    if job.save and frame is not None:
        p = dict(p_best, plate=text, status=status, confidence=round(tr.agreement, 3),
                 readings=list(p_best["readings"]) + [dict(engine="video_vote", raw=text, cleaned=text,
                                                           confidence=round(tr.agreement, 3), valid_format=valid)])
        ts = job.recorded_at + tr.first_t if getattr(job, "recorded_at", None) else None
        sid, alerts = save_sighting(frame, p, "video", job.camera, ts=ts)
        res["sighting_id"], res["alerts"] = sid, alerts
    return res

jobs = video_jobs.JobManager()
jobs.read_plates, jobs.finalize = _read_for_video, _finalize_vehicle

@app.post("/videos")
async def upload_video(file: UploadFile = File(...), sample_fps: float = Query(3, ge=0.5, le=15),
                       fast: bool = True, camera: str = "", save: bool = True, recorded_at: float = 0,
                       user=auth.operator):
    """recorded_at: unix time when the recording started (optional). Gives sightings their real time,
    so two clips from two cameras can be used for point-to-point speed."""
    ext = os.path.splitext(file.filename or "")[1].lower() or ".mp4"
    path = video_jobs.VIDEO_DIR / f"{int(time.time()*1000)}{ext}"
    size = 0
    with open(path, "wb") as f:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > MAX_VIDEO_MB << 20:
                f.close(); path.unlink(missing_ok=True)
                raise HTTPException(413, f"Video larger than {MAX_VIDEO_MB} MB")
            f.write(chunk)
    cap = cv2.VideoCapture(str(path)); ok = cap.isOpened() and cap.read()[0]; cap.release()
    if not ok:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "Could not read this video. Try MP4 (H.264), WebM, MOV or AVI.")
    vj = video_jobs.VideoJob(file.filename or "video", path, sample_fps, fast, camera, save)
    vj.recorded_at = recorded_at or None
    job = jobs.submit(vj)
    auth.audit(user, "video_upload", {"file": file.filename, "camera": camera, "mb": round(size / 2**20, 1)})
    return job.summary()

@app.get("/videos")
def list_videos(user=auth.viewer):
    return out(user, sorted([j.summary() for j in jobs.jobs.values()], key=lambda j: -j["created"]))

@app.get("/videos/{job_id}")
def get_video(job_id: str, detections: bool = False, user=auth.viewer):
    j = jobs.jobs.get(job_id)
    if not j: raise HTTPException(404, "Unknown job (jobs are kept in memory until the API restarts)")
    return out(user, j.summary(with_detections=detections))

@app.post("/videos/{job_id}/cancel")
def cancel_video(job_id: str, user=auth.operator):
    j = jobs.jobs.get(job_id)
    if not j: raise HTTPException(404)
    j.cancel = True
    return {"ok": True}


# ================================================================= login / users / audit
class SetupIn(BaseModel):
    username: str
    password: str

@app.get("/auth/state")
def auth_state(request: Request):
    return {"needs_setup": auth.user_count() == 0, "user": auth.current_user(request)}

@app.post("/auth/setup")
def auth_setup(body: SetupIn, request: Request, response: Response):
    """First run only: create the first admin account."""
    if auth.user_count() > 0:
        raise HTTPException(403, "Setup already done")
    uid = auth.create_user(body.username, body.password, "admin")
    auth.start_session(response, request, uid)
    u = auth.current_user(request) or {"username": body.username.lower(), "role": "admin", "ip": auth.client_ip(request)}
    auth.audit(u, "setup_admin", {"username": body.username.lower()})
    return {"ok": True}

@app.post("/auth/login")
def auth_login(body: SetupIn, request: Request, response: Response):
    return {"user": auth.login(body.username, body.password, request, response)}

@app.post("/auth/logout")
def auth_logout(request: Request, response: Response):
    u = auth.current_user(request)
    if u: auth.audit(u, "logout", "")
    auth.end_session(request, response)
    return {"ok": True}

class PasswordIn(BaseModel):
    old_password: str
    new_password: str

@app.post("/auth/password")
def change_password(body: PasswordIn, user=auth.viewer):
    r = db.read("SELECT pw_hash FROM users WHERE id=?", (user["id"],))[0]
    if not auth.check_pw(body.old_password, r["pw_hash"]):
        raise HTTPException(400, "Current password is wrong")
    auth.validate_pw(body.new_password)
    db.write("UPDATE users SET pw_hash=? WHERE id=?", (auth.hash_pw(body.new_password), user["id"]))
    auth.audit(user, "password_change", "")
    return {"ok": True}

class UserIn(BaseModel):
    username: str
    password: str
    role: str = "operator"

class UserPatch(BaseModel):
    role: str | None = None
    active: bool | None = None
    password: str | None = None

@app.get("/users")
def list_users(user=auth.admin):
    return [auth.public_user(r) for r in db.read("SELECT * FROM users ORDER BY username")]

@app.post("/users")
def add_user(body: UserIn, user=auth.admin):
    uid = auth.create_user(body.username, body.password, body.role)
    auth.audit(user, "user_add", {"username": body.username.lower(), "role": body.role})
    return {"ok": True, "id": uid}

def _admins_left(excluding_id):
    return db.read("SELECT COUNT(*) n FROM users WHERE role='admin' AND active=1 AND id<>?", (excluding_id,))[0]["n"]

@app.patch("/users/{uid}")
def edit_user(uid: int, body: UserPatch, user=auth.admin):
    r = db.read("SELECT * FROM users WHERE id=?", (uid,))
    if not r: raise HTTPException(404)
    target = r[0]
    losing_admin = target["role"] == "admin" and ((body.role and body.role != "admin") or body.active is False)
    if losing_admin and _admins_left(uid) == 0:
        raise HTTPException(400, "There must always be at least one active admin")
    if body.role:
        if body.role not in auth.ROLES: raise HTTPException(400, "Unknown role")
        db.write("UPDATE users SET role=? WHERE id=?", (body.role, uid))
    if body.active is not None:
        db.write("UPDATE users SET active=? WHERE id=?", (int(body.active), uid))
        if not body.active: db.write("DELETE FROM sessions WHERE user_id=?", (uid,))
    if body.password:
        auth.validate_pw(body.password)
        db.write("UPDATE users SET pw_hash=?, fails=0, locked_until=0 WHERE id=?", (auth.hash_pw(body.password), uid))
        db.write("DELETE FROM sessions WHERE user_id=?", (uid,))
    auth.audit(user, "user_edit", {"username": target["username"], "role": body.role, "active": body.active,
                                   "password_reset": bool(body.password)})
    return {"ok": True}

@app.delete("/users/{uid}")
def delete_user(uid: int, user=auth.admin):
    r = db.read("SELECT * FROM users WHERE id=?", (uid,))
    if not r: raise HTTPException(404)
    if uid == user["id"]: raise HTTPException(400, "You can't delete your own account")
    if r[0]["role"] == "admin" and _admins_left(uid) == 0: raise HTTPException(400, "Can't delete the last admin")
    db.write("DELETE FROM users WHERE id=?", (uid,))
    auth.audit(user, "user_delete", {"username": r[0]["username"]})
    return {"ok": True}

@app.get("/audit")
def get_audit(username: str = "", action: str = "", q: str = "", since: float = 0,
              limit: int = Query(300, le=5000), user=auth.admin):
    where, args = ["1=1"], []
    if username: where.append("username=?"); args.append(username.lower())
    if action: where.append("action=?"); args.append(action)
    if since: where.append("ts>=?"); args.append(since)
    rows = db.read(f"SELECT * FROM audit WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT 20000", args)
    items = [dict(id=r["id"], ts=r["ts"], username=r["username"], role=r["role"], action=r["action"],
                  detail=db.dec(r["detail_enc"]) or "", ip=r["ip"]) for r in rows]
    if q: items = [i for i in items if q.lower() in i["detail"].lower()]
    actions = [r["action"] for r in db.read("SELECT DISTINCT action FROM audit ORDER BY action")]
    return {"total": len(items), "items": items[:limit], "actions": actions}


# ================================================================= settings: Telegram
class TelegramIn(BaseModel):
    enabled: bool = False
    token: str | None = None          # omit or send the masked value to keep the saved token
    chats: list = []
    min_severity: str = "medium"
    send_photo: bool = True
    mask_plates: bool = False
    quiet_seconds: int = 120

def _token(given=None):
    if given and "•" not in given: return given.strip()
    t = notify.telegram_config().get("token")
    if not t: raise HTTPException(400, "Enter the bot token first")
    return t

@app.get("/settings/telegram")
def get_telegram(user=auth.admin):
    return notify.public_config()

@app.put("/settings/telegram")
def put_telegram(body: TelegramIn, user=auth.admin):
    cfg = notify.telegram_config()
    if body.token is not None and "•" not in body.token: cfg["token"] = body.token.strip()
    if body.min_severity not in notify.SEV_RANK: raise HTTPException(400, "Unknown severity")
    cfg.update(enabled=body.enabled, chats=[int(c) if str(c).lstrip("-").isdigit() else c for c in body.chats],
               min_severity=body.min_severity, send_photo=body.send_photo, mask_plates=body.mask_plates,
               quiet_seconds=max(0, min(3600, body.quiet_seconds)))
    notify.set_setting("telegram", cfg)
    auth.audit(user, "settings_telegram", {k: v for k, v in cfg.items() if k != "token"})
    return notify.public_config()

class TokenIn(BaseModel):
    token: str | None = None

@app.post("/settings/telegram/check")
def telegram_check(body: TokenIn, user=auth.admin):
    try: return notify.check_token(_token(body.token))
    except RuntimeError as e: raise HTTPException(400, f"Telegram: {e}")

@app.post("/settings/telegram/chats")
def telegram_chats(body: TokenIn, user=auth.admin):
    try: return notify.find_chats(_token(body.token))
    except RuntimeError as e: raise HTTPException(400, f"Telegram: {e}")

@app.post("/settings/telegram/test")
def telegram_test(user=auth.admin):
    cfg = notify.telegram_config()
    if not cfg["token"] or not cfg["chats"]: raise HTTPException(400, "Save a token and at least one chat first")
    sent, errors = 0, []
    for c in cfg["chats"]:
        try:
            notify.send(cfg["token"], c, "✅ <b>ANPR Console</b>: test message — alerts will arrive here."); sent += 1
        except RuntimeError as e:
            errors.append(f"{c}: {e}")
    auth.audit(user, "telegram_test", {"sent": sent, "errors": errors})
    return {"sent": sent, "errors": errors}


# ================================================================= ask in plain English
class AskIn(BaseModel):
    question: str
    use_llm: bool = True

def _cameras():
    return [r["c"] for r in db.read("SELECT DISTINCT COALESCE(camera, source) c FROM sightings WHERE c IS NOT NULL")]

def _load_rows(since, until):
    where, args = ["1=1"], []
    if since: where.append("ts>=?"); args.append(since)
    if until: where.append("ts<?"); args.append(until)
    rows = db.read(f"SELECT * FROM sightings WHERE {' AND '.join(where)} ORDER BY ts DESC LIMIT 50000", args)
    wl = {w["plate"]: w for w in watchlist_items()}
    items = [sighting_dict(r) for r in rows]
    for s in items: s["watch"] = wl.get(s["plate"])
    return items

@app.post("/ask")
def ask(body: AskIn, user=auth.viewer):
    q = body.question.strip()
    if not q: raise HTTPException(400, "Type a question")
    if len(q) > 500: raise HTTPException(400, "Question too long (max 500 characters)")
    res = nlq.ask(q, _cameras(), _load_rows, use_llm=body.use_llm)
    auth.audit(user, "ask", {"question": q, "engine": res["engine"], "results": res["total"]})
    return out(user, res)

@app.get("/ask/status")
def ask_status(user=auth.viewer):
    return nlq.llm_status()


# ================================================================= camera streams (backend workers)
CAM_SCHEMA = """CREATE TABLE IF NOT EXISTS cameras (
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, url_enc BLOB NOT NULL,
  sample_fps REAL DEFAULT 4, fast INTEGER DEFAULT 1, enabled INTEGER DEFAULT 1, created_ts REAL NOT NULL);"""
with db._lock, db.conn() as _c: _c.executescript(CAM_SCHEMA)

def _cam_rows():
    return [dict(id=r["id"], name=r["name"], url=db.dec(r["url_enc"]), sample_fps=r["sample_fps"], fast=bool(r["fast"]),
                 enabled=bool(r["enabled"]), created_ts=r["created_ts"]) for r in db.read("SELECT * FROM cameras ORDER BY name")]

def _on_camera_vehicle(worker, tr):
    """A tracked vehicle left the camera view: decide its plate by voting and save ONE sighting."""
    text = tr.text
    if len(text) < 4: return None
    valid = engine.is_valid(text)
    if tr.reads == 1 and not valid: return None
    h = db.plate_hash(text)
    if db.read("SELECT 1 FROM sightings WHERE plate_hash=? AND camera=? AND ts>=?", (h, worker.name, tr.first_t - DEDUPE_SEC)):
        return None                                          # same car still around (track broke) - don't log twice
    _, p_best, frame = tr.best
    status = "OK" if valid and ((tr.reads >= 2 and tr.agreement >= 0.6) or (tr.reads == 1 and p_best["status"] == "OK")) else "CHECK"
    p = dict(p_best, plate=text, status=status, confidence=round(tr.agreement, 3),
             readings=list(p_best["readings"]) + [dict(engine="video_vote", raw=text, cleaned=text,
                                                       confidence=round(tr.agreement, 3), valid_format=valid)])
    sid, alerts = save_sighting(frame, p, "camera", worker.name, ts=tr.first_t)
    return dict(plate=text, ts=tr.first_t, status=status, sighting_id=sid, alerts=alerts)

cams = camlib.CameraManager()
cams.read_plates, cams.on_vehicle, cams.annotate = _read_for_video, _on_camera_vehicle, engine.annotate
for _cam in _cam_rows():
    if _cam["enabled"]: cams.start(_cam)

def _cam_public(c, user):
    w = cams.get(c["id"])
    h = w.health() if w else dict(status="disabled" if not c["enabled"] else "stopped")
    today = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    h["vehicles_today"] = db.read("SELECT COUNT(*) n FROM sightings WHERE camera=? AND ts>=?", (c["name"], today))[0]["n"]
    return dict(id=c["id"], name=c["name"], url=camlib.mask_url(c["url"]) if user["role"] == "admin" else None,
                sample_fps=c["sample_fps"], fast=c["fast"], enabled=c["enabled"], health=h)

class CameraIn(BaseModel):
    name: str
    url: str
    sample_fps: float = 4
    fast: bool = True
    enabled: bool = True

class CameraPatch(BaseModel):
    name: str | None = None
    url: str | None = None
    sample_fps: float | None = None
    fast: bool | None = None
    enabled: bool | None = None

def _check_cam(name=None, url=None, fps=None):
    if name is not None and not (1 <= len(name.strip()) <= 40): raise HTTPException(400, "Camera name: 1-40 characters")
    if url is not None and not (url.strip().isdigit() or re.match(r"^(rtsp|rtsps|http|https|rtmp)://", url.strip())):
        raise HTTPException(400, "URL must start with rtsp://, http:// or https:// (or be a webcam number like 0)")
    if fps is not None and not (0.5 <= fps <= 15): raise HTTPException(400, "Frames per second: 0.5 - 15")

@app.get("/cameras")
def list_cameras(user=auth.operator):
    return out(user, [_cam_public(c, user) for c in _cam_rows()])

@app.post("/cameras")
def add_camera(body: CameraIn, user=auth.admin):
    _check_cam(body.name, body.url, body.sample_fps)
    if db.read("SELECT 1 FROM cameras WHERE name=?", (body.name.strip(),)): raise HTTPException(409, "A camera with this name exists")
    cid, _ = db.write("INSERT INTO cameras(name,url_enc,sample_fps,fast,enabled,created_ts) VALUES(?,?,?,?,?,?)",
                      (body.name.strip(), db.enc(body.url.strip()), body.sample_fps, int(body.fast), int(body.enabled), time.time()))
    cam = next(c for c in _cam_rows() if c["id"] == cid)
    if cam["enabled"]: cams.start(cam)
    auth.audit(user, "camera_add", {"name": cam["name"], "url": camlib.mask_url(cam["url"])})
    return _cam_public(cam, user)

@app.patch("/cameras/{cid}")
def edit_camera(cid: int, body: CameraPatch, user=auth.admin):
    cam = next((c for c in _cam_rows() if c["id"] == cid), None)
    if not cam: raise HTTPException(404)
    _check_cam(body.name, body.url if body.url and "****" not in body.url else None, body.sample_fps)
    if body.name is not None: db.write("UPDATE cameras SET name=? WHERE id=?", (body.name.strip(), cid))
    if body.url and "****" not in body.url: db.write("UPDATE cameras SET url_enc=? WHERE id=?", (db.enc(body.url.strip()), cid))
    if body.sample_fps is not None: db.write("UPDATE cameras SET sample_fps=? WHERE id=?", (body.sample_fps, cid))
    if body.fast is not None: db.write("UPDATE cameras SET fast=? WHERE id=?", (int(body.fast), cid))
    if body.enabled is not None: db.write("UPDATE cameras SET enabled=? WHERE id=?", (int(body.enabled), cid))
    cam = next(c for c in _cam_rows() if c["id"] == cid)
    cams.stop(cid)
    if cam["enabled"]: cams.start(cam)
    auth.audit(user, "camera_edit", {"name": cam["name"], **body.model_dump(exclude_none=True, exclude={"url"})})
    return _cam_public(cam, user)

@app.delete("/cameras/{cid}")
def delete_camera(cid: int, user=auth.admin):
    cam = next((c for c in _cam_rows() if c["id"] == cid), None)
    if not cam: raise HTTPException(404)
    cams.stop(cid); db.write("DELETE FROM cameras WHERE id=?", (cid,))
    auth.audit(user, "camera_delete", {"name": cam["name"]})
    return {"ok": True}

class UrlIn(BaseModel):
    url: str

@app.post("/cameras/test")
def test_camera(body: UrlIn, user=auth.admin):
    """Try a URL once and return a snapshot, before saving the camera."""
    _check_cam(url=body.url)
    try:
        frame = camlib.grab_snapshot(body.url)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "width": frame.shape[1], "height": frame.shape[0],
            "snapshot": "data:image/jpeg;base64," + base64.b64encode(jpeg(frame, 640, 75)).decode()}

@app.get("/cameras/{cid}/snapshot")
def camera_snapshot(cid: int, user=auth.operator):
    w = cams.get(cid)
    if not w or not w.preview: raise HTTPException(404, "No picture yet")
    return Response(w.preview, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

@app.get("/cameras/{cid}/stream")
def camera_stream(cid: int, user=auth.operator):
    """Live preview with plate boxes (MJPEG: works directly in an <img> tag)."""
    w = cams.get(cid)
    if not w: raise HTTPException(404, "Camera not running")
    def gen():
        last, started = 0, time.time()
        while time.time() - started < 1800 and not w.stop_evt.is_set():      # max 30 min per viewer
            if w.preview and w.preview_ts != last:
                last = w.preview_ts
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + w.preview + b"\r\n"
            time.sleep(0.1)
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


# ================================================================= point-to-point speed
class SegmentIn(BaseModel):
    name: str
    cam_a: str
    cam_b: str
    distance_km: float
    limit_kmh: float
    both_directions: bool = False
    enabled: bool = True

def _check_segment(b):
    if not b.name.strip(): raise HTTPException(400, "Give the section a name")
    if b.cam_a.strip() == b.cam_b.strip(): raise HTTPException(400, "Choose two different cameras")
    if not (0.01 <= b.distance_km <= 500): raise HTTPException(400, "Distance must be 0.01 - 500 km")
    if not (5 <= b.limit_kmh <= 200): raise HTTPException(400, "Speed limit must be 5 - 200 km/h")

def _all_camera_names():
    names = {c["name"] for c in _cam_rows()}
    names |= {r["c"] for r in db.read("SELECT DISTINCT camera c FROM sightings WHERE camera IS NOT NULL")}
    return sorted(names)

@app.get("/segments")
def get_segments(since: float = 0, user=auth.viewer):
    return out(user, {"segments": speed.summary(since), "cameras": _all_camera_names()})

@app.post("/segments")
def add_segment(body: SegmentIn, user=auth.admin):
    _check_segment(body)
    sid, _ = db.write("""INSERT INTO segments(name,cam_a,cam_b,distance_km,limit_kmh,both_directions,enabled,created_ts)
                         VALUES(?,?,?,?,?,?,?,?)""", (body.name.strip(), body.cam_a.strip(), body.cam_b.strip(), body.distance_km,
                                                     body.limit_kmh, int(body.both_directions), int(body.enabled), time.time()))
    auth.audit(user, "segment_add", body.model_dump())
    return {"ok": True, "id": sid}

@app.put("/segments/{sid}")
def edit_segment(sid: int, body: SegmentIn, user=auth.admin):
    _check_segment(body)
    db.write("""UPDATE segments SET name=?, cam_a=?, cam_b=?, distance_km=?, limit_kmh=?, both_directions=?, enabled=? WHERE id=?""",
             (body.name.strip(), body.cam_a.strip(), body.cam_b.strip(), body.distance_km, body.limit_kmh,
              int(body.both_directions), int(body.enabled), sid))
    auth.audit(user, "segment_edit", {"id": sid, **body.model_dump()})
    return {"ok": True}

@app.delete("/segments/{sid}")
def delete_segment(sid: int, user=auth.admin):
    db.write("DELETE FROM segments WHERE id=?", (sid,))
    auth.audit(user, "segment_delete", {"id": sid})
    return {"ok": True}

@app.get("/speed")
def get_speed(segment_id: int = 0, over_only: bool = False, since: float = 0, limit: int = Query(200, le=2000), user=auth.viewer):
    return out(user, speed.events(segment_id, over_only, since, limit))


# ================================================================= over-the-air updates (GitHub Releases)
import ota_runtime as ota_rt
from pathlib import Path as _Path
UPDATE_API = os.getenv("ANPR_UPDATE_API", "https://api.github.com")
APP_VERSION = os.getenv("ANPR_APP_VERSION") or json.loads((_Path(__file__).parent / "version.json").read_text())["version"]
OTA_ON = os.getenv("ANPR_OTA") == "1"

def _repo():
    r = os.getenv("ANPR_UPDATE_REPO")
    if not r:
        try: r = json.loads((_Path(__file__).parent / "update_config.json").read_text()).get("repo", "")
        except Exception: r = ""
    return r

def _ota():
    return ota_rt.OTA(_Path(os.environ["ANPR_OTA_ROOT"]), os.getenv("ANPR_OTA_KEYDIRS", "").split(os.pathsep)) if OTA_ON else None

def _latest_release():
    """Newest GitHub release -> its signed manifest."""
    repo = _repo()
    if not repo or "/" not in repo: raise HTTPException(400, "No update repository configured (update_config.json)")
    r = requests.get(f"{UPDATE_API}/repos/{repo}/releases/latest", timeout=15, headers={"Accept": "application/vnd.github+json"})
    if r.status_code == 404: raise HTTPException(404, f"No releases published yet in github.com/{repo}")
    r.raise_for_status()
    rel = r.json()
    assets = {a["name"]: a for a in rel.get("assets", [])}
    if "manifest.json" not in assets: raise HTTPException(502, f"Release {rel.get('tag_name')} has no manifest.json")
    m = requests.get(assets["manifest.json"]["browser_download_url"], timeout=15); m.raise_for_status()
    manifest = m.json()
    if manifest.get("asset") not in assets: raise HTTPException(502, "Release is missing its app bundle")
    return rel, manifest, assets[manifest["asset"]]["browser_download_url"]

def _update_info(rel, manifest):
    newer = ota_rt.vtuple(manifest["app_version"]) > ota_rt.vtuple(APP_VERSION)
    needs_full = ota_rt.vtuple(manifest["min_runtime"]) > ota_rt.vtuple(ota_rt.RUNTIME_VERSION)
    o = _ota(); bad = (o.state().get("bad") or []) if o else []
    return dict(version=manifest["app_version"], notes=manifest.get("notes", ""), published=manifest.get("published"),
                failed_before=manifest["app_version"] in bad,
                size=manifest["size"], newer=newer, needs_full_installer=needs_full,
                full_installer_url=manifest.get("full_installer_url") or rel.get("html_url"), url=rel.get("html_url"))

@app.get("/version")
def version_info():
    return {"app": APP_VERSION, "runtime": ota_rt.RUNTIME_VERSION, "ota": OTA_ON}

@app.get("/updates/status")
def updates_status(user=auth.admin):
    o = _ota(); st = o.state() if o else {}
    return dict(app_version=APP_VERSION, runtime_version=ota_rt.RUNTIME_VERSION, ota=OTA_ON, repo=_repo(),
                signing_key=bool(o and o.pubkey), trial=bool(st.get("trial")), previous=st.get("previous"),
                last_error=st.get("last_error"), history=(st.get("history") or [])[-10:],
                settings=notify.get_setting("updates", {"auto_check": True}),
                available=notify.get_setting("update_available"), last_check=notify.get_setting("update_last_check"))

@app.post("/updates/check")
def updates_check(user=auth.admin):
    try:
        rel, manifest = _latest_release()[:2]
    except requests.RequestException as e:
        raise HTTPException(502, f"Couldn't reach GitHub: {e.__class__.__name__}")
    info = _update_info(rel, manifest)
    notify.set_setting("update_available", info if info["newer"] else None)
    notify.set_setting("update_last_check", time.time())
    auth.audit(user, "update_check", {"latest": info["version"], "current": APP_VERSION})
    return info

@app.post("/updates/install")
def updates_install(user=auth.admin):
    o = _ota()
    if not o: raise HTTPException(400, "Updates are only installed in the desktop app. In developer mode, use git / the new zip.")
    if not o.pubkey: raise HTTPException(400, "This installation has no update signing key - rebuild the app once with build_exe.bat")
    try:
        rel, manifest, url = _latest_release()
        info = _update_info(rel, manifest)
        if not info["newer"]: raise HTTPException(400, f"Already up to date ({APP_VERSION})")
        if info["failed_before"]: raise HTTPException(400, f"Version {info['version']} failed to start here before and was rolled back. Wait for a fixed release.")
        if info["needs_full_installer"]: raise HTTPException(400, f"Version {info['version']} needs the full installer: {info['full_installer_url']}")
        r = requests.get(url, timeout=120, stream=True); r.raise_for_status()
        blob, cap = b"", ota_rt.MAX_BUNDLE_MB << 20
        for chunk in r.iter_content(1 << 16):
            blob += chunk
            if len(blob) > cap: raise HTTPException(400, "Update bundle too large")
    except requests.RequestException as e:
        raise HTTPException(502, f"Download failed: {e.__class__.__name__}")
    try:
        ota_rt.verify(manifest, blob, o.pubkey)          # check here for a clear error; the runtime checks again
    except ValueError as e:
        auth.audit(user, "update_rejected", {"version": manifest.get("app_version"), "reason": str(e)})
        raise HTTPException(400, str(e))
    fname = f"pending-{manifest['app_version']}.zip"
    (o.updates / fname).write_bytes(blob)
    o.pending_file.write_text(json.dumps({"manifest": manifest, "file": fname}))
    auth.audit(user, "update_install", {"from": APP_VERSION, "to": manifest["app_version"]})
    notify.set_setting("update_available", None)
    threading.Timer(1.5, o.request_restart).start()        # let this response reach the browser first
    return {"ok": True, "installing": manifest["app_version"], "restarting": True}

class UpdateSettingsIn(BaseModel):
    auto_check: bool = True

@app.put("/updates/settings")
def updates_settings(body: UpdateSettingsIn, user=auth.admin):
    notify.set_setting("updates", body.model_dump()); auth.audit(user, "update_settings", body.model_dump())
    return {"ok": True}

def _auto_check_loop():
    time.sleep(60)
    while True:
        try:
            if OTA_ON and notify.get_setting("updates", {"auto_check": True}).get("auto_check", True):
                rel, manifest = _latest_release()[:2]; info = _update_info(rel, manifest)
                notify.set_setting("update_available", info if info["newer"] else None)
                notify.set_setting("update_last_check", time.time())
        except Exception:
            pass
        time.sleep(24 * 3600)

threading.Thread(target=_auto_check_loop, daemon=True).start()


# ================================================================= built frontend (desktop / single-server mode)
from pathlib import Path as _P
from fastapi.staticfiles import StaticFiles
_WEB = _P(os.getenv("ANPR_WEB_DIR", _P(__file__).resolve().parent.parent / "frontend" / "dist"))
if (_WEB / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(_WEB), html=True), name="web")
