"""The sheet owns travel and paper. The window owns navigation and live controls."""

from math import sqrt, hypot, sin, pi
from PySide6.QtCore import Qt, QRect, QRectF, QPointF, QVariantAnimation, QEasingCurve, QSignalBlocker
from PySide6.QtGui import QPainter, QPolygonF, QColor, QTransform
from PySide6.QtWidgets import QWidget, QPushButton
from .focus import RAY
from .stage import tint
from .pencil import retrace, tooth, screenprint, stock as textured
from PySide6.QtGui import QRegion, QPen, QBrush, QLinearGradient

POCKETS = ("room", "mix", "presets", "image")
LIBRARY = ("effects", "artists", "manage")
SCENES = (*LIBRARY, "keep", "rename", "remove", "replace")


# Clockwise corners of one sheared rectangle. The two bands share
# parallel cuts, so rotating the sound field cannot wind them into arms.
CORNERS = ("image", "room", "mix", "presets")
# One light, from above. A face that leans back catches it, a face that
# turns under loses it, and stock that passes behind another sheet sits in
# its shade. Every fold outside the map takes its tone from this table, so
# the form reads from shading alone when no line is drawn.
UP, FACE, DOWN, BEHIND = 0.38, 0.25, 0.13, 0.07
# Bass, mids and highs wherever the sound is drawn off the white floor.
SIGNAL = ("#ffc183", "#e1baff", "#8ef4e8")


def ribbon(rect, flip=False):
    """Shear a horizontal strip by 30 degrees, keeping the type upright."""
    d = rect.height() / (2 * sqrt(3)) * (-1 if flip else 1)
    return QPolygonF(
        [
            rect.topLeft() + QPointF(d, 0),
            rect.topRight() + QPointF(d, 0),
            rect.bottomRight() - QPointF(d, 0),
            rect.bottomLeft() - QPointF(d, 0),
        ]
    )


def shade(p, poly, ground, start, end, depth=0.6):
    """Darken a face towards the sheet it passes under."""
    veil = QColor(ground)
    fall = QLinearGradient(start, end)
    veil.setAlphaF(depth)
    fall.setColorAt(0, veil)
    veil.setAlphaF(0)
    fall.setColorAt(1, veil)
    p.setPen(Qt.NoPen)
    p.setBrush(fall)
    p.drawPolygon(poly)


def paper(p, stage, color, points, world, fall=None):
    """Lay one facet of stock in the current finish."""
    bg, text, quiet = stage.inks[:3]
    sketch = stage.look["finish"] == "retraced"
    poly = QPolygonF([v if isinstance(v, QPointF) else QPointF(*v) for v in points])
    p.setPen(Qt.NoPen)
    p.setBrush(textured(QColor(color).name(), text) if sketch else QColor(color))
    p.drawPolygon(poly)
    if stage.look["finish"] == "screenprint":
        screenprint(p, poly, stage.inks[5], 44, world)
    if fall:
        shade(p, poly, bg, *fall)
    if sketch:
        p.setPen(QPen(tint(color, quiet, 0.27), 0.7))
        p.setBrush(Qt.NoBrush)
        p.drawPolygon(poly)
        retrace(p, poly, quiet, 86, 0.82)


def ray_tip(face, i):
    """Rotate the ray half onto the cut and divide a focus between four tags."""
    x = -1 if i in (1, 2) else 1
    y = -1 if i >= 2 else 1
    dx, dy = RAY[1]
    # Each ray half already has the area of one focus. A half-scale
    # rotation puts its hypotenuse on the horizontal edge at every corner.
    scale = 0.5 / hypot(dx, dy)
    return QPolygonF([face[i] + QPointF(x * (u * dx + v * dy), y * (v * dx - u * dy)) * scale for u, v in RAY[:3]])


class Slip(QWidget):
    """One sheared strip of the structure. Its controls travel with the paper."""

    def __init__(self, desk, flip=False, shade=0.24, ruled=False, bare=False):
        super().__init__(desk)
        self.host = desk.host
        self.flip = flip
        self.shade = shade
        self.ruled = ruled
        # A bare slip draws no edge of its own. Its glyphs or words stand
        # directly on the folded stock that carries them.
        self.bare = bare
        self.cuts = []
        # None, or which bus runs along which edge: (output, lower edge).
        self.signal = None

    def face(self):
        d = self.height() / (2 * sqrt(3))
        return ribbon(QRectF(self.rect()).adjusted(d + 1, 1, -d - 1, -1), self.flip)

    def resizeEvent(self, event):
        # A strip cut to new words changes the outline of the structure.
        self.host.loosen()

    def moveEvent(self, event):
        self.host.loosen()

    def showEvent(self, event):
        self.host.loosen()

    def hideEvent(self, event):
        self.host.loosen()

    def seat(self, cx, top, height, pairs, width=0):
        """Centre the visible controls on cx and cut the paper to fit them."""
        total = sum(n for _, n in pairs)
        lean = height / (2 * sqrt(3))
        fill = bool(width)
        width = round(width or total + 4 * lean + 12)
        self.setGeometry(round(cx - width / 2), round(top), width, height)
        x = (width - total) / 2
        self.cuts = []
        for b, n in pairs:
            b.setGeometry(*((0, 0, width, height) if fill else (round(x), 0, n, height)))
            x += n
            self.cuts.append(x)
        self.setVisible(bool(pairs))
        self.update()

    def paintEvent(self, event):
        if self.bare:
            return
        stage = self.host.stage
        bg, text, quiet, bright, dark, mid, accent = stage.inks
        face = self.face()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lined = stage.lined()
        p.setPen(QPen(tint(bg, mid, 0.54), 0.9) if lined else Qt.NoPen)
        p.setBrush(tint(bg, mid, self.shade))
        p.drawPolygon(face)
        if stage.look["finish"] == "screenprint":
            screenprint(p, face, mid, 44, stage.world(self))
        # A leaning face is brightest along its raised edge. One that
        # turns under darkens towards the edge that goes out of sight.
        top, foot = QPointF(0, 0), QPointF(0, self.height())
        if self.shade > FACE:
            shade(p, face, text, top, foot, 0.07)
        elif self.shade < FACE:
            shade(p, face, bg, foot, top, 0.42)
        if stage.look["finish"] == "retraced":
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(tooth(text)))
            p.drawPolygon(face)
            retrace(p, face, quiet, 105, 0.64)
        heard = stage.level(self.signal[0]) if self.signal else None
        if heard:
            # The source strip trembles finely with what comes in. The
            # transport strip carries what goes out with a heavier hand.
            output, lower = self.signal
            a, b = (face[3], face[2]) if lower else (face[0], face[1])
            amp, bands = heard
            n = max(8, int((b.x() - a.x()) / 4))
            sign = -1 if lower else 1
            for band, colour in enumerate(SIGNAL):
                ink = QColor(colour)
                ink.setAlpha(int(70 + 150 * bands[band]))
                p.setPen(QPen(ink, 0.8 + (1.1 * bands[band] if output else 0)))
                swell = sign * (1 + (4.6 if output else 2.6) * bands[band])
                p.drawPolyline(
                    QPolygonF(
                        [
                            a
                            + (b - a) * (i / n)
                            + QPointF(
                                0,
                                swell
                                * sin(pi * i / n)
                                * (0.55 + 0.45 * sin(i * 0.5 * (band + 1) + stage.phase * (1 + 0.4 * band))),
                            )
                            for i in range(n + 1)
                        ]
                    )
                )
        if self.ruled and lined:
            d = self.height() / (2 * sqrt(3)) * (-1 if self.flip else 1)
            p.setPen(QPen(tint(bg, mid, 0.65), 0.8))
            for x in self.cuts[:-1]:
                p.drawLine(QPointF(x + d, 1), QPointF(x - d, self.height() - 1))
        p.end()


