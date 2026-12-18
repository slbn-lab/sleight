"""One native window for the desktop and the marked trial."""

import json
from html import escape
from math import atan2, cos, hypot, pi, sin
from functools import partial
from pathlib import Path
from PySide6.QtCore import QVariantAnimation, Qt, QUrl, QTimer, QEvent, QPoint, QPointF
from PySide6.QtGui import QColor, QPainter, QPolygonF, QFontDatabase, QFont, QFontMetrics, QDesktopServices
from PySide6.QtGui import QBitmap, QGuiApplication, QImage, QRegion, QTransform
from PySide6.QtWidgets import (
    QWidget,
    QMainWindow,
    QLabel,
    QPushButton,
    QHBoxLayout,
    QVBoxLayout,
    QLineEdit,
    QScrollArea,
    QFileDialog,
    QInputDialog,
    QSizePolicy,
)
from ..values import BY_ID, restore, Value
from .stage import Stage, tint
from .amplify import Rise, amplify, soften, weighted
from .focus import Focus
from .pencil import retrace
from .sheet import Desk, Sheet, POCKETS, LIBRARY, SCENES
from PySide6.QtGui import QPen, QShortcut, QKeySequence
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtSvg import QSvgRenderer
from .inks import PALETTES

# Pages of words. The map is not their evidence, so it steps back behind them.
HUSHED = ("guide", "source", "live input", "report", "problem", "keep", "rename", "remove", "replace")
SCALES = json.loads(Path(__file__).with_name("listening.json").read_text())


def button(title, fn, kind=QPushButton):
    b = kind(title) if kind is QPushButton else kind()
    b.setObjectName(title)
    b.clicked.connect(lambda: fn())
    b.setCursor(Qt.PointingHandCursor)
    return b


class Choice(QPushButton):
    """A menu row. Contact turns it up, and the rows around the focus stay nearer than the rest."""

    def __init__(self, title, host):
        super().__init__(title)
        self.host = host
        self.rise = Rise(self, host)
        # Presence arrives outward from the current choice as a menu opens.
        self.presence = Rise(self, host, 135)
        self.glow = 1.0

    def event(self, e):
        if e.type() in (QEvent.Enter, QEvent.FocusIn, QEvent.Leave, QEvent.FocusOut):
            self.rise.to(e.type() in (QEvent.Enter, QEvent.FocusIn) or self.underMouse() or self.hasFocus())
        return super().event(e)

    def paintEvent(self, event):
        bg, text, quiet, bright, dark, mid, accent = self.host.stage.inks
        chosen = bool(self.property("chosen"))
        e = self.rise.amount
        if not self.isEnabled():
            ink = QColor(mid)
        elif self.isDown():
            ink = amplify(accent, 1)
        else:
            ink = amplify(tint(accent if chosen else quiet, accent if chosen else bright, e), e)
            # Behind the focus the other choices are turned down, never hidden.
            away = (1 - e) * max((1 - self.glow) / 0.36, 1 - self.presence.amount)
            # The current choice keeps most of its colour so selection stays plain.
            ink = soften(ink, away * (0.3 if chosen else 1))
        p = QPainter(self)
        paired = bool(self.property("paired"))
        font = weighted(self.font(), e, chosen)
        if paired:
            font.setPixelSize(14)
        p.setFont(font)
        p.setPen(ink)
        inset = 0 if paired else 9
        area = self.rect().adjusted(inset, 0, -inset, 0)
        words = p.fontMetrics().elidedText(self.text().replace("&&", "&"), Qt.ElideRight, area.width())
        p.drawText(area, Qt.AlignVCenter | (Qt.AlignHCenter if paired else Qt.AlignLeft), words)
        p.end()


class GuideMark(QPushButton):
    """The help glyph. Its right angle swings from the foot to the head as the guide opens."""

    CLOSED = ((0, 15), (0, 0), (17, 15))
    OPEN = ((0, 0), (17, 0), (0, 15))

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.turn = Rise(self, host, 225)

    def outline(self, t):
        # Carry each corner round the middle of the diagonal, so both
        # ends match the drawn glyph exactly and no frame between collapses.
        points = []
        for (x, y), (u, v) in zip(self.CLOSED, self.OPEN):
            a, b = atan2(y - 7.5, x - 8.5), atan2(v - 7.5, u - 8.5)
            b += 2 * pi * round((a + pi / 2 - b) / (2 * pi))
            angle = a + (b - a) * t
            radius = hypot(x - 8.5, y - 7.5) * (1 - t) + hypot(u - 8.5, v - 7.5) * t
            points.append(QPointF(radius * cos(angle), radius * sin(angle)))
        return QPolygonF(points)

    def paintEvent(self, event):
        inks = self.host.stage.inks
        t = self.turn.amount
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.scale(0.8, 0.8)
        p.setPen(Qt.NoPen)
        lit = self.underMouse() or self.hasFocus()
        p.setBrush(amplify(tint(inks[3] if lit else inks[2], inks[6], t), t))
        p.drawPolygon(self.outline(t))
        p.end()


class CloseMark(QPushButton):
    """Two strips laid across each other. With no frame, this is the way out."""

    def __init__(self, host):
        super().__init__()
        self.host = host

    def paintEvent(self, event):
        inks = self.host.stage.inks
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(inks[6] if self.isDown() else inks[3] if self.underMouse() or self.hasFocus() else inks[2]))
        for turn in (45, -45):
            p.save()
            p.rotate(turn)
            p.drawPolygon(QPolygonF([QPointF(-8.4, -1.5), QPointF(7.4, -1.5), QPointF(8.4, 1.5), QPointF(-7.4, 1.5)]))
            p.restore()
        p.end()


class SaveMark(QPushButton):
    """Three equal squares join only when the controller confirms this mix."""

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setObjectName("save audio")
        self.setCursor(Qt.PointingHandCursor)
        self.amount = 0.0
        self.saved = None
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(240)
        self.motion.valueChanged.connect(self.advance)

    def advance(self, t):
        self.amount = t
        self.update()

    def settle(self, saved, reduced):
        if saved == self.saved:
            return
        self.motion.stop()
        self.saved = saved
        if reduced or not saved:
            self.advance(float(saved))
        else:
            self.motion.setStartValue(self.amount)
            self.motion.setEndValue(1.0)
            self.motion.start()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.width() / 2 - 12, self.height() / 2 - 12)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.host.stage.inks[6 if self.underMouse() or self.hasFocus() else 3]))
        for i, points in enumerate(
            [
                [(1, 12), (4.2, 8.8), (9.3, 14), (9.3, 20.5)],
                [(9.3, 14), (15.15, 8.5), (16.15, 12.75), (9.3, 20.5)],
                [(15.15, 8.5), (21, 3), (23, 5), (16.15, 12.75)],
            ]
        ):
            fraction = max(0, min(1, self.amount * 1.6 - 0.3 * i))
            x = 1 + 8 * i
            square = [(x, 9), (x + 6, 9), (x + 6, 15), (x, 15)]
            p.drawPolygon(
                QPolygonF([QPointF(*a) * (1 - fraction) + QPointF(*b) * fraction for a, b in zip(square, points)])
            )
        p.end()


