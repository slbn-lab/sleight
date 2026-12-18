import io
import unittest
from queue import SimpleQueue
from unittest.mock import patch

from sleight.live_worker import LiveTiming, pending_controls, playback_events


class LiveTimingTests(unittest.TestCase):
    def test_drag_keeps_final_snapshot_and_output_swap(self):
        queue = SimpleQueue()
        for value in range(80):
            queue.put({"scene": [value]})
            if value == 20:
                queue.put({"target": "headphones"})
        self.assertEqual(pending_controls(queue), {"scene": [79], "target": "headphones"})

    def test_pacat_timing_updates_do_not_count_as_underruns(self):
        queue = SimpleQueue()
        playback_events(io.BytesIO(b"Time: 0.001\rStream underrun.\x1b[K\nStream started.\x1b[K\n"), queue)
        self.assertEqual(queue.qsize(), 1)

    @patch("builtins.print")
    @patch("sleight.live_worker.monotonic", side_effect=[1, 2, 3])
    def test_processing_time_and_audio_starvation_are_independent(self, clock, output):
        timing = LiveTiming()
        timing.record(0.9, True, 0)
        output.assert_called_with("timing", 1, 1, "adjusting", 0, flush=True)
        timing.record(1.999, False, 1)
        output.assert_called_with("timing", 1, 1, "adjusting", 1, flush=True)
        timing.record(2.9, False, 1)
        output.assert_called_with("timing", 1, 2, "steady", 1, flush=True)
