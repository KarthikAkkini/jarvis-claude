"""Instant screen commands: short, exact phrases done at once with no AI call, like Freefall's instant commands.

    scroll up|down [N | a bit | a lot | more]     scroll down a page | half a page | 2 pages | page up|down
    again | a little more | keep going            repeats the last scroll (or key) within 15 seconds
    next tab | previous tab | new tab | close tab | reopen tab
    go back | go forward | reload | find          (browser only: other apps use these keys differently)
    zoom in | zoom out | reset zoom
    undo | redo | select all | copy | paste | save
    go to the top | go to the bottom
    press <key>  (enter, tab, escape, ctrl+t, ...) type <text>
    minimize|maximize|close <app> ("close Brave", "minimize this")
    put Brave on the left | move this to the other monitor | snap Notepad to the top right | make this bigger | centre this
    maximize | restore | snap left|right | switch window | show desktop | take a screenshot | full screen

Anything longer ("go back to the inbox", "type a reply to Anna") goes to Claude Code as usual.
Keys and typing go through screen_agent.ps1, which refuses the Claude app and password boxes. The one exception is
    type in Claude <your words>      puts exactly those words in Claude's message box; you press Enter yourself
"""
import base64, os, re, time

REPEAT_WINDOW = 15
BROWSERS = {"brave", "chrome", "msedge", "firefox", "opera", "vivaldi", "arc", "iexplore"}
POLITE = re.compile(r"^(?:(?:hey\s+)?(?:jarvis|jervis|javis)[,\s]+|please\s+|can you\s+|could you\s+|now\s+)+", re.I)
TASKY = re.compile(r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I)
NUM = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

# phrase -> (keys, browser only?)
KEYS = [
    (r"(?:go to |switch to )?(?:the )?next tab", "ctrl+tab", False),
    (r"(?:go to |switch to )?(?:the )?(?:previous|prev|last) tab", "ctrl+shift+tab", False),
    (r"(?:open )?(?:a )?new tab", "ctrl+t", True),
    (r"close (?:this |the )?tab", "ctrl+w", True),
    (r"(?:reopen|bring back) (?:the |that )?(?:closed |last )?tab", "ctrl+shift+t", True),
    (r"(?:go )?back|go back a page", "alt+left", True),
    (r"go forward", "alt+right", True),
    (r"(?:reload|refresh)(?: (?:the|this) page)?", "f5", True),
    (r"find|find (?:on|in) (?:this |the )?page|(?:open|show) (?:the )?find(?: bar)?|search (?:on )?(?:this|the) page", "ctrl+f", True),
    (r"zoom in", "ctrl+plus", False),
    (r"zoom out", "ctrl+minus", False),
    (r"(?:reset|normal) zoom|zoom (?:to )?normal|reset (?:the )?zoom", "ctrl+0", False),
    (r"undo(?: (?:that|it|this))?", "ctrl+z", False),
    (r"redo(?: (?:that|it|this))?", "ctrl+y", False),
    (r"select all|select everything", "ctrl+a", False),
    (r"copy(?: (?:that|it|this))?", "ctrl+c", False),
    (r"paste(?: (?:it|that|here))?", "ctrl+v", False),
    (r"save(?: (?:it|this|that|the file))?", "ctrl+s", False),
    (r"(?:go |scroll )?(?:to )?the (?:very )?top|scroll to top|go to top", "ctrl+home", False),
    (r"(?:go |scroll )?(?:to )?the (?:very )?bottom|scroll to bottom|go to bottom", "ctrl+end", False),
    (r"maximi[sz]e(?: (?:it|this|the window))?", "win+up", False),
    (r"(?:restore|un-?maximi[sz]e)(?: (?:it|this|the window))?", "win+down", False),
    (r"snap (?:it |this )?(?:to the )?left", "win+left", False),
    (r"snap (?:it |this )?(?:to the )?right", "win+right", False),
    (r"switch (?:the )?window|(?:go to )?(?:the )?other window|alt tab", "alt+tab", False),
    (r"show (?:the )?desktop|hide (?:all )?windows", "win+d", False),
    (r"take a screenshot|screenshot|save a screenshot", "win+printscreen", False),
    (r"full ?screen|exit full ?screen", "f11", False),
    (r"page down", "pagedown", False),
    (r"page up", "pageup", False),
]
KEYS = [(re.compile("^(?:%s)$" % rx, re.I), k, b) for rx, k, b in KEYS]
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "keys.txt"), encoding="utf-8") as f:
    PRESSABLE = set(f.read().split())
SCROLL = re.compile(r"^scroll (up|down)(?: (?:by )?(\w+)(?: (?:times|notches|steps|lines))?| (a (?:little )?bit|a little|a lot|more))?$", re.I)
PAGES = re.compile(r"^(?:scroll|go|move) (up|down) (?:by )?(?:(half) (?:a |of a )?|(a|one|two|three|four|five|\d{1,2}) (?:full |whole )?)(?:page|screen)s?$", re.I)
REPEAT = re.compile(r"^(?:(again|once more|one more time|keep going|keep scrolling|scroll more|more|another page|one more page)"
                    r"|((?:a )?(?:little|tiny|bit)(?: bit)? more))$", re.I)
