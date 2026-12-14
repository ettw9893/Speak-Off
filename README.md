# My Voice Engine

Clone our own voices and, later, use them in Izabela Next. This is an early version.

## Set up (Windows)

1. Install Python from python.org.
2. Download this repository (green **Code** button, then **Download ZIP**) and unzip it.
3. Make two folders inside it: `bin` and `models`.
4. From https://github.com/ggml-org/llama.cpp/releases (build b12621 or newer), unzip into `bin`:
   - NVIDIA card: the Windows x64 CUDA zip and the matching `cudart` zip
   - Intel Arc: the Windows Vulkan zip
5. From https://huggingface.co/moonbox-dev/VoxCPM2-GGUF, put into `models`:
   - `voxcpm2-Q6_K.gguf`
   - `mmproj-voxcpm2-F16.gguf`

## Use

| Double-click | What it does |
|---|---|
| `record.bat` | Record the script lines. Saved in `voices/<your name>/` |
| `test_voice.bat` | Make three test clips from your recordings |
| `start.bat` | Show what is ready and whether Izabela is running |

## Files

| File | What it is |
|---|---|
| `app.py` | The status window |
| `recorder.py` | The voice recorder |
| `recording_script.json` | The lines to read |

## Not done yet

- Connecting to Izabela
- Training on our recordings

Never upload voice recordings or model files to GitHub.
