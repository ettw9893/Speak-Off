"""Dark-theme widgets for the main window. Plain tkinter: nothing extra to install.

Everything is drawn on canvases (rounded buttons, pills, slider, waveform) so it
looks the same on every Windows PC and inside the built .exe.
"""
import array
import ctypes
import io
import tkinter as tk
import wave
from tkinter import font as tkfont

# ----- colours -----
BG = "#1b1b1b"          # window and left column
PANEL = "#212121"       # right side, header and footer
FIELD = "#2a2a2a"       # text boxes, player
LINE = "#343434"
HOVER = "#2f2f2f"
TEXT = "#e8e8e8"
MUTED = "#9a9a9a"
DIM = "#666666"
ACCENT = "#3b8eea"
ACCENT_BG = "#16314f"
ACCENT_TEXT = "#9ccbff"
GREEN, GREEN_BG = "#4cc26a", "#16301f"
RED, RED_BG = "#e5534b", "#3a1b19"
AMBER = "#d9a441"
FONT = "Segoe UI"

scale = 1.0   # screen scaling (1.0 = 96 dpi); set once the window exists


def set_scale(value):
    global scale
    scale = max(1.0, float(value))


def S(pixels):
    """A size in pixels, scaled for high-resolution screens."""
    return int(round(pixels * scale))


def round_rect(canvas, x1, y1, x2, y2, radius, **options):
    r = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
    points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
              x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(points, smooth=True, **options)


def text_width(text, size=10, weight="normal"):
    return tkfont.Font(family=FONT, size=size, weight=weight).measure(text)


def dark_title_bar(window):
    """Make the Windows title bar dark too (Windows 10 2004 or newer; ignored elsewhere)."""
    try:
        window.update_idletasks()
        handle = ctypes.windll.user32.GetParent(window.winfo_id())
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(on), ctypes.sizeof(on))
    except (AttributeError, OSError):
        pass


# ----- buttons and pills -----
class RButton(tk.Canvas):
    """Rounded button. style: outline, primary or pill (a pill can be .selected)."""

    def __init__(self, parent, text="", command=None, width=None, height=34, style="outline",
                 bg=PANEL, size=10, icon=None):
        pad = 28 if style == "pill" else 32
        self.w = S(width) if width else text_width(text, size) + S(pad)
        self.h = S(height)
        super().__init__(parent, width=self.w, height=self.h, bg=bg, highlightthickness=0, bd=0)
        self.text, self.command, self.style, self.icon = text, command, style, icon
        self.size, self.parent_bg = size, bg
        self.enabled, self.hover, self.selected = True, False, False
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)
        self.focused = False
        self.config(takefocus=1)                    # reachable with Tab
        self.bind("<FocusIn>", lambda event: self._focus(True))
        self.bind("<FocusOut>", lambda event: self._focus(False))
        self.bind("<space>", self._click)
        self.bind("<Return>", self._click)
        self.draw()

    def _focus(self, value):
        self.focused = value
        self.draw()

    def _enter(self, _event):
        self.hover = True
        self.draw()

    def _leave(self, _event):
        self.hover = False
        self.draw()

    def _click(self, _event):
        if self.enabled and self.command:
            self.command()

    def set_enabled(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            self.draw()

    def set_selected(self, selected):
        if selected != self.selected:
            self.selected = selected
            self.draw()

    def set_text(self, text):
        self.text = text
        self.draw()

    def colours(self):
        if not self.enabled:
            return PANEL, LINE, DIM
        if self.style == "primary":
            return ("#ffffff" if self.hover else "#ececec"), "#ececec", "#111111"
        if self.style == "pill" and self.selected:
            return ACCENT_BG, ACCENT, ACCENT_TEXT
        return (HOVER if self.hover else self.parent_bg), ("#5a5a5a" if self.hover else "#444444"), TEXT

    def draw(self):
        self.delete("all")
        fill, outline, ink = self.colours()
        round_rect(self, 1, 1, self.w - 1, self.h - 1, self.h / 2 if self.style == "pill" else S(8),
                   fill=fill, outline=ACCENT if self.focused else outline,
                   width=2 if self.focused else 1)
        self.config(cursor="hand2" if self.enabled else "arrow")
        if self.icon == "trash":
            self.draw_trash(ink)
            return
        weight = "bold" if self.style == "primary" else "normal"
        self.create_text(self.w / 2, self.h / 2, text=self.text, fill=ink, font=(FONT, self.size, weight))

    def draw_trash(self, ink):
        cx, cy = self.w / 2, self.h / 2
        a = S(1)
        self.create_line(cx - 7 * a, cy - 5 * a, cx + 7 * a, cy - 5 * a, fill=ink, width=2)
        self.create_line(cx - 2 * a, cy - 7 * a, cx + 2 * a, cy - 7 * a, fill=ink, width=2)
        self.create_polygon(cx - 5 * a, cy - 3 * a, cx + 5 * a, cy - 3 * a, cx + 4 * a, cy + 8 * a,
                            cx - 4 * a, cy + 8 * a, outline=ink, fill="", width=2)


class Badge(tk.Canvas):
    """A small rounded label, e.g. the 'Izabela is running' box."""

    def __init__(self, parent, bg=PANEL):
        super().__init__(parent, width=S(200), height=S(28), bg=bg, highlightthickness=0, bd=0)
        self.parent_bg = bg
        self.set("", MUTED, FIELD)

    def set(self, text, ink, fill):
        width = text_width(text, 9) + S(34)
        self.config(width=width)
        self.delete("all")
        round_rect(self, 1, 1, width - 1, S(28) - 1, S(14), fill=fill, outline=ink, width=1)
        self.create_oval(S(12), S(11), S(18), S(17), fill=ink, outline=ink)
        self.create_text(S(26), S(14), text=text, fill=ink, anchor="w", font=(FONT, 9))


class VoiceRow(tk.Canvas):
    """One voice in the left-hand list."""

    def __init__(self, parent, name, command, selected=False):
        super().__init__(parent, height=S(42), bg=BG, highlightthickness=0, bd=0, cursor="hand2")
        self.name, self.command, self.selected, self.hover = name, command, selected, False
        self.bind("<Configure>", lambda event: self.draw())
        self.bind("<Button-1>", lambda event: self.command(self.name))
        self.bind("<Enter>", lambda event: self.set_hover(True))
        self.bind("<Leave>", lambda event: self.set_hover(False))

    def set_hover(self, value):
        self.hover = value
        self.draw()

    def set_selected(self, value):
        if value != self.selected:
            self.selected = value
            self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), S(42)
        if self.selected or self.hover:
            round_rect(self, 1, 2, w - 1, h - 2, S(8), fill="#2e2e2e" if self.selected else "#242424", outline="")
        ink = TEXT if self.selected else "#c4c4c4"
        cx, cy = S(22), h / 2          # little person icon
        self.create_oval(cx - S(10), cy - S(10), cx + S(10), cy + S(10), outline=ink, width=1)
        self.create_oval(cx - S(3.5), cy - S(6), cx + S(3.5), cy + S(1), outline=ink, width=1)
        self.create_arc(cx - S(7), cy + S(1), cx + S(7), cy + S(14), start=0, extent=180, style="arc",
                        outline=ink, width=1)
        self.create_text(S(44), cy, text=self.name, anchor="w", fill=ink, font=(FONT, 10))
        if self.selected:
            self.create_text(w - S(14), cy, text="\u2713", fill=ACCENT, font=(FONT, 11, "bold"))


