"""Jarvis's screen agent: clicks things on screen by name, like a voice-driven pointer.

  "click Save", "press Sign in", "double click Recycle Bin", "right click the file"
      Jarvis finds it in the window you are using (Windows UI Automation, screen_agent.ps1),
      shows a glowing lens on it for a moment, then clicks.
  "show numbers"      every clickable thing in the window gets a number badge
  "click 7"           clicks badge 7 (also after "I see three of those, which number?")
  "hide numbers"

The lens is the safety catch: while it is up, move the mouse, press Esc or say "stop" and nothing is clicked.
It never looks into or clicks on the Claude app, so approvals there always stay with you. It only clicks:
it never types, closes or deletes anything by itself.
"""
import ctypes, ctypes.wintypes as wt, difflib, json, logging, os, queue, re, subprocess, threading, time
import tkinter as tk
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
import hud

HERE = os.path.dirname(os.path.abspath(__file__))
LENS_TIME = 1.2        # seconds the lens shows the target before clicking (move the mouse or press Esc to cancel)
LABELS_FOR = 45        # seconds the number badges stay up
MAX_LABELS = 99
WEAK = {"pane", "text", "image", "custom", "group"}   # reported by apps that don't label their buttons as buttons
CYAN, GOLD = (56, 225, 255), (255, 190, 60)

user32 = ctypes.windll.user32
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x20, 0x80, 0x08000000

# ---- understanding what was said
VERB = r"(click|tap|press|hit|select|choose|push)"
KEYS = {"enter", "escape", "space", "spacebar", "backspace", "delete", "tab", "all", "everything", "it", "here",
        "there", "that", "this", "mouse", "the mouse", "button", "play", "pause"}
SHOW = re.compile(r"(show|give me|put up|turn on|bring up)( me)?( the)? (numbers|labels|tags|badges)( on( the)? screen)?|"
                  r"number (the|my) screen|what can i click( on)?( here)?")
HIDE = re.compile(r"(hide|clear|remove|turn off|close|get rid of)( the)? (numbers|labels|tags|badges)|(numbers|labels) off")
CANCEL = re.compile(r"\W*(stop|cancel|wait|no|don't|leave it)( it| that)?\W*", re.I)
ONES = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
        "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
        "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}


def number(s):
    """7 from "7", "number 7", "no. 7", "seven", "twenty one"; else None."""
    s = re.sub(r"^(number|no\.?|#)\s*", "", s.strip()).replace("-", " ")
    if re.fullmatch(r"\d{1,3}", s):
        return int(s)
    w = s.split()
    if len(w) == 1 and w[0] in ONES:
        return ONES[w[0]]
    if len(w) == 1 and w[0] in TENS:
        return TENS[w[0]]
    if len(w) == 2 and w[0] in TENS and w[1] in ONES and ONES[w[1]] < 10:
        return TENS[w[0]] + ONES[w[1]]
    return None


def parse(text):
    """('scr', what, value, kind) for a screen command, else None.
    what: 'find' (value = the name said), 'num' (value = badge number), 'show', 'hide'. kind: click, dclick, rclick."""
    t = re.sub(r"^\W*(hey\s+)?(jarvis|jarvi|jervis|javis)\W*", "", text.strip(), flags=re.I)
    t = re.sub(r"\b(please|for me|now|can you|could you|would you)\b", " ", t.lower())
    t = re.sub(r"\s+", " ", t).strip(" .!?,")
    if SHOW.fullmatch(t):
        return "scr", "show", None, None
    if HIDE.fullmatch(t):
        return "scr", "hide", None, None
    m = re.fullmatch(r"(?:(double|right)[ -]?)?" + VERB + r"(?: on| at)?(?: the| that| this)? (.+)", t)
    if not m:
        return None
    kind = {"double": "dclick", "right": "rclick"}.get(m.group(1), "click")
    what = re.sub(r"\s+(button|link|tab|icon|option|menu item|item|check ?box|box|field)$", "", m.group(3).strip())
    n = number(what)
    if n:
        return "scr", "num", n, kind
    if what in KEYS or len(what) < 2 or len(what.split()) > 6:
        return None                          # "press enter", "click it": not a thing on screen
    return "scr", "find", what, kind


def _norm(s):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s.lower())).strip()


def score(want, name):
    """How well a spoken name fits an on-screen name, 0..1. Tolerates small mishearings."""
    w, n = _norm(want), _norm(name)
    if not n or not w:
        return 0.0
    if n == w:
        return 1.0
    words = n.split()
    if all(x in words for x in w.split()):
        return max(0.7, 0.92 - 0.03 * (len(words) - len(w.split())))
    if n.startswith(w) or w in n:
        return max(0.6, 0.8 - 0.02 * (len(n) - len(w)))
    r = difflib.SequenceMatcher(None, w, n).ratio()
    # A misheard word against one word of a longer label ("sine in" vs "Sign in to your account")
    part = max((difflib.SequenceMatcher(None, w, " ".join(words[i:i + len(w.split())])).ratio()
                for i in range(max(1, len(words) - len(w.split()) + 1))), default=0)
    return max(r, part * 0.85) * 0.85


