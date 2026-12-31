"""Instant commands Jarvis does itself in a blink, without waiting for Claude:
apps ("open Photoshop", "maximize Claude", "minimize Chrome"), volume, music/video keys,
screen brightness, locking the screen, and the mouse ("move the cursor left", "click", "scroll down").
This is a fixed whitelist: nothing here closes, deletes, types text or runs a command made from speech."""
import ctypes, ctypes.wintypes as wt, difflib, json, os, re, subprocess, threading

# Misheard names -> the app's Start menu name.
ALIAS = {"cloud": "claude", "clod": "claude", "claud": "claude", "photo shop": "photoshop",
         "da vinci": "davinci resolve", "davinci": "davinci resolve", "resolve": "davinci resolve",
         "cap cut": "capcut", "git hub": "github", "chrome": "google chrome", "vs code": "visual studio code",
         "file explorer": "file explorer", "explorer": "file explorer", "gmail": "gmail",
         "edge": "microsoft edge", "teams": "microsoft teams", "zoom": "zoom workplace", "store": "microsoft store",
         "app store": "microsoft store", "terminal": "windows powershell", "powershell": "windows powershell",
         "cmd": "command prompt", "command line": "command prompt", "files": "file explorer", "my files": "file explorer",
         "file manager": "file explorer", "this pc": "file explorer", "my computer": "file explorer",
         "sticky notes": "sticky notes (new)", "notes app": "sticky notes (new)", "nvidia": "nvidia app",
         "security": "windows security", "defender": "windows security", "antivirus": "windows security",
         "torrent": "qbittorrent", "pdf": "foxit pdf editor", "pdf editor": "foxit pdf editor", "foxit": "foxit pdf editor",
         "media player": "media player classic", "mpc": "media player classic", "snip": "snipping tool",
         "snipping": "snipping tool", "screen snip": "snipping tool", "vscode": "visual studio code", "code": "visual studio code",
         "visual studio code": "visual studio code", "ms word": "word", "microsoft word": "word", "ms excel": "excel",
         "microsoft excel": "excel", "power point": "powerpoint", "one note": "onenote", "one drive": "onedrive",
         "photos app": "photos", "pictures": "photos", "gallery": "photos", "registry": "registry editor",
         "power director": "powerdirector for acer", "photo director": "photodirector for acer", "nitro sense": "nitrosense",
         "copilot": "copilot", "co pilot": "copilot", "chat gpt app": "chatgpt", "cap cut": "capcut",
         "da vinci resolve": "davinci resolve", "davinci resolve": "davinci resolve", "blackmagic": "davinci resolve",
         "brave browser": "brave", "google drive": "google drive", "drive app": "google drive", "music": "muse",
         "omni route": "omniroute", "olama": "ollama", "o llama": "ollama", "win rar": "winrar", "rar": "winrar",
         "magnify": "magnifier", "keyboard": "on-screen keyboard", "on screen keyboard": "on-screen keyboard",
         "task scheduler": "task scheduler", "event viewer": "event viewer", "xbox app": "xbox", "game bar": "xbox"}
# Windows' own small apps that aren't in the Start list on every PC, opened directly.
SYSTEM = {"calculator": "calc.exe", "calc": "calc.exe", "paint": "mspaint.exe", "camera": "microsoft.windows.camera:",
          "clock": "ms-clock:", "alarms": "ms-clock:", "timer app": "ms-clock:", "maps app": "bingmaps:",
          "task manager": "taskmgr.exe", "control panel": "control.exe", "notepad": "notepad.exe",
          "recycle bin": "shell:RecycleBinFolder", "downloads": "shell:Downloads", "documents": "shell:Personal",
          "desktop folder": "shell:Desktop", "pictures folder": "shell:My Pictures", "videos folder": "shell:My Video",
          "music folder": "shell:My Music", "startup folder": "shell:Startup", "clipboard": "ms-settings:clipboard",
          "emoji": "ms-settings:", "device manager": "devmgmt.msc", "disk management": "diskmgmt.msc",
          "system info": "msinfo32.exe", "character map": "charmap.exe", "on screen keyboard": "osk.exe"}
