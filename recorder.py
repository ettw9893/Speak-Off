"""Voice recorder: shows a line, records you reading it, and saves it.

Windows only. Double-click record.bat to start it.
"""
import array
import ctypes          # lets Python use features built into Windows
import json            # reads the script file
import sys             # lets a .bat file name a different script
import tkinter as tk   # draws the window
import wave            # reads .wav sound files
import winsound        # plays .wav sound files
from pathlib import Path

import paths

FOLDER = paths.APP_DIR   # the folder the program is in (next to the .exe when built)


def clip_names(lines):
    """Name each recording after its emotion: happy, happy_2, happy_3 ..."""
    names, count = [], {}
    for line in lines:
        emotion = line["emotion"]
        count[emotion] = count.get(emotion, 0) + 1
        names.append(emotion if count[emotion] == 1 else f"{emotion}_{count[emotion]}")
    return names


def loudest_point(path):
    """How loud the loudest moment is, from 0 (silent) to 1 (maximum)."""
    with wave.open(str(path)) as sound:
        samples = array.array("h", sound.readframes(sound.getnframes()))
    return max((abs(s) for s in samples), default=0) / 32768


def mci(command):
    """Send one instruction to the Windows sound system."""
    error = ctypes.windll.winmm.mciSendStringW(command, None, 0, None)
    if error:
        raise RuntimeError(f"Windows sound error {error}. Is a microphone connected?")


class Recorder(tk.Tk):
    def __init__(self, lines):
        super().__init__()
        self.lines = lines
        self.names = clip_names(lines)
        self.number = 0           # which line we are on (the first is 0)
        self.recording = False

        self.title("Voice Recorder")
        self.configure(padx=24, pady=20)

        tk.Label(self, text="Your name:").pack(anchor="w")
        self.who = tk.Entry(self, width=30)
        self.who.pack(anchor="w")
        self.who.bind("<KeyRelease>", lambda event: self.show())

        self.heading = tk.Label(self, font=("Segoe UI", 13, "bold"))
        self.heading.pack(anchor="w", pady=(16, 0))
        self.direction = tk.Label(self, fg="#666666")
        self.direction.pack(anchor="w")
        self.text = tk.Label(self, font=("Segoe UI", 14), wraplength=520,
                             justify="left", width=48, height=9, anchor="w")
        self.text.pack(pady=8)

        buttons = tk.Frame(self)
        buttons.pack()
        self.back = self.button(buttons, "Back", lambda: self.move(-1))
        self.record = self.button(buttons, "Record", self.toggle)
        self.play = self.button(buttons, "Play", self.play_clip)
        self.next = self.button(buttons, "Next", lambda: self.move(1))

        self.message = tk.Label(self, wraplength=520)
        self.message.pack(pady=(12, 0))
        self.show()

    def button(self, parent, label, action):
        b = tk.Button(parent, text=label, width=10, command=action)
        b.pack(side="left", padx=4)
        return b

    def clip_path(self):
        """Where this line gets saved, or None if no name has been typed."""
        name = "".join(c for c in self.who.get() if c.isalnum() or c in " -_").strip()
        if not name:
            return None
        return FOLDER / "voices" / name / f"{self.names[self.number]}.wav"

    def show(self):
        """Update the window to match the current line."""
        line = self.lines[self.number]
        path = self.clip_path()
        self.heading.config(
            text=f"{self.number + 1} of {len(self.lines)}: {line['emotion']}")
        self.direction.config(text=line["direction"])
        self.text.config(text=line["text"])
        self.play.config(state="normal" if path and path.exists() else "disabled")

    def move(self, step):
        self.number = (self.number + step) % len(self.lines)   # wraps around
        self.message.config(text="")
        self.show()

    def toggle(self):
        """The Record button: starts recording, or stops and saves."""
        path = self.clip_path()
        if path is None:
            self.message.config(text="Type your name first.")
            return
        try:
            if not self.recording:
                self.start()
            else:
                self.stop(path)
        except (RuntimeError, OSError) as problem:
            mci("close all")
            self.set_recording(False)
            self.message.config(text=str(problem))

    def start(self):
        winsound.PlaySound(None, 0)   # stop any playback first
        mci("open new type waveaudio alias mic")
        # One channel, 16-bit, 44100 samples a second
        mci("set mic bitspersample 16 channels 1 samplespersec 44100 "
            "bytespersec 88200 alignment 2")
        mci("record mic")
        self.set_recording(True)
        self.message.config(text="Recording... press Stop when you finish.")

    def stop(self, path):
        mci("stop mic")
        path.parent.mkdir(parents=True, exist_ok=True)
        mci(f'save mic "{path}"')
        mci("close mic")
        # Save the words next to the sound. Training needs both.
        path.with_suffix(".txt").write_text(
            self.lines[self.number]["text"], encoding="utf-8")
        self.set_recording(False)

        loud = loudest_point(path)
        if loud < 0.05:
            self.message.config(text="Very quiet. Check your microphone and try again.")
        elif loud > 0.98:
            self.message.config(text="Too loud. Move back a little and try again.")
        else:
            self.message.config(text="Saved. Press Play to check it.")

    def set_recording(self, on):
        """Lock the other controls while recording."""
        self.recording = on
        self.record.config(text="Stop" if on else "Record")
        for control in (self.back, self.next, self.who):
            control.config(state="disabled" if on else "normal")
        self.show()
        if on:
            self.play.config(state="disabled")

    def play_clip(self):
        winsound.PlaySound(str(self.clip_path()),
                           winsound.SND_FILENAME | winsound.SND_ASYNC)


def main(args=None):
    """Open the recorder. Used by record.bat and by 'MyVoiceEngine.exe --record'."""
    args = sys.argv[1:] if args is None else args
    name = args[0] if args else "recording_script.json"
    path = FOLDER / name
    if not path.exists():
        path = paths.bundled(name)    # the copy packed inside the .exe
    Recorder(json.loads(path.read_text(encoding="utf-8"))).mainloop()


if __name__ == "__main__":
    main()
