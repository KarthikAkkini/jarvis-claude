"""Jarvis's eyes and hands, as tools for Claude Code (an MCP server). Claude Code is the brain; this is the body.

brain.py starts Claude Code with this server, so when you ask Jarvis for something on the PC, Claude Code itself
looks at the screen, clicks, types, scrolls and switches apps, step by step, the way Freefall's planner does,
and can keep going for bigger multi-step jobs.

Tools: look, click, type_text, press_key, scroll, switch_to_app, open_website, wait.
Safety gate, here in the tools, whatever the model decides:
  - every click shows the lens first; moving the mouse or pressing Esc cancels it (and ends the job)
  - sending, posting, deleting, buying, paying, submitting... needs confirmed=true, which Claude may only pass
    after asking Karthik out loud and hearing yes
  - never types into a password box, never types passwords, card numbers or codes
  - never clicks, types or presses keys in the Claude app; only a fixed list of keys (no Alt+F4, no Ctrl+W)
Speaks MCP (JSON-RPC 2.0, one message per line) over stdin and stdout; logs go to jarvis_mcp.log.
"""
import base64, io, json, logging, os, re, sys, threading, time, tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
logging.basicConfig(filename=os.path.join(HERE, "jarvis_mcp.log"), level=logging.INFO, format="%(asctime)s %(message)s")
import agent, instant, screen

MAX_ITEMS = 160
# Apps where Enter after typing sends a message or a post (so it needs Karthik's OK). In Notepad, Word and the like
# Enter is just a new line.
SENDS = {"brave", "chrome", "msedge", "firefox", "opera", "vivaldi", "arc", "whatsapp", "discord", "slack", "teams",
         "ms-teams", "telegram", "signal", "outlook", "olk", "messenger", "skype", "zoom", "instagram"}
AFTER = {"window": 0.5, "click": 0.5, "type_text": 0.2, "press_key": 0.5, "scroll": 0.3, "switch_to_app": 0.4, "open_website": 1.8}
screen.LENS_TIME = 0.6     # the lens before each click: long enough to see and cancel, short enough to feel quick
ITEMS = os.path.join(os.environ.get("TEMP", HERE), "jarvis_items.json")   # the last look's numbers, between requests
KEYS = ("enter tab escape backspace delete space up down left right home end pageup pagedown ctrl+l ctrl+f ctrl+t "
        "ctrl+a ctrl+c ctrl+v ctrl+z alt+left alt+right ctrl+tab ctrl+shift+tab shift+enter f5").split()

