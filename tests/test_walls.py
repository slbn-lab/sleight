"""Measure the wall return in isolation and in both real scene paths."""

import unittest

import numpy as np

from sleight.live_worker import LiveChain
from sleight.preset import Preset, _LEGACY_CLASSES
from sleight.scene import Scene
from sleight.worker import RATE


class WallTests(unittest.TestCase):
    def test_old_pins_and_invalid_materials(self):
        for version in (1, 2, 3):
            doc = Preset().document()
            doc["classes"] = _LEGACY_CLASSES
            doc["version"] = version
            del doc["softness"]
            self.assertEqual(Preset.read(doc).softness, 0)
        for invalid in (-.1, 1.1, True, "soft", None, float("nan")):
            with self.assertRaises(ValueError):
                Preset.read(Preset(softness=invalid).document())

    def test_only_the_return_softens_and_highs_fall_faster(self):
        pulse = np.zeros((2, 8192), "f4")
        pulse[0, 0] = 1
        for binaural in (True, False):
            def render(softness, breadth=1, room=1):
                preset = Preset(binaural=binaural, breadth=breadth, room=room, softness=softness)
                return Scene(RATE, preset.scene_controls()).process(pulse)
            direct = render(0, breadth=0)
            np.testing.assert_array_equal(render(1, breadth=0), direct)
            np.testing.assert_array_equal(render(1, room=0), render(0, room=0))
            levels = []
            for n in (0, .01, .25, .5, .75, .99, 1):
                wet = render(n)
                np.testing.assert_allclose(wet[:, :600], direct[:, :600], atol=2e-7)
                reflection = np.fft.rfft(wet-direct)
                levels.append(np.linalg.norm(reflection[:, [13, 1115]], axis=0))
            levels = np.array(levels)
            self.assertTrue((np.diff(levels, axis=0) < 0).all())
            low, high = levels[-1]/levels[0]
            self.assertLess(high, .2*low)
            self.assertGreater(low, .4)

    def test_soft_walls_live_blocks_file_and_reversal(self):
        data = np.random.default_rng(41).normal(0, .1, (2, 8401)).astype("f4")
        for binaural in (True, False):
            p = Preset(binaural=binaural, distance=6, low_bypass_hz=200, softness=.78, room=.73)
            live = LiveChain(p)
            file = Scene(RATE, p.scene_controls()).process(data)
            chunks = [live.process(data[:, i:i+197]) for i in range(0, data.shape[1], 197)]
            np.testing.assert_allclose(file, np.concatenate(chunks, axis=1), atol=1e-6)
            for n in (0, 1, .8, .35, 0):
                p.softness = n
                live.handle({"scene": list(p.scene_controls())})
                self.assertTrue(np.isfinite(live.process(data[:, :128])).all())
            live.process(data[:, :2048])
            live.process(data[:, :2048])
            self.assertEqual(live.scene.controls, p.scene_controls())
