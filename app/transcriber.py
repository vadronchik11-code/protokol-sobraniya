"""Engine selection and batching policy.

This build runs a single engine - GigaAM v3 e2e on the CPU. The Whisper and
Parakeet paths from the earlier version are gone; the previous project folder
still has them if a comparison is ever needed.
"""
ENGINE_ID = "gigaam-v3-e2e"
ENGINE_LABEL = "GigaAM v3 (русский, на процессоре)"


def build_transcriber():
    from .gigaam_backend import GigaAmTranscriber
    return GigaAmTranscriber()


def engine_available() -> bool:
    from . import gigaam_backend
    return gigaam_backend.is_available()


def engine_threads() -> int:
    from . import gigaam_backend
    return gigaam_backend.default_threads()


# Shorter batches show text sooner but give the recogniser less context to work
# with. This engine runs ~28x faster than realtime, so the batches can be far
# smaller than the previous engine needed - latency is now a real choice rather
# than something dictated by how slow recognition was.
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
DEFAULT_RESPONSIVENESS = "balanced"


def responsiveness_label(key: str) -> str:
    return dict(RESPONSIVENESS_LABELS).get(key, key)


def segmenter_profile(responsiveness: str = DEFAULT_RESPONSIVENESS) -> dict:
    return dict(RESPONSIVENESS.get(responsiveness, RESPONSIVENESS["balanced"]))


def max_adaptive_target() -> float:
    """Upper bound when the queue grows and batches get enlarged."""
    return 10.0
