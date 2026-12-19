"""Guided recording: teaches Jarvis the owner's "Hey Jarvis"."""
import glob, logging, os, queue, sys, threading, time, traceback, wave
import tkinter as tk
import numpy as np
import voice_filter as vf
import speaker as sp
from jarvis import HERE, CYAN, GOLD, RED

TALK = 30
SAY = [("Jarvis", "normal voice"), ("Hey Jarvis", "normal voice"), ("Wake up, Jarvis", "normal voice"),
       ("Jarvis, Jarvis", "a bit louder"), ("Jarvis", "a bit quieter"), ("Okay Jarvis, are you there?", "normal voice"),
       ("Hey, wake up Jarvis", "from further away"), ("Jarvis", "from further away"),
       ("Good morning Jarvis", "normal voice"), ("Jarvis, open my project", "normal voice")]


class Setup:
    def __init__(self):
        self.title, self.sub, self.col, self.level, self.done = "Voice setup", "Loading...", CYAN, 0, 0.0
        self.go = threading.Event(); self.closed = False
        r = self.root = tk.Tk(); r.title("Jarvis voice setup"); r.configure(bg="#03111a")
        r.geometry("640x380+60+60"); r.attributes("-topmost", True); r.protocol("WM_DELETE_WINDOW", self.close)
        self.c = tk.Canvas(r, bg="#03111a", highlightthickness=0); self.c.pack(fill="both", expand=True)
        self.b = tk.Button(r, text="START", command=self.go.set, font=("Bahnschrift", 16, "bold"), bg=CYAN,
                           fg="#03111a", relief="flat", padx=30, pady=6)
        threading.Thread(target=self.run, daemon=True).start(); self.draw()

    def close(self):
        self.closed = True
        if os.path.exists(vf.BUSY):
            os.remove(vf.BUSY)
        self.root.destroy()

    def draw(self):
        c = self.c; c.delete("all"); w = c.winfo_width()
        c.create_text(w / 2, 90, text=self.title, fill=self.col, font=("Bahnschrift", 26, "bold"), width=w - 40, justify="center")
        c.create_text(w / 2, 170, text=self.sub, fill="white", font=("Bahnschrift", 14), width=w - 60, justify="center")
        c.create_rectangle(60, 235, w - 60, 243, fill="#0a3a4a", outline="")
        c.create_rectangle(60, 235, 60 + (w - 120) * min(self.level, 1), 243, fill=self.col, outline="")
        c.create_rectangle(60, 350, w - 60, 356, fill="#0a3a4a", outline="")
        c.create_rectangle(60, 350, 60 + (w - 120) * self.done, 356, fill=CYAN, outline="")
        self.root.after(60, self.draw)

    def say(self, title, sub, col=CYAN):
        self.title, self.sub, self.col = title, sub, col

    def button(self, text):
        self.go.clear(); self.b.config(text=text); self.b.place(relx=0.5, y=295, anchor="center")
        self.go.wait(); self.b.place_forget()

    def chunk(self):
        x = self.q.get(timeout=5); self.level = float(np.sqrt(np.mean(x.astype(float) ** 2))) / 3000
        return x

    def phrases(self, seconds, many=False):
        """Stretches of speech heard in the next few seconds (just the first one unless many)."""
        while not self.q.empty():
            self.q.get_nowait()
        cut, end, out = sp.Segmenter(), time.time() + seconds, []
        while time.time() < end or cut.seg:
            p = cut.add(self.chunk())
            if p is not None:
                out.append(p)
                if not many or time.time() >= end:
                    break
        return out

    def run(self):
        try:
            import sounddevice as sd
            self.ears, self.q = sp.Ears(), queue.Queue()
            clips = []
            for f in sorted(glob.glob(os.path.join(HERE, "other_voices", "*.wav"))):
                with wave.open(f) as w:
                    clips.append((f, np.frombuffer(w.readframes(w.getnframes()), np.int16)))
            others = [self.ears.embed(a) for _, a in clips]
            self.say("Teach Jarvis your voice", "End any Claude voice call first, and find a quiet moment.\n"
                     f"You will say {len(SAY)} short phrases, then talk for {TALK} seconds. No audio is saved.")
            self.button("START"); open(vf.BUSY, "w").close()
            with sd.InputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1280,
                                callback=lambda d, *_: self.q.put(d[:, 0].copy())):
                mine, misses = [], 0
                while len(mine) < len(SAY):
                    words, how = SAY[len(mine)]
                    self.say(f"Say \"{words}\"", f"{len(mine) + 1} of {len(SAY)}: {how}", GOLD)
                    got = self.phrases(8)
                    if not got or not self.ears.says_jarvis(got[0]):
                        misses += 1
                        if misses >= 10:
                            self.say("I can't hear you well enough", "Check the microphone, then run this again.", RED); return
                        self.say("Didn't catch that", "Try again, a little clearer."); time.sleep(1.2); continue
                    mine.append(self.ears.embed(got[0])); self.done = len(mine) / (len(SAY) + 6)
                    self.say("Got it", "Wait for the next one..."); time.sleep(1.0)
                self.say("Now just talk", f"Describe your day or read something aloud for {TALK} seconds.\n"
                         "The bar below shows that I hear you.", GOLD)
                talk = [self.ears.embed(a) for a in self.phrases(TALK, many=True)]
                self.done = 14 / 16
                self.say("Please stay quiet", "Playing other voices through your speakers, so Jarvis learns to ignore them.")
                time.sleep(1.0); until = time.time() + 20
                while time.time() < until and self.phrases(2):
                    pass                                 # the owner is still talking: wait for silence
                for f, a in clips:
                    if f.endswith("-0.wav"):
                        sd.play(a, 16000); others += [self.ears.embed(p) for p in self.phrases(len(a) / 16000 + 1.2)]; sd.stop()
            self.say("Learning...", "A few seconds.")
            r = sp.learn(mine, talk, others); self.done = 1.0; logging.info("voice setup %s", r)
            stats = f"You: accepted {r['me']} of {r['me_n']}.   Other voices: accepted {r['others']} of {r['others_n']}."
            if r["good"]:
                self.say("Done", stats + "\nJust say \"Jarvis\" in any phrase. You can close this window.")
            else:
                self.say("Not reliable enough", stats + "\nNothing was changed. Try again somewhere quieter.", RED)
        except Exception as e:
            if not self.closed:
                logging.error("voice setup failed: %s", traceback.format_exc()); self.say("Something went wrong", str(e)[:150], RED)
        finally:
            if os.path.exists(vf.BUSY):
                os.remove(vf.BUSY)


if __name__ == "__main__":
    Setup().root.mainloop()
