"""Switching regression with only synthetic local files and no capture/service calls."""
import hashlib
import json
import os
import re
import sys
import threading
import time
import wave
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
import pytest
from app import settings, transcriber, gigaam_backend, final_pass, model_download

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "tests" / "fixtures"
V3 = "gigaam-v3-e2e"
V4 = "gigaam-v4-e2e"
WEIGHTS = {V3: "gigaam-v3-e2e", V4: "gigaam-v4-rnnt"}


@pytest.fixture(autouse=True)
def isolated_local_settings(monkeypatch, tmp_path):
    p = tmp_path / "settings.local.json"
    monkeypatch.setattr(settings, "SETTINGS_PATH", p)
    monkeypatch.delenv(settings.DRIVE_FOLDER_ENV, raising=False)
    settings.save({"local_only": True, "cpu_threads": 6, "asr_engine": V3, "asr_rust_verified": False})
    return p


def test_settings_legacy_and_persistence(isolated_local_settings):
    path = isolated_local_settings
    assert settings.asr_engine() == V3
    assert settings.cpu_threads(V3) == 6
    settings.set_asr_engine(V4)
    settings.set_cpu_threads(4)
    assert settings.asr_engine() == V4
    assert settings.cpu_threads() == 4
    assert settings.cpu_threads(V3) == 6
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["asr_engine"] == V4 and data["cpu_threads"] == 6
    assert data["cpu_threads_v4"] == 4
    settings.set_asr_engine(V3)
    settings.set_cpu_threads(2)
    assert settings.cpu_threads(V3) == 2
    assert settings.cpu_threads(V4) == 4
    settings.set_asr_engine(V4)
    assert settings.cpu_threads() == 4
    assert "v4" in transcriber.engine_label().casefold()


@pytest.mark.parametrize("bad", ["../gigaam-v4-rnnt", "does-not-exist"])
def test_bad_engine_cannot_escape_known_ids(bad, isolated_local_settings):
    # Corrupted or legacy value must not escape to arbitrary paths.
    settings.save({"asr_engine": bad})
    with pytest.raises(ValueError):
        settings.asr_engine()
    with pytest.raises(ValueError):
        settings.set_asr_engine(bad)
    # The explicit bad configuration cannot accidentally open a fallback model.
    with pytest.raises(ValueError):
        gigaam_backend.model_dir(bad)
    settings.set_asr_engine(V3)
    assert settings.asr_engine()==V3


def test_model_file_paths_and_missing_model_isolation(monkeypatch, tmp_path):
    actual = [model_download.speech_downloads(key) for key in (V3, V4)]
    for key, entries in zip((V3, V4), actual):
        assert len(entries) >= 4
        expected = ROOT / "models" / WEIGHTS[key]
        paths = {Path(x.path).resolve() for x in entries}
        required={(expected / f).resolve() for f in gigaam_backend.REQUIRED}
        if key==V4: required.add((expected / "LICENSE").resolve())
        assert paths == required
        assert all(p.is_file() for p in paths)
    # Both exist in the copy; introduce a simulated missing v4 encoder without
    # modifying either model, and verify availability depends on the selected key.
    real_usable = model_download.usable_file
    missing = (ROOT / "models" / WEIGHTS[V4] / "encoder.int8.onnx").resolve()
    monkeypatch.setattr(model_download, "usable_file", lambda p,*args,**kwargs: Path(p).resolve() != missing and real_usable(p,*args,**kwargs))
    assert transcriber.engine_available(V3)
    assert not transcriber.engine_available(V4)
    settings.set_asr_engine(V4)
    assert not transcriber.engine_available()
    with pytest.raises(RuntimeError):
        transcriber.build_transcriber() # explicit missing v4 cannot quietly run v3


def _audio(filename):
    path = ASSETS / filename
    assert path.is_file(), f"Required synthetic control missing: {path}"
    with wave.open(str(path), "rb") as f:
        assert (f.getnchannels(), f.getframerate(), f.getsampwidth()) == (1, 16000, 2)
        return np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype(np.float32)/32768


def norm(s):
    return re.findall(r"[0-9a-zа-я]+", s.casefold().replace("ё", "е"))


