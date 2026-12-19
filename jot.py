"""Jarvis's own reminders, notes and folders. All stored on this PC, so they work with or without the internet.

"remind me to call Ravi in 10 minutes", "remind me at 5 pm to post the reel", "set a timer for 5 minutes",
"take a note: book the DJ", "read my notes", "what are my reminders", "open my downloads folder".
Nothing here deletes files: notes and reminders only ever get added (reminders leave the list once spoken)."""
import datetime as dt, json, os, re, threading

HERE = os.path.dirname(os.path.abspath(__file__))
REMINDERS = os.path.join(HERE, "reminders.json")
NOTES = os.path.join(HERE, "notes.json")
HOME = os.path.expanduser("~")
FOLDERS = {
    "downloads": os.path.join(HOME, "Downloads"), "download": os.path.join(HOME, "Downloads"),
    "desktop": os.path.join(HOME, "OneDrive", "Desktop"), "documents": os.path.join(HOME, "OneDrive", "Documents"),
    "pictures": os.path.join(HOME, "OneDrive", "Pictures"), "photos": os.path.join(HOME, "OneDrive", "Pictures"),
    "videos": os.path.join(HOME, "Videos"), "music": os.path.join(HOME, "Music"),
    "raw videos": os.path.join(HOME, "OneDrive", "Desktop", "Agentic AI", "Raw Videos"),
    "posters": os.path.join(HOME, "OneDrive", "Desktop", "Agentic AI", "Raw Videos", "posters"),
    "poster": os.path.join(HOME, "OneDrive", "Desktop", "Agentic AI", "Raw Videos", "posters"),
    "jarvis": HERE, "github": os.path.join(HOME, "GitHub"), "video tools": os.path.join(HOME, "VideoTools"),
}
_lock = threading.Lock()
WORDNUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50}


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save(path, items):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def _num(s):
    s = s.lower()
    return float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else WORDNUM.get(s)


def _when(t, now):
    """Finds a time in the sentence. Returns (datetime, the text with the time taken out) or (None, t)."""
    m = re.search(r"\bin (half an hour|an hour and a half)\b", t, re.I)
    if m:
        return now + dt.timedelta(minutes=30 if m.group(1).startswith("half") else 90), t.replace(m.group(0), " ")
    m = re.search(r"\b(?:in|for|after) (\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|forty-five|fifty)"
                  r"\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", t, re.I)
    if m:
        n, unit = _num(m.group(1)), m.group(2).lower()
        secs = n * (1 if unit.startswith("s") else 3600 if unit.startswith("h") else 60)
        return now + dt.timedelta(seconds=secs), t.replace(m.group(0), " ")
    m = re.search(r"\b(tomorrow )?(?:at|by) (\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?( tomorrow)?\b", t, re.I)
    if m:
        h, mi, ap = int(m.group(2)), int(m.group(3) or 0), (m.group(4) or "").replace(".", "").lower()
        if h > 23 or mi > 59:
            return None, t
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        when = now.replace(hour=h, minute=mi, second=0, microsecond=0)
        if m.group(1) or m.group(5):
            when += dt.timedelta(days=1)
        elif when <= now:
            # "at 5" with no am/pm: the next 5 o'clock that's still ahead
            when += dt.timedelta(hours=12) if not ap and h < 12 and when + dt.timedelta(hours=12) > now else dt.timedelta(days=1)
        return when, t.replace(m.group(0), " ")
    return None, t


def _tidy(s):
    s = re.sub(r"\s+", " ", s).strip(" .,!?:;")
    s = re.sub(r"^(to|that|about|of)\s+", "", s, flags=re.I)
    return s


def parse(text):
    """('remind'|'timer'|'note'|'notes'|'reminders'|'folder', detail) or None."""
    t = re.sub(r"^\W*(hey\s+)?(jarvis|jarvi|jervis|javis)\W*", "", text.strip(), flags=re.I)
    low = t.lower().strip(" .!?")
    if re.fullmatch(r"(what are |read |tell me |show )?(me )?(all )?my reminders( for today)?|any reminders|do i have any reminders", low):
        return "reminders", None
    if re.fullmatch(r"(what are |read |tell me |show )(me )?(all )?my notes|read (back )?(the |my )?(last )?notes?|what did i (note|write) down", low):
        return "notes", None
    m = re.fullmatch(r"(?:set |start )?(?:a )?timer (?:for )?(.+)", low)
    if m:
        when, _ = _when("for " + m.group(1).replace("for ", ""), dt.datetime.now())
        return ("timer", when) if when else None
    m = re.match(r"(?:please )?remind me\b(.*)", t.strip(" .!?"), re.I)
    if m:
        when, rest = _when(m.group(1), dt.datetime.now())
        what = _tidy(rest)
        return ("remind", (when, what or "your reminder")) if when else ("remind", (None, what))
    m = re.match(r"(?:please )?(?:take|make|write|add) (?:a |down a )?note(?: that| saying| to say)?[:,]?\s*(.+)|"
                 r"(?:please )?(?:note down|note that|write down|jot down|remember that)[:,]?\s*(.+)", t, re.I)
    if m:
        what = _tidy(m.group(1) or m.group(2) or "")
        return ("note", what) if len(what) > 1 else None
    m = re.fullmatch(r"(?:open|show|go to|bring up) (?:me )?(?:the |my )?([a-z ]+?)(?: folder)?", low)
    if m and m.group(1).strip() in FOLDERS and ("folder" in low or m.group(1).strip() not in ("jarvis", "github", "music", "videos", "photos", "pictures")):
        return "folder", m.group(1).strip()
    return None


