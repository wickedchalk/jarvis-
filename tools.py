"""
tools.py — JARVIS's hands.

Every function here is something the AI can choose to do on your laptop.
Each one returns a short string describing what happened, which gets fed
back to the AI so it knows whether it worked.

These are plain Python functions with type hints + docstrings. We turn them
into OpenAI/OpenRouter "tool" schemas automatically (see openai_tool_schemas
at the bottom) by reading their signatures and docstrings.

NOTE: do NOT add `from __future__ import annotations` here — the schema
builder inspects these real type hints, and stringized annotations break it.
"""

import inspect
import os
import re
import shutil
import subprocess
import time
import webbrowser
from pathlib import Path

import browser  # controlled-Chrome automation (Selenium)

# ---------------------------------------------------------------------------
# Optional dependencies — degrade gracefully if not installed
# ---------------------------------------------------------------------------
try:
    import pyperclip
except Exception:  # pragma: no cover
    pyperclip = None

try:
    import psutil
except Exception:  # pragma: no cover
    psutil = None


# ---------------------------------------------------------------------------
# Common app shortcuts. Maps a friendly name -> how to launch it on Windows.
# Add your own favourites here any time.
# ---------------------------------------------------------------------------
APP_ALIASES = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "file explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",  # Windows Terminal (falls back to powershell)
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "settings": "ms-settings:",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "outlook": "outlook",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "spotify": "spotify",
    "discord": "discord",
    "steam": "steam",
}


def open_app(name: str) -> str:
    """Open an application on the laptop by its name.

    Use this for launching programs like Notepad, Calculator, Chrome, VS Code,
    Spotify, Word, the file explorer, settings, etc.

    Args:
        name: The friendly name of the app to open, e.g. "chrome", "notepad",
            "calculator", "spotify", "vs code".
    """
    key = name.strip().lower()
    target = APP_ALIASES.get(key, name)

    # 1) Try the Windows shell `start` which resolves PATH apps + protocols.
    try:
        subprocess.Popen(
            ["cmd", "/c", "start", "", target],
            shell=False,
        )
        return f"Opened '{name}'."
    except Exception as exc:  # pragma: no cover
        # 2) Last resort: try a direct launch.
        try:
            os.startfile(target)  # type: ignore[attr-defined]
            return f"Opened '{name}'."
        except Exception:
            return f"Could not open '{name}': {exc}"


