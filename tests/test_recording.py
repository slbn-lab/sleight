"""Drive the live stdin path and read the actual PCM back independently."""

import json
from pathlib import Path
from queue import SimpleQueue
from threading import Event
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import wave

import numpy as np

from sleight import protocol
from sleight.live_worker import LiveChain, pending_controls
from sleight.preset import Preset
from sleight.worker import BLOCK, RATE


class Takes(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.chain = LiveChain(Preset())
        self.addCleanup(self.chain.recorder.close)
        self.queue = SimpleQueue()
        self.controls = self.chain.recorder.controls(self.queue, self.root / "request.json")
        self.block = np.random.default_rng(7).uniform(-.1, .1, (2, BLOCK)).astype("f4")

    def start(self, index=1):
        self.name = f"sleight-20261215-112000-{index:08x}"
        self.path = self.root / (self.name + ".wav")
        self.receipt = self.root / (self.name + ".json")
        self.controls.put(protocol.command_from({"record": self.name, "folder": str(self.root)}))

    def finish(self, state="saved"):
        self.controls.put(protocol.command_from({"record": ""}))
        self.chain.recorder.take.writer.join(2)
        data = json.loads(self.receipt.read_text())
        self.assertEqual(data["state"], state)
        return data["frames"]

    def test_saved_mix_follows_live_edits_and_excludes_temporary_mono(self):
        reference = LiveChain(Preset())
        expected = []
        self.start()
        for bypass in (False, True, False):
            self.controls.put({"bypass": bypass, "match": True})
            self.controls.put({"mono": True})
            self.chain.handle(pending_controls(self.queue))
            reference.handle({"bypass": bypass, "match": True})
            heard = self.chain.process(self.block)
            self.assertAlmostEqual(heard[0, -1], heard[1, -1])
            expected.append(reference.process(self.block))
        self.assertEqual(self.finish(), 3 * BLOCK)
        with wave.open(str(self.path)) as wav:
            self.assertEqual(wav.getparams()[:4], (2, 3, RATE, 3 * BLOCK))
            raw = np.frombuffer(wav.readframes(3 * BLOCK), dtype="u1").reshape(-1, 3)
        pcm = raw.astype("i4") @ [1, 256, 65536]
        actual = ((pcm + 2**23) % 2**24 - 2**23).reshape(-1, 2).T
        np.testing.assert_array_equal(actual, np.rint(np.concatenate(expected, axis=1) * 2**23))

    def test_idle_stop_repeated_takes_and_shutdown(self):
        self.chain.process(self.block)
        self.assertFalse(list(self.root.iterdir()))
        self.start()
        self.finish("empty")
        self.assertFalse(self.path.exists())
        self.start(2)
        self.chain.process(self.block)
        self.assertEqual(self.finish(), BLOCK)
        self.chain.process(self.block)
        self.start(3)
        self.chain.process(self.block)
        self.chain.recorder.close()
        self.assertEqual(json.loads(self.receipt.read_text())["state"], "saved")
        for path in self.root.glob("*.wav"):
            with wave.open(str(path)) as wav:
                self.assertEqual(wav.getnframes(), BLOCK)
        self.assertEqual(len(list(self.root.glob("*.wav"))), 2)

    def test_no_overwrite_and_retry(self):
        self.start()
        self.chain.process(self.block)
        self.finish()
        original = self.path.read_bytes()
        with self.assertLogs("sleight.recording", level="ERROR"):
            self.start()
            self.finish("failed")
        self.assertEqual(self.path.read_bytes(), original)
        with patch("sleight.recording.MAX_FRAMES", BLOCK):
            self.start(2)
            self.chain.process(self.block)
            self.chain.process(self.block)
            self.assertEqual(self.finish("limit"), BLOCK)

    def test_a_slow_writer_stops_the_take_without_blocking_the_next_mix(self):
        entered, release = Event(), Event()
        from sleight.recording import pcm24

        def stalled(block):
            entered.set()
            release.wait(3)
            return pcm24(block)

        with patch("sleight.recording.pcm24", stalled):
            self.start()
            self.chain.process(self.block)
            self.assertTrue(entered.wait(1))
            take = self.chain.recorder.take
            try:
                for _ in range(take.blocks.maxsize + 1):
                    self.chain.recorder.push(self.block)
                self.assertTrue(take.overflow)
                self.assertEqual(self.chain.process(self.block).shape, (2, BLOCK))
            finally:
                release.set()
            self.assertEqual(self.finish("slow"), BLOCK * (1 + take.blocks.maxsize))

    def test_control_cannot_supply_a_filename_or_mix_an_edit_with_record(self):
        name = "sleight-20261215-112000-12345678"
        for bad in ({"record": "../escape", "folder": str(self.root)},
                    {"record": name, "folder": "relative"}, {"record": name},
                    {"record": False}, {"record": "", "mono": True}):
            self.assertIsNone(protocol.command_from(bad))
