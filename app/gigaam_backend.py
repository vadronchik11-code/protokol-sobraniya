"""GigaAM v3 e2e backend - Russian ASR running on the CPU via sherpa-onnx.

Chosen over Parakeet after measuring both: same word accuracy, ~4x faster,
needs no GPU at all, and its output already carries punctuation, casing and
"ё". Because the vocabulary is Cyrillic-only it also cannot drift into English,
which the previous engine occasionally did.

The model is Russian-only - that is the trade for all of the above.
"""
import os
import re
import threading

import numpy as np

from .paths import MODELS_DIR

MODEL_DIR = MODELS_DIR / "gigaam-v3-e2e"
REQUIRED = ("encoder.int8.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt")

SAMPLE_RATE = 16000
# A gap this long between words is a real pause worth preserving downstream.
WORD_SPLIT_GAP = 0.8


def is_available() -> bool:
    from .model_download import usable_file
    return all(usable_file(MODEL_DIR / f) for f in REQUIRED)


def default_threads() -> int:
    """Threads for recognition: a saved measured value, or a careful guess.

    More threads is NOT faster here, which is the opposite of what it looks
    like. Measured on a 12-core/24-thread Xeon with this model:

        4 потока  21.5x реального времени
        8 потоков 26.5x   <- лучшее
        16        24.6x
        24        14.4x   <- в 1.85 раза МЕДЛЕННЕЕ восьми

    The model is small and quantised and the batches are seconds long, so past
    about eight threads ONNX Runtime spends more time synchronising its thread
    pool on every layer than it saves by splitting the work - and the upper
    half of a hyper-threaded count shares execution units anyway.

    The ceiling is therefore the model's property, not the machine's, and the
    only way to know the real optimum on a given computer is to measure it:
    that is what benchmark_threads() and the button in the window do. Two
    threads are left to the call itself - starving the meeting to transcribe
    it would be absurd.
    """
    from . import settings
    saved = settings.cpu_threads()
    if saved:
        return max(1, min(saved, os.cpu_count() or saved))
    cores = os.cpu_count() or 4
    return max(2, min(8, cores - 2))


def thread_candidates() -> list:
    """Thread counts worth measuring on this machine."""
    cores = os.cpu_count() or 4
    wanted = [2, 4, 6, 8, 12, 16, 24, 32]
    out = sorted({n for n in wanted if n <= cores} | {min(cores, 4)})
    return out or [1]


def benchmark_threads(samples_16k, candidates=None, on_progress=None, cancel=None):
    """Times the engine at each thread count on real audio.

    Returns (best_threads, [(threads, times_realtime), ...]). The caller keeps
    the table so a person can see why the answer is what it is instead of being
    told a number.
    """
    import time

    candidates = candidates or thread_candidates()
    audio = np.ascontiguousarray(samples_16k, dtype=np.float32)
    seconds = audio.size / SAMPLE_RATE
    results = []
    for i, threads in enumerate(candidates):
        if cancel is not None and cancel.is_set():
            raise InterruptedError("подбор прерван")
        if on_progress:
            on_progress(i, len(candidates), threads)
        engine = GigaAmTranscriber(threads=threads)
        try:
            engine.transcribe_words(audio[:SAMPLE_RATE * 2])  # warm-up
            # Best of three, not an average: a run that was slowed down by
            # something else on the machine says nothing about this setting.
            best = None
            for _ in range(RUNS_PER_CANDIDATE):
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("подбор прерван")
                t0 = time.perf_counter()
                engine.transcribe_words(audio)
                elapsed = time.perf_counter() - t0
                best = elapsed if best is None else min(best, elapsed)
        finally:
            engine.close()
        results.append((threads, seconds / best))
    if on_progress:
        on_progress(len(candidates), len(candidates), None)
    return _pick(results), results


# Several thread counts usually land within a few per cent of each other, well
# inside the noise of a single measurement. Among those, fewer threads is the
# better answer: the meeting itself needs the processor too, and a difference
# this small will not be noticed in a transcript that already runs twenty times
# faster than real time.
NEAR_ENOUGH = 0.95
RUNS_PER_CANDIDATE = 3


def _pick(results):
    top = max(x for _n, x in results)
    return min(n for n, x in results if x >= top * NEAR_ENOUGH)


