from app import settings, transcriber

def test_clean_4_defaults(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.local.json")
    assert settings.asr_engine() == settings.ASR_HYBRID
    assert settings.use_verified_rust()
    assert settings.local_only()
    assert transcriber.DEFAULT_RESPONSIVENESS == "fast"
    settings.set_asr_engine(settings.ASR_V3)
    settings.set_local_only(False)
    settings.save({settings.ASR_RUST_KEY: False})
    assert settings.asr_engine() == settings.ASR_V3
    assert not settings.local_only()
    assert not settings.use_verified_rust()
