"""
Video file processing: sample frames -> read plates -> track each vehicle across frames -> vote on the text.

Why tracking + voting: a single frame can be blurry or at a bad angle. Reading the same plate on
many frames and taking the (confidence-weighted) majority is far more accurate than any one read.

The uploaded video is deleted as soon as processing finishes (only the results are kept).
"""
import os, threading, time, uuid
from collections import defaultdict
from pathlib import Path

import cv2

VIDEO_DIR = Path(os.getenv("ANPR_DATA_DIR", "data")) / "videos"
VIDEO_DIR.mkdir(parents=True, exist_ok=True)
MAX_JOBS_KEPT = 20


def _iou(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


def _text_sim(a, b):
    """1.0 = same text, 0 = completely different (edit distance based)."""
    if not a or not b: return 0.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return 1 - prev[-1] / max(len(a), len(b))


def _center_dist(a, b):
    return (((a[0] + a[2]) - (b[0] + b[2])) ** 2 + ((a[1] + a[3]) - (b[1] + b[3])) ** 2) ** 0.5 / 2


class Track:
    def __init__(self, tid, t, p, frame_idx):
        self.id = tid
        self.first_t = self.last_t = t
        self.box = p["box"]
        self.votes = defaultdict(float)       # text -> summed confidence
        self.reads = 0
        self.best = None                      # (score, plate dict, frame) for the winning photo
        self.misses = 0
        self.add(t, p, None)

    def add(self, t, p, frame):
        self.last_t = t; self.box = p["box"]; self.misses = 0; self.reads += 1; self.last_text = p["plate"]
        w = p["confidence"] * (1.3 if p["status"] == "OK" else 1.0) * (1.2 if p.get("valid") else 0.7)
        self.votes[p["plate"]] += w
        score = w * (p["box"][2] - p["box"][0])          # prefer confident AND large (close) reads for the photo
        if frame is not None and (self.best is None or score > self.best[0]):
            self.best = (score, p, frame)

    @property
    def text(self):
        return max(self.votes, key=self.votes.get)

    @property
    def agreement(self):
        tot = sum(self.votes.values())
        return self.votes[self.text] / tot if tot else 0


class VideoJob:
    def __init__(self, name, path, sample_fps, fast, camera, save):
        self.id = uuid.uuid4().hex[:12]
        self.name, self.path, self.sample_fps, self.fast = name, Path(path), sample_fps, fast
        self.camera, self.save = camera or name, save
        self.status, self.error = "queued", ""
        self.created = time.time(); self.started = self.finished = None
        self.fps = self.duration = 0.0; self.width = self.height = 0
        self.total_samples = self.done_samples = 0
        self.detections = []          # [{t, plates:[{box, text, track}]}]
        self.tracks = {}              # id -> Track
        self.results = []             # finished vehicles
        self.cancel = False
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ public view
    def summary(self, with_detections=False):
        with self.lock:
            el = (self.finished or time.time()) - self.started if self.started else 0
            prog = self.done_samples / self.total_samples if self.total_samples else 0
            eta = el / prog - el if 0 < prog < 1 else 0
            d = dict(id=self.id, name=self.name, camera=self.camera, status=self.status, error=self.error,
                     progress=round(prog, 4), done_samples=self.done_samples, total_samples=self.total_samples,
                     fps=self.fps, sample_fps=self.sample_fps, duration=self.duration, width=self.width, height=self.height,
                     fast=self.fast, created=self.created, elapsed=round(el, 1), eta=round(eta, 1),
                     vehicles=list(self.results), vehicle_count=len(self.results),
                     alert_count=sum(len(r.get("alerts", [])) for r in self.results))
            if with_detections:
                d["detections"] = list(self.detections)
            return d

    # ------------------------------------------------------------------ processing
    def run(self, read_plates, finalize):
        """read_plates(bgr, fast) -> list of plate dicts; finalize(job, track, t_wall) -> result dict for one vehicle."""
        self.status, self.started = "processing", time.time()
        cap = cv2.VideoCapture(str(self.path))
        try:
            if not cap.isOpened():
                raise RuntimeError("Could not open the video (unsupported format or codec)")
            self.fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            if self.fps > 240 or self.fps < 1: self.fps = 25.0
            n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            self.width, self.height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            self.duration = n_frames / self.fps if n_frames else 0
            step = max(1, round(self.fps / self.sample_fps))
            self.total_samples = max(1, n_frames // step) if n_frames else 1
            gap_limit = max(2, int(self.sample_fps * 1.5))         # vehicle gone after ~1.5 s without a read
            next_id, idx = 1, -1
            while not self.cancel:
                ok = cap.grab(); idx += 1
                if not ok: break
                if idx % step: continue
                ok, frame = cap.retrieve()
                if not ok: break
                t = idx / self.fps
                plates = read_plates(frame, self.fast)
                # --- match reads to active tracks
                active = [tr for tr in self.tracks.values() if tr.misses <= gap_limit]
                used, frame_dets = set(), []
                for p in sorted(plates, key=lambda p: -p["confidence"]):
                    best, best_score = None, 0
                    for tr in active:
                        if tr.id in used: continue
                        w = tr.box[2] - tr.box[0]
                        sim = max(_text_sim(tr.text, p["plate"]), _text_sim(tr.last_text, p["plate"]))
                        iou = _iou(tr.box, p["box"])
                        near = _center_dist(tr.box, p["box"]) < 2.5 * w
                        # same vehicle = similar text AND (overlapping / nearby), or almost identical text anywhere.
                        # Position alone is not enough: a different car can stop in the same spot.
                        if not ((sim >= 0.5 and (iou > 0.1 or near)) or sim >= 0.8): continue
                        score = iou + sim
                        if score > best_score: best, best_score = tr, score
                    if best is None:
                        best = Track(next_id, t, p, idx); next_id += 1
                        best.best = (0, p, frame)
                        self.tracks[best.id] = best
                    else:
                        best.add(t, p, frame)
                    used.add(best.id)
                    frame_dets.append(dict(box=p["box"], text=p["plate"], track=best.id, status=p["status"]))
                for tr in active:
                    if tr.id not in used: tr.misses += 1
                # --- close tracks that have left the scene
                for tr in list(self.tracks.values()):
                    if tr.misses > gap_limit:
                        self._close(tr, finalize)
                with self.lock:
                    if frame_dets: self.detections.append(dict(t=round(t, 3), plates=frame_dets))
                    self.done_samples += 1
                    if self.done_samples > self.total_samples: self.total_samples = self.done_samples
            for tr in list(self.tracks.values()):
                self._close(tr, finalize)
            self.status = "cancelled" if self.cancel else "done"
        except Exception as e:
            self.status, self.error = "error", str(e)
        finally:
            cap.release()
            self.finished = time.time()
            try: self.path.unlink()                     # privacy: never keep the uploaded video
            except OSError: pass

    def _close(self, tr, finalize):
        self.tracks.pop(tr.id, None)
        res = finalize(self, tr)
        if res:
            with self.lock:
                self.results.append(res)
                self.results.sort(key=lambda r: r["first_t"])


class JobManager:
    """Runs one video at a time in a background thread (the models are shared)."""
    def __init__(self):
        self.jobs, self.queue = {}, []
        self.cv = threading.Condition()
        threading.Thread(target=self._worker, daemon=True).start()
        self.read_plates = self.finalize = None

    def submit(self, job):
        with self.cv:
            self.jobs[job.id] = job; self.queue.append(job); self.cv.notify()
            old = sorted(self.jobs.values(), key=lambda j: j.created)
            for j in old[:-MAX_JOBS_KEPT]:
                if j.status in ("done", "error", "cancelled"): self.jobs.pop(j.id, None)
        return job

    def _worker(self):
        while True:
            with self.cv:
                while not self.queue: self.cv.wait()
                job = self.queue.pop(0)
            if job.cancel:
                job.status = "cancelled"; continue
            job.run(self.read_plates, self.finalize)
