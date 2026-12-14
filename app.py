"""My Voice Engine: status window (first version). Needs only standard Python."""
import csv
import subprocess
import threading
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GREEN, RED, GREY = "#1a7f37", "#c62828", "#777777"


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


def found(pattern):
    # Programs live in bin, model files in models, recordings in voices/<name>.
    folders = [ROOT / "models", ROOT / "bin", *(ROOT / "voices").glob("*")]
    return any(any(folder.glob(pattern)) for folder in folders)


CHECKS = [
    ("Voice program (llama.cpp)", lambda: found("llama-tts.exe")),
    ("Voice model (Q6_K)", lambda: found("voxcpm2-Q6_K.gguf")),
    ("Companion file (mmproj)", lambda: found("mmproj-voxcpm2-F16.gguf")),
    ("Neutral recording", lambda: found("neutral.wav")),
    ("Excited recording", lambda: found("excited.wav")),
]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("My Voice Engine")
        self.resizable(False, False)
        self.configure(padx=24, pady=20)

        tk.Label(self, text="My Voice Engine", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        self.izabela = self._row("Izabela", pady=(14, 10))
        self.rows = [(self._row(name), check) for name, check in CHECKS]
        self.summary = tk.Label(self, font=("Segoe UI", 10), wraplength=360, justify="left")
        self.summary.pack(anchor="w", pady=(14, 0))

        self.running = None
        self.checking = False
        self.refresh()

    def _row(self, name, pady=2):
        frame = tk.Frame(self)
        frame.pack(fill="x", pady=pady)
        tk.Label(frame, text=name, width=28, anchor="w", font=("Segoe UI", 11)).pack(side="left")
        status = tk.Label(frame, text="Checking...", width=12, anchor="w",
                          fg=GREY, font=("Segoe UI", 11, "bold"))
        status.pack(side="left")
        return status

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

        missing = 0
        for label, check in self.rows:
            ok = check()
            missing += not ok
            label.config(text="Found" if ok else "Missing", fg=GREEN if ok else RED)

        if missing:
            message = "Some files are missing. README.md says where they go."
        elif not self.running:
            message = "Files are ready. Now open Izabela."
        else:
            message = "Everything is in place."
        self.summary.config(text=message)
        self.after(2000, self.refresh)


if __name__ == "__main__":
    App().mainloop()
