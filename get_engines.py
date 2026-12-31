"""The "Get engines" window: install a voice engine with one click."""
import threading
import tkinter as tk
import webbrowser

import downloader
import engine
import ui
from ui import ACCENT, AMBER, BG, FIELD, FONT, GREEN, LINE, MUTED, PANEL, RED, S, TEXT

ENGINES = (
    ("pocket", "Pocket TTS", "Fastest. Runs on the processor. Basic quality."),
    ("qwen3", "Qwen3-TTS 0.6B", "Good quality, medium speed. About 1 GB."),
    ("voxcpm2", "VoxCPM2", "Best quality, follows emotions. Largest and slowest."),
)


class GetEngines(tk.Toplevel):
    def __init__(self, parent, on_installed):
        super().__init__(parent, bg=PANEL)
        self.on_installed = on_installed     # called with the engine's key
        self.busy = None                     # the engine being installed
        self.cancel = threading.Event()
        self.status = ("", 0, 0)             # written by the download thread, read by poll()
        self.result = None
        self.rows = {}
        self.title("Get engines")
        self.resizable(False, False)
        self.transient(parent)

        self.label(self, "Get engines", 12, bold=True).pack(anchor="w", padx=S(20), pady=S(12))
        tk.Frame(self, bg=LINE, height=1, width=S(560)).pack(fill="x")
        for key, name, about in ENGINES:
            row = tk.Frame(self, bg=FIELD)
            row.pack(fill="x", padx=S(20), pady=(S(12), 0))
            button = ui.RButton(row, "Install", lambda k=key: self.clicked(k), width=110, bg=FIELD)
            button.pack(side="right", padx=S(12), pady=S(12))
            words = tk.Frame(row, bg=FIELD)
            words.pack(side="left", padx=S(14), pady=S(10))
            self.label(words, name, 11, bold=True, bg=FIELD).pack(anchor="w")
            note = self.label(words, about, 9, MUTED, bg=FIELD, justify="left", wraplength=S(360))
            note.pack(anchor="w")
            links = tk.Frame(words, bg=FIELD)
            links.pack(anchor="w", pady=(S(4), 0))
            for text, url in zip(("Model files page", "Program page"), downloader.PAGES[key]):
                ui.RButton(links, text, lambda u=url: webbrowser.open(u), width=130, height=24,
                           bg=FIELD).pack(side="left", padx=(0, S(6)))
            self.rows[key] = (button, note, about)

        self.bar = tk.Canvas(self, height=S(6), width=S(520), bg=FIELD, highlightthickness=0)
        self.bar.pack(padx=S(20), pady=(S(16), 0))
        self.message = self.label(self, "", 9, MUTED, justify="left", anchor="w", wraplength=S(520), height=3)
        self.message.pack(fill="x", padx=S(20), pady=(S(4), S(10)))

        self.protocol("WM_DELETE_WINDOW", self.close)
        ui.dark_title_bar(self)
        self.show()

    def label(self, parent, text, size=10, colour=TEXT, bold=False, bg=PANEL, **options):
        return tk.Label(parent, text=text, bg=bg, fg=colour,
                        font=(FONT, size, "bold" if bold else "normal"), **options)

    def show(self):
        for key, (button, note, about) in self.rows.items():
            done = downloader.installed(key)
            usable = downloader.available(key)
            button.set_text("Cancel" if self.busy == key else "Installed" if done else "Install")
            button.set_enabled(self.busy == key or (not self.busy and not done and usable))
            note.config(text=about if usable else about + " Its program has no official download yet.")

    def clicked(self, key):
        if self.busy:
            self.cancel.set()
            self.message.config(text="Stopping...", fg=AMBER)
            return
        self.busy, self.result, self.status = key, None, ("Starting...", 0, 0)
        self.cancel = threading.Event()
        self.show()
        threading.Thread(target=self.job, args=(key,), daemon=True).start()
        self.poll()

    def job(self, key):
        """Runs beside the window, so it must not touch any widget."""
        def report(name, done, total):
            self.status = (name, done, total)
        try:
            downloader.install(key, report, self.cancel)
            self.result = ("Installed.", GREEN)
        except downloader.Cancelled:
            self.result = ("Stopped. Press Install again to carry on.", AMBER)
        except Exception as problem:       # show any failure instead of staying "busy"
            self.result = (f"Could not install: {problem}", RED)
            engine.log_line(f"Could not install {key}: {problem!r}")

    def poll(self):
        name, done, total = self.status
        self.bar.delete("all")
        if total:
            self.bar.create_rectangle(0, 0, self.bar.winfo_width() * done / total, S(6), fill=ACCENT, width=0)
        if self.result is None:
            size = f"  {done / 1e6:,.0f} of {total / 1e6:,.0f} MB" if total else ""
            if not self.cancel.is_set():
                self.message.config(text=name + size, fg=MUTED)
            self.after(200, self.poll)
            return
        key, self.busy = self.busy, None
        self.message.config(text=self.result[0], fg=self.result[1])
        self.show()
        if downloader.installed(key):
            self.on_installed(key)

    def close(self):
        self.cancel.set()          # a half-finished download is kept and carried on later
        self.destroy()
