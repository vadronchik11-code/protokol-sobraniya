"""Where the program's own files live.

Packaged, the code runs from inside _internal while everything the program
writes - recordings, models, settings - has to sit next to the executable where
a person can find it and where it survives a reinstall. Computing the root from
__file__ puts all of that inside the bundle instead, which is both invisible and
(under Program Files) unwritable, so it is computed once here and imported.

ROOT   - next to the program; models, sessions, settings, log.
BUNDLE - read-only files shipped inside the build (icon, starter dictionary).
"""
import sys
from pathlib import Path


def _base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


ROOT = _base()
BUNDLE = Path(getattr(sys, "_MEIPASS", ROOT))
MODELS_DIR = ROOT / "models"
SESSIONS_DIR = ROOT / "sessions"
