"""
"Ask in plain English" over the sightings database.

Safety design: the language model NEVER writes SQL or code. It only fills in a small, fixed JSON
"query plan" (filters + intent). The plan is validated and executed by our own code, so a strange
question cannot read or change anything it shouldn't.

Engines:
  - Local LLM through Ollama (default model qwen2.5:3b) - data never leaves this computer
  - Built-in rule parser - always available, used when Ollama isn't running
"""
import datetime as dt, json, os, re, time
from collections import Counter, defaultdict

import requests

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")

STATES = {
    "AN": "andaman", "AP": "andhra pradesh", "AR": "arunachal", "AS": "assam", "BR": "bihar", "CH": "chandigarh",
    "CG": "chhattisgarh", "DD": "daman", "DL": "delhi", "DN": "dadra", "GA": "goa", "GJ": "gujarat",
    "HP": "himachal", "HR": "haryana", "JH": "jharkhand", "JK": "jammu", "KA": "karnataka", "KL": "kerala",
    "LA": "ladakh", "LD": "lakshadweep", "MH": "maharashtra", "ML": "meghalaya", "MN": "manipur",
    "MP": "madhya pradesh", "MZ": "mizoram", "NL": "nagaland", "OD": "odisha", "PB": "punjab", "PY": "puducherry",
    "RJ": "rajasthan", "SK": "sikkim", "TN": "tamil nadu", "TR": "tripura", "TS": "telangana", "UK": "uttarakhand",
    "UP": "uttar pradesh", "WB": "west bengal", "BH": "bharat",
}
INTENTS = ["list", "count", "top_vehicles", "by_hour", "by_state", "by_camera", "multi_camera"]
CATS = ["stolen", "wanted", "blacklist", "vip", "staff", "any"]

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": INTENTS},
        "plate_contains": {"type": ["string", "null"]},
        "states": {"type": "array", "items": {"type": "string"}},
        "cameras": {"type": "array", "items": {"type": "string"}},
        "sources": {"type": "array", "items": {"type": "string", "enum": ["upload", "live", "video"]}},
        "status": {"type": "array", "items": {"type": "string", "enum": ["OK", "CHECK", "REVIEWED"]}},
        "watchlist": {"type": "array", "items": {"type": "string", "enum": CATS}},
        "since_hours": {"type": ["number", "null"]},
        "start_date": {"type": ["string", "null"]},
        "end_date": {"type": ["string", "null"]},
        "hour_from": {"type": ["integer", "null"]},
        "hour_to": {"type": ["integer", "null"]},
        "min_count": {"type": ["integer", "null"]},
        "within_minutes": {"type": ["integer", "null"]},
        "limit": {"type": ["integer", "null"]},
    },
    "required": ["intent"],
}

EMPTY_PLAN = dict(intent="list", plate_contains=None, states=[], cameras=[], sources=[], status=[], watchlist=[],
                  since_hours=None, start_date=None, end_date=None, hour_from=None, hour_to=None,
                  min_count=None, within_minutes=None, limit=None)


# ================================================================== LLM engine
def _prompt(question, cameras):
    today = dt.date.today()
    return f"""You convert questions about a vehicle number-plate (ANPR) log into a JSON query plan.
Today is {today.isoformat()} ({today.strftime('%A')}). Known cameras: {', '.join(cameras) or 'none'}.
Indian state codes: {', '.join(f'{k}={v}' for k, v in STATES.items())}.

Fields (use null / [] when not mentioned):
- intent: list (show sightings) | count (how many) | top_vehicles (most frequent / repeat / seen N+ times)
  | by_hour (busiest hours, per hour) | by_state (per state) | by_camera (per camera)
  | multi_camera (vehicles seen at several cameras, e.g. "at both Gate 1 and Gate 2")
- plate_contains: part of a plate number the user typed, uppercase, no spaces (e.g. "MH12", "14BX")
- states: 2-letter state codes
- cameras: exact names from the known cameras list
- sources: upload (photos) | live (live camera) | video (video files)
- status: OK | CHECK (needs review / unconfirmed) | REVIEWED
- watchlist: stolen | wanted | blacklist | vip | staff | any (any watchlist vehicle)
- since_hours: relative window, e.g. last 24 hours = 24, last week = 168, today = hours since midnight
- start_date / end_date: YYYY-MM-DD for explicit dates (end inclusive)
- hour_from / hour_to: time-of-day filter 0-23 local time; night = 22 to 5; "after 10 pm" = 22 to 23
- min_count: for "seen more than N times" use N+1; "at least N times" use N
- within_minutes: for multi_camera, max minutes between the camera sightings
- limit: number of results if the user asks for "top N"
Return ONLY the JSON.

Question: {question}"""


