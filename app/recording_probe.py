"""Isolate PortAudio device checks: a faulty driver must not lock the Record button."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def verify_selected(audio, index, expected, is_loop):
    if expected is None:  # Older callers/tests without a saved selection.
        return
    info = audio.get_device_info_by_index(index)
    api = audio.get_host_api_info_by_index(info["hostApi"])["name"]
    if (info["name"], api) != tuple(expected) or bool(info.get("isLoopbackDevice")) != is_loop:
        raise OSError("Список устройств изменился. Обновите источники и выберите устройство снова.")


def _check(mic, loop, factory, measure, expected=(None, None)):
    errors, warnings = [], []
    audio = factory()
    try:
        for slot, (index, name) in enumerate(((mic, "Микрофон"), (loop, "Системный звук"))):
            if index is None:
                continue
            try:
                verify_selected(audio, index, expected[slot], slot == 1)
                peak = measure(audio, index, duration=0.8)
            except Exception as exc:
                errors.append(f"{name}: не удалось открыть устройство ({exc}).")
                continue
            if name == "Микрофон" and peak < 0.005:
                warnings.append("На микрофоне пока тишина. Если вы ещё не говорили, это нормально.")
    finally:
        audio.terminate()
    return errors, warnings


def child(args):
    # This subprocess samples peak levels only; it cannot start a real recording.
    dest, mic, loop = args
    try:
        from .audio_capture import measure_level
        import pyaudiowpatch as pyaudio
        request = Path(dest).with_suffix(".selection.json")
        expected = json.loads(request.read_text(encoding="utf-8"))
        errors, warnings = _check(None if mic == "-" else int(mic),
                                  None if loop == "-" else int(loop), pyaudio.PyAudio, measure_level, expected)
    except Exception as exc:
        errors, warnings = [f"Не удалось проверить аудиоустройства: {exc}"], []
    with Path(dest).open("x", encoding="utf-8") as file:
        json.dump([errors, warnings], file, ensure_ascii=False)
    return 0


def probe(mic, loop, *, expected=(None, None), run=subprocess.run, timeout=12):
    root = Path(__file__).resolve().parent.parent
    cmd = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(root / "main.py")]
    try:
        with tempfile.TemporaryDirectory(prefix="protocol-probe-") as directory:
            result = Path(directory) / "result.json"
            result.with_suffix(".selection.json").write_text(json.dumps(expected), encoding="utf-8")
            args = [*cmd, "--probe-recording", str(result),
                    "-" if mic is None else str(mic), "-" if loop is None else str(loop)]
            run(args, timeout=timeout, check=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            errors, warnings = json.loads(result.read_text(encoding="utf-8"))
            if not all(isinstance(group, list) and all(isinstance(v, str) for v in group)
                       for group in (errors, warnings)):
                raise ValueError("invalid result")
            return errors, warnings
    except subprocess.TimeoutExpired:
        return ["Устройство не ответило за 12 секунд. Проверьте подключение и доступ к микрофону в Windows, затем повторите."], []
    except Exception as exc:
        return [f"Проверка устройств не завершена ({exc}). Откройте «Источники» и повторите."], []
