"""Hears "Jarvis" in any phrase, and only in the owner's voice. Everything runs on this PC.
voice_id.npz holds learned numbers only, never audio. What you say is never written anywhere."""
import glob, logging, os, re
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "voice_id.npz")
RATE, CHUNK = 16000, 1280
NAME = re.compile(r"\b(jarvis|jaris|jarvi|jervis|jarvas|jarves|jarvus|javis|jarviz|garvis)\b", re.I)
ASK = r"\b(switch|move|go|open|change|take me|shift|jump|back)\b[^.?!]{0,25}"
SWITCH = {"code": re.compile(ASK + r"\bcode\b", re.I),
          "chat": re.compile(ASK + r"\b(chat|claude chat|normal claude)\b", re.I)}
# Requests that need the PC (only Code mode has the tools): on a Chat call these move the call to Code by themselves.
PC_TASK = re.compile(
    r"\b(g ?mail|e-?mails?|inbox|calendar|photoshop|resolve|premiere|capcut|github|copilot|downloads?|install|"
    r"click|screenshot|desktop|laptop|my (pc|computer|system|screen|files?|folders?|drive)|on (my|the) screen|"
    r"(open|launch|minimi[sz]e) (the |my )?\w+( app| folder| file| window)?|"
    r"(edit|cut|trim|render|export) (the |my |this )?(video|clip|reel|poster|photo)|(this|that|the) (file|folder))\b", re.I)


# The ears sometimes write a command in the past ("Jarvis switched to Code") or split an app's name. Put those right.
PAST = re.compile(r"^(\W*(?:(?:hey|ok|okay)\W+)?(?:jarvis|jaris)\W+)?(switch|open|turn|lock|mute|minimize|maximize|play|pause|launch|close)(?:e?d)\b", re.I)
SPELL = [(re.compile(r"\bjaris\b", re.I), "Jarvis"), (re.compile(r"\bcap ?c[ou]t\b", re.I), "CapCut"),
         (re.compile(r"\bphoto shop\b", re.I), "Photoshop"), (re.compile(r"\bgit hub\b", re.I), "GitHub")]
# "Jarvis, speak Telugu" / "go back to English". Short phrases only, so talking about a language never flips it.
TELUGU = re.compile(r"\b(t[aeiou]l+[aeiou]?g[uo]+|(to |te )?l[ue]goo)\b|తెలుగు", re.I)
ENGLISH = re.compile(r"\benglish\b|ఇంగ్లీ|ఇంగ్లి|ఆంగ్ల", re.I)
FLIP = re.compile(r"\b(switch|speak|speaking|talk|change|go|back|use|mode|jarvis|in|to)\b|మాట్లాడ|మార్చు|మారు|జార్విస్", re.I)


def tidy(text):
    text = PAST.sub(lambda m: (m.group(1) or "") + m.group(2), text.strip())
    for bad, good in SPELL:
        text = bad.sub(good, text)
    return text


def asks_language(text):
    """'te' or 'en' when a short phrase asks to change the offline language, else None."""
    if len(text.split()) > 6:
        return None
    te, en = TELUGU.search(text), ENGLISH.search(text)
    if bool(te) == bool(en) or not (FLIP.search(text) or len(text.split()) == 1):
        return None
    return "te" if te else "en"


class Segmenter:
    """Cuts the microphone stream into short stretches of speech."""
    def __init__(self):
        from openwakeword.vad import VAD
        self.vad, self.pre, self.seg, self.quiet = VAD(), [], [], 0

    def add(self, x):
        talking = float(self.vad.predict(x, frame_size=640)) > 0.4
        if not self.seg:
            self.pre = (self.pre + [x])[-5:]
            if talking:
                self.seg, self.quiet = list(self.pre), 0
            return None
        self.seg.append(x); self.quiet = 0 if talking else self.quiet + 1
        if self.quiet >= 5:                              # 0.4 s pause: the phrase is over
            out, self.seg, self.pre = self.seg, [], []
            return np.concatenate(out) if len(out) >= 10 else None
        if len(self.seg) >= 44:                          # long talking: check it in overlapping pieces
            out, self.seg = self.seg, self.seg[-14:]
            return np.concatenate(out)
        return None


