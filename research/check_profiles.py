"""Compare the standalone models to extra audio probes of installed MICRO 1.0.3."""

import json

import numpy as np
from fit_profiles import RATE, discover, load_plugin, probe

from sleight.binaural import response
from sleight.preset import Preset
from sleight.scene import Scene


def measures(ears):
    delay = np.subtract(*np.argmax(abs(ears), axis=1))
    power = abs(np.fft.rfft(ears))**2
    bands = np.array([power[:, i:i+8].mean(axis=1) for i in range(2, 181, 8)])
    return delay, 10*np.log10(bands+1e-6)


def head_check(plugin, head):
    # Include intermediate focus settings and off-grid directions.
    errors, delays = [], []
    for az, el in [(0, 0), (60, 0), (90, 0), (180, 0), (-50, 30), (40, -30),
                   (35, 22), (-117, 37), (137, -19), (15, 60)]:
        a, e = np.radians([az, el])
        for focus in (0, 8, 15, 25, 38, 50, 66, 75, 100):
            baseline, reference = measures(probe(plugin, az, el, focus))
            gap, model = measures(response(np.sin(a)*np.cos(e), np.cos(a)*np.cos(e), np.sin(e),
                                           focus/100, head, combined=True))
            errors.append(model-reference)
            delays.append(abs(gap-baseline))
    # Correct for one broadband level difference per model, across all poses.
    residual = np.abs(np.array(errors)-np.median(errors))
    return dict(head=head, comparisons=len(errors), medianGapErrorFrames=float(np.median(delays)),
                p90GapErrorFrames=float(np.percentile(delays, 90)), medianBandErrorDb=float(np.median(residual)),
                p90BandErrorDb=float(np.percentile(residual, 90)), maxBandErrorDb=float(residual.max()))


def room_check(plugin):
    pulse = np.zeros((2, 16384), "f4")
    pulse[:, 512] = .1

    def reference():
        plugin.process(np.zeros_like(pulse), RATE)
        return plugin.process(pulse, RATE, reset=False)

    plugin.hrtf = "dearVR"
    plugin.width, plugin.focus, plugin.azimuth, plugin.elevation = 30, 66, 0, 0
    plugin.reflections_room = "Curtains"
    plugin.reflection_enable = False
    p = Preset(head="vr", focus=.66, softness=.75, width_order=1., stereo_width=0,
               scaled_room=True, walls=(5.,), reflections=False)

    def render():
        return Scene(RATE, p.scene_controls()).process(pulse)

    def relative(wet, dry):
        return float(20*np.log10(np.linalg.norm(wet-dry)/np.linalg.norm(dry)))

    dry_ref, dry_model = reference(), render()
    plugin.reflection_enable = p.reflections = True
    for size in (7, 10, 15, 25, 40, 50):
        plugin.size_m = size
        p.walls = (size/2,)
        for db in (-25, 0, 20):
            plugin.reflection_level = p.reflection_db = db
            yield dict(size=size, db=db, reference=relative(reference(), dry_ref), model=relative(render(), dry_model))


if __name__ == "__main__":
    plugin = load_plugin(discover()["micro"])
    plugin.width = 0
    plugin.reflection_enable = False
    results = []
    for key, label in (("vr", "dearVR"), ("orbit", "AMBEO Orbit")):
        plugin.hrtf = label
        probe(plugin, 0, 0, 50)
        results.append(head_check(plugin, key))
    print(json.dumps(dict(heads=results, rooms=list(room_check(plugin))), indent=2))
