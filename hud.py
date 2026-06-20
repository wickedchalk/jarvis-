"""
hud.py — JARVIS holographic HUD interface (voice only).

An animated Iron-Man-style circular interface: glowing rotating rings, an
arc-reactor core that pulses while listening / thinking / speaking, a live
clock, and side panels showing what JARVIS heard and what it replied.

There is NO text input — JARVIS listens to your microphone, acts, and talks
back. Say "quit" / "exit" / "bye" (or press Esc) to shut down.

Run:   python hud.py        (or double-click start.bat)
"""

import math
import queue
import threading
import time
import tkinter as tk
from datetime import datetime

import voice
import jarvis as brain

# --- palette ---------------------------------------------------------------
BG = "#04070c"
CYAN = "#19d3ff"
CYAN_BRIGHT = "#bdf3ff"
CYAN_DIM = "#0b6f8c"
CYAN_DARK = "#073246"
AMBER = "#ffb43b"
RED = "#ff5468"
WHITE = "#dff6ff"

# Per-state accent + behaviour
STATE_STYLE = {
    "BOOT":      (CYAN_DIM,  0.6, 1.0),
    "IDLE":      (CYAN_DIM,  0.5, 1.0),
    "LISTENING": (CYAN,      1.4, 1.6),
    "THINKING":  (AMBER,     1.0, 3.0),   # spins faster
    "SPEAKING":  (CYAN_BRIGHT, 2.0, 1.8),
    "OFFLINE":   (RED,       0.4, 0.5),
}


