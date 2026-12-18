"""Stereo direct path and six first images in the linked MICRO room at 44.1 kHz."""

from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from math import asin, atan2, copysign, cos, floor, hypot, pi, radians, sin
from pathlib import Path

import numpy as np
from scipy.fft import irfft, rfft

from .walls import NORMALS

_DATA = Path(__file__).parent / "hrtf"
_ABSORPTION = np.array([
    (0, 0, 0, 0, 0, 0),  # same order as walls.MATERIALS
    (.03, .03, .03, .04, .05, .07),
    (.39, .10, .05, .04, .07, .09),
    (.03, .04, .11, .17, .29, .35),
    (.04, .35, .55, .72, .70, .65),
])
_FREQUENCIES = np.arange(129) * pi / 128
_F = np.float32
_PI = _F(pi)


@lru_cache(maxsize=1)
def _bands():
    poles, weights = np.load(_DATA / "room-bands.npy", allow_pickle=False).transpose(1, 0, 2)
    return (poles[:, None, :] ** np.arange(256)[None, :, None] @ weights[:, :, None]).real[:, :, 0]


@lru_cache(maxsize=128)
def material(softness):
    # Glass takes the identity path in MICRO. Blend the *response* into
    # brick to avoid a step when leaving glass on sleight's continuous dial.
    if not softness:
        return None
    position = softness * (len(_ABSORPTION) - 1)
    lower = min(int(position), len(_ABSORPTION) - 2)
    t = position - lower
    if lower == 0:
        result = t * ((1 - _ABSORPTION[1]) @ _bands())
        result[0] += 1 - t
    else:
        a, b = _ABSORPTION[lower:lower + 2]
        result = (1 - (a + t * (b - a))) @ _bands()
    return result.astype("f4")


def _directions():
    # Elevation rings have different numbers of bearings. At the wrap
    # boundary a tie goes to the last entry, elsewhere to the higher key.
    offset = 0
    rings = []
    for elevation in range(-90, 91, 5):
        n = max(1, round(72 * cos(radians(elevation))))
        rings.append((offset, [round(360 * i / n) for i in range(n)]))
        offset += n
    return rings


_RINGS = _directions()


