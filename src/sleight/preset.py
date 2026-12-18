"""Portable scene settings, including native values from older pins."""

import json
import math
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from . import protocol
from .binaural import FITTED_HEADS, HEADS
from .walls import DEFAULT_ROOM, MAX_DISTANCE, surfaces

# Identify v1–5 pins without loading or interpreting third-party state.
_LEGACY_CLASSES = {"micro": "ABCDEF019182FAEB70726F6A64656D69",
                   "wider": "56535450765772776964657200000000"}


# Width and band ratios, M/S trims in dB, balance and bass focus in Hz.
STEREO = (1., 0., 0., 0., 0., 1., 1., 1.)
UNIFIED_SCENE = -6
_SPATIAL_FIELDS = ("breadth", "room", "low_bypass_hz", "position", "azimuth",
                   "elevation", "distance", "focus", "softness", "head",
                   "width_order", "stereo_width", "emitter_angle")
STEREO_LIMITS = ((0,2), (-24,6), (-24,6), (-1,1), (0,500), (0,2), (0,2), (0,2))


def valid_matrix(values):
    return (isinstance(values, (list, tuple)) and len(values) == len(STEREO)
            and all(type(v) in (int,float) and lo <= v <= hi for v,(lo,hi) in zip(values,STEREO_LIMITS))
            and (not values[4] or values[4] >= 20))


