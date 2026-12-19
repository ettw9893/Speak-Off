"""Turns one person's recordings into the training list VoxCPM2 needs.

Reads  voices/<name>/*.wav  (each with its .txt, made by the recorder).
Writes voices/<name>/train/   with trimmed copies of the clips, train.jsonl and val.jsonl.
Your original recordings are never changed. Needs only standard Python.

Usage:  py make_manifest.py "Name"
"""
import array
import json
import random
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent

MIN_S, MAX_S = 2.0, 30.0   # VoxCPM2 guide: 3-30 s clips work best; under 1 s is unstable
KEEP_START_S = 0.2         # silence left before the words
KEEP_END_S = 0.3           # the guide wants under 0.5 s after the words
QUIET = 600                # a 20 ms slice quieter than this (out of 32768) counts as silence
REF_SHARE = 0.4            # about 40% of clips also get a second clip as a speaker example
VAL_EVERY = 10             # every 10th clip is kept aside to check training


def read_clip(path):
    """(samples, rate) for a 16-bit mono .wav, or None if it is another format."""
    with wave.open(str(path), "rb") as clip:
        if clip.getsampwidth() != 2 or clip.getnchannels() != 1:
            return None
        samples = array.array("h")
        samples.frombytes(clip.readframes(clip.getnframes()))
        if sys.byteorder == "big":
            samples.byteswap()
        return samples, clip.getframerate()


def trimmed(samples, rate):
    """Cut long silence from both ends, leaving a short natural gap."""
    step = max(1, rate // 50)
    loud = [i for i in range(0, len(samples), step)
            if max(abs(x) for x in samples[i:i + step]) >= QUIET]
    if not loud:
        return samples[:0]
    start = max(0, loud[0] - int(KEEP_START_S * rate))
    end = min(len(samples), loud[-1] + step + int(KEEP_END_S * rate))
    return samples[start:end]


def write_clip(path, samples, rate):
    path.parent.mkdir(parents=True, exist_ok=True)
    out = array.array("h", samples)
    if sys.byteorder == "big":
        out.byteswap()
    with wave.open(str(path), "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(out.tobytes())


def build(person_folder):
    person_folder = Path(person_folder)
    out = person_folder / "train"
    items, skipped = [], []
    for wav in sorted(person_folder.glob("*.wav")):
        note = wav.with_suffix(".txt")
        if not note.exists():          # test clips have no .txt: not a recording
            continue
        text = " ".join(note.read_text(encoding="utf-8", errors="ignore").split())
        clip = read_clip(wav)
        if clip is None or not text:
            skipped.append(f"{wav.name}: not 16-bit mono, or no text")
            continue
        samples = trimmed(*clip)
        seconds = len(samples) / clip[1]
        if not MIN_S <= seconds <= MAX_S:
            skipped.append(f"{wav.name}: {seconds:.1f} s long (kept range {MIN_S:g}-{MAX_S:g} s)")
            continue
        write_clip(out / "audio" / wav.name, samples, clip[1])
        items.append({"audio": f"audio/{wav.name}", "text": text, "duration": round(seconds, 2)})

    rng = random.Random(1)
    for item in items:
        others = [o for o in items if o is not item]
        if others and rng.random() < REF_SHARE:
            other = rng.choice(others)
            item["ref_audio"] = other["audio"]
            item["ref_duration"] = other["duration"]

    val = items[VAL_EVERY - 1::VAL_EVERY] if len(items) >= VAL_EVERY else []
    train = [i for i in items if i not in val]
    for name, rows in (("train.jsonl", train), ("val.jsonl", val)):
        with open(out / name, "w", encoding="utf-8") as file:
            for row in rows:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
    return out, train, val, skipped


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else input("Whose voice (the folder name in voices)? ")
    folder = ROOT / "voices" / name.strip()
    if not folder.is_dir():
        sys.exit(f"Cannot find {folder}")
    out, train, val, skipped = build(folder)
    minutes = sum(i["duration"] for i in train + val) / 60
    print(f"\nClips for training: {len(train)}   for checking: {len(val)}   total {minutes:.1f} minutes")
    for line in skipped:
        print("  Skipped", line)
    if minutes < 5:
        print("\nThat is under the 5 minutes the guide asks for. Record more first.")
    print(f"\nFiles are in: {out}")


if __name__ == "__main__":
    main()
