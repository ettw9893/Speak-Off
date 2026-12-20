"""Where the program's folder is. Works both as scripts and as the built .exe.

As scripts, it is the folder the .py files are in.
As MyVoiceEngine.exe, it is the folder the .exe is in (NOT the temporary
folder the .exe unpacks itself into), so bin, models and voices are found
next to the .exe.
"""
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    APP_DIR = Path(sys.executable).resolve().parent
else:
    APP_DIR = Path(__file__).resolve().parent


def bundled(name):
    """A file packed inside the .exe (or next to the scripts when not built)."""
    base = Path(getattr(sys, "_MEIPASS", APP_DIR))
    return base / name
