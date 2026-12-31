"""Downloads the models Jarvis needs into models/ (about 440 MB). The local brain comes from Ollama:
   ollama pull qwen2.5:3b
The speech model Whisper "small.en" (about 480 MB) downloads by itself the first time Jarvis listens."""
import hashlib, os, tarfile, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/kusal/medium/"
FILES = {
    "models/voice_model.onnx": "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_CAM%2B%2B.onnx",
    "models/piper/en_US-kusal-medium.onnx": PIPER + "en_US-kusal-medium.onnx",
    "models/piper/en_US-kusal-medium.onnx.json": PIPER + "en_US-kusal-medium.onnx.json",
}
# Jarvis's natural offline voice (Kokoro, through sherpa-onnx), checked against its published SHA-256.
KOKORO = ("models/kokoro-multi-lang-v1_0",
          "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_0.tar.bz2",
          "60703707bc05ccd48d60e1eb723f38b07d6e474795a0b6a588d7220400e0f7a4")

for rel, url in FILES.items():
    path = os.path.join(HERE, rel)
    if os.path.exists(path):
        print("have", rel); continue
    os.makedirs(os.path.dirname(path), exist_ok=True)
    print("downloading", rel); urllib.request.urlretrieve(url, path)

rel, url, sha = KOKORO
if os.path.exists(os.path.join(HERE, rel, "model.onnx")):
    print("have", rel)
else:
    tmp = os.path.join(HERE, "models", "kokoro.tar.bz2")
    print("downloading", rel, "(350 MB)"); urllib.request.urlretrieve(url, tmp)
    h = hashlib.sha256()
    with open(tmp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    if h.hexdigest() != sha:
        os.remove(tmp); raise SystemExit("Kokoro download is damaged (checksum mismatch); run again")
    with tarfile.open(tmp) as t:
        t.extractall(os.path.join(HERE, "models"), filter="data")
    os.remove(tmp)
print("done")
