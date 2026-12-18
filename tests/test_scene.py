import unittest

import numpy as np

from sleight.live_worker import LiveChain
from sleight.preset import Preset, _LEGACY_CLASSES
from sleight.scene import Scene
from sleight.worker import RATE


class SceneTests(unittest.TestCase):
    def setUp(self):
        self.audio = (
            np.random.default_rng(72).uniform(-0.15, 0.15, (2, 44100)).astype("f4")
        )

    def test_room_changes_only_after_direct_arrival(self):
        impulse = self.audio.copy() * 0
        impulse[:, 120] = [0.3, 0.15]
        narrow, wide = [
            Scene(RATE, (w, 1, 0, -0.2)).process(impulse) for w in (0.25, 1)
        ]
        np.testing.assert_array_equal(narrow[:, :350], wide[:, :350])
        times = [np.flatnonzero(np.any(a[:, 350:], axis=0))[0] for a in (narrow, wide)]
        self.assertGreater(times[1], times[0])

    def test_zero_width_and_source_fold(self):
        for cutoff in (0, 200):
            flat = Scene(RATE, (0, 1, cutoff, 0)).process(self.audio)
            np.testing.assert_array_equal(flat, self.audio)
            wet = Scene(RATE, (1, 0, cutoff, 0)).process(self.audio)
            np.testing.assert_allclose(wet.sum(axis=0), flat.sum(axis=0), atol=4e-8)

    def test_cutoff_protects_only_the_added_signal(self):
        for hz, limit in ((70, (0.01, 0.15)), (3000, (0.95, 1.05))):
            t = np.arange(RATE) / RATE
            dry = np.stack(
                [0.25 * np.sin(2 * np.pi * hz * t), 0.15 * np.cos(2 * np.pi * hz * t)]
            ).astype("f4")
            residual = [
                np.linalg.norm(
                    (Scene(RATE, (0.9, 1, cutoff, 0)).process(dry) - dry)[:, 5000:]
                )
                for cutoff in (0, 200)
            ]
            self.assertTrue(limit[0] < residual[1] / residual[0] < limit[1], residual)

    def test_live_and_file_agree_across_boundaries(self):
        preset = Preset(low_bypass_hz=240, position=-0.3)
        expected = Scene(RATE, preset.scene_controls()).process(self.audio)
        chain = LiveChain(preset)
        frames = [
            chain.process(self.audio[:, i : i + 512]) for i in range(0, RATE, 512)
        ]
        np.testing.assert_allclose(np.concatenate(frames, axis=1), expected, atol=1e-6)
        chain.handle({"scene": [1, 0.4, 0, -0.4]})
        self.assertTrue(np.isfinite(chain.process(self.audio[:, :512])).all())
        chain.handle({"bypass": True})
        np.testing.assert_array_equal(
            chain.process(self.audio[:, :512]), self.audio[:, :512]
        )

    def test_reference_pins_migrate(self):
        old = Preset().document()
        old["classes"] = _LEGACY_CLASSES
        old["version"] = 1
        for key in ("low_bypass_hz", "position"):
            del old[key]
        self.assertEqual(Preset.read(old), Preset(binaural=False))
