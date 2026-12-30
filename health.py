"""File checks and graphics memory estimates. No window code."""
from pathlib import Path

import backend


def check(path, magic):
    """"installed", "missing" or "invalid" (empty, or not the kind of file it should be)."""
    if not path or not Path(path).exists():
        return "missing"
    try:
        with open(path, "rb") as file:
            return "installed" if file.read(len(magic)) == magic else "invalid"
    except OSError:
        return "invalid"


def files(root=backend.ROOT):
    """[(name, path, state)] for the chosen engine."""
    root = Path(root)
    if backend.kind(root) == "qwen":
        talker, codec = backend.qwen_files(root)
        wanted = [(backend.qwen_exe(n, root), n) for n in (backend.QWEN_EXE, backend.QWEN_CODEC_EXE)]
        wanted += [(talker, "Qwen talker model"), (codec, "Qwen codec model")]
    else:
        profile = backend.profile(root)
        wanted = [(root / "bin" / backend.SERVER_EXE, backend.SERVER_EXE)]
        wanted += [(root / "models" / profile[k], profile[k]) for k in ("model", "mmproj")]
    return [(name, path, check(path, b"MZ" if name.endswith(".exe") else b"GGUF")) for path, name in wanted]


def set_aside(root=backend.ROOT):
    """Rename damaged files to .bad, so installing fetches them again."""
    for _, path, state in files(root):
        if state == "invalid":
            Path(path).replace(f"{path}.bad")


def need_mb(mode, root=backend.ROOT):
    """(MB of graphics memory, measured?) for the chosen engine. None if it can not be estimated."""
    if mode == "cpu":
        return 0, True
    saved = backend.load_settings(root).get("vram_measured", {}).get(f"{backend.current_engine(root)}-{mode}")
    if saved:
        return saved, True
    models = [Path(p) for _, p, state in files(root) if state == "installed" and str(p).endswith(".gguf")]
    if len(models) < 2:
        return None, False
    if mode == "mixed":
        models = [p for p in models if not p.name.startswith("mmproj")]
    # rough: the model files plus 15%, plus working memory
    return int(sum(p.stat().st_size for p in models) / 1e6 * 1.15 + 300), False


def level(need, total, free):
    """"over", "close" or "ok"."""
    if need > total:
        return "over"
    return "close" if need > 0.8 * total or need > free else "ok"
