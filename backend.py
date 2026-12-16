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
MODEL = "voxcpm2-Q6_K.gguf"
MMPROJ = "mmproj-voxcpm2-F16.gguf"
PORT = 8114
URL = f"http://127.0.0.1:{PORT}"
READY_TIMEOUT = 240      # seconds to wait for the model to load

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


def command(root=ROOT, cpu_only=False):
    root = Path(root)
    cmd = [str(root / "bin" / SERVER_EXE),
           "--model", str(root / "models" / MODEL),
           "--mmproj", str(root / "models" / MMPROJ),
           "--parallel", "1",        # one message at a time: a second slot only wastes memory
           "--ctx-size", "8192",     # plenty for one message, far less memory than the default
           "--host", "127.0.0.1", "--port", str(PORT), "--alias", "voxcpm2"]
    if cpu_only:
        cmd += ["--device", "none", "--n-gpu-layers", "0", "--no-mmproj-offload",
                "--threads", str(max(4, (os.cpu_count() or 8) // 2))]
    else:
        cmd += ["--n-gpu-layers", "99"]
    return cmd


def start(root=ROOT, cpu_only=False):
    """Start the model and wait until it is loaded. True if it is ready."""
    global state, error, _process, _started_by_us
    with _control:
        state, error = "loading", ""
        if _healthy():                      # left over from last time: use it
            state = "ready"
            return True
        cmd = command(root, cpu_only)
        for needed in (cmd[0], cmd[2], cmd[4]):   # program, model, mmproj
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
        end = time.time() + READY_TIMEOUT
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
