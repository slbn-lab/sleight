"""Loudness, peak and ceiling shared by file, live and loop playback.

Loudness follows Recommendation ITU-R BS.1770-5 (11/2023): K-weighting, 400 ms
blocks with 75% overlap, an absolute gate at -70 LKFS and a relative gate
10 LU below. True peak follows its Annex 2 with four times oversampling.
"""

from math import exp

import numpy as np
from pedalboard import HighpassFilter, HighShelfFilter, Pedalboard

# R 128 and AES77 keep one decibel below full scale for what follows the meter.
CEILING = 10 ** (-1 / 20)


def k_weighting():
    # The second stage of BS.1770 has Q 0.5, which is two equal first-order
    # sections. This shelf is fitted to the first stage at 44.1 kHz and stays
    # within 0.06 dB of the recommendation from 30 Hz to 18 kHz.
    return Pedalboard([HighShelfFilter(1500, 4.1, 0.7),
                       HighpassFilter(38.135), HighpassFilter(38.135)])


def loudness(audio, rate):
    """Gated programme loudness in LKFS of (channels, frames). Silence is -inf."""
    meter = LoudnessMeter(rate)
    meter.add(audio)
    return meter.value()


class LoudnessMeter:
    """The same loudness for a signal that arrives in blocks of any size.

    Keeps the weighting state between blocks and one power sum per 100 ms,
    so a whole song is measured without holding it.
    """

    def __init__(self, rate):
        self.rate = rate
        self.weighting = k_weighting()
        self.hop = round(rate * .1)
        self.sums = []
        self.partial = 0.
        self.filled = 0

    def add(self, audio):
        audio = np.atleast_2d(np.asarray(audio, dtype="f4"))
        weighted = (self.weighting.process(audio, self.rate, reset=False).astype("f8") ** 2).sum(axis=0)
        while len(weighted):
            take = min(self.hop - self.filled, len(weighted))
            self.partial += float(weighted[:take].sum())
            self.filled += take
            weighted = weighted[take:]
            if self.filled == self.hop:
                self.sums.append(self.partial)
                self.partial, self.filled = 0., 0

    def value(self):
        sums = np.asarray(self.sums)
        if len(sums) < 4:
            # Shorter than one 400 ms block: the mean power of what there is.
            frames = len(sums) * self.hop + self.filled
            if not frames:
                return -np.inf
            blocks = np.array([(sums.sum() + self.partial) / frames])
        else:
            total = np.concatenate(([0.], np.cumsum(sums)))
            blocks = (total[4:] - total[:-4]) / (4 * self.hop)

        def level(power):
            return -.691 + 10 * np.log10(power) if power > 0 else -np.inf
        kept = blocks[blocks > 10 ** ((-70 + .691) / 10)]
        if not len(kept):
            return -np.inf
        kept = kept[kept > 10 ** ((level(kept.mean()) - 10 + .691) / 10)]
        return level(kept.mean()) if len(kept) else -np.inf


_PHASES = 4
_TAPS = np.arange(-24, 24) + .5
_INTERPOLATOR = (np.sinc(_TAPS / _PHASES) * np.kaiser(len(_TAPS), 8.)).reshape(-1, _PHASES).T


def true_peak(audio):
    """Largest reconstructed magnitude of (channels, frames), linear."""
    audio = np.atleast_2d(np.asarray(audio, dtype="f8"))
    peak = float(np.max(abs(audio), initial=0.))
    for row in audio:
        for phase in _INTERPOLATOR:
            peak = max(peak, float(np.max(abs(np.convolve(row, phase / phase.sum())), initial=0.)))
    return peak


class Following:
    """The original and the scene at levels that follow their loudness over
    half a second, as live playback does, with a 12 ms crossing between them.
    Shared by whole-song playback and its export so both give the same level."""

    def __init__(self, rate, bypass=False):
        self.rate = rate
        self.weights = [k_weighting(), k_weighting()]
        self.powers = None
        self.levels = None
        self.mix = float(bypass)

    def apply(self, dry, wet, match, bypass):
        count = dry.shape[1]
        power = np.array([np.mean(weight.process(x, self.rate, reset=False).astype("f8") ** 2)
                          for weight, x in zip(self.weights, (dry, wet))])
        self.powers = power if self.powers is None else self.powers + (power - self.powers) * follower(count, .5, self.rate)
        target = np.ones(2)
        if match and self.powers.min() > 1e-10:
            target = np.sqrt(self.powers.min() / self.powers)
        levels = target if self.levels is None else self.levels + (target - self.levels) * follower(count, .05, self.rate)
        ramps = [np.linspace(a, b, count, dtype=np.float32) for a, b in
                 zip(levels if self.levels is None else self.levels, levels)]
        self.levels = levels
        goal = float(bypass)
        if goal != self.mix:
            step = np.arange(1, count + 1) / (self.rate * .012)
            mix = np.clip(self.mix + np.sign(goal - self.mix) * step, 0, 1)
        else:
            mix = np.full(count, goal)
        self.mix = float(mix[-1])
        mix = mix.astype(np.float32)
        return wet * ramps[1] * (1 - mix) + dry * ramps[0] * mix


class Ceiling:
    """Hold a signal under the ceiling without a jump in gain.

    Gain falls along a short ramp that ends on the first sample that needs
    it and returns over 300 ms. Nothing is delayed, so a peak in the first
    samples of a block still meets a shorter ramp.
    """

    def __init__(self, rate, limit=CEILING, attack=64):
        self.limit = limit
        self.gain = 1.
        self.slope = 1 / attack
        self.release = -np.expm1(-1 / (.3 * rate))

    def envelope(self, magnitude):
        """Gain for each sample of a block whose largest magnitudes are given."""
        n = len(magnitude)
        if self.gain >= 1 and float(np.max(magnitude, initial=0.)) <= self.limit:
            return np.ones(n)
        allowed = self.limit / np.maximum(self.limit, magnitude)
        if float(allowed.min()) >= 1:
            # Only the return remains.
            curve = 1 - (1 - self.gain) * (1 - self.release) ** np.arange(1, n + 1)
            self.gain = float(curve[-1])
            return curve
        reach = allowed.tolist()
        for i in range(n - 2, -1, -1):
            reach[i] = min(reach[i], reach[i + 1] + self.slope)
        gain, curve = self.gain, np.empty(n)
        for i in range(n):
            gain = min(reach[i], gain + (1 - gain) * self.release)
            curve[i] = gain
        self.gain = gain
        return curve


def follower(frames, seconds, rate):
    """Fraction of the way a one-pole average moves in this many frames."""
    return 1 - exp(-frames / (seconds * rate))


class MonoMonitor:
    """Temporary listening fold after matching and limiting, outside saved audio."""

    def __init__(self, rate):
        self.held = False
        self.amount = 0.
        self.fade = max(1, round(.010 * rate))

    def process(self, block):
        if not self.held and not self.amount:
            return block
        centre = (block[0] + block[1]) * .5
        if self.held and self.amount == 1:
            return np.stack((centre, centre))
        step = (1 if self.held else -1) / self.fade
        mix = np.clip(self.amount + np.arange(1, block.shape[1]+1)*step, 0., 1.)
        self.amount = mix[-1]
        mix = mix.astype("f4")
        return block * (1-mix) + centre * mix
