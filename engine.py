"""Voice engine: finds the recorded voices and turns text into speech.

Needs only standard Python. It runs the same llama-tts.exe command that
test_voice.bat uses.
"""
import base64
import io
import struct
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

import backend

ROOT = Path(__file__).resolve().parent
TTS_EXE = "llama-tts.exe"
TIMEOUT = 180   # seconds to wait for one message before giving up

# Used when an emotion has no recording: the neutral recording is used
# and the emotion is spoken as a direction (test 3 in test_voice.bat).
DIRECTIONS = {
    "neutral": "",
    "happy": "(happy, cheerful)",
    "excited": "(excited, energetic)",
    "sad": "(sad, soft)",
    "angry": "(angry, firm)",
}

SEED = 1                    # same seed = same take for the same text
RETRIES = 3                 # re-render a runaway take up to this many times
SEC_PER_WORD = (0.12, 0.8)  # a take outside this is a runaway or a cut-off
MAX_REFERENCE_S = 30        # the model only uses the first 30 seconds of a recording

_one_at_a_time = threading.Lock()   # the graphics card does one message at a time
LOG_FILE = ROOT / "voice_engine.log"


def log_line(message):
    """Add a line to voice_engine.log (so a failure can be read afterwards)."""
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
            LOG_FILE.unlink()
        with open(LOG_FILE, "a", encoding="utf-8") as file:
            file.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + message + "\n")
    except OSError:
        pass


NEUTRAL_NAMES = ("neutral", "stella")   # recordings with these names are the plain, everyday voice


def emotion_of(clip_name):
    """happy_2 -> happy, and stella -> neutral"""
    head, _, tail = clip_name.rpartition("_")
    name = head if head and tail.isdigit() else clip_name
    return "neutral" if name.lower() in NEUTRAL_NAMES else name


def find_voices(root=ROOT):
    """{'Me': {'neutral': <path>, 'happy': <path>}, ...}

    Only recordings made by the recorder count: they have a .txt next to
    them. That keeps test clips (1_neutral.wav ...) out of the list.
    """
    voices = {}
    folder = Path(root) / "voices"
    if not folder.is_dir():
        return voices
    for person in sorted(folder.iterdir()):
        if not person.is_dir():
            continue
        wavs = [w for w in sorted(person.glob("*.wav")) if w.with_suffix(".txt").exists()]
        clips = {}
        for wav in wavs:
            clips.setdefault(emotion_of(wav.stem), wav)   # first one wins
        for wav in wavs:                    # the Stella passage beats any older neutral recording
            if wav.stem.lower() == "stella":
                clips["neutral"] = wav
        if len(clips) == 1:                 # a single recording is the plain voice, whatever it is called
            clips = {"neutral": next(iter(clips.values()))}
        if clips:
            voices[person.name] = clips
    return voices


def emotion_choices(person, root=ROOT):
    """Emotions to offer for one person: recorded ones, then the standard ones."""
    recorded = list(find_voices(root).get(person, {}))
    rest = [e for e in DIRECTIONS if e not in recorded] if backend.profile(root)["directions"] else []
    return ["neutral"] + [e for e in recorded + rest if e != "neutral"]


def voice_id(person, emotion):
    return person if emotion in ("", "neutral") else f"{person} - {emotion}"


def voice_list(root=ROOT):
    """The list Izabela shows: 'Me', 'Me - happy', 'Me - sad' ..."""
    result = []
    for person, clips in find_voices(root).items():
        names = [person] + [f"{person} - {e}" for e in clips if e != "neutral"]
        result += [{"id": n, "name": n, "category": "My Voice", "languageCode": "en-US"}
                   for n in names]
    return result


def resolve(voice, root=ROOT):
    """Turn 'Me - happy' into (recording to copy, direction to add to the text)."""
    person, sep, emotion = voice.rpartition(" - ")
    if not sep:
        person, emotion = voice, "neutral"
    person, emotion = person.strip(), emotion.strip().lower()
    clips = find_voices(root).get(person)
    if not clips:
        raise ValueError(f"No recordings found for '{voice}'.")
    if emotion in clips:
        return clips[emotion], ""
    base = clips.get("neutral") or next(iter(clips.values()))
    if not backend.profile(root)["directions"]:   # this engine would read a direction out loud
        return base, ""
    return base, DIRECTIONS.get(emotion, "")