def _say_time(when, now=None):
    now = now or dt.datetime.now()
    secs = (when - now).total_seconds()
    if secs < 90:
        return f"in {max(1, round(secs))} seconds"
    if secs < 3600 * 2:
        return f"in {round(secs / 60)} minutes"
    day = "tomorrow " if when.date() != now.date() else ""
    return day + "at " + when.strftime("%I:%M %p").lstrip("0").replace(":00", "")


def run(kind, detail):
    """Does it and returns what Jarvis should say."""
    now = dt.datetime.now()
    if kind in ("remind", "timer"):
        when, what = (detail, "your timer is done") if kind == "timer" else detail
        if when is None:
            return "When should I remind you? Say it again with a time, like in 10 minutes, or at 5 pm."
        with _lock:
            items = _load(REMINDERS); items.append({"when": when.isoformat(timespec="seconds"), "text": what, "made": now.isoformat(timespec="seconds")})
            _save(REMINDERS, items)
        return f"Timer set, {_say_time(when, now)}." if kind == "timer" else f"Okay, I'll remind you {_say_time(when, now)}."
    if kind == "reminders":
        items = sorted(_load(REMINDERS), key=lambda r: r["when"])
        if not items:
            return "You don't have any reminders."
        parts = [f"{r['text']}, {_say_time(dt.datetime.fromisoformat(r['when']), now)}" for r in items[:4]]
        more = f" And {len(items) - 4} more." if len(items) > 4 else ""
        return f"You have {len(items)} reminder{'s' if len(items) > 1 else ''}. " + ". ".join(parts) + "." + more
    if kind == "note":
        with _lock:
            items = _load(NOTES); items.append({"when": now.isoformat(timespec="seconds"), "text": detail}); _save(NOTES, items)
        return "Noted."
    if kind == "notes":
        items = _load(NOTES)
        if not items:
            return "You don't have any notes yet."
        last = items[-5:]
        return f"Your last {len(last)} note{'s' if len(last) > 1 else ''}: " + ". ".join(n["text"] for n in last) + "."
    if kind == "folder":
        path = FOLDERS[detail]
        if not os.path.isdir(path):
            return f"I can't find your {detail} folder."
        os.startfile(path); return ""
    return ""


def due():
    """Takes out and returns the reminders whose time has come."""
    now = dt.datetime.now()
    with _lock:
        items = _load(REMINDERS)
        ready = [r for r in items if dt.datetime.fromisoformat(r["when"]) <= now]
        if ready:
            _save(REMINDERS, [r for r in items if r not in ready])
    return ready


# ---- the shared journal: what happened online and offline, so both sides of Jarvis know what's going on
JOURNAL = os.path.join(HERE, "journal.jsonl")


def log(side, who, text):
    """side: 'online' (on a Claude call) or 'offline'; who: 'Karthik', 'Jarvis' or 'event'."""
    if not text:
        return
    line = json.dumps({"t": dt.datetime.now().isoformat(timespec="seconds"), "side": side, "who": who, "text": text[:400]}, ensure_ascii=False)
    with _lock:
        with open(JOURNAL, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def recent(n=14, hours=12):
    """The last few journal lines from the past hours, as plain text for the offline brain."""
    try:
        with open(JOURNAL, encoding="utf-8") as f:
            lines = f.readlines()[-200:]
    except OSError:
        return ""
    cut = dt.datetime.now() - dt.timedelta(hours=hours)
    out = []
    for l in lines:
        try:
            e = json.loads(l)
        except ValueError:
            continue
        if dt.datetime.fromisoformat(e["t"]) >= cut:
            out.append(f"[{e['t'][11:16]} {e['side']}] {e['who']}: {e['text']}")
    return "\n".join(out[-n:])


def context():
    """Notes, upcoming reminders and recent journal, for the offline brain's instructions."""
    parts = []
    notes = _load(NOTES)[-6:]
    if notes:
        parts.append("Karthik's notes: " + "; ".join(n["text"] for n in notes))
    rem = sorted(_load(REMINDERS), key=lambda r: r["when"])[:5]
    if rem:
        parts.append("Upcoming reminders: " + "; ".join(f"{r['text']} ({_say_time(dt.datetime.fromisoformat(r['when']))})" for r in rem))
    j = recent()
    if j:
        parts.append("What happened recently (online = on a call with Claude, offline = with you):\n" + j)
    return "\n\n".join(parts)
