"""The macOS tap worker with Core Audio replaced by fakes. No Mac has run these paths."""
import io
import json
import signal
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from dataclasses import dataclass
from collections import deque
from threading import Event
from queue import Empty, SimpleQueue
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from sleight import mac_tap, system_audio
from sleight.live_worker import LiveChain
from sleight.mac_tap import Bridge, Capture, Fifo, Resampler, release
from sleight.preset import Preset
from sleight.worker import BLOCK, RATE


@dataclass
class Format:
    sample_rate: float = 48000.0
    num_channels: int = 2
    bits_per_sample: int = 32
    is_float: bool = True


def buffer(frames, rate=48000.0, when=None):
    """A catap-shaped buffer: interleaved float32 bytes."""
    return SimpleNamespace(data=np.ascontiguousarray(frames.T, dtype="<f4").tobytes(),
                           frame_count=frames.shape[1], format=Format(rate, frames.shape[0]),
                           input_sample_time=when)


def tone(count, rate=48000.0, start=0):
    t = (np.arange(count) + start) / rate
    wave = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    return np.stack([wave, wave])


class Clock:
    def __init__(self, step=0.0):
        self.now = 0.0
        self.step = step

    def __call__(self):
        self.now += self.step
        return self.now


class Commands:
    """stdin as the bridge sees it. Closing waits until the delivered buffers are read."""

    def __init__(self):
        self.items = deque()
        self.delay = 0
        self.countdown = None

    def put(self, item):
        if item is None:
            self.countdown = self.delay
        else:
            self.items.append(item)

    def get_nowait(self):
        if self.items:
            return self.items.popleft()
        if self.countdown is not None:
            if self.countdown <= 0:
                return None
            self.countdown -= 1
        raise Empty


class Rig:
    """Records what the bridge opened, played and released, in order."""

    def __init__(self, batches, rate=48000.0, after=None):
        self.batches = list(batches)
        self.rate = rate
        self.after = after or (lambda rig: None)
        self.events = []
        self.played = []
        self.commands = Commands()
        self.moved = None
        self.session = SimpleNamespace(capture_failed=False, mute=lambda: self.events.append("muted"))
        self.catap_drops = 0

    @contextmanager
    def tap(self, on_buffer):
        self.events.append("tap")
        try:
            batch = self.batches.pop(0) if self.batches else []
            self.commands.delay = len(batch) + 1
            for item in batch:
                on_buffer(item)
            self.after(self)
            yield self.session
        finally:
            self.session.dropped_by_catap = self.catap_drops
            self.events.append("tap released")

    def output(self, rate):
        rig = self

        class Output:
            def __init__(self):
                self.rate = rate
                rig.events.append(f"output {round(rate)}")

            def __enter__(self):
                return self

            def __exit__(self, *details):
                # The real output refuses to close under a stuck writer.
                rig.events.append("output abandoned" if getattr(self, "abandoned", False) else "output closed")

            def write(self, frames):
                rig.played.append(frames)

        return Output()

    @contextmanager
    def watch(self, callback):
        self.moved = callback
        yield

    def bridge(self, chain=None, **options):
        chain = chain or LiveChain(Preset())
        options.setdefault("clock", Clock())
        # The fake delivers a whole batch at once; real taps arrive in time.
        options.setdefault("capture_depth", 10000)
        options.setdefault("playback_depth", 10000)
        return Bridge(chain, self.commands, self.tap, self.output, self.watch,
                      device_rate=lambda: self.rate, **options)


def stop(rig):
    rig.commands.put(None)


def lines(text):
    return [line for line in text.splitlines() if not line.startswith(("wave ", "timing ", "report "))]


def reports(text):
    return [json.loads(line.split(" ", 1)[1]) for line in text.splitlines() if line.startswith("report ")]


def codes(text):
    return [(r["problem"] or {}).get("code") for r in reports(text)]