class Desk(QWidget):
    """The structure. Every control outside the leaves rides a strip tied to the map.

    The crown carries the source and navigation, the keel carries transport
    and monitoring. The tools and the status line hang from the side seams
    of the map and move to the outer corners when the leaves need the room.
    """

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.source = Slip(self, shade=UP)
        self.nav = Slip(self, shade=FACE, ruled=True)
        self.time = Slip(self, shade=FACE)
        self.listen = Slip(self, flip=True, shade=DOWN)
        self.status = Slip(self, bare=True)
        self.source.signal = (False, True)
        self.time.signal = (True, False)
        self.tools = [Slip(self, bare=True) for _ in range(4)]
        self.strip, self.margin = 36, 6
        self.facets = []
        self.drawn = None

    def band(self):
        return self.margin + 2 * self.strip + 2

    def resizeEvent(self, event):
        roomy = self.height() >= 620
        self.strip, self.margin = (36, 6) if roomy else (30, 3)
        sheet = getattr(self.host, "sheet", None)
        if sheet is not None:
            band = self.band()
            sheet.setGeometry(0, band, self.width(), max(1, self.height() - 2 * band))
            sheet.arrange()

    def hear(self):
        # Only the paper the signal crosses repaints with the sound.
        self.source.update()
        self.time.update()
        sheet = self.host.sheet
        if sheet.pose.y() < 1 or sheet.span < 1:
            field = self.host.stage.geometry()
            x = field.center().x() - 150
            sheet.update(x, 0, 300, field.y() + 40)
            sheet.update(x, field.bottom() - 40, 300, sheet.height() - field.bottom() + 40)

    def lapel(self):
        return self.nav.face().translated(QPointF(self.nav.pos()))

    def keel(self):
        return self.time.face().translated(QPointF(self.time.pos()))

    def place(self):
        w = self.host
        sheet = getattr(w, "sheet", None)
        if sheet is None or not hasattr(w, "focusRay"):
            return
        s = w.stage
        b = w.buttons
        W, H = self.width(), self.height()
        hs, m = self.strip, self.margin
        band = self.band()
        metrics = b["source"].fontMetrics()
        title = max(170, metrics.horizontalAdvance(w.sourceTitle) + 40)
        self.source.seat(W / 2, m, hs, [(b["source"], min(title, 420, W - 2 * m - 34))])
        self.nav.seat(W / 2, m + hs + 2, hs, [(b[key], 68) for key in ("fold", "view", "all")])

        def shown(keys):
            return [(b[key], max(44, b[key].sizeHint().width())) for key in keys if not b[key].isHidden()]

        self.time.seat(W / 2, H - band, hs, shown(("play", "start", "loop", "record", "report")))
        self.listen.seat(W / 2, H - m - hs, hs, shown(("mono", "original", "save audio")))

        # Side pose beside the projected silhouette, corner pose once a
        # leaf has opened. Both follow the same eased share of the travel.
        q = sheet.pose.y()
        t = q * q * (3 - 2 * q)
        origin = QPointF(sheet.pos() + s.pos())
        xs = [s.pixel(pt).x() for *_, face in s.model.faces for pt in face]
        left, right = min(xs) + origin.x(), max(xs) + origin.x()
        cy = sheet.y() + s.geometry().center().y()

        def blend(a, c):
            return a + (c - a) * t

        def seam(name):
            return sorted((s.pixel(pt) + origin for pt in s.form.seams[name][:2]), key=lambda pt: pt.y())

        cell = 46
        column = min(W - m - cell / 2, right + 26 + cell / 2)
        # In the corner the tools close up before they reach the navigation strip.
        last = len(self.tools) - 1
        step = min(cell - 5.0, max(30.0, (W - m - self.nav.geometry().right() - 8) / len(self.tools)))
        for i, (slip, key) in enumerate(zip(self.tools, ("guide", "controls", "setup", "close"))):
            side = QPointF(column, cy + (i - last / 2) * (hs + 3))
            corner = QPointF(W - m - step / 2 - (last - i) * step, m + hs + 2 + hs / 2)
            at = blend(side, corner)
            width = round(blend(cell, step))
            slip.seat(at.x(), at.y() - hs / 2, hs, [(b[key], width)], width)
        box = QRectF(self.tools[0].geometry()).united(QRectF(self.tools[last].geometry()))
        facets = []
        top, low = seam("mix")
        root = blend(top, QPointF(box.left() + 8, band + 14)), blend(low, QPointF(box.right() - 6, band + 14))
        far = (
            blend(QPointF(box.right() + 4, box.top() - 10), QPointF(box.left() - 2, box.top() - 1)),
            blend(QPointF(box.right() - 3, box.bottom() + 10), QPointF(box.right() + 2, box.top() - 1)),
        )
        # The pocket comes out from under the wing, and its far edge turns away.
        under = (root[0] + root[1]) / 2
        facets.append((FACE, [root[0], far[0], far[1], root[1]], (under, (far[0] + far[1]) / 2)))
        facets.append((DOWN, [far[0], root[0] + (far[0] - root[0]) * 0.62, far[1]]))

        gap = max(90.0, left - 12 - m)
        side = QRectF(max(m, left - 10 - min(184.0, gap)), cy - hs / 2, min(184.0, gap), hs)
        corner = QRectF(m, H - band, max(80.0, min(230.0, self.time.x() - 4 - m)), hs)
        g = QRectF(
            blend(side.x(), corner.x()), blend(side.y(), corner.y()), blend(side.width(), corner.width()), hs
        ).toRect()
        self.status.setGeometry(g)
        lean = round(hs / (2 * sqrt(3))) + 8
        w.note.setGeometry(lean, 0, max(1, g.width() - 2 * lean), hs)
        g = QRectF(g)
        top, low = seam("image")
        root = (
            blend(top, QPointF(g.left() + 18, H - band - 14)),
            blend(low, QPointF(g.right() - 18, H - band - 14)),
        )
        far = (
            blend(QPointF(g.left() + 14, g.top() - 5), QPointF(g.left() + 2, g.bottom() + 1)),
            blend(QPointF(g.left() - 2, g.bottom() + 5), QPointF(g.right() - 2, g.bottom() + 1)),
        )
        under = (root[0] + root[1]) / 2
        facets.append((FACE, [root[0], root[1], far[1], far[0]], (under, (far[0] + far[1]) / 2)))
        facets.append((UP, [far[0], far[1], far[1] + (root[1] - far[1]) * 0.3]))

        # One binding runs behind each pair of strips. The wider strip
        # tucks its ends under the narrower one.
        for upper, lower in ((self.source, self.nav), (self.time, self.listen)):
            a, c = (slip.face().translated(QPointF(slip.pos())) for slip in (upper, lower))
            half = min(a[1].x() - a[0].x(), c[1].x() - c[0].x()) * 0.36
            y0, y1 = upper.geometry().center().y(), lower.geometry().center().y()
            facets.append(
                (BEHIND, [(W / 2 - half, y0), (W / 2 + half, y0), (W / 2 + half, y1), (W / 2 - half, y1)])
            )
            # The left return faces the light and the right one faces away.
            for i, j, sign, tone in ((3, 0, 1, UP), (2, 1, -1, DOWN)):
                facets.append((tone, [a[i], c[j], c[j] + QPointF(sign * 22, 0), a[i] + QPointF(sign * 9, 0)]))
        self.facets = facets
        drawn = [
            (round(pt.x()), round(pt.y())) if isinstance(pt, QPointF) else (round(pt[0]), round(pt[1]))
            for _, points, *_ in facets
            for pt in points
        ]
        if drawn != self.drawn:
            self.drawn = drawn
            self.host.loosen()
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        stage = self.host.stage
        bg, mid = stage.inks[0], stage.inks[5]
        world = stage.world(self)
        for tone, points, *fall in self.facets:
            paper(p, stage, tint(bg, mid, tone), points, world, *fall)
        p.end()