class HUD:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.state = "BOOT"
        self.heard = ""
        self.reply = ""
        self.events = []                 # (who, text) recent log
        self.q: "queue.Queue" = queue.Queue()
        self.stop = False
        self.t = 0.0                     # animation clock

        root.title("J.A.R.V.I.S.")
        root.configure(bg=BG)
        root.geometry("1280x760")
        root.minsize(900, 560)

        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        root.bind("<Escape>", lambda e: self.shutdown())
        root.bind("<F11>", self._toggle_fullscreen)
        root.protocol("WM_DELETE_WINDOW", self.shutdown)
        self._fullscreen = False

        self.animate()

    # -- threading-safe state updates --------------------------------------
    def post(self, kind, value):
        self.q.put((kind, value))

    def _drain(self):
        while True:
            try:
                kind, value = self.q.get_nowait()
            except queue.Empty:
                break
            if kind == "state":
                self.state = value
            elif kind == "heard":
                self.heard = value
                self.events.append(("YOU", value))
            elif kind == "reply":
                self.reply = value
                self.events.append(("JARVIS", value))
            elif kind == "log":
                self.events.append(("SYS", value))
            self.events = self.events[-12:]

    # -- fullscreen / shutdown ---------------------------------------------
    def _toggle_fullscreen(self, _=None):
        self._fullscreen = not self._fullscreen
        self.root.attributes("-fullscreen", self._fullscreen)

    def shutdown(self, _=None):
        self.stop = True
        try:
            self.root.after(150, self.root.destroy)
        except Exception:
            pass

    # ======================================================================
    #  Drawing
    # ======================================================================
    def animate(self):
        if self.stop:
            return
        self._drain()
        self.t += 0.05
        self._draw()
        # 20 fps: smooth enough, and frees the GIL so the mic callback isn't
        # starved (which otherwise drops audio / misses speech).
        self.root.after(50, self.animate)

    def _glow_arc(self, cx, cy, r, width, start, extent, color, glow=True):
        c = self.canvas
        if glow:
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=extent,
                         style="arc", outline=CYAN_DARK, width=width + 6)
        c.create_arc(cx - r, cy - r, cx + r, cy + r, start=start, extent=extent,
                     style="arc", outline=color, width=width)

    def _ring_segments(self, cx, cy, r, width, n, gap, offset, color, glow=False):
        seg = 360.0 / n
        for i in range(n):
            self._glow_arc(cx, cy, r, width, offset + i * seg, seg - gap, color, glow)

    def _ticks(self, cx, cy, r, n, length, offset, color, width=1):
        c = self.canvas
        for i in range(n):
            a = math.radians(offset + i * 360.0 / n)
            x1 = cx + r * math.cos(a)
            y1 = cy + r * math.sin(a)
            x2 = cx + (r - length) * math.cos(a)
            y2 = cy + (r - length) * math.sin(a)
            c.create_line(x1, y1, x2, y2, fill=color, width=width)

    def _text(self, x, y, txt, size, color, anchor="w", font="Consolas", bold=False):
        f = (font, size, "bold") if bold else (font, size)
        self.canvas.create_text(x, y, text=txt, fill=color, anchor=anchor, font=f)

    def _draw(self):
        c = self.canvas
        c.delete("all")
        W = self.canvas.winfo_width() or 1280
        H = self.canvas.winfo_height() or 760
        cx, cy = W * 0.5, H * 0.52
        R = min(W, H) * 0.44

        accent, pulse_amt, spin = STATE_STYLE.get(self.state, STATE_STYLE["IDLE"])
        ang = self.t * 40 * spin                       # base rotation in degrees
        pulse = (math.sin(self.t * 3.0 * pulse_amt) + 1) / 2   # 0..1

        self._draw_frame(W, H, accent)

        # Outer faint circle + slow tick ring
        self._glow_arc(cx, cy, R, 1, 0, 359.999, CYAN_DARK, glow=False)
        self._ticks(cx, cy, R * 0.99, 48, 8, ang * 0.15, CYAN_DIM, 1)

        # Big rotating dashed ring
        self._ring_segments(cx, cy, R * 0.86, 3, 16, 6, ang, accent, glow=True)
        # Counter-rotating medium ring
        self._ring_segments(cx, cy, R * 0.70, 2, 24, 4, -ang * 1.3, CYAN, glow=False)
        # Thin fast ring
        self._ring_segments(cx, cy, R * 0.60, 2, 6, 14, ang * 2.2, CYAN_DIM, glow=False)

        # Segmented inner block ring (lights up with pulse)
        n = 32
        seg = 360.0 / n
        lit = int(2 + pulse * (n - 4)) if self.state in ("LISTENING", "SPEAKING") else n // 3
        for i in range(n):
            col = accent if i < lit else CYAN_DARK
            self._glow_arc(cx, cy, R * 0.50, 7, -ang * 0.5 + i * seg, seg - 2.2, col, glow=False)

        # Arc-reactor core
        core = R * (0.16 + 0.05 * pulse)
        for rr, col in ((core + 14, CYAN_DARK), (core + 7, CYAN_DIM), (core, accent)):
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=col, width=2)
        cr = core * 0.55
        c.create_oval(cx - cr, cy - cr, cx + cr, cy + cr, outline="", fill=accent)
        c.create_oval(cx - cr * 0.5, cy - cr * 0.5, cx + cr * 0.5, cy + cr * 0.5,
                      outline="", fill=CYAN_BRIGHT)

        # Center readouts
        now = datetime.now()
        self._text(cx, cy - core - 34, now.strftime("%H:%M:%S"), 26, WHITE, "center", bold=True)
        self._text(cx, cy + core + 30, self.state, 18, accent, "center", bold=True)
        self._text(cx, cy + core + 54, now.strftime("%a %d %b %Y"), 11, CYAN_DIM, "center")

        self._draw_panels(W, H, accent)

    def _draw_frame(self, W, H, accent):
        c = self.canvas
        m = 16
        # corner brackets
        for (x, y, dx, dy) in [(m, m, 1, 1), (W - m, m, -1, 1),
                                (m, H - m, 1, -1), (W - m, H - m, -1, -1)]:
            c.create_line(x, y, x + 40 * dx, y, fill=accent, width=2)
            c.create_line(x, y, x, y + 40 * dy, fill=accent, width=2)
        # top title bar
        self._text(m + 8, m + 4, "J . A . R . V . I . S .", 16, accent, "nw", bold=True)
        self._text(W - m - 8, m + 4, "POWERED BY OPENROUTER", 10, CYAN_DIM, "ne")

    def _draw_panels(self, W, H, accent):
        # Left: status. Right: conversation log.
        self._text(28, 70, "// STATUS", 11, CYAN_DIM, "w")
        # Show a short, readable model name (strip provider/ and :free).
        short_model = brain.MODEL.split("/")[-1].split(":")[0]
        rows = [
            ("STATE", self.state),
            ("MIC", "ONLINE"),
            ("MODE", "VOICE ONLY"),
            ("MODEL", short_model),
        ]
        y = 92
        for k, v in rows:
            self._text(28, y, k, 11, CYAN_DIM, "w")
            self._text(150, y, str(v), 11, WHITE, "w")
            y += 22

        self._text(28, y + 12, "// LAST HEARD", 11, CYAN_DIM, "w")
        self._wrap(28, y + 30, self.heard or "(awaiting command)", 34, WHITE, 5)

        # Right conversation log
        rx = W - 360
        self._text(rx, 70, "// LOG", 11, CYAN_DIM, "w")
        yy = 92
        for who, txt in self.events[-7:]:
            col = accent if who == "JARVIS" else (CYAN_DIM if who == "SYS" else WHITE)
            self._text(rx, yy, f"{who}:", 10, col, "w", bold=True)
            yy = self._wrap(rx + 4, yy + 16, txt, 42, col, 3) + 8

    def _wrap(self, x, y, text, width, color, max_lines):
        words = text.split()
        line, lines = "", []
        for w in words:
            if len(line) + len(w) + 1 <= width:
                line = (line + " " + w).strip()
            else:
                lines.append(line)
                line = w
        if line:
            lines.append(line)
        for ln in lines[:max_lines]:
            self._text(x, y, ln, 10, color, "w")
            y += 15
        return y


