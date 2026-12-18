"""Every continuous setting of the scene as a person reads and types it.

One row per setting: its name, unit, limits, steps and how it is read from and
written to the controller. An interface draws these however it likes; the
numbers a person compares are the same in each. Nothing here knows about a
window.
"""

from dataclasses import dataclass
from math import isfinite
from typing import Callable

from .walls import FACES, MATERIALS, MAX_DISTANCE

# Matrix slots, in the order of ``preset.STEREO``.
FINAL_WIDTH, CENTER, SIDES, BALANCE, BASS_FOCUS, LOW_WIDTH, MID_WIDTH, HIGH_WIDTH = range(8)


@dataclass(frozen=True)
class Value:
    id: str
    label: str
    unit: str
    low: float
    high: float
    step: float
    read: Callable
    write: Callable
    # Preset fields that ``Soundmap.restore`` puts back for this setting.
    fields: tuple = ()
    subject: str = "placement"
    decimals: int = 0
    # A reading below ``floor`` is "off" and is stored as 0.
    floor: float = 0.0
    available: Callable = lambda c: True
    # Values that move with this one, by id, while ``linked(c)`` holds.
    partners: tuple = ()
    linked: Callable = lambda c: False

    def get(self, controller):
        return float(self.read(controller))

    def clamp(self, number):
        number = max(self.low, min(self.high, number))
        if self.floor and number < self.floor:
            return 0.0 if number < self.floor / 2 else self.floor
        return number

    def set(self, controller, number):
        """Write a reading. Returns what was asked for after limits, or None."""
        if not isfinite(number) or not self.available(controller):
            return None
        number = self.clamp(number)
        self.write(controller, number)
        return number

    def nudge(self, controller, steps):
        return self.set(controller, round((self.get(controller) + steps * self.step) / self.step) * self.step)

    def text(self, number):
        if self.floor and number < self.floor:
            return "off"
        shown = f"{number:.{self.decimals}f}"
        if shown.startswith("-"):
            shown = "−" + shown[1:]
        if float(shown.replace("−", "-")) == 0:
            shown = shown.lstrip("−")
        gap = "" if self.unit in ("°", "%") else " "
        return f"{shown}{gap}{self.unit}" if self.unit else shown

    def parse(self, text):
        """The number in what a person typed, or None. Units and 'off' are accepted."""
        text = text.strip().lower().replace("−", "-").replace(",", "")
        if self.floor and text == "off":
            return 0.0
        for suffix in (self.unit.lower(), "db", "hz", "°", "%", "m", "s"):
            if suffix and text.endswith(suffix):
                text = text[: -len(suffix)].strip()
                break
        try:
            number = float(text)
        except ValueError:
            return None
        return number if isfinite(number) else None


def _matrix(slot, factor=1.0):
    return (lambda c: c.matrix[slot] * factor), (lambda c, n: c.setMatrix(slot, n / factor))


def _placement(index):
    return (lambda c: c.placement[index]), (lambda c, n: c.setPlacement(index, n))


def room_face(controller, face):
    """Distance and softness of one surface, whatever the room's linkage."""
    values = controller.boundaries
    return values[face], values[6 + face]


def _wall_read(face):
    return lambda c: room_face(c, face)[0]


def _wall_write(face):
    def write(c, n):
        if c.wallCount == 12:
            c.editWall(face, n, room_face(c, face)[1])
        else:
            # Moving one surface of a linked room separates the six in the same edit.
            if c.wallCount == 0:
                c.chooseWalls(-1, face)
            c.editSurfaceDistance(face, n)

    return write


def _size_write(c, n):
    if c.wallCount == 0:
        c.chooseWalls(-1, 0)
    c.editWall(0, n / 2, room_face(c, 0)[1])


def _soft_write(c, n):
    if c.wallCount == 12:
        for face in range(6):
            c.editWall(face, room_face(c, face)[0], n / 100)
    else:
        c.setSoftness(n / 100)


def linked_room(c):
    return c.wallCount != 12


