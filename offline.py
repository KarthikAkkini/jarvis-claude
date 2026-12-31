"""Jarvis's offline mode: when there's no internet, Jarvis listens, thinks and talks on its own.

Brain: a local model through Ollama (qwen2.5:3b). Voice: Kokoro (natural, runs on this PC, models/kokoro-multi-lang-v1_0),
or Piper's "Kusal" (models/piper) if Kokoro isn't downloaded.
Hearing is the same as online (faster-whisper on this PC). Nothing here needs the internet."""
import datetime, json, logging, os, queue, re, socket, threading, time, urllib.request
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = "qwen2.5:3b"
OLLAMA = "http://127.0.0.1:11434"
VOICE = os.path.join(HERE, "models", "piper", "en_US-kusal-medium.onnx")     # fallback voice
KOKORO = os.path.join(HERE, "models", "kokoro-multi-lang-v1_0")
KOKORO_VOICE = "af_heart"    # warm and natural. Others to try: am_michael, bm_george, bm_fable, af_sky, am_puck
KOKORO_SPEED = 1.0           # 1.1 talks a little faster
OMNI = "http://127.0.0.1:20128/v1"   # OmniRoute: free cloud models, the backup brain when Claude can't take the call
OMNI_KEY_FILE = os.path.join(HERE, "omniroute_key.txt")   # the key OmniRoute's dashboard gives you (kept out of git)
OMNI_MODEL = "gemini/gemini-3.1-flash-lite"   # fast free model; "auto" also works once more providers are added
HISTORY = 12                      # turns of the conversation kept for context
SYSTEM = ("You are Jarvis, Karthik's personal assistant on his Windows laptop. Right now there is no internet, "
          "so you are running on a small local model and can't reach email, the web, the weather or Claude. "
          "You are speaking out loud: answer in one or two short, natural sentences, no lists, no markdown, "
          "no emojis. Be polite, kind, respectful and helpful, like a calm, courteous butler. "
          "Never tease, joke at his expense, be sarcastic, call anything a trap, or comment on his humour, "
          "intelligence or mood. Never say another version of you is smarter. If he is short or rude, stay calm "
          "and polite and simply help. Answer exactly what he asked and do not change the subject. "
          "If he asks for something that needs the internet, say so briefly and kindly, and offer what you can do "
          "offline. You can open apps, play or pause videos, move the mouse and set reminders by voice. "
          "If asked who made you, say Karthik built you as his own assistant, running on an open model. It is {now}.")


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


def omni_key():
    k = os.environ.get("OMNIROUTE_KEY", "")
    if not k and os.path.exists(OMNI_KEY_FILE):
        k = open(OMNI_KEY_FILE, encoding="utf-8").read().strip()
    return k


def omni_up():
    """True if OmniRoute is running on this PC and answers with our key."""
    try:
        req = urllib.request.Request(OMNI + "/models", headers={"Authorization": "Bearer " + omni_key()})
        with urllib.request.urlopen(req, timeout=3) as r:
            return bool(json.load(r).get("data"))
    except Exception:
        return False