def close_app(process_name: str) -> str:
    """Close/kill a running application by its process name.

    Args:
        process_name: The executable name, e.g. "notepad.exe", "chrome.exe".
            The ".exe" is optional.
    """
    name = process_name.strip()
    if not name.lower().endswith(".exe"):
        name += ".exe"
    try:
        result = subprocess.run(
            ["taskkill", "/IM", name, "/F"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return f"Closed {name}."
        return f"Could not close {name}: {result.stderr.strip() or result.stdout.strip()}"
    except Exception as exc:
        return f"Error closing {name}: {exc}"


def run_command(command: str, timeout_seconds: int = 60) -> str:
    """Run a shell command in PowerShell and return its output.

    Use this to execute terminal commands the user asks for — listing files,
    git operations, pinging a host, checking versions, etc. The command runs
    in the current working directory.

    Args:
        command: The command line to execute, e.g. "git status" or "ls".
        timeout_seconds: Max seconds to wait before giving up (default 60).
    """
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        out = (result.stdout or "").strip()
        err = (result.stderr or "").strip()
        pieces = []
        if out:
            pieces.append(out)
        if err:
            pieces.append(f"[stderr]\n{err}")
        body = "\n".join(pieces) if pieces else "(no output)"
        # Keep it from flooding the model context.
        if len(body) > 4000:
            body = body[:4000] + "\n... (output truncated)"
        return f"exit code {result.returncode}\n{body}"
    except subprocess.TimeoutExpired:
        return f"Command timed out after {timeout_seconds}s."
    except Exception as exc:
        return f"Error running command: {exc}"


def _resolve_dir(name: str) -> str:
    """Turn a friendly folder name (or path) into a real directory path.

    Accepts things like "desktop", "documents", "downloads", "home", "" (here),
    or an actual path. Keeps the model from having to look up paths itself.
    """
    n = (name or "").strip().strip('"').strip("'").lower()
    home = Path.home()
    known = {
        "": os.getcwd(), "here": os.getcwd(), "current": os.getcwd(),
        ".": os.getcwd(), "desktop": home / "Desktop",
        "documents": home / "Documents", "docs": home / "Documents",
        "downloads": home / "Downloads", "home": str(home), "~": str(home),
    }
    if n in known:
        return str(known[n])
    try:
        return str(Path(name).expanduser())
    except Exception:
        return os.getcwd()


def open_terminal(working_directory: str = "") -> str:
    """Open a new empty terminal (PowerShell) window for the user.

    Args:
        working_directory: Optional folder to start in — a name like "desktop",
            "documents", "downloads", "home", or an actual path.
    """
    cwd = _resolve_dir(working_directory)
    try:
        # Prefer Windows Terminal, fall back to a plain PowerShell window.
        if shutil.which("wt.exe"):
            subprocess.Popen(["wt.exe", "-d", cwd])
        else:
            subprocess.Popen(
                ["powershell", "-NoExit", "-Command", f"Set-Location '{cwd}'"],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )
        return f"Opened a terminal in {cwd}."
    except Exception as exc:
        return f"Could not open terminal: {exc}"


def _ps_quote(s: str) -> str:
    """Quote a string for safe use inside a PowerShell single-quoted literal."""
    return "'" + s.replace("'", "''") + "'"


def _launch_terminal_running(inner_command: str, cwd: str) -> None:
    """Open a NEW visible terminal window that runs inner_command and stays open."""
    if shutil.which("wt.exe"):
        subprocess.Popen(
            ["wt.exe", "-d", cwd, "powershell", "-NoExit", "-Command", inner_command]
        )
    else:
        subprocess.Popen(
            ["powershell", "-NoExit", "-Command",
             f"Set-Location {_ps_quote(cwd)}; {inner_command}"],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )


def run_in_terminal(command: str, working_directory: str = "") -> str:
    """Open a NEW visible terminal window, run a command in it, and keep it open.

    Use this (instead of run_command) when the user wants to SEE a terminal and
    its output, or for interactive / long-running things like dev servers.

    Args:
        command: The command line to run, e.g. "npm run dev" or "python app.py".
        working_directory: Optional folder — a name like "desktop" or a path.
    """
    cwd = _resolve_dir(working_directory)
    try:
        _launch_terminal_running(command, cwd)
        return f"Opened a terminal running: {command}"
    except Exception as exc:
        return f"Could not open terminal: {exc}"


def claude_code(prompt: str = "", working_directory: str = "") -> str:
    """Open a terminal and start Claude Code (the `claude` CLI), with a prompt.

    Use this whenever the user wants to use Claude Code / "claude" to write code,
    fix a bug, or answer a coding question. It opens interactively so they can
    keep chatting in that terminal window.

    Args:
        prompt: The initial prompt/question to give Claude Code. Optional.
        working_directory: The project folder Claude Code should work in — a name
            like "desktop", "documents", "home", or an actual path. Just pass the
            name; do not look the path up yourself.
    """
    cwd = _resolve_dir(working_directory)
    if not shutil.which("claude") and not shutil.which("claude.cmd"):
        return ("Claude Code CLI ('claude') isn't on PATH. Install it with: "
                "npm install -g @anthropic-ai/claude-code")
    inner = "claude " + _ps_quote(prompt) if prompt.strip() else "claude"
    try:
        _launch_terminal_running(inner, cwd)
        if prompt.strip():
            return f"Opened Claude Code with your prompt: {prompt}"
        return "Opened Claude Code in a terminal."
    except Exception as exc:
        return f"Could not start Claude Code: {exc}"


def type_into_window(title_contains: str, text: str, press_enter: bool = True) -> str:
    """Focus a window by part of its title, then type text into it.

    Useful for typing a command or follow-up prompt into a terminal or app you
    already opened — e.g. send another message to a running Claude Code session.

    Args:
        title_contains: Part of the target window's title, e.g. "PowerShell",
            "Terminal", "Claude", "Notepad".
        text: The text to type.
        press_enter: Whether to press Enter afterwards (default true).
    """
    try:
        import win32gui
        import win32con
    except Exception:
        return "Typing into a window needs pywin32 (already in requirements)."

    matches = []

    def _cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title and title_contains.lower() in title.lower():
                matches.append((hwnd, title))

    win32gui.EnumWindows(_cb, None)
    if not matches:
        return f"No open window with a title containing '{title_contains}'."

    hwnd, title = matches[0]
    try:
        # Nudge Windows to allow the foreground change, then focus the window.
        import win32com.client

        win32com.client.Dispatch("WScript.Shell").SendKeys("%")
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass

    time.sleep(0.4)
    for ch in text:
        _send_unicode_char(ch)
    if press_enter:
        import ctypes

        ctypes.windll.user32.keybd_event(0x0D, 0, 0, 0)
        ctypes.windll.user32.keybd_event(0x0D, 0, 2, 0)
    return f"Typed into '{title}'."


def type_text(text: str) -> str:
    """Type text into whatever window is currently focused.

    Useful for "write this message / paste this into the chat box" style
    requests. The user should click where they want the text first; there is
    a 2 second delay so they can focus the target window.

    Args:
        text: The exact text to type out.
    """
    try:
        import ctypes
        import ctypes.wintypes  # noqa: F401
    except Exception:
        return "Typing is only supported on Windows."

    # Give the user a moment to focus the right window.
    time.sleep(2)

    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    for ch in text:
        # VkKeyScan + keybd_event would miss unicode; use SendInput unicode.
        _send_unicode_char(ch)
    return f"Typed {len(text)} characters into the active window."


def _send_unicode_char(ch: str) -> None:
    """Send a single unicode character via SendInput (helper for type_text)."""
    import ctypes

    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_KEYUP = 0x0002
    INPUT_KEYBOARD = 1

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        _anonymous_ = ("i",)
        _fields_ = [("type", ctypes.c_ulong), ("i", _I)]

    def make(code: int, up: bool) -> "INPUT":
        flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
        ki = KEYBDINPUT(0, code, flags, 0, None)
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.ki = ki
        return inp

    code = ord(ch)
    down = make(code, False)
    up = make(code, True)
    ctypes.windll.user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(down))
    ctypes.windll.user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(up))