PRESS = re.compile(r"^(?:press|hit|tap)(?: the)? (.+?)(?: key| button)?$", re.I)
TYPE = re.compile(r"^type (.+)$", re.I)
WINDOW = re.compile(r"^(minimi[sz]e|hide|maximi[sz]e|close|quit|exit)(?: the)? (?!(?:this |the )?tab\b)([\w .'&+-]{2,30}?)(?: app| window| browser)?$", re.I)
_CLAUDE = r"(?:the )?(?:claude|cloud|clod|clawed)(?:'s)?(?: app| code| chat)?(?:'s)?(?: message)?(?: box)?"
DICTATE = re.compile(r"^(?:type|write|dictate|put)(?: this| that| the following)? (?:in|into|to|on) " + _CLAUDE + r"(?:[\s,.:;-]+(?P<body>.*))?$", re.I | re.S)
DICTATE_END = re.compile(r"^(?:type|dictate) (?P<body>.+?) (?:in|into|on) " + _CLAUDE + r"[.!]?$", re.I | re.S)
NOT_WINDOWS = re.compile(r"\b(mouse|cursor|pointer|arrow|volume|brightness|text|font|file|folder|picture|photo|clip|tab|page|line)\b", re.I)
_WHO = r"(?:the |my )?(?P<who>[\w .'&+-]{2,30}?)(?: app| window| browser)?"
MONITOR = re.compile(r"^(?:move|send|put|throw|bring|take) " + _WHO + r" (?:to|on|onto|over to) (?:the |my )?(?P<where>other|next|second|first|third) (?:monitor|screen|display)$", re.I)
PLACE = re.compile(r"^(?P<verb>move|send|put|snap|dock|place) " + _WHO + r" (?:(?:to|on|onto|in|at) )?(?:the )?"
                   r"(?P<where>(?:top|bottom|upper|lower)[ -](?:left|right)|left|right|top|bottom|middle|cent(?:er|re))"
                   r"(?P<tail>(?: (?:hand|half|side|corner|of the screen|of my screen))*)$", re.I)
SIZE = re.compile(r"^(?:make " + _WHO + r" (?P<size>bigger|larger|smaller)|cent(?:er|re) (?:the |my )?(?P<mid>[\w .'&+-]{2,30}?)(?: app| window| browser)?)$", re.I)
NOTCHES_PER_PAGE = 8


def place(t):
    """('place', spot, app) for "put Brave on the left", "move this to the other monitor", "make this bigger"; else None."""
    m = MONITOR.match(t)
    if m:
        spot = {"first": "monitor1", "second": "monitor2", "third": "monitor3"}.get(m.group("where").lower(), "next")
    else:
        m = PLACE.match(t)
        if m:
            spot = m.group("where").lower().replace("upper", "top").replace("lower", "bottom")
            spot = re.sub(r"[ -]", "", spot).replace("middle", "center").replace("centre", "center")
            if spot in ("top", "bottom") and m.group("verb").lower() != "snap" and not m.group("tail"):
                return None                                  # "move this to the top": of a list, perhaps
        else:
            m = SIZE.match(t)
            if not m:
                return None
            spot = "center" if m.group("mid") else "smaller" if m.group("size").lower() == "smaller" else "bigger"
    who = (m.groupdict().get("who") or m.groupdict().get("mid")).strip().lower()
    if NOT_WINDOWS.search(who) or TASKY.search(re.sub(r"^(this|that|it)$", "", who)):
        return None
    return "place", spot, "this" if who in ("this", "that", "it", "window") else who


def tidy(text):
    t = POLITE.sub("", (text or "").strip())
    t = re.sub(r"[.!]+$|\s+please$", "", t, flags=re.I).strip()
    return re.sub(r"\s+", " ", t)


def key_name(s):
    s = s.lower().replace("control", "ctrl").replace("escape", "esc").replace(" plus ", "+").replace(" and ", "+")
    s = re.sub(r"\s*\+\s*|\s+", "+", s.strip())
    s = {"esc": "escape", "return": "enter", "page+down": "pagedown", "page+up": "pageup", "spacebar": "space",
         "ctrl+=": "ctrl+plus", "ctrl+-": "ctrl+minus"}.get(s, s)
    return s


def dictation(text):
    """Your words for Claude's message box: "type in Claude, fix the login page" -> "fix the login page".
    "" when you only said "type in Claude" (the words come next); None when it isn't dictation."""
    t = POLITE.sub("", (text or "").strip())
    m = DICTATE.match(t) or DICTATE_END.match(t)
    return (m.group("body") or "").strip()[:2000] if m else None