class Reading(QWidget):
    def __init__(self, host, v, quick=False):
        self.quick = quick
        super().__init__()
        self.host = host
        self.v = v
        self.c = host.c
        self.setObjectName(v.id)
        self.setAccessibleName(v.label)
        self.setFixedHeight(47 if not quick else 29)
        self.setFocusPolicy(Qt.StrongFocus)
        self.start = None
        self.rise = Rise(self, host)
        self.direct = False
        self.edit = QLineEdit(self)
        self.edit.setAccessibleName(v.label)
        self.edit.setAlignment(Qt.AlignRight)
        self.edit.hide()
        self.edit.returnPressed.connect(self.commit)
        self.edit.installEventFilter(self)
        self.setToolTip(f"{v.label}   {v.low:g} – {v.high:g} {v.unit}")

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Wheel:
            n = self.v.parse(self.edit.text())
            if n is not None:
                self.edit.setText(self.v.text(self.v.clamp(n + self.v.step * e.angleDelta().y() / 120)))
            return True
        if e.type() == QEvent.FocusOut:
            self.edit.hide()
        if e.type() == QEvent.KeyPress:
            if e.key() == Qt.Key_Escape:
                self.edit.hide()
                self.setFocus()
                return True
            if e.key() in (Qt.Key_Up, Qt.Key_Down):
                n = self.v.parse(self.edit.text())
                if n is not None:
                    self.edit.setText(self.v.text(self.v.clamp(n + self.v.step * (1 if e.key() == Qt.Key_Up else -1))))
                return True
        return False

    def commit(self):
        n = self.v.parse(self.edit.text())
        if n is None or not self.v.low <= n <= self.v.high:
            self.edit.selectAll()
            return
        self.edit.hide()
        self.v.set(self.c, n)
        self.setFocus()

    def begin(self):
        field_width = min(102, round(self.width() * 0.43)) if not self.quick else self.width()
        self.edit.setGeometry(self.width() - field_width, 0, field_width, 30)
        self.edit.setText(self.v.text(self.v.get(self.c)))
        self.edit.show()
        self.edit.selectAll()
        self.edit.setFocus()

    def paintEvent(self, event):
        v = self.v
        bg, text, quiet, bright, dark, mid, accent = self.host.stage.inks
        hot = self.host.stage.hot == v.id
        n = v.get(self.c)
        self.painted = (hot, n)
        # The row under the hand is turned up in the accent, the rows it is
        # linked to in plain light, and the remaining rows are turned down.
        e = self.rise.amount
        away = self.host.hush.amount * (1 - e)
        text, bright, mid = (soften(ink, away) for ink in (text, bright, mid))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hue = amplify(tint(bright, accent if self.direct else text, e), e)
        if self.quick:
            if self.edit.isVisible():
                p.end()
                return
            p.setFont(weighted(self.font(), e))
            p.setPen(hue)
            p.drawText(
                self.rect(),
                Qt.AlignCenter,
                {"room-size": "size", "final-width": "width", "pan": "pan"}[v.id] + "  " + v.text(n),
            )
            p.end()
            return
        font = QFont(self.font())
        font.setPixelSize(14 if self.width() < 200 else 16)
        p.setFont(font)
        label = "room blend" if v.id == "room" else v.label
        available = self.width() - p.fontMetrics().horizontalAdvance(v.text(n)) - 18
        # Fit the name at its heaviest so it never changes while it brightens.
        heavy = QFontMetrics(weighted(font, 1))
        if heavy.horizontalAdvance(label) > available:
            label = {
                "widening order": "order",
                "source spread": "spread",
                "wall softness": "softness",
                "final width": "width",
                "room blend": "blend",
            }.get(label, label)
        p.setFont(weighted(font, e))
        p.setPen(amplify(tint(text, accent if self.direct else bright, e), e))
        p.drawText(6, 20, p.fontMetrics().elidedText(label, Qt.ElideRight, available))
        p.setFont(font)
        if not self.edit.isVisible():
            p.setPen(hue)
            p.drawText(0, 0, self.width() - 6, 29, Qt.AlignRight | Qt.AlignVCenter, v.text(n))
        x = self.thumb()
        p.setPen(QPen(QColor(mid), 0.85))
        p.drawLine(9, 35, self.width() - 9, 35)
        p.setPen(QPen(hue, 1.18 + 1.22 * e))
        p.drawLine(QPointF(9, 35), QPointF(x, 35))
        if self.host.stage.look["finish"] == "retraced":
            retrace(p, [QPointF(9, 35), QPointF(self.width() - 9, 35)], hue, 110, 0.68, False)
            p.setPen(QPen(hue, 1.18))
        if not hot:
            r = 3 + 0.8 * e
            p.setBrush(hue if e > 0.5 else Qt.NoBrush)
            p.drawPolygon(QPolygonF([QPointF(x + i * r, 35 + j * r) for i, j in ((0, -1), (1, 0), (0, 1), (-1, 0))]))
        p.end()

    def thumb(self):
        return 9 + (self.width() - 18) * (self.v.get(self.c) - self.v.low) / (self.v.high - self.v.low)

    def focusInEvent(self, e):
        self.host.stage.hover(self.v.id, False)

    def enterEvent(self, e):
        self.host.stage.hover(self.v.id, False)

    def leaveEvent(self, e):
        if self.start is None and self.host.stage.hot == self.v.id:
            if self.host.stage.reduced:
                self.host.stage.hover("")
            else:
                self.host.stage.leave_row.start(48)

    def mousePressEvent(self, e):
        if self.start is not None:
            self.host.cancel()
            return
        if e.button() not in (Qt.LeftButton, Qt.RightButton):
            return
        self.setFocus()
        if self.v.id in ("start", "loop"):
            return self.begin()
        pt = e.position()
        self.label_press = self.quick or pt.y() < 27
        self.number_press = not self.quick and pt.x() > self.width() - min(85, self.width() * 0.44)
        self.fine = e.button() == Qt.RightButton
        self.start = self.last = pt
        self.raw = self.v.get(self.c)
        self.axis = None
        self.calibrated = self.host.stage.span >= 24
        self.track = not self.label_press and not self.fine
        self.seek = self.track and abs(pt.x() - self.thumb()) > 7 and not e.modifiers() & Qt.ShiftModifier
        self.c.gesture(True)
        self.host.stage.hover(self.v.id, False)
        self.host.focusRay.aim()
        # A direct track click seeks immediately. A calibrated pull needs
        # the original reading, so distinguish click from pull on release.
        if self.track and not self.calibrated:
            self.axis = "x"
            if self.seek:
                self.seek_to(pt.x())

    def seek_to(self, x):
        self.write_drag(self.v.low + (x - 9) * (self.v.high - self.v.low) / (self.width() - 18))

    def write_drag(self, number):
        v = self.v
        # Keep the offset while the pointer is past a track endpoint.
        # Relative scrubbing instead reverses immediately at either limit.
        self.raw = number if self.track and not self.calibrated else max(v.low, min(v.high, number))
        value = v.clamp(round(self.raw / v.step) * v.step)
        if abs(value - v.get(self.c)) > 1e-8:
            v.set(self.c, value)

    def mouseMoveEvent(self, e):
        if self.start is None:
            return
        pt = e.position()
        if not self.axis:
            delta = pt - self.start
            if max(abs(delta.x()), abs(delta.y())) < 4:
                return
            self.axis = "x" if abs(delta.x()) >= abs(delta.y()) else "y"
        # Integrate only the new motion. Changing precision mid-stroke
        # must not rescale the part of the drag already heard.
        delta = pt - self.last
        self.last = pt
        pixels = delta.x() if self.axis == "x" else -delta.y()
        if not pixels:
            return
        span = self.host.stage.span if self.calibrated else self.width() - (18 if self.track else 0)
        gain = (self.v.high - self.v.low) / span
        if self.fine:
            gain *= 0.25
        if e.modifiers() & Qt.ShiftModifier:
            gain = min(self.v.step / 5, gain * 0.2)
        self.write_drag(self.raw + pixels * gain)

    def mouseReleaseEvent(self, e):
        if self.start is None:
            return
        if not self.axis and self.seek:
            self.seek_to(self.start.x())
        self.start = None
        self.c.gesture(False)
        self.host.focusRay.aim()
        self.host.focusRay.refresh_marks()
        if not self.underMouse():
            self.host.stage.hover("")
        if self.label_press and not self.axis:
            if self.quick:
                self.host.go({"room-size": "room", "pan": "mix", "final-width": "image"}[self.v.id])
            elif self.number_press:
                self.begin()
            elif self.fine:
                restore(self.c, self.v)
            else:
                self.host.subject = self.v
                self.host.go("meaning")

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Return, Qt.Key_Enter):
            self.begin()
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            self.v.nudge(self.c, 1 if k in (Qt.Key_Up, Qt.Key_Right) else -1)
        elif k == Qt.Key_Home:
            restore(self.c, self.v)
        else:
            super().keyPressEvent(e)

    def wheelEvent(self, e):
        pane = next((p for p in self.host.panes if p.isAncestorOf(self)), None)
        if not pane or not pane.verticalScrollBar().maximum() or self.hasFocus() or e.modifiers() & Qt.ShiftModifier:
            self.v.nudge(self.c, e.angleDelta().y() / 120)
        else:
            e.ignore()


