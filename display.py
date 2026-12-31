"""Jarvis's full-screen display: a see-through layer over the whole screen, drawn by the graphics chip (Qt Quick).

It runs as its own program, so a graphics problem can never stop Jarvis. jarvis.py sends it one JSON message per line:
  {"mode": "full" | "hidden", "status": ..., "heard": ..., "said": ..., "level": 0..1, "cards": [...], "step": ...}
Clicks and keys pass straight through it. As soon as you (or Jarvis's hands) use the mouse or keyboard it slips to the
side, so it never covers your work, and it comes back the next time you call Jarvis. Screenshots don't contain it."""
import ctypes, json, os, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
COLOURS = {"idle": ("#38e1ff", "#2f6bff", "#b45aff"), "work": ("#5b8cff", "#8a4dff", "#38e1ff"),
           "approval": ("#ffbe3c", "#ff8c1e", "#ffe68c"), "reminder": ("#ffd25a", "#ff963c", "#78dcff"),
           "error": ("#ff5548", "#ff2850", "#ff966e"), "offline": ("#3cffaa", "#14c88c", "#78ffdc")}


class Display:
    """jarvis.py's side: starts the program and sends it messages. Everything fails quietly."""
    def __init__(self):
        import queue, subprocess
        self.q, self.p, self.last, self.fails = queue.Queue(maxsize=200), None, {}, 0
        self.sub = subprocess
        threading.Thread(target=self._run, daemon=True).start()

    def alive(self):
        return self.p is not None and self.p.poll() is None

    def send(self, **m):
        m = {k: v for k, v in m.items() if k == "step" or self.last.get(k) != v}     # only what changed
        if not m:
            return
        self.last.update({k: v for k, v in m.items() if k != "step"})
        try:
            self.q.put_nowait(m)
        except Exception:
            pass

    def _run(self):
        while self.fails < 4:
            m = self.q.get()
            try:
                if not self.alive():
                    self.fails += 1
                    self.p = self.sub.Popen([sys.executable, os.path.join(HERE, "display.py")], stdin=self.sub.PIPE,
                                            stdout=self.sub.DEVNULL, stderr=self.sub.DEVNULL, creationflags=0x08000000)
                    m = {**self.last, **m}
                self.p.stdin.write((json.dumps(m) + "\n").encode()); self.p.stdin.flush()
            except OSError:
                pass


def idle_seconds():
    class Last(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
    s = Last(ctypes.sizeof(Last), 0); ctypes.windll.user32.GetLastInputInfo(ctypes.byref(s))
    return ((ctypes.windll.kernel32.GetTickCount() - s.tick) & 0xffffffff) / 1000


def main():
    from PySide6.QtCore import QObject, QTimer, QUrl, Signal
    from PySide6.QtGui import QGuiApplication, QSurfaceFormat
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuick import QQuickWindow
    f = QSurfaceFormat(); f.setAlphaBufferSize(8); QSurfaceFormat.setDefaultFormat(f)
    QQuickWindow.setDefaultAlphaBuffer(True)
    app = QGuiApplication(sys.argv); app.setQuitOnLastWindowClosed(False)
    eng = QQmlApplicationEngine(); eng.load(QUrl.fromLocalFile(os.path.join(HERE, "ui", "display.qml")))
    if not eng.rootObjects():
        sys.exit(1)
    win = eng.rootObjects()[0]
    g = app.primaryScreen().geometry()
    win.setGeometry(g.x(), g.y(), g.width(), g.height() - 1)      # one line short: a true full-screen window mutes notifications
    user32 = ctypes.windll.user32
    user32.SetWindowDisplayAffinity.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    if "--visible-to-screenshots" not in sys.argv:
        user32.SetWindowDisplayAffinity(int(win.winId()), 0x11)

    class Inbox(QObject):
        got = Signal(dict)
    box, st = Inbox(), {"want": "hidden", "since": 0.0}

    def take(m):
        if "mode" in m and m["mode"] != st["want"]:
            st["want"], st["since"] = m["mode"], time.time(); win.setProperty("mode", m["mode"])
        for k in ("status", "heard", "said", "note", "level", "busy"):
            if k in m:
                win.setProperty(k, m[k])
        if "cards" in m:
            win.setProperty("cards", m["cards"])
        if "look" in m:
            for k, c in zip("abc", COLOURS.get(m["look"], COLOURS["idle"])):
                win.setProperty(k, c)
        if "step" in m:
            win.step(m["step"]) if m["step"] else win.finishSteps()

    def tick():
        now = time.localtime()
        win.setProperty("clock", time.strftime("%I:%M %p", now).lstrip("0")); win.setProperty("day", time.strftime("%A, %d %B", now).replace(" 0", " "))
        # Someone is using the mouse or keyboard since the display opened: get out of the way.
        if st["want"] == "full" and win.property("mode") == "full" and time.time() - st["since"] > 1.2 and idle_seconds() < 0.4:
            win.setProperty("mode", "side")

    def read():
        for line in sys.stdin.buffer:
            try:
                box.got.emit(json.loads(line))
            except ValueError:
                pass
        os._exit(0)                                               # Jarvis has gone
    box.got.connect(take)
    timer = QTimer(); timer.timeout.connect(tick); timer.start(200); tick()
    threading.Thread(target=read, daemon=True).start()
    if "--grab" in sys.argv:                                      # for testing: a picture of the display itself
        out = sys.argv[sys.argv.index("--grab") + 1]
        QTimer.singleShot(3500, lambda: (win.grabWindow().save(out), print("fps-ok", flush=True)))
    app.exec()


if __name__ == "__main__":
    main()