WEB = {"gmail": "https://mail.google.com", "youtube": "https://www.youtube.com",
       "instagram": "https://www.instagram.com", "insta": "https://www.instagram.com",
       "instagram dms": "https://www.instagram.com/direct/inbox/", "instagram messages": "https://www.instagram.com/direct/inbox/",
       "instagram dm": "https://www.instagram.com/direct/inbox/", "instagram inbox": "https://www.instagram.com/direct/inbox/",
       "instagram reels": "https://www.instagram.com/reels/", "facebook": "https://www.facebook.com",
       "messenger": "https://www.messenger.com", "whatsapp": "https://web.whatsapp.com", "whatsapp web": "https://web.whatsapp.com",
       "twitter": "https://x.com", "x": "https://x.com", "linkedin": "https://www.linkedin.com",
       "linkedin jobs": "https://www.linkedin.com/jobs/", "github": "https://github.com", "chatgpt": "https://chatgpt.com",
       "chat gpt": "https://chatgpt.com", "claude website": "https://claude.ai", "claude ai": "https://claude.ai",
       "gemini": "https://gemini.google.com", "perplexity": "https://www.perplexity.ai", "netflix": "https://www.netflix.com",
       "prime video": "https://www.primevideo.com", "amazon prime": "https://www.primevideo.com", "amazon": "https://www.amazon.com",
       "google": "https://www.google.com", "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
       "google docs": "https://docs.google.com", "docs": "https://docs.google.com", "google sheets": "https://sheets.google.com",
       "sheets": "https://sheets.google.com", "google slides": "https://slides.google.com", "google calendar": "https://calendar.google.com",
       "google photos": "https://photos.google.com", "google translate": "https://translate.google.com",
       "translate": "https://translate.google.com", "youtube studio": "https://studio.youtube.com",
       "youtube music": "https://music.youtube.com", "reddit": "https://www.reddit.com", "pinterest": "https://www.pinterest.com",
       "spotify": "https://open.spotify.com", "discord": "https://discord.com/app", "notion": "https://www.notion.so",
       "canva": "https://www.canva.com", "figma": "https://www.figma.com", "wikipedia": "https://www.wikipedia.org",
       "weather": "https://www.google.com/search?q=weather", "news website": "https://news.google.com",
       "google news": "https://news.google.com", "tiktok": "https://www.tiktok.com", "snapchat": "https://web.snapchat.com",
       "telegram": "https://web.telegram.org", "higgsfield": "https://higgsfield.ai", "indeed": "https://www.indeed.com",
       "seek": "https://www.seek.co.nz", "trade me": "https://www.trademe.co.nz", "speed test": "https://fast.com"}
# "Bluetooth settings", "open the wifi settings", "night light": straight to that page of Windows Settings.
SETTINGS = {"wifi": "network-wifi", "wi-fi": "network-wifi", "wi fi": "network-wifi", "internet": "network-status",
            "network": "network-status", "bluetooth": "bluetooth", "devices": "bluetooth", "display": "display",
            "screen": "display", "resolution": "display", "brightness": "display", "night light": "nightlight",
            "sound": "sound", "audio": "sound", "volume": "sound", "microphone": "sound", "notifications": "notifications",
            "focus": "quiethours", "do not disturb": "quiethours", "power": "powersleep", "sleep": "powersleep",
            "battery": "batterysaver", "storage": "storagesense", "apps": "appsfeatures", "installed apps": "appsfeatures",
            "default apps": "defaultapps", "startup apps": "startupapps", "mouse": "mousetouchpad", "touchpad": "devices-touchpad",
            "keyboard": "typing", "typing": "typing", "printer": "printers", "printers": "printers", "privacy": "privacy",
            "camera": "privacy-webcam", "mic privacy": "privacy-microphone", "windows update": "windowsupdate",
            "update": "windowsupdate", "updates": "windowsupdate", "background": "personalization-background",
            "wallpaper": "personalization-background", "personalization": "personalization", "themes": "themes",
            "colors": "colors", "dark mode": "colors", "light mode": "colors", "lock screen": "lockscreen",
            "taskbar": "taskbar", "start menu": "personalization-start", "date and time": "dateandtime", "time": "dateandtime",
            "language": "regionlanguage", "region": "regionlanguage", "vpn": "network-vpn", "hotspot": "network-mobilehotspot",
            "airplane mode": "network-airplanemode", "flight mode": "network-airplanemode", "accounts": "yourinfo",
            "account": "yourinfo", "sign in": "signinoptions", "password": "signinoptions", "multitasking": "multitasking",
            "about": "about", "system": "about", "clipboard": "clipboard", "accessibility": "easeofaccess",
            "gaming": "gaming-gamebar", "game mode": "gaming-gamemode", "proxy": "network-proxy", "ethernet": "network-ethernet",
            "location": "privacy-location", "backup": "backup", "recovery": "recovery", "activation": "activation",
            "mobile": "mobile-devices", "phone": "mobile-devices", "speech": "speech", "voice typing": "speech"}
