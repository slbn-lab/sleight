"""Streaming stereo dispersion. Width is normalized even on the 0–200% display."""

import numpy as np
from scipy.signal import sosfilt


# Four two-sample allpasses from research/wider_core.cpp. Carry the two
# samples per section across callbacks, including when the amount is zero.
_ALLPASS = np.array([[a, 0., -1., 1., 0., -a]
                     for a in (.6923878, .9360654322959, .988229522686, .9987488452737)])


def disperse(samples, state):
    return sosfilt(_ALLPASS, samples, zi=state)


def _crossover(rate, cutoff):
    # Two identical second-order Butterworth highpasses. The dry low band
    # cancels algebraically, so only the newly generated signal needs filtering.
    g = np.tan(np.pi * cutoff / rate)
    k = np.sqrt(2.) * g
    norm = 1 + k + g*g
    section = [1/norm, -2/norm, 1/norm, 1., 2*(g*g-1)/norm, (1-k+g*g)/norm]
    return np.array([section, section])


class StereoWidth:
    """Return the signed addition only, for either end of the spatial scene."""

    def __init__(self, rate, amount, cutoff):
        self.max_delay = .006 * rate
        self.ramp = round(.05 * rate)
        self.current = self.target = amount
        self.remaining = 0
        self.history = np.zeros((2, int(self.max_delay) + 3))
        self.dispersion_state = np.zeros((len(_ALLPASS), 2, 2))
        self.highpass = _crossover(rate, cutoff) if cutoff else None
        self.filter_state = np.zeros((2, 2, 2))

    def configure(self, amount):
        if self.target != amount:
            self.target = amount
            self.remaining = self.ramp

    def _delay(self, samples):
        # Advance from the last audible value, even when a drag reverses
        # mid-ramp. A stationary setting only needs four contiguous slices.
        n = samples.shape[1]
        start = self.history.shape[1]
        line = np.concatenate((self.history, samples), axis=1)
        self.history = line[:, -start:].copy()
        if self.remaining:
            step = (self.target-self.current) / self.remaining
            amount = self.current + np.minimum(np.arange(1, n+1), self.remaining) * step
            self.remaining = max(0, self.remaining-n)
            self.current = amount[-1] if self.remaining else self.target
            delay = amount * self.max_delay
            whole = delay.astype(np.intp)
            index = start + np.arange(n) - whole
            # At a sub-sample delay the newest sample fills the future tap.
            a, b = line[:, index+(whole > 0)], line[:, index]
            c, d = line[:, index-1], line[:, index-2]
        else:
            amount = self.current
            delay = amount * self.max_delay
            whole = int(delay)
            i = start - whole
            b = line[:, i:i+n]
            a = line[:, i+1:i+n+1] if whole else b
            c, d = line[:, i-1:i+n-1], line[:, i-2:i+n-2]
        t = delay-whole
        result = (-a*(1-t)*t*(2-t)/6 + b*(1+t)*(1-t)*(2-t)/2
                  + c*(1+t)*t*(2-t)/2 - d*(1+t)*t*(1-t)/6)
        result *= np.minimum(1., 2*amount)
        result[1] *= -1
        return result

    def process(self, audio):
        # Limit temporary arrays during long offline renders.
        out = np.empty_like(audio)
        for i in range(0, audio.shape[1], 8192):
            block = audio[:, i:i+8192]
            dispersed, self.dispersion_state = disperse(block, self.dispersion_state)
            side = self._delay(dispersed)
            if self.highpass is not None:
                side, self.filter_state = sosfilt(self.highpass, side, zi=self.filter_state)
            out[:, i:i+8192] = side
        return out
