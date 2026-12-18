"""Offline regression cases from the independent review of 2455f93."""

import unittest

import numpy as np

from sleight.binaural import response
from sleight.level import CEILING, loudness, true_peak
from sleight.live_worker import LiveChain
from sleight.preset import Preset
from sleight.scene import Scene
from sleight.worker import RATE, matching_gains


def impulse(**options):
    preset = Preset(**({"breadth": 0} | options))
    dry = np.zeros((2, 8192), "f4")
    dry[:, 0] = 1
    return Scene(RATE, preset.scene_controls()).process(dry)


def db(x):
    return 20 * np.log10(np.maximum(1e-9, abs(x)))


class ReleaseAudio(unittest.TestCase):
    def test_bass_polarity_and_focus_level(self):
        bins = np.fft.rfftfreq(8192, 1/RATE)
        bass = (bins >= 60) & (bins < 400)
        band = (bins >= 80) & (bins < 16000)
        for az, el in [(a, 0) for a in range(-180, 180, 5)] + [(60, 30)]:
            def render(f):
                return np.fft.rfft(impulse(azimuth=az, elevation=el, focus=f))

            def pink(h):
                return db(np.linalg.norm(h[:, band] / np.sqrt(bins[band])))

            full = render(1)
            for focus in (0, .25, .5):
                h = render(focus)
                self.assertLess(abs(pink(h) - pink(full)), .6, (az, el, focus))
                # Preserve the low-frequency signal in each ear, including phase.
                self.assertLess(np.linalg.norm((h-full)[:, bass]) /
                                np.linalg.norm(full[:, bass]), .05, (az, el, focus))

    def test_interpolation_has_no_midpoint_comb_or_timing_jump(self):
        for vertical in (False, True):
            step = 15 if vertical else 10
            def transfer(angle):
                a = np.radians(angle)
                x, z = (0, np.sin(a)) if vertical else (np.sin(a), 0)
                return np.fft.rfft(response(x, np.cos(a), z, 1), n=4096)
            for a in range(0, 90, step):
                lo, mid, hi = [db(transfer(a + k * step)) for k in (0, .5, 1)]
                for hz in (6000, 8000, 10000):
                    i = round(hz / RATE * 4096)
                    self.assertLess(abs(mid[1, i] - (lo[1, i]+hi[1, i])/2), .35)
        for focus in (0, 1):
            times = []
            for az in range(91):
                left, right = np.fft.rfft(impulse(azimuth=az, focus=focus))
                phase = np.unwrap(np.angle(left[:180]*right[:180].conj()))
                times.append(-np.polyfit(np.arange(180), phase, 1)[0] * 8192/(2*np.pi))
            self.assertLess(np.max(abs(np.diff(times))), 1.3)
            self.assertGreater(min(np.diff(times)), -.3)

    def test_direct_spectrum_and_stereo_width_survive_distance(self):
        def spectrum(d):
            dry = np.zeros((2, 8192), "f4")
            dry[0, 0] = 1
            scene = Scene(RATE, Preset(distance=d, breadth=0).scene_controls())
            return db(np.fft.rfft(scene.process(dry)*d)[:, :2800])
        base = spectrum(1)
        for d in [*np.arange(2, 2.11, .01), 4, 6]:
            self.assertLess(abs(spectrum(d) - base).max(), .05)

    def test_nearer_wall_returns_earlier(self):
        for az in (-90, 90):
            arrivals = []
            for d in (1.2, 3, 6):
                direct = impulse(distance=d, azimuth=az)
                extra = impulse(distance=d, azimuth=az, breadth=.5) - direct
                start = np.flatnonzero(abs(extra).max(axis=0) > .25*abs(extra).max())[0]
                arrivals.append(start - abs(direct).max(axis=0).argmax())
            self.assertTrue(np.all(np.diff(arrivals) < -200))

    def test_mono_pan_level_and_side_addition(self):
        centre = impulse(binaural=False)
        for position in (-1, -.5, .5, 1):
            self.assertAlmostEqual(np.linalg.norm(impulse(binaural=False, position=position)),
                                   np.linalg.norm(centre), places=5)
        flat = impulse(azimuth=45)
        wide = impulse(azimuth=45, breadth=1, room=0)
        np.testing.assert_allclose(flat.sum(axis=0), wide.sum(axis=0), atol=2e-7)
        self.assertLess(db(np.linalg.norm(wide)/np.linalg.norm(flat)), 1.25)

    def test_live_match_and_peak_protection(self):
        chain = LiveChain(Preset())
        chain.handle({"match": True})
        tone = (.3 * np.sin(2 * np.pi * 1000 * np.arange(512 * 120) / RATE)).astype("f4")
        blocks = np.stack([tone, tone]).reshape(2, 120, 512).transpose(1, 0, 2)
        # Use a known, constant gain so any error is the matcher's.
        chain.scene.process = lambda data: data * .25
        for dry in blocks[:100]:
            wet = chain.process(dry)
        chain.handle({"bypass": True})
        self.assertAlmostEqual(np.linalg.norm(chain.process(blocks[100])), np.linalg.norm(wet), delta=.01)
        chain.handle({"match": False, "bypass": False})
        # A sudden overload is held under -1 dBFS and the gain never jumps.
        chain.scene.process = lambda data: data * 8
        loud = np.concatenate([chain.process(dry) for dry in blocks[101:110]], axis=1)
        self.assertLessEqual(abs(loud).max(), CEILING + 1e-6)
        ratio = loud[0] / (8 * blocks[101:110, 0].reshape(-1))
        steady = abs(blocks[101:110, 0].reshape(-1)) > .05
        self.assertLess(abs(np.diff(ratio[steady])).max(), .14)
        self.assertLess(abs(np.diff(ratio[steady][40:])).max(), .02)
        quiet = np.zeros((2, 512), "f4")
        variants = dict(dry=blocks[0].copy(), wet=blocks[0] * .5, silent=quiet)
        variants["wet"][0, 100] = 5
        gains = matching_gains(variants)
        self.assertLessEqual(true_peak(variants["wet"]) * gains["wet"], CEILING + 1e-6)
        self.assertAlmostEqual(loudness(variants["dry"] * gains["dry"], RATE),
                               loudness(variants["wet"] * gains["wet"], RATE), places=3)

    def test_loudness_and_true_peak_follow_bs1770(self):
        t = np.arange(RATE * 20) / RATE
        tone = 10 ** (-23 / 20) * np.sin(2 * np.pi * 997 * t)
        # EBU Tech 3341 case 1: a -23 dBFS stereo sine reads -23.0 LUFS.
        self.assertAlmostEqual(loudness(np.stack([tone, tone]), RATE), -23, delta=.1)
        # Passages 13 LU quieter fall under the relative gate.
        gated = np.concatenate([tone[:5*RATE] * 10 ** (-13 / 20), tone, tone[:5*RATE] * 10 ** (-13 / 20)])
        self.assertAlmostEqual(loudness(np.stack([gated, gated]), RATE), -23, delta=.1)
        self.assertEqual(loudness(np.zeros((2, RATE)), RATE), -np.inf)
        # A quarter-rate sine sampled off its crests peaks 3 dB above its samples.
        hidden = np.sin(2 * np.pi * np.arange(4000) / 4 + np.pi / 4)
        self.assertAlmostEqual(abs(hidden).max(), .7071, places=3)
        self.assertAlmostEqual(true_peak(hidden), 1, delta=.02)

    def test_a_returning_scene_is_heard_from_its_first_sample(self):
        from PySide6.QtCore import QCoreApplication
        from sleight.output import LoopOutput
        app = QCoreApplication.instance() or QCoreApplication([])
        tone = (.3 * np.sin(2 * np.pi * 440 * np.arange(RATE) / RATE)).astype("f4")
        dry = np.stack([tone, tone], axis=1)
        out = LoopOutput(lambda: None)
        out.select(dry)
        out.sink = object()
        out.cursor = RATE // 2
        out.render(512)
        # At 6 m the direct sound takes about 18 ms, longer than the crossfade.
        out.select(dry, 1., Preset(distance=6).scene_controls())
        block = out.render(2048)
        settled = np.sqrt(np.mean(out.render(2048) ** 2))
        self.assertGreater(np.sqrt(np.mean(block[:, 600:1100] ** 2)), .7 * settled)
        del app
