"""Main window (PySide6).

Three stations on a rail: Запись, История, Настройки. The recording screen is
the transcript with a two-line diagram above it; everything that needs
preparing lives under Настройки and is remembered.

All callbacks from the recorder and from worker threads arrive on other
threads, so they are posted to the GUI thread through `_post` - Qt widgets must
never be touched from anywhere else.
"""
import math
import os
import re
import sys
import threading
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path

import pyaudiowpatch as pyaudio
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QGuiApplication, QIcon,
                           QTextCharFormat, QTextCursor, QTextBlockFormat)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox,
                               QDialog, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu,
                               QFileDialog, QMessageBox, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QTextEdit,
                               QVBoxLayout, QWidget)

from . import (history, google_docs, summarizer, glossary, settings,
               final_pass, diarization, model_download, paths, wav_io,
               gigaam_backend)
from .audio_capture import list_input_sources, measure_level
from .recorder import Recorder
from .transcriber import (ENGINE_LABEL, DEFAULT_RESPONSIVENESS, RESPONSIVENESS_LABELS,
                          engine_available, engine_threads)
from .ui import theme
from .ui.helpers import label, set_state
from .gui_profiles import ProfilesMixin, ProtocolMixin
from . import autoprotocol, profiles
from .ui.theme import (AMBER, COBALT, DIM, GREEN, INK0, INK1, INK2, INK3, MUTED,
                       PORCELAIN, RULE, SCARLET)
from .ui.widgets import (PauseButton, ProfileSwitch, CHOSEN_ROLE, SUBTEXT_ROLE, STATE_ROLE, Banner,
                         Combo, DeviceDelegate, IconButton, LineDiagram, NavRail,
                         RecordButton, SourceChip,
                         StatusDelegate, Toggle, TranscriptHighlighter,
                         make_rule)

HINT_PARTIAL = "можно печатать прямо здесь — правки сохранятся"


def _device_key(device):
    """Identifies a device across restarts. The name alone is not unique - the
    same hardware appears under several audio APIs."""
    return (device["name"], device["hostApiName"])


def _duration_text(entry) -> str:
    try:
        started = datetime.fromisoformat(entry["started_at"])
        ended = datetime.fromisoformat(entry["ended_at"])
    except Exception:
        return "—"
    minutes = max(0, round((ended - started).total_seconds() / 60))
    return f"{minutes} мин"


def _date_text(raw: str) -> str:
    try:
        return datetime.fromisoformat(raw).strftime("%d.%m.%Y  %H:%M")
    except Exception:
        return raw


class _Bridge(QObject):
    call = Signal(object)


class _TintedMixin:
    def showEvent(self, ev):
        super().showEvent(ev)
        theme.tint_window_chrome(self)


class TintedDialog(_TintedMixin, QDialog):
    pass


class TintedMessageBox(_TintedMixin, QMessageBox):
    pass


_set_state = set_state
_label = label


