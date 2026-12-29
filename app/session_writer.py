import threading
from datetime import datetime

from .paragraphs import ParagraphBuilder
from .paths import SESSIONS_DIR


class SessionWriter:
    """Keeps the live transcript file in step with what has been recognised.

    The paragraph logic itself lives in ParagraphBuilder, which the final pass
    reuses; this class only adds the file on disk and the events the window
    listens to.

    The two channels are transcribed out of order (whichever finishes first),
    so paragraphs are inserted by audio timestamp rather than appended.

    on_event(kind, payload): "new"/"update" carry a rendered line, "rebuild"
    carries the full list of lines (used when an insert lands mid-transcript).
    """

    def __init__(self, on_event=None):
        SESSIONS_DIR.mkdir(exist_ok=True)
        now = datetime.now()
        self.started_at = now
        self.title = f"Протокол собрания {now.strftime('%d.%m.%Y')}"
        # The live transcript document is not the protocol: the finished one
        # takes the "Протокол собрания <дата>" name, so this one says what it is.
        self.doc_title = f"Стенограмма {now.strftime('%d.%m.%Y %H.%M')}"
        self.path = SESSIONS_DIR / f"protocol_{now.strftime('%Y-%m-%d_%H-%M-%S')}.txt"
        self._builder = ParagraphBuilder(fix_boundaries=True)
        self._lock = threading.Lock()
        self._on_event = on_event
        self._closed_note = None
        self._write_file()

    def add_utterance(self, speaker, text, start_wall, start_audio_time, end_audio_time,
                      continues_previous=False):
        with self._lock:
            kind, at_end = self._builder.add(
                speaker, text, start_wall, start_audio_time, end_audio_time,
                continues_previous=continues_previous)
            if kind is None:
                return
            if at_end:
                # Both a new paragraph and an updated one are the last line.
                payload = self._builder.paragraphs[-1].render()
            else:
                # An insert landed in the middle, so line-by-line updates would
                # no longer line up with the widget.
                kind, payload = "rebuild", self._builder.lines()
            self._write_file()

        if self._on_event:
            self._on_event(kind, payload)

    def _write_file(self):
        lines = [self.title, "=" * len(self.title), ""]
        lines.extend(self._builder.lines())
        if self._closed_note:
            lines.extend(["", self._closed_note])
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def save_corrected(self, lines):
        """Replaces the body with a human-edited version.

        The machine's own version is kept as a sibling file: the edited text
        is what you want day to day, but if a correction went wrong mid-meeting
        there is still something to fall back on.
        """
        with self._lock:
            raw_path = self.path.with_name(self.path.stem + "_исходный.txt")
            if not raw_path.exists():
                raw_path.write_text(self.path.read_text(encoding="utf-8"), encoding="utf-8")

            body = [ln for ln in lines if ln.strip()]
            out = [self.title, "=" * len(self.title), ""] + body
            if self._closed_note:
                out.extend(["", self._closed_note])
            self.path.write_text("\n".join(out) + "\n", encoding="utf-8")

    def close(self, note=None):
        ended = datetime.now()
        with self._lock:
            self._closed_note = note or f"--- окончание записи {ended.strftime('%H:%M:%S')} ---"
            self._write_file()
        return ended
