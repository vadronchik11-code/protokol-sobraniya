"""Tells apart the people inside the "Собеседники" channel.

Windows mixes everyone on the far side of a call into one loopback stream, so
that channel is several people at once. Offline, after the meeting, their voices
can be clustered: how many people there were is not known in advance, which is
exactly why this cannot run live - the clustering needs the whole recording to
decide.

Only this one channel is processed. "Я" is a single microphone and is always me.
"""
import os

import numpy as np

from . import paths, settings

MODEL_DIR = paths.MODELS_DIR / "diarization"
SEGMENTATION = MODEL_DIR / "segmentation.onnx"
EMBEDDING = MODEL_DIR / "embedding.onnx"

SAMPLE_RATE = 16000

# How close two voices must be to count as the same person. Compressed VoIP
# audio and people talking over each other both push this around, so it is a
# setting rather than a constant.
THRESHOLD_KEY = "diarization_threshold"
# Measured on a real meeting: at 0.5 thirteen minutes split into 51 "people",
# at 0.9 everyone merged into one. 0.8 gave a believable handful. This is the
# number to move first if the speaker split looks wrong - higher merges voices,
# lower splits them.
DEFAULT_THRESHOLD = 0.8
# Below this a cluster is a cough or a notification sound, not a participant.
# Inventing a person is worse than folding a few seconds into the generic label.
MIN_SPEAKER_SECONDS = 8.0
# A word is given the speaker whose segment covers its middle.
LABEL_PREFIX = "Собеседник"


def is_available() -> bool:
    return SEGMENTATION.exists() and EMBEDDING.exists()


def missing_files():
    return [p.name for p in (SEGMENTATION, EMBEDDING) if not p.exists()]


def threshold() -> float:
    try:
        return float(settings.load().get(THRESHOLD_KEY, DEFAULT_THRESHOLD))
    except Exception:
        return DEFAULT_THRESHOLD


def _threads() -> int:
    cores = os.cpu_count() or 4
    return max(2, min(8, cores // 2))


def build(num_speakers=None):
    """num_speakers=None asks the clustering to work the count out itself.

    Worth avoiding when the count is known: on a real 13-minute call automatic
    clustering spread ~190 seconds of speech over seven "people", while asking
    for four gave three substantial voices (95, 83 and 13 seconds) - much closer
    to what actually happened. The person who was in the meeting knows how many
    were there, so the window asks.
    """
    import sherpa_onnx
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(SEGMENTATION)),
            num_threads=_threads(),
            provider="cpu"),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(EMBEDDING), num_threads=_threads(), provider="cpu"),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=int(num_speakers) if num_speakers else -1,
            threshold=threshold()),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RuntimeError("настройки диаризации не прошли проверку sherpa-onnx")
    return sherpa_onnx.OfflineSpeakerDiarization(config)


def run(audio: np.ndarray, num_speakers=None, on_progress=None, cancel=None):
    """[(start, end, cluster_id)] over the whole channel."""
    if not is_available():
        return []
    sd = build(num_speakers)

    def callback(done, total):
        if cancel is not None and cancel.is_set():
            return 1  # non-zero aborts
        if on_progress and total:
            on_progress(done / total)
        return 0

    result = sd.process(np.ascontiguousarray(audio, dtype=np.float32),
                        callback=callback)
    return [(s.start, s.end, s.speaker) for s in result.sort_by_start_time()]


def label_words(words, segments):
    """A speaker label per word, by the middle of the word's interval.

    Word-level rather than segment-level on purpose: diarization boundaries and
    recognition boundaries do not line up, and attributing a whole recognised
    phrase to one person loses every interruption inside it.
    """
    if not segments:
        return None
    speaking = _seconds_per_cluster(segments)
    names = _ordered_names(segments, speaking)
    starts = [s[0] for s in segments]

    import bisect
    labels = []
    last = names.get(segments[0][2], "Собеседники") if segments else "Собеседники"
    for _text, start, end in words:
        mid = (start + end) / 2
        i = bisect.bisect_right(starts, mid) - 1
        label = None
        if 0 <= i < len(segments) and segments[i][1] >= mid:
            label = names.get(segments[i][2])
        if label is None:
            # Between segments (or inside one dropped as noise): keep whoever
            # was speaking, which is right far more often than guessing.
            label = last
        labels.append(label)
        last = label
    return labels


def name_clusters(labels, words):
    """Maps the labels actually used onto display names, keeping their order."""
    if not labels:
        return {}
    seen = []
    for label in labels:
        if label not in seen:
            seen.append(label)
    return {label: label for label in seen}


def _seconds_per_cluster(segments):
    totals = {}
    for start, end, cluster in segments:
        totals[cluster] = totals.get(cluster, 0.0) + (end - start)
    return totals


def _ordered_names(segments, speaking):
    """Numbers speakers by when they first talk, not by cluster id.

    A cluster id is an implementation detail; "Собеседник 1" should be the
    person who spoke first. Clusters with almost no speech are folded into the
    generic label instead of inventing a participant out of a cough.
    """
    names, n = {}, 0
    for _start, _end, cluster in segments:
        if cluster in names:
            continue
        if speaking.get(cluster, 0.0) < MIN_SPEAKER_SECONDS:
            names[cluster] = "Собеседники"
            continue
        n += 1
        names[cluster] = f"{LABEL_PREFIX} {n}"
    # One real person found: the channel label already says it better.
    real = [v for v in names.values() if v != "Собеседники"]
    if len(set(real)) <= 1:
        return {c: "Собеседники" for c in names}
    return names


def describe(segments) -> str:
    if not segments:
        return "голоса разделить не удалось"
    speaking = _seconds_per_cluster(segments)
    names = _ordered_names(segments, speaking)
    per_name = {}
    for cluster, seconds in speaking.items():
        per_name[names[cluster]] = per_name.get(names[cluster], 0.0) + seconds
    parts = [f"{name} — {secs / 60:.1f} мин" for name, secs in sorted(per_name.items())]
    return ", ".join(parts)
