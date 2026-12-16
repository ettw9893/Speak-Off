"""My Voice Engine: the main window. Needs only standard Python.

It runs the server that Izabela talks to, shows what is ready, and lets you
try a voice and an emotion yourself.
"""
import csv
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import backend
import engine
import server

ROOT = Path(__file__).resolve().parent
GREEN, RED, GREY = "#1a7f37", "#c62828", "#777777"
FONT = "Segoe UI"


def izabela_in(tasklist_csv):
    """True if any process name in `tasklist /FO CSV /NH` output starts with 'izabela'."""
    return any(row and row[0].lower().startswith("izabela")
               for row in csv.reader(tasklist_csv.splitlines()))


def izabela_running():
    """True or False, or None if Windows could not be asked."""
    try:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, errors="ignore", timeout=10, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return izabela_in(out)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("My Voice Engine")
        self.resizable(False, False)
        self.configure(padx=24, pady=20)

        self.running = None          # is Izabela running?
        self.checking = False
        self.speaking = False
        self.loading = False
        self.news = None             # message from a background job, shown by poll()
        self.server = None

        tk.Label(self, text="My Voice Engine", font=(FONT, 18, "bold")).pack(anchor="w")

        self.izabela = self.row("Izabela", pady=(14, 2))
        self.engine_row = self.row("Link for Izabela")
        self.model_row = self.row("Voice model")
        self.files = self.row("Voice files")
        tk.Label(self, text="Voice engine:", font=(FONT, 10)).pack(anchor="w", pady=(8, 0))
        self.which = ttk.Combobox(self, state="readonly", width=46, font=(FONT, 10),
                                  values=[p["label"] for p in backend.PROFILES.values()])
        self.which.set(backend.profile()["label"])
        self.which.pack(anchor="w")
        self.which.bind("<<ComboboxSelected>>", lambda event: self.load_model())
        tk.Label(self, text="Run it on (VoxCPM2 only; Pocket TTS always uses the processor):",
                 font=(FONT, 10)).pack(anchor="w", pady=(6, 0))
        self.where = ttk.Combobox(self, state="readonly", width=46, font=(FONT, 10),
                                  values=list(backend.MODES.values()))
        self.where.set(backend.MODES[backend.current_mode() if backend.profile()["mode"] is None
                                     else "gpu"])
        self.where.pack(anchor="w")
        self.where.bind("<<ComboboxSelected>>", lambda event: self.load_model())
        self.show_where()
        self.summary = tk.Label(self, font=(FONT, 10), wraplength=400, justify="left")
        self.summary.pack(anchor="w", pady=(10, 0))

        tk.Label(self, text="Address to put in Izabela (custom engine):",
                 font=(FONT, 10)).pack(anchor="w", pady=(12, 0))
        address = tk.Entry(self, font=(FONT, 11), width=34, justify="left")
        address.insert(0, server.ADDRESS)
        address.config(state="readonly")
        address.pack(anchor="w")

        ttk.Separator(self).pack(fill="x", pady=14)
        tk.Label(self, text="Try a voice", font=(FONT, 13, "bold")).pack(anchor="w")

        pick = tk.Frame(self)
        pick.pack(anchor="w", pady=6)
        tk.Label(pick, text="Voice", width=8, anchor="w", font=(FONT, 11)).grid(row=0, column=0)
        self.person = ttk.Combobox(pick, state="readonly", width=22, font=(FONT, 11))
        self.person.grid(row=0, column=1, pady=2)
        self.person.bind("<<ComboboxSelected>>", lambda event: self.refresh_lists())
        tk.Label(pick, text="Emotion", width=8, anchor="w", font=(FONT, 11)).grid(row=1, column=0)
        self.emotion = ttk.Combobox(pick, state="readonly", width=22, font=(FONT, 11))
        self.emotion.grid(row=1, column=1, pady=2)

        self.text = tk.Entry(self, font=(FONT, 11), width=48)
        self.text.insert(0, "Hello, this is a test of my voice.")
        self.text.pack(anchor="w", pady=(4, 6))

        buttons = tk.Frame(self)
        buttons.pack(anchor="w")
        self.speak_button = tk.Button(buttons, text="Speak", width=12, command=self.speak)
        self.speak_button.pack(side="left", padx=(0, 6))
        tk.Button(buttons, text="Record voice", width=12,
                  command=self.open_recorder).pack(side="left")

        self.message = tk.Label(self, font=(FONT, 10), wraplength=400, justify="left", fg=GREY)
        self.message.pack(anchor="w", pady=(10, 0))

        backend.on_log = engine.log_line
        self.start_server()
        self.load_model()
        self.refresh()
        self.poll()
        self.protocol("WM_DELETE_WINDOW", self.close)

    # ----- building blocks -----
    def row(self, name, pady=2):
        frame = tk.Frame(self)
        frame.pack(fill="x", pady=pady)
        tk.Label(frame, text=name, width=18, anchor="w", font=(FONT, 11)).pack(side="left")
        status = tk.Label(frame, text="Checking...", anchor="w", fg=GREY, font=(FONT, 11, "bold"))
        status.pack(side="left")
        return status

    def start_server(self):
        try:
            self.server = server.start(log=self.tell)
            self.engine_row.config(text="Running", fg=GREEN)
        except OSError:
            self.engine_row.config(text="Not started", fg=RED)
            self.tell("Could not start the server. Is My Voice Engine already open?")

    def tell(self, message):
        """Called from background jobs. poll() shows it."""
        self.news = message
        engine.log_line(message)

    def load_model(self):
        """(Re)load the voice model in the background. Takes a while."""
        if self.loading:
            return
        self.loading = True
        engine_key = next(k for k, p in backend.PROFILES.items() if p["label"] == self.which.get())
        chosen = next(k for k, label in backend.MODES.items() if label == self.where.get())
        backend.save_settings({"engine": engine_key, "mode": chosen})
        self.show_where()
        threading.Thread(target=self.load_job, args=(backend.current_mode(),), daemon=True).start()

    def show_where(self):
        """The 'run it on' choice only matters for VoxCPM2."""
        self.where.config(state="readonly" if backend.profile()["mode"] is None else "disabled")

    def load_job(self, mode):
        backend.stop()
        engine.log_line(f"Loading the voice model ({backend.current_engine()}, mode: {mode}).")
        ok = backend.start(mode=mode)
        engine.log_line("Voice model ready." if ok else f"Voice model failed: {backend.error}")
        self.loading = False

    def close(self):
        if self.server:
            self.server.shutdown()
        backend.stop()
        self.destroy()

    # ----- actions -----
    def open_recorder(self):
        subprocess.Popen([sys.executable, str(ROOT / "recorder.py")])

    def speak(self):
        if self.speaking:
            return
        voice = engine.voice_id(self.person.get(), self.emotion.get())
        text = self.text.get()
        self.speaking = True
        self.speak_button.config(state="disabled")
        self.message.config(text="Working... the first message can take a while.", fg=GREY)
        threading.Thread(target=self.speak_job, args=(text, voice), daemon=True).start()

    def speak_job(self, text, voice):
        try:
            import winsound
            audio = engine.speak(text, voice)
            self.tell("Playing.")
            winsound.PlaySound(audio, winsound.SND_MEMORY)   # waits until it ends
            self.tell("Done.")
        except Exception as problem:
            self.tell(f"Problem: {problem}")
        self.speaking = False

    # ----- keeping the window up to date -----
    def poll(self):
        """Show messages from background jobs (runs 3 times a second)."""
        if self.news:
            text, self.news = self.news, None
            bad = text.startswith(("Problem", "Could not"))
            self.message.config(text=text, fg=RED if bad else GREY)
        self.speak_button.config(state="disabled" if self.speaking else "normal")
        self.after(300, self.poll)

    def refresh_lists(self):
        people = list(engine.find_voices())
        self.person.config(values=people)
        if self.person.get() not in people:
            self.person.set(people[0] if people else "")
        choices = engine.emotion_choices(self.person.get())
        self.emotion.config(values=choices)
        if self.emotion.get() not in choices:
            self.emotion.set("neutral")

    def _check_izabela(self):
        self.running = izabela_running()
        self.checking = False

    def refresh(self):
        # Ask Windows in the background so the window never freezes.
        if not self.checking:
            self.checking = True
            threading.Thread(target=self._check_izabela, daemon=True).start()
        text, colour = {True: ("Running", GREEN), False: ("Not running", RED),
                        None: ("Unknown", GREY)}[self.running]
        self.izabela.config(text=text, fg=colour)

        model = {"ready": ("Loaded", GREEN), "loading": ("Loading...", GREY),
                 "failed": ("Not loaded", RED), "off": ("Not loaded", GREY)}[backend.state]
        self.model_row.config(text=model[0], fg=model[1])

        missing = engine.missing_files()
        self.files.config(text="Ready" if not missing else "Missing",
                          fg=GREEN if not missing else RED)
        if missing:
            message = "Missing: " + ", ".join(missing) + ". README.md says where they go."
        elif backend.state == "loading":
            message = "Loading the voice model. The first time takes a while. Wait for \"Loaded\" before using Izabela."
        elif backend.state == "failed":
            message = f"The voice model did not load: {backend.error} Messages will use the slow way."
        elif not self.running:
            message = "Ready. Now open Izabela."
        else:
            message = "Everything is in place."
        self.summary.config(text=message)
        self.refresh_lists()
        self.after(2000, self.refresh)


if __name__ == "__main__":
    App().mainloop()