@pytest.mark.parametrize("engine_id", [V3, V4])
def test_real_local_transcriber_methods_and_timestamp_contract(engine_id):
    settings.set_asr_engine(engine_id)
    settings.set_cpu_threads(4)
    assert transcriber.engine_available()
    model = transcriber.build_transcriber()
    all_observations = []
    try:
        assert model.threads == 4
        assert model.engine_id == engine_id
        for filename, key_words in [("Irina-01.wav", {"коллеги", "собрание"}), ("Pavel-02.wav", {"расписание", "пятницы"})]:
            audio = _audio(filename)
            t = time.perf_counter()
            timed_words = model.transcribe_words(audio)
            groups = model.transcribe(audio)
            partial = model.transcribe_partial(audio[:64000])
            assert len(timed_words) >= 5
            assert groups and partial
            assert all(0 <= start <= end <= audio.size/16000+.10 for _, start, end in timed_words)
            assert all(a[1] <= b[1] for a, b in zip(timed_words, timed_words[1:]))
            text = "".join(w[0] for w in timed_words)
            assert key_words <= set(norm(text)), (filename, text)
            assert norm(" ".join(g[0] for g in groups)) == norm(text)
            assert "▁" not in text
            # Existing decoder lock is non-blocking for disposable drafts.
            with model._lock:
                assert model.transcribe_partial(audio) is None
            all_observations.append(dict(fixture=filename, words=len(timed_words), blocks=len(groups), partial=partial, text=text, elapsed_s=time.perf_counter()-t))
    finally:
        model.close()
    print("SYNTHETIC_ACTUAL", engine_id, json.dumps(all_observations, ensure_ascii=False))


@pytest.mark.parametrize("initial,other", [(V3,V4),(V4,V3)])
def test_final_pass_keeps_job_snapshot_and_writes_synthetic_artifacts(initial, other, monkeypatch, tmp_path):
    settings.set_asr_engine(initial)
    settings.set_cpu_threads(2, initial)
    settings.set_cpu_threads(6, other)
    stem = tmp_path / "synthetic-only"
    source = stem.with_name(stem.name + final_pass.CHANNELS[0][0] + ".wav")
    import shutil
    shutil.copyfile(ASSETS/"Irina-01.wav", source)
    live = stem.with_suffix(".txt")
    live.write_text("unchanged-live-sentinel", encoding="utf-8")
    initial_bytes = live.read_bytes()
    stub = Mock()
    stub.transcribe_words.return_value = [(" Коллеги",.1,.3),(" собрание",.4,.7)]
    fake_build = Mock(return_value=stub)
    # Imports are allowed at module or method scope; patch both if imported already.
    monkeypatch.setattr(transcriber, "build_transcriber", fake_build)
    if hasattr(final_pass, "build_transcriber"):
        monkeypatch.setattr(final_pass, "build_transcriber", fake_build)
    monkeypatch.setattr(settings, "host_name", lambda: "QA HOST")
    monkeypatch.setattr(final_pass.glossary, "load", lambda: Mock(apply=lambda text:text))
    job = final_pass.FinalPassJob(stem, "Local QA", datetime(2026,1,1))
    settings.set_asr_engine(other)
    settings.set_cpu_threads(8, initial) # snapshot must not reread thread setting either
    turns = job.run(diarize=False)
    call = fake_build.call_args
    kwargs = call.kwargs
    chosen = kwargs.get("engine_id", call.args[0] if call.args else None)
    threads = kwargs.get("threads", call.args[1] if len(call.args)>1 else None)
    assert (chosen,threads)==(initial,2)
    assert turns and all(t.source=="mic" for t in turns)
    assert live.read_bytes() == initial_bytes
    txt, jp, _ = final_pass.final_paths(stem)
    assert txt.is_file() and jp.is_file()
    data = json.loads(jp.read_text(encoding="utf-8"))
    assert data.get("asr_engine", data.get("engine_id")) == initial
    assert final_pass.load_turns(stem)[2]


