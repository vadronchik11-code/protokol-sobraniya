"""Small widget helpers shared by the window and its mixins."""
from PySide6.QtWidgets import QLabel


def set_state(label: QLabel, state: str, text: str | None = None):
    """Swaps a label between the Status / Ok / Warn / Bad / Dim looks."""
    name = {"ok": "Ok", "warn": "Warn", "bad": "Bad", "dim": "Dim"}.get(state, "Status")
    if text is not None:
        label.setText(text)
    if label.objectName() != name:
        label.setObjectName(name)
        label.style().unpolish(label)
        label.style().polish(label)


def label(text="", name="", wrap=False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    if wrap:
        lab.setWordWrap(True)
    return lab


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