def missing_files(root=ROOT):
    """Names of things that still need to be put in place (empty list = ready)."""
    root = Path(root)
    missing = []
    if not any((root / "bin" / exe).exists() for exe in (backend.SERVER_EXE, TTS_EXE)):
        missing.append("bin/" + backend.SERVER_EXE)
    for name in (backend.profile(root)["model"], backend.profile(root)["mmproj"]):
        if not (root / "models" / name).exists():
            missing.append("models/" + name)
    if not find_voices(root):
        missing.append("a recording (run record.bat)")
    return missing


def reference_bytes(clip):
    """The recording as .wav bytes, cut to the first 30 seconds."""
    try:
        with wave.open(str(clip), "rb") as source:
            frames = source.readframes(min(source.getnframes(),
                                           MAX_REFERENCE_S * source.getframerate()))
            out = io.BytesIO()
            with wave.open(out, "wb") as target:
                target.setparams(source.getparams())
                target.writeframes(frames)
            return out.getvalue()
    except (wave.Error, EOFError):
        return Path(clip).read_bytes()


def seconds_in(audio):
    """Length of a .wav in seconds, or None if it can not be worked out."""
    try:
        with wave.open(io.BytesIO(audio), "rb") as file:
            if file.getnframes() * file.getsampwidth() * file.getnchannels() <= len(audio):
                return file.getnframes() / file.getframerate()
    except (wave.Error, EOFError):
        pass
    try:   # header that does not state the length (streamed audio)
        channels, rate = struct.unpack("<HI", audio[22:30])
        bits = struct.unpack("<H", audio[34:36])[0]
        return (len(audio) - 44) / (rate * channels * bits // 8)
    except (struct.error, ZeroDivisionError):
        return None


def _speak_with_model(text, direction, clip):
    """Use the model that is already loaded. Re-render a runaway take."""
    reference = base64.b64encode(reference_bytes(clip)).decode()
    words = len(text.split())
    best = None
    for attempt in range(RETRIES + 1):
        seed = SEED + attempt
        audio = backend.tts({"input": direction + text, "speaker_ref_b64": reference,
                             "seed": seed})
        length = seconds_in(audio)
        if words < 3 or length is None:
            return audio                      # too short to judge
        rate = length / words
        if SEC_PER_WORD[0] <= rate <= SEC_PER_WORD[1]:
            return audio
        log_line(f"Odd take ({rate:.2f} s per word) with seed {seed}; trying again.")
        off = abs(rate - 0.33)
        if best is None or off < best[0]:
            best = (off, audio)
    return best[1]


def _speak_with_program(text, direction, clip, root):
    """Slow way: start llama-tts.exe for this one message (loads the model each time)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "speech.wav"
        extra = ["--device", "none", "--n-gpu-layers", "0", "--no-mmproj-offload"] \
            if backend.current_mode(root) == "cpu" else []
        command = [str(root / "bin" / TTS_EXE), *extra,
                   "-m", str(root / "models" / backend.profile(root)["model"]),
                   "-mm", str(root / "models" / backend.profile(root)["mmproj"]),
                   "--tts-speaker-file", str(clip),
                   "-p", direction + text,
                   "--output", str(out)]
        done = subprocess.run(
            command, capture_output=True, text=True, errors="ignore",
            timeout=TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if done.returncode != 0 or not out.exists():
            tail = (done.stderr or done.stdout or "").strip()[-300:]
            raise RuntimeError(f"The voice program failed. {tail}")
        return out.read_bytes()


def speak(text, voice, root=ROOT):
    """Return the spoken message as the bytes of a .wav file."""
    text = " ".join(text.split())
    if not text:
        raise ValueError("There is no text to speak.")
    root = Path(root)
    clip, direction = resolve(voice, root)
    started = time.time()
    try:
        with _one_at_a_time:
            if backend.state == "ready":
                try:
                    audio = _speak_with_model(text, direction, clip)
                except RuntimeError as problem:   # the model errored: try the slow way once
                    log_line(f"Loaded model failed ({problem}); using the slow way for this message.")
                    audio = _speak_with_program(text, direction, clip, root)
            elif backend.state == "loading":
                raise RuntimeError("The voice model is still loading. Try again in a minute.")
            else:   # not running: fall back to the slow way
                missing = missing_files(root)
                if missing:
                    raise FileNotFoundError("Missing: " + ", ".join(missing))
                audio = _speak_with_program(text, direction, clip, root)
    except Exception as problem:
        log_line(f"FAILED '{voice}': {problem}")
        raise
    log_line(f"Spoke '{voice}' ({len(text.split())} words) in {time.time() - started:.1f} s.")
    return audio
