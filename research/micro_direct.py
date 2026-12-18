"""Recover the static direct path of MICRO 1.0.3 with Focus at 100 and reflections off."""

import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from micro_material import MODULE_HASH

# Coordinates and [direction, ear, tap] tables in the installed 44.1 kHz build.
BANKS = {"dearVR": (0x8B32B0, 0x1CD4230), "AMBEO Orbit": (0x892C10, 0xCF2A50)}


def ear_filters(module, profile, azimuth, elevation):
    positions_rva, bank_rva = BANKS[profile]
    positions = np.frombuffer(module, "<f4", 1652 * 3, positions_rva - 0x1000).reshape(
        -1, 3
    )
    # Each elevation ring has its own set of azimuths. MICRO rounds the
    # angle to a degree, then selects the nearest available map key.
    heights = np.unique(positions[:, 1])
    height = heights[np.argmin(abs(heights - np.round(elevation)))]
    rows = np.flatnonzero(positions[:, 1] == height)
    bearing = np.floor((-azimuth % 360) + 0.5)
    delta = (positions[rows, 0] - bearing + 180) % 360 - 180
    row = rows[np.argmin(abs(delta))]
    offset = bank_rva - 0x1800 + int(row) * 2 * 236 * 4
    return np.frombuffer(module, "<f4", 2 * 236, offset).reshape(2, 236)


def render_direct(module, profile, az, el, width, audio):
    """Return uncalibrated 44.1 kHz stereo at Focus 100, with transport latency."""
    estimated = np.zeros_like(audio)
    for channel, angle in enumerate([az - 0.9 * width, az + 0.9 * width]):
        filters = ear_filters(module, profile, angle, el)
        for ear, kernel in enumerate(filters):
            estimated[ear] += (
                0.5 * np.convolve(audio[channel], kernel)[: audio.shape[1]]
            )
    delayed = np.zeros_like(estimated)
    delayed[:, 128:] = estimated[:, :-128]
    return delayed


def verify(module_path):
    from pedalboard import load_plugin
    from discovery import discover

    module = module_path.read_bytes()
    if hashlib.sha256(module).hexdigest() != MODULE_HASH:
        raise ValueError("Module SHA-256 mismatch")
    plugin = load_plugin(discover()["micro"])
    plugin.width = 0
    plugin.focus = 100
    plugin.reflection_enable = False
    rng = np.random.default_rng(420)
    cases = []
    for profile in BANKS:
        plugin.hrtf = profile
        for az, el, width in [
            (0, 0, 0),
            (60, 0, 0),
            (-60, 0, 0),
            (29, 30, 0),
            (-46, -15, 0),
            (90, 0, 0),
            (0, 60, 0),
            (0, 0, 30),
            (30, 0, 60),
            (-60, 0, 40),
        ]:
            calibration = (az, el, width) == (0, 0, 0)
            plugin.width = width
            plugin.azimuth = az
            plugin.elevation = el
            audio = np.zeros((2, 8192), "f4")
            plugin.process(audio, 44100)
            if calibration:
                audio[:, 1024] = 0.1
            else:
                audio[:, 1024:4096] = rng.uniform(-0.1, 0.1, (2, 3072))
            actual = plugin.process(audio, 44100, reset=False)
            delayed = render_direct(module, profile, az, el, width, audio)
            if calibration:
                gain = float(np.sum(actual * delayed) / np.sum(delayed**2))
            residual = actual - gain * delayed
            cases.append(
                dict(
                    profile=profile,
                    azimuth=az,
                    elevation=el,
                    gain=gain,
                    latencyFrames=128,
                    width=width,
                    calibration=calibration,
                    peakError=float(np.max(abs(residual))),
                    relativeRms=float(
                        np.linalg.norm(residual) / np.linalg.norm(actual)
                    ),
                )
            )
    return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module", type=Path)
    results = verify(parser.parse_args().module)
    print(json.dumps(results, indent=2), flush=True)
    raise SystemExit(not all(case["peakError"] < 1e-6 for case in results))
