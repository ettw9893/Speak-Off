"""Voice engine: finds the recorded voices and turns text into speech.

Needs only standard Python. If the loaded voice model is not available, it falls back
to running llama-tts.exe once per message (slow).
"""
import array
import base64
import io
import sys
import struct
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

import backend
import paths

ROOT = paths.APP_DIR
TTS_EXE = "llama-tts.exe"
TIMEOUT = 180   # seconds to wait for one message before giving up

# Used when an emotion has no recording: the neutral recording is used
# and the emotion is spoken as a direction (VoxCPM2 only).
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

# How much of a recording is sent with every message. A shorter sample means less
# audio to encode and read each time, so every message is faster.
REFERENCE_CHOICES = {"fast": (8, "Fast (8 s of the recording)"),
                     "balanced": (15, "Balanced (15 s)"),
                     "best": (30, "Best likeness (30 s, slowest)")}
DEFAULT_REFERENCE = "fast"
_reference_cache = {}       # (clip, time saved, seconds) -> base64 text, so it is only prepared once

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
    if backend.kind(root) == "qwen":
        for exe in (backend.QWEN_EXE, backend.QWEN_CODEC_EXE):
            if not backend.qwen_exe(exe, root).exists():
                missing.append("bin/qwen/" + exe)
        talker, codec = backend.qwen_files(root)
        if not talker:
            missing.append("models/qwen-talker-0.6b-base-....gguf")
        if not codec:
            missing.append("models/qwen-tokenizer-12hz-....gguf")
    else:
        if not any((root / "bin" / exe).exists() for exe in (backend.SERVER_EXE, TTS_EXE)):
            missing.append("bin/" + backend.SERVER_EXE)
        for name in (backend.profile(root)["model"], backend.profile(root)["mmproj"]):
            if not (root / "models" / name).exists():
                missing.append("models/" + name)
    if not find_voices(root):
        missing.append("a recording (run record.bat)")
    return missing


def reference_seconds(root=ROOT):
    key = backend.load_settings(root).get("reference", DEFAULT_REFERENCE)
    return REFERENCE_CHOICES.get(key, REFERENCE_CHOICES[DEFAULT_REFERENCE])[0]


