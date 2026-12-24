"""Fetches the model files on first run.

This used to live in run.bat, which works from a source folder and nowhere else:
in a packaged build there is no batch file, and the first thing the program
would do is fail with "модель не найдена". So it is here, in Python, where both
the window and the installer can reach it.

Every file is downloaded to a .part and renamed only once complete, so an
interrupted download never leaves something that looks like a usable model.
"""
import shutil
import urllib.error
import urllib.request
from pathlib import Path

from .paths import MODELS_DIR

GIGAAM_BASE = "https://huggingface.co/Smirnov75/GigaAM-v3-sherpa-onnx/resolve/main"
DIARIZATION_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


class Download:
    def __init__(self, url, path: Path, size_mb: float, title: str):
        self.url = url
        self.path = path
        self.size_mb = size_mb
        self.title = title


def speech_downloads():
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


def usable_file(path: Path) -> bool:
    """Quick local check for common broken git/zip downloads, not full ONNX validation."""
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return False
        if path.stat().st_size <= 1024:
            with path.open("rb") as f:
                return not f.read(70).startswith(b"version https://git-lfs.github.com/spec/")
        return True
    except OSError:
        return False


def missing(downloads) -> list:
    return [d for d in downloads if not usable_file(d.path)]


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
            if not usable_file(part) or (length and got != length):
                raise RuntimeError(f"Файл {item.path.name} скачался не полностью. Повторите загрузку.")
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
