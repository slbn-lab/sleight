import unittest

import numpy as np

from sleight.wavefront import WavefrontMeter


class WavefrontTests(unittest.TestCase):
    def test_silence_clears_the_next_window(self):
        meter = WavefrontMeter(100)
        mono = np.ones((2, 2), dtype="f4")
        self.assertIsNone(meter.measure(mono, mono))
        frame = meter.measure(mono, -mono)
        self.assertEqual(frame, [1, 0, 0, 1, 0, 0])
        silent = np.zeros((2, 4), dtype="f4")
        self.assertEqual(meter.measure(silent, silent), [0] * 6)

    def test_short_attack_and_return_reach_separate_readings(self):
        for rate in (44100, 48000):
            meter = WavefrontMeter(rate)
            block = np.ones((2, rate // 100), dtype="f4")
            frames = []
            for i in range(12):
                dry = block * (.5 if i == 4 else .0)
                frame = meter.measure(dry, dry * .5)
                if frame is not None:
                    frames.append(frame)
            self.assertEqual(frames, [[0.] * 6, [.25, 0., 0., .125, 0., 0.], [0.] * 6])

    def test_side_energy_and_pan_are_independent(self):
        meter = WavefrontMeter(100)
        left = np.ones(8, dtype="f4")
        source = np.stack((left, -left))
        output = np.stack((0 * left, left))
        level, balance, side, wet_level, wet_balance, wet_side = meter.measure(source, output)
        self.assertEqual((level, balance, side), (1, 0, 1))
        self.assertAlmostEqual(wet_level, 2 ** -0.5)
        self.assertEqual((wet_balance, wet_side), (1, 0.5))

    def test_staff_bands_follow_both_buses_across_blocks(self):
        for rate in (44100, 48000):
            t = np.arange(2048) / rate
            meter = WavefrontMeter(rate)
            for i, hz in enumerate((65, 880, 7000)):
                tone = np.sin(2*np.pi*hz*t)
                dry = np.stack((tone, -tone)).astype("f4")
                wet = np.roll(dry, 1, axis=1) * .5
                self.assertIsNone(meter.visual_frame(dry[:, :512], wet[:, :512]))
                frame = meter.visual_frame(dry[:, 512:], wet[:, 512:])
                bands = np.reshape(frame[6:], (2, 3))
                np.testing.assert_equal(bands.argmax(axis=1), [i, i])
                np.testing.assert_allclose(np.linalg.norm(bands, axis=1), frame[:6:3], rtol=1e-5)

    def test_playback_measures_dry_and_rendered_audio_once(self):
        from unittest.mock import Mock
        from PySide6.QtMultimedia import QAudioFormat
        from sleight.output import LoopOutput
        from sleight.worker import RATE

        out = LoopOutput(self.fail)
        dry = np.zeros((RATE, 2), dtype="f4")
        dry[:, 0] = .25
        from sleight.preset import Preset
        out.select(dry, controls=Preset(binaural=False, position=1, breadth=0).scene_controls())
        out.format = QAudioFormat()
        out.format.setSampleRate(RATE)
        out.format.setSampleFormat(QAudioFormat.SampleFormat.Float)
        out.format.setChannelCount(2)
        out.sink = Mock()
        out.sink.bytesFree.return_value = 8192
        out.stream = Mock()
        out.stream.write.side_effect = len
        frames = []
        out.waveFrame.connect(frames.append)
        for _ in range(8):
            out.feed()
            if frames:
                break
        self.assertEqual(len(frames), 1)
        self.assertTrue(all(type(x) is float for x in frames[0]))
        self.assertEqual(frames[0][1:6:3], [-1., 1.])
        np.testing.assert_allclose(frames[0][2:6:3], [.5, .5])
