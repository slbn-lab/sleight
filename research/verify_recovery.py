"""Compile the standalone core and use the installed plugin only as a comparison oracle."""

import ctypes as c
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pedalboard import load_plugin

from discovery import discover

samples_type = np.ctypeslib.ndpointer(dtype=np.float32, ndim=2, flags="C_CONTIGUOUS")


def trial(lib, plugin, rate, settings, transition):
    width, low, fold, power = settings
    rng = np.random.default_rng(234)
    dry = rng.uniform(-0.35, 0.35, (12288, 2)).astype("f4")
    dry[:1024, 1] = dry[:1024, 0]
    dry[1024:2048, 1] = -dry[1024:2048, 0]
    reference = np.zeros_like(dry)
    actual = np.zeros_like(dry)
    handle = lib.wider_create(rate)
    try:

        def select(values, smooth):
            w, cut, mono, on = values
            plugin.parameters["amount_wider"].raw_value = w
            plugin.parameters["lowbypass_frequency"].raw_value = cut
            plugin.mono_mono = mono
            plugin.power_power = on
            lib.wider_set(
                handle, float(np.float32(w)), float(np.float32(cut)), mono, on, smooth
            )

        select(settings, False)
        plugin.process(np.zeros((2, 2 * rate), "f4"), rate, reset=True)
        for start, end in [(0, 4096), (4096, 8192), (8192, len(dry))]:
            if start and transition:
                select(
                    (0.87, 0.63, True, True)
                    if start == 4096
                    else (0.32, 0, False, False),
                    True,
                )
            part = dry[start:end]
            reference[start:end] = plugin.process(
                part.T.copy(), rate, buffer_size=256, reset=False
            ).T
            lib.wider_process(handle, part, actual[start:end], len(part))
    finally:
        lib.wider_free(handle)
    residual = reference.astype("f8") - actual
    return {
        "rate": rate,
        "amount": width,
        "cutoffRaw": low,
        "mono": fold,
        "power": power,
        "moving": transition,
        "peakError": float(abs(residual).max()),
        "rmsError": float(np.sqrt(np.mean(residual**2))),
    }


def run():
    with TemporaryDirectory() as temp:
        library = Path(temp) / "wider.so"
        subprocess.run(
            [
                "c++",
                "-std=c++17",
                "-O2",
                "-ffp-contract=off",
                "-shared",
                "-fPIC",
                str(Path(__file__).with_name("wider_core.cpp")),
                "-o",
                library,
            ],
            check=True,
        )
        lib = c.CDLL(str(library))
        lib.wider_create.argtypes = [c.c_double]
        lib.wider_create.restype = c.c_void_p
        lib.wider_set.argtypes = [
            c.c_void_p,
            c.c_double,
            c.c_double,
            c.c_int,
            c.c_int,
            c.c_int,
        ]
        lib.wider_process.argtypes = [c.c_void_p, samples_type, samples_type, c.c_int]
        lib.wider_free.argtypes = [c.c_void_p]
        plugin = load_plugin(discover()["wider"])
        return [
            trial(lib, plugin, rate, setting, moving)
            for rate in [44100, 48000, 96000]
            for setting, moving in [
                ((0, 0, False, True), False),
                ((0.125, 0, False, True), False),
                ((0.5, 0, False, True), False),
                ((0.75, 0.335, False, True), False),
                ((1, 0.536, False, True), False),
                ((1, 1, False, True), False),
                ((0.35, 0.335, True, True), False),
                ((1, 0.8, True, False), False),
                ((0.10, 0, False, True), True),
                ((0.10, 0.20, False, True), True),
            ]
        ]


if __name__ == "__main__":
    cases = run()
    print(json.dumps(cases, indent=2), flush=True)
    raise SystemExit(not all(case["peakError"] <= 1e-6 for case in cases))