class Startup(unittest.TestCase):
    def test_an_unnamed_failure_still_reports_where_it_happened(self):
        with patch.object(mac_tap, "mac_version", return_value=(15, 0)), \
                patch.object(mac_tap.importlib.util, "find_spec", return_value=object()), \
                patch.object(mac_tap, "native_library", lambda: None), \
                patch.object(mac_tap, "hold_live_lock", lambda: None), \
                patch("pathlib.Path.read_text", return_value="{not json"), \
                self.assertLogs("sleight.mac_tap", "ERROR"):
            text = io.StringIO()
            with redirect_stdout(text), self.assertRaises(SystemExit):
                mac_tap.run("request.json")
        last = reports(text.getvalue())[-1]
        self.assertEqual(last["problem"]["code"], "sleight-live-mac-unexpected")
        # No tap was made, so the message says the sound was left alone.
        self.assertEqual(last["problem"]["state"], mac_tap.ALONE)
        self.assertRegex(last["error"], r"^JSONDecodeError at mac_tap\.py:\d+$")

    def test_named_failures_end_the_worker_with_a_final_report(self):
        cases = {"sleight-live-mac-version": ((14, 1), object()), "sleight-live-mac-library": ((15, 0), None)}
        for code, (version, spec) in cases.items():
            with self.subTest(code), patch.object(mac_tap, "mac_version", return_value=version), \
                    patch.object(mac_tap.importlib.util, "find_spec", return_value=spec):
                text = io.StringIO()
                with redirect_stdout(text), self.assertRaises(SystemExit) as raised:
                    mac_tap.run("request.json")
                self.assertEqual(raised.exception.code, 1)
                problem = reports(text.getvalue())[-1]["problem"]
                self.assertEqual(problem["code"], code)
                self.assertTrue(problem["final"])
                self.assertEqual(problem["state"], mac_tap.ALONE)


class Availability(unittest.TestCase):
    def test_only_macos_14_2_with_the_tap_library(self):
        found = object()
        cases = [("linux", "", found, False), ("darwin", "14.1", found, False), ("darwin", "13.6.4", found, False),
                 ("darwin", "", found, False), ("darwin", "14.2", None, False), ("darwin", "14.2", found, True),
                 ("darwin", "15.3.1", found, True)]
        for platform, version, spec, expected in cases:
            with self.subTest(platform=platform, version=version), \
                    patch.object(mac_tap.sys, "platform", platform), \
                    patch.object(mac_tap.platform, "mac_ver", return_value=(version, ("", "", ""), "")), \
                    patch.object(mac_tap.importlib.util, "find_spec", return_value=spec) as find:
                self.assertIs(mac_tap.available(), expected)
                # Nothing is imported or opened to answer.
                if platform != "darwin" or not version.startswith(("14.2", "15")):
                    find.assert_not_called()

    def test_system_backend_names_the_module_for_this_platform(self):
        with patch.object(system_audio.sys, "platform", "linux"):
            self.assertEqual(system_audio.system_backend(), "")
        with patch.object(system_audio.sys, "platform", "darwin"), patch("sleight.mac_tap.available", return_value=True):
            self.assertEqual(system_audio.system_backend(), "sleight.mac_tap")
        with patch.object(system_audio.sys, "platform", "darwin"), patch("sleight.mac_tap.available", return_value=False):
            self.assertEqual(system_audio.system_backend(), "")
        # A Windows module that is missing on this branch still answers.
        with patch.object(system_audio.sys, "platform", "win32"), \
                patch.object(system_audio.importlib, "import_module", side_effect=ImportError):
            self.assertEqual(system_audio.system_backend(), "")