def best(want, items):
    """The items that fit best: one, or a few equally good ones to choose from by number."""
    rank = {"button": 0.02, "splitbutton": 0.02, "menuitem": 0.02, "menubaritem": 0.02, "hyperlink": 0.015, "tabitem": 0.015,
            "pane": -0.03, "text": -0.03, "image": -0.03, "custom": -0.03, "group": -0.04}
    scored = sorted(((score(want, i["n"]) + rank.get(i["t"], 0), i) for i in items), key=lambda p: -p[0])
    scored = [(s, i) for s, i in scored if s >= 0.62]
    if not scored:
        return []
    top = scored[0][0]
    same, seen = [], set()
    for s, i in scored:
        c = (i["r"][0] + i["r"][2] // 2, i["r"][1] + i["r"][3] // 2)
        if s >= top - 0.015 and not any(abs(c[0] - a) < 8 and abs(c[1] - b) < 8 for a, b in seen):
            same.append(i); seen.add(c)       # a button and its label at one spot count as one
    return same[:9]


# ---- seeing and clicking (screen_agent.ps1)
class Eyes:
    def __init__(self):
        self.lock, self.p = threading.Lock(), None

    def ask(self, cmd):
        cmd = re.sub(r"[\r\n]+", " ", cmd)       # one command per line: a name can never smuggle in a second one
        with self.lock:
            for _ in range(2):
                try:
                    if self.p is None or self.p.poll() is not None:
                        self.p = subprocess.Popen(
                            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", os.path.join(HERE, "screen_agent.ps1")],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                            encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
                    self.p.stdin.write(cmd + "\n"); self.p.stdin.flush()
                    return json.loads(self.p.stdout.readline(), strict=False)   # titles can hold control characters
                except (OSError, ValueError) as e:
                    err = e; self.p = None
            return {"ok": False, "error": f"screen helper stopped: {err}"}


# ---- the overlays: click-through windows that float over everything
def _font(px, cache={}):
    px = max(8, int(px))
    if px not in cache:
        cache[px] = ImageFont.truetype(hud.FONT, px)
    return cache[px]


def _bgra(light, shade=None):
    """Light-on-black RGB (+ an optional dark backing mask) -> premultiplied BGRA for the layered window."""
    img = np.asarray(light)
    out = np.empty(img.shape[:2] + (4,), np.uint8)
    out[..., 0], out[..., 1], out[..., 2] = img[..., 2], img[..., 1], img[..., 0]
    a = img.max(axis=2)
    out[..., 3] = a if shade is None else np.maximum(a, np.asarray(shade))
    return out


class Overlay:
    """One click-through, never-focused, always-on-top window showing premultiplied frames."""
    def __init__(self, root):
        self.w = tk.Toplevel(root)
        self.w.overrideredirect(True); self.w.attributes("-topmost", True); self.w.geometry("1x1+-50+-50")
        self.layer = hud.Layered(self.w)
        h = self.layer.hwnd
        user32.SetWindowLongW(h, -20, user32.GetWindowLongW(h, -20) | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)

    def show(self, bgra, x, y):
        return self.layer.show(bgra, int(x), int(y))

    def close(self):
        try:
            self.w.destroy()
        except Exception:
            pass


def lens_frame(w, h, label, progress, t, colour=CYAN):
    """A glowing frame round the target, a label under it and a bar that fills until the click."""
    pad, bar = 14, 30
    W, H = int(w + 2 * pad), int(h + 2 * pad + bar)
    light = Image.new("RGB", (W, H)); d = ImageDraw.Draw(light)
    shade = Image.new("L", (W, H)); sd = ImageDraw.Draw(shade)
    pulse = 0.65 + 0.35 * np.sin(t * 9)
    col = tuple(int(c * pulse) for c in colour)
    grow = int(6 * (1 - min(1.0, progress * 3)))        # it closes in on the target as it appears
    d.rounded_rectangle((pad - 6 - grow, pad - 6 - grow, W - pad + 5 + grow, pad + h + 5 + grow), radius=9, outline=col, width=3)
    # corner brackets, the Jarvis look
    L = max(8, min(22, int(min(w, h) / 2)))
    for x0, y0, dx, dy in ((pad - 10, pad - 10, 1, 1), (W - pad + 9, pad - 10, -1, 1),
                           (pad - 10, pad + h + 9, 1, -1), (W - pad + 9, pad + h + 9, -1, -1)):
        d.line((x0, y0, x0 + dx * L, y0), fill=colour, width=3); d.line((x0, y0, x0, y0 + dy * L), fill=colour, width=3)
    glow = light.filter(ImageFilter.GaussianBlur(5))
    light = ImageChops.add(ImageChops.add(light, glow), glow)
    d = ImageDraw.Draw(light)
    # label pill with a countdown bar
    f = _font(14)
    text = label if d.textlength(label, font=f) < W - 20 else label[:max(4, int((W - 30) / 8))] + "..."
    tw = d.textlength(text, font=f) + 20
    x0 = max(0, (W - tw) / 2); y0 = H - bar + 4
    sd.rounded_rectangle((x0, y0, x0 + tw, y0 + 22), radius=8, fill=200)
    d.rounded_rectangle((x0, y0, x0 + tw, y0 + 22), radius=8, outline=tuple(int(c * 0.6) for c in colour), width=1)
    d.text((x0 + tw / 2, y0 + 10), text, font=f, fill=(235, 250, 255), anchor="mm")
    d.line((x0 + 6, y0 + 19, x0 + 6 + (tw - 12) * min(1.0, progress), y0 + 19), fill=colour, width=2)
    return _bgra(light, shade), pad, W, H


def labels_frame(W, H, badges):
    """Number badges (logical x, y, number) on a transparent full-screen frame."""
    light = Image.new("RGB", (W, H)); d = ImageDraw.Draw(light)
    shade = Image.new("L", (W, H)); sd = ImageDraw.Draw(shade)
    f = _font(12)
    for x, y, n in badges:
        s = str(n); bw = d.textlength(s, font=f) + 10
        box = (x, y, x + bw, y + 17)
        sd.rounded_rectangle(box, radius=5, fill=225)
        d.rounded_rectangle(box, radius=5, fill=(4, 40, 52), outline=GOLD, width=1)
        d.text((x + bw / 2, y + 8.5), s, font=f, fill=(255, 236, 190), anchor="mm")
    return _bgra(light, shade)


# ---- the agent
class Agent:
    def __init__(self, root):
        self.root, self.eyes = root, Eyes()
        self.jobs = queue.Queue()
        self.badges, self.badges_until, self.badge_win = None, 0.0, None
        self.lens = None                      # (overlay, x, y, w, h, label, started) while a lens is up
        self.cancelled = threading.Event()
        self.scale, self.origin = 1.0, (0, 0, 0, 0)
        root.after(30, self._pump)

    # main (Tk) thread
    def _pump(self):
        try:
            while True:
                fn, done, box = self.jobs.get_nowait()
                try:
                    box["r"] = fn()
                except Exception:
                    logging.exception("screen overlay")
                done.set()
        except queue.Empty:
            pass
        try:
            if self.lens:
                ov, x, y, w, h, label, began = self.lens
                frame, pad, W, H = lens_frame(w, h, label, (time.time() - began) / LENS_TIME, time.time())
                ov.show(frame, x - pad, y - pad)
            if self.badge_win and time.time() > self.badges_until:
                self._hide_badges()
        except Exception:
            logging.exception("screen overlay frame"); self.lens = None
        self.root.after(33, self._pump)

    def _on_main(self, fn):
        done, box = threading.Event(), {}
        self.jobs.put((fn, done, box)); done.wait(5)
        return box.get("r")

    def _hide_badges(self):
        if self.badge_win:
            self.badge_win.close()
        self.badge_win, self.badges = None, None

    # coordinates: the helper reports real screen pixels; Jarvis's windows live in Windows' scaled pixels
    def _learn_scale(self, r):
        sx, sy, sw, sh = r.get("screen") or (0, 0, 0, 0)
        lw = user32.GetSystemMetrics(78) or user32.GetSystemMetrics(0)
        lx, ly = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        self.scale = (sw / lw) if sw and lw else 1.0
        self.origin = (sx, sy, lx, ly)

    def _logical(self, x, y):
        sx, sy, lx, ly = self.origin
        return (x - sx) / self.scale + lx, (y - sy) / self.scale + ly

    def busy(self):
        return self.lens is not None

    def cancel(self):
        self.cancelled.set()

    def look(self):
        r = self.eyes.ask("list %d" % os.getpid())
        if r.get("screen"):
            self._learn_scale(r)
        return r

    def run(self, cmd):
        """Does a screen command. Returns what Jarvis should say ("" for nothing)."""
        _, what, value, kind = cmd
        if what == "hide":
            self._on_main(self._hide_badges); return ""
        if what == "num":
            badges = self.badges
            if not badges:
                return "Say show numbers first, and I'll label what I can click."
            if not 1 <= value <= len(badges):
                return f"I only have numbers one to {len(badges)}."
            item = badges[value - 1]
            self._on_main(self._hide_badges)
            return self.click(item, kind)
        r = self.look()
        logging.info("screen look: %s, %d things, %s ms", r.get("app"), len(r.get("items") or []), r.get("ms"))
        if r.get("claude"):
            return "I don't click inside Claude. Approvals and everything in there stay with you."
        if not r.get("ok"):
            return "I can't see a window to work in."
        items = r.get("items") or []
        if what == "show":
            strong = [i for i in items if i["t"] not in WEAK]
            return "" if self.show_badges(strong or items, "") else "I can't find anything to click in this window."
        found = best(value, [i for i in items if i["n"]])
        if not found:
            return f"I couldn't find {value} on the screen."
        if len(found) > 1:
            self.show_badges(found, value)
            return f"I see {len(found)} of those. Which number?"
        return self.click(found[0], kind)

    def show_badges(self, items, why):
        seen, keep = [], []
        for i in sorted(items, key=lambda i: (i["r"][1] // 12, i["r"][0])):      # reading order: rows, then left to right
            x, y = i["r"][0], i["r"][1]
            if any(abs(x - a) < 10 and abs(y - b) < 10 for a, b in seen):
                continue                                                     # stacked on one spot: one badge
            seen.append((x, y)); keep.append(i)
            if len(keep) >= MAX_LABELS:
                break
        if not keep:
            return 0

        def put():
            self._hide_badges()
            lw, lh = user32.GetSystemMetrics(78) or user32.GetSystemMetrics(0), user32.GetSystemMetrics(79) or user32.GetSystemMetrics(1)
            lx, ly = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
            spots = []
            for n, i in enumerate(keep, 1):
                x, y = self._logical(i["r"][0], i["r"][1])
                spots.append((max(0, x - lx - 4), max(0, y - ly - 4), n))
            ov = Overlay(self.root); ov.show(labels_frame(lw, lh, spots), lx, ly)
            self.badge_win, self.badges, self.badges_until = ov, keep, time.time() + LABELS_FOR
        self._on_main(put)
        logging.info("screen badges: %d (%s)", len(keep), why or "all")
        return len(keep)

    def aim(self, item, doing):
        """The lens shows the target for a moment. Returns why it was cancelled (mouse moved, Esc, "stop"), or None."""
        x, y, w, h = item["r"]
        lx, ly = self._logical(x, y)
        lw, lh = max(6, w / self.scale), max(6, h / self.scale)
        label = doing + "  " + (item["n"] or "this")
        self.cancelled.clear()
        start = wt.POINT(); user32.GetCursorPos(ctypes.byref(start))
        self._on_main(lambda: setattr(self, "lens", (Overlay(self.root), lx, ly, lw, lh, label, time.time())))
        user32.GetAsyncKeyState(0x1B)                       # forget an earlier Esc
        why, end = None, time.time() + LENS_TIME
        while time.time() < end and not why:
            time.sleep(0.03)
            p = wt.POINT(); user32.GetCursorPos(ctypes.byref(p))
            if abs(p.x - start.x) + abs(p.y - start.y) > 12:
                why = "mouse moved"
            elif user32.GetAsyncKeyState(0x1B) & 0x8000:
                why = "Esc"
            elif self.cancelled.is_set():
                why = "voice"

        def drop():
            if self.lens:
                self.lens[0].close()
            self.lens = None
        self._on_main(drop)
        return why

    def drag(self, item, x2, y2):
        """Drags the thing to another spot, after the lens. Returns "" when done, else what went wrong."""
        why = self.aim(item, "drag")
        self.last = why or "clicked"
        if why:
            return why
        x, y, w, h = item["r"]
        r = self.eyes.ask("drag %d %d %d %d %d" % (x + w // 2, y + h // 2, x2, y2, os.getpid()))
        if not r.get("ok"):
            self.last = "refused"
        return "" if r.get("ok") else str(r.get("error"))

    def click(self, item, kind):
        """The lens shows the target, then the click lands, unless the mouse moved, Esc was pressed or "stop" was said."""
        x, y, w, h = item["r"]
        cx, cy = x + w // 2, y + h // 2
        why = self.aim(item, {"click": "click", "dclick": "double click", "rclick": "right click"}[kind])
        self.last = why or "clicked"            # the screen agent (agent.py) reads this to know what happened
        if why:
            logging.info("screen click cancelled (%s)", why)
            return "" if why != "voice" else "Okay, I left it."
        r = self.eyes.ask("click %d %d %s %d" % (cx, cy, kind, os.getpid()))
        logging.info("screen %s %r (%s): %s", kind, item["n"][:30], item["t"], r)
        if not r.get("ok"):
            self.last = "refused"
        if r.get("claude"):
            return "Claude popped up over that spot, so I didn't click. Approvals stay with you."
        if r.get("orb"):
            return "My orb is covering that spot. Move it or try again in a moment."
        return "" if r.get("ok") else "That click didn't work."