VALUES = (
    Value(
        "placement",
        "placement",
        "%",
        0,
        100,
        1,
        lambda c: c.placementAmount * 100,
        lambda c, n: c.setPlacementAmount(n / 100),
        ("placement_amount",),
    ),
    Value("azimuth", "azimuth", "°", -180, 180, 1, *_placement(0), ("azimuth",)),
    Value("elevation", "elevation", "°", -90, 90, 1, *_placement(1), ("elevation",)),
    Value(
        "distance",
        "distance",
        "m",
        1,
        6,
        0.05,
        *_placement(2),
        ("distance",),
        decimals=2,
        available=lambda c: not c.microRoom,
    ),
    Value(
        "focus",
        "focus",
        "%",
        0,
        100,
        1,
        lambda c: c.focus * 100,
        lambda c, n: c.setFocus(n / 100),
        ("focus",),
        subject="listening",
    ),
    Value(
        "breadth",
        "breadth",
        "%",
        0,
        100,
        1,
        lambda c: c.breadth * 100,
        lambda c, n: c.setMap(n / 100, c.room),
        ("breadth",),
        subject="width",
    ),
    Value(
        "source-spread",
        "source spread",
        "°",
        0,
        180,
        1,
        lambda c: c.emitterAngle,
        lambda c, n: c.setEmitterAngle(n),
        ("emitter_angle",),
        subject="width",
    ),
    Value(
        "widening",
        "widening",
        "%",
        0,
        200,
        1,
        lambda c: c.stereoWidth * 200,
        lambda c, n: c.setStereoWidth(n / 200),
        ("stereo_width",),
        subject="width",
    ),
    Value(
        "widening-order",
        "widening order",
        "%",
        0,
        100,
        1,
        lambda c: c.widthOrder * 100,
        lambda c, n: c.setWidthOrder(n / 100),
        ("width_order",),
        subject="width",
    ),
    Value(
        "room-size",
        "room size",
        "m",
        2,
        2 * MAX_DISTANCE,
        0.1,
        lambda c: 2 * room_face(c, 0)[0],
        _size_write,
        ("walls",),
        subject="room",
        decimals=1,
        available=linked_room,
        partners=tuple(f"wall-{name}" for name in FACES),
        linked=linked_room,
    ),
    *(
        Value(
            f"wall-{name}",
            f"{name} wall" if name not in ("ceiling", "floor") else name,
            "m",
            1,
            MAX_DISTANCE,
            0.05,
            _wall_read(face),
            _wall_write(face),
            ("walls",),
            subject="room",
            decimals=2,
            available=lambda c: not c.microRoom,
            partners=("room-size", *(f"wall-{other}" for other in FACES if other != name)),
            linked=linked_room,
        )
        for face, name in enumerate(FACES)
    ),
    Value(
        "softness",
        "wall softness",
        "%",
        0,
        100,
        1,
        lambda c: room_face(c, 0)[1] * 100,
        _soft_write,
        ("softness",),
        subject="room",
    ),
    Value(
        "reflections",
        "reflections",
        "dB",
        -25,
        20,
        0.5,
        lambda c: c.reflectionDb,
        lambda c, n: c.setReflectionDb(n),
        ("reflection_db",),
        subject="room",
        decimals=1,
    ),
    Value(
        "room",
        "room",
        "%",
        0,
        100,
        1,
        lambda c: c.room * 100,
        lambda c, n: c.setMap(c.breadth, n / 100),
        ("room",),
        subject="room",
    ),
    Value("final-width", "final width", "%", 0, 200, 1, *_matrix(FINAL_WIDTH, 100), ("matrix",), subject="width"),
    Value("center", "center", "dB", -24, 6, 0.5, *_matrix(CENTER), ("matrix",), subject="width", decimals=1),
    Value("sides", "sides", "dB", -24, 6, 0.5, *_matrix(SIDES), ("matrix",), subject="width", decimals=1),
    Value("balance", "balance", "%", -100, 100, 1, *_matrix(BALANCE, 100), ("matrix",), subject="width"),
    Value("bass-focus", "bass focus", "Hz", 0, 500, 5, *_matrix(BASS_FOCUS), ("matrix",), subject="width", floor=20),
    Value("low-width", "low width", "%", 0, 200, 1, *_matrix(LOW_WIDTH, 100), ("matrix",), subject="width"),
    Value("mid-width", "mid width", "%", 0, 200, 1, *_matrix(MID_WIDTH, 100), ("matrix",), subject="width"),
    Value("high-width", "high width", "%", 0, 200, 1, *_matrix(HIGH_WIDTH, 100), ("matrix",), subject="width"),
    Value(
        "pan",
        "pan",
        "%",
        -100,
        100,
        1,
        lambda c: c.position * 100,
        lambda c, n: c.setPan(n / 100),
        ("position",),
        subject="width",
    ),
    Value(
        "low-bypass",
        "low bypass",
        "Hz",
        0,
        20000,
        10,
        lambda c: c.cutoff,
        lambda c, n: c.setScene(n, c.position),
        ("low_bypass_hz",),
        subject="width",
        floor=20,
    ),
)
BY_ID = {value.id: value for value in VALUES}


def material_name(softness):
    """The nearer named material for a softness between 0 and 1."""
    return MATERIALS[min(len(MATERIALS) - 1, round(softness * (len(MATERIALS) - 1)))]


def restore(controller, value):
    """Put one setting back to its default as a single edit."""
    if value.fields == ("matrix",):
        from .preset import STEREO

        slot = {
            "final-width": 0,
            "center": 1,
            "sides": 2,
            "balance": 3,
            "bass-focus": 4,
            "low-width": 5,
            "mid-width": 6,
            "high-width": 7,
        }[value.id]
        factor = 100 if value.unit == "%" else 1
        value.set(controller, STEREO[slot] * factor)
    elif value.fields:
        controller.restore(list(value.fields))