@dataclass
class Preset:
    breadth: float = 0.5
    room: float = 1.0
    start: float = 0.0
    length: float = 15.0

    low_bypass_hz: float = 0
    position: float = 0.0

    binaural: bool = True
    azimuth: float = 0.0
    elevation: float = 0.0
    distance: float = 1.2
    focus: float = 1.0
    softness: float = 0.0
    head: str = "d1"
    # Play the scene from start to the end of the song instead of the loop.
    whole: bool = False
    # None recalls the pre-v7 3D renderer with its original Focus.
    width_order: float | None = None
    stereo_width: float = .5
    emitter_angle: float = 54

    # Empty retains v1–8 acoustics. A single distance links all six planes.
    walls: tuple = ()

    # Stage switches never overwrite the corresponding knob values.
    widening: bool = True
    placement: bool = True
    reflections: bool = True
    reflection_db: float = 0.
    scaled_room: bool = False
    micro_room: bool = False
    matrix: tuple = ()
    # None retains the original route, including dormant stereo settings.
    placement_amount: float | None = None

    @classmethod
    def listening(cls):
        """New sessions use the reference room. Existing pins retain their renderer."""
        return cls(width_order=.5, stereo_width=0., emitter_angle=0., walls=DEFAULT_ROOM, head="vr",
                   softness=1., micro_room=True)

    def unified(self):
        """Start editing both dimensions without activating latent breadth."""
        if self.placement_amount is not None:
            return self
        combined = self.binaural and self.width_order is not None
        return replace(self, binaural=True, placement=self.placement if combined else True,
                       placement_amount=float(self.binaural),
                       position=0. if self.binaural else self.position,
                       breadth=0. if self.binaural else self.breadth,
                       room=0. if combined and not self.placement else self.room,
                       matrix=STEREO if self.binaural else self.matrix or STEREO,
                       width_order=.5 if self.width_order is None else self.width_order,
                       widening=self.widening and combined)

    @classmethod
    def comparison(cls, index):
        base = cls.listening().unified()
        if index == 0:
            return replace(base, placement_amount=0., breadth=.5, widening=False)
        return replace(base, breadth=.5 if index == 2 else 0., emitter_angle=54.,
                       focus=.66, softness=.75, low_bypass_hz=147.23749681894103,
                       width_order=1., stereo_width=.6491071581840515)

    @property
    def linked_acoustics(self):
        return self.micro_room and self.binaural and self.width_order is not None and len(self.walls) == 1

    def scene_controls(self):
        if self.placement_amount is not None:
            mode = 2 if self.linked_acoustics else int(self.scaled_room and len(self.walls) == 1)
            return (UNIFIED_SCENE, self.placement_amount if self.placement else 0.,
                    *self.matrix, int(self.reflections), self.reflection_db, mode,
                    *self.base_controls(), *self.walls)
        base = self.base_controls()
        combined = self.binaural and self.width_order is not None
        if combined and not self.placement:
            # Width alone has no spatial history, ear filters or returns.
            return (-1, base[11], self.low_bypass_hz)
        scaled = combined and self.scaled_room and len(self.walls) == 1
        packet = base + surfaces(self.walls, self.softness)
        if not self.binaural and self.matrix:
            return (-5, *self.matrix, int(self.reflections), self.reflection_db, *packet)
        if self.linked_acoustics:
            return (-4, int(self.reflections), self.reflection_db, *packet)
        if scaled or not self.reflections or self.reflection_db:
            # Negative first values are outside the legacy breadth range.
            return (-3 if scaled else -2, int(self.reflections), self.reflection_db, *packet)
        return packet

    def base_controls(self):
        base = self.breadth, self.room, self.low_bypass_hz, self.position
        if self.binaural:
            base += (self.azimuth, self.elevation, self.distance, self.focus)
            if self.width_order is not None:
                return (*base, self.softness, list(HEADS).index(self.head),
                        self.width_order, self.stereo_width if self.widening else 0., self.emitter_angle)
            if self.head != "d1":
                return (*base, self.softness, list(HEADS).index(self.head))
        # Keep the hard-wall D1 control packets used by listening tools unchanged.
        return (*base, self.softness) if self.softness else base

    def document(self):
        values = asdict(self)
        walls = values.pop("walls")
        amount = values.pop("placement_amount")
        if amount is not None:
            return {"version": 13, **values, "placement_amount": amount,
                    "matrix": list(self.matrix), "walls": list(walls)}
        if self.matrix:
            return {"version": 12, **values, "matrix": list(self.matrix), "walls": list(walls)}
        del values["matrix"]
        if values.pop("micro_room"):
            return {"version": 11, **values, "walls": list(walls)}
        if (not self.widening or not self.placement or not self.reflections or self.reflection_db
                or self.low_bypass_hz > 2000 or any(v > 9 for v in walls[:6])
                or self.scaled_room or self.head in FITTED_HEADS):
            return {"version": 10, **values, "walls": list(walls)}
        for name in ("widening", "placement", "reflections", "scaled_room", "reflection_db"):
            del values[name]
        if walls:
            return {"version": 9, **values, "walls": list(walls)}
        return {"version": 8, **values}

    @classmethod
    def read(cls, document):
        """The preset in ``document``, or ValueError for anything else."""
        try:
            return cls.checked(document)
        except ValueError:
            raise
        except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as error:
            raise ValueError("Unreadable preset") from error

    @classmethod
    def checked(cls, document):
        version = document["version"]
        if type(version) is not int:
            raise ValueError("Unsupported preset version")
        if version in (1, 2, 3, 4, 5):
            if document.get("classes") != _LEGACY_CLASSES:
                raise ValueError("Unsupported preset identity")
        elif version not in (6, 7, 8, 9, 10, 11, 12, 13):
            raise ValueError("Unsupported preset version")
        # Read the saved scene, even when the last audition used the old
        # comparison engine. A fresh export contains native parameters only.
        values = {key: document[key] for key in cls.__dataclass_fields__ if key in document}
        values["walls"] = ()
        if version >= 12:
            if type(values["micro_room"]) is not bool or not valid_matrix(values["matrix"]):
                raise ValueError("Invalid stereo matrix")
            values["matrix"] = tuple(values["matrix"])
        else:
            values.pop("matrix", None)
            values["micro_room"] = version == 11
        if version == 13:
            amount = values["placement_amount"]
            if type(amount) not in (int, float) or not 0 <= amount <= 1:
                raise ValueError("Invalid placement amount")
            numeric = [key for key in _SPATIAL_FIELDS if key != "head"]
            if (values["binaural"] is not True
                    or not all(protocol.number(values[key]) for key in (*numeric, "start", "length"))):
                raise ValueError("Invalid unified scene")
        else:
            values.pop("placement_amount", None)
        if version >= 10:
            for key in ("placement", "widening", "reflections", "scaled_room"):
                if type(values[key]) is not bool:
                    raise ValueError("Invalid stage switch")
            if values["micro_room"] and values["scaled_room"]:
                raise ValueError("Invalid stage switch")
            db = values["reflection_db"]
            if type(db) not in (int, float) or not -25 <= db <= 20:
                raise ValueError("Invalid reflection gain")
        else:
            for key in ("placement", "widening", "reflections", "scaled_room", "reflection_db"):
                values.pop(key, None)
        if version >= 9:
            walls = document["walls"]
            if (not isinstance(walls, list) or len(walls) not in ((0, 1, 12) if version >= 10 else (1, 12))
                    or any(type(v) not in (int, float) or
                           not (1 <= v <= (MAX_DISTANCE if version >= 10 else 9) if i < 6 else 0 <= v <= 1)
                           for i, v in enumerate(walls))):
                raise ValueError("Invalid surface settings")
            values["walls"] = tuple(walls)
        if version < 7:
            values["width_order"] = None
        order = values["width_order"]
        if order is not None and (type(order) not in (float, int) or not 0 <= order <= 1):
            raise ValueError("Invalid width order")
        if version < 8:
            values["stereo_width"] = values.get("breadth", .5) if order is not None else .5
            values["emitter_angle"] = 54
        for key, maximum in (("stereo_width", 1), ("emitter_angle", 180)):
            if type(values[key]) not in (int, float) or not 0 <= values[key] <= maximum:
                raise ValueError("Invalid spatial width")
        if version < 3:
            values["binaural"] = False
        if version < 4:
            values["softness"] = 0.0
        if version < 5:
            values["head"] = "d1"
            values["whole"] = False
        if type(values.get("whole")) is not bool:
            raise ValueError("Invalid whole-song setting")
        if values.get("head") not in HEADS:
            raise ValueError("Unknown head")
        if type(values.get("softness")) not in (float, int) or not 0 <= values["softness"] <= 1:
            raise ValueError("Invalid wall softness")
        preset = cls(**values)
        if (type(preset.binaural) is not bool or not -180 <= preset.azimuth <= 180
                or not -90 <= preset.elevation <= 90 or not 1 <= preset.distance <= 6
                or not 0 <= preset.focus <= 1):
            raise ValueError("Invalid source placement")
        if not -1 <= preset.position <= 1 or not (
                type(preset.low_bypass_hz) in (int, float) and
                (preset.low_bypass_hz == 0 or 20 <= preset.low_bypass_hz <= 20000)):
            raise ValueError("Invalid scene controls")
        if not (0 <= preset.breadth <= 1 and 0 <= preset.room <= 1
                and math.isfinite(preset.start) and preset.start >= 0 and 0 < preset.length <= 30):
            raise ValueError("Invalid preset coordinates or passage")
        if preset.start > 2**31-1:
            raise ValueError("Invalid passage start")
        return preset


