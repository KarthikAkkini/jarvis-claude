"""Instant commands Jarvis does itself in a blink, without waiting for Claude:
apps ("open Photoshop", "maximize Claude", "minimize Chrome"), volume, music/video keys,
screen brightness and locking the screen. Nothing here closes, deletes or types anything."""
import ctypes, ctypes.wintypes as wt, difflib, json, os, re, subprocess, threading

# Misheard names -> the app's Start menu name.
ALIAS = {"cloud": "claude", "clod": "claude", "claud": "claude", "photo shop": "photoshop",
         "da vinci": "davinci resolve", "davinci": "davinci resolve", "resolve": "davinci resolve",
         "cap cut": "capcut", "git hub": "github", "chrome": "google chrome", "vs code": "visual studio code",
         "file explorer": "file explorer", "explorer": "file explorer", "gmail": "gmail"}
WEB = {"gmail": "https://mail.google.com", "youtube": "https://www.youtube.com"}
VERB = r"(open|launch|maximi[sz]e|minimi[sz]e|bring up|pull up)"
CMD = re.compile(r"\b" + VERB + r"\s+(?:the\s+|my\s+|up\s+)?([a-z][a-z0-9 .+'-]{1,28}?)(?:\s+(?:app|application|window))?\s*(?:please|now|for me)?\s*[.?!,]?\s*$", re.I)

_apps, _lock = None, threading.Lock()
user32 = ctypes.windll.user32


def apps():
    """Start menu apps (name -> AppID), read once and kept."""
    global _apps
    with _lock:
        if _apps is None:
            try:
                out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                      "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                                     capture_output=True, text=True, timeout=30,
                                     creationflags=subprocess.CREATE_NO_WINDOW).stdout
                _apps = {a["Name"].lower(): a["AppID"] for a in json.loads(out)}
            except Exception:
                _apps = {}
        return _apps


UP = r"(up|louder|higher|brighter|increase|raise|more)"
DOWN = r"(dim|down|lower|quieter|softer|dimmer|darker|decrease|reduce|less)"
NUM = re.compile(r"\b(\d{1,3})\s*(%|percent)?")


def controls(t):
    """('ctl', action, value) for volume / media / brightness / lock, else None."""
    t = t.lower().strip(" .!?,")
    t = re.sub(r"\b(please|now|for me|a bit|a little|little)\b", "", t).strip()
    t = re.sub(r"\s+", " ", t)
    if re.fullmatch(r"(lock|lock up) (the |my )?(screen|computer|laptop|pc|system)", t):
        return "ctl", "lock", None
    if re.fullmatch(r"(un)?mute( the)?( volume| sound| audio| it)?", t):
        return "ctl", "mute", None
    if re.fullmatch(r"(play|pause|resume|stop)( the)?( music| song| video| track| it| playback)?", t):
        return "ctl", "playpause", None
    if re.fullmatch(r"(next|skip)( the)?( song| track| video| one)?|skip (this|it)( song| track)?|play (the )?next( song| track)?", t):
        return "ctl", "next", None
    if re.fullmatch(r"(previous|last|go back a)( song| track| video| one)?|play (the )?(previous|last)( song| track)?", t):
        return "ctl", "prev", None
    for what, words in (("bright", r"(brightness|screen|display)"), ("vol", r"(volume|sound|audio|music)")):
        if not re.search(r"\b" + words + r"\b", t) and not (what == "bright" and re.search(r"\b(brighter|dimmer|darker)\b", t)) \
                and not (what == "vol" and re.fullmatch(r"(turn it |make it )?(louder|quieter|softer)", t)):
            continue
        n = NUM.search(t)
        if re.search(r"\b(max|maximum|full|all the way up)\b", t):
            return "ctl", what + "_set", 100
        if n and re.search(r"\b(set|to|at|make|put)\b|^" + words, t):
            return "ctl", what + "_set", min(100, int(n.group(1)))
        step = int(n.group(1)) if n else (10 if what == "vol" else 20)
        if re.search(r"\b" + UP + r"\b", t):
            return "ctl", what + "_up", step
        if re.search(r"\b" + DOWN + r"\b", t):
            return "ctl", what + "_down", step
    return None


def parse(text):
    """A short command as a tuple for run(), else None. Long sentences are left to Claude."""
    t = re.sub(r"^\W*(hey\s+)?(jarvis|jarvi|jervis|javis)\W*", "", text.strip(), flags=re.I)
    if len(t.split()) > 7:
        return None
    c = controls(t)
    if c:
        return c
    m = CMD.search(t)
    if not m:
        return None
    verb = m.group(1).lower()
    kind = "max" if verb.startswith("maxim") else "min" if verb.startswith("minim") else "open"
    name = m.group(2).lower().strip(" .'")
    return kind, ALIAS.get(name, name)