def test_recorder_selection_is_frozen_at_construction():
    from app.recorder import Recorder
    settings.set_asr_engine(V4)
    settings.set_cpu_threads(4,V4)
    recorder = Recorder()
    settings.set_asr_engine(V3)
    settings.set_cpu_threads(2,V4)
    assert recorder.engine_id == V4
    assert recorder.engine_id != settings.asr_engine()


def test_qt_switch_and_locks_without_hardware_network(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from app.gui import App
    app = QApplication.instance() or QApplication([])
    # Skip only unsafe external discovery/device opening. Real GUI widgets, slots,
    # selection persistence, and enable/disable state are exercised.
    for name in ("_refresh_devices","_refresh_history","_apply_profile","_check_models","_update_gdoc_status"):
        monkeypatch.setattr(App,name,lambda self:None,raising=False)
    settings.set_asr_engine(V3)
    win = App()
    try:
        win.show()
        app.processEvents()
        box = win.asr_engine_box
        assert box.currentData() == V3
        assert box.findData(V4)>=0
        assert box.isEnabled()
        counter = []
        QTimer.singleShot(30,lambda: counter.append("responding"))
        box.setCurrentIndex(box.findData(V4))
        QTest.qWait(120)
        assert counter, "Qt event loop failed to run after switch"
        assert settings.asr_engine()==V4
        assert box.currentData()==V4
        assert "v4" in win.asr_badge.text().casefold()
        for mode in ("starting","recording","draining","stopping"):
            win._set_rec_mode(mode)
            assert not box.isEnabled(), mode
            box.setCurrentIndex(box.findData(V3))
            assert settings.asr_engine()==V4 and box.currentData()==V4
        win._set_rec_mode("idle")
        assert box.isEnabled()
        win._final_cancel = threading.Event()
        win._sync_asr_controls()
        assert not box.isEnabled()
        win._final_cancel = None
        win._sync_asr_controls()
        assert box.isEnabled()
        win._asr_tuning = True
        win._sync_asr_controls()
        assert not box.isEnabled()
        win._asr_tuning = False
        win._sync_asr_controls()
        assert box.isEnabled()
        box.setCurrentIndex(box.findData(V3))
        app.processEvents()
        assert settings.asr_engine()==V3
        assert "v3" in win.asr_badge.text().casefold()
    finally:
        win.close()
        app.processEvents()


def test_hash_mismatch_detected_before_loading_v4(monkeypatch, tmp_path):
    # Same size wrong hash must be rejected even when readiness check passes.
    home = tmp_path / "fake-model"; home.mkdir()
    f = home / "tokens.txt"; f.write_bytes(b"right")
    digest = hashlib.sha256(f.read_bytes()).hexdigest()
    assert model_download.usable_file(f,5,digest)
    f.write_bytes(b"wrong")
    assert model_download.usable_file(f,5)
    assert not model_download.usable_file(f,5,digest)
    real = model_download.usable_file
    hash_checked = []
    def bad_hash(path, expected_bytes=None, sha256=None):
        if sha256:
            hash_checked.append(path)
            return False
        return real(path,expected_bytes,sha256)
    monkeypatch.setattr(model_download,"usable_file",bad_hash)
    settings.set_asr_engine(V4)
    assert transcriber.engine_available()
    with pytest.raises(RuntimeError):
        transcriber.build_transcriber()
    assert hash_checked


def test_history_engine_metadata_survives_finalization(monkeypatch, tmp_path):
    from app import history
    folder=tmp_path/"sessions";folder.mkdir()
    idx=folder/"index.json"
    monkeypatch.setattr(history,"SESSIONS_DIR",folder)
    monkeypatch.setattr(history,"INDEX_PATH",idx)
    # Legacy entry and another modern entry should coexist.
    a=folder/"legacy.txt"; b=folder/"new.txt"
    history.add_entry("Legacy",str(a),"2026-01-01")
    history.add_entry("New",str(b),"2026-01-02",asr_engine=V4)
    history.add_entry("New",str(b),"2026-01-02",ended_at="2026-01-02 10:00")
    entries=json.loads(idx.read_text(encoding="utf-8"))
    by_title={e["title"]:e for e in entries}
    assert by_title["New"]["asr_engine"]==V4
    assert "asr_engine" not in by_title["Legacy"]
