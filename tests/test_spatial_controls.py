"""The entire stage chain, from a saved pin to audio and the meter."""

import json
import unittest
from dataclasses import replace

import numpy as np

from sleight.binaural import FITTED_HEADS, response
from sleight.live_worker import LiveChain, scene_takes
from sleight.preset import Preset
from sleight.protocol import command_from
from sleight.scene import Scene
from sleight.width import StereoWidth
from sleight.worker import RATE


class SpatialControls(unittest.TestCase):
    def setUp(self):
        self.preset = Preset(width_order=.36, stereo_width=.649105, low_bypass_hz=20000,
                             walls=(5.,), reflection_db=-4.7, head="vr", focus=.66)
        self.pulse = np.zeros((2, 12288), "f4")
        self.pulse[:, 0] = .1

    def render(self, p):
        saved = Preset.read(json.loads(json.dumps(p.document())))
        self.assertEqual(saved, p)
        packet = list(saved.scene_controls())
        self.assertTrue(scene_takes(packet))
        command = command_from({"scene": packet})
        live = LiveChain(Preset())
        live.handle(command)
        self.assertEqual(live.scene.controls, tuple(packet))
        return Scene(RATE, tuple(packet)).process(self.pulse)

    def test_width_on_untouched_source_and_independent_switches(self):
        noise = np.random.default_rng(315).normal(0, .04, (2, 4096)).astype("f4")
        self.pulse = noise
        for hz in (0, 20, 200, 2000, 18000, 20000):
            p = replace(self.preset, placement=False, low_bypass_hz=hz)
            expected = noise + StereoWidth(RATE, p.stereo_width, hz).process(noise)
            np.testing.assert_array_equal(self.render(p), expected)
            np.testing.assert_array_equal(self.render(replace(p, widening=False)), noise)
            dry_width = self.render(replace(p, placement=True, widening=False))
            np.testing.assert_array_equal(dry_width, self.render(replace(p, placement=True, stereo_width=0)))
        self.assertEqual(self.preset.stereo_width, .649105)

    def test_gain_scales_only_reflections(self):
        for config in (dict(), dict(binaural=False), dict(walls=()), dict(scaled_room=True),
                       dict(walls=(), width_order=None), dict(walls=(), binaural=False)):
            p = replace(self.preset, reflection_db=0, **config)
            dry = self.render(replace(p, reflections=False))
            delta = self.render(p) - dry
            self.assertGreater(np.linalg.norm(delta), .0001)
            for db in (-25., 3.4, 20.):
                wet = self.render(replace(p, reflection_db=db))
                np.testing.assert_allclose(wet-dry, delta*10**(db/20), atol=2e-7)

    def test_scaled_room_keeps_return_energy_and_changes_spacing(self):
        p = replace(self.preset, scaled_room=True, softness=.75, widening=False, reflection_db=0)
        dry = self.render(replace(p, reflections=False))
        for size in (7, 10, 25, 50):
            pose = replace(p, walls=(size/2,))
            wet = self.render(pose)
            db = 20*np.log10(np.linalg.norm(wet-dry)/np.linalg.norm(dry))
            self.assertAlmostEqual(db, -5.6, delta=.5)
            paths = Scene(RATE, pose.scene_controls()).image.paths
            extra = (min(row[2] for row in paths)-pose.distance*np.hypot(1, .2))*RATE/343
            self.assertAlmostEqual(extra/size, 40.36, delta=.15)
        for scaled in (False, True):
            for binaural in (False, True):
                for a in (-180, 0, 90):
                    wet = self.render(replace(p, walls=(25.,), scaled_room=scaled, binaural=binaural,
                                              azimuth=a, distance=6., emitter_angle=0, softness=1.))
                    self.assertTrue(np.isfinite(wet).all())

    def test_fitted_heads_match_peak_gaps_at_sixty_degrees(self):
        for head in FITTED_HEADS:
            for focus, gap in zip((0, .05, .10, .66, 1),
                                  (0, 8, 15, 22, 21) if head=="vr" else (0, 9, 17, 23, 23)):
                ears = response(np.sqrt(3), 1., 0., focus, head, combined=True)
                self.assertAlmostEqual(np.subtract(*abs(ears).argmax(axis=1)), gap, delta=2)
                self.assertTrue(np.isfinite(ears).all())
            for z in (-1, 1):
                np.testing.assert_allclose(response(0, 1e-8, z, .66, head),
                                           response(1e-8, 0, z, .66, head), atol=1e-6)

    def test_invalid_settings_never_reach_live(self):
        for key, bad in (("reflection_db", -26), ("reflection_db", 20.01), ("scaled_room", 1),
                         ("reflections", 0), ("placement", "on"), ("widening", None),
                         ("low_bypass_hz", 20001), ("walls", [25.01])):
            with self.assertRaises(ValueError):
                Preset.read(dict(self.preset.document(), **{key: bad}))
        for packet in ([-2, 1, 21, .2, .4, 0, 0], [-1, .5, 20001], [-1, 2, 0], [-3, 0, 1], [-1, 0, 1]):
            self.assertFalse(scene_takes(packet))
