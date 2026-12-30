# Speak-Off

Speak typed messages in your own cloned voice and use it in
[Izabela Next](https://github.com/nature-heart-software/izabela). It is a separate program, not a fork of Izabela.
Windows only. Early version: expect rough edges.

## Choose an engine

| Engine | Quality | Speed | Needs |
|---|---|---|---|
| **Pocket TTS** | basic | fastest (runs on the processor) | nothing special |
| **Qwen3-TTS 0.6B** | good | medium | NVIDIA, Intel Arc/AMD (Vulkan) or processor |
| **VoxCPM2** | best, can follow emotions like "(happy)" | slowest | 8 GB NVIDIA works well; a 4 GB card works but slowly |

Qwen3-TTS works only from your recorded clips for emotion; it cannot be told "(happy)" in the text.

## Quick setup

Open `SpeakOff.exe` and press **Get engines** (it opens by itself the first time), then **Install**.
It downloads the files into `bin` and `models`. Qwen3-TTS also needs its program: run `setup_qwencpp.bat`
once, or set `QWEN_RELEASE` in `downloader.py` before building the .exe.

## Manual setup (Windows)

1. Install Python from python.org (tick "Add python.exe to PATH").
2. Download this repository (green **Code** button, then **Download ZIP**) and unzip it.
3. Make two folders inside it: `bin` and `models`.
4. Set up the engine(s) you want:

**Pocket TTS and VoxCPM2 (llama.cpp)**
- From https://github.com/ggml-org/llama.cpp/releases unzip into `bin` (we tested b13171 CUDA and b13559 Vulkan):
  - NVIDIA card: the Windows x64 **CUDA** zip and the matching `cudart` zip
  - Intel Arc or AMD: the Windows x64 **Vulkan** zip
- VoxCPM2: from https://huggingface.co/moonbox-dev/VoxCPM2-GGUF put `voxcpm2-Q6_K.gguf` and `mmproj-voxcpm2-F16.gguf` in `models`.
  Smaller files (Q5_K_M, Q4_K_M) are faster on small cards; name one in `voices/settings.json` with `"voxcpm2_model"`.
- Pocket TTS: put `pocket-tts-en.gguf` and `mmproj-pocket-tts-en.gguf` in `models`.

**Qwen3-TTS (qwentts.cpp)**
- Install once: Git, Visual Studio Build Tools (C++ workload and "C++ CMake tools"), and either the
  **CUDA Toolkit** (NVIDIA) or the **Vulkan SDK** (Intel/AMD). The script prints the install command if one is missing.
- Double-click `setup_qwencpp.bat` (or run it as `setup_qwencpp.bat vulkan`, `... cuda` or `... cpu`).
  It builds the program into `bin\qwen` (10 to 30 minutes) and downloads the models into `models`.
  Without a word after it, it uses CUDA if it finds an NVIDIA card, otherwise Vulkan.
- The model is **Q8_0**. On Intel Arc the smaller `Q4_K_M` file gave wrong output (it never stopped talking). If you
  have several files in `models`, `Q8_0` is used first; force one with `"qwen_talker"` / `"qwen_codec"` in `voices/settings.json`.

## Record your voice

- `auto_record.bat`: hands-free. Reads the Harvard sentences in `harvard.txt` three at a time. Space starts and pauses, R redoes.
  Aim for about 10 minutes. It saves short clips with exact transcripts, which suits Qwen3-TTS best.
- `record.bat` (or **Add voice** in the window): read the Stella passage once.

Qwen3-TTS picks a clip of about 4 to 12 seconds whose transcript matches its length. A single long clip
(like the 18 second Stella passage) can make it talk without stopping, so record a few short ones too.
Recordings go in `voices/<your name>/`. Each needs its `.txt` transcript next to it (the recorders make it).

## Use

Double-click `start.bat` (or `SpeakOff.exe`, see below). The window has:

- **Left:** your voices. **Right:** pick a test passage or type your own, pick an emotion, press play.
- Footer: **Engine** (Pocket / Qwen3-TTS / VoxCPM2) and **Device** (graphics card, mixed, or processor; Qwen has no mixed).
  Loading takes a while; wait for "loaded" before using Izabela.
- **Voice sample** slider (llama.cpp engines): how much of your recording is sent with each message. Shorter is faster.
- **Use in Izabela** copies the voice's name (for example `Me - happy`) so you can find it in Izabela's voice list.
- **Save preset** remembers emotion and text per voice. **Trash** moves a voice's recordings to `voices_trash` (nothing is erased).
- Click the address at the top to copy it.

## Connect Izabela

1. Keep the Speak-Off window open while you use Izabela.
2. In Izabela's **Custom engine** settings: **API Endpoint** `http://127.0.0.1:3331` (use these numbers, not "localhost"),
   **API Key** empty, **Stream audio** off.
3. Pick a voice. Each person is listed as `Name`, plus `Name - happy`, `Name - sad` and so on for each emotion you recorded.

If you recorded a clip for an emotion, it is used. If not, the neutral clip is used and (VoxCPM2 only) the emotion is added as a
direction like `(excited, energetic)`.

## Making the .exe

Double-click `build_exe.bat`, then keep `SpeakOff.exe` in this folder next to `bin`, `models` and `voices`.
Windows Defender may complain about a new single-file .exe; choose "Run anyway". Rebuild after changing any `.py` file.

## Settings (`voices/settings.json`)

The window writes `engine`, `mode` and `reference`. Others you can add by hand (keep the commas right):

| Key | What it does |
|---|---|
| `voxcpm2_model` | Use a different VoxCPM2 file from `models` |
| `qwen_talker`, `qwen_codec` | Force a Qwen model file |
| `qwen_language` | Qwen language, default `"English"` |
| `qwen_clip` | Force which clip in the voice folder Qwen uses, e.g. `"harvard_003.wav"` |
| `qwen_args` | Extra options for `tts-server.exe` (e.g. `--no-fa`) |
| `qwen_output_rate` | `24000` to turn off the 48 kHz conversion of Qwen audio |

## If something goes wrong

- `voice_engine.log`: every message and failure, with timings. `llama_server.log` / `qwen_server.log`: the model's own messages.
- `last_speech_raw.wav` and `last_speech.wav` (Qwen): the last take, as made and as played.
- Qwen never stops talking ("Odd take" in the log): use the Q8_0 model and short, clean clips (see above).
- Slow on a small graphics card: close other programs that use the card, choose **Mixed** (VoxCPM2) or a smaller file.
- Never upload recordings or model files to GitHub.

## Files

| File | What it is |
|---|---|
| `start.bat`, `app.py`, `ui.py` | The main window |
| `backend.py` | Starts and stops the voice model |
| `engine.py` | Finds voices and makes the speech |
| `server.py` | The local server Izabela talks to |
| `paths.py` | Finds the program's folder (scripts and .exe) |
| `recorder.py`, `record.bat`, `recording_script.json` | The Stella recorder |
| `auto_recorder.py`, `auto_record.bat`, `harvard.txt` | The hands-free recorder |
| `health.py`, `panels.py` | File checks, engine controls, graphics memory warning |
| `player.py` | Plays generated audio: pause, resume, click to seek |
| `logs.py` | The **Logs** drawer and diagnostics |
| `voices_ui.py` | Voice cards, search, preset export/import. Right-click a voice to make it the default |
| `studio.py`, `audio_import.py` | Testing tools and audio import |
| `downloader.py`, `get_engines.py` | The **Get engines** window |
| `setup_qwencpp.bat` | Builds and installs the Qwen3-TTS engine |
| `build_exe.bat` | Builds `SpeakOff.exe` |
| `training/` | Experimental voice training (below) |

## Training (experimental)

The `training/` folder fine-tunes VoxCPM2 (a LoRA) on your recordings. It works on its own (needs an 8 GB NVIDIA card and Python 3.10 or 3.11),
but **the main window cannot use a trained voice yet**. Order: `training\setup_train.bat`, then
`py training\make_manifest.py "Name"`, `training\train.bat Name`, `training\test_lora.bat`. Results are in `lora_ckpt` and `lora_tests`.

## Not done yet

- Checking against a real Izabela in more setups
- Using trained voices in the window
- Speed on small graphics cards (a GTX 1650 4 GB runs VoxCPM2 slowly)

## Credits

[llama.cpp](https://github.com/ggml-org/llama.cpp), [qwentts.cpp](https://github.com/ServeurpersoCom/qwentts.cpp) (MIT),
[voxcpm2-speech-server](https://github.com/sjvrensburg/voxcpm2-speech-server) (MIT; showed how to talk to `llama-server`),
[VoxCPM](https://github.com/OpenBMB/VoxCPM) and Qwen3-TTS.
