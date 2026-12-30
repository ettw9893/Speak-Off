"""Hands-free recorder for training data.

Shows 3 sentences at a time. Press Space once, then just talk:
it beeps, listens, stops by itself when you finish, saves the clip with
its text, and moves to the next screen.

Reads sentences from harvard*.txt and casual.txt (one sentence per line).
Skips screens you already recorded, so you can stop and continue any time.
Windows only. Double-click auto_record.bat to start it.
"""
import queue
import re
import time
import wave
from pathlib import Path

import numpy as np

FOLDER = Path(__file__).resolve().parent

RATE = 44100            # samples per second (same as recorder.py)
BLOCK = 1024            # about 23 ms of sound at a time
GROUP = 3               # sentences per screen
GOAL_MIN = 10           # minutes to aim for

CALIBRATE_S = 1.0       # listen to the room first
READY_S = 1.0           # pause before each beep
WAIT_LIMIT_S = 20       # give up if you say nothing for this long
SILENCE_END_S = 1.6     # this much quiet = you are done
MAX_TAKE_S = 45         # a screen should never take this long
PRE_ROLL_S = 0.3        # keep a little quiet before the first word
POST_ROLL_S = 0.4       # ...and after the last word
MIN_SPEECH_S = 1.5
CHARS_PER_SECOND = 15   # average speaking speed, used to catch cut-off takes
REVIEW_S = 1.4          # time you have to press R after a save
RETRY_S = 2.5           # pause before an automatic retry


# ---------- sentences ----------

def clean_lines(text):
    """Turn a pasted text file into a list of sentences."""
    out = []
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        line = re.sub(r"^\d+\s*[.)]\s*", "", line)      # "3. The sentence"
        if not line or not re.search(r"[A-Za-z]", line):
            continue
        if re.match(r"(?i)^list\s*\d+", line):          # "List 12"
            continue
        if line not in out:
            out.append(line)
    return out


def build_screens(folder):
    """Group sentences into screens of GROUP. Returns [(stem, text), ...]."""
    files = sorted(folder.glob("harvard*.txt"))
    casual = folder / "casual.txt"
    if casual.exists():
        files.append(casual)
    screens, seen = [], set()
    for path in files:
        lines = [l for l in clean_lines(path.read_text(encoding="utf-8", errors="ignore"))
                 if l not in seen]
        seen.update(lines)
        for i in range(0, len(lines), GROUP):
            chunk = lines[i:i + GROUP]
            screens.append((path.stem, " ".join(chunk), chunk))
    return screens


# ---------- listening ----------

def rms(block):
    x = block.astype(np.float32) / 32768.0
    return float(np.sqrt(np.mean(x * x)))


class Take:
    """Listens one block at a time. Knows when you started and when you finished."""

    def __init__(self, start_level):
        self.start_level = start_level
        self.end_level = start_level * 0.6
        self.blocks = []
        self.speech_start = None
        self.last_loud = None
        self.loud_run = 0
        self.state = "waiting"          # waiting, speaking, done, timeout, toolong

    def seconds(self, n_blocks):
        return n_blocks * BLOCK / RATE

    def feed(self, block):
        level = rms(block)
        i = len(self.blocks)
        self.blocks.append(block)
        if self.speech_start is None:
            # Two loud blocks in a row = speech (one is probably a click)
            self.loud_run = self.loud_run + 1 if level >= self.start_level else 0
            if self.loud_run >= 2:
                self.speech_start = i - 1
                self.last_loud = i
                self.state = "speaking"
            elif self.seconds(len(self.blocks)) > WAIT_LIMIT_S:
                self.state = "timeout"
            return self.state, level
        if level >= self.end_level:
            self.last_loud = i
        if self.seconds(i - self.last_loud) >= SILENCE_END_S:
            self.state = "done"
        elif self.seconds(i - self.speech_start) > MAX_TAKE_S:
            self.state = "toolong"
        return self.state, level

    def speech_seconds(self):
        return self.seconds(self.last_loud - self.speech_start + 1)

    def audio(self):
        pre = int(PRE_ROLL_S * RATE / BLOCK) + 1
        post = int(POST_ROLL_S * RATE / BLOCK) + 1
        a = max(0, self.speech_start - pre)
        b = min(len(self.blocks), self.last_loud + 1 + post)
        return np.concatenate(self.blocks[a:b])


def check_take(take, text):
    """Returns (ok, message). Catches cut-off, silent and clipped takes."""
    audio = take.audio()
    peak = float(np.abs(audio.astype(np.int32)).max()) / 32768.0
    expected = len(text) / CHARS_PER_SECOND
    if take.speech_seconds() < MIN_SPEECH_S:
        return False, "That was very short. Let's do this screen again."
    if take.speech_seconds() < expected * 0.5:
        return False, "That stopped early. Read the whole screen. Trying again."
    if peak > 0.98:
        return False, "Too loud. Move back a little. Trying again."
    if peak < 0.05:
        return False, "Too quiet. Move closer to the mic. Trying again."
    return True, ""


