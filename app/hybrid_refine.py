"""Conservative, local text-only evidence for hybrid ASR.

A hypothesis is not evidence that the audio actually contained a word.
No model inference, file reads, networking, fuzzy matching, automatic
alternative selection, or statistical confidence scores are performed here.
Compare alternatives only if the caller confirms identical audio coverage.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
import re
import unicodedata


_WORD = re.compile(r"[^\W_]+", re.UNICODE)
_BOUND = r"[\w\u2010\u2011\-']"
_DIGITS = re.compile(r"(?:[+\-\u2212][ \t]*)?\d+(?:[.,:/\-\u2013\u2014]\d+)*")
_SYMBOLS = re.compile(r"[%‰₽$€£№]")
_ACRONYM = re.compile(r"(?<![\w-])[A-ZА-ЯЁ0-9]{2,12}(?![\w-])")
# Representative safeguards, not a complete Russian semantic parser.
_NUMBER_WORDS = set("""
ноль нуль нуля нулю нулём нулем
один одна одно одну одни одного одной одному одним одних одними
два две двух двум двумя двое три трёх трех трём трем тремя трое
четыре четырёх четырех четырём четырем четырьмя четверо
пять пяти пятью пятеро шесть шести шестью шестеро
семь семи семью семеро восемь восьми восемью девять девяти девятью
десять десяти десятью одиннадцать одиннадцати двенадцать двенадцати
тринадцать тринадцати четырнадцать четырнадцати пятнадцать пятнадцати
шестнадцать шестнадцати семнадцать семнадцати восемнадцать восемнадцати
девятнадцать девятнадцати двадцать двадцати тридцать тридцати
сорок сорока пятьдесят пятидесяти шестьдесят шестидесяти
семьдесят семидесяти восемьдесят восьмидесяти девяносто девяноста
сто ста двести двухсот двумстам триста трехсот трёхсот
четыреста четырехсот четырёхсот пятьсот пятисот шестьсот шестисот
семьсот семисот восемьсот восьмисот девятьсот девятисот
тысяча тысячи тысяч тысяче тысячу тысячей тысячами тысячах
миллион миллиона миллионов миллиону миллионных миллионам
миллиард миллиарда миллиардов миллиарду миллиардам
триллион триллиона триллионов полтора полторы полутора полсотни
половина половины половину полдюжины дюжина десяток сотня плюс минус положительный отрицательный
первый первого первой первым вторую второе второго второй
третий третьего третьей третью четвертый четвертого четвертой четвертую
пятый пятого пятой пятую шестой шестого шестую седьмой седьмого седьмую
восьмой восьмого девятый девятого десятый десятого двадцатый двадцатого
""".split())
_DEADLINE_WORDS = set("""
сегодня завтра вчера послезавтра позавчера понедельник понедельника
вторник вторника среда среду среды четверг четверга пятница пятницу пятницы
суббота субботу субботы воскресенье воскресенья
январь января февраль февраля март марта апрель апреля май мая
июнь июня июль июля август августа сентябрь сентября октябрь октября
ноябрь ноября декабрь декабря
""".split())
_UNIT = re.compile(
    r"^(?:процент(?:а|ов|у|ом|ами|ах)?|рубл(?:ь|я|ей|ю|ем|ями|ях)|"
    r"копе(?:йка|йки|ек|йку|йками)|доллар(?:а|ов|у|ом|ами)?|евро|"
    r"час(?:а|ов|у|ом|ами)?|минут(?:а|ы|у|ой|ам|ами)?|секунд(?:а|ы|у|ой|ам|ами)?|"
    r"дн(?:я|ей|ю|ем|ями)|день|недел(?:я|и|ь|ю|ей|ями)|"
    r"месяц(?:а|ев|у|ем|ами)?|год(?:а|ов|у|ом|ами)?|лет|"
    r"шт(?:ук|ука|уки)?|тонн(?:а|ы|у|ой)?|килограмм(?:а|ов)?|"
    r"тыс|млн|млрд|руб|мин|сек|кг|км|мм|мс|usd|eur|rub)$")
_NEGATIONS = set("""не ни нет нельзя без никогда никто никого ничто ничего
никакой никакая никаких никак невозможно отсутствует отсутствуют запрещено""".split())


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold().replace("ё", "е")


# Apply the same normalization to dictionary constants.
_NUMBER_WORDS = {_norm(x) for x in _NUMBER_WORDS}
_DEADLINE_WORDS = {_norm(x) for x in _DEADLINE_WORDS}
_NEGATIONS = {_norm(x) for x in _NEGATIONS}


def _words(text: str) -> tuple[str, ...]:
    return tuple(_norm(m.group()) for m in _WORD.finditer(text))


def _number_markers(text: str) -> tuple[str, ...]:
    """Ordered literals, number words, dates, units and symbols.

    Representation differences (25 / двадцать пять) can be flagged even when
    semantically equivalent. We don't normalize them into guessed values.
    """
    hits = [(m.start(), _norm(m.group()).replace("\u2212", "-").replace(" ", "").replace("\t", ""))
            for m in _DIGITS.finditer(text)]
    hits.extend((m.start(), m.group()) for m in _SYMBOLS.finditer(text))
    for m in _WORD.finditer(text):
        w = _norm(m.group())
        if w in _NUMBER_WORDS or w in _DEADLINE_WORDS or _UNIT.fullmatch(w):
            hits.append((m.start(), w))
    return tuple(value for _, value in sorted(hits))


def _negation_markers(text: str) -> tuple[str, ...]:
    return tuple(w for w in _words(text) if w in _NEGATIONS)


def _negation_context(text: str) -> tuple[str, ...]:
    words = _words(text)
    return tuple(w + (" " + words[i + 1] if i + 1 < len(words) else "")
                 for i, w in enumerate(words) if w in _NEGATIONS)


def _pattern(phrase: str) -> re.Pattern[str]:
    parts = re.split(r"[ \t]+", phrase.strip())
    return re.compile(rf"(?<!{_BOUND})" + r"[ \t]+".join(map(re.escape, parts))
                      + rf"(?!{_BOUND})", re.IGNORECASE | re.UNICODE)


@dataclass(frozen=True)
class GlossaryEdit:
    start: int  # offsets in original hypothesis, Python character indices
    end: int
    original: str
    replacement: str
    rule: str


@dataclass(frozen=True)
class ReviewFlag:
    kind: str
    primary_evidence: tuple[str, ...] = ()
    alternative_evidence: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class RefineResult:
    primary_raw: str
    alternative_raw: str | None
    output: str
    edits: tuple[GlossaryEdit, ...]
    alternative_state: str
    alternative_text: str | None
    alternative_edits: tuple[GlossaryEdit, ...]
    flags: tuple[ReviewFlag, ...]
    lexical_difference: bool | None

    @property
    def review_required(self) -> bool:
        return bool(self.flags)

    @property
    def selected_source(self) -> str:
        # Never choose the alternative.
        return "primary_explicit_glossary" if self.edits else "primary"

    def as_dict(self) -> dict:
        return {**asdict(self), "review_required": self.review_required,
                "selected_source": self.selected_source}


def _rule_key(value: str) -> str:
    # Not ё/e or fuzzy equivalence: only case and horizontal whitespace.
    return re.sub(r"[ \t]+", " ", value.strip()).casefold()


def _has_controls(value: str) -> bool:
    return any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} and c != "\t"
               for c in value)


def _validated_rules(replacements: Mapping[str, str] | None):
    grouped: dict[str, list[tuple[str, str]]] = {}
    flags = []
    for before, after in (replacements or {}).items():
        if (not isinstance(before, str) or not isinstance(after, str)
                or not before.strip() or not after.strip()
                or _has_controls(before) or _has_controls(after)):
            flags.append(ReviewFlag("invalid_glossary_rule", detail="Empty or unsafe explicit rule skipped."))
            continue
        grouped.setdefault(_rule_key(before), []).append((before.strip(), after.strip()))
    rules = []
    for key in sorted(grouped):
        values = grouped[key]
        targets = {after for _, after in values}
        if len(targets) > 1:
            flags.append(ReviewFlag("ambiguous_glossary_rule",
                                    (values[0][0],), tuple(sorted(targets)),
                                    "Conflicting explicit rules were not applied."))
            continue
        rules.append((values[0][0], values[0][1]))
    return rules, flags


def _safe_edit(before: str, after: str) -> bool:
    # Preserve all observed critical lexical tokens. Even a user's explicit
    # mapping that rewrites a date, amount or negation is review-only.
    return (_number_markers(before) == _number_markers(after)
            and _negation_markers(before) == _negation_markers(after))


def _explicit(text: str, rules: list[tuple[str, str]], side: str):
    matches: list[GlossaryEdit] = []
    for before, after in rules:
        for match in _pattern(before).finditer(text):
            original = match.group()
            # Identity rules can deliberately protect a more specific phrase.
            matches.append(GlossaryEdit(match.start(), match.end(), original,
                                         after, before))
    matches.sort(key=lambda e: (e.start, -e.end, e.rule.casefold(), e.replacement))
    edits, flags = [], []
    # Connected groups of overlapping matches: accept a uniquely covering
    # longest rule, but reject cross-overlaps (no deterministic semantic choice).
    groups = []
    for match in matches:
        if not groups or match.start >= groups[-1][1]:
            groups.append(([match], match.end))
        else:
            group, max_end = groups[-1]
            group.append(match)
            groups[-1] = (group, max(max_end, match.end))
    for group, max_end in groups:
        min_start = group[0].start
        covering = [e for e in group if e.start == min_start and e.end == max_end]
        if not covering or len({e.replacement for e in covering}) != 1:
            flags.append(ReviewFlag("glossary_overlap",
                                    (text[min_start:max_end],) if side == "primary" else (),
                                    (text[min_start:max_end],) if side == "alternative" else (),
                                    f"Overlapping {side} rules left unchanged."))
            continue
        edit = covering[0]
        if edit.original == edit.replacement:
            continue
        if not _safe_edit(edit.original, edit.replacement):
            flags.append(ReviewFlag("sensitive_glossary_rule",
                                    (edit.original,) if side == "primary" else (),
                                    (edit.original,) if side == "alternative" else (),
                                    f"Rule {edit.rule!r} would change a critical number/date/unit/negation; skipped."))
            continue
        edits.append(edit)
    # Single pass against original offsets: never cascade a new replacement
    # through another rule.
    pieces, pos = [], 0
    for edit in edits:
        pieces.extend((text[pos:edit.start], edit.replacement))
        pos = edit.end
    pieces.append(text[pos:])
    result = "".join(pieces)
    # A local rule may change a lexical marker only once seen alongside
    # neighboring original characters. Fail closed even in that case.
    if not _safe_edit(text, result):
        flags.append(ReviewFlag("sensitive_glossary_context",
                                detail=f"Combined {side} edits would change critical markers; all skipped."))
        return text, (), flags
    return result, tuple(edits), flags


def _counts(text: str, terms: Iterable[str]) -> Counter:
    counts = Counter()
    for term in terms:
        n = len(list(_pattern(term).finditer(text)))
        if n:
            counts[term] = n
    return counts


def _diff_counts(left: str, right: str, terms: Iterable[str], kind: str):
    a, b = _counts(left, terms), _counts(right, terms)
    if a == b:
        return []
    diff = sorted(k for k in a.keys() | b.keys() if a[k] != b[k])
    return [ReviewFlag(kind,
                       tuple(f"{k}: {a[k]}" for k in diff),
                       tuple(f"{k}: {b[k]}" for k in diff),
                       "Literal counts differ; the text does not establish which hypothesis is correct.")]


def _canonical_terms(terms: Iterable[str], rules: list[tuple[str, str]]) -> tuple[str, ...]:
    unique = {}
    for value in [*terms, *(after for _, after in rules)]:
        if isinstance(value, str) and value.strip() and not _has_controls(value):
            unique.setdefault(_rule_key(value), value.strip())
    return tuple(unique[k] for k in sorted(unique))


def refine_hypotheses(primary: str, alternative: str | None = None, *,
                      replacements: Mapping[str, str] | None = None,
                      known_terms: Iterable[str] = (),
                      alternative_is_aligned: bool = False) -> RefineResult:
    """Apply explicit rules, preserve both raw strings, flag lexical conflicts.

    alternative_is_aligned=True asserts both strings cover the identical
    start/end and channel of the same captured PCM; an incremental draft
    does not qualify. Only the caller knows alignment. This does not select
    a model or score correctness; it is a local audit aid.
    """
    if not isinstance(primary, str) or (alternative is not None and not isinstance(alternative, str)):
        raise TypeError("Hypotheses must be strings (alternative may be None)")
    rules, flags = _validated_rules(replacements)
    output, edits, primary_flags = _explicit(primary, rules, "primary")
    flags.extend(primary_flags)
    alt_text, alt_edits, difference = None, (), None
    state = "not_provided"
    if alternative is not None:
        if alternative_is_aligned is not True:
            state = "unaligned"
        elif not alternative.strip():
            state = "aligned_empty"
            if primary.strip():
                flags.append(ReviewFlag("alternative_empty", detail="Aligned alternative returned no text; primary retained."))
        else:
            state = "aligned"
            alt_text, alt_edits, alt_flags = _explicit(alternative, rules, "alternative")
            flags.extend(alt_flags)
            if not primary.strip():
                flags.append(ReviewFlag("primary_empty", detail="Aligned primary returned no text; alternative is evidence only."))
            difference = _words(output) != _words(alt_text)
            for label, fn in (("number_date_unit_disagreement", _number_markers),
                              ("negation_disagreement", _negation_context)):
                a, b = fn(output), fn(alt_text)
                if a != b:
                    flags.append(ReviewFlag(label, a, b,
                                            "Critical lexical markers differ; no truth inferred."))
            terms = _canonical_terms(known_terms, rules)
            flags.extend(_diff_counts(output, alt_text, terms, "known_term_disagreement"))
            # Discover candidate abbreviations from uppercase written forms
            # in either hypothesis; count them case-insensitively in both.
            acronym_set = {m.group().upper() for t in (output, alt_text)
                           for m in _ACRONYM.finditer(t)
                           if any(c.isalpha() for c in m.group())}
            term_keys = {_rule_key(t) for t in terms}
            flags.extend(_diff_counts(output, alt_text,
                                      sorted(x for x in acronym_set if _rule_key(x) not in term_keys),
                                      "abbreviation_disagreement"))
    return RefineResult(primary, alternative, output, edits, state,
                        alt_text, alt_edits, tuple(flags), difference)


def refine_with_glossary(primary: str, alternative: str | None = None, *,
                         glossary=None, alternative_is_aligned: bool = False) -> RefineResult:
    """Adapt the project's Glossary object without invoking fuzzy apply()."""
    return refine_hypotheses(
        primary, alternative,
        replacements=getattr(glossary, "replacements", None),
        known_terms=getattr(glossary, "terms", ()) or (),
        alternative_is_aligned=alternative_is_aligned,
    )