SETTINGS_RX = re.compile(r"^(?:open|show|go to|take me to|launch|bring up)?\s*(?:the |my |windows )?(?:(?P<a>[a-z -]{2,22}?) settings?|settings? (?:for|of) (?:the |my )?(?P<b>[a-z -]{2,22})|(?P<c>night light|dark mode|light mode|airplane mode|flight mode|windows update|do not disturb))$", re.I)
BROWSER_APPS = {"brave": "brave", "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "microsoft edge": "msedge", "firefox": "firefox"}
VERB = r"(open|launch|start|run|fire up|switch to|go to|show me|take me to|maximi[sz]e|minimi[sz]e|bring up|pull up)"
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


MOUSE_WORD = r"(cursor|mouse|pointer|arrow)"
SPOTS = {"centre": (0.5, 0.5), "center": (0.5, 0.5), "middle": (0.5, 0.5), "top left": (0.05, 0.05),
         "top right": (0.95, 0.05), "bottom left": (0.05, 0.92), "bottom right": (0.95, 0.92),
         "top": (0.5, 0.05), "bottom": (0.5, 0.92), "left": (0.05, 0.5), "right": (0.95, 0.5)}


def mouse(t):
    """('ctl', action, value) for the mouse, else None. Moves are in pixels; value for a spot is its name."""
    t = re.sub(r"\b(please|now|for me|the|my)\b", " ", t.lower().strip(" .!?,"))
    t = re.sub(r"\s+", " ", t).strip()
    size = 60 if re.search(r"\b(a bit|a little|little|slightly|bit)\b", t) else \
        500 if re.search(r"\b(a lot|far|way|lot)\b", t) else 200
    n = re.search(r"\b(\d{1,4})\s*(px|pixels?)?\b", t)
    if n:
        size = min(2000, int(n.group(1)))
    if re.fullmatch(r"(do a |do )?double[ -]?click( (it|here|there|that|on it|mouse))?", t):
        return "ctl", "dclick", None
    if re.fullmatch(r"(do a |do )?right[ -]?click( (it|here|there|that|on it|mouse))?", t):
        return "ctl", "rclick", None
    if re.fullmatch(r"(do a |do )?(left[ -]?)?click( (it|here|there|that|on it|mouse))?|press (mouse|click)", t):
        return "ctl", "click", None
    m = re.fullmatch(r"scroll (up|down)( .*)?|scroll", t)
    if m:
        return "ctl", "scroll_" + (m.group(1) or "down"), 15 if size >= 500 else 3 if size <= 60 else 6
    if re.search(r"\b" + MOUSE_WORD + r"\b", t) and re.search(r"\b(move|put|take|bring|go|send|shift|place)\b|^" + MOUSE_WORD, t):
        for spot in sorted(SPOTS, key=len, reverse=True):
            if re.search(r"\b(to|in|at|into) (\w+ )?" + spot + r"\b", t) and not (spot in ("left", "right", "top", "bottom")
                                                                         and not re.search(r"\b(edge|side|corner)\b", t)):
                return "ctl", "spot", spot
        for d in ("left", "right", "up", "down"):
            if re.search(r"\b" + d + r"\b", t):
                return "ctl", "move_" + d, size
    return None


def controls(t):
    """('ctl', action, value) for volume / media / brightness / lock / mouse, else None."""
    mo = mouse(t)
    if mo:
        return mo
    t = t.lower().strip(" .!?,")
    t = re.sub(r"\b(please|now|for me|a bit|a little|little)\b", "", t).strip()
    t = re.sub(r"\s+", " ", t)
    if re.fullmatch(r"(lock|lock up) (the |my )?(screen|computer|laptop|pc|system)", t):
        return "ctl", "lock", None
    if re.fullmatch(r"(un)?mute( the)?( volume| sound| audio| it)?", t):
        return "ctl", "mute", None
    if re.fullmatch(r"(play|pause|resume|stop)( the)?( music| song| video| track| it| playback)?", t):
        return "ctl", "playpause", None
    if re.fullmatch(r"(next|skip)( the)?( song| track| video| one)?|skip (this|it)( song| track)?|play (the )?next( song| track| video)?", t):
        return "ctl", "next", None
    if re.fullmatch(r"(previous|last|go back a)( song| track| video| one)?|play (the )?(previous|last)( song| track| video)?", t):
        return "ctl", "prev", None
    # Looser: "play the whole video", "pause this video", "resume the movie", "stop the music"
    if re.fullmatch(r"(play|pause|resume|stop|continue|unpause)\b[\w ]{0,30}\b(music|song|video|track|movie|it|playback|youtube)", t) \
            and not re.search(r"\b(next|previous|last)\b", t):
        return "ctl", "playpause", None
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
    if len(t.split()) <= 10 and mouse(t):     # "move the cursor to the top right corner" runs a little longer
        return mouse(t)
    if len(t.split()) > 7:
        return None
    c = controls(t)
    if c:
        return c
    m = SETTINGS_RX.match(t.strip(" .!?,"))
    if m:
        page = (m.group("a") or m.group("b") or m.group("c") or "").lower().strip()
        if not page or page in ("the", "my", "windows", "system settings"):
            return "open", "settings"
        if page in SETTINGS:
            return "settings", SETTINGS[page]
    m = CMD.search(t)
    if not m:
        return None
    verb = m.group(1).lower()
    kind = "max" if verb.startswith("maxim") else "min" if verb.startswith("minim") else "open"
    name = re.sub(r"^(?:my|the|up)\s+", "", m.group(2).lower().strip(" .'"))
    return kind, ALIAS.get(name, name)


def browser_exe(name):
    """The browser's program file (Brave isn't registered by its short name, so look where browsers install)."""
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s.exe" % name) as k:
                p = winreg.QueryValue(k, None)
                if p and os.path.exists(p.strip('"')):
                    return p.strip('"')
        except OSError:
            pass
    sub = {"brave": r"BraveSoftware\Brave-Browser\Application\brave.exe", "chrome": r"Google\Chrome\Application\chrome.exe",
           "msedge": r"Microsoft\Edge\Application\msedge.exe", "firefox": r"Mozilla Firefox\firefox.exe"}.get(name)
    for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("LOCALAPPDATA", "")):
        if sub and base and os.path.exists(os.path.join(base, sub)):
            return os.path.join(base, sub)
    return None


