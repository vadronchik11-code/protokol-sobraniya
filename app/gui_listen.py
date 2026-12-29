"""The listening window: a saved meeting with its text, a player and a jump
from any line to the moment it was said."""
import bisect
import os
import re
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QSpinBox, QTextEdit, QVBoxLayout, QWidget)

from . import final_pass, session_audio, settings, wav_io
from .player import Player
from .ui import theme
from .ui.helpers import label as _label, set_state as _set_state
from .ui.theme import INK3
from .ui.widgets import Combo, IconButton, TranscriptHighlighter, Toggle

_TIME = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]")
LEAD_IN = 1.5          # start a little before the line, so its first word is not cut


def _fmt(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def _epoch(entry) -> datetime:
    """The moment sample 0 of the audio was taken. Newer recordings store it;
    for older ones the final pass knows it, and failing that the session start
    is within a few seconds of it."""
    raw = entry.get("audio_epoch")
    if raw:
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            pass
    try:
        _title, epoch, turns = final_pass.load_turns(final_pass.stem_of(entry["local_path"]))
        if turns and epoch:
            return epoch
    except Exception:
        pass
    try:
        return datetime.fromisoformat(entry["started_at"])
    except Exception:
        return datetime.now()


class _TextView(QTextEdit):
    lineClicked = Signal(int)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if not self.textCursor().hasSelection():
            self.lineClicked.emit(self.cursorForPosition(e.pos()).blockNumber())


class ListenDialog(QDialog):
    mixReady = Signal(object, str)

    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.mixReady.connect(self._mix_ready)
        self.setWindowTitle("Прослушать запись")
        self.setMinimumSize(980, 640)
        self.resize(1100, 740)
        stem = final_pass.stem_of(entry["local_path"])
        self._stem = stem
        self._entry = entry
        self.player = Player(wav_io.find_channel_audio(stem, "_я"),
                             wav_io.find_channel_audio(stem, "_собеседники"))
        epoch = _epoch(entry)
        self._epoch_secs = epoch.hour * 3600 + epoch.minute * 60 + epoch.second
        self._line_times: list[float] = []     # audio seconds per transcript line
        self._line_blocks: list[int] = []
        self._current = -1
        self._dragging = False

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(_label(entry.get("title", "Запись"), "H2"))
        head.addStretch(1)
        self.info = _label("", "Hint")
        head.addWidget(self.info)
        root.addLayout(head)

        self.view = _TextView()
        self.view.setObjectName("Transcript")
        self.view.setReadOnly(True)
        self.view.document().setDefaultFont(theme.text_font(12))
        self._highlighter = TranscriptHighlighter(self.view.document(), settings.host_name)
        self.view.lineClicked.connect(self._on_line)
        root.addWidget(self.view, 1)
        self._load_text(Path(entry["local_path"]))

        if self.player.length == 0:
            root.addWidget(_label(
                "Для этой записи звук не сохранён — слушать нечего.", "Warn", wrap=True))
            return

        # ---- transport
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.back_btn = IconButton("", "back")
        self.back_btn.setFixedSize(44, 40)
        self.back_btn.setToolTip("Назад на 10 секунд")
        self.play_btn = IconButton("", "play")
        self.play_btn.setObjectName("Primary")
        self.play_btn.setFixedSize(52, 40)
        self.fwd_btn = IconButton("", "fwd")
        self.fwd_btn.setFixedSize(44, 40)
        self.fwd_btn.setToolTip("Вперёд на 10 секунд")
        self.back_btn.clicked.connect(lambda: self._jump(-10))
        self.fwd_btn.clicked.connect(lambda: self._jump(10))
        self.play_btn.clicked.connect(self._toggle)
        self.time_label = _label("00:00 / 00:00", "Muted")
        self.time_label.setMinimumWidth(130)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, int(self.player.duration * 10))
        self.slider.sliderPressed.connect(lambda: setattr(self, "_dragging", True))
        self.slider.sliderReleased.connect(self._slider_released)
        self.slider.valueChanged.connect(self._slider_moved)
        bar.addWidget(self.back_btn)
        bar.addWidget(self.play_btn)
        bar.addWidget(self.fwd_btn)
        bar.addWidget(self.time_label)
        bar.addWidget(self.slider, 1)
        root.addLayout(bar)

        # ---- options
        opts = QHBoxLayout()
        opts.setSpacing(14)
        opts.addWidget(_label("Слушать", "Muted"))
        self.mode_box = Combo()
        self.mode_box.addItem("Оба голоса вместе", "both")
        self.mode_box.addItem("Только я", "me")
        self.mode_box.addItem("Только собеседники", "them")
        for i, which in ((1, "me"), (2, "them")):
            if not self.player.has(which):
                self.mode_box.model().item(i).setEnabled(False)
        self.mode_box.currentIndexChanged.connect(self._mode_changed)
        opts.addWidget(self.mode_box)
        opts.addSpacing(8)
        opts.addWidget(_label("Громкость", "Muted"))
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(80)
        self.vol.setFixedWidth(120)
        self.vol.valueChanged.connect(self._volume)
        opts.addWidget(self.vol)
        self.boost = Toggle()
        self.boost.toggled.connect(self._boost)
        opts.addWidget(self.boost)
        opts.addWidget(_label("Усилить тихий звук"))
        opts.addStretch(1)
        opts.addWidget(_label("Сдвиг текста, сек", "Muted"))
        self.shift = QSpinBox()
        self.shift.setRange(-120, 120)
        self.shift.setToolTip("Если строки попадают не на тот момент звука, сдвиньте")
        self.shift.valueChanged.connect(self._reindex)
        opts.addWidget(self.shift)
        mix_btn = QPushButton("Общий файл…")
        mix_btn.setToolTip("Один файл со всеми голосами, чтобы слушать в любом плеере")
        mix_btn.clicked.connect(self._open_mix)
        opts.addWidget(mix_btn)
        root.addLayout(opts)
        self.status = _label("Нажмите на любую строку текста — запись начнётся с этого места.", "Hint")
        root.addWidget(self.status)

        self._volume(self.vol.value())
        self._reindex()
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ----------------------------------------------------------- window
    def showEvent(self, ev):
        super().showEvent(ev)
        theme.tint_window_chrome(self)

    def closeEvent(self, ev):
        self._shutdown()
        super().closeEvent(ev)

    def done(self, r):
        self._shutdown()
        super().done(r)

    def _shutdown(self):
        if hasattr(self, "_timer"):
            self._timer.stop()
        self.player.close()

    # ------------------------------------------------------------- text
    def _load_text(self, path: Path):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        lines = text.splitlines()
        self.view.setPlainText("\n".join(lines))
        self._raw_times = []
        self._raw_blocks = []
        for i, line in enumerate(lines):
            m = _TIME.match(line)
            if m:
                secs = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
                self._raw_times.append(secs)
                self._raw_blocks.append(i)

    def _reindex(self, *_):
        """Wall-clock stamps of the lines -> positions in the audio."""
        shift = self.shift.value() if hasattr(self, "shift") else 0
        times = []
        for secs in self._raw_times:
            t = secs - self._epoch_secs
            if t < -3600:          # the meeting ran past midnight
                t += 86400
            times.append(max(0.0, t + shift))
        self._line_times = times
        self._line_blocks = list(self._raw_blocks)
        if hasattr(self, "info"):
            self.info.setText(f"{len(times)} реплик · длительность {_fmt(self.player.duration)}")

    def _on_line(self, block: int):
        if block in self._line_blocks:
            idx = self._line_blocks.index(block)
        else:
            # A click on a continuation line: the nearest stamped line above.
            above = [i for i, b in enumerate(self._line_blocks) if b <= block]
            if not above:
                return
            idx = above[-1]
        self.player.seek(max(0.0, self._line_times[idx] - LEAD_IN))
        self._play()

    # -------------------------------------------------------- transport
    def _play(self):
        try:
            self.player.play()
        except Exception as e:
            _set_state(self.status, "bad", f"Не удалось включить звук: {e}")
            return
        self.play_btn.set_icon_kind("pause")

    def _toggle(self):
        if self.player.playing:
            self.player.pause()
            self.play_btn.set_icon_kind("play")
        else:
            self._play()

    def _jump(self, delta):
        self.player.seek(self.player.position() + delta)

    def _slider_moved(self, value):
        if self._dragging:
            self.time_label.setText(f"{_fmt(value / 10)} / {_fmt(self.player.duration)}")

    def _slider_released(self):
        self._dragging = False
        self.player.seek(self.slider.value() / 10)

    def _mode_changed(self, _i):
        self.player.mode = self.mode_box.currentData()

    def _volume(self, value):
        # Perceived loudness is not linear in amplitude.
        self.player.volume = (value / 100.0) ** 2 * 1.5

    def _boost(self, on):
        self.player.boost = 3.0 if on else 1.0

    def _tick(self):
        pos = self.player.position()
        if not self._dragging:
            self.slider.blockSignals(True)
            self.slider.setValue(int(pos * 10))
            self.slider.blockSignals(False)
            self.time_label.setText(f"{_fmt(pos)} / {_fmt(self.player.duration)}")
        if self.player.finished and self.play_btn._icon_kind != "play":
            self.play_btn.set_icon_kind("play")
        self._follow(pos)

    def _follow(self, pos):
        """Marks the line being heard and keeps it on screen."""
        if not self._line_times:
            return
        idx = bisect.bisect_right(self._line_times, pos + LEAD_IN) - 1
        if idx == self._current or idx < 0:
            return
        self._current = idx
        block = self.view.document().findBlockByNumber(self._line_blocks[idx])
        cur = QTextCursor(block)
        sel = QTextEdit.ExtraSelection()
        sel.cursor = cur
        sel.cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
        sel.format.setBackground(QColor(INK3))
        self.view.setExtraSelections([sel])
        if self.player.playing:
            self.view.setTextCursor(QTextCursor(block))
            self.view.ensureCursorVisible()

    # -------------------------------------------------------- mix file
    def _open_mix(self):
        path = self._stem.with_name(self._stem.name + "_общий.wav")
        if path.exists():
            os.startfile(path)
            return
        _set_state(self.status, "dim", "Собираю общий файл…")

        def work():
            try:
                out, err = session_audio.mix_session(self._stem), ""
            except Exception as e:
                out, err = None, str(e)
            self.mixReady.emit(out, err)
        threading.Thread(target=work, daemon=True).start()

    def _mix_ready(self, out, err):
        if out:
            _set_state(self.status, "ok", f"Готово: {out.name}")
            os.startfile(out)
        else:
            _set_state(self.status, "bad", err or "Звука нет.")
