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

import paths

ROOT = paths.APP_DIR
SERVER_EXE = "llama-server.exe"

# The voice engines we can run. "directions": can the text start with a style like (happy, cheerful)?
PROFILES = {
    "pocket": {"label": "Pocket TTS (light, runs on the processor)",
               "model": "pocket-tts-en.gguf", "mmproj": "mmproj-pocket-tts-en.gguf",
               "directions": False, "mode": "cpu"},
    "voxcpm2": {"label": "VoxCPM2 (best quality, heavy)",
                "model": "voxcpm2-Q6_K.gguf", "mmproj": "mmproj-voxcpm2-F16.gguf",
                "directions": True, "mode": None},   # None = the person chooses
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


def command(root=ROOT, mode="gpu", tuned=True):
    root = Path(root)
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
        for tuned in (True, False):
            cmd = command(root, mode, tuned)
            for needed in (cmd[0], cmd[2], cmd[4]):   # program, model, mmproj
                if not Path(needed).exists():
                    state, error = "failed", f"Missing {Path(needed).name}"
                    return False
            try:
                log_file = open(Path(root) / "llama_server.log", "wb")
                _process = subprocess.Popen(
                    cmd, stdout=log_file, stderr=subprocess.STDOUT,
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
                if _healthy():
                    state = "ready"
                    return True
                time.sleep(0.5)
            if stopped_early:
                if tuned:
                    on_log("The voice model stopped with the tuned settings; trying the plain ones.")
                    continue
                state = "failed"
                error = "The voice model stopped while loading (see llama_server.log)."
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
        state = "off"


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