class ReturnEdge(QPushButton):
    """Pull the outer cut of either leaf and its underside rolls in to go back."""

    def __init__(self, sheet, right):
        super().__init__(sheet)
        self.sheet = sheet
        self.right = right
        self.start = None
        self.pulled = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.settle = QVariantAnimation(self)
        self.settle.setDuration(135)
        self.settle.setEasingCurve(QEasingCurve.OutCubic)
        self.settle.valueChanged.connect(lambda n: self.place(sheet.height(), n))
        self.clicked.connect(sheet.host.back)
        self.hide()

    def place(self, height, extra=0):
        width = 24 + extra
        inset = 41 if self.sheet.shoulders[int(self.right)] and not self.sheet.lapped else 16
        self.setGeometry(
            self.sheet.width() - width if self.right else 0, 16 if self.right else inset, width, height - inset - 16
        )
        self.update()

    def cancel(self, animate=False):
        self.settle.stop()
        if self.start is not None or self.width() > 24:
            self.start = None
            self.setDown(False)
            if animate and self.width() > 24 and not self.sheet.host.stage.reduced:
                self.settle.setStartValue(self.width() - 24)
                self.settle.setEndValue(0)
                self.settle.start()
            else:
                self.place(self.sheet.height())

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.settle.stop()
            self.start = e.globalPosition()
            self.pulled = False
            self.setDown(True)

    def distance(self, e):
        delta = e.globalPosition() - self.start
        self.pulled |= delta.manhattanLength() > 5
        return round(delta.x() * (-1 if self.right else 1))

    def mouseMoveEvent(self, e):
        if self.start is not None:
            distance = self.distance(e)
            if not self.sheet.host.stage.reduced:
                self.place(self.sheet.height(), max(0, min(distance, self.sheet.widthLeaf - 24)))

    def mouseReleaseEvent(self, e):
        if self.start is not None and e.button() == Qt.LeftButton:
            distance = self.distance(e)
            commit = distance >= self.sheet.widthLeaf * 0.28 or (
                not self.pulled and self.rect().contains(e.position().toPoint())
            )
            self.cancel(animate=not commit)
            if commit:
                self.click()

    def paintEvent(self, event):
        # At rest the leaf's own cut is the edge. The underside shows only
        # while a pull is actually rolling it in.
        if self.width() <= 24:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.right:
            p.translate(self.width(), 0)
            p.scale(-1, 1)
        # The underside is plain stock. Accent ink belongs to the rays alone.
        bg, _, quiet, _, _, mid, _ = self.sheet.host.stage.inks
        w, h = self.width(), self.height()
        hot = self.underMouse() or self.isDown()
        rim = w - 9
        p.setPen(Qt.NoPen)
        under = QPolygonF([QPointF(6, 10), QPointF(rim, 0), QPointF(rim, h), QPointF(6, h - 10)])
        p.setBrush(tint(bg, mid, 0.42 if hot else 0.28))
        p.drawPolygon(under)
        p.setBrush(tint(bg, quiet, 0.74 if hot else 0.46))
        p.drawPolygon(QPolygonF([QPointF(rim - 6, 6), QPointF(rim, 0), QPointF(rim, h), QPointF(rim - 6, h - 6)]))
        stage = self.sheet.host.stage
        if stage.look["finish"] == "screenprint":
            # The underside rolls over the same dots as the face it came from.
            under = p.worldTransform().map(under)
            p.resetTransform()
            screenprint(p, under, mid, 44, stage.world(self))
        p.end()


