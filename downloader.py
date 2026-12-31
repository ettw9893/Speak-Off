"""Downloads and installs the voice engines. No window code here (see get_engines.py).

Files come from the llama.cpp releases on GitHub and from Hugging Face. A download that is
stopped or cut off is kept as <name>.part and carries on from there next time.
"""
import hashlib
import http.client
import json
import os
import re
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

import backend
import engine
import paths

# Qwen3-TTS has no official Windows download. Build it with setup_qwencpp.bat, zip the CONTENTS
# of bin\qwen as qwen-cuda.zip and/or qwen-vulkan.zip, attach them to a release of your own
# repository and put that release's download address here, for example
# "https://github.com/<you>/Speak-Off/releases/download/engines-1"
QWEN_RELEASE = ""

# llama.cpp builds that were tested with this program
LLAMA_TAG = {"cuda": "b13171", "vulkan": "b13559"}
LLAMA_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/"

HF = "https://huggingface.co/{}/resolve/main/{}"
MODELS = {
    "pocket": [HF.format("EryriLabs/pocket-tts-GGUF", name)
               for name in ("pocket-tts-en.gguf", "mmproj-pocket-tts-en.gguf")],
    "qwen3": [HF.format("Serveurperso/Qwen3-TTS-GGUF", name)
              for name in ("qwen-talker-0.6b-base-Q8_0.gguf", "qwen-tokenizer-12hz-F32.gguf")],
    "voxcpm2": [HF.format("moonbox-dev/VoxCPM2-GGUF", name)
                for name in ("voxcpm2-Q6_K.gguf", "mmproj-voxcpm2-F16.gguf")],
}


# Pages for getting the files by hand: (model files, program)
LLAMA_PAGE = "https://github.com/ggml-org/llama.cpp/releases"
PAGES = {
    "pocket": ("https://huggingface.co/EryriLabs/pocket-tts-GGUF/tree/main", LLAMA_PAGE),
    "qwen3": ("https://huggingface.co/Serveurperso/Qwen3-TTS-GGUF/tree/main",
              "https://github.com/ServeurpersoCom/qwentts.cpp"),
    "voxcpm2": ("https://huggingface.co/moonbox-dev/VoxCPM2-GGUF/tree/main", LLAMA_PAGE),
}


class Cancelled(Exception):
    pass


def graphics():
    """"cuda" if an NVIDIA card answers, otherwise "vulkan" (the same rule as setup_qwencpp.bat)."""
    return "cuda" if backend.vram() else "vulkan"


def has_llama(root):
    return (Path(root) / "bin" / backend.SERVER_EXE).exists()


def has_qwen_program(root):
    return all(backend.qwen_exe(name, root).exists() for name in (backend.QWEN_EXE, backend.QWEN_CODEC_EXE))


def installed(engine, root=paths.APP_DIR):
    root = Path(root)
    if engine == "qwen3":
        return has_qwen_program(root) and all(backend.qwen_files(root))
    return has_llama(root) and all((root / "models" / url.rsplit("/", 1)[1]).exists() for url in MODELS[engine])


def available(engine, root=paths.APP_DIR):
    """False only for Qwen3-TTS when there is nowhere to get its program from."""
    return engine != "qwen3" or bool(QWEN_RELEASE) or has_qwen_program(root)


def pick_llama_assets(assets, flavour):
    """The zip(s) to take from a llama.cpp release: the program, plus NVIDIA's runtime for CUDA."""
    pattern = (r"^llama-.*-bin-win-cuda-([\d.]+)-x64\.zip$" if flavour == "cuda"
               else r"^llama-.*-bin-win-vulkan-x64\.zip$")
    found = sorted((a for a in assets if re.match(pattern, a["name"])),
                   key=lambda a: [int(n) for n in re.findall(r"\d+", a["name"])])
    if not found:
        raise RuntimeError(f"The llama.cpp release has no Windows {flavour} download.")
    chosen = [found[0]]          # the lowest CUDA version works with older drivers
    if flavour == "cuda":
        version = re.match(pattern, found[0]["name"]).group(1)
        runtime = [a for a in assets
                   if a["name"].startswith("cudart-") and a["name"].endswith(f"cuda-{version}-x64.zip")]
        if not runtime:
            raise RuntimeError("The llama.cpp release has no matching cudart download.")
        chosen += runtime[:1]
    return chosen


def _open(url, start=0, end=None):
    headers = {"User-Agent": "Speak-Off"}
    if start or end is not None:
        headers["Range"] = f"bytes={start}-{'' if end is None else end}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20)


SEGMENTS = 4                      # connections used for one big file
BIG = 50_000_000
TRIES = 6                         # failures in a row, without any new data, before giving up


def _pull(url, part, first, last, cancel, stop):
    """Fill part with bytes first..last (last None: to the end), reconnecting when it stalls."""
    failures = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if last is not None and have >= last - first + 1:
            if have > last - first + 1:
                os.truncate(part, last - first + 1)
            return
        try:
            with _open(url, first + have, last) as answer:
                if (first + have or last is not None) and answer.status != 206:
                    if first:
                        raise RuntimeError("The server refused to send part of the file.")
                    have = 0                  # it sent the whole file again
                length = int(answer.headers.get("Content-Length") or 0)
                got = 0
                with open(part, "ab" if have else "wb") as out:
                    while True:
                        if cancel.is_set() or stop.is_set():
                            raise Cancelled()
                        block = answer.read1(256 * 1024)
                        if not block:
                            break
                        out.write(block)
                        got += len(block)
                        failures = 0
                if got >= length:
                    if last is None:
                        return
                    continue
                raise OSError("the connection closed early")
        except (OSError, http.client.HTTPException) as problem:
            code = getattr(problem, "code", 0)
            if code == 416 and have:          # the saved part can not be continued
                part.unlink()
                continue
            failures += 1
            if failures >= TRIES or (400 <= code < 500 and code not in (408, 429)):
                raise RuntimeError(f"Download stopped: {problem}. Press Install to carry on.")
            engine.log_line(f"Download problem ({problem}), reconnecting.")
            if cancel.wait(min(2 ** failures, 15)):
                raise Cancelled()


