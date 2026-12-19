"""Jarvis's offline mode: when there's no internet, Jarvis listens, thinks and talks on its own.

Brain: a local model through Ollama (qwen2.5:3b). Voice: Piper's "Kusal" (polished English, South Asian accent) (models/piper).
Hearing is the same as online (faster-whisper on this PC). Nothing here needs the internet."""
import datetime, json, logging, os, queue, re, socket, threading, time, urllib.request
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = "qwen2.5:3b"
OLLAMA = "http://127.0.0.1:11434"
VOICE = os.path.join(HERE, "models", "piper", "en_US-kusal-medium.onnx")
HISTORY = 12                      # turns of the conversation kept for context
SYSTEM = ("You are Jarvis, Karthik's personal assistant on his Windows laptop. Right now there is no internet, "
          "so you are running on a small local model and can't reach email, the web, the weather or Claude. "
          "You are speaking out loud: answer in one to three short, natural sentences, no lists, no markdown, "
          "no emojis. Be warm and a little witty, like a real person. If he asks for something that needs the "
          "internet, say so briefly and offer what you can do offline. It is {now}.")


def online(timeout=1.5):
    """True if the internet (and so Claude) is reachable. A file called force_offline next to this one fakes no internet."""
    if os.path.exists(os.path.join(HERE, "force_offline")):
        return False
    for host in ("api.anthropic.com", "1.1.1.1"):
        try:
            socket.create_connection((host, 443), timeout=timeout).close(); return True
        except OSError:
            continue
    return False


def ollama_up():
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=2) as r:
            return any(m.get("name", "").startswith(MODEL.split(":")[0]) for m in json.load(r).get("models", []))
    except Exception:
        return False


def start_ollama():
    """Starts the Ollama server if it isn't running (it normally runs from the tray)."""
    if ollama_up():
        return True
    exe = os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    if os.path.exists(exe):
        import subprocess
        subprocess.Popen([exe, "serve"], creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(20):
            time.sleep(0.5)
            if ollama_up():
                return True
    return False


class Voice:
    """Speaks sentence by sentence as they arrive, so the first words come out quickly."""
    def __init__(self):
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice
        self.v = PiperVoice.load(VOICE)
        self.rate = self.v.config.sample_rate
        self.q, self.speaking, self.level = queue.Queue(), False, 0.0
        self.stop = threading.Event()
        threading.Thread(target=self._play, daemon=True).start()
        self.say_now("")                      # warm up, so the first real sentence is quick

    def audio(self, text):
        chunks = list(self.v.synthesize(text)) if text.strip() else []
        return np.concatenate([c.audio_int16_array for c in chunks]) if chunks else np.zeros(0, np.int16)

    def say(self, text):
        if text.strip():
            self.q.put(text)

    def say_now(self, text):
        self.audio(text)

    def busy(self):
        return self.speaking or not self.q.empty()

    def hush(self):
        self.stop.set()
        while not self.q.empty():
            try: self.q.get_nowait()
            except queue.Empty: break

    def _play(self):
        import sounddevice as sd
        while True:
            text = self.q.get(); self.stop.clear(); self.speaking = True
            try:
                a = self.audio(text)
                step = self.rate // 20
                with sd.OutputStream(samplerate=self.rate, channels=1, dtype="int16") as out:
                    for i in range(0, len(a), step):
                        if self.stop.is_set():
                            break
                        part = a[i:i + step]
                        self.level = min(1.0, float(np.sqrt(np.mean(part.astype(np.float32) ** 2))) / 5000)
                        out.write(part.reshape(-1, 1))
            except Exception:
                logging.exception("offline voice")
            finally:
                self.level = 0.0
                if self.q.empty():
                    time.sleep(0.35)          # let the room go quiet before listening again
                    self.speaking = False


class Brain:
    def __init__(self):
        self.history = []

    def reply(self, text, on_sentence):
        """Streams the local model's answer, handing over each finished sentence as soon as it's ready."""
        now = datetime.datetime.now().strftime("%A %d %B %Y, %I:%M %p")
        try:
            import jot; ctx = jot.context()
        except Exception:
            ctx = ""
        sysmsg = SYSTEM.format(now=now) + ("\n\n" + ctx if ctx else "") + \
            "\nYou and online Jarvis (Claude) are the same assistant; treat the online part as your own memory."
        msgs = [{"role": "system", "content": sysmsg}] + self.history[-HISTORY:] + [{"role": "user", "content": text}]
        body = json.dumps({"model": MODEL, "messages": msgs, "stream": True,
                           "options": {"temperature": 0.7, "num_predict": 160}, "keep_alive": "15m"}).encode()
        req = urllib.request.Request(OLLAMA + "/api/chat", body, {"Content-Type": "application/json"})
        full, buf = "", ""
        with urllib.request.urlopen(req, timeout=120) as r:
            for line in r:
                if not line.strip():
                    continue
                part = json.loads(line)
                tok = part.get("message", {}).get("content", "")
                full += tok; buf += tok
                while True:
                    m = re.search(r"(.+?[.!?])(\s+|$)", buf)
                    if not m or (not m.group(2) and not part.get("done")):
                        break
                    on_sentence(clean(m.group(1))); buf = buf[m.end():]
                if part.get("done"):
                    break
        if buf.strip():
            on_sentence(clean(buf))
        self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": full}]
        return full

    def warm(self):
        """Loads the model into memory ahead of time, so the first answer isn't slow."""
        try:
            body = json.dumps({"model": MODEL, "messages": [{"role": "user", "content": "hi"}], "stream": False,
                               "options": {"num_predict": 1}, "keep_alive": "15m"}).encode()
            urllib.request.urlopen(urllib.request.Request(OLLAMA + "/api/chat", body, {"Content-Type": "application/json"}), timeout=180).read()
        except Exception:
            logging.exception("offline warm-up")


def clean(s):
    return re.sub(r"[*_#`>\[\]]", "", s).strip()


BYE = re.compile(r"\b(bye|goodbye|good night|that'?s all|that is all|stop listening|go to sleep|thank you jarvis|thanks jarvis)\b", re.I)
ONLINE = re.compile(r"\b(back|go|going|get|come|switch|turn|connect)\w*\b.{0,25}\bon\s?line\b|\bonline mode\b|off(line)? mode off\b|\b(switch|go|connect|talk|put)\w* (me )?(back )?(through )?(to )?(claude|cloud)\b", re.I)
FORCE = os.path.join(HERE, "force_offline")


def go_online():
    """Turns the offline test switch off. True if the internet is really there."""
    try:
        os.remove(FORCE)
    except OSError:
        pass
    return online()


TIME_Q = re.compile(r"\bwhat('?s| is) the (time|date|day)\b|\bwhat time is it\b|\bwhat day is (it|today)\b", re.I)


def local_answer(text):
    """Quick answers that don't need the model at all."""
    if TIME_Q.search(text):
        n = datetime.datetime.now()
        if re.search(r"date|day", text, re.I):
            return n.strftime("It's %A, the %d of %B.").replace(" 0", " ")
        return n.strftime("It's %I:%M %p.").lstrip("0").replace(" 0", " ")
    return None
