"""The linked room, through the scene packet shared by live and file audio."""
import json
import unittest
from dataclasses import replace

import numpy as np

from sleight.binaural import HEADS
from sleight.live_worker import LiveChain, scene_takes
from sleight.preset import Preset
from sleight.scene import Scene
from sleight.wavefront import WavefrontMeter
from sleight.worker import RATE


class LinkedRoom(unittest.TestCase):
    def setUp(self):
        self.p = replace(Preset.listening(), softness=.75, emitter_angle=54, stereo_width=.5, low_bypass_hz=200)
        self.pulse = np.zeros((2, 12288), 'f4')
        self.pulse[0, 0] = 1

    def test_factory_scene(self):
        p = Preset.listening()
        self.assertEqual((p.head, p.azimuth, p.elevation, p.focus, p.emitter_angle), ("vr", 0, 0, 1, 0))
        self.assertEqual((p.reflections, p.reflection_db, p.walls, p.softness), (True, 0, (5.,), 1))
        self.assertEqual((p.widening, p.stereo_width, p.low_bypass_hz), (True, 0, 0))
        self.assertEqual(Preset.read(p.document()), p)
        side = self.pulse.copy()
        side[1] = -side[0]
        np.testing.assert_allclose(Scene(RATE, p.scene_controls()).process(side), 0, atol=1e-7)

    def hear(self, **changes):
        p = replace(self.p, widening=False, **changes)
        loaded = Preset.read(json.loads(json.dumps(p.document())))
        self.assertEqual(loaded, p)
        self.assertTrue(scene_takes(loaded.scene_controls()))
        return Scene(RATE, loaded.scene_controls()).process(self.pulse)

    def test_measured_ear_peaks_and_isolated_returns(self):
        # Left-only unit impulse at width 30, Curtains, 0 dB. Values are
        # measured from MICRO 1.0.3 after reset and 24576 frames of silence.
        for head, az, el, size, angle, focus, peaks, energy in [
            ('vr', 0, 0, 10, 54, .66, (175, 186), (.27439815, .17816865)),
            ('orbit', 0, 0, 10, 54, .66, (176, 185), (.22775228, .16066384)),
            ('vr', -117, 37, 19, 72, 1, (175, 183), (.20599641, .15860480)),
            ('orbit', -117, 37, 19, 72, 1, (176, 185), (.17609243, .13940153)),
        ]:
            opts = dict(head=head, azimuth=az, elevation=el, walls=(size/2,), emitter_angle=angle)
            wet = self.hear(**opts, focus=focus)
            room = wet - self.hear(**opts, focus=focus, reflections=False)
            np.testing.assert_array_equal(abs(wet).argmax(axis=1), peaks)
            np.testing.assert_allclose(np.linalg.norm(room, axis=1), energy, rtol=.001)
            low = self.hear(**opts, focus=.2, reflection_db=-12)
            direct = self.hear(**opts, focus=.2, reflections=False)
            np.testing.assert_allclose(low-direct, room * 10**(-12/20), atol=1e-7)

    def test_linked_size_and_elevated_width(self):
        # There is no extra user distance gain or direct flight delay.
        small = self.hear(walls=(3.5,), distance=1, reflections=False)
        large = self.hear(walls=(25.,), distance=6, reflections=False)
        np.testing.assert_allclose(small, large, atol=1e-7)
        np.testing.assert_allclose(self.hear(elevation=90, emitter_angle=0),
                                   self.hear(elevation=90, emitter_angle=160), atol=1e-7)
        self.assertFalse(np.allclose(self.hear(emitter_angle=0), self.hear(emitter_angle=160)))
        for head in HEADS:
            for elevation in (-90, 0, 90):
                for size in (2., 50.):
                    self.assertTrue(np.isfinite(self.hear(head=head, walls=(size/2,), elevation=elevation,
                                                          emitter_angle=180, softness=1.)).all())

    def test_width_routes_and_live_edits(self):
        def render(order):
            settings = replace(self.p, width_order=order)
            return Scene(RATE, settings.scene_controls()).process(self.pulse)
        first, last = render(0), render(1)
        self.assertFalse(np.allclose(first, last))
        np.testing.assert_allclose(render(.5), (first + last)/2, atol=1e-7)
        chain = LiveChain(self.p)
        image = chain.scene.image
        chain.handle({'scene': list(replace(self.p, stereo_width=.8).scene_controls())})
        self.assertIs(chain.scene.image, image)
        self.assertIs(image.direct.kernel, image.early.kernel)
        meter = WavefrontMeter(RATE)
        signal = np.random.default_rng(854).normal(0, .03, (2, 128)).astype('f4')
        frames = []
        for i in range(60):
            p = replace(self.p, azimuth=-150+5*i, focus=i/60, elevation=i-30, walls=(1+i/4,))
            chain.handle({'scene': list(p.scene_controls())})
            wet = chain.process(signal)
            self.assertTrue(np.isfinite(wet).all())
            frame = meter.measure(signal, wet, chain)
            if frame is not None:
                frames.append(frame)
        self.assertTrue(frames)
        self.assertTrue(np.isfinite(frames).all())
        for _ in range(10):
            chain.process(signal)
        self.assertEqual(chain.scene.controls, p.scene_controls())
        self.assertEqual(len(chain.scene.image.paths), 12)
        self.assertIsNone(chain.scene.previous)

    def test_motion_returns_to_file_filters_with_history(self):
        rng = np.random.default_rng(356)
        for order in (0, .5, 1):
            start = replace(self.p, width_order=order, walls=(1.,))
            end = replace(start, walls=(25.,), azimuth=137, elevation=-55, softness=1.)
            scene = Scene(RATE, start.scene_controls())
            fixed = Scene(RATE, end.scene_controls())
            for i, length in enumerate([9000, 1, 27, 96, 127, 128, 512, 23000, 768, 512]):
                if i == 1:
                    scene.configure(end.scene_controls())
                    self.assertIsNotNone(scene.image.motion)
                signal = rng.normal(0, .04, (2, length)).astype("f4")
                audible = scene.process(signal)
                self.assertTrue(np.isfinite(audible).all())
                reference = fixed.process(signal)
                if i >= 8:
                    self.assertIsNone(scene.image.motion)
                    np.testing.assert_allclose(audible, reference, atol=2e-6)

    def test_focus_edits_preserve_reflections_across_short_callbacks(self):
        rng = np.random.default_rng(231)
        scenes = [Scene(RATE, replace(self.p, widening=False, reflections=enabled).scene_controls())
                  for enabled in (True, False)]
        for i, length in enumerate([6000, 1, 63, 97, 512, 433, 512, 512]):
            signal = rng.normal(0, .04, (2, length)).astype("f4")
            if i in (1, 3, 5):
                for scene, enabled in zip(scenes, (True, False)):
                    p = replace(self.p, focus=.12*i, widening=False, reflections=enabled)
                    scene.configure(p.scene_controls())
            wet, direct = [scene.process(signal) for scene in scenes]
            if i == 0:
                static = [Scene(RATE, scene.controls) for scene in scenes]
            a, b = [scene.process(signal) for scene in static]
            np.testing.assert_allclose(wet-direct, a-b, atol=2e-7)

    def test_format_and_live_boundary(self):
        self.assertEqual(self.p.document()['version'], 11)
        with self.assertRaises(ValueError):
            Preset.read(dict(self.p.document(), scaled_room=True))
        old = replace(self.p, micro_room=False, scaled_room=True)
        self.assertEqual(old.document()['version'], 10)
        self.assertEqual(Preset.read(dict(old.document(), micro_room=True)), old)
        self.assertEqual(old.scene_controls()[0], -3)
        self.assertEqual(self.p.scene_controls()[0], -4)
        packet = list(self.p.scene_controls())
        for index, value in ((-12, 3), (-6, 0), (11, .1), (2, 21), (12, 999)):
            bad = packet.copy()
            bad[index] = value
            self.assertFalse(scene_takes(bad))
        self.assertFalse(scene_takes(packet[:-1]))
        self.assertEqual(replace(self.p, placement=False).scene_controls(), (-1, .5, 200))
        for mode in (dict(binaural=False), dict(width_order=None), dict(walls=()), dict(walls=(5.,)*6 + (.5,)*6)):
            p = replace(self.p, **mode)
            self.assertEqual(p.scene_controls(), replace(p, micro_room=False).scene_controls())