def fetch(url, target, progress, cancel, digest=None):
    """Download url to target. progress(done, total) is called as it goes."""
    target = Path(target)
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    total, ranged = 0, False
    try:                                   # ask for one byte to learn the size
        with _open(url, 0, 0) as answer:
            ranged = answer.status == 206
            if ranged:
                total = int(answer.headers.get("Content-Range", "/0").rsplit("/", 1)[1])
            else:
                total = int(answer.headers.get("Content-Length") or 0)
    except (OSError, ValueError, http.client.HTTPException) as problem:
        engine.log_line(f"Could not ask for the size of {target.name} ({problem}).")
    single = target.with_name(target.name + ".part")
    count = SEGMENTS if ranged and total > BIG and not single.exists() else 1
    if count == 1:
        pieces = [(single, 0, None)]
    else:
        size = total // count
        pieces = [(target.with_name(f"{target.name}.part{i}"), i * size,
                   total - 1 if i == count - 1 else (i + 1) * size - 1) for i in range(count)]
    saved = lambda: sum(p.stat().st_size for p, _, _ in pieces if p.exists())
    if total and shutil.disk_usage(target.parent).free < total - saved() + total // count + 200_000_000:
        raise RuntimeError("Not enough free disk space.")
    stop, errors = threading.Event(), []

    def work(piece):
        try:
            _pull(url, *piece, cancel, stop)
        except Exception as problem:       # passed on to the caller below
            errors.append(problem)
            stop.set()
    threads = [threading.Thread(target=work, args=(p,), daemon=True) for p in pieces]
    for thread in threads:
        thread.start()
    while any(t.is_alive() for t in threads):
        progress(saved(), total)
        time.sleep(0.2)
    if errors:
        raise next((e for e in errors if not isinstance(e, Cancelled)), errors[0])
    first = pieces[0][0]
    for piece, _, _ in pieces[1:]:         # join the pieces onto the first
        with open(first, "ab") as out, open(piece, "rb") as source:
            shutil.copyfileobj(source, out)
        piece.unlink()
    if total and first.stat().st_size != total:
        first.unlink()
        raise RuntimeError(f"{target.name} has the wrong size. Press Install to try again.")
    progress(first.stat().st_size, total)
    if digest and digest.startswith("sha256:"):
        check = hashlib.sha256()
        with open(first, "rb") as file:
            for block in iter(lambda: file.read(1 << 20), b""):
                check.update(block)
        if check.hexdigest() != digest[7:]:
            first.unlink()
            raise RuntimeError(f"{target.name} arrived damaged. Press Install to try again.")
    first.replace(target)


def unpack(archive, folder):
    """Put every file of a zip straight into folder (folders inside the zip are dropped)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zipped:
        for item in zipped.infolist():
            name = item.filename.replace("\\", "/").rsplit("/", 1)[-1]
            if item.is_dir() or name in ("", ".", ".."):
                continue
            with zipped.open(item) as source, open(folder / name, "wb") as out:
                shutil.copyfileobj(source, out)


def _runtime(root, flavour, folder, marker, assets, report, cancel):
    """Download the program zips, unpack them aside, then move them in (marker last)."""
    downloads = Path(root) / "cache" / "downloads"
    staging = downloads / "unpacked"
    shutil.rmtree(staging, ignore_errors=True)
    for asset in assets:
        archive = downloads / asset["name"]
        fetch(asset["browser_download_url"], archive,
              lambda done, total: report(asset["name"], done, total), cancel, asset.get("digest"))
        unpack(archive, staging)
    if not (staging / marker).exists():
        raise RuntimeError(f"The download did not contain {marker}.")
    folder.mkdir(parents=True, exist_ok=True)
    for file in sorted(staging.iterdir(), key=lambda f: f.name == marker):
        file.replace(folder / file.name)
    shutil.rmtree(downloads, ignore_errors=True)


def install(engine, report, cancel, root=paths.APP_DIR, flavour=None):
    """Get everything one engine needs. report(file name, bytes done, bytes total)."""
    root = Path(root)
    flavour = flavour or graphics()
    if engine == "qwen3":
        if not has_qwen_program(root):
            if not QWEN_RELEASE:
                raise RuntimeError("Run setup_qwencpp.bat once to build the Qwen3-TTS program.")
            name = f"qwen-{flavour}.zip"
            _runtime(root, flavour, root / "bin" / "qwen", backend.QWEN_EXE,
                     [{"name": name, "browser_download_url": f"{QWEN_RELEASE}/{name}"}], report, cancel)
    elif not has_llama(root):       # an existing llama.cpp is left alone
        report("Looking up llama.cpp...", 0, 0)
        with _open(LLAMA_API + LLAMA_TAG[flavour]) as answer:
            assets = json.load(answer)["assets"]
        _runtime(root, flavour, root / "bin", backend.SERVER_EXE,
                 pick_llama_assets(assets, flavour), report, cancel)
    for url in MODELS[engine]:
        name = url.rsplit("/", 1)[1]
        fetch(url, root / "models" / name, lambda done, total: report(name, done, total), cancel)
