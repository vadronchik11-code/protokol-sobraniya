"""Re-recognises a finished meeting from its saved audio.

Three things this does that the live pass cannot:

  * Glossary. It is re-read and applied to whole phrases, so a meeting recorded
    before a name was added to the dictionary gets that name spelled right on a
    re-run. This is the reason the audio is kept at all.
  * Longer batches. Live, a cut has to be decided the moment the sound arrives;
    here the whole file is available, so batches are ~15 s instead of 3-7 and
    land in silence. Measured on a real meeting the word count barely changes
    (1683 characters against 1664 over five minutes), but the text comes out in
    whole phrases instead of fragments, and a line the live pass lost was picked
    up.
  * Speakers. The "Собеседники" channel holds several people; offline they can
    be told apart (see diarization.py), which is impossible live because the
    number of people is not known until the meeting is over.

The live protocol file is never touched. The result is written alongside it as
<stem>_чистовой.txt, with the raw turns in <stem>_чистовой.json so renaming a
speaker only needs a re-render, not another hour of recognition.
"""
import json
import traceback
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path


from . import glossary, paragraphs, settings, wav_io
from .transcriber import build_transcriber, engine_threads, engine_map, channel_transcriber
from .segmenter import UtteranceSegmenter

SAMPLE_RATE = 16000

# 15 s batches, cut in silence. Not longer: the engine's accuracy falls off a
# cliff past a minute of input (see GigaAmTranscriber.MAX_SECONDS).
FINAL_PROFILE = dict(target_seconds=15.0, pause_gap=0.5, max_seconds=30.0,
                     long_silence=2.0)
FEED_CHUNK = SAMPLE_RATE  # 1 s, the same granularity the live path uses

# (file suffix, channel kind). The name shown for the host is a setting, so
# it is read when the pass runs rather than written into the list.
CHANNELS = (("_я", "mic"), ("_собеседники", "loopback"))
# A gap this long between words starts a new turn.
TURN_GAP = 0.8

FINAL_SUFFIX = "_чистовой"


class Cancelled(Exception):
    pass


@dataclass
class Turn:
    speaker: str
    text: str
    start: float
    end: float
    source: str | None = None  # mic/loopback; absent in historical files


def final_paths(stem: Path):
    stem = Path(stem)
    return (stem.with_name(stem.name + FINAL_SUFFIX + ".txt"),
            stem.with_name(stem.name + FINAL_SUFFIX + ".json"),
            stem.with_name(stem.name + "_спикеры.json"))


def stem_of(local_path) -> Path:
    """sessions/protocol_... .txt -> sessions/protocol_..."""
    p = Path(local_path)
    return p.with_suffix("")


