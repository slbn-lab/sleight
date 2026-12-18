"""One crease pattern. Units are the design's 570-unit open square, y forward."""

from dataclasses import dataclass, field
from math import log
from ..walls import FACES
from .geometry import bearing, lerp


@dataclass
class Grip:
    id: str
    value: str
    part: str
    point: tuple
    curve: object = None
    also: str = ""


@dataclass
class Model:
    grips: list = field(default_factory=list)
    marks: dict = field(default_factory=dict)
    faces: list = field(default_factory=list)


class Form:
    def __init__(self, readings, *, micro=True, linked=True, reflections=True, placement=True):
        self.r = readings
        self.micro = micro
        self.linked = linked
        self.placement = placement
        self.reflections = reflections
        self.shape = "pocket"
        self.opening = 1.0
        self.stereo = False

    def extent(self, i, value=None):
        if value is None:
            value = self.r["room-size"] / 2 if self.linked else self.r["wall-" + FACES[i]]
        return 158 + 12 * log(value, 2)

    def fold(self):
        k = self.opening
        m = Model()
        r = self.r
        left, right, front, rear, ceiling, floor = [69 + (self.extent(i) - 69) * k for i in range(6)]
        # Keep the room and listener in acoustic coordinates. The returns beyond
        # the hinges carry the image, so a width edit never moves the source.
        width = r["final-width"] / 200
        breadth = r["breadth"] / 100
        spread = r["source-spread"] / 180
        focus = r["focus"] / 100
        lift = r["placement"] / 100 if self.placement else 0
        a, b, c, d, e = [
            (-left, front - 30 * k, 0),
            (right, front + 24 * k, 0),
            (right, -rear + 30 * k, 0),
            (0, -rear - 59 * k, 0),
            (-left, -rear + 30 * k, 0),
        ]
        if self.shape != "pocket":
            a, b, c, d, e = (-left, front, 0), (right, front, 0), (right, -rear, 0), (0, -rear, 0), (-left, -rear, 0)
        self.floor = [a, b, c, d, e]
        self.listener = (0, -0.23 * min(left, right), 0)
        m.marks["listener"] = self.listener
        self.radius = min(left, right, front, rear)
        self.seams = {}
        for i, (l, u, name, fac) in enumerate(
            [(a, b, "room", 2), (b, c, "mix", 1), (c, e, "presets", 3), (e, a, "image", 0)]
        ):
            z = (ceiling if i != 2 else floor) * (0.24 + 0.46 * r["placement"] / 100) * k if self.placement else 0
            side = i % 2
            distance = (front, right, rear, left)[i]
            # Swing the side wings, fan the source and gather the rear
            # return under the listener. Leave headroom at the default zoom.
            opening = width if side else lift if i == 2 else 0.6 * lift + 0.4 * spread
            reach = 204 + k * (24 + 58 * opening + 0.33 * (distance - 186))
            # The quick size reading is live even with the floor folded.
            # Keep the default five-metre half-room and the open map exact.
            if name == "room" and self.linked:
                reach += (1 - k) * 0.85 * (self.extent(2) - self.extent(2, 5))
            z += k * (1 - opening) * 63
            v = 87 + k * (18 if i % 2 else 48)
            v += k * (52 * breadth if side else (spread - 0.5) * 100 if i == 0 else 50 - 100 * focus)
            offset = 0
            if self.shape == "sleeve":
                v += 44 * k
                reach -= 18 * k
            elif self.shape == "pinwheel":
                offset = -84 * k
            elif self.shape == "crossing":
                offset = (1 if i % 2 else -1) * 44 * k
                v += 33 * k

            # Allow for the asymmetric front and rear cuts at the hinge.
            reach = max(distance + (16 if side else 66 if i == 2 else 32) * k, reach)

            def point(x, y, h, i=i):
                return [(x, y, h), (y, -x, h), (-x, -y, h), (-y, x, h)][i]

            # Separate the two tips along the wing as the stereo image widens.
            twist = k * (r["widening"] / 200) * min(30, reach - distance - 4) if side else 0
            outer = point(offset - v, reach - twist, z), point(offset + v, reach, z + twist)
            tip = point(offset, reach - 49 * (1 - k), z * (0.88 + 0.12 * (r["reflections"] + 25) / 45))
            mid = lerp(lerp(l, u, 0.5), tip, 0.34 + k * (0.42 - 0.53 * breadth))
            if i == 2:
                mid = lerp(d, tip, 0.43 * (1 - k) + k * 0.65 * (1 - focus))

            def lip(pt, sign, i=i):
                delta = point(sign * 36, 22, 0)
                return tuple(v + t * (1 - k) for v, t in zip(pt, delta))

            A, B = lip(l, -1), lip(u, 1)
            x, y = outer
            self.seams[name] = (l, u, x, y)
            anchor = lerp(lerp(l, u, 0.5), tip, 0.56)
            if i == 2:
                anchor = lerp(d, tip, 0.38)
            if self.shape == "pinwheel":
                anchor = lerp(lerp(l, u, 0.5), tip, 0.51)
            m.marks[name] = anchor

            def facet(shade, pts, wall=fac, name=name):
                m.faces.append((name, wall, shade, pts))

            facet(-0.44, [l, A, x, mid])
            facet(-0.52, [u, B, y, mid])
            facet(0.15, [x, tip, mid, A])
            facet(-0.22, [y, B, mid, tip])
            if i != 2:
                facet(-0.34, [l, mid, u])
            else:
                facet(-0.34, [l, mid, d])
                facet(-0.34, [u, mid, d])
            if k < 1:
                valley = lerp(tip, mid, 0.54 * (1 - k))
                facet(-0.7, [x, tip, valley])
                facet(-0.59, [y, valley, tip])
                facet(0.24, [x, valley, mid])
                facet(-0.23, [y, mid, valley])
            facet(0.27, [x, lerp(lerp(x, tip, 0.11), A, 0.065), A])
            facet(-0.47, [y, B, lerp(lerp(y, tip, 0.11), B, 0.065)])

        def add(id, key, part, curve, also=""):
            m.grips.append(Grip(id, key, part, curve(r[key]), curve, also))

        def source(angle, distance=r["distance"]):
            radius = 102 if self.micro else 56 + 14 * (distance - 1)
            radius = min(radius, self.radius * 0.74) * (0.45 + 0.55 * k)
            x, y, z = bearing(angle, r["elevation"], radius)
            return x, y + self.listener[1], z

        if self.stereo:
            add("dart", "pan", "image", lambda n: (n * self.radius * 0.76, -self.listener[1], 0))
        else:
            add("dart", "azimuth", "image", source, "" if self.micro else "distance")
        tip = m.grips[0].point
        m.marks["source"] = tip
        for sign, name in [(-1, "left"), (1, "right")]:
            add(
                "widening-" + name,
                "widening",
                "image",
                lambda n, s=sign: (s * (32 + n * 0.37), self.listener[1] - 13 - n * 0.09, 0),
            )
            add(
                "spread-" + name,
                "source-spread",
                "image",
                lambda n, s=sign: (tip[0] + s * (24 + n * 0.37), tip[1] - 9 - n * 0.13, tip[2]),
            )
            add("width-" + name, "final-width", "image", lambda n, s=sign: (s * (119 + n * 0.45), 0, 0))
            add("breadth-" + name, "breadth", "image", lambda n, s=sign: (s * (85 + n * 0.53), 32, 0))
            wall = "room-size" if self.linked else "wall-" + name
            add(
                "slide-" + name, wall, "room", lambda n, s=sign: (s * self.extent(0, n / 2 if self.linked else n), 0, 0)
            )
            for j, band in enumerate(["low", "mid", "high"]):
                add(
                    band + "-" + name,
                    band + "-width",
                    "mix",
                    lambda n, j=j, s=sign: (s * (40 + 0.58 * n), -120 + 92 * j, 0),
                )
        add("bead", "widening-order", "image", lambda n: (0, tip[1] * 0.5 - 24 + n * 0.49, 0))
        add("focus", "focus", "image", lambda n: (0, -87 - n * 0.50, 0))
        add("placement", "placement", "image", lambda n: (0, -153 - n * 0.54, 0))
        for i, name in enumerate(["ceiling", "floor"]):
            key = "room-size" if self.linked else "wall-" + name
            add(
                name,
                key,
                "room",
                lambda n, i=i: (52, (1 - 2 * i) * (103 + self.extent(i + 4, n / 2 if self.linked else n) * 0.32), 0),
            )
        return m