class Pieces(unittest.TestCase):
    def test_capture_takes_stereo_from_mono_and_wider_taps_and_counts_gaps(self):
        capture = Capture()
        capture.on_buffer(buffer(tone(480)[:1], when=0))
        capture.on_buffer(buffer(np.ones((4, 480), np.float32), when=480))
        capture.on_buffer(buffer(tone(480), when=2000))
        rates, frames = zip(*(capture.queue.get_nowait() for _ in range(3)))
        self.assertEqual(rates, (48000.0,) * 3)
        self.assertEqual([f.shape for f in frames], [(2, 480)] * 3)
        np.testing.assert_array_equal(frames[0][0], frames[0][1])
        self.assertEqual(capture.gaps, 1)
        integer = buffer(tone(16))
        integer.format = Format(bits_per_sample=16, is_float=False)
        capture.on_buffer(integer)
        problem = capture.queue.get_nowait()
        self.assertEqual(problem.code, "sleight-live-mac-format")
        self.assertIn("16-bit integer", problem.cause)

    def test_fifo_hands_out_exact_blocks_in_order(self):
        fifo = Fifo()
        data = np.arange(2 * 1300, dtype=np.float32).reshape(2, 1300)
        for part in np.array_split(data, 7, axis=1):
            fifo.push(part)
        blocks = [fifo.take(BLOCK), fifo.take(BLOCK)]
        self.assertIsNone(fifo.take(BLOCK))
        np.testing.assert_array_equal(np.concatenate(blocks, axis=1), data[:, :2 * BLOCK])

    def test_resampling_keeps_duration_and_pitch(self):
        inward = Resampler(48000, RATE)
        source = tone(48000)
        out = np.concatenate([inward.process(part) for part in np.array_split(source, 50, axis=1)], axis=1)
        self.assertAlmostEqual(out.shape[1], RATE, delta=200)
        spectrum = np.abs(np.fft.rfft(out[0, 2000:2000 + RATE // 2]))
        self.assertAlmostEqual(np.argmax(spectrum) * RATE / (RATE // 2), 440, delta=3)
        same = Resampler(RATE, RATE, factory=MagicMock())
        frames = tone(10)
        self.assertIs(same.process(frames), frames)

    def test_release_retries_until_core_audio_lets_go(self):
        session = MagicMock()
        type(session).needs_cleanup = property(lambda s: s.close.call_count < 2)
        release(session)
        self.assertEqual(session.close.call_count, 2)
        stubborn = MagicMock(needs_cleanup=True)
        stubborn.close.side_effect = OSError("AudioHardwareDestroyProcessTap failed with status 560947818")
        with self.assertRaises(mac_tap.Problem) as raised:
            release(stubborn)
        self.assertEqual(raised.exception.code, "sleight-live-mac-release")
        self.assertIn("560947818 ('!obj')", raised.exception.cause)
        self.assertEqual(stubborn.close.call_count, 3)

    def test_system_tap_mutes_while_read_and_leaves_sleight_out(self):
        catap = MagicMock()
        catap.UnsupportedTapFormatError = type("UnsupportedTapFormatError", (ValueError,), {})
        processes = {101: "worker", 100: "app"}
        catap.find_process_by_pid.side_effect = processes.get
        catap.record_system_audio.return_value.needs_cleanup = False
        with patch.dict("sys.modules", catap=catap):
            with mac_tap.system_tap("callback", (101, 100)) as tap:
                session = tap.session
                session.start.assert_called_once_with()
                session.close.assert_not_called()
                # Unmuted until the first sound proves permission.
                tap.mute()
                session.set_mute_behavior.assert_called_once_with(catap.TapMuteBehavior.MUTED_WHEN_TAPPED)
            session.close.assert_called_once_with()
            catap.record_system_audio.assert_called_once_with(
                exclude=["worker", "app"], mute=catap.TapMuteBehavior.UNMUTED, on_buffer="callback")
            # Unknown to Core Audio, the worker's own output would be tapped and muted.
            catap.record_system_audio.reset_mock()
            with self.assertRaises(mac_tap.Problem) as raised, mac_tap.system_tap("callback", (999, 100)):
                pass
            self.assertEqual(raised.exception.code, "sleight-live-mac-self")
            catap.record_system_audio.assert_not_called()
            # A refused tap names Core Audio's status, here kAudioDevicePermissionsError.
            session = catap.record_system_audio.return_value
            session.start.side_effect = OSError("AudioHardwareCreateProcessTap failed with status 560492391")
            session.close.reset_mock()
            with self.assertRaises(mac_tap.Problem) as raised, mac_tap.system_tap("callback", (101,)):
                pass
            self.assertEqual(raised.exception.code, "sleight-live-mac-tap")
            self.assertIn("status 560492391 ('!hog')", raised.exception.cause)
            self.assertEqual(raised.exception.state, mac_tap.ALONE)
            session.close.assert_called()
            # A start that fails with cleanup pending is released and says so.
            pending = [True, True, False]
            type(session).needs_cleanup = property(lambda _: pending.pop(0) if pending else False)
            session.start.side_effect = catap.UnsupportedTapFormatError("non-interleaved")
            session.close.reset_mock()
            with self.assertRaises(mac_tap.Problem) as raised, mac_tap.system_tap("callback", (101,)):
                pass
            self.assertEqual(raised.exception.code, "sleight-live-mac-format")
            self.assertEqual(raised.exception.state, mac_tap.RELEASED)
            self.assertEqual(session.close.call_count, 2)
            del type(session).needs_cleanup
        with patch.dict("sys.modules", catap=None):
            with self.assertRaises(mac_tap.Problem) as raised, mac_tap.system_tap("callback", (101,)):
                pass
            self.assertEqual(raised.exception.code, "sleight-live-mac-library")

    def test_report_keeps_device_kinds_and_never_names(self):
        for name, kind in (("Sam AirPods Pro", "AirPods"), ("MacBook Pro Speakers", "speakers"),
                           ("External Headphones", "headphones"), ("LG HDR 4K", "other output"),
                           ("Jo's Living Room", "other output"), ("", "")):
            self.assertEqual(mac_tap.device_kind(name), kind)
        self.assertEqual(mac_tap.device_label("Sam’s AirPods Pro"), "AirPods Pro")
        self.assertEqual(mac_tap.device_label("Jo's MacBook Pro Speakers"), "MacBook Pro Speakers")
        self.assertEqual(mac_tap.device_label("External Headphones"), "External Headphones")
        self.assertEqual(mac_tap.status_of(OSError("no code")), "")
        error = OSError("x")
        error.status = -50
        self.assertEqual(mac_tap.status_of(error), "-50")

    def test_default_output_never_closes_under_a_stuck_writer(self):
        stream = MagicMock(sample_rate=48000.0)
        audio = MagicMock(return_value=stream, default_output_device_name="Sam's AirPods Pro")
        with patch("pedalboard.io.AudioStream", audio):
            output = mac_tap.DefaultOutput(48000.0)
            output.abandoned = True
            output.__exit__(None, None, None)
            stream.__exit__.assert_not_called()
            hung = Event()
            stream.__exit__.side_effect = lambda *details: hung.wait()
            output = mac_tap.DefaultOutput(48000.0)
            with patch.object(mac_tap, "STALL", 0.1), self.assertRaises(mac_tap.Problem) as raised:
                output.__exit__(None, None, None)
            hung.set()
        self.assertTrue(raised.exception.abandoned)
        self.assertIn("AirPods Pro", raised.exception.cause)
        self.assertNotIn("Sam", raised.exception.cause)

    def test_an_abandoned_stream_ends_the_worker_at_once(self):
        with patch.object(mac_tap, "mac_version", return_value=(15, 0)), \
                patch.object(mac_tap.importlib.util, "find_spec", return_value=object()), \
                patch.object(mac_tap, "native_library", lambda: None), \
                patch.object(mac_tap, "hold_live_lock", lambda: None), \
                patch("pathlib.Path.read_text", return_value=json.dumps(
                    {"preset": Preset().document()})), \
                patch.object(mac_tap, "commands", lambda queue: None), patch.object(mac_tap.signal, "signal"), \
                patch.object(mac_tap.Bridge, "run", side_effect=mac_tap.gone_quiet("", abandoned=True)), \
                patch.object(mac_tap.os, "_exit", side_effect=SystemExit("hard")) as hard:
            text = io.StringIO()
            with redirect_stdout(text), self.assertRaises(SystemExit):
                mac_tap.run("request.json")
        hard.assert_called_once_with(1)
        self.assertTrue(reports(text.getvalue())[-1]["problem"]["final"])

    def test_player_paces_writes_and_stops_with_a_full_queue(self):
        now = [0.0]
        pauses = []
        written = []
        device = SimpleNamespace(rate=RATE, write=lambda frames: written.append(frames.shape[1]))

        def pause(seconds):
            pauses.append(seconds)
            now[0] += seconds

        player = mac_tap.Player(device, depth=8, clock=lambda: now[0], pause=pause)
        for _ in range(9):
            player.write(np.zeros((2, BLOCK), np.float32))
        # The queue is full: a queued stop sentinel would have been dropped.
        self.assertEqual(player.dropped, 1)
        with player:
            pass
        self.assertEqual(len(written), 8)
        self.assertFalse(player.thread.is_alive())
        # Writing never ran more than LEAD ahead of the device's clock.
        self.assertTrue(pauses)
        self.assertLessEqual(BLOCK * 7 / RATE - now[0], mac_tap.LEAD + 1e-9)

    def test_only_one_sleight_is_live_at_a_time(self):
        with tempfile.TemporaryDirectory() as folder:
            first = mac_tap.hold_live_lock(folder)
            with self.assertRaises(mac_tap.Problem) as raised:
                mac_tap.hold_live_lock(folder)
            self.assertEqual(raised.exception.code, "sleight-live-mac-busy")
            first.close()
            mac_tap.hold_live_lock(folder).close()

    def test_native_library_failure_is_named(self):
        with patch.dict("sys.modules", {"catap._native_coreaudio": None}):
            with self.assertRaises(mac_tap.Problem) as raised:
                mac_tap.native_library()
        self.assertEqual(raised.exception.code, "sleight-live-mac-library")

    def test_signals_unwind_instead_of_killing(self):
        with self.assertRaises(SystemExit) as raised:
            mac_tap.leave(signal.SIGTERM, None)
        self.assertEqual(raised.exception.code, 128 + signal.SIGTERM)


class Loop(unittest.TestCase):
    def run_bridge(self, rig, **options):
        text = io.StringIO()
        try:
            # Fakes play instantly; pacing to the device clock would only slow the test.
            with redirect_stdout(text), patch.object(mac_tap, "sleep", lambda seconds: None):
                self.bridge = rig.bridge(**options)
                self.bridge.run()
        finally:
            self.output = text.getvalue()
        return lines(self.output)

    def test_music_is_resampled_processed_and_played_at_the_device_rate(self):
        source = tone(48000)
        batch = [buffer(part, when=i * 480) for i, part in enumerate(np.array_split(source, 100, axis=1))]
        rig = Rig([batch], after=stop)
        said = self.run_bridge(rig)
        self.assertEqual(said[:4], ["ready", "waiting", "attached", "rate 48000"])
        last = reports(self.output)[-1]
        self.assertEqual({k: last[k] for k in ("output rate", "tap rate", "sound heard", "dropouts", "problem")},
                         {"output rate": 48000, "tap rate": 48000, "sound heard": True, "dropouts": 0, "problem": None})
        # Output opens before the tap; the originals are muted at the first sound.
        self.assertEqual(rig.events, ["output 48000", "tap", "muted", "tap released", "output closed"])
        played = np.concatenate(rig.played[1:], axis=1)
        self.assertEqual(played.dtype, np.float32)
        # A second of music, less what the two resamplers hold back.
        self.assertGreater(played.shape[1], 46000)
        self.assertLessEqual(played.shape[1], 48000)
        self.assertGreater(np.abs(played).max(), 0.01)
        self.assertTrue(np.isfinite(played).all())

    def test_a_device_already_at_44_1_khz_needs_no_resampling(self):
        rig = Rig([[buffer(tone(BLOCK * 4, RATE), RATE)]], rate=RATE, after=stop)
        self.run_bridge(rig)
        self.assertEqual(sum(f.shape[1] for f in rig.played[1:]), BLOCK * 4)

    def test_silence_ends_live_unmuted_with_the_permission_sheet(self):
        quiet = [buffer(np.zeros((2, 480), np.float32)) for _ in range(30)]
        rig = Rig([quiet])
        with self.assertRaises(mac_tap.Problem) as raised:
            self.run_bridge(rig, clock=Clock(step=0.01), silent_after=0.1)
        self.assertEqual(raised.exception.code, "sleight-live-mac-permission")
        self.assertEqual(raised.exception.action, "live")
        # The originals were never muted and nothing was played over them.
        self.assertNotIn("muted", rig.events)
        self.assertEqual(rig.events[-2:], ["tap released", "output closed"])
        # Only the opening block of silence that gives sleight its Core Audio identity.
        self.assertEqual(len(rig.played), 1)
        self.assertFalse(np.any(rig.played[0]))

    def test_zeros_before_the_first_sound_play_nothing_and_then_mute(self):
        quiet = [buffer(np.zeros((2, 480), np.float32), RATE) for _ in range(5)]
        rig = Rig([quiet + [buffer(tone(BLOCK * 2, RATE), RATE)]], rate=RATE, after=stop)
        said = self.run_bridge(rig)
        self.assertEqual(rig.events[:3], [f"output {RATE}", "tap", "muted"])
        # Only sound from the muting buffer on reaches the output.
        self.assertEqual(sum(f.shape[1] for f in rig.played[1:]), BLOCK * 2)
        self.assertIn("attached", said)

    def test_a_refused_mute_ends_live_as_a_permission_problem(self):
        rig = Rig([[buffer(tone(480))]])

        def refuse():
            raise mac_tap.refused_mute(PermissionError("set_tap_description failed with status 560492391"))

        rig.session.mute = refuse
        with self.assertRaises(mac_tap.Problem) as raised:
            self.run_bridge(rig)
        self.assertEqual(raised.exception.code, "sleight-live-mac-permission")
        self.assertIn("'!hog'", raised.exception.cause)
        self.assertEqual(rig.events[-2:], ["tap released", "output closed"])

    def test_a_tap_that_stops_sending_ends_live(self):
        rig = Rig([[buffer(tone(480)) for _ in range(3)]])
        with self.assertRaises(mac_tap.Problem) as raised:
            self.run_bridge(rig, clock=Clock(step=0.1))
        self.assertEqual(raised.exception.code, "sleight-live-mac-lost")
        self.assertEqual(rig.events[-2:], ["tap released", "output closed"])
        # A tap that never sends at all gets longer, for the permission prompt.
        rig = Rig([[]])
        with self.assertRaises(mac_tap.Problem) as raised:
            self.run_bridge(rig, clock=Clock(step=0.5), silent_after=100)
        self.assertEqual(raised.exception.code, "sleight-live-mac-no-audio")
        self.assertIn("heartbeat", self.output.splitlines())

    def test_quiet_music_is_not_mistaken_for_permission(self):
        rig = Rig([[buffer(tone(480) * 1e-6) for _ in range(20)]], after=stop)
        said = self.run_bridge(rig, clock=Clock(step=0.001), silent_after=0.01)
        self.assertNotIn("sleight-live-mac-permission", codes(self.output))
        self.assertIn("attached", said)

    def test_a_backlog_is_dropped_and_counted_instead_of_kept(self):
        rig = Rig([[buffer(tone(480), when=i * 480) for i in range(40)]], after=stop)
        self.run_bridge(rig, capture_depth=8)
        self.assertGreater(reports(self.output)[-1]["dropouts"], 0)

    def test_an_output_that_stops_taking_audio_releases_the_tap(self):
        stuck = Event()
        rig = Rig([[buffer(tone(480)) for _ in range(30)]])
        make = rig.output

        def output(rate):
            device = make(rate)
            calls = []

            def write(frames):
                calls.append(frames)
                if len(calls) > 1:
                    stuck.wait()

            device.write = write
            return device

        rig.output = output
        with patch.object(mac_tap, "STALL", 0.5):
            with self.assertRaises(mac_tap.Problem) as raised:
                self.run_bridge(rig, playback_depth=2)
        stuck.set()
        self.assertEqual(raised.exception.code, "sleight-live-mac-stalled")
        # The tap goes first; the stream under the stuck write is left open.
        self.assertTrue(raised.exception.abandoned)
        self.assertEqual(rig.events[-2:], ["tap released", "output abandoned"])

    def test_a_write_that_never_returns_is_caught_after_capture_stops(self):
        stuck = Event()
        # Two buffers, then nothing: the playback queue never fills.
        rig = Rig([[buffer(tone(BLOCK * 2, RATE), RATE)]], rate=RATE)
        make = rig.output

        def output(rate):
            device = make(rate)
            writes = []
            device.write = lambda frames: (writes.append(frames), len(writes) > 1 and stuck.wait())
            return device

        rig.output = output
        with patch.object(mac_tap, "STALL", 0.3), self.assertRaises(mac_tap.Problem) as raised:
            self.run_bridge(rig)
        stuck.set()
        self.assertEqual(raised.exception.code, "sleight-live-mac-stalled")
        self.assertEqual(rig.events[-2:], ["tap released", "output abandoned"])

    def test_buffers_catap_dropped_reach_the_report(self):
        rig = Rig([[buffer(tone(480))]], after=stop)
        rig.catap_drops = 5
        self.run_bridge(rig)
        self.assertEqual(reports(self.output)[-1]["dropouts"], 5)
        error = RuntimeError("Dropped 3 audio buffer(s) (1440 frame(s)) because the background worker fell behind.")
        error.add_note("Dropped 2 native audio buffer(s) (960 frame(s)) before they reached the worker.")
        error.add_note("Dropped 2 native audio buffer(s) (960 frame(s)) before they reached the worker.")
        self.assertEqual(mac_tap.dropped_in(error), 5)
        session = MagicMock(needs_cleanup=False)
        session.close.side_effect = error
        release(session)
        self.assertEqual(session.dropped_by_catap, 5)

    def test_controls_reach_the_chain(self):
        chain = MagicMock(wraps=LiveChain(Preset()))

        def commands(rig):
            rig.commands.put({"bypass": True, "target": "ignored"})
            rig.commands.put({"match": True})
            rig.commands.put(None)

        rig = Rig([[buffer(tone(BLOCK * 2, RATE), RATE)]], rate=RATE, after=commands)
        self.run_bridge(rig, chain=chain)
        chain.handle.assert_called_once_with({"bypass": True, "match": True})
        # The edit shows as an applied update in the timing line.
        self.assertEqual(self.bridge.timing.edits, 1)

    def test_every_exit_releases_the_tap(self):
        def fail_output(rig):
            rig.session.capture_failed = True

        exits = {
            "stdin closed": (dict(after=stop), {}, None),
            "parent gone": (dict(), {"parent_alive": lambda: False}, None),
            "capture failed": (dict(after=fail_output), {}, mac_tap.Problem),
            "bad buffer": (dict(), {}, mac_tap.Problem),
            "signal": (dict(), {"parent_alive": MagicMock(side_effect=SystemExit(143))}, SystemExit),
        }
        for name, (setup, options, error) in exits.items():
            with self.subTest(name):
                batch = [buffer(tone(480))]
                if name == "bad buffer":
                    bad = buffer(tone(16))
                    bad.format = Format(is_float=False)
                    batch = [bad]
                rig = Rig([batch], **setup)
                if error:
                    with self.assertRaises(error):
                        self.run_bridge(rig, **options)
                else:
                    self.run_bridge(rig, **options)
                self.assertEqual(rig.events[-2:], ["tap released", "output closed"])

    def test_a_new_default_output_rebuilds_tap_and_output(self):
        def move(rig):
            if rig.batches:
                rig.moved()
            else:
                rig.commands.put(None)

        rig = Rig([[buffer(tone(480))], [buffer(tone(480))]], after=move)
        said = self.run_bridge(rig)
        self.assertIn("rebuilt", said)
        self.assertEqual(reports(self.output)[-1]["output rebuilds"], 1)
        # The first output moves before any sound, so only the second tap mutes.
        self.assertEqual(rig.events, ["output 48000", "tap", "tap released", "output closed",
                                      "output 48000", "tap", "muted", "tap released", "output closed"])

    def test_request_runs_with_core_audio_replaced(self):
        request = {"preset": Preset().document(), "player": "tauon", "input": None}
        rig = Rig([[buffer(tone(480))]], after=stop)
        excluded = []

        def tap(on_buffer, exclude):
            excluded.extend(exclude)
            return rig.tap(on_buffer)

        with patch.object(mac_tap, "system_tap", tap), patch.object(mac_tap, "DefaultOutput", rig.output), \
                patch.object(mac_tap, "watch_default_output", rig.watch), \
                patch.object(mac_tap, "default_output_rate", lambda: 48000.0), \
                patch.object(mac_tap, "commands", lambda queue: None), patch.object(mac_tap, "SimpleQueue", side_effect=[rig.commands, SimpleQueue()]), \
                patch.object(mac_tap.signal, "signal") as handlers, \
                patch.object(mac_tap, "mac_version", return_value=(15, 3, 1)), \
                patch.object(mac_tap.importlib.util, "find_spec", return_value=object()), \
                patch.object(mac_tap, "native_library", lambda: None), \
                patch.object(mac_tap, "hold_live_lock", lambda: None), \
                patch("pathlib.Path.read_text", return_value=json.dumps(request)), \
                redirect_stdout(io.StringIO()):
            mac_tap.run("request.json")
        self.assertEqual({call.args[0] for call in handlers.call_args_list},
                         {signal.SIGTERM, signal.SIGHUP, signal.SIGINT})
        self.assertEqual(rig.events[-2:], ["tap released", "output closed"])
        # This worker comes first, then the app that plays files.
        self.assertEqual(excluded, [mac_tap.os.getpid(), mac_tap.os.getppid()])


if __name__ == "__main__":
    unittest.main()
