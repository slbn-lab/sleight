"""Stereo imaging after the early returns, shared by playback and export."""

from math import cos, pi, sin, sqrt

import numpy as np
from scipy.signal import butter, lfilter

from .width import disperse

BAND_EDGES = (180, 2500)


class StereoBreadth:
    """A short diffused center signal, added with opposite signs."""

    def __init__(self, rate, amount):
        self.gain = .17*amount
        self.tail = np.zeros(round(.0037*rate), dtype="f4")
        self.dispersion = np.zeros((4, 2))

    def process(self, audio):
        history = np.concatenate((self.tail, audio.mean(axis=0)))
        delayed_mid = history[:audio.shape[1]]
        self.tail = history[-len(self.tail):].copy()
        spread, self.dispersion = disperse(self.gain*delayed_mid, self.dispersion)
        return spread


class StereoMatrix:
    def __init__(self, rate, controls, position):
        width, center, sides, balance, bass, low, mid, high = controls
        self.width = self.target = width
        self.ramp = round(rate*.015)
        self.remaining = 0
        self.center = 10**(center/20)
        self.sides = 10**(sides/20)
        self.balance = (1-max(0, balance), 1+min(0, balance))
        angle = abs(position)*pi/2
        self.pan = cos(angle), sin(angle), sqrt(1+sin(angle))
        self.far = int(position < 0)
        # Complementary shelves around the meter boundaries. Compute only
        # departures from flat, so equal gains recombine without phase shift.
        self.high = high
        self.shelves = []
        for freq, delta in zip(BAND_EDGES, (low-mid, mid-high)):
            if delta:
                b,a = butter(1, freq, fs=rate)
                self.shelves.append((b*delta, a, np.zeros(1)))
        self.bass = butter(2, bass, 'highpass', fs=rate) if bass else None
        self.state = np.zeros(2)

    def set_width(self, value):
        self.target = value
        self.remaining = self.ramp

    def process(self, audio, original_side=None):
        if (not self.remaining and self.target == self.center == self.sides == self.high == 1
                and self.balance == (1, 1) and self.pan[1] == 0
                and not self.shelves and self.bass is None):
            return audio
        left, right = audio
        mid = (left+right)*(.5*self.center)
        # Sides trims the recording's difference, leaving the added
        # ambience available even with the original sides pulled down.
        side = (left-right)*.5
        if original_side is not None and self.sides != 1:
            side += (self.sides-1)*original_side
        shaped = side*self.high
        for b,a,state in self.shelves:
            band,state[:] = lfilter(b,a,side,zi=state)
            shaped += band
        if self.remaining:
            n = min(len(side),self.remaining)
            step = (self.target-self.width)/self.remaining
            shaped[:n] *= self.width+step*np.arange(1,n+1)
            self.remaining -= n
            self.width += n*step
            shaped[n:] *= self.target
        else:
            shaped *= self.target
        left[:] = mid+shaped
        right[:] = mid-shaped
        # Fold the far channel into the near one with constant dual-mono
        # power. Balance only attenuates. Focus the lows even after panning.
        keep, cross, norm = self.pan
        audio[1-self.far] += cross*audio[self.far]
        audio[self.far] *= keep
        left *= self.balance[0]/norm
        right *= self.balance[1]/norm
        if self.bass:
            side = (left-right)*.5
            focused,self.state = lfilter(*self.bass,side,zi=self.state)
            delta = focused-side
            left += delta
            right -= delta
        return audio
