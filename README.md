# JARVIS — your personal laptop assistant 🤖

A voice assistant for your Windows laptop, powered by **OpenRouter** (an
OpenAI-compatible gateway to many models — NVIDIA, Meta, Qwen, Google, etc.).
Tell it what you want in plain English and it actually does it — opens apps, runs
terminal commands, types messages, searches the web, takes screenshots, controls
the system, and chats.

## Setup (one time)

1. **Get an OpenRouter API key:** https://openrouter.ai/keys
2. Open the **`.env`** file in this folder and set:
   ```
   OPENROUTER_API_KEY=your_key_here
   JARVIS_MODEL=nvidia/nemotron-3-super-120b-a12b:free
   ```
   The default model is free and supports the tool-calling JARVIS needs to run
   actions. Browse alternatives at
   https://openrouter.ai/models?supported_parameters=tools
3. Dependencies are already installed. (If you ever need to reinstall:
   `python -m pip install -r requirements.txt`)

> Note: we use the `openai` Python library as the *connector* — it's pointed at
> openrouter.ai with your OpenRouter key. No OpenAI account is involved.

## Run it

Double-click **`start.bat`**. A holographic HUD opens — glowing rotating rings
and an arc-reactor core that pulses while JARVIS listens, thinks, and speaks.

**It is voice only — there is no typing.** JARVIS greets you, then listens.
Just talk:

- "open chrome"
- "open notepad and type a thank-you note to my manager"
- "run git status"
- "open a terminal on my desktop and run python --version"
- "use claude code to write me a tic tac toe game on my desktop"
- "type git status into the terminal and press enter"
- "search google for python tutorials" → then "click the Real Python result"
- "play believer by imagine dragons on youtube"  (it actually plays it)
- "pause the video" / "press space" / "skip to the next video"
- "scroll down" / "go back"
- "take a screenshot"
- "write a polite email asking for a deadline extension and copy it to my clipboard"
- "what apps are running?"
- "lock my laptop"

It auto-detects when you stop speaking, does the task, and replies out loud.
Say **"quit" / "bye"** or press **Esc** to shut down. Press **F11** for fullscreen.

### Controlling the browser (search / click / play)

JARVIS drives its **own Chrome window** (a dedicated "JARVIS" profile) so it can
actually search, click links, fill fields, and play videos — things it can't do
to a normal Chrome window. The first time it opens, log into any sites you want
(YouTube, Gmail, etc.) and those logins stick for next time.

- "open youtube" / "open gmail.com"
- "search for <anything>" → "click <the visible text of a result>"
- "play <song/video> on youtube"
- "type hello world and press enter"
- "scroll down" / "go back"

For things outside the browser, it can also press keyboard shortcuts and click:
"press alt tab", "press ctrl w", "volume up", "click at 800 400".

### Terminal & Claude Code

- "open a terminal and run npm run dev" → opens a **visible** terminal that runs it
- "use claude code to fix the bug in app.py" → opens a terminal with **Claude Code**
  already started on that request (it works in the current folder, or say a folder
  like "on my desktop")
- "type `git status` into the terminal" → focuses the terminal window and types it

(`run_command` is still used for quick silent checks where you don't need a window.)

The HUD shows live status on the left (state, mic, model) and a running log of
what you said and what JARVIS replied on the right.

### Launchers

| File | What it does |
|---|---|
| `start.bat` | Launches the HUD with no console window (normal use) |
| `start-debug.bat` | Same, but keeps a console open to show errors/logs |

### How voice works

`SpeechRecognition` + `pyttsx3` + `sounddevice` (already installed — no PyAudio /
C++ compiler needed). Speech-to-text uses Google's free online service (needs
internet); the spoken replies are generated offline.

Troubleshooting:
- See your microphones / run a quick mic test: `python voice.py`
- If it doesn't hear you, set the right **Microphone Array** as your Windows
  default input device.
- To see errors, launch with `start-debug.bat` instead of `start.bat`.

## What it can do (the tools)

Defined in **`tools.py`** — add your own any time:

| Ability | Example |
|---|---|
| Open apps | "open spotify" |
| Close apps | "close notepad" |
| Run shell commands | "run dir" |
| Open a terminal | "open terminal here" |
| Type text into any window | "type my address into this box" |
| Web search / open URLs | "search for python tutorials" |
| Play on YouTube | "play coding music" |
| Read/write the clipboard | "copy this to clipboard" |
| Screenshots | "take a screenshot" |
| Read/write files | "make a file todo.txt with my tasks" |
| List running apps | "what's running?" |
| System control | "lock / sleep / restart / volume up" |

### Customizing

- **Add an app shortcut:** edit the `APP_ALIASES` dict at the top of `tools.py`.
- **Add a new ability:** write a Python function with a clear docstring + type
  hints in `tools.py`, then add it to the `ALL_TOOLS` list. The model will use it
  automatically.
- **Change the personality / name / model:** edit `.env` (`JARVIS_NAME`,
  `JARVIS_MODEL`) or the `SYSTEM_PROMPT` in `jarvis.py`.

## Notes

- Your API key lives only in `.env` on your laptop. `.gitignore` keeps it out of git.
- JARVIS confirms before destructive things (shutdown, killing processes) unless
  you're explicit.
"# jarvis-" 
