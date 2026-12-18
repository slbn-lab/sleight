"""Measured binaural direct path and first-order image sources."""

from copy import copy
from functools import lru_cache
from math import atan2, cos, degrees, hypot, radians, sin
from pathlib import Path

import numpy as np
from pedalboard import HighpassFilter, Pedalboard

from .linked_room import RoomMotion, build_room
from .walls import material_kernel, spatial_returns
from .width import StereoWidth


# SADIE II subjects bundled as sadie-ID.npy, in the order scene packets index
# them. Each value is the interface word and its full description.
SADIE_HEADS = {
    "d1": ("ku100", "Neumann KU100 dummy head"),
    "d2": ("kemar", "GRAS KEMAR dummy head"),
    "h3": ("h3", "SADIE II human subject H3"),
    "h4": ("h4", "SADIE II human subject H4"),
}


FITTED_HEADS = {
    "vr": ("dearVR", "sleight fit of dearVR MICRO’s dearVR profile"),
    "orbit": ("AMBEO Orbit", "sleight fit of dearVR MICRO’s AMBEO Orbit profile"),
}
HEADS = {**SADIE_HEADS, **FITTED_HEADS}
FOCUS_STOPS = (0, 5, 10, 15, 20, 25, 32, 40, 50, 66, 85, 100)


def _diffuse_power(grid):
    # Solid-angle weighted mean power over 100 Hz to 16 kHz, both ears.
    power = abs(np.fft.rfft(grid.astype(float), n=_FFT)) ** 2
    band = (_HZ >= 100) & (_HZ <= 16000)
    weights = np.cos(np.radians(np.arange(-90, 91, 15)))
    return float(np.tensordot(weights, power[..., band].mean(axis=(1, 2, 3)), axes=1) / weights.sum())


@lru_cache(maxsize=None)
def measurements(head="d1"):
    if head not in SADIE_HEADS:
        raise ValueError(f"Unknown head {head}")
    grid = np.load(Path(__file__).parent / f"hrtf/sadie-{head}.npy", allow_pickle=False)
    if head == "d1":
        return grid
    # SADIE equalises every head to its own diffuse field, so their spectra
    # already agree. Align broadband level to D1 so a change of head is not
    # heard as a change of loudness.
    return (grid * (_diffuse_power(measurements()) / _diffuse_power(grid)) ** .5).astype("f4")


# Interpolate timbre and arrival independently. A blend of delayed waveforms
# cancels treble between grid points, even for an unchanged source spectrum.
_FFT = 512
_OMEGA = 2 * np.pi * np.fft.rfftfreq(_FFT)
_HZ = _OMEGA * 44100 / (2 * np.pi)
_TAPER = np.ones(_FFT)
# Suppress wraparound from fractional phase at Nyquist. The measured
# direct arrivals lie well inside this window.
_TAPER[:80] = np.clip((np.arange(80) - 64) / 15, 0, 1)
_TAPER[-80:] = _TAPER[:80][::-1]