def plan_with_llm(question, cameras, timeout=60):
    r = requests.post(f"{OLLAMA_URL}/api/chat", timeout=timeout, json={
        "model": OLLAMA_MODEL, "stream": False, "format": PLAN_SCHEMA,
        "options": {"temperature": 0},
        "messages": [{"role": "user", "content": _prompt(question, cameras)}],
    })
    r.raise_for_status()
    return json.loads(r.json()["message"]["content"])


def llm_status():
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=2); r.raise_for_status()
        models = [m["name"] for m in r.json().get("models", [])]
        ok = any(m == OLLAMA_MODEL or m.split(":")[0] == OLLAMA_MODEL.split(":")[0] for m in models)
        return {"available": ok, "running": True, "model": OLLAMA_MODEL, "installed": models, "url": OLLAMA_URL}
    except Exception:
        return {"available": False, "running": False, "model": OLLAMA_MODEL, "installed": [], "url": OLLAMA_URL}


# ================================================================== rule engine
WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _hour(h, ampm):
    h = int(h) % 12 if ampm else int(h)
    return h + 12 if ampm == "pm" else h


def plan_with_rules(question, cameras):
    q = question.strip(); ql = " " + q.lower() + " "
    for w, n in WORD_NUM.items(): ql = re.sub(rf"\b{w}\b", str(n), ql)
    p = dict(EMPTY_PLAN, states=[], cameras=[], sources=[], status=[], watchlist=[])

    # --- intent
    if re.search(r"\b(both|all of|each of)\b.*\b(and|,)\b", ql) or "multiple cameras" in ql or "different cameras" in ql or "more than one camera" in ql:
        p["intent"] = "multi_camera"
    elif re.search(r"how many|count|number of|total", ql):
        p["intent"] = "count"
    elif re.search(r"\b(top|most|frequent|repeat|regular|often)\b|more than \d+ times|at least \d+ times|\d+\+? times", ql):
        p["intent"] = "top_vehicles"
    elif re.search(r"per hour|by hour|busiest|peak|which hour|what time.*most|hourly", ql):
        p["intent"] = "by_hour"
    elif re.search(r"by state|per state|which states?|state.?wise", ql):
        p["intent"] = "by_state"
    elif re.search(r"by camera|per camera|which cameras?|camera.?wise", ql):
        p["intent"] = "by_camera"

    m = re.search(r"more than (\d+) times", ql) or re.search(r"(\d+)\+ times", ql)
    if m: p["min_count"] = int(m.group(1)) + (1 if "more than" in m.group(0) else 0)
    m = re.search(r"at least (\d+) times", ql)
    if m: p["min_count"] = int(m.group(1))
    m = re.search(r"\btop (\d+)", ql)
    if m: p["limit"] = int(m.group(1))
    m = re.search(r"within (\d+) ?(min|minute|minutes|hour|hours)", ql)
    if m: p["within_minutes"] = int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)

    # --- time window
    now = dt.datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if " today" in ql: p["since_hours"] = round((now - midnight).total_seconds() / 3600, 2)
    elif "yesterday" in ql:
        p["start_date"] = p["end_date"] = (midnight - dt.timedelta(days=1)).date().isoformat()
    elif "this week" in ql:
        p["since_hours"] = round((now - (midnight - dt.timedelta(days=now.weekday()))).total_seconds() / 3600, 2)
    elif "this month" in ql:
        p["since_hours"] = round((now - midnight.replace(day=1)).total_seconds() / 3600, 2)
    else:
        m = re.search(r"(?:last|past|previous) (\d+)? ?(hour|hours|day|days|week|weeks|month|months)", ql)
        if m:
            n = int(m.group(1) or 1); unit = m.group(2)
            p["since_hours"] = n * {"h": 1, "d": 24, "w": 168, "m": 720}[unit[0]]
    m = re.search(r"(\d{4}-\d{2}-\d{2})", ql)
    if m: p["start_date"] = p["end_date"] = m.group(1)

    # --- time of day
    if re.search(r"\b(at )?night\b|overnight|late hours", ql): p["hour_from"], p["hour_to"] = 22, 5
    elif "morning" in ql: p["hour_from"], p["hour_to"] = 6, 11
    elif "afternoon" in ql: p["hour_from"], p["hour_to"] = 12, 16
    elif "evening" in ql: p["hour_from"], p["hour_to"] = 17, 21
    m = re.search(r"between (\d{1,2})(?::\d\d)? ?(am|pm)? (?:and|-|to) (\d{1,2})(?::\d\d)? ?(am|pm)?", ql)
    if m:
        a2 = m.group(4); a1 = m.group(2) or a2
        p["hour_from"], p["hour_to"] = _hour(m.group(1), a1), (_hour(m.group(3), a2) - 1) % 24
    else:
        m = re.search(r"after (\d{1,2})(?::\d\d)? ?(am|pm)?", ql)
        if m: p["hour_from"], p["hour_to"] = _hour(m.group(1), m.group(2)), p["hour_to"] if p["hour_to"] is not None and p["hour_to"] < 12 else 23
        m = re.search(r"before (\d{1,2})(?::\d\d)? ?(am|pm)?", ql)
        if m: p["hour_from"], p["hour_to"] = (p["hour_from"] if p["hour_from"] is not None else 0), (_hour(m.group(1), m.group(2)) - 1) % 24

    # --- states (names anywhere, codes only when written in capitals)
    for code, name in STATES.items():
        if re.search(rf"\b{name}\b", ql) or re.search(rf"\b{code}\b(?!\d)", q):
            if code not in p["states"]: p["states"].append(code)

    # --- watchlist / status / source
    for c in ["stolen", "wanted", "blacklist", "vip", "staff"]:
        if re.search(rf"\b{c}\w*", ql): p["watchlist"].append(c)
    if not p["watchlist"] and re.search(r"watch ?list|flagged|suspicious", ql): p["watchlist"] = ["any"]
    if re.search(r"need(s|ing)? review|unconfirmed|not sure|uncertain|\bcheck\b", ql): p["status"].append("CHECK")
    if re.search(r"reviewed|corrected|confirmed", ql): p["status"].append("REVIEWED")
    if re.search(r"\bvideos?\b|footage|recording", ql): p["sources"].append("video")
    if re.search(r"\blive\b|camera feed|webcam", ql): p["sources"].append("live")
    if re.search(r"upload|photos?\b|images?\b", ql): p["sources"].append("upload")

    # --- cameras by name
    for cam in sorted(cameras, key=len, reverse=True):
        if cam in ("upload", "live", "video"): continue           # those are sources, handled above
        if cam and re.search(rf"\b{re.escape(cam.lower())}\b", ql): p["cameras"].append(cam)

    # --- plate fragment, e.g. "MH12", "14BX", "mh 12 ab"
    for tok in re.findall(r"\b[a-z]{1,3} ?\d{1,4}(?: ?[a-z]{1,3})?(?: ?\d{1,4})?\b|\b\d{1,2}[a-z]{1,3}\d{0,4}\b", ql):
        if " " in tok.strip() and tok.strip()[:2].upper() not in STATES: continue   # "on 10th", "at 5" are not plates
        t = re.sub(r"\s", "", tok).upper()
        if re.search(r"(AM|PM)$", t) or t[:-1].isdigit() or len(t) < 3: continue
        if re.fullmatch(r"\d+(ST|ND|RD|TH|MIN|MINS|H|HR|HRS|D|DAY|DAYS|W|WK|WKS)", t): continue   # 1st, 10min, 3d
        if not (re.search(r"[A-Z]", t) and re.search(r"\d", t)): continue
        if re.fullmatch(r"[A-Z]{2}", t[:2]) and t[:2] in STATES and len(t) <= 4 and t[:2] in p["states"]:
            p["states"].remove(t[:2])          # "MH12" is a plate prefix, not just a state
        p["plate_contains"] = t; break
    return p