# ==========================================================================
#  Voice worker (runs in a background thread)
# ==========================================================================
def voice_worker(hud: HUD):
    quit_words = {"quit", "exit", "bye", "goodbye", "shut down", "power down"}
    try:
        client = brain.build_client()
        chat = brain.make_chat(client)
    except SystemExit:
        hud.post("state", "OFFLINE")
        hud.post("log", "No OpenRouter API key set in .env")
        return
    except Exception as exc:
        hud.post("state", "OFFLINE")
        hud.post("log", f"Startup error: {exc}")
        return

    v = voice.Voice()

    # Pre-warm the connection so the first real command isn't slowed by setup.
    try:
        chat.send_message("Reply with just: ready")
    except Exception:
        pass

    hud.post("state", "SPEAKING")
    v.speak(f"{brain.ASSISTANT_NAME} online. How can I help, sir?")

    while not hud.stop:
        hud.post("state", "LISTENING")
        res = v.listen()
        if hud.stop:
            break

        # Give feedback instead of silently looping, so it never looks frozen.
        if res.status == voice.NO_SPEECH:
            continue
        if res.status == voice.UNCLEAR:
            hud.post("log", "Didn't catch that - listening...")
            continue
        if res.status == voice.NET_ERROR:
            hud.post("log", "Speech service unreachable - check internet.")
            continue
        if res.status == voice.MIC_ERROR:
            hud.post("log", "Microphone error - check your input device.")
            continue

        text = res.text
        hud.post("heard", text)

        if text.strip().lower() in quit_words:
            hud.post("state", "SPEAKING")
            v.speak("Powering down. Goodbye, sir.")
            hud.shutdown()
            break

        hud.post("state", "THINKING")
        try:
            resp = chat.send_message(text)
            reply = (resp.text or "").strip() or "Done."
        except Exception as exc:
            reply = f"I hit an error: {exc}"

        hud.post("reply", reply)
        hud.post("state", "SPEAKING")
        v.speak(reply)

    hud.post("state", "IDLE")


def main():
    root = tk.Tk()
    hud = HUD(root)
    worker = threading.Thread(target=voice_worker, args=(hud,), daemon=True)
    worker.start()
    root.mainloop()


if __name__ == "__main__":
    main()
