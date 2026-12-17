"""Where HumAlong keeps its files.

Run from source: everything next to the code (data\\).
Installed (Setup.exe): the program folder is read-only territory, so settings, saved lyrics
and the optional GPU pack go to %APPDATA%\\HumAlong instead.
"""
import os
import sys
from pathlib import Path

VERSION = "1.2.2"
FROZEN = getattr(sys, "frozen", False)

# Read-only files shipped with the app (icon)
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))

if FROZEN:
    DATA = Path(os.environ.get("APPDATA") or Path.home()) / "HumAlong"
else:
    DATA = Path(__file__).resolve().parent / "data"

CACHE = DATA / "cache"
GPU_DIR = DATA / "gpu"
SETTINGS_FILE = DATA / "settings.json"