def find(name, loose=False):
    table = apps()
    if name in table:
        return name, table[name]
    starts = [n for n in table if n.startswith(name) or name in n.split()]
    if starts:
        n = min(starts, key=len); return n, table[n]
    close = difflib.get_close_matches(name, list(table), n=1, cutoff=0.8)
    if not close and loose:
        close = sounds_like(name, table)
    return (close[0], table[close[0]]) if close else (None, None)


# The apps worth guessing at when a name was misheard (guessing among all 188 would open odd things).
COMMON = ("brave browser", "brave", "google chrome", "chrome", "photoshop", "davinci resolve", "capcut", "notepad", "whatsapp",
          "spotify", "discord", "file explorer", "visual studio code", "premiere pro", "zoom workplace", "microsoft edge", "excel",
          "powerpoint", "outlook", "onenote", "telegram", "ollama", "copilot", "calculator", "snipping tool", "microsoft teams")


def _sound(s):
    """Roughly how a name sounds: consonants only, with the ones that get mixed up made the same."""
    s = re.sub(r"[^a-z]", "", s.lower()).replace("ph", "f").replace("ck", "k").replace("sh", "s").replace("ch", "k")
    return re.sub(r"[aeiouyh]", "", s.translate(str.maketrans("vfwpcgqzjxdm", "bbbbkkkssstn")))


