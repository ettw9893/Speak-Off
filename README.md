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
6. Double-click `record.bat` and read the one passage (Stella) aloud. Use a different name for each person.

## Use

| Double-click | What it does |
|---|---|
| `MyVoiceEngine.exe` | **The main window**, as a real program (make it once with `build_exe.bat`, see below). Same as `start.bat` |
| `start.bat` | **The main window.** Starts the voice server for Izabela, shows what is ready, lets you try a voice and emotion |
| `record.bat` | Record the Stella passage. Saved in `voices/<your name>/` (also a button in the main window) |
| `test_voice.bat` | Make three test clips from your recordings and show how long each takes |

## The window

- **Left:** your voices. **Add voice** opens the recorder. New recordings appear by themselves.
- **Right:** pick a test passage (or type your own), pick an emotion, press play. The player shows the waveform;
  press the same button to stop. Playing the same message again does not make it again.
- **Voice sample** slider: how much of your recording is sent with each message (see Speed below).
- **Save preset** remembers the emotion and text for that voice.
- **Use in Izabela** copies the voice's name (for example `Me - happy`) so you can find it in Izabela's voice list.
- **Trash button** moves a voice's recordings to a `voices_trash` folder. Nothing is erased.
- **Footer:** the engine, where it runs (graphics card, mixed or processor), graphics memory in use (the whole card, all programs), and whether the model is loaded.
- Click the address at the top to copy it for Izabela's custom engine setting.

## Making the .exe

1. Double-click `build_exe.bat`. It installs PyInstaller and builds `MyVoiceEngine.exe` (a minute or two).
2. Leave `MyVoiceEngine.exe` in this folder, next to `bin`, `models` and `voices`. It looks for them next to itself.
3. Double-click it. Nobody needs Python to run it. The **Record voice** button works from the .exe too.

Windows Defender sometimes complains about a brand new single-file .exe. It is a false alarm; if it blocks it, choose "Run anyway"
or add the folder as an exclusion. Rebuild after you change any `.py` file.

## Speed (VoxCPM2 on a small graphics card)

- **Voice sample sent with each message** (main window). The model re-reads the recording for every message,
  so a shorter sample is the biggest speed-up. *Fast* (8 s, the default) cuts at a quiet moment; *Best likeness* sends 30 s.
- A warm-up line is spoken once after loading, so your first real message is not the slow one.
- `voice_engine.log` shows how long every message took compared with the length of the speech
  (for example "2.1x as long as the speech"). Use it to compare settings.
- The window warns when graphics memory is nearly full after loading. Windows can then quietly spill into system RAM,
  which is very slow. Choose **Mixed** if you see the warning. In the NVIDIA Control Panel, setting
  "CUDA - Sysmem Fallback Policy" to "Prefer No Sysmem Fallback" makes this show up as an error instead of a slowdown.
- Close browsers and other programs that use the graphics card before loading the model on a 4 GB card.
- Optional: if you have a smaller VoxCPM2 file in `models` (for example a lower quantisation), name it in
  `voices/settings.json` as `"voxcpm2_model": "thatfile.gguf"`. Smaller is faster but can sound worse.

## Keeping the voice model loaded

When `start.bat` opens, it loads the voice model once (`llama-server.exe`, in `bin`) and keeps
it loaded. The window shows **Loading...** and then **Loaded**. Wait for "Loaded" before using
Izabela. If the model cannot load, messages still work the slow way (`llama-tts.exe`).

The tickbox **"Use the processor only"** moves the model off the graphics card. It is slower,
but leaves the graphics memory free for games.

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
| `ui.py` | The dark-theme buttons, slider and waveform the window uses |
| `paths.py` | Finds the program's folder (works for the scripts and the .exe) |
| `build_exe.bat` | Builds `MyVoiceEngine.exe` |
| `backend.py` | Starts and stops the loaded voice model |
| `server.py` | The small local server Izabela talks to |
| `engine.py` | Finds the voices and makes the speech with llama.cpp |
| `recorder.py` | The voice recorder |
| `recording_script.json` | The lines to read |

## If something goes wrong

Open `voice_engine.log` (next to `start.bat`). Every message and every failure is written there,
with the reason. `llama_server.log` holds the voice model's own messages. Neither is uploaded to GitHub.

## Not done yet

- Checking it against a real Izabela (the engine is untested there)
- Speed and memory with games: measure with the model kept loaded (the speed settings above are untested on a real GTX 1650)
- Training on our recordings

Thanks to [voxcpm2-speech-server](https://github.com/sjvrensburg/voxcpm2-speech-server) (MIT),
whose notes showed how to talk to `llama-server`.

Never upload voice recordings or model files to GitHub.
