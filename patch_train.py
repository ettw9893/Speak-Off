"""Makes VoxCPM's training script fit in 8 GB of GPU memory.

The original script loads the whole 2B model in 32-bit (about 9 GB) before training.
With LoRA only the tiny LoRA parts need 32-bit; everything else is frozen, so it can
be stored in 16-bit (bfloat16, about 4.5 GB). train.bat runs this before every training.
Safe to run many times.
"""
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "voxcpm_repo" / "scripts" / "train_voxcpm_finetune.py"
MARK = "# SPEAKOFF-PATCH"
ANCHOR = "    model = accelerator.prepare_model(base_model)\n"
INSERT = (
    f"    {MARK}: keep frozen weights in bfloat16 so the model fits in 8 GB\n"
    "    for _name, _param in base_model.named_parameters():\n"
    "        if not _param.requires_grad:\n"
    "            _param.data = _param.data.to(torch.bfloat16)\n"
)


def main():
    if not SCRIPT.exists():
        print("Training script not found. Run setup_train.bat first.")
        return 1
    text = SCRIPT.read_text(encoding="utf-8")
    if MARK in text:
        print("Memory patch already applied.")
        return 0
    if text.count(ANCHOR) != 1:
        print("Could not find the place to patch (VoxCPM may have changed). Tell Claude.")
        return 1
    SCRIPT.write_text(text.replace(ANCHOR, INSERT + ANCHOR), encoding="utf-8")
    print("Memory patch applied.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
