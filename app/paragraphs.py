"""Glues recognised fragments into readable paragraphs.

Lifted out of SessionWriter so the same logic serves two callers with different
needs: the live recording, where fragments arrive a few seconds at a time and
out of order between channels, and the final pass, where a whole meeting is
re-recognised from the saved audio in one go.

The rules are the same either way - same speaker, small enough gap, sentence not
already finished - but the boundary repairs below only make sense live.
"""
from datetime import datetime

PARAGRAPH_GAP = 2.5
SENTENCE_END_GAP = 1.2
# A monologue with no pause longer than PARAGRAPH_GAP used to become a single
# wall of text. Long paragraphs are split on the next fragment regardless.
MAX_PARAGRAPH_CHARS = 900
_SENTENCE_ENDINGS = (".", "!", "?", "…", ":")


def drop_boundary_repeat(prev_text: str, text: str) -> str:
    """A word straddling a batch boundary can be recognised in both halves."""
    prev_words = prev_text.rstrip(".,!?;: ").split()
    new_words = text.split()
    if not prev_words or not new_words:
        return text
    for n in (2, 1):
        if len(prev_words) >= n and len(new_words) >= n:
            tail = [w.strip(".,!?;:").lower() for w in prev_words[-n:]]
            head = [w.strip(".,!?;:").lower() for w in new_words[:n]]
            if tail == head and all(len(w) > 2 for w in tail):
                return " ".join(new_words[n:])
    return text


def decapitalize(text: str) -> str:
    """Each batch is recognised independently, so it starts with a capital even
    mid-sentence. Lower it when gluing onto an unfinished sentence."""
    words = text.split(" ", 1)
    first = words[0]
    if len(first) > 1 and first[0].isupper() and first[1:].islower():
        return " ".join([first[0].lower() + first[1:]] + words[1:])
    return text


class Paragraph:
    def __init__(self, speaker, text, start_wall, start_audio, end_audio):
        self.speaker = speaker
        self.text = text
        self.start_wall = start_wall
        self.start_audio = start_audio
        self.end_audio = end_audio

    def render(self, speaker_names=None):
        name = (speaker_names or {}).get(self.speaker, self.speaker)
        return f"[{self.start_wall.strftime('%H:%M:%S')}] {name}: {self.text}"


class ParagraphBuilder:
    """Ordered list of paragraphs, built one fragment at a time.

    add() returns ("new" | "update", at_end) so a caller can refresh a view
    incrementally; the final pass simply ignores the return value.
    """

    def __init__(self, paragraph_gap=PARAGRAPH_GAP, sentence_end_gap=SENTENCE_END_GAP,
                 max_chars=MAX_PARAGRAPH_CHARS, fix_boundaries=True):
        # fix_boundaries repairs artefacts of short live batches: a capital in
        # the middle of a sentence, and a word recognised twice across a cut.
        # In the final pass the batches are long and cut in silence, so these
        # repairs have nothing to fix and could eat a genuine repetition.
        self.paragraph_gap = paragraph_gap
        self.sentence_end_gap = sentence_end_gap
        self.max_chars = max_chars
        self.fix_boundaries = fix_boundaries
        self.paragraphs: list[Paragraph] = []

    def add(self, speaker, text, start_wall, start_audio, end_audio,
            continues_previous=False):
        text = (text or "").strip()
        if not text:
            return None, True
        idx = self._insert_position(start_audio)
        prev = self.paragraphs[idx - 1] if idx > 0 else None
        appended_at_end = idx == len(self.paragraphs)

        merge = False
        if prev is not None and prev.speaker == speaker and len(prev.text) < self.max_chars:
            if continues_previous:
                merge = True
            else:
                gap = start_audio - prev.end_audio
                if 0 <= gap <= self.paragraph_gap:
                    ends_sentence = prev.text.rstrip().endswith(_SENTENCE_ENDINGS)
                    merge = not (ends_sentence and gap > self.sentence_end_gap)

        if merge:
            joiner = prev.text.rstrip()
            # No punctuation is invented here. This engine already writes its
            # own, and adding a period at a batch boundary produced sentences
            # broken in half ("спикеров. до конца недели").
            if self.fix_boundaries:
                if joiner and not joiner.endswith(_SENTENCE_ENDINGS):
                    text = decapitalize(text)
                text = drop_boundary_repeat(joiner, text)
            prev.text = f"{joiner} {text}".strip()
            prev.end_audio = max(prev.end_audio, end_audio)
            return "update", idx == len(self.paragraphs)

        self.paragraphs.insert(idx, Paragraph(speaker, text, start_wall,
                                              start_audio, end_audio))
        return "new", appended_at_end

    def _insert_position(self, start_audio):
        lo, hi = 0, len(self.paragraphs)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.paragraphs[mid].start_audio <= start_audio:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def lines(self, speaker_names=None):
        return [p.render(speaker_names) for p in self.paragraphs]


def build(turns, epoch: datetime, fix_boundaries=False, **kwargs):
    """Paragraphs out of a finished list of (speaker, text, start, end) turns."""
    from datetime import timedelta
    builder = ParagraphBuilder(fix_boundaries=fix_boundaries, **kwargs)
    for turn in sorted(turns, key=lambda t: t.start):
        builder.add(turn.speaker, turn.text, epoch + timedelta(seconds=turn.start),
                    turn.start, turn.end)
    return builder