# ================================================================== validation + execution
def sanitize(plan, cameras):
    p = dict(EMPTY_PLAN)
    for k in p:
        if k in plan and plan[k] not in ("", None): p[k] = plan[k]
    p["intent"] = p["intent"] if p["intent"] in INTENTS else "list"
    p["states"] = [s.upper() for s in (p["states"] or []) if isinstance(s, str) and s.upper() in STATES]
    camlc = {c.lower(): c for c in cameras}
    p["cameras"] = [camlc[c.lower()] for c in (p["cameras"] or []) if isinstance(c, str) and c.lower() in camlc]
    p["sources"] = [s for s in (p["sources"] or []) if s in ("upload", "live", "video")]
    p["status"] = [s for s in (p["status"] or []) if s in ("OK", "CHECK", "REVIEWED")]
    p["watchlist"] = [c for c in (p["watchlist"] or []) if c in CATS]
    if p["plate_contains"]:
        p["plate_contains"] = re.sub(r"[^A-Z0-9]", "", str(p["plate_contains"]).upper())[:12] or None
    for k, lo, hi in (("hour_from", 0, 23), ("hour_to", 0, 23), ("min_count", 1, 100000),
                      ("within_minutes", 1, 100000), ("limit", 1, 500)):
        try: p[k] = None if p[k] is None else max(lo, min(hi, int(p[k])))
        except (TypeError, ValueError): p[k] = None
    try: p["since_hours"] = None if p["since_hours"] is None else max(0.05, min(24 * 366, float(p["since_hours"])))
    except (TypeError, ValueError): p["since_hours"] = None
    for k in ("start_date", "end_date"):
        if p[k] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(p[k])): p[k] = None
    if p["hour_from"] is not None and p["hour_to"] is None: p["hour_to"] = 23
    if p["hour_to"] is not None and p["hour_from"] is None: p["hour_from"] = 0
    return p


