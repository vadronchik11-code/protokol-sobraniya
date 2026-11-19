"""The ready-to-run request for the short protocol.

The program does not write the protocol itself. After a meeting it prepares one
message - the profile's prompt followed by the transcript - and
  * puts it on the clipboard when the button is pressed, and
  * adds it as a new tab, named by the date, at the top of the profile's shared
    Google Document (unless the "only on this computer" switch is on).
A person then pastes the message into whichever AI they like and puts the
answer back.
"""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import google_docs, history, summarizer, prompts


@dataclass
class Result:
    text: str
    text_path: Path
    doc_url: str | None
    doc_error: str | None
    title: str


def _when(entry) -> datetime:
    try:
        return datetime.fromisoformat(entry["started_at"])
    except Exception:
        return datetime.now()


def read_transcript(local_path) -> str:
    raw = Path(local_path).read_text(encoding="utf-8")
    return summarizer._strip_transcript(raw)


def fill(text: str, profile: dict, when: datetime) -> str:
    return (text.replace("{footer}", summarizer.footer(profile))
            .replace("{host}", profile.get("host_name") or "Руководитель")
            .replace("{org}", profile.get("name", ""))
            .replace("{date}", when.strftime("%d.%m.%Y")))


def manual_prompt(transcript: str, profile: dict, when: datetime) -> str:
    """Exactly what is copied by the button and what goes into the document."""
    instructions = fill(profile.get("prompt") or prompts.preset_prompt(profile.get("style")),
                        profile, when)
    return instructions + "\n\nСтенограмма:\n\n" + transcript


def tab_title(when: datetime) -> str:
    return when.strftime("%d.%m.%Y")


def wants_doc(profile: dict, local_only: bool) -> bool:
    return bool(profile.get("shared_doc")) and google_docs.is_configured() and not local_only


def run(entry: dict, profile: dict, local_only: bool = False, on_stage=None) -> Result:
    """Builds the message, saves it beside the recording, and adds the tab."""
    stage = on_stage or (lambda _t: None)
    local = Path(entry["local_path"])
    when = _when(entry)
    title = tab_title(when)

    stage("Читаю стенограмму")
    transcript = read_transcript(local)
    if not transcript.strip():
        raise ValueError("В стенограмме нет текста — протокол делать не из чего.")
    text = manual_prompt(transcript, profile, when)

    text_path = local.with_name(local.stem + "_запрос.txt")
    text_path.write_text(text, encoding="utf-8")

    doc_url = doc_error = None
    if wants_doc(profile, local_only):
        stage("Добавляю вкладку в общий документ")
        try:
            doc_url, title = google_docs.add_tab(profile["shared_doc"], title, text)
        except Exception as e:
            doc_error = (google_docs.describe_error(e) if not isinstance(e, ValueError)
                         else str(e))
    history.update_entry(str(local), profile_id=profile["id"], summary_path=str(text_path),
                         summary_doc_url=doc_url, summary_title=title)
    return Result(text, text_path, doc_url, doc_error, title)