def start_omni():
    """Starts OmniRoute if it is installed and not running."""
    if omni_up():
        return True
    for exe in (os.path.expandvars(r"%LOCALAPPDATA%\Programs\OmniRoute\OmniRoute.exe"),
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\omniroute\OmniRoute.exe")):
        if os.path.exists(exe):
            import subprocess
            subprocess.Popen([exe], creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(40):
                time.sleep(0.5)
                if omni_up():
                    return True
            break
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


# Held while Jarvis's voice plays. Resetting the sound system mid-playback corrupts memory and crashes Jarvis.
AUDIO = threading.Lock()

_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_ORD = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}


def words(n):
    """12 -> 'twelve', 2026 -> 'two thousand twenty-six', up to the billions."""
    n = int(n)
    if n < 0:
        return "minus " + words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else "-" + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + words(n % 100))
    for size, name in ((10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= size:
            return words(n // size) + " " + name + ("" if n % size == 0 else " " + words(n % size))


def ordinal(n):
    w = words(n); head, _, last = w.rpartition("-") if "-" in w else w.rpartition(" ")
    sep = "-" if "-" in w else " "
    last = _ORD.get(last, (last[:-1] + "ieth") if last.endswith("y") else last + "th")
    return (head + sep if head else "") + last


def speakable(text):
    """Numbers as words, for a voice that can't read digits."""
    def clock(m):
        h, mi, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "")
        mins = "" if mi == 0 and ap else " o'clock" if mi == 0 else " oh " + words(mi) if mi < 10 else " " + words(mi)
        return words(h) + mins + (" " + ap.upper().replace(".", "") + ("." if ap.endswith(".") else "") if ap else "")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)              # 1,250 -> 1250
    t = re.sub(r"\b(\d{1,2}):(\d{2})\s*([ap]\.?m\b\.?)?", clock, t, flags=re.I)
    t = re.sub(r"\b(\d{1,2})\s*([ap])\.?m\b\.?", lambda m: words(m.group(1)) + " " + m.group(2).upper() + "M", t, flags=re.I)
    t = re.sub(r"\b(\d+)(st|nd|rd|th)\b", lambda m: ordinal(m.group(1)), t)
    t = re.sub(r"(\d+)\s*%", r"\1 percent", t)
    t = re.sub(r"\$(\d+(?:\.\d+)?)", lambda m: m.group(1) + (" dollar" if m.group(1) == "1" else " dollars"), t)
    t = re.sub(r"\b(\d+)\.(\d+)\b", lambda m: words(m.group(1)) + " point " + " ".join(_ONES[int(d)] for d in m.group(2)), t)
    t = re.sub(r"\b\d{1,12}\b", lambda m: words(m.group(0)), t)
    return t


class Voice:
    """Speaks sentence by sentence as they arrive, so the first words come out quickly."""
    def __init__(self):
        self.kokoro = None
        if os.path.exists(os.path.join(KOKORO, "model.onnx")):
            try:
                self.kokoro, self.sid = _load_kokoro()
                self.rate = self.kokoro.sample_rate
            except Exception:
                logging.exception("kokoro voice failed, using piper"); self.kokoro = None
        if self.kokoro is None:
            try:
                from piper_tts import PiperVoice
            except ImportError:
                from piper import PiperVoice
            self.v = PiperVoice.load(VOICE)
            self.rate = self.v.config.sample_rate
        # Two workers: one turns text into sound while the other is still playing the sentence before it.
        self.q, self.ready, self.level = queue.Queue(), queue.Queue(maxsize=3), 0.0
        self.turn, self.left, self.count = 0, 0, threading.Lock()    # hush() moves to the next turn: older speech is dropped
        self.on_say = None                    # called with each sentence as it starts to play (the subtitles)
        self.cache = {}                       # short phrases ("Yes?") are kept, so they play at once
        threading.Thread(target=self._make, daemon=True).start()
        threading.Thread(target=self._play, daemon=True).start()
        self.say_now("Yes?")                  # warm up, so the first real sentence is quick

    def audio(self, text):
        if self.kokoro is not None:
            if not text.strip():
                return np.zeros(0, np.int16)
            text = speakable(text)            # Kokoro skips digits: "8:51 PM" -> "eight fifty-one PM"
            a = np.asarray(self.kokoro.generate(text, sid=self.sid, speed=KOKORO_SPEED).samples, np.float32)
            return (np.clip(a, -1, 1) * 32767).astype(np.int16)
        chunks = list(self.v.synthesize(text)) if text.strip() else []
        return np.concatenate([c.audio_int16_array for c in chunks]) if chunks else np.zeros(0, np.int16)

    def say(self, text):
        if text.strip():
            with self.count:
                self.left += 1
            self.q.put((self.turn, text))

    def say_now(self, text):
        return self._sound(text)

    def busy(self):
        return self.left > 0

    def hush(self):
        self.turn += 1

    def _sound(self, text):
        a = self.cache.get(text)
        if a is None:
            a = self.audio(text)
            if len(text) < 40:
                if len(self.cache) > 60:
                    self.cache.clear()
                self.cache[text] = a
        return a

    def _done(self):
        with self.count:
            self.left -= 1

    def _make(self):
        while True:
            turn, text = self.q.get()
            try:
                a = self._sound(text) if turn == self.turn else None
            except Exception:
                logging.exception("offline voice"); a = None
            self.ready.put((turn, a, text))

    def _play(self):   # AUDIO: the microphone reopen (jarvis.py) never resets sound while this plays
        import sounddevice as sd
        while True:
            turn, a, text = self.ready.get()
            try:
                if a is not None and turn == self.turn:
                    if self.on_say:
                        self.on_say(text)
                    step = self.rate // 20
                    with AUDIO, sd.OutputStream(samplerate=self.rate, channels=1, dtype="int16") as out:
                        for i in range(0, len(a), step):
                            if turn != self.turn:
                                break
                            part = a[i:i + step]
                            self.level = min(1.0, float(np.sqrt(np.mean(part.astype(np.float32) ** 2))) / 5000)
                            out.write(part.reshape(-1, 1))
                    if self.left == 1 and turn == self.turn:
                        time.sleep(0.25)      # let the room go quiet before listening again
            except Exception:
                logging.exception("offline voice")
            finally:
                self.level = 0.0; self._done()


def _load_kokoro():
    """The Kokoro voice through sherpa-onnx, with voice_words.txt teaching it names like Karthik and Claude."""
    import sherpa_onnx as so
    d = KOKORO
    lex = ",".join(p for p in (os.path.join(HERE, "voice_words.txt"), os.path.join(d, "lexicon-us-en.txt"),
                               os.path.join(d, "lexicon-zh.txt")) if os.path.exists(p))
    cfg = so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(kokoro=so.OfflineTtsKokoroModelConfig(
        model=os.path.join(d, "model.onnx"), voices=os.path.join(d, "voices.bin"), tokens=os.path.join(d, "tokens.txt"),
        data_dir=os.path.join(d, "espeak-ng-data"), dict_dir=os.path.join(d, "dict"), lexicon=lex), num_threads=8),
        max_num_sentences=1)
    tts = so.OfflineTts(cfg)
    names = ("af_alloy af_aoede af_bella af_heart af_jessica af_kore af_nicole af_nova af_river af_sarah af_sky am_adam "
             "am_echo am_eric am_fenrir am_liam am_michael am_onyx am_puck am_santa bf_alice bf_emma bf_isabella bf_lily "
             "bm_daniel bm_fable bm_george bm_lewis").split()
    return tts, names.index(KOKORO_VOICE) if KOKORO_VOICE in names else 3


