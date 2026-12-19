"""Downloads the models Jarvis needs into models/ (about 90 MB). The local brain comes from Ollama:
   ollama pull qwen2.5:3b"""
import os, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/kusal/medium/"
FILES = {
    "models/voice_model.onnx": "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_CAM%2B%2B.onnx",
    "models/piper/en_US-kusal-medium.onnx": PIPER + "en_US-kusal-medium.onnx",
    "models/piper/en_US-kusal-medium.onnx.json": PIPER + "en_US-kusal-medium.onnx.json",
}
for rel, url in FILES.items():
    path = os.path.join(HERE, rel)
    if os.path.exists(path):
        print("have", rel); continue
    os.makedirs(os.path.dirname(path), exist_ok=True)
    print("downloading", rel); urllib.request.urlretrieve(url, path)
print("done")
