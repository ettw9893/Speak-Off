"""Makes test clips from EVERY saved checkpoint so you can compare them.
Run it with test_lora.bat. Results go in lora_tests\\<name>\\

For each checkpoint it makes two clips:
  *_no_reference.wav    - only the text (does the voice come from training alone?)
  *_with_reference.wav  - also gives one of YOUR recordings as a voice hint
plus one clip with the training switched OFF, so you can hear what changed.
"""
import json
import sys
from pathlib import Path

import soundfile as sf

ROOT = Path(__file__).resolve().parent
DEFAULT_TEXT = "I can't believe you actually did that. That is honestly so funny."


def pick_reference(name):
    """One of your training clips, close to 8 seconds long."""
    manifest = ROOT / "voices" / name / "train" / "train.jsonl"
    best = None
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        gap = abs(float(row.get("duration", 8)) - 8)
        if best is None or gap < best[0]:
            best = (gap, manifest.parent / row["audio"])
    return str(best[1]) if best else None


def main():
    if len(sys.argv) < 2:
        print('Usage: python test_lora.py "Name" ["sentence to say"]')
        return 1
    name = sys.argv[1]
    text = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2].strip() else DEFAULT_TEXT

    ck_root = ROOT / "lora_ckpt" / name
    steps = sorted(p for p in ck_root.glob("step_*")
                   if (p / "lora_weights.safetensors").exists() or (p / "lora_weights.ckpt").exists())
    if not steps:
        print(f"No checkpoints found in {ck_root}")
        return 1
    reference = pick_reference(name)
    out_dir = ROOT / "lora_tests" / name
    out_dir.mkdir(parents=True, exist_ok=True)

    from voxcpm.core import VoxCPM

    last = steps[-1]
    base = json.loads((last / "lora_config.json").read_text(encoding="utf-8")).get("base_model")
    base = base or str(ROOT / "models" / "VoxCPM2_hf")
    print(f"Loading the model from {base} ...")
    model = VoxCPM.from_pretrained(
        hf_model_id=base, load_denoiser=False, optimize=False,
        lora_weights_path=str(last),
    )
    rate = model.tts_model.sample_rate

    def speak(label, use_reference):
        try:
            audio = model.generate(
                text=text,
                reference_wav_path=reference if use_reference else None,
                cfg_value=2.0, inference_timesteps=10, max_len=600,
                denoise=False, seed=42)
            path = out_dir / f"{label}.wav"
            sf.write(str(path), audio, rate)
            print(f"  saved {path.name}  ({len(audio) / rate:.1f}s)")
        except Exception as problem:
            print(f"  {label} failed: {problem}")

    print("\nTraining OFF (what the plain model sounds like):")
    model.set_lora_enabled(False)
    speak("0_training_OFF_no_reference", False)
    speak("0_training_OFF_with_reference", True)
    model.set_lora_enabled(True)

    for folder in steps:
        print(f"\n{folder.name}:")
        try:
            model.load_lora(str(folder))
        except Exception as problem:
            print(f"  could not load: {problem}")
            continue
        speak(f"{folder.name}_no_reference", False)
        speak(f"{folder.name}_with_reference", True)

    print(f"\nDone. Open the folder: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