def describe(p):
    """Human-readable version of the plan, so users can see how the question was understood."""
    parts = []
    if p["plate_contains"]: parts.append(f'plate contains "{p["plate_contains"]}"')
    if p["states"]: parts.append("state: " + ", ".join(p["states"]))
    if p["cameras"]: parts.append("camera: " + ", ".join(p["cameras"]))
    if p["sources"]: parts.append("source: " + ", ".join(p["sources"]))
    if p["status"]: parts.append("status: " + ", ".join(p["status"]))
    if p["watchlist"]: parts.append("watchlist: " + ", ".join(p["watchlist"]))
    if p["since_hours"]: parts.append(f'last {p["since_hours"]:g} h' if p["since_hours"] < 48 else f'last {p["since_hours"] / 24:.0f} days')
    if p["start_date"]: parts.append(f'from {p["start_date"]}')
    if p["end_date"]: parts.append(f'to {p["end_date"]}')
    if p["hour_from"] is not None: parts.append(f'between {p["hour_from"]:02d}:00 and {p["hour_to"]:02d}:59')
    if p["min_count"]: parts.append(f'seen ≥ {p["min_count"]} times')
    if p["within_minutes"]: parts.append(f'within {p["within_minutes"]} min')
    return parts


def _window(p):
    since = until = None
    if p["since_hours"]: since = time.time() - p["since_hours"] * 3600
    if p["start_date"]: since = max(since or 0, time.mktime(dt.date.fromisoformat(p["start_date"]).timetuple()))
    if p["end_date"]: until = time.mktime((dt.date.fromisoformat(p["end_date"]) + dt.timedelta(days=1)).timetuple())
    return since, until


