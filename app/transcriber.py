"""Engine selection and batching policy for local offline RNNT models.

Both versions support local recognition and cosmetic live drafts. A true
stateful streaming graph is a different integration, not what v4 does here.
"""
import os
from . import settings

# Kept for older imports; engine_label() is the dynamic user-facing label.
ENGINE_ID = settings.ASR_V3
ENGINE_LABEL = "GigaAM v3 (русский, на процессоре)"
ENGINE_OPTIONS = [
    (settings.ASR_V3, ENGINE_LABEL),
    (settings.ASR_V4, "GigaAM v4 (русский / английский, CPU, полный контекст)"),
    (settings.ASR_HYBRID, "Hybrid v3/v4 (микрофон v4, собеседники v3)"),
]


def engine_label(engine_id=None) -> str:
    return dict(ENGINE_OPTIONS)[settings.resolve_asr_engine(engine_id)]


def engine_map(engine_id=None) -> dict:
    key = settings.resolve_asr_engine(engine_id)
    if key == settings.ASR_HYBRID:
        return {"mic": settings.ASR_V4, "loopback": settings.ASR_V3}
    return {"mic": key, "loopback": key}


def draft_engine_map(engine_id=None) -> dict:
    key = settings.resolve_asr_engine(engine_id)
    # Fast cosmetic drafts share the v3 runtime, but never share channel audio.
    return ({"mic": settings.ASR_V3, "loopback": settings.ASR_V3}
            if key == settings.ASR_HYBRID else engine_map(key))


def build_transcriber(engine_id=None, threads=None):
    from .hybrid_engine import SafeTranscriber, HybridTranscriber

    key = settings.resolve_asr_engine(engine_id)
    n = threads or engine_threads(key)
    if key == settings.ASR_HYBRID:
        return HybridTranscriber(threads=n)
    return SafeTranscriber(key, n)


def channel_transcriber(transcriber, kind, *, draft=False):
    """Concrete model for a channel. Legacy single engines still work."""
    if getattr(transcriber, "engine_id", None) == settings.ASR_HYBRID:
        return transcriber.for_channel(kind, draft=draft)
    return transcriber


def runtime_status(transcriber):
    describe = getattr(transcriber, "runtime_status", None)
    result = describe() if callable(describe) else ""
    return result if isinstance(result, str) else ""


def engine_available(engine_id=None) -> bool:
    from . import gigaam_backend
    return all(gigaam_backend.is_available(key)
               for key in set(engine_map(engine_id).values()))


def engine_threads(engine_id=None) -> int:
    from . import gigaam_backend
    key = settings.resolve_asr_engine(engine_id)
    if key == settings.ASR_HYBRID:
        cores = os.cpu_count() or 4
        saved = settings.cpu_threads(key)
        return max(1, min(cores, saved if saved else max(2, min(8, cores - 2))))
    return gigaam_backend.default_threads(key)


# Shorter batches show text sooner but give either offline recogniser less
# context. These are segmentation settings, not measured inference latency.
RESPONSIVENESS = {
    "fast":     dict(target_seconds=1.5, pause_gap=0.3, max_seconds=4.0,  long_silence=0.6),
    "balanced": dict(target_seconds=3.0, pause_gap=0.4, max_seconds=7.0,  long_silence=1.0),
    "quality":  dict(target_seconds=8.0, pause_gap=0.5, max_seconds=15.0, long_silence=1.5),
}
RESPONSIVENESS_LABELS = [
    ("fast",     "быстрый — текст через 2-4 сек"),
    ("balanced", "баланс — текст через 3-7 сек (рекомендуется)"),
    ("quality",  "качество — текст через 8-15 сек, фразы целее"),
]
DEFAULT_RESPONSIVENESS = "fast"


def responsiveness_label(key: str) -> str:
    return dict(RESPONSIVENESS_LABELS).get(key, key)


def segmenter_profile(responsiveness: str = DEFAULT_RESPONSIVENESS) -> dict:
    return dict(RESPONSIVENESS.get(responsiveness, RESPONSIVENESS["balanced"]))


def max_adaptive_target() -> float:
    """Upper bound when the queue grows and batches get enlarged."""
    return 10.0
