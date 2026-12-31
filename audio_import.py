"""Import a .wav or .mp3 as a voice recording."""
import array
import io
import math
import tkinter as tk
import wave
from tkinter import filedialog

import engine
import ui
from ui import AMBER, FIELD, FONT, GREEN, MUTED, PANEL, RED, S, TEXT

RATE = 24000


def decode(path):
    """Mono 16-bit samples at 24 kHz."""
    try:
        import miniaudio          # packed into the .exe; reads MP3 and WAV
    except ImportError:
        if not str(path).lower().endswith(".wav"):
            raise RuntimeError("Reading MP3 needs:  pip install miniaudio")
        with wave.open(io.BytesIO(engine.to_24k_mono_wav(path))) as w:
            if w.getframerate() != RATE or w.getsampwidth() != 2:
                raise RuntimeError("Only 16-bit WAV works without miniaudio.")
            return array.array("h", w.readframes(w.getnframes()))
    with open(path, "rb") as file:
        return miniaudio.decode(file.read(), nchannels=1, sample_rate=RATE).samples


def strip_silence(samples):
    limit = max(150, max(map(abs, samples), default=0) // 40)
    loud = [i for i, v in enumerate(samples) if abs(v) > limit]
    if not loud:
        return samples
    return samples[max(0, loud[0] - RATE // 10):loud[-1] + RATE // 5]


def loudness(samples):
    """Average level in dB below full scale."""
    mean = sum(v * v for v in samples) / max(1, len(samples))
    return 10 * math.log10(mean / 32768 ** 2) if mean else -96.0


def normalise(samples, target=-20.0):
    peak = max(map(abs, samples), default=0)
    if not peak:
        return samples
    gain = min(10 ** ((target - loudness(samples)) / 20), 29000 / peak)    # never clips
    return array.array("h", (int(v * gain) for v in samples))


def wav_bytes(samples, rate=RATE):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    return out.getvalue()


def save(folder, emotion, audio, transcript):
    """Write the clip and its words. Anything it replaces is kept as .bak."""
    folder.mkdir(parents=True, exist_ok=True)
    names = [emotion] + (["stella"] if emotion == "neutral" else [])   # stella would win over neutral
    for name in names:
        for suffix in (".wav", ".txt"):
            old = folder / (name + suffix)
            if old.exists():
                old.replace(folder / (name + suffix + ".bak"))
    (folder / f"{emotion}.wav").write_bytes(audio)
    (folder / f"{emotion}.txt").write_text(transcript, encoding="utf-8")


def clean(name):
    return "".join(c for c in name if c.isalnum() or c in " -_").strip()


class ImportAudio(tk.Toplevel):
    def __init__(self, parent, root, person="", path=None):
        super().__init__(parent, bg=PANEL)
        self.title("Import audio")
        self.resizable(False, False)
        self.root_folder, self.samples, self.result = root, None, None

        def label(text, colour=MUTED):
            item = tk.Label(self, text=text, bg=PANEL, fg=colour, font=(FONT, 9), anchor="w",
                            justify="left", wraplength=S(460))
            item.pack(fill="x", padx=S(20), pady=(S(8), 0))
            return item

        def entry(value):
            item = tk.Entry(self, bg=FIELD, fg=TEXT, insertbackground=TEXT, relief="flat", font=(FONT, 10))
            item.insert(0, value)
            item.pack(fill="x", padx=S(20), ipady=S(4))
            return item

        ui.RButton(self, "Choose .wav or .mp3", self.choose, width=190).pack(anchor="w", padx=S(20), pady=(S(14), 0))
        self.wave = ui.Waveform(self)
        self.wave.pack(fill="x", padx=S(20), pady=(S(8), 0))
        self.level = label("No file yet.")
        self.strip, self.even = tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        self.cut = [tk.DoubleVar(), tk.DoubleVar()]
        for text, var in (("Remove silence at both ends", self.strip), ("Even out loudness", self.even)):
            tk.Checkbutton(self, text=text, variable=var, command=self.process, bg=PANEL, fg=TEXT,
                           selectcolor=FIELD, activebackground=PANEL, activeforeground=TEXT).pack(anchor="w", padx=S(16))
        for text, var in zip(("Trim from start (s)", "Trim from end (s)"), self.cut):
            tk.Scale(self, label=text, variable=var, from_=0, to=20, resolution=0.1, orient="horizontal",
                     command=lambda _: self.process(), bg=PANEL, fg=MUTED, troughcolor=FIELD,
                     highlightthickness=0).pack(fill="x", padx=S(20))
        label("Voice name")
        self.name = entry(person)
        label("Emotion (neutral is the everyday voice)")
        self.emotion = entry("neutral")
        label("Transcript: type exactly what is said in the trimmed clip")
        self.words = tk.Text(self, height=3, width=56, wrap="word", bg=FIELD, fg=TEXT,
                             insertbackground=TEXT, relief="flat", font=(FONT, 10))
        self.words.pack(fill="x", padx=S(20))
        self.note = label("")
        row = tk.Frame(self, bg=PANEL)
        row.pack(fill="x", padx=S(20), pady=S(12))
        ui.RButton(row, "Save voice", self.save, width=120, style="primary").pack(side="right")
        ui.RButton(row, "Preview", self.preview, width=90).pack(side="right", padx=S(8))
        self.protocol("WM_DELETE_WINDOW", self.close)
        ui.dark_title_bar(self)
        if path:
            self.load(path)

    def choose(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Audio", "*.wav *.mp3")])
        if path:
            self.load(path)

    def load(self, path):
        try:
            self.samples = decode(path)
        except Exception as problem:     # many kinds of bad file
            engine.log_line(f"Import failed: {problem}")
            self.note.config(text=f"Could not read that file: {problem}", fg=RED)
            return
        self.note.config(text="")
        self.process()

    def process(self):
        if self.samples is None:
            return
        data = strip_silence(self.samples) if self.strip.get() else self.samples
        start, end = (int(v.get() * RATE) for v in self.cut)
        data = data[start:max(start, len(data) - end)]
        before = loudness(data)
        if self.even.get():
            data = normalise(data)
        self.result = data
        seconds, after = len(data) / RATE, loudness(data)
        self.wave.set_peaks(ui.wave_peaks(wav_bytes(data)) if data else [])
        hint = "" if 4 <= seconds <= 12 else "  Qwen3 works best with 4 to 12 s."
        self.level.config(text=f"{seconds:.1f} s. Loudness {before:.0f} dB, will save at {after:.0f} dB.{hint}",
                          fg=GREEN if -24 <= after <= -16 and not hint else AMBER)

    def preview(self):
        if self.result:
            import threading
            import winsound
            threading.Thread(target=winsound.PlaySound, args=(wav_bytes(self.result), winsound.SND_MEMORY),
                             daemon=True).start()

    def save(self):
        name, emotion = clean(self.name.get()), clean(self.emotion.get()).lower() or "neutral"
        words = " ".join(self.words.get("1.0", "end").split())
        if not (self.result and name and words):
            self.note.config(text="Choose a file, then fill in the voice name and transcript.", fg=AMBER)
            return
        try:
            save(self.root_folder / "voices" / name, emotion, wav_bytes(self.result), words)
        except OSError as problem:
            self.note.config(text=f"Could not save: {problem}", fg=RED)
            return
        self.close()

    def close(self):
        try:
            import winsound
            winsound.PlaySound(None, 0)
        except ImportError:
            pass
        self.destroy()
