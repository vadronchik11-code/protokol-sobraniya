"""Helpers for the short protocol request: the footer and transcript cleanup.

The prompt itself lives in the profile (see prompts.py and profiles.py) and the
whole flow in autoprotocol.py.
"""
# The host signs the summary, so the name comes from the profile rather than
# from here: a copy handed to someone else used to sign itself with the
# original author's name no matter who had actually run the meeting.
# The name stays in the nominative and is set off by a separator: Russian would
# want it in the genitive ("протокола Льва"), and an arbitrary name entered by
# an arbitrary person cannot be declined correctly.
FOOTER_TEMPLATE = ("**возможны ошибки, было сделано с помощью Авто протокола"
                   " · ведущий: {name}**")


def footer(profile: dict | None = None) -> str:
    from . import settings
    name = ((profile or {}).get("host_name") or "").strip() or (
        "Руководитель" if profile is not None else settings.host_name())
    return FOOTER_TEMPLATE.format(name=name)


def _strip_transcript(raw: str) -> str:
    """Drops the header and the technical footer lines."""
    lines = []
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("=") or s.startswith("---"):
            continue
        if s.startswith("Протокол собрания "):
            continue
        lines.append(s)
    return "\n".join(lines)
