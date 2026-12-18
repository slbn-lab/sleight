"""A direct stereo image and first-order virtual room reflections."""

from math import cos, hypot, pi, sin

import numpy as np
from pedalboard import HighpassFilter, Pedalboard

from .binaural import HEADS, BinauralImage, StereoFIR, deposit
from .preset import STEREO, UNIFIED_SCENE, unified_controls
from .walls import material_kernel, reflections, surfaces, wall_kernel
from .stereo import StereoBreadth, StereoMatrix
from .width import StereoWidth


class _WidthOnly:
    paths = ()

    def __init__(self, rate, amount, cutoff):
        self.stage = StereoWidth(rate, amount, cutoff)

    def set_width(self, amount):
        self.stage.configure(amount)

    def process(self, audio):
        return audio + self.stage.process(audio)


class _Image:
    def __init__(self, rate, controls, kernel=None, walls=(), reflection_gain=1., matrix=None):
        self.wall = kernel
        breadth, room, cutoff, position = controls
        self.matrix = StereoMatrix(rate, matrix, position) if matrix else None
        self.diffusion = StereoBreadth(rate, breadth) if matrix else None
        if matrix:
            # Keep the room independent of synthesis and the final pan.
            position, breadth = 0., .5
        self.rate = rate
        self.filters = (
            [
                Pedalboard(
                    [HighpassFilter(cutoff_frequency_hz=cutoff) for _ in range(2)]
                )
                for _ in range(2)
            ]
            if cutoff
            else []
        )
        extra = len(kernel) - 1 if kernel is not None else 0
        self.tail = np.zeros((2, int(rate * 0.04) + 18 + extra), dtype=np.float32)
        self.far, self.near = (0, 1) if position >= 0 else (1, 0)
        pan_angle = abs(position) * pi / 2
        self.pan = (cos(pan_angle), sin(pan_angle))
        self.taps = []
        self.paths = []
        self.cutoff = cutoff
        self.returns = None
        self.return_impulse = None
        if walls and breadth and room and reflection_gain:
            points = [(position * .7 + offset, 1.4, 0) for offset in (-.32,.32)]
            impulses = np.zeros((2,2,int(rate*.20)), dtype="f4")
            for face, channel, image, contact, softness in reflections(points, walls):
                path = hypot(*image)
                # Pan has an instantaneous direct signal. Delay each return
                # by the excess path only, with the same free-field ear pair.
                direct = hypot(*points[channel])
                material = material_kernel(rate, softness)
                if material is None:
                    material = np.ones(1, "f4")
                ears = np.zeros((2,len(material)), "f4")
                for ear, sign in enumerate((-1,1)):
                    distance = hypot(image[0] - sign*.0875, *image[1:])
                    delay = (distance-direct)*rate/343
                    facing = sign*image[0]/distance
                    gain = reflection_gain*.37*breadth*room*(1+.32*facing)/max(distance,4)
                    ears[ear] = gain * material
                    deposit(impulses[ear:ear+1], channel, ears[ear:ear+1], delay, 1)
                self.paths.append((face,channel,path,contact,ears))
            self.returns = StereoFIR(impulses)
            self.return_impulse = impulses
        # Each stereo channel is an emitter. Two unequal walls prevent a
        # centered mono source from yielding identical reflection patterns.
        for channel, emitter in enumerate(() if walls or not room or not reflection_gain else (-0.32, 0.32)):
            x = position * 0.7 + emitter
            for wall in (-1.9 - 2.0 * breadth, 2.45 + 1.6 * breadth):
                image = 2 * wall - x
                for ear, ear_x in enumerate((-0.0875, 0.0875)):
                    distance = hypot(image - ear_x, 1.4)
                    delay = rate * (distance - hypot(x, 1.4)) / 343
                    facing = (1 if ear else -1) * image / distance
                    gain = reflection_gain * 0.64 * breadth * room * (1 + 0.32 * facing) / distance
                    # Band-limited fractional delay, as in the 3D path.
                    whole = int(delay)
                    span = np.arange(-16, 17)
                    kernel = np.sinc(span - (delay - whole)) * np.blackman(len(span))
                    self.taps.append((channel, ear, whole, (gain * kernel / kernel.sum()).astype("f4")))
        self.source_width = breadth * (1 - room)

    def set_width(self, amount):
        self.matrix.set_width(amount)

    def return_response(self):
        if self.return_impulse is not None:
            return self.return_impulse
        matrix = np.zeros((2, 2, self.tail.shape[1]), "f4")
        for channel, ear, whole, kernel in self.taps:
            if self.wall is not None:
                kernel = np.convolve(kernel, self.wall)
            start = whole-16
            matrix[ear, channel, start:start+len(kernel)] += kernel
        return matrix

    def process(self, dry):
        direct = dry.copy()
        direct[self.far] *= self.pan[0]
        direct[self.near] += self.pan[1] * dry[self.far]
        # Keep dual-mono power steady as the two channels converge.
        direct *= 1 / (1 + self.pan[1]) ** .5
        excitation = direct
        if self.filters:
            excitation = np.stack(
                [
                    f.process(samples, self.rate, reset=False)
                    for f, samples in zip(self.filters, direct)
                ]
            )
        history = np.concatenate((self.tail, excitation), axis=1)
        size = dry.shape[1]
        offset = self.tail.shape[1]
        # Keep the uncolored history for the stereo widening path below.
        reflected = history if self.wall is None else [
            np.convolve(row, self.wall) for row in history
        ]
        wet = direct.copy()
        if self.returns:
            wet += self.returns.process(excitation)
        for channel, ear, whole, kernel in self.taps:
            start = offset - whole - 16
            wet[ear] += np.convolve(reflected[channel][start : start + size + 32], kernel, mode="valid")
        # Opposite-polarity addition preserves the source contribution in mono.
        # A short delayed mid component gives a mono emitter controllable breadth.
        if self.diffusion:
            shift = self.diffusion.process(excitation)
        else:
            lag = round(0.0037 * self.rate)
            shift = .17*self.source_width*history[:, offset-lag:offset-lag+size].mean(axis=0)
            shift += 0.10 * self.source_width * (excitation[0] - excitation[1])
        wet[0] += shift
        wet[1] -= shift
        self.tail = history[:, -offset:].copy()
        if self.matrix:
            return self.matrix.process(wet, (dry[0]-dry[1])*.5)
        return wet