class Turnover(QWidget):
    """Keep only the retiring faces in front while their replacements go live."""

    def __init__(self, sheet):
        super().__init__(sheet)
        self.hide()
        self.clock = QVariantAnimation(self)
        self.clock.setDuration(190)
        self.clock.setEasingCurve(QEasingCurve.InOutSine)
        self.clock.setStartValue(0.0)
        self.clock.setEndValue(1.0)
        self.clock.valueChanged.connect(self.advance)
        self.clock.finished.connect(self.clear)
        self.printing = None
        self.progress = 1.0

    def clear(self):
        self.clock.stop()
        self.progress = 1.0
        self.hide()
        self.printing = None

    def begin(self, returning, cover_field):
        sheet = self.parentWidget()
        w = sheet.host
        # Capture before takeWidget retires the old controls. A reversal
        # picks up the visible creases, never a queued or stale page.
        old = sheet.grab()
        self.clear()
        self.field = w.stage.geometry()
        self.offset = None
        self.tags = {key: w.buttons[key].geometry() for key in CORNERS if w.buttons[key].isVisible()}
        self.printing = old
        self.returning = returning
        self.setGeometry(sheet.rect())
        W, H = self.width(), self.height()
        x, r = self.field.x(), self.field.right() + 1
        if sheet.full or cover_field:
            # In compact layouts the map itself can become the other
            # printed half. Keep both halves until the crease passes.
            x = r = W // 2
        self.leaves = [
            (0, 0, x, H, 0),
            (r, 0, W - r, H, 180),
        ]
        top, bottom = sheet.head, sheet.foot
        for name, b in sheet.tabs.items():
            if name in ("image", "room"):
                top = max(top, b.y() + b.height())
            else:
                bottom = max(bottom, H - b.y())
        if top:
            self.leaves.append((x, 0, r - x, top, 90))
        if bottom:
            self.leaves.append((x, H - bottom, r - x, bottom, -90))
        self.progress = 0
        self.advance(0)
        self.show()
        self.raise_()
        self.clock.start()

    def advance(self, t):
        if self.printing is None:
            return
        self.progress = t
        region = QRegion()
        self.folds = []
        for x, y, width, height, angle in self.leaves:
            depth, length = (width, height) if angle % 180 == 0 else (height, width)
            extent = round(depth * (1 - t))
            if not extent or not length:
                continue
            # Work in local coordinates with +x pointing into the leaf.
            # Reverse the hinge for back, keeping the exposed area live.
            if self.returning:
                angle = (angle + 180) % 360
            ox = x + (width if angle in (90, 180) else 0)
            oy = y + (height if angle in (180, -90, 270) else 0)
            transform = QTransform().translate(ox, oy).rotate(angle)
            depth_fold = min(depth * 0.36, extent, depth - extent)
            skew = depth_fold * 0.55
            cut = QPolygonF([QPointF(0, 0), QPointF(extent, 0), QPointF(extent - skew, length), QPointF(0, length)])
            region |= QRegion(transform.map(cut).toPolygon())
            self.folds.append((transform, extent, length, depth_fold))
        self.cover = region
        if t > 0:
            self.parentWidget().arrange()
        if region.isEmpty():
            self.hide()
        else:
            self.setMask(region)
            self.update()

    def field_rect(self, target):
        # Only ease the discontinuity (e.g. a compact leaf changes side).
        # Unfold and travel already drive the continuous part of the path.
        if self.progress >= 1:
            return target
        if self.offset is None:
            self.offset = tuple(a - b for a, b in zip(self.field.getRect(), target.getRect()))
        return QRect(*(round(v + d * (1 - self.progress)) for v, d in zip(target.getRect(), self.offset)))

    def paintEvent(self, event):
        if self.printing is None:
            return
        p = QPainter(self)
        bg, text, quiet, bright, dark, mid, accent = self.parentWidget().host.stage.inks
        # Nothing stands behind the structure, so the retiring faces clear
        # the live paper under them instead of covering it with a ground.
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.drawPixmap(0, 0, self.printing)
        # A reverse face shows only where the retiring print had paper, so
        # no crease sweeps a flap across the clear parts of a cut.
        p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        stage = self.parentWidget().host.stage
        turned = []
        for transform, e, h, d in self.folds:
            if not d:
                continue
            p.save()
            p.setWorldTransform(transform)
            # A valley and a mountain meet on an oblique ridge. Keep the
            # remaining printed face rigid as the reverse side rolls over it.
            a, b = QPointF(e - d, 0), QPointF(e - d, h)
            c, f = QPointF(e - d * 0.55, h), QPointF(e, 0)
            u, v = QPointF(e - d * 0.17, 0), QPointF(e - d * 0.91, h)
            for shade, points in ((0.30, [a, u, v, b]), (0.86, [u, f, c, v])):
                ink = tint(bg, mid, shade)
                sketch = self.parentWidget().host.stage.look["finish"] == "retraced"
                p.setPen(Qt.NoPen)
                p.setBrush(textured(ink.name(), text) if sketch else ink)
                face = QPolygonF(points)
                p.drawPolygon(face)
                turned.append(transform.map(face))
                if sketch:
                    retrace(p, face, quiet, 89, 0.7)
            p.setPen(QPen(tint(bg, quiet, 0.55), 0.8))
            p.drawLine(u, v)
            p.restore()
        if stage.look["finish"] == "screenprint":
            # The reverse faces pass over the same dots as every other sheet.
            world = stage.world(self)
            for face in turned:
                screenprint(p, face, mid, 44, world)
        p.end()


