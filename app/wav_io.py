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
