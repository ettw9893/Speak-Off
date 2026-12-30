"""The Logs drawer on the right of the main window."""
import os
import platform
import subprocess
import threading
import tkinter as tk
from pathlib import Path

import backend
import paths
import ui
from ui import AMBER, FIELD, FONT, GREEN, MUTED, PANEL, RED, S, TEXT

FILES = {"App": "voice_engine.log", "Pocket / VoxCPM2": "llama_server.log", "Qwen3": "qwen_server.log"}
ERRORS = ("error", "failed", "crash", "problem", "could not")
WARNINGS = ("warn", "odd take", "skipped", "nearly full", "missing", "not available")


def tail(path, most=100_000):
    try:
        with open(path, "rb") as file:
            size = file.seek(0, os.SEEK_END)
            file.seek(max(0, size - most))
            data = file.read()
    except OSError:
        return ""
    if size > most:
        data = data.split(b"\n", 1)[-1]
    return data.decode("utf-8", "replace").replace("\r", "")


def severity(line):
    low = line.lower()
    return "Error" if any(w in low for w in ERRORS) else "Warn" if any(w in low for w in WARNINGS) else ""


def run(command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="ignore", timeout=15,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (done.stdout + done.stderr).strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "not available"


def diagnostics(server_on):
    llama = run([str(paths.APP_DIR / "bin" / backend.SERVER_EXE), "--version"])
    version = next((line for line in llama.splitlines() if "version" in line.lower()), llama.splitlines()[0])
    memory = backend.vram()
    lines = tail(paths.APP_DIR / FILES["App"]).splitlines()[-50:]
    report = [f"OS: {platform.platform()}",
              "GPU: " + run(["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"]),
              f"VRAM used/total MB: {memory or 'unknown'}",
              f"Engine: {backend.current_engine()} ({backend.current_mode()}), model {backend.state}",
              f"llama.cpp: {version}",
              f"Qwen program present: {backend.qwen_exe(backend.QWEN_EXE).exists()}",
              f"Speak-Off server: {'running' if server_on else 'stopped'}",
              "--- last 50 app log lines ---", *lines]
    return "\n".join(report).replace(str(Path.home()), "~")


class Drawer(tk.Frame):
    def __init__(self, app):
        super().__init__(app, bg=PANEL, width=S(380))
        self.pack_propagate(False)
        self.app, self.file, self.level, self.seen = app, "App", "All", None
        self.follow = tk.BooleanVar(value=True)
        self.tabs = {}
        for names, attribute, width in ((FILES, "file", 118), (("All", "Warn", "Error"), "level", 60)):
            row = tk.Frame(self, bg=PANEL)
            row.pack(fill="x", padx=S(8), pady=(S(8), 0))
            for name in names:
                pill = ui.RButton(row, name, lambda a=attribute, n=name: self.choose(a, n), width=width, height=26, style="pill")
                pill.pack(side="left", padx=(0, S(4)))
                self.tabs[name] = pill
        tk.Checkbutton(row, text="Auto-scroll", variable=self.follow, bg=PANEL, fg=TEXT, selectcolor=FIELD,
                       activebackground=PANEL, activeforeground=TEXT).pack(side="right")
        bottom = tk.Frame(self, bg=PANEL)
        bottom.pack(side="bottom", fill="x", padx=S(8), pady=S(8))
        ui.RButton(bottom, "Copy diagnostics", self.copy, width=150, height=28).pack(side="left")
        self.note = tk.Label(bottom, bg=PANEL, fg=MUTED, font=(FONT, 8))
        self.note.pack(side="left", padx=S(8))
        self.text = tk.Text(self, width=1, bg=FIELD, fg=TEXT, font=("Consolas", 9), wrap="word",
                            relief="flat", highlightthickness=0, padx=S(8), pady=S(6))
        self.text.pack(fill="both", expand=True, padx=S(8), pady=(S(8), 0))
        self.text.tag_configure("Error", foreground=RED)
        self.text.tag_configure("Warn", foreground=AMBER)
        self.tick()

    def choose(self, attribute, name):
        setattr(self, attribute, name)
        self.seen = None
        self.load()

    def load(self):
        for name, pill in self.tabs.items():
            pill.set_selected(name in (self.file, self.level))
        path = paths.APP_DIR / FILES[self.file]
        try:
            stamp = (path.stat().st_size, path.stat().st_mtime_ns)
        except OSError:
            stamp = (0, 0)
        if stamp == self.seen:
            return
        self.seen = stamp
        place = self.text.yview()[0]
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        shown = [(l, severity(l)) for l in tail(path).splitlines()]
        shown = [(l, s) for l, s in shown if self.level == "All" or s == self.level]
        for line, kind in shown:
            self.text.insert("end", line + "\n", kind)
        if not shown:
            self.text.insert("end", "Nothing to show here.")
        self.text.config(state="disabled")
        if self.follow.get():
            self.text.see("end")
        else:
            self.text.yview_moveto(place)

    def tick(self):
        if self.winfo_exists():
            if self.winfo_ismapped() or self.seen is None:
                self.load()
            self.after(1000, self.tick)

    def copy(self):
        self.note.config(text="Collecting...", fg=MUTED)
        server_on = self.app.server is not None

        def done(report):
            self.clipboard_clear()
            self.clipboard_append(report)
            self.note.config(text="Copied.", fg=GREEN)
        threading.Thread(target=lambda: self.app.post(done, diagnostics(server_on)), daemon=True).start()
