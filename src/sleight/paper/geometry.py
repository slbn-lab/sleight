"""Paper in space: points, hinges and an orbiting camera. No Qt, no audio.

World axes follow the acoustics (``walls.py``): the listener is at the origin,
x is to the right, y is forward and z is up. One world unit is one unit of the
form that uses this module; the camera's ``scale`` turns it into pixels.
"""

from dataclasses import dataclass
from functools import lru_cache
from math import atan2, cos, degrees, hypot, radians, sin, sqrt


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def length(a):
    return sqrt(dot(a, a))


def unit(a):
    size = length(a)
    return (0.0, 0.0, 0.0) if size == 0 else (a[0] / size, a[1] / size, a[2] / size)


def lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def turn(point, a, b, angle):
    """Rotate ``point`` about the hinge from ``a`` to ``b`` by ``angle`` degrees.

    Looking along the hinge from ``a`` to ``b`` a positive angle turns
    counter-clockwise. Distances to the hinge are preserved exactly, so a
    face turned this way keeps its paper size.
    """
    axis = unit(sub(b, a))
    p = sub(point, a)
    c, s = cos(radians(angle)), sin(radians(angle))
    rotated = add(add(mul(p, c), mul(cross(axis, p), s)), mul(axis, dot(axis, p) * (1 - c)))
    return add(rotated, a)


def bearing(azimuth, elevation, distance):
    """The point at a compass bearing: 0° is straight ahead, positive to the right."""
    a, e = radians(azimuth), radians(elevation)
    flat = distance * cos(e)
    return (flat * sin(a), flat * cos(a), distance * sin(e))


def normal(points):
    """Unit normal of a planar polygon (Newell), front side by its winding."""
    nx = ny = nz = 0.0
    for i, p in enumerate(points):
        q = points[(i + 1) % len(points)]
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    return unit((nx, ny, nz))


def centroid(points):
    count = len(points)
    return (sum(p[0] for p in points) / count, sum(p[1] for p in points) / count, sum(p[2] for p in points) / count)


@lru_cache(maxsize=8)
def _axes(yaw, pitch):
    """Share the projection basis across all vertices of the same pose."""
    cy, sy = cos(radians(yaw)), sin(radians(yaw))
    cp, sp = cos(radians(pitch)), sin(radians(pitch))
    return (cy, -sy, 0.0), (sy * sp, cy * sp, cp), (-sy * cp, -cy * cp, sp)


@dataclass
class Camera:
    """An orthographic view that orbits the sheet. Turning it edits nothing.

    ``yaw`` turns about the vertical, ``pitch`` is the height of the eye
    above the horizon: 90° looks straight down with forward at the top.
    """

    yaw: float = 0.0
    pitch: float = 90.0
    scale: float = 1.0
    cx: float = 0.0
    cy: float = 0.0

    def axes(self):
        return _axes(self.yaw, self.pitch)

    def project(self, point):
        """Pixel x, pixel y and depth; a larger depth is nearer the eye."""
        right, up, eye = self.axes()
        return (self.cx + self.scale * dot(point, right), self.cy - self.scale * dot(point, up), dot(point, eye))

    def ray(self, x, y):
        """A world point under the pixel and the direction the eye looks along."""
        right, up, eye = self.axes()
        origin = add(mul(right, (x - self.cx) / self.scale), mul(up, (self.cy - y) / self.scale))
        return origin, mul(eye, -1)

    def onto_plane(self, x, y, point, plane_normal):
        """Where the pixel meets a plane, or None when the plane is seen edge-on."""
        origin, direction = self.ray(x, y)
        facing = dot(direction, plane_normal)
        if abs(facing) < 1e-6:
            return None
        return add(origin, mul(direction, dot(sub(point, origin), plane_normal) / facing))

    def facing(self, plane_normal):
        """1 when the plane faces the eye squarely, 0 edge-on, negative from behind."""
        return dot(self.axes()[2], plane_normal)


def nearest_on_curve(camera, curve, x, y, low, high, samples=96):
    """The value in [low, high] whose point on ``curve`` projects nearest the pixel.

    ``curve(value)`` gives a world point. The inverse is found on the screen,
    so it follows the visible handle from any camera. Returns the value and
    the pixel length of the whole projected curve; a short length means the
    inverse is poorly conditioned from this view.
    """
    best, best_gap, previous, span = low, float("inf"), None, 0.0
    points = []
    for i in range(samples + 1):
        value = low + (high - low) * i / samples
        px, py, _ = camera.project(curve(value))
        points.append((value, px, py))
        if previous is not None:
            span += hypot(px - previous[0], py - previous[1])
        previous = (px, py)
        gap = hypot(px - x, py - y)
        if gap < best_gap:
            best, best_gap = value, gap
    # Refine between the neighbours of the best sample by projection onto the two chords.
    index = round((best - low) / (high - low) * samples) if high != low else 0
    for i in (index - 1, index):
        if 0 <= i < samples:
            (va, ax, ay), (vb, bx, by) = points[i], points[i + 1]
            dx, dy = bx - ax, by - ay
            size = dx * dx + dy * dy
            t = 0.0 if size == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / size))
            gap = hypot(ax + dx * t - x, ay + dy * t - y)
            if gap < best_gap:
                best, best_gap = va + (vb - va) * t, gap
    return best, span


def compass(point):
    """Azimuth in degrees and flat distance of a point on the listening plane."""
    return degrees(atan2(point[0], point[1])), hypot(point[0], point[1])