_DELAY_WINDOW = np.blackman(33)
_DELAY_TAPS = np.arange(-16, 17)


def _shift(row, delay):
    """Move one response by a fractional frame, keeping its causal part."""
    if not delay:
        return row
    frames = np.asarray(row)
    whole = round(delay)
    start = whole
    if abs(delay - whole) > 1e-7:
        kernel = np.sinc(_DELAY_TAPS - (delay - whole)) * _DELAY_WINDOW
        frames = np.convolve(frames, kernel / kernel.sum())
        start -= 16
    if start < 0:
        return frames[-start:]
    return np.pad(frames, (start, 0))


def _direct_times(direct):
    # Locate the diagonal direct lobes with an energy centroid. The
    # smoothly falling window favors onset over head/shoulder tails, and
    # avoids jumps as adjacent peaks trade places while the source turns.
    diagonal = direct[[0, 1], [0, 1]]
    active = np.flatnonzero(np.any(diagonal, axis=0))
    onset = active[0]
    clock = np.arange(diagonal.shape[1])
    weight = diagonal**2 * np.exp(-np.maximum(0, clock-onset)/24)
    return weight @ clock / weight.sum(axis=1)


def _placed_response(direct, returns, amount):
    """Register corresponding direct paths before summing with identity."""
    times = _direct_times(direct)
    common = float(times.mean())
    if amount == 1:
        return direct, returns, common
    # Both identity paths start on the same clock. Each ear's delay
    # emerges with placement, retaining its natural interaural difference.
    target = amount * times
    direct_out = np.zeros((2, 2, direct.shape[2]+32), "f4")
    returns_out = np.zeros((2, 2, returns.shape[2]+32), "f4")
    for ear in range(2):
        dry = _shift([1.], target[ear])
        direct_out[ear, ear, :len(dry)] += (1-amount)*dry
        for channel in range(2):
            near = _shift(direct[ear, channel], target[ear]-times[ear])
            direct_out[ear, channel, :len(near)] += amount*near
            # The same translation carries the returns. Their travel
            # relative to the direct ray is preserved within each ear.
            echo = _shift(returns[ear, channel], target[ear]-times[ear])
            returns_out[ear, channel, :len(echo)] += amount*echo
    return direct_out, returns_out, amount*common