def quiet_cut(samples, channels, rate, limit_s):
    """Frame number to cut at: the quietest 30 ms in the last 1.5 s before the limit,
    so the sample does not stop in the middle of a word."""
    limit = int(limit_s * rate)
    window = max(1, int(0.03 * rate))
    first = max(window, limit - int(1.5 * rate))
    best, best_energy = limit, None
    for pos in range(first, limit - window + 1, max(1, window // 2)):
        energy = sum(abs(samples[(pos + i) * channels]) for i in range(0, window, 4))
        if best_energy is None or energy < best_energy:
            best, best_energy = pos + window // 2, energy
    return best


def reference_bytes(clip, seconds=None):
    """The recording as .wav bytes, cut to `seconds` (at a quiet moment if it can be found)."""
    seconds = seconds or MAX_REFERENCE_S
    try:
        with wave.open(str(clip), "rb") as source:
            rate, channels, width = source.getframerate(), source.getnchannels(), source.getsampwidth()
            total = source.getnframes()
            if total <= seconds * rate:
                return Path(clip).read_bytes()          # already short enough
            wanted = int(seconds * rate)
            if width == 2:
                everything = array.array("h", source.readframes(total))
                if sys.byteorder == "big":
                    everything.byteswap()
                wanted = quiet_cut(everything, channels, rate, seconds)
                frames = everything[:wanted * channels]
                if sys.byteorder == "big":
                    frames.byteswap()
                frames = frames.tobytes()
            else:
                frames = source.readframes(wanted)
            out = io.BytesIO()
            with wave.open(out, "wb") as target:
                target.setparams(source.getparams())
                target.writeframes(frames)
            return out.getvalue()
    except (wave.Error, EOFError):
        return Path(clip).read_bytes()


def reference_b64(clip, root=ROOT):
    """The prepared sample as base64 text. Prepared once, then remembered."""
    seconds = reference_seconds(root)
    try:
        key = (str(clip), Path(clip).stat().st_mtime_ns, seconds)
    except OSError:
        key = None
    if key in _reference_cache:
        return _reference_cache[key]
    text = base64.b64encode(reference_bytes(clip, seconds)).decode()
    if key:
        if len(_reference_cache) > 64:
            _reference_cache.clear()
        _reference_cache[key] = text
    return text


def to_24k_mono_wav(clip):
    """The recording as 24 kHz, mono, 16-bit .wav bytes (what Qwen3-TTS works with).
    Anything this can not convert is passed on unchanged."""
    try:
        with wave.open(str(clip), "rb") as source:
            rate, channels, width = source.getframerate(), source.getnchannels(), source.getsampwidth()
            raw = source.readframes(source.getnframes())
        if width != 2 or rate <= 0:
            return Path(clip).read_bytes()
        samples = array.array("h", raw[:len(raw) // 2 * 2])
        if sys.byteorder == "big":
            samples.byteswap()
        if channels > 1:
            samples = array.array("h", [sum(samples[i:i + channels]) // channels
                                        for i in range(0, len(samples) - channels + 1, channels)])
        if rate != 24000:
            ratio = rate / 24000
            squeezed = array.array("h")
            for i in range(int(len(samples) / ratio)):
                first = int(i * ratio)
                chunk = samples[first:max(first + 1, int((i + 1) * ratio))]
                squeezed.append(sum(chunk) // len(chunk))
            samples = squeezed
        if sys.byteorder == "big":
            samples.byteswap()
        out = io.BytesIO()
        with wave.open(out, "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(24000)
            target.writeframes(samples.tobytes())
        return out.getvalue()
    except (wave.Error, EOFError, OSError):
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


QWEN_REF_SECONDS = (4, 12)      # a good Qwen3-TTS sample: one or two clean sentences
QWEN_REF_WORDS_PER_SEC = (1.5, 4.5)   # a normal reading pace; far outside it, the text does not match the audio
_logged_refs = set()


def wav_seconds(path):
    try:
        with wave.open(str(path), "rb") as file:
            return file.getnframes() / file.getframerate()
    except (wave.Error, EOFError, OSError, ZeroDivisionError):
        return None


def qwen_clip(clip, root=ROOT):
    """Qwen3-TTS copes badly with a long sample or one whose transcript does not match the audio:
    it never stops talking. So use a short recording (about 8 s) whose transcript fits its length.
    A file can be forced in voices/settings.json: "qwen_clip": "name.wav" (in the person's folder)."""
    folder = Path(clip).parent
    forced = backend.load_settings(root).get("qwen_clip")
    best = None
    if forced and (folder / forced).exists() and (folder / forced).with_suffix(".txt").exists():
        best = folder / forced
    else:
        for wav in sorted(folder.glob("*.wav")):
            try:
                words = len(wav.with_suffix(".txt").read_text(encoding="utf-8").split())
            except OSError:
                continue
            seconds = wav_seconds(wav)
            if not seconds or not words:
                continue
            if not (QWEN_REF_SECONDS[0] <= seconds <= QWEN_REF_SECONDS[1]):
                continue
            if not (QWEN_REF_WORDS_PER_SEC[0] <= words / seconds <= QWEN_REF_WORDS_PER_SEC[1]):
                continue
            if best is None or abs(seconds - 8) < best[0]:
                best = (abs(seconds - 8), wav)
        best = best[1] if best else None
    chosen = best or Path(clip)
    if chosen not in _logged_refs:
        _logged_refs.add(chosen)
        try:
            words = len(chosen.with_suffix(".txt").read_text(encoding="utf-8").split())
        except OSError:
            words = 0
        seconds = wav_seconds(chosen) or 0
        note = "" if best else "  (no short clip with a matching transcript was found!)"
        log_line(f"Qwen3-TTS sample: {chosen.name}, {seconds:.1f} s, {words} words{note}")
    return chosen


POLISH = dict(keep_start=0.08, keep_end=0.12, pad_end=0.35)   # seconds


def polish_wav(audio, root=ROOT):
    """Qwen3-TTS output: cut long silence at the start (it makes playback feel late), and end with
    a short silence, so a player does not clip the last word. Anything unexpected is returned as it was."""
    try:
        with wave.open(io.BytesIO(audio), "rb") as source:
            rate, channels, width = source.getframerate(), source.getnchannels(), source.getsampwidth()
            raw = source.readframes(source.getnframes())
    except (wave.Error, EOFError):
        return audio
    if width != 2 or channels != 1 or rate <= 0:
        return audio
    samples = array.array("h", raw[:len(raw) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        return audio
    limit = max(150, max(max(samples), -min(samples)) // 40)    # about 32 dB under the loudest point
    first = next((i for i, v in enumerate(samples) if abs(v) > limit), None)
    if first is None:
        return audio
    last = len(samples) - 1 - next(i for i, v in enumerate(reversed(samples)) if abs(v) > limit)
    start = max(0, first - int(POLISH["keep_start"] * rate))
    end = min(len(samples), last + int(POLISH["keep_end"] * rate))
    body = samples[start:end]
    body.extend(array.array("h", [0]) * int(POLISH["pad_end"] * rate))
    log_line(f"Polished the take: cut {start / rate:.2f} s of silence at the start and "
             f"{(len(samples) - end) / rate:.2f} s at the end; it is {len(body) / rate:.2f} s long now.")
    wanted = backend.load_settings(root).get("qwen_output_rate", 48000)
    if wanted == 2 * rate:      # 24 kHz -> 48 kHz (a rate every sound device and player uses natively)
        doubled = array.array("h", [0]) * (2 * len(body))
        for i, value in enumerate(body):
            following = body[i + 1] if i + 1 < len(body) else value
            doubled[2 * i] = value
            doubled[2 * i + 1] = (value + following) // 2
        body, rate = doubled, wanted
        log_line("The take was converted to 48 kHz.")
    if sys.byteorder == "big":
        body.byteswap()
    out = io.BytesIO()
    with wave.open(out, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(body.tobytes())
    return out.getvalue()


def save_last(raw, polished, root=ROOT):
    """Keep the last Qwen3-TTS take as files, to listen to when something sounds wrong."""
    try:
        Path(root, "last_speech_raw.wav").write_bytes(raw)
        Path(root, "last_speech.wav").write_bytes(polished)
    except OSError:
        pass


def _render(text, direction, clip, seed, root=ROOT):
    """One take from whichever engine is loaded."""
    if backend.kind(root) == "qwen":
        clip = qwen_clip(clip, root)
        voice = backend.qwen_voice(clip, to_24k_mono_wav, root)
        if text.rstrip()[-1:] not in (".", "!", "?", "\u2026", ",", ";", ":"):
            text = text.rstrip() + "."      # a sentence without an ending is more likely to be cut off
        return backend.qwen_speech(voice, direction + text, seed, root, temperature=_tune.get("temperature"))
    return backend.tts({"input": direction + text, "speaker_ref_b64": reference_b64(clip, root),
                        "seed": seed})


def _speak_with_model(text, direction, clip, root=ROOT):
    """Use the model that is already loaded. Re-render a runaway take."""
    words = len(text.split())
    best = None
    qwen = backend.kind(root) == "qwen"
    # Qwen3-TTS: a take that never stops costs about a minute; the same sample will do it again.
    for attempt in range(1 if qwen else RETRIES + 1):
        seed = _tune.get("seed", SEED) + attempt
        audio = _render(text, direction, clip, seed, root)
        length = seconds_in(audio)
        if words < 3 or length is None:
            return audio                      # too short to judge
        rate = length / words
        if SEC_PER_WORD[0] <= rate <= SEC_PER_WORD[1]:
            return audio
        if qwen:
            log_line(f"Odd take ({rate:.2f} s per word); Qwen3-TTS did not stop. Not trying again.")
            raise RuntimeError("Qwen3-TTS did not stop speaking. Try a shorter, clearer sample recording.")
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


# Instant replay: recently spoken messages, kept in memory until the program closes.
_replay = {}                    # key -> .wav bytes, oldest first
REPLAY_MAX = 50                 # messages
REPLAY_BYTES = 50_000_000


def replay_key(text, voice, clip, direction, root=ROOT):
    """Everything that changes how a message sounds. A new recording or setting gives a new key."""
    settings = {k: v for k, v in backend.load_settings(root).items() if k not in ("presets", "vram_measured", "pace", "default_voice")}
    try:
        recordings = tuple((w.name, w.stat().st_mtime_ns) for w in sorted(Path(clip).parent.glob("*.*")))
    except OSError:
        recordings = ()
    return (str(root), text, voice, str(clip), direction, recordings, backend.alias_for(root),
            repr(sorted(settings.items())))


def remember(key, audio):
    _replay[key] = audio
    while _replay and (len(_replay) > REPLAY_MAX or sum(map(len, _replay.values())) > REPLAY_BYTES):
        del _replay[next(iter(_replay))]


_tune = {}                      # seed and temperature of the message being made


def speak(text, voice, root=ROOT, tune=None):
    """Return the spoken message as the bytes of a .wav file."""
    text = " ".join(text.split())
    if not text:
        raise ValueError("There is no text to speak.")
    root = Path(root)
    clip, direction = resolve(voice, root)
    started = time.time()
    if tune is None:              # Izabela: use what was saved in this person's preset
        tune = backend.load_settings(root).get("presets", {}).get(voice.rpartition(" - ")[0] or voice, {})
    tune = {"seed": tune.get("seed", SEED), "temperature": tune.get("temperature")}
    key = replay_key(text, voice, clip, direction, root) + (repr(tune),)
    audio = _replay.pop(key, None)
    if audio is not None:
        remember(key, audio)          # now the newest, so it is kept longest
        log_line(f"Replayed '{voice}' ({len(text.split())} words) from memory.")
        return audio
    try:
        with _one_at_a_time:
            _tune.clear()
            _tune.update(tune)
            if backend.state == "ready":
                try:
                    audio = _speak_with_model(text, direction, clip, root)
                except RuntimeError as problem:   # the model errored: try the slow way once
                    if backend.kind(root) == "qwen":
                        raise
                    log_line(f"Loaded model failed ({problem}); using the slow way for this message.")
                    audio = _speak_with_program(text, direction, clip, root)
            elif backend.state == "loading":
                raise RuntimeError("The voice model is still loading. Try again in a minute.")
            else:   # not running: fall back to the slow way
                missing = missing_files(root)
                if missing:
                    raise FileNotFoundError("Missing: " + ", ".join(missing))
                if backend.kind(root) == "qwen":
                    raise RuntimeError("The Qwen3-TTS server is not running (see qwen_server.log).")
                audio = _speak_with_program(text, direction, clip, root)
    except Exception as problem:
        log_line(f"FAILED '{voice}': {problem}")
        raise
    if backend.kind(root) == "qwen":
        raw = audio
        audio = polish_wav(raw, root)
        save_last(raw, audio, root)
    took = time.time() - started
    length = seconds_in(audio)
    speed = f", {took / length:.1f}x as long as the speech" if length else ""
    log_line(f"Spoke '{voice}' ({len(text.split())} words) in {took:.1f} s{speed}.")
    remember(key, audio)
    return audio


def warm_up(root=ROOT):
    """Speak one short line and throw it away, so the first real message is not the slow one
    (the first message after loading has to set up the graphics card). For Qwen3-TTS this also
    prepares your voice, which is done once and kept."""
    voices = find_voices(root)
    if not voices or backend.state != "ready":
        return
    person = next(iter(voices))
    clip, direction = resolve(person, root)
    started = time.time()
    tries = 20 if backend.kind(root) == "qwen" else 1   # tts-server may still be settling
    for attempt in range(tries):
        try:
            with _one_at_a_time:
                _render("Hello there.", direction, clip, SEED, root)
            log_line(f"Warm-up done in {time.time() - started:.1f} s.")
            return
        except RuntimeError as problem:
            if attempt == tries - 1:
                log_line(f"Warm-up skipped: {problem}")
            else:
                time.sleep(3)
