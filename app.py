"""Speak-Off: the main window. Needs only standard Python.

It runs the server that Izabela talks to, shows what is ready, and lets you
try a voice and an emotion yourself.
"""
import csv
import ctypes
import queue
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import backend
import downloader
import get_engines
import engine
import logs
import panels
import paths
import player
import recorder
import server
import studio
import ui
import voices_ui
from ui import (ACCENT, AMBER, BG, FIELD, FONT, GREEN, GREEN_BG, LINE, MUTED, PANEL, RED, S,
                TEXT)

ROOT = paths.APP_DIR

# Short names for the window (the long ones live in backend.py).
ENGINE_NAMES = {"pocket": "Pocket TTS (fastest)", "qwen3": "Qwen3-TTS 0.6B (balanced)",
                "voxcpm2": "VoxCPM2 (best quality)"}
MODE_NAMES = {"gpu": "Graphics card (fastest)", "mixed": "Mixed (less VRAM)",
              "cpu": "Processor only (slowest)"}
SAMPLE_KEYS = list(engine.REFERENCE_CHOICES)          # fast, balanced, best
CUSTOM = "Custom"
PASSAGES = {
    "Short greeting": "Hello, this is a test of my voice.",
    "Gaming call-out": "Enemy spotted on the left flank, I need backup at the bridge right now.",
    "Question": "Wait, did you hear that? Something is moving behind us.",
    "Calm sentence": "The weather is lovely today, so we might as well take our time.",
}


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


def clip_seconds(path):
    """Length of a recording in seconds, or None."""
    import wave
    try:
        with wave.open(str(path), "rb") as sound:
            return sound.getnframes() / sound.getframerate()
    except (OSError, wave.Error, EOFError, ZeroDivisionError):
        return None


