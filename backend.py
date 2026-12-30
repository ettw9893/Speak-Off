"""Keeps the voice model loaded, so each message does not wait for it to load.

It runs llama-server.exe (from the llama.cpp download) in the background and
sends it text. The request format was learned from
https://github.com/sjvrensburg/voxcpm2-speech-server (MIT licence).

Qwen3-TTS is different: its files are made for qwentts.cpp
(https://github.com/ServeurpersoCom/qwentts.cpp, MIT licence), not for llama.cpp.
For that engine this file runs tts-server.exe instead (OpenAI-style requests).
Needs only standard Python.
"""
import base64
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import paths

ROOT = paths.APP_DIR
SERVER_EXE = "llama-server.exe"

# The voice engines we can run. "directions": can the text start with a style like (happy, cheerful)?
# "kind": llama = llama-server.exe (llama.cpp), qwen = tts-server.exe (qwentts.cpp)
PROFILES = {
    "pocket": {"label": "Pocket TTS (light, runs on the processor)", "kind": "llama",
               "model": "pocket-tts-en.gguf", "mmproj": "mmproj-pocket-tts-en.gguf",
               "directions": False, "mode": "cpu"},
    "qwen3": {"label": "Qwen3-TTS 0.6B (balanced)", "kind": "qwen",
              "directions": False, "mode": None},   # files are found by name, see qwen_files()
    "voxcpm2": {"label": "VoxCPM2 (best quality, heavy)", "kind": "llama",
                "model": "voxcpm2-Q6_K.gguf", "mmproj": "mmproj-voxcpm2-F16.gguf",
                "directions": True, "mode": None},   # None = the person chooses
}
PORT = 8114              # llama-server
QWEN_PORT = 8115         # tts-server (a different program, so a different port)
QWEN_EXE = "tts-server.exe"
QWEN_CODEC_EXE = "qwen-codec.exe"
READY_TIMEOUT = 240      # seconds to wait for the model to load

on_log = lambda message: None   # the window can plug in a function that saves messages

state = "off"            # off, loading, ready or failed
error = ""               # why it failed
_process = None
_started_by_us = False
_control = threading.Lock()   # only one start or stop at a time


def settings_path(root=ROOT):
    return Path(root) / "voices" / "settings.json"   # voices/ is kept off GitHub


def load_settings(root=ROOT):
    try:
        return json.loads(settings_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(values, root=ROOT):
    path = settings_path(root)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({**load_settings(root), **values}, indent=2), encoding="utf-8")


_registered = set()      # Qwen voices the running tts-server already knows


def kind(root=ROOT):
    return profile(root)["kind"]


def server_port(root=ROOT):
    return QWEN_PORT if kind(root) == "qwen" else PORT


def url(root=ROOT):
    return f"http://127.0.0.1:{server_port(root)}"


def _healthy(root=ROOT):
    """Is the voice server up? llama-server has /health. tts-server is not documented to have
    one, so for it any answer that is not a server error from /v1/models counts as up."""
    try:
        if kind(root) == "qwen":
            with urllib.request.urlopen(url(root) + "/v1/models", timeout=3):
                return True
        with urllib.request.urlopen(url(root) + "/health", timeout=3) as answer:
            return answer.status == 200
    except urllib.error.HTTPError as problem:
        return kind(root) == "qwen" and problem.code < 500
    except (urllib.error.URLError, OSError):
        return False


MODES = {"gpu": "Graphics card (fastest, most memory)",
         "mixed": "Mixed (less graphics memory)",
         "cpu": "Processor only (slowest, no graphics memory)"}


def current_engine(root=ROOT):
    saved = load_settings(root).get("engine")
    return saved if saved in PROFILES else "pocket"


def profile(root=ROOT):
    """The chosen engine's settings. For VoxCPM2 a different model file can be named in
    voices/settings.json (\"voxcpm2_model\": \"somefile.gguf\"), if that file exists."""
    chosen = dict(PROFILES[current_engine(root)])
    if current_engine(root) == "voxcpm2":
        other = load_settings(root).get("voxcpm2_model")
        if other and (Path(root) / "models" / other).exists():
            chosen["model"] = other
    return chosen


def current_mode(root=ROOT):
    """Where the model runs. Pocket TTS always runs on the processor."""
    if profile(root)["mode"]:
        return profile(root)["mode"]
    saved = load_settings(root)
    if saved.get("mode") in MODES:
        if saved["mode"] == "mixed" and kind(root) == "qwen":
            return "gpu"          # Qwen3-TTS has no mixed mode
        return saved["mode"]
    return "cpu" if saved.get("cpu_only") else "gpu"   # older settings file


