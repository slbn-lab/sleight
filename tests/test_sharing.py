"""The four additions made before sharing: saved audio, whole songs, heads
and named presets. Real file workers and real signals, never an audio route."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

import numpy as np
from pedalboard.io import AudioFile
from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from sleight.app import Soundmap
from sleight.binaural import HEADS, SADIE_HEADS, _diffuse_power, measurements
from sleight.example import listening_file
from sleight.level import CEILING, Ceiling, LoudnessMeter, loudness, true_peak
from sleight.live_worker import LiveChain
from sleight.output import SongPassage
from sleight.preset import Preset, _LEGACY_CLASSES
from sleight.scene import Scene
from sleight.worker import EDGE, RATE, read_passage


def song(path, seconds, rate=RATE, channels=1, steady=False):
    """A long test song: a slow chord under noise bursts, louder over time."""
    t = np.arange(round(seconds * rate)) / rate
    rng = np.random.default_rng(7)
    tone = .2 * np.sin(2 * np.pi * 220 * t) + .1 * np.sin(2 * np.pi * 331 * t)
    bursts = rng.uniform(-.15, .15, len(t)) * (steady or np.sin(2 * np.pi * .7 * t) > .6)
    shape = 1 if steady else np.linspace(.5, 1, len(t))
    audio = ((tone + bursts) * shape)[None].repeat(channels, axis=0).astype("f4")
    with AudioFile(str(path), "w", rate, channels) as sink:
        sink.write(audio)
    return path


def read(path):
    with AudioFile(str(path)) as source:
        return source.samplerate, source.read(source.frames)


class Heads(unittest.TestCase):
    def test_each_head_is_flat_in_the_diffuse_field_and_level_with_d1(self):
        n = 8192
        f = np.fft.rfftfreq(n, 1 / 44100)
        band = (f >= 100) & (f <= 16000)
        weights = np.cos(np.radians(np.arange(-90, 91, 15)))
        reference = _diffuse_power(measurements())
        for head in SADIE_HEADS:
            grid = measurements(head)
            self.assertEqual(grid.shape, (13, 36, 2, 256))
            self.assertAlmostEqual(_diffuse_power(grid) / reference, 1, places=4)
            power = abs(np.fft.rfft(grid.astype(float), n=n)) ** 2
            diffuse = np.tensordot(weights, power.mean(axis=1), axes=1).mean(axis=0)
            third = np.array([diffuse[(f >= c / 2**(1/6)) & (f <= c * 2**(1/6))].mean() for c in f[band]])
            shape = 10 * np.log10(third)
            # SADIE equalises each head to its diffuse field; D1 spans 0.67 dB.
            self.assertLess(np.ptp(shape), 1.0, head)

    def test_packets_keep_old_lengths_and_carry_other_heads(self):
        self.assertEqual(len(Preset().scene_controls()), 8)
        self.assertEqual(len(Preset(softness=.4).scene_controls()), 9)
        self.assertEqual(len(Preset(binaural=False, head="d2").scene_controls()), 4)
        self.assertEqual(Preset(head="h4").scene_controls()[8:], (0., 3))
        dry = np.zeros((2, 4096), "f4")
        dry[:, 50] = .3
        renders = {head: Scene(RATE, Preset(head=head, azimuth=50, breadth=0).scene_controls()).process(dry)
                   for head in HEADS}
        for head in ("d2", "h3", "h4"):
            self.assertFalse(np.allclose(renders[head], renders["d1"]), head)
        # The 10-value packet with D1's index is the plain 8-value render.
        controls = Preset(azimuth=50, breadth=0).scene_controls()
        np.testing.assert_array_equal(Scene(RATE, (*controls, 0, 0)).process(dry), renders["d1"])
        live = LiveChain(Preset())
        live.handle({"scene": list(Preset(head="h3").scene_controls())})
        self.assertEqual(live.scene.controls, Preset(head="h3").scene_controls())

    def test_documents_of_every_version_read_and_the_head_round_trips(self):
        preset = Preset(head="d2", softness=.3, azimuth=-20)
        self.assertEqual(preset.document()["version"], 8)
        self.assertEqual(Preset.read(json.loads(json.dumps(preset.document()))), preset)
        for version in (1, 2, 3, 4):
            old = preset.document()
            old["classes"] = _LEGACY_CLASSES
            old["version"] = version
            del old["head"]
            self.assertEqual(Preset.read(old).head, "d1")
        for head in (None, "ku100", "d3"):
            bad = preset.document()
            bad["head"] = head
            with self.assertRaises(ValueError):
                Preset.read(bad)
        missing = preset.document()
        del missing["head"]
        with self.assertRaises(ValueError):
            Preset.read(missing)


class Streams(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name)

    def test_meters_in_blocks_match_the_whole_measurement(self):
        rng = np.random.default_rng(4)
        audio = (rng.standard_normal((2, RATE * 7)) * np.linspace(.01, .3, RATE * 7)).astype("f4")
        meter, at = LoudnessMeter(RATE), 0
        for size in rng.integers(1, 9000, 200):
            meter.add(audio[:, at:at + size])
            at += size
        meter.add(audio[:, at:])
        self.assertAlmostEqual(meter.value(), loudness(audio, RATE), places=6)

    def test_short_loops_and_short_last_blocks_keep_whole_fades(self):
        from sleight.output import Passage
        from sleight.worker import eased, seam
        frames = np.ones((300, 2), "f4")
        passage = Passage(frames)
        # A loop under 10 ms fades over half its length at each end, in
        # playback and in a saved file alike.
        np.testing.assert_array_equal(seam(frames.T), passage.read(0, 300))
        self.assertGreater(seam(frames.T)[0, 150], .99)
        # A last block shorter than the fade joins the one before it.
        blocks = list(eased([np.ones((2, 1000), "f4"), np.ones((2, 40), "f4")]))
        self.assertEqual([b.shape[1] for b in blocks], [1040])
        tail = blocks[-1][0, -EDGE:]
        self.assertTrue(np.all(np.diff(tail) < 0))
        self.assertLess(tail[-1], .001)

    def test_song_streams_through_the_scene_and_begins_again(self):
        path = song(self.path / "song.wav", 3)
        controls = Preset(azimuth=30).scene_controls()
        passage = SongPassage(str(path), 1, controls, bypass=False, match=False)
        passage.patience = 5
        played = np.concatenate([passage.read(0, 4096) for _ in range(50)], axis=1)
        self.assertFalse(passage.failed)
        self.assertLess(passage.buffer.shape[1] + passage.blocks.qsize() * passage.BLOCK, 2 * RATE)
        reference = Scene(RATE, controls).process(read_passage(path, 1, 2))
        span = reference.shape[1]
        # Past the 5 ms ease the scene's response to it has died away.
        np.testing.assert_allclose(played[:, RATE // 5:span - EDGE], reference[:, RATE // 5:span - EDGE], atol=2e-6)
        np.testing.assert_allclose(played[:, span + RATE // 2:2 * span - EDGE],
                                   played[:, RATE // 2:span - EDGE], atol=2e-3)
        plain = SongPassage(str(path), 1, controls, bypass=True, match=False)
        plain.patience = 5
        played = np.concatenate([plain.read(0, 4096) for _ in range(25)], axis=1)
        self.assertLess(abs(played[:, span - 2:span + 2]).max(), .01)

    def test_song_follows_loudness_and_crosses_to_the_original(self):
        path = song(self.path / "song.wav", 4, steady=True)
        passage = SongPassage(str(path), 0, Preset(distance=4, breadth=1).scene_controls(), bypass=False, match=True)
        passage.patience = 5
        scene = np.concatenate([passage.read(0, 2048) for _ in range(60)], axis=1)
        passage.bypass = True
        passage.read(0, 2048)
        self.assertEqual(passage.following.mix, 1)
        dry = np.concatenate([passage.read(0, 2048) for _ in range(60)], axis=1)
        self.assertLess(abs(loudness(scene[:, RATE:], RATE) - loudness(dry[:, RATE:], RATE)), 1)

    def test_playback_never_waits_for_the_decoder(self):
        path = song(self.path / "song.wav", 3)
        passage = SongPassage(str(path), 0, Preset().scene_controls())
        # Nothing decoded yet: silence now, the song as soon as it arrives.
        self.assertEqual(passage.read(0, 256).shape, (2, 256))
        for _ in range(200):
            if passage.blocks.qsize():
                break
            QTest.qWait(5)
        self.assertTrue(passage.read(0, 4096).any())
        passage.close()

    def test_unreadable_song_fails_quietly(self):
        bad = self.path / "bad.wav"
        bad.write_bytes(b"not audio")
        passage = SongPassage(str(bad), 0, Preset().scene_controls())
        passage.patience = 5
        self.assertFalse(passage.read(0, 512).any())
        self.assertTrue(passage.failed)


class Saving(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name)
        with patch.dict(os.environ, ASSEMBLY_MODE="trial"), patch("sleight.controller.LoopOutput") as output:
            output.return_value.playing = False
            self.c = Soundmap()
        self.c.settings = QSettings(str(self.path / "isolated.ini"), QSettings.IniFormat)
        self.c.kept = self.c.read_named()
        self.addCleanup(self.c.close)

    def wait(self, busy):
        for _ in range(3000):
            if not busy():
                return
            QTest.qWait(10)
        self.fail("Worker timed out")

    def save(self, name):
        target = self.path / name
        self.c.saveAudio(QUrl.fromLocalFile(str(target)))
        self.assertTrue(self.c.saving)
        self.assertFalse(self.c.canSave)
        self.wait(lambda: self.c.saving)
        return target if target.suffix == ".wav" else target.with_name(target.name + ".wav")

    def test_loop_saves_what_plays_at_its_level(self):
        c = self.c
        self.assertFalse(c.canSave)
        c.openSong(QUrl.fromLocalFile(str(listening_file(self.path))))
        c.placeSource(50, 3)
        c.setSoftness(.5)
        self.wait(lambda: c.working)
        for matched in (True, False):
            if c.matchedLevel != matched:
                c.match()
            c.setMono(True)
            target = self.save(f"loop-{matched}.wav")
            c.setMono(False)
            self.assertTrue(c.status.startswith("audio saved"))
            self.assertTrue(c.audioSaved)
            rate, saved = read(target)
            self.assertEqual(rate, RATE)
            self.assertEqual(saved.shape, c.audio["dry"].T.shape)
            # The playing loop's second pass: the eased dry passage through a
            # scene that carries its reflections across the wrap.
            np.testing.assert_allclose(saved, self.heard(c, "scene"), atol=2 ** -22)
            self.assertLessEqual(true_peak(saved), CEILING * 1.0002)
        c.original()
        self.assertFalse(c.audioSaved)
        target = self.save("original")
        self.assertTrue(c.audioSaved)
        self.assertEqual(target.name, "original.wav")
        _, saved = read(target)
        np.testing.assert_allclose(saved, self.heard(c, "dry"), atol=2 ** -22)

    @staticmethod
    def heard(c, key):
        """Two passes of the loop as playback plays it, through its sample
        ceiling; the second is returned."""
        from sleight.output import Passage
        gain = (c.gains if c.matchedLevel else c.plain)[key]
        controls = c.preset.scene_controls() if key == "scene" else None
        frames = c.audio["dry"] if key == "scene" else c.audio[key]
        passage = Passage(frames, gain, controls)
        length, cursor, played = passage.length, 0, []
        while cursor < 2 * length:
            count = min(4096, 2 * length - cursor)
            played.append(passage.read(cursor % length, count))
            cursor += count
        heard = np.concatenate(played, axis=1)
        heard *= Ceiling(RATE).envelope(abs(heard).max(axis=0))
        return heard[:, length:]

    def test_whole_song_streams_to_the_end_with_matched_loudness(self):
        c = self.c
        # Longer than the 30 s loop, at 48 kHz and mono, so it is resampled.
        c.openSong(QUrl.fromLocalFile(str(song(self.path / "long.wav", 34, 48000))))
        c.setPassage(2, 6)
        self.wait(lambda: c.working)
        c.setPassage(2, 0)
        self.assertTrue(c.wholeSong)
        self.assertEqual(c.length, 6)
        self.assertFalse(c.working)
        path, start, controls, bypass, match = c.output.song.call_args.args
        self.assertEqual((path, start, controls, bypass, match), (c.source, 2, c.preset.scene_controls(), False, True))
        c.original()
        self.assertTrue(c.output.song.call_args.args[3])
        c.original()
        target = self.save("whole.wav")
        _, saved = read(target)
        self.assertLess(abs(saved.shape[1] - 32 * RATE), 64)
        # Whole-song playback of the same song, block by block through its sample ceiling.
        passage = SongPassage(c.source, 2, c.preset.scene_controls(), bypass=False, match=True)
        passage.patience = 5
        ceiling, heard = Ceiling(RATE), []
        for _ in range(saved.shape[1] // 4096):
            block = passage.read(0, 4096)
            heard.append(block * ceiling.envelope(abs(block).max(axis=0)))
        passage.close()
        heard = np.concatenate(heard, axis=1)
        np.testing.assert_allclose(saved[:, :heard.shape[1]], heard, atol=2 ** -21)
        self.assertLessEqual(abs(saved).max(), CEILING + 2 ** -22)
        # all travels with the preset and survives a change of start.
        c.keep("whole")
        c.setPassage(3, 6)
        self.assertFalse(c.wholeSong)
        c.recallNamed("whole")
        self.assertTrue(c.wholeSong)
        self.assertEqual(Preset.read(c.preset.document()).whole, True)
        self.wait(lambda: c.working)

    def test_a_song_past_full_scale_saves_at_the_ceiling(self):
        from sleight.worker import save
        path = self.path / "hot.wav"
        with AudioFile(str(path), "w", RATE, 2, bit_depth=32) as sink:
            t = np.arange(RATE * 3) / RATE
            # Soft ends keep the loudest moment away from the 5 ms eases, and the
            # true-peak meter from overshooting where a passage stops mid-note.
            rise = np.minimum(1, np.minimum(t, 3 - t) / .1)
            sink.write((rise * np.stack([1.6 * np.sin(2 * np.pi * 997 * t), 1.2 * np.sin(2 * np.pi * 613 * t)])).astype("f4"))
        preset = Preset(start=0, length=3).document()
        for whole, match, key in ((False, False, "scene"), (True, True, "scene"), (True, False, "dry")):
            target = self.path / f"hot-{whole}-{match}-{key}.wav"
            save({"source": str(path), "preset": preset, "paths": {}, "key": key,
                  "match": match, "whole": whole, "target": str(target),
                  "partial": str(self.path / ".part.wav")})
            _, saved = read(target)
            # Samples never pass the playback ceiling. An unmatched loop is
            # trimmed to it; a whole song plays at unit gain into the limiter.
            self.assertLessEqual(abs(saved).max(), CEILING + 2 ** -22)
            if not match and not whole:
                self.assertAlmostEqual(20 * np.log10(true_peak(saved)), -1, delta=.05)

    def test_closing_while_saving_leaves_no_partial_file(self):
        c = self.c
        c.openSong(QUrl.fromLocalFile(str(song(self.path / "long.wav", 34))))
        self.wait(lambda: c.working)
        c.setPassage(0, 0)
        c.saveAudio(QUrl.fromLocalFile(str(self.path / "out.wav")))
        for _ in range(1000):
            if c.save_part.exists():
                break
            QTest.qWait(5)
        self.assertTrue(c.save_part.exists())
        c.close()
        self.assertFalse(c.saving)
        self.assertEqual([p.name for p in self.path.iterdir() if p.suffix == ".wav" and p.name != "long.wav"], [])

    def test_save_confirms_only_the_mix_that_was_written(self):
        c = self.c
        song_url = QUrl.fromLocalFile(str(listening_file(self.path)))
        c.openSong(song_url)
        self.wait(lambda: c.working)
        confirmed = []
        c.audioSaveConfirmed.connect(lambda: confirmed.append(c.audioSaved))
        c.saveAudio(QUrl.fromLocalFile(str(self.path / "first.wav")))
        c.match()
        self.wait(lambda: c.saving)
        self.assertTrue((self.path / "first.wav").is_file())
        self.assertFalse(c.audioSaved)
        c.match()
        self.assertTrue(c.audioSaved)
        self.assertEqual(confirmed, [])
        self.save("second.wav")
        self.assertEqual(confirmed, [True])
        c.placeSource(30, 2)
        self.assertFalse(c.audioSaved)
        self.wait(lambda: c.working)
        c.openSong(song_url)
        self.wait(lambda: c.working)
        self.assertIsNone(c.written_mix)

    def test_save_waits_for_a_render_in_flight(self):
        c = self.c
        c.audio = {"dry": np.zeros((4, 2), "f4")}
        c.job = object()
        self.assertFalse(c.canSave)
        c.job = None
        self.assertTrue(c.canSave)

    def test_unwritable_place_and_unreadable_song_report_and_change_nothing(self):
        c = self.c
        c.openSong(QUrl.fromLocalFile(str(listening_file(self.path))))
        self.wait(lambda: c.working)
        before = c.preset.document()
        self.save("missing/folder/out.wav")
        self.assertFalse(c.audioSaved)
        self.assertTrue(c.problem.endswith("sleight-audio-save"))
        self.assertEqual(c.remedy, "save audio")
        self.assertEqual(c.preset.document(), before)
        c.dismiss()
        self.save("retry.wav")
        self.assertTrue(c.audioSaved)
        c.source = str(self.path / "gone.flac")
        target = self.save("out.wav")
        self.assertFalse(c.audioSaved)
        self.assertTrue(c.problem.endswith("sleight-audio-render"))
        self.assertFalse(target.exists())
        self.assertEqual([p.name for p in self.path.iterdir() if p.name.startswith(".sleight-")], [])

    def test_named_presets_keep_rename_remove_and_survive_a_new_reader(self):
        c = self.c
        c.placeSource(-30, 2)
        c.setHead("d2")
        c.keep("  vocal  ")
        first = c.preset.document()
        c.placeSource(70, 5)
        c.keep("drums")
        c.keep("")
        self.assertEqual(c.namedPresets, ["vocal", "drums"])
        c.keep("vocal")
        self.assertEqual(c.namedPresets, ["vocal", "drums"])
        c.renameNamed("drums", "kit")
        c.renameNamed("kit", " ")
        self.assertEqual(c.namedPresets, ["vocal", "kit"])
        c.renameNamed("kit", "vocal")
        self.assertEqual(c.namedPresets, ["vocal"])
        c.keep("vocal 2")
        c.pin(1)
        c.removeNamed("vocal 2")
        fresh = QSettings(str(self.path / "isolated.ini"), QSettings.IniFormat)
        with patch.dict(os.environ, ASSEMBLY_MODE="trial"), patch("sleight.controller.LoopOutput"):
            again = Soundmap()
        again.settings = fresh
        again.kept = again.read_named()
        self.assertEqual(again.namedPresets, ["vocal"])
        again.recallNamed("vocal")
        self.assertEqual(again.preset.azimuth, 70)
        self.assertEqual(again.preset.head, "d2")
        again.recall(1)
        self.assertEqual(again.preset.azimuth, 70)
        self.assertNotEqual(first, again.preset.document())
        fresh.setValue("named", json.dumps([["broken", {"version": 9}]]))
        again.kept = again.read_named()
        again.recallNamed("broken")
        self.assertTrue(again.problem.endswith("sleight-named-unreadable"))
        again.close()
