"""
Live camera streams processed by the backend (no browser needed).

Sources:
  - phone apps:   http://192.168.1.5:8080/video   (IP Webcam, Android)   http://IP:4747/video (DroidCam)
  - CCTV / NVR:   rtsp://user:pass@192.168.1.20:554/stream1               (Tapo, CP Plus, Hikvision, Dahua ...)
  - USB webcam:   0, 1, 2 ...                                             (OpenCV device index)

Each camera runs two threads:
  reader    - reads frames as fast as the camera sends them and keeps only the newest one (no lag build-up)
  processor - every 1/sample_fps seconds reads plates on the newest frame, tracks vehicles across frames,
              and when a vehicle leaves, saves ONE sighting decided by confidence-weighted voting
Cameras reconnect automatically (2 s, 4 s, 8 s ... up to 30 s) when the stream drops.
"""
import os, re, threading, time
from collections import deque

import cv2

from video_jobs import Track, _iou, _text_sim, _center_dist

# RTSP over TCP is much more reliable on Wi-Fi than the default UDP
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
OPEN_TIMEOUT_MS, READ_TIMEOUT_MS = 8000, 8000


def mask_url(url: str) -> str:
    """Hide the password in rtsp://user:pass@host URLs."""
    return re.sub(r"(//[^:/@]+:)[^@]+@", r"\1****@", url or "")


def open_capture(url: str):
    src = url.strip()
    if src.isdigit():                                   # USB / built-in webcam
        idx = int(src)
        cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW) if os.name == "nt" else cv2.VideoCapture(idx)
        if not cap.isOpened():
            cap = cv2.VideoCapture(idx)
        return cap
    try:
        return cv2.VideoCapture(src, cv2.CAP_FFMPEG,
                                [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, OPEN_TIMEOUT_MS, cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS])
    except Exception:
        return cv2.VideoCapture(src)


def grab_snapshot(url: str):
    """Open a URL once and return (frame, width, height) - used by 'Test connection'."""
    cap = open_capture(url)
    try:
        if not cap.isOpened():
            raise RuntimeError("Could not connect. Check the URL, that the phone/camera is on the same Wi-Fi, and the app is running.")
        for _ in range(10):                             # some streams need a few frames before a good one
            ok, frame = cap.read()
            if ok and frame is not None:
                return frame
        raise RuntimeError("Connected, but no picture arrived.")
    finally:
        cap.release()


class StreamTracker:
    """Same matching rules as video files: similar text AND nearby, or almost identical text anywhere."""
    def __init__(self, gap_seconds=2.5):
        self.tracks, self.next_id, self.gap = {}, 1, gap_seconds

    def update(self, t, plates, frame):
        active = list(self.tracks.values())
        used, dets = set(), []
        for p in sorted(plates, key=lambda p: -p["confidence"]):
            best, best_score = None, 0
            for tr in active:
                if tr.id in used: continue
                w = tr.box[2] - tr.box[0]
                sim = max(_text_sim(tr.text, p["plate"]), _text_sim(tr.last_text, p["plate"]))
                iou = _iou(tr.box, p["box"]); near = _center_dist(tr.box, p["box"]) < 2.5 * w
                if not ((sim >= 0.5 and (iou > 0.1 or near)) or sim >= 0.8): continue
                if iou + sim > best_score: best, best_score = tr, iou + sim
            if best is None:
                best = Track(self.next_id, t, p, 0); self.next_id += 1
                best.best = (0, p, frame); self.tracks[best.id] = best
            else:
                best.add(t, p, frame)
            used.add(best.id)
            dets.append(dict(box=p["box"], plate=best.text, track=best.id, status=p["status"], watch=p.get("watch")))
        closed = [tr for tr in self.tracks.values() if tr.id not in used and t - tr.last_t > self.gap]
        for tr in closed: self.tracks.pop(tr.id)
        return dets, closed

    def flush(self):
        closed = list(self.tracks.values()); self.tracks.clear(); return closed


