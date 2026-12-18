"""Offline owner journeys. Exercise real file workers, never a system audio route."""
import io
import os
import tempfile
import unittest
import wave
from pathlib import Path
from queue import SimpleQueue
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

import numpy as np
from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from sleight import protocol
from sleight.app import Soundmap
from sleight.example import listening_file
from sleight.level import loudness
from sleight.live_worker import LiveChain, pending_controls
from sleight.preset import Preset, unified_controls
from sleight.scene import Scene
from sleight.worker import RATE


class Departure(unittest.TestCase):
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
        self.c.settings = self.settings()
        self.addCleanup(self.c.close)

    def settings(self):
        return QSettings(str(self.path/"isolated.ini"), QSettings.IniFormat)

    def finish(self):
        for _ in range(1500):
            if not self.c.working:
                return
            QTest.qWait(10)
        self.fail("File worker timed out")

    def test_trial_file_render_compare_failure_and_recovery(self):
        c = self.c
        self.assertFalse(c.captureAllowed)
        c.live()
        c.liveInput("studio")
        self.assertFalse(c.liveOn)
        c.openSong(QUrl.fromLocalFile(str(listening_file(self.path))))
        c.placeSource(60, 2)
        c.setPlacement(1, 30)
        self.finish()
        # The scene plays from the dry passage with its own controls and level.
        frames, level, controls = c.output.select.call_args.args
        self.assertEqual(frames.shape, (6*RATE, 2))
        np.testing.assert_array_equal(frames, c.audio["dry"])
        self.assertEqual(controls, c.preset.scene_controls())
        c.output.configure.assert_called_with(c.preset.scene_controls())
        wet = c.audio["scene"]
        self.assertFalse(np.allclose(wet, frames))
        c.original()
        dry, dry_level = c.output.select.call_args.args
        np.testing.assert_array_equal(dry, frames)
        self.assertAlmostEqual(loudness(dry.T * dry_level, RATE), loudness(wet.T * level, RATE), places=2)
        c.match()
        self.assertEqual(c.output.select.call_args.args[1], c.plain["dry"])
        c.match()
        c.original()
        c.setSoftness(.9)
        packet = c.output.configure.call_args.args[0]
        self.assertEqual(unified_controls(packet), c.preset)
        self.assertEqual((c.preset.softness, c.preset.walls, c.placementAmount), (.9, (5.,), 1.))
        self.finish()
        self.assertFalse(np.allclose(wet, c.audio["scene"]))
        self.assertEqual(c.output.select.call_args.args[2], c.preset.scene_controls())
        c.setSoftness(1.)
        self.finish()
        np.testing.assert_array_equal(wet, c.audio["scene"])
        c.setFocus(0)
        self.finish()
        self.assertFalse(np.allclose(wet, c.audio["scene"]))
        c.setPassage(9, 3)
        self.finish()
        self.assertTrue(c.problem.endswith("sleight-render-failed"))
        self.assertFalse(c.canPlay)
        self.assertEqual(c.output.select.call_args.args[0].size, 0)
        c.dismiss()
        c.setPassage(0, 3)
        self.finish()
        self.assertEqual(c.audio["scene"].shape, (3*RATE, 2))
        self.assertTrue(c.canPlay)

    def test_changing_passage_during_comparison(self):
        c = self.c
        # A new passage starts from its beginning only once it is ready.
        c.output.cursor = 777
        c.openSong(QUrl.fromLocalFile(str(listening_file(self.path))))
        self.finish()
        c.output.cursor = 777
        c.setPassage(1, 3)
        # Comparing while it prepares plays on from the same place.
        c.original()
        c.match()
        self.assertEqual(c.output.cursor, 777)
        self.finish()
        self.assertEqual(c.output.cursor, 0)

    def test_reopen_and_bad_pin(self):
        c = self.c
        c.setPlayer("studio player")
        c.placeSource(-40, 1.27)
        c.setSoftness(.62)
        c.setWidthOrder(.31)
        c.pin(2)
        c.setWidthOrder(.8)
        c.recall(2)
        self.assertEqual(c.widthOrder, .31)
        before = c.preset.document()
        c.settings = self.settings()
        self.assertEqual(c.playerName, "studio player")
        c.setSoftness(0)
        c.placeSource(40, 6)
        c.recall(2)
        self.assertEqual(c.preset.document(), before)
        c.settings.setValue("pin/2", "{")
        c.recall(2)
        self.assertEqual(c.preset.document(), before)
        self.assertTrue(c.problem.endswith("sleight-pin-unreadable"))
        file = QUrl.fromLocalFile(str(self.path/"saved.json"))
        c.exportPreset(file)
        c.setFocus(.2)
        c.importPreset(file)
        self.assertEqual(c.preset.document(), before)

    def test_live_recalls_share_one_stream_and_one_recording(self):
        c = self.c
        c.recallEffect("open highs")
        c.pin(1)
        c.recallEffect("tighter bass")
        self.assertTrue(c.keep("night"))
        c.recallEffect("soft halo")
        file = QUrl.fromLocalFile(str(self.path/"room.json"))
        c.exportPreset(file)
        c.recallDefault()
        chain = LiveChain(c.preset)
        self.addCleanup(chain.recorder.close)
        queue = SimpleQueue()
        recorder = chain.recorder.controls(queue, self.path/"request.json")

        def send(data):
            command, = protocol.controls(io.BytesIO(data))
            recorder.put(command)
            return len(data)

        c.live_job = job = MagicMock()
        job.write.side_effect = send
        c.connected = True
        c.recordings = self.path
        c.record()
        name = c.take
        dry = np.random.default_rng(3).uniform(-.1, .1, (2, 1024)).astype("f4")
        chain.process(dry)
        c.bypass = True
        actions = [lambda: c.recall(1), lambda: c.recallNamed("night"), lambda: c.importPreset(file),
                   lambda: c.recallEffect("more room"), lambda: c.recallDefault()]
        for recall in actions:
            previous = chain.scene.controls
            recall()
            self.assertIs(c.live_job, job)
            job.closeWriteChannel.assert_not_called()
            self.assertTrue(c.liveOn and c.connected and not c.stopping)
            self.assertEqual(c.take, name)
            self.assertIsNone(c.job)
            command = pending_controls(queue)
            self.assertFalse(command["bypass"])
            self.assertEqual(command["match"], c.matched)
            chain.handle(command)
            wet = chain.process(dry)
            self.assertTrue(np.isfinite(wet).all() and np.any(wet))
            self.assertNotEqual(chain.scene.controls, previous)
            self.assertEqual(chain.scene.controls, c.preset.scene_controls())
        c.record()
        chain.recorder.close()
        c.take_timer.stop()
        with wave.open(str(self.path/(name+".wav"))) as audio:
            self.assertEqual(audio.getnframes(), (1+len(actions))*dry.shape[1])

    def test_explicit_stop_after_recall_rebuilds_file(self):
        c = self.c
        c.trial = False
        c.source = str(listening_file(self.path))
        c.live_job = MagicMock()
        c.live_temp = MagicMock()
        c.recallEffect("tighter bass")
        c.live_job.closeWriteChannel.assert_not_called()
        c.live()
        c.live_job.closeWriteChannel.assert_called_once()
        # Even a recall during shutdown must respect the explicit stop.
        c.recallEffect("wider mids")
        c.live_job.write.assert_called_once()
        c.live_finished(0, None)
        self.assertFalse(c.liveOn)
        self.finish()
        self.assertTrue(c.canPlay)

    def test_finish_current_fade_then_take_latest_only(self):
        a, b, c, d = [Preset(azimuth=n).scene_controls() for n in (0, 30, -30, 90)]
        first, second = Scene(RATE, a), Scene(RATE, a)
        signal = np.random.default_rng(3).uniform(-.2,.2,(2,512)).astype("f4")
        for scene in (first, second):
            scene.process(signal)
            scene.configure(b)
            scene.process(signal[:, :80])
        first.configure(c)
        first.configure(d)
        np.testing.assert_array_equal(first.process(signal), second.process(signal))
        self.assertEqual(first.controls, d)
        self.assertIsNone(first.queued)
