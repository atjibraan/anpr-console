"""ANPR engine: 3 models.
  1. Plate detector  : fast-alpr yolo-v9-s-608 (pretrained)  -> finds plate boxes
  2. OCR engine A    : your YOLO11s character model (best.pt) -> reads characters
  3. OCR engine B    : fast-plate-ocr cct-xs-v2-global (pretrained) -> reads whole plate
"""
import os
from fast_alpr import ALPR
from ultralytics import YOLO
from PIL import Image, ImageEnhance, ImageDraw, ImageFont
from collections import Counter, defaultdict
import numpy as np, cv2, re
from pathlib import Path

# ---------- models ----------
alpr = ALPR(detector_model='yolo-v9-s-608-license-plate-end2end',   # pretrained plate detector (finds the plates)
            detector_conf_thresh=0.3,
            ocr_model='cct-xs-v2-global-model')                      # OCR engine B: pretrained global plate OCR
char_model = YOLO(os.getenv('CHAR_MODEL', 'models/best.pt'))   # OCR engine A: your Indian char model
FLAG_CONF = 0.75
SMALL_PLATE_PX = int(os.getenv('SMALL_PLATE_PX', 110))   # plates narrower than this (in the original photo) count as distant
SMALL_TRUST_CONF = 0.90                                   # distant plates: pretrained OCR alone is trusted above this

# ---------- Indian plate format ----------
STATES = ['AN','AP','AR','AS','BR','CH','CG','DD','DL','DN','GA','GJ','HP','HR','JH','JK','KA','KL','LA','LD',
          'MH','ML','MN','MP','MZ','NL','OD','OR','PB','PY','RJ','SK','TN','TR','TS','UK','UP','WB']
VALID = re.compile(r'^([A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{1,2})$')
CONFUSE  = {'W':'M','N':'M','V':'Y','U':'J','0':'O','1':'I','2':'Z','4':'A','5':'S','6':'G','7':'T','8':'B'}
TO_DIGIT = {'O':'0','D':'0','Q':'0','I':'1','L':'1','Z':'2','A':'4','S':'5','G':'6','T':'7','B':'8'}

def clean_plate(t):
    t = re.sub(r'[^A-Z0-9]', '', t.upper())
    if len(t) < 6 or re.match(r'^\d{2}BH', t): return t
    t = list(t)
    s = ''.join(c if c.isalpha() and c not in 'IOQVWX' else CONFUSE.get(c, c) for c in t[:2])
    if s not in STATES:
        for i in (0, 1):
            c = s[:i] + CONFUSE.get(s[i], s[i]) + s[i+1:]
            if c in STATES: s = c; break
    t[0], t[1] = s[0], s[1]
    t[2] = TO_DIGIT.get(t[2], t[2])
    if s != 'DL' and len(t) >= 9: t[3] = TO_DIGIT.get(t[3], t[3])
    for i in range(len(t)-4, len(t)): t[i] = TO_DIGIT.get(t[i], t[i])
    return ''.join(t)

def is_valid(t): return bool(VALID.match(t)) and (t[:2] in STATES or 'BH' in t[2:4])

