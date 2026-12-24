"""Custom widgets: the rail, the two-line diagram, toggles, icons.

Icons are drawn here with one stroke weight so no glyph characters stand in for
an icon set.
"""
from __future__ import annotations

import math
import re
import time
from collections import deque

from PySide6.QtCore import (QEasingCurve, QPointF, QPropertyAnimation, QRect,
                            QRectF, QSize, Qt, Signal, Property)
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QPainter,
                           QPainterPath, QPen, QPolygonF, QSyntaxHighlighter,
                           QTextCharFormat)
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QFrame, QPlainTextEdit, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QStyledItemDelegate,
                               QStyle, QWidget)

from . import theme
from .theme import (AMBER, COBALT, DIM, GREEN, INK0, INK1, INK2, INK3, MUTED,
                    PORCELAIN, RULE, RULE_SOFT, SCARLET, qcolor)


# ------------------------------------------------------------------ icons
def paint_icon(p: QPainter, kind: str, rect: QRectF, color: QColor | str = PORCELAIN):
    """Icons live in a 24-unit box, stroked at 1.8 with round caps."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.topLeft())
    s = rect.width() / 24.0
    p.scale(s, s)
    col = QColor(color)
    pen = QPen(col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
               Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "record":
        p.setPen(QPen(QColor(INK0), 2.0))
        p.setBrush(QColor(SCARLET))
        p.drawEllipse(QPointF(12, 12), 6.2, 6.2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(12, 12), 9.6, 9.6)
    elif kind == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(SCARLET))
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 2.5, 2.5)
    elif kind == "doc":
        path = QPainterPath()
        path.moveTo(7, 3.5); path.lineTo(14, 3.5); path.lineTo(19, 8.5)
        path.lineTo(19, 20.5); path.lineTo(7, 20.5); path.closeSubpath()
        p.drawPath(path)
        p.drawPolyline([QPointF(14, 3.5), QPointF(14, 8.5), QPointF(19, 8.5)])
        p.drawLine(QPointF(10, 13), QPointF(16, 13))
        p.drawLine(QPointF(10, 16.5), QPointF(16, 16.5))
    elif kind == "folder":
        path = QPainterPath()
        path.moveTo(3.5, 7); path.lineTo(9.5, 7); path.lineTo(11.5, 9.5)
        path.lineTo(20.5, 9.5); path.lineTo(20.5, 19); path.lineTo(3.5, 19)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "audio":
        path = QPainterPath()
        path.moveTo(4, 9.5); path.lineTo(8, 9.5); path.lineTo(13, 5.5)
        path.lineTo(13, 18.5); path.lineTo(8, 14.5); path.lineTo(4, 14.5)
        path.closeSubpath()
        p.drawPath(path)
        p.drawArc(QRectF(13.5, 8, 6, 8), -60 * 16, 120 * 16)
    elif kind == "web":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawEllipse(QPointF(12, 12), 3.6, 8.5)
        p.drawLine(QPointF(3.5, 12), QPointF(20.5, 12))
    elif kind == "warn":
        path = QPainterPath()
        path.moveTo(12, 4); path.lineTo(21, 19.5); path.lineTo(3, 19.5)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(12, 10), QPointF(12, 14))
        p.setPen(QPen(col, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPoint(QPointF(12, 16.9))
    elif kind == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(7, 4.5), QPointF(7, 19.5), QPointF(19.5, 12)]))
    elif kind == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(6.5, 5, 4, 14), 1.2, 1.2)
        p.drawRoundedRect(QRectF(13.5, 5, 4, 14), 1.2, 1.2)
    elif kind == "back":
        p.drawPolyline([QPointF(12.5, 6), QPointF(6.5, 12), QPointF(12.5, 18)])
        p.drawPolyline([QPointF(19, 6), QPointF(13, 12), QPointF(19, 18)])
    elif kind == "fwd":
        p.drawPolyline([QPointF(11.5, 6), QPointF(17.5, 12), QPointF(11.5, 18)])
        p.drawPolyline([QPointF(5, 6), QPointF(11, 12), QPointF(5, 18)])
    elif kind == "check":
        p.drawPolyline([QPointF(5, 12.5), QPointF(10, 17.5), QPointF(19, 7)])
    elif kind == "refresh":
        p.drawArc(QRectF(4.5, 4.5, 15, 15), 40 * 16, 270 * 16)
        p.drawPolyline([QPointF(17.5, 3.5), QPointF(18.5, 8), QPointF(14, 8.5)])
    elif kind == "people":
        p.drawEllipse(QPointF(9, 8.5), 3.2, 3.2)
        p.drawArc(QRectF(3, 13.5, 12, 10), 0, 180 * 16)
        p.drawEllipse(QPointF(16.5, 9.5), 2.6, 2.6)
        p.drawArc(QRectF(13, 14.5, 9, 8), 0, 180 * 16)
    elif kind == "wand":
        p.drawLine(QPointF(5, 19), QPointF(15, 9))
        p.drawLine(QPointF(17, 4), QPointF(17, 8)); p.drawLine(QPointF(15, 6), QPointF(19, 6))
        p.drawLine(QPointF(20, 11), QPointF(20, 14)); p.drawLine(QPointF(18.5, 12.5), QPointF(21.5, 12.5))
    p.restore()


class IconButton(QPushButton):
    """A QSS-styled button with a drawn icon at its left edge."""

    def __init__(self, text: str, icon: str = "", parent=None, icon_color=PORCELAIN):
        super().__init__(text, parent)
        self._icon_kind = icon
        self._icon_color = icon_color
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_icon_kind(self, kind: str):
        self._icon_kind = kind
        self.update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if not self._icon_kind:
            return
        p = QPainter(self)
        size = 22
        x = 14 if self.objectName() in ("Record", "Stop") else 12
        if not self.text():
            x = (self.width() - size) / 2          # icon-only button: centred
        r = QRectF(x, (self.height() - size) / 2, size, size)
        color = self._icon_color if self.isEnabled() else DIM
        if self.objectName() == "Primary" and self.isEnabled():
            color = INK0                            # on a porcelain button
        if self._icon_kind in ("record", "stop") and not self.isEnabled():
            color = DIM
        paint_icon(p, self._icon_kind, r, color)


# ------------------------------------------------------------------- rail
class NavRail(QWidget):
    """Three stations on one vertical line. The active station is an
    interchange: a ring around a filled disc."""
    selected = Signal(int)

    def __init__(self, items: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setObjectName("Rail")
        self.setFixedWidth(168)
        self._items = items
        self._current = 0
        self._hover = -1
        self._footer = ("", "dim")
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    _kbd_focus = False
    _compact = False

    def set_compact(self, on: bool):
        if on != self._compact:
            self._compact = on
            self.setFixedWidth(72 if on else 200)
            self.update()

    def focusInEvent(self, e):
        # Draw the focus outline only for keyboard focus, not after a click.
        self._kbd_focus = e.reason() in (Qt.FocusReason.TabFocusReason,
                                         Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)
        self.update()

    def set_current(self, i: int):
        self._current = i
        self.update()

    def set_footer(self, text: str, state: str):
        self._footer = (text, state)
        self.update()

    _TOP = 128
    _STEP = 56

    def _station_y(self, i):
        return self._TOP + i * self._STEP

    def _hit(self, pos) -> int:
        for i in range(len(self._items)):
            cy = self._station_y(i)
            if QRect(0, cy - 26, self.width(), 52).contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h != self._hover:
            self._hover = h
            self.setToolTip(self._items[h][0] if (h >= 0 and self._compact) else "")
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        h = self._hit(e.position().toPoint())
        if h >= 0 and h != self._current:
            self._current = h
            self.selected.emit(h)
            self.update()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Right):
            self._move(1)
        elif e.key() in (Qt.Key.Key_Up, Qt.Key.Key_Left):
            self._move(-1)
        else:
            super().keyPressEvent(e)

    def _move(self, d):
        n = max(0, min(len(self._items) - 1, self._current + d))
        if n != self._current:
            self._current = n
            self.selected.emit(n)
            self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(INK0))
        lx = 36  # the line

        # brand: two lines that meet in an interchange
        p.setPen(QPen(QColor(SCARLET), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPolyline([QPointF(20, 34), QPointF(32, 34), QPointF(40, 42)])
        p.setPen(QPen(QColor(COBALT), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPolyline([QPointF(20, 50), QPointF(32, 50), QPointF(40, 42)])
        p.setPen(QPen(QColor(PORCELAIN), 2.2))
        p.setBrush(QColor(INK0))
        p.drawEllipse(QPointF(43, 42), 5, 5)

        if not self._compact:
            p.setPen(QColor(PORCELAIN))
            f = theme.ui_font(12, QFont.Weight.DemiBold)
            p.setFont(f)
            p.drawText(QPointF(62, 38), "Протокол")
            p.setPen(QColor(MUTED))
            p.setFont(theme.ui_font(10.5))
            p.drawText(QPointF(62, 56), "собрания")

        # the vertical line through the stations
        top = self._station_y(0)
        bottom = self._station_y(len(self._items) - 1)
        p.setPen(QPen(QColor(RULE), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(lx, top), QPointF(lx, bottom))

        for i, (label, ink) in enumerate(self._items):
            cy = self._station_y(i)
            active = i == self._current
            if active or i == self._hover:
                band = QRectF(8 if self._compact else 10, cy - 22, self.width() - (16 if self._compact else 20), 44)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(qcolor(PORCELAIN, 0.07 if active else 0.04))
                p.drawRoundedRect(band, 8, 8)
            if active:
                # the interchange: porcelain ring, filled disc
                p.setPen(QPen(QColor(PORCELAIN), 2.4))
                p.setBrush(QColor(PORCELAIN))
                p.drawEllipse(QPointF(lx, cy), 8, 8)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(INK0))
                p.drawEllipse(QPointF(lx, cy), 3, 3)
            else:
                p.setPen(QPen(QColor(MUTED if i == self._hover else DIM), 2.2))
                p.setBrush(QColor(INK0))
                p.drawEllipse(QPointF(lx, cy), 6.5, 6.5)
            if not self._compact:
                p.setPen(QColor(PORCELAIN if active else MUTED))
                p.setFont(theme.ui_font(11.5, QFont.Weight.DemiBold if active else QFont.Weight.Normal))
                p.drawText(QPointF(62, cy + 5), label)

        if self.hasFocus() and self._kbd_focus:
            p.setPen(QPen(QColor(COBALT), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            cy = self._station_y(self._current)
            p.drawRoundedRect(QRectF(10, cy - 22, self.width() - 20, 44), 8, 8)

        text, state = self._footer
        if text:
            col = {"ok": GREEN, "warn": AMBER, "bad": SCARLET}.get(state, DIM)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawEllipse(QPointF(24 if not self._compact else 36, self.height() - 34), 4, 4)
            if self._compact:
                return
            p.setPen(QColor(MUTED))
            p.setFont(theme.ui_font(9.5))
            p.drawText(QRectF(36, self.height() - 60, self.width() - 48, 52),
                       Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, text)


# ---------------------------------------------------------- the diagram
class LineDiagram(QWidget):
    """Two tracks, one per channel. The line is laid from the start of the
    recording up to "now" (the interchange ring at the right); its swell is the
    level, one station every minute scrolls past."""

    PX_PER_SEC = 4.0
    ROW_H = 54
    LABEL_W = 176

    CHANNELS = (("mic", SCARLET), ("loopback", COBALT))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(self.ROW_H * 2 + 40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._names = {"mic": "Ведущий", "loopback": "Собеседники"}
        self._readout = {"mic": ("не записывается", "dim"),
                         "loopback": ("не записывается", "dim")}
        self._samples = {k: deque(maxlen=4000) for k, _ in self.CHANNELS}
        self._silent = {k: False for k, _ in self.CHANNELS}
        self._started: float | None = None
        self._stopped_at: float | None = None

    def set_name(self, kind: str, name: str):
        self._names[kind] = name
        self.update()

    def set_readout(self, kind: str, text: str, state: str):
        self._readout[kind] = (text, state)
        self.update()

    def set_silent(self, kind: str, silent: bool):
        self._silent[kind] = silent
        self.update()

    def start(self):
        self._started = time.monotonic()
        self._stopped_at = None
        for d in self._samples.values():
            d.clear()
        # The one authored moment: the line is laid from the terminus to "now".
        self._lay = 0.0
        self._lay_anim = QPropertyAnimation(self, b"lay", self)
        self._lay_anim.setDuration(700)
        self._lay_anim.setStartValue(0.0)
        self._lay_anim.setEndValue(1.0)
        self._lay_anim.setEasingCurve(QEasingCurve.Type.OutExpo)
        self._lay_anim.start()
        self.update()

    _lay = 1.0

    def _get_lay(self):
        return self._lay

    def _set_lay(self, v):
        self._lay = v
        self.update()

    lay = Property(float, _get_lay, _set_lay)

    def stop(self):
        if self._started is not None and self._stopped_at is None:
            self._stopped_at = time.monotonic()
        self.update()

    def clear(self):
        self._started = None
        self._stopped_at = None
        for d in self._samples.values():
            d.clear()
        self.update()

    def push(self, kind: str, level: float | None):
        """level 0..1 (already mapped from dB), None when not recording."""
        if level is None or self._started is None or self._stopped_at is not None:
            return
        self._samples[kind].append((time.monotonic(), level))

    def _now(self):
        return self._stopped_at if self._stopped_at is not None else time.monotonic()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        x0 = self.LABEL_W
        x1 = w - 36                       # the "now" interchange
        now = self._now()
        running = self._started is not None
        live = running and self._stopped_at is None

        for row, (kind, ink) in enumerate(self.CHANNELS):
            cy = 20 + self.ROW_H * row + self.ROW_H / 2
            col = QColor(ink)
            silent = self._silent[kind]
            if silent:
                col = QColor(AMBER)

            # label column
            p.setPen(QColor(PORCELAIN))
            p.setFont(theme.ui_font(11.5, QFont.Weight.DemiBold))
            p.drawText(QRectF(0, cy - 20, self.LABEL_W - 20, 20),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       self._elide(self._names[kind], theme.ui_font(11.5, QFont.Weight.DemiBold),
                                   self.LABEL_W - 36))
            text, state = self._readout[kind]
            p.setPen(QColor({"ok": GREEN, "warn": AMBER, "bad": SCARLET}.get(state, MUTED)))
            p.setFont(theme.ui_font(9.5))
            p.drawText(QRectF(0, cy + 1, self.LABEL_W - 20, 18),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            # tag dot in the line's ink
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawEllipse(QPointF(self.LABEL_W - 10, cy), 4, 4)

            # route: dotted before/without recording, solid while laid
            start_x = x0
            if running:
                start_x = max(x0, x1 - (now - self._started) * self.PX_PER_SEC)
            dotted = QPen(QColor(RULE), 3, Qt.PenStyle.DotLine, Qt.PenCapStyle.RoundCap)
            p.setPen(dotted)
            p.drawLine(QPointF(x0, cy), QPointF(start_x if running else x1, cy))
            if running:
                solid = QPen(col, 3, Qt.PenStyle.DashLine if silent else Qt.PenStyle.SolidLine,
                             Qt.PenCapStyle.RoundCap)
                p.setPen(solid)
                p.drawLine(QPointF(start_x, cy),
                           QPointF(start_x + (x1 - start_x) * self._lay, cy))

                # level swell
                pts = [(x1 - (now - t) * self.PX_PER_SEC, lv)
                       for t, lv in self._samples[kind]]
                pts = [(x, lv) for x, lv in pts if x >= x0]
                if len(pts) > 1:
                    top = QPolygonF()
                    bot = QPolygonF()
                    amp = self.ROW_H / 2 - 4
                    for x, lv in pts:
                        a = 1.5 + lv * amp
                        top.append(QPointF(x, cy - a))
                        bot.append(QPointF(x, cy + a))
                    path = QPainterPath()
                    path.moveTo(top[0])
                    for pt in top:
                        path.lineTo(pt)
                    for pt in reversed(list(bot)):
                        path.lineTo(pt)
                    path.closeSubpath()
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(qcolor(col.name(), 0.42))
                    p.drawPath(path)

            # minute stations
            if running:
                k = 1
                while True:
                    x = x1 - (now - (self._started + 60 * k)) * self.PX_PER_SEC
                    if x < x0:
                        break
                    if x <= x1 - 6:
                        p.setPen(QPen(QColor(PORCELAIN), 1.8))
                        p.setBrush(QColor(INK1))
                        p.drawEllipse(QPointF(x, cy), 4, 4)
                        if row == 1:
                            # Under the last track, clear of the level swell.
                            p.setPen(QColor(DIM))
                            p.setFont(theme.ui_font(8.5))
                            p.drawText(QRectF(x - 24, 20 + self.ROW_H * 2 + 2, 48, 16),
                                       Qt.AlignmentFlag.AlignCenter, f"{k} мин")
                    k += 1
                    if k > 600:
                        break

            # "now" station
            p.setPen(QPen(QColor(PORCELAIN), 2.4))
            p.setBrush(QColor(INK1))
            p.drawEllipse(QPointF(x1 + 6, cy), 7, 7)
            if live:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawEllipse(QPointF(x1 + 6, cy), 3, 3)

    @staticmethod
    def _elide(text, font, width):
        return QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, int(width))


# --------------------------------------------------------------- toggle
class Toggle(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._t = 0.0
        self._anim = QPropertyAnimation(self, b"knob", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setChecked(self, on):
        super().setChecked(on)
        self._anim.stop()
        self._t = 1.0 if on else 0.0
        self.update()

    def _get_knob(self):
        return self._t

    def _set_knob(self, v):
        self._t = v
        self.update()

    knob = Property(float, _get_knob, _set_knob)

    def sizeHint(self):
        return QSize(44, 24)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        enabled = self.isEnabled()
        off = QColor(INK0)
        on = QColor(GREEN)
        t = self._t
        fill = QColor(
            int(off.red() + (on.red() - off.red()) * t),
            int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t))
        if not enabled:
            fill.setAlphaF(0.5)
        p.setPen(QPen(QColor(COBALT) if self.hasFocus() else QColor(RULE), 1.5))
        p.setBrush(fill)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 8
        x = r.left() + 4 + (r.width() - 8 - d) * t
        p.setPen(Qt.PenStyle.NoPen)
        knob = QColor(INK0) if t > 0.5 else QColor(DIM if not enabled else MUTED)
        p.setBrush(knob)
        p.drawEllipse(QRectF(x, r.top() + 4, d, d))


# ---------------------------------------------------------- list delegate
CHOSEN_ROLE = Qt.ItemDataRole.UserRole + 1
SUBTEXT_ROLE = Qt.ItemDataRole.UserRole + 2


class DeviceDelegate(QStyledItemDelegate):
    """A device row: a station mark on the left (filled in the channel's ink
    when chosen), the device name, and the audio API quietly after it."""

    def __init__(self, ink: str, parent=None):
        super().__init__(parent)
        self._ink = ink

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 40)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(2, 1, -2, -1)
        chosen = bool(index.data(CHOSEN_ROLE))
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if chosen:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(self._ink, 0.16))
            p.drawRoundedRect(rect, 6, 6)
        elif selected or hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(INK3 if selected else INK2))
            p.drawRoundedRect(rect, 6, 6)

        cy = rect.center().y()
        if chosen:
            p.setPen(QPen(QColor(PORCELAIN), 2.0))
            p.setBrush(QColor(self._ink))
            p.drawEllipse(QPointF(rect.left() + 16, cy), 6.5, 6.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(INK0))
            p.drawEllipse(QPointF(rect.left() + 16, cy), 2.4, 2.4)
        else:
            p.setPen(QPen(QColor(DIM), 1.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(rect.left() + 16, cy), 5, 5)

        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        sub = index.data(SUBTEXT_ROLE) or ""
        f = theme.ui_font(10.5, QFont.Weight.DemiBold if chosen else QFont.Weight.Normal)
        p.setFont(f)
        fm = QFontMetrics(f)
        text_x = rect.left() + 34
        avail = rect.width() - 44
        sub_f = theme.ui_font(9)
        sub_fm = QFontMetrics(sub_f)
        sub_w = min(sub_fm.horizontalAdvance(sub) + 8, int(avail * 0.4)) if sub else 0
        name_w = int(avail - sub_w - 10)
        p.setPen(QColor(PORCELAIN if chosen or selected or hovered else MUTED))
        p.drawText(QRectF(text_x, rect.top(), name_w, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(name, Qt.TextElideMode.ElideRight, name_w))
        if sub:
            p.setFont(sub_f)
            p.setPen(QColor(DIM))
            p.drawText(QRectF(rect.right() - sub_w - 8, rect.top(), sub_w, rect.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       sub_fm.elidedText(sub, Qt.TextElideMode.ElideRight, sub_w))
        p.restore()


STATE_ROLE = Qt.ItemDataRole.UserRole + 3


class StatusDelegate(QStyledItemDelegate):
    """Table cell with a small coloured mark and a word: state never relies on
    colour alone."""

    def paint(self, p, option, index):
        state = index.data(STATE_ROLE)
        if state is None:
            return super().paint(p, option, index)
        # background (selection / hover) from the stylesheet
        opt = option
        style = opt.widget.style() if opt.widget else None
        if style:
            style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, p, opt.widget)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect)
        cy = rect.center().y()
        col = {"ok": GREEN, "warn": AMBER}.get(state)
        if col:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawEllipse(QPointF(rect.left() + 18, cy), 4, 4)
        else:
            p.setPen(QPen(QColor(DIM), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(rect.left() + 18, cy), 3.5, 3.5)
        p.setFont(option.font)
        p.setPen(QColor(PORCELAIN if col else DIM))
        p.drawText(QRectF(rect.left() + 32, rect.top(), rect.width() - 36, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   index.data(Qt.ItemDataRole.DisplayRole) or "")
        p.restore()


# ------------------------------------------------------------- banners
class Banner(QFrame):
    """An inline notice: amber is a delay, scarlet a failure, green a result.
    Hidden when empty; may carry one action button."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BannerWarn")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)
        self._icon = _IconBox("warn", AMBER)
        self._label = QLabel()
        self._label.setWordWrap(True)
        self._label.setObjectName("Hint")
        self._label.setStyleSheet(f"color:{PORCELAIN};")
        self._action = QPushButton()
        self._action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action.hide()
        self._fn = None
        self._action.clicked.connect(lambda: self._fn and self._fn())
        lay.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self._label, 1)
        lay.addWidget(self._action, 0, Qt.AlignmentFlag.AlignVCenter)
        self.hide()

    def show_text(self, text: str, bad: bool = False, ok: bool = False, action=None):
        name = "BannerBad" if bad else ("BannerOk" if ok else "BannerWarn")
        self.setObjectName(name)
        self.style().unpolish(self)
        self.style().polish(self)
        if ok:
            self._icon.set(GREEN, "check")
        else:
            self._icon.set(SCARLET if bad else AMBER, "warn")
        self._label.setText(text)
        self._fn = action[1] if action else None
        if action:
            self._action.setText(action[0])
        self._action.setVisible(bool(action))
        self.setVisible(bool(text))

    def clear(self):
        self._label.setText("")
        self._fn = None
        self.hide()


