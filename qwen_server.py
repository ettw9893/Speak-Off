"""Keeps Qwen3-TTS loaded and speaks on request (copies a voice from a recording).

My Voice Engine starts this for you (it runs inside env_qwen). Not meant to be
double-clicked. Same questions as lora_server.py: /health, /v1/models, POST /tts.
"""
import argparse
import base64
import io
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from lora_server import make_handler


class QwenVoice:
    def __init__(self, hf_id):
        import torch
        from qwen_tts import Qwen3TTSModel
        self.torch = torch
        print(f"Loading {hf_id} (the first time this downloads several GB) ...", flush=True)
        options = dict(device_map="cuda:0", dtype=torch.bfloat16)
        try:
            self.model = Qwen3TTSModel.from_pretrained(
                hf_id, attn_implementation="sdpa", **options)
        except Exception as problem:     # that setting is not accepted: use the default
            print(f"(retrying with default settings: {problem})", flush=True)
            self.model = Qwen3TTSModel.from_pretrained(hf_id, **options)
        self.lock = threading.Lock()

    def speak(self, text, reference_b64, ref_text="", language="English", seed=None, **ignored):
        import soundfile as sf
        if not reference_b64:
            raise ValueError("Qwen needs a recording of the voice to copy.")
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp.write(base64.b64decode(reference_b64))
        tmp.close()
        try:
            with self.lock:
                if seed is not None:
                    self.torch.manual_seed(int(seed))
                options = {}
                if not ref_text.strip():     # no transcript: copy the sound of the voice only
                    options["x_vector_only_mode"] = True
                wavs, rate = self.model.generate_voice_clone(
                    text=text, language=language, ref_audio=tmp.name,
                    ref_text=ref_text.strip() or None, **options)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        out = io.BytesIO()
        sf.write(out, wavs[0], rate, format="WAV", subtype="PCM_16")
        return out.getvalue()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8114)
    parser.add_argument("--alias", default="voice-qwen-gpu")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--model", default="Qwen/Qwen3-TTS-12Hz-1.7B-Base")
    args = parser.parse_args()
    voice = QwenVoice(args.model)       # slow: loads the model. The server starts after.
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(voice, args.alias))
    print("Ready.", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
