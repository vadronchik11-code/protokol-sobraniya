"""Window parts for profiles and the ready-made protocol request.

Mixed into App (gui.py). They rely on helpers App provides: _info, _warn,
_error, _ask, _post and the widgets named in gui.py (record page, history page).
"""
import json
import os
import threading
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from . import autoprotocol, glossary, google_docs, history, profiles, prompts, settings
from .ui.helpers import label as _label, set_state as _set_state
from .ui.theme import COBALT
from .ui.widgets import (CHOSEN_ROLE, SUBTEXT_ROLE, Combo, DeviceDelegate,
                         PromptEdit, Toggle, make_rule)


def _toggle_row(text: str, hint: str = ""):
    box = QVBoxLayout()
    box.setSpacing(2)
    row = QHBoxLayout()
    row.setSpacing(12)
    t = Toggle()
    row.addWidget(t)
    row.addWidget(_label(text), 1)
    box.addLayout(row)
    if hint:
        h = _label(hint, "Hint", wrap=True)
        h.setContentsMargins(56, 0, 0, 0)
        box.addWidget(h)
    return t, box


class ProfilesMixin:
    # ------------------------------------------------------------ the page
    def _build_profiles_page(self):
        page = QWidget()
        page.setObjectName("Page")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(32, 28, 0, 0)
        outer.setSpacing(0)

        left = QVBoxLayout()
        left.setSpacing(12)
        left.setContentsMargins(0, 0, 24, 24)
        left.addWidget(_label("Профили", "H1"))
        left.addWidget(_label(
            "Один профиль — одна организация: свой промт, словарь, имя ведущего и "
            "документ. Номер в списке — это кнопка на экране записи. Двойной клик "
            "делает профиль активным.", "Hint", wrap=True))
        self.profile_list = QListWidget()
        self.profile_list.setItemDelegate(DeviceDelegate(COBALT, self.profile_list))
        self.profile_list.setMouseTracking(True)
        self.profile_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.profile_list.currentRowChanged.connect(self._profile_selected)
        self.profile_list.itemDoubleClicked.connect(
            lambda item: self._activate_profile(item.data(Qt.ItemDataRole.UserRole)))
        left.addWidget(self.profile_list, 1)
        row = QHBoxLayout()
        row.setSpacing(8)
        for text, fn in (("Новый", self._profile_new), ("Копия", self._profile_copy),
                         ("Удалить", self._profile_delete)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        left.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        for text, fn in (("Импорт…", self._profile_import), ("Экспорт…", self._profile_export)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        left.addLayout(row)
        self.profile_activate_btn = QPushButton("Сделать активным")
        self.profile_activate_btn.setObjectName("Primary")
        self.profile_activate_btn.clicked.connect(
            lambda: self._activate_profile(self._editing_id))
        left.addWidget(self.profile_activate_btn)
        left_w = QWidget()
        left_w.setObjectName("Page")
        left_w.setFixedWidth(320)
        left_w.setLayout(left)
        outer.addWidget(left_w)
        outer.addWidget(make_rule(vertical=True))

        scroll = QScrollArea()
        scroll.setObjectName("Plain")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        holder.setObjectName("Page")
        scroll.setWidget(holder)
        form = QVBoxLayout(holder)
        form.setContentsMargins(28, 4, 32, 32)
        form.setSpacing(10)
        self._build_profile_form(form)
        outer.addWidget(scroll, 1)

        self._editing_id = None
        self._loading_profile = False
        self._reload_profile_list()
        return page

    def _field(self, form, caption, widget, hint=""):
        form.addWidget(_label(caption, "H3"))
        form.addWidget(widget)
        if hint:
            form.addWidget(_label(hint, "Hint", wrap=True))

    def _build_profile_form(self, form):
        form.addWidget(_label("Профиль", "H2"))
        self.p_active_note = _label("", "Hint")
        form.addWidget(self.p_active_note)

        self.p_name = QLineEdit()
        self.p_name.setMaximumWidth(420)
        self.p_name.editingFinished.connect(self._profile_commit)
        self._field(form, "Название организации", self.p_name)

        self.p_host = QLineEdit()
        self.p_host.setMaximumWidth(420)
        self.p_host.setPlaceholderText(settings.DEFAULT_HOST_NAME)
        self.p_host.editingFinished.connect(self._profile_commit)
        self._field(form, "Имя ведущего", self.p_host,
                    "Подписывает вашу речь в протоколе. "
                    f"Пусто — «{settings.DEFAULT_HOST_NAME}».")

        form.addSpacing(6)
        form.addWidget(make_rule())
        form.addWidget(_label("Общий документ с вкладками", "H2"))
        self.p_shared = QLineEdit()
        self.p_shared.setPlaceholderText("https://docs.google.com/document/d/…")
        self.p_shared.editingFinished.connect(self._profile_commit)
        self._field(form, "Ссылка на документ", self.p_shared,
                    "После каждой встречи в этот документ сверху добавляется вкладка "
                    "с датой. В ней лежит ровно то, что копирует кнопка «Сделать "
                    "краткий протокол»: промт и стенограмма одним сообщением.")
        self.p_shared_status = _label("", "Hint", wrap=True)
        form.addWidget(self.p_shared_status)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.p_shared_check = QPushButton("Проверить доступ")
        self.p_shared_check.clicked.connect(self._check_shared_doc)
        self.p_shared_result = _label("", "Muted", wrap=True)
        row.addWidget(self.p_shared_check)
        row.addWidget(self.p_shared_result, 1)
        form.addLayout(row)

        form.addSpacing(6)
        form.addWidget(make_rule())
        form.addWidget(_label("Промт", "H2"))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.p_style = Combo()
        for key, text, _p in prompts.STYLES:
            self.p_style.addItem(text, key)
        self.p_style.setMinimumWidth(340)
        apply_btn = QPushButton("Подставить шаблон в промт")
        apply_btn.clicked.connect(self._profile_apply_style)
        row.addWidget(self.p_style)
        row.addWidget(apply_btn)
        row.addStretch(1)
        form.addLayout(row)
        self.p_prompt = PromptEdit()
        self.p_prompt.setMinimumHeight(320)
        self.p_prompt.committed.connect(self._profile_commit)
        form.addWidget(self.p_prompt)
        form.addWidget(_label(
            "Это инструкция для ИИ; стенограмма добавляется после неё. Менять можно как "
            "угодно: тон, структуру, длину. {footer} — подпись «сделано Авто "
            "протоколом», {date}, {host} и {org} подставятся сами.", "Hint", wrap=True))

        form.addSpacing(6)
        form.addWidget(make_rule())
        form.addWidget(_label("Словарь", "H2"))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.glossary_label = _label("", "Muted")
        open_btn = QPushButton("Открыть словарь")
        open_btn.clicked.connect(self._open_glossary)
        reread = QPushButton("Перечитать")
        reread.clicked.connect(self._refresh_glossary)
        row.addWidget(self.glossary_label)
        row.addWidget(open_btn)
        row.addWidget(reread)
        row.addStretch(1)
        form.addLayout(row)
        form.addWidget(_label(
            "У каждого профиля свой словарь: имена, названия и жаргон этой "
            "организации. Применяется к распознанному тексту.", "Hint", wrap=True))

        form.addSpacing(6)
        form.addWidget(make_rule())
        form.addWidget(_label("После записи", "H2"))
        self.t_auto, box = _toggle_row(
            "Сразу готовить запрос и добавлять вкладку в документ",
            "Иначе то же самое делает кнопка «Сделать краткий протокол» в Истории.")
        form.addLayout(box)

        form.addSpacing(6)
        form.addWidget(make_rule())
        form.addWidget(_label("Живая стенограмма (необязательно)", "H2"))
        self.t_live, box = _toggle_row(
            "Писать стенограмму в отдельный Google Doc по ходу встречи",
            "Документ «Стенограмма …» наполняется во время записи. Сервисный "
            "аккаунт не может владеть файлами, поэтому он создаётся в вашей папке "
            "и открывается вам по адресу ниже.")
        form.addLayout(box)
        self.p_folder = QLineEdit()
        self.p_folder.setPlaceholderText("https://drive.google.com/drive/folders/…")
        self.p_folder.editingFinished.connect(self._profile_commit)
        self._field(form, "Папка на Google Диске", self.p_folder)
        self.p_share = QLineEdit()
        self.p_share.setMaximumWidth(420)
        self.p_share.setPlaceholderText("name@gmail.com")
        self.p_share.editingFinished.connect(self._profile_commit)
        self._field(form, "Открыть доступ (e-mail)", self.p_share)
        for t in (self.t_auto, self.t_live):
            t.toggled.connect(lambda _on: self._profile_commit())
        form.addStretch(1)

    # ------------------------------------------------------------- list
    def _reload_profile_list(self, select_id=None):
        items = profiles.all_profiles()
        active_id = profiles.active()["id"]
        want = select_id or self._editing_id or active_id
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        row = 0
        for i, p in enumerate(items):
            it = QListWidgetItem(f"{i + 1}.  {p['name']}")
            it.setData(Qt.ItemDataRole.UserRole, p["id"])
            it.setData(CHOSEN_ROLE, p["id"] == active_id)
            it.setData(SUBTEXT_ROLE, "активный" if p["id"] == active_id else "")
            self.profile_list.addItem(it)
            if p["id"] == want:
                row = i
        self.profile_list.blockSignals(False)
        self.profile_list.setCurrentRow(row)
        self._profile_selected(row)
        self._reload_profile_switch()

    def _reload_profile_switch(self):
        if not hasattr(self, "profile_switch"):
            return
        items = [(p["id"], p["name"]) for p in profiles.all_profiles()]
        self.profile_switch.set_profiles(items, profiles.active()["id"])

    def _on_profile_chosen(self, pid):
        self._activate_profile(pid)

    def _on_local_toggled(self, on):
        settings.set_local_only(on)
        self._update_history_profile_note()

    def _profile_selected(self, row):
        if row < 0:
            return
        item = self.profile_list.item(row)
        if item is None:
            return
        p = profiles.get(item.data(Qt.ItemDataRole.UserRole))
        if p is None:
            return
        self._editing_id = p["id"]
        self._loading_profile = True
        try:
            self.p_name.setText(p["name"])
            self.p_host.setText(p["host_name"])
            self.p_shared.setText(p["shared_doc"])
            self.p_folder.setText(p["folder"])
            self.p_share.setText(p["share_email"])
            self.p_style.setCurrentIndex(max(0, self.p_style.findData(p["style"])))
            self.p_prompt.setPlainText(p["prompt"])
            self.t_auto.setChecked(bool(p["auto_protocol"]))
            self.t_live.setChecked(bool(p["live_doc"]))
            self.p_shared_result.setText("")
        finally:
            self._loading_profile = False
        is_active = p["id"] == profiles.active()["id"]
        self.profile_activate_btn.setEnabled(not is_active)
        self._update_profile_notes(p, is_active)
        self._refresh_glossary()

    def _update_profile_notes(self, p, is_active):
        _set_state(self.p_active_note, "ok" if is_active else "dim",
                   "Этот профиль сейчас активен" if is_active
                   else "Не активен — запись идёт по другому профилю")
        link = p.get("shared_doc", "")
        if not link:
            _set_state(self.p_shared_status, "dim",
                       "документ не задан — запрос для ИИ сохранится только на компьютере")
        elif not google_docs.doc_id_from_link(link):
            _set_state(self.p_shared_status, "bad", "ссылку не разобрать")
        else:
            who = google_docs.service_account_email()
            extra = (f" Откройте документ как редактору для: {who}" if who else "")
            _set_state(self.p_shared_status, "ok",
                       "документ задан: новые вкладки добавляются сверху." + extra)

    # ----------------------------------------------------------- editing
    def _profile_commit(self, *_):
        if self._loading_profile or not self._editing_id:
            return
        p = profiles.get(self._editing_id)
        if p is None:
            return
        fields = {
            "name": self.p_name.text().strip() or p["name"],
            "host_name": self.p_host.text().strip(),
            "shared_doc": self.p_shared.text().strip(),
            "folder": self.p_folder.text().strip(),
            "share_email": self.p_share.text().strip(),
            "style": self.p_style.currentData() or p["style"],
            "prompt": self.p_prompt.toPlainText().strip() or prompts.preset_prompt(p["style"]),
            "auto_protocol": self.t_auto.isChecked(),
            "live_doc": self.t_live.isChecked(),
        }
        if all(p.get(k) == v for k, v in fields.items()):
            return
        renamed = fields["name"] != p["name"]
        profiles.update(p["id"], **fields)
        p = profiles.get(p["id"])
        is_active = p["id"] == profiles.active()["id"]
        self._update_profile_notes(p, is_active)
        if renamed:
            self._reload_profile_list(p["id"])
        if is_active:
            self._apply_profile()

    def _check_shared_doc(self):
        link = self.p_shared.text().strip()
        if not link:
            _set_state(self.p_shared_result, "dim", "Сначала вставьте ссылку.")
            return
        if not google_docs.is_configured():
            _set_state(self.p_shared_result, "bad", "Нет файла ключа Google (credentials.json).")
            return
        self.p_shared_check.setEnabled(False)
        _set_state(self.p_shared_result, "dim", "Проверяю…")

        def work():
            ok, msg = google_docs.check_doc(link)

            def done():
                self.p_shared_check.setEnabled(True)
                _set_state(self.p_shared_result, "ok" if ok else "bad", msg)
            self._post(done)
        threading.Thread(target=work, daemon=True).start()

    def _profile_apply_style(self):
        key = self.p_style.currentData()
        if not self._ask("Подставить шаблон",
                         "Текущий промт будет заменён выбранным шаблоном. Продолжить?",
                         "Заменить", "Отмена"):
            return
        self.p_prompt.setPlainText(prompts.preset_prompt(key))
        self._profile_commit()

    def _profile_new(self):
        p = profiles.create("Новая организация")
        self._reload_profile_list(p["id"])

    def _profile_copy(self):
        src = profiles.get(self._editing_id)
        if src is None:
            return
        p = profiles.create(src["name"] + " (копия)", copy_from=src["id"])
        self._reload_profile_list(p["id"])

    def _profile_delete(self):
        p = profiles.get(self._editing_id)
        if p is None:
            return
        if len(profiles.all_profiles()) <= 1:
            self._info("Нельзя удалить", "Должен остаться хотя бы один профиль.")
            return
        if not self._ask("Удалить профиль",
                         f"Профиль «{p['name']}» будет удалён вместе с промтом и "
                         f"настройками. Записи и словарь-файл останутся на диске.",
                         "Удалить", "Отмена"):
            return
        was_active = p["id"] == profiles.active()["id"]
        profiles.delete(p["id"])
        self._editing_id = None
        self._reload_profile_list()
        if was_active:
            self._apply_profile()

    def _profile_export(self):
        p = profiles.get(self._editing_id)
        if p is None:
            return
        self._profile_commit()
        safe = "".join(c for c in p["name"] if c not in '<>:"/\\|?*').strip() or "profile"
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт профиля", f"{safe}.profile.json", "Профиль (*.json)")
        if not path:
            return
        try:
            profiles.dump_export(p["id"], path)
        except Exception as e:
            self._error("Не получилось", str(e))
            return
        self._info("Профиль сохранён",
                   "В файл попали название, имя ведущего, промт и словарь. Ссылка на "
                   "документ, папка и e-mail не экспортируются.")

    def _profile_import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Импорт профиля", "", "Профиль (*.json)")
        if not path:
            return
        try:
            p = profiles.load_export(path)
        except (ValueError, json.JSONDecodeError) as e:
            self._error("Не подходит", str(e) or "Файл не удалось прочитать.")
            return
        except Exception as e:
            self._error("Не получилось", str(e))
            return
        self._reload_profile_list(p["id"])
        self._info("Профиль добавлен",
                   f"«{p['name']}» добавлен в список. Укажите в нём ссылку на свой "
                   f"документ.")

    def _activate_profile(self, profile_id):
        if not profile_id or profile_id == profiles.active()["id"]:
            self._reload_profile_switch()
            return
        if self.recorder is not None and self.rec.mode() != "idle":
            self._info("Идёт запись", "Профиль можно сменить после остановки записи.")
            self._reload_profile_switch()
            return
        profiles.set_active(profile_id)
        self._reload_profile_list(profile_id)
        self._apply_profile()

    def _apply_profile(self):
        """Everything that shows the active profile's name, voice or glossary."""
        self.diagram.set_name("mic", settings.host_name())
        self._highlighter.rehighlight()
        self._reload_profile_switch()
        for i in range(self.profile_list.count()):
            it = self.profile_list.item(i)
            active = it.data(Qt.ItemDataRole.UserRole) == profiles.active()["id"]
            it.setData(CHOSEN_ROLE, active)
            it.setData(SUBTEXT_ROLE, "активный" if active else "")
        self.profile_list.viewport().update()
        p = profiles.get(self._editing_id) if self._editing_id else None
        if p:
            self.profile_activate_btn.setEnabled(p["id"] != profiles.active()["id"])
            self._update_profile_notes(p, p["id"] == profiles.active()["id"])
        self._refresh_glossary()
        self._update_history_profile_note()

    # ------------------------------------------------------------ glossary
    def _refresh_glossary(self):
        # A running recording keeps its own copy, so re-reading has to reach
        # into it - otherwise the button only updated the label and the
        # dictionary edit had no effect until the next meeting.
        if self.recorder is not None:
            g = self.recorder.reload_glossary()
        else:
            g = glossary.load()
        if g:
            _set_state(self.glossary_label, "ok", f"Словарь: {g.size} правил")
        else:
            _set_state(self.glossary_label, "dim",
                       "Словарь пуст — имена и жаргон не исправляются")

    def _open_glossary(self):
        os.startfile(glossary.ensure_file())


class ProtocolMixin:
    """Prepares the ready-to-run request and shows what came of it."""

    def _auto_after_stop(self):
        profile = getattr(self, "_rec_profile", None) or profiles.active()
        if not profile.get("auto_protocol"):
            return
        path = self.recorder.session_path if self.recorder else None
        entry = next((e for e in history.list_entries()
                      if path and Path(e["local_path"]) == Path(path)), None)
        if entry is None:
            return
        self._start_protocol(entry, profile, auto=True)

    def _start_protocol(self, entry, profile, auto=False, copy=False):
        if getattr(self, "_proto_running", False):
            self._info("Уже идёт", "Запрос для ИИ уже готовится.")
            return
        self._proto_running = True
        self.summary_btn.setEnabled(False)
        _, allow_doc = autoprotocol.history_profile(entry, settings.local_only())
        local_only = not allow_doc
        _set_state(self.summary_status, "dim", "Готовлю…")

        def stage(text):
            self._post(lambda: _set_state(self.summary_status, "dim", text + "…"))

        def work():
            try:
                result = autoprotocol.run(entry, profile, local_only=local_only,
                                          on_stage=stage)
            except Exception as e:
                traceback.print_exc()
                msg = str(e)
                self._post(lambda: self._protocol_done(None, msg, auto, copy))
            else:
                self._post(lambda: self._protocol_done(result, None, auto, copy))
        threading.Thread(target=work, daemon=True).start()

    def _protocol_done(self, result, error, auto, copy):
        self._proto_running = False
        self.summary_btn.setEnabled(self._selected_entry() is not None)
        self._refresh_history()
        if error:
            self.proto_banner.show_text(f"Запрос для ИИ не подготовлен: {error}", bad=True)
            _set_state(self.summary_status, "bad", "Ошибка")
            if not auto:
                self._error("Не получилось", error)
            return
        if copy:
            QGuiApplication.clipboard().setText(result.text)
        copied = " Скопировано в буфер обмена." if copy else ""
        if result.doc_url:
            self.proto_banner.show_text(
                f"Готово: во вкладку «{result.title}» общего документа добавлен запрос "
                f"для ИИ.{copied}",
                ok=True, action=("Открыть", lambda: webbrowser.open(result.doc_url)))
            _set_state(self.summary_status, "ok", f"Вкладка «{result.title}» добавлена.{copied}")
        elif result.doc_error:
            self.proto_banner.show_text(
                f"Запрос для ИИ сохранён на компьютере, но в Google Docs не попал: "
                f"{result.doc_error}",
                action=("Открыть файл", lambda: os.startfile(result.text_path)))
            _set_state(self.summary_status, "warn", "В документ не добавлено")
        else:
            why = "без отправки во внешний документ"
            self.proto_banner.show_text(
                f"Запрос для ИИ сохранён на компьютере ({why}).{copied}",
                ok=True, action=("Открыть файл", lambda: os.startfile(result.text_path)))
            _set_state(self.summary_status, "ok", f"Сохранено: {result.text_path.name}.{copied}")

    # the button in History
    def _make_summary(self):
        entry = self._selected_entry()
        if not entry:
            self._info("Не выбрано", "Выберите запись в списке.")
            return
        transcript_path = Path(entry["local_path"])
        if not transcript_path.exists():
            self._error("Файл не найден", str(transcript_path))
            return
        profile, allow_doc = autoprotocol.history_profile(entry, settings.local_only())
        try:
            when = datetime.fromisoformat(entry["started_at"])
        except (KeyError, TypeError, ValueError):
            self._error("Нет даты", "У записи нет корректной даты встречи.")
            return

        # The copy is immediate; adding the tab (a network call) follows only
        # when the profile has a document and the meeting is not in it yet.
        transcript = autoprotocol.read_transcript(transcript_path)
        if not transcript.strip():
            self._error("Нет текста", "В стенограмме нет текста — протокол делать не из чего.")
            return
        text = autoprotocol.manual_prompt(transcript, profile, when)
        QGuiApplication.clipboard().setText(text)
        need_doc = allow_doc and autoprotocol.wants_doc(profile, settings.local_only()) \
            and not entry.get("summary_doc_url")
        if need_doc:
            self._start_protocol(entry, profile, copy=True)
            return
        (transcript_path.with_name(transcript_path.stem + "_запрос.txt")
         ).write_text(text, encoding="utf-8")
        _set_state(self.summary_status, "ok",
                   "Скопировано в буфер обмена — вставьте в ИИ."
                   + (" Вкладка в документе уже добавлена." if entry.get("summary_doc_url") else ""))