def web_search(query: str) -> str:
    """Search the web (Google) in the browser JARVIS controls.

    After this you can say "click <result>" to open a result.

    Args:
        query: What to search for.
    """
    try:
        return browser.browser_search(query)
    except Exception:
        webbrowser.open("https://www.google.com/search?q=" + query.replace(" ", "+"))
        return f"Searching the web for: {query}"


def open_url(url: str) -> str:
    """Open a website / URL in the browser JARVIS controls.

    Args:
        url: The full URL, e.g. "https://youtube.com".
    """
    try:
        return browser.open_chrome(url)
    except Exception:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        webbrowser.open(url)
        return f"Opened {url}"


def play_on_youtube(query: str) -> str:
    """Search YouTube and actually start playing the first matching video.

    Args:
        query: The video or song to play, e.g. "lofi beats".
    """
    try:
        return browser.youtube_play(query)
    except Exception:
        webbrowser.open(
            "https://www.youtube.com/results?search_query=" + query.replace(" ", "+")
        )
        return f"Opened YouTube results for: {query}"


def get_clipboard() -> str:
    """Read and return the current text contents of the clipboard."""
    if pyperclip is None:
        return "Clipboard support not installed (pip install pyperclip)."
    try:
        return f"Clipboard: {pyperclip.paste()}"
    except Exception as exc:
        return f"Could not read clipboard: {exc}"


def set_clipboard(text: str) -> str:
    """Copy the given text onto the clipboard so the user can paste it.

    Args:
        text: The text to place on the clipboard.
    """
    if pyperclip is None:
        return "Clipboard support not installed (pip install pyperclip)."
    try:
        pyperclip.copy(text)
        return "Copied to clipboard."
    except Exception as exc:
        return f"Could not set clipboard: {exc}"


