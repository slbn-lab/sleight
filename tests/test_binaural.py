import unittest

import numpy as np

from sleight.preset import Preset, _LEGACY_CLASSES
from sleight.scene import Scene
from sleight.worker import RATE


class PlacementTests(unittest.TestCase):
    def render(self, **kwargs):
        dry = np.zeros((2, 4096), "f4")
        dry[:, 100] = 0.2
        preset = Preset(**({"breadth": 0} | kwargs))
        return Scene(RATE, preset.scene_controls()).process(dry)

    def test_priming_a_live_pose_matches_full_replay(self):
        rng = np.random.default_rng(23)
        audio = rng.standard_normal((2, RATE//4 + 2048), dtype="f4") * .05
        for order in (0., .5, 1., None):
            controls = Preset(azimuth=52, walls=(12.,), width_order=order,
                              low_bypass_hz=180).scene_controls()
            for size in (127, RATE//4):
                with self.subTest(order=order, history=size):
                    actual = Scene(RATE, controls).image
                    reference = Scene(RATE, controls).image
                    reference.process(audio[:, :size])
                    actual.prime(audio[:, :size])
                    for offset in range(size, size+2048, 512):
                        block = audio[:, offset:offset+512]
                        np.testing.assert_array_equal(actual.process(block), reference.process(block))

    def test_direction_changes_timing_and_coloration(self):
        front = self.render()
        for az in (-60, 60):
            out = self.render(azimuth=az)
            peaks = abs(out).argmax(axis=1)
            self.assertGreater((peaks[0] - peaks[1]) * np.sign(az), 8)
        for out in (self.render(elevation=60), self.render(azimuth=180)):
            a, b = [abs(np.fft.rfft(x[0])) for x in (out, front)]
            self.assertLess(np.corrcoef(a[90:1300], b[90:1300])[0, 1], 0.97)

    def test_distance_focus_and_room(self):
        near = self.render()
        far = self.render(distance=4)
        self.assertGreater(abs(far[0]).argmax() - abs(near[0]).argmax(), 300)
        self.assertLess(np.linalg.norm(far), 0.5 * np.linalg.norm(near))
        self.assertFalse(np.allclose(near, self.render(focus=0.3)))
        wide = self.render(breadth=1, room=1)
        np.testing.assert_allclose(near[:, :600], wide[:, :600], atol=2e-7)
        self.assertGreater(abs(wide[:, 600:]).max(), 0.001)
        np.testing.assert_array_equal(self.render(low_bypass_hz=400), near)

    def test_older_presets_keep_pan_and_placement_roundtrips(self):
        preset = Preset(azimuth=75, elevation=25, distance=2.3, focus=0.7)
        self.assertEqual(Preset.read(preset.document()), preset)
        old = preset.document()
        old["classes"] = _LEGACY_CLASSES
        old["version"] = 2
        self.assertEqual(len(Preset.read(old).scene_controls()), 4)