class _IconBox(QWidget):
    def __init__(self, kind, color):
        super().__init__()
        self._kind = kind
        self._color = color
        self.setFixedSize(22, 22)

    def set(self, color, kind=None):
        self._color = color
        if kind:
            self._kind = kind
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        paint_icon(p, self._kind, QRectF(0, 0, 22, 22), self._color)


def make_rule(vertical: bool = False) -> QFrame:
    f = QFrame()
    f.setObjectName("RuleV" if vertical else "Rule")
    f.setFrameShape(QFrame.Shape.NoFrame)
    return f


# ----------------------------------------------------- transcript colouring
_PREFIX = re.compile(r"^(\[\d\d:\d\d:\d\d\])(\s+)([^:\n]{1,60}?)(:)")


class TranscriptHighlighter(QSyntaxHighlighter):
    """Colours the "[12:03:41] Name:" prefix of each paragraph. It only adds
    formatting on top of the text, so it never touches what the person types.
    The host's lines take the scarlet line's ink, everyone else cobalt."""

    def __init__(self, document, host_name_getter):
        super().__init__(document)
        self._host = host_name_getter
        self._time = QTextCharFormat()
        self._time.setForeground(QColor(DIM))
        self._time.setFontFamilies(["Bahnschrift"])
        self._me = QTextCharFormat()
        self._me.setForeground(QColor(SCARLET))
        self._me.setFontWeight(QFont.Weight.DemiBold)
        self._other = QTextCharFormat()
        self._other.setForeground(QColor(COBALT))
        self._other.setFontWeight(QFont.Weight.DemiBold)

    def highlightBlock(self, text):
        m = _PREFIX.match(text)
        if not m:
            return
        name = m.group(3).strip()
        self.setFormat(m.start(1), len(m.group(1)), self._time)
        is_host = name == self._host()
        fmt = self._me if is_host else self._other
        self.setFormat(m.start(3), m.end(4) - m.start(3), fmt)