class Sheet(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.shoulders = (False, False)
        self.edges = [ReturnEdge(self, right) for right in (False, True)]
        self.pose = QPointF()
        self.span = 0.0
        self.roomHeight = 134
        self.unfold = QVariantAnimation(self)
        self.unfold.setDuration(220)
        self.unfold.setEasingCurve(QEasingCurve.InOutSine)
        self.unfold.valueChanged.connect(self.extend)
        self.travel = QVariantAnimation(self)
        self.travel.setEasingCurve(QEasingCurve.InOutSine)
        self.travel.valueChanged.connect(self.position)

        self.turnover = Turnover(self)
        self.origins = {}

    def fills_sheet(self, page):
        return self.host.compact and page not in (
            "folded",
            "map",
            "alone",
            "all",
            "image",
            "room",
            "mix",
            "calibrate drag",
        )

    def leave(self, destination, returning=False):
        w = self.host
        self.origins = {}
        if w.stage.reduced or not self.isVisible() or w.page == destination:
            self.turnover.clear()
            return
        if destination in ("image", "mix", "room") and self.pose.y() < 1:
            self.start_open = self.pose.y()
            self.origins = {n: QRectF(w.buttons[n].geometry()).center() for n in CORNERS if w.buttons[n].isVisible()}
        cover_field = self.fills_sheet(destination)
        if self.pose.y() > 0.38 or cover_field or self.turnover.isVisible():
            self.turnover.begin(returning, cover_field)

    def extend(self, value):
        self.span = value
        self.arrange()

    def reveal(self):
        w = self.host
        if w.stage.reduced:
            self.turnover.clear()
        goal = float(w.page == "all")
        if self.unfold.endValue() != goal or w.stage.reduced:
            self.unfold.stop()
            # QVariantAnimation keeps the previous clock position. Changing
            # endpoints there can emit the destination before start().
            with QSignalBlocker(self.unfold):
                self.unfold.setCurrentTime(0)
                self.unfold.setStartValue(self.span)
                self.unfold.setEndValue(goal)
            if w.stage.reduced or not w.isVisible():
                self.span = goal
            elif goal != self.span:
                self.unfold.start()
        target = QPointF(float(w.page != "folded"), float(w.page not in ("folded", "map", "alone")))
        if (
            not w.stage.reduced
            and self.travel.state() == self.travel.State.Running
            and self.travel.endValue() == target
        ):
            return
        self.travel.stop()
        if w.stage.reduced or not w.isVisible() or target == self.pose:
            self.position(target)
        else:
            with QSignalBlocker(self.travel):
                self.travel.setCurrentTime(0)
                self.travel.setDuration(260 if self.pose.x() != target.x() else 220)
                self.travel.setStartValue(self.pose)
                self.travel.setEndValue(target)
            self.travel.start()
            self.arrange()

    def position(self, point):
        self.pose = point
        if self.host.stage.opening != point.x():
            self.host.stage.pose(point.x())
        self.arrange()

    def resizeEvent(self, event):
        self.turnover.clear()
        self.arrange()

    def follow_mix(self):
        # The print stays in place while playing or editing. Only the paper
        # outside the map that shares a moving seam needs repainting.
        w = self.host
        s = w.stage
        if not w.c.gesturing:
            self.arrange()
        elif w.page in ("image", "mix", "room", "map") and not self.solo:
            self.arrange()
        elif w.page == "all" and not self.lapped and s.zoom <= 1:
            self.update(s.geometry().adjusted(-10, -24, 10, 24))
        elif not self.full:
            self.update()

    def arrange(self):
        w = self.host
        if not hasattr(w, "focusRay"):
            return
        W, H = self.width(), self.height()
        s = w.stage
        w.loosen()
        k, q = self.pose.x(), self.pose.y()
        compact = self.host.compact
        wide = w.page not in ("folded", "map", "alone")
        spread = w.page == "all" or (w.page == "map" and self.span > 0)
        self.splitting = spread and self.span < 1 and w.page in ("all", "map") and (q < 1 or w.page == "map")
        full = self.fills_sheet(w.page)
        solo = compact and wide and not full and not spread
        width = min(360, max(238, int(W * 0.25)))
        # Carry the seam across changes between a dedicated leaf and all.
        expanded = min(360, max(194, min((W - 416) // 2, round(W * 0.255))))
        width = round(width + (expanded - width) * self.span)
        if full:
            width = W // 2
        if solo:
            width = min(315, W // 2)
        self.widthLeaf = width
        self.solo = solo
        self.full = full
        self.right = solo and w.page in ("mix", "calibrate drag")
        self.preset = w.page in LIBRARY
        margin = round(width * q)
        lo = 0 if self.right else margin
        hi = W - (0 if solo and not self.right else margin)
        if full:
            lo, hi = 0, W
        # Two print columns share the upper fold. When the centre is too
        # narrow the returns lap over the ends of the two shorter side leaves.
        self.lapped = spread and W - 2 * expanded < 416
        self.printWidth = min(620, W - 62 if self.lapped or full else max(416, W - 2 * width))
        lines = max(1, (len(w.topRows) + 1) // 2)
        if w.page == "all":
            self.roomHeight = 40 + lines * 47
        self.head = head = round(self.roomHeight * self.span)
        self.foot = foot = 106 if self.preset else round(106 * self.span)
        self.inset = inset = head if self.lapped else 0
        self.bottom = bottom = foot if self.lapped or (full and self.preset) else 0
        dedicated = w.page in ("room", "image", "mix")
        outside = not full and not solo and (dedicated or w.page in ("folded", "map"))
        # Clear the bands even at maximum zoom. The field keeps its centre.
        pad_y = round(40 * (1 - self.span)) if outside or spread else 0
        s.setGeometry(
            self.turnover.field_rect(QRect(lo, head + pad_y, max(1, hi - lo), max(1, H - head - foot - 2 * pad_y)))
        )
        s.setVisible(not full or q < 0.8)
        s.fit()
        # Name the exposed stock separately from the control surfaces.
        # Dedicated leaves reuse their tab when leaving the overview.
        self.supports = {}
        self.shoulders = (spread or w.page in ("room", "image"), spread or w.page == "mix")
        for i, pane in enumerate(w.panes):
            active = wide and (not solo or i == 0)
            # The outer cut travels from the map toward the edge of the desk.
            # Reveal stationary type from the hinge instead of sliding in
            # two full-height lists from beyond the window.
            x = W - width if self.right or i else 0
            pad = 36 if H > 430 else 16
            edge = self.edges[i]
            edge.right = bool(i or self.right)
            edge.setVisible(active and q > 0.98)
            if edge.isVisible():
                edge.setAccessibleName("back to " + (w.history[-1][0] if w.history else "map"))
                edge.setToolTip(edge.accessibleName())
                if edge.start is None and edge.settle.state() != edge.settle.State.Running:
                    edge.place(H)
                edge.raise_()
            top = inset + (6 if edge.right else 42) if spread else pad
            end = bottom + (42 if edge.right else 6) if spread else bottom or pad
            if dedicated:
                if w.page == "mix" and edge.right:
                    end = 44
                elif w.page != "mix" and not edge.right:
                    top = 44
            pane.setGeometry(x + (10 if edge.right else 24), top, width - 34, max(1, H - top - end))
            if q < 1:
                reveal = round(pane.width() * max(0.0, (q - 0.38) / 0.62))
                pane.setMask(QRegion(0 if edge.right else pane.width() - reveal, 0, max(1, reveal), pane.height()))
            elif not full and self.turnover.progress < 1 and pane.geometry().intersects(s.geometry()):
                # The projected field can still occupy part of a new
                # column when moving between compact and spread layouts.
                exposed = QRegion(pane.rect()) - QRegion(s.geometry().translated(-pane.pos()))
                pane.setMask(exposed if not exposed.isEmpty() else QRegion(-1, -1, 1, 1))
            elif not pane.mask().isEmpty():
                pane.clearMask()
            pane.setVisible(active and q > 0.38)
        self.tabs = {}
        if outside or self.splitting:
            # Pair the labels at the projected top and bottom. Their common
            # backing folds under the silhouette instead of chasing yaw.
            points = {pt for _, _, _, face in s.model.faces for pt in face}
            ys = [s.pixel(pt).y() + s.y() for pt in points]
            upper = max(0, min(ys) - 39)
            lower = min(H - 36, max(ys) + 3)
        for i, n in enumerate(CORNERS):
            b = w.buttons[n]
            quick = w.quick[n]
            active = spread or (dedicated and n == w.page) or (self.preset and n == "presets")
            # Keep each name on its old face until the crease passes it.
            covered = (
                self.turnover.progress < 1
                and n in self.turnover.tags
                and self.turnover.cover.contains(self.turnover.tags[n].center())
            )
            b.setVisible((outside or active) and not covered)
            short = w.page == "folded" and k < 0.46
            quick.setVisible(short)
            if not (outside or active):
                continue
            right = i in (1, 2)
            below = i >= 2
            bw = 128 if short else 100
            if n == "presets":
                b.setToolTip("close presets" if w.page == "all" else "open presets")
            if active:
                # The inner pair belongs to the room and preset leaves.
                # The outer pair pulls toward opposite corners of the desk.
                if n == "presets" or (spread and n == "room"):
                    offset = self.printWidth / 2 - 75
                    cx = W / 2 + (-offset if below else offset)
                    cy = H - 18 if below else 18
                    visible = self.preset or self.span > 0.48
                else:
                    outer = width - (width - 86) * q
                    cx = W - outer if below else outer
                    if n == "room":
                        cx = width - 78
                    cy = H - bottom - 18 if below else inset + 18
                    visible = q > 0.5
                if self.splitting:
                    # Same path in reverse. The outer pair rides the side
                    # leaves rather than rushing ahead of their cut edges.
                    t = min(1.0, self.span / 0.46)
                    ox = s.geometry().center().x() + (51.5 if right else -51.5)
                    oy = (lower if below else upper) + 18
                    cx += (ox - cx) * (1 - t)
                    cy += (oy - cy) * (1 - t) ** 2
                    visible = True
                visible = visible or n in self.origins
                b.setVisible(visible and not covered)
                if visible and not covered:
                    self.supports[n] = b
            else:
                pair = [key for key in CORNERS[2 if below else 0 : 4 if below else 2] if key != w.page]
                cx = s.geometry().center().x() + ((bw + 3) * (0.5 if right else -0.5) if len(pair) == 2 else 0)
                cy = lower + 18 if below else upper + 18
                if short:
                    cy = min(H - 48, cy) if below else max(18, cy - 29)
                if not covered:
                    self.tabs[n] = b
            if n in self.origins and q < 1:
                # Keep the selected tag attached throughout the opening.
                start = self.origins[n]
                remaining = (1 - q) / (1 - self.start_open)
                cx += (start.x() - cx) * remaining
                cy += (start.y() - cy) * remaining
            b.setGeometry(round(cx - bw / 2), round(cy - 18), bw, 36)
            quick.setGeometry(round(cx - 64), round(cy + 18), 128, 29)
            if active != b.property("wing"):
                b.setProperty("wing", active)
                b.style().unpolish(b)
                b.style().polish(b)
        for i, b in enumerate(w.topRows):
            cols = min(2, len(w.topRows))
            col = self.printWidth // cols
            line = min(228, col - 22)
            b.setGeometry(
                round(W / 2 + ((i % cols) - 0.5) * col - line / 2),
                37 + 47 * (i // cols),
                line,
                47,
            )
            height = head - b.y()
            if height < 47:
                b.setMask(QRegion(0, 0, line, max(1, height)))
            elif not b.mask().isEmpty():
                b.clearMask()
            b.setVisible(spread and height > 0 and self.span > 0.45)
        # The same widgets, at the same addresses, on every library page.
        dock = (self.preset and q > 0.52) or (spread and self.span > 0.45)
        # Keep the three comparison targets still when the return appears.
        w.revert.setVisible(dock and w.c.comparisonActive)
        w.revert.setGeometry(round(W / 2 + min(135, self.printWidth // 3) - 56), H - 34, 112, 32)
        for row, buttons in enumerate((w.scenes, w.shelf)):
            cell = min(135, self.printWidth // len(buttons))
            for i, b in enumerate(buttons):
                b.setGeometry(round(W / 2 + (i - len(buttons) / 2) * cell), H - foot + 3 + row * 33, cell, 33)
                # Clip both paint and input at the exposed lower cut.
                visible = H - 36 - b.y()
                if visible < b.height():
                    b.setMask(QRegion(0, 0, cell, max(1, visible)))
                elif not b.mask().isEmpty():
                    b.clearMask()
                b.setVisible(dock and visible > 0)
        w.centralWidget().place()
        if self.turnover.isVisible():
            self.turnover.raise_()
            for edge in self.edges:
                edge.raise_()
        w.focusRay.aim()
        self.update()

    def paintEvent(self, event):
        w = self.host
        s = w.stage
        q = self.pose.y()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        bg, text, quiet, bright, dark, mid, accent = s.inks
        world = s.world(self)

        def fill(color, *points, fall=None):
            p.setPen(Qt.NoPen)
            sketch = s.look["finish"] == "retraced"
            p.setBrush(textured(QColor(color).name(), text) if sketch else QColor(color))
            poly = QPolygonF([v if isinstance(v, QPointF) else QPointF(*v) for v in points])
            p.drawPolygon(poly)
            if s.look["finish"] == "screenprint":
                screenprint(p, poly, mid, 44, world)
            if fall:
                shade(p, poly, bg, *fall)
            if sketch and event.rect().intersects(poly.boundingRect().toAlignedRect()):
                p.setPen(QPen(tint(color, quiet, 0.27), 0.7))
                p.setBrush(Qt.NoBrush)
                p.drawPolygon(poly)
                retrace(p, poly, quiet, 86, 0.82)

        # The return starts at the lapel's lower cut. As room opens
        # its paper covers the long fold, leaving just the short pleat.
        lapel = w.centralWidget().lapel().translated(-self.x(), -self.y())
        a, b = lapel[3], lapel[2]
        center = QPointF(s.geometry().center())
        reach = 0 if self.full else (1 - self.span) ** 2
        root = QPointF(W / 2, 44) * (1 - reach) + center * reach
        half = (b.x() - a.x()) * (0.42 - 0.14 * reach)
        left, right = root - QPointF(half, 0), root + QPointF(half, 0)
        # The neck leaves from under the navigation strip, in its shade,
        # and comes forward to the map. The lip that turns it under faces down.
        fill(tint(bg, mid, FACE), a, b, right, left, fall=((a + b) / 2, root))
        fill(tint(bg, mid, DOWN), a, b, b + QPointF(-7, 12), a + QPointF(7, 12))

        def carry(output, a, b, c, d):
            # Bars of ink cross the neck from (a, b) towards (d, c).
            heard = s.level(output)
            if not heard:
                return
            amp, bands = heard
            for n in range(6):
                t = (n / 6 + (0.5 if s.reduced else s.phase * 0.021)) % 1
                band = n % 3
                ink = QColor(SIGNAL[band])
                ink.setAlpha(int((40 + 170 * bands[band]) * sin(pi * t)))
                p.setPen(QPen(ink, 0.8 + (1.3 * bands[band] if output else 0)))
                u, v = a + (d - a) * t, b + (c - b) * t
                bow = QPointF(0, (5 + 9 * bands[band]) * (1 if d.y() > a.y() else -1))
                p.drawPolyline(
                    QPolygonF([u + (v - u) * (i / 12) + bow * sin(pi * i / 12) for i in range(13)])
                )

        carry(False, a, b, right, left)

        # The keel mirrors it from the lower seam to the transport strip.
        keel = w.centralWidget().keel().translated(-self.x(), -self.y())
        a, b = keel[0], keel[1]
        root = QPointF(W / 2, H - 44) * (1 - reach) + center * reach
        half = (b.x() - a.x()) * (0.42 - 0.14 * reach)
        # Below the map the same lip faces up, so it catches the light.
        fill(tint(bg, mid, FACE), a, b, root + QPointF(half, 0), root - QPointF(half, 0), fall=(root, (a + b) / 2))
        fill(tint(bg, mid, UP), a, b, b + QPointF(-7, -12), a + QPointF(7, -12))
        carry(True, root - QPointF(half, 0), root + QPointF(half, 0), b, a)

        def strip(name, rect):
            face = ribbon(rect)
            fill(tint(bg, mid, 0.46), *face)
            if name in CORNERS:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(accent))
                p.drawPolygon(ray_tip(face, CORNERS.index(name)))

        def support(name, button):
            rect = QRectF(button.geometry()).adjusted(-3, 3, 3, -3)
            below = name in ("presets", "mix", "my mix")
            face = ribbon(rect)
            a, b = (face[0], face[1]) if below else (face[3], face[2])
            step = QPointF(-15 if below else 15, -26 if below else 26)
            if self.splitting and self.span < 0.48:
                # The concertina behind the ribbon reaches into the map
                # until the widening side panels take over its attachment.
                t = (1 - self.span / 0.48) ** 2
                root = QPointF(s.geometry().center())
                tip = (a + b) * 0.5 + step
                step += (root - tip) * t
            # The entire long edge turns under the leaf. Two facets fold
            # back across the same diagonal and overlap the paper cut.
            # A support under an upper tag turns down out of the light.
            # Under a lower tag the same fold turns up into it.
            fill(tint(bg, mid, UP if below else DOWN), a, b, b + step, a + step)
            fill(tint(bg, mid, DOWN if below else UP), a, a + step, a + step + QPointF(24, 0))
            if not self.splitting:
                strip(name, rect)

        for name, button in self.supports.items():
            if not self.lapped or name not in ("image", "mix"):
                support(name, button)
        if w.revert.isVisible():
            support("my mix", w.revert)

        def moving_faces():
            if self.splitting:
                for name, button in self.supports.items():
                    strip(name, QRectF(button.geometry()).adjusted(-3, 3, 3, -3))

        def tabs():
            for pair in (("image", "room"), ("presets", "mix")):
                parts = {}
                for name in pair:
                    if name not in self.tabs:
                        continue
                    r = QRectF(self.tabs[name].geometry())
                    if w.quick[name].isVisible():
                        r = r.united(QRectF(w.quick[name].geometry()))
                    parts[name] = r.adjusted(0, 2, 0, -2)
                if not parts:
                    continue
                band = QRectF()
                for rect in parts.values():
                    band = band.united(rect)
                below = pair[0] == "presets"
                y = band.top() + 4 if below else band.bottom() - 4
                x = band.center().x()
                root = s.geometry().center().y()
                half = band.width() / 2
                # One continuous backing sheet per pair, drawn below the
                # actual projected stock, including at grazing angles.
                fill(
                    tint(bg, mid, FACE),
                    (x - half, y),
                    (x + half, y),
                    (x + half * 0.6, root),
                    (x - half * 0.6, root),
                    fall=(QPointF(x, root), QPointF(x, y)),
                )
                for name, rect in parts.items():
                    edge = rect.bottom() if below else rect.top()
                    depth = -22 if below else 22
                    side = 1 if name in ("room", "mix") else -1
                    end = rect.center().x() + side * (rect.width() / 2)
                    fill(
                        tint(bg, mid, UP if side < 0 else DOWN),
                        (end - side * 20, edge + depth),
                        (end + side * 19, edge + depth * 0.34),
                        (end + side * 13, edge + depth * 1.37),
                        (end - side * 16, edge + depth * 1.65),
                    )
                    strip(name, rect)

        if not q:
            moving_faces()
            tabs()
            p.end()
            return

        for i in (0, 1):
            if self.solo and i != self.right:
                continue
            base = tint(bg, bright if not i else quiet, 0.064)
            sign = 1 if i else -1
            x = W if i else 0
            hinge = x - sign * self.widthLeaf
            outer = hinge + sign * (self.widthLeaf - 6) * q
            if self.full:
                fill(base, (hinge, 3), (outer, 14), (outer, H - self.bottom - 17), (hinge, H - self.bottom - 3))
                continue
            side = "mix" if i else "image"
            points = [s.pixel(a) + QPointF(s.pos()) for a in s.form.seams[side]]
            a, b, c, d = sorted(points[:2], key=lambda pt: pt.y()) + sorted(points[2:], key=lambda pt: pt.y())
            # Unfold along the projected seam first. Neither end of the
            # gusset can jump to a window corner on the first frame.
            growth = 1 - max(0.0, 1 - q / 0.38) ** 2
            shoulder = self.inset + (36 if self.shoulders[i] and not i else 5)
            upper = a * (1 - growth) + QPointF(hinge, shoulder) * growth
            lower = b * (1 - growth) + QPointF(hinge, H - self.bottom - (36 if i and self.shoulders[i] else 5)) * growth
            outer = (a.x() + b.x()) * 0.5 * (1 - growth) + outer * growth
            fill(base, a, upper, (outer, upper.y() + 10 * q), (outer, lower.y() - 11 * q), lower, b)
            fill(tint(base, text, 0.066), a, upper, c)
            fill(tint(base, bg, 0.34), b, d, lower)
            if q < 1:
                p.setOpacity(1 - q)
                ridge = (upper.x() + lower.x() + 2 * outer) * 0.25
                fill(
                    tint(base, text, 0.16 * (1 - q)),
                    upper,
                    (ridge, upper.y() + 6 * q),
                    (ridge, lower.y() - 6 * q),
                    lower,
                )
                p.setOpacity(1)
        if (self.span and not self.full) or self.preset:
            # Bind the neck of each return to both ends of its own material
            # seam. Ordering each projected pair prevents a bow tie in orbit.
            for name, extent, direction in (("room", self.head, 1), ("presets", self.foot, -1)):
                if self.preset and name == "room":
                    continue
                points = [s.pixel(pt) + QPointF(s.pos()) for pt in s.form.seams[name]]
                a, b = sorted(points[:2], key=lambda pt: pt.x())
                c, d = sorted(points[2:], key=lambda pt: pt.x())
                edge = 0 if direction == 1 else H
                y = edge + direction * extent
                edge += direction * min(34, extent * 0.42)
                half = (self.printWidth / 2 + 5) * (1 if self.preset else 1 - max(0.0, 1 - self.span / 0.48) ** 2)
                lhs, rhs = W / 2 - half, W / 2 + half
                stock = tint(bg, mid if direction == 1 else bright, 0.15 if direction == 1 else 0.085)
                shoulder = min(6, extent / 4)
                left, right = (lhs, y - direction * shoulder), (rhs, y - direction * shoulder)
                if self.full:
                    fill(
                        stock,
                        left,
                        (lhs + shoulder, H - self.foot),
                        (rhs - shoulder, H - self.foot),
                        right,
                        (rhs - shoulder, edge - 3),
                        (lhs + shoulder, edge - 3),
                    )
                    continue
                fill(
                    stock,
                    left,
                    (lhs + shoulder, edge + direction * 3),
                    (rhs - shoulder, edge + direction * 3),
                    right,
                    b,
                    a,
                )
                fill(tint(stock, text, 0.085), left, a, c)
                fill(tint(stock, text, 0.055), right, d, b)
                fill(tint(stock, mid, 0.21), left, c, d, right)
                fill(stock, left, (lhs + shoulder, y), (rhs - shoulder, y), right)
            if self.lapped:
                # The short side leaves sit above the two long necks. Keep
                # the folds out from under the type on narrow windows.
                for i, name in enumerate(("image", "mix")):
                    if name in self.supports:
                        support(name, self.supports[name])
                    hinge = W - self.widthLeaf if i else self.widthLeaf
                    x = hinge + (1 if i else -1) * (self.widthLeaf - 6) * q
                    fill(
                        tint(bg, quiet if i else bright, 0.064),
                        (x, self.head + (15 if i else 46)),
                        (hinge, self.head + (5 if i else 36)),
                        (hinge, H - self.foot - (36 if i else 5)),
                        (x, H - self.foot - (47 if i else 16)),
                    )
        moving_faces()
        tabs()
        p.end()
