"""Recover MICRO 1.0.3 material spectra using its installed coefficient data."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

MODULE_HASH = "acfe8fafcba19bcf0303b13e486c73d7ecbd34c3635feb4b244ca141aa9d9fee"
TABLES = {
    44100: (0x87B120, 256),
    48000: (0x87C920, 256),
    88200: (0x87E120, 512),
    96000: (0x881120, 512),
    192000: (0x884120, 1024),
}


def material_spectrum(module, rate, weights, fft_size):
    rva, taps = TABLES[rate]
    weights = np.asarray(weights, dtype=np.float32)
    if weights.shape != (6,) or fft_size < taps:
        raise ValueError("Expected six reflection weights and sufficient FFT length")
    impulse = np.zeros(taps, dtype=np.float32)
    if np.all(weights == 1):
        impulse[0] = 1
    else:
        kernels = np.frombuffer(module, "<f4", 6 * taps, rva - 0x1000).reshape(6, taps)
        for gain, kernel in zip(weights, kernels):
            impulse += gain * kernel
    return np.fft.rfft(impulse, fft_size)


def verify(directory):
    module = (directory / "binaries" / "dearVR MICRO.vst3").read_bytes()
    if hashlib.sha256(module).hexdigest() != MODULE_HASH:
        raise ValueError("Module SHA-256 mismatch")
    results = []
    for rate in TABLES:
        for flat, weights in enumerate(([0.2, 0.4, 0.6, 0.8, 0.3, 0.7], [1.0] * 6)):
            spectrum = material_spectrum(module, rate, weights, 1024)
            expected = np.fromfile(directory / f"mat-{rate}-{flat}.dat", dtype="<c8")
            if expected.shape != spectrum.shape:
                raise ValueError("Reference spectrum length mismatch")
            results.append(
                dict(
                    rate=rate,
                    weights=weights,
                    peakError=float(np.max(abs(expected - spectrum))),
                )
            )
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    cases = verify(parser.parse_args().directory)
    print(json.dumps(cases, indent=2))
    raise SystemExit(not all(case["peakError"] <= 1e-6 for case in cases))