TOOLS = [
    {"name": "look", "description": "See the screen now: a screenshot with a gold number on every clickable thing, plus "
     "the numbered list (kind and name) and the window in front. Call it at the start. Every action below already "
     "returns a fresh look afterwards, so don't call look again after an action. Do several quick steps in a row "
     "without narrating each one.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "click", "description": "Click a numbered thing from the latest look. A lens shows the target for a moment "
     "first; if Karthik moves the mouse or presses Esc the click is cancelled and you must stop the job. Pass "
     "confirmed=true only after Karthik said yes out loud to this exact action (needed to send, post, delete, buy, pay, "
     "submit, accept terms or change account settings).", "inputSchema": {"type": "object", "properties": {
        "n": {"type": "integer"}, "kind": {"type": "string", "enum": ["click", "double", "right"]},
        "confirmed": {"type": "boolean"}}, "required": ["n"]}},
    {"name": "type_text", "description": "Type text. With n it first clicks that numbered text box; without n it types "
     "where the cursor is. Never passwords, card numbers or codes: Karthik types those himself.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}, "n": {"type": "integer"},
                                                      "confirmed": {"type": "boolean"}}, "required": ["text"]}},
    {"name": "press_key", "description": "Press one key or shortcut: " + ", ".join(KEYS) + ". Enter right after typing "
     "in a message or comment box sends it, so it needs confirmed=true (search and address bars don't).",
     "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}, "confirmed": {"type": "boolean"}},
                     "required": ["key"]}},
    {"name": "scroll", "description": "Scroll the window in front (or over numbered thing n).",
     "inputSchema": {"type": "object", "properties": {"direction": {"type": "string", "enum": ["up", "down"]},
                                                      "amount": {"type": "integer", "description": "1-10 notches"},
                                                      "n": {"type": "integer"}}, "required": ["direction"]}},
    {"name": "switch_to_app", "description": "Bring an app's open window to the front (for example Brave, Chrome, "
     "Notepad, File Explorer), starting the app if it isn't open. Use this instead of clicking the taskbar. "
     "Not the Claude app.", "inputSchema": {"type": "object", "properties": {"app": {"type": "string"}},
                                           "required": ["app"]}},
    {"name": "window", "description": "Minimise, maximise or close an app's window by name (for example Brave, "
     "Notepad), or 'this' for the window in front. Close works like its X button, so the app can still ask to save. "
     "Never the Claude app.", "inputSchema": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["minimize", "maximize", "close"]}, "app": {"type": "string"}},
        "required": ["action", "app"]}},
    {"name": "open_website", "description": "Go to a web address in the browser that is in front (Ctrl+L, the "
     "address, Enter). Switch to the browser first.", "inputSchema": {"type": "object", "properties": {
        "url": {"type": "string"}}, "required": ["url"]}},
    {"name": "wait", "description": "Wait for a page or app to load (up to 5 seconds).",
     "inputSchema": {"type": "object", "properties": {"seconds": {"type": "number"}}}},
]


