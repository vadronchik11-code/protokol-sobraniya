"""Keeps the meeting audio so recognition can be redone later.

Without this the sound is transcribed once and thrown away: a name the model
mangled, or a glossary entry added afterwards, can never be applied to a
meeting that already happened. Each channel is stored separately so the
"me / other people" split survives a re-run.

Audio is appended as raw PCM while recording and only wrapped into a .wav on
close. If the program dies mid-meeting the .pcm is still complete and
recoverable, whereas a half-written .wav would have a broken header.
"""
import threading
import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000


class ChannelAudio:
    def __init__(self, path: Path):
        self.wav_path = Path(path)
        self.pcm_path = self.wav_path.with_suffix(".pcm")
        self._f = open(self.pcm_path, "wb")
        self._lock = threading.Lock()
        self._frames = 0

    @property
    def seconds(self) -> float:
        return self._frames / SAMPLE_RATE

    def write(self, samples: np.ndarray):
        if samples is None or samples.size == 0:
            return
        pcm = np.clip(samples, -1.0, 1.0)
        pcm = (pcm * 32767).astype(np.int16)
        with self._lock:
            if self._f is None:
                return
            self._f.write(pcm.tobytes())
            self._frames += pcm.size

    def close(self):
        """Seals the raw stream into a normal .wav anyone can open."""
        with self._lock:
            if self._f is None:
                return self.wav_path
            self._f.close()
            self._f = None
        try:
            raw = self.pcm_path.read_bytes()
            with wave.open(str(self.wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(raw)
            self.pcm_path.unlink(missing_ok=True)
        except Exception:
            # Leave the .pcm in place - it still holds every sample.
            pass
        return self.wav_path


def mix_session(stem, out_path=None):
    """Writes one file with both channels together, "<запись>_общий.wav".

    The channels are stored apart, so playing a single file loses half of the
    meeting. The sum is brought up to a comfortable level (never more than six
    times, so silence does not turn into hiss). Done in blocks, so a long
    meeting does not have to fit in memory. Returns the path, or None when
    there is no audio at all.
    """
    from . import wav_io
    from .player import open_track

    stem = Path(stem)
    tracks = []
    for suffix in ("_я", "_собеседники"):
        found = wav_io.find_channel_audio(stem, suffix)
        if found is not None:
            tracks.append(open_track(found))
    if not tracks:
        return None
    n = max(t.size for t in tracks)
    block = SAMPLE_RATE * 60

    def summed(a, b):
        out = np.zeros(b - a, dtype=np.int32)
        for t in tracks:
            seg = t[a:min(b, t.size)]
            if seg.size:
                out[:seg.size] += seg.astype(np.int32)
        return out

    peak = 1
    for a in range(0, n, block):
        peak = max(peak, int(np.abs(summed(a, min(a + block, n))).max(initial=0)))
    gain = min(6.0, 0.9 * 32767 / peak)

    out_path = Path(out_path) if out_path else stem.with_name(stem.name + "_общий.wav")
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        for a in range(0, n, block):
            chunk = np.clip(summed(a, min(a + block, n)) * gain, -32768, 32767)
            wf.writeframes(chunk.astype("<i2").tobytes())
    return out_path
