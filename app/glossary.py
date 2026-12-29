"""Corrects recognised text against a list of known words.

The engine takes no prompt or hotword list, so names and in-house jargon cannot
be biased during recognition. The only remaining lever is fixing the output
afterwards, which is what this does. The final pass re-reads this file and
applies it to whole phrases, so adding a name here also repairs meetings that
were recorded before it was added.

File format (glossary.txt next to main.py), one rule per line:

    Название организации        - correct spelling; close matches are snapped to it
    Иванов
    тим лид = тимлид            - explicit replacement, left side is what the
    Some Org = Название           recogniser produces, right side what to write
    # lines starting with # are comments

Explicit rules are applied first and literally. Everything else is used for
fuzzy matching, which only fires on a close-but-not-exact match, so ordinary
words are left alone.
"""
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from .paths import BUNDLE, ROOT

GLOSSARY_PATH = ROOT / "glossary.txt"   # the file older versions used

STARTER = (
    "# Словарь терминов для исправления распознавания.\n"
    "#\n"
    "# Строка без \"=\" — правильное написание. Похожие слова будут к нему подтянуты.\n"
    "# Строка с \"=\"  — прямая замена: слева то, что слышит программа, справа что писать.\n"
    "# Строка с \"#\"  — комментарий.\n"
    "#\n"
    "# Примеры (уберите # и впишите свои):\n"
    "# Название организации\n"
    "# тим лид = тимлид\n"
)

# Below this similarity a word is considered a different word, not a typo.
FUZZY_THRESHOLD = 0.84
# Short words collide too easily ("дом" vs "том"), so they are only ever fixed
# by an explicit rule.
MIN_FUZZY_LEN = 5

# Digits are part of a word, not a boundary: group names like "3БВ" exist, and
# excluding digits meant such an entry could never match anything.
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)
_DIGITS_ONLY_RE = re.compile(r"^\d+$")
_LATIN_RE = re.compile(r"^[A-Za-z][A-Za-z\-']*$")


def _normalise(word: str) -> str:
    word = unicodedata.normalize("NFKC", word).lower()
    return word.replace("ё", "е")


# Russian inflectional endings are built from these; stripping them leaves a
# stem stable enough to compare across cases ("Сигма"/"Сигме" -> "сигм").
_ENDING_CHARS = "аеиоуыэюяйьъ"


def _stem(word: str) -> str:
    stem = word
    for _ in range(3):
        if len(stem) > 3 and stem[-1] in _ENDING_CHARS:
            stem = stem[:-1]
        else:
            break
    return stem


class Glossary:
    def __init__(self, replacements=None, terms=None):
        self.replacements = replacements or {}   # normalised phrase -> output
        self.terms = terms or []                 # canonical spellings
        self._term_index = {_normalise(t): t for t in self.terms}

    def __bool__(self):
        return bool(self.replacements or self.terms)

    @property
    def size(self) -> int:
        return len(self.replacements) + len(self.terms)

    @classmethod
    def load(cls, path=GLOSSARY_PATH):
        path = Path(path)
        if not path.exists():
            return cls()
        replacements, terms = {}, []
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                wrong, _, right = line.partition("=")
                wrong, right = wrong.strip(), right.strip()
                if wrong and right:
                    replacements[_normalise(wrong)] = right
            else:
                terms.append(line)
        return cls(replacements, terms)

    def apply(self, text: str) -> str:
        if not text or not self:
            return text
        text = self._apply_replacements(text)
        if self.terms:
            text = self._apply_fuzzy(text)
        return text

    def _apply_replacements(self, text: str) -> str:
        # Longest first, so a multi-word rule wins over a single-word one that
        # happens to be contained in it.
        for phrase in sorted(self.replacements, key=len, reverse=True):
            pattern = re.compile(
                r"(?<!\w)" + re.escape(phrase).replace(r"\ ", r"\s+") + r"(?!\w)",
                re.IGNORECASE)
            text = pattern.sub(lambda m: self._match_case(m.group(0),
                                                           self.replacements[phrase]), text)
        return text

    def _apply_fuzzy(self, text: str) -> str:
        def fix(match):
            word = match.group(0)
            return self._fix_word(word)

        return _WORD_RE.sub(fix, text)

    def _fix_word(self, word: str) -> str:
        """Compares stems, never whole words, and keeps the ending intact.

        Russian declines everything, so "в Сигме" and "у Техконнекта" are
        correct and must survive untouched. Comparing a fixed number of leading
        characters is not enough - for "Ткачевой" against "Ткачева" the ending
        lines up against the stem and the word gets "corrected" into nonsense.
        Stripping the inflectional ending off both sides first avoids that: if
        the stems match, the word is simply a declined form and is left alone.
        """
        if _DIGITS_ONLY_RE.match(word):
            return word  # a number is never a misheard name
        is_latin = bool(_LATIN_RE.match(word))
        norm = _normalise(word)
        if norm in self._term_index:
            return word

        min_len = 4 if is_latin else MIN_FUZZY_LEN
        if len(norm) < min_len:
            return word
        threshold = 0.72 if is_latin else FUZZY_THRESHOLD

        word_stem = _stem(norm)
        best_term, best_stem_len, best_score = None, 0, 0.0
        for norm_term, original in self._term_index.items():
            term_stem = _stem(norm_term)
            if len(term_stem) < 3:
                continue
            if word_stem == term_stem:
                return word  # same stem - a legitimate inflected form
            if abs(len(term_stem) - len(word_stem)) > 2:
                continue
            score = SequenceMatcher(None, word_stem, term_stem).ratio()
            if score > best_score:
                best_term, best_stem_len, best_score = original, len(term_stem), score

        if best_term is None or best_score < threshold:
            return word

        # The ending is whatever follows the term's stem, not the word's own:
        # endings like "-ом" or "-ами" end in a consonant and survive stemming,
        # so measuring from the word's stem would silently swallow them.
        ending = word[best_stem_len:] if len(word) > best_stem_len else ""
        stem_out = best_term[:best_stem_len]
        replacement = stem_out if is_latin else self._match_case(word, stem_out)
        return replacement + ending

    @staticmethod
    def _match_case(source: str, replacement: str) -> str:
        if source.isupper() and len(source) > 1:
            return replacement.upper()
        if source[:1].isupper():
            return replacement[:1].upper() + replacement[1:]
        return replacement


def _profile_path():
    """The active profile's own dictionary."""
    try:
        from . import profiles
        return profiles.glossary_path(profiles.active())
    except Exception:
        return GLOSSARY_PATH


def ensure_file() -> Path:
    """Makes sure there is a dictionary the person can open and edit."""
    target = _profile_path()
    if target.exists():
        return target
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(STARTER, encoding="utf-8")
    except OSError:
        pass
    return target


def load(path=None) -> Glossary:
    return Glossary.load(_profile_path() if path is None else path)
