import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from sleight.preset import Preset, write_json
from sleight.worker import matching_gains


class Contracts(unittest.TestCase):
    def test_old_comparisons_restore_native_settings_only(self):
        scene = Preset(azimuth=-17, softness=.3, focus=.42, whole=True)
        old = dict(scene.document(), version=5, engine="reference",
                   classes={"micro": "ABCDEF019182FAEB70726F6A64656D69",
                            "wider": "56535450765772776964657200000000"},
                   states={"wider": "opaque"}, controls={"micro": {"focus": .99}})
        restored = Preset.read(old)
        self.assertEqual(restored, scene)
        self.assertEqual(restored.document(), scene.document())
        self.assertFalse({"classes", "engine", "states", "order", "controls"} & restored.document().keys())
        old["classes"] = {}
        with self.assertRaises(ValueError):
            Preset.read(old)

    def test_two_portable_presets_retain_independent_settings(self):
        one = Preset(start=2, focus=.3)
        two = Preset(start=4, softness=.65)
        with tempfile.TemporaryDirectory() as root:
            for index, preset in enumerate((one, two)):
                target = Path(root) / f"{index}.json"
                write_json(target, preset.document())
                self.assertEqual(Preset.read(json.loads(target.read_text())), preset)

    def test_matching_attenuates_and_keeps_silence(self):
        tone = np.sin(2 * np.pi * 440 * np.arange(44100) / 44100)
        variants = {"quiet": tone * .25, "loud": tone * .5, "silent": np.zeros(44100)}
        gains = matching_gains(variants)
        self.assertEqual((gains["quiet"], gains["silent"]), (1, 1))
        self.assertAlmostEqual(gains["loud"], .5, places=4)


if __name__ == "__main__":
    unittest.main()
