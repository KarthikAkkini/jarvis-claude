# Jarvis for Claude

A "Hey Jarvis" voice assistant for Windows that uses the **Claude desktop app** as its brain when online,
and a **local model** when there's no internet.

## What it does

1. **Always listening** for "Hey Jarvis". Starts with Windows, and only answers its owner's voice (voice ID).
2. **Animated orb**: a glowing, voice-reactive orb floats over the desktop (cyan live, gold for approvals, green offline).
3. **Online = Claude**: opens the Claude app, starts a voice call in Chat, and moves to Code by itself when a request needs the PC
   (email, files, apps). Anything risky still waits for your approval in Claude. Jarvis never presses approval buttons.
4. **Instant commands** (no AI, no waiting): open / maximize / minimize apps, volume, mute, play / pause / next,
   screen brightness, lock screen.
5. **Screen agent**: "click Save", "press Sign in", "double click Recycle Bin". Jarvis finds it in the window you're
   using, shows a glowing lens on it for a moment, then clicks. Move the mouse or press Esc while the lens is up and
   nothing is clicked. "Show numbers" puts a number on everything clickable; then say "click 7". If several things
   share a name, Jarvis numbers just those and asks which one. It never clicks inside the Claude app.
6. **Reminders, timers and notes**, spoken out loud when due, plus folder shortcuts ("open my downloads folder").
7. **Offline mode**: no internet? Jarvis talks on its own with a local model through Ollama (qwen2.5:3b) and an offline
   Piper voice. Say "go back online" to hand back to Claude.
8. **One assistant, two brains**: a shared journal on your PC lets the offline side know what happened on Claude calls.
   Jarvis mutes Claude's mic while it speaks, so Claude never answers Jarvis's voice.

## Files

| File | What it is |
| --- | --- |
| `jarvis.py` | Main program: wake word, mic, call control, orb screen, offline chat, reminders clock |
| `claude_bridge.ps1` | Drives the Claude desktop app through Windows UI Automation (start / end call, Chat / Code, mic) |
| `hud.py` | The animated orb (Pillow frames on a per-pixel-alpha layered window) |
| `offline.py` | Offline brain (Ollama) and voice (Piper) |
| `instant.py` | Instant app and PC controls |
| `screen.py`, `screen_agent.ps1` | Screen agent: finds things on screen (Windows UI Automation), the click lens and number badges |
| `jot.py` | Reminders, notes, folders and the shared journal |
| `speaker.py`, `voice_filter.py`, `voice_setup.py` | Owner voice ID and the voice teaching window |

## Setup (Windows, Python 3.13)

```powershell
py -3.13 -m pip install --user -r requirements.txt
py -3.13 get_models.py
ollama pull qwen2.5:3b
```

Then run `TEACH MY VOICE.bat` once to teach it your voice, and `START JARVIS.bat` (or put a shortcut to it in your
Startup folder). Right-click the orb to quit Jarvis. Click it to start or end a call.

Your voiceprint, logs, notes, reminders and journal are kept on your PC and are not part of this repository.
