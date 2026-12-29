"""Local GigaAM v3 / v4 E2E RNNT via sherpa-onnx, CPU only.

Both engines here decode completed utterance windows with full context. v4 is
bilingual; this is not its stateful streaming export. The v3 encoder and v4
encoder are independently quantized; the rest of each RNNT stays separate.
"""
import os
import re
import threading

import numpy as np

from .paths import MODELS_DIR
from . import settings

MODEL_DIR = MODELS_DIR / "gigaam-v3-e2e"  # compatibility: v3 directory
V4_MODEL_DIR = MODELS_DIR / "gigaam-v4-rnnt"
REQUIRED = ("encoder.int8.onnx", "decoder.onnx", "joiner.onnx", "tokens.txt")

SAMPLE_RATE = 16000
# A gap this long between words is a real pause worth preserving downstream.
WORD_SPLIT_GAP = 0.8


def model_dir(engine_id=None):
    engine_id = settings.resolve_asr_engine(engine_id)
    if engine_id == "hybrid":
        raise ValueError("Hybrid requires independent model instances per channel")
    return V4_MODEL_DIR if engine_id == settings.ASR_V4 else MODEL_DIR


def _model_problems(engine_id, verify_hash=False):
    from .model_download import usable_file, V4_MODEL_FILES

    base = model_dir(engine_id)
    bad = []
    for name in REQUIRED:
        size, digest = V4_MODEL_FILES[name] if engine_id == settings.ASR_V4 else (None, None)
        if not usable_file(base / name, size, digest if verify_hash else None):
            bad.append(name)
    return bad


def is_available(engine_id=None) -> bool:
    """Cheap readiness check; exact v4 integrity is checked before model load."""
    engine_id = settings.resolve_asr_engine(engine_id)
    if engine_id == "hybrid":
        return is_available(settings.ASR_V3) and is_available(settings.ASR_V4)
    return not _model_problems(engine_id)


def default_threads(engine_id=None) -> int:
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
    # The v3 measured optimum is not transferred to v4.
    saved = settings.cpu_threads(engine_id)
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


def benchmark_threads(samples_16k, candidates=None, on_progress=None, cancel=None,
                      engine_id=None):
    """Times the engine at each thread count on real audio.

    Returns (best_threads, [(threads, times_realtime), ...]). The caller keeps
    the table so a person can see why the answer is what it is instead of being
    told a number.
    """
    import time

    engine_id = settings.resolve_asr_engine(engine_id)
    if engine_id == "hybrid":
        raise ValueError("Benchmark v3 and v4 separately before selecting Hybrid")
    candidates = candidates or thread_candidates()
    audio = np.ascontiguousarray(samples_16k, dtype=np.float32)
    seconds = audio.size / SAMPLE_RATE
    results = []
    for i, threads in enumerate(candidates):
        if cancel is not None and cancel.is_set():
            raise InterruptedError("подбор прерван")
        if on_progress:
            on_progress(i, len(candidates), threads)
        engine = GigaAmTranscriber(threads=threads, engine_id=engine_id)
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

    def __init__(self, threads: int | None = None, engine_id=None):
        self.engine_id = settings.resolve_asr_engine(engine_id)
        self.model_dir = model_dir(self.engine_id)
        # A same-size damaged v4 file also fails before native code sees it.
        # Never silently replace a chosen model with a different one.
        missing = _model_problems(self.engine_id, verify_hash=True)
        if missing:
            raise RuntimeError(
                f"Модель {self.engine_id} отсутствует или повреждена: "
                f"{', '.join(missing)}. Проверьте файлы модели.")
        import sherpa_onnx

        self.threads = threads or default_threads(self.engine_id)
        self._lock = threading.Lock()
        # v4's author-supported full-context input is 30 s; both current
        # segmenter profiles stay within this bound.
        kwargs = {}
        if self.engine_id == settings.ASR_V4:
            self.MAX_SECONDS = 30.0
            kwargs["feature_dim"] = 64
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(self.model_dir / "encoder.int8.onnx"),
            decoder=str(self.model_dir / "decoder.onnx"),
            joiner=str(self.model_dir / "joiner.onnx"),
            tokens=str(self.model_dir / "tokens.txt"),
            num_threads=self.threads,
            provider="cpu",
            model_type="nemo_transducer",
            **kwargs,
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
            if self.engine_id == settings.ASR_V4:
                # The clean pass relies on word times for diarization. Do not
                # turn an entire recognized v4 batch into one fictional word.
                raise RuntimeError("GigaAM v4 не вернула временные метки слов.")
            # Retain v3's historical fallback for that engine.
            return [(text, 0.0, len(audio) / SAMPLE_RATE)]

        durations = list(getattr(result, "durations", None) or [])
        words = _words(tokens, stamps, durations)
        if self.engine_id == settings.ASR_V4:
            # Frame rounding may cross the final waveform by one step. Keep
            # word events on the actual audio timeline; reject gross errors.
            total = len(audio) / SAMPLE_RATE
            if (not np.isfinite(stamps).all()
                    or any(b < a for a, b in zip(stamps, stamps[1:]))
                    or any(not np.isfinite((start, end)).all()
                           or start < -0.12 or end < start or end > total + 0.12
                           for _, start, end in words)):
                raise RuntimeError("GigaAM v4 вернула некорректные временные метки.")
            words = [(word, max(0.0, min(total, start)),
                      max(0.0, min(total, end))) for word, start, end in words]
        return words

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
        tok = tok.replace("▁", " ")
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