class _UnifiedImage:
    """One placement transfer, independent stereo additions and final matrix."""

    def __init__(self, rate, preset):
        amount = preset.placement_amount
        final_width, center, sides, *matrix_tail = preset.matrix
        self.matrix = StereoMatrix(rate, (final_width, center, 0., *matrix_tail), preset.position)
        self.side_gain = 10**(sides/20)-1
        self.order = preset.width_order
        width, cutoff = preset.stereo_width, preset.low_bypass_hz
        self.before = StereoWidth(rate, width, cutoff) if self.order < 1 else None
        self.after = StereoWidth(rate, width, cutoff) if self.order > 0 else None
        gain = 10**(preset.reflection_db/20) if preset.reflections else 0.
        walls = surfaces(preset.walls, preset.softness)
        material = wall_kernel(rate, preset.softness) if not walls and preset.room else None
        self.synthesis = StereoBreadth(rate, preset.breadth) if preset.breadth else None
        self.delay = self.side_path = None
        self.placement = self.early = None
        self.paths = []
        self.cutoff = 0
        response, transport = None, 0.
        if amount:
            base = (.5, preset.room, *preset.base_controls()[2:8])
            spatial = BinauralImage(rate, base, material, preset.head, self.order, width,
                                    preset.emitter_angle, walls,
                                    gain*preset.room if preset.linked_acoustics else gain,
                                    preset.scaled_room, preset.linked_acoustics, split=True)
            direct, returns, transport = _placed_response(*spatial.impulses, amount)
            response = returns.copy()
            response[:, :, :direct.shape[2]] += direct
            if self.side_gain:
                self.side_path = StereoFIR(direct)
            self.paths.extend((face, ch, length, contact, ears*amount)
                              for face, ch, length, contact, ears in spatial.paths)
        if gain and preset.room and amount < 1:
            room = _Image(rate, (0, preset.room, 0, 0), material, walls,
                          gain*(1-amount), STEREO)
            returns = room.return_response()
            shifted = [_shift(row, transport) for row in returns.reshape(4, -1)]
            if response is None:
                response = np.eye(2, dtype="f4")[:, :, None]
            size = max(response.shape[2], *(len(row) for row in shifted))
            response = np.pad(response, ((0,0), (0,0), (0, size-response.shape[2])))
            for (ear, channel), row in zip(np.ndindex(2, 2), shifted):
                response[ear, channel, :len(row)] += row
            self.paths.extend(room.paths)
        if response is not None:
            self.placement = StereoFIR(response)
            if self.before:
                self.early = StereoFIR(response)
        if transport and self.synthesis:
            delay = np.eye(2, dtype="f4")[:, :, None] * _shift([1.], transport)
            self.delay = StereoFIR(delay)

    def set_width(self, amount):
        self.matrix.set_width(amount)

    def process(self, dry):
        wet = self.placement.process(dry) if self.placement else dry.copy()
        if self.after:
            wet += self.order*self.after.process(wet)
        if self.before:
            early = self.before.process(dry)
            wet += (1-self.order)*(self.early.process(early) if self.early else early)
        if self.synthesis:
            # Add only the signed stereo diffusion, on the direct clock.
            side = self.synthesis.process(dry)
            added = np.stack((side, -side))
            wet += self.delay.process(added) if self.delay else added
        if self.side_gain:
            delta = (dry[0]-dry[1])*(.5*self.side_gain)
            sides = np.stack((delta, -delta))
            wet += self.side_path.process(sides) if self.side_path else sides
        return self.matrix.process(wet)


