"""Local, machine-specific settings.

Kept in settings.local.json next to main.py and deliberately NOT part of
anything handed to other people: it holds a link to a private Drive folder.
An environment variable of the same name wins over the file, which is handy
for trying a different folder without editing anything.
"""
import json
import os
import re

from .paths import ROOT

SETTINGS_PATH = ROOT / "settings.local.json"

DRIVE_FOLDER_KEY = "google_drive_folder"
DRIVE_FOLDER_ENV = "TELEMOST_DRIVE_FOLDER"

HOST_NAME_KEY = "host_name"
# Whoever runs the meeting gets named in the protocol and under the summary.
# It used to be one name written into the code, which was right for exactly one
# person and wrong for everyone who was handed a copy.
DEFAULT_HOST_NAME = "Руководитель"

_FOLDER_ID_RE = re.compile(r"[-\w]{25,}")


def load() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(values: dict):
    current = load()
    current.update(values)
    SETTINGS_PATH.write_text(json.dumps(current, ensure_ascii=False, indent=2),
                             encoding="utf-8")


def _profile() -> dict:
    # Imported here: profiles stores itself through this module.
    from . import profiles
    return profiles.active()


def folder_id() -> str | None:
    """The active profile's Drive folder. Accepts a full link or a bare id."""
    return extract_folder_id(raw_folder())


def set_folder(raw: str):
    from . import profiles
    profiles.update_active(folder=(raw or "").strip())


def raw_folder() -> str:
    return os.environ.get(DRIVE_FOLDER_ENV) or _profile().get("folder") or ""


def share_email() -> str:
    return (_profile().get("share_email") or "").strip()


# Devices live behind the settings button now, so the choice has to survive a
# restart - otherwise every launch would start with "ничего не выбрано" hidden
# one click away. Stored by name and audio API rather than by index: indices
# shift whenever a device appears or disappears.
DEVICE_KEYS = {"mic": "mic_device", "loop": "loop_device"}


def remembered_device(which: str):
    value = load().get(DEVICE_KEYS[which])
    if isinstance(value, list) and len(value) == 2:
        return tuple(value)
    return None


def set_remembered_device(which: str, key):
    save({DEVICE_KEYS[which]: list(key) if key else None})


LIVE_WORDS_KEY = "live_words"


def live_words() -> bool:
    return bool(load().get(LIVE_WORDS_KEY, True))


def set_live_words(on: bool):
    save({LIVE_WORDS_KEY: bool(on)})


# Missing selection defaults to Hybrid in 4.0; an explicitly unknown model is an
# error, not a silent fallback to a different engine.
ASR_ENGINE_KEY = "asr_engine"
ASR_V3 = "gigaam-v3-e2e"
ASR_V4 = "gigaam-v4-e2e"
ASR_HYBRID = "hybrid"
ASR_ENGINES = (ASR_V3, ASR_V4, ASR_HYBRID)


def resolve_asr_engine(engine_id=None) -> str:
    value = load().get(ASR_ENGINE_KEY, ASR_HYBRID) if engine_id is None else engine_id
    if value not in ASR_ENGINES:
        raise ValueError(f"Неизвестная модель распознавания: {value!r}. Выберите GigaAM v3, v4 или Hybrid.")
    return value


def asr_engine() -> str:
    return resolve_asr_engine()


def set_asr_engine(engine_id):
    if engine_id not in ASR_ENGINES:
        raise ValueError(f"Неизвестная модель распознавания: {engine_id!r}")
    save({ASR_ENGINE_KEY: engine_id})


THREADS_KEY = "cpu_threads"
THREADS_V4_KEY = "cpu_threads_v4"
THREADS_HYBRID_KEY = "cpu_threads_hybrid"


def _threads_key(engine_id=None):
    return {
        ASR_V3: THREADS_KEY,
        ASR_V4: THREADS_V4_KEY,
        ASR_HYBRID: THREADS_HYBRID_KEY,
    }[resolve_asr_engine(engine_id)]


def cpu_threads(engine_id=None) -> int:
    """0 means not measured yet, independently for v3 and v4."""
    key = _threads_key(engine_id)
    try:
        return max(0, int(load().get(key, 0)))
    except (TypeError, ValueError):
        return 0


def set_cpu_threads(n: int, engine_id=None):
    save({_threads_key(engine_id): max(0, int(n))})


ASR_RUST_KEY = "asr_rust_verified"


def use_verified_rust() -> bool:
    """Enable native runtime only after a local parity and safety check."""
    return load().get(ASR_RUST_KEY, True) is True


LOCAL_ONLY_KEY = "local_only"


def local_only() -> bool:
    """The "X" switch: nothing goes to Google, the work stays on this computer."""
    return bool(load().get(LOCAL_ONLY_KEY, True))


def set_local_only(on: bool):
    save({LOCAL_ONLY_KEY: bool(on)})


def host_name() -> str:
    """Whoever runs the meeting, per active profile."""
    return (_profile().get("host_name") or "").strip() or DEFAULT_HOST_NAME


def set_host_name(name: str):
    from . import profiles
    profiles.update_active(host_name=(name or "").strip())


def extract_folder_id(raw: str) -> str | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    if "/folders/" in raw:
        raw = raw.split("/folders/", 1)[1]
    raw = raw.split("?")[0].split("/")[0]
    m = _FOLDER_ID_RE.search(raw)
    return m.group(0) if m else None
