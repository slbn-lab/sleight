"""Signal tests for continuous stereo placement."""

import unittest

import numpy as np

from sleight.binaural import HEADS, response
from sleight.live_worker import LiveChain
from sleight.preset import Preset
from sleight.protocol import command_from
from sleight.scene import Scene
from sleight.width import StereoWidth
from sleight.worker import RATE


class WidthTests(unittest.TestCase):
    def test_endpoints_are_the_two_serial_orders(self):
        dry = np.random.default_rng(42).normal(0, .1, (2, 10000)).astype("f4")
        for cutoff in (0, 200):
            def place(data, order, amount, cutoff=cutoff):
                p = Preset(width_order=order, stereo_width=amount, room=.58, distance=2,
                           azimuth=32, low_bypass_hz=cutoff)
                return Scene(RATE, p.scene_controls()).process(data)

            def widen(data, cutoff=cutoff):
                return data + StereoWidth(RATE, .649107, cutoff).process(data)

            plain = place(dry, 0, 0)
            np.testing.assert_allclose(place(dry, 0, .649107), place(widen(dry), 0, 0), atol=3e-7)
            np.testing.assert_allclose(place(dry, 1, .649107), widen(plain), atol=3e-7)

    def test_low_bypass_only_filters_the_added_width(self):
        dry = np.zeros((2, RATE), "f4")
        dry[:, 0] = .25

        def render(width, cutoff):
            p = Preset(width_order=1, room=.58, stereo_width=width, low_bypass_hz=cutoff)
            return Scene(RATE, p.scene_controls()).process(dry)

        base = render(0, 0)
        np.testing.assert_array_equal(render(0, 200), base)
        full = np.fft.rfft(render(.65, 0)[0]-base[0])
        cut = np.fft.rfft(render(.65, 200)[0]-base[0])
        for frequency, measured in [(50, -48.20), (100, -24.61), (200, -6.02), (400, -.53)]:
            self.assertAlmostEqual(20*np.log10(abs(cut[frequency]/full[frequency])), measured, delta=.03)

    def test_width_sweep_keeps_history_and_reverses_from_the_current_delay(self):
        dry = np.random.default_rng(27).normal(0, .04, (2, 9200)).astype("f4")

        def sweep(block):
            p = Preset(width_order=.37, low_bypass_hz=200, stereo_width=0)
            scene = Scene(RATE, p.scene_controls())
            image = scene.image
            result = [scene.process(dry[:, :3500])]
            for start, end, target in ((3500, 4200, 1.), (4200, 6700, .1), (6700, 9200, .9)):
                p.stereo_width = target
                scene.configure(p.scene_controls())
                self.assertIs(scene.image, image)
                self.assertIsNone(scene.previous)
                for i in range(start, end, block):
                    scene.configure(p.scene_controls())
                    result.append(scene.process(dry[:, i:min(end, i+block)]))
                expected = 700 / 2205 if start == 3500 else target
                self.assertAlmostEqual(image.before.current, expected)
                self.assertAlmostEqual(image.after.current, expected)
            return np.concatenate(result, axis=1)

        np.testing.assert_allclose(sweep(173), sweep(4096), atol=1e-6)

    def test_full_room_blends_continuously_and_zero_stereo_width_nulls(self):
        dry = np.random.default_rng(15).normal(0, .03, (2, 16000)).astype("f4")

        def render(order, width=.65):
            p = Preset(width_order=order, stereo_width=width, room=1, focus=.66, azimuth=40,
                       low_bypass_hz=200, softness=.7, distance=6)
            return Scene(RATE, p.scene_controls()).process(dry)

        first, last = render(0), render(1)
        self.assertGreater(np.linalg.norm(first-last), .05)
        for order in (.01, .37, .5, .99):
            np.testing.assert_allclose(render(order), first*(1-order) + last*order, atol=3e-7)
        np.testing.assert_array_equal(render(0, 0), render(1, 0))

    def test_wall_spread_and_stereo_have_separate_paths(self):
        dry = np.zeros((2, 12000), dtype="f4")
        dry[0, 0] = .1

        def render(**changes):
            preset = Preset(**({"width_order": .3, "room": 0, "stereo_width": .6} | changes))
            return Scene(RATE, preset.scene_controls()).process(dry)

        plain = render()
        np.testing.assert_array_equal(plain, render(breadth=0))
        wall = render(room=1)
        np.testing.assert_allclose(plain[:, :1000], wall[:, :1000], atol=1e-7)
        self.assertGreater(np.linalg.norm(plain-wall), .001)
        self.assertGreater(np.linalg.norm(plain-render(stereo_width=0)), .01)
        self.assertGreater(np.linalg.norm(plain-render(emitter_angle=0)), .01)
        # Coincident emitters give the same response to either channel.
        p = Preset(width_order=.5, stereo_width=0, emitter_angle=0)
        stereo = Scene(RATE, p.scene_controls())
        np.testing.assert_allclose(stereo.process(dry), stereo.process(dry[::-1]), atol=1e-7)

    def test_version_seven_keeps_both_widths_and_exact_audio(self):
        p = Preset(breadth=.74, width_order=.28, head="h3")
        old = p.document()
        old["version"] = 7
        del old["emitter_angle"], old["stereo_width"]
        migrated = Preset.read(old)
        self.assertEqual((migrated.stereo_width, migrated.emitter_angle), (.74, 54))
        dry = np.random.default_rng(12).normal(0, .02, (2, 15000)).astype("f4")
        packet = migrated.scene_controls()
        np.testing.assert_array_equal(Scene(RATE, packet[:11]).process(dry), Scene(RATE, packet).process(dry))
        for key, bad in (("stereo_width", 2), ("emitter_angle", 181), ("emitter_angle", True)):
            with self.assertRaises(ValueError):
                Preset.read({**p.document(), key: bad})

    def test_focus_restores_timing_then_tone(self):
        for head in HEADS:
            def ears(focus, head=head):
                return response(np.sqrt(3), 1, 0, focus, head, combined=True)
            gaps = [np.subtract(*abs(ears(f)).argmax(axis=1)) for f in (0, .08, .15, .5, 1)]
            self.assertEqual(gaps[0], 0)
            self.assertTrue(0 < gaps[1] < gaps[2], gaps)
            self.assertLessEqual(abs(gaps[3] - gaps[4]), 2)
            self.assertGreater(np.linalg.norm(ears(.5) - ears(1)), .05)
            np.testing.assert_array_equal(ears(1), response(np.sqrt(3), 1, 0, 1, head))

    def test_edits_between_audio_blocks_use_only_the_last_complete_scene(self):
        from unittest.mock import patch
        from sleight.output import LoopOutput

        dry = np.random.default_rng(42).normal(0, .01, (12000, 2)).astype("f4")
        output = LoopOutput(self.fail)
        start = Preset(width_order=.5, walls=(5.,)).scene_controls()
        output.select(dry, controls=start)
        scene = output.passage.scene
        with patch.object(scene, "configure", wraps=scene.configure) as apply:
            for angle in (15, 30, 60, -45):
                last = Preset(azimuth=angle, distance=2, focus=.4, width_order=.5, walls=(5.,)).scene_controls()
                output.configure(last)
            apply.assert_not_called()
            output.render(512)
            apply.assert_called_once_with(last)
            self.assertEqual(scene.controls, last)
            # A cancellation before the next block leaves the audible scene intact.
            current = scene.image
            output.configure(start)
            output.configure(last)
            output.render(512)
            self.assertIs(scene.image, current)
        # Reselecting or replacing the passage supersedes a pending move.
        output.configure(last)
        output.select(dry, controls=start)
        output.render(512)
        self.assertEqual(scene.controls, start)
        output.configure(last)
        output.select(dry)
        output.render(512)
        self.assertIsNone(output.passage.scene)

    def test_mono_audition_folds_and_releases_on_file_and_live_output(self):
        from sleight.output import LoopOutput

        block = np.tile(np.array([[.125], [-.0625]], "f4"), (1, 512))
        out = LoopOutput(self.fail)
        out.select(np.tile(block, 8).T)
        out.render(512)  # pass the seam
        live = LiveChain(Preset())
        live.handle({"bypass": True})

        def file_output(held):
            out.monitor.held = held
            return out.render(512)

        def live_output(held):
            live.handle(command_from({"mono": held}))
            return live.process(block)

        for render in (file_output, live_output):
            folded = render(True)
            self.assertTrue(.03125 < folded[0, 0] < .125)
            np.testing.assert_array_equal(folded[:, 441:], .03125)
            np.testing.assert_array_equal(render(True), .03125)
            released = render(False)
            self.assertTrue(.03125 < released[0, 0] < .125)
            np.testing.assert_array_equal(released[:, 441:], block[:, 441:])
            np.testing.assert_array_equal(render(False), block)

    def test_streaming_edits_and_saved_orders(self):
        dry = np.random.default_rng(40).normal(0, .02, (2, 14013)).astype("f4")
        for order, head in [(0, "d1"), (.38, "h4"), (1, "d2")]:
            p = Preset(width_order=order, head=head, low_bypass_hz=200, distance=6, softness=.8,
                       stereo_width=.37, emitter_angle=143)
            self.assertEqual(p, Preset.read(p.document()))
            controls = p.scene_controls()
            chain = LiveChain(Preset())
            chain.handle(command_from({"scene": list(controls)}))
            self.assertEqual(chain.scene.controls, controls)
            actual = np.concatenate([chain.process(dry[:, i:i+311])
                                     for i in range(0, dry.shape[1], 311)], axis=1)
            expected = Scene(RATE, controls).process(dry)
            np.testing.assert_allclose(actual[:, 441:], expected[:, 441:], atol=2e-6)
            chain.handle({"scene": [*controls[:-1], 181]})
            self.assertEqual(chain.scene.controls, controls)
        old = Preset().document()
        del old["width_order"]
        old["version"] = 6
        self.assertEqual(Preset.read(old).scene_controls(), Preset().scene_controls())
        for bad in (True, -.1, 2, "first", [], float("nan")):
            with self.assertRaises(ValueError):
                Preset.read(dict(Preset().document(), width_order=bad))
