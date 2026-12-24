"""Plays a saved meeting from the two channel files, without extra libraries.

The recording is kept as two separate tracks (my voice / everyone else), which
is right for recognition and wrong for listening: open only the second file and
your own voice is simply not there. This player mixes the tracks on the fly, or
plays either one alone, and can jump to any moment.

Output goes through PyAudio (already used for recording) on the MME host API,
which accepts the 16 kHz format directly and converts it for the sound card.
Files are memory-mapped, so a three-hour meeting opens instantly.
"""
import threading
import wave
from pathlib import Path

import numpy as np
import pyaudiowpatch as pyaudio

RATE = 16000
MODES = ("both", "me", "them")


def open_track(path) -> np.ndarray:
    """int16 samples of a channel file (.wav written by this program, or the
    raw .pcm left by a crash), memory-mapped where possible."""
    if path is None:
        return np.zeros(0, dtype=np.int16)
    path = Path(path)
    if path.suffix.lower() == ".pcm":
        return np.memmap(path, dtype="<i2", mode="r")
    try:
        with wave.open(str(path), "rb") as w:
            ok = w.getnchannels() == 1 and w.getsampwidth() == 2 and w.getframerate() == RATE
            frames = w.getnframes()
        # The wave module writes a plain 44-byte header, which is what lets
        # the samples be mapped in place.
        if ok and path.stat().st_size == 44 + frames * 2:
            return np.memmap(path, dtype="<i2", mode="r", offset=44, shape=(frames,))
    except Exception:
        pass
    from . import wav_io
    return (np.clip(wav_io.load_mono16k(path), -1, 1) * 32767).astype(np.int16)


class Player:
    def __init__(self, me_path, them_path):
        self.tracks = {"me": open_track(me_path), "them": open_track(them_path)}
        self.length = max(self.tracks["me"].size, self.tracks["them"].size)
        self.mode = "both"
        self.volume = 1.0
        self.boost = 1.0
        self._pos = 0
        self._lock = threading.Lock()
        self._playing = False
        self._finished = False
        self._p = None
        self._stream = None

    @classmethod
    def from_samples(cls, me, them):
        """Play bounded PCM buffers; the callback ends at the longer buffer."""
        out = cls(None, None)
        out.tracks = {"me": me, "them": them}
        out.length = max(me.size, them.size)
        return out

    # ------------------------------------------------------------ state
    @property
    def duration(self) -> float:
        return self.length / RATE

    def position(self) -> float:
        with self._lock:
            return self._pos / RATE

    @property
    def playing(self) -> bool:
        return self._playing and not self._finished

    @property
    def finished(self) -> bool:
        return self._finished

    def seek(self, seconds: float):
        with self._lock:
            self._pos = int(max(0.0, min(seconds, self.duration)) * RATE)
            self._finished = False

    def has(self, which: str) -> bool:
        return self.tracks[which].size > 0

    # ---------------------------------------------------------- playback
    def _open(self):
        if self._stream is not None:
            return
        self._p = pyaudio.PyAudio()
        try:
            index = self._p.get_host_api_info_by_type(pyaudio.paMME)["defaultOutputDevice"]
        except Exception:
            index = self._p.get_default_output_device_info()["index"]
        self._stream = self._p.open(
            format=pyaudio.paInt16, channels=1, rate=RATE, output=True,
            output_device_index=index, frames_per_buffer=1600,
            stream_callback=self._callback, start=False)

    def play(self):
        if self.length == 0:
            return
        self._open()
        with self._lock:
            if self._pos >= self.length:
                self._pos = 0
            self._finished = False
        self._playing = True
        if not self._stream.is_active():
            self._stream.start_stream()

    def pause(self):
        self._playing = False
        if self._stream is not None and self._stream.is_active():
            self._stream.stop_stream()

    def close(self):
        self._playing = False
        try:
            if self._stream is not None:
                self._stream.close()
            if self._p is not None:
                self._p.terminate()
        except Exception:
            pass
        self._stream = self._p = None

    def _chunk(self, start: int, count: int) -> np.ndarray:
        end = min(start + count, self.length)
        n = end - start
        out = np.zeros(count, dtype=np.int32)
        if n <= 0:
            return out
        for which in ("me", "them"):
            if self.mode != "both" and self.mode != which:
                continue
            t = self.tracks[which]
            seg = t[start:min(end, t.size)]
            if seg.size:
                out[:seg.size] += seg.astype(np.int32)
        gain = self.volume * self.boost
        if gain != 1.0:
            out = (out * gain).astype(np.int32)
        return np.clip(out, -32768, 32767)

    def _callback(self, _in, frame_count, _time, _status):
        if not self._playing:
            return (np.zeros(frame_count, dtype=np.int16).tobytes(), pyaudio.paContinue)
        with self._lock:
            start = self._pos
            self._pos = min(self.length, start + frame_count)
        data = self._chunk(start, frame_count).astype(np.int16).tobytes()
        if start + frame_count >= self.length:
            self._finished = True
            return (data, pyaudio.paComplete)
        return (data, pyaudio.paContinue)
