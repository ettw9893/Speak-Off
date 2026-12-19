"""Writes train_config.yaml for one voice. Run by train.bat (you don't need to run it).
Usage: python make_config.py "Name" [small]
"small" = even lighter settings, for when the GPU runs out of memory.
"""
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def fwd(p):
    return str(p).replace("\\", "/")


def main():
    if len(sys.argv) < 2:
        print('Usage: python make_config.py "Name" [small]')
        return 1
    name = sys.argv[1]
    small = len(sys.argv) > 2 and sys.argv[2].lower() == "small"

    train = ROOT / "voices" / name / "train" / "train.jsonl"
    val = ROOT / "voices" / name / "train" / "val.jsonl"
    model = ROOT / "models" / "VoxCPM2_hf"
    if not train.exists():
        print(f'No training file for "{name}". Run: py make_manifest.py "{name}"')
        return 1
    if not model.exists():
        print("Model folder missing. Run setup_train.bat first.")
        return 1

    has_val = val.exists() and val.stat().st_size > 0
    out = ROOT / "lora_ckpt" / name
    logs = ROOT / "lora_ckpt" / (name + "_logs")

    if small:
        rank, tokens, dit = 8, 2048, "false"
    else:
        rank, tokens, dit = 32, 4096, "true"

    # How many clips? One "epoch" = one pass over all clips. The VoxCPM guide says
    # 1-3 epochs is usually enough and more often hurts, so we save once per epoch
    # and stop after EPOCHS. Effective batch = 1 x ACCUM clips per step.
    clips = sum(1 for line in train.read_text(encoding="utf-8").splitlines() if line.strip())
    ACCUM, EPOCHS = 4, 5
    per_epoch = max(1, math.ceil(clips / ACCUM))
    steps = per_epoch * EPOCHS
    warmup = min(10, per_epoch)

    lines = [
        f"pretrained_path: {fwd(model)}",
        f"train_manifest: {fwd(train)}",
    ]
    if has_val:
        lines.append(f"val_manifest: {fwd(val)}")
    lines += [
        "sample_rate: 16000",
        "out_sample_rate: 48000",
        "batch_size: 1",
        f"grad_accum_steps: {ACCUM}",
        f"num_iters: {steps}",
        f"max_steps: {steps}",
        f"max_batch_tokens: {tokens}",
        "learning_rate: 0.0001",
        "weight_decay: 0.01",
        f"warmup_steps: {warmup}",
        "log_interval: 5",
        f"valid_interval: {per_epoch}",
        f"save_interval: {per_epoch}",
        "lambdas:",
        "  loss/diff: 1.0",
        "  loss/stop: 1.0",
        "lora:",
        "  enable_lm: true",
        f"  enable_dit: {dit}",
        "  enable_proj: false",
        f"  r: {rank}",
        f"  alpha: {rank}",
        "  dropout: 0.0",
        f"save_path: {fwd(out)}",
        f"tensorboard: {fwd(logs)}",
    ]
    (ROOT / "train_config.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote train_config.yaml ({'small' if small else 'normal'} settings)")
    print(f"{clips} clips -> {per_epoch} steps per epoch, {steps} steps total.")
    print(f"A checkpoint is saved every {per_epoch} steps (= one epoch). "
          f"Test the early ones first.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
