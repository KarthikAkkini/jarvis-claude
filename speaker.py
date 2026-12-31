"""Hears "Jarvis" in any phrase, and only in the owner's voice. Everything runs on this PC.
voice_id.npz holds learned numbers only, never audio. What you say is never written anywhere."""
import glob, logging, os, re
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "voice_id.npz")
RATE, CHUNK = 16000, 1280
NAME = re.compile(r"\b(jarvis|jarvi|jervis|jarvas|jarves|jarvus|javis|jarviz|garvis)\b", re.I)
ASK = r"\b(switch|move|go|open|change|take me|shift|jump|back)\b[^.?!]{0,25}"
SWITCH = {"code": re.compile(ASK + r"\bcode\b", re.I),
          "chat": re.compile(ASK + r"\b(chat|claude chat|normal claude)\b", re.I)}
# Requests that need the PC (only Code mode has the tools): on a Chat call these move the call to Code by themselves.
PC_TASK = re.compile(
    r"\b(g ?mail|e-?mails?|inbox|calendar|photoshop|resolve|premiere|capcut|github|copilot|downloads?|install|"
    r"click|screenshot|desktop|laptop|my (pc|computer|system|screen|files?|folders?|drive)|on (my|the) screen|"
    r"(open|launch|minimi[sz]e) (the |my )?\w+( app| folder| file| window)?|"
    r"(edit|cut|trim|render|export) (the |my |this )?(video|clip|reel|poster|photo)|(this|that|the) (file|folder))\b", re.I)


USE_GPU = True                # hear on the NVIDIA graphics card (much quicker, little memory); False: the processor
TALK_MODEL = "small.en"      # what you say is heard with this Whisper model ("base" is quicker but mishears more)


def addressed(text, strict=False):
    """Is this phrase spoken to Jarvis? The name has to open it (after "hey", "ok", "hi", "yo"), close it,
    or be most of a very short phrase. "Tell Claude about my Jarvis project" does not count.
    strict: the name must open the phrase (for the wake-word model's short clips, which can cut a sentence off)."""
    w = re.findall(r"[a-z']+", text.lower())
    if not w:
        return False
    hit = [i for i, x in enumerate(w) if NAME.fullmatch(x)]
    if not hit:
        return False
    i = hit[0]
    lead = w[:i]
    return (all(x in ("hey", "ok", "okay", "hi", "hello", "yo", "oh", "um", "uh", "so") for x in lead) and len(lead) <= 2) \
        or (not strict and (hit[-1] >= len(w) - 1 or len(w) <= 3))


class Segmenter:
    """Cuts the microphone stream into stretches of speech (one block = 80 ms).

    For the wake word (default): a 0.4 s pause ends a phrase, and long talk is checked in overlapping 3.5 s pieces.
    For conversation (Segmenter(pause=12, longest=190, overlap=0)): a phrase lasts until you pause for about 1 s,
    up to 15 s, so a whole sentence arrives in one piece instead of chopped up."""
    def __init__(self, pause=5, longest=44, overlap=14, vad=None):
        if vad is None:
            from openwakeword.vad import VAD
            vad = VAD()
        self.vad, self.pre, self.seg, self.quiet = vad, [], [], 0
        self.pause, self.longest, self.overlap = pause, longest, overlap

    def speech(self, x):
        return float(self.vad.predict(x, frame_size=640)) > 0.4

    def reset(self):
        self.pre, self.seg, self.quiet = [], [], 0

    def add(self, x, talking=None):
        if talking is None:
            talking = self.speech(x)
        if not self.seg:
            self.pre = (self.pre + [x])[-5:]
            if talking:
                self.seg, self.quiet = list(self.pre), 0
            return None
        self.seg.append(x); self.quiet = 0 if talking else self.quiet + 1
        if self.quiet >= self.pause:                     # a pause: the phrase is over
            out, self.seg, self.pre = self.seg, [], []
            return np.concatenate(out) if len(out) >= 10 else None
        if len(self.seg) >= self.longest:                # long talking: hand it over (in overlapping pieces if asked)
            out = self.seg
            self.seg = self.seg[-self.overlap:] if self.overlap else []
            return np.concatenate(out)
        return None


def _find_nvidia():
    """Lets the speech model find NVIDIA's libraries (pip: nvidia-cublas-cu12, nvidia-cudnn-cu12)."""
    import importlib.util
    for name in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = importlib.util.find_spec(name)
        except ImportError:
            continue
        for d in (spec.submodule_search_locations or []) if spec else []:
            b = os.path.join(d, "bin")
            if os.path.isdir(b) and b not in os.environ["PATH"]:
                os.environ["PATH"] = b + os.pathsep + os.environ["PATH"]; os.add_dll_directory(b)


class Ears:
    def __init__(self):
        import sherpa_onnx as so
        from faster_whisper import WhisperModel
        self.ex = so.SpeakerEmbeddingExtractor(so.SpeakerEmbeddingExtractorConfig(
            model=os.path.join(HERE, "models", "voice_model.onnx"), num_threads=2))
        def local(name):
            p = glob.glob(os.path.expanduser(f"~/.cache/huggingface/hub/models--Systran--faster-whisper-{name}/snapshots/*/model.bin"))
            return os.path.dirname(p[0]) if p else None
        self.gpu, talk = False, local(TALK_MODEL)
        if USE_GPU and talk:
            try:
                _find_nvidia()
                self.talker = self.whisper = WhisperModel(talk, device="cuda", compute_type="int8_float16")
                self._hear(self.talker, np.zeros(RATE, np.float32), "Jarvis", 1)      # a missing library shows up here
                self.gpu = True
            except Exception as e:
                logging.info("ears: graphics card not usable (%s), using the processor", str(e)[:120])
        logging.info("ears: listening on the %s", "graphics card" if self.gpu else "processor")
        if not self.gpu:
            self._load_cpu(WhisperModel, local)

    def _load_cpu(self, WhisperModel, local):
        # Two ears: "base" is quick, for spotting "Jarvis"; "small.en" understands far better, for what you actually say.
        self.whisper = WhisperModel(local("base"), device="cpu", compute_type="int8", cpu_threads=4)
        talk = local(TALK_MODEL)
        if not talk:
            try:
                from huggingface_hub import snapshot_download
                talk = snapshot_download("Systran/faster-whisper-" + TALK_MODEL)   # once, about 480 MB
            except Exception:
                talk = None
        self.talker = WhisperModel(talk, device="cpu", compute_type="int8", cpu_threads=8) if talk else self.whisper

    def embed(self, audio):
        s = self.ex.create_stream(); s.accept_waveform(RATE, np.asarray(audio, np.float32) / 32768); s.input_finished()
        v = np.array(self.ex.compute(s)); return v / (np.linalg.norm(v) + 1e-9)

    def says_jarvis(self, audio):
        """True only if you are talking TO Jarvis ("Jarvis, ...", "Hey Jarvis", "... thanks Jarvis"),
        not just mentioning it ("my Jarvis project is ...")."""
        return addressed(self.words(audio, fast=True))

    def words(self, audio, hotwords="Jarvis", fast=False):
        a = np.asarray(audio, np.float32); a = a / max(np.abs(a).max(), 1) * 0.5
        return self._hear(self.whisper if fast else self.talker, a, hotwords, 1 if fast else 3)

    @staticmethod
    def _hear(model, a, hotwords, beam):
        seg, _ = model.transcribe(a, language="en", beam_size=beam, without_timestamps=True,
                                  condition_on_previous_text=False, hotwords=hotwords)
        return " ".join(s.text for s in seg if s.no_speech_prob < 0.8).strip()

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
