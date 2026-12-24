"""Offline Qt entry-point integration: clicks Names dialog, uses no real audio device."""
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class InlineNamesTest(unittest.TestCase):
    def test_click_switch_stop_finish_and_close(self):
        try:
            from PySide6.QtWidgets import QApplication, QMainWindow, QLabel, QPushButton, QLineEdit
        except ImportError:
            self.skipTest("PySide6 is not installed")
        import importlib.util
        env_modules = {}
        if "pyaudiowpatch" not in sys.modules and importlib.util.find_spec("pyaudiowpatch") is None:
            pa = types.ModuleType("pyaudiowpatch")
            pa.PyAudio, pa.paComplete, pa.paContinue = object, 1, 0
            env_modules["pyaudiowpatch"] = pa
        patches = patch.dict(sys.modules, env_modules)
        patches.start()
        self.addCleanup(patches.stop)
        from app import gui, player, final_pass
        from app.gui_voice_preview import VoicePreviews
        app = QApplication.instance() or QApplication([])
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        stem = Path(scratch.name) / "meeting"
        stem.with_name("meeting_я.pcm").write_bytes(bytes(16000*2))
        stem.with_name("meeting_собеседники.pcm").write_bytes(bytes(16000*2))
        original = {"title":"Meeting","epoch":"2026-01-01 09:00:00","turns":[
            {"speaker":"Host","text":"Local quote","start":0,"end":.25,"source":"mic"},
            {"speaker":"Guest","text":"Remote quote","start":.5,"end":.75,"source":"loopback"}]}
        final_pass.final_paths(stem)[1].write_text(json.dumps(original), encoding="utf-8")
        class Shell(QMainWindow):
            def _selected_entry(self): return {"local_path":str(stem.with_suffix(".txt"))}
        shell = Shell()
        shell.final_status = QLabel()
        streams = []
        class MemoryOnlyOutput:
            active = False
            closed = False
            def is_active(self): return self.active
            def start_stream(self): self.active = True
            def close(self): self.closed = True; self.active = False
        def fake_open(instance):
            instance._stream = MemoryOnlyOutput()
            streams.append(instance._stream)
        def drive(dialog):
            dialog.show()
            app.processEvents()
            controller = dialog.findChild(VoicePreviews)
            buttons = {b.accessibleName().split(".")[0]: b for b in dialog.findChildren(QPushButton)}
            a, b = buttons["Прослушать: Host"], buttons["Прослушать: Guest"]
            a.click()
            self.assertTrue(controller.player.playing)
            self.assertEqual(controller.player.length,4000)
            b.click()
            self.assertTrue(streams[0].closed)
            b.click()
            self.assertIsNone(controller.player)
            b.click()
            data, code = controller.player._callback(None,4096,None,None)
            self.assertEqual(len(data),8192)
            self.assertTrue(controller.player.finished)
            controller._tick()
            self.assertIsNone(controller.player)
            self.assertTrue(streams[-1].closed)
            a.click()
            edits = dialog.findChildren(QLineEdit)
            edits[0].setText("Renamed")
            save = next(btn for btn in dialog.findChildren(QPushButton) if btn.text().startswith("Сохранить"))
            save.click()
            self.assertTrue(streams[-1].closed)
            self.assertEqual(final_pass.load_speaker_names(stem)["Host"],"Renamed")
            self.assertEqual(json.loads(final_pass.final_paths(stem)[1].read_text()), original)
            return dialog.result()
        with patch.object(player.Player, "_open", fake_open), patch.object(gui.TintedDialog, "exec", drive):
            gui.App._rename_speakers(shell)
        shell.close()


if __name__ == "__main__":
    unittest.main()