class CameraWorker:
    def __init__(self, cam, read_plates, on_vehicle, annotate):
        self.id, self.name, self.url = cam["id"], cam["name"], cam["url"]
        self.sample_fps, self.fast = cam["sample_fps"], cam["fast"]
        self.read_plates, self.on_vehicle, self.annotate = read_plates, on_vehicle, annotate
        self.stop_evt = threading.Event()
        self.lock = threading.Lock()
        self.frame, self.frame_ts, self.frame_no = None, 0.0, 0
        self.preview, self.preview_ts = None, 0.0
        self.status, self.error = "starting", ""
        self.width = self.height = 0
        self.in_times, self.proc_times = deque(maxlen=60), deque(maxlen=30)
        self.connected_since = None; self.reconnects = 0
        self.last_vehicle = None; self.vehicles = 0; self.last_ms = 0
        self.tracker = StreamTracker(gap_seconds=max(1.5, 3.0 / self.sample_fps * 2))

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        threading.Thread(target=self._reader, daemon=True, name=f"cam{self.id}-reader").start()
        threading.Thread(target=self._processor, daemon=True, name=f"cam{self.id}-proc").start()
        return self

    def stop(self):
        self.stop_evt.set()

    # ------------------------------------------------------------------ reader: always keep the newest frame
    def _reader(self):
        backoff = 2
        while not self.stop_evt.is_set():
            self.status = "connecting" if self.reconnects == 0 else "reconnecting"
            cap = open_capture(self.url)
            if not cap.isOpened():
                cap.release()
                self.status, self.error = "offline", "Can't connect to the camera"
                self.reconnects += 1
                if self.stop_evt.wait(backoff): break
                backoff = min(30, backoff * 2); continue
            self.status, self.error, backoff = "online", "", 2
            self.connected_since = time.time()
            fails = 0
            while not self.stop_evt.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    fails += 1
                    if fails >= 25: break                 # stream dropped -> reconnect
                    time.sleep(0.02); continue
                fails = 0
                now = time.time()
                with self.lock:
                    self.frame, self.frame_ts = frame, now; self.frame_no += 1
                    self.height, self.width = frame.shape[:2]
                self.in_times.append(now)
            cap.release()
            if not self.stop_evt.is_set():
                self.status, self.error = "reconnecting", "Stream dropped"
                self.reconnects += 1
                for tr in self.tracker.flush(): self._finish(tr)
                if self.stop_evt.wait(backoff): break
        self.status = "stopped"
        for tr in self.tracker.flush(): self._finish(tr)

    # ------------------------------------------------------------------ processor: read plates + track + vote
    def _processor(self):
        last_no = -1
        period = 1.0 / self.sample_fps
        while not self.stop_evt.is_set():
            t0 = time.time()
            with self.lock:
                frame, no, fts = self.frame, self.frame_no, self.frame_ts
            if frame is None or no == last_no or time.time() - fts > 5:
                if self.stop_evt.wait(0.1): break
                continue
            last_no = no
            try:
                plates = self.read_plates(frame, self.fast)
                dets, closed = self.tracker.update(fts, plates, frame)
                for tr in closed: self._finish(tr)
                shown = [dict(p, plate=d["plate"]) for p, d in zip(sorted(plates, key=lambda p: -p["confidence"]), dets)]
                ok, buf = cv2.imencode(".jpg", self._small(self.annotate(frame, [dict(s, text=s["plate"]) for s in shown])),
                                       [cv2.IMWRITE_JPEG_QUALITY, 70])
                if ok: self.preview, self.preview_ts = buf.tobytes(), time.time()
                self.last_ms = int((time.time() - t0) * 1000)
                self.proc_times.append(time.time())
                if self.status == "online": self.error = ""
            except Exception as e:                      # never let one bad frame kill the camera
                self.error = f"processing error: {e}"
            self.stop_evt.wait(max(0.0, period - (time.time() - t0)))

    def _finish(self, tr):
        try:
            res = self.on_vehicle(self, tr)
            if res:
                self.vehicles += 1
                self.last_vehicle = dict(plate=res["plate"], ts=res["ts"], status=res["status"], sighting_id=res.get("sighting_id"))
        except Exception as e:
            self.error = f"save error: {e}"

    @staticmethod
    def _small(img, max_w=960):
        h, w = img.shape[:2]
        return cv2.resize(img, (max_w, int(h * max_w / w))) if w > max_w else img

    # ------------------------------------------------------------------ health
    def health(self):
        now = time.time()
        fps = lambda q: round((len(q) - 1) / (q[-1] - q[0]), 1) if len(q) > 1 and q[-1] > q[0] and now - q[-1] < 3 else 0.0
        status = self.status
        if status == "online" and now - self.frame_ts > 5: status = "stalled"
        return dict(status=status, error=self.error, fps_in=fps(self.in_times), fps_processed=fps(self.proc_times),
                    width=self.width, height=self.height, last_frame_ts=self.frame_ts or None, ms_per_frame=self.last_ms,
                    connected_since=self.connected_since, reconnects=self.reconnects,
                    vehicles_since_start=self.vehicles, last_vehicle=self.last_vehicle, tracking=len(self.tracker.tracks))


class CameraManager:
    def __init__(self):
        self.workers, self.lock = {}, threading.Lock()
        self.read_plates = self.on_vehicle = self.annotate = None

    def start(self, cam):
        self.stop(cam["id"])
        w = CameraWorker(cam, self.read_plates, self.on_vehicle, self.annotate)
        with self.lock: self.workers[cam["id"]] = w
        w.start()

    def stop(self, cam_id):
        with self.lock: w = self.workers.pop(cam_id, None)
        if w: w.stop()

    def get(self, cam_id):
        return self.workers.get(cam_id)
