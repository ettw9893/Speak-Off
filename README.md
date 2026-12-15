# My Voice Engine

Speak typed messages in our own cloned voices, with emotion, and use them in
Izabela Next. This is an early version. It is a separate program, not a fork of Izabela.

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
6. Double-click `record.bat` and record the lines (one voice per name).

## Use

| Double-click | What it does |
|---|---|
| `start.bat` | **The main window.** Starts the voice server for Izabela, shows what is ready, lets you try a voice and emotion |
| `record.bat` | Record the script lines. Saved in `voices/<your name>/` (also a button in the main window) |
| `test_voice.bat` | Make three test clips from your recordings and show how long each takes |

## Connect Izabela

1. Open `start.bat` and leave the window open. It must be running while you use Izabela.
2. In Izabela, find the **custom engine** setting and enter the address shown in the window
   (`http://127.0.0.1:3331`). Use these numbers, not the word "localhost".
3. Pick a voice in Izabela. Each person is listed as `Name` (neutral), plus
   `Name - happy`, `Name - sad` and so on for every emotion you recorded.

Emotions: if you recorded a clip for an emotion, that clip is used. If not, the
neutral clip is used and the emotion is added as a direction, like `(excited, energetic)`.

## Files

| File | What it is |
|---|---|
| `app.py` | The main window |
| `server.py` | The small local server Izabela talks to |
| `engine.py` | Finds the voices and makes the speech with llama.cpp |
| `recorder.py` | The voice recorder |
| `recording_script.json` | The lines to read |

## Not done yet

- Checking it against a real Izabela (the engine is untested there)
- Speed: each message starts the voice program, so it may take several seconds
- Training on our recordings
- Turning it into one `.exe`

Never upload voice recordings or model files to GitHub.
