"""Static graphite marks. Sample along the cut, not at its vertices."""

from functools import lru_cache
from math import hypot, sin
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QTransform


@lru_cache(maxsize=4096)
def drift(i):
    # Long excursions of the hand over short variations in tooth.
    return 1.85 * sin(i * 0.157) + 0.51 * sin(i * 0.71) + 0.33 * sin(i * 43.17)


@lru_cache(maxsize=512)
def stroke(count, seed):
    # A unit strip, stretched along the seam only. Its two ends stay pinned.
    return QPolygonF([QPointF(0, 0), *(QPointF(i / count, drift(i + seed)) for i in range(1, count)), QPointF(1, 0)])


def retrace(p, poly, color, opacity, weight=1.0, closed=True):
    ink = QColor(color)
    ink.setAlpha(opacity)
    p.setPen(QPen(ink, 0.89))
    points = list(poly)
    if closed:
        points.append(points[0])
    for seed, (a, b) in enumerate(zip(points, points[1:])):
        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = hypot(dx, dy)
        if length < 18:
            continue
        scale = weight / length
        transform = QTransform(dx, dy, -dy * scale, dx * scale, a.x(), a.y())
        p.drawPolyline(transform.map(stroke(max(2, round(length / 6)), seed * 29)))


@lru_cache(maxsize=12)
def tooth(color):
    tile = QPixmap(173, 173)
    tile.fill(Qt.transparent)
    p = QPainter(tile)
    p.setRenderHint(QPainter.Antialiasing)
    ink = QColor(color)
    for i in range(1140):
        x, y = (i * 47.27) % 173, (i * i * 3.19) % 173
        ink.setAlpha(8 + i % 16)
        p.setPen(QPen(ink, 0.7))
        length = 0.9 + (i % 11) * 0.45
        p.drawLine(QPointF(x, y), QPointF(x + length, y - length * 0.51 + 0.45 * sin(i)))
    p.end()
    return tile


@lru_cache(maxsize=32)
def stock(base, color):
    # Bake the stationary paper fibres into flat stock once per tint.
    grain = tooth(color)
    pix = QPixmap(grain.size())
    pix.fill(QColor(base))
    p = QPainter(pix)
    p.drawPixmap(0, 0, grain)
    p.end()
    return QBrush(pix)


@lru_cache(maxsize=24)
def dot(color, alpha):
    # One dot of a halftone screen, drawn large and laid as a repeating stencil.
    cell = QPixmap(48, 48)
    cell.fill(Qt.transparent)
    tone = QColor(color)
    tone.setAlpha(alpha)
    p = QPainter(cell)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(tone)
    p.drawEllipse(QPointF(24, 24), 12.5, 12.5)
    p.end()
    return cell


def screenprint(p, shape, color, alpha, origin, pitches=(12.0, 12.75)):
    """Show two dot screens through one face of paper, without printing them on it.

    The dots belong to a world behind the structure and ``origin`` is where
    that world starts for this painter. Paper passes over them as it folds,
    turns and travels, the way a cut-out passes over a held pattern. The
    screens share an angle and differ by a sixteenth in pitch, so broad soft
    diamonds stand in the world that neither screen contains.
    """
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setPen(Qt.NoPen)
    for pitch in pitches:
        stencil = QBrush(dot(QColor(color).name(), alpha))
        lay = QTransform().rotate(45).scale(pitch / 48, pitch / 48)
        stencil.setTransform(lay * QTransform.fromTranslate(origin.x(), origin.y()))
        p.setBrush(stencil)
        if isinstance(shape, QPainterPath):
            p.drawPath(shape)
        else:
            p.drawPolygon(shape)
    p.restore()