# ----- slider, bar, waveform -----
class StepSlider(tk.Canvas):
    """A slider with a few fixed stops."""

    def __init__(self, parent, steps, command, bg=PANEL):
        super().__init__(parent, height=S(28), bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.steps, self.command, self.index, self.w = steps, command, 0, S(300)
        self.enabled = True
        self.bind("<Configure>", self._resize)
        self.bind("<Button-1>", self._drag)
        self.bind("<B1-Motion>", self._drag)

    def _resize(self, event):
        self.w = event.width
        self.draw()

    def x_of(self, index):
        pad = S(12)
        return pad + (self.w - 2 * pad) * index / max(1, self.steps - 1)

    def set_enabled(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            self.config(cursor="hand2" if enabled else "arrow")
            self.draw()

    def _drag(self, event):
        if not self.enabled:
            return
        nearest = min(range(self.steps), key=lambda i: abs(self.x_of(i) - event.x))
        if nearest != self.index:
            self.index = nearest
            self.draw()
            self.command(nearest)

    def set(self, index):
        self.index = max(0, min(self.steps - 1, index))
        self.draw()

    def draw(self):
        self.delete("all")
        y = S(14)
        on = self.enabled
        self.create_line(self.x_of(0), y, self.x_of(self.steps - 1), y, fill="#444444" if on else "#333333",
                         width=S(3), capstyle="round")
        self.create_line(self.x_of(0), y, self.x_of(self.index), y, fill=ACCENT if on else "#4a4a4a",
                         width=S(3), capstyle="round")
        for i in range(self.steps):
            x = self.x_of(i)
            self.create_oval(x - S(2), y - S(2), x + S(2), y + S(2), fill="#666666", outline="")
        x, r = self.x_of(self.index), S(8)
        self.create_oval(x - r, y - r, x + r, y + r, fill=PANEL, outline=TEXT if on else "#555555", width=2)


class Bar(tk.Canvas):
    """A thin progress bar (used for graphics memory)."""

    def __init__(self, parent, width=140, bg=PANEL):
        super().__init__(parent, width=S(width), height=S(8), bg=bg, highlightthickness=0, bd=0)
        self.w = S(width)
        self.set(0, ACCENT)

    def set(self, fraction, colour):
        self.delete("all")
        round_rect(self, 0, 0, self.w, S(8), S(4), fill="#3a3a3a", outline="")
        fraction = max(0.0, min(1.0, fraction))
        if fraction > 0:
            round_rect(self, 0, 0, max(S(8), self.w * fraction), S(8), S(4), fill=colour, outline="")


class Waveform(tk.Canvas):
    """The player's bars. Shows a quiet placeholder until there is audio."""

    def __init__(self, parent, bg=FIELD):
        super().__init__(parent, height=S(44), bg=bg, highlightthickness=0, bd=0)
        self.peaks, self.progress, self.w = [], 0.0, S(300)
        self.bind("<Configure>", self._resize)

    def _resize(self, event):
        self.w = event.width
        self.draw()

    def set_peaks(self, peaks):
        self.peaks, self.progress = list(peaks), 0.0
        self.draw()

    def fraction_at(self, x):
        """Which point of the sound is under this x position."""
        step = S(8)
        return min(1.0, max(0.0, x / (max(8, int(self.w // step)) * step)))

    def set_progress(self, fraction):
        if fraction != self.progress:
            self.progress = fraction
            self.draw()

    def draw(self):
        self.delete("all")
        step = S(8)
        count = max(8, int(self.w // step))
        mid, top = S(22), S(18)
        for i in range(count):
            if self.peaks:
                a = int(i * len(self.peaks) / count)
                b = max(a + 1, int((i + 1) * len(self.peaks) / count))
                value = max(self.peaks[a:b])
                colour = TEXT if (i + 0.5) / count <= self.progress else "#7a7a7a"
            else:
                value = 0.12 + 0.1 * ((i * 7) % 5) / 4
                colour = "#444444"
            height = max(S(2), value * top)
            x = i * step + step / 2
            self.create_line(x, mid - height, x, mid + height, fill=colour, width=S(2), capstyle="round")
        if self.peaks and self.progress:        # the exact position
            x = self.progress * count * step
            self.create_line(x, 0, x, S(44), fill=ACCENT, width=S(2))


def wave_peaks(audio, buckets=160):
    """Loudness of each slice of a 16-bit .wav (0 to 1), for drawing. [] if it can not be read."""
    try:
        with wave.open(io.BytesIO(audio), "rb") as file:
            width, channels = file.getsampwidth(), file.getnchannels()
            raw = file.readframes(file.getnframes())
    except (wave.Error, EOFError):
        return []
    if width != 2 or not raw:
        return []
    samples = array.array("h", raw[:len(raw) // 2 * 2])[::channels]
    if not samples:
        return []
    peaks = []
    size = max(1, len(samples) // buckets)
    for start in range(0, len(samples), size):
        chunk = samples[start:start + size:3] or samples[start:start + size]
        peaks.append(max(abs(s) for s in chunk))
    loudest = max(peaks) or 1
    return [(p / loudest) ** 0.7 for p in peaks]


class PlayButton(tk.Canvas):
    """The round play / stop button."""

    def __init__(self, parent, command, bg=FIELD):
        size = S(42)
        super().__init__(parent, width=size, height=size, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.size, self.command, self.mode, self.hover = size, command, "play", False
        self.bind("<Button-1>", lambda event: self.command())
        self.bind("<Enter>", lambda event: self.set_hover(True))
        self.bind("<Leave>", lambda event: self.set_hover(False))
        self.draw()

    def set_hover(self, value):
        self.hover = value
        self.draw()

    def set_mode(self, mode):
        """play, pause, stop or busy."""
        if mode != self.mode:
            self.mode = mode
            self.draw()

    def draw(self):
        self.delete("all")
        s = self.size
        self.create_oval(2, 2, s - 2, s - 2, outline="#7a7a7a" if self.hover else "#5a5a5a", width=1)
        c = s / 2
        if self.mode == "pause":
            for left in (c - S(6), c + S(2)):
                self.create_rectangle(left, c - S(7), left + S(4), c + S(7), fill=TEXT, outline="")
        elif self.mode == "stop":
            self.create_rectangle(c - S(6), c - S(6), c + S(6), c + S(6), fill=TEXT, outline="")
        elif self.mode == "busy":
            self.create_text(c, c, text="\u2026", fill=MUTED, font=(FONT, 14, "bold"))
        else:
            self.create_polygon(c - S(4), c - S(8), c - S(4), c + S(8), c + S(8), c, fill=TEXT, outline="")