# ---------- OCR engine A: your YOLO character model (multi-view voting) ----------
def group_plates(xyxy):
    n = len(xyxy); c = np.c_[(xyxy[:,0]+xyxy[:,2])/2, (xyxy[:,1]+xyxy[:,3])/2]
    hs = xyxy[:,3]-xyxy[:,1]; parent = list(range(n))
    def find(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for i in range(n):
        for j in range(i+1, n):
            if min(hs[i], hs[j]) / max(hs[i], hs[j]) < 0.65: continue
            if np.linalg.norm(c[i]-c[j]) < 1.4*max(hs[i], hs[j]): parent[find(i)] = find(j)
    g = {}
    for i in range(n): g.setdefault(find(i), []).append(i)
    return list(g.values())

def order_chars(xyxy, labels, confs):
    items = sorted(zip(xyxy, labels, confs), key=lambda t: (t[0][1]+t[0][3])/2)
    med_h = np.median([b[3]-b[1] for b, _, _ in items]); rows = []
    for it in items:
        cy = (it[0][1]+it[0][3])/2
        if rows and abs(cy-rows[-1][0]) < 0.5*med_h: rows[-1][1].append(it)
        else: rows.append([cy, [it]])
    return [(l, p) for _, r in rows for _, l, p in sorted(r, key=lambda t: t[0][0])]

def vote(readings):
    readings = [r for r in readings if len(r) >= 4]
    if not readings: return []
    L = Counter(len(r) for r in readings).most_common(1)[0][0]
    same = [r for r in readings if len(r) == L]; out = []
    for i in range(L):
        sc = defaultdict(float)
        for r in same: sc[r[i][0]] += r[i][1]
        ch = max(sc, key=sc.get); out.append((ch, sc[ch] / len(same)))
    return out

def ocr_yolo(crop_rgb):
    """Read characters with your YOLO model.
    The model was trained on full street photos where plates are small, so instead of
    stretching the plate to fill the image we paste it onto a grey 640x640 canvas
    at several sizes (similar to how plates looked in training) and vote."""
    pil = Image.fromarray(crop_rgb); readings = []
    for target_w in (220, 320, 440, 600):                       # plate width on the canvas
        s = target_w / max(pil.width, 1)
        p = pil.resize((max(1, int(pil.width*s)), max(1, int(pil.height*s))), Image.LANCZOS)
        if p.height > 600:                                       # very tall (2-row) plates
            k = 600 / p.height; p = p.resize((max(1, int(p.width*k)), 600), Image.LANCZOS)
        canvas = Image.new('RGB', (640, 640), (114, 114, 114))
        canvas.paste(p, ((640 - p.width)//2, (640 - p.height)//2))
        for img in (canvas, ImageEnhance.Contrast(canvas).enhance(1.5)):
            r = char_model.predict(img, imgsz=640, conf=0.2, agnostic_nms=True, verbose=False)[0]
            if len(r.boxes) == 0: continue
            bx = r.boxes.xyxy.cpu().numpy(); lb = np.array([char_model.names[int(c)] for c in r.boxes.cls])
            cf = r.boxes.conf.cpu().numpy(); keep = max(group_plates(bx), key=len)
            readings.append(order_chars(bx[keep], list(lb[keep]), cf[keep]))
    chars = vote(readings)
    return ''.join(c for c, _ in chars), [float(p) for _, p in chars]

# ---------- OCR engine B: pretrained global plate OCR ----------
def ocr_global(crop_bgr):
    r = alpr.ocr.predict(crop_bgr)
    if r is None: return '', []
    conf = r.confidence if isinstance(r.confidence, list) else [r.confidence]
    text = r.text.replace('_', '')
    return text, conf[:len(text)]

# ---------- combine ----------
def choose(cands):
    """cands: [(engine, raw_text, confs)]. Prefer agreement, then valid Indian format, then confidence."""
    scored = []
    for eng, raw, confs in cands:
        if len(raw) < 4:
            scored.append(dict(engine=eng, raw=raw, text=raw, conf=0.0, min_conf=0.0, valid=False, usable=False)); continue
        t = clean_plate(raw); m = float(np.mean(confs)) if confs else 0.0
        scored.append(dict(engine=eng, raw=raw, text=t, conf=m, min_conf=min(confs) if confs else 0.0, valid=is_valid(t), usable=True))
    usable = [s for s in scored if s['usable']]
    if not usable: return None
    texts = [s['text'] for s in usable]
    agree = len(usable) > 1 and len(set(texts)) == 1
    best = max(usable, key=lambda s: (s['valid'], s['conf']))
    status = 'OK' if agree else 'CHECK'                      # strict: OK only when both readers give the same text
    best.update(status=status, agree=agree, all=scored)
    return best

# ---------- main ----------
def read_plates(bgr, fast=False):
    """bgr: OpenCV image. fast=True skips your YOLO reader (global OCR only) for live video.
    Returns list of plate dicts (JSON-safe)."""
    H, W = bgr.shape[:2]; plates = []
    for det in alpr.detector.predict(bgr):                                   # MODEL 1: plate detector
        b = det.bounding_box; pw, ph = b.x2-b.x1, b.y2-b.y1
        x0, y0 = max(0, int(b.x1 - 0.05*pw)), max(0, int(b.y1 - 0.1*ph))
        x1, y1 = min(W, int(b.x2 + 0.05*pw)), min(H, int(b.y2 + 0.1*ph))
        crop_bgr = bgr[y0:y1, x0:x1]
        if crop_bgr.size == 0: continue
        if crop_bgr.shape[1] < 320:
            s = 320 / crop_bgr.shape[1]
            crop_bgr = cv2.resize(crop_bgr, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
        ta, ca = ('', []) if fast else ocr_yolo(cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB))   # MODEL 2: your char model
        tb, cb = ocr_global(crop_bgr)                                        # MODEL 3: global OCR
        small = (b.x2 - b.x1) < SMALL_PLATE_PX                   # distant car -> your char model is unreliable
        cands = [('global_ocr', tb, cb)] if fast else [('yolo_chars', ta, ca), ('global_ocr', tb, cb)]
        best = choose(cands)
        if best is None: continue
        if fast or small:
            # distant / fast mode: the pretrained OCR is the reliable reader here.
            # Use its text when it is a valid plate, and mark OK when it is very confident
            # (or when both readers agree anyway).
            g = next((s for s in best['all'] if s['engine'] == 'global_ocr' and s.get('usable')), None)
            if g and (g['valid'] or not best['valid']):
                agree = best.get('agree', False)
                best = dict(best)                                   # copy: keep the per-reader readings untouched
                best.update({k: g[k] for k in ('engine', 'raw', 'text', 'conf', 'min_conf', 'valid')})
                best['status'] = 'OK' if (agree or (g['valid'] and g['min_conf'] >= SMALL_TRUST_CONF)) else 'CHECK'
        best['small'] = bool(small)
        plates.append(dict(
            text=best['text'], status=best['status'], engine=best['engine'], distant=best['small'],
            confidence=round(best['conf'], 3), plate_det_conf=round(float(det.confidence), 3),
            box=[int(b.x1), int(b.y1), int(b.x2), int(b.y2)],
            readings=[dict(engine=x['engine'], raw=x['raw'], cleaned=x['text'],
                           confidence=round(x['conf'], 3), valid_format=x['valid']) for x in best['all']]))
    return plates

def annotate(bgr, plates):
    """Returns annotated BGR image with plate boxes + text."""
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    im = Image.fromarray(rgb); d = ImageDraw.Draw(im); lw = max(3, im.width // 300)
    try:    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', max(18, im.width // 45))
    except: font = ImageFont.load_default()
    for p in plates:
        x0, y0, x1, y1 = p['box']; color = (0, 200, 0) if p['status'] == 'OK' else (255, 140, 0)
        d.rectangle([x0, y0, x1, y1], outline=color, width=lw)
        label = p['text'] + ('' if p['status'] == 'OK' else ' ?')
        tb = d.textbbox((0, 0), label, font=font); tw, th = tb[2]-tb[0], tb[3]-tb[1]
        ty = y0 - th - 2*lw if y0 - th - 2*lw > 0 else y1 + lw
        d.rectangle([x0, ty, x0 + tw + 2*lw, ty + th + 2*lw], fill=color)
        d.text((x0 + lw, ty), label, fill=(255, 255, 255), font=font)
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
