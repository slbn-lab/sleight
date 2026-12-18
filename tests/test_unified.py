"""One render contract across the soundmap, live stream and saved scenes."""

from dataclasses import replace
from unittest import TestCase

import numpy as np
from scipy.signal import chirp

from sleight.example import RATE, example
from sleight.live_worker import LiveChain, scene_takes
from sleight.preset import STEREO, Preset
from sleight.protocol import command_from
from sleight.scene import Scene
from sleight.wavefront import WavefrontMeter


def render(preset, audio):
    return Scene(RATE, preset.scene_controls()).process(audio)


class UnifiedTests(TestCase):
    def test_matched_starts_and_isolated_dry(self):
        audio = example()[:, :3*RATE]
        stereo = replace(Preset.listening(), binaural=False, matrix=STEREO, widening=False)
        spatial = replace(Preset.listening(), emitter_angle=54, focus=.66, softness=.75,
                          low_bypass_hz=147.23749681894103, stereo_width=.6491071581840515,
                          width_order=1.)
        np.testing.assert_allclose(render(Preset.comparison(0), audio), render(stereo, audio), atol=2e-7)
        np.testing.assert_allclose(render(Preset.comparison(1), audio), render(spatial, audio), atol=2e-7)

        dry = replace(Preset.comparison(0), reflections=False, breadth=0)
        np.testing.assert_array_equal(render(dry, audio), audio)
        spatial_side = render(Preset.comparison(2), audio) - render(Preset.comparison(1), audio)
        stereo_side = render(replace(dry, breadth=.5), audio) - audio
        np.testing.assert_allclose(spatial_side.sum(axis=0), 0, atol=2e-7)
        # The only addition is stereo diffusion carried on the direct path clock.
        self.assertAlmostEqual(float(np.linalg.norm(stereo_side)/np.linalg.norm(spatial_side)), 1., delta=.005)

    def test_continuous_routes_stay_finite_and_match_streaming(self):
        duration = np.arange(6144)/RATE
        sweep = .25*chirp(duration, 80, duration[-1], 10000).astype("f4")
        rng = np.random.default_rng(16)
        for stereo in ((sweep,sweep), (sweep,-sweep), (sweep,sweep*0), (sweep*0,sweep)):
            signal = np.asarray(stereo, dtype="f4")
            signal[:,0] += .5
            signal[:,1:] += rng.normal(0,.025,signal[:,1:].shape).astype("f4")
            for head, azimuth, elevation in (("vr", 0, 0), ("d1", 79, 30), ("h3", -150, -65)):
                for placement in (0., .25, .5, .75, 1.):
                    p = replace(Preset.comparison(2), head=head, azimuth=azimuth, elevation=elevation,
                                placement_amount=placement, width_order=.36,
                                matrix=(1.1, -2., 2., .2, 90, .5, .9, 1.3))
                    with self.subTest(head=head, placement=placement):
                        chain = LiveChain(p)
                        scene = chain.scene
                        expected = render(p, signal)
                        blocks = [scene.process(signal[:, i:i+512]) for i in range(0, signal.shape[1], 512)]
                        np.testing.assert_allclose(np.concatenate(blocks, axis=1), expected, atol=8e-7)
                        self.assertTrue(np.isfinite(expected).all())
                        chain.handle({"mono": True})
                        heard = np.concatenate([chain.process(signal[:,i:i+512]) for i in range(0,6144,512)], axis=1)
                        self.assertLessEqual(float(abs(heard).max()), 1.)
                        np.testing.assert_allclose(heard[0,1024:], heard[1,1024:], atol=1e-7)

    def test_registration_reduces_the_centered_direct_notches(self):
        sample = np.zeros((2, 4096), "f4")
        sample[:,0] = 1
        p = replace(Preset.comparison(1), widening=False, reflections=False)
        wet = render(p, sample)
        placed = render(replace(p, placement_amount=.5), sample)
        hz = np.fft.rfftfreq(sample.shape[1], 1/RATE)
        bins = (hz >= 80) & (hz <= 8000)
        def magnitude(x):
            return abs(np.fft.rfft(x, axis=1))[:,bins]
        target = (magnitude(sample) + magnitude(wet))*.5
        plain = (sample+wet)*.5
        unaligned = (magnitude(plain) < .5012*target).mean()
        registered = (magnitude(placed) < .5012*target).mean()
        self.assertGreater(unaligned, .20)
        self.assertLess(registered, .02)

    def test_live_packet_and_rapid_reversal_preserve_endpoints(self):
        p = replace(Preset.comparison(2), placement_amount=.41, azimuth=-72, width_order=.61)
        for walls in ((), (14.,), (1., 25., 1., 25., 1., 25.) + (.67,)*6):
            q = replace(p,walls=walls)
            packet = q.scene_controls()
            self.assertEqual(q, Preset.read(q.document()))
            self.assertTrue(scene_takes(packet))
            self.assertIsNotNone(command_from({"scene": list(packet)}))
            for invalid in ((-6, True, *packet[2:]), (-6, 1.01, *packet[2:]),
                            (*packet[:22], 999, *packet[23:]), (*packet[:2], np.inf, *packet[3:])):
                self.assertFalse(scene_takes(invalid))
        self.assertEqual(Preset.read(replace(p, placement=False, widening=False).document()),
                         replace(p, placement=False, widening=False))
        dry = example()[:, :6000]
        changes = [(1300, .72), (1500, .19), (1580, .9), (4120, .41)]
        def sweep_at(block_width):
            scene = Scene(RATE, p.scene_controls())
            previous = 0
            heard = []
            for end, amount in changes + [(dry.shape[1], .41)]:
                for i in range(previous, end, block_width):
                    heard.append(scene.process(dry[:, i:min(i+block_width, end)]))
                scene.configure(replace(p, placement_amount=amount).scene_controls())
                previous = end
            self.assertEqual(scene.controls, p.scene_controls())
            return np.concatenate(heard, axis=1)
        np.testing.assert_allclose(sweep_at(512), sweep_at(127), atol=5e-7)

    def test_wavefront_reads_the_actual_output_and_both_return_families(self):
        p = replace(Preset.comparison(2), placement_amount=.42)
        chain = LiveChain(p)
        meter = WavefrontMeter(RATE)
        dry = example()[:,:2048]
        wet = chain.process(dry)
        frame = meter.visual_frame(dry, wet, chain)
        self.assertEqual(len(chain.scene.image.paths), 24)
        self.assertEqual(len(frame), 30)
        self.assertAlmostEqual(frame[3], float(np.sqrt(np.mean(wet**2))), places=7)
        self.assertTrue(np.all(np.asarray(frame[8:24:3]) > 0))
