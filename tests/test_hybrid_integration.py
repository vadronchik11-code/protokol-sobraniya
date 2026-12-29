"""Integration invariants for the local Hybrid mode. No meeting files, network or devices."""
import json
from pathlib import Path
from unittest.mock import Mock
import pytest
from app import settings, transcriber, hybrid_engine
V3='gigaam-v3-e2e'; V4='gigaam-v4-e2e'; H='hybrid'

@pytest.fixture(autouse=True)
def temp_settings(monkeypatch,tmp_path):
    p=tmp_path/'local-only-settings.json'
    monkeypatch.setattr(settings,'SETTINGS_PATH',p)
    settings.save({'local_only':True,'cpu_threads':6,'cpu_threads_v4':4,'asr_engine':V3,'asr_rust_verified':False})
    return p

def test_hybrid_adapter_routes_to_unchanged_models(monkeypatch):
    engines={}
    class Fake:
        def __init__(self,key,threads):
            self.engine_id=key;self.threads=threads;self.closed=False;engines[key]=self
        def close(self):self.closed=True
    monkeypatch.setattr(hybrid_engine,'SafeTranscriber',Fake)
    settings.set_asr_engine(H)
    assert transcriber.engine_map()=={'mic':V4,'loopback':V3}
    assert transcriber.draft_engine_map()=={'mic':V3,'loopback':V3}
    x=transcriber.build_transcriber(threads=4)
    assert x.engine_id==H
    assert x.for_channel('mic').engine_id==V4
    assert x.for_channel('loopback').engine_id==V3
    assert x.for_channel('mic',draft=True).engine_id==V3
    assert x.for_channel('loopback',draft=True).engine_id==V3
    with pytest.raises(ValueError):x.for_channel('alien')
    x.close()
    assert len(engines)==2 and all(v.closed for v in engines.values())

def test_three_independent_thread_settings_and_default():
    assert settings.asr_engine()==V3
    settings.set_asr_engine(H)
    settings.set_cpu_threads(8)
    assert settings.cpu_threads(H)==8
    assert settings.cpu_threads(V3)==6
    assert settings.cpu_threads(V4)==4
    assert settings.asr_engine()==H

def test_gui_catalog_supports_hybrid():
    assert set(dict(transcriber.ENGINE_OPTIONS))=={V3,V4,H}
    assert "hybrid" in transcriber.engine_label(H).casefold()

def test_rust_failure_retries_same_model_once_not_cross_model(monkeypatch):
    # SafeTranscriber runtime fallback's final calls are made before writer commit.
    # This isolated instance avoids loading any native DLL or inference.
    import threading,numpy as np
    fake=Mock();failed=Mock();failed.transcribe.side_effect=RuntimeError('test failure')
    fake.transcribe.return_value=[('локальный тест',0.,.25)]
    obj=object.__new__(hybrid_engine.SafeTranscriber)
    obj.engine_id=V4;obj.threads=4;obj._lock=threading.Lock()
    obj._active=failed;obj._native=True;obj._closed=False;obj._reason=''
    factory=Mock(return_value=fake);obj._python_factory=factory
    audio=np.zeros(16000,dtype=np.float32)
    assert obj.transcribe(audio)==fake.transcribe.return_value
    factory.assert_called_once_with(engine_id=V4,threads=4)
    failed.close.assert_called_once()
    failed.transcribe.assert_called_once()
    fake.transcribe.assert_called_once()
    assert obj._native is False
    assert obj.engine_id==V4
    obj.close()

def test_hybrid_final_job_snapshots_selected_map(monkeypatch,tmp_path):
    from app.final_pass import FinalPassJob
    from datetime import datetime
    settings.set_asr_engine(H);settings.set_cpu_threads(4,H)
    job=FinalPassJob(tmp_path/'synthetic', 'QA', datetime(2026,1,1))
    settings.set_asr_engine(V3)
    assert job.engine_id==H and job.threads==4
    # App can serialize immutable model route with the final artifact; loaded
    # configuration changes must not turn old mic v4 work into v3.
    assert transcriber.engine_map(job.engine_id)=={'mic':V4,'loopback':V3}

def test_replay_output_synthetic_overlap_if_available():
    root=Path(__file__).resolve().parents[1]
    result=root/'dot-audit'/'synthetic-overlap'/'hybrid'/'metrics.json'
    if not result.exists():pytest.skip('Run the separate timed synthetic overlap replay first')
    d=json.loads(result.read_text(encoding='utf-8'))
    assert d['synthetic'] and d['nominal_recording_s']==12
    assert d['status']=='COMPLETE'
    assert d['errors']==0 and d['invalid_commit_intervals']==0
    assert d['batches_done']==d['batches_enqueued'] and d['queue_remaining']==0
    for ch in ('mic','loopback'):
        metric=d['channels'][ch]
        assert metric['source_drop_frames']==0 and metric['duplicate_commits']==0
        assert metric['committed_segments']>0
        assert metric['draft_matched_batches']>0, f'No visible draft on {ch}'
    traces=(result.parent/'private-trace.jsonl').read_text(encoding='utf-8')
    commits=[json.loads(line) for line in traces.splitlines()]
    words={ch:' '.join(e['text'] for e in commits if e['kind']=='commit' and e['channel']==ch).lower() for ch in ('mic','loopback')}
    assert 'коллеги' in words['mic'] and 'собрание' in words['mic']
    assert 'анна' in words['loopback'] and 'расписание' in words['loopback']
    assert 'расписание' not in words['mic'] and 'собрание' not in words['loopback']
