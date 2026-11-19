"""Splits a continuous audio stream into batches that end on natural pauses.

Two competing constraints shape this:
  * Never cut mid-word - so cuts may only happen during silence.
  * The recogniser reads a batch as one utterance, so cutting mid-phrase costs
    it the context it needs and leaves half-sentences on both sides.
So speech is accumulated until a target duration is reached AND we happen to be
in a pause. Sentence-level splitting is recovered afterwards from the engine's
own word timestamps.

The same class serves the final pass, with a much larger target: offline there
is no reason to show text early, only a reason to hand over whole phrases.
"""
from collections import deque

import numpy as np

SAMPLE_RATE = 16000
FRAME = 320  # 20 ms

ABS_FLOOR = 0.004
NOISE_MULT = 4.0
RELEASE_MULT = 0.6
SEED_FRAMES = 25

TRIM_TRAILING = 0.3       # silence kept at the end of a batch


class Utterance:
    def __init__(self, samples, start_sample, end_sample, truncated):
        self.samples = samples
        self.start_sample = start_sample
        self.end_sample = end_sample
        self.truncated = truncated  # hard cut mid-speech: next batch continues it

    @property
    def start_time(self):
        return self.start_sample / SAMPLE_RATE

    @property
    def end_time(self):
        return self.end_sample / SAMPLE_RATE


class UtteranceSegmenter:
    def __init__(self, target_seconds=15.0, pause_gap=0.6, min_speech=0.35, pre_roll=0.3,
                 max_seconds=28.0, long_silence=5.0):
        self.target_frames = int(target_seconds * SAMPLE_RATE / FRAME)
        self.pause_frames = int(pause_gap * SAMPLE_RATE / FRAME)
        self.min_speech_frames = int(min_speech * SAMPLE_RATE / FRAME)
        self.pre_roll_frames = int(pre_roll * SAMPLE_RATE / FRAME)
        self.max_frames = int(max_seconds * SAMPLE_RATE / FRAME)
        self.long_silence_frames = int(long_silence * SAMPLE_RATE / FRAME)
        self.trim_frames = int(TRIM_TRAILING * SAMPLE_RATE / FRAME)

        self._pending = np.zeros(0, dtype=np.float32)
        self._pre_roll = deque(maxlen=self.pre_roll_frames)
        self._batch = []
        self._speech_frames = 0
        self._trailing_silence = 0
        self._noise = None
        self._seed = []
        self._consumed_frames = 0
        self._batch_start_frame = 0

    def set_target_seconds(self, seconds: float):
        """Adaptive batching: longer batches when recognition falls behind.

        Each call carries a fixed overhead, so fewer, fuller batches mean
        higher throughput at the price of latency.
        """
        self.target_frames = int(seconds * SAMPLE_RATE / FRAME)

    def push(self, chunk: np.ndarray):
        if chunk.size:
            self._pending = np.concatenate([self._pending, chunk]) if self._pending.size else chunk
        out = []
        pos = 0
        while self._pending.size - pos >= FRAME:
            frame = self._pending[pos:pos + FRAME]
            pos += FRAME
            utt = self._process_frame(frame)
            if utt is not None:
                out.append(utt)
        self._pending = self._pending[pos:]
        return out

    def _process_frame(self, frame):
        self._consumed_frames += 1
        rms = float(np.sqrt(np.mean(frame * frame)))

        if self._noise is None:
            self._seed.append(rms)
            if len(self._seed) >= SEED_FRAMES:
                self._noise = float(np.median(self._seed))
            self._pre_roll.append(frame)
            return None

        threshold = max(self._noise * NOISE_MULT, ABS_FLOOR)
        in_speech_run = self._trailing_silence == 0 and self._batch
        is_speech = rms > (threshold * RELEASE_MULT if in_speech_run else threshold)
        if not is_speech and not self._batch:
            self._noise = 0.98 * self._noise + 0.02 * rms

        if is_speech:
            if not self._batch:
                self._batch = list(self._pre_roll)
                self._batch_start_frame = self._consumed_frames - len(self._batch)
                self._pre_roll.clear()
            self._batch.append(frame)
            self._speech_frames += 1
            self._trailing_silence = 0
        elif self._batch:
            self._batch.append(frame)
            self._trailing_silence += 1
        else:
            self._pre_roll.append(frame)
            return None

        at_pause = self._trailing_silence >= self.pause_frames
        enough_speech = self._speech_frames >= self.target_frames

        if at_pause and enough_speech:
            return self._close(truncated=False)
        if self._trailing_silence >= self.long_silence_frames:
            return self._close(truncated=False)
        if len(self._batch) >= self.max_frames:
            return self._close(truncated=True)
        return None

    def _close(self, truncated):
        frames = self._batch
        speech_enough = self._speech_frames >= self.min_speech_frames
        start = self._batch_start_frame

        if not truncated and self._trailing_silence > self.trim_frames:
            drop = self._trailing_silence - self.trim_frames
            frames = frames[:-drop] if drop < len(frames) else frames

        end = start + len(frames)

        self._batch = []
        self._speech_frames = 0
        self._trailing_silence = 0
        if truncated:
            self._batch_start_frame = self._consumed_frames
        else:
            self._pre_roll.clear()

        if not speech_enough or not frames:
            return None
        return Utterance(np.concatenate(frames), start * FRAME, end * FRAME, truncated)

    def pending_audio(self, max_seconds=None):
        """Audio of the phrase being spoken right now, for a live draft.

        Read from another thread while this one keeps appending, so the frame
        list is snapshotted first: _close() rebinds self._batch rather than
        clearing it, so a snapshot stays valid even if the batch ends mid-read.
        """
        frames = self._batch
        if not frames:
            return None
        frames = list(frames)
        if max_seconds:
            keep = int(max_seconds * SAMPLE_RATE / FRAME)
            if len(frames) > keep:
                frames = frames[-keep:]
        return np.concatenate(frames)

    def flush_final(self):
        if self._batch:
            utt = self._close(truncated=False)
            return [utt] if utt is not None else []
        return []