class GigaAmTranscriber:
    """Same interface as the other backends: transcribe() -> [(text, start, end)]."""

    def __init__(self, threads: int | None = None):
        if not is_available():
            missing = [f for f in REQUIRED if not (MODEL_DIR / f).exists()]
            raise RuntimeError(f"модель GigaAM не найдена: нет {', '.join(missing)}")
        import sherpa_onnx

        self.threads = threads or default_threads()
        self._lock = threading.Lock()
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(MODEL_DIR / "encoder.int8.onnx"),
            decoder=str(MODEL_DIR / "decoder.onnx"),
            joiner=str(MODEL_DIR / "joiner.onnx"),
            tokens=str(MODEL_DIR / "tokens.txt"),
            num_threads=self.threads,
            provider="cpu",
            model_type="nemo_transducer",
        )

    # The model is an offline transducer trained on utterance-length input and
    # its positional encoding stops at 5000 encoder frames - 200 seconds. Past
    # about a minute it also starts dropping speech outright: measured on a real
    # meeting, the same five minutes yielded 1701 characters in 20 s windows,
    # 1340 in 60 s and 761 in 120 s. Callers must segment, never hand it a whole
    # recording.
    MAX_SECONDS = 180.0

    def transcribe_words(self, samples_16k: np.ndarray):
        """[(word, start, end)] for one batch, times relative to its start."""
        if samples_16k.size < SAMPLE_RATE * 0.3:
            return []
        if samples_16k.size > self.MAX_SECONDS * SAMPLE_RATE:
            raise ValueError(
                f"фрагмент {samples_16k.size / SAMPLE_RATE:.0f} с длиннее предела "
                f"модели ({self.MAX_SECONDS:.0f} с) — его нужно нарезать")
        audio = np.ascontiguousarray(samples_16k, dtype=np.float32)

        with self._lock:
            stream = self._recognizer.create_stream()
            stream.accept_waveform(SAMPLE_RATE, audio)
            self._recognizer.decode_stream(stream)
            result = stream.result

        tokens = list(result.tokens or [])
        stamps = list(result.timestamps or [])
        if not tokens or len(stamps) != len(tokens):
            text = (result.text or "").strip()
            if not text:
                return []
            # No per-token timing: the batch is one word-shaped blob.
            return [(text, 0.0, len(audio) / SAMPLE_RATE)]

        durations = list(getattr(result, "durations", None) or [])
        return _words(tokens, stamps, durations)

    def transcribe(self, samples_16k: np.ndarray, context: str | None = None):
        return _group(self.transcribe_words(samples_16k))

    def transcribe_partial(self, samples_16k):
        """A draft of a phrase that is still being spoken, or None.

        The model is offline: it cannot stream, so "live" text is made by
        decoding the unfinished batch again every half-second. The draft is
        therefore allowed to change as more words arrive, and it must never
        delay the real thing - if a finished batch is being decoded right now
        this returns None instead of queueing behind it.
        """
        if samples_16k is None or samples_16k.size < SAMPLE_RATE * 0.3:
            return None
        if samples_16k.size > self.MAX_SECONDS * SAMPLE_RATE:
            samples_16k = samples_16k[-int(self.MAX_SECONDS * SAMPLE_RATE):]
        if not self._lock.acquire(blocking=False):
            return None
        try:
            stream = self._recognizer.create_stream()
            stream.accept_waveform(
                SAMPLE_RATE, np.ascontiguousarray(samples_16k, dtype=np.float32))
            self._recognizer.decode_stream(stream)
            return _tidy((stream.result.text or "").strip())
        finally:
            self._lock.release()

    def close(self):
        self._recognizer = None


def _words(tokens, stamps, durations):
    """Rebuilds words from sub-word pieces.

    sherpa-onnx returns SentencePiece-style pieces where a leading space marks
    the start of a word (' Ко', 'л', 'ле', 'ги', ','), so word boundaries come
    straight from the tokenizer instead of being guessed.
    """
    words = []
    for i, (tok, start) in enumerate(zip(tokens, stamps)):
        end = start + durations[i] if i < len(durations) else (
            stamps[i + 1] if i + 1 < len(stamps) else start)
        if tok.startswith(" ") or not words:
            words.append([tok, start, end])
        else:
            words[-1][0] += tok
            words[-1][2] = max(words[-1][2], end)
    return [(w[0], w[1], w[2]) for w in words]


def _group(words):
    """Splits a word sequence on audible pauses."""
    chunks, current, start, prev_end = [], [], None, None
    for text, w_start, w_end in words:
        if prev_end is not None and (w_start - prev_end) > WORD_SPLIT_GAP:
            joined = "".join(current).strip()
            if joined:
                chunks.append((_tidy(joined), start, prev_end))
            current, start = [], None
        if start is None:
            start = w_start
        current.append(text)
        prev_end = w_end

    joined = "".join(current).strip()
    if joined:
        chunks.append((_tidy(joined), start, prev_end))
    return chunks


def _tidy(text: str) -> str:
    text = re.sub(r"\s+([,.!?;:%…])", r"\1", text)
    return re.sub(r"\s{2,}", " ", text).strip()
