"""Voice testing tools in the main window."""
import io
import random
import tkinter as tk
import wave

import audio_import
import backend
import engine
import ui
from ui import FIELD, FONT, MUTED, PANEL, S, TEXT

PROMPTS = ("Give me a second, I will be right there.", "Nice shot! I did not see that coming at all.",
           "Can someone cover the left side while I heal?", "That was close. Let's try it one more time.",
           "I think the meeting moved to Thursday afternoon.", "The quick brown fox jumps over the lazy dog.",
           "Honestly, I could really go for some coffee right now.")
SPEEDS = ("0.75x", "1x", "1.25x", "1.5x")


def retime(audio, speed):
    """Preview speed: the same samples played faster or slower (the pitch changes too)."""
    if speed == 1:
        return audio
    with wave.open(io.BytesIO(audio)) as source:
        out = io.BytesIO()
        with wave.open(out, "wb") as target:
            target.setparams(source.getparams())
            target.setframerate(int(source.getframerate() * speed))
            target.writeframes(source.readframes(source.getnframes()))
    return out.getvalue()


def tip(widget, text):
    """Show text() when the pointer is over widget."""
    shown = []

    def enter(event):
        if text():
            box = tk.Label(widget.winfo_toplevel(), text=text(), bg=FIELD, fg=TEXT, font=(FONT, 9),
                           wraplength=S(280), padx=S(8), pady=S(4))
            top = widget.winfo_toplevel()
            box.place(x=max(0, event.x_root - top.winfo_rootx() - S(140)), y=event.y_root - top.winfo_rooty() + S(16))
            shown.append(box)

    def leave(_):
        while shown:
            shown.pop().destroy()
    widget.bind("<Enter>", enter, add="+")
    widget.bind("<Leave>", leave, add="+")


class Studio:
    def build_studio(self):
        self.seed, self.temperature = tk.StringVar(value="1"), tk.DoubleVar(value=0)
        self.speed = tk.StringVar(value="1x")
        self.compare_saved = False

        ui.RButton(self.rerecord.master, "Import audio", self.import_audio, width=116, height=38).pack(
            side="left", padx=(0, S(8)), before=self.rerecord)

        row = tk.Frame(self.passage.master, bg=PANEL)
        row.pack(fill="x", pady=(0, S(4)), before=self.passage)
        ui.RButton(row, "Randomize prompt", self.randomize, width=150, height=26).pack(side="left")
        self.count = self.label(row, "", 9, MUTED)
        self.count.pack(side="right")
        self.text.bind("<KeyRelease>", lambda event: self.update_count(), add="+")

        row = tk.Frame(self.pills.master, bg=PANEL)
        row.pack(fill="x", after=self.pills)
        name = self.label(row, "Intensity", 9, ui.DIM)
        name.pack(side="left")
        dead = tk.Scale(row, from_=0, to=100, orient="horizontal", showvalue=False, length=S(120),
                        bg=ui.DIM, troughcolor=FIELD, highlightthickness=0, state="disabled")
        dead.pack(side="left", padx=S(8))
        for widget in (name, dead):
            tip(widget, lambda: "None of the three engines has an intensity setting. "
                "VoxCPM2 takes an emotion, the others use your recorded emotion clips.")
        ui.RButton(row, "Tuning", self.toggle_tuning, width=80, height=26).pack(side="right")
        self.compare = ui.RButton(row, "Playing: draft", self.toggle_compare, width=170, height=26)
        self.compare.pack(side="right", padx=S(8))

        self.tuning = tk.Frame(self.pills.master, bg=PANEL)
        self.tuning_after = row
        self.label(self.tuning, "Seed", 9, MUTED).pack(side="left")
        tk.Spinbox(self.tuning, from_=1, to=9999, textvariable=self.seed, width=6, bg=FIELD, fg=TEXT,
                   buttonbackground=FIELD, relief="flat", insertbackground=TEXT).pack(side="left", padx=S(6))
        name = self.label(self.tuning, "Temperature", 9, MUTED)
        name.pack(side="left", padx=(S(10), 0))
        self.heat = tk.Scale(self.tuning, variable=self.temperature, from_=0, to=1.5, resolution=0.05,
                             orient="horizontal", length=S(130), bg=PANEL, fg=MUTED, troughcolor=FIELD,
                             highlightthickness=0)
        self.heat.pack(side="left", padx=S(6))
        for widget in (name, self.heat):
            tip(widget, lambda: "0 = the engine's own default." if backend.kind() == "qwen" else
                "Temperature is only wired up for Qwen3-TTS.")
        box = tk.OptionMenu(self.tuning, self.speed, *SPEEDS)
        box.config(bg=FIELD, fg=TEXT, relief="flat", highlightthickness=0, activebackground=FIELD,
                   activeforeground=TEXT)
        box.pack(side="right")
        tip(box, lambda: "Preview only. Changes pitch too, and Izabela is not affected.")
        self.label(self.tuning, "Preview speed", 9, MUTED).pack(side="right", padx=S(6))
        self.enable_drop()

    def toggle_tuning(self):
        if self.tuning.winfo_ismapped():
            self.tuning.pack_forget()
        else:
            self.tuning.pack(fill="x", pady=(S(6), 0), after=self.tuning_after)

    def draft(self):
        try:
            seed = int(self.seed.get())
        except ValueError:
            seed = 1
        return {"seed": seed, "temperature": self.temperature.get() or None}

    def saved_preset(self):
        return backend.load_settings().get("presets", {}).get(self.person, {})

    def load_tuning(self, preset):
        self.seed.set(str(preset.get("seed", 1)))
        self.temperature.set(preset.get("temperature") or 0)

    def toggle_compare(self):
        self.compare_saved = not self.compare_saved
        self.compare.set_text("Playing: saved preset" if self.compare_saved else "Playing: draft")

    def to_play(self):
        """(voice name, tuning) for the play button. Never changes the draft or the preset."""
        if not self.compare_saved:
            return self.current_voice_id(), self.draft()
        saved = self.saved_preset()
        return (engine.voice_id(self.person, saved.get("emotion", "neutral")),
                {"seed": saved.get("seed", 1), "temperature": saved.get("temperature")})

    def randomize(self):
        self.set_text(random.choice([p for p in PROMPTS if p != self.text.get("1.0", "end").strip()]))
        self.update_count()

    def update_count(self):
        length = len(" ".join(self.text.get("1.0", "end").split()))
        pace = backend.load_settings().get("pace", {}).get(backend.alias_for())
        guess = f"about {max(1, round(pace * length))} s to make" if pace else "time not measured yet"
        self.count.config(text=f"{length} characters \u00b7 {guess}")

    def learn_pace(self, text, took):
        if took > 0.2 and backend.state == "ready":   # a replay from memory says nothing about speed
            pace = backend.load_settings().get("pace", {})
            pace[backend.alias_for()] = took / max(20, len(text))
            backend.save_settings({"pace": pace})

    def update_studio(self):
        self.heat.config(state="normal" if backend.kind() == "qwen" else "disabled")
        self.compare.set_enabled(bool(self.saved_preset()))
        self.update_count()

    def import_audio(self, path=None):
        audio_import.ImportAudio(self, engine.ROOT, self.person, path)

    def enable_drop(self):
        """Drag a file onto the window. Needs tkinterdnd2; without it the button still works."""
        try:
            from tkinterdnd2 import DND_FILES, TkinterDnD
            TkinterDnD._require(self)
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", lambda e: self.import_audio(self.tk.splitlist(e.data)[0]))
        except Exception as problem:
            engine.log_line(f"Drag and drop is not available: {problem}")