def find(name):
    table = apps()
    if name in table:
        return name, table[name]
    starts = [n for n in table if n.startswith(name) or name in n.split()]
    if starts:
        n = min(starts, key=len); return n, table[n]
    close = difflib.get_close_matches(name, list(table), n=1, cutoff=0.8)
    return (close[0], table[close[0]]) if close else (None, None)


def _windows(word):
    """Visible top-level windows whose title contains word."""
    found = []
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        if user32.IsWindowVisible(h):
            n = user32.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1); user32.GetWindowTextW(h, b, n + 1)
                if word in b.value.lower():
                    found.append(h)
        return True
    user32.EnumWindows(each, 0)
    return found


VK = {"vol_up": 0xAF, "vol_down": 0xAE, "mute": 0xAD, "next": 0xB0, "prev": 0xB1, "playpause": 0xB3}


def _key(vk, times=1):
    for _ in range(times):
        user32.keybd_event(vk, 0, 1, 0); user32.keybd_event(vk, 0, 3, 0)   # extended key down, up


def _brightness(value=None, delta=0):
    """Laptop screen brightness through Windows (WMI). Returns the new level."""
    ps = ("$c=(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -EA Stop | Select -First 1).CurrentBrightness;"
          f"$n=[Math]::Max(0,[Math]::Min(100,{'$c+(%d)' % delta if value is None else value}));"
          "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | Invoke-CimMethod -MethodName WmiSetBrightness "
          "-Arguments @{Timeout=1;Brightness=[byte]$n} | Out-Null; $n")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    return out.stdout.strip() or ("failed: " + out.stderr.strip()[:80])


def control(action, value):
    if action == "lock":
        user32.LockWorkStation(); return "locked the screen"
    if action in ("mute", "next", "prev", "playpause"):
        _key(VK[action]); return action
    if action in ("vol_up", "vol_down"):
        _key(VK[action], max(1, round(value / 2))); return f"{action} {value}"        # each key press is 2 %
    if action == "vol_set":
        _key(VK["vol_down"], 50); _key(VK["vol_up"], round(value / 2)); return f"volume {value}"
    if action == "bright_set":
        return "brightness " + _brightness(value=value)
    if action in ("bright_up", "bright_down"):
        return "brightness " + _brightness(delta=value if action == "bright_up" else -value)
    return "no such control " + action


def say_for(cmd, result):
    """A few spoken words confirming a command (used by offline mode)."""
    if cmd[0] != "ctl":
        return "Done."
    a, v = cmd[1], cmd[2]
    if a == "lock":
        return ""
    if a.endswith("_set"):
        return ("Volume" if a.startswith("vol") else "Brightness") + f" at {v} percent."
    if result.startswith("brightness failed"):
        return "I couldn't change the brightness on this screen."
    return {"mute": "Okay.", "next": "", "prev": "", "playpause": ""}.get(a, "Done.")


def run(kind, name, value=None):
    """Does it. Returns a short note for the log."""
    if kind == "ctl":
        return control(name, value)
    if kind == "open" and name in WEB:
        os.startfile(WEB[name]); return "opened " + WEB[name]
    app, appid = find(name)
    # The word to look for in window titles: the app's own name, not "Adobe", "Google" or a year.
    words = [w for w in (app or name).split() if not w.isdigit() and w not in ("adobe", "google", "microsoft", "for", "acer")]
    word = max(words, key=len) if words else (app or name)
    if kind in ("max", "min"):
        hs = _windows(word)
        if not hs and kind == "max" and appid:
            os.startfile("shell:AppsFolder\\" + appid); return f"started {app}"
        for h in hs:
            user32.ShowWindow(h, 3 if kind == "max" else 6)
            if kind == "max":
                user32.SetForegroundWindow(h)
        return f"{kind} {len(hs)} window(s) of {word}"
    if not appid:
        return f"no app called {name}"
    hs = _windows(word)
    if hs:                                    # already open: bring it up instead of a second copy
        user32.ShowWindow(hs[0], 9); user32.SetForegroundWindow(hs[0]); return f"brought up {app}"
    os.startfile("shell:AppsFolder\\" + appid); return f"opened {app}"


threading.Thread(target=apps, daemon=True).start()   # read the app list early so the first command is instant
