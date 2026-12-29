"""The list of past meetings shown on the "История" tab.

Paths are stored relative to the project folder: the whole folder is meant to be
copied to another machine (or handed to someone else), and an absolute path from
one computer means nothing on the next one.
"""
import json
import threading
from datetime import datetime
from pathlib import Path

from .paths import ROOT, SESSIONS_DIR

INDEX_PATH = SESSIONS_DIR / "index.json"
_lock = threading.Lock()

# Set when the index on disk could not be read. The old code quietly returned
# an empty list, so a single malformed byte looked exactly like "you have never
# recorded anything" - the worst possible way to present lost data.
last_load_error = ""


def _relative(path) -> str:
    path = Path(path)
    try:
        return str(path.resolve().relative_to(ROOT))
    except (ValueError, OSError):
        return str(path)


def _absolute(stored: str) -> str:
    path = Path(stored)
    return str(path if path.is_absolute() else ROOT / path)


def _load():
    global last_load_error
    SESSIONS_DIR.mkdir(exist_ok=True)
    if not INDEX_PATH.exists():
        return []
    try:
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("index.json содержит не список записей")
        last_load_error = ""
        return data
    except Exception as e:
        # Move the unreadable file aside instead of overwriting it: the session
        # files themselves are still on disk and the index can be rebuilt from
        # them, but only while the original is kept.
        backup = INDEX_PATH.with_name(
            f"index.broken-{datetime.now():%Y-%m-%d_%H-%M-%S}.json")
        try:
            INDEX_PATH.replace(backup)
            last_load_error = (f"Список записей был повреждён ({e}). "
                               f"Старый файл сохранён как {backup.name}, "
                               f"сами протоколы в папке sessions целы.")
        except Exception:
            last_load_error = f"Список записей не читается: {e}"
        return []


def _save(entries):
    INDEX_PATH.write_text(json.dumps(entries, ensure_ascii=False, indent=2),
                          encoding="utf-8")


def add_entry(title: str, local_path: str, started_at: str, ended_at: str = "",
              google_doc_url: str | None = None, audio_paths: dict | None = None,
              recording_profile_id: str | None = None, recording_local_only: bool | None = None,
              recording_doc_id: str | None = None, asr_engine: str | None = None,
              asr_engine_map: dict | None = None, asr_draft_map: dict | None = None,
              asr_runtime: str | None = None, untranscribed_batches: int | None = None):
    """Records the session. Called when it starts, so a crash mid-meeting still
    leaves the recording in the list, and again when it ends."""
    key = _relative(local_path)
    with _lock:
        entries = _load()
        # Entries written by older versions hold absolute paths; rewrite them
        # on the way past so the folder becomes portable without a migration.
        for e in entries:
            e["local_path"] = _relative(_absolute(e.get("local_path", "")))
        entry = next((e for e in entries if e.get("local_path") == key), None)
        if entry is None:
            entry = {"local_path": key}
            entries.insert(0, entry)
        entry.update({
            "title": title,
            "started_at": started_at,
            "ended_at": ended_at or entry.get("ended_at", ""),
            "google_doc_url": google_doc_url or entry.get("google_doc_url"),
            "audio_paths": audio_paths or entry.get("audio_paths") or {},
        })
        if recording_profile_id is not None:
            entry["recording_profile_id"] = recording_profile_id
            entry["recording_doc_id"] = recording_doc_id
        if recording_local_only is not None:
            entry["recording_local_only"] = recording_local_only
        if asr_engine is not None:
            entry["asr_engine"] = asr_engine
        if asr_engine_map is not None:
            entry["asr_engine_map"] = dict(asr_engine_map)
        if asr_draft_map is not None:
            entry["asr_draft_map"] = dict(asr_draft_map)
        if asr_runtime is not None:
            entry["asr_runtime"] = asr_runtime
        if untranscribed_batches is not None:
            entry["untranscribed_batches"] = int(untranscribed_batches)
        _save(entries)


def update_entry(local_path: str, **fields):
    """Adds or changes fields of an existing entry (the short protocol, the
    document it was published to, the profile used)."""
    key = _relative(local_path)
    with _lock:
        entries = _load()
        for e in entries:
            if _relative(_absolute(e.get("local_path", ""))) == key:
                e.update(fields)
                break
        _save(entries)


def list_entries():
    with _lock:
        entries = _load()
    for entry in entries:
        entry["local_path"] = _absolute(entry.get("local_path", ""))
    return entries
