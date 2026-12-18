"""Amplification. Sound has no visible ray, so what it reaches is turned up.

The chosen thing gains saturation, weight and presence, and holds them for
the whole contact. What stands behind it is turned down: less saturation,
less contrast. Positions, readings and hit areas never move with either.
"""

from PySide6.QtCore import QEasingCurve, QSignalBlocker, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont


class Rise:
    """One rise and release. Linked receivers start in quick succession."""

    def __init__(self, owner, host, duration=150, changed=None):
        self.owner = owner
        self.host = host
        self.changed = changed or owner.update
        self.amount = 0.0
        self.goal = 0.0
        self.clock = QVariantAnimation(owner)
        self.clock.setDuration(duration)
        self.clock.setEasingCurve(QEasingCurve.InOutQuad)
        self.clock.valueChanged.connect(self.advance)
        self.wait = QTimer(owner)
        self.wait.setSingleShot(True)
        self.wait.timeout.connect(self.clock.start)

    def advance(self, amount):
        self.amount = amount
        self.changed()

    def to(self, on, order=0):
        goal = float(on)
        if goal == self.goal:
            return
        self.goal = goal
        self.wait.stop()
        self.clock.stop()
        if self.host.stage.reduced or not self.owner.isVisible():
            return self.advance(goal)
        # Release from the present pose, including partway through a rise.
        with QSignalBlocker(self.clock):
            self.clock.setCurrentTime(0)
            self.clock.setStartValue(self.amount)
            self.clock.setEndValue(goal)
        if on:
            self.wait.start(18 + 17 * min(order, 5))
        else:
            self.clock.start()


def amplify(color, amount):
    """Turn a colour up: more saturated and a little brighter."""
    h, s, v, a = QColor(color).getHsvF()
    return QColor.fromHsvF(max(h, 0), min(1, s * (1 + 0.6 * amount)), min(1, v * (1 + 0.1 * amount)), a)


def soften(color, amount):
    """Turn a colour down: less saturated, lower in contrast and presence."""
    h, s, v, a = QColor(color).getHsvF()
    return QColor.fromHsvF(max(h, 0), s * (1 - 0.75 * amount), v * (1 - 0.16 * amount), a * (1 - 0.3 * amount))


def weighted(font, amount, chosen=False):
    font = QFont(font)
    font.setWeight(QFont.Weight(round(700 + 100 * amount if chosen else 400 + 310 * amount)))
    font.setLetterSpacing(QFont.AbsoluteSpacing, 0.138 * amount)
    return font