class App(ProfilesMixin, ProtocolMixin, QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Протокол собрания")
        self.setMinimumSize(1080, 660)
        self._set_icon()

        self._bridge = _Bridge()
        self._bridge.call.connect(lambda fn: fn())

        self.recorder = None
        self.mic_devices = []
        self.loopback_devices = []
        self._has_para_mark = False
        self._para_start = 0
        self._has_partial = False
        self._partial_start = 0
        self._draining = False
        self._user_edited = False
        self._last_render = ""
        # One device per channel, not a set: several sources feeding one
        # channel concatenated their audio instead of mixing it and ruined two
        # recordings before it was spotted.
        self.mic_choice: int | None = None
        self.loop_choice: int | None = None
        self._final_cancel = None
        self._started_at = None
        self._paused_since = None
        self._paused_total = 0.0
        self._history_entries = []

        root = QWidget()
        root.setObjectName("Canvas")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.rail = NavRail([("Запись", SCARLET), ("История", COBALT),
                             ("Профили", COBALT), ("Настройки", AMBER)])
        outer.addWidget(self.rail)

        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.record_page = self._build_record_page()
        self.history_page = self._build_history_page()
        self.settings_page = self._build_settings_page()
        self.profiles_page = self._build_profiles_page()
        for page in (self.record_page, self.history_page, self.profiles_page,
                     self.settings_page):
            self.pages.addWidget(page)
        self.rail.selected.connect(self.pages.setCurrentIndex)

        self._refresh_devices()
        self._refresh_history()
        self._update_engine_footer()
        self._apply_profile()
        self.profile_switch.set_local_only(settings.local_only())
        self._install_shortcuts()

        self._level_timer = QTimer(self)
        self._level_timer.setInterval(200)
        self._level_timer.timeout.connect(self._poll_levels)
        self._level_timer.start()
        QTimer.singleShot(400, self._check_models)

        self._centre(1320, 820)

    # ------------------------------------------------------------ plumbing
    def _post(self, fn):
        self._bridge.call.emit(fn)

    def _centre(self, w, h):
        screen = self.screen().availableGeometry()
        w = min(w, screen.width() - 80)
        h = min(h, screen.height() - 80)
        self.resize(w, h)
        self.move(screen.x() + (screen.width() - w) // 2,
                  screen.y() + max(0, (screen.height() - h) // 2 - 10))

    def _set_icon(self):
        # Packaged, the files sit next to the executable rather than next to
        # this module, so both places are tried before giving up on it.
        for candidate in (paths.BUNDLE / "app.ico", paths.ROOT / "app.ico"):
            if candidate.exists():
                self.setWindowIcon(QIcon(str(candidate)))
                return

    def showEvent(self, ev):
        super().showEvent(ev)
        theme.tint_window_chrome(self)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)

    def closeEvent(self, ev):
        # The meters re-arm themselves; stop them before the widgets go.
        self._level_timer.stop()
        self._closed_for_recording = True
        super().closeEvent(ev)

    # --------------------------------------------------------------- boxes
    def _box(self, icon, title, text, buttons=None):
        box = TintedMessageBox(self)
        box.setIcon(QMessageBox.Icon.NoIcon)
        box.setWindowTitle(title)
        box.setText(text)
        box.setTextFormat(Qt.TextFormat.PlainText)
        return box

    def _info(self, title, text):
        box = self._box(None, title, text)
        box.addButton("Понятно", QMessageBox.ButtonRole.AcceptRole)
        box.exec()

    def _warn(self, title, text):
        self._info(title, text)

    def _error(self, title, text):
        self._info(title, text)

    def _ask(self, title, text, yes="Да", no="Нет") -> bool:
        box = self._box(None, title, text)
        y = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(no, QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is y

    # --------------------------------------------------------------- pages
    def _page(self) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setObjectName("Page")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(32, 28, 32, 24)
        lay.setSpacing(16)
        return page, lay

    # ---------------------------------------------------------------- Запись
    def _build_record_page(self):
        """The transcript is the program; everything else is preparation."""
        page, lay = self._page()

        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(_label("Запись", "H1"))
        head.addStretch(1)
        self.profile_switch = ProfileSwitch()
        self.profile_switch.chosen.connect(self._on_profile_chosen)
        self.profile_switch.localToggled.connect(self._on_local_toggled)
        head.addWidget(self.profile_switch)
        head.addSpacing(12)
        self.chip_mic = SourceChip(SCARLET, "микрофон")
        self.chip_loop = SourceChip(COBALT, "системный звук")
        self.chip_mic.clicked.connect(lambda _checked=False: self._open_source_menu("mic"))
        self.chip_loop.clicked.connect(lambda _checked=False: self._open_source_menu("loop"))
        head.addWidget(self.chip_mic)
        head.addWidget(self.chip_loop)
        change = QPushButton("Источники")
        change.setObjectName("Quiet")
        change.setCursor(Qt.CursorShape.PointingHandCursor)
        change.clicked.connect(lambda: self._go(3))
        head.addWidget(change)
        lay.addLayout(head)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(12)
        self.rec = RecordButton()
        self.rec.clicked.connect(self._rec_clicked)
        self.pause_btn = PauseButton()
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.timer_label = _label("00:00", "Timer")
        self.timer_label.setMinimumWidth(110)
        self.status_label = _label("Не запущено", "Status")
        ctrl.addWidget(self.rec)
        ctrl.addWidget(self.pause_btn)
        ctrl.addSpacing(12)
        ctrl.addWidget(self.timer_label)
        ctrl.addSpacing(8)
        ctrl.addWidget(self.status_label, 1)
        lay.addLayout(ctrl)

        # A channel that hears nothing now says so while the meeting is
        # still running, instead of being discovered afterwards as an hour of
        # silence in the file.
        self.diagram = LineDiagram()
        self.diagram.set_name("mic", settings.host_name())
        lay.addWidget(self.diagram)

        self.warn_banner = Banner()
        lay.addWidget(self.warn_banner)
        self.proto_banner = Banner()
        lay.addWidget(self.proto_banner)

        head2 = QHBoxLayout()
        head2.addWidget(_label("Протокол", "H3"))
        head2.addSpacing(12)
        self.edit_hint = _label(HINT_PARTIAL, "Dim")
        head2.addWidget(self.edit_hint)
        head2.addSpacing(16)
        # Says whether the grey draft is running and, when it is not, why.
        self.draft_label = _label("", "Dim")
        head2.addWidget(self.draft_label)
        head2.addStretch(1)
        self.path_label = _label("", "Dim")
        head2.addWidget(self.path_label)
        lay.addLayout(head2)

        # Editable on purpose: names and terms get mangled and the moment to
        # fix them is while the meeting is still in your head.
        self.live_text = QTextEdit()
        self.live_text.setObjectName("Transcript")
        self.live_text.setAcceptRichText(False)
        self.live_text.setUndoRedoEnabled(False)
        self.live_text.setPlaceholderText(
            "Здесь пойдёт текст встречи.\n\n"
            "Нажмите «Начать запись»: слова появляются серым курсивом через "
            "секунду-другую и закрепляются, когда фраза закончена. "
            "Править можно прямо здесь.")
        self.live_text.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.live_text.customContextMenuRequested.connect(self._text_menu)
        self.live_text.installEventFilter(self)
        self.live_text.document().setDefaultFont(theme.text_font(12))
        self._highlighter = TranscriptHighlighter(self.live_text.document(),
                                                  settings.host_name)
        # The grey draft sits in its own strip under the text, still inside
        # the same sheet. It is not part of the document, so a person can
        # type, select and correct anywhere while it keeps running.
        sheet = QFrame()
        sheet.setObjectName("Sheet")
        sl = QVBoxLayout(sheet)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        sl.addWidget(self.live_text, 1)
        self.draft_strip = QLabel("")
        self.draft_strip.setObjectName("Draft")
        self.draft_strip.setWordWrap(True)
        self.draft_strip.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.draft_strip.hide()
        sl.addWidget(self.draft_strip)
        lay.addWidget(sheet, 1)
        return page

    def _go(self, index):
        self.rail.set_current(index)
        self.pages.setCurrentIndex(index)

    def _text_menu(self, pos: QPoint):
        menu = QMenu(self)
        menu.addAction("Копировать", self._copy_live_text)
        menu.addAction("Выделить всё", self.live_text.selectAll)
        menu.exec(self.live_text.mapToGlobal(pos))

    def _copy_live_text(self):
        cur = self.live_text.textCursor()
        text = cur.selectedText().replace(" ", "\n") if cur.hasSelection() \
            else self.live_text.toPlainText()
        QGuiApplication.clipboard().setText(text)

    def eventFilter(self, obj, ev):
        if obj is self.live_text and ev.type() == QEvent.Type.KeyPress:
            ctrl = bool(ev.modifiers() & Qt.KeyboardModifier.ControlModifier)
            if ctrl and ev.key() == Qt.Key.Key_C:
                self._copy_live_text()
                return True
            self._on_user_typed(ev)
        return super().eventFilter(obj, ev)

    # ------------------------------------------------------- Настройки
    def _build_settings_page(self):
        page = QWidget()
        page.setObjectName("Page")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("Plain")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)

        holder = QWidget()
        holder.setObjectName("Page")
        scroll.setWidget(holder)
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(32, 28, 32, 32)
        body = QWidget()
        body.setObjectName("Page")
        body.setMaximumWidth(880)
        body.setMinimumWidth(640)
        hl.addWidget(body, 100)
        hl.addStretch(1)

        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        lay.addWidget(_label("Настройки", "H1"))
        lay.addSpacing(6)
        self._build_settings_sections(lay)
        lay.addStretch(1)
        return page

    def _section(self, lay, title):
        lay.addSpacing(10)
        lay.addWidget(make_rule())
        lay.addSpacing(8)
        lay.addWidget(_label(title, "H2"))

    def _build_settings_sections(self, lay):
        # --- sources ---
        lay.addWidget(_label("Источники звука", "H2"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        grid.addWidget(_label("Микрофон — моя речь", "H3"), 0, 0)
        grid.addWidget(_label("Системный звук — собеседники", "H3"), 0, 1)
        self.mic_listbox = self._make_listbox("mic", SCARLET)
        self.loop_listbox = self._make_listbox("loop", COBALT)
        grid.addWidget(self.mic_listbox, 1, 0)
        grid.addWidget(self.loop_listbox, 1, 1)
        self.mic_chosen_label = _label("", "Muted", wrap=True)
        self.loop_chosen_label = _label("", "Muted", wrap=True)
        grid.addWidget(self.mic_chosen_label, 2, 0)
        grid.addWidget(self.loop_chosen_label, 2, 1)

        self.source_check_buttons = []
        for col, which in ((0, "mic"), (1, "loop")):
            row = QHBoxLayout()
            btn = QPushButton("Проверить сигнал")
            self.source_check_buttons.append(btn)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, w=which: self._check_level(w))
            level = _label("", "Muted")
            row.addWidget(btn)
            row.addWidget(level, 1)
            if which == "mic":
                self.mic_level_label = level
            else:
                self.loop_level_label = level
            grid.addLayout(row, 3, col)
        lay.addLayout(grid)

        lay.addWidget(_label(
            "Двойной клик по строке выбирает устройство — оно отмечается станцией "
            "цвета канала. На каждый канал одно устройство: второе заменяет первое. "
            "Выбранное используется и для проверки сигнала, и для записи. Если "
            "уровень около 0.000 — устройство мёртвое, выберите другое. Вкладки "
            "браузера Windows не различает — выбираются устройства целиком.",
            "Hint", wrap=True))
        refresh = IconButton("Обновить список устройств", "refresh")
        self.source_refresh_btn = refresh
        refresh.clicked.connect(self._refresh_devices)
        refresh.setStyleSheet("QPushButton { padding-left: 38px; }")
        row = QHBoxLayout()
        row.addWidget(refresh)
        row.addStretch(1)
        lay.addLayout(row)

        # --- recognition ---
        # One engine, one profile: nothing for a friend to get wrong on a
        # first run. GigaAM runs on the CPU, so no graphics card is required.
        self._section(lay, "Распознавание")
        lay.addWidget(_label(ENGINE_LABEL, "Muted"))

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(_label("Отклик", "Muted"))
        self._resp_labels = dict(RESPONSIVENESS_LABELS)
        self._resp_keys = {v: k for k, v in self._resp_labels.items()}
        saved = settings.load().get("responsiveness", DEFAULT_RESPONSIVENESS)
        if saved not in self._resp_labels:
            saved = DEFAULT_RESPONSIVENESS
        self.resp_box = Combo()
        self.resp_box.addItems([v for _, v in RESPONSIVENESS_LABELS])
        self.resp_box.setCurrentText(self._resp_labels[saved])
        self.resp_box.setMinimumWidth(380)
        self.resp_box.currentIndexChanged.connect(self._save_responsiveness)
        row.addWidget(self.resp_box)
        row.addStretch(1)
        lay.addLayout(row)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.live_toggle = Toggle()
        self.live_toggle.setChecked(settings.live_words())
        self.live_toggle.toggled.connect(settings.set_live_words)
        row.addWidget(self.live_toggle)
        row.addWidget(_label("Показывать слова сразу, не дожидаясь конца фразы"), 1)
        lay.addLayout(row)
        lay.addWidget(_label(
            "Серым курсивом показывается черновик того, что говорится прямо сейчас — "
            "он появляется примерно через секунду и может меняться по мере "
            "договаривания фразы. Законченная фраза заменяет его обычным текстом. "
            "Черновик нигде не сохраняется; если распознавание начнёт отставать, он "
            "сам отключится до тех пор, пока очередь не разойдётся.",
            "Hint", wrap=True))

        row = QHBoxLayout()
        row.setSpacing(12)
        self.threads_label = _label("", "Muted")
        self.tune_btn = QPushButton("Подобрать под этот компьютер")
        self.tune_btn.clicked.connect(self._tune_threads)
        row.addWidget(self.threads_label)
        row.addWidget(self.tune_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self._update_threads_label()
        lay.addWidget(_label(
            "Видеокарта не нужна. Больше потоков не значит быстрее: модель маленькая, "
            "и после некоторого числа потоков процессор тратит больше времени на их "
            "согласование, чем выигрывает. Кнопка замеряет и ставит лучшее значение "
            "именно для вашего железа (около минуты). Модель (310 МБ) скачивается "
            "один раз при первом запуске.", "Hint", wrap=True))

        # --- google docs ---
        self._section(lay, "Google Docs")
        lay.addWidget(_label(
            "Вход общий для всех профилей: файл credentials.json (ключ сервисного "
            "аккаунта) рядом с программой. Документ, куда падают вкладки, задаётся в "
            "каждом профиле отдельно.", "Hint", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.gdoc_check_btn = QPushButton("Проверить ключ")
        self.gdoc_check_btn.clicked.connect(self._check_gdoc)
        row.addWidget(self.gdoc_check_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.gdoc_status_label = _label("", "Muted", wrap=True)
        lay.addWidget(self.gdoc_status_label)
        self._update_gdoc_status()

    def _make_listbox(self, which, ink):
        lb = QListWidget()
        lb.setMinimumHeight(176)
        lb.setItemDelegate(DeviceDelegate(ink, lb))
        lb.setMouseTracking(True)
        lb.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lb.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        # On Windows activation already includes a double-click and Enter.
        # Connecting both signals could toggle a selection twice.
        lb.itemActivated.connect(lambda item, w=which: self._toggle_chosen(w, item))
        return lb

    def _toggle_chosen(self, which, item):
        """Double-click picks the one device this channel will record from.

        Picking a second device replaces the first instead of adding to it:
        two devices on one channel used to be appended rather than mixed, so
        the channel came out double length and almost entirely silent.
        """
        listbox, chosen = self._source_widgets(which)
        devices = self.mic_devices if which == "mic" else self.loopback_devices
        idx = listbox.row(item)
        if not (0 <= idx < len(devices)):
            return
        self._set_choice(which, None if idx == chosen else idx)

    def _open_source_menu(self, which):
        """Show the same device choice directly below its recording header chip."""
        if self.rec.mode() != "idle":
            return
        devices = self.mic_devices if which == "mic" else self.loopback_devices
        chosen = self.mic_choice if which == "mic" else self.loop_choice
        chip = self.chip_mic if which == "mic" else self.chip_loop
        menu = QMenu(chip)
        title = menu.addAction("Микрофон" if which == "mic" else "Системный звук")
        title.setEnabled(False)
        menu.addSeparator()
        entries = []
        # Display audio API as part of the choice: names alone may coincide.
        for idx, device in enumerate(devices):
            name = f"{device['name']} · {device['hostApiName']}"
            action = menu.addAction(name.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(idx == chosen)
            entries.append((action, _device_key(device), device["index"]))
        if not entries:
            menu.addAction("Устройства не найдены").setEnabled(False)
        menu.addSeparator()
        clear = menu.addAction("Не использовать канал")
        clear.setCheckable(True)
        clear.setChecked(chosen is None)
        refresh = menu.addAction("Обновить список устройств")

        selected = menu.exec(chip.mapToGlobal(QPoint(0, chip.height() + 4)))
        if self.rec.mode() != "idle" or selected is None:
            menu.deleteLater()
            return
        try:
            if selected == refresh:
                try:
                    self._refresh_devices()
                except Exception as exc:
                    self._warn("Не удалось обновить источники", str(exc))
                    return
                QTimer.singleShot(0, lambda: self._open_source_menu(which))
            elif selected == clear:
                self._set_choice(which, None)
            else:
                for action, key, portaudio_index in entries:
                    if selected != action:
                        continue
                    # A menu is an event loop; do not rely on a stale row index.
                    current = self.mic_devices if which == "mic" else self.loopback_devices
                    same_key = [i for i, d in enumerate(current) if _device_key(d) == key]
                    exact = next((i for i in same_key
                                  if current[i]["index"] == portaudio_index), None)
                    idx = exact if exact is not None else (same_key[0] if len(same_key) == 1 else None)
                    if idx is not None:
                        self._set_choice(which, idx)
                    break
        finally:
            menu.deleteLater()

    def _set_choice(self, which, idx):
        if self.rec.mode() != "idle":
            return
        devices = self.mic_devices if which == "mic" else self.loopback_devices
        if idx is not None and not 0 <= idx < len(devices):
            return
        remembered = _device_key(devices[idx]) if idx is not None else None
        settings.set_remembered_device(which, remembered)
        if which == "mic":
            self.mic_choice = idx
        else:
            self.loop_choice = idx
        self._render_source_list(which)

    def _source_widgets(self, which):
        if which == "mic":
            return self.mic_listbox, self.mic_choice
        return self.loop_listbox, self.loop_choice

    def _render_source_list(self, which):
        """Marks the chosen row with a filled station in the channel's ink, so
        the choice stays obvious even when the list loses focus."""
        listbox, chosen = self._source_widgets(which)
        devices = self.mic_devices if which == "mic" else self.loopback_devices
        label = self.mic_chosen_label if which == "mic" else self.loop_chosen_label

        bar = listbox.verticalScrollBar().value()
        listbox.clear()
        for i, d in enumerate(devices):
            item = QListWidgetItem(d["name"])
            item.setData(SUBTEXT_ROLE, d["hostApiName"].replace("Windows ", ""))
            item.setData(CHOSEN_ROLE, i == chosen)
            item.setToolTip(f"{d['name']} · {d['hostApiName']}")
            listbox.addItem(item)
        listbox.verticalScrollBar().setValue(bar)

        if chosen is not None and chosen < len(devices):
            _set_state(label, "ok", "выбрано: " + devices[chosen]["name"])
        else:
            _set_state(label, "dim", "ничего не выбрано — двойной клик по строке")
        self._update_sources_summary()

    def _update_sources_summary(self):
        """The one line about settings that stays on the main screen: with the
        device lists out of sight, a wrong source would otherwise be invisible
        until the recording came out silent."""
        if not hasattr(self, "chip_mic"):
            return
        for which, chip in (("mic", self.chip_mic), ("loop", self.chip_loop)):
            devices = self.mic_devices if which == "mic" else self.loopback_devices
            chosen = self.mic_choice if which == "mic" else self.loop_choice
            chip.set_device(devices[chosen]["name"]
                            if chosen is not None and chosen < len(devices) else "")

    # ---------------------------------------------------------- engine / models
    def _update_engine_footer(self):
        if engine_available():
            self.rail.set_footer("Модель GigaAM готова, работает без интернета", "ok")
        else:
            self.rail.set_footer("Модель распознавания не скачана", "warn")

    def _check_models(self):
        """First run downloads the recogniser. In a packaged build nothing else
        can do it - there is no batch file next to the program any more."""
        need = model_download.missing(model_download.speech_downloads())
        if not need:
            if not engine_available():
                _set_state(self.status_label, "bad", "Модель недоступна")
                self._error("Модель недоступна", "Файлы найдены, но движок не готов. Проверьте установку GigaAM и доступ к папке моделей.")
            return
        go = self._ask(
            "Первый запуск",
            f"Нужно скачать модель распознавания речи "
            f"({model_download.total_mb(need):.0f} МБ). Это делается один раз.\n\n"
            f"Скачать сейчас?", "Скачать", "Позже")
        if not go:
            _set_state(self.status_label, "bad", "Модель не скачана — запись невозможна")
            return
        self._download_models(need, "Загрузка модели распознавания",
                              on_done=lambda ok: self._update_engine_footer())

    def _download_models(self, downloads, title, on_done=None):
        win = TintedDialog(self)
        win.setWindowTitle(title)
        win.setModal(True)
        win.setMinimumWidth(480)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(12)
        lay.addWidget(_label(title, "H2"))
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setTextVisible(False)
        lay.addWidget(bar)
        status = _label("подключение…", "Muted")
        lay.addWidget(status)
        row = QHBoxLayout()
        cancel_btn = QPushButton("Отмена")
        row.addStretch(1)
        row.addWidget(cancel_btn)
        lay.addLayout(row)
        cancel = threading.Event()
        cancel_btn.clicked.connect(cancel.set)
        win.rejected.connect(cancel.set)

        def progress(done_mb, total, label):
            def do():
                bar.setValue(int(1000 * done_mb / total) if total else 0)
                status.setText(f"{label}: {done_mb:.0f} из {total:.0f} МБ")
            self._post(do)

        def finish(error, ok):
            win.done(0)
            if ok:
                _set_state(self.status_label, "ok", "Модель загружена — можно записывать")
            elif error and error != "прервано":
                self._error("Не удалось скачать", error)
            if on_done:
                on_done(ok)

        def work():
            try:
                model_download.fetch_all(downloads, on_progress=progress, cancel=cancel)
            except InterruptedError:
                self._post(lambda: finish("прервано", False))
            except Exception as e:
                traceback.print_exc()
                msg = str(e)
                self._post(lambda: finish(msg, False))
            else:
                self._post(lambda: finish("", True))

        win.open()
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ threads
    def _update_threads_label(self):
        total = os.cpu_count() or "?"
        chosen = engine_threads()
        how = "замерено" if settings.cpu_threads() else "по умолчанию"
        _set_state(self.threads_label, "dim",
                   f"Потоков процессора: {chosen} из {total} ({how})")

    def _tune_threads(self):
        """Measures instead of guessing. The answer is routinely lower than the
        number of threads the machine has, which nobody believes until they see
        the table."""
        if not engine_available():
            self._info(
                "Нужна модель",
                "Подбор замеряет скорость распознавания, поэтому сначала "
                "нужно скачать модель.")
            return
        sample = self._tuning_audio()
        if sample is None:
            return

        self.tune_btn.setEnabled(False)
        _set_state(self.threads_label, "dim", "Замеряю…")
        cancel = threading.Event()

        def progress(done, total, threads):
            label = (f"Замеряю {threads} потоков… ({done + 1} из {total})"
                     if threads else "Почти готово…")
            self._post(lambda: self.threads_label.setText(label))

        def done_tuning(best, table, error):
            self.tune_btn.setEnabled(True)
            if error:
                self._update_threads_label()
                self._error("Подбор не удался", error)
                return
            settings.set_cpu_threads(best)
            self._update_threads_label()
            lines = "\n".join(
                f"   {n:>2} потоков — {x:5.1f}× реального времени"
                + ("   ← выбрано" if n == best else "")
                for n, x in table)
            top = max(x for _n, x in table)
            note = ""
            if any(x > top * 0.999 and n != best for n, x in table):
                # Otherwise the table looks like the wrong row was picked.
                note = ("\n\nРазница в несколько процентов — это погрешность "
                        "замера, а не настоящий выигрыш. При равной скорости "
                        "берётся меньшее число потоков: остальное останется "
                        "самой встрече.")
            self._info(
                "Подобрано",
                f"Выбрано: {best} потоков из {os.cpu_count()}.\n\n{lines}{note}"
                f"\n\nСохранено, применится к следующей записи.")

        def work():
            try:
                best, table = gigaam_backend.benchmark_threads(
                    sample, on_progress=progress, cancel=cancel)
            except Exception as e:
                traceback.print_exc()
                msg = str(e)
                self._post(lambda: done_tuning(None, None, msg))
            else:
                self._post(lambda: done_tuning(best, table, None))

        threading.Thread(target=work, daemon=True).start()

    def _tuning_audio(self):
        """Real speech if there is any: timing depends on how much the decoder
        emits, and silence would make every thread count look equally fast."""
        for entry in self._history_entries:
            stem = final_pass.stem_of(entry["local_path"])
            for suffix, _kind in final_pass.CHANNELS:
                path = wav_io.find_channel_audio(stem, suffix)
                if path is None:
                    continue
                try:
                    sample = wav_io.tuning_window(path)
                except Exception:
                    continue
                if sample is not None:
                    return sample
        self._info(
            "Нужна запись",
            "Для замера нужен сохранённый звук хотя бы одной встречи — "
            "запишите что-нибудь минуту, и кнопка заработает.")
        return None

    # ------------------------------------------------------------- settings
    def _responsiveness(self) -> str:
        return self._resp_keys.get(self.resp_box.currentText(), DEFAULT_RESPONSIVENESS)

    def _save_responsiveness(self, _i=None):
        settings.save({"responsiveness": self._responsiveness()})

    def _update_gdoc_status(self):
        # Deliberately not "работает": a key file being present says nothing
        # about Google being reachable or the APIs being on.
        if google_docs.is_configured():
            who = google_docs.service_account_email()
            _set_state(self.gdoc_status_label, "ok",
                       "Ключ найден. Документ профиля должен быть открыт как редактору "
                       "для адреса: " + (who or "—"))
            self.gdoc_check_btn.setEnabled(True)
        else:
            _set_state(self.gdoc_status_label, "dim",
                       "Ключа нет: положите credentials.json рядом с программой — без "
                       "него всё остаётся на этом компьютере.")
            self.gdoc_check_btn.setEnabled(False)

    def _check_gdoc(self):
        self.gdoc_check_btn.setEnabled(False)
        _set_state(self.gdoc_status_label, "dim", "проверяю…")

        def work():
            ok, message = google_docs.check_access()

            def done():
                self.gdoc_check_btn.setEnabled(True)
                if ok:
                    _set_state(self.gdoc_status_label, "ok", "работает")
                    self._info("Google Docs", message)
                else:
                    _set_state(self.gdoc_status_label, "bad", "не работает")
                    self._error("Google Docs не подключается", message)
            self._post(done)

        threading.Thread(target=work, daemon=True).start()

    def _refresh_devices(self):
        try:
            p = pyaudio.PyAudio()
            try:
                mics, loopbacks = list_input_sources(p)
            finally:
                p.terminate()
        except Exception as exc:
            self.mic_devices, self.loopback_devices = [], []
            self.mic_choice = self.loop_choice = None
            self._render_source_list("mic")
            self._render_source_list("loop")
            _set_state(self.status_label, "bad", "Аудиоустройства недоступны")
            self.warn_banner.show_text(
                f"Не удалось получить список устройств: {exc}. Проверьте подключение "
                "и разрешения Windows, затем нажмите «Обновить» в настройках.", bad=True)
            return

        # Device indices shift when hardware appears or disappears, so the
        # choice is re-matched by identity rather than by position. Name alone
        # is not unique - the same device shows up under several audio APIs -
        # so the API is part of the key.
        def rematch(prev_devices, prev_idx, devices, which):
            if prev_idx is not None and prev_idx < len(prev_devices):
                wanted = _device_key(prev_devices[prev_idx])
            else:
                # Nothing chosen in this session: fall back to last time's
                # choice, which matters now that the lists are on another page.
                wanted = settings.remembered_device(which)
            if wanted is None:
                return None
            return next((i for i, d in enumerate(devices)
                         if _device_key(d) == tuple(wanted)), None)

        mic_idx = rematch(self.mic_devices, self.mic_choice, mics, "mic")
        loop_idx = rematch(self.loopback_devices, self.loop_choice, loopbacks, "loop")
        self.mic_devices = mics
        self.loopback_devices = loopbacks
        self.mic_choice = mic_idx
        self.loop_choice = loop_idx
        self._render_source_list("mic")
        self._render_source_list("loop")

    def _check_level(self, which):
        """Tests exactly what recording will use, so a green check here means
        the recording is actually wired to that device."""
        listbox, chosen = self._source_widgets(which)
        devices = self.mic_devices if which == "mic" else self.loopback_devices
        label_widget = self.mic_level_label if which == "mic" else self.loop_level_label

        if chosen is not None and chosen < len(devices):
            row = chosen
        elif listbox.currentRow() >= 0:
            row = listbox.currentRow()
        else:
            self._info("Не выбрано",
                       "Дважды кликните по устройству в списке, чтобы выбрать его.")
            return
        device_index = devices[row]["index"]
        _set_state(label_widget, "dim", "Слушаю…")

        def do_check():
            import pyaudiowpatch as pa
            p = pa.PyAudio()
            try:
                peak = measure_level(p, device_index, duration=1.5)
            except Exception as e:
                msg = f"Ошибка: {e}"
                self._post(lambda: _set_state(label_widget, "bad", msg))
                return
            finally:
                p.terminate()
            if peak < 0.01:
                verdict, state = "тишина / мёртвое устройство", "bad"
            elif peak < 0.05:
                verdict, state = "очень тихо", "warn"
            else:
                verdict, state = "есть сигнал", "ok"
            self._post(lambda: _set_state(label_widget, state, f"{peak:.3f} — {verdict}"))

        threading.Thread(target=do_check, daemon=True).start()

    # ------------------------------------------------------------ transcript
    def _doc_end(self) -> int:
        return self.live_text.document().characterCount() - 1

    def _at_bottom(self) -> bool:
        bar = self.live_text.verticalScrollBar()
        return bar.value() >= bar.maximum() - 4

    def _scroll_end(self):
        bar = self.live_text.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_user_typed(self, event):
        """Once a person edits, the widget stops being a mirror of the
        recogniser and becomes the authoritative copy."""
        key = event.key()
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if ctrl and key in (Qt.Key.Key_C, Qt.Key.Key_A):
            return
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right,
                   Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home,
                   Qt.Key.Key_End, Qt.Key.Key_Shift, Qt.Key.Key_Control,
                   Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_CapsLock):
            return
        if not self._user_edited:
            self._user_edited = True
            self.live_text.setUndoRedoEnabled(True)
            _set_state(self.edit_hint, "ok",
                       "правки внесены — новый текст дописывается в конец")

    def _on_transcript_event(self, kind, payload):
        """"new" appends, "update" rewrites the growing last paragraph,
        "rebuild" redraws everything (a line landed out of chronological order).

        Two rules keep this from fighting the person using it:
          * never scroll unless the view was already at the bottom, so reading
            or editing further up is not yanked away mid-sentence;
          * once they have typed anything, never rewrite or redraw existing
            text - only append - or their corrections would be erased by the
            next recognised chunk.
        """
        if kind == "partial":
            self._post(lambda: self._show_partial(*payload))
            return

        def do():
            at_bottom = self._at_bottom()
            # A finished line replaces the draft of the phrase it came from.
            self._clear_partial()

            if self._user_edited:
                self._append_only(kind, payload)
            elif kind == "rebuild":
                self.live_text.clear()
                if payload:
                    self._insert_end("\n".join(payload) + "\n")
                self._has_para_mark = False
                self._last_render = payload[-1] if payload else ""
            else:
                if kind == "update" and self._has_para_mark:
                    self._delete_range(self._para_start, self._doc_end())
                else:
                    self._para_start = self._doc_end()
                    self._has_para_mark = True
                self._insert_end(payload + "\n")
                self._last_render = payload

            if at_bottom:
                self._scroll_end()
        self._post(do)

    def _insert_end(self, text, fmt=None):
        cur = QTextCursor(self.live_text.document())
        cur.setPosition(self._doc_end())
        cur.insertText(text, fmt if fmt is not None else QTextCharFormat())

    def _delete_range(self, start, end):
        if end <= start:
            return
        cur = QTextCursor(self.live_text.document())
        cur.setPosition(start)
        cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cur.removeSelectedText()

    def _clear_partial(self):
        self.draft_strip.setText("")
        self.draft_strip.hide()

    def _show_partial(self, speaker, text):
        """Greyed-out draft of what is being said right now.

        Not part of the transcript: it is replaced on every update, removed as
        soon as the finished line arrives, and never saved. It lives outside
        the editable text, so typing does not stop it.
        """
        if not text:
            self._clear_partial()
            return
        shown = text if len(text) <= 320 else "…" + text[-320:]
        self.draft_strip.setText(f"{speaker}: {shown}")
        self.draft_strip.show()

    def _append_only(self, kind, payload):
        """Edit-safe path: only ever add text at the very end, never rewrite.

        A growing paragraph arrives as repeated full renders, so only the new
        tail is added. It lands on its own line rather than being spliced into
        the previous one - splicing would mean recomputing an insert position
        inside text the person may have just changed.
        """
        if kind == "rebuild":
            # A reordering redraw would wipe the edits. The file on disk keeps
            # the correct order regardless.
            return
        text = payload
        if kind == "update" and self._last_render and payload.startswith(self._last_render):
            text = payload[len(self._last_render):]
        self._last_render = payload
        if text.strip():
            self._insert_end(text.strip() + "\n")

    def _save_user_edits(self) -> bool:
        # A draft in the widget is not transcript and must not be written.
        self._clear_partial()
        # The corrected text on screen wins over the raw recognised one.
        # The original is kept next to it so nothing is ever lost.
        if not (self._user_edited and self.recorder and self.recorder.session_path):
            return False
        try:
            lines = self.live_text.toPlainText().splitlines()
            self.recorder.save_corrected(lines)
            return True
        except Exception as e:
            self._warn("Не удалось сохранить правки", str(e))
            return False

    # -------------------------------------------------------------- recording
    def _on_recorder_status(self, status, detail=None):
        def do():
            if self._is_paused() and status in ("progress", "recording"):
                return
            if status == "loading_model":
                _set_state(self.status_label, "dim",
                           "Загрузка модели (при первом запуске этого размера — до нескольких минут)…")
            elif status == "creating_doc":
                _set_state(self.status_label, "dim", "Создание документа в Google Docs…")
            elif status == "doc_error":
                # Recording itself is fine - only the Google side failed, so
                # say so plainly instead of letting it look like it worked.
                _set_state(self.gdoc_status_label, "bad", "не работает")
                self._warn(
                    "Google Docs недоступен",
                    f"{detail}\n\nЗапись продолжается — текст сохраняется в локальный файл.")
            elif status == "recording":
                doc_note = "  ·  Google Docs" if detail else ""
                _set_state(self.status_label, "ok", f"Идёт запись{doc_note}")
            elif status == "channel_silent":
                # The failure that ruined two meetings: a channel wired to a
                # device that never produces sound. Said out loud, during the
                # recording, while it can still be fixed.
                kind = "loopback" if detail == "Собеседники" else "mic"
                self.diagram.set_silent(kind, True)
                self.warn_banner.show_text(
                    f"Канал «{detail}» молчит больше минуты. Проверьте, то ли "
                    f"устройство выбрано: остановите запись, нажмите «Проверить "
                    f"сигнал» в настройках и выберите другое. Текст по этому "
                    f"каналу сейчас не пишется.")
            elif status == "channel_ok":
                kind = "loopback" if detail == "Собеседники" else "mic"
                self.diagram.set_silent(kind, False)
                if not any(self.diagram._silent.values()):
                    self.warn_banner.clear()
            elif status == "audio_dropped":
                self.warn_banner.show_text(str(detail))
            elif status == "engine_error":
                self.warn_banner.show_text("Сбой распознавания — см. подробности", bad=True)
                self._warn("Сбой распознавания", str(detail))
            elif status == "progress":
                n = int(detail or 0)
                if self._draining:
                    _set_state(self.status_label, "dim", f"Дообработка: осталось {n}")
                elif n >= 3:
                    _set_state(self.status_label, "warn",
                               f"Идёт запись — отставание на {n} кусков")
                else:
                    _set_state(self.status_label, "ok", "Идёт запись")
            elif status == "stopped":
                self._draining = False
                self._started_at = None
                saved = self._save_user_edits()
                _set_state(self.status_label, "dim",
                           "Остановлено · правки сохранены" if saved else "Остановлено")
                self._set_rec_mode("idle")
                self.diagram.stop()
                self._refresh_history()
                self._auto_after_stop()
            elif status == "error":
                self._started_at = None
                self._draining = False
                self.diagram.stop()
                _set_state(self.status_label, "bad", "Ошибка")
                self._error("Ошибка", str(detail))
                self._set_rec_mode("idle")
        self._post(do)

    def _device_index(self, which):
        devices = self.mic_devices if which == "mic" else self.loopback_devices
        choice = self.mic_choice if which == "mic" else self.loop_choice
        if choice is None or choice >= len(devices):
            return None
        return devices[choice]["index"]

    def _start(self):
        """Everything that can be checked before the meeting starts is checked
        here: a missing model, no source, a device that will not open and a
        microphone that is already dead all used to surface only as a transcript
        that never filled in."""
        mic_idx = self._device_index("mic")
        loop_idx = self._device_index("loop")
        if mic_idx is None and loop_idx is None:
            self._warn(
                "Источники не выбраны",
                "В настройках дважды кликните по устройству в списке, чтобы "
                "выбрать его.\n\nВыбранное помечается заполненной станцией.")
            self._go(3)
            return

        if not engine_available():
            self._check_models()  # Offer an explicit retry without restarting the application.
            return

        self._pending_device_keys = self._selected_device_keys()
        self.warn_banner.clear()
        self._set_rec_mode("starting")
        _set_state(self.status_label, "dim", "Проверка устройств…")
        threading.Thread(target=self._preflight, args=(mic_idx, loop_idx, self._pending_device_keys),
                         daemon=True).start()

    def _selected_device_keys(self):
        def key(devices, index):
            return _device_key(devices[index]) if index is not None and 0 <= index < len(devices) else None
        return key(self.mic_devices, self.mic_choice), key(self.loopback_devices, self.loop_choice)

    def _preflight(self, mic_idx, loop_idx, expected):
        from .recording_probe import probe
        try:
            errors, warnings = probe(mic_idx, loop_idx, expected=expected)
        except Exception as exc:
            errors, warnings = [f"Не удалось проверить оборудование: {exc}"], []
        self._post(lambda: self._finish_probe(mic_idx, loop_idx, errors, warnings))

    def _finish_probe(self, mic_idx, loop_idx, errors, warnings):
        if getattr(self, "_closed_for_recording", False) or self.rec.mode() != "starting":
            return
        if ((mic_idx, loop_idx) != (self._device_index("mic"), self._device_index("loop"))
                or self._selected_device_keys() != self._pending_device_keys):
            errors = ["Выбор устройств изменился во время проверки. Нажмите «Начать запись» ещё раз."]
        if errors:
            self._set_rec_mode("idle")
            _set_state(self.status_label, "bad", "Проверьте источник звука и повторите")
            self._warn("Не удалось начать запись", "\n\n".join(errors))
            return
        self._after_preflight(mic_idx, loop_idx, warnings)

    def _after_preflight(self, mic_idx, loop_idx, problems):
        if problems:
            go = self._ask("Проверка источников",
                           "\n\n".join(problems) + "\n\nНачать запись всё равно?",
                           "Начать", "Отмена")
            if not go:
                self._set_rec_mode("idle")
                _set_state(self.status_label, "dim", "Не запущено")
                return

        self.live_text.clear()
        self.live_text.setUndoRedoEnabled(False)
        self._has_para_mark = False
        self._clear_partial()
        self._user_edited = False
        self._last_render = ""
        _set_state(self.edit_hint, "dim", HINT_PARTIAL)

        self._rec_profile = profiles.active()
        self.recorder = Recorder(
            mic_index=mic_idx,
            loopback_index=loop_idx,
            expected_devices=self._pending_device_keys,
            recording_profile_id=self._rec_profile["id"],
            recording_local_only=settings.local_only(),
            recording_doc_id=google_docs.doc_id_from_link(self._rec_profile.get("shared_doc", "")),
            use_google_docs=bool(self._rec_profile.get("live_doc")) and not settings.local_only(),
            responsiveness=self._responsiveness(),
            live_words=self.live_toggle.isChecked(),
            on_event=self._on_transcript_event,
            on_status=self._on_recorder_status,
        )
        self.recorder.start()
        self._started_at = datetime.now()
        self._paused_total = 0.0
        self._paused_since = None
        self.proto_banner.clear()
        self.diagram.set_name("mic", settings.host_name())
        self.diagram.start()
        self.path_label.setText("")
        self._set_rec_mode("recording")
        _set_state(self.status_label, "dim", "Запуск…")

    def _update_draft_label(self):
        rec = self.recorder
        if rec is None or self.rec.mode() == "idle":
            _set_state(self.draft_label, "dim", "")
        elif not rec.live_words:
            _set_state(self.draft_label, "warn",
                       "серый текст выключен (Настройки → «Показывать слова сразу»)")
        elif self._is_paused():
            _set_state(self.draft_label, "dim", "пауза")
        elif rec.draft_state == "busy":
            _set_state(self.draft_label, "warn",
                       "серый текст приостановлен: распознавание отстаёт")
        else:
            _set_state(self.draft_label, "dim", "серый текст включён")

    def _poll_levels(self):
        self._tick_timer()
        self._update_draft_label()
        levels = self.recorder.levels() if self.recorder else {}
        for kind in ("mic", "loopback"):
            peak = levels.get(kind)
            if peak is None:
                self.diagram.set_readout(kind, "не записывается", "dim")
                continue
            if self._is_paused():
                self.diagram.set_readout(kind, "пауза", "dim")
                continue
            # Decibels, not raw amplitude: normal speech sits around 0.05-0.3
            # and would barely move a linear bar.
            db = 20 * math.log10(max(peak, 1e-5))
            self.diagram.push(kind, max(0.0, min(1.0, (db + 60) / 60)))
            if self.diagram._silent.get(kind):
                self.diagram.set_readout(kind, "молчит", "warn")
            elif peak < 0.004:
                self.diagram.set_readout(kind, "тихо", "dim")
            else:
                self.diagram.set_readout(kind, "слышно", "ok")
        if self.recorder is not None:
            self.diagram.update()

    def _tick_timer(self):
        if self._started_at is None:
            return
        now = datetime.now()
        paused_now = (now - self._paused_since).total_seconds() if self._paused_since else 0.0
        elapsed = max(0, int((now - self._started_at).total_seconds()
                             - self._paused_total - paused_now))
        hours, rest = divmod(elapsed, 3600)
        minutes, seconds = divmod(rest, 60)
        self.timer_label.setText(
            f"{hours}:{minutes:02d}:{seconds:02d}" if hours
            else f"{minutes:02d}:{seconds:02d}")
        if self.path_label.text() == "" and self.recorder is not None:
            path = self.recorder.session_path
            if path is not None:
                self.path_label.setText(path.name)

    def _set_rec_mode(self, mode):
        self.rec.set_mode(mode)
        # The profile decides the voice, the dictionary and where the result
        # goes, so it is fixed for the length of a recording.
        self.profile_switch.set_locked(mode != "idle")
        # A session captures a fixed pair of sources. Never display a different
        # choice while starting, recording (including pause), or draining.
        idle = mode == "idle"
        for control in (self.chip_mic, self.chip_loop,
                        self.mic_listbox, self.loop_listbox, self.source_refresh_btn,
                        *self.source_check_buttons):
            control.setEnabled(idle)
        for chip in (self.chip_mic, self.chip_loop):
            chip.setCursor(Qt.CursorShape.PointingHandCursor if idle
                           else Qt.CursorShape.ArrowCursor)
        if mode != "recording":
            self._reset_pause()
        self.pause_btn.setEnabled(mode == "recording")

    def _is_paused(self) -> bool:
        return self._paused_since is not None

    def _reset_pause(self):
        self._paused_since = None
        self.pause_btn.set_paused(False)

    def _toggle_pause(self):
        """Stops listening but keeps the session: the same file, the same
        transcript, the same clock (minus the pause)."""
        if not self.recorder or self.rec.mode() != "recording":
            return
        if not self._is_paused():
            self.recorder.pause()
            self._paused_since = datetime.now()
            self.pause_btn.set_paused(True)
            _set_state(self.status_label, "warn", "На паузе — звук не пишется")
        else:
            self.recorder.resume()
            self._paused_total += (datetime.now() - self._paused_since).total_seconds()
            self._paused_since = None
            self.pause_btn.set_paused(False)
            _set_state(self.status_label, "ok", "Идёт запись")

    def _install_shortcuts(self):
        """Ctrl+1…9 pick a profile, Ctrl+0 is the X switch, Ctrl+P pauses."""
        from PySide6.QtGui import QKeySequence, QShortcut
        for n in range(1, 10):
            sc = QShortcut(QKeySequence(f"Ctrl+{n}"), self)
            sc.activated.connect(lambda n=n: self._shortcut_profile(n - 1))
        QShortcut(QKeySequence("Ctrl+0"), self).activated.connect(self._shortcut_local)
        QShortcut(QKeySequence("Ctrl+P"), self).activated.connect(self._toggle_pause)

    def _shortcut_profile(self, index):
        items = profiles.all_profiles()
        if index < len(items) and not self.profile_switch._locked:
            self._activate_profile(items[index]["id"])

    def _shortcut_local(self):
        if self.profile_switch._locked:
            return
        on = not self.profile_switch.local_only()
        self.profile_switch.set_local_only(on)
        self._on_local_toggled(on)

    def _rec_clicked(self):
        mode = self.rec.mode()
        if mode == "idle":
            self._start()
        elif mode in ("recording", "draining"):
            self._on_stop_click()

    def _on_stop_click(self):
        if self._draining:
            self._force_finish()
        else:
            self._stop()

    def _stop(self):
        """Capture halts instantly; the queued backlog is a separate decision."""
        if not self.recorder:
            return
        rec = self.recorder
        pending = rec.stop_capture()
        self._set_rec_mode("stopping")
        self.diagram.stop()

        if pending:
            mins = max(1, round(rec.estimated_remaining_seconds() / 60))
            keep = self._ask(
                "Запись остановлена",
                f"Микрофон и звук уже выключены — запись идти не будет.\n\n"
                f"Осталось нерасшифрованных кусков: {pending} "
                f"(примерно {mins} мин обработки).\n\n"
                f"Дообработать — их можно будет прервать кнопкой «Завершить сейчас».\n"
                f"Завершить — необработанный хвост не попадёт в текст.",
                "Дообработать", "Завершить")
            if not keep:
                rec.abort_pending()
            else:
                _set_state(self.status_label, "dim", f"Дообработка: осталось {pending}")
                self._set_rec_mode("draining")
                self._draining = True

        threading.Thread(target=rec.finalize, daemon=True).start()

    def _force_finish(self):
        if self.recorder:
            self.recorder.abort_pending()
            _set_state(self.status_label, "dim", "Завершение…")
            self._set_rec_mode("stopping")

    # ----------------------------------------------------------------- История
    def _build_history_page(self):
        page = QWidget()
        page.setObjectName("Page")
        lay = QHBoxLayout(page)
        lay.setContentsMargins(32, 28, 0, 0)
        lay.setSpacing(0)

        left = QVBoxLayout()
        left.setSpacing(16)
        left.setContentsMargins(0, 0, 24, 24)
        head = QHBoxLayout()
        head.addWidget(_label("История", "H1"))
        head.addStretch(1)
        self.history_warn = _label("", "Bad", wrap=True)
        head.addWidget(self.history_warn)
        refresh = IconButton("Обновить", "refresh")
        refresh.setStyleSheet("QPushButton { padding-left: 38px; }")
        refresh.clicked.connect(self._refresh_history)
        head.addWidget(refresh)
        left.addLayout(head)

        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(
            ["Дата и время", "Название", "Длит.", "Чистовик", "Google Doc"])
        self.history_table.verticalHeader().hide()
        self.history_table.verticalHeader().setDefaultSectionSize(44)
        self.history_table.setShowGrid(False)
        self.history_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.history_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setMouseTracking(True)
        self.history_table.setWordWrap(False)
        self.history_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.history_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        hh = self.history_table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, width in ((0, 148), (2, 76), (3, 96), (4, 104)):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.history_table.setColumnWidth(col, width)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        status_delegate = StatusDelegate(self.history_table)
        for col in (3, 4):
            self.history_table.setItemDelegateForColumn(col, status_delegate)
        self.history_table.itemSelectionChanged.connect(self._on_history_select)
        self.history_table.cellDoubleClicked.connect(lambda *_: self._open_local_file())
        left.addWidget(self.history_table, 1)

        self.history_empty = _label(
            "Записей пока нет. Первая встреча появится здесь сразу после остановки.",
            "Muted", wrap=True)
        left.addWidget(self.history_empty)
        lay.addLayout(left, 1)

        lay.addWidget(make_rule(vertical=True))
        lay.addWidget(self._build_history_panel())
        return page

    def _build_history_panel(self):
        scroll = QScrollArea()
        scroll.setObjectName("Plain")
        scroll.setFixedWidth(336)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = QWidget()
        panel.setObjectName("Page")
        scroll.setWidget(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(24, 4, 24, 24)
        lay.setSpacing(10)

        self.sel_title = _label("Выберите запись", "H2", wrap=True)
        self.sel_meta = _label("", "Hint", wrap=True)
        lay.addWidget(self.sel_title)
        lay.addWidget(self.sel_meta)
        lay.addSpacing(4)

        grid = QGridLayout()
        grid.setSpacing(8)
        self.open_buttons = []
        for i, (text, icon, fn) in enumerate((
                ("Протокол", "doc", self._open_local_file),
                ("Google Doc", "web", self._open_google_doc),
                ("Прослушать", "audio", self._open_audio),
                ("Папка", "folder", self._open_sessions_folder))):
            b = IconButton(text, icon)
            b.setStyleSheet("QPushButton { padding-left: 38px; text-align: left; }")
            b.clicked.connect(fn)
            grid.addWidget(b, i // 2, i % 2)
            self.open_buttons.append(b)
        lay.addLayout(grid)

        # --- final pass ---
        lay.addSpacing(8)
        lay.addWidget(make_rule())
        lay.addSpacing(6)
        lay.addWidget(_label("Чистовой проход", "H3"))
        lay.addWidget(_label(
            "Звук распознаётся заново длинными кусками, словарь применяется к целым "
            "фразам. Живой протокол и ваши правки не затрагиваются — результат ляжет "
            "рядом, в файл «…_чистовой.txt».", "Hint", wrap=True))
        self.final_exists = _label("", "Hint", wrap=True)
        lay.addWidget(self.final_exists)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.diar_toggle = Toggle()
        self._diar_touched = False
        self.diar_toggle.clicked.connect(lambda _c=False: setattr(self, "_diar_touched", True))
        row.addWidget(self.diar_toggle)
        row.addWidget(_label("Разделить голоса собеседников", wrap=True), 1)
        lay.addLayout(row)

        self.diar_missing = QWidget()
        mrow = QHBoxLayout(self.diar_missing)
        mrow.setContentsMargins(0, 0, 0, 0)
        self.diar_missing_label = _label("", "Hint", wrap=True)
        grab = QPushButton("Скачать")
        grab.clicked.connect(self._grab_diarization)
        mrow.addWidget(self.diar_missing_label, 1)
        mrow.addWidget(grab)
        lay.addWidget(self.diar_missing)

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(_label("Собеседников", "Muted"))
        self.count_box = Combo()
        self.count_box.addItems(["определить самому"] + [str(n) for n in range(2, 10)])
        row.addWidget(self.count_box, 1)
        lay.addLayout(row)
        lay.addWidget(_label(
            "Точное число получается заметно лучше: сам алгоритм склонен дробить "
            "одного человека на нескольких.", "Hint", wrap=True))

        row = QHBoxLayout()
        row.setSpacing(8)
        self.final_btn = QPushButton("Начать")
        self.final_btn.setObjectName("Primary")
        self.final_btn.clicked.connect(self._final_pass_start)
        self.final_cancel_btn = QPushButton("Прервать")
        self.final_cancel_btn.clicked.connect(self._cancel_final)
        self.final_cancel_btn.setEnabled(False)
        row.addWidget(self.final_btn)
        row.addWidget(self.final_cancel_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.final_progress = QProgressBar()
        self.final_progress.setRange(0, 100)
        self.final_progress.setTextVisible(False)
        lay.addWidget(self.final_progress)
        self.final_status = _label("", "Hint", wrap=True)
        lay.addWidget(self.final_status)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.open_final_btn = IconButton("Открыть чистовой", "doc")
        self.open_final_btn.setStyleSheet("QPushButton { padding-left: 38px; }")
        self.open_final_btn.clicked.connect(self._open_final)
        self.speakers_btn = IconButton("Имена", "people")
        self.speakers_btn.setStyleSheet("QPushButton { padding-left: 38px; }")
        self.speakers_btn.clicked.connect(self._rename_speakers)
        row.addWidget(self.open_final_btn, 1)
        row.addWidget(self.speakers_btn)
        lay.addLayout(row)

        # --- short protocol ---
        lay.addSpacing(8)
        lay.addWidget(make_rule())
        lay.addSpacing(6)
        lay.addWidget(_label("Краткий протокол", "H3"))
        self.history_profile_note = _label("", "Hint", wrap=True)
        lay.addWidget(self.history_profile_note)
        self.summary_btn = QPushButton("Сделать краткий протокол")
        self.summary_btn.setObjectName("Primary")
        self.summary_btn.clicked.connect(self._make_summary)
        lay.addWidget(self.summary_btn)
        self.summary_status = _label("", "Hint", wrap=True)
        lay.addWidget(self.summary_status)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.open_summary_btn = IconButton("Файл", "doc")
        self.open_summary_btn.setStyleSheet("QPushButton { padding-left: 38px; }")
        self.open_summary_btn.clicked.connect(self._open_summary)
        self.open_summary_doc_btn = IconButton("Google Doc", "web")
        self.open_summary_doc_btn.setStyleSheet("QPushButton { padding-left: 38px; }")
        self.open_summary_doc_btn.clicked.connect(self._open_summary_doc)
        row.addWidget(self.open_summary_btn, 1)
        row.addWidget(self.open_summary_doc_btn, 1)
        lay.addLayout(row)
        lay.addStretch(1)

        self._on_history_select()
        return scroll

    def _refresh_history(self):
        keep = self.history_table.currentRow()
        self._history_entries = history.list_entries()
        # An unreadable index used to look identical to an empty one.
        _set_state(self.history_warn, "bad" if history.last_load_error else "dim",
                   history.last_load_error)
        self.history_table.blockSignals(True)
        self.history_table.setRowCount(0)
        for i, entry in enumerate(self._history_entries):
            self.history_table.insertRow(i)
            stem = final_pass.stem_of(entry["local_path"])
            txt_path, _, _ = final_pass.final_paths(stem)
            doc = entry.get("google_doc_url")

            def cell(text, state=None, tip=""):
                it = QTableWidgetItem(text)
                if state is not None:
                    it.setData(STATE_ROLE, state)
                if tip:
                    it.setToolTip(tip)
                return it

            self.history_table.setItem(i, 0, cell(_date_text(entry["started_at"])))
            # The date has its own column; repeating it in the title only
            # gets the title elided.
            short = re.sub(r"\s+\d{2}\.\d{2}\.\d{2,4}$", "", entry["title"]) or entry["title"]
            self.history_table.setItem(i, 1, cell(short, tip=entry["title"]))
            self.history_table.setItem(i, 2, cell(_duration_text(entry)))
            self.history_table.setItem(i, 3, cell("есть" if txt_path.exists() else "—",
                                                  "ok" if txt_path.exists() else "none"))
            self.history_table.setItem(i, 4, cell("есть" if doc else "—",
                                                  "ok" if doc else "none", doc or ""))
        self.history_table.blockSignals(False)
        self.history_empty.setVisible(not self._history_entries)
        if self._history_entries and 0 <= keep < len(self._history_entries):
            self.history_table.selectRow(keep)
        self._on_history_select()

    def _selected_entry(self):
        row = self.history_table.currentRow()
        if row < 0 or row >= len(self._history_entries) \
                or not self.history_table.selectedItems():
            return None
        return self._history_entries[row]

    def _on_history_select(self):
        entry = self._selected_entry()
        have = entry is not None
        self._update_history_profile_note()
        for b in self.open_buttons:
            b.setEnabled(have)
        self.open_final_btn.setEnabled(have)
        self.speakers_btn.setEnabled(have)
        self.summary_btn.setEnabled(have and not getattr(self, "_proto_running", False))
        self.open_summary_btn.setEnabled(bool(have and entry.get("summary_path")))
        self.open_summary_doc_btn.setEnabled(bool(have and entry.get("summary_doc_url")))
        self.final_btn.setEnabled(have and self._final_cancel is None)
        if not have:
            self.sel_title.setText("Выберите запись")
            self.sel_meta.setText("Действия с записью появятся здесь.")
            self.final_exists.setText("")
            self._update_diarization_row()
            return
        self.sel_title.setText(entry["title"])
        stem = final_pass.stem_of(entry["local_path"])
        # The raw file only appears once the text has been corrected by hand,
        # so its presence is exactly "this one was edited".
        edited = stem.with_name(stem.name + "_исходный.txt").exists()
        self.sel_meta.setText(f"{_date_text(entry['started_at'])}  ·  {_duration_text(entry)}"
                              + ("  ·  правки внесены" if edited else ""))
        txt_path, _, _ = final_pass.final_paths(stem)
        self.final_exists.setText(
            "Чистовик уже есть — прежний сохранится как «…_чистовой_2.txt»."
            if txt_path.exists() else "")
        self._update_diarization_row()

    def _update_diarization_row(self):
        available = diarization.is_available()
        self.diar_toggle.setEnabled(available)
        if available:
            # On by default, until the person turns it off themselves.
            if not self._diar_touched:
                self.diar_toggle.setChecked(True)
            self.diar_missing.hide()
        else:
            self.diar_toggle.setChecked(False)
            need = model_download.missing(model_download.diarization_downloads())
            self.diar_missing_label.setText(
                f"модели для разделения голосов не скачаны "
                f"({model_download.total_mb(need):.0f} МБ)")
            self.diar_missing.show()

    def _grab_diarization(self):
        need = model_download.missing(model_download.diarization_downloads())

        def done(ok):
            if ok:
                self._diar_touched = False
                self._update_diarization_row()
        self._download_models(need, "Загрузка моделей для разделения голосов", on_done=done)

    def _open_local_file(self):
        entry = self._selected_entry()
        if entry:
            os.startfile(entry["local_path"])

    def _open_google_doc(self):
        entry = self._selected_entry()
        if entry and entry.get("google_doc_url"):
            webbrowser.open(entry["google_doc_url"])
        else:
            self._info("Нет документа", "Для этой записи Google Doc не создавался.")

    def _open_audio(self):
        """A window with the text and a player: the whole meeting from the start,
        or any line on its own. Both voices are mixed, so nothing is missing."""
        entry = self._selected_entry()
        if not entry:
            self._info("Не выбрано", "Выберите запись в списке.")
            return
        from .gui_listen import ListenDialog
        dlg = ListenDialog(entry, self)
        dlg.exec()

    def _open_sessions_folder(self):
        paths.SESSIONS_DIR.mkdir(exist_ok=True)
        os.startfile(paths.SESSIONS_DIR)

    # ---------------------------------------------------------- чистовой проход
    def _final_pass_start(self):
        entry = self._selected_entry()
        if not entry:
            self._info("Не выбрано", "Выберите запись в списке.")
            return
        if self._final_cancel is not None:
            self._info("Уже идёт", "Чистовой проход уже выполняется.")
            return
        stem = final_pass.stem_of(entry["local_path"])
        job = final_pass.FinalPassJob(stem, entry.get("title", ""), datetime.now())
        if not job.channels_present():
            self._warn(
                "Нет звука",
                "Для этой записи не сохранены файлы _я.wav / _собеседники.wav, "
                "так что перераспознать её нечем.")
            return
        raw = self.count_box.currentText()
        num = int(raw) if raw.isdigit() else None
        self._start_final_pass(entry, self.diar_toggle.isChecked(), num)

    def _start_final_pass(self, entry, diarize, num_speakers):
        self._final_cancel = threading.Event()
        self.final_btn.setEnabled(False)
        self.final_cancel_btn.setEnabled(True)
        self.final_progress.setValue(0)
        _set_state(self.final_status, "dim", "Запуск…")
        cancel = self._final_cancel

        def work():
            try:
                job, turns = final_pass.rerun_for_session(
                    entry, on_progress=self._on_final_progress,
                    cancel=cancel, diarize=diarize,
                    num_speakers=num_speakers)
            except final_pass.Cancelled:
                self._post(lambda: self._final_done(None, None, "прервано"))
            except Exception as e:
                traceback.print_exc()
                msg = str(e)
                self._post(lambda: self._final_done(None, None, msg))
            else:
                self._post(lambda: self._final_done(job, turns, None))

        threading.Thread(target=work, daemon=True).start()

    def _on_final_progress(self, stage, done, total, note):
        # Recognition is the bulk of the wait, diarization the tail; one bar
        # for both so the window never looks stuck.
        if stage == "recognise":
            pct = 5 + 65 * (done / total if total else 0)
        elif stage == "diarize":
            pct = 70 + 25 * (done / total if total else 0)
        elif stage == "write":
            pct = 98
        else:
            pct = 2
        text = note or stage
        if stage == "recognise" and total:
            text = f"{note} — {done/60:.0f} из {total/60:.0f} мин"

        def do():
            self.final_progress.setValue(int(pct))
            _set_state(self.final_status, "dim", text)
        self._post(do)

    def _cancel_final(self):
        if self._final_cancel is not None:
            self._final_cancel.set()
            _set_state(self.final_status, "dim", "Прерываю…")

    def _final_done(self, job, turns, error):
        self._final_cancel = None
        self.final_btn.setEnabled(self._selected_entry() is not None)
        self.final_cancel_btn.setEnabled(False)
        self._refresh_history()
        if error:
            self.final_progress.setValue(0)
            _set_state(self.final_status, "bad", f"Чистовой проход: {error}")
            if error != "прервано":
                self._error("Чистовой проход не удался", error)
            return
        self.final_progress.setValue(100)
        labels = final_pass.speaker_labels(turns)
        note = f"Готово: {len(turns)} реплик"
        if job.diarization_note:
            note += f" · {job.diarization_note}"
        _set_state(self.final_status, "ok", note)
        extra = ""
        if len(labels) > 2:
            extra = ("\n\nИмена спикеров можно задать кнопкой «Имена» — "
                     "текст перерисуется сразу, без повторного распознавания.")
        self._info(
            "Чистовой проход готов",
            f"{note}\n\nФайл: {final_pass.final_paths(job.stem)[0].name}{extra}")

    def _open_final(self):
        entry = self._selected_entry()
        if not entry:
            self._info("Не выбрано", "Выберите запись в списке.")
            return
        txt_path, _, _ = final_pass.final_paths(final_pass.stem_of(entry["local_path"]))
        if not txt_path.exists():
            self._info("Чистовика нет", "Для этой записи чистовой проход ещё не делался.")
            return
        os.startfile(txt_path)

    def _rename_speakers(self):
        """Renaming re-renders the text from the saved turns, so it is instant."""
        entry = self._selected_entry()
        if not entry:
            self._info("Не выбрано", "Выберите запись в списке.")
            return
        stem = final_pass.stem_of(entry["local_path"])
        title, epoch, turns = final_pass.load_turns(stem)
        if not turns:
            self._info("Чистовика нет",
                       "Имена спикеров берутся из чистового прохода — сделайте его сначала.")
            return

        names = final_pass.load_speaker_names(stem)
        from .gui_voice_preview import VoicePreviews
        stats = final_pass.speaker_stats(turns)

        win = TintedDialog(self)
        win.setWindowTitle("Имена спикеров")
        win.setModal(True)
        win.setMinimumWidth(620)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(24, 24, 24, 20)
        lay.setSpacing(12)
        lay.addWidget(_label("Имена спикеров", "H2"))
        lay.addWidget(_label(
            "Впишите имя напротив каждого голоса. Чтобы объединить двух спикеров, "
            "дайте им одно и то же имя.", "Hint", wrap=True))

        previews = VoicePreviews(win, stem, turns)
        lay.addWidget(previews.status)
        edits = {}
        for label in final_pass.speaker_labels(turns):
            secs, _ = stats.get(label, (0.0, ""))
            row = QHBoxLayout()
            row.setSpacing(12)
            name = _label(label)
            name.setMinimumWidth(120)
            edit = QLineEdit(names.get(label, label))
            edit.setMinimumWidth(200)
            info = previews.button(label, secs)
            row.addWidget(name)
            row.addWidget(edit)
            row.addWidget(info, 1)
            lay.addLayout(row)
            edits[label] = edit

        def save():
            new_names = {label: (e.text().strip() or label) for label, e in edits.items()}
            final_pass.save_speaker_names(stem, new_names)
            path = final_pass.render(stem, title, turns, epoch, new_names)
            win.accept()
            _set_state(self.final_status, "ok", f"Имена сохранены, {path.name} перерисован")

        row = QHBoxLayout()
        ok = QPushButton("Сохранить и перерисовать")
        ok.setObjectName("Primary")
        ok.clicked.connect(save)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(win.reject)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addSpacing(8)
        lay.addLayout(row)
        try:
            win.exec()
        finally:
            previews.stop()

    def _update_history_profile_note(self):
        if hasattr(self, "history_profile_note"):
            entry = self._selected_entry()
            p, allow_doc = autoprotocol.history_profile(entry or {}, settings.local_only())
            if not entry:
                self.history_profile_note.setText("Выберите запись для подготовки запроса.")
                return
            where = ("Вкладка с датой добавляется в исходный документ профиля."
                     if allow_doc and p.get("shared_doc") else
                     "Запрос останется только на компьютере.")
            self.history_profile_note.setText(
                f"Профиль «{p['name']}»: промт из него. {where}")

    def _open_summary(self):
        entry = self._selected_entry()
        if entry and entry.get("summary_path") and Path(entry["summary_path"]).exists():
            os.startfile(entry["summary_path"])
        else:
            self._info("Нет файла", "Запрос для этой записи ещё не готовили.")

    def _open_summary_doc(self):
        entry = self._selected_entry()
        if entry and entry.get("summary_doc_url"):
            webbrowser.open(entry["summary_doc_url"])


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "ProtokolSobraniya.App")
        except Exception:
            pass
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("Протокол собрания")
    theme.resolve_fonts()
    app.setFont(theme.ui_font(10.5))
    app.setStyleSheet(theme.stylesheet())
    window = App()
    window.show()
    sys.exit(app.exec())