class Body:
    def __init__(self, root):
        self.s = screen.Agent(root)
        self.items, self.typed_in = [], None        # the latest numbered things; the box last typed into
        self.app = ""                               # the app in front at the latest look

    def item(self, n):
        if n is None:
            return None
        if not self.items:                          # a new request starts new tools: use the last look if recent
            try:
                if time.time() - os.path.getmtime(ITEMS) < 120:
                    with open(ITEMS, encoding="utf-8") as f:
                        self.items = json.load(f)
            except (OSError, ValueError):
                pass
        if not self.items:
            raise ValueError("call look first")
        if not 1 <= int(n) <= len(self.items):
            raise ValueError("no thing numbered %s on the latest look; call look again" % n)
        return self.items[int(n) - 1]

    def look(self):
        lk = self.s.look()
        items = sorted([i for i in (lk.get("items") or []) if i["n"] or i["t"] not in agent.WEAK_KINDS],
                       key=lambda i: (i["r"][1] // 12, i["r"][0]))[:MAX_ITEMS]
        shot = {}
        for _ in range(3):                          # a page that is still loading can make one try fail
            shot = self.s.eyes.ask("shot " + agent.SHOT)
            if shot.get("ok"):
                break
            logging.info("screenshot failed: %s", str(shot)[:200]); time.sleep(0.7)
        if not shot.get("ok"):
            return [text("Couldn't take a screenshot (%s). Wait a moment and look again." % str(shot.get("error", ""))[:100])]
        self.items = items
        try:
            with open(ITEMS, "w", encoding="utf-8") as f:
                json.dump(items, f)
        except OSError:
            pass
        lines = "\n".join("[%d] %s %s%s" % (n, i["t"], json.dumps(i["n"][:60]), " (password box)" if i.get("p") else "")
                          for n, i in enumerate(items, 1))
        self.app = (shot.get("app") or "").lower()
        head = "Window in front: %s (%s)" % (json.dumps(shot.get("window") or ""), shot.get("app") or "?")
        if lk.get("claude"):
            head += "\nThe Claude app is in front: you can't act in it. Use switch_to_app to go to the app you need."
        png = agent.badges(agent.SHOT, items, shot.get("screen") or [0, 0, 0, 0])
        return [text(head + "\nNumbered things:\n" + (lines or "(none found: the app may not report its buttons)")),
                {"type": "image", "data": base64.b64encode(jpeg(png)).decode(), "mimeType": "image/jpeg"}]

    def click(self, n, kind="click", confirmed=False):
        it = self.item(n)
        if agent.RISKY.search(it["n"] or "") and not confirmed:
            return needs_ok("click %s" % json.dumps(it["n"]))
        said = self.s.click(it, {"double": "dclick", "right": "rclick"}.get(kind, "click"))
        self.typed_in = None
        if self.s.last != "clicked":
            return "CANCELLED by Karthik (%s). Stop the job now and tell him you stopped." % self.s.last \
                if self.s.last not in ("refused",) else "Click refused: " + (said or "not allowed there")
        return "Clicked %s." % json.dumps(it["n"] or "it")

    def type_text(self, words, n=None, confirmed=False):
        it = self.item(n)
        if it is not None and it.get("p"):
            return "Refused: that's a password box. Ask Karthik to type it himself."
        if agent.SECRET.search(words) or (it is not None and agent.SECRET.search(it["n"] or "")):
            return "Refused: that looks like a password or a code. Ask Karthik to type it himself."
        if it is not None:
            r = self.click(n, confirmed=True)
            if not r.startswith("Clicked"):
                return r
            time.sleep(0.25)
        r = self.s.eyes.ask("type %s %d" % (base64.b64encode(words.encode()).decode(), os.getpid()))
        if not r.get("ok"):
            return "Typing refused: %s" % r.get("refused")
        self.typed_in = (it["n"] if it else "") or ""
        return "Typed."

    def press_key(self, key, confirmed=False):
        k = key.lower().replace(" ", "")
        if k not in KEYS:
            return "That key isn't allowed. Allowed: " + ", ".join(KEYS)
        if (k == "enter" and self.typed_in is not None and self.app in SENDS and not agent.SAFE_FIELD.search(self.typed_in)
                and not confirmed):
            return needs_ok("press Enter, which sends what you typed")
        r = self.s.eyes.ask("key %s %d" % (k, os.getpid()))
        self.typed_in = None if k == "enter" else self.typed_in
        return "Pressed %s." % k if r.get("ok") else "Refused: %s" % r.get("refused")

    def scroll(self, direction, amount=5, n=None):
        it = self.item(n)
        if it is not None:
            x, y = it["r"][0] + it["r"][2] // 2, it["r"][1] + it["r"][3] // 2
        else:
            sc = self.s.look().get("screen") or [0, 0, 1920, 1080]
            x, y = sc[0] + sc[2] // 2, sc[1] + sc[3] // 2
        notches = max(1, min(10, int(amount or 5))) * (1 if direction == "down" else -1)
        r = self.s.eyes.ask("scroll %d %d %d" % (x, y, notches))
        return "Scrolled %s." % direction if r.get("ok") else "Scroll failed."

    def switch_to_app(self, app):
        name = app.lower().strip()
        if "claude" in name:
            return "Not allowed: the Claude app stays with Karthik."
        key = name.replace("google ", "").replace(" browser", "").strip()
        r = self.s.eyes.ask("focus " + key)
        if r.get("ok"):
            return "In front now: " + str(r.get("window", ""))
        if not r.get("found"):
            said = str(instant.run("open", instant.ALIAS.get(name, name)))
            for _ in range(12):
                time.sleep(0.8)
                r = self.s.eyes.ask("focus " + key)
                if r.get("ok"):
                    return "Opened; in front now: " + str(r.get("window", ""))
            return "Tried to open it (%s) but no window came to the front." % said[:80]
        return "Its window exists but Windows kept it behind. Ask Karthik to click it in the taskbar."

    def open_website(self, url):
        if not re.match(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?$", url, re.I):
            return "That isn't a web address."
        for cmd in ("key ctrl+l", "type " + base64.b64encode(url.encode()).decode(), "key enter"):
            r = self.s.eyes.ask("%s %d" % (cmd, os.getpid()))
            if not r.get("ok"):
                return "Refused: %s (is the browser in front?)" % r.get("refused")
            time.sleep(0.15)
        self.typed_in = None
        return "Opened %s. Wait a moment, then look." % url

    def call(self, name, a):
        r = self.act(name, a)
        if name in AFTER and isinstance(r, str) and not r.startswith(("NEEDS", "CANCELLED", "Refused", "That ", "Not allowed")):
            time.sleep(AFTER[name])               # let the screen settle, then show it: no separate look needed
            return [text(r)] + self.look()
        return r

    def act(self, name, a):
        if name == "look":
            return self.look()
        if name == "click":
            return self.click(a.get("n"), a.get("kind", "click"), bool(a.get("confirmed")))
        if name == "type_text":
            return self.type_text(str(a.get("text", "")), a.get("n"), bool(a.get("confirmed")))
        if name == "press_key":
            return self.press_key(str(a.get("key", "")), bool(a.get("confirmed")))
        if name == "scroll":
            return self.scroll(a.get("direction", "down"), a.get("amount", 5), a.get("n"))
        if name == "switch_to_app":
            return self.switch_to_app(str(a.get("app", "")))
        if name == "open_website":
            return self.open_website(str(a.get("url", "")))
        if name == "window":
            app = str(a.get("app", "")).lower().replace("google ", "").replace(" browser", "").strip()
            if "claude" in app:
                return "Not allowed: the Claude app stays with Karthik."
            how = {"minimize": "min", "maximize": "max", "close": "close"}.get(str(a.get("action")), "min")
            r = self.s.eyes.ask("window %s %s" % (how, app or "this"))
            return ("%s: %s" % (a.get("action"), r.get("window", ""))) if r.get("ok") else "No open window found for " + app
        if name == "wait":
            time.sleep(max(0.2, min(5.0, float(a.get("seconds") or 2)))); return "Waited."
        raise ValueError("unknown tool " + name)


def jpeg(png):
    """Smaller than PNG, so each look reaches Claude faster."""
    from PIL import Image
    buf = io.BytesIO(); Image.open(io.BytesIO(png)).convert("RGB").save(buf, "JPEG", quality=72)
    return buf.getvalue()


def text(s):
    return {"type": "text", "text": s}


def needs_ok(what):
    return ("NEEDS KARTHIK'S OK: you want to %s. Ask him out loud in one short question and end your turn. Only if he "
            "says yes, call again with confirmed=true." % what)


def serve(body):
    out_lock = threading.Lock()

    def send(msg):
        with out_lock:
            sys.stdout.write(json.dumps(msg) + "\n"); sys.stdout.flush()

    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        mid, method = m.get("id"), m.get("method")
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": m.get("params", {}).get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}}, "serverInfo": {"name": "jarvis", "version": "1.0"}}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            p = m.get("params", {}); name, args = p.get("name"), p.get("arguments") or {}
            t = time.time()
            try:
                r = body.call(name, args)
                content = r if isinstance(r, list) else [text(str(r))]
                err = False
            except Exception as e:
                logging.exception("tool %s", name); content, err = [text("Error: %s" % e)], True
            logging.info("tool %s %s -> %s (%.1fs)", name, {k: v for k, v in args.items() if k != "text"},
                         content[0].get("text", "")[:80].replace("\n", " "), time.time() - t)
            send({"jsonrpc": "2.0", "id": mid, "result": {"content": content, "isError": err}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "unknown method"}})
    os._exit(0)


if __name__ == "__main__":
    root = tk.Tk(); root.withdraw()            # the lens is drawn from this process's own (hidden) Tk root
    threading.Thread(target=serve, args=(Body(root),), daemon=True).start()
    root.mainloop()
