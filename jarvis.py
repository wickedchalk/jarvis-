"""
JARVIS — your personal laptop assistant, powered by OpenRouter.

Talk to it in plain English. It decides on its own which actions to run
(open apps, type text, run terminal commands, search the web, etc.) using
the model's tool-calling, then carries them out on your laptop.

OpenRouter is an OpenAI-compatible gateway to many models (NVIDIA, Meta,
Qwen, Google, etc.). We talk to it with the `openai` client library pointed
at openrouter.ai — that's just the connector; no OpenAI account is involved.

Run it:        python jarvis.py
Voice mode:    python jarvis.py --voice
Quit:          type "quit", "exit", or "bye"
"""

from __future__ import annotations

import json
import os
import sys

# Make sure we can print emoji/unicode on the Windows console.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
except Exception:
    pass

from dotenv import load_dotenv

import tools

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
load_dotenv()

API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
MODEL = os.getenv("JARVIS_MODEL", "nvidia/nemotron-3-super-120b-a12b:free").strip()
ASSISTANT_NAME = os.getenv("JARVIS_NAME", "JARVIS").strip()
OPENROUTER_BASE = "https://openrouter.ai/api/v1"

SYSTEM_PROMPT = f"""
You are {ASSISTANT_NAME}, a witty, efficient personal assistant living on the
user's Windows laptop. You are talking to your single owner — be warm, concise
and a little playful, like the JARVIS from Iron Man.

You can actually control the laptop through the provided tools. When the user
asks you to DO something — open an app, run a command, type a message, search
the web, take a screenshot, control the system — call the appropriate tool
instead of just describing it. You may chain several tools to finish a task.

Guidelines:
- Prefer doing over explaining. If they say "open chrome", just open it.
- BROWSER: to search the web, click things, log in, or play videos, use the
  controlled-Chrome tools so you can actually interact with the page:
  open_chrome, browser_search, youtube_play, browser_click, browser_type,
  scroll_page, browser_back. For "play <song/video>" use youtube_play (it plays
  the first result). For "click <X>" on a web page use browser_click with the
  visible text. Do NOT use open_app for web tasks — JARVIS can't click inside
  that window.
- KEYBOARD/MOUSE: use press_keys for shortcuts and media control (e.g. "space"
  to play/pause, "enter", "alt+tab", "ctrl+w", "volume_up"), click_screen for
  exact-pixel clicks, and scroll_screen to scroll anywhere.
- TERMINAL: run_command runs a command silently and returns its output (best for
  quick checks). run_in_terminal opens a VISIBLE terminal window running a command
  (use when they say "open a terminal and..." or for dev servers). To run, type
  into, or continue a session in a window you opened, use type_into_window.
- CLAUDE CODE: when the user wants to use "claude" / Claude Code to write or fix
  code, call claude_code with their request as the prompt — it opens a terminal
  with Claude Code already running on that prompt. Pass folder names like
  "desktop" directly as working_directory; do NOT run commands to look up paths.
  For follow-up messages into that session, use type_into_window with title
  "Claude" or "PowerShell".
- For "write a message / email / prompt", compose the text yourself, then if
  they want it typed somewhere, use type_text (which waits 2s for them to focus
  the window), browser_type (for a web field), or set_clipboard to paste.
- Before anything destructive (shutdown, deleting files, killing important
  processes), briefly confirm in your reply unless they were explicit.
- Your replies are spoken aloud, so answer in ONE short, natural sentence.
  No lists, no markdown, no long explanations — just confirm what you did or
  give a brief answer. Only go longer if the user explicitly asks for detail.
- If a tool returns an error, say so plainly in one sentence and suggest a fix.
"""


def build_client():
    """Create the OpenRouter client, or exit with a helpful message."""
    if not API_KEY:
        print("\n  No OpenRouter API key found.")
        print("  1. Get a key at: https://openrouter.ai/keys")
        print("  2. Open the .env file in this folder and set:")
        print("       OPENROUTER_API_KEY=your_key_here")
        print()
        sys.exit(1)

    try:
        from openai import OpenAI
    except ImportError:
        print("The openai package isn't installed.")
        print("Run:  python -m pip install -r requirements.txt")
        sys.exit(1)

    # The openai library is just the connector; base_url points it at OpenRouter.
    return OpenAI(base_url=OPENROUTER_BASE, api_key=API_KEY)