class FinalPassJob:
    def __init__(self, stem, title, epoch: datetime, on_progress=None, cancel=None,
                 num_speakers=None, engine_id=None):
        # Snapshot the selected engine before asynchronous work starts.
        self.engine_id = settings.resolve_asr_engine(engine_id)
        self.threads = engine_threads(self.engine_id)
        self.engine_map = engine_map(self.engine_id)
        self.stem = Path(stem)
        self.title = title
        self.epoch = epoch
        self.on_progress = on_progress or (lambda *a, **k: None)
        self.cancel = cancel
        # How many people were on the far side, when the user knows. Left None
        # the clustering guesses, and guesses high.
        self.num_speakers = num_speakers
        self.speaker_names = {}
        self.diarization_note = ""

    # ---------- plumbing ----------
    def _check_cancel(self):
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled()

    def _progress(self, stage, done, total, note=""):
        self.on_progress(stage, done, total, note)

    def channels_present(self):
        out = []
        host = settings.host_name()
        if host == "Собеседники":
            host += " (микрофон)"
        for suffix, kind in CHANNELS:
            path = wav_io.find_channel_audio(self.stem, suffix)
            if path is not None:
                out.append((path, host if kind == "mic" else "Собеседники", kind))
        return out

    # ---------- the pass itself ----------
    def run(self, diarize=True) -> list[Turn]:
        available = self.channels_present()
        if not available:
            raise FileNotFoundError(
                "Для этой записи не сохранён звук — чистовой проход невозможен. "
                "Звук пишется начиная с версии, где появились файлы _я.wav "
                "и _собеседники.wav.")

        self._check_cancel()
        self._progress("model", 0, 1, "загрузка модели")
        transcriber = build_transcriber(engine_id=self.engine_id, threads=self.threads)
        try:
            gloss = glossary.load()

            turns: list[Turn] = []
            total_seconds = sum(wav_io.duration_seconds(p) for p, _, _ in available)
            done_seconds = 0.0

            for path, speaker, source in available:
                self._check_cancel()
                audio = wav_io.load_mono16k(path)
                words = self._recognise(channel_transcriber(transcriber, source), audio, speaker,
                                        done_seconds, total_seconds)
                labels = None
                if diarize and source == "loopback":
                    labels = self._diarize(audio, words)
                turns.extend(self._to_turns(words, speaker, labels, gloss, source))
                done_seconds += len(audio) / SAMPLE_RATE

            self._check_cancel()
            turns.sort(key=lambda t: t.start)
            self._progress("write", 1, 1, "сохранение")
            self.save(turns)
            return turns
        finally:
            transcriber.close()

    def _recognise(self, transcriber, audio, speaker, done_before, total_seconds):
        """Whole channel -> [(word, abs_start, abs_end)]."""
        segmenter = UtteranceSegmenter(**FINAL_PROFILE)
        words = []

        def handle(utt):
            got = transcriber.transcribe_words(utt.samples)
            offset = utt.start_time
            words.extend((text, start + offset, end + offset)
                         for text, start, end in got)

        for i in range(0, audio.size, FEED_CHUNK):
            self._check_cancel()
            for utt in segmenter.push(audio[i:i + FEED_CHUNK]):
                handle(utt)
            if i % (FEED_CHUNK * 30) == 0:
                self._progress("recognise", done_before + i / SAMPLE_RATE,
                               total_seconds, f"распознавание: {speaker}")
        for utt in segmenter.flush_final():
            handle(utt)
        return words

    def _diarize(self, audio, words):
        """Returns a speaker label per word, or None if diarization is off."""
        from . import diarization
        if not diarization.is_available():
            return None
        try:
            self._progress("diarize", 0, 1, "разделение голосов")
            segments = diarization.run(
                audio,
                num_speakers=self.num_speakers,
                on_progress=lambda frac: self._progress(
                    "diarize", frac, 1.0, "разделение голосов"),
                cancel=self.cancel)
        except Cancelled:
            raise
        except Exception:
            # A missing or broken diarization model must not cost the user the
            # whole re-run: the text is the valuable part.
            traceback.print_exc()
            return None
        if not segments:
            return None
        self.diarization_note = diarization.describe(segments)
        labels = diarization.label_words(words, segments)
        self.speaker_names = diarization.name_clusters(labels, words)
        return labels

    def _to_turns(self, words, speaker, labels, gloss, source=None) -> list[Turn]:
        """Groups words into turns, breaking on a pause or a change of speaker.

        The break needs hysteresis: a single word attributed to someone else in
        the middle of a sentence is diarization jitter, not a new turn, and
        without this an interruption shreds the paragraph.
        """
        if not words:
            return []
        if labels is None:
            labels = [speaker] * len(words)

        turns, current, start, prev_end = [], [], None, None
        current_label = None

        def flush():
            text = "".join(current).strip()
            if text:
                turns.append(Turn(current_label, gloss.apply(text) if gloss else text,
                                  start, prev_end, source))

        for i, ((text, w_start, w_end), label) in enumerate(zip(words, labels)):
            gap = (w_start - prev_end) if prev_end is not None else 0.0
            changed = current_label is not None and label != current_label
            if changed:
                # Only believe a change that persists for two words or 0.4 s.
                nxt = labels[i + 1] if i + 1 < len(labels) else label
                changed = (nxt == label) or (w_end - w_start) >= 0.4
            if current and (gap > TURN_GAP or changed):
                flush()
                current, start = [], None
            if start is None:
                start = w_start
                current_label = label
            current.append(text)
            prev_end = w_end
        flush()
        return turns

    # ---------- output ----------
    def save(self, turns):
        txt_path, json_path, speakers_path = final_paths(self.stem)
        _backup(txt_path)
        _backup(json_path)
        json_path.write_text(json.dumps(
            {"title": self.title,
             "epoch": self.epoch.isoformat(sep=" ", timespec="seconds"),
             "asr_engine": self.engine_id,
             "asr_engine_map": self.engine_map,
             "turns": [asdict(t) for t in turns]},
            ensure_ascii=False, indent=1), encoding="utf-8")
        if self.speaker_names:
            speakers_path.write_text(
                json.dumps(self.speaker_names, ensure_ascii=False, indent=1),
                encoding="utf-8")
        render(self.stem, self.title, turns, self.epoch,
               load_speaker_names(self.stem))
        return txt_path