def qwen_extra_args(root=ROOT):
    """Extra options for tts-server.exe, from voices/settings.json: "qwen_args": "--clamp-fp16"."""
    try:
        return shlex.split(str(load_settings(root).get("qwen_args", "")), posix=False)
    except ValueError:
        return []


def alias_for(root=ROOT, mode=None):
    """The name we give the running model, e.g. voice-pocket-cpu. It tells us what is loaded.
    For Qwen the extra options are part of the name, so changing them restarts the server."""
    name = f"voice-{current_engine(root)}-{mode or current_mode(root)}"
    if kind(root) == "qwen" and qwen_extra_args(root):
        name += "-" + hashlib.sha1(" ".join(qwen_extra_args(root)).encode()).hexdigest()[:6]
    return name


def running_alias(root=ROOT):
    """The name of the model running on our port, or None if it can not be read."""
    try:
        with urllib.request.urlopen(url(root) + "/v1/models", timeout=3) as answer:
            return json.loads(answer.read())["data"][0]["id"]
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError):
        return None


def vram():
    """(used, total) graphics memory in MB for the first NVIDIA card, or None if it can not be read."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        used, total = (int(part) for part in out.splitlines()[0].split(","))
        return used, total
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def pid_on_port(port=None, netstat_text=None):
    """The program number (PID) listening on our port. Windows only."""
    port = port or server_port()
    if netstat_text is None:
        try:
            netstat_text = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        except (OSError, subprocess.SubprocessError):
            return None
    for line in netstat_text.splitlines():
        parts = line.split()
        if (len(parts) >= 5 and parts[0] == "TCP" and parts[1].endswith(f":{port}")
                and parts[3] == "LISTENING" and parts[4].isdigit()):
            return int(parts[4])
    return None


def process_name(pid):
    """The program name for a PID (e.g. llama-server.exe), or None. Windows only."""
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, errors="ignore", timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        first = out.strip().splitlines()[0]
        return first.split('","')[0].strip('"')
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def _evict_leftover():
    """Stop a voice model that an earlier run left behind. True if our port is now free."""
    alias = running_alias()
    pid = pid_on_port()
    ours = alias is not None and (alias.startswith("voice-") or alias == "voxcpm2")
    if not ours and pid and kind() == "qwen":       # tts-server may not report an alias
        ours = (process_name(pid) or "").lower() == QWEN_EXE
    if not ours or not pid:
        return False            # not ours (or we can not tell): never touch it
    on_log(f"Stopping a leftover voice model ({alias or QWEN_EXE}, program {pid}).")
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(20):
        if not _healthy():
            return True
        time.sleep(0.5)
    return False


# ----- Qwen3-TTS (qwentts.cpp) -----
TALKER_ORDER = ("Q8_0", "Q4_K_M", "BF16", "F32")    # the first one found is used
CODEC_ORDER = ("Q8_0", "Q4_K_M", "BF16", "F32")


def _pick(folder, pattern, order, override=None):
    folder = Path(folder)
    if override and (folder / override).exists():
        return folder / override
    found = sorted(folder.glob(pattern)) if folder.is_dir() else []

    def rank(path):
        for i, tag in enumerate(order):
            if tag.lower() in path.stem.lower():
                return i
        return len(order)
    return min(found, key=rank) if found else None


def qwen_files(root=ROOT):
    """(talker, codec) .gguf paths in models/, or None for one that is missing.

    Looks for qwen-talker-0.6b-base-*.gguf and qwen-tokenizer-12hz-*.gguf. Other files can be
    named in voices/settings.json: "qwen_talker" and "qwen_codec".
    """
    folder = Path(root) / "models"
    saved = load_settings(root)
    return (_pick(folder, "qwen-talker-0.6b-base-*.gguf", TALKER_ORDER, saved.get("qwen_talker")),
            _pick(folder, "qwen-tokenizer-12hz-*.gguf", CODEC_ORDER, saved.get("qwen_codec")))


def qwen_exe(name, root=ROOT):
    """tts-server.exe / qwen-codec.exe: in bin/qwen (own folder, its DLLs differ from llama.cpp's)
    or, failing that, in bin."""
    for folder in (Path(root) / "bin" / "qwen", Path(root) / "bin"):
        if (folder / name).exists():
            return folder / name
    return Path(root) / "bin" / "qwen" / name


def qwen_language(root=ROOT):
    return load_settings(root).get("qwen_language", "English")


def qwen_voice(clip, prepare, root=ROOT):
    """Make sure the running tts-server knows this recording. Returns the voice name to ask for.

    The recording is turned into its two voice files (.spk and .rvq) by qwen-codec.exe once;
    they are kept in cache/qwen so later runs skip that. `prepare(clip)` gives the .wav bytes to encode.
    """
    clip = Path(clip)
    talker, codec = qwen_files(root)
    if not (talker and codec):
        raise RuntimeError("The Qwen3-TTS model files are missing from the models folder.")
    transcript = clip.with_suffix(".txt")
    try:
        ref_text = transcript.read_text(encoding="utf-8").strip()
    except OSError:
        raise RuntimeError(f"There is no transcript next to {clip.name}.")
    key = hashlib.sha1(f"{clip.resolve()}|{clip.stat().st_mtime_ns}|{ref_text}|{talker.name}|{codec.name}"
                       .encode("utf-8")).hexdigest()[:16]
    name = "v" + key
    if name in _registered:
        return name
    cache = Path(root) / "cache" / "qwen"
    spk, rvq = cache / f"{key}.spk", cache / f"{key}.rvq"
    if not (spk.exists() and rvq.exists()):
        cache.mkdir(parents=True, exist_ok=True)
        on_log(f"Preparing the voice from {clip.name} (done once).")
        with tempfile.TemporaryDirectory() as tmp:
            reference = Path(tmp) / "ref.wav"
            reference.write_bytes(prepare(clip))
            done = subprocess.run(
                [str(qwen_exe(QWEN_CODEC_EXE, root)), "--model", str(codec), "--talker", str(talker),
                 "-i", str(reference)],
                cwd=tmp, capture_output=True, text=True, errors="ignore", timeout=300,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            made_spk = next(iter(sorted(Path(tmp).glob("*.spk"))), None)
            made_rvq = next(iter(sorted(Path(tmp).glob("*.rvq"))), None)
            if not (made_spk and made_rvq):
                tail = (done.stderr or done.stdout or "").strip()[-300:]
                raise RuntimeError(f"qwen-codec did not make the voice files. {tail}")
            shutil.copyfile(made_spk, spk)
            shutil.copyfile(made_rvq, rvq)
    body = {"name": name, "ref_text": ref_text,
            "spk_b64": base64.b64encode(spk.read_bytes()).decode(),
            "rvq_b64": base64.b64encode(rvq.read_bytes()).decode()}
    try:
        _post_json("/v1/audio/voices", body, root, timeout=120)
    except RuntimeError as problem:
        if "(409)" not in str(problem):      # 409 = it already knows this voice
            raise
    _registered.add(name)
    return name


def qwen_speech(voice, text, seed, root=ROOT, timeout=300, temperature=None):
    """One message from tts-server. Returns the .wav bytes."""
    return _post_json("/v1/audio/speech",
                      {"input": text, "voice": voice, "language": qwen_language(root),
                       "response_format": "wav", "seed": seed,
                       **({"temperature": temperature} if temperature else {})}, root, timeout)


def _post_json(path, body, root=ROOT, timeout=300):
    global state, error
    request = urllib.request.Request(url(root) + path, json.dumps(body).encode("utf-8"),
                                     {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.read()
    except urllib.error.HTTPError as problem:
        detail = problem.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"The voice model refused the message ({problem.code}). {detail}")
    except (urllib.error.URLError, OSError):
        if not _healthy(root):
            state, error = "failed", "The voice model stopped."
        raise RuntimeError("Could not reach the voice model.")


def command(root=ROOT, mode="gpu", tuned=True):
    root = Path(root)
    if kind(root) == "qwen":
        talker, codec = qwen_files(root)
        return [str(qwen_exe(QWEN_EXE, root)),
                "--model", str(talker), "--codec", str(codec),
                "--alias", alias_for(root, mode), "--port", str(QWEN_PORT)] + \
               (["--device", "CPU"] if mode == "cpu" else []) + qwen_extra_args(root)
    cmd = [str(root / "bin" / SERVER_EXE),
           "--model", str(root / "models" / profile(root)["model"]),
           "--mmproj", str(root / "models" / profile(root)["mmproj"]),
           "--parallel", "1",        # one message at a time: a second slot only wastes memory
           "--ctx-size", "8192",     # plenty for one message, far less memory than the default
           "--host", "127.0.0.1", "--port", str(PORT), "--alias", alias_for(root, mode)]
    if tuned:
        # Every message is different, so remembering old prompts in RAM only costs time and memory.
        # No web page is needed either. If this llama.cpp build does not know a flag,
        # start() tries again without these (the plain command).
        cmd += ["--cache-ram", "0", "--no-webui"]
    if mode == "cpu":
        cmd += ["--device", "none", "--n-gpu-layers", "0", "--no-mmproj-offload"]
    elif mode == "mixed":    # main model on the graphics card, the audio part on the processor
        cmd += ["--n-gpu-layers", "99", "--no-mmproj-offload"]
    else:
        cmd += ["--n-gpu-layers", "99"]
    if mode != "gpu":
        cmd += ["--threads", str(max(4, (os.cpu_count() or 8) // 2))]
    return cmd


def start(root=ROOT, mode=None):
    """Start the model and wait until it is loaded. True if it is ready."""
    global state, error, _process, _started_by_us
    with _control:
        state, error = "loading", ""
        mode = mode or current_mode(root)
        qwen = kind(root) == "qwen"
        _registered.clear()
        if _healthy(root):                  # something is already running on our port
            if running_alias(root) == alias_for(root, mode):
                on_log("A matching voice model was already running; using it.")
                state = "ready"
                return True
            if not _evict_leftover():
                state = "failed"
                error = (f"Another program is already using port {server_port(root)}, "
                         "so the voice model could not start.")
                return False
        if qwen:
            talker, codec = qwen_files(root)
            for needed in (qwen_exe(QWEN_EXE, root), qwen_exe(QWEN_CODEC_EXE, root), talker, codec):
                if not needed or not Path(needed).exists():
                    state, error = "failed", f"Missing {Path(needed).name if needed else 'a Qwen3-TTS model file'}"
                    return False
        log_name = "qwen_server.log" if qwen else "llama_server.log"
        for tuned in ((False,) if qwen else (True, False)):
            cmd = command(root, mode, tuned)
            for needed in (cmd[0], cmd[2], cmd[4]):   # program, model, mmproj (or codec)
                if not Path(needed).exists():
                    state, error = "failed", f"Missing {Path(needed).name}"
                    return False
            environment = dict(os.environ)
            if qwen and mode == "cpu":
                environment["CUDA_VISIBLE_DEVICES"] = "-1"   # hides the graphics card from the program
            try:
                log_file = open(Path(root) / log_name, "wb")
                _process = subprocess.Popen(
                    cmd, stdout=log_file, stderr=subprocess.STDOUT, env=environment,
                    cwd=str(Path(cmd[0]).parent) if qwen else None,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    | getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0))
                _started_by_us = True
            except OSError as problem:
                state, error = "failed", str(problem)
                return False
            end = time.time() + READY_TIMEOUT
            stopped_early = False
            while time.time() < end:
                if _process.poll() is not None:
                    stopped_early = True
                    break
                if _healthy(root):
                    state = "ready"
                    return True
                time.sleep(0.5)
            if stopped_early:
                if tuned:
                    on_log("The voice model stopped with the tuned settings; trying the plain ones.")
                    continue
                state = "failed"
                error = f"The voice model stopped while loading (see {log_name})."
                return False
            state, error = "failed", "The voice model took too long to load."
            _stop_process()
            return False
        return False


def _stop_process():
    global _process
    if _process and _process.poll() is None:
        _process.terminate()
        try:
            _process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            _process.kill()
    _process = None


def stop():
    """Stop the model (only if we started it)."""
    global state
    with _control:
        if _started_by_us:
            _stop_process()
        _registered.clear()
        state = "off"


def tts(body, timeout=300):
    """Send one message to the loaded model. Returns the .wav bytes."""
    global state, error
    request = urllib.request.Request(url() + "/tts", json.dumps(body).encode("utf-8"),
                                     {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return answer.read()
    except urllib.error.HTTPError as problem:
        detail = problem.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"The voice model refused the message ({problem.code}). {detail}")
    except (urllib.error.URLError, OSError):
        if not _healthy():
            state, error = "failed", "The voice model stopped."
        raise RuntimeError("Could not reach the voice model.")