def take_screenshot(save_path: str = "") -> str:
    """Take a screenshot of the screen and save it to a PNG file.

    Args:
        save_path: Optional path to save to. Defaults to the Desktop with a
            timestamped name.
    """
    if not save_path:
        desktop = Path.home() / "Desktop"
        save_path = str(desktop / f"screenshot_{int(time.time())}.png")

    # Use built-in PowerShell + .NET so we need no extra packages.
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b=[System.Windows.Forms.SystemInformation]::VirtualScreen; "
        "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
        "$g=[System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Left,$b.Top,0,0,$bmp.Size); "
        f"$bmp.Save('{save_path}'); "
        "$g.Dispose(); $bmp.Dispose()"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return f"Screenshot saved to {save_path}"
    except Exception as exc:
        return f"Could not take screenshot: {exc}"


def write_file(path: str, content: str) -> str:
    """Create or overwrite a text file with the given content.

    Args:
        path: Where to write the file.
        content: The full text to write.
    """
    try:
        p = Path(path).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {p}"
    except Exception as exc:
        return f"Could not write file: {exc}"


def read_file(path: str) -> str:
    """Read and return the contents of a text file.

    Args:
        path: The file to read.
    """
    try:
        p = Path(path).expanduser()
        text = p.read_text(encoding="utf-8", errors="replace")
        if len(text) > 4000:
            text = text[:4000] + "\n... (truncated)"
        return text
    except Exception as exc:
        return f"Could not read file: {exc}"


def list_running_apps() -> str:
    """List the currently running visible applications/processes."""
    if psutil is None:
        return run_command("Get-Process | Select-Object -First 30 Name,Id")
    try:
        names = sorted({p.info["name"] for p in psutil.process_iter(["name"]) if p.info["name"]})
        return "Running processes:\n" + ", ".join(names)
    except Exception as exc:
        return f"Could not list processes: {exc}"


def system_control(action: str) -> str:
    """Control the system: lock, sleep, shutdown, restart, or adjust volume.

    Args:
        action: One of "lock", "sleep", "shutdown", "restart",
            "volume_up", "volume_down", "mute".
    """
    action = action.strip().lower()
    try:
        if action == "lock":
            subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"])
            return "Locked the laptop."
        if action == "sleep":
            subprocess.run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
            return "Putting the laptop to sleep."
        if action == "shutdown":
            subprocess.run(["shutdown", "/s", "/t", "30"])
            return "Shutting down in 30 seconds. Run 'shutdown /a' to cancel."
        if action == "restart":
            subprocess.run(["shutdown", "/r", "/t", "30"])
            return "Restarting in 30 seconds. Run 'shutdown /a' to cancel."
        if action in {"volume_up", "volume_down", "mute"}:
            # Simulate the media keys.
            import ctypes

            VK = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}[action]
            ctypes.windll.user32.keybd_event(VK, 0, 0, 0)
            ctypes.windll.user32.keybd_event(VK, 0, 2, 0)
            return f"Done: {action}."
        return f"Unknown action '{action}'."
    except Exception as exc:
        return f"Could not perform '{action}': {exc}"


# ---------------------------------------------------------------------------
# OS-level keyboard / mouse control (works in any app, not just the browser).
# ---------------------------------------------------------------------------
_VK = {
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12,
    "win": 0x5B, "windows": 0x5B, "super": 0x5B,
    "play": 0xB3, "pause": 0xB3, "playpause": 0xB3, "media_play_pause": 0xB3,
    "next": 0xB0, "prev": 0xB1, "previous": 0xB1, "stop": 0xB2,
    "volume_up": 0xAF, "volup": 0xAF, "volume_down": 0xAE, "voldown": 0xAE,
    "mute": 0xAD,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}


def press_keys(keys: str) -> str:
    """Press a key or keyboard shortcut on the laptop.

    Examples: "enter", "space" (play/pause a video), "ctrl+t" (new tab),
    "ctrl+w" (close tab), "alt+tab" (switch window), "alt+F4" (close app),
    "win+d" (show desktop), "media_play_pause", "volume_up", "pagedown".

    Args:
        keys: A single key, or a combo joined with "+", e.g. "ctrl+shift+t".
    """
    import ctypes
    import time as _t

    parts = [k.strip().lower() for k in keys.split("+") if k.strip()]
    if not parts:
        return "No keys given."
    codes = []
    for p in parts:
        if p in _VK:
            codes.append(_VK[p])
        elif len(p) == 1:
            codes.append(ord(p.upper()))
        else:
            return f"Unknown key: '{p}'."

    u = ctypes.windll.user32
    KEYUP = 0x0002
    for c in codes:           # press the chord down (modifiers first)
        u.keybd_event(c, 0, 0, 0)
    _t.sleep(0.04)
    for c in reversed(codes):  # release in reverse order
        u.keybd_event(c, 0, KEYUP, 0)
    return f"Pressed {keys}."


