"""A repeatable six-second stereo phrase for the file player and offline study."""

import wave
from pathlib import Path

import numpy as np

from .worker import RATE


def example():
    t = np.arange(RATE * 6) / RATE
    beat = t % 0.5
    bass = 0.21 * np.sin(2 * np.pi * 65 * t) * np.exp(-3 * beat)
    kick = (
        0.22
        * np.sin(2 * np.pi * (47 * beat + 1.8 * (1 - np.exp(-32 * beat))))
        * np.exp(-20 * beat)
    )
    phrase = np.array([220, 261.63, 293.66, 246.94])[np.floor(t / 0.75).astype(int) % 4]
    phase = 2 * np.pi * np.cumsum(phrase) / RATE
    voice = (
        0.13 * np.sin(phase) + 0.06 * np.sin(3 * phase) + 0.035 * np.sin(5 * phase)
    ) * np.sin(np.pi * (t % 0.75) / 0.75) ** 2
    tick = np.random.default_rng(71).normal(0, 0.05, t.size) * np.exp(-65 * (t % 0.25))
    return np.array(
        [bass + kick + voice + tick, bass + kick + 0.76 * voice + 0.6 * tick],
        dtype="f4",
    )


def room_example():
    """Two clear kick/hat pairs before the trial phrase, on both buses."""
    phrase = example()
    t = np.arange(RATE * 2) / RATE
    beat = (t - .1) % 1
    kick = .35 * np.sin(2*np.pi*(60*beat + 1-np.exp(-45*beat))) * np.exp(-22*beat)
    noise = np.random.default_rng(421).normal(0, .07, t.size)
    hat = np.diff(noise, prepend=0) * np.exp(-45*((beat+.5) % 1))
    phrase[:, :len(t)] = kick + hat
    return phrase


def listening_file(directory, *, trial=False):
    path = Path(directory) / "six seconds.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((2, 2, RATE, 0, "NONE", ""))
        data = room_example() if trial else example()
        wav.writeframes(np.round(data.T * 16384).astype("<i2").tobytes())
    return path