class Quick:
    def __init__(self, eyes):
        self.eyes, self.last, self.last_at = eyes, None, 0.0

    def parse(self, text):
        """('key', name, browser_only) | ('scroll', notches) | ('type', text) | ('repeat', scale) | None"""
        t = tidy(text)
        if not t or len(t.split()) > 7:
            return None
        m = REPEAT.match(t)
        if m and self.last and time.time() - self.last_at < REPEAT_WINDOW:
            return ("repeat", 0.5 if m.group(2) else 1.0)
        m = SCROLL.match(t)
        if m:
            sign = 1 if m.group(1).lower() == "down" else -1
            n = m.group(2)
            if n:
                n = int(n) if n.isdigit() else NUM.get(n.lower())
                if not n:
                    return None
            else:
                w = (m.group(3) or "").lower()
                n = 10 if "lot" in w else 2 if "bit" in w or "little" in w else 5
            return ("scroll", sign * max(1, min(30, n)))
        m = PAGES.match(t)
        if m:
            sign = 1 if m.group(1).lower() == "down" else -1
            n = 0.5 if m.group(2) else float(NUM.get(m.group(3).lower(), m.group(3)) if not m.group(3).isdigit() else m.group(3))
            return ("scroll", sign * max(1, round(n * NOTCHES_PER_PAGE)))
        for rx, k, browser in KEYS:
            if rx.match(t):
                return ("key", k, browser)
        p = place(t)
        if p:
            return ("say", "I never touch the Claude app, so please do that one yourself.") if "claude" in p[2] else p
        m = WINDOW.match(t)
        if m:
            how = {"minimise": "min", "minimize": "min", "hide": "min", "maximise": "max", "maximize": "max"}.get(m.group(1).lower(), "close")
            name = m.group(2).strip().lower()
            if "claude" in name:
                return ("say", "I never touch the Claude app, so please do that one yourself.")
            if not TASKY.search(name):
                return ("window", how, name)
        m = PRESS.match(t)
        if m:
            k = key_name(m.group(1))
            return ("key", k, False) if k in PRESSABLE else None
        m = TYPE.match(t)
        if m:
            body = m.group(1).strip()
            q = re.fullmatch(r"[\"'\u201c](.+)[\"'\u201d]", body)
            if q:
                body = q.group(1)
            elif re.match(r"^(a|an|the|my|some|this|that|new)\b", body, re.I) or TASKY.search(body):
                return None                                  # "type a reply to Anna": a job for Claude
            return ("type", body) if 0 < len(body) <= 300 else None
        return None

    def dictate(self, words):
        """Types your exact words into Claude's message box and never sends them. "" words: only checks that it could.
        Returns what to say ("" = all fine)."""
        r = self.eyes.ask("dictate " + base64.b64encode(words.encode()).decode())
        if r.get("ok"):
            return ""
        return {"not in front": "Open the Claude app first, and click its message box.",
                "not in the box": "Click in Claude's message box first, then tell me again.",
                "approval": "Claude is asking you to approve something, so I won't type there.",
                "interrupted": "I had to stop halfway, so check what's in the box."}.get(r.get("refused"), "I couldn't type that in Claude.")

    def run(self, cmd):
        """Does it. Returns '' when done (nothing to say), a short sentence to say, or None to pass it to Claude."""
        if cmd[0] == "say":
            return cmd[1]
        if cmd[0] == "window":
            key = cmd[2].replace("google ", "").strip()
            r = self.eyes.ask("window %s %s" % (cmd[1], key))
            if r.get("ok"):
                return ""
            return None                                      # not found by that name: let Claude look
        if cmd[0] == "place":
            r = self.eyes.ask("place %s %s" % (cmd[1], cmd[2].replace("google ", "").strip()))
            if r.get("ok"):
                return ""
            return "I can't: %s." % r["error"] if r.get("found") and r.get("error") else None
        front = self.eyes.ask("front")
        if front.get("claude"):
            return "The Claude app is in front, and I never act in it. Switch to the app you want first."
        if cmd[0] == "repeat":
            scale, cmd = cmd[1], self.last
            if cmd[0] == "scroll":
                cmd = ("scroll", int(cmd[1] * scale) or (1 if cmd[1] > 0 else -1))
        if cmd[0] == "key":
            if cmd[2] and (front.get("app") or "").lower() not in BROWSERS:
                return None                                  # back, reload... outside a browser: let Claude decide
            r = self.eyes.ask("key %s %d" % (cmd[1], os.getpid()))
        elif cmd[0] == "scroll":
            p = self.eyes.ask("cursor")
            x, y = (p.get("x"), p.get("y")) if p.get("x") is not None else (960, 540)
            r = self.eyes.ask("scroll %d %d %d" % (x, y, cmd[1]))
        elif cmd[0] == "type":
            import agent
            if agent.SECRET.search(cmd[1]):
                return "That looks like a password or a code, so please type it yourself."
            r = self.eyes.ask("type %s %d" % (base64.b64encode(cmd[1].encode()).decode(), os.getpid()))
        else:
            return None
        if not r.get("ok"):
            why = r.get("refused") or r.get("error") or "it didn't work"
            return "That's a password box, so please type it yourself." if why == "password" else "I couldn't do that: %s." % why
        if cmd[0] in ("scroll", "key"):
            self.last, self.last_at = cmd, time.time()
        return ""