def write_wav(path, audio):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(audio.astype(np.int16).tobytes())


def wav_seconds(path):
    try:
        with wave.open(str(path)) as f:
            return f.getnframes() / f.getframerate()
    except (wave.Error, OSError, EOFError):
        return 0.0


def done_texts(voice_dir):
    """Texts already recorded, and total seconds recorded so far."""
    texts, total = set(), 0.0
    if voice_dir.exists():
        for wav in voice_dir.glob("*.wav"):
            txt = wav.with_suffix(".txt")
            if txt.exists():
                texts.add(txt.read_text(encoding="utf-8").strip())
                total += wav_seconds(wav)
    return texts, total


def next_path(voice_dir, stem):
    n = 1
    while (voice_dir / f"{stem}_{n:03d}.wav").exists():
        n += 1
    return voice_dir / f"{stem}_{n:03d}.wav"


def safe_name(raw):
    return "".join(c for c in raw if c.isalnum() or c in " -_").strip()


# ---------- window ----------

def main():
    import tkinter as tk
    import sounddevice as sd

    screens = build_screens(FOLDER)
    if not screens:
        import tkinter.messagebox as mb
        mb.showerror("No sentences",
                     "Put harvard.txt (one sentence per line) next to this program.")
        return

    try:
        import winsound
    except ImportError:
        winsound = None

    class App(tk.Tk):
        def __init__(self):
            super().__init__()
            self.title("Auto Recorder")
            self.configure(padx=24, pady=20)
            self.q = queue.Queue()
            self.stream = None
            self.mode = "idle"      # idle calibrating ready listening review paused finished
            self.todo = []
            self.pos = 0
            self.total_s = 0.0
            self.noise = []
            self.start_level = 0.02
            self.take = None
            self.level = 0.0
            self.timer = 0.0
            self.last_saved = None  # (wav, txt, seconds)
            self.voice_dir = None

            last = FOLDER / "voices" / "last_name.txt"
            default = last.read_text(encoding="utf-8").strip() if last.exists() else ""
            tk.Label(self, text="Your name (same as before):").pack(anchor="w")
            self.who = tk.Entry(self, width=30)
            self.who.insert(0, default)
            self.who.pack(anchor="w")

            self.heading = tk.Label(self, font=("Segoe UI", 12, "bold"))
            self.heading.pack(anchor="w", pady=(14, 0))
            self.text = tk.Label(self, font=("Segoe UI", 17), wraplength=640,
                                 justify="left", width=52, height=7, anchor="nw")
            self.text.pack(pady=8)
            self.meter = tk.Canvas(self, width=640, height=16, bg="#eeeeee",
                                   highlightthickness=0)
            self.meter.pack()
            self.status = tk.Label(self, font=("Segoe UI", 13), wraplength=640)
            self.status.pack(pady=(10, 4))

            row = tk.Frame(self)
            row.pack()
            self.go = tk.Button(row, text="Start / Pause  (Space)", width=22,
                                command=self.toggle, takefocus=0)
            self.go.pack(side="left", padx=4)
            tk.Button(row, text="Redo  (R)", width=12, command=self.redo,
                      takefocus=0).pack(side="left", padx=4)

            self.bind("<space>", self.on_space)
            self.who.bind("<Return>", lambda e: self.toggle())
            self.bind("r", self.on_redo_key)
            self.bind("R", self.on_redo_key)
            self.protocol("WM_DELETE_WINDOW", self.close)
            self.set_status("Type your name, then press Space and start talking when it beeps.")
            self.heading.config(text=f"{len(screens)} screens available")
            self.after(25, self.poll)

        # --- helpers ---
        def set_status(self, msg, color="#222222"):
            self.status.config(text=msg, fg=color)

        def minutes(self):
            return self.total_s / 60

        def show_screen(self):
            _, text, lines = self.todo[self.pos]
            self.text.config(text="\n\n".join(lines))
            self.heading.config(
                text=f"Screen {self.pos + 1} of {len(self.todo)}   |   "
                     f"{self.minutes():.1f} of {GOAL_MIN} minutes recorded")

        def draw_meter(self):
            self.meter.delete("all")
            width = min(1.0, self.level * 8) * 640
            self.meter.create_rectangle(0, 0, width, 16, fill="#3a9d5d", width=0)
            mark = min(1.0, self.start_level * 8) * 640
            self.meter.create_line(mark, 0, mark, 16, fill="#aa3333")

        # --- controls ---
        def on_space(self, event):
            # While typing the name, Space is just a space.
            if self.mode == "idle" and self.focus_get() is self.who:
                return None
            self.toggle()
            return "break"

        def on_redo_key(self, event):
            if self.mode == "idle":
                return None          # typing the name
            self.redo()
            return "break"

        def toggle(self):
            if self.mode == "calibrating":
                return
            if self.mode == "idle":
                self.begin()
            elif self.mode == "paused":
                self.ready()
            elif self.mode == "finished":
                return
            else:
                self.mode = "paused"
                self.take = None
                self.set_status("Paused. Press Space to continue.")

        def begin(self):
            name = safe_name(self.who.get())
            if not name:
                self.set_status("Type your name first.", "#aa3333")
                return
            self.voice_dir = FOLDER / "voices" / name
            self.voice_dir.mkdir(parents=True, exist_ok=True)
            (FOLDER / "voices" / "last_name.txt").write_text(name, encoding="utf-8")
            texts, self.total_s = done_texts(self.voice_dir)
            self.todo = [s for s in screens if s[1] not in texts]
            if not self.todo:
                self.finish()
                return
            self.pos = 0
            try:
                self.stream = sd.InputStream(
                    samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK,
                    callback=lambda data, frames, t, status: self.q.put(data[:, 0].copy()))
                self.stream.start()
            except Exception as problem:
                self.set_status(f"Can't open the microphone: {problem}", "#aa3333")
                return
            self.who.config(state="disabled")
            self.focus_set()
            self.noise = []
            self.mode = "calibrating"
            self.show_screen()
            self.set_status("Stay quiet for a second while I listen to the room...")

        def ready(self):
            self.mode = "ready"
            self.timer = time.monotonic() + READY_S
            self.take = None
            self.show_screen()
            self.set_status("Get ready...")

        def redo(self):
            if self.mode == "review" and self.last_saved:
                wav, txt, secs = self.last_saved
                for p in (wav, txt):
                    p.unlink(missing_ok=True)
                self.total_s -= secs
                self.last_saved = None
                self.set_status("Okay, doing that screen again.")
                self.ready()
            elif self.mode in ("listening", "ready"):
                self.set_status("Okay, starting this screen again.")
                self.ready()

        def finish(self):
            self.mode = "finished"
            self.text.config(text="All screens are recorded. Nice work!")
            self.set_status(f"{self.minutes():.1f} minutes recorded. Close this window. "
                            "Next (only for training): py training\\make_manifest.py \"YourName\"", "#2a7a3f")

        def close(self):
            if self.stream:
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception:
                    pass
            self.destroy()

        # --- the loop ---
        def poll(self):
            try:
                while True:
                    self.on_block(self.q.get_nowait())
            except queue.Empty:
                pass
            self.tick()
            self.draw_meter()
            self.after(25, self.poll)

        def on_block(self, block):
            self.level = max(rms(block), self.level * 0.8)
            if self.mode == "calibrating":
                self.noise.append(rms(block))
                if len(self.noise) * BLOCK / RATE >= CALIBRATE_S:
                    floor = float(np.median(self.noise))
                    self.start_level = max(0.015, floor * 4)
                    self.ready()
                    if max(self.noise) < 0.0003:
                        self.set_status(
                            "I hear nothing from the microphone. Check Windows Settings > "
                            "System > Sound > Input. Trying anyway...", "#aa3333")
            elif self.mode == "listening" and self.take:
                state, _ = self.take.feed(block)
                if state == "speaking":
                    self.set_status("Listening...  (stops by itself when you finish)")
                elif state in ("done", "timeout", "toolong"):
                    self.finish_take(state)

        def tick(self):
            now = time.monotonic()
            if self.mode == "ready" and now >= self.timer:
                if winsound:
                    try:
                        winsound.Beep(880, 120)
                    except Exception:
                        pass
                while not self.q.empty():
                    self.q.get_nowait()
                self.take = Take(self.start_level)
                self.mode = "listening"
                self.set_status("Go ahead and read the screen.", "#2a7a3f")
            elif self.mode == "review" and now >= self.timer:
                self.pos += 1
                if self.pos >= len(self.todo):
                    self.finish()
                else:
                    self.ready()

        def finish_take(self, state):
            take, self.take = self.take, None
            _, text, lines = self.todo[self.pos]
            if state != "done":
                self.retry("I didn't catch a full take. Trying this screen again.")
                return
            ok, msg = check_take(take, text)
            if not ok:
                self.retry(msg)
                return
            audio = take.audio()
            wav = next_path(self.voice_dir, self.todo[self.pos][0])
            txt = wav.with_suffix(".txt")
            write_wav(wav, audio)
            txt.write_text(text, encoding="utf-8")
            secs = len(audio) / RATE
            self.total_s += secs
            self.last_saved = (wav, txt, secs)
            self.mode = "review"
            self.timer = time.monotonic() + REVIEW_S
            self.show_screen()
            self.set_status("Saved. (Press R if you made a mistake.)", "#2a7a3f")

        def retry(self, msg):
            self.mode = "ready"
            self.timer = time.monotonic() + RETRY_S
            self.set_status(msg, "#aa3333")

    App().mainloop()


if __name__ == "__main__":
    main()
