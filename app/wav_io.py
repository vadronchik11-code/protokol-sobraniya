"""Reading back the audio a session saved.

Falls back to the raw .pcm sibling: during recording the audio is appended as
headerless PCM and only sealed into a .wav on close, so a meeting that ended in
a crash has the samples but no .wav.
"""
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


def find_channel_audio(stem: Path, suffix: str) -> Path | None:
    """`suffix` is "_я" or "_собеседники"; returns the .wav or its .pcm."""
    stem = Path(stem)
    wav = stem.with_name(stem.name + suffix + ".wav")
    if wav.exists() and wav.stat().st_size > 44:
        return wav
    pcm = stem.with_name(stem.name + suffix + ".pcm")
    if pcm.exists() and pcm.stat().st_size:
        return pcm
    return None


def load_mono16k(path: Path) -> np.ndarray:
    path = Path(path)
    if path.suffix.lower() == ".pcm":
        raw = path.read_bytes()
        return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    with wave.open(str(path), "rb") as w:
        channels = w.getnchannels()
        rate = w.getframerate()
        width = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"{path.name}: ожидается 16 бит на отсчёт, а не {width * 8}")
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != SAMPLE_RATE:
        import soxr
        samples = soxr.resample(samples, rate, SAMPLE_RATE).astype(np.float32)
    return np.ascontiguousarray(samples, dtype=np.float32)


def duration_seconds(path: Path) -> float:
    path = Path(path)
    if path.suffix.lower() == ".pcm":
        return path.stat().st_size / 2 / SAMPLE_RATE
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / w.getframerate()
    except Exception:
        return 0.0


def tuning_window(path: Path) -> np.ndarray | None:
    """Read seconds 30..60 only, or skip a track that is too short."""
    path = Path(path)
    if path.suffix.lower() == ".pcm":
        channels, rate = 1, SAMPLE_RATE
        with path.open("rb") as f:
            f.seek(30 * rate * 2)
            raw = f.read(30 * rate * 2)
    else:
        with wave.open(str(path), "rb") as w:
            channels, rate = w.getnchannels(), w.getframerate()
            if w.getsampwidth() != 2 or w.getnframes() < 60 * rate:
                return None
            w.setpos(30 * rate)
            raw = w.readframes(30 * rate)
    if len(raw) != 30 * rate * channels * 2:
        return None
    samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
    samples *= 1.0 / 32768
    if channels != 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    if rate != SAMPLE_RATE:
        import soxr
        samples = soxr.resample(samples, rate, SAMPLE_RATE)
    return np.ascontiguousarray(samples, dtype=np.float32)
