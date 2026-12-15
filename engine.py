"""Voice engine: finds the recorded voices and turns text into speech.

Needs only standard Python. It runs the same llama-tts.exe command that
test_voice.bat uses.
"""
import subprocess
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TTS_EXE = "llama-tts.exe"
MODEL = "voxcpm2-Q6_K.gguf"
MMPROJ = "mmproj-voxcpm2-F16.gguf"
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

_one_at_a_time = threading.Lock()   # the graphics card does one message at a time


def emotion_of(clip_name):
    """happy_2 -> happy"""
    head, _, tail = clip_name.rpartition("_")
    return head if head and tail.isdigit() else clip_name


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
        clips = {}
        for wav in sorted(person.glob("*.wav")):
            if wav.with_suffix(".txt").exists():
                clips.setdefault(emotion_of(wav.stem), wav)   # first one wins
        if clips:
            voices[person.name] = clips
    return voices


def emotion_choices(person, root=ROOT):
    """Emotions to offer for one person: recorded ones, then the standard ones."""
    recorded = list(find_voices(root).get(person, {}))
    rest = [e for e in DIRECTIONS if e not in recorded]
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
    return base, DIRECTIONS.get(emotion, "")


def missing_files(root=ROOT):
    """Names of things that still need to be put in place (empty list = ready)."""
    root = Path(root)
    wanted = [("bin/" + TTS_EXE, root / "bin" / TTS_EXE),
              ("models/" + MODEL, root / "models" / MODEL),
              ("models/" + MMPROJ, root / "models" / MMPROJ)]
    missing = [name for name, path in wanted if not path.exists()]
    if not find_voices(root):
        missing.append("a recording (run record.bat)")
    return missing


def speak(text, voice, root=ROOT):
    """Return the spoken message as the bytes of a .wav file."""
    text = " ".join(text.split())
    if not text:
        raise ValueError("There is no text to speak.")
    missing = missing_files(root)
    if missing:
        raise FileNotFoundError("Missing: " + ", ".join(missing))
    clip, direction = resolve(voice, root)
    root = Path(root)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "speech.wav"
        command = [str(root / "bin" / TTS_EXE),
                   "-m", str(root / "models" / MODEL),
                   "-mm", str(root / "models" / MMPROJ),
                   "--tts-speaker-file", str(clip),
                   "-p", direction + text,
                   "--output", str(out)]
        with _one_at_a_time:
            done = subprocess.run(
                command, capture_output=True, text=True, errors="ignore",
                timeout=TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if done.returncode != 0 or not out.exists():
            tail = (done.stderr or done.stdout or "").strip()[-300:]
            raise RuntimeError(f"The voice program failed. {tail}")
        return out.read_bytes()