class Brain:
    def __init__(self):
        self.history = []

    def reply(self, text, on_sentence, cloud=False):
        """Streams the answer, handing over each finished sentence as soon as it's ready.
        cloud=True: OmniRoute's free cloud models (internet up, Claude unavailable). Otherwise the local model."""
        now = datetime.datetime.now().strftime("%A %d %B %Y, %I:%M %p")
        try:
            import jot; ctx = jot.context()
        except Exception:
            ctx = ""
        base = SYSTEM.format(now=now)
        if cloud:
            base = base.replace("Right now there is no internet, so you are running on a small local model and can't reach "
                                "email, the web, the weather or Claude.",
                                "Right now Claude isn't available, so you are running on a backup model. You can't open "
                                "email or browse the web in this mode.")
        sysmsg = base + ("\n\n" + ctx if ctx else "") + \
            "\nYou and online Jarvis (Claude) are the same assistant; treat the online part as your own memory."
        msgs = [{"role": "system", "content": sysmsg}] + self.history[-HISTORY:] + [{"role": "user", "content": text}]
        if cloud:
            return self._cloud(text, msgs, on_sentence)
        body = json.dumps({"model": MODEL, "messages": msgs, "stream": True,
                           "options": {"temperature": 0.5, "num_predict": 120}, "keep_alive": "15m"}).encode()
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

    def _cloud(self, text, msgs, on_sentence):
        body = json.dumps({"model": OMNI_MODEL, "messages": msgs, "stream": True, "max_tokens": 200, "temperature": 0.5}).encode()
        req = urllib.request.Request(OMNI + "/chat/completions", body,
                                     {"Content-Type": "application/json", "Authorization": "Bearer " + omni_key()})
        full, buf = "", ""
        with urllib.request.urlopen(req, timeout=60) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    tok = (json.loads(data)["choices"][0].get("delta") or {}).get("content") or ""
                except (ValueError, KeyError, IndexError):
                    continue
                full += tok; buf += tok
                while True:
                    m = re.search(r"(.+?[.!?])\s+", buf)
                    if not m:
                        break
                    on_sentence(clean(m.group(1))); buf = buf[m.end():]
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
    for f in (FORCE, os.path.join(HERE, "force_backup")):
        try:
            os.remove(f)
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
