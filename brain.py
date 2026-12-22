"""Claude as Jarvis's background brain: Jarvis hears you and speaks in its own voice, Claude does the thinking.

It runs the Claude Code program in the background ("claude -p"), signed in with your own Claude plan, with
no tools at all: it can only think and answer. PC actions stay in Jarvis's own safe list (instant.py).
One conversation is kept per Jarvis session (--resume), so Claude remembers what was said a minute ago."""
import json, logging, os, re, shutil, subprocess, threading

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = "sonnet"   # quick to answer out loud; "opus" thinks deeper but is slower, "" uses your Claude Code default
PERSONA = ("You are Jarvis, Karthik's personal voice assistant on his Windows laptop. Your answers are spoken "
           "aloud by Jarvis's own voice, so answer in one to three short, natural sentences: no lists, no markdown, "
           "no emojis, no code. Be polite, warm and helpful, like a calm, courteous butler; never sarcastic. "
           "You have no tools in this mode. Jarvis itself opens apps, plays or pauses videos, moves the mouse, "
           "clicks, scrolls, changes volume and brightness, and sets reminders and notes when he asks, so never "
           "say you can't do those; if he asks for something else on the PC, briefly suggest he say "
           "'switch to Claude Code' for a full Claude Code call.")


def clean_env():
    """This PC's normal environment, without the Claude app's own settings. Jarvis can be started from inside the
    Claude app (by a Claude session); then those settings would make Claude Code refuse its own sign-in."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}


def find_cli():
    """The Claude Code program installed for this user, or None."""
    for p in (shutil.which("claude"), os.path.expandvars(r"%USERPROFILE%\.local\bin\claude.exe"),
              os.path.expandvars(r"%APPDATA%\npm\claude.cmd")):
        if p and os.path.exists(p):
            return p
    return None


class ClaudeBrain:
    def __init__(self):
        self.cli, self.session, self.lock = find_cli(), None, threading.Lock()

    def available(self):
        return bool(self.cli)

    def check(self, timeout=60):
        """(True, '') if Claude answers; else (False, why) - e.g. not installed or not signed in."""
        if not self.cli:
            return False, "Claude Code is not installed"
        try:
            out = subprocess.run([self.cli, "-p", "Reply with the single word: ready", "--tools", ""],
                                 capture_output=True, text=True, timeout=timeout, cwd=HERE,
                                 env=clean_env(), creationflags=subprocess.CREATE_NO_WINDOW, encoding="utf-8", errors="replace")
        except Exception as e:
            return False, str(e)[:120]
        text = (out.stdout + out.stderr).strip()
        return ("ready" in text.lower() and "not logged in" not in text.lower()), text[:160]

    def reset(self):
        self.session = None                    # a new Jarvis conversation starts a new Claude conversation

    def reply(self, text, on_sentence, cloud=None):
        """Streams Claude's answer, handing over each finished sentence as soon as it is ready. Returns the full text."""
        with self.lock:
            cmd = [self.cli, "-p", text, "--output-format", "stream-json", "--verbose", "--include-partial-messages",
                   "--tools", "", "--append-system-prompt", PERSONA] + (["--model", MODEL] if MODEL else [])
            if self.session:
                cmd += ["--resume", self.session]
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=HERE, text=True,
                                 encoding="utf-8", errors="replace", env=clean_env(), creationflags=subprocess.CREATE_NO_WINDOW)
            full, buf, final = "", "", None
            try:
                for line in p.stdout:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("session_id"):
                        self.session = ev["session_id"]
                    if ev.get("type") == "stream_event":
                        d = ev.get("event", {}).get("delta", {})
                        if d.get("type") == "text_delta":
                            full += d.get("text", ""); buf += d.get("text", "")
                            while True:
                                m = re.search(r"(.+?[.!?])\s+", buf, re.S)
                                if not m:
                                    break
                                on_sentence(clean(m.group(1))); buf = buf[m.end():]
                    elif ev.get("type") == "result":
                        final = ev.get("result") or ""
                        if ev.get("is_error"):
                            logging.info("claude brain error: %s", final[:160])
            finally:
                p.wait(timeout=30)
            if not full and final:             # no partial messages came: speak the whole answer at once
                full = buf = final
            if buf.strip():
                on_sentence(clean(buf))
            if not full:
                raise RuntimeError("Claude gave no answer: " + (p.stderr.read() or "")[:160])
            return full


def clean(s):
    return re.sub(r"[*_#`>\[\]]", "", s).strip()