class Combo(QComboBox):
    """QComboBox with a drawn chevron (the stylesheet cannot draw one)."""

    def paintEvent(self, ev):
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(MUTED if self.isEnabled() else DIM), 1.8,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        cx, cy = self.width() - 18, self.height() / 2
        p.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2)])


class RecordButton(QAbstractButton):
    """One control for start and stop: an interchange circle (porcelain ring)
    whose core is a scarlet disc when idle and a square while recording."""

    TEXT = {"idle": "Начать запись", "starting": "Проверка устройств…",
            "recording": "Остановить запись", "draining": "Завершить сейчас",
            "stopping": "Завершение…"}
    _kbd = False

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(64)
        self.setMinimumWidth(250)
        self._mode = "idle"
        self.setText(self.TEXT["idle"])

    def mode(self):
        return self._mode

    def set_mode(self, mode: str):
        self._mode = mode
        self.setText(self.TEXT[mode])
        self.setEnabled(mode in ("idle", "recording", "draining"))
        self.update()

    def sizeHint(self):
        return QSize(260, 64)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        hot = self.underMouse() and enabled
        ring = QColor(PORCELAIN if enabled else DIM)
        cx, cy, r = 32.0, self.height() / 2, 26.0
        if hot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(PORCELAIN, 0.08))
            p.drawEllipse(QPointF(cx, cy), r + 5, r + 5)
        p.setPen(QPen(ring, 3.2))
        p.setBrush(QColor(INK1))
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(SCARLET if enabled else DIM))
        if self._mode in ("recording", "draining", "stopping"):
            p.drawRoundedRect(QRectF(cx - 9, cy - 9, 18, 18), 3, 3)
        else:
            p.drawEllipse(QPointF(cx, cy), 14, 14)
        p.setPen(QColor(PORCELAIN if enabled else DIM))
        p.setFont(theme.ui_font(12.5, QFont.Weight.DemiBold))
        p.drawText(QRectF(72, 0, self.width() - 76, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self.hasFocus() and self._kbd:
            p.setPen(QPen(QColor(COBALT), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 6, 6)

    def focusInEvent(self, e):
        self._kbd = e.reason() in (Qt.FocusReason.TabFocusReason,
                                   Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()


class SourceChip(QPushButton):
    """Accessible recording source button; the label is elided, not the action."""

    def __init__(self, ink: str, title: str, parent=None):
        super().__init__(parent)
        self._ink = ink
        self._title = title
        self._name = ""
        self.setFixedHeight(32)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Выбрать: " + title)
        self.set_device("")

    def set_device(self, name: str):
        self._name = name
        detail = name or "не выбран"
        self.setToolTip(f"{self._title}: {detail}\nНажмите, чтобы выбрать устройство")
        self.setAccessibleDescription(detail)
        self.updateGeometry()
        self.update()

    @staticmethod
    def _fonts():
        return theme.ui_font(9.5), theme.ui_font(10, QFont.Weight.DemiBold)

    def sizeHint(self):
        f1, f2 = self._fonts()
        name = self._name or "не выбран"
        name_w = min(QFontMetrics(f2).horizontalAdvance(name), 230)
        return QSize(28 + QFontMetrics(f1).horizontalAdvance(self._title) + 10 + name_w + 29, 32)

    def minimumSizeHint(self):
        f1, f2 = self._fonts()
        name_w = QFontMetrics(f2).horizontalAdvance("не выбран")
        return QSize(28 + QFontMetrics(f1).horizontalAdvance(self._title) + 10 + name_w + 29, 32)

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not ev.isAutoRepeat():
                self.click()
            ev.accept()
            return
        super().keyPressEvent(ev)

    def enterEvent(self, ev):
        super().enterEvent(ev)
        self.update()

    def leaveEvent(self, ev):
        super().leaveEvent(ev)
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        missing = not self._name
        enabled = self.isEnabled()
        focus = self.hasFocus() and enabled
        p.setPen(QPen(QColor(COBALT if focus else AMBER if missing else RULE),
                      2 if focus else 1))
        p.setBrush(QColor(INK3 if enabled and (self.underMouse() or self.isDown()) else INK2))
        p.drawRoundedRect(r, 4, 4)
        cy = self.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(AMBER if missing else self._ink))
        p.drawEllipse(QPointF(15, cy), 4.5, 4.5)
        f1, f2 = self._fonts()
        p.setFont(f1)
        p.setPen(QColor(MUTED))
        tw = QFontMetrics(f1).horizontalAdvance(self._title)
        p.drawText(QRectF(28, 0, tw + 4, self.height()), Qt.AlignmentFlag.AlignVCenter, self._title)
        p.setFont(f2)
        p.setPen(QColor(AMBER if missing else PORCELAIN))
        x = 28 + tw + 10
        text = QFontMetrics(f2).elidedText(self._name or "не выбран",
                                         Qt.TextElideMode.ElideRight, max(0, int(self.width() - x - 25)))
        p.drawText(QRectF(x, 0, max(0, self.width() - x - 25), self.height()),
                   Qt.AlignmentFlag.AlignVCenter, text)
        # A small, drawn chevron signals that the entire pill opens a menu.
        p.setPen(QPen(QColor(MUTED if enabled else DIM), 1.5,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                      Qt.PenJoinStyle.RoundJoin))
        cx = self.width() - 14
        p.drawPolyline(QPolygonF([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2),
                                  QPointF(cx + 4, cy - 2)]))


class PromptEdit(QPlainTextEdit):
    """Multi-line text field that announces when editing is finished."""
    committed = Signal()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.committed.emit()


class ProfileSwitch(QWidget):
    """Numbered profile buttons (1 2 3 …) and an X: "only on this computer",
    nothing goes to Google. Hotkeys Ctrl+1…9 and Ctrl+0 are set by the window."""
    chosen = Signal(str)
    localToggled = Signal(bool)

    CELL = 36
    GAP = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self._profiles: list[tuple[str, str]] = []
        self._active = ""
        self._local = False
        self._locked = False
        self._hover = -2
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.CELL)

    def set_profiles(self, profiles, active_id):
        self._profiles = list(profiles)
        self._active = active_id
        self.updateGeometry()
        self.update()

    def set_local_only(self, on: bool):
        self._local = bool(on)
        self.update()

    def local_only(self) -> bool:
        return self._local

    def set_locked(self, locked: bool):
        self._locked = locked
        self.setCursor(Qt.CursorShape.ForbiddenCursor if locked else Qt.CursorShape.PointingHandCursor)
        self.update()

    def sizeHint(self):
        n = len(self._profiles)
        return QSize(n * (self.CELL + self.GAP) + 12 + self.CELL, self.CELL)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _rect(self, i):
        """i in 0..n-1 profiles, -1 the X button."""
        n = len(self._profiles)
        if i == -1:
            return QRectF(n * (self.CELL + self.GAP) + 12, 0, self.CELL, self.CELL)
        return QRectF(i * (self.CELL + self.GAP), 0, self.CELL, self.CELL)

    def _hit(self, pos):
        for i in range(-1, len(self._profiles)):
            if self._rect(i).contains(pos):
                return i
        return -2

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        if h != self._hover:
            self._hover = h
            if h == -1:
                self.setToolTip("Только на этом компьютере: ничего не уходит в Google (Ctrl+0)")
            elif h >= 0:
                self.setToolTip(f"{self._profiles[h][1]} (Ctrl+{h + 1})")
            else:
                self.setToolTip("")
            self.update()

    def leaveEvent(self, e):
        self._hover = -2
        self.update()

    def mousePressEvent(self, e):
        if self._locked:
            return
        h = self._hit(e.position())
        if h == -1:
            self._local = not self._local
            self.localToggled.emit(self._local)
            self.update()
        elif h >= 0 and self._profiles[h][0] != self._active:
            self.chosen.emit(self._profiles[h][0])

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(theme.ui_font(11, QFont.Weight.DemiBold))
        dim = 0.45 if self._locked else 1.0
        p.setOpacity(dim)
        for i, (pid, _name) in enumerate(self._profiles):
            r = self._rect(i).adjusted(0.5, 0.5, -0.5, -0.5)
            active = pid == self._active
            if active:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(PORCELAIN))
                text_col = QColor(INK0)
            else:
                p.setPen(QPen(QColor(RULE), 1))
                p.setBrush(QColor(INK3 if (i == self._hover and not self._locked) else INK2))
                text_col = QColor(MUTED if i != self._hover else PORCELAIN)
            p.drawRoundedRect(r, 4, 4)
            p.setPen(text_col)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, str(i + 1))
        r = self._rect(-1).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._local:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(AMBER))
            text_col = QColor(INK0)
        else:
            p.setPen(QPen(QColor(RULE), 1))
            p.setBrush(QColor(INK3 if (self._hover == -1 and not self._locked) else INK2))
            text_col = QColor(MUTED if self._hover != -1 else PORCELAIN)
        p.drawRoundedRect(r, 4, 4)
        p.setPen(text_col)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, "X")