class App(panels.Panels, studio.Studio, voices_ui.Sidebar, tk.Tk):
    mode_names = MODE_NAMES
    def __init__(self):
        try:   # sharp text on high-resolution screens
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
        super().__init__()
        ui.set_scale(self.winfo_fpixels("1i") / 96)
        self.title("Speak-Off")
        try:   # the window icon (the .exe's own icon is set by build_exe.bat)
            self.iconbitmap(str(paths.bundled("speakoff.ico")))
        except tk.TclError:
            pass
        self.configure(bg=BG)
        tall = min(S(760), self.winfo_screenheight() - 80)
        self.geometry(f"{S(900)}x{tall}")
        self.minsize(S(820), min(S(700), tall))

        self.jobs = queue.Queue()      # things background threads want the window to do
        self.server = None
        self.loading = False
        self.generating = False
        self.playing = False
        self.player = player.Player()
        self.izabela_state = None      # is Izabela running?
        self.checking = False
        self.vram_value = None
        self.people = []
        self.person = ""
        self.emotion = "neutral"
        self.pill_names = []
        self.rows = {}
        self.last = None               # the last spoken message: key, audio, seconds, peaks
        self.message_bad = False
        self.pill_buttons = {}

        self.style_widgets()
        self.stopping = self.verified = False
        self.build_header()
        self.build_server_row()
        self.build_footer()      # packed first so it keeps its place at the bottom
        self.build_vram_row()
        self.build_body()
        self.build_file_panel()
        self.build_studio()
        self.build_sidebar()

        backend.on_log = engine.log_line
        self.start_server()
        self.sync_controls()
        self.load_model()
        threading.Thread(target=self.vram_loop, daemon=True).start()
        self.refresh()
        self.poll()
        self.protocol("WM_DELETE_WINDOW", self.close)
        ui.dark_title_bar(self)
        self.engine_window = None
        self.logs_window = None
        if not any(downloader.installed(k) for k in backend.PROFILES):
            self.after(500, self.open_engines)     # first run: nothing to speak with yet

    def open_engines(self):
        if self.engine_window and self.engine_window.winfo_exists():
            self.engine_window.lift()
            return
        self.engine_window = get_engines.GetEngines(self, self.engine_installed)

    def open_logs(self):
        """Show or hide the drawer, widening the window to make room when the screen allows."""
        width = self.winfo_width()
        if self.logs_window and self.logs_window.winfo_ismapped():
            self.logs_window.pack_forget()
            self.geometry(f"{max(S(820), width - S(380))}x{self.winfo_height()}")
            return
        if not self.logs_window:
            self.logs_window = logs.Drawer(self)
        self.geometry(f"{min(width + S(380), self.winfo_screenwidth())}x{self.winfo_height()}")
        self.logs_window.pack(side="right", fill="y", before=self.list_frame.master.master)

    def engine_installed(self, key):
        """Load the new engine, unless the chosen one already works."""
        current = backend.current_engine()
        if key != current and downloader.installed(current):
            return
        if self.loading:           # try again when the running load has finished
            self.after(1000, self.engine_installed, key)
            return
        self.which.set(ENGINE_NAMES[key])
        self.load_model()

    # ----- building the window -----
    def style_widgets(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TCombobox", fieldbackground=FIELD, background=FIELD, foreground=TEXT,
                        arrowcolor=TEXT, bordercolor="#444444", lightcolor=FIELD, darkcolor=FIELD,
                        selectbackground=FIELD, selectforeground=TEXT, padding=S(6))
        style.map("TCombobox",
                  fieldbackground=[("readonly", FIELD), ("disabled", PANEL)],
                  foreground=[("disabled", "#666666")],
                  background=[("active", FIELD), ("disabled", PANEL)],
                  arrowcolor=[("disabled", "#555555")],
                  selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", TEXT)])
        self.option_add("*TCombobox*Listbox.background", FIELD)
        self.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.option_add("*TCombobox*Listbox.font", (FONT, 10))

    def label(self, parent, text="", size=10, colour=TEXT, bold=False, bg=PANEL, **options):
        return tk.Label(parent, text=text, bg=bg, fg=colour, font=(FONT, size, "bold" if bold else "normal"),
                        **options)

    def build_header(self):
        header = tk.Frame(self, bg=PANEL)
        header.pack(side="top", fill="x")
        inner = tk.Frame(header, bg=PANEL)
        inner.pack(fill="x", padx=S(20), pady=S(12))
        self.label(inner, "Izabela voice engine", 12, bold=True).pack(side="left")
        self.badge = ui.Badge(inner)
        self.badge.pack(side="right")
        link = self.label(inner, f"{server.ADDRESS}   (click to copy)", 9, MUTED, cursor="hand2")
        link.pack(side="right", padx=(0, S(14)))
        link.bind("<Button-1>", lambda event: self.copy_address(link))
        opener = ui.RButton(inner, "\u2197", self.open_address, width=30, height=26)
        opener.pack(side="right", padx=(0, S(8)), before=link)
        tk.Frame(self, bg=LINE, height=1).pack(side="top", fill="x")

    def build_footer(self):
        tk.Frame(self, bg=LINE, height=1).pack(side="bottom", fill="x")
        footer = tk.Frame(self, bg=PANEL)
        footer.pack(side="bottom", fill="x")
        inner = tk.Frame(footer, bg=PANEL)
        inner.pack(fill="x", padx=S(20), pady=S(10))

        self.label(inner, "Engine", 9, MUTED).pack(side="left")
        self.which = ttk.Combobox(inner, state="readonly", width=21, font=(FONT, 10),
                                  values=[ENGINE_NAMES[k] for k in backend.PROFILES])
        self.which.pack(side="left", padx=(S(6), S(14)))
        self.which.bind("<<ComboboxSelected>>", lambda event: self.load_model(ask=True))

        self.label(inner, "Device", 9, MUTED).pack(side="left")
        self.where = ttk.Combobox(inner, state="readonly", width=22, font=(FONT, 10),
                                  values=[MODE_NAMES[k] for k in backend.MODES])
        self.where.pack(side="left", padx=(S(6), 0))
        self.where.bind("<<ComboboxSelected>>", lambda event: self.load_model(ask=True))

        self.status_text = self.label(inner, "Model not loaded", 9, MUTED)
        self.status_text.pack(side="right")
        self.status_dot = tk.Canvas(inner, width=S(12), height=S(12), bg=PANEL, highlightthickness=0)
        self.status_dot.pack(side="right", padx=(S(14), S(6)))
        self.vram_text = self.label(inner, "", 9, MUTED)
        self.vram_text.pack(side="right")
        self.vram_bar = ui.Bar(inner, 110)
        self.vram_bar.pack(side="right", padx=S(8))
        self.vram_caption = self.label(inner, "VRAM", 9, MUTED)
        self.vram_caption.pack(side="right")

    def build_body(self):
        body = tk.Frame(self, bg=BG)
        body.pack(side="top", fill="both", expand=True)

        # left: the voices
        left = tk.Frame(body, bg=BG, width=S(230))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.label(left, "Your voices", 9, MUTED, bg=BG).pack(anchor="w", padx=S(20), pady=(S(18), S(8)))
        self.list_frame = tk.Frame(left, bg=BG)
        self.list_frame.pack(fill="x", padx=S(12))
        add = ui.RButton(left, "+  Add voice", self.open_recorder, width=190, bg=BG)
        add.pack(anchor="w", padx=S(20), pady=(S(14), S(8)))
        show_logs = ui.RButton(left, "Logs", self.open_logs, width=190, bg=BG)
        show_logs.pack(anchor="w", padx=S(20))
        get = ui.RButton(left, "Get engines", self.open_engines, width=190, bg=BG)
        get.pack(side="bottom", anchor="w", padx=S(20), pady=S(14))
        tk.Frame(body, bg=LINE, width=1).pack(side="left", fill="y")

        # right: the chosen voice
        right = tk.Frame(body, bg=PANEL)
        right.pack(side="left", fill="both", expand=True)
        pad = tk.Frame(right, bg=PANEL)
        pad.pack(fill="both", expand=True, padx=S(24), pady=S(18))

        top = tk.Frame(pad, bg=PANEL)
        top.pack(fill="x")
        buttons = tk.Frame(top, bg=PANEL)
        buttons.pack(side="right", anchor="n")
        self.rerecord = ui.RButton(buttons, "Re-record", self.open_recorder, width=96, height=38)
        self.rerecord.pack(side="left", padx=(0, S(8)))
        self.trash = ui.RButton(buttons, "", self.delete_voice, width=44, height=38, icon="trash")
        self.trash.pack(side="left")
        names = tk.Frame(top, bg=PANEL)
        names.pack(side="left", fill="x", expand=True)
        self.title_label = self.label(names, "No voice yet", 15, bold=True, anchor="w")
        self.title_label.pack(anchor="w")
        self.subtitle = self.label(names, "", 9, MUTED, anchor="w", justify="left", wraplength=S(430))
        self.subtitle.pack(anchor="w")

        self.banner = self.label(pad, "", 9, AMBER, anchor="w", justify="left", wraplength=S(600))
        self.banner.pack(fill="x", pady=(S(8), 0))

        self.label(pad, "Test passage", 9, MUTED).pack(anchor="w", pady=(S(10), S(4)))
        self.passage = ttk.Combobox(pad, state="readonly", font=(FONT, 11),
                                    values=list(PASSAGES) + [CUSTOM])
        self.passage.pack(fill="x")
        self.passage.bind("<<ComboboxSelected>>", lambda event: self.passage_chosen())
        box = tk.Frame(pad, bg=FIELD, highlightthickness=1, highlightbackground="#3c3c3c")
        box.pack(fill="x", pady=(S(8), 0))
        self.text = tk.Text(box, height=3, wrap="word", bg=FIELD, fg=TEXT, insertbackground=TEXT,
                            relief="flat", font=(FONT, 11), padx=S(10), pady=S(8), undo=True)
        self.text.pack(fill="x")
        self.text.bind("<KeyRelease>", lambda event: self.text_edited())

        self.label(pad, "Emotion", 9, MUTED).pack(anchor="w", pady=(S(14), S(6)))
        self.pills = tk.Frame(pad, bg=PANEL)
        self.pills.pack(fill="x")

        sample_row = tk.Frame(pad, bg=PANEL)
        sample_row.pack(fill="x", pady=(S(14), 0))
        self.sample_caption = self.label(sample_row, "Voice sample sent with each message", 9, MUTED)
        self.sample_caption.pack(side="left")
        self.sample_value = self.label(sample_row, "", 9, MUTED)
        self.sample_value.pack(side="right")
        self.slider = ui.StepSlider(pad, len(SAMPLE_KEYS), self.sample_chosen)
        self.slider.pack(fill="x")
        self.label(pad, "Shorter is faster. Longer sounds more like you.", 8, ui.DIM).pack(anchor="w")

        player = tk.Frame(pad, bg=FIELD)
        player.pack(fill="x", pady=(S(14), 0))
        inner = tk.Frame(player, bg=FIELD)
        inner.pack(fill="x", padx=S(14), pady=S(12))
        self.play_button = ui.PlayButton(inner, self.play_clicked)
        self.play_button.pack(side="left")
        self.length_label = self.label(inner, "", 9, MUTED, bg=FIELD, width=13, anchor="e")
        self.length_label.pack(side="right")
        self.wave = ui.Waveform(inner)
        self.wave.pack(side="left", fill="x", expand=True, padx=S(14))
        self.wave.config(cursor="hand2")
        self.wave.bind("<Button-1>", self.seek)
        self.wave.bind("<B1-Motion>", self.seek)

        actions = tk.Frame(pad, bg=PANEL)
        actions.pack(fill="x", side="bottom")
        self.use_button = ui.RButton(actions, "Use in Izabela", self.use_in_izabela, style="primary", height=38)
        self.use_button.pack(side="right")
        self.preset_button = ui.RButton(actions, "Save preset", self.save_preset, height=38)
        self.preset_button.pack(side="right", padx=(0, S(8)))
        self.message = self.label(actions, "", 9, MUTED, anchor="w", justify="left", wraplength=S(380))
        self.message.pack(side="left", fill="x", expand=True)

    # ----- helpers -----
    def post(self, function, *args):
        """Ask the window to run something. Safe to call from any thread."""
        self.jobs.put((function, args))

    def tell(self, message, bad=None):
        """Show a message under the player. Safe to call from any thread."""
        engine.log_line(message)
        if bad is None:
            bad = message.startswith(("Problem", "Could not"))
        self.post(self.show_message, message, bad)

    def show_message(self, message, bad=False):
        self.message.config(text=message, fg=RED if bad else MUTED)

    def copy(self, text, note):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.show_message(note)

    def current_voice_id(self):
        return engine.voice_id(self.person, self.emotion)

    def sample_key(self):
        saved = backend.load_settings().get("reference", engine.DEFAULT_REFERENCE)
        return saved if saved in engine.REFERENCE_CHOICES else engine.DEFAULT_REFERENCE

    # ----- the model and the server -----
    def start_server(self):
        try:
            self.server = server.start(log=self.tell)
        except OSError:
            self.tell("Could not start the server. Is Speak-Off already open?", True)
            self.server = None

    def sync_controls(self):
        """Make the drop-down boxes match the saved settings."""
        self.which.set(ENGINE_NAMES[backend.current_engine()])
        mode = backend.current_mode() if backend.profile()["mode"] is None else "gpu"
        qwen = backend.kind() == "qwen"
        self.where.config(values=[MODE_NAMES[k] for k in (("gpu", "cpu") if qwen else backend.MODES)])
        self.where.set(MODE_NAMES[mode])
        self.where.config(state="readonly" if backend.profile()["mode"] is None else "disabled")
        self.slider.set(SAMPLE_KEYS.index(self.sample_key()))
        self.slider.set_enabled(not qwen)
        if qwen:    # Qwen3-TTS prepares the whole recording once, so there is nothing to shorten
            self.sample_caption.config(text="Voice sample: not used by Qwen3-TTS (it prepares your voice once)")
            self.sample_value.config(text="")
        else:
            self.sample_caption.config(text="Voice sample sent with each message")
            self.sample_value.config(text=f"{engine.REFERENCE_CHOICES[self.sample_key()][0]} s")

    def load_model(self, ask=False):
        """(Re)load the voice model in the background. Takes a while."""
        if self.loading:
            self.sync_controls()
            self.show_message("Wait for the model to finish loading first.")
            return
        engine_key = next(k for k, name in ENGINE_NAMES.items() if name == self.which.get())
        chosen = next(k for k, name in MODE_NAMES.items() if name == self.where.get())
        self.loading = True
        backend.save_settings({"engine": engine_key, "mode": chosen})
        if ask:
            self.confirm_memory()
            chosen = next(k for k, name in MODE_NAMES.items() if name == self.where.get())
            backend.save_settings({"mode": chosen})
        self.sync_controls()
        threading.Thread(target=self.load_job, args=(backend.current_mode(),), daemon=True).start()

    def load_job(self, mode):
        backend.stop()
        engine.log_line(f"Loading the voice model ({backend.current_engine()}, mode: {mode}).")
        before = backend.vram()
        ok = backend.start(mode=mode)
        engine.log_line("Voice model ready." if ok else f"Voice model failed: {backend.error}")
        if ok:
            engine.warm_up()
            memory = backend.vram() if mode != "cpu" else None
            if memory:
                used, total = memory
                if before and used - before[0] > 100:     # remember what this engine really took
                    measured = backend.load_settings().get("vram_measured", {})
                    measured[f"{backend.current_engine()}-{mode}"] = used - before[0]
                    backend.save_settings({"vram_measured": measured})
                engine.log_line(f"Graphics memory in use after loading: {used} of {total} MB.")
                if total - used < 250:
                    self.tell(f"Graphics memory is nearly full ({used} of {total} MB). "
                              "If messages are slow, choose Mixed as the device.", True)
        self.loading = False

    def vram_loop(self):
        while True:
            self.vram_value = backend.vram()
            time.sleep(4)

    def close(self):
        self.forget_audio()
        if self.server:
            self.server.shutdown()
        backend.stop()
        self.destroy()

    # ----- voices -----
    def select_person(self, name):
        if name != self.person:
            self.stop_play()
            self.person = name
            self.forget_audio()
            self.length_label.config(text="")
            preset = backend.load_settings().get("presets", {}).get(name, {})
            self.emotion = preset.get("emotion", "neutral")
            self.set_text(preset.get("text") or PASSAGES["Short greeting"])
            self.load_tuning(preset)
        for row_name, row in self.rows.items():
            row.set_selected(row_name == name)
        self.show_person(engine.find_voices())

    def show_person(self, voices):
        clips = voices.get(self.person, {})
        self.title_label.config(text=self.person or "No voice yet")
        has = bool(self.person)
        self.rerecord.set_enabled(has)
        self.trash.set_enabled(has)
        self.use_button.set_enabled(has)
        self.preset_button.set_enabled(has)
        if has:
            main = clips.get("neutral") or next(iter(clips.values()), None)
            seconds = clip_seconds(main) if main else None
            sent = engine.reference_seconds()
            parts = []
            if seconds and backend.kind() == "qwen":
                parts.append(f"Neutral clip {seconds:.0f} s, prepared once")
            elif seconds:
                parts.append(f"Neutral clip {seconds:.0f} s, {min(sent, seconds):.0f} s used per message")
            others = [e for e in clips if e != "neutral"]
            parts.append("emotions recorded: " + ", ".join(others) if others else "no emotion clips recorded")
            self.subtitle.config(text=" \u00b7 ".join(parts))
        else:
            self.subtitle.config(text="Click \"Add voice\" and read the passage to record your first voice.")
        self.build_pills()

    def build_pills(self):
        names = engine.emotion_choices(self.person) if self.person else []
        if self.emotion not in names:
            self.emotion = "neutral"
        if names != self.pill_names:
            self.pill_names = names
            for child in self.pills.winfo_children():
                child.destroy()
            self.pill_buttons = {}
            for name in names:
                pill = ui.RButton(self.pills, name.capitalize(), lambda n=name: self.set_emotion(n),
                                  height=30, style="pill")
                pill.pack(side="left", padx=(0, S(6)), pady=(0, S(4)))
                self.pill_buttons[name] = pill
        for name, pill in getattr(self, "pill_buttons", {}).items():
            pill.set_selected(name == self.emotion)

    def set_emotion(self, name):
        self.emotion = name
        self.build_pills()

    def open_recorder(self):
        if paths.FROZEN:   # the .exe opens itself again, as the recorder
            subprocess.Popen([sys.executable, "--record"])
        else:
            subprocess.Popen([sys.executable, str(ROOT / "recorder.py")])
        self.show_message("The recorder opened in its own window. New voices show up here by themselves.")

    def delete_voice(self):
        if not self.person:
            return
        if not messagebox.askyesno(
                "Remove voice", f"Remove \"{self.person}\"?\n\nThe recordings are moved to the "
                "\"voices_trash\" folder, so you can get them back.", parent=self):
            return
        source = ROOT / "voices" / self.person
        target = ROOT / "voices_trash" / f"{self.person}_{time.strftime('%Y%m%d_%H%M%S')}"
        try:
            target.parent.mkdir(exist_ok=True)
            shutil.move(str(source), str(target))
            self.show_message(f"Removed. The recordings are in voices_trash\\{target.name}.")
        except OSError as problem:
            self.show_message(f"Problem: could not remove the voice ({problem}).", True)
        self.person = ""
        self.refresh_voices()

    # ----- text and settings -----
    def set_text(self, text):
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        match = next((name for name, value in PASSAGES.items() if value == text), CUSTOM)
        self.passage.set(match)

    def passage_chosen(self):
        name = self.passage.get()
        if name in PASSAGES:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", PASSAGES[name])

    def text_edited(self):
        typed = " ".join(self.text.get("1.0", "end").split())
        match = next((name for name, value in PASSAGES.items() if value == typed), CUSTOM)
        if self.passage.get() != match:
            self.passage.set(match)

    def sample_chosen(self, index):
        backend.save_settings({"reference": SAMPLE_KEYS[index]})
        self.sample_value.config(text=f"{engine.REFERENCE_CHOICES[SAMPLE_KEYS[index]][0]} s")
        self.show_message("Saved. The new sample length is used from the next message.")

    def save_preset(self):
        if not self.person:
            return
        presets = backend.load_settings().get("presets", {})
        presets[self.person] = {"emotion": self.emotion, "text": " ".join(self.text.get("1.0", "end").split()),
                                **self.draft()}
        backend.save_settings({"presets": presets})
        self.show_message(f"Preset saved for {self.person}: it comes back when you pick this voice.")

    def use_in_izabela(self):
        name = self.current_voice_id()
        self.copy(name, f"Copied \"{name}\". In Izabela, pick the voice with this name.")

    # ----- speaking and playing -----
    def play_clicked(self):
        if self.playing:
            self.stop_play()
            return
        if self.generating or not self.person:
            return
        text = " ".join(self.text.get("1.0", "end").split())
        if not text:
            self.show_message("Type something to say first.", True)
            return
        voice, tune = self.to_play()
        key = (repr(tune), voice, text, engine.reference_seconds(), backend.current_engine(), backend.current_mode())
        if self.last and self.last["key"] == key:      # same message again: just play it
            self.start_playback()
            return
        self.generating = True
        self.generating_since = time.time()
        self.show_message("Working... the first message can take a while.")
        threading.Thread(target=self.speak_job, args=(key, voice, text, tune), daemon=True).start()

    def speak_job(self, key, voice, text, tune):
        try:
            audio = engine.speak(text, voice, tune=tune)
            self.post(self.got_audio, key, audio, engine.seconds_in(audio), ui.wave_peaks(audio),
                      time.time() - self.generating_since)
        except Exception as problem:
            self.post(self.speak_failed, str(problem))

    def got_audio(self, key, audio, seconds, peaks, took):
        self.generating = False
        self.learn_pace(key[2], took)
        self.last = {"key": key, "audio": audio, "seconds": seconds, "full": seconds}
        self.wave.set_peaks(peaks)
        self.player.at = 0
        self.length_label.config(text=f"{seconds:.1f} s" if seconds else "")
        self.show_message(f"Made in {took:.1f} s.")
        self.start_playback()

    def speak_failed(self, problem):
        self.generating = False
        self.show_message(f"Problem: {problem}", True)

    def start_playback(self):
        speed = float(self.speed.get()[:-1])
        audio = studio.retime(self.last["audio"], speed)
        try:
            place = self.player.fraction() if self.player.audio else 0.0
            changed = audio != self.player.audio
            self.player.load(audio)
            if changed and self.last.get("started"):    # only the speed changed: keep the place
                self.player.seek(place)
            elif changed:
                self.player.seek(self.wave.progress)    # where the bar was clicked before playing
            self.last["started"] = True
            self.player.play()
            self.playing = True
        except (RuntimeError, OSError, ValueError) as problem:
            self.playback_failed(problem)

    def playback_failed(self, problem):
        self.playing = False
        engine.log_line(f"Could not play the sound: {problem}")
        self.show_message(f"Problem: could not play the sound ({problem}).", True)

    def stop_play(self):
        """Pause: the next press carries on from here."""
        self.playing = False
        try:
            self.player.pause()
        except (RuntimeError, OSError, ValueError) as problem:
            self.playback_failed(problem)

    def forget_audio(self):
        self.playing, self.last = False, None
        try:
            self.player.unload()
        except (RuntimeError, OSError):
            pass
        self.wave.set_peaks([])

    def seek(self, event):
        """A click or drag on the bars."""
        if not self.last or self.generating:
            return
        fraction = self.wave.fraction_at(event.x)
        try:
            if self.player.audio:
                self.player.seek(fraction)
                self.playing = self.player.playing
        except (RuntimeError, OSError, ValueError) as problem:
            self.playback_failed(problem)
        self.show_position(fraction)

    def show_position(self, fraction):
        if self.last and self.player.length:
            total = self.player.length / 1000
            self.wave.set_progress(fraction)
            self.length_label.config(text=f"{fraction * total:.1f} / {total:.1f} s")

    def poll(self):
        """Runs ten times a second: window jobs, the player, the buttons."""
        try:
            while True:
                function, args = self.jobs.get_nowait()
                function(*args)
        except queue.Empty:
            pass
        if self.playing:
            try:
                self.show_position(self.player.fraction())
                self.playing = self.player.playing
                if not self.playing:
                    self.show_position(0.0)
            except (RuntimeError, OSError, ValueError) as problem:
                self.playback_failed(problem)
        self.play_button.set_mode("busy" if self.generating else "pause" if self.playing else "play")
        self.after(100, self.poll)

    def _check_izabela(self):
        self.izabela_state = izabela_running()
        self.checking = False

    def refresh(self):
        """Runs every two seconds: Izabela, the model, missing files, the voice list."""
        if not self.checking:
            self.checking = True
            threading.Thread(target=self._check_izabela, daemon=True).start()
        text, ink, fill = {True: ("Izabela is running", GREEN, GREEN_BG),
                           False: ("Izabela not running", MUTED, FIELD),
                           None: ("Izabela: unknown", MUTED, FIELD)}[self.izabela_state]
        self.badge.set(text, ink, fill)

        label = ENGINE_NAMES[backend.current_engine()].split(" (")[0]
        text, colour = {"ready": (f"{label} loaded", GREEN), "loading": (f"Loading {label}...", AMBER),
                        "failed": ("Model not loaded", RED), "off": ("Model not loaded", MUTED)}[backend.state]
        self.status_text.config(text=text, fg=colour)
        self.status_dot.delete("all")
        self.status_dot.create_oval(S(2), S(2), S(10), S(10), fill=colour, outline=colour)

        if self.vram_value:
            used, total = self.vram_value
            fraction = used / total if total else 0
            self.vram_bar.set(fraction, RED if fraction > 0.92 else ACCENT)
            self.vram_text.config(text=f"{used / 1024:.1f} / {total / 1024:.0f} GB")
        else:
            self.vram_bar.set(0, ACCENT)
            self.vram_text.config(text="n/a")

        missing = engine.missing_files()
        missing = [m for m in missing if m.startswith("a recording")]    # files have their own pills
        if missing:
            note = "Missing: " + ", ".join(missing) + "."
        elif backend.state == "failed":
            note = f"The voice model did not load: {backend.error} Messages will use the slow way."
        elif backend.state == "loading":
            note = "Loading the voice model. The first time takes a while. Wait for \"loaded\" before using Izabela."
        else:
            note = ""
        self.banner.config(text=note)
        self.update_panels()
        self.refresh_voices()
        self.after(2000, self.refresh)


def main():
    if "--record" in sys.argv:          # SpeakOff.exe --record
        recorder.main([a for a in sys.argv[1:] if a != "--record"])
        return
    try:
        App().mainloop()
    except Exception:                   # the .exe has no console, so keep the reason in the log
        import traceback
        engine.log_line("CRASH: " + traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
