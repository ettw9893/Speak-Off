"""Extra rows of the main window: voice engine controls, file status, graphics memory."""
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox
import urllib.request

import backend
import downloader
import engine
import health
import server
import ui
from ui import AMBER, FIELD, FONT, GREEN, GREEN_BG, MUTED, PANEL, RED, RED_BG, S

COLOURS = {"installed": (GREEN, GREEN_BG), "missing": (AMBER, FIELD), "invalid": (RED, RED_BG)}


class Panels:
    def small(self, parent, text, command, width):
        button = ui.RButton(parent, text, command, width=width, height=28)
        button.pack(side="left", padx=(S(6), 0))
        return button

    def build_server_row(self):
        row = tk.Frame(self, bg=PANEL)
        row.pack(side="top", fill="x", padx=S(20), pady=S(6))
        self.engine_badge = ui.Badge(row)
        self.engine_badge.pack(side="left")
        self.start_button = self.small(row, "Start", self.start_engine, 64)
        self.stop_button = self.small(row, "Stop", self.stop_engine, 60)
        self.restart_button = self.small(row, "Restart", self.restart_engine, 76)
        self.small(row, "Test connection", self.test_connection, 130)
        self.small(row, "Verify files", lambda: self.show_files(True), 100)

    def build_vram_row(self):
        row = tk.Frame(self, bg=PANEL)
        row.pack(side="bottom", fill="x", padx=S(20), pady=(S(6), 0))
        self.need_label = tk.Label(row, bg=PANEL, fg=MUTED, font=(FONT, 9))
        self.need_label.pack(side="left")
        self.lighter_button = ui.RButton(row, "Switch to CPU", self.use_lighter, width=130, height=28)

    def build_file_panel(self):
        """Sits under the banner; only shown when something is wrong or after Verify."""
        self.file_panel = tk.Frame(self.banner.master, bg=PANEL)
        self.file_grid = tk.Frame(self.file_panel, bg=PANEL)
        self.file_grid.pack(anchor="w")
        self.install_button = ui.RButton(self.file_panel, "Install missing files", self.install_missing,
                                         width=180, height=28, style="primary")
        self.install_button.pack(anchor="w", pady=(S(4), 0))
        self.shown_files = None

    def show_files(self, asked=False):
        found = health.files()
        broken = any(state != "installed" for _, _, state in found)
        if asked:
            self.verified = True
            self.show_message("Some files need attention." if broken else
                              "All engine files are present and have the right type.", broken)
        if not (broken or self.verified):
            self.file_panel.pack_forget()
            return
        self.file_panel.pack(fill="x", pady=(S(4), 0), after=self.banner)
        shown = [(name, state) for name, _, state in found]
        if shown != self.shown_files:
            self.shown_files = shown
            for child in self.file_grid.winfo_children():
                child.destroy()
            for i, (name, state) in enumerate(shown):
                pill = ui.Badge(self.file_grid)
                pill.set(f"{name}: {state}", *COLOURS[state])
                pill.grid(row=i // 2, column=i % 2, sticky="w", padx=(0, S(6)), pady=S(2))
        key = backend.current_engine()
        self.install_button.set_enabled(broken and downloader.available(key) and not self.loading)

    def install_missing(self):
        key = backend.current_engine()
        try:
            backend.stop()
            health.set_aside()
        except OSError as problem:
            self.show_message(f"Problem: could not move a damaged file ({problem}).", True)
            return
        self.open_engines()
        if not self.engine_window.busy and not downloader.installed(key):
            self.engine_window.clicked(key)

    # ----- the voice engine: our server plus the model -----
    def start_engine(self):
        if not self.server:
            self.start_server()
        if self.server:
            self.load_model()

    def stop_engine(self, then=None):
        self.stopping = True
        running, self.server = self.server, None

        def job():
            if running:
                running.shutdown()
                running.server_close()
            backend.stop()
            self.post(done)

        def done():
            self.stopping = False
            if then:
                then()
        threading.Thread(target=job, daemon=True).start()

    def restart_engine(self):
        self.stop_engine(then=self.start_engine)

    def test_connection(self):
        self.show_message("Testing...")

        def job():
            try:
                with urllib.request.urlopen(server.ADDRESS, timeout=3):
                    ours = "answers"
            except OSError:
                ours = "does not answer"
            model = "answers" if backend._healthy() else "does not answer"
            engine.log_line(f"Connection test: server {ours}, model {model}.")
            self.post(self.show_message, f"Server {ours}. Voice model {model}.",
                      "not" in ours + model)
        threading.Thread(target=job, daemon=True).start()

    def open_address(self):
        if self.server:
            webbrowser.open(server.ADDRESS)
        else:
            self.show_message("Start the voice engine first.", True)

    def copy_address(self, link):
        self.clipboard_clear()
        self.clipboard_append(server.ADDRESS)
        link.config(text="Copied!", fg=GREEN)
        self.after(1500, lambda: link.config(text=f"{server.ADDRESS}   (click to copy)", fg=MUTED))

    # ----- graphics memory -----
    def memory_state(self, mode):
        """(need MB, measured, total MB or None, level)"""
        need, measured = health.need_mb(mode)
        if need is None or not self.vram_value:
            return need, measured, None, "ok"
        used, total = self.vram_value
        loaded = need if backend.state == "ready" else 0
        return need, measured, total, health.level(need, total, total - used + loaded)

    def lighter_mode(self):
        return "mixed" if backend.kind() == "llama" and backend.current_mode() == "gpu" else "cpu"

    def use_lighter(self):
        self.where.set(self.mode_names[self.lighter_mode()])
        self.load_model()

    def update_panels(self):
        busy = self.loading or self.stopping
        running = self.server is not None and backend.state == "ready"
        text, ink, fill = (("Stopping...", AMBER, FIELD) if self.stopping else
                           ("Loading...", AMBER, FIELD) if busy else
                           ("Error", RED, RED_BG) if backend.state == "failed" or not self.server else
                           ("Running", GREEN, GREEN_BG) if running else ("Stopped", MUTED, FIELD))
        if not self.server and not busy and backend.state == "off":
            text, ink, fill = "Stopped", MUTED, FIELD
        self.engine_badge.set("Voice engine: " + text, ink, fill)
        self.start_button.set_enabled(not busy and not running)
        self.stop_button.set_enabled(not busy and (self.server is not None or backend.state == "ready"))
        self.restart_button.set_enabled(not busy)
        self.show_files()
        self.update_studio()

        mode = backend.current_mode()
        need, measured, total, state = self.memory_state(mode)
        if need is None:
            note = "Graphics memory needed: unknown until the engine is installed."
        elif not need:
            note = "This setup uses no graphics memory."
        else:
            note = f"Needs {'' if measured else 'about '}{need / 1024:.1f} GB of graphics memory"
            note += " (measured)" if measured else " (estimate)"
            note += f" of {total / 1024:.0f} GB" if total else "; budget unknown (read on NVIDIA only)"
            note += {"over": ". It will not fit.", "close": ". That is very tight.", "ok": "."}[state]
        self.need_label.config(text=note, fg={"over": RED, "close": AMBER, "ok": MUTED}[state])
        if state != "ok" and not busy:
            self.lighter_button.set_text("Use Mixed" if self.lighter_mode() == "mixed" else "Switch to CPU")
            self.lighter_button.pack(side="right")
        else:
            self.lighter_button.pack_forget()

    def confirm_memory(self):
        """Before loading a choice the person made: offer the lighter setting if it can not fit."""
        need, _, total, state = self.memory_state(backend.current_mode())
        if state == "over" and messagebox.askyesno(
                "Graphics memory", f"This needs about {need / 1024:.1f} GB and the card has "
                f"{total / 1024:.0f} GB.\n\nUse a lighter setting instead?", parent=self):
            self.where.set(self.mode_names[self.lighter_mode()])