class Ears:
    def __init__(self):
        import sherpa_onnx as so
        self.ex = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(
            model=os.path.join(HERE, "models", "voice_model.onnx"), num_threads=2))
        self.parakeet = self.whisper = self.telugu = None
        d = os.path.join(HERE, "models", "parakeet")
        if os.path.exists(os.path.join(d, "encoder.int8.onnx")):
            try:
                self.parakeet = so.OfflineRecognizer.from_transducer(
                    encoder=os.path.join(d, "encoder.int8.onnx"), decoder=os.path.join(d, "decoder.int8.onnx"),
                    joiner=os.path.join(d, "joiner.int8.onnx"), tokens=os.path.join(d, "tokens.txt"),
                    model_type="nemo_transducer", num_threads=4)
            except Exception:
                logging.exception("Parakeet could not start, using Whisper")
        if self.parakeet is None:
            self.load_whisper()
        logging.info("English ear: %s", "Parakeet" if self.parakeet else "Whisper base")

    def load_whisper(self):
        from faster_whisper import WhisperModel
        path = glob.glob(os.path.expanduser("~/.cache/huggingface/hub/models--Systran--faster-whisper-base/snapshots/*/model.bin"))[0]
        self.whisper = WhisperModel(os.path.dirname(path), device="cpu", compute_type="int8", cpu_threads=4)

    def embed(self, audio):
        s = self.ex.create_stream(); s.accept_waveform(RATE, np.asarray(audio, np.float32) / 32768); s.input_finished()
        v = np.array(self.ex.compute(s)); return v / (np.linalg.norm(v) + 1e-9)

    def says_jarvis(self, audio):
        return bool(NAME.search(self.words(audio)))

    def words(self, audio, hotwords="Jarvis"):
        a = np.asarray(audio, np.float32); a = a / max(np.abs(a).max(), 1) * 0.5
        if self.parakeet:
            s = self.parakeet.create_stream(); s.accept_waveform(RATE, a); self.parakeet.decode_stream(s)
            return tidy(s.result.text)
        seg, _ = self.whisper.transcribe(a, language="en", beam_size=1, without_timestamps=True,
                                         condition_on_previous_text=False, hotwords=hotwords)
        return tidy(" ".join(s.text for s in seg if s.no_speech_prob < 0.8))

    def load_telugu(self):
        """AI4Bharat's Telugu ear. Loaded the first time Telugu is asked for. True if it's ready."""
        d = os.path.join(HERE, "models", "telugu")
        if self.telugu is None and os.path.exists(os.path.join(d, "model.int8.onnx")):
            try:
                import onnx_asr
                self.telugu = onnx_asr.load_model("nemo-conformer-ctc", d, quantization="int8")
            except Exception:
                logging.exception("Telugu ear could not start")
        return self.telugu is not None

    def telugu_words(self, audio):
        a = np.asarray(audio, np.float32); a = a / max(np.abs(a).max(), 1) * 0.5
        return self.telugu.recognize(a, sample_rate=RATE).strip()

    def asks_to_switch(self, audio, mode=None):
        """'code' for "switch to Code", "open Claude Code"; 'chat' for "go back to chat"; else None.
        On a Chat call, a request that needs the PC (Gmail, clicking, apps, files) also gives 'code'."""
        text = self.words(audio, "Jarvis Claude Code chat Gmail Photoshop GitHub")
        return self.switch_for(text, mode)

    @staticmethod
    def switch_for(text, mode=None):
        if mode == "chat" and PC_TASK.search(text) and not SWITCH["chat"].search(text):
            return "code"
        # Only a clear request counts: it names Jarvis or says "switch", so normal talk about code never moves the call.
        if not (NAME.search(text) or re.search(r"\bswitch", text, re.I)):
            return None
        if SWITCH["code"].search(text):
            return "code"
        return "chat" if SWITCH["chat"].search(text) else None


class Owner:
    def __init__(self, path=FILE):
        with np.load(path) as d:
            self.refs, self.limit = d["refs"], float(d["limit"])

    def score(self, v):
        return float((self.refs @ v).max())


def _centre(vs):
    c = np.mean(vs, 0); return c / np.linalg.norm(c)


def learn(phrases, talk, others, path=FILE):
    """Each phrase is judged by references that never saw it, so the numbers are honest."""
    rest = [_centre(talk)] if len(talk) else []
    me = [max(float(r @ v) for r in [_centre(phrases[:i] + phrases[i + 1:])] + rest) for i, v in enumerate(phrases)]
    refs = np.array([_centre(phrases)] + rest)
    ot = [float((refs @ v).max()) for v in others]
    low, high = float(np.quantile(me, 0.1)), max(ot, default=0.2)
    limit = float(np.clip((low + high) / 2, 0.35, 0.7))
    ok, wrong = sum(s >= limit for s in me), sum(s >= limit for s in ot)
    good = ok >= 0.8 * len(me) and wrong <= 0.1 * max(len(ot), 1)
    if good:
        np.savez(path, refs=refs, limit=limit)
    return dict(good=good, me=ok, me_n=len(me), others=wrong, others_n=len(ot), limit=round(limit, 2),
                my_lowest=round(min(me), 2), other_highest=round(high, 2))
