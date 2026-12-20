"""Keeps your trained voice loaded and speaks on request.

My Voice Engine starts this for you (it runs inside env_train). Not meant to be
double-clicked. It answers the same questions as the llama.cpp voice server:
    GET  /health      -> ok, once the model is loaded
    GET  /v1/models   -> its name
    POST /tts         -> {"input": text, "person": name, ...} -> a .wav
"""
import argparse
import base64
import io
import json
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

CFG_VALUE = 2.0
TIMESTEPS = 10
MAX_LEN = 800


def steps_of(person_dir):
    """Saved checkpoints for one person, oldest first."""
    return sorted(p for p in Path(person_dir).glob("step_*")
                  if (p / "lora_weights.safetensors").exists()
                  or (p / "lora_weights.ckpt").exists())


def chosen_checkpoint(root, person):
    """voices/<person>/lora_step.txt (e.g. step_0000054) picks one; otherwise the newest."""
    steps = steps_of(Path(root) / "lora_ckpt" / person)
    if not steps:
        raise ValueError(f"No trained voice for '{person}'. Run train.bat first.")
    wanted = Path(root) / "voices" / person / "lora_step.txt"
    if wanted.exists():
        name = wanted.read_text(encoding="utf-8").strip()
        for step in steps:
            if step.name == name:
                return step
        raise ValueError(f"lora_step.txt says '{name}', but that checkpoint does not exist.")
    return steps[-1]


def trained_people(root):
    folder = Path(root) / "lora_ckpt"
    if not folder.is_dir():
        return []
    return sorted(d.name for d in folder.iterdir() if d.is_dir() and steps_of(d))


class Voice:
    """The loaded model. One message at a time."""

    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.Lock()
        people = trained_people(self.root)
        if not people:
            raise SystemExit("No trained voice found in lora_ckpt. Run train.bat first.")
        first = chosen_checkpoint(self.root, people[0])
        info = json.loads((first / "lora_config.json").read_text(encoding="utf-8"))
        base = info.get("base_model") or str(self.root / "models" / "VoxCPM2_hf")
        print(f"Loading {base} with {people[0]} / {first.name} ...", flush=True)
        from voxcpm.core import VoxCPM
        self.model = VoxCPM.from_pretrained(
            hf_model_id=base, load_denoiser=False, optimize=False,
            lora_weights_path=str(first))
        self.loaded = first
        self.rate = self.model.tts_model.sample_rate

    def speak(self, text, person, reference_b64, use_reference, seed, **ignored):
        import soundfile as sf
        checkpoint = chosen_checkpoint(self.root, person)
        with self.lock:
            if checkpoint != self.loaded:
                print(f"Switching to {person} / {checkpoint.name}", flush=True)
                self.model.load_lora(str(checkpoint))
                self.loaded = checkpoint
            reference = None
            tmp = None
            if use_reference and reference_b64:
                tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
                tmp.write(base64.b64decode(reference_b64))
                tmp.close()
                reference = tmp.name
            try:
                audio = self.model.generate(
                    text=text, reference_wav_path=reference, cfg_value=CFG_VALUE,
                    inference_timesteps=TIMESTEPS, max_len=MAX_LEN, denoise=False,
                    seed=seed)
            finally:
                if tmp:
                    Path(tmp.name).unlink(missing_ok=True)
        out = io.BytesIO()
        sf.write(out, audio, self.rate, format="WAV", subtype="PCM_16")
        return out.getvalue()


def make_handler(voice, alias):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, kind="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/health"):
                self.send(200, b"ok", "text/plain")
            elif self.path.startswith("/v1/models"):
                self.send(200, {"data": [{"id": alias}]})
            else:
                self.send(404, {"error": "unknown address"})

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}")
                if self.path.split("?")[0].rstrip("/") != "/tts":
                    self.send(404, {"error": "unknown address"})
                    return
                started = time.time()
                audio = voice.speak(
                    text=body.get("input", ""), person=body.get("person", ""),
                    reference_b64=body.get("speaker_ref_b64"),
                    use_reference=body.get("use_reference", True),
                    seed=body.get("seed"), ref_text=body.get("ref_text", ""),
                    language=body.get("language", "English"))
                print(f"Spoke {body.get('person')} in {time.time() - started:.1f} s", flush=True)
                self.send(200, audio, "audio/wav")
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as problem:
                print(f"Problem: {problem}", flush=True)
                try:
                    self.send(500, {"error": str(problem)})
                except OSError:
                    pass
    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8114)
    parser.add_argument("--alias", default="voice-lora-gpu")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent))
    args = parser.parse_args()
    voice = Voice(args.root)        # slow: loads the model. The server starts after.
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(voice, args.alias))
    print("Ready.", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
