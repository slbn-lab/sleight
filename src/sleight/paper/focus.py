"""One receiver. The source tracks its present bearing throughout a reversal."""

from math import atan2, degrees, exp
from PySide6.QtCore import Qt, QPointF, QVariantAnimation, QEasingCurve, QRectF
from PySide6.QtGui import QPainter, QPolygonF, QColor, QRegion
from PySide6.QtWidgets import QWidget


# The diagonal from the origin to the notch splits the ray into
# congruent halves. The ribbon corners reuse the first three vertices.
RAY = ((0, 0), (17, 8), (8, 8), (8, 17))


class Focus(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.point = None
        self.subject = None
        self.glide = QVariantAnimation(self)
        self.glide.setDuration(170)
        curve = QEasingCurve(QEasingCurve.BezierSpline)
        curve.addCubicBezierSegment(QPointF(0.26, 0.16), QPointF(0.33, 1), QPointF(1, 1))
        self.glide.setEasingCurve(curve)
        self.glide.setStartValue(0.0)
        self.glide.setEndValue(1.0)
        self.glide.valueChanged.connect(self.advance)

    def refresh_marks(self):
        # Only invalidate the previous and current glyphs. Repainting the
        # transparent overlay in full also repaints every control below it.
        region = QRegion()
        for pt, radius in ((self.origin, 26), (self.cue, 12), (self.point, 7)):
            region |= QRegion(QRectF(pt.x() - radius, pt.y() - radius, 2 * radius, 2 * radius).toAlignedRect())
        self.update(region | getattr(self, "previous", QRegion()))
        self.previous = region

    def advance(self, k):
        a, b = self.start
        u, v = self.goal
        self.point = a + (u - a) * k
        self.cue = b + (v - b) * k
        self.refresh_marks()
        self.fall()

    def fall(self):
        """Turn down the choices away from the focus, less so where it passes."""
        w = self.host
        from .window import Choice

        for pane in w.panes:
            if not pane.isVisible() or pane.widget() is None:
                continue
            for row in pane.widget().findChildren(Choice):
                glow = 1.0
                if self.menu and row.isVisible():
                    y = row.mapTo(w, QPointF(0, row.height() / 2)).y()
                    near = exp(-abs(y - self.goal[0].y()) / row.height())
                    passing = exp(-abs(y - self.point.y()) / row.height())
                    glow = 0.64 + 0.15 * near + 0.21 * passing
                if abs(glow - row.glow) > 0.004:
                    row.glow = glow
                    row.update()

    def aim(self, *_):
        w = self.host
        self.origin = w.lamp.mapTo(w, QPointF(w.lamp.rect().center())) - QPointF(6, 6)
        spot = self.origin + QPointF(15.2, 15.2)
        cue = self.origin
        target = None
        for row in w.rows:
            if row.v.id != w.stage.hot or not row.isVisible():
                continue
            q = QPointF(row.thumb(), 35)
            if not row.visibleRegion().contains(q.toPoint()):
                continue
            spot = row.mapTo(w, q)
            cue = row.mapTo(w, QPointF(-4, 15))
            target = row
            break
        self.menu = False
        option = w.menuTarget
        if target is None and option is None and not w.stage.hot:
            # An open menu receives the square at its current choice.
            from .window import Choice

            for pane in reversed(w.panes):
                if pane.isVisible() and pane.widget() is not None:
                    option = next((b for b in pane.widget().findChildren(Choice) if b.property("chosen")), None)
                    if option is not None:
                        break
        if target is None and option is not None:
            q = QPointF(option.width() - 8, option.height() / 2)
            if option.isVisible() and option.width() > 60 and option.visibleRegion().contains(q.toPoint()):
                target = option
                self.menu = True
                spot = option.mapTo(w, q)
        goal = spot, cue
        if goal == getattr(self, "goal", None) and not w.stage.reduced and not w.c.gesturing:
            return
        self.glide.stop()
        immediate = (
            self.point is None or w.stage.reduced or w.c.gesturing or not w.isActiveWindow() or target is self.subject
        )
        self.goal = goal
        self.subject = target
        if immediate:
            self.point, self.cue = goal
            self.refresh_marks()
            self.fall()
        else:
            self.start = self.point, self.cue
            self.glide.start()

    def paintEvent(self, event):
        if self.point is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        d = self.point - self.origin
        color = QColor(self.host.stage.inks[-1])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.host.stage.inks[3]))
        p.save()
        p.translate(self.origin)
        p.rotate(degrees(atan2(d.y(), d.x())) - 45)
        p.scale(0.8, 0.8)
        p.drawPolygon(QPolygonF([QPointF(-6.24, -6.24), QPointF(8.16, -2.16), QPointF(-2.16, 8.16)]))
        if self.subject is None:
            p.drawPolygon(QPolygonF([QPointF(5 + x, 5 + y) for x, y in RAY]))
        p.restore()
        if self.subject is not None:
            p.setBrush(color)
        if self.subject is not None and not self.menu:
            p.drawPolygon(QPolygonF([self.cue + QPointF(x, y) for x, y in [(-6, -8), (7, 0), (-6, 8), (-2, 0)]]))
        r = 4 if self.host.c.gesturing else 3 if self.subject else 2.4
        p.drawRect(QRectF(self.point.x() - r, self.point.y() - r, 2 * r, 2 * r))
        p.end()
