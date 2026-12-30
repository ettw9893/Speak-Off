"""Plays the generated voice with pause and seek, using Windows' built-in media commands (MCI).

Call everything from the window's own thread: MCI ties an open sound to the thread that opened it.
"""
import ctypes
import os
import tempfile

ALIAS = "speakoff_player"


def mci(command):
    answer = ctypes.create_unicode_buffer(128)
    error = ctypes.windll.winmm.mciSendStringW(command, answer, 128, None)
    if error:
        text = ctypes.create_unicode_buffer(128)
        ctypes.windll.winmm.mciGetErrorStringW(error, text, 128)
        raise RuntimeError(text.value or f"Sound error {error}")
    return answer.value


class Player:
    def __init__(self, send=mci):
        self.send = send
        self.path = os.path.join(tempfile.gettempdir(), f"speakoff_{os.getpid()}.wav")
        self.audio, self.length, self.at, self.playing = None, 0, 0, False     # times in ms

    def load(self, audio):
        """Open a .wav held in memory. The same audio again keeps its position."""
        if audio == self.audio:
            return
        self.unload()
        with open(self.path, "wb") as file:
            file.write(audio)
        self.send(f'open "{self.path}" type waveaudio alias {ALIAS}')
        self.audio = audio
        self.send(f"set {ALIAS} time format milliseconds")
        self.length = int(self.send(f"status {ALIAS} length"))

    def play(self):
        if self.at >= self.length - 20:           # at the end: start over
            self.at = 0
        self.send(f"play {ALIAS} from {self.at}")
        self.playing = True

    def pause(self):
        """Silence now, and remember the place."""
        if self.playing:
            self.at = int(self.send(f"status {ALIAS} position"))
            self.send(f"stop {ALIAS}")
            self.playing = False

    def seek(self, fraction):
        resume = self.playing
        self.pause()
        self.at = int(min(1.0, max(0.0, fraction)) * self.length)
        if resume and self.at < self.length - 20:
            self.play()

    def fraction(self):
        """Where we are (0 to 1). Also notices when the sound has ended."""
        if self.playing:
            self.at = int(self.send(f"status {ALIAS} position"))
            if self.send(f"status {ALIAS} mode") != "playing":
                self.playing, self.at = False, 0
        return self.at / self.length if self.length else 0.0

    def unload(self):
        if self.audio is not None:
            try:
                self.send(f"close {ALIAS}")
            finally:
                self.audio, self.length, self.at, self.playing = None, 0, 0, False
        try:
            os.remove(self.path)
        except OSError:
            pass
