"""Frequency-dependent loss on individual first reflections only."""

from functools import lru_cache
from math import exp, hypot, pi

import numpy as np


# Order is also the dial's order. Middle three columns are broad-band
# level differences relative to glass in a dry-subtracted 10 m room
# (see docs/field-notes.md). The bass and air tails are sleight voicings.
_BANDS = (0, 65, 240, 1500, 7000, 11500, 18000)
_MATERIALS = {
    "glass":   (0,  0,     0,     0,     0,     0,    0),
    "brick":   (0, -.05, -.11, -2.63,  -.70,  -1.5,  -2),
    "drywall": (0, -.22, -1.07, -2.74, -.89,  -3.5,  -5),
    "curtains":(0, -.15, -.55, -4.69, -3.80,  -8.5, -12),
    "drapes":  (0, -.60, -4.20,-12.82, -9.23, -19., -25),
}
MATERIALS = tuple(_MATERIALS)


@lru_cache(maxsize=256)
def material_kernel(rate, softness):
    """Short minimum-phase reflection with no added bulk delay."""
    if not softness:
        return None
    position = softness * (len(MATERIALS) - 1)
    index = min(int(position), len(MATERIALS) - 2)
    a, b = (np.asarray(_MATERIALS[name]) for name in MATERIALS[index:index+2])
    # Blend before generating the filter. Crossfading delayed outputs would
    # introduce phase cancellations between neighbouring materials.
    levels = a + (position - index) * (b - a)
    size = 2048
    db = np.interp(np.fft.rfftfreq(size, 1/rate), _BANDS, levels)
    cepstrum = np.fft.irfft(db * (np.log(10) / 20))
    cepstrum[1:size//2] *= 2
    cepstrum[size//2+1:] = 0
    impulse = np.fft.irfft(np.exp(np.fft.rfft(cepstrum)))
    kernel = impulse[:round(rate * .006)].astype("f4")
    kernel.flags.writeable = False
    return kernel


def wall_kernel(rate, softness):
    """A causal shelf from the existing hard reflection to a muted return.

    Retain the same onset. A short decaying average carries the low end.
    Blend in amplitude ratios so the high end falls away early enough to
    hear small edits. These endpoints are voicings, not measured materials.
    """
    if not softness:
        return None
    pole = exp(-2 * pi * 1100 / rate)
    low = pole ** np.arange(round(rate * .003), dtype=np.float64)
    low /= low.sum()
    high = 10 ** (-1.5 * softness)  # 30 dB of additional treble loss at full softness
    kernel = low * (1 - high)
    kernel[0] += high
    return (kernel * 10 ** (-.035 * softness)).astype("f4")


# The listener is at the origin. Positive axes are right, forward and up.
FACES = ("left", "right", "front", "rear", "ceiling", "floor")
NORMALS = ((0,-1), (0,1), (1,1), (1,-1), (2,1), (2,-1))
DEFAULT_ROOM = (5.,)
MAX_DISTANCE = 25.  # 50 m across a linked room


def surfaces(settings, softness):
    if len(settings) == 1:
        return settings * 6 + (softness,) * 6
    return settings


def reflections(points, settings, *, clearance=.35):
    """Mirror both emitters in each plane. Move only obstructing planes
    outwards, leaving the requested distances intact on the return trip."""
    for face, (axis, sign) in enumerate(NORMALS):
        distance = max(settings[face], clearance + max(sign * p[axis] for p in points))
        for channel, point in enumerate(points):
            image = list(point)
            image[axis] = 2 * sign * distance - point[axis]
            # Specular contact is where the listener-to-image ray crosses the plane.
            fraction = distance / abs(image[axis])
            yield face, channel, image, 1 - fraction, settings[6+face]

# Approximate the measured early-return spacing of a linked MICRO room.
# One unit is the size dial. A source .2 units ahead gives excess paths
# of .314 (floor), .38 (front), .54 (ceiling), .618 (sides) and 1.2 (rear).
# The same box rotates neither with the source nor with the camera.
_SCALED_BOX = (.397, .397, .39, .60, .356, .237)


def spatial_returns(points, settings, scaled):
    """Return geometric and scaled-room paths in the same meter contract."""
    if not scaled:
        for face, channel, image, contact, softness in reflections(points, settings):
            path = hypot(*image)
            yield face, channel, image, contact, softness, path, .46 / max(path, 4)
        return
    size = 2 * settings[0]
    lengths = [hypot(*point) for point in points]
    unit = [tuple(.2*x/r for x in point) for point, r in zip(points, lengths)]
    for face, channel, image, contact, softness in reflections(unit, _SCALED_BOX+tuple(settings[6:]), clearance=0):
        travel = hypot(*image)
        # Scale only the delay after the direct arrival. Changing the
        # room size leaves the source distance and return level alone.
        path = lengths[channel] + size*(travel-.2)
        # Set the zero dB reference from the measured reflected/direct
        # ratio with Curtains at 10 m. This is independent of size.
        gain = .392 / (travel * lengths[channel])
        yield face, channel, image, contact, softness, path, gain