def unified_controls(packet):
    """Decode the numeric control snapshot using the same rules as a v13 pin."""
    if (len(packet) not in (26, 27, 38) or packet[0] != UNIFIED_SCENE
            or not all(protocol.number(value) for value in packet)):
        raise ValueError("Invalid unified packet")
    amount, effects, db, mode = packet[1], *packet[10:13]
    fields = dict(zip(_SPATIAL_FIELDS, packet[13:26]))
    head = fields["head"]
    if (type(head) is not int or not 0 <= head < len(HEADS)
            or effects not in (0, 1) or mode not in (0, 1, 2)
            or (mode and len(packet) != 27)):
        raise ValueError("Invalid unified routing")
    fields["head"] = tuple(HEADS)[head]
    return Preset.read({**Preset.listening().document(), **fields, "version": 13,
                        "placement_amount": amount, "matrix": packet[2:10],
                        "reflections": bool(effects), "reflection_db": db,
                        "micro_room": mode == 2, "scaled_room": mode == 1,
                        "walls": list(packet[26:])})


# Older presets could include two 16 MiB states encoded as base64.
DOCUMENT_LIMIT = 64 * 1024 * 1024


def read_document(path, limit=DOCUMENT_LIMIT):
    """The JSON in a file someone chose, or ValueError; never more than ``limit`` bytes read."""
    with Path(path).open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File too large for a preset")
    try:
        return json.loads(data.decode("utf-8"))
    except RecursionError as error:
        raise ValueError("Nested too deeply") from error


def write_json(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(document, handle, indent=2)
            handle.write("\n")
            handle.flush()
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
