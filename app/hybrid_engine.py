"""Two independent concrete RNNT runtimes, one durable result per utterance.

Rust is a checked implementation of the *same* model, not an ASR substitute.
The lightweight Python/sherpa-onnx path stays available. A native failure may
change the runtime once, but it never silently changes the requested model.
"""
import threading
from . import settings


class SafeTranscriber:
    def __init__(self, engine_id, threads):
        from .gigaam_backend import GigaAmTranscriber, _model_problems
        self.engine_id = settings.resolve_asr_engine(engine_id)
        if self.engine_id == settings.ASR_HYBRID:
            raise ValueError("Для Hybrid нужна отдельная модель каждого канала.")
        self.threads = threads
        self._lock = threading.Lock()
        self._python_factory = GigaAmTranscriber
        self._active = None
        self._native = False
        self._closed = False
        self._reason = ""
        if settings.use_verified_rust():
            bad = _model_problems(self.engine_id, verify_hash=True)
            if bad:
                raise RuntimeError(f"Модель {self.engine_id} отсутствует или повреждена: {', '.join(bad)}")
            try:
                from .rust_backend import try_build_rust, rust_status
                state = rust_status()
                if not state.get("ready"):
                    raise RuntimeError(state.get("reason", "Rust недоступен"))
                active = try_build_rust(engine_id=self.engine_id, threads=self.threads)
                if active is None:
                    raise RuntimeError("Rust недоступен")
                self._active = active
                self._native = True
            except Exception as e:
                self._reason = f"Rust недоступен; CPU/ONNX той же модели ({type(e).__name__})"
        if self._active is None:
            self._open_python()

    def _open_python(self):
        self._active = self._python_factory(
            engine_id=self.engine_id, threads=self.threads)
        self._native = False

    def _retire_native(self, exc):
        active, self._active = self._active, None
        self._native = False
        self._reason = f"Rust сбойнул; повтор тем же ASR в CPU/ONNX ({type(exc).__name__})"
        if active is not None:
            try:
                active.close()
            except Exception:
                pass

    def runtime_status(self):
        base = ("закрыт" if self._closed else
                "CPU/ONNX (ожидает загрузки)" if self._active is None else
                "Rust" if self._native else "CPU/ONNX")
        return f"{self.engine_id}: {base}" + (f" · {self._reason}" if self._reason else "")

    def _final(self, method, *args, **kwargs):
        # A failed native final call cannot have written anything yet. Retry
        # exactly once in Python, with the same waveform and model.
        with self._lock:
            if self._closed:
                raise RuntimeError("Модель закрыта")
            if self._active is None:
                self._open_python()
            try:
                return getattr(self._active, method)(*args, **kwargs)
            except Exception as e:
                if not self._native:
                    raise
                self._retire_native(e)
                self._open_python()
                return getattr(self._active, method)(*args, **kwargs)

    def transcribe_words(self, samples):
        return self._final("transcribe_words", samples)

    def transcribe(self, samples, context=None):
        return self._final("transcribe", samples, context=context)

    def transcribe_partial(self, samples):
        if not self._lock.acquire(blocking=False):
            return None
        try:
            if self._closed or self._active is None:
                # After a draft-only native failure, let the next durable
                # final call reopen Python; do not make a draft wait on load.
                return None
            try:
                return self._active.transcribe_partial(samples)
            except Exception as e:
                if not self._native:
                    raise
                self._retire_native(e)
                return None
        finally:
            self._lock.release()

    def close(self):
        with self._lock:
            self._closed = True
            active, self._active = self._active, None
            if active is not None:
                active.close()


class HybridTranscriber:
    """Two concrete models; never concatenate microphone and loopback audio."""
    def __init__(self, threads):
        from .transcriber import engine_map, draft_engine_map
        self.engine_id = settings.ASR_HYBRID
        self.threads = threads
        self.final_map = engine_map(self.engine_id)
        self.draft_map = draft_engine_map(self.engine_id)
        self._models = {}
        try:
            # One total budget, split across the two runtimes. If a partial
            # already in progress overlaps a final, it cannot take 2x threads.
            allocation = {
                settings.ASR_V4: max(1, threads // 2),
                settings.ASR_V3: max(1, threads - threads // 2),
            }
            for key in dict.fromkeys(self.final_map.values()):
                self._models[key] = SafeTranscriber(key, allocation[key])
        except Exception:
            self.close()
            raise

    def for_channel(self, kind, *, draft=False):
        mapping = self.draft_map if draft else self.final_map
        if kind not in mapping:
            raise ValueError(f"Неизвестный канал: {kind!r}")
        return self._models[mapping[kind]]

    def runtime_status(self):
        return " | ".join(model.runtime_status() for model in self._models.values())

    def close(self):
        for model in self._models.values():
            try:
                model.close()
            except Exception:
                pass
        self._models.clear()