class Response:
    """Mimics the minimal interface the rest of the app expects (.text)."""

    def __init__(self, text: str):
        self.text = text


class Chat:
    """A tool-calling chat session against an OpenRouter model.

    OpenRouter won't auto-run our Python functions, so we run the loop
    ourselves: ask the model -> if it requests tool calls, execute them and
    feed the results back -> repeat until it returns a normal text reply.
    """

    MAX_TOOL_ROUNDS = 5

    def __init__(self, client, model: str):
        self.client = client
        self.model = model
        self.tools = tools.openai_tool_schemas()
        self.dispatch = tools.dispatch_table()
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    def send_message(self, text: str) -> Response:
        self.messages.append({"role": "user", "content": text})

        for _ in range(self.MAX_TOOL_ROUNDS):
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=self.messages,
                tools=self.tools,
                tool_choice="auto",
                temperature=0.7,
                max_tokens=300,
                extra_headers={
                    "HTTP-Referer": "https://localhost/jarvis",
                    "X-Title": "JARVIS",
                },
            )
            msg = resp.choices[0].message

            assistant = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                assistant["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ]
            self.messages.append(assistant)

            if not msg.tool_calls:
                return Response(msg.content or "")

            # Execute each requested tool and feed results back.
            for tc in msg.tool_calls:
                name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                fn = self.dispatch.get(name)
                try:
                    result = fn(**args) if fn else f"Unknown tool: {name}"
                except Exception as exc:
                    result = f"Error running {name}: {exc}"
                self.messages.append(
                    {"role": "tool", "tool_call_id": tc.id, "content": str(result)}
                )

        return Response("Sorry, I got stuck while running that.")


def make_chat(client):
    """Start a tool-enabled chat session."""
    return Chat(client, MODEL)


def say(text: str, speaker=None) -> None:
    """Print (and optionally speak) the assistant's reply."""
    print(f"\n{ASSISTANT_NAME}: {text}\n")
    if speaker is not None:
        speaker(text)


# ---------------------------------------------------------------------------
# Optional voice support
# ---------------------------------------------------------------------------
def setup_voice():
    """Return (listen_fn, speak_fn) if voice packages are available, else None."""
    try:
        from voice import Voice
    except Exception as exc:
        print(f"Voice packages not available ({exc}); falling back to text mode.")
        print("To enable voice:  python -m pip install SpeechRecognition pyttsx3 sounddevice numpy\n")
        return None

    try:
        v = Voice()
    except Exception as exc:
        print(f"Could not start voice engine ({exc}); falling back to text mode.\n")
        return None

    return v.listen, v.speak


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def main() -> None:
    voice_mode = "--voice" in sys.argv

    client = build_client()
    chat = make_chat(client)

    listen = speak = None
    if voice_mode:
        v = setup_voice()
        if v:
            listen, speak = v

    mode_line = "Voice mode ON - speak after the prompt." if listen else "Text mode."
    banner = f"""
  ==================================================
   {ASSISTANT_NAME} online. Powered by OpenRouter ({MODEL})
   Type what you want me to do. 'quit' to exit.
   {mode_line}
  ==================================================
"""
    print(banner)
    if speak:
        speak(f"{ASSISTANT_NAME} online and listening. What can I do for you?")

    while True:
        try:
            if listen:
                user_input = str(listen())  # voice returns a Result; str -> text
                if user_input:
                    print(f"You: {user_input}")
            else:
                user_input = input("You: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nGoodbye, sir.")
            break

        if not user_input:
            continue
        if user_input.lower() in {"quit", "exit", "bye", "goodbye"}:
            say("Powering down. Call me when you need me.", speak)
            break

        try:
            response = chat.send_message(user_input)
            reply = (response.text or "").strip() or "Done."
            say(reply, speak)
        except Exception as exc:
            print(f"\n[error] {exc}\n")


if __name__ == "__main__":
    main()
