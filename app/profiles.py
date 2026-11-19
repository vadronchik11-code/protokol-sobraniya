"""Profiles: one per organisation.

Each profile carries its own host name, protocol prompt, glossary and Google
document, so switching from one organisation to another changes the whole
approach with one click. Profiles can be exported to a file and imported on
another computer (the document link is deliberately left out of exports).

Stored in settings.local.json (not shared, not bundled) under "profiles", with
the current one under "active_profile". A fresh installation has exactly one
profile, "Универсальный", that is tied to nobody.
"""
import json
import re
import uuid

from . import prompts, settings
from .paths import ROOT

PROFILES_KEY = "profiles"
ACTIVE_KEY = "active_profile"
EXPORT_FORMAT = "protokol-sobraniya-profile"

NEW_PROFILE = {
    "name": "Новая организация",
    "host_name": "",
    # One shared document per organisation: every meeting adds a tab named by
    # its date at the top, holding the ready-to-run request for the AI.
    "shared_doc": "",
    # A folder, and an address to share with, for the optional live
    # transcript document that is filled while the meeting runs.
    "folder": "",
    "share_email": "",
    "style": prompts.DEFAULT_STYLE,
    "prompt": "",
    "glossary_file": "",
    "auto_protocol": True,
    "live_doc": False,
}

# What travels in an export: everything about the approach, nothing about
# whose Google account or folder it was.
EXPORTED = ("name", "host_name", "style", "prompt", "auto_protocol", "live_doc")


def _new_id(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return f"{base[:16] or 'org'}-{uuid.uuid4().hex[:6]}"


def _raw() -> dict:
    return settings.load()


PRESET_NAME = "preset_profile.json"


def _preset_file():
    """An exported profile shipped beside the program by a special installer."""
    from .paths import BUNDLE
    for folder in (ROOT, BUNDLE):
        f = folder / PRESET_NAME
        if f.exists():
            return f
    return None


def _first_profile(raw: dict) -> dict:
    preset = _preset_file()
    if preset is not None:
        try:
            data = json.loads(preset.read_text(encoding="utf-8"))
            if data.get("format") == EXPORT_FORMAT:
                src = data.get("profile") or {}
                first = dict(NEW_PROFILE)
                first.update({k: src[k] for k in EXPORTED if k in src})
                first["id"] = "preset"
                if not first.get("prompt"):
                    first["prompt"] = prompts.preset_prompt(first.get("style"))
                text = data.get("glossary") or ""
                if text:
                    target = glossary_path(first)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.exists():
                        target.write_text(text, encoding="utf-8")
                return first
        except (OSError, ValueError):
            pass
    first = dict(NEW_PROFILE)
    first.update({
        "id": "universal",
        "name": "Универсальный",
        "prompt": prompts.preset_prompt(prompts.DEFAULT_STYLE),
    })
    return first


def all_profiles() -> list[dict]:
    raw = _raw()
    items = raw.get(PROFILES_KEY)
    if not items:
        items = [_first_profile(raw)]
        settings.save({PROFILES_KEY: items, ACTIVE_KEY: items[0]["id"]})
    out = []
    for p in items:
        full = dict(NEW_PROFILE)
        full.update(p)
        if not full.get("prompt"):
            full["prompt"] = prompts.preset_prompt(full.get("style"))
        out.append(full)
    return out


def get(profile_id: str) -> dict | None:
    return next((p for p in all_profiles() if p["id"] == profile_id), None)


def active() -> dict:
    items = all_profiles()
    wanted = _raw().get(ACTIVE_KEY)
    return next((p for p in items if p["id"] == wanted), items[0])


def set_active(profile_id: str):
    if get(profile_id):
        settings.save({ACTIVE_KEY: profile_id})


def _store(items: list[dict]):
    settings.save({PROFILES_KEY: items})


def update(profile_id: str, **fields):
    items = all_profiles()
    for p in items:
        if p["id"] == profile_id:
            p.update(fields)
    _store(items)


def update_active(**fields):
    update(active()["id"], **fields)


def glossary_path(profile: dict):
    """Each profile has its own dictionary file."""
    rel = profile.get("glossary_file") or f"profiles/{profile['id']}/glossary.txt"
    return ROOT / rel


def create(name: str, copy_from: str | None = None, **fields) -> dict:
    items = all_profiles()
    base = dict(NEW_PROFILE)
    src = next((p for p in items if p["id"] == copy_from), None)
    if src:
        base.update(src)
        # A copy keeps the approach but not the document: two profiles writing
        # into one document would mix up their tabs.
        base["shared_doc"] = ""
    base.update({"id": _new_id(name), "name": name.strip() or NEW_PROFILE["name"],
                 "glossary_file": ""})
    base.update(fields)
    if not base.get("prompt"):
        base["prompt"] = prompts.preset_prompt(base.get("style"))
    items.append(base)
    _store(items)
    # A copy starts with the same dictionary, then diverges.
    if src:
        try:
            gp = glossary_path(src)
            if gp.exists():
                target = glossary_path(base)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(gp.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass
    return base


def delete(profile_id: str) -> bool:
    items = all_profiles()
    if len(items) <= 1:
        return False
    items = [p for p in items if p["id"] != profile_id]
    _store(items)
    if _raw().get(ACTIVE_KEY) == profile_id:
        settings.save({ACTIVE_KEY: items[0]["id"]})
    return True


def export_profile(profile_id: str) -> dict:
    p = get(profile_id)
    if p is None:
        raise KeyError(profile_id)
    gp = glossary_path(p)
    glossary_text = gp.read_text(encoding="utf-8") if gp.exists() else ""
    return {"format": EXPORT_FORMAT, "version": 1,
            "profile": {k: p[k] for k in EXPORTED}, "glossary": glossary_text}


def import_profile(data: dict) -> dict:
    """Creates a new profile from an exported file. Raises ValueError for a
    file that is not one."""
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValueError("Это не файл профиля «Протокола собрания».")
    src = data.get("profile") or {}
    fields = {k: src[k] for k in EXPORTED if k in src and k != "name"}
    p = create(str(src.get("name") or "Импортированный профиль"), **fields)
    text = data.get("glossary") or ""
    if text:
        target = glossary_path(p)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return p


def dump_export(profile_id: str, path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(export_profile(profile_id), f, ensure_ascii=False, indent=2)


def load_export(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return import_profile(json.load(f))
