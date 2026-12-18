"""Image rays, live packets and the meter share a single scene."""

import json
import unittest

import numpy as np

from sleight.level import CEILING
from sleight.live_worker import LiveChain, scene_takes
from sleight.preset import Preset
from sleight.protocol import command_from
from sleight.scene import Scene
from sleight.wavefront import WavefrontMeter
from sleight.worker import RATE

ROOM = (2.0, 3.0, 4.0, 5.0, 6.0, 7.0) + (0.0,) * 6


class SurfaceTests(unittest.TestCase):
    def test_versions_and_live_validation(self):
        for binaural in (False, True):
            for room in ((), (4.0,), ROOM):
                p = Preset(binaural=binaural, walls=room, width_order=0.3, head="h4")
                self.assertEqual(Preset.read(json.loads(json.dumps(p.document()))), p)
                packet = list(p.scene_controls())
                self.assertTrue(scene_takes(packet))
                self.assertEqual(command_from({"scene": packet})["scene"], packet)
            legacy = p.document()
            self.assertEqual(legacy["version"], 9)
            legacy["walls"][1] = 10
            with self.assertRaises(ValueError):
                Preset.read(legacy)
            p.walls = tuple(legacy["walls"])
            self.assertEqual(p.document()["version"], 10)
            self.assertEqual(Preset.read(p.document()), p)
            self.assertTrue(scene_takes(list(p.scene_controls())))
            for i, invalid in ((0, 0), (1, 26), (6, -1), (10, True), (11, 1.1)):
                doc = p.document()
                doc["walls"][i] = invalid
                with self.assertRaises(ValueError):
                    Preset.read(doc)
                self.assertFalse(scene_takes(packet[:-12] + doc["walls"]))

    def test_material_anchors_and_continuous_db_blends(self):
        from sleight.walls import MATERIALS, material_kernel

        self.assertEqual(MATERIALS, ("glass", "brick", "drywall", "curtains", "drapes"))
        self.assertIsNone(material_kernel(RATE, 0))

        def spectrum(amount):
            if not amount:
                return np.zeros(3)
            impulse = material_kernel(RATE, amount)
            self.assertFalse(impulse.flags.writeable)
            db = 20 * np.log10(abs(np.fft.rfft(impulse, n=RATE)))
            self.assertLessEqual(db.max(), .01)
            return db[[240, 1500, 7000]]

        previous = spectrum(0)
        for i, target in enumerate([(-.11, -2.63, -.70), (-1.07, -2.74, -.89),
                                    (-.55, -4.69, -3.80), (-4.20, -12.82, -9.23)], 1):
            anchor = spectrum(i / 4)
            np.testing.assert_allclose(anchor, target, atol=.15)
            np.testing.assert_allclose(spectrum((i-.5)/4), (previous+anchor)/2, atol=.025)
            previous = anchor

    def test_material_only_colours_the_selected_reflection(self):
        for binaural in (True, False):
            p = Preset(binaural=binaural, walls=ROOM, width_order=.5)
            hard = Scene(RATE, p.scene_controls()).image.paths
            for value in (.25, .5, .68, .75, 1.):
                p.walls = ROOM[:10] + (value,) + ROOM[11:]
                saved = Preset.read(json.loads(json.dumps(p.document())))
                paths = Scene(RATE, saved.scene_controls()).image.paths
                self.assertEqual(len(paths), 12)
                for original, changed in zip(hard, paths):
                    self.assertEqual(original[:4], changed[:4])
                    if changed[0] != 4:
                        np.testing.assert_array_equal(original[-1], changed[-1])
                    else:
                        self.assertLess(np.linalg.norm(changed[-1]), np.linalg.norm(original[-1]))

    def test_trial_hat_and_kick_track_the_rendered_material_change(self):
        from types import SimpleNamespace

        from sleight.example import room_example

        data = room_example()[:, :RATE] / 2
        p = Preset(walls=(5.,), width_order=.5, stereo_width=.74, breadth=.74,
                   low_bypass_hz=200, distance=2, azimuth=36, room=0)
        dry = Scene(RATE, p.scene_controls()).process(data)
        p.room = 1
        levels = []
        for strength in (0., .25, .5, .75, 1.):
            p.softness = strength
            scene = Scene(RATE, p.scene_controls())
            wet = scene.process(data)
            meter = WavefrontMeter(RATE)
            pair = []
            for start in (RATE//10, 6*RATE//10):
                onset = slice(start, start+2048)
                frame = meter.measure(data[:, onset], wet[:, onset], SimpleNamespace(scene=scene))
                tail = slice(start, start+RATE//4)
                pair.append([np.linalg.norm(wet[:, tail]-dry[:, tail]), np.linalg.norm(frame[8::3])])
            levels.append(pair)
        # Compare changes relative to glass. The meter estimates path
        # energies independently, while the render includes interference.
        db = 20*np.log10(np.asarray(levels)/levels[0])
        np.testing.assert_allclose(db[:, :, 0], db[:, :, 1], atol=1)
        self.assertTrue(np.all(np.diff(db[:, 1, 0]) < 0))
        self.assertGreater(db[-1, 0, 0], -2)
        self.assertLess(db[-1, 1, 0], -12)

    def test_isolated_returns(self):
        pulse = np.zeros((2, 8192), "f4")
        pulse[0, 0] = 1
        for binaural in (False, True):
            p = Preset(binaural=binaural, width_order=1.0, stereo_width=0, walls=ROOM)
            base = Scene(RATE, p.scene_controls())
            hard = base.process(pulse)
            arrivals = []
            for i in range(6):
                walls = list(ROOM)
                walls[6 + i] = 1.0
                p.walls = tuple(walls)
                softened = Scene(RATE, p.scene_controls()).process(pulse)
                delta = softened - hard
                expected = base.image.paths[2 * i][2]
                if not binaural:
                    expected -= np.hypot(0.32, 1.4)
                start = expected * RATE / 343
                peak = np.argmax(abs(delta).max(axis=0))
                arrivals.append(peak)
                self.assertGreater(peak, start - 32)
                self.assertLess(peak, start + 360)
                self.assertLess(abs(delta[:, : int(start) - 32]).max(), 1e-6)
                self.assertLess(abs(delta[:, int(start) + 800 :]).max(), 1e-6)
            self.assertEqual(arrivals, sorted(arrivals))

    def test_symmetric_room_and_extremes(self):
        pulse = np.zeros((2, 4096), "f4")
        pulse[:, 0] = 1
        p = Preset(binaural=False, walls=(4.0,))
        left, right = Scene(RATE, p.scene_controls()).process(pulse)
        np.testing.assert_allclose(left, right, atol=1e-6)
        for binaural in (False, True):
            for distance in (1.0, 9.0):
                for angle in (0, 90, 180):
                    p = Preset(
                        binaural=binaural,
                        distance=6,
                        elevation=angle - 90,
                        azimuth=-170,
                        position=angle / 90 - 1,
                        width_order=0.5,
                        emitter_angle=angle,
                        walls=(distance,),
                        softness=1.0,
                    )
                    scene = Scene(RATE, p.scene_controls())
                    for _, _, length, hit, _ in scene.image.paths:
                        self.assertGreaterEqual(length * hit, 0.34999)
                        self.assertGreater(length * (1 - hit), 0.99)
                    self.assertTrue(np.isfinite(scene.process(pulse)).all())

    def test_live_reversal_and_meter_are_inert(self):
        data = np.random.default_rng(52).normal(0, 0.8, (2, 128)).astype("f4")
        p = Preset(walls=ROOM, width_order=0.5)
        live, control = LiveChain(p), LiveChain(p)
        meter = WavefrontMeter(RATE)
        for d in [1, 4, 8, 9, 3, 1] * 4 + [1] * 10:
            p.walls = (d,)
            for chain in (live, control):
                chain.handle({"scene": list(p.scene_controls())})
            output = live.process(data)
            self.assertLessEqual(abs(output).max(), CEILING + 1e-6)
            np.testing.assert_array_equal(output, control.process(data))
            meter.measure(data, output, live)
        self.assertEqual(live.scene.controls, p.scene_controls())

    def test_measured_bands_timing_and_no_false_returns(self):
        for binaural in (True, False):

            def frame(hz, softness=0, bypass=False, room=1):
                p = Preset(binaural=binaural, walls=ROOM[:7] + (softness,) + ROOM[8:], room=room)
                live = LiveChain(p)
                live.bypass = bypass
                data = np.tile(0.2 * np.sin(np.arange(2048) * 2 * np.pi * hz / RATE), (2, 1)).astype("f4")
                return WavefrontMeter(RATE).measure(data, live.process(data), live)

            self.assertEqual(len(frame(0)), 6)
            self.assertEqual(len(frame(80, bypass=True)), 6)
            self.assertEqual(len(frame(80, room=0)), 6)
            ratios = []
            for hz in (65, 11000):
                hard, soft = frame(hz), frame(hz, 1)
                self.assertEqual(len(hard), 24)
                self.assertEqual(hard[6::3], sorted(hard[6::3]))
                self.assertEqual(hard[6:9] + hard[12:], soft[6:9] + soft[12:])
                ratios.append(soft[11] / hard[11])
            self.assertGreater(ratios[0], 0.85)
            self.assertLess(ratios[1], 0.2)
