"""The sidebar: voice cards, search, and preset export/import."""
import json
import tkinter as tk
import zipfile
from pathlib import Path
from tkinter import filedialog

import audio_import
import backend
import engine
import ui
from ui import ACCENT, BG, FIELD, FONT, MUTED, S, TEXT

MOST_BYTES = 200_000_000


def info(clips):
    """(seconds of the everyday clip, can Qwen3-TTS use any clip well?)"""
    main = clips.get("neutral") or next(iter(clips.values()))
    low, high = engine.QWEN_REF_SECONDS
    qwen = any(low <= (engine.wav_seconds(w) or 0) <= high and w.with_suffix(".txt").exists()
               for w in main.parent.glob("*.wav"))
    return engine.wav_seconds(main) or 0, qwen


def export_preset(target, person, root=engine.ROOT):
    settings = backend.load_settings(root)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("preset.json", json.dumps(
            {"person": person, "preset": settings.get("presets", {}).get(person, {}),
             "reference": settings.get("reference", engine.DEFAULT_REFERENCE)}))
        for file in sorted((Path(root) / "voices" / person).iterdir()):
            if file.suffix in (".wav", ".txt"):
                bundle.write(file, file.name)


def import_preset(source, root=engine.ROOT):
    """Add a bundle as a new voice (never over an existing one). Returns its name."""
    with zipfile.ZipFile(source) as bundle:
        if sum(i.file_size for i in bundle.infolist()) > MOST_BYTES:
            raise ValueError("The bundle is too large.")
        data = json.loads(bundle.read("preset.json"))
        wanted = audio_import.clean(str(data["person"])) or "Imported"
        files = [n for n in bundle.namelist()
                 if n == Path(n).name and "\\" not in n and Path(n).suffix in (".wav", ".txt")]
        if not any(n.endswith(".wav") for n in files):
            raise ValueError("The bundle has no recording.")
        name, number = wanted, 2
        while (Path(root) / "voices" / name).exists():
            name, number = f"{wanted} ({number})".replace("(", "").replace(")", ""), number + 1
        folder = Path(root) / "voices" / name
        folder.mkdir(parents=True)
        for file in files:
            (folder / file).write_bytes(bundle.read(file))
    presets = backend.load_settings(root).get("presets", {})
    if isinstance(data.get("preset"), dict):
        presets[name] = data["preset"]
        backend.save_settings({"presets": presets}, root)
    return name


class Card(tk.Canvas):
    def __init__(self, parent, name, choose, make_default):
        super().__init__(parent, height=S(46), width=S(206), bg=BG, highlightthickness=0, cursor="hand2", takefocus=1)
        self.name, self.drawn = name, None
        for event in ("<Button-1>", "<Return>", "<space>"):
            self.bind(event, lambda e: choose(name))
        self.bind("<Button-3>", lambda e: make_default(name))

    def set_selected(self, selected):        # the main window calls this when a voice is picked
        if self.drawn:
            self.show(selected, *self.drawn[1:])

    def show(self, selected, default, seconds, qwen):
        state = (selected, default, seconds, qwen)
        if state == self.drawn:
            return
        self.drawn = state
        self.delete("all")
        if selected:
            ui.round_rect(self, 1, 1, S(204), S(44), S(8), fill=FIELD, outline=ACCENT)
        self.create_text(S(10), S(14), text=self.name[:24], anchor="w", fill=TEXT, font=(FONT, 10))
        tags = [f"{seconds:.0f} s"] + (["active"] if selected else []) + (["\u2605 default"] if default else [])
        tags.append("all engines" if qwen else "no Qwen clip")
        self.create_text(S(10), S(32), text=" \u00b7 ".join(tags), anchor="w", fill=MUTED, font=(FONT, 8))


class Sidebar:
    def build_sidebar(self):
        left = self.list_frame.master
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *a: self.refresh_voices())
        self.search = tk.Entry(left, textvariable=self.query, bg=FIELD, fg=TEXT, insertbackground=TEXT,
                               relief="flat", font=(FONT, 10))
        self.more = tk.Label(self.list_frame, bg=BG, fg=MUTED, font=(FONT, 8))
        row = tk.Frame(left, bg=BG)
        row.pack(side="bottom", padx=S(20), anchor="w")
        ui.RButton(row, "Export preset", self.export_clicked, width=94, height=28, bg=BG).pack(side="left")
        ui.RButton(row, "Import preset", self.import_clicked, width=94, height=28, bg=BG).pack(side="left", padx=(S(2), 0))

    def refresh_voices(self):
        voices = engine.find_voices()
        default = backend.load_settings().get("default_voice")
        self.people = list(voices)
        if self.person not in voices:
            # carry on afterwards, so cards of removed voices are cleared too
            self.select_person(default if default in voices else next(iter(voices), ""))
        if len(voices) >= 4:
            self.search.pack(fill="x", padx=S(20), pady=(0, S(8)), ipady=S(4), before=self.list_frame)
        else:
            self.search.pack_forget()
        query = self.query.get().lower() if len(voices) >= 4 else ""
        matches = [n for n in voices if query in n.lower()]
        room = max(2, (self.list_frame.master.winfo_height() - S(270)) // S(48))
        for name in list(self.rows):
            if name not in voices:
                self.rows.pop(name).destroy()
        for card in self.rows.values():
            card.pack_forget()
        self.more.pack_forget()
        for name in matches[:room]:
            card = self.rows.get(name)
            if not card:
                card = self.rows[name] = Card(self.list_frame, name, self.select_person, self.set_default)
            card.pack(fill="x", pady=1)
            card.show(name == self.person, name == default, *info(voices[name]))
        if len(matches) > room:
            self.more.config(text=f"{len(matches) - room} more: search by name")
            self.more.pack(anchor="w", padx=S(8))
        self.show_person(voices)

    def set_default(self, name):
        backend.save_settings({"default_voice": name})
        self.show_message(f"{name} is now selected when the app starts.")
        self.refresh_voices()

    def export_clicked(self):
        if not self.person:
            self.show_message("Pick a voice to export first.", True)
            return
        target = filedialog.asksaveasfilename(parent=self, initialfile=f"{self.person}.speakoff",
                                              defaultextension=".speakoff", filetypes=[("Speak-Off preset", "*.speakoff")])
        if target:
            try:
                export_preset(target, self.person)
                self.show_message("Exported. The file contains your voice, so share it with care.")
            except OSError as problem:
                self.show_message(f"Problem: could not export ({problem}).", True)

    def import_clicked(self):
        source = filedialog.askopenfilename(parent=self, filetypes=[("Speak-Off preset", "*.speakoff")])
        if source:
            try:
                name = import_preset(source)
                self.select_person(name)
                self.refresh_voices()
                self.show_message(f"Imported as {name}.")
            except (OSError, ValueError, KeyError, zipfile.BadZipFile) as problem:
                engine.log_line(f"Preset import failed: {problem}")
                self.show_message(f"Problem: could not import ({problem}).", True)