def _start(s):
    return "" if s[0] in "aeiou" else _sound(s)[:1]


def sounds_like(name, table):
    """["brave"] for "vive broso" (said: Brave browser). Only a clear winner among the apps people really use."""
    want = _sound(name)
    if len(want) < 4:
        return []
    ranked = sorted(((difflib.SequenceMatcher(None, want, _sound(c)).ratio(), c) for c in COMMON), reverse=True)
    top, best = ranked[0]
    app = find(ALIAS.get(best, best), loose=False)[0] if top >= 0.72 and _start(name) == _start(best) else None
    second = next((r for r, c in ranked[1:] if find(ALIAS.get(c, c), loose=False)[0] != app), 0)
    return [app] if app in table and top - second >= 0.12 else []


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


class _PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def cursor():
    p = _PT(); user32.GetCursorPos(ctypes.byref(p)); return p.x, p.y


def _mouse(action, value):
    """Moves, clicks or scrolls the mouse. Only these few actions exist."""
    w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    x, y = cursor()
    if action == "spot":
        fx, fy = SPOTS[value]; x, y = int(w * fx), int(h * fy)
    elif action.startswith("move_"):
        dx, dy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[action[5:]]
        x, y = max(0, min(w - 1, x + dx * value)), max(0, min(h - 1, y + dy * value))
    if action == "spot" or action.startswith("move_"):
        user32.SetCursorPos(x, y); return "cursor at %d,%d" % cursor()
    if action in ("click", "dclick", "rclick"):
        down, up = (0x0008, 0x0010) if action == "rclick" else (0x0002, 0x0004)
        for _ in range(2 if action == "dclick" else 1):
            user32.mouse_event(down, 0, 0, 0, 0); user32.mouse_event(up, 0, 0, 0, 0)
        return "%s at %d,%d" % (action, x, y)
    if action in ("scroll_up", "scroll_down"):
        user32.mouse_event(0x0800, 0, 0, (120 if action == "scroll_up" else -120) * value, 0)
        return "%s %d" % (action, value)
    return "no such mouse action " + action


def control(action, value):
    if action in ("spot", "click", "dclick", "rclick", "scroll_up", "scroll_down") or action.startswith("move_"):
        return _mouse(action, value)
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
    if a.startswith("move_") or a in ("spot", "click", "dclick", "rclick") or a.startswith("scroll"):
        return ""                              # the pointer moving is answer enough
    return {"mute": "Okay.", "next": "", "prev": "", "playpause": ""}.get(a, "Done.")


def run(kind, name, value=None):
    """Does it. Returns a short note for the log."""
    if kind == "ctl":
        return control(name, value)
    if kind == "settings":
        os.startfile("ms-settings:" + name); return "opened settings " + name
    if kind == "open":
        site, browser = name, None
        m = re.match(r"^(.+?) (?:in|on|with|using) (brave|chrome|google chrome|edge|microsoft edge|firefox)$", name)
        if m:
            site, browser = m.group(1), BROWSER_APPS[m.group(2)]
        site = re.sub(r"\.com$", "", site)
        if site in WEB:
            exe = browser_exe(browser) if browser else None
            if exe:                           # "open my Instagram DMs in Brave": that browser, that page
                subprocess.Popen([exe, WEB[site]], creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                os.startfile(WEB[site])
            return "opened " + WEB[site]
        if browser:
            return f"no app called {name}"     # a page Jarvis doesn't know: Claude Code finds it
        if name in SYSTEM and not find(name)[0]:
            os.startfile(SYSTEM[name]); return "opened " + name
    app, appid = find(name, loose=kind == "open")      # a misheard name may be guessed for opening, never for the rest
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
