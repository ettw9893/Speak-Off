"""Keeps the voice model loaded, so each message does not wait for it to load.

It runs llama-server.exe (from the llama.cpp download) in the background and
sends it text. The request format was learned from
https://github.com/sjvrensburg/voxcpm2-speech-server (MIT licence).
Needs only standard Python.
"""
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVER_EXE = "llama-server.exe"

# The voice engines we can run. "directions": can the text start with a style like (happy, cheerful)?
PROFILES = {
    "pocket": {"label": "Pocket TTS (light, runs on the processor)",
               "model": "pocket-tts-en.gguf", "mmproj": "mmproj-pocket-tts-en.gguf",
               "directions": False, "mode": "cpu"},
    "voxcpm2": {"label": "VoxCPM2 (best quality, heavy)",
                "model": "voxcpm2-Q6_K.gguf", "mmproj": "mmproj-voxcpm2-F16.gguf",
                "directions": True, "mode": None,   # None = the person chooses
                # If the first file is missing, the first of these that exists is used
                # (Q6 is best; Q4 is smallest, for a 4 GB graphics card).
                "alternatives": ["voxcpm2-Q8_0.gguf", "voxcpm2-Q5_K_M.gguf",
                                 "voxcpm2-Q4_K_M.gguf"]},
    # Your own trained voice. Runs lora_server.py inside env_train (needs the graphics card).
    "lora": {"label": "My trained voice (VoxCPM2 + your training)",
             "model": None, "mmproj": None, "directions": True, "mode": "gpu",
             "server": "lora_server.py", "env": "env_train"},
    # Qwen3-TTS: copies a voice from a recording (no training). Runs qwen_server.py in env_qwen.
    "qwen17": {"label": "Qwen3-TTS 1.7B (no training; about 6-8 GB of graphics memory)",
               "model": None, "mmproj": None, "directions": False, "mode": "gpu",
               "server": "qwen_server.py", "env": "env_qwen",
               "hf_id": "Qwen/Qwen3-TTS-12Hz-1.7B-Base"},
    # Qwen3-TTS through qwentts.cpp: a small Q4_K_M file (about 0.9 GB in total). Needs
    # setup_qwencpp.bat once (it builds tts-server.exe).
    "qwencpp": {"label": "Qwen3-TTS 0.6B Q4_K_M (tiny, fits 4 GB; needs setup_qwencpp.bat)",
                "model": "qwen-talker-0.6b-base-Q4_K_M.gguf", "mmproj": None,
                "codec": "qwen-tokenizer-12hz-F32.gguf",
                "exe": "bin/qwentts/tts-server.exe", "oai": True,
                "directions": False, "mode": None},
    "qwen06": {"label": "Qwen3-TTS 0.6B (no training; lighter, about 4-6 GB)",
               "model": None, "mmproj": None, "directions": False, "mode": "gpu",
               "server": "qwen_server.py", "env": "env_qwen",
               "hf_id": "Qwen/Qwen3-TTS-12Hz-0.6B-Base"},
}
PORT = 8114
URL = f"http://127.0.0.1:{PORT}"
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


def _healthy():
    try:
        with urllib.request.urlopen(URL + "/health", timeout=3) as answer:
            return answer.status == 200
    except (urllib.error.URLError, OSError):
        return False


MODES = {"gpu": "Graphics card (fastest, most memory)",
         "mixed": "Mixed (less graphics memory)",
         "cpu": "Processor only (slowest, no graphics memory)"}


def current_engine(root=ROOT):
    saved = load_settings(root).get("engine")
    return saved if saved in PROFILES else "pocket"


def profile(root=ROOT):
    chosen = PROFILES[current_engine(root)]
    options = [chosen["model"]] + chosen.get("alternatives", [])
    for name in options:
        if name and (Path(root) / "models" / name).exists():
            return {**chosen, "model": name}
    return chosen


def current_mode(root=ROOT):
    """Where the model runs. Pocket TTS always runs on the processor."""
    if profile(root)["mode"]:
        return profile(root)["mode"]
    saved = load_settings(root)
    if saved.get("mode") in MODES:
        return saved["mode"]
    return "cpu" if saved.get("cpu_only") else "gpu"   # older settings file


def alias_for(root=ROOT, mode=None):
    """The name we give the running model, e.g. voice-pocket-cpu. It tells us what is loaded."""
    return f"voice-{current_engine(root)}-{mode or current_mode(root)}"


def running_alias():
    """The name of the model running on our port, or None if it can not be read."""
    try:
        with urllib.request.urlopen(URL + "/v1/models", timeout=3) as answer:
            return json.loads(answer.read())["data"][0]["id"]
    except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError):
        return None


def pid_on_port(port=PORT, netstat_text=None):
    """The program number (PID) listening on our port. Windows only."""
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


def _evict_leftover():
    """Stop a voice model that an earlier run left behind. True if our port is now free."""
    alias = running_alias()
    ours = alias is not None and (alias.startswith("voice-") or alias == "voxcpm2")
    pid = pid_on_port()
    if not ours or not pid:
        return False            # not ours (or we can not tell): never touch it
    on_log(f"Stopping a leftover voice model ({alias}, program {pid}).")
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    for _ in range(20):
        if not _healthy():
            return True
        time.sleep(0.5)
    return False


