"""Entry point.

There is no console in the finished program, so a crash would otherwise be a
window that simply vanishes. Anything uncaught is written to log.txt next to the
program and shown in a message box, which is the difference between "it broke"
and a report that can be acted on.
"""
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
LOG_PATH = ROOT / "log.txt"


def _report(text: str):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{text}\n")
    except Exception:
        pass
    try:
        # Plain Win32 box: it works even when the GUI toolkit is what failed.
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            0,
            f"{text.strip().splitlines()[-1]}\n\nПодробности записаны в {LOG_PATH.name}",
            "Протокол собрания — ошибка",
            0x10)  # MB_ICONERROR
    except Exception:
        pass


def _hook(exc_type, exc, tb):
    _report("".join(traceback.format_exception(exc_type, exc, tb)))


def main():
    sys.excepthook = _hook
    try:
        from app.gui import main as run
        run()
    except Exception:
        _report(traceback.format_exc())
        raise SystemExit(1)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--probe-recording":
        from app.recording_probe import child
        raise SystemExit(child(sys.argv[2:]))
    main()
