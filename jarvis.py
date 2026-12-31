"""Hey Jarvis: wake word + Iron Man style screen in front of the Claude desktop app.

Say "Hey Jarvis" -> the screen appears -> the script presses "Talk to Claude".
The conversation, the voice and the work all happen in the Claude chat that is open.
Approvals are never pressed here: Claude is brought forward so you can decide.
"""
import ctypes, datetime, glob, json, logging, math, os, queue, re, socket, subprocess, sys, threading, time
import tkinter as tk
import numpy as np
import voice_filter as vf
import speaker as sp
import instant
import hud
import offline
import jot
import screen
import agent
import quick as quickcmd
import brain
import calls
import display
import mail

HERE = os.path.dirname(os.path.abspath(__file__))
WAKE_THRESHOLD = 0.3      # raise to 0.5 if it wakes by mistake, lower to 0.2 if it misses you
SHRINK_AFTER = 4          # seconds before the big screen moves into the corner during a call
QUIET_HANGUP = 180        # seconds of silence before the call is ended for you
SPEECH_LEVEL = 500        # microphone level that counts as sound
OFFLINE_MODE = True        # no internet: Jarvis talks on its own (local model + offline voice)
OFFLINE_QUIET = 40         # a chat with Jarvis ends after this many seconds without a word meant for it
TALK_PAUSE = 8             # you've finished talking after this many quiet blocks of 80 ms (8 = 0.64 s)
WATCH_MAIL = True          # look for new email that matters and offer to help ("stop watching my email" turns it off)
FULL_SCREEN = True         # the big see-through display when Jarvis wakes (display.py); False: only the orb
MAIL_EVERY = 600           # seconds between checks; none while you're away from the laptop
MINIMIZE_ON_WAKE = True    # after "Hey Jarvis" connects, Claude's window goes to the taskbar (the call keeps running)
CHAT_FIRST = True        # "Hey Jarvis" starts the call in START_MODE; say "Jarvis, switch to Code / Chat" to move.
                          # False: the call starts in whatever chat or session is on screen, as before.
START_MODE = "code"       # "code": straight into Claude Code (it can work on the PC). "chat": a fresh Claude chat first.
                          # Code calls go only to the Code session named in jarvis_session.txt ("Jarvis voice calls");
                          # without that session Jarvis opens a fresh chat instead.
ONLINE_VOICE = "jarvis"       # "app": online, the Claude app's own voice call (Claude's real voice).
                          # "jarvis": Jarvis talks in its own voice and Claude thinks in the background
                          # (needs Claude Code installed and signed in). "app": the Claude app's own voice call.
                          # Say "switch to Claude Code" during a Jarvis-voice chat for a full Claude app call.
BARGE_IN = True            # talk over Jarvis and it stops speaking and listens (Jarvis-voice mode)
BARGE_MARGIN = 0.08        # how much surer than usual the voice check must be while Jarvis is talking
WAKE_REPLY = "Yes?"        # said in Jarvis's voice as soon as it hears its name, before the Claude call connects ("" for none)
CONNECT_WAIT = 40         # seconds to wait for a Code call to show up before saying it did not start
RATE, CHUNK = 16000, 1280
YES_FILE = os.path.join(os.environ.get("TEMP", HERE), "jarvis_yes")    # touched when you say yes (jarvis_mcp.py checks it)
# Half a sentence: wait a moment for the rest instead of answering it.
UNFINISHED = re.compile(r"(\b(and|or|but|because|the|a|an|to|of|for|with|my|if|um|uh|from|your)\W*|,\s*|\.\.\.\s*|\u2026\s*)$", re.I)
HEY = re.compile(r"^\W*(hey|ok|okay)\W+j[ae]r?v[a-z]+\b", re.I)
# Names it should hear right. The "open X, close X" wording helps it tell "close" from "Claude".
HOTWORDS = "Jarvis, open Brave, close Brave, close Chrome, Claude, Karthik, Gmail, WhatsApp, Instagram, Photoshop, CapCut, DaVinci Resolve"
MAIL_SWITCH = re.compile(r"\b(stop|don'?t|pause|start|resume|keep)\b.{0,20}\b(watch|check|monitor|read)(ing)?\b.{0,20}\be-?mails?\b", re.I)
KEY, CYAN, DIM, GOLD, RED = "#010203", "#38e1ff", "#0e5c73", "#ffb43a", "#ff5548"

logging.basicConfig(filename=os.path.join(HERE, "jarvis.log"), level=logging.INFO,
                    format="%(asctime)s %(message)s")