def _hour_ok(ts, a, b):
    h = time.localtime(ts).tm_hour
    return a <= h <= b if a <= b else (h >= a or h <= b)      # wraps over midnight (22 -> 5)


def execute(p, load_rows):
    """load_rows(since, until) -> list of decrypted sighting dicts (newest first)."""
    since, until = _window(p)
    rows = load_rows(since, until)
    f = []
    for s in rows:
        if p["plate_contains"] and p["plate_contains"] not in s["plate"]: continue
        if p["states"] and s["state"] not in p["states"]: continue
        if p["cameras"] and (s["camera"] or s["source"]) not in p["cameras"]: continue
        if p["sources"] and s["source"] not in p["sources"]: continue
        if p["status"] and s["status"] not in p["status"]: continue
        if p["watchlist"]:
            w = s.get("watch")
            if not (w and w["active"] and ("any" in p["watchlist"] or w["category"] in p["watchlist"])): continue
        if p["hour_from"] is not None and not _hour_ok(s["ts"], p["hour_from"], p["hour_to"]): continue
        f.append(s)
    limit = p["limit"] or 100
    tm = lambda t: time.strftime("%d %b %Y %H:%M", time.localtime(t))
    cam = lambda s: s["camera"] or s["source"]
    res = dict(columns=[], rows=[], chart=None, total=len(f))

    if p["intent"] == "count":
        uniq = len({s["plate"] for s in f})
        res["answer"] = f"{len(f)} sighting(s) of {uniq} different vehicle(s)."
        res["columns"] = ["Time", "Plate", "State", "Camera", "Status"]
        res["rows"] = [[tm(s["ts"]), s["plate"], s["state"], cam(s), s["status"]] for s in f[:limit]]
    elif p["intent"] in ("top_vehicles",):
        g = defaultdict(list)
        for s in f: g[s["plate"]].append(s)
        items = [(pl, ss) for pl, ss in g.items() if len(ss) >= (p["min_count"] or 1)]
        items.sort(key=lambda x: -len(x[1]))
        res["columns"] = ["Plate", "Times seen", "First seen", "Last seen", "Cameras"]
        res["rows"] = [[pl, len(ss), tm(ss[-1]["ts"]), tm(ss[0]["ts"]), ", ".join(sorted({cam(s) for s in ss}))] for pl, ss in items[:limit]]
        res["total"] = len(items)
        res["answer"] = (f"{len(items)} vehicle(s) match" + (f", seen at least {p['min_count']} times" if p["min_count"] else "") +
                         (f". Most frequent: {items[0][0]} ({len(items[0][1])}×)." if items else "."))
    elif p["intent"] == "by_hour":
        c = Counter(time.localtime(s["ts"]).tm_hour for s in f)
        vals = [c.get(h, 0) for h in range(24)]
        res["chart"] = dict(labels=[f"{h:02d}:00" for h in range(24)], values=vals)
        res["columns"] = ["Hour", "Sightings"]; res["rows"] = [[f"{h:02d}:00", v] for h, v in enumerate(vals) if v]
        res["total"] = len(res["rows"])
        busiest = max(range(24), key=lambda h: vals[h]) if f else None
        res["answer"] = f"{len(f)} sighting(s). Busiest hour: {busiest:02d}:00–{busiest:02d}:59 ({vals[busiest]})." if f else "No sightings match."
    elif p["intent"] in ("by_state", "by_camera"):
        key = (lambda s: s["state"]) if p["intent"] == "by_state" else cam
        c = Counter(key(s) for s in f).most_common()
        label = "State" if p["intent"] == "by_state" else "Camera"
        res["columns"] = [label, "Sightings", "Vehicles"]
        res["rows"] = [[k, n, len({s["plate"] for s in f if key(s) == k})] for k, n in c]
        res["chart"] = dict(labels=[r[0] for r in res["rows"]], values=[r[1] for r in res["rows"]], horizontal=True)
        res["total"] = len(res["rows"])
        res["answer"] = f"{len(c)} {label.lower()}(s). Top: {c[0][0]} with {c[0][1]} sighting(s)." if c else "No sightings match."
    elif p["intent"] == "multi_camera":
        want = set(p["cameras"])
        g = defaultdict(list)
        for s in rows if want else f:                         # cameras are the condition here, not a filter
            if p["plate_contains"] and p["plate_contains"] not in s["plate"]: continue
            if p["states"] and s["state"] not in p["states"]: continue
            if p["hour_from"] is not None and not _hour_ok(s["ts"], p["hour_from"], p["hour_to"]): continue
            g[s["plate"]].append(s)
        out = []
        for pl, ss in g.items():
            cams = {cam(s) for s in ss}
            if want and not want <= cams: continue
            if not want and len(cams) < 2: continue
            if p["within_minutes"]:
                rel = sorted((s for s in ss if not want or cam(s) in want), key=lambda s: s["ts"])
                gaps = [b["ts"] - a["ts"] for a, b in zip(rel, rel[1:]) if cam(a) != cam(b)]
                if not gaps or min(gaps) > p["within_minutes"] * 60: continue
            path = " → ".join(f"{cam(s)} {time.strftime('%H:%M', time.localtime(s['ts']))}" for s in sorted(ss, key=lambda s: s["ts"])[:6])
            out.append([pl, len(cams), len(ss), path])
        out.sort(key=lambda r: (-r[1], -r[2]))
        res["columns"] = ["Plate", "Cameras", "Sightings", "Route"]; res["rows"] = out[:limit]; res["total"] = len(out)
        res["answer"] = f"{len(out)} vehicle(s) were seen at " + (" and ".join(sorted(want)) if want else "2 or more cameras") + \
                        (f" within {p['within_minutes']} min" if p["within_minutes"] else "") + "."
    else:
        res["columns"] = ["Time", "Plate", "State", "Camera", "Status", "Watchlist"]
        res["rows"] = [[tm(s["ts"]), s["plate"], s["state"], cam(s), s["status"],
                        (s["watch"]["category"] if s.get("watch") else "")] for s in f[:limit]]
        res["answer"] = f"Found {len(f)} sighting(s) of {len({s['plate'] for s in f})} vehicle(s)" + \
                        (f" — showing the latest {limit}." if len(f) > limit else ".")
    res["sighting_ids"] = [s["id"] for s in f[:limit]] if p["intent"] in ("list", "count") else []
    return res


def ask(question, cameras, load_rows, use_llm=True):
    engine, note = "rules", ""
    plan = None
    if use_llm:
        try:
            plan = plan_with_llm(question, cameras); engine = "llm"
        except Exception as e:
            note = "Local AI model not available — used the built-in parser." if isinstance(e, requests.ConnectionError) \
                   else f"Local AI model failed ({type(e).__name__}) — used the built-in parser."
    if plan is None:
        plan = plan_with_rules(question, cameras)
    p = sanitize(plan, cameras)
    res = execute(p, load_rows)
    res.update(question=question, plan=p, understood=describe(p), intent=p["intent"], engine=engine, note=note,
               model=OLLAMA_MODEL if engine == "llm" else None)
    return res
