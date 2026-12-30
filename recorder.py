"""Voice recorder: shows a line, records you reading it, and saves it.

Windows only. Double-click record.bat to start it.
"""
import array
import ctypes          # lets Python use features built into Windows
import json            # reads the script file
import sys             # lets a .bat file name a different script
import time            # times the recording and playback
import tkinter as tk   # draws the window
import wave            # reads .wav sound files
import winsound        # plays .wav sound files

import engine          # for the log file
import paths
import ui              # the same dark widgets as the main window
from ui import AMBER, FIELD, FONT, GREEN, GREEN_BG, LINE, MUTED, PANEL, RED, RED_BG, S, TEXT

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
        try:   # sharp text on high-resolution screens
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
        super().__init__()
        ui.set_scale(self.winfo_fpixels("1i") / 96)
        self.lines = lines
        self.names = clip_names(lines)
        self.number = 0           # which line we are on (the first is 0)
        self.recording = False
        self.started = 0.0        # when recording or playback began
        self.playing = False
        self.clip = None          # (path, time saved) of the recording being shown
        self.seconds = 0.0        # its length

        self.title("Voice Recorder")
        self.configure(bg=PANEL)
        self.resizable(False, False)
        self.build()
        self.show()
        self.who.focus_set()
        self.protocol("WM_DELETE_WINDOW", self.close)
        ui.dark_title_bar(self)
        self.tick()

    def label(self, parent, text="", size=10, colour=TEXT, bold=False, bg=PANEL, **options):
        return tk.Label(parent, text=text, bg=bg, fg=colour,
                        font=(FONT, size, "bold" if bold else "normal"), **options)

    def build(self):
        header = tk.Frame(self, bg=PANEL)
        header.pack(fill="x", padx=S(20), pady=S(12))
        self.label(header, "Record your voice", 12, bold=True).pack(side="left")
        self.badge = ui.Badge(header)
        self.badge.pack(side="right")
        tk.Frame(self, bg=LINE, height=1, width=S(640)).pack(fill="x")

        pad = tk.Frame(self, bg=PANEL)
        pad.pack(fill="both", expand=True, padx=S(24), pady=S(18))

        self.label(pad, "Your name", 9, MUTED).pack(anchor="w", pady=(0, S(4)))
        self.who = tk.Entry(pad, width=30, bg=FIELD, fg=TEXT, insertbackground=TEXT,
                            disabledbackground=PANEL, disabledforeground=MUTED, relief="flat",
                            highlightthickness=1, highlightbackground="#3c3c3c",
                            highlightcolor=ui.ACCENT, font=(FONT, 11))
        self.who.pack(anchor="w", ipady=S(5), ipadx=S(8))
        self.who.bind("<KeyRelease>", lambda event: self.typed())

        self.heading = self.label(pad, size=15, bold=True)
        self.heading.pack(anchor="w", pady=(S(16), 0))
        self.direction = self.label(pad, size=9, colour=MUTED, justify="left", wraplength=S(590))
        self.direction.pack(anchor="w")

        box = tk.Frame(pad, bg=FIELD, highlightthickness=1, highlightbackground="#3c3c3c")
        box.pack(fill="x", pady=(S(10), 0))
        self.text = tk.Text(box, width=1, height=8, wrap="word", bg=FIELD, fg=TEXT, relief="flat",
                            highlightthickness=0, font=(FONT, 13), padx=S(14), pady=S(12),
                            spacing2=S(4), cursor="arrow", takefocus=0)
        self.text.pack(fill="x")

        player = tk.Frame(pad, bg=FIELD)
        player.pack(fill="x", pady=(S(14), 0))
        inner = tk.Frame(player, bg=FIELD)
        inner.pack(fill="x", padx=S(14), pady=S(12))
        self.play = ui.PlayButton(inner, self.play_clicked)
        self.play.pack(side="left")
        self.play.config(takefocus=1)
        self.play.bind("<space>", lambda event: self.play_clicked())
        self.length = self.label(inner, size=9, colour=MUTED, bg=FIELD, width=7, anchor="e")
        self.length.pack(side="right")
        self.wave = ui.Waveform(inner)
        self.wave.pack(side="left", fill="x", expand=True, padx=S(14))

        self.message = self.label(pad, size=9, colour=MUTED, anchor="w", justify="left",
                                  wraplength=S(590), height=2)
        self.message.pack(fill="x", pady=(S(8), 0))

        actions = tk.Frame(pad, bg=PANEL)
        actions.pack(fill="x", pady=(S(4), 0))
        self.back = ui.RButton(actions, "Back", lambda: self.move(-1), width=90, height=38)
        self.next = ui.RButton(actions, "Next", lambda: self.move(1), width=90, height=38)
        if len(self.lines) > 1:       # with one passage there is nowhere to go
            self.back.pack(side="left", padx=(0, S(8)))
            self.next.pack(side="left")
        self.record = ui.RButton(actions, "Record", self.toggle, width=130, height=38, style="primary")
        self.record.pack(side="right")

    def say(self, message, colour=MUTED):
        self.message.config(text=message, fg=colour)

    def clip_path(self):
        """Where this line gets saved, or None if no name has been typed."""
        name = "".join(c for c in self.who.get() if c.isalnum() or c in " -_").strip()
        if not name:
            return None
        return FOLDER / "voices" / name / f"{self.names[self.number]}.wav"

    def show(self):
        """Update the window to match the current line."""
        line = self.lines[self.number]
        title = line["emotion"].capitalize()
        if len(self.lines) > 1:
            title = f"{self.number + 1} of {len(self.lines)}: {title}"
        self.heading.config(text=title)
        self.direction.config(text=line["direction"])
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", line["text"])
        self.text.config(state="disabled")
        self.load_clip()

    def load_clip(self):
        """Show the saved recording for this name and line, if there is one."""
        path = self.clip_path()
        try:
            key = (path, path.stat().st_mtime_ns) if path else None
        except OSError:
            key = None
        if key != self.clip:
            self.stop_play()
            self.clip, self.seconds, peaks = key, 0.0, []
            if key:
                try:
                    with wave.open(str(path)) as sound:
                        self.seconds = sound.getnframes() / sound.getframerate()
                    peaks = ui.wave_peaks(path.read_bytes())
                except (OSError, EOFError, wave.Error, ZeroDivisionError):
                    pass
            self.wave.set_peaks(peaks)
            self.length.config(text=f"{self.seconds:.1f} s" if self.seconds else "")
        if not self.recording:
            if self.clip:
                self.badge.set("Recorded", GREEN, GREEN_BG)
            else:
                self.badge.set("Not recorded yet", MUTED, FIELD)

    def typed(self):
        self.say("")
        self.load_clip()

    def move(self, step):
        self.number = (self.number + step) % len(self.lines)   # wraps around
        self.say("")
        self.show()

    def toggle(self):
        """The Record button: starts recording, or stops and saves."""
        path = self.clip_path()
        if path is None:
            self.say("Type your name first.", AMBER)
            self.who.focus_set()
            return
        try:
            if not self.recording:
                self.start()
            else:
                self.stop(path)
        except (RuntimeError, OSError, EOFError, wave.Error) as problem:
            try:
                mci("close all")
            except RuntimeError:
                pass
            self.set_recording(False)
            self.say(str(problem), RED)
            engine.log_line(f"Recording failed: {problem}")

    def start(self):
        self.stop_play()
        winsound.PlaySound(None, 0)   # stop any playback first
        mci("open new type waveaudio alias mic")
        # One channel, 16-bit, 44100 samples a second
        mci("set mic bitspersample 16 channels 1 samplespersec 44100 "
            "bytespersec 88200 alignment 2")
        mci("record mic")
        self.started = time.time()
        self.set_recording(True)
        self.say("Read the passage aloud, then press Stop.")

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
            self.say("Very quiet. Check your microphone and record again.", AMBER)
        elif loud > 0.98:
            self.say("Too loud. Move back a little and record again.", AMBER)
        else:
            self.say("Saved. Press play to check it.", GREEN)

    def set_recording(self, on):
        """Lock the other controls while recording."""
        self.recording = on
        self.record.set_text("Stop" if on else "Record")
        self.back.set_enabled(not on)
        self.next.set_enabled(not on)
        self.who.config(state="disabled" if on else "normal")
        self.show()

    def play_clicked(self):
        if self.playing:
            self.stop_play()
            return
        path = self.clip_path()
        if self.recording or not self.clip or not path:
            return
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        self.playing, self.started = True, time.time()
        self.play.set_mode("stop")

    def stop_play(self):
        if self.playing:
            winsound.PlaySound(None, 0)
            self.playing = False
            self.play.set_mode("play")
            self.wave.set_progress(0.0)

    def tick(self):
        """Ten times a second: the recording timer and the playback position."""
        if self.recording:
            minutes, seconds = divmod(int(time.time() - self.started), 60)
            self.badge.set(f"Recording {minutes}:{seconds:02d}", RED, RED_BG)
        elif self.playing:
            done = (time.time() - self.started) / self.seconds if self.seconds else 1.0
            if done >= 1.0:
                self.playing = False
                self.play.set_mode("play")
                self.wave.set_progress(0.0)
            else:
                self.wave.set_progress(done)
        self.after(100, self.tick)

    def close(self):
        self.stop_play()
        if self.recording:        # let go of the microphone; the unfinished take is dropped
            try:
                mci("close all")
            except RuntimeError:
                pass
        self.destroy()


def main(args=None):
    """Open the recorder. Used by record.bat and by 'SpeakOff.exe --record'."""
    args = sys.argv[1:] if args is None else args
    name = args[0] if args else "recording_script.json"
    path = FOLDER / name
    if not path.exists():
        path = paths.bundled(name)    # the copy packed inside the .exe
    Recorder(json.loads(path.read_text(encoding="utf-8"))).mainloop()


if __name__ == "__main__":
    main()