def minimum_phase_log(magnitude_log):
    cepstrum = np.fft.irfft(magnitude_log)
    cepstrum[..., 1:_FFT//2] *= 2
    cepstrum[..., _FFT//2+1:] = 0
    return np.fft.rfft(cepstrum)


@lru_cache(maxsize=None)
def spectral_grid(head="d1"):
    measured = np.fft.rfft(measurements(head).astype(float), n=_FFT)
    log_mag = np.log(np.maximum(abs(measured), 1e-6))
    full = minimum_phase_log(log_mag)
    # Estimate excess delay from phase slope where both ears have useful
    # signal. This stays independent of which sample has the largest peak.
    band = _HZ <= 1500
    phase = np.unwrap(np.angle(measured[..., band]) - full.imag[..., band])
    w = _OMEGA[band]
    delay = -(phase @ w) / (w @ w)
    # Reduce fine pinna detail, keeping the bass and broad head shadow.
    # Smooth along frequency with a normalized Gaussian, extending endpoints.
    x = np.arange(-36, 37)
    weights = np.exp(-.5 * (x / 12)**2)
    padded = np.pad(log_mag, [(0, 0)]*3 + [(36, 36)], mode="edge")
    smooth = np.lib.stride_tricks.sliding_window_view(padded, len(x), axis=-1) @ (weights / weights.sum())
    mix = np.clip((_HZ - 600) / 1400, 0, 1)
    soft = minimum_phase_log(log_mag + mix * (smooth - log_mag))
    return full, soft, delay


def focused_spectrum(full, delays, focus):
    """Approximate MICRO's two ranges on our own measured heads."""
    # At halfway remove common ear coloration, limiting notch boosts to
    # 10 dB. A common real gain keeps relative phase fixed above halfway.
    power = np.exp(2 * full.real)
    common = .5 * np.log(np.maximum(power.mean(axis=0), .1))
    flat = full.real - common
    if focus >= .5:
        return full - 2 * (1 - focus) * common, delays

    # At zero retain broadband ear balance but remove spectral detail
    # and align arrivals. The near ear stays put. The measured 60-degree
    # sweep restores most delay before spectral cues begin to return.
    gain = .5 * np.log(np.exp(2 * flat).mean(axis=1, keepdims=True))
    detail = 1 - min(1., (.5 - focus) / .35) ** 2
    timing = min(1., focus / .15)
    return (gain + detail * (flat - gain + 1j * full.imag),
            delays.min() + timing * (delays - delays.min()))


def _envelope(fit):
    # A one-sided real cepstrum reconstructs smooth minimum-phase tone.
    # The last parameter is an arrival offset, interpolated separately.
    cep = fit[..., :-1].copy()
    cep[..., 1:] *= 2
    return np.fft.rfft(cep, n=_FFT)


@lru_cache(maxsize=2)
def profile_fit(head):
    grid = np.load(Path(__file__).parent / f"hrtf/fit-{head}.npy", allow_pickle=False).astype(float)
    # Match KU100's diffuse power once at full focus. Apply the same gain
    # at every focus stop, preserving level changes across the sweep.
    power = np.exp(2 * _envelope(grid[-1]).real)
    weights = np.cos(np.radians(np.arange(-90, 91, 15)))
    band = (_HZ >= 100) & (_HZ <= 16000)
    level = np.average(power[..., band].mean(axis=(1, 2, 3)), weights=weights)
    grid[..., 0] += .5 * np.log(_diffuse_power(measurements()) / level)
    return grid


def response(x, y, z, focus, head="d1", *, combined=False):
    """Axes are right, forward and up. Return two causal ear filters."""
    az = (degrees(atan2(x, y)) % 360) / 10
    el = (degrees(atan2(z, hypot(x, y))) + 90) / 15
    a, e = int(az) % 36, min(12, int(el))
    da, de = az % 1, el - e

    def interpolate(grid):
        def ring(i):
            return (1 - da) * grid[i, a] + da * grid[i, (a + 1) % 36]
        return (1 - de) * ring(e) + de * ring(min(e + 1, 12))

    if head in FITTED_HEADS:
        grid = profile_fit(head)
        stop = min(len(FOCUS_STOPS)-1, max(1, int(np.searchsorted(FOCUS_STOPS, 100*focus))))
        low, high = FOCUS_STOPS[stop-1:stop+1]
        t = (100*focus - low) / (high-low)
        fit = interpolate(grid[stop]) if t == 1 else (
            (1-t)*interpolate(grid[stop-1]) + t*interpolate(grid[stop]))
        log_h = _envelope(fit)
        delay = 96 + fit[:, -1]
    else:
        full, soft, delays = spectral_grid(head)
        log_h = interpolate(full)
        delay = interpolate(delays)
        if combined and focus < 1:
            log_h, delay = focused_spectrum(log_h, delay, focus)
        elif focus < 1:
            target = log_h + (1 - focus) * (interpolate(soft) - log_h)
            # Match the affected band's pink-weighted power per ear, leaving
            # frequencies below 600 Hz alone throughout the sweep.
            weight = np.where((_HZ >= 2000) & (_HZ <= 16000), 1 / np.maximum(_HZ, 1), 0)
            correction = .5 * np.log((np.exp(2*log_h.real) @ weight) /
                                      (np.exp(2*target.real) @ weight))
            log_h = target + correction[:, None] * shelf()
    spectrum = np.exp(log_h - 1j * delay[:, None] * _OMEGA)
    return (np.fft.irfft(spectrum) * _TAPER).astype("f4")


@lru_cache(maxsize=1)
def shelf():
    return minimum_phase_log(np.clip((_HZ - 600) / 1400, 0, 1))


def deposit(matrix, channel, impulse, delay, gain):
    # Band-limited fractional delay instead of a two-tap treble rolloff.
    i = int(delay)
    taps = np.arange(-16, 17)
    kernel = np.sinc(taps - (delay - i)) * np.blackman(len(taps))
    kernel /= kernel.sum()
    start = i - 16
    for ear, data in enumerate(impulse):
        delayed = np.convolve(data, kernel)
        matrix[ear, channel, start:start + len(delayed)] += gain * delayed


class StereoFIR:
    """Overlap-save convolution, including short final blocks and live callbacks."""

    def __init__(self, matrix):
        nonzero = np.flatnonzero(np.any(matrix, axis=(0, 1)))
        length = int(nonzero[-1]) + 1 if len(nonzero) else 1
        self.overlap = length - 1
        self.history = np.zeros((2, self.overlap), dtype="f4")
        self.fft_size = 1 << (length + 511).bit_length()
        self.block = self.fft_size - self.overlap
        self.kernel = np.fft.rfft(matrix[:, :, :length], n=self.fft_size)

    def prime(self, data):
        # Overlap-save carries only the input tail. No inverse FFT is
        # needed for output that would be discarded before a crossfade.
        n = min(self.overlap, data.shape[1])
        if n:
            self.history[:, -n:] = data[:, -n:]

    def process(self, data):
        output = np.empty_like(data)
        for i in range(0, data.shape[1], self.block):
            part = data[:, i : i + self.block]
            segment = np.concatenate((self.history, part), axis=1)
            spectrum = np.fft.rfft(segment, n=self.fft_size)
            ears = np.fft.irfft(
                (spectrum[None, :, :] * self.kernel).sum(axis=1), n=self.fft_size
            )
            output[:, i : i + part.shape[1]] = ears[
                :, self.overlap : self.overlap + part.shape[1]
            ]
            if self.overlap:
                self.history = segment[:, -self.overlap :].copy()
        return output


class BinauralImage:
    def __init__(self, rate, controls, kernel=None, head="d1", order=None, width=.5, angle=54, walls=(), reflection_gain=1., scaled=False, micro=False, *, split=False):
        breadth, room, cutoff, _, azimuth, elevation, distance, focus = controls
        if rate != 44100:
            raise ValueError("SADIE grids require the internal 44100 Hz scene bus")
        self.motion = self.room_paths = None
        if micro:
            placed, self.paths, self.room_paths = build_room(
                2 * walls[0], azimuth, elevation, angle, focus, head, walls[6],
                reflection_gain, response if head in SADIE_HEADS else None, split=split,
            )
            self.cutoff = 0
            self.order = order
            if split:
                self.impulses = placed
            else:
                self._combined(rate, placed, width, cutoff)
            return
        az, el = radians(azimuth), radians(elevation)
        direct = np.zeros((2, 2, int(rate * (.225 if walls else .12))), dtype="f4")
        addition = np.zeros_like(direct)
        # The saved MICRO width 30 measured ±27° on the horizontal
        # plane. Rotate the pair on its original radius so the wider
        # spacing doesn't push a distant emitter through a wall.
        forward, lateral = distance, .2 * distance
        if order is not None:
            radius = hypot(forward, lateral)
            forward, lateral = radius * cos(radians(angle / 2)), radius * sin(radians(angle / 2))
        self.paths = []
        self.cutoff = cutoff if order is None else 0
        points = []
        for channel, offset in enumerate((-lateral, lateral)):
            x = forward * cos(el) * sin(az) + offset * cos(az)
            y = forward * cos(el) * cos(az) - offset * sin(az)
            z = forward * sin(el)
            points.append((x,y,z))
            length = hypot(x, y, z)
            hrir = response(x, y, z, focus, head, combined=order is not None)
            deposit(direct, channel, hrir, length * rate / 343, 0.7 / length)
            # The source moves inside a symmetric room. Even at the
            # narrowest setting both emitters fit at maximum range.
            if walls or not breadth or not room or not reflection_gain:
                continue
            half_width = 6.3 + 2 * breadth
            for wall in (-half_width, half_width):
                image_x = 2 * wall - x
                path = hypot(image_x, y, z)
                # Bake absorption into the reflected ear responses once per
                # pose, before adding the independent stereo widening path.
                bounce = response(image_x, y, z, 1, head)
                if kernel is not None:
                    bounce = np.stack([np.convolve(ear, kernel) for ear in bounce])
                deposit(
                    addition,
                    channel,
                    bounce,
                    path * rate / 343,
                    reflection_gain * 0.8 * breadth * room / path,
                )
        if walls and breadth and room and reflection_gain:
            for face, channel, image, contact, softness, path, level in spatial_returns(points, walls, scaled):
                gain = reflection_gain * breadth * room * level
                bounce = response(*image, 1, head)
                material = material_kernel(rate, softness)
                if material is not None:
                    bounce = np.stack([np.convolve(ear, material) for ear in bounce])
                deposit(addition, channel, bounce, path * rate / 343, gain)
                self.paths.append((face, channel, path, contact, gain * bounce))
        self.order = order
        if split:
            self.impulses = direct, addition
            return
        if order is not None:
            # Use the same placement, walls included, on both routes. Only
            # the extra width goes through low bypass. During a sweep the
            # delay varies with time, so its position in the chain matters.
            self._combined(rate, direct + addition, width, cutoff)
            return
        # Preserve the original width and wall filtering for classic presets.
        lag = round(0.0037 * rate)
        level = breadth * (1 - room)
        side = 0.10 * level * (direct[0] - direct[1])
        side[:, lag:] += 0.17 * level * direct.mean(axis=0)[:, :-lag]
        addition[0] += side
        addition[1] -= side
        self.filters = []
        self.addition = None
        if cutoff and addition.any():
            self.filters = [
                Pedalboard(
                    [HighpassFilter(cutoff_frequency_hz=cutoff) for _ in range(2)]
                )
                for _ in range(2)
            ]
            self.addition = StereoFIR(addition)
        else:
            direct += addition
        self.direct = StereoFIR(direct)

    def _combined(self, rate, placed, width, cutoff):
        self.direct = StereoFIR(placed)
        self.before = StereoWidth(rate, width, cutoff) if self.order < 1 else None
        self.after = StereoWidth(rate, width, cutoff) if self.order > 0 else None
        if self.before:
            # Both routes use the same spectrum but carry different tails.
            self.early = copy(self.direct)
            self.early.history = np.zeros_like(self.direct.history)

    def move_from(self, previous, history):
        # Both routes retain their existing dispersion and cutoff state.
        self.before, self.after = previous.before, previous.after
        self.motion = previous.motion or RoomMotion(previous, history)
        self.motion.retarget(self.room_paths)

    def set_width(self, amount):
        for stage in (self.before, self.after):
            if stage:
                stage.configure(amount)

    def prime(self, dry):
        """Warm a new pose without rendering inaudible convolution output."""
        if self.order is None:
            self.process(dry)
            return
        if self.after:
            # The downstream width filters need the actual placed signal.
            self.after.process(self.direct.process(dry))
        else:
            self.direct.prime(dry)
        if self.before:
            self.early.prime(self.before.process(dry))

    def process(self, dry):
        if self.motion:
            streams = [dry]
            if self.before:
                streams.append(self.before.process(dry))
            placed = self.motion.process(np.stack(streams))
            wet = placed[0]
            if self.after:
                wet += self.order * self.after.process(wet)
            if self.before:
                wet += (1-self.order) * placed[1]
            if self.motion.done:
                self.direct.prime(self.motion.history[0])
                if self.before:
                    self.early.prime(self.motion.history[1])
                self.motion = None
            return wet
        wet = self.direct.process(dry)
        if self.order is not None:
            # Each endpoint contributes its own addition, never a second
            # copy of the underlying signal.
            if self.after:
                wet += self.order * self.after.process(wet)
            if self.before:
                wet += (1-self.order) * self.early.process(self.before.process(dry))
            return wet
        if self.addition:
            filtered = np.stack(
                [f.process(s, 44100, reset=False) for f, s in zip(self.filters, dry)]
            )
            wet += self.addition.process(filtered)
        return wet