class Scene:
    def __init__(self, rate, controls):
        self.rate = rate
        self.controls = controls
        self.image = self.new_image(controls)
        self.previous = None
        self.queued = None
        self.fade = max(1, round(rate * 0.01))
        self.progress = self.fade
        # Prime the longest reflection plus the dispersion tail.
        self.history_frames = round(rate * .25)
        self.history = np.empty((2, 0), dtype="f4")

    def new_image(self, controls):
        # Pan and spatial packets have four and eight coordinates respectively.
        # A nonzero softness appends one control to either packet. A spatial
        # packet for a head other than D1 carries ten: softness, then the
        # head's index in HEADS.
        if controls[0] == UNIFIED_SCENE:
            return _UnifiedImage(self.rate, unified_controls(controls))
        if controls[0] == -1:
            return _WidthOnly(self.rate, *controls[1:])
        matrix = None
        if controls[0] == -5:
            matrix = controls[1:9]
            controls = (-2, *controls[9:])
        gain = 1.
        micro = controls[0] == -4
        scaled = controls[0] == -3
        if controls[0] in (-2, -3, -4):
            gain = controls[1] * 10**(controls[2]/20)
            controls = controls[3:]
        walls = ()
        if len(controls) >= 16:
            controls, walls = controls[:-12], controls[-12:]
        softness, head = 0, "d1"
        # Combined scenes carry order, stereo amount and full emitter
        # separation. The v7 packet shared the amount with wall breadth.
        order = controls[10] if len(controls) >= 11 else None
        width, angle = controls[11:] if len(controls) == 13 else (controls[0], 54)
        if len(controls) in (10, 11, 13):
            controls, softness, head = controls[:8], controls[8], tuple(HEADS)[int(controls[9])]
        elif len(controls) in (5, 9):
            controls, softness = controls[:-1], controls[-1]
        kernel = wall_kernel(self.rate, softness) if not walls and (matrix or controls[0]) and controls[1] else None
        if len(controls) == 8:
            return BinauralImage(self.rate, controls, kernel, head, order, width, angle, walls, gain, scaled, micro)
        return _Image(self.rate, controls, kernel, walls, gain, matrix)

    def configure(self, controls):
        # Finish a partial crossfade before starting the newest target. Bound
        # work to two images even if callbacks are shorter than the fade.
        if self.previous is not None and self.progress:
            self.queued = controls
            return
        if controls == self.controls:
            return
        # Width-only edits keep both delay lines and the room history.
        # Other changes still transition between complete spatial scenes.
        start = 3 if controls[0] in (-2, -3, -4) else 0
        width_index = 2 if controls[0] == UNIFIED_SCENE else 1 if controls[0] in (-1, -5) else start + 11
        if (len(controls) == len(self.controls)
                and (controls[0] in (UNIFIED_SCENE, -1, -5) or len(controls)-start in (13, 25))
                and controls[:width_index] == self.controls[:width_index]
                and controls[width_index+1:] == self.controls[width_index+1:]):
            self.image.set_width(controls[width_index])
            self.controls = controls
            return
        old = self.controls
        self.controls = controls
        # A moving linked room needs one set of continuously updated rays.
        # Switching heads, routes or stages still uses the full crossfade.
        if (self.previous is None and self.history.size and controls[0] == old[0] == -4
                and self.image.room_paths and controls[1] == old[1] and controls[5] == old[5]
                and controls[12:15] == old[12:15]):
            target = self.new_image(controls)
            target.move_from(self.image, self.history)
            self.image = target
            return
        if self.previous is None:
            self.previous = self.image
        self.image = self.new_image(controls)
        if self.history.size:
            if isinstance(self.image, BinauralImage):
                self.image.prime(self.history)
            else:
                self.image.process(self.history)
        self.progress = 0

    def _process(self, dry):
        wet = self.image.process(dry)
        if self.previous is not None:
            count = min(self.fade - self.progress, dry.shape[1])
            old = (self.previous.process(dry[:, :count]) if self.controls[0] == UNIFIED_SCENE
                   else self.previous.process(dry)[:, :count])
            alpha = (self.progress + np.arange(1, count + 1)) / self.fade
            wet[:, :count] = old + alpha * (wet[:, :count] - old)
            self.progress += count
            if self.progress == self.fade:
                self.previous = None
        keep = self.history_frames
        self.history = np.concatenate((self.history, dry[:, -keep:]), axis=1)[
            :, -keep:
        ].copy()
        return wet

    def process(self, dry):
        if self.queued is None:
            return self._process(dry)
        if self.controls[0] != UNIFIED_SCENE and self.queued[0] != UNIFIED_SCENE:
            wet = self._process(dry)
            if self.previous is None:
                controls, self.queued = self.queued, None
                self.configure(controls)
            return wet
        # A queued reversal starts at the fade boundary, even when it
        # falls inside the device's current callback.
        count = min(self.fade-self.progress, dry.shape[1])
        wet = self._process(dry[:, :count])
        if self.previous is None:
            controls, self.queued = self.queued, None
            self.configure(controls)
        if count < dry.shape[1]:
            return np.concatenate((wet, self._process(dry[:, count:])), axis=1)
        return wet
