"""Short local excerpts for the Names dialog. No output device or GUI at import."""
import math
import wave
from pathlib import Path

import numpy as np

from . import wav_io

RATE = wav_io.SAMPLE_RATE
MAX_SECONDS = 12


def representatives(turns):
    """Prefer a complete, intelligible short turn; keep the exact text/time pair."""
    result = {}
    scores = {}
    for turn in turns:
        if not (turn.text.strip() and math.isfinite(turn.start) and math.isfinite(turn.end)
                and 0 <= turn.start < turn.end):
            continue
        dur = turn.end - turn.start
        score = (2 <= dur <= MAX_SECONDS and len(turn.text.split()) >= 3, min(dur, MAX_SECONDS))
        if turn.speaker not in scores or score > scores[turn.speaker]:
            result[turn.speaker] = turn
            scores[turn.speaker] = score
    return result


def _window(path: Path | None, first: int, count: int):
    if path is None:
        return np.empty(0, dtype=np.int16)
    if path.suffix.lower() == ".pcm":
        with path.open("rb") as f:
            f.seek(first * 2)
            data = f.read(count * 2)
    else:
        with wave.open(str(path), "rb") as wav:
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (RATE, 1, 2):
                raise ValueError("Формат дорожки не совпадает с форматом записи.")
            wav.setpos(min(first, wav.getnframes()))
            data = wav.readframes(count)
    # An interrupted PCM file may end with a partial sample.
    return np.frombuffer(data[:len(data) // 2 * 2], dtype="<i2")


def clip_tracks(stem, turn):
    first = math.floor(turn.start * RATE)
    last = min(math.ceil(turn.end * RATE), first + MAX_SECONDS * RATE)
    if not 0 <= first < last:
        raise ValueError("У фразы нет пригодной временной метки.")
    source = getattr(turn, "source", None)
    if source not in {None, "mic", "loopback"}:
        raise ValueError("Неизвестный источник фразы.")
    audio = []
    for kind, suffix in (("mic", "_я"), ("loopback", "_собеседники")):
        path = wav_io.find_channel_audio(stem, suffix) if source in (None, kind) else None
        audio.append(_window(path, first, last - first))
    if not any(track.size for track in audio):
        raise ValueError("Звук этой фразы не найден или дорожка короче временной метки.")
    return audio
