"""The listening sheet. Projection and hit testing use the same pose."""

from pathlib import Path
from PySide6.QtGui import QImage, QRegion
from PySide6.QtCore import QRectF, QTimer
from math import radians, log1p, sin, cos, pi, hypot
from PySide6.QtCore import Qt, QPoint, QPointF, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QColor, QPainter, QPolygonF, QPen, QLinearGradient, QPainterPath
from PySide6.QtWidgets import QWidget
from ..values import VALUES, BY_ID, linked_room
from .form import Form, SPAN
from .pencil import retrace, stock, screenprint
from .amplify import Rise
from .geometry import Camera, lerp, nearest_on_curve


RINGS = [(cos(i * pi / 56), sin(i * pi / 56), 3 * i * pi / 56) for i in range(113)]


def tint(a, b, t):
    return QColor.fromRgbF(*[x * (1 - t) + y * t for x, y in zip(QColor(a).getRgbF(), QColor(b).getRgbF())])


class Stage(QWidget):
    styles = {
        "shape": ["pocket", "sleeve", "pinwheel", "crossing", "moth", "lotus", "fan"],
        "wave": ["rings", "spiral", "ruled", "halftone"],
        # Whether the world behind a screenprint stays put or moves on its own.
        "dots": ["held", "drifting"],
        "finish": [
            "retraced",
            "solid",
            "hairline",
            "hatched",
            "smudged",
            "construction",
            "feathered",
            "wash",
            "screenprint",
        ],
        "texture": ["dye", "selvedge", "stock"],
    }
    pull = Signal(float, bool)
    moved = Signal()
    pointAt = Signal(str)
    heard = Signal()
    # The paper it lays down has changed, so its outline may have too.
    reshaped = Signal()

    def __init__(self, c):
        super().__init__()
        self.c = c
        self.look = {key: c.settings.value(key, choices[0]) for key, choices in self.styles.items()}
        for key, options in self.styles.items():
            if self.look[key] not in options:
                self.look[key] = options[0]
        self.grabGesture(Qt.PinchGesture)
        self.pinch = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("listening room")
        self.camera = Camera()
        self.yaw, self.pitch = 0, 90
        self.opening = 0.0
        self.original = QImage(str(Path(__file__).parents[1] / "listener-moon.png"))
        self.zoom = 1.0
        self.drag = None
        self.calibrate = None
        self.hot = ""
        # Whether the present focus came from the paper or from a row.
        self.field = False
        # Crossing the narrow gap between readings should take the focus
        # straight to the next row, without a detour through the header.
        self.leave_row = QTimer(self)
        self.leave_row.setSingleShot(True)
        self.leave_row.timeout.connect(lambda: self.hover(""))
        self.section = "image"
        self.cached = None
        self.hits = []
        self.wave = []
        self.phase = 0
        self.walls = []
        self.span = c.settings.value("dragSpan", 0, float)
        self.reduced = False
        # Turned down behind a page of words, restored on return.
        self.stage = self  # Rise reads reduced motion from its host's stage.
        self.quiet = Rise(self, self, 180)
        # How far the dot world has moved behind the paper.
        self.drift = QPointF()
        self.outline = QPainterPath()
        self.gray = None
        self.turn = QVariantAnimation(self)
        self.turn.setDuration(310)
        self.turn.setEasingCurve(QEasingCurve.InOutCubic)
        self.turn.setStartValue(0.0)
        self.turn.setEndValue(1.0)
        self.turn.valueChanged.connect(self.rotate)
        c.waveFrame.connect(self.listen)
        # Controller emits mixChanged for full and gesture-only edits.
        c.mixChanged.connect(self.redraw)
        self.redraw()

    def redraw(self):
        c = self.c
        state = (c.preset.document(), c.unifiedView, tuple(self.look.values()))
        if getattr(self, "state", None) == state:
            self.update()
            return
        self.state = state
        self.form = Form(
            {v.id: v.get(c) for v in VALUES},
            micro=c.microRoom,
            linked=linked_room(c),
            placement=c.placementOn,
            reflections=c.reflectionsOn,
        )
        self.form.shape = self.look["shape"]
        self.form.r.update({"soft-" + name: c.boundaries[6 + i] * 100 for i, name in enumerate(c.faces)})
        self.form.stereo = not c.placementOn or c.placementAmount == 0
        self.form.opening = self.opening
        self.model = self.form.fold()
        self.update()

    def listen(self, frame):
        if self.isVisible() and self.isActiveWindow():
            if not self.reduced:
                self.phase += 0.095
            self.wave = frame
            self.update()
            self.heard.emit()

    def world(self, widget):
        """Where the dot world starts for one widget.

        The dots hold their place on the screen where the system says where
        the window is, and in the window where it does not. Drift is the
        distance the world itself has moved.
        """
        return self.drift - QPointF(widget.mapToGlobal(QPoint()))

    def lined(self):
        """Whether this finish draws edges at all, or leaves form to tone."""
        return self.look["finish"] not in ("solid", "smudged", "feathered")

    def level(self, output):
        """Loudness and three band levels of one bus, or None in silence."""
        wave = self.wave
        if len(wave) < 6 or not (self.c.liveOn or self.c.playing):
            return None
        j = 3 if output else 0
        if wave[j] < 0.0001:
            return None
        bands = wave[-6 + j :][:3] if len(wave) in (12, 30) else [wave[j]] * 3
        return min(1.0, log1p(80 * wave[j]) / 3), [min(1.0, log1p(80 * b) / 3) for b in bands]

    def view(self, yaw, pitch):
        self.turn.stop()
        self.first = (self.yaw, self.pitch, self.zoom)
        self.last = (yaw, pitch, 1.0)
        if self.reduced:
            self.rotate(1.0)
        else:
            self.turn.start()

    def rotate(self, t):
        self.yaw, self.pitch, self.zoom = [a + (b - a) * t for a, b in zip(self.first, self.last)]
        self.fit()
        self.moved.emit()
        self.update()

    def pixel(self, pt):
        return QPointF(*self.camera.project(pt)[:2])

    def pose(self, k):
        self.opening = k
        self.form.opening = k
        self.model = self.form.fold()
        self.cached = None
        self.fit()
        self.update()

    def fit(self):
        # Hold scale while dragging. Account for tall projected walls and the diagonal in orbit.
        padding = 1 + 0.30 * abs(sin(radians(2 * self.yaw))) + 0.20 * (1 - sin(radians(self.pitch)))
        self.camera.scale = max(
            0.1,
            self.zoom
            * min(self.width(), self.height())
            / (602 * (1 + (padding * SPAN.get(self.look["shape"], 1) - 1) * self.opening)),
        )
        self.camera.cx = self.width() / 2
        self.camera.cy = self.height() / 2
        self.camera.yaw = self.yaw + 31 * (1 - self.opening)
        self.camera.pitch = 90 + (self.pitch - 90) * self.opening

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self.draw(p)
        finally:
            p.end()

    def draw(self, p):
        self.fit()
        p.setRenderHint(QPainter.Antialiasing)
        key = (
            self.model.faces,
            self.form.floor,
            tuple(self.look.values()),
            tuple(self.form.r["soft-" + name] for name in self.c.faces),
            self.camera.yaw,
            self.camera.pitch,
            self.camera.scale,
            self.width(),
            self.height(),
            self.hot if self.hot.startswith("wall-") or self.hot in ("room-size", "reflections", "softness") else "",
            tuple(self.inks),
            self.devicePixelRatioF(),
        )
        if key != self.cached:
            from PySide6.QtGui import QPixmap

            scale = self.devicePixelRatioF()
            self.paper = QPixmap(round(self.width() * scale), round(self.height() * scale))
            self.paper.setDevicePixelRatio(scale)
            self.paper.fill(Qt.transparent)
            stock = QPainter(self.paper)
            try:
                self.paint_stock(stock)
            finally:
                stock.end()
            self.cached = key
            self.gray = None
            self.reshaped.emit()
        p.drawPixmap(0, 0, self.paper)
        hush = self.quiet.amount
        if hush:
            if self.gray is None:
                image = self.paper.toImage()
                gray = image.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_ARGB32)
                gray.setAlphaChannel(image.convertToFormat(QImage.Format_Alpha8))
                gray.setDevicePixelRatio(image.devicePixelRatio())
                self.gray = gray
            p.setOpacity(0.72 * hush)
            p.drawImage(0, 0, self.gray)
            p.setOpacity(1)
        if self.look["finish"] == "screenprint":
            # One pass over the whole silhouette. The dots are the same
            # under every facet, so no fold can carry them along.
            screenprint(p, self.outline, self.graphite, 40, self.world(self))
        self.paint_controls(p)
        if hush:
            # The veil lies on the paper only. Nothing stands behind it now.
            veil = QColor(self.inks[0])
            veil.setAlphaF(0.3 * hush)
            p.setPen(Qt.NoPen)
            p.fillPath(self.outline, veil)

    def paint_stock(self, p):
        bg, text, quiet, bright, dark, mid, accent = self.inks
        p.setRenderHint(QPainter.Antialiasing)
        pencil = self.look["finish"] != "solid"
        self.walls = []
        self.sheet = QPolygonF([self.pixel(a) for a in self.form.floor])
        self.ground = tint(text, bright, 0.29) if pencil else tint(bg, dark, 0.85)
        self.graphite = QColor(dark if pencil else text)
        self.direct = tint(accent, "#670702", 0.58) if pencil else QColor(accent)
        p.setPen(Qt.NoPen)
        sketch = self.look["finish"] == "retraced"
        p.setBrush(stock(self.ground.name(), dark) if sketch else self.ground)
        p.drawPolygon(self.sheet)
        if sketch:
            retrace(p, self.sheet, dark, 174)
        # Everything the stage lays down, wound one way so overlaps stay filled.
        self.outline = QPainterPath()
        self.outline.setFillRule(Qt.WindingFill)

        def lay(poly):
            points = list(poly)
            turn = sum(a.x() * b.y() - b.x() * a.y() for a, b in zip(points, points[1:] + points[:1]))
            self.outline.addPolygon(poly if turn >= 0 else QPolygonF(points[::-1]))
            self.outline.closeSubpath()

        lay(self.sheet)
        for _name, i, light, points in self.model.faces:
            poly = QPolygonF([self.pixel(pt) for pt in points])
            lay(poly)
            self.walls.append((poly, self.c.faces[i]))
            softness = self.form.r["soft-" + self.c.faces[i]] / 100
            color = tint(mid, bright, 0.76 if i < 2 else 0.12)
            color = tint(color, dark, 0.13 * softness)
            if pencil:
                color = tint(color, text, 0.33)
            color = tint(color, text if light > 0 else bg, abs(light))
            if self.hot in ("wall-" + self.c.faces[i], "room-size", "reflections", "softness"):
                color = tint(color, accent, 0.18)
            p.setPen(QPen(tint(color, bg, 0.36), 0.65) if pencil and self.lined() else Qt.NoPen)
            finish = self.look["finish"]
            if finish == "wash":
                # Colour stops short of every edge and leaves a rim of paper.
                p.setBrush(tint(color, self.ground, 0.74))
                p.drawPolygon(poly)
                # The mean of the corners lies inside every fold, triangles included.
                centre = QPointF(sum(pt.x() for pt in poly) / len(poly), sum(pt.y() for pt in poly) / len(poly))
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawPolygon(QPolygonF([centre + (pt - centre) * 0.84 for pt in poly]))
            else:
                p.setBrush(color)
                p.drawPolygon(poly)
            if sketch:
                retrace(p, poly, bg, 144, 0.88)
            elif finish == "hatched" and light < 0:
                # Shade is laid in strokes, closer together where it is deeper.
                p.save()
                p.setClipRegion(QRegion(poly.toPolygon()))
                r = poly.boundingRect()
                depth = min(1.0, -light * 1.5)
                stroke = QColor(self.graphite)
                stroke.setAlpha(int(50 + 120 * depth))
                p.setPen(QPen(stroke, 0.7))
                x = r.left() - r.height()
                while x < r.right():
                    p.drawLine(QPointF(x, r.bottom()), QPointF(x + r.height() * 0.8, r.top()))
                    x += 7.5 - 5 * depth
                p.restore()
            elif finish == "smudged":
                # Blended with a stump: each face deepens towards one corner.
                r = poly.boundingRect()
                blend = QLinearGradient(r.topLeft(), r.bottomRight())
                veil = QColor(self.graphite)
                veil.setAlphaF(0)
                blend.setColorAt(0, veil)
                veil.setAlphaF(0.42 if light < 0 else 0.13)
                blend.setColorAt(1, veil)
                p.setPen(Qt.NoPen)
                p.setBrush(blend)
                p.drawPolygon(poly)
            elif finish == "feathered":
                # Several light passes of the pencil in place of one line.
                for k in range(3):
                    retrace(p, poly.translated(0.9 * k - 0.9, 0.7 * k - 0.7), self.graphite, 58, 1.5 + 0.9 * k)
            if light in (0.15, -0.22):
                p.save()
                p.setClipRegion(QRegion(poly.toPolygon()))
                mode = self.look["texture"]
                ink = QColor(text)
                ink.setAlpha(50 if mode == "stock" else 28)
                p.setPen(QPen(ink, 0.68))
                for j in range(1, 12 if mode == "selvedge" else 24):
                    t = j / 24
                    a = poly[0] * (1 - t) + poly[1] * t
                    b = poly[3] * (1 - t) + poly[2] * t
                    f = 0.07 if mode == "selvedge" else 0.24 + 0.17 * sin(42 * j)
                    p.drawLine(a + (b - a) * f, a + (b - a) * (f + 0.04 + 0.16 * softness))
                p.restore()
        if self.look["finish"] == "construction":
            # The draughtsman's guide lines run on past every corner.
            guide = QColor(self.graphite)
            guide.setAlpha(84)
            p.setPen(QPen(guide, 0.7))
            for poly in [self.sheet, *(wall for wall, _ in self.walls[::2])]:
                points = list(poly)
                for a, b in zip(points, points[1:] + points[:1]):
                    d = b - a
                    length = hypot(d.x(), d.y())
                    if length > 40:
                        u = d / length
                        p.drawLine(a - u * 13, b + u * 13)

    def paint_controls(self, p):
        tip = self.pixel(self.model.marks["source"])
        origin = self.pixel(self.model.marks["listener"])
        cam = self.camera
        r = self.form.r
        # A still contour shows the setting, even in silence. Meter ink
        # below remains driven exclusively by live samples.
        widths = ("low-width", "mid-width", "high-width")
        if self.opening > 0 and (
            self.hot in widths
            or self.hot in ("focus", "source-spread", "widening", "final-width", "breadth")
            or self.section == "mix"
        ):
            p.save()
            p.setClipRegion(QRegion(self.sheet.toPolygon()))
            p.setBrush(Qt.NoBrush)
            # Orthographic projection is affine. Project the two ends and
            # the two local unit vectors once for all three contours.
            right, up, _ = cam.axes()
            dx = QPointF(right[0], -up[0]) * cam.scale
            dy = QPointF(right[1], -up[1]) * cam.scale
            for i, key in enumerate(widths):
                ink = QColor(
                    ("#a94722", "#6a428e", "#037178")[i]
                    if self.look["finish"] != "solid"
                    else ("#ffc183", "#e1baff", "#8ef4e8")[i]
                )
                ink.setAlpha(round(self.opening * (200 if self.hot == key else 82)))
                p.setPen(QPen(ink, 1.35 if self.hot == key else 0.85))
                source = 0.68 + r["source-spread"] / 210
                listener = 1.68 - r["focus"] / 100 + r["widening"] / 260
                radius = (54 + 32 * i) * (0.25 + r[key] / 135) * (0.45 + r["final-width"] / 180)
                mid = (origin + tip) * 0.5
                along = (tip - origin) * 0.5 + dy * (19 + i * 14)
                wide = dx * (radius * ((listener + source) * 0.5 + r["breadth"] / 260))
                taper = dx * (radius * (source - listener) * 0.5)
                path = [
                    QPointF(
                        mid.x() + along.x() * y + x * (wide.x() + taper.x() * y),
                        mid.y() + along.y() * y + x * (wide.y() + taper.y() * y),
                    )
                    for x, y, _ in RINGS
                ]
                p.drawPolyline(QPolygonF(path))
            p.restore()
        if len(self.wave) >= 6 and (self.c.liveOn or self.c.playing):
            p.save()
            p.setClipRegion(QRegion(self.sheet.toPolygon()))
            p.setBrush(Qt.NoBrush)
            inks = (
                ("#a94722", "#a23767", "#6a428e", "#30458f", "#037178")
                if self.look["finish"] != "solid"
                else ("#ffc183", "#ffa2bc", "#e1baff", "#a5ccff", "#8ef4e8")
            )
            kind = self.look["wave"]
            if kind != "rings":
                self.pattern(p, kind, tip, inks)
            for j in (0, 3) if kind == "rings" else ():
                rms, balance, width = self.wave[j : j + 3]
                if rms < 0.0001:
                    continue
                bands = self.wave[-6 + j :][:3] if len(self.wave) in (12, 30) else [rms] * 3
                for i, col in enumerate(inks):
                    amp = min(1.0, log1p(80 * bands[i // 2]) / 3)
                    ink = QColor("#dc3746" if self.c.recording else col if j else self.graphite)
                    ink.setAlpha(int((65 + 180 * amp) * (1 if j else 0.55)))
                    p.setPen(QPen(ink, 1.36 if j else 0.62))
                    pts = []
                    scale = cam.scale * (21 + i * 28 + 9 * bool(j) + amp * 19) * self.form.radius / 186
                    spread = (1 + width * 0.36 + r["breadth"] * 0.0017) if j else 1
                    if j:
                        spread *= 0.55 + 0.0045 * r[widths[i // 2]]
                    pitch = sin(radians(cam.pitch))
                    cy = tip.y() + i * 8 * self.opening * pitch * cam.scale
                    cx = tip.x()
                    # The output is a loaded brush. Its nib turns as it
                    # travels, so the stroke swells and thins around the ring.
                    nib = (0.5 + 2.3 * amp) if j else 0
                    inner = []
                    for x, y, offset in RINGS:
                        radius = scale * (
                            1
                            + 0.058 * sin(offset + self.phase + i)
                            + 0.023 * sin(3 * offset + i)
                            + 0.012 * sin(6 * offset - self.phase)
                        )
                        if nib:
                            half = nib * (0.16 + 0.84 * abs(sin(offset / 3 + 0.35 * self.phase + 0.9 * i)))
                            inner.append(
                                QPointF(
                                    cx + (radius - half) * (spread * x + 0.36 * balance),
                                    cy + 0.88 * (radius - half) * y * pitch,
                                )
                            )
                            radius += half
                        pts.append(QPointF(cx + radius * (spread * x + 0.36 * balance), cy + 0.88 * radius * y * pitch))
                    if nib:
                        # Each line leaves the colour of the one before it.
                        trail = QColor("#dc3746" if self.c.recording else inks[i - 1] if i else self.graphite)
                        trail.setAlpha(int(40 + 70 * amp))
                        p.setPen(QPen(trail, 0.7))
                        p.drawPolyline(QPolygonF(inner).translated(0, -2.5 - 3 * amp))
                        p.setPen(Qt.NoPen)
                        p.setBrush(ink)
                        p.drawPolygon(QPolygonF(pts + inner[::-1]))
                        p.setBrush(Qt.NoBrush)
                    else:
                        p.drawPolyline(QPolygonF(pts))
            washes = {}
            if len(self.wave) >= 24:
                for i in range(6):
                    travel, contact, energy = self.wave[6 + 3 * i : 9 + 3 * i]
                    if energy <= 0:
                        continue
                    seam_name = ("image", "mix", "room", "presets", "room", "presets")[i]
                    seam = self.form.seams[seam_name]
                    edge = self.pixel(lerp(*seam[:2], contact if i < 4 else 0.63))
                    u = 0.52 if self.reduced else self.phase / max(0.14, travel * 34) % 1
                    color = QColor(self.direct)
                    color.setAlpha(min(210, int(144 * log1p(100 * energy))))
                    p.setPen(QPen(color, 1.5))
                    p.drawLine(edge + (origin - edge) * u, edge + (origin - edge) * (u * 0.81))
                    wall = self.c.faces[("image", "mix", "room", "presets").index(seam_name)]
                    beat = 0.72 if self.reduced else 0.55 + 0.45 * sin(self.phase * 1.7 - i)
                    washes[wall] = max(washes.get(wall, (0, inks[0])), (min(74, 30 * log1p(100 * energy)) * beat, inks[(2 * i) % 5]))
            p.restore()
            # A wall takes a wash of colour while its reflection is heard.
            p.setPen(Qt.NoPen)
            for poly, name in self.walls:
                if name in washes:
                    wash = QColor(washes[name][1])
                    wash.setAlpha(int(washes[name][0]))
                    p.setBrush(wash)
                    p.drawPolygon(poly)
        self.hits = []
        p.setPen(QPen(self.graphite, 1))
        ground = self.pixel((*self.model.marks["source"][:2], 0))
        if (ground - tip).manhattanLength() > 4:
            p.drawLine(tip, ground)
            self.mark(p, ground, 4, False)
        for g in self.model.grips:
            active = g.value == self.hot
            if g.id != "dart":
                if self.opening < 0.98 or (g.value == "room-size" and not self.c.wallCount):
                    continue
                # An invisible target used to steal orbits. A dedicated leaf
                # exposes its own grips. The overview keeps only the paired
                # width and breadth grips plus the control under inspection.
                if not (
                    active
                    or g.part == self.section
                    or (self.section in ("map", "all", "alone") and g.id.startswith(("width-", "breadth-")))
                ):
                    continue
            q = self.pixel(g.point)
            if g.id != "dart":
                self.mark(p, q, 5 if active else 3.7, active and g.id not in ("floor", "ceiling"))
            self.hits.append((q, g))
        p.setPen(Qt.NoPen)
        p.setBrush(self.direct)
        size = 10 if self.hot in ("azimuth", "elevation", "pan") else 8
        p.drawPolygon(
            QPolygonF([tip + QPointF(0, -size), tip + QPointF(size, 0.86 * size), tip + QPointF(-size, 0.86 * size)])
        )
        ink = self.direct if self.c.mono or self.hot == "focus" else self.graphite
        if ink != getattr(self, "moon_ink", None):
            self.moon_ink = ink
            self.moon = self.original.copy()
            brush = QPainter(self.moon)
            brush.setCompositionMode(QPainter.CompositionMode_SourceIn)
            brush.fillRect(self.moon.rect(), ink)
            brush.end()
        w = min(54, max(33, cam.scale * 54))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(origin.x() - w / 2, origin.y() - w * 0.45, w, w * 0.9), self.moon)
        if self.form.stereo and len(self.wave) >= 6 and (self.c.liveOn or self.c.playing):
            for sign in (-1, 1):
                gain = min(1.0, log1p(80 * self.wave[3] * max(0, 1 + sign * self.wave[4])) / 3)
                p.setPen(QPen(self.direct, 1 + 2 * gain))
                p.drawLine(origin + QPointF(sign * 22, 0), origin + QPointF(sign * (22 + gain * 60), 0))

    def pattern(self, p, kind, tip, inks):
        """The other ways of drawing the same two buses on the floor."""
        cam = self.camera
        heard = self.level(True)
        source = self.level(False)
        pitch = max(0.2, 0.88 * sin(radians(cam.pitch)))
        unit = cam.scale * self.form.radius / 186
        phase = self.phase
        width = self.wave[5]
        spread = 1 + width * 0.36 + self.form.r["breadth"] * 0.0017
        # These patterns lie on the floor, so they start where the source
        # stands on it. A raised source cannot carry them off the sheet.
        tip = self.pixel((*self.model.marks["source"][:2], 0))
        # Each bus leans towards its louder channel, as the rings do.
        lean = {False: 0.36 * self.wave[1], True: 0.36 * self.wave[4]}

        def ink(i, alpha):
            colour = QColor("#dc3746" if self.c.recording else inks[i])
            colour.setAlpha(int(alpha))
            return colour

        def far(x, y, wide, side):
            dx, dy = (x - tip.x()) / wide, (y - tip.y()) / pitch
            return hypot(dx - side * hypot(dx, dy), dy) / unit

        def trace(alpha):
            # The input stays in graphite, or red while recording, as with rings.
            colour = QColor("#dc3746" if self.c.recording else self.graphite)
            colour.setAlpha(int(alpha))
            return colour

        def strength(level, distance, span):
            # A band is drawn where it travels, and never weaker than the
            # whole signal allows, so any audible sound leaves a mark.
            amp, bands = level
            return max(bands[min(2, int(distance / span))], 0.6 * amp)

        buses = ((False, source), (True, heard))
        if kind == "spiral":
            # One unbroken line. It turns slowly, so it seems to keep arriving.
            for output, level in buses:
                if not level:
                    continue
                amp, bands = level
                points = []
                for k in range(361):
                    angle = k * pi / 36
                    radius = unit * (9 + angle * 4.9) * (1 + (0.045 * sin(3 * angle + phase) if output else 0))
                    turn = angle - phase * 0.3
                    points.append(
                        QPointF(
                            tip.x() + radius * ((spread if output else 1) * cos(turn) + lean[output]),
                            tip.y() + radius * sin(turn) * pitch,
                        )
                    )
                if not output:
                    p.setPen(QPen(trace(60 + 90 * amp), 0.6))
                    p.drawPolyline(QPolygonF(points))
                    continue
                for i in range(5):
                    band = max(bands[i // 2], 0.6 * amp)
                    p.setPen(QPen(ink(i, 90 + 150 * band), 0.9 + 2.1 * band, Qt.SolidLine, Qt.RoundCap))
                    p.drawPolyline(QPolygonF(points[i * 72 : i * 72 + 73]))
        elif kind == "ruled":
            # Engraver's rules across the sheet, lifted where the wave passes.
            # Fine graphite rules carry the input between the coloured ones.
            rect = self.sheet.boundingRect()
            for output, level in buses:
                if not level:
                    continue
                amp = level[0]
                wide = spread if output else 1
                y = rect.top() + (4 if output else 8.5)
                while y < rect.bottom():
                    points = []
                    for j in range(37):
                        x = rect.left() + rect.width() * j / 36
                        distance = far(x, y, wide, lean[output])
                        fall = max(0.0, 1 - distance / 175)
                        lift = unit * (1.5 + (9 if output else 5) * strength(level, distance, 58)) * fall
                        points.append(QPointF(x, y + lift * sin(distance / 8 - phase)))
                    if output:
                        row = min(4, int(abs(y - tip.y()) / (unit * pitch * 38)))
                        p.setPen(QPen(ink(row, 70 + 130 * amp), 0.7 + 0.5 * amp))
                    else:
                        p.setPen(QPen(trace(45 + 75 * amp), 0.55))
                    p.drawPolyline(QPolygonF(points))
                    y += 9 if output else 18
        elif kind == "halftone":
            # A screen of dots that swell as the wave crosses them. The
            # input prints a finer graphite screen in the gaps between.
            rect = self.sheet.boundingRect()
            step = 9
            p.setPen(Qt.NoPen)
            for output, level in buses:
                if not level:
                    continue
                amp = level[0]
                wide = spread if output else 1
                screens = [QPainterPath() for _ in range(5)]
                row = 0
                y = rect.top() + (3 if output else 3 + step * 0.435)
                while y < rect.bottom():
                    x = rect.left() + (step / 2 if (row % 2) == output else 0)
                    while x < rect.right():
                        distance = far(x, y, wide, lean[output])
                        fall = max(0.0, 1 - distance / 180)
                        swell = 0.5 + 0.5 * sin(distance / 9 - phase)
                        size = (0.9 + (3.3 if output else 1.5) * strength(level, distance, 60)) * swell * fall
                        if size > 0.35:
                            screens[min(4, int(distance / 36)) if output else 0].addEllipse(QPointF(x, y), size, size)
                        x += step
                    y += step * 0.87
                    row += 1
                for i, screen in enumerate(screens):
                    p.setBrush(ink(i, 110 + 120 * amp) if output else trace(70 + 90 * amp))
                    p.drawPath(screen)
            p.setBrush(Qt.NoBrush)

    def mark(self, p, q, s, active):
        p.setBrush(self.graphite if active else Qt.NoBrush)
        p.drawPolygon(QPolygonF([q + QPointF(x * s, y * s) for x, y in [(1, 0), (0, 1), (-1, 0), (0, -1)]]))

    def wall(self, pt):
        return next((name for poly, name in reversed(self.walls) if poly.containsPoint(pt, Qt.OddEvenFill)), None)

    def pick(self, pt):
        nearby = [((pt - q).manhattanLength(), g) for q, g in self.hits]
        return min(nearby, key=lambda pair: pair[0])[1] if nearby and min(d for d, g in nearby) < 14 else None

    def hover(self, value, field=True):
        self.leave_row.stop()
        self.field = field
        if value != self.hot:
            self.hot = value
            self.pointAt.emit(value)
            self.update()

    def leaveEvent(self, e):
        if not self.drag:
            self.hover("")

    def event(self, e):
        from PySide6.QtCore import QEvent

        if e.type() == QEvent.Gesture:
            gesture = e.gesture(Qt.PinchGesture)
            if gesture:
                v = BY_ID["final-width"]
                if gesture.state() == Qt.GestureStarted:
                    self.finish(True)
                    self.pinch = v.get(self.c)
                    self.c.gesture(True)
                if self.pinch is not None:
                    v.set(self.c, self.pinch * gesture.totalScaleFactor())
                    if gesture.state() in (Qt.GestureFinished, Qt.GestureCanceled):
                        if gesture.state() == Qt.GestureCanceled:
                            self.c.cancelGesture()
                        else:
                            self.c.gesture(False)
                        self.pinch = None
                return True
        return super().event(e)

    def pull_span(self):
        return max(66, min(self.width(), self.height()) * 0.26)

    def pull_fraction(self, delta):
        # Follow the projected tip during travel. A large window should
        # not require a proportionally longer reach to commit the opening.
        return min(1.0, hypot(delta.x(), delta.y()) / self.pull_span())

    def room_release(self, amount):
        span = self.pull_span()
        return min(1.0, amount * span / min(185, span))

    def mousePressEvent(self, e):
        self.turn.stop()
        if self.drag:
            return self.finish(True)
        if self.calibrate:
            self.drag = ("calibration", e.position())
            return
        self.fine = e.button() == Qt.RightButton
        self.previous = e.position()
        self.displacement = QPointF()
        if e.button() == Qt.MiddleButton:
            self.drag = ("middle", e.position(), self.yaw, self.pitch)
            return
        pt = e.position()
        for modifier, key in [
            (Qt.ControlModifier, "focus"),
            (Qt.AltModifier, "low-bypass"),
            (Qt.ShiftModifier, "elevation"),
        ]:
            if e.modifiers() & modifier:
                self.drag = ("modifier", pt, key, BY_ID[key].get(self.c))
                self.c.gesture(True)
                return
        g = self.pick(pt)
        name = self.wall(pt)
        if not g and not self.outline.contains(pt):
            # Off the map's own paper. Whatever lies behind takes the press,
            # so the neck and the leaves still carry the window.
            return e.ignore()
        if not g and self.opening < 1 and (pt - self.pixel(self.form.listener)).manhattanLength() > 20:
            self.drag = ("open", pt, name)
            return
        if not g and name:
            i = self.c.faces.index(name)
            self.form_origin = self.c.breadth, self.c.room
            self.drag = ("wall", pt, i, self.c.boundaries[i], self.c.reflectionDb)
            self.axis = None
            self.c.gesture(True)
        elif not g and (pt - self.pixel(self.model.marks["listener"])).manhattanLength() > 16:
            self.drag = ("orbit", pt, self.yaw, self.pitch)
        elif not g:
            self.drag = ("mono", pt, self.c.focus)
            self.c.gesture(True)
            self.c.setMono(True)
        else:
            self.hover(g.value)
            self.drag = ("edit", pt, g, self.pixel(g.point), BY_ID[g.value].get(self.c))
            self.c.gesture(True)

    def mouseMoveEvent(self, e):
        pt = e.position()
        if not self.drag:
            g = self.pick(pt)
            self.setCursor(Qt.OpenHandCursor if g else Qt.ArrowCursor)
            name = self.wall(pt)
            near = (pt - self.pixel(self.form.listener)).manhattanLength() < 21
            return self.hover(
                g.value
                if g
                else ("room-size" if linked_room(self.c) else "wall-" + name)
                if name
                else "focus"
                if near
                else ""
            )
        if self.drag[0] == "open":
            d = pt - self.drag[1]
            amount = self.pull_fraction(d)
            self.pull.emit(amount, False)
            return
        if self.drag[0] == "calibration":
            return
        delta = pt - self.drag[1]
        if self.fine:
            delta *= 0.25
        if self.drag[0] == "modifier":
            v = BY_ID[self.drag[2]]
            v.set(self.c, self.drag[3] - delta.y() * (v.high - v.low) / (self.span or 300))
            return
        if self.drag[0] == "mono":
            if delta.manhattanLength() > 3:
                self.c.setMono(False)
                self.hover("focus")
                self.c.setFocus(max(0, min(1, self.drag[2] + (delta.x() - delta.y()) / (self.span or 220))))
            return
        if self.drag[0] == "middle":
            if delta.manhattanLength() < 4:
                return
            self.drag = ("orbit", *self.drag[1:])
        if self.drag[0] == "wall":
            _, start, i, size, level = self.drag
            vec = start - self.pixel(self.model.marks["listener"])
            vec /= max(1, hypot(vec.x(), vec.y()))
            radial = QPointF.dotProduct(delta, vec)
            across = QPointF.dotProduct(delta, QPointF(-vec.y(), vec.x()))
            if not self.axis:
                if delta.manhattanLength() < 4:
                    return
                self.axis = "size" if abs(radial) > abs(across) else "reflection"
            if self.c.wallCount == 0:
                self.c.setMap(
                    max(0, min(1, self.form_origin[0] + delta.x() / 240)),
                    max(0, min(1, self.form_origin[1] - delta.y() / 240)),
                )
            elif self.axis == "size":
                key = "room-size" if linked_room(self.c) else "wall-" + self.c.faces[i]
                self.hover(key)
                value = BY_ID[key]
                value.set(
                    self.c,
                    (2 if key == "room-size" else 1) * size + radial * (value.high - value.low) / (self.span or 530),
                )
            else:
                self.hover("reflections")
                BY_ID["reflections"].set(self.c, level + 45 * across / (self.span or 300))
            return
        if self.drag[0] == "orbit":
            self.yaw = self.drag[2] + delta.x() * 0.4
            self.pitch = max(5, min(90, self.drag[3] + delta.y() * 0.35))
            self.fit()
            self.moved.emit()
            self.update()
            return
        _, _, g, start, before = self.drag
        v = BY_ID[g.value]
        gain = 0.25 if self.fine else 1.0
        if e.modifiers() & Qt.ShiftModifier:
            gain *= 0.1
        self.displacement += (pt - self.previous) * gain
        self.previous = pt
        delta = self.displacement
        target = start + delta
        if g.id == "dart" and g.value == "pan":
            v.set(self.c, before + delta.x() * 200 / (self.span or self.width() * 0.65))
        elif g.also:
            h = self.form.r["elevation"]
            # A fixed elevation gives a radial curve for each bearing.
            angle, _ = nearest_on_curve(self.camera, g.curve, target.x(), target.y(), -180, 180)
            for _ in range(3):
                dist, _ = nearest_on_curve(
                    self.camera, lambda d, angle=angle: g.curve(angle, d), target.x(), target.y(), 1, 6, 32
                )
                angle, _ = nearest_on_curve(
                    self.camera, lambda a, dist=dist: g.curve(a, dist), target.x(), target.y(), -180, 180
                )
            if abs(h) < 89:
                self.c.placeSource(angle, dist)
        else:
            span = 0
            if g.curve:
                number, span = nearest_on_curve(self.camera, g.curve, target.x(), target.y(), v.low, v.high)
            if self.span and g.id != "dart":
                number = before + (delta.x() - delta.y()) * (v.high - v.low) / self.span
            elif span < 12 or not g.curve:
                number = before + (delta.x() - delta.y()) * (v.high - v.low) / 200
            v.set(self.c, number)

    def finish(self, cancel=False):
        if not self.drag:
            return
        mode = self.drag[0]
        if mode == "wall":
            self.drag_face = self.drag[2]
        if mode == "orbit" and cancel:
            self.yaw, self.pitch = self.drag[2:]
            self.fit()
            self.moved.emit()
        front = mode == "open" and self.drag[2] == "front"
        self.drag = None
        if mode == "open":
            amount = self.room_release(self.opening) if front else self.opening
            self.pull.emit(0.0 if cancel else amount if self.opening > 0.03 else 1.0, True)
            return
        if mode == "middle" and not cancel:
            self.cycle()
        if mode == "wall" and not cancel and not self.axis:
            i = self.drag_face
            n = (round(self.c.boundaries[6 + i] * 4) + 1) % 5 / 4
            if self.c.wallCount:
                self.c.editWall(i, self.c.boundaries[i], n)
            else:
                self.c.setSoftness(n)
        if mode in ("edit", "wall", "mono", "modifier"):
            if cancel:
                self.c.cancelGesture()
            else:
                self.c.gesture(False)
        if mode == "mono":
            self.c.setMono(False)
        self.redraw()

    def mouseReleaseEvent(self, e):
        if self.calibrate and self.drag and self.drag[0] == "calibration":
            d = e.position() - self.drag[1]
            self.calibrate(hypot(d.x(), d.y()))
        self.finish()

    def cycle(self):
        views = [(0, 90), (-24, 52), (0, 12), (90, 6)]
        pose = (self.yaw, self.pitch)
        self.view(*views[(views.index(pose) + 1) % 4] if pose in views else views[0])

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_V:
            self.cycle()
        elif k in (Qt.Key_Up, Qt.Key_Down):
            BY_ID["reflections"].nudge(self.c, 1 if k == Qt.Key_Up else -1)
        elif k in (Qt.Key_Left, Qt.Key_Right):
            BY_ID["room-size"].nudge(self.c, 1 if k == Qt.Key_Right else -1)
        else:
            super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        g = self.pick(e.position())
        if g and g.id == "dart" and g.value == "pan":
            self.c.setPan(0.0)
        elif g and g.id == "dart":
            self.c.restore(["azimuth", "distance", "elevation"])
        elif g:
            from ..values import restore

            restore(self.c, BY_ID[g.value])
        elif self.wall(e.position()):
            if e.button() == Qt.RightButton:
                self.c.restore(["walls", "softness"])
            else:
                self.mousePressEvent(e)
        elif (self.pixel(self.model.marks["listener"]) - e.position()).manhattanLength() < 16:
            self.c.restore(["focus"])
        else:
            self.view(0, 90)

    def wheelEvent(self, e):
        pt = e.position()
        g = self.pick(pt)
        name = self.wall(pt)
        step = e.angleDelta().y() / 120
        fine = e.buttons() & Qt.RightButton
        if self.drag:
            mode = self.drag[0]
            if mode == "edit":
                g = self.drag[2]
                name = None
            elif mode == "wall":
                g = None
                name = self.c.faces[self.drag[2]]
            elif mode == "mono":
                BY_ID["focus"].nudge(self.c, step * (1 if fine else 2))
                return
            else:
                return
        if g and g.value == "pan":
            BY_ID["pan"].nudge(self.c, step)
        elif g and g.id == "dart":
            self.hover("elevation")
            BY_ID["elevation"].nudge(self.c, step * (1 if fine else 3))
        elif g:
            BY_ID[g.value].nudge(self.c, step)
        elif name:
            i = self.c.faces.index(name)
            self.hover("softness" if linked_room(self.c) else "wall-" + name)
            n = max(0, min(1, self.c.boundaries[i + 6] + step * (0.01 if fine else 0.05)))
            if self.c.wallCount:
                self.c.editWall(i, self.c.boundaries[i], n)
            else:
                self.c.setSoftness(n)
            if self.drag and self.drag[0] == "wall":
                self.axis = "wheel"
        elif (pt - self.pixel(self.model.marks["listener"])).manhattanLength() < 16:
            BY_ID["focus"].nudge(self.c, step * (1 if fine else 2))
        else:
            self.turn.stop()
            self.zoom = max(0.55, min(1.55, self.zoom + step * 0.1))
            self.fit()
            self.moved.emit()
            self.update()
