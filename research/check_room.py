"""Compare the standalone renderer against the two installed VST3s at matched settings."""

import json
from dataclasses import replace

import numpy as np
from pedalboard import load_plugin

from discovery import discover
from sleight.preset import Preset
from sleight.scene import Scene
from sleight.walls import MATERIALS

RATE = 44100


def compare():
    plugins = discover()
    micro = load_plugin(plugins['micro'])
    wider = load_plugin(plugins['wider'])
    rng = np.random.default_rng(962740)
    silence = np.zeros((2, 24576), 'f4')
    noise = silence.copy()
    results = []
    for key, profile in [('vr', 'dearVR'), ('orbit', 'AMBEO Orbit')]:
        micro.hrtf = profile
        micro.process(silence, RATE, buffer_size=512)
        for i in range(60):
            noise[:, 1024:8192] = rng.uniform(-.05, .05, (2, 7168))
            az, el, width, size, focus, db = map(int, rng.integers(
                [-179, -90, 0, 7, 0, -25], [181, 91, 101, 51, 101, 21]))
            material = i % len(MATERIALS)
            hz = int(rng.choice([0, 30, 70, 200, 800, 1500, 5400, 18000]))
            amount = float(rng.uniform(0, 1))
            micro.azimuth, micro.elevation, micro.width = az, el, width
            micro.size_m, micro.focus, micro.reflection_level = size, focus, db
            micro.reflections_room = MATERIALS[material].title()
            micro.reflection_enable = True
            micro.process(silence, RATE, buffer_size=512)
            ref = micro.process(noise.copy(), RATE, buffer_size=512, reset=False)
            wider.parameters['amount_wider'].raw_value = amount
            wider.parameters['lowbypass_frequency'].raw_value = np.log2(hz * 1024/20000) / 10 if hz else 0
            wider.mono_mono = False
            wider.power_power = True
            wider.process(np.zeros((2, 2*RATE), 'f4'), RATE, buffer_size=512)
            serial = wider.process(ref.copy(), RATE, buffer_size=512, reset=False)
            preset = replace(Preset.listening(), head=key, azimuth=az, elevation=el, emitter_angle=1.8*width,
                             focus=focus/100, walls=(size/2,), reflection_db=db, softness=material/4,
                             stereo_width=amount, low_bypass_hz=hz, width_order=1.)
            result = dict(preset=preset.document())
            for name, target, options in [('micro', ref, dict(widening=False)), ('chain', serial, {})]:
                scene = Scene(RATE, replace(preset, **options).scene_controls())
                audio = scene.process(noise)
                result[name] = float(np.linalg.norm(audio.astype(float)-target) / np.linalg.norm(target.astype(float)))
            results.append(result)
    return results


def motion():
    """Compare block-by-block edits with MICRO alone, including the stop."""
    micro = load_plugin(discover()['micro'])
    micro.hrtf = 'dearVR'
    silence = np.zeros((2, 24576), 'f4')
    micro.process(silence, RATE, buffer_size=512)
    rng = np.random.default_rng(34333)
    results = {}
    for move in ('direction', 'reflected', 'focus', 'room'):
        micro.azimuth = micro.elevation = 0
        micro.width, micro.size_m, micro.focus = 30, 10, 66
        micro.reflections_room = 'Curtains'
        micro.reflection_level = 0
        reflections = move in ('reflected', 'room')
        micro.reflection_enable = reflections
        micro.process(silence, RATE, buffer_size=512)
        p = replace(Preset.listening(), focus=.66, emitter_angle=54, softness=.75,
                    widening=False, reflections=reflections)
        scene = Scene(RATE, p.scene_controls())
        target, actual = [], []
        for i in range(164):
            block = rng.normal(0, .04, (2, 512)).astype('f4')
            a = min(max(i-10, 0), 89)
            if move == 'focus':
                micro.focus = 66 - int(a*.7)
                p.focus = (66 - int(a*.7)) / 100
            elif move == 'room':
                micro.size_m = 10 + int(a*.3)
                p.walls = ((10 + int(a*.3)) / 2,)
            else:
                micro.azimuth = p.azimuth = a
            scene.configure(p.scene_controls())
            target.append(micro.process(block.copy(), RATE, buffer_size=512, reset=False))
            actual.append(scene.process(block))
        ref = np.array(target, float)
        error = np.array(actual, float) - ref
        results[move] = {
            label: float(np.linalg.norm(error[lo:hi]) / np.linalg.norm(ref[lo:hi]))
            for label, lo, hi in [('initial', 3, 10), ('moving', 11, 100),
                                  ('slowing', 100, 120), ('stopped', 145, 164)]
        }
    return results


if __name__ == '__main__':
    print(json.dumps({'static': compare(), 'motion': motion()}, indent=2))
