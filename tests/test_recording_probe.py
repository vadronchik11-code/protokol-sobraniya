"""Offline regression: no audio hardware, microphone samples, downloads or user files."""
import ast
import json
from pathlib import Path
import subprocess
import sys
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from app.recording_probe import _check, probe


class ProbeTests(unittest.TestCase):
    def test_microphone_or_loopback_is_enough(self):
        for indexes in ((0,None),(None,4),(0,4)):
            with self.subTest(indexes=indexes):
                audio,measure=Mock(),Mock(return_value=0.1)
                self.assertEqual(_check(*indexes,lambda:audio,measure),([],[]))
                self.assertEqual([x.args[1] for x in measure.call_args_list],[i for i in indexes if i is not None])
                audio.terminate.assert_called_once()

    def test_silence_only_warns_for_mic(self):
        for indexes,warning in [((0,None),True),((None,0),False)]:
            err,warn=_check(*indexes,Mock,lambda *a,**kw:0.)
            self.assertFalse(err)
            self.assertEqual(bool(warn),warning)

    def test_reordered_or_retyped_device_is_never_sampled(self):
        for info in ({"name":"unrelated","hostApi":1},{"name":"chosen","hostApi":1,"isLoopbackDevice":True}):
            audio=Mock()
            audio.get_device_info_by_index.return_value=info
            audio.get_host_api_info_by_index.return_value={"name":"WASAPI"}
            measure=Mock()
            errors,_=_check(0,None,lambda:audio,measure,expected=(("chosen","WASAPI"),None))
            self.assertTrue(errors)
            measure.assert_not_called()
            audio.terminate.assert_called_once()

    def test_empty_file_directory_and_git_lfs_pointer_require_download(self):
        from app.model_download import usable_file
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            path=folder/"encoder.onnx"
            self.assertFalse(usable_file(folder))
            self.assertFalse(usable_file(path))
            for data,expected in [(b"",False),(b"version https://git-lfs.github.com/spec/v1\\n",False),(b"normal model bytes",True)]:
                path.write_bytes(data)
                self.assertEqual(usable_file(path),expected)

    def test_partial_audio_start_releases_both_devices_and_no_success_event(self):
        # Execute real Recorder setup/finalize using fakes so CI cannot open a device.
        import datetime as dt, threading, queue, time
        source=ast.parse((ROOT/"app/recorder.py").read_text(encoding="utf-8"))
        cls=next(n for n in source.body if getattr(n,"name","")=="Recorder")
        methods=[n for n in cls.body if getattr(n,"name","") in ("_run","finalize")]
        cap1,cap2,engine,pa,sink=Mock(),Mock(),Mock(),Mock(),Mock()
        cap2.start.side_effect=OSError("explicit fake failure")
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            writer=Mock(); writer.title="test"; writer.path=Path(d)/"test.txt"
            writer.started_at=dt.datetime.now()
            scope=dict(__package__="app",datetime=dt.datetime,time=time,build_transcriber=lambda:engine,glossary=Mock(),
                SessionWriter=lambda **kw:writer,history=Mock(),pyaudio=types.SimpleNamespace(PyAudio=lambda:pa),
                segmenter_profile=Mock(),settings=Mock(),AudioStreamCapture=Mock(side_effect=[cap1,cap2]),ChannelAudio=Mock(return_value=sink),
                _Channel=Mock(return_value=types.SimpleNamespace(kind="mic")),traceback=Mock(),threading=threading)
            temp_cls=ast.ClassDef(name="Stub",bases=[],keywords=[],body=methods,decorator_list=[])
            module=ast.fix_missing_locations(ast.Module(body=[temp_cls],type_ignores=[]))
            exec(compile(module,"<recorder>","exec"),scope)
            rec=scope["Stub"]()
            rec.mic_index,rec.loopback_index,rec.expected_devices=0,1,(None,None)
            rec.use_google_docs=rec._finalized=False
            rec.recording_profile_id=rec.recording_doc_id=None
            rec.recording_local_only=True
            rec._doc_url=rec._worker_thread=rec._doc_thread=None
            rec._streams,rec._channels,rec._audio_sinks,rec._segment_threads=[],[],[],[]
            rec._stop_evt,rec._abort_evt=threading.Event(),threading.Event()
            rec._finalize_lock,rec._work_q=threading.Lock(),queue.Queue()
            rec.on_status,rec.on_event,rec.responsiveness=Mock(),Mock(),"balanced"
            rec._run()
            for cap in (cap1,cap2): cap.stop.assert_called_once()
            pa.terminate.assert_called_once()
            sink.close.assert_called_once()
            engine.close.assert_called_once()
            self.assertTrue(rec._finalized)
            self.assertEqual(rec.on_status.call_args.args,("error","explicit fake failure"))
            self.assertNotIn(("stopped",),[c.args for c in rec.on_status.call_args_list])

    def test_bad_device_is_not_just_silence(self):
        audio=Mock()
        err,warn=_check(0,None,lambda:audio,Mock(side_effect=OSError("unplugged")))
        self.assertIn("unplugged",err[0])
        self.assertFalse(warn)
        audio.terminate.assert_called_once()

    def test_reader_dispatch_and_result(self):
        def fake(cmd,**kwargs):
            i=cmd.index("--probe-recording")
            self.assertEqual(cmd[i+2:],["-","0"])
            Path(cmd[i+1]).write_text(json.dumps([[],["hint"]]),encoding="utf-8")
        self.assertEqual(probe(None,0,run=fake),([],["hint"]))

    def test_timeout_and_child_crash_return_error(self):
        for exc in (subprocess.TimeoutExpired("probe",12),OSError("device")):
            err,warn=probe(0,None,run=Mock(side_effect=exc))
            self.assertTrue(err)
            self.assertFalse(warn)

    def test_preflight_returns_idle_on_device_failure_and_ignores_stale(self):
        # Exercise the actual Qt handler with fake view controls, no Qt required.
        app=next(n for n in ast.parse((ROOT/"app/gui.py").read_text(encoding="utf-8")).body if isinstance(n,ast.ClassDef) and n.name=="App")
        handler=next(n for n in app.body if getattr(n,"name","")=="_finish_probe")
        scope={"_set_state":Mock()}
        exec(compile(ast.Module(body=[handler],type_ignores=[]),"<handler>","exec"),scope)
        def window():
            win=Mock()
            win._closed_for_recording=False
            win._pending_device_keys=(("mic","WASAPI"),None)
            win._selected_device_keys.return_value=win._pending_device_keys
            win._device_index=lambda which: 0 if which=="mic" else None
            win.rec.mode.return_value="starting"
            return win
        win=window()
        scope["_finish_probe"](win,0,None,["portaudio init failed"],[])
        win._set_rec_mode.assert_called_once_with("idle")
        win._after_preflight.assert_not_called()
        for closed,mode in ((True,"starting"),(False,"idle")):
            win=window()
            win._closed_for_recording=closed
            win.rec.mode.return_value=mode
            scope["_finish_probe"](win,0,None,[],[])
            win._after_preflight.assert_not_called()
        win=window()
        scope["_finish_probe"](win,6,None,[],[])
        win._set_rec_mode.assert_called_once_with("idle")
        win._after_preflight.assert_not_called()

    def test_failed_audio_initialization_in_child(self):
        import tempfile
        from app.recording_probe import child
        mods={"app.audio_capture":types.SimpleNamespace(measure_level=None),
              "pyaudiowpatch":types.SimpleNamespace(PyAudio=Mock(side_effect=OSError("fake"))) }
        with tempfile.TemporaryDirectory() as d, patch.dict(sys.modules,mods):
            out=Path(d)/"result.json"
            out.with_suffix(".selection.json").write_text("[null,null]",encoding="utf-8")
            self.assertEqual(child([str(out),"1","-"]),0)
            err,warn=json.loads(out.read_text(encoding="utf-8"))
            self.assertIn("fake",err[0])
            self.assertEqual(warn,[])

if __name__=="__main__": unittest.main()
