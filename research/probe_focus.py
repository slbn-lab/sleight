"""Isolate Focus in the installed MICRO using the same stereo impulse at every setting."""

import json
import numpy as np
from pedalboard import load_plugin
from discovery import discover


def measure():
    plugin = load_plugin(discover()["micro"])
    plugin.reflection_enable = False
    plugin.azimuth = 60
    plugin.elevation = 0
    plugin.width = 0
    rate = 44100
    impulse = np.zeros((2, 8192), "f4")
    impulse[:, 1024] = 0.1
    records = []
    for profile in plugin.parameters["hrtf"].valid_values:
        plugin.hrtf = profile
        previous = None
        for focus in [0, 25, 50, 75, 100]:
            plugin.focus = focus
            plugin.process(np.zeros_like(impulse), rate)
            response = plugin.process(impulse, rate, reset=False)[:, 1024:2048]
            spectrum = np.fft.rfft(response, 4096)[:, 80:1100]
            ratio = spectrum[1] / spectrum[0]
            records.append(
                dict(
                    profile=profile,
                    focus=focus,
                    peakFrames=np.argmax(abs(response), axis=1).tolist(),
                    rmsInterauralPhaseChangeRadians=None
                    if previous is None
                    else float(np.sqrt(np.mean(np.angle(ratio / previous) ** 2))),
                )
            )
            previous = ratio
    return records


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2), flush=True)
