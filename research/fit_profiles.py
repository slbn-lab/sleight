"""Developer-only calibration from offline audio. No vendor files enter the app."""

import argparse
from pathlib import Path

import numpy as np
from discovery import discover
from pedalboard import load_plugin

from sleight.binaural import FOCUS_STOPS, minimum_phase_log

RATE = 44100
LENGTH = 512


def fit(ears):
    # Represent each ear with a smooth envelope and a single excess delay.
    # Discard the recorded samples, absolute latency and residual phase.
    spectrum = np.fft.rfft(ears.astype(float))
    log_mag = np.log(np.maximum(abs(spectrum), 1e-4))
    cep = np.fft.irfft(log_mag)
    coefficients = cep[:, :49].copy()
    coefficients[:, 33:] *= np.hanning(32)[16:]
    w = 2 * np.pi * np.arange(18) / LENGTH
    phase = np.unwrap(np.angle(spectrum[:, :len(w)]) - minimum_phase_log(log_mag)[:, :len(w)].imag)
    delay = -(phase @ w) / (w @ w)
    # Discard unreliable phase of near-silent ears at the lateral extremes.
    delay = np.clip(delay - 176, -20, 45)
    return np.column_stack([coefficients, delay])


def probe(plugin, azimuth, elevation, focus, *, reset=True):
    plugin.azimuth = azimuth
    plugin.elevation = elevation
    plugin.focus = focus
    data = np.zeros((2, 2048), "f4")
    plugin.process(data, RATE, reset=reset)
    data[:, 512] = .1
    return plugin.process(data, RATE, reset=False)[:, 512:512+LENGTH] * 10


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--head", choices=("vr", "orbit"))
    args = parser.parse_args()
    plugin = load_plugin(discover()["micro"])
    plugin.width = 0
    plugin.reflection_enable = False
    target = Path(__file__).parents[1] / "src/sleight/hrtf"
    for key, profile in (("vr", "dearVR"), ("orbit", "AMBEO Orbit")):
        if args.head and key != args.head:
            continue
        # Finish switching heads before setting Focus. Otherwise the plugin
        # can restore the previous Focus on its first block after a switch.
        plugin.hrtf = profile
        probe(plugin, 0, 0, 50)
        grid = np.empty((len(FOCUS_STOPS), 13, 36, 2, 50), dtype="f4")
        for i, focus in enumerate(FOCUS_STOPS):
            for j, elevation in enumerate(range(-90, 91, 15)):
                for k in range(36 if abs(elevation) < 90 else 1):
                    azimuth = (k * 10 + 180) % 360 - 180
                    grid[i, j, k] = fit(probe(plugin, azimuth, elevation, focus, reset=False))
                if abs(elevation) == 90:
                    grid[i, j] = grid[i, j, 0]
            print(profile, focus, grid[i, ..., -1].min(), grid[i, ..., -1].max(), flush=True)
        if not np.isfinite(grid).all() or abs(grid[0, ..., -1]).max() > .01:
            raise ArithmeticError(profile)
        np.save(target / f"fit-{key}.npy", grid.astype("<f2"))