class PauseButton(QAbstractButton):
    """Pause / resume: a ring with two bars, or a triangle while paused."""
    _kbd = False

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(64)
        self.setMinimumWidth(150)
        self._paused = False
        self.setText("Пауза")
        self.setEnabled(False)

    def set_paused(self, paused: bool):
        self._paused = paused
        self.setText("Продолжить" if paused else "Пауза")
        self.update()

    def paused(self):
        return self._paused

    def sizeHint(self):
        return QSize(170, 64)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        ink = QColor(AMBER if (self._paused and enabled) else (PORCELAIN if enabled else DIM))
        cx, cy, r = 24.0, self.height() / 2, 20.0
        if self.underMouse() and enabled:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcolor(PORCELAIN, 0.08))
            p.drawEllipse(QPointF(cx, cy), r + 5, r + 5)
        p.setPen(QPen(ink, 2.6))
        p.setBrush(QColor(INK1))
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ink)
        if self._paused:
            p.drawPolygon(QPolygonF([QPointF(cx - 5, cy - 8), QPointF(cx - 5, cy + 8),
                                     QPointF(cx + 9, cy)]))
        else:
            p.drawRoundedRect(QRectF(cx - 7, cy - 8, 5, 16), 1.5, 1.5)
            p.drawRoundedRect(QRectF(cx + 2, cy - 8, 5, 16), 1.5, 1.5)
        p.setPen(ink if enabled else QColor(DIM))
        p.setFont(theme.ui_font(11.5, QFont.Weight.DemiBold))
        p.drawText(QRectF(54, 0, self.width() - 56, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self.hasFocus() and self._kbd:
            p.setPen(QPen(QColor(COBALT), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 6, 6)

    def focusInEvent(self, e):
        self._kbd = e.reason() in (Qt.FocusReason.TabFocusReason,
                                   Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()