# A crash in a background thread goes to the log (pythonw has no window to print it in).
threading.excepthook = lambda a: logging.error("thread %s crashed", a.thread.name if a.thread else "?", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


class Bridge:
    """Talks to claude_bridge.ps1, which finds the buttons in the Claude window."""
    TIMEOUT = 45                 # a Claude window that stops answering must not freeze Jarvis for good

    def __init__(self):
        self.lock = threading.Lock()
        self.start()

    def start(self):
        self.p = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             os.path.join(HERE, "claude_bridge.ps1")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.out = queue.Queue()
        threading.Thread(target=self.read, args=(self.p, self.out), daemon=True).start()

    @staticmethod
    def read(p, out):
        for line in p.stdout:
            out.put(line)
        out.put(None)

    def ask(self, cmd):
        with self.lock:
            try:
                self.p.stdin.write(cmd + "\n"); self.p.stdin.flush()
                line = self.out.get(timeout=self.TIMEOUT)
                if line is None:
                    raise OSError("it exited")
                return json.loads(line, strict=False)
            except queue.Empty:
                logging.info("bridge: no answer to %s in %d s, restarting it", cmd.split()[0], self.TIMEOUT)
                try:
                    self.p.kill()
                except OSError:
                    pass
                self.start()
                return {"ok": False, "error": "The Claude window stopped answering"}
            except (OSError, ValueError) as e:
                if self.p.poll() is not None:
                    self.start()
                return {"ok": False, "error": f"Bridge stopped: {e}"}


def load_wake():
    import openwakeword
    from openwakeword.model import Model
    root = os.path.dirname(openwakeword.__file__)
    path = glob.glob(os.path.join(root, "**", "hey_jarvis*.onnx"), recursive=True)[0]
    return Model(wakeword_models=[path], inference_framework="onnx")


class Jarvis:
    def __init__(self, dry=False):
        self.dry = dry
        self.state, self.note = "loading", ""
        self.level, self.last_sound = 0.0, time.time()
        self.stop_call = threading.Event()
        self.wake = threading.Event()
        self.reopen = threading.Event()
        self.switch, self.switch_to, self.mode = threading.Event(), None, None
        self.bridge = Bridge()
        self.cbrain, self.claude_ok, self.force_app = None, None, None
        self.hearing = False                  # you are in the middle of a sentence
        self.news, self.opening, self.skips, self.talk_at = [], None, 0, 0.0    # emails to mention; the one being mentioned
        self.show = display.Display() if FULL_SCREEN and not dry else None
        self.heard, self.said, self.working, self.told = "", "", False, []      # what the display shows
        self.voice = None                     # Jarvis's own voice, loaded in the background (load_voice)
        if ONLINE_VOICE == "jarvis" and not dry:
            self.cbrain = brain.ClaudeBrain()     # is Claude Code signed in? checked once, in the background
            threading.Thread(target=self.check_claude, daemon=True).start()
        self.root = r = tk.Tk()
        r.overrideredirect(True); r.attributes("-topmost", True)
        r.configure(bg=KEY); r.attributes("-transparentcolor", KEY)
        self.c = tk.Canvas(r, bg=KEY, highlightthickness=0); self.c.pack(fill="both", expand=True)
        self.c.bind("<Button-1>", self.click)
        self.c.bind("<Button-3>", lambda e: self.quit())
        self.size = None
        self.screen = screen.Agent(r)         # "click Save", "show numbers": the screen agent (screen.py)
        self.task, self.answers = None, queue.Queue()
        self.qk = quickcmd.Quick(self.screen.eyes)      # "next tab", "zoom in", "again": instant, no AI (quick.py)   # a step-by-step screen task (agent.py) and your spoken yes/no
        threading.Thread(target=self.listen, daemon=True).start()
        threading.Thread(target=self.control, daemon=True).start()
        self.draw()

    # ---- background work
    def listen(self):
        """Keeps the microphone open for good: reopens it after each call and if sound stops."""
        try:
            import sounddevice as sd
            model = load_wake()
        except Exception as e:
            logging.exception("setup"); self.state, self.note = "error", str(e)[:60]; return
        self.ears, self.owner, self.phrases = None, None, queue.Queue(maxsize=3)
        self.offq, self.voice, self.brain = queue.Queue(maxsize=4), None, None
        threading.Thread(target=self.load_voice, daemon=True).start()   # ready for the "Yes?" on the first wake
        threading.Thread(target=self.check_phrases, daemon=True).start()
        threading.Thread(target=self.reminder_clock, daemon=True).start()
        threading.Thread(target=self.mail_clock, daemon=True).start()
        first = True
        while True:
            try:
                if not first:                 # forget the old connection and look for devices again
                    with offline.AUDIO:       # never while Jarvis is speaking: that crashed it
                        sd._terminate(); sd._initialize()
                self.reopen.clear()
                why = self.hear(sd, model)
                logging.info("microphone reopening: %s", why)
            except Exception as e:
                logging.info("microphone problem, retrying: %s", e); time.sleep(2)
            first = False

    def hear(self, sd, model):
        q = queue.Queue(); model.reset()
        cut, recent = sp.Segmenter(), []
        # Conversation gets its own cutter: whole sentences, until you pause for TALK_PAUSE (up to 15 s).
        talk, hush_until = sp.Segmenter(pause=TALK_PAUSE, longest=190, overlap=0, vad=cut.vad), 0.0
        barge = {"ok": False, "checking": False, "at": 0}   # you talking over Jarvis (barge-in)
        opened = report = last_real = time.time(); near = 0.0
        blocks, loud, best = 0, 0.0, 0.0
        with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK,
                            callback=lambda d, *_: q.put(d[:, 0].copy())):
            if self.state == "loading":
                self.state = "idle"
            logging.info("listening")
            while True:
                if self.reopen.is_set():
                    return "call ended"
                try:
                    x = q.get(timeout=2)
                except queue.Empty:
                    return "no sound arriving"
                now = time.time()
                if x.any():
                    last_real = now
                elif now - last_real > 4:
                    return "only silence arriving"
                rms = float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))
                self.level += (min(rms / 4000, 1) - self.level) * 0.4
                if rms > SPEECH_LEVEL:
                    self.last_sound = now
                score = float(max(model.predict(x).values()))
                recent = (recent + [x])[-20:]            # last 1.6 s, for the voice check
                talking = cut.speech(x)
                phrase = cut.add(x, talking)
                v = self.voice
                if self.state == "offline" and BARGE_IN and self.owner and self.ears and (
                        (v is not None and v.busy()) or now < hush_until or barge["ok"]):
                    # Jarvis is talking, but you may talk over it: keep listening, and as soon as about a second
                    # of it is clearly your voice (not Jarvis's own, coming back through the speakers),
                    # Jarvis goes quiet and what you say becomes the next request.
                    if barge.pop("trim", False) and talk.seg:
                        talk.seg = talk.seg[-15:]        # keep your words only: drop Jarvis's voice from before them
                    said = talk.add(x, talking)
                    if talk.seg and len(talk.seg) >= 12 and not barge["ok"] and not barge["checking"] and len(talk.seg) - barge["at"] >= 6:
                        barge["checking"], barge["at"] = True, len(talk.seg)
                        threading.Thread(target=self.barge_check, args=(np.concatenate(talk.seg[-15:]), barge, v), daemon=True).start()
                    if said is not None:
                        if not barge["ok"]:
                            said = None                  # only Jarvis's own voice: drop it
                        barge.update(ok=False, at=0)
                    if v is not None and v.busy():
                        hush_until = now + 0.5
                elif (v is not None and v.busy()) or now < hush_until:
                    # Jarvis is speaking (or just stopped): the mic is hearing Jarvis, not you. Drop it.
                    if v is not None and v.busy():
                        hush_until = now + 0.5
                    talk.reset(); said = None
                else:
                    said = talk.add(x, talking)
                self.hearing = bool(talk.seg)
                # Offline chat and calls: whole sentences. Idle: short phrases, only to spot "Jarvis".
                if said is not None and self.state == "offline":
                    try:
                        self.offq.put_nowait(said)
                    except queue.Full:
                        pass
                if self.ears and self.owner and ((said is not None and self.state == "live" and CHAT_FIRST) or
                                                 (phrase is not None and self.state == "idle")):
                    try:
                        self.phrases.put_nowait((said if self.state == "live" else phrase, 0.0))
                    except queue.Full:
                        pass
                if self.owner and self.ears:
                    # Voice checks take a moment, so they run in check_phrases and never hold up listening.
                    # never while Jarvis is talking: its own voice saying "Jarvis" is not you
                    if score >= WAKE_THRESHOLD and self.state in ("idle", "live") and now - near > 1.5 and now >= hush_until:
                        near = now
                        try:
                            self.phrases.put_nowait((np.concatenate(recent), score))
                        except queue.Full:
                            pass
                    score = 0.0
                blocks, loud, best = blocks + 1, max(loud, rms), max(best, score)
                # Levels only, never audio: every 5 s for the first minute, then every 5 min.
                if now - report > (5 if now - opened < 60 else 300):
                    logging.info("mic: %d blocks in %.0f s, loudest %.0f, best score %.2f, waiting %d (%s)",
                                 blocks, now - report, loud, best, q.qsize(), self.state)
                    report, blocks, loud, best = now, 0, 0.0, 0.0
                if score >= WAKE_THRESHOLD and self.state in ("idle", "live") and self.is_owner(model, score):
                    # Also accepted while "live": the call may just have been closed.
                    logging.info("wake word, score %.2f (%s)", score, self.state)
                    self.last_sound = now; model.reset(); self.wake.set()
                elif score >= 0.15 and now - near > 2:
                    near = now; logging.info("near miss, score %.2f (%s)", score, self.state)

    def busy(self):
        return os.path.exists(vf.BUSY) and time.time() - os.path.getmtime(vf.BUSY) < 900

    def check_phrases(self):
        """Wakes for "Jarvis" inside any phrase, if the voice matches. Other voices are dropped unread."""
        stamp = None
        while True:
            try:
                new = os.path.getmtime(sp.FILE) if os.path.exists(sp.FILE) else None
                if new != stamp:
                    self.owner = sp.Owner() if new else None; stamp = new
                    if new and not self.ears:
                        self.ears = sp.Ears()
                    logging.info("any-phrase wake %s", "on" if new else "off")
                try:
                    a, wscore = self.phrases.get(timeout=2)
                    hey = wscore > 0
                except queue.Empty:
                    continue
                ready = ("idle", "live") if hey else ("idle",)   # "hey" also counts just after a call closes
                if not hey and self.state == "live" and CHAT_FIRST and not self.busy():
                    # On a call: only the owner's voice can move it between Chat and Code.
                    v = self.owner.score(self.ears.embed(a))
                    if v < self.owner.limit:
                        logging.info("call phrase: voice %.2f too low (needs %.2f), mode %s", v, self.owner.limit, self.mode)
                    else:
                        text = self.ears.words(a, "Jarvis Claude Code chat Gmail Photoshop GitHub CapCut Chrome Resolve")
                        jot.log("online", "Karthik", text)
                        j = jot.parse(text)
                        if j:
                            threading.Thread(target=lambda j=j: self.speak(jot.run(*j), "jot %s" % j[0]), daemon=True).start()
                            continue
                        if self.screen.busy() and screen.CANCEL.fullmatch(text):
                            self.screen.cancel(); continue          # "stop" while the lens is up: no click
                        cmd = None if self.ears.switch_for(text) else (instant.parse(text) or screen.parse(text))   # a clear "switch to Code" wins
                        if cmd:                  # "open Photoshop", "move the cursor left": done here at once, no wait for Claude
                            threading.Thread(target=self.do_instant, args=(cmd,), daemon=True).start()
                            continue
                        want = self.ears.switch_for(text, self.mode)
                        logging.info("call phrase: voice %.2f ok, switch asked: %s, mode %s", v, want, self.mode)
                        if want and want != self.mode and self.state == "live":
                            logging.info("asked to switch to %s", want)
                            self.switch_to = want; self.switch.set()
                    continue
                if self.task is not None and self.state in ("idle", "connecting"):
                    # A screen task is running with no call: your answers ("yes", "stop") go straight to it.
                    if self.owner.score(self.ears.embed(a)) >= self.owner.limit:
                        text = self.ears.words(a).strip()
                        if len(re.sub(r"\W", "", text)) >= 2:
                            jot.log("offline", "Karthik", text); self.task_hears(text, self.speak)
                    continue
                if self.state not in ready or self.busy():
                    continue
                call = calls.on_call() if self.state == "idle" else None
                if call == "claude":
                    continue                      # you're talking to Claude: one assistant at a time (click the orb for Jarvis)
                t = time.time(); p = self.owner.score(self.ears.embed(a))
                if p < self.owner.limit:
                    continue
                # The wake-word model alone also fires on "my Jarvis project": unless it is very sure, the words
                # must show you are talking to Jarvis ("Hey Jarvis", "Jarvis, ...").
                heard = self.ears.words(a, fast=True)
                # On a call with anyone else, only a clear "Hey Jarvis" counts, not your talk with them.
                yes = bool(HEY.search(heard)) if call else (hey and wscore >= 0.7) or sp.addressed(heard, strict=hey)
                logging.info("phrase check: voice %.2f (needs %.2f), name heard %s, %.1f s", p, self.owner.limit, yes, time.time() - t)
                if yes and self.state in ready:
                    self.last_sound = time.time(); self.wake.set()
            except Exception:
                logging.exception("phrase check"); time.sleep(5)

    def is_owner(self, model, score):
        """True if no voice was taught, or if this sounds like the taught voice."""
        if self.busy():
            return False                     # the voice setup window is recording
        try:
            stamp = os.path.getmtime(vf.FILE)
        except OSError:
            return True
        if stamp != getattr(self, "stamp", None):
            self.filter, self.stamp = vf.Filter(), stamp
        p = self.filter.score(vf.features(model)); ok = p >= self.filter.limit
        logging.info("voice match %.2f (needs %.2f), wake score %.2f", p, self.filter.limit, score)
        return ok

    def control(self):
        if not self.dry and ONLINE_VOICE != "jarvis" and self.bridge.ask("status").get("call"):
            self.wake.set()                      # started during a call: show the screen for it
        # In Jarvis-voice mode a running Claude call is left alone: Jarvis stays silent until it ends.
        while True:
            self.wake.wait(); self.wake.clear(); self.stop_call.clear()
            self.state, self.note = "connecting", ""
            # A single slow check is not "no internet": look again with more patience before going offline.
            if OFFLINE_MODE and not self.dry and not offline.online() and not offline.online(timeout=4):
                self.offline_chat(); continue
            if ONLINE_VOICE == "jarvis" and not self.dry and not self.force_app and self.claude_ready():
                if calls.on_call(0) == "claude":
                    self.hang_up()               # you clicked the orb during a Claude call: one voice only
                self.offline_chat(cloud="claude"); continue
            start_mode, self.force_app = self.force_app or START_MODE, None
            if WAKE_REPLY and not self.dry and self.voice is not None and not self.bridge.ask("status").get("call"):
                self.voice.say(WAKE_REPLY)       # heard you: a quick word in Jarvis's voice before Claude picks up
            if OFFLINE_MODE and not self.dry and os.path.exists(os.path.join(HERE, "force_backup")):
                self.offline_chat(cloud=offline.omni_up()); continue
            if CHAT_FIRST:
                r = self.bridge.ask(("drywake" if self.dry else "wake") + start_mode)
                if r.get("ok") and r.get("mode") and not self.dry:
                    self.mode = r["mode"]
                elif not r.get("ok") and start_mode != "chat":
                    # No "Jarvis voice calls" session (or Code failed): a fresh chat instead. Never a call in
                    # whatever session is on screen, so other work is never interrupted.
                    logging.info("%s first failed: %s", start_mode, r)
                    r = self.bridge.ask("drywakechat" if self.dry else "wakechat")
                    if r.get("ok") and r.get("mode") and not self.dry:
                        self.mode = r["mode"]
            else:
                r = self.bridge.ask("dry" if self.dry else "start")
            logging.info("start %s", r)
            if r.get("ok") and not r.get("already") and not self.dry and MINIMIZE_ON_WAKE:   # a call already running: leave Claude as it is
                for _ in range(8):               # let the call show up first: a call started in a minimised
                    time.sleep(1)                # window can't be seen, so tuck Claude away only after that
                    if self.bridge.ask("status").get("call"):
                        break
                logging.info("minimize %s", self.bridge.ask("minimize"))
            if not r.get("ok"):
                logging.info("claude unavailable: %s", r)
                if OFFLINE_MODE and not self.dry and offline.omni_up():
                    self.offline_chat(cloud=True); continue
                if OFFLINE_MODE and not self.dry:
                    self.offline_chat(); continue
                self.fail(r.get("error", "Could not reach Claude")); continue
            if self.dry:
                self.state = "live"; self.stop_call.wait(4); self.state = "idle"; continue
            began, connected, asked, misses = time.time(), False, False, 0
            self.switch.clear()
            while True:
                if self.stop_call.wait(1.2) or time.time() - self.last_sound > QUIET_HANGUP:
                    self.hang_up(); self.state = "idle"; self.reopen.set(); break
                if self.switch.is_set():
                    self.switch.clear(); self.state = "connecting"
                    r = self.bridge.ask(self.switch_to); logging.info("switch %s", r)
                    if r.get("ok"):
                        self.mode = r.get("mode", self.switch_to)
                        began, connected, misses, self.last_sound = time.time(), False, 0, time.time()
                        continue
                    self.fail(r.get("error", "Could not switch")); self.state = "live"; continue
                s = self.bridge.ask("status")
                if s.get("call"):
                    connected, misses = True, 0
                    self.wake.clear()        # already talking, nothing to wake
                    if s.get("approval"):
                        self.state, self.last_sound = "approval", time.time()
                        if not asked:
                            asked = True; self.bridge.ask("show"); logging.info("approval shown")
                    else:
                        self.state, asked = "live", False
                elif connected:
                    misses += 1
                    if misses >= 2 or self.wake.is_set():   # a wake word here starts a new call at once
                        logging.info("call closed in Claude"); self.state = "idle"; self.reopen.set(); break
                elif time.time() - began > (6 if CHAT_FIRST and self.mode == "chat" else CONNECT_WAIT):
                    if CHAT_FIRST and self.mode == "chat":
                        # Chat mode may name its call buttons differently, so the call can be running unseen.
                        # Keep listening for "switch to Code" instead of giving up; note the names once to learn them.
                        if self.state != "live":
                            b = self.bridge.ask("buttons")
                            logging.info("chat call not seen, voice controls: %s | buttons: %s", b.get("voice"), b.get("names"))
                        self.state = "live"; continue
                    time.sleep(2)                # one last look: a slow call often shows up just now
                    if self.bridge.ask("status").get("call"):
                        connected = True; self.state = "live"; logging.info("call seen late"); continue
                    self.bridge.ask("show"); self.fail("Call did not start. Check Claude."); break

    def hang_up(self):
        """Ends the Claude call and checks it really ended; tries once more if not."""
        for attempt in (1, 2):
            r = self.bridge.ask("end"); time.sleep(1)
            on = self.bridge.ask("status").get("call")
            logging.info("call ended %s (try %d, still on: %s)", r, attempt, on)
            if not on:
                return True
        self.fail("Call is still on. Check Claude."); return False

    def load_voice(self):
        try:
            if self.voice is None:
                self.voice = offline.Voice()
            self.voice.on_say = self.subtitle
        except Exception:
            logging.exception("voice preload")

    # ---- the display: what Jarvis heard, says and does, and what is waiting for you
    def subtitle(self, text):
        self.said = text

    def step(self, tool, a):
        """One line on the display for each thing Claude does."""
        tool = tool.split("__")[-1]
        s = {"look": "Looking at your screen", "click": "Clicking", "click_at": "Clicking " + str(a.get("what", ""))[:40],
             "drag": "Dragging " + str(a.get("what", ""))[:40], "type_text": "Typing", "press_key": "Pressing " + str(a.get("key", "")),
             "scroll": "Scrolling " + str(a.get("direction", "")), "switch_to_app": "Opening " + str(a.get("app", "")),
             "window": str(a.get("action", "")).capitalize().replace("ize", "izing").replace("Close", "Closing").replace("Place", "Moving") + " " + str(a.get("app", "")),
             "open_website": "Going to " + re.sub(r"^https?://(www\.)?", "", str(a.get("url", "")))[:50],
             "email": "Writing a draft reply" if a.get("draft") else "Checking your email", "wait": "Waiting for it to load",
             "WebSearch": "Searching the web: " + str(a.get("query", ""))[:60], "WebFetch": "Reading " + str(a.get("url", ""))[:50]}.get(tool)
        if s and self.show:
            self.show.send(step=s.strip())

    def cards(self):
        out = []
        for i in self.told[-2:]:
            out.append({"title": "Email from " + i["from"][:40], "text": i["gist"]})
        try:
            now = datetime.datetime.now()
            for r in sorted(jot._load(jot.REMINDERS), key=lambda r: r["when"])[:2]:
                w = datetime.datetime.fromisoformat(r["when"])
                out.append({"title": "Reminder, " + w.strftime("%I:%M %p" if w.date() == now.date() else "%a %d %b, %I:%M %p").lstrip("0"), "text": r["text"]})
        except Exception:
            pass
        class Power(ctypes.Structure):
            _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("pct", ctypes.c_ubyte), ("x", ctypes.c_ubyte), ("a", ctypes.c_uint), ("b", ctypes.c_uint)]
        p = Power(); ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p))
        if p.pct <= 100:
            out.append({"title": "Battery", "text": "%d%%%s" % (p.pct, ", charging" if p.ac == 1 else "")})
        return out

    def update_display(self, st, lvl):
        """Called for every frame of the orb; only what changed is sent."""
        d = self.show
        on = st in ("offline", "connecting", "approval", "reminder", "error")
        if on and not getattr(self, "was_on", False):
            self.heard = self.said = ""; d.send(cards=self.cards())
        self.was_on = on
        speaking = self.voice is not None and self.voice.busy()
        status = {"connecting": "One moment", "approval": "Claude needs your approval", "reminder": "Reminder", "error": "Something went wrong"}.get(
            st, "Speaking" if speaking else "Working on it" if self.working else "Listening")
        d.send(mode="full" if on else "hidden")
        if on:
            d.send(status=status, heard=self.heard, said=self.said if speaking or not self.heard else "", note=self.note, busy=self.working,
                   look="offline" if st == "offline" and self.cloud != "claude" else "work" if self.working and st == "offline" else st if st in ("approval", "reminder", "error") else "idle",
                   level=round(min(1.0, lvl * 1.4), 2))

    # ---- email: looks, tells, asks. Nothing starts without your yes.
    @staticmethod
    def present(seconds):
        """True if the keyboard or mouse was used in the last so many seconds."""
        class Last(ctypes.Structure):
            _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
        s = Last(ctypes.sizeof(Last), 0)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(s))
        return ((ctypes.windll.kernel32.GetTickCount() - s.tick) & 0xffffffff) / 1000 < seconds

    def free(self):
        """A good moment to speak up: you're here, not on a call, and nothing fills the screen (film, game, slides)."""
        st = ctypes.c_int(0)
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(st))
        return self.state == "idle" and not self.busy() and self.present(180) and st.value == 5 and not calls.on_call()

    def mail_clock(self):
        time.sleep(60); at = 0.0
        while True:
            time.sleep(10)
            try:
                if not WATCH_MAIL or self.dry or not self.claude_ok or os.path.exists(mail.OFF):
                    self.news = []; continue
                if time.time() - at > MAIL_EVERY and self.present(600):
                    at = time.time()
                    self.news += [dict(i, at=at) for i in mail.check()]
                self.news = [i for i in self.news if time.time() - i["at"] < 3 * 3600]      # too old to bring up
                if self.news and self.free():
                    self.opening = self.news.pop(0); self.told = (self.told + [self.opening])[-5:]; self.wake.set(); time.sleep(20)
            except Exception as e:
                logging.info("email check failed, trying again later: %s", str(e)[:160])

    def barge_check(self, audio, barge, voice):
        try:
            sc = self.owner.score(self.ears.embed(audio))
            if sc >= self.owner.limit + BARGE_MARGIN:
                barge["ok"] = True; barge["trim"] = True
                if voice is not None:
                    voice.hush()
                logging.info("barge-in: your voice %.2f, Jarvis stops talking", sc)
        except Exception:
            logging.exception("barge check")
        finally:
            barge["checking"] = False

    def claude_job(self, think, text):
        """One request to the Claude Code brain: it may look at and work the screen for many steps. You hear
        each sentence as soon as it's written; say "stop" to end it."""
        t = time.time()
        try:
            first = []; self.working = True
            def say(s):
                if not first:
                    first.append(time.time() - t)
                self.voice.say(s)
            full = think.reply(text, say)
            if full == brain.SKIP:
                self.skips += 1; logging.info("claude brain: not meant for Jarvis"); return
            if full != "Stopped.":
                self.skips = 0; jot.log("online", "Jarvis", full)
            logging.info("claude brain: first words in %.1f s, answered in %.1f s (%s)", first[0] if first else 0, time.time() - t, think.model)
        except Exception:
            logging.exception("claude brain")
            self.voice.say("Sorry, I couldn't reach Claude just now. Please try again.")
        finally:
            self.working = False
            if self.show:
                self.show.send(step="")
        self.last_sound = self.talk_at = time.time()

    def task_hears(self, text, say):
        """Screen tasks (agent.py): answers a question the task asked, stops it, or starts a new one. True if used."""
        t = self.task
        if t is not None and t.waiting:
            self.answers.put(text); return True
        if t is not None and screen.CANCEL.fullmatch(text):
            t.stop(); return True
        if not agent.is_task(text):
            return False
        cmd = instant.parse(text)
        if cmd and not (cmd[0] == "open" and instant.find(cmd[1])[0] is None):
            return False                          # "open Chrome", "pause": the instant commands do those at once
        if t is not None:
            say("I'm still on the last task. Say stop to end it."); return True
        if self.state in ("live", "approval"):
            # Jarvis takes it from here: the Claude call ends so the two voices don't talk over each other.
            # Your yes, no and "stop" still reach the task while it runs (check_phrases).
            self.stop_call.set(); say = self.speak
            logging.info("screen task: ending the Claude call, Jarvis takes over")
        threading.Thread(target=self.run_task, args=(text, say), daemon=True).start()
        return True

    def run_task(self, goal, say):
        def confirm(question):
            while not self.answers.empty():
                self.answers.get_nowait()
            task.waiting = True
            try:
                say(question)
                end = time.time() + 15
                while time.time() < end and not task.stopped.is_set():
                    try:
                        yes = agent.answer(self.answers.get(timeout=0.5))
                    except queue.Empty:
                        continue
                    if yes is not None:
                        return yes
                    say("Sorry, yes or no?")
                return False
            finally:
                task.waiting = False
        task = agent.Task(self.screen, say, confirm)
        task.waiting = False
        self.task = task
        try:
            say("On it.")
            said = task.run(goal)
        except Exception:
            logging.exception("screen task"); said = "Sorry, something went wrong with that task."
        finally:
            self.task = None
        if said:
            say(said)

    def do_instant(self, cmd):
        """Runs a whitelisted PC action (instant.py) or a screen click (screen.py) during a call, and says a word or two."""
        if cmd[0] == "scr":
            said = self.screen.run(cmd)
            if said:
                self.speak(said, "screen")
            return
        r = str(instant.run(*cmd)); logging.info("instant %s %s: %s", cmd[0], cmd[1], r)
        said = instant.say_for(cmd, r)
        if said and cmd[1] not in ("playpause", "next", "prev", "mute"):   # don't talk over the video
            self.speak(said, "instant")

    def speak(self, text, why=""):
        """Says something in Jarvis's own (offline) voice, online or not."""
        logging.info("%s: speaking %d words", why or "speak", len(text.split()))
        if not text:
            return
        muted = False
        try:
            if self.voice is None:
                self.voice = offline.Voice()
            if self.state in ("live", "approval") and not self.dry:
                muted = bool(self.bridge.ask("micoff").get("changed"))
            self.voice.say(text)
            jot.log("online" if self.state in ("live", "approval") else "offline", "Jarvis", text)
            time.sleep(0.3)
            for _ in range(300):
                if not self.voice.busy():
                    break
                time.sleep(0.1)
        except Exception:
            logging.exception("speak")
        finally:
            if muted:
                logging.info("claude mic back on %s", self.bridge.ask("micon"))

    def reminder_clock(self):
        """Every few seconds: says any reminder whose time has come."""
        while True:
            time.sleep(5)
            try:
                late = getattr(self, "late", [])
                if late and not calls.on_call():     # came due during a call: said now that it's over
                    self.late = []
                    self.speak("Karthik, while you were on your call: " + ", ".join(late) + ".", "reminder")
                for r in jot.due():
                    logging.info("reminder due")
                    if self.state == "idle" and calls.on_call():     # on screen only, never into your call
                        self.late = getattr(self, "late", []) + [r["text"]]
                        self.state, self.note = "reminder", r["text"][:60]; time.sleep(9)
                        if self.state == "reminder":
                            self.state, self.note = "idle", ""
                        continue
                    shown = self.state == "idle"
                    if shown:                    # pop the big orb up in the middle with the reminder on it
                        self.state = "reminder"
                    self.note = r["text"][:60]   # on a call: the reminder is written on the corner orb
                    self.speak(f"Hey Karthik, reminder. {r['text']}.", "reminder")
                    time.sleep(9)
                    if self.state == "reminder":
                        self.state = "idle"
                    if self.note == r["text"][:60]:
                        self.note = ""
            except Exception:
                logging.exception("reminder clock"); time.sleep(30)

    def claude_ready(self):
        """True once Claude Code has answered a test question (checked in the background at start, then kept)."""
        if self.cbrain is None:
            self.cbrain = brain.ClaudeBrain(); self.claude_ok = None
            threading.Thread(target=self.check_claude, daemon=True).start()
        for _ in range(40):                      # the very first wake may wait for the check to finish
            if self.claude_ok is not None:
                break
            time.sleep(0.5)
        return bool(self.claude_ok)

    def check_claude(self):
        ok, why = self.cbrain.check() if self.cbrain.available() else (False, "Claude Code not installed")
        self.claude_ok = ok
        if ok and self.state in ("loading", "idle"):
            self.cbrain.warm()                   # running and waiting before the first "Jarvis"
        logging.info("claude brain %s: %s", "ready" if ok else "not available", why[:100])

    def offline_chat(self, cloud=False):
        """Jarvis's own voice with a brain behind it: cloud="claude" (online: Claude Code in the background),
        False (no internet: local model) or True (Claude unavailable: OmniRoute's free models)."""
        self.cloud = cloud
        opening, self.opening = self.opening, None    # Jarvis starts this chat itself, about an email
        there = calls.on_call()                       # already on a call when you woke Jarvis: then it may answer
        side = "online" if cloud == "claude" else "offline"
        self.state, self.note = "offline", ""
        logging.info("jarvis voice: %s", {"claude": "Claude brain", True: "backup cloud brain"}.get(cloud, "offline brain"))
        try:
            if self.ears is None:
                self.ears = sp.Ears()
            if self.voice is None:
                self.voice = offline.Voice(); self.voice.on_say = self.subtitle
            if self.brain is None:
                self.brain = offline.Brain()
            if cloud == "claude":
                think = self.cbrain; think.on_step = self.step; ready = True
                threading.Thread(target=think.warm, args=(True,), daemon=True).start()   # ready by the time you finish talking
            else:
                think = self.brain; ready = offline.start_omni() if cloud else offline.start_ollama()
        except Exception:
            logging.exception("offline start"); self.fail("Offline mode could not start"); return
        if not ready:
            self.voice.say("I'm sorry, Karthik. There's no internet right now, and my offline brain won't start.")
            time.sleep(5); self.state = "idle"; return
        if not cloud:
            threading.Thread(target=self.brain.warm, daemon=True).start()
        context = ""
        if opening and cloud == "claude":
            context = ("(You just spoke up on your own: %s That is all he has heard. The email: from %s, mailbox %s, thread id %s. What "
                       "you offered: %s. He has not agreed yet: do it only if he says yes.) He answers: " %
                       (json.dumps(opening["gist"] + " " + opening["offer"]), opening["from"], opening["box"], opening["id"], opening["task"]))
            logging.info("jarvis speaks up about an email")
        self.voice.say("Karthik, " + opening["gist"] + " " + opening["offer"] if context else
                       WAKE_REPLY or "Yes?" if cloud == "claude" else
                       "Hello Karthik. Claude isn't available right now, so I'm on my backup brain. How can I help?" if cloud else
                       "Hello Karthik. There's no internet right now, so I'm running offline. How can I help?")
        while not self.offq.empty():
            self.offq.get_nowait()
        self.last_sound = self.talk_at = time.time(); self.skips = 0; back = False
        dictate_until = 0.0                       # after "type in Claude": the next thing you say is typed there
        held, held_at = "", 0.0                   # the first half of a sentence you haven't finished
        job = [None]                              # the Claude Code job running now (it can take a while)
        while not self.stop_call.is_set():
            working = job[0] is not None and job[0].is_alive()
            if working:
                self.talk_at = time.time()        # a long job is not silence
            elif self.voice.busy() or self.hearing and time.time() - self.talk_at < OFFLINE_QUIET + 15:
                self.talk_at = max(self.talk_at, time.time() - OFFLINE_QUIET + 5)     # don't leave mid-sentence
            if time.time() - self.talk_at > OFFLINE_QUIET:
                logging.info("offline chat ended: quiet"); break
            if self.skips >= 2:
                logging.info("offline chat ended: you're talking to someone else"); break
            call = calls.on_call()
            if call and call != there:
                logging.info("offline chat ended: a call started (%s)", call)
                self.voice.hush(); think.stop() if cloud == "claude" else None; break
            try:
                a = self.offq.get(timeout=0.2)
            except queue.Empty:
                if not held or self.hearing or time.time() - held_at < 1.2:
                    continue
                a = None                          # nothing more came: answer what there is
            try:
                t0 = time.time(); text = ""
                if a is not None:
                    if self.owner and self.owner.score(self.ears.embed(a)) < self.owner.limit:
                        continue                  # not Karthik's voice
                    text = self.ears.words(a, HOTWORDS).strip()
                    if len(re.sub(r"\W", "", text)) < 2:
                        continue
                    if UNFINISHED.search(text) and len(held) < 300:
                        held, held_at = (held + " " + text).strip(), time.time(); continue
                text, held = (held + " " + text).strip(), ""
                logging.info("offline: heard %d words (understood in %.2f s)", len(text.split()), time.time() - t0)
                self.last_sound = self.talk_at = time.time()
                jot.log(side, "Karthik", text); self.heard, self.said = text, ""
                # "type in Claude ...": your exact words, handled before anything else, so dictated words are never
                # taken as a yes, a command or a question. Never sent: you press Enter.
                words = quickcmd.dictation(text)
                if words is None and time.time() < dictate_until:
                    words = "" if screen.CANCEL.fullmatch(text) or re.fullmatch(r"\W*never ?mind\W*", text, re.I) else text
                    dictate_until = 0.0
                    if not words:
                        self.voice.say("Okay."); continue
                if words is not None:
                    said = self.qk.dictate(words); logging.info("offline: dictated %d words to Claude %s", len(words.split()), said)
                    dictate_until = time.time() + 12 if not words and not said else 0.0
                    self.voice.say(said or ("Go ahead." if not words else "Typed. Press Enter when you're happy with it."))
                    self.last_sound = time.time(); continue
                if agent.answer(text) is True and len(text.split()) <= 8:
                    with open(YES_FILE, "w"):     # proof of a spoken yes, for the "needs your OK" lock
                        pass
                if context and agent.answer(text) is False and len(text.split()) <= 6:
                    self.voice.say("No problem, I'll leave it."); break
                m = MAIL_SWITCH.search(text)
                if m:
                    off = m.group(1).lower() in ("stop", "pause") or m.group(1).lower().startswith("don")
                    if off:
                        with open(mail.OFF, "w"):
                            pass
                    elif os.path.exists(mail.OFF):
                        os.remove(mail.OFF)
                    self.voice.say("Okay, I'll stop watching your email." if off else "Okay, I'm watching your email again."); continue
                if working:
                    # You spoke mid-job: the job stops, and whatever you said becomes the new request (Claude
                    # remembers what it was doing, so "no, the other chat" or "actually open YouTube" just work).
                    quit_it = screen.CANCEL.fullmatch(text) or offline.BYE.search(text)
                    self.voice.hush(); (think.stop if quit_it else think.interrupt)(); job[0].join(timeout=10)
                    if quit_it:
                        self.voice.say("Okay, I've stopped."); continue
                    logging.info("offline: interrupted, new request")
                    text = "(Karthik interrupted you while you were working, and said:) " + text
                if cloud == "claude":
                    want = self.ears.switch_for(text)     # "switch to Claude Code": a full Claude app call
                    if want:
                        self.force_app = want; logging.info("jarvis voice: handing over to the Claude app (%s)", want)
                        self.voice.say("Of course. Connecting you to Claude " + ("Code" if want == "code" else "chat") + " now.")
                        back = True; break
                elif offline.ONLINE.search(text):
                    if offline.go_online():
                        logging.info("offline: back online, starting Claude")
                        self.voice.say("Back online. Connecting you to Claude now."); back = True; break
                    self.voice.say("Sorry, there's still no internet, so I'll stay offline for now."); continue
                if offline.BYE.search(text):
                    self.voice.say("Of course. I'm here whenever you need me."); break
                j = jot.parse(text)
                if j:
                    said = jot.run(*j); logging.info("offline: jot %s", j[0]); jot.log("offline", "Jarvis", said)
                    if said:
                        self.voice.say(said)
                    self.last_sound = time.time(); continue
                if self.screen.busy() and screen.CANCEL.fullmatch(text):
                    self.screen.cancel(); continue
                qc = self.qk.parse(text)
                if qc:
                    said = self.qk.run(qc)
                    if said is not None:                  # done at once; None = it needs Claude after all
                        logging.info("offline: instant %s", qc[0])
                        if said:
                            self.voice.say(said)
                        self.last_sound = time.time(); continue
                quick = offline.local_answer(text)
                cmd = None if quick else instant.parse(text)
                scr = None if quick or cmd else screen.parse(text)
                if quick:
                    self.voice.say(quick)
                elif scr:
                    said = self.screen.run(scr); logging.info("offline: screen %s", scr[1])
                    if said:
                        self.voice.say(said)
                elif cmd and (lambda r: not r.startswith("no ") and " 0 window" not in r and (self.voice.say(instant.say_for(cmd, r)) or True))(str(instant.run(*cmd))):
                    logging.info("offline: did %s %s", cmd[0], cmd[1])
                elif cloud == "claude":
                    job[0] = threading.Thread(target=self.claude_job, args=(think, context + text), daemon=True); job[0].start()
                    context = ""
                else:
                    t = time.time(); full = think.reply(text, self.voice.say, cloud=cloud); jot.log(side, "Jarvis", full)
                    logging.info("offline: answered in %.1f s", time.time() - t)
                self.last_sound = time.time()
            except Exception:
                logging.exception("offline turn")
                self.voice.say("Sorry, I couldn't reach Claude just now. Please try again." if cloud == "claude" else
                               "Sorry, I didn't catch that. Could you say it again, please?")
        for _ in range(100):
            if not self.voice.busy():
                break
            time.sleep(0.1)
        self.voice.hush(); self.state = "idle"; logging.info("offline mode off")
        if cloud == "claude":
            threading.Thread(target=think.fresh, daemon=True).start()     # a new Claude, ready for the next "Jarvis"
        if back:
            self.last_sound = time.time(); self.wake.set()     # straight into the normal Claude call

    def fail(self, text):
        logging.info("problem: %s", text); self.state, self.note = "error", text
        time.sleep(5); self.state, self.note = "idle", ""

    # ---- screen
    def click(self, _):
        if self.state == "idle":
            self.last_sound = time.time(); self.wake.set()
        elif self.state == "reminder":
            self.state, self.note = "idle", ""
        elif self.state in ("live", "approval", "connecting", "offline"):
            self.stop_call.set()

    def quit(self):
        if self.state in ("live", "approval", "connecting") and not self.dry:
            self.bridge.ask("end")
        self.bridge.p.kill(); self.root.destroy()

    def place(self, size, where):
        if self.size == (size, where):
            return
        self.size = (size, where)
        w, h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = ((w - size) // 2, (h - size) // 2) if where == "centre" else \
               ((w - size - 24, 24) if where == "top" else (w - size - 16, h - size - 64))
        self.root.geometry(f"{size}x{size}+{x}+{y}"); self.pos = (x, y)

    def draw(self):
        """The orb: rendered with real glow and transparency (hud.py). Falls back to the old rings if that fails."""
        if getattr(self, "orb", None) is None and not getattr(self, "orb_failed", False):
            try:
                self.orb, self.layer = hud.Orb(), hud.Layered(self.root)
            except Exception:
                logging.exception("orb screen unavailable, using the classic one"); self.orb_failed = True
        if getattr(self, "orb", None) is None:
            return self.draw_classic()
        t, st = time.time(), self.state
        big = self.show is not None and self.show.alive()     # the full-screen display is up: the orb stays small, to click
        if self.show:
            try:
                self.update_display(st, max(self.level, self.voice.level if self.voice else 0.0))
            except Exception:
                logging.exception("display"); self.show = None
        if st in ("idle", "loading") or big:
            size, where = 64, "corner"
        else:
            if st not in ("live", "approval", "offline"):
                self.live_since = None
            elif getattr(self, "live_since", None) is None:
                self.live_since = t
            small = st in ("live", "offline") and t - self.live_since > SHRINK_AFTER
            size = 300 if st == "approval" else 200 if small else 560
            where = "top" if st == "approval" else "corner" if small else "centre"
        self.place(size, where)
        cl = getattr(self, "cloud", False)
        title = {"reminder": "REMINDER", "offline": ("J.A.R.V.I.S" if cl == "claude" else "BACKUP" if cl else "OFFLINE"), "connecting": "CONNECTING", "live": "J.A.R.V.I.S", "approval": "APPROVAL NEEDED", "error": "PROBLEM"}.get(st, "")
        sub = {"offline": ("" if cl == "claude" else "free cloud brain" if cl else "local brain"), "live": ("click to end" if size > 300 else ""), "approval": "check Claude",
               "connecting": (self.mode or "").upper()}.get(st, "")
        try:
            v = getattr(self, "voice", None); lvl = max(self.level, v.level if v else 0.0)
            frame = self.orb.frame(size, st, min(1.0, lvl * 1.4), t, title, sub, self.note)
            x, y = self.pos
            ok, err = self.layer.show(frame, x, y)
            if (ok, size) != getattr(self, "last_show", None):
                self.last_show = (ok, size)
                logging.info("orb frame %dpx at %d,%d: %s", size, x, y, "shown" if ok else f"refused (error {err})")
        except Exception:
            logging.exception("orb frame failed, using the classic screen"); self.orb = None; self.orb_failed = True
            return self.draw_classic()
        self.root.after(30 if size > 120 else 50, self.draw)

    def draw_classic(self):
        c, t, st = self.c, time.time(), self.state
        c.delete("all")
        if st in ("idle", "loading"):
            # Small ring: shows that the microphone is listening for the wake word.
            self.place(56, "corner")
            col = CYAN if st == "idle" else GOLD
            p = 2 * math.sin(t * 2)
            c.create_oval(8 - p, 8 - p, 48 + p, 48 + p, outline=DIM, width=3, fill="#04141b")
            c.create_arc(12, 12, 44, 44, start=t * 60 % 360, extent=110, style="arc", outline=col, width=2)
            c.create_oval(24, 24, 32, 32, fill=col, outline="")
            self.root.after(60, self.draw_classic); return
        if st not in ("live", "approval"):
            self.live_since = None
        elif getattr(self, "live_since", None) is None:
            self.live_since = t
        small = st == "live" and t - self.live_since > SHRINK_AFTER
        size = 300 if st == "approval" else 180 if small else 560
        self.place(size, "top" if st == "approval" else "corner" if small else "centre")
        m, k = size / 2, size / 560
        col = {"approval": GOLD, "error": RED}.get(st, CYAN)
        lv = self.level if st == "live" else 0.15 + 0.1 * math.sin(t * 5)

        def arc(r, a, e, w, colour):
            r *= k
            c.create_arc(m - r, m - r, m + r, m + r, start=a % 360, extent=e, style="arc",
                         outline=colour, width=max(1, w * k))
        c.create_oval(m - 262 * k, m - 262 * k, m + 262 * k, m + 262 * k, fill="#03111a", outline=DIM, width=2)
        for i in range(72):
            a, r2 = math.radians(i * 5 + t * 4), 252 if i % 6 else 244
            c.create_line(m + 256 * k * math.cos(a), m + 256 * k * math.sin(a),
                          m + r2 * k * math.cos(a), m + r2 * k * math.sin(a), fill=col if i % 6 == 0 else DIM)
        for i in range(3):
            arc(228, t * 25 + i * 120, 80, 7, DIM); arc(228, t * 25 + i * 120, 26, 7, col)
            arc(206, -t * 48 + i * 120, 52, 2, col)
        for i in range(10):
            arc(188, t * 14 + i * 36, 24, 11, "#0a3a4a")
        for i in range(60):
            a = math.radians(i * 6)
            h = 8 + 62 * lv * (0.45 + 0.55 * abs(math.sin(i * 1.7 + t * 9)))
            c.create_line(m + 108 * k * math.cos(a), m + 108 * k * math.sin(a),
                          m + (108 + h) * k * math.cos(a), m + (108 + h) * k * math.sin(a),
                          fill=col, width=max(1, 3 * k))
        g = (92 + 8 * lv) * k
        c.create_oval(m - g, m - g, m + g, m + g, fill="#062532", outline=col, width=2)
        title = {"connecting": "CONNECTING", "live": "ONLINE", "approval": "APPROVAL\nNEEDED",
                 "error": "PROBLEM"}[st]
        c.create_text(m, m - 6 * k, text="J.A.R.V.I.S" if st == "live" else title, fill=col, justify="center",
                      font=("Bahnschrift", -max(11, int(28 * k)), "bold"))
        if st == "live" and not small:
            c.create_text(m, m + 26 * k, text="click to end", fill="#7fb9c9", font=("Bahnschrift", -int(15 * k)))
        if self.note:
            c.create_rectangle(m - 200 * k, m + 108 * k, m + 200 * k, m + 150 * k, fill="#1a0706", outline=RED)
            c.create_text(m, m + 129 * k, text=self.note, fill="white", font=("Bahnschrift", -int(17 * k)))
        self.root.after(40, self.draw_classic)


if __name__ == "__main__":
    guard = socket.socket()
    try:
        guard.bind(("127.0.0.1", 47831))     # only one Jarvis at a time
    except OSError:
        sys.exit("Jarvis is already running")
    try:
        Jarvis(dry="--dry" in sys.argv).root.mainloop()
    except Exception:
        logging.exception("crashed"); raise
