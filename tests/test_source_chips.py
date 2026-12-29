"""Offline header source selector regressions; no devices, models, or files used."""
import ast
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QMenu, QPushButton, QVBoxLayout, QWidget
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QListWidgetItem
from app.ui.widgets import CHOSEN_ROLE, SUBTEXT_ROLE, SourceChip, RecordButton
from app.ui.helpers import set_state as _set_state
from app.ui.theme import SCARLET, COBALT

CODE = ast.parse((ROOT / "app/gui.py").read_text(encoding="utf-8"))
APP = next(n for n in CODE.body if isinstance(n, ast.ClassDef) and n.name == "App")
NAMES = {"_open_source_menu", "_set_choice", "_source_widgets",
         "_render_source_list", "_update_sources_summary", "_set_rec_mode",
         "_refresh_devices", "_toggle_chosen"}
methods = [node for node in APP.body if getattr(node, "name", "") in NAMES]
device_key = next(node for node in CODE.body if getattr(node, "name", "") == "_device_key")
scope = dict(globals(), settings=Mock(), pyaudio=types.SimpleNamespace(PyAudio=Mock()),
             list_input_sources=Mock())
exec(compile(ast.Module(body=[device_key, *methods], type_ignores=[]),
             "app/gui.py:source-selector", "exec"), scope)

def device(name, index, api="Windows WASAPI"):
    return {"name": name, "index": index, "hostApiName": api}

class Harness(QWidget):
    def __init__(self):
        super().__init__()
        self.mic_devices = [device("Mic A", 0), device("Mic A", 1, "Windows MME")]
        self.loopback_devices = [device("Headphones", 7)]
        self.mic_choice = self.loop_choice = None
        self.chip_mic = SourceChip(SCARLET, "микрофон")
        self.chip_loop = SourceChip(COBALT, "системный звук")
        self.rec = RecordButton()
        self.mic_listbox, self.loop_listbox = QListWidget(), QListWidget()
        self.mic_chosen_label, self.loop_chosen_label = QLabel(), QLabel()
        self.pause_btn, self.source_refresh_btn = QPushButton(), QPushButton()
        self.source_check_buttons = [QPushButton(), QPushButton()]
        self.profile_switch, self._reset_pause, self._warn = Mock(), Mock(), Mock()
        self._sync_asr_controls = Mock()
        lay = QVBoxLayout(self)
        for w in (self.chip_mic, self.chip_loop):
            lay.addWidget(w)
        self.chip_mic.clicked.connect(lambda: self._open_source_menu("mic"))
        self.chip_loop.clicked.connect(lambda: self._open_source_menu("loop"))
        self._render_source_list("mic")
        self._render_source_list("loop")
        self.show()

for name in NAMES:
    setattr(Harness, name, scope[name])

class SourceChipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = Harness()
        scope["settings"].reset_mock()
        scope["settings"].remembered_device.return_value = None
        self.app.processEvents()

    def tearDown(self):
        self.win.close()
        self.app.processEvents()

    def _menu_interaction(self, trigger, selections, before_click=None):
        """Use actual Qt menu execution and click its action geometry."""
        observations, errors = [], []
        pending = list(selections)
        def interact():
            menu = QApplication.activePopupWidget()
            if not isinstance(menu, QMenu):
                return
            try:
                fragment = pending.pop(0)
                observations.append([(a.text(), a.isChecked(), a.isEnabled())
                                     for a in menu.actions()])
                if before_click is not None:
                    before_click()
                if fragment is None:
                    menu.close()
                else:
                    action = next(a for a in menu.actions() if fragment in a.text())
                    QTest.mouseClick(menu, Qt.MouseButton.LeftButton,
                                     pos=menu.actionGeometry(action).center())
            except Exception as exc:
                errors.append(exc)
                menu.close()
        ticker = QTimer()
        ticker.timeout.connect(interact)
        ticker.start(30)
        def safety_close():
            popup = QApplication.activePopupWidget()
            if isinstance(popup, QMenu):
                popup.close()
        fallback = QTimer()
        fallback.timeout.connect(safety_close)
        fallback.start(1000)
        try:
            trigger()
            for _ in range(10):
                if not pending:
                    break
                QTest.qWait(20)
        finally:
            ticker.stop()
            fallback.stop()
        self.assertFalse(errors, errors)
        self.assertFalse(pending, "menu did not appear")
        return observations

    def choose(self, which, fragment, *, key=None):
        chip = self.win.chip_mic if which == "mic" else self.win.chip_loop
        def trigger():
            if key is not None:
                chip.setFocus()
                QTest.keyClick(chip, key)
            else:
                QTest.mouseClick(chip, Qt.MouseButton.LeftButton)
        return self._menu_interaction(trigger, [fragment])[0]

    def test_mouse_selects_mic_and_updates_settings(self):
        found = self.choose("mic", "Windows MME")
        self.assertIn(("Mic A · Windows MME", False, True), found)
        self.assertEqual(self.win.mic_choice, 1)
        self.assertIsNone(self.win.loop_choice)
        self.assertEqual(self.win.chip_mic._name, "Mic A")
        self.assertTrue(self.win.mic_listbox.item(1).data(CHOSEN_ROLE))
        scope["settings"].set_remembered_device.assert_called_with("mic", ("Mic A", "Windows MME"))

    def test_keyboard_enter_and_space_select_loop_reselect_does_not_clear(self):
        self.choose("loop", "Headphones", key=Qt.Key.Key_Return)
        found = self.choose("loop", "Headphones", key=Qt.Key.Key_Space)
        self.assertEqual(self.win.loop_choice, 0)
        self.assertIn(("Headphones · Windows WASAPI", True, True), found)
        self.assertEqual(self.win.chip_loop.accessibleDescription(), "Headphones")
        self.choose("loop", "Не использовать канал")
        self.assertIsNone(self.win.loop_choice)
        scope["settings"].set_remembered_device.assert_called_with("loop", None)

    def test_cancel_does_not_write_and_empty_has_refresh(self):
        self.choose("mic", None)
        scope["settings"].set_remembered_device.assert_not_called()
        self.win.mic_devices = []
        found = self.choose("mic", "Не использовать канал")
        self.assertIn(("Устройства не найдены", False, False), found)
        self.assertIn(("Обновить список устройств", False, True), found)

    def test_refreshed_device_list_reorders_but_selection_follows_identity(self):
        self.choose("mic", "Windows MME")
        scope["list_input_sources"].return_value = (list(reversed(self.win.mic_devices)), self.win.loopback_devices)
        self.win._refresh_devices()
        self.assertEqual(self.win.mic_choice, 0)
        self.assertTrue(self.win.mic_listbox.item(0).data(CHOSEN_ROLE))
        # Also simulate a reorder within the nested menu loop.
        self._menu_interaction(
            lambda: QTest.mouseClick(self.win.chip_mic, Qt.MouseButton.LeftButton),
            ["Windows WASAPI"], before_click=lambda: self.win.mic_devices.reverse())
        self.assertEqual(self.win.mic_devices[self.win.mic_choice]["index"], 0)

    def test_refresh_reopens_menu(self):
        self.win._refresh_devices = Mock()
        observations = self._menu_interaction(
            lambda: QTest.mouseClick(self.win.chip_loop, Qt.MouseButton.LeftButton),
            ["Обновить список устройств", None])
        self.assertEqual(len(observations), 2)
        self.win._refresh_devices.assert_called_once()

    def test_fixed_source_during_non_idle_states(self):
        self.choose("mic", "Windows MME")
        for mode in ("starting", "recording", "stopping", "draining"):
            self.win._set_rec_mode(mode)
            self.assertFalse(self.win.chip_mic.isEnabled())
            self.assertFalse(self.win.loop_listbox.isEnabled())
            self.assertFalse(self.win.source_refresh_btn.isEnabled())
            self.assertFalse(self.win.source_check_buttons[0].isEnabled())
            with patch.object(QMenu, "exec", new=lambda *_: self.fail("menu opened during recording")):
                QTest.mouseClick(self.win.chip_mic, Qt.MouseButton.LeftButton)
                self.win._open_source_menu("loop")
            self.win._set_choice("mic", None)
            self.assertEqual(self.win.mic_choice, 1)
        self.win._set_rec_mode("idle")
        self.assertTrue(self.win.chip_mic.isEnabled())
        self.choose("mic", "Не использовать канал")
        self.assertIsNone(self.win.mic_choice)

if __name__ == "__main__":
    unittest.main(verbosity=2)
