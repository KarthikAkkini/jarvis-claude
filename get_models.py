"""Downloads the models Jarvis needs into models/ (about 900 MB on disk). Safe to run again: it skips what you have.
The local brains come from Ollama:  ollama pull qwen3:4b-instruct  and, for Telugu,  ollama pull gemma3:4b"""
import os, tarfile, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
TELUGU = "https://huggingface.co/OpenVoiceOS/ai4bharat-indicconformer-te-onnx/resolve/main/"
KUSAL, VENKATESH = "en/en_US/kusal/medium/en_US-kusal-medium.onnx", "te/te_IN/venkatesh/medium/te_IN-venkatesh-medium.onnx"
FILES = {
    "models/voice_model.onnx": SHERPA + "speaker-recongition-models/wespeaker_en_voxceleb_CAM%2B%2B.onnx",
    "models/piper/en_US-kusal-medium.onnx": PIPER + KUSAL,
    "models/piper/en_US-kusal-medium.onnx.json": PIPER + KUSAL + ".json",
    "models/piper/te_IN-venkatesh-medium.onnx": PIPER + VENKATESH,            # Telugu voice
    "models/piper/te_IN-venkatesh-medium.onnx.json": PIPER + VENKATESH + ".json",
    "models/telugu/config.json": TELUGU + "config.json",                      # Telugu ear: AI4Bharat IndicConformer (MIT)
    "models/telugu/vocab.txt": TELUGU + "vocab.txt",
    "models/telugu/model.int8.onnx": TELUGU + "model.int8.onnx",
}
PARAKEET = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"                       # English ear: NVIDIA Parakeet (CC BY 4.0)


def fetch(url, path):
    """Downloads next to the target first, so a dropped connection never leaves a broken model behind."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    urllib.request.urlretrieve(url, path + ".tmp"); os.replace(path + ".tmp", path)


def main():
    for rel, url in FILES.items():
        path = os.path.join(HERE, rel)
        if os.path.exists(path):
            print("have", rel); continue
        print("downloading", rel); fetch(url, path)
    folder = os.path.join(HERE, "models", "parakeet")
    if os.path.exists(os.path.join(folder, "encoder.int8.onnx")):
        print("have models/parakeet")
    else:
        print("downloading models/parakeet (480 MB, this one takes a while)")
        pack, work = os.path.join(HERE, "models", "parakeet.tar.bz2"), os.path.join(HERE, "models", "parakeet_new")
        if not os.path.exists(pack):
            fetch(SHERPA + "asr-models/" + PARAKEET + ".tar.bz2", pack)
        with tarfile.open(pack) as t:
            t.extractall(work, filter="data")
        os.replace(os.path.join(work, PARAKEET), folder)
        os.rmdir(work); os.remove(pack)
    print("done")


if __name__ == "__main__":
    main()