def command(root=ROOT, mode="gpu"):
    root = Path(root)
    chosen = profile(root)
    if chosen.get("exe"):         # qwentts.cpp's tts-server.exe (same order as llama-server)
        cmd = [str(root / chosen["exe"]),
               "--model", str(root / "models" / chosen["model"]),
               "--codec", str(root / "models" / chosen["codec"]),
               "--alias", alias_for(root, mode), "--lang", "English",
               "--host", "127.0.0.1", "--port", str(PORT)]
        if mode == "cpu":
            cmd += ["--device", "CPU"]
        return cmd
    if chosen.get("server"):      # an engine that runs as a Python program in its own environment
        cmd = [str(root / chosen["env"] / "Scripts" / "python.exe"),
               str(root / chosen["server"]),
               "--port", str(PORT), "--alias", alias_for(root, mode), "--root", str(root)]
        if chosen.get("hf_id"):
            cmd += ["--model", chosen["hf_id"]]
        return cmd
    cmd = [str(root / "bin" / SERVER_EXE),
           "--model", str(root / "models" / profile(root)["model"]),
           "--mmproj", str(root / "models" / profile(root)["mmproj"]),
           "--parallel", "1",        # one message at a time: a second slot only wastes memory
           "--ctx-size", "8192",     # plenty for one message, far less memory than the default
           "--host", "127.0.0.1", "--port", str(PORT), "--alias", alias_for(root, mode)]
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
        _registered.clear()
        mode = mode or current_mode(root)
        if _healthy():                      # something is already running on our port
            if running_alias() == alias_for(root, mode):
                on_log("A matching voice model was already running; using it.")
                state = "ready"
                return True
            if not _evict_leftover():
                state = "failed"
                error = (f"Another program is already using port {PORT}, "
                         "so the voice model could not start.")
                return False
        cmd = command(root, mode)
        if profile(root).get("server"):
            needed_files = (cmd[0], cmd[1])        # python, the server program
        else:
            needed_files = (cmd[0], cmd[2], cmd[4])   # program, model, mmproj
        for needed in needed_files:
            if not Path(needed).exists():
                state, error = "failed", f"Missing {Path(needed).name}"
                return False
        try:
            log_file = open(Path(root) / "llama_server.log", "wb")
            _process = subprocess.Popen(
                cmd, stdout=log_file, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _started_by_us = True
        except OSError as problem:
            state, error = "failed", str(problem)
            return False
        # The first start of Qwen can download several GB, so allow much longer.
        end = time.time() + (1200 if profile(root).get("server") else READY_TIMEOUT)
        while time.time() < end:
            if _process.poll() is not None:
                state = "failed"
                error = "The voice model stopped while loading (see llama_server.log)."
                return False
            if _healthy():
                state = "ready"
                return True
            time.sleep(0.5)
        state, error = "failed", "The voice model took too long to load."
        _stop_process()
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
        state = "off"


_registered = set()    # voices already sent to the Qwen server since it started


def synthesize(body, root=ROOT, timeout=300):
    """Send one message to whichever engine is running. Returns .wav bytes."""
    if not profile(root).get("oai"):
        return tts(body, timeout)
    return _oai_speech(body, timeout)


def _post(path, payload, timeout):
    request = urllib.request.Request(URL + path, json.dumps(payload).encode("utf-8"),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as answer:
        return answer.read()


def _oai_speech(body, timeout):
    """qwentts.cpp: register the recording as a named voice once, then ask for speech."""
    global state, error
    import hashlib
    reference = body.get("speaker_ref_b64") or ""
    ref_text = body.get("ref_text", "")
    if not reference:
        raise RuntimeError("Qwen needs a recording of the voice to copy.")
    key = hashlib.sha1((reference + ref_text).encode("utf-8")).hexdigest()[:10]
    name = f"{body.get('person') or 'voice'}-{key}"
    try:
        for attempt in (1, 2):
            if name not in _registered:
                _post("/v1/audio/voices",
                      {"name": name, "ref_text": ref_text, "wav_b64": reference}, 120)
                _registered.add(name)
            try:
                return _post("/v1/audio/speech",
                             {"input": body["input"], "voice": name, "language": "English",
                              "response_format": "wav", "seed": body.get("seed") or 1}, timeout)
            except urllib.error.HTTPError as problem:
                if problem.code == 404 and attempt == 1:     # server forgot the voice
                    _registered.discard(name)
                    continue
                raise
    except urllib.error.HTTPError as problem:
        detail = problem.read()[:300].decode("utf-8", "replace")
        raise RuntimeError(f"The voice model refused the message ({problem.code}). {detail}")
    except (urllib.error.URLError, OSError):
        if not _healthy():
            state, error = "failed", "The voice model stopped."
        raise RuntimeError("Could not reach the voice model.")


def tts(body, timeout=300):
    """Send one message to the loaded model. Returns the .wav bytes."""
    global state, error
    request = urllib.request.Request(URL + "/tts", json.dumps(body).encode("utf-8"),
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
