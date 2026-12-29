"""Fetches the model files on first run.

This used to live in run.bat, which works from a source folder and nowhere else:
in a packaged build there is no batch file, and the first thing the program
would do is fail with "модель не найдена". So it is here, in Python, where both
the window and the installer can reach it.

Every file is downloaded to a .part and renamed only once complete, so an
interrupted download never leaves something that looks like a usable model.
"""
import hashlib
import shutil
import urllib.error
import urllib.request
from pathlib import Path

from .paths import MODELS_DIR
from . import settings

GIGAAM_BASE = "https://huggingface.co/Smirnov75/GigaAM-v3-sherpa-onnx/resolve/main"
# Data-only v4 E2E conversion, pinned to the reviewed revision and hashes.
# No downloaded Python or remote code is executed.
GIGAAM_V4_BASE = (
    "https://huggingface.co/Dmitriy-yiu/"
    "sherpa-onnx-nemo-transducer-punct-giga-am-v4-ru-en-2026-11-28/"
    "resolve/bc272f788404ed858ca7dc7141d609ba66ae4beb"
)
V4_MODEL_FILES = {
    "encoder.int8.onnx": (240077125, "fb46dc31e87e4984dae9a2505dceb2cb9bf7b45dc12992dd09425dc0a773ce9d"),
    "decoder.onnx": (4600143, "af4b2b18119edd8886f7f1707e425fdf6d33b04fecee10694946c097b75073d2"),
    "joiner.onnx": (2712927, "5dd00da87105cefba92ee239a04d6e1fdb8b22c3e8240223aa435da732828aee"),
    "tokens.txt": (9982, "4af4f59269ff664ea6a55838b12fa0cb5e07bd5e019202b4d38b3fbc9275e923"),
}
DIARIZATION_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


class Download:
    def __init__(self, url, path: Path, size_mb: float, title: str,
                 expected_bytes=None, sha256=None):
        self.url = url
        self.path = path
        self.size_mb = size_mb
        self.title = title
        self.expected_bytes = expected_bytes
        self.sha256 = sha256


def gigaam_downloads(engine_id=None):
    engine_id = settings.resolve_asr_engine(engine_id)
    if engine_id == "hybrid":
        return gigaam_downloads(settings.ASR_V3) + gigaam_downloads(settings.ASR_V4)
    if engine_id == settings.ASR_V4:
        d = MODELS_DIR / "gigaam-v4-rnnt"
        items = [
            Download(f"{GIGAAM_V4_BASE}/{name}", d / name, size / 1048576,
                     "GigaAM v4", expected_bytes=size, sha256=digest)
            for name, (size, digest) in V4_MODEL_FILES.items()
        ]
        # Preserve the MIT notice with downloaded model weights.
        return items + [Download(f"{GIGAAM_V4_BASE}/LICENSE", d / "LICENSE", 0.002,
                                 "лицензия GigaAM v4")]
    d = MODELS_DIR / "gigaam-v3-e2e"
    return [
        Download(f"{GIGAAM_BASE}/gigaam_v3_e2e_rnnt_encoder_int8.onnx",
                 d / "encoder.int8.onnx", 304, "модель распознавания"),
        Download(f"{GIGAAM_BASE}/gigaam_v3_e2e_rnnt_decoder.onnx",
                 d / "decoder.onnx", 5, "модель распознавания"),
        Download(f"{GIGAAM_BASE}/gigaam_v3_e2e_rnnt_joint.onnx",
                 d / "joiner.onnx", 1, "модель распознавания"),
        Download(f"{GIGAAM_BASE}/gigaam_v3_e2e_rnnt_tokens.txt",
                 d / "tokens.txt", 1, "модель распознавания"),
    ]


def speech_downloads(engine_id=None):
    """Compatibility name used by the existing downloader UI."""
    return gigaam_downloads(engine_id)


def diarization_downloads():
    d = MODELS_DIR / "diarization"
    return [
        Download(f"{DIARIZATION_BASE}/speaker-segmentation-models/"
                 f"sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
                 d / "segmentation.onnx", 6, "разделение голосов"),
        Download(f"{DIARIZATION_BASE}/speaker-recongition-models/"
                 f"3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
                 d / "embedding.onnx", 28, "разделение голосов"),
    ]


def usable_file(path: Path, expected_bytes=None, sha256=None) -> bool:
    """Basic file checks, optional exact size and SHA-256 integrity verification."""
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
        size = path.stat().st_size
        if expected_bytes is not None and size != expected_bytes:
            return False
        if size <= 1024:
            with path.open("rb") as f:
                if f.read(70).startswith(b"version https://git-lfs.github.com/spec/"):
                    return False
        if sha256 is not None:
            digest = hashlib.sha256()
            with path.open("rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    digest.update(block)
            if digest.hexdigest() != sha256:
                return False
        return True
    except OSError:
        return False


def missing(downloads) -> list:
    return [d for d in downloads if not usable_file(d.path, d.expected_bytes)]


def total_mb(downloads) -> float:
    return sum(d.size_mb for d in downloads)


def fetch_all(downloads, on_progress=None, cancel=None):
    """on_progress(done_mb, total_mb, title). Raises on failure."""
    total = total_mb(downloads)
    done = 0.0
    for item in downloads:
        _fetch(item, done, total, on_progress, cancel)
        done += item.size_mb
    if on_progress:
        on_progress(total, total, "готово")


def _fetch(item: Download, done_before, total, on_progress, cancel):
    item.path.parent.mkdir(parents=True, exist_ok=True)
    part = item.path.with_suffix(item.path.suffix + ".part")
    try:
        with urllib.request.urlopen(item.url, timeout=60) as response:
            length = int(response.headers.get("Content-Length") or 0)
            got = 0
            with open(part, "wb") as f:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError("загрузка прервана")
                    block = response.read(1 << 18)
                    if not block:
                        break
                    f.write(block)
                    got += len(block)
                    if on_progress:
                        share = (got / length) if length else 0.0
                        on_progress(done_before + item.size_mb * share, total,
                                    item.title)
            if (not usable_file(part, item.expected_bytes, item.sha256)
                    or (length and got != length)):
                raise RuntimeError(
                    f"Файл {item.path.name} повреждён или скачался не полностью. "
                    "Повторите загрузку.")
    except urllib.error.URLError as e:
        part.unlink(missing_ok=True)
        raise RuntimeError(
            f"не удалось скачать {item.path.name}: {e.reason}. "
            f"Проверьте интернет и запустите снова.") from e
    except BaseException:
        part.unlink(missing_ok=True)
        raise

    if item.url.endswith(".tar.bz2"):
        _extract_single_onnx(part, item.path)
    else:
        part.replace(item.path)


def _extract_single_onnx(archive: Path, target: Path):
    """The segmentation model ships inside an archive; pull out the one file."""
    import tarfile
    try:
        with tarfile.open(archive, "r:bz2") as tar:
            member = next(
                (m for m in tar.getmembers()
                 if m.name.endswith("model.onnx") and "int8" not in m.name), None)
            if member is None:
                raise RuntimeError("в архиве нет model.onnx")
            extracted = tar.extractfile(member)
            with open(target, "wb") as out:
                shutil.copyfileobj(extracted, out)
    finally:
        archive.unlink(missing_ok=True)