def direction(x, y, z):
    # Keep the float32 round trip into room space. Half-degree bearings
    # otherwise select different measured directions at some widths.
    bearing = _F(atan2(-x, y)) % (2 * _PI) if x or y else _F(0)
    elevation = _F(asin(z / np.sqrt(x*x + y*y + z*z)))
    az = float(bearing * _F(180) / _PI)
    el = float(elevation * _F(180) / _PI)
    rounded = int(copysign(floor(abs(el) + .5), el))
    offset, angles = _RINGS[(rounded + 92) // 5]
    a = floor(az % 360 + .5)
    j = bisect_left(angles, a)
    if j == len(angles):
        j = 0 if 360 - a < a - angles[-1] else j - 1
    elif j and a - angles[j-1] < angles[j] - a:
        j -= 1
    return offset + j, az


@lru_cache(maxsize=2)
def _profile(head):
    return np.load(_DATA / f"room-{head}.npy", allow_pickle=False)


@lru_cache(maxsize=512)
def _ears(head, row):
    model = _profile(head)
    ears = model["weights"][row] @ model["basis"]
    return ears, model["arrival"][row].astype(float), model["phase"][row]


def focused(ears, times, residual, bearing, focus):
    """Apply the common minimum-phase correction before phase and panning."""
    if focus == 1:
        return ears
    spectrum = np.fft.rfft(ears.astype(float), 256)
    a = min(1., 2 * (1 - focus))
    magnitude = np.maximum(np.sqrt(np.mean(abs(spectrum)**2, axis=0)), 10**(-.5))
    cep = np.fft.irfft(-a * np.log(magnitude))
    cep[1:128] *= 2
    cep[129:] = 0
    spectrum *= np.exp(np.fft.rfft(cep))
    if focus < .5:
        blend = 2 * (1 - 2*focus)**2
        pan, timing = min(1., blend), max(0., blend - 1)
        phase = residual.astype(float) / 3200
        delay = np.floor(times * (1-timing) + times.min() * timing + .5)
        phase = phase * (1-pan) - delay[:, None] * _FREQUENCIES
        angle = (radians(bearing) + pi / 2) / 2
        gains = abs(np.array([sin(angle), cos(angle)])) * 2**.5
        spectrum = (gains[:, None]*pan + 1-pan) * (abs(spectrum)*(1-pan) + pan) * np.exp(1j*phase)
    return np.fft.irfft(spectrum).astype("f4")


def geometry(size, azimuth, elevation, spread):
    box = np.array([_F(.8)*size, size, _F(.6)*size], dtype="f4")
    listener = np.array([box[0]*_F(.5)+_F(.1), box[2], box[2]*_F(.4)])
    radius = box[2] * _F(.35)
    elev = _F(elevation) * _PI / _F(180)
    horizontal = _F(cos(elev)) * radius
    sources = []
    for sign in (-1, 1):
        angle = _F(azimuth) + sign * _F(spread / 2)
        theta = (-angle % _F(360)) * _PI / _F(180)
        sources.append(listener + np.array([-_F(sin(theta))*horizontal, _F(cos(theta))*horizontal,
                                            _F(sin(elev))*radius]))
    return box, listener, sources, float(radius)


@lru_cache(maxsize=1)
def _travel():
    table = np.load(_DATA / "room-travel.npy", allow_pickle=False)
    return table[:16385], table[16385:].reshape(3, -1)


def _settled(x):
    # A float32 spring started at zero scales exactly by powers of two.
    # The lookup stores the remaining distance in float32 steps at rest.
    bits = int(x.view("i4"))
    index = ((bits & 0x7fffff) + 256) >> 9
    return float(np.int32(bits - int(_travel()[0][index])).view("f4"))


@dataclass
class Paths:
    taps: list
    delays: list
    coordinates: np.ndarray
    target: np.ndarray
    radius: float
    lengths: list


def build_room(size, azimuth, elevation, spread, focus, head, softness, level, sadie, *, split=False):
    """Return one ear-by-input matrix shared by both width routes, plus meter paths."""
    box, listener, sources, radius = geometry(size, azimuth, elevation, spread)
    # Maximum excess travel is twice the furthest wall distance (0.6 S).
    length = 128 + 768 + round(1.2 * size * 44100 / 343) if level else 640
    matrix = np.zeros((2, 2, length), dtype="f4")
    paths = []
    origin = tuple(_settled(x) for x in listener)
    positions = [tuple(_settled(x) for x in point) for point in sources]
    # The three dimensions start at 10 m, independent of the listener.
    position = max(0., min(4800., size * 100 - 200))
    i = min(4799, int(position))
    walls = _travel()[1]
    edges = (walls[:, i] + (position-i)*(walls[:, i+1]-walls[:, i])).astype(float)
    motion = None if sadie else Paths([], [], np.array([edges, origin, *positions]),
                                     np.array([box, listener, *sources], float), radius, [])

    def response(vector, amount):
        if sadie:
            return sadie(*vector, amount, head, combined=True)
        row, bearing = direction(*vector)
        return focused(*_ears(head, row), bearing, amount)

    for ch, point in enumerate(sources):
        direct = response(point - listener, focus)
        matrix[:, ch, 128:128+direct.shape[1]] = .445 * direct
        if motion:
            motion.taps.append(.445 * direct)
    direct = matrix[:, :, :640].copy() if split else None
    if split:
        matrix.fill(0)
    if not level:
        return ((direct, matrix) if split else matrix), paths, motion

    kernel = material(softness)
    baselines = [hypot(*(x-y for x, y in zip(p, origin))) for p in positions]
    for face, (axis, sign) in enumerate(NORMALS):
        edge = box[axis] if sign > 0 else _F(0)
        distance = abs(float(edge - listener[axis]))
        for ch, point in enumerate(sources):
            image = point - listener
            image[axis] = (2*edge - point[axis]) - listener[axis]
            contact = 1 - distance / abs(float(image[axis]))
            ray = [x-y for x, y in zip(positions[ch], origin)]
            ray[axis] = (2*edges[axis] if sign > 0 else 0.) - positions[ch][axis] - origin[axis]
            travel = hypot(*ray)
            delay = 128 + round((travel - baselines[ch]) * 44100 / 343)
            ears = response(image, 1.)
            if kernel is not None:
                ears = np.stack([np.convolve(ear, kernel) for ear in ears])
            ears = ears * (.445 * level * radius / travel)
            matrix[:, ch, delay:delay+ears.shape[1]] += ears
            if motion:
                motion.taps.append(ears)
                motion.delays.append(delay - 128)
                motion.lengths.append(travel)
            paths.append((face, ch, travel, contact, ears))
    return ((direct, matrix) if split else matrix), paths, motion


# MICRO tapers each block over 128 input samples, before ear filtering.
# Complementary ramps also sum to unity for callbacks shorter than 128.
_FADE = (.5 - .5*np.cos(pi*np.arange(128)/128)).astype("f4")
_BLOCK = 512
_FFT = 1152  # 512 input + 128 overlap + up to 511 filter tail
_RAYS = np.array([axis for axis, _ in NORMALS])
_FAR = np.array([sign > 0 for _, sign in NORMALS])


def _spring_basis():
    # Solve the recovered discrete velocity/position update in blocks.
    # This is the first row of the 2x2 update matrix raised to powers
    # 1..512, so a live edit never runs a Python loop per audio sample.
    w = 2*pi / 8820
    step = np.array([[1-w*w, 1-2*w], [-w*w, 1-2*w]])
    values, vectors = np.linalg.eig(step)
    return (vectors[0] * values**np.arange(1, _BLOCK+1)[:, None]) @ np.linalg.inv(vectors)


_SPRING = _spring_basis()


@lru_cache(maxsize=16)
def _window(n):
    window = np.ones(n+128, "f4")
    window[:128] = _FADE
    window[n:] -= _FADE
    return window


class RoomMotion:
    """Time-varying path delays only while a linked scene is changing."""

    def __init__(self, image, dry):
        paths = image.room_paths
        self.history = np.zeros((2 if image.before else 1, 2, 8704), "f4")
        self.tail = np.zeros((len(self.history), 2, 640), "f4")
        self.position = paths.coordinates
        self.velocity = np.zeros((4, 3))
        self.remaining = 0
        self.target = self.position
        self.radius = paths.radius
        self.ramp = 0
        self.paths = paths
        self.retarget(paths)
        # Recover just the previous window's tail. All earlier filtered
        # samples are already audible, even on a long reflection path.
        for i, samples in enumerate([dry, image.early.history] if image.before else [dry]):
            n = min(self.history.shape[-1], samples.shape[-1])
            if n:
                self.history[i, :, -n:] = samples[:, -n:]
        self._convolve(self.history, _BLOCK, prime=True)

    def retarget(self, paths):
        kernels = np.zeros((len(paths.taps), 2, 512), "f4")
        for row, tap in zip(kernels, paths.taps):
            row[:, :tap.shape[-1]] = tap
        self.spectra = rfft(kernels, n=_FFT)
        # Keep stationary coordinates at rest. During travel the spring
        # follows the exact target, independent of the final rounding error.
        changed = self.paths.target != paths.target
        self.target = np.where(changed, paths.target, self.target)
        if self.paths.radius != paths.radius:
            self.ramp = 8820
        if np.any(changed) and (paths.delays or self.ramp):
            self.remaining = 22050
        self.paths = paths
        self.flush = 640

    @property
    def done(self):
        return self.flush <= 0

    def _move(self, stream, feed, n):
        target = self.target
        trajectory = (_SPRING[:n] @ np.stack([(self.position-target).ravel(), self.velocity.ravel()])
                      ).reshape(n, 4, 3) + target
        self.velocity = trajectory[-1] - (trajectory[-2] if n > 1 else self.position)
        self.position = trajectory[-1]
        edges, origin = trajectory[:, 0], trajectory[:, 1]
        source = trajectory[:, 2:]
        delta = source - origin[:, None]
        direct = (delta**2).sum(axis=-1)
        reflected = (2*edges[:, None, _RAYS]*_FAR - source[:, :, _RAYS] - origin[:, None, _RAYS])
        # Size changes also ramp the radius used for gain. Direct sound
        # stops getting louder inside the requested source radius.
        if self.ramp:
            t = np.minimum(np.arange(1, n+1), self.ramp) / self.ramp
            radius = self.radius + t*(self.paths.radius-self.radius)
            self.ramp = max(0, self.ramp-n)
            self.radius = radius[-1] if self.ramp else self.paths.radius
        else:
            radius = np.full(n, self.paths.radius)
        baseline = np.sqrt(direct)
        feed[:, :2] *= (radius[:, None] / np.maximum(baseline, self.paths.radius)).T
        if self.paths.delays:
            distances = np.sqrt(direct[:, :, None] + reflected**2 - delta[:, :, _RAYS]**2)
            lengths = distances.transpose(2, 1, 0).reshape(12, n)
            travel = distances - baseline[:, :, None]
            moving = travel.transpose(2, 1, 0).reshape(12, n) * (44100/343)
            # Ease into the stationary, rounded taps used for file rendering.
            blend = np.clip((self.remaining - np.arange(1, n+1)) / 1024, 0, 1)
            delays = moving*blend + np.asarray(self.paths.delays)[:, None]*(1-blend)
            samples = np.arange(stream.shape[-1]-n, stream.shape[-1]) - delays
            left = samples.astype(np.intp)
            mix = (samples - left).astype("f4")
            channels = np.arange(12)[:, None] % 2
            x = stream[:, channels, left]
            y = stream[:, channels, left+1]
            gain = (radius/self.paths.radius) * np.array(self.paths.lengths)[:, None] / lengths
            feed[:, 2:] = (x + (y-x)*mix) * (1 + blend*(gain-1))
        self.remaining -= n
        if self.remaining <= 0:
            self.velocity.fill(0)
            self.target = self.position = self.paths.coordinates

    def _convolve(self, stream, n, prime=False):
        size = n+128
        feed = np.empty((len(stream), len(self.spectra), size), "f4")
        feed[:, :2] = stream[:, :, -size:]
        if self.remaining > 0:
            self._move(stream, feed[:, :, -n:], n)
        else:
            for i, delay in enumerate(self.paths.delays):
                end = stream.shape[-1] - delay
                feed[:, i+2] = stream[:, i % 2, end-size:end]
        if not prime:
            feed[:, :, :128] = self.prior
        self.prior = feed[:, :, -128:].copy()
        if prime:
            feed[:, :, n:] *= 1 - _FADE
        else:
            feed *= _window(n)
        signal = rfft(feed, n=_FFT)
        result = irfft(np.einsum("rcf,cef->ref", signal, self.spectra))
        result[:, :, :640] += self.tail
        self.tail = result[:, :, n:n+640].copy()
        return result[:, :, :n]

    def process(self, streams):
        output = np.empty_like(streams)
        for start in range(0, streams.shape[-1], _BLOCK):
            chunk = streams[:, :, start:start+_BLOCK]
            n = chunk.shape[-1]
            stream = np.concatenate((self.history, chunk), axis=-1)
            if self.remaining <= 0:
                self.flush -= n
            output[:, :, start:start+n] = self._convolve(stream, n)
            self.history = stream[:, :, -8704:].copy()
        return output