class Window(QMainWindow):
    def __init__(self, c, revision=""):
        super().__init__()
        self.c = c
        self.setWindowTitle("sleight")
        # No frame and no ground. Only the folded paper stands on the desktop.
        self.setWindowFlag(Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        for file in (Path(__file__).parents[1] / "fonts").glob("*.ttf"):
            QFontDatabase.addApplicationFont(str(file))
        self.setFont(QFont("Radio Canada", 12))
        self.setMinimumSize(540, 480)
        self.resize(1180, 780)
        self.setAcceptDrops(True)
        # The system takes pointer input only where paper is. While paper
        # moves it has the whole window, and the outline is cut again at rest.
        # Windows and the Mac already pass a click through clear pixels.
        self.shaped = QGuiApplication.platformName() in ("wayland", "xcb")
        self.tight = False
        self.seen = None
        self.stretch = None
        self.rest = QTimer(self)
        self.rest.setSingleShot(True)
        self.rest.setInterval(180)
        self.rest.timeout.connect(self.settle)
        self.current = QTimer(self)
        self.current.setInterval(50)
        self.current.timeout.connect(self.flow)
        self.stage = Stage(c)
        self.stage.reduced = c.settings.value("reduced", False, bool)
        self.page = "folded"
        self.history = []
        self.device = ""
        self.timing = None
        self.rows = []
        self.buttons = {}
        self.quick = {}
        self.topRows = []
        self.draft = ""
        self.target = ""
        self.menuTarget = None
        self.before = "image"
        self.foldStart = None
        self.compact = False
        self.reading = "final-width"
        self.hush = Rise(self, self, 150, self.hushed)
        self.sourceTitle = ""
        root = Desk(self)
        root.setObjectName("desk")
        self.setCentralWidget(root)

        def add(strip, title, fn, kind=QPushButton):
            b = button(title, fn, kind)
            self.buttons[title] = b
            b.setParent(strip if strip is not None else self.sheet)
            return b

        self.source = add(root.source, "source", lambda: self.go("source"))
        self.source.setProperty("trackTitle", True)
        self.source.setProperty("shelf", True)
        add(root.nav, "fold", self.fold)
        add(root.nav, "view", lambda: self.go("view"))
        add(root.nav, "all", lambda: self.go("all"))
        for key in ("fold", "view", "all"):
            self.buttons[key].setProperty("shelf", True)
        guide = add(root.tools[0], "guide", lambda: self.go("guide"), partial(GuideMark, self))
        guide.setAccessibleName("guide")
        guide.setToolTip("gesture guide")
        self.lamp = add(root.tools[1], "controls", self.toggle)
        self.lamp.setText("")
        self.lamp.setAccessibleName("controls")
        self.lamp.setToolTip("show or hide readings")
        setup = add(root.tools[2], "setup", lambda: self.go("setup"))
        setup.setText("")
        setup.setAccessibleName("setup")
        setup.setToolTip("setup")
        leave = add(root.tools[3], "close", self.close, partial(CloseMark, self))
        leave.setAccessibleName("close")
        leave.setToolTip("close sleight")
        for b in (guide, self.lamp, setup, leave):
            b.setProperty("shelf", True)
        for keys in (QKeySequence.Quit, QKeySequence.Close):
            QShortcut(QKeySequence(keys), self, self.close)
        self.sheet = Sheet(self)
        self.sheet.setParent(root)
        self.sheet.lower()
        QShortcut(QKeySequence("Alt+Left"), self, self.retreat)
        self.stage.setParent(self.sheet)
        self.stage.pull.connect(self.pull)
        self.stage.moved.connect(self.arrange)
        self.stage.reshaped.connect(self.loosen)
        for title, key in zip(POCKETS, ("room-size", "pan", "pin", "final-width")):
            b = add(None, title, partial(self.go, title))
            b.installEventFilter(self)
            b.setProperty("pocket", True)
            b.setToolTip("open " + title)
            if key == "pin":
                q = button("recall 1", partial(c.recall, 1))
                q.setToolTip("recall pin 1")
            else:
                q = Reading(self, BY_ID[key], True)
            q.setParent(self.sheet)
            self.quick[title] = q
        self.panes = []
        for _ in range(2):
            scroll = QScrollArea(self.sheet)
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.panes.append(scroll)
        self.scroll = self.panes[0]
        self.shelf = [add(None, title, partial(self.go, title)) for title in LIBRARY]
        self.buttons["manage"].setText("saved")
        self.audition = ""
        self.cueReading = None
        self.scenes = [
            add(None, name, partial(c.compareScene, index))
            for index, name in enumerate(("stereo", "3D", "3D + breadth"))
        ]
        self.revert = add(None, "my mix", partial(c.compareScene, -1))
        self.revert.setToolTip("return to my mix")
        for b in [*self.shelf, *self.scenes, self.revert]:
            b.setProperty("shelf", True)
            b.setProperty("choice", True)
            b.installEventFilter(self)
        add(root.time, "play", self.play)
        for key in ("start", "loop"):
            add(root.time, key, lambda: self.go("source"))
        add(root.time, "record", c.record)
        add(root.time, "report", lambda: self.go("report"))
        self.note = QLabel(root.status)
        self.note.setTextFormat(Qt.PlainText)
        self.note.setAlignment(Qt.AlignCenter)
        mono = add(root.listen, "mono", lambda: None)
        mono.pressed.connect(lambda: c.setMono(True))
        mono.released.connect(lambda: c.setMono(False))
        mono.installEventFilter(self)
        add(root.listen, "original", c.original)
        save = SaveMark(self)
        save.setParent(root.listen)
        save.clicked.connect(lambda: self.file("audio"))
        self.buttons["save audio"] = save
        if c.trial:
            label = "trial · " + (revision[:7] or "local")
            self.setWindowTitle("sleight " + label)
            stamp = QLabel(label)
            stamp.setToolTip(revision)
            stamp.setObjectName("trialRevision")
            self.statusBar().addWidget(stamp)
            self.statusBar().setSizeGripEnabled(False)
        self.focusRay = Focus(self)
        for pane in self.panes:
            pane.verticalScrollBar().valueChanged.connect(self.focusRay.aim)
        self.theme(c.settings.value("colourway", "black cherry"))
        self.stage.pointAt.connect(self.repaint_rows)
        self.stage.heard.connect(root.hear)
        c.mixChanged.connect(self.sheet.follow_mix)
        c.changed.connect(self.refresh)
        c.timingChanged.connect(self.status)
        c.mixChanged.connect(self.repaint_rows)
        self.populate()
        self.refresh()

    def eventFilter(self, obj, e):
        if obj.property("choice"):
            if e.type() in (QEvent.Enter, QEvent.FocusIn):
                self.stage.hover("")
                self.menuTarget = obj
                self.focusRay.aim()
            elif e.type() in (QEvent.Leave, QEvent.FocusOut, QEvent.Hide) and self.menuTarget is obj:
                self.menuTarget = None
                self.focusRay.aim()
        if e.type() in (QEvent.Enter, QEvent.FocusIn) and obj.property("cue") and self.page in ("effects", "artists"):
            self.cueTitle.setText(obj.text())
            self.cueBody.setText(obj.toolTip())
            if self.cueReading is not None:
                self.cueReading.setVisible(obj.text() == self.audition)
        if obj == self.buttons.get("mono") and e.type() == QEvent.MouseButtonPress and e.button() == Qt.RightButton:
            self.c.latchMono(not self.c.monoLatched)
            return True
        if obj.property("pocket") and self.page == "folded":
            if e.type() == QEvent.MouseButtonPress:
                self.foldStart = e.globalPosition()
            elif e.type() == QEvent.MouseMove and self.foldStart is not None:
                delta = e.globalPosition() - self.foldStart
                self.pull(
                    self.stage.pull_fraction(delta)
                    if obj is self.buttons["room"]
                    else min(1, delta.manhattanLength() / 185),
                    False,
                )
            elif e.type() == QEvent.MouseButtonRelease and self.foldStart is not None:
                self.foldStart = None
                if self.stage.opening > 0.03:
                    obj.setDown(False)
                    self.pull(
                        self.stage.room_release(self.stage.opening)
                        if obj is self.buttons["room"]
                        else self.stage.opening,
                        True,
                    )
                    return True
        return super().eventFilter(obj, e)

    def loosen(self):
        """Paper is about to move. Give it the whole window until it rests."""
        if not self.shaped or not self.isVisible():
            return
        if self.tight:
            self.tight = False
            self.windowHandle().setMask(QRegion())
            self.update()
        self.rest.start()

    def silhouette(self, grain=4, margin=2):
        """Where anything is drawn, a little wider than drawn, as a region of the window."""
        image = QImage(
            -(-self.width() // grain), -(-self.height() // grain), QImage.Format_ARGB32_Premultiplied
        )
        image.fill(Qt.transparent)
        p = QPainter(image)
        p.scale(1 / grain, 1 / grain)
        self.render(p, QPoint(), QRegion(), QWidget.DrawChildren)
        p.end()
        region = QRegion(QBitmap.fromImage(image.createAlphaMask()))
        for dx, dy in ((margin, 0), (0, margin)):
            region |= region.translated(dx, dy) | region.translated(-dx, -dy)
        return QTransform.fromScale(grain, grain).map(region)

    def settle(self):
        if not self.isVisible() or self.windowHandle() is None:
            return
        region = self.silhouette()
        if region != self.seen or region.isEmpty():
            # Still moving. Look again once it has stopped.
            self.seen = region
            self.rest.start()
            return
        self.tight = True
        self.windowHandle().setMask(region)
        # Wayland takes a new input region with the next frame, so send one.
        self.update()

    def tide(self):
        """Run the dot world only while its dots show and motion is welcome."""
        look = self.stage.look
        flowing = (
            look["finish"] == "screenprint"
            and look["dots"] == "drifting"
            and not self.stage.reduced
            and self.isVisible()
            and not self.isMinimized()
        )
        if flowing != self.current.isActive():
            self.current.start() if flowing else self.current.stop()

    def flow(self):
        # A retiring leaf shows the dots as they were when it began to turn,
        # so the world waits for it and no crease splits the pattern.
        if self.sheet.turnover.printing is not None:
            return
        self.stage.drift += QPointF(0.44, 0.25)
        self.centralWidget().update()

    def showEvent(self, e):
        super().showEvent(e)
        self.loosen()
        self.tide()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.tide()

    def moveEvent(self, e):
        super().moveEvent(e)
        # The dots keep their place on the screen while the paper is carried.
        if self.stage.look["finish"] == "screenprint":
            self.centralWidget().update()

    def mousePressEvent(self, e):
        """Bare paper carries the window: left to move, right to resize from the nearer corner."""
        handle = self.windowHandle()
        if handle is None or e.button() not in (Qt.LeftButton, Qt.RightButton):
            return super().mousePressEvent(e)
        if e.button() == Qt.LeftButton:
            handle.startSystemMove()
            return
        at = e.position()
        left, top = at.x() < self.width() / 2, at.y() < self.height() / 2
        edges = (Qt.LeftEdge if left else Qt.RightEdge) | (Qt.TopEdge if top else Qt.BottomEdge)
        # X11 window managers take a resize from the left button only and the
        # Mac offers none, so there the window follows the right button itself.
        # The press may have come up from the map, which would keep the drag.
        if QGuiApplication.platformName() == "xcb" or not handle.startSystemResize(edges):
            self.stretch = (e.globalPosition(), self.geometry(), left, top)
            self.grabMouse()

    def mouseMoveEvent(self, e):
        if self.stretch is None:
            return super().mouseMoveEvent(e)
        start, frame, left, top = self.stretch
        d = (e.globalPosition() - start).toPoint()
        low, high = self.minimumSize(), self.maximumSize()
        w = max(low.width(), min(high.width(), frame.width() + (-d.x() if left else d.x())))
        h = max(low.height(), min(high.height(), frame.height() + (-d.y() if top else d.y())))
        # The corner opposite the hand stays where it was.
        self.setGeometry(
            frame.right() + 1 - w if left else frame.x(), frame.bottom() + 1 - h if top else frame.y(), w, h
        )

    def mouseReleaseEvent(self, e):
        if self.stretch is None:
            return super().mouseReleaseEvent(e)
        self.unstretch()

    def unstretch(self):
        if self.stretch is not None:
            self.stretch = None
            self.releaseMouse()

    def pull(self, k, release):
        self.sheet.travel.stop()
        if release:
            self.go("map" if k > 0.36 else "folded")
        elif not self.stage.reduced:
            self.sheet.position(QPointF(k, 0))

    def fold(self):
        if self.history:
            self.back()
        else:
            self.go(
                "map" if self.page == "folded" or (self.compact and self.page not in ("map", "alone")) else "folded"
            )

    def toggle(self):
        if self.page in ("alone", "map", "folded"):
            self.go(self.before)
        else:
            self.before = self.page if self.page in ("image", "room", "mix", "all") else "image"
            self.go("alone")

    def arrange(self):
        self.buttons["view"].setText(
            dict(zip([(0, 90), (-24, 52), (0, 12), (90, 6)], ("top", "angled", "front", "side"))).get(
                (self.stage.yaw, self.stage.pitch), "free"
            )
        )
        self.sheet.arrange()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not hasattr(self, "focusRay"):
            return
        self.focusRay.setGeometry(self.rect())
        narrow = self.width() < 900
        deep = self.height() >= 660
        if narrow != self.compact or (
            deep != (len(self.topRows) > 2) and self.page == "all" and self.c.wallCount == 12
        ):
            self.compact = narrow
            self.populate()
        self.status()
        QTimer.singleShot(0, self.arrange)

    def theme(self, name):
        self.palette_name = name if name in PALETTES else "seasalt"
        self.stage.inks = PALETTES[self.palette_name]
        bg, text, quiet, bright, dark, mid, accent = self.stage.inks
        self.setStyleSheet(f"""QWidget {{background:transparent;color:{text};border:0;font-family:"Radio Canada";font-size:16px}}
        QDialog,QLineEdit,QLabel#trialRevision {{background:{bg}}}
        QLabel#trialRevision {{padding:2px 9px;color:{quiet};font-size:13px}}
        QPushButton[pocket="true"] {{text-align:center;font-size:18px;padding:0;color:{text}}}
        QPushButton[trackTitle="true"] {{color:#a4e1dc;font-size:18px}}
        QLineEdit {{padding:3px}}
        QPushButton {{text-align:left;padding:6px 9px;color:{quiet}}}
        QPushButton:disabled {{color:{mid}}}
        QPushButton[chosen="true"],QLabel#heading {{color:{accent};font-weight:600}}
        QPushButton:hover,QPushButton:focus {{color:{bright}}}
        QLineEdit {{color:{accent};selection-background-color:{mid}}}
        QLabel#heading {{padding:6px;font-size:18px}}
        QPushButton[paired="true"] {{padding:6px 0;font-size:14px;text-align:center}}
        QPushButton[shelf="true"] {{text-align:center;padding:0}}
        QPushButton[wing="true"] {{color:{accent};font-weight:600}}
        QPushButton[wing="true"]:hover {{color:{text}}}
        QPushButton:pressed {{color:{accent}}}
        QPushButton[wing="true"]:pressed {{color:{bright}}}""")
        pix = QPixmap(26, 26)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        QSvgRenderer(
            Path(__file__).with_name("settings.svg").read_bytes().replace(b"currentColor", accent.encode())
        ).render(painter)
        painter.end()
        self.buttons["setup"].setIcon(QIcon(pix))
        self.centralWidget().update()
        self.sheet.update()
        self.stage.update()
        self.loosen()

    def hushed(self):
        for row in [*self.rows, *self.quick.values()]:
            if isinstance(row, Reading) and row.isVisible():
                row.update()

    def linked(self):
        """The rows one contact on the paper reaches, nearest first."""
        hot = self.stage.hot
        if not self.stage.field or self.c.gesturing:
            return (hot,)
        if hot in ("azimuth", "pan"):
            return (hot, "elevation", "distance")
        if hot in ("room-size", "softness") or hot.startswith("wall-"):
            return (hot, "reflections", "room")
        return (hot,)

    def repaint_rows(self, *_):
        group = self.linked()
        for row in [*self.rows, *self.quick.values()]:
            if isinstance(row, Reading):
                if row.v.id in group:
                    row.direct = row.v.id == group[0]
                row.rise.to(row.v.id in group, group.index(row.v.id) if row.v.id in group else 0)
            if isinstance(row, Reading) and row.isVisible():
                if getattr(row, "painted", None) != (self.stage.hot == row.v.id, row.v.get(self.c)):
                    row.update()
        self.hush.to(any(row.v.id in group for row in self.rows if isinstance(row, Reading) and row.isVisible()))
        for i, option in getattr(self, "materials", ()):
            n = self.c.boundaries[6 + i] * 4
            title = (
                (self.c.faces[i] + "   ·   " if self.c.wallCount == 12 else "")
                + ("≈ " if abs(n - round(n)) > 0.001 else "")
                + self.c.materials[round(n)]
            )
            option.setText(title)
            option.setToolTip(title)
        self.focusRay.aim()
        self.status()

    def status(self):
        c = self.c
        if self.timing is not None:
            self.timing.setText(c.liveTiming)

        def elide(w, s, margin):
            w.setText(w.fontMetrics().elidedText(s, Qt.ElideMiddle, max(30, w.width() - margin)))
            w.setToolTip(s)

        key = self.stage.hot
        if key in BY_ID:
            self.reading = key
        # The status tab always holds a reading. Messages and live timing
        # take it over, then it returns to the control touched last.
        v = BY_ID[self.reading]
        note = v.label + "   " + v.text(v.get(c))
        if not (key in BY_ID and not any(row.v.id == key and row.isVisible() for row in self.rows)):
            note = (c.liveTimingSummary if c.liveOn and c.liveTimingSummary else c.note) or note
        title = (c.live_source if c.liveOn else c.sourceName).replace("&", "&&") or "source   +"
        # The source strip is cut to its words, so settle the paper first.
        if title != self.sourceTitle:
            self.sourceTitle = title
            self.centralWidget().place()
        self.note.setToolTip(note)
        name, gap, value = note.rpartition("   ")
        if gap and self.note.fontMetrics().horizontalAdvance(note) + 36 <= self.note.width():
            # No drawn tab. The name stays quiet and its value carries the weight.
            quiet, bright = self.stage.inks[2], self.stage.inks[3]
            self.note.setTextFormat(Qt.RichText)
            self.note.setText(
                f'<span style="color:{quiet};letter-spacing:0.4px">{escape(name)}</span>'
                f'&nbsp;&nbsp;<span style="color:{bright};font-weight:600">{escape(value)}</span>'
            )
        else:
            self.note.setTextFormat(Qt.PlainText)
            elide(self.note, note, 2)
        elide(self.source, title, 24)

    def refresh(self):
        c = self.c
        self.status()
        for i, scene in enumerate(self.scenes):
            self.choose(scene, c.comparisonIndex == i)
        self.revert.setVisible(c.comparisonActive and self.page in ("all", *LIBRARY))
        self.buttons["play"].setText("stop live" if c.liveOn else "Ⅱ" if c.playing else "▶")
        self.buttons["play"].setAccessibleName("stop live" if c.liveOn else "pause" if c.playing else "play")
        self.buttons["start"].setText(f"start  {c.start} s")
        self.buttons["loop"].setText("loop  " + ("all" if c.wholeSong else f"{c.length} s"))
        for key in ("start", "loop"):
            self.buttons[key].setVisible(not c.liveOn and bool(c.source))
        self.buttons["report"].setVisible(c.liveOn)
        self.buttons["play"].setEnabled(c.canPlay or c.liveOn)
        self.buttons["save audio"].setVisible(c.canPlay)
        self.buttons["save audio"].setEnabled(c.canSave)
        self.buttons["save audio"].settle(c.audioSaved, self.stage.reduced)
        self.buttons["save audio"].setAccessibleName("save audio")
        self.buttons["save audio"].setToolTip("save audio")
        self.buttons["record"].setVisible(c.liveOn)
        self.buttons["record"].setText(c.recordLabel)
        self.buttons["record"].setEnabled(c.canRecord)
        for key, state in [("mono", c.mono), ("original", c.bypassed)]:
            self.choose(self.buttons[key], state)
        self.centralWidget().place()
        if c.problem and self.page != "problem":
            QTimer.singleShot(0, self.open_problem)
        if not c.gesturing and self.signature() != self.last:
            QTimer.singleShot(0, self.refresh_page)

    def refresh_page(self):
        if self.signature() != self.last and not self.c.gesturing:
            self.populate()

    def open_problem(self):
        if self.c.problem and self.page != "problem":
            self.go("problem")

    def signature(self):
        c = self.c
        return (
            self.page,
            c.wallCount,
            c.microRoom,
            c.scaledRoom,
            c.liveOn,
            self.audition if self.page in ("artists", "effects") else None,
            c.head,
            c.wideningOn,
            c.placementOn,
            c.reflectionsOn,
            tuple(c.namedPresets),
            c.nativeFilter,
            c.matchedLevel,
            c.problem,
            c.recordedFile,
            c.liveReport if self.page == "report" else None,
            c.classic,
            c.binaural,
            c.unifiedView,
        )

    def choose(self, b, state):
        if b.property("chosen") != state:
            b.setProperty("chosen", state)
            b.style().unpolish(b)
            b.style().polish(b)

    def go(self, name):
        if self.page == "problem" and self.c.problem:
            return
        if name == "report":
            self.c.refreshReport()
        if self.c.gesturing or self.stage.drag or self.foldStart is not None:
            self.cancel()
        # The pocket and “all” expose the very same lower fold. Switching
        # between library sections replaces the section, never its caller.
        pocket = name == "presets"
        if pocket:
            if self.page == "all":
                return self.back()
            name = "all"
        if name == "all" and self.history and self.history[-1][0] == "all":
            return self.back()
        if name == self.page and self.history:
            return self.back()
        from_all = self.page == "all" and name in POCKETS
        if name in ("map", "folded", "alone", "image", "room", "mix", "all") and not (from_all or pocket):
            if name == "folded":
                self.stage.view(0, 90)
                self.buttons["view"].setText("top")
            self.history.clear()
            if name == self.page and name in ("image", "room", "mix", "all"):
                name = "map"
        elif name != self.page and not (self.page in LIBRARY and name in LIBRARY):
            caller = self.focusWidget()
            self.history.append(
                (
                    self.page,
                    [pane.verticalScrollBar().value() for pane in self.panes],
                    caller.objectName() if caller else "",
                )
            )
        self.stage.hover("")
        self.sheet.leave(name)
        self.page = name
        self.populate(True)

    def back(self):
        if self.page == "problem":
            self.c.dismiss()
        self.sheet.leave(self.history[-1][0] if self.history else "map", returning=True)
        self.page, positions, caller = self.history.pop() if self.history else ("map", [0, 0], "")
        self.stage.hover("")
        self.populate(True)
        target = self.buttons.get(caller)
        if not target or not target.isVisible():
            target = next(
                (
                    b
                    for pane in self.panes
                    for b in pane.findChildren(QWidget)
                    if caller and b.objectName() == caller and b.isVisible()
                ),
                None,
            )
        (target or self.stage).setFocus()
        for pane, y in zip(self.panes, positions):
            pane.verticalScrollBar().setValue(y)

    def populate(self, reset=False):
        c = self.c
        page = self.page
        for edge in self.sheet.edges:
            edge.cancel()
        self.last = self.signature()
        self.timing = None
        self.menuTarget = None
        self.buttons["fold"].setText(
            "back"
            if self.history
            else "open"
            if page == "folded"
            else "map"
            if self.compact and page not in ("map", "alone")
            else "fold"
        )
        self.buttons["fold"].setAccessibleName(self.buttons["fold"].text())
        self.buttons["guide"].turn.to(page == "guide")
        for key, b in self.buttons.items():
            if key in ("source", "image", "room", "mix", "setup", "presets", "all", "artists", "effects", "manage"):
                self.choose(b, page == key)
        positions = [0 if reset else area.verticalScrollBar().value() for area in self.panes]
        for old in self.topRows:
            old.hide()
            old.deleteLater()
        self.topRows = []
        self.materials = []
        self.rows = []
        panels = [QWidget(), QWidget()]
        boxes = [QVBoxLayout(p) for p in panels]
        for b in boxes:
            b.setContentsMargins(10, 4, 10, 4)
            b.setSpacing(4 if self.compact or page == "all" else 10)
            b.addStretch()
        box = boxes[0]
        solo = self.compact and page in ("image", "room", "mix", "calibrate drag")

        def other():
            nonlocal box
            box = boxes[0 if solo else 1]

        def line(title, fn, selected=False, enabled=True, layout=None):
            b = button(title.replace("&", "&&"), fn, partial(Choice, title.replace("&", "&&"), self))
            self.choose(b, selected)
            b.setEnabled(enabled)
            b.setProperty("choice", True)
            b.installEventFilter(self)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.setToolTip(title)
            (layout if layout is not None else box).addWidget(b)
            return b

        def label(s, heading=False):
            w = QLabel()
            w.setTextFormat(Qt.PlainText)
            w.setWordWrap(True)
            w.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if heading:
                w.setObjectName("heading")
            w.setText(s)
            box.addWidget(w)
            return w

        def reading(v):
            if v.available(c):
                row = Reading(self, v)
                self.rows.append(row)
                box.addWidget(row)

        def link(title):
            line(title, partial(self.go, title))

        if page == "view":
            label("view", True)
            for name, yaw, pitch in [("top", 0, 90), ("angled", -24, 52), ("front", 0, 12), ("side", 90, 6)]:
                line(name, partial(self.camera, yaw, pitch), (yaw, pitch) == (self.stage.yaw, self.stage.pitch))
            other()
            label("camera", True)
            label("Drag the floor to orbit. Roll to zoom. Double click the floor for top.")
        if page == "meaning":
            v = self.subject
            label(v.label, True)
            key = "wall distance" if v.id.startswith("wall-") else v.label
            scale = SCALES.get(key, [""])
            label(scale[0])
            for value, detail in scale[1:]:
                label(value + "    " + detail)
            other()
            reading(v)
            if v.fields:
                line("reset", partial(restore, c, v))
        if page == "calibrate drag":
            label("calibrate drag", True)
            self.samples = []
            self.counter = label("make three comfortable drags on the room")
            self.stage.calibrate = self.stroke
            line("restore default", lambda: self.set_span(0))
        else:
            self.stage.calibrate = None
        self.stage.section = page if page in ("image", "room", "mix") else "map"
        self.stage.update()
        if page in ("image", "room", "mix", "all", "map", "alone", "folded"):
            source = "placement azimuth elevation source-spread distance"
            stereo = "focus breadth final-width widening widening-order"
            channels = "pan balance center sides"
            bands = "low-width mid-width high-width bass-focus low-bypass"

            def group(title, keys):
                if page != "all" and title != page:
                    label(title, True)
                for key in keys.split():
                    reading(BY_ID[key])

            if page == "image":
                group("source", source)
                link("listening")
                other()
                group("stereo field", stereo)
            if page == "mix":
                group("channels", channels)
                other()
                group("bands", bands)
            if page == "all":

                def shortcuts(first, second, action, chosen=False):
                    pair = QHBoxLayout()
                    pair.setSpacing(0)
                    box.addLayout(pair)
                    for b in (
                        line(first, partial(self.go, first), layout=pair),
                        line(second, action, chosen, layout=pair),
                    ):
                        b.setProperty("paired", True)

                group("image", source + " " + stereo)
                shortcuts("listening", "folds", partial(self.go, "folds"))
                other()
                group("mix", channels + " " + bands)
                line("match level", c.match, c.matchedLevel)
                room_keys = ["room-size", "reflections", "room", "softness"]
                if c.wallCount == 12:
                    room_keys = ["reflections", "room"]
                    if self.height() >= 660:
                        room_keys.extend("wall-" + name for name in c.faces)
                for key in room_keys:
                    v = BY_ID[key]
                    if not v.available(c) or (key == "room-size" and not c.wallCount):
                        continue
                    row = Reading(self, v)
                    row.setParent(self.sheet)
                    self.topRows.append(row)
                    self.rows.append(row)
            if page == "room":
                group("room", ("room-size " if c.wallCount else "breadth ") + "reflections room")
                if c.wallCount != 12:
                    reading(BY_ID["softness"])
                if c.wallCount == 12:
                    label("distances", True)
                    for name in c.faces:
                        reading(BY_ID["wall-" + name])
                other()
                label("surfaces", True)
                line("linked room", partial(c.chooseWalls, -1, 0), c.wallCount == 1)
                line("six surfaces", partial(c.chooseWalls, 0, 0), c.wallCount == 12)
                line("original pair", partial(c.chooseWalls, -2, 0), c.wallCount == 0)
                if c.wallCount == 1:
                    line("micro room", c.useMicroRoom, c.microRoom)
                for title, state in [("fixed distances", False), ("scaled room", True)]:
                    line(title, partial(c.setStage, "scaled_room", state), not c.microRoom and c.scaledRoom == state)
                if c.wallCount == 12:
                    for i, name in enumerate(c.faces):
                        option = line(
                            name + "   ·   " + c.materials[round(c.boundaries[6 + i] * (len(c.materials) - 1))],
                            partial(self.go, name),
                        )
                        self.materials.append((i, option))
                else:
                    self.materials.append(
                        (0, line(c.materials[round(c.boundaries[6] * 4)], partial(self.go, "materials")))
                    )
        elif page == "materials" or page in c.faces:
            label(page, True)
            i = c.faces.index(page) if page != "materials" else 0
            if page == "materials":
                reading(BY_ID["softness"])
            if page != "materials":
                reading(
                    Value(
                        "surface",
                        "softness",
                        "%",
                        0,
                        100,
                        1,
                        lambda c: c.boundaries[i + 6] * 100,
                        lambda c, n: c.editWall(i, c.boundaries[i], n / 100),
                    )
                )
                reading(BY_ID["wall-" + page])
                line("link all to " + page, partial(self.link_all, i))
            other()
            label("material", True)
            for j, name in enumerate(c.materials):
                n = j / (len(c.materials) - 1)
                line(name, partial(self.material, i, n), abs(c.boundaries[i + 6] - n) < 0.001)
        elif page == "listening":
            label("stages", True)
            if not c.unifiedView:
                line("3D", partial(c.useBinaural, not c.binaural), c.binaural)
                if c.binaural:
                    line("classic 3D", partial(c.useClassic, not c.classic), c.classic)
            for key, state in [
                ("placement", c.placementOn),
                ("widening", c.wideningOn),
                ("reflections", c.reflectionsOn),
            ]:
                line(key + "   " + ("on" if state else "off"), partial(c.setStage, key, not state), state)
            other()
            label("listener", True)
            for h in c.heads:
                line(h["label"], partial(c.setHead, h["id"]), c.head == h["id"]).setToolTip(h["detail"])
        elif page == "source":
            label("source", True)
            link("setup")
            if c.liveOn:
                line("stop live", c.live)
            else:
                line("open a song", partial(self.file, "song"))
                if c.exampleAvailable:
                    line("live example", c.liveExample)
                if c.supportsLive:
                    line("live", c.live)
                if c.captureAllowed:
                    link("live input")
                if c.source:
                    reading(
                        Value(
                            "start",
                            "start",
                            "s",
                            0,
                            86400,
                            1,
                            lambda c: c.start,
                            lambda c, n: c.setPassage(int(n), 0 if c.wholeSong else c.length),
                        )
                    )
                    reading(
                        Value(
                            "loop",
                            "loop",
                            "s",
                            0,
                            30,
                            1,
                            lambda c: 0 if c.wholeSong else c.length,
                            lambda c, n: c.setPassage(c.start, int(n)),
                        )
                    )
            other()
            line("match level", c.match, c.matchedLevel)
            label(c.recordingLocation)
            line("choose folder", partial(self.file, "folder"))
            if c.recordedFile:
                line("show folder", lambda: QDesktopServices.openUrl(c.savedFolder))
        elif page == "live input":
            label("live input", True)
            if c.routesPlayer:
                line("player   " + c.playerName, lambda: self.ask("player", c.setPlayer, c.playerName))
            if c.filterAvailable:
                line("native filter", partial(c.setNativeFilter, not c.nativeFilter), c.nativeFilter)
            other()
            devices = c.inputs[1:]
            for name in devices:
                line(name, partial(self.select_device, name), name == self.device)
            if self.device in devices:
                line("connect", partial(c.liveInput, self.device), enabled=not c.liveOn)
        elif page in SCENES:
            if page == "manage":
                label("saved", True)
                line("keep this mix", partial(self.naming, "keep", ""))
                for name in c.namedPresets:
                    pair = QHBoxLayout()
                    box.addLayout(pair)
                    line(name, partial(c.recallNamed, name), layout=pair)
                    edit = line("edit", partial(self.naming, "rename", name), layout=pair)
                    edit.setAccessibleName("edit " + name)
                    edit.setFixedWidth(56)
                other()
                label("pins", True)
                for i in (1, 2):
                    pair = QHBoxLayout()
                    box.addLayout(pair)
                    line(f"pin {i}", partial(c.pin, i), layout=pair)
                    line(f"recall {i}", partial(c.recall, i), layout=pair)
                line("default", c.recallDefault)
                line("import preset", partial(self.file, "load"))
                line("export preset", partial(self.file, "save"))
            elif page in ("artists", "effects"):
                self.cueReading = None
                artist = page == "artists"
                label(page, True)
                names = c.artistPresets if artist else c.effectPresets
                for name in names:
                    choice = line(name, partial(self.library, name, artist))
                    choice.setToolTip(c.presetCue(name))
                    choice.setProperty("cue", True)
                    choice.installEventFilter(self)
                other()
                self.cueTitle = label("", True)
                self.cueBody = label("")
                self.cueTitle.setText("listening cue")
                self.cueBody.setText(c.presetCue(names[0]))
                if self.audition in names:
                    self.cueTitle.setText(self.audition)
                    self.cueBody.setText(c.presetCue(self.audition))
                    key = c.presetControl(self.audition).replace(" ", "-")
                    if key in BY_ID:
                        reading(BY_ID[key])
                        self.cueReading = self.rows[-1] if self.rows else None
            else:
                label("preset name", True)
                self.nameEdit = QLineEdit(self.draft)
                self.nameEdit.setAccessibleName("preset name")
                self.nameEdit.setMaxLength(256)
                self.nameEdit.textChanged.connect(self.drafting)
                self.nameEdit.returnPressed.connect(self.commit_name)
                self.nameEdit.setReadOnly(page in ("replace", "remove"))
                box.addWidget(self.nameEdit)
                other()
                line(
                    {"keep": "save", "rename": "rename", "remove": "confirm removal", "replace": "replace"}[page],
                    self.commit_name,
                )
                if page == "rename":
                    line("remove", self.removing)
                line("cancel", self.back)
        elif page == "setup":
            link("listening")
            link("source")
            link("guide")
            link("report")
            link("calibrate drag")
            line("reduced motion", self.motion, self.stage.reduced)
            link("folds")
            other()
            label("paper", True)
            for name in PALETTES:
                line(name, partial(self.color, name), self.palette_name == name)
        elif page == "folds":
            for key, choices in self.stage.styles.items():
                if key == "finish":
                    other()
                label(key, True)
                for option in choices:
                    line(option, partial(self.style_choice, key, option), self.stage.look[key] == option)
        elif page == "guide":
            for title, body in [
                (
                    "image",
                    "Pull a tip to open the map. Choose a fold to see its controls. Drag the triangle for direction and roll for height. Hold the crescent for mono.",
                ),
                (
                    "room",
                    "Pull across a wall for size or along it for reflections. Click for the next material. Roll for softness.",
                ),
                (
                    "mix",
                    "Pull paired diamonds for band width. Choose all to adjust image, room and mix alongside presets. Use saved for pins, names and preset files.",
                ),
                ("view", "Drag the floor to orbit. Middle click to cycle views. Scroll to zoom."),
                (
                    "window",
                    "Drag bare paper to move sleight. Right drag it to resize from the nearer corner. The cross closes it.",
                ),
                (
                    "precision",
                    "Click a number to type. Shift slows a drag. Escape cancels. Right drag for fine control. Right click a name to reset it.",
                ),
            ]:
                if title == "mix":
                    other()
                label(title, True)
                label(body)
        elif page == "report":
            if c.liveOn:
                label("timing", True)
                self.timing = label(c.liveTiming)
                label("input   ·   fine lines       output   ·   heavy lines")
            other()
            label("report", True)
            if c.liveReport:
                label(c.liveReport)
                line("copy report", c.copyReport)
            else:
                label(c.note or "no live session")
        elif page == "problem":
            label(c.problem)
            other()
            line(c.remedy, self.recover)
            if c.reportOffered:
                line("copy report", c.copyReport)
        for i, (box, panel, pane) in enumerate(zip(boxes, panels, self.panes)):
            box.addStretch()
            old = pane.takeWidget()
            if old:
                old.hide()
                old.deleteLater()
            pane.setWidget(panel)
            pane.verticalScrollBar().setValue(positions[i])
        self.sheet.reveal()
        self.sheet.arrange()
        self.stage.quiet.to(page in HUSHED)
        for panel in panels:
            rows = panel.findChildren(Choice)
            current = next((i for i, row in enumerate(rows) if row.property("chosen")), 0)
            for i, row in enumerate(rows):
                if reset and not self.stage.reduced and self.isVisible():
                    QTimer.singleShot(0, partial(row.presence.to, True, abs(i - current)))
                else:
                    row.presence.amount = row.presence.goal = 1.0
        if reset and page in ("keep", "rename"):
            self.nameEdit.setFocus()
            self.nameEdit.selectAll()
        elif reset and self.history:
            first = panels[0].findChild(QPushButton)
            if first:
                first.setFocus()
        QTimer.singleShot(0, self.focusRay.aim)

    def naming(self, mode, target):
        self.target = self.draft = target
        self.go(mode)

    def drafting(self, text):
        self.draft = text

    def removing(self):
        self.draft = self.target
        self.go("remove")

    def commit_name(self):
        name = self.draft.strip()
        if not name:
            return
        if self.page == "remove":
            self.c.removeNamed(self.target)
        else:
            if self.target and self.target not in self.c.namedPresets:
                return
            if name != self.target and name in self.c.namedPresets and self.page != "replace":
                self.go("replace")
                return
            if self.target:
                self.c.renameNamed(self.target, name)
            else:
                self.c.keep(name)
        if not self.c.problem:
            if self.page in ("replace", "remove"):
                self.history.pop()
            self.back()

    def camera(self, yaw, pitch):
        self.back()
        if self.page == "folded":
            self.go("map")
        self.stage.view(yaw, pitch)

    def stroke(self, n):
        if n < 24:
            return
        self.samples.append(round(n))
        self.counter.setText("   ·   ".join(f"{n} px" for n in self.samples))
        if len(self.samples) == 3:
            self.set_span(sorted(self.samples)[1])

    def set_span(self, n):
        self.stage.span = n
        self.c.settings.setValue("dragSpan", n)
        self.back()

    def link_all(self, i):
        self.c.chooseWalls(-1, i)
        self.back()

    def material(self, i, n):
        if self.c.wallCount == 12:
            self.c.editWall(i, self.c.boundaries[i], n)
        else:
            self.c.setSoftness(n)
        self.populate()

    def play(self):
        if self.c.liveOn:
            self.c.live()
        elif self.c.canPlay:
            self.c.play()

    def select_device(self, name):
        self.device = name
        self.populate()

    def style_choice(self, key, value):
        self.c.settings.setValue(key, value)
        self.stage.look[key] = value
        self.stage.redraw()
        self.centralWidget().update()
        self.populate()
        self.loosen()
        self.tide()

    def color(self, name):
        self.theme(name)
        self.c.settings.setValue("colourway", name)
        self.populate()

    def motion(self):
        self.stage.reduced = not self.stage.reduced
        self.c.settings.setValue("reduced", self.stage.reduced)
        self.stage.turn.stop()
        self.stage.update()
        self.populate()
        self.tide()

    def library(self, name, artist):
        if artist:
            url = self.c.recallArtist(name)
            if url:
                QDesktopServices.openUrl(QUrl(url))
        else:
            self.c.recallEffect(name)
        # Keep the list under the pointer for the next comparison. The
        # setting being taught remains adjustable beside the listening cue.
        self.audition = name
        self.refresh_page()
        # Preserve keyboard continuity after rebuilding a library control.
        for item in self.panes[0].widget().findChildren(QPushButton):
            if item.property("cue") and item.text() == name:
                item.setFocus()
                break

    def ask(self, title, fn, initial=""):
        text, ok = QInputDialog.getText(self, title, title, text=initial)
        if ok and text.strip():
            fn(text.strip())

    def recover(self):
        c = self.c
        action = c.remedy
        self.back()
        if action == "presets":
            if self.page not in ("manage", "keep", "rename", "replace", "remove"):
                self.go("manage")
        elif action == "live input":
            self.go(action)
        elif action == "play again":
            self.play()
        elif action == "live":
            c.live()
        elif action == "from start":
            c.setPassage(0, 0 if c.wholeSong else c.length)
        elif action == "show folder":
            QDesktopServices.openUrl(c.savedFolder)
        else:
            self.file(
                {
                    "choose preset": "load",
                    "save elsewhere": "save",
                    "save audio": "audio",
                    "choose folder": "folder",
                }.get(action, "song")
            )

    def file(self, kind):
        c = self.c
        if kind == "folder":
            path = QFileDialog.getExistingDirectory(self, "recordings", c.recordingLocation)
        elif kind in ("save", "audio"):
            dialog = QFileDialog(self)
            dialog.setAcceptMode(QFileDialog.AcceptSave)
            dialog.setDefaultSuffix("wav" if kind == "audio" else "json")
            if not dialog.exec():
                return
            path = dialog.selectedFiles()[0]
        else:
            path = QFileDialog.getOpenFileName(self, "open a song" if kind == "song" else "choose preset")[0]
        if path:
            {
                "song": c.openSong,
                "folder": c.setRecordingFolder,
                "save": c.exportPreset,
                "load": c.importPreset,
                "audio": c.saveAudio,
            }[kind](QUrl.fromLocalFile(path))

    def dragEnterEvent(self, e):
        if len(e.mimeData().urls()) == 1 and e.mimeData().urls()[0].isLocalFile() and not self.c.liveOn:
            e.acceptProposedAction()

    def dropEvent(self, e):
        url = e.mimeData().urls()[0]
        if url.isLocalFile() and not self.c.liveOn:
            if url.toLocalFile().endswith(".json"):
                self.c.importPreset(url)
            else:
                self.c.openSong(url)
            e.acceptProposedAction()

    def cancel(self):
        for edge in self.sheet.edges:
            edge.cancel()
        self.stage.pinch = None
        if self.foldStart is not None:
            self.foldStart = None
            self.pull(0.0, True)
        self.stage.finish(True)
        self.unstretch()
        for row in [*self.rows, *self.quick.values()]:
            if isinstance(row, Reading):
                row.start = None
        self.c.cancelGesture()
        self.c.setMono(False)
        self.stage.hover("")

    def changeEvent(self, e):
        if e.type() == QEvent.WindowStateChange and hasattr(self, "current"):
            self.tide()
        if e.type() == QEvent.ActivationChange and not self.isActiveWindow() and hasattr(self, "rows"):
            self.cancel()
            self.stage.turn.stop()
        super().changeEvent(e)

    def retreat(self):
        if any(edge.start is not None for edge in self.sheet.edges):
            for edge in self.sheet.edges:
                edge.cancel()
        elif self.stage.drag or self.c.gesturing:
            self.cancel()
        elif self.foldStart is not None:
            self.foldStart = None
            self.pull(0.0, True)
        elif self.c.monoLatched:
            self.c.latchMono(False)
        elif self.history:
            self.back()
        elif self.page != "folded":
            self.go("map" if self.page != "map" else "folded")

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Back):
            self.retreat()
        elif k == Qt.Key_V:
            self.stage.cycle()
        elif k in (Qt.Key_Left, Qt.Key_Right) and self.page in ("artists", "effects"):
            self.go("artists" if self.page == "effects" else "effects")
        elif k in (Qt.Key_Up, Qt.Key_Down) and self.history:
            self.focusNextPrevChild(k == Qt.Key_Down)
        elif k in (Qt.Key_Enter, Qt.Key_Return) and isinstance(self.focusWidget(), QPushButton):
            self.focusWidget().click()
        elif k == Qt.Key_M:
            self.c.latchMono(not self.c.monoLatched)
        elif k == Qt.Key_Space:
            self.play()
        elif k == Qt.Key_O and e.modifiers() & Qt.ControlModifier:
            self.file("song")
        elif k in (Qt.Key_1, Qt.Key_2):
            (self.c.pin if e.modifiers() & Qt.ShiftModifier else self.c.recall)(k - Qt.Key_0)
        else:
            super().keyPressEvent(e)