def click_screen(x: int, y: int, button: str = "left", double: bool = False) -> str:
    """Move the mouse to absolute screen coordinates and click.

    Use the browser_click tool for clicking things on web pages — this is for
    clicking at exact pixel positions in any app.

    Args:
        x: X pixel coordinate.
        y: Y pixel coordinate.
        button: "left" or "right".
        double: Whether to double-click.
    """
    import ctypes
    import time as _t

    u = ctypes.windll.user32
    u.SetCursorPos(int(x), int(y))
    if button.lower() == "right":
        down, up = 0x0008, 0x0010
    else:
        down, up = 0x0002, 0x0004
    for _ in range(2 if double else 1):
        u.mouse_event(down, 0, 0, 0, 0)
        u.mouse_event(up, 0, 0, 0, 0)
        _t.sleep(0.05)
    return f"Clicked at ({x}, {y})."


def scroll_screen(amount: int = -400) -> str:
    """Scroll the mouse wheel anywhere on screen.

    Args:
        amount: Wheel delta — negative scrolls down, positive scrolls up.
    """
    import ctypes

    ctypes.windll.user32.mouse_event(0x0800, 0, 0, int(amount), 0)
    return f"Scrolled ({amount})."


# The list of tools JARVIS is allowed to use. Add new functions here.
ALL_TOOLS = [
    open_app,
    close_app,
    run_command,
    open_terminal,
    run_in_terminal,
    claude_code,
    type_into_window,
    type_text,
    web_search,
    open_url,
    play_on_youtube,
    get_clipboard,
    set_clipboard,
    take_screenshot,
    write_file,
    read_file,
    list_running_apps,
    system_control,
    press_keys,
    click_screen,
    scroll_screen,
] + browser.BROWSER_TOOLS  # open_chrome, browser_search, youtube_play,
                           # browser_click, browser_type, scroll_page, browser_back


# ---------------------------------------------------------------------------
# Turn the Python functions above into OpenAI/OpenRouter tool schemas.
# ---------------------------------------------------------------------------
_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}


def _parse_docstring(func):
    """Return (summary, {param_name: description}) parsed from a docstring."""
    doc = inspect.getdoc(func) or ""
    lines = doc.split("\n")

    summary = []
    for line in lines:
        if line.strip() == "":
            break
        summary.append(line.strip())

    params = {}
    in_args = False
    last = None
    for line in lines:
        stripped = line.strip()
        if stripped.lower().startswith("args:"):
            in_args = True
            continue
        if in_args:
            if stripped.lower().startswith(("returns:", "raises:", "examples:")):
                break
            m = re.match(r"([A-Za-z_]\w*)\s*(?:\([^)]*\))?:\s*(.*)", stripped)
            if m:
                last = m.group(1)
                params[last] = m.group(2).strip()
            elif stripped and last:  # continuation of previous description
                params[last] += " " + stripped
    return " ".join(summary).strip(), params


def openai_tool_schemas():
    """Build the tool schema list that OpenRouter / OpenAI chat APIs expect."""
    schemas = []
    for func in ALL_TOOLS:
        desc, param_docs = _parse_docstring(func)
        sig = inspect.signature(func)
        props, required = {}, []
        for name, p in sig.parameters.items():
            jtype = _JSON_TYPES.get(p.annotation, "string")
            spec = {"type": jtype}
            if name in param_docs:
                spec["description"] = param_docs[name]
            props[name] = spec
            if p.default is inspect.Parameter.empty:
                required.append(name)
        schemas.append({
            "type": "function",
            "function": {
                "name": func.__name__,
                "description": desc,
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                },
            },
        })
    return schemas


def dispatch_table():
    """Map tool name -> callable, for executing the model's tool calls."""
    return {func.__name__: func for func in ALL_TOOLS}