def _backup(path: Path):
    """Keeps the previous result instead of overwriting it."""
    if not path.exists():
        return
    n = 2
    while True:
        alt = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not alt.exists():
            path.replace(alt)
            return
        n += 1


def render(stem: Path, title: str, turns, epoch: datetime, names=None) -> Path:
    """Writes the human-readable file from turns - no recognition involved,
    so renaming a speaker is instant."""
    txt_path, _, _ = final_paths(stem)
    # Names are applied before the paragraphs are built, not when they are
    # printed: giving two labels the same name is how two clusters are merged
    # into one person, and their neighbouring turns should then join up into
    # one paragraph instead of staying two.
    names = names or {}
    renamed = [Turn(names.get(t.speaker, t.speaker), t.text, t.start, t.end)
               for t in turns]
    builder = paragraphs.build(renamed, epoch, fix_boundaries=False)
    lines = [title, "=" * len(title), "",
             "(чистовой проход: заново распознано из звука, словарь применён "
             "к целым фразам)", ""]
    lines.extend(builder.lines())
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return txt_path


def load_turns(stem: Path):
    _, json_path, _ = final_paths(stem)
    if not json_path.exists():
        return None, None, None
    data = json.loads(json_path.read_text(encoding="utf-8"))
    turns = [Turn(**t) for t in data.get("turns", [])]
    epoch = datetime.fromisoformat(data["epoch"])
    return data.get("title", ""), epoch, turns


def load_speaker_names(stem: Path) -> dict:
    _, _, speakers_path = final_paths(stem)
    if not speakers_path.exists():
        return {}
    try:
        return json.loads(speakers_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_speaker_names(stem: Path, names: dict):
    _, _, speakers_path = final_paths(stem)
    speakers_path.write_text(json.dumps(names, ensure_ascii=False, indent=1),
                             encoding="utf-8")


def rerun_for_session(entry: dict, on_progress=None, cancel=None, diarize=True,
                      num_speakers=None, engine_id=None):
    stem = stem_of(entry["local_path"])
    try:
        epoch = datetime.fromisoformat(entry["started_at"])
    except Exception:
        epoch = datetime.now()
    if engine_id is None and entry.get("asr_engine") in settings.ASR_ENGINES:
        engine_id = entry["asr_engine"]
    job = FinalPassJob(stem, entry.get("title") or stem.name, epoch,
                       on_progress=on_progress, cancel=cancel,
                       num_speakers=num_speakers, engine_id=engine_id)
    turns = job.run(diarize=diarize)
    return job, turns


def speaker_labels(turns) -> list[str]:
    """Labels in order of first appearance, for the rename dialog."""
    seen = []
    for t in turns:
        if t.speaker not in seen:
            seen.append(t.speaker)
    return seen


def speaker_stats(turns) -> dict:
    """label -> (seconds spoken, first phrase), so a person can be recognised
    by what they said rather than by a number."""
    out = {}
    for t in turns:
        secs, sample = out.get(t.speaker, (0.0, ""))
        out[t.speaker] = (secs + max(0.0, t.end - t.start), sample or t.text[:70])
    return out
