"""In-dialog playback for speaker identification, including keyboard controls."""
from textwrap import fill, shorten

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QLabel, QPushButton

from .speaker_preview import clip_tracks, representatives


class VoicePreviews(QObject):
    def __init__(self, dialog, stem, turns):
        super().__init__(dialog)
        self.stem = stem
        self.examples = representatives(turns)
        self.player = self.active = None
        self.captions = {}
        self.status = QLabel("Нажмите на цитату, чтобы услышать голос (до 12 сек).")
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        self.timer = QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self._tick)
        dialog.finished.connect(self.stop)

    def button(self, label, secs):
        turn = self.examples.get(label)
        btn = QPushButton()
        btn.setAutoDefault(False)
        btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if turn is None:
            btn.setText("Нет фразы с временной меткой")
            btn.setEnabled(False)
            return btn
        # A QPushButton treats '&' as a mnemonic unless doubled.
        quote = shorten(" ".join(turn.text.split()), width=68, placeholder="…")
        self.captions[btn] = fill(quote, width=30).replace("&", "&&")
        btn.setText("▶ " + self.captions[btn])
        btn.setAccessibleName(f"Прослушать: {label}. {quote}")
        btn.setToolTip(f"{secs / 60:.1f} мин речи. Нажмите, чтобы услышать фразу.")
        btn.clicked.connect(lambda _checked=False: self.toggle(btn, turn))
        return btn

    def toggle(self, btn, turn):
        same = self.active is btn
        self.stop()
        if same:
            return
        try:
            from .player import Player
            self.player = Player.from_samples(*clip_tracks(self.stem, turn))
            self.player.play()
        except Exception as exc:
            self.stop()
            self.status.setText(f"Не удалось прослушать фразу: {exc}")
            return
        self.active = btn
        btn.setText("■ " + self.captions[btn])
        channel = {"mic": "микрофон", "loopback": "системный звук"}.get(
            turn.source, "архивная запись, доступные дорожки вместе")
        self.status.setText(f"Сейчас звучит: {turn.speaker} · {channel}. Нажмите ещё раз для остановки.")
        self.timer.start()

    def _tick(self):
        if self.player and self.player.finished:
            self.stop()

    def stop(self, *_):
        self.timer.stop()
        if self.player is not None:
            self.player.close()
            self.player = None
        if self.active is not None:
            self.active.setText("▶ " + self.captions[self.active])
            self.active = None
        self.status.setText("Нажмите на цитату, чтобы услышать голос (до 12 сек).")
