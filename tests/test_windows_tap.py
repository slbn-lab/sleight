"""The Windows route with every Core Audio part replaced by a fake world.

Nothing here has run against WASAPI. These cases hold the bookkeeping: what is
turned down, what is put back after every kind of ending, the gate and the
guard, the meters, the start-up check, new apps, a new output, the sign-in
restore and the report the app reads.
"""

import json
import tempfile
import time as clock_time
import unittest
from pathlib import Path
from queue import Empty
from unittest.mock import patch

import numpy as np

from sleight import windows_restore, windows_tap as tap
from sleight.windows_tap import (AudioError, Journal, Resampler, Tap, Watcher, candidates, keep_watch, problem,
                                 recover, restore, roots, run)


class Clock:
    def __init__(self):
        self.now = 100.

    def __call__(self):
        return self.now


class Session:
    def __init__(self, pid, name, volume=1., system=False, muted=False, key=None, world=None, amp=None):
        self.pid = pid
        self.name = name
        self.key = key or f"app|{name}.exe"
        self.instance = f"{self.key}|{pid}|{id(self)}"
        self.system = system
        self.muted = muted
        self.state = 1
        self.level = volume
        self.history = []
        self.refuse = False
        self.world = world
        self.amp = amp
        self.watched = False

    def loudness(self):
        return self.world.amplitude if self.amp is None else self.amp

    def volume(self):
        return self.level

    def set_volume(self, value):
        if self.world is not None and self.world.on_set is not None:
            self.world.on_set(self, value)
        if self.refuse:
            raise AudioError(-2004287480, "SetMasterVolume")
        self.history.append(value)
        self.level = value
        if self.watched and self.world.events_on:
            self.world.queue.append(("volume", self.instance, value, self.muted, True))

    def peak(self):
        if not self.world.meters:
            return None
        if self.muted:
            return 0.
        return self.loudness() * (self.level if self.world.meter_after_volume else 1.)


class Capture:
    """Process loopback in the model the method rests on: after session volume."""

    def __init__(self, world, pid, rate):
        self.world, self.pid, self.rate = world, pid, rate
        self.last = world.clock()
        self.phase = 0
        self.closed = False

    def read(self):
        if self.world.read_error.get(self.pid):
            raise AudioError(self.world.read_error[self.pid], "GetBuffer")
        count = int((self.world.clock() - self.last) * self.rate)
        self.last += count / self.rate
        if self.pid in self.world.no_packets:
            return np.zeros((0, 2), dtype=np.float32)
        t = (self.phase + np.arange(count)) / self.rate
        self.phase += count
        tone = np.sin(2 * np.pi * 1000 * t)
        sessions = [s for s in self.world.all_sessions() if s.pid in self.world.tree(self.pid) and not s.muted]
        if self.pid in self.world.deaf:
            factor = 0.
        elif self.world.model == "before volume":
            factor = sum(s.loudness() for s in sessions)
        elif self.world.model == "silent when low":
            factor = 0. if any(s.level < .5 for s in sessions) else sum(s.loudness() for s in sessions)
        else:
            factor = sum(s.loudness() * s.level for s in sessions)
        data = np.stack([tone, tone], axis=1) * factor
        return data.astype(np.float32)

    def close(self):
        self.closed = True


class Output:
    def __init__(self, world, device):
        self.world, self.device = world, device
        self.rate = world.rates.get(device, 48000)
        self.started = world.clock()
        self.written = 0
        self.underruns = 0
        self.frames = []
        self.times = []
        self.closed = False

    def space(self):
        consumed = (self.world.clock() - self.started) * self.rate
        padding = max(0., self.written - consumed)
        return max(0, int(self.rate * .03 - padding))

    def write(self, frames):
        self.written += frames.shape[0]
        self.frames.append(frames.copy())
        self.times.append(self.world.clock())

    def close(self):
        self.closed = True

    def heard(self, after=None, before=None):
        chosen = [f for f, t in zip(self.frames, self.times)
                  if (after is None or t >= after) and (before is None or t < before)]
        return np.concatenate(chosen) if chosen else np.zeros((0, 2))


class World:
    """The platform the tap is given: sessions, capture, output, meters, events and clock."""

    def __init__(self, build=26100):
        self.clock = Clock()
        self.build = build
        self.own = {10, 11}
        self.devices = {"speakers": "Speakers (Realtek Audio)", "headphones": "Sam's Headphones"}
        self.rates = {"speakers": 48000, "headphones": 44100}
        self.default = "speakers"
        self.by_device = {"speakers": [], "headphones": []}
        self.process_parents = {10: 11, 11: 1}
        self.process_names = {}
        self.amplitude = .2
        self.model = "after volume"
        self.meters = True
        self.meter_after_volume = True
        self.events_on = False
        self.queue = []
        self.deaf = set()
        self.no_packets = set()
        self.refuse_capture = {}
        self.read_error = {}
        self.captures = {}
        self.outputs = []
        self.on_set = None

    def add(self, pid, name, device="speakers", parent=1, **options):
        session = Session(pid, name, world=self, **options)
        self.by_device[device].append(session)
        self.process_parents[pid] = parent
        self.process_names[pid] = name
        if self.events_on:
            self.queue.append(("created",))
        return session

    def remove(self, session):
        for sessions in self.by_device.values():
            if session in sessions:
                sessions.remove(session)

    def all_sessions(self):
        return [s for sessions in self.by_device.values() for s in sessions]

    def tree(self, root):
        return {pid for pid in self.process_parents if pid == root or root in tap.ancestors(pid, self.process_parents)}

    def someone_sets(self, session, value):
        session.level = value
        if session.watched and self.events_on:
            self.queue.append(("volume", session.instance, value, session.muted, False))

    # The platform contract
    def default_device(self):
        return self.default, self.devices[self.default]

    def sessions(self, device):
        return self.all_sessions() if device is None else list(self.by_device[device])

    def foreign(self, device):
        return {s.pid for d, sessions in self.by_device.items() if d != device for s in sessions
                if s.state == 1 and not s.muted and s.level > 0}

    def parents(self):
        return dict(self.process_parents)

    def names(self):
        return dict(self.process_names)

    def capture(self, pid, rate):
        if pid in self.refuse_capture:
            raise AudioError(self.refuse_capture[pid], "process loopback activation")
        self.captures[pid] = Capture(self, pid, rate)
        return self.captures[pid]

    def output(self, device):
        self.outputs.append(Output(self, device))
        return self.outputs[-1]

    def sleep(self, seconds):
        self.clock.now += seconds

    def on_stop(self, stop, done):
        self.stop, self.done = stop, done

    def events(self):
        found, self.queue = self.queue, []
        return found

    def watch_sessions(self, device):
        pass

    def watch(self, session):
        session.watched = True

    def unwatch(self, session):
        session.watched = False


class Until:
    """stdin for the tap: commands at given times, closed at the end."""

    def __init__(self, clock, end, commands=(), events=()):
        self.clock, self.end = clock, end
        self.commands = sorted(commands, key=lambda c: c[0])
        self.events = sorted(events, key=lambda e: e[0])

    def get_nowait(self):
        while self.events and self.clock() >= self.events[0][0]:
            self.events.pop(0)[1]()
        if self.clock() >= self.end:
            return None
        if self.commands and self.clock() >= self.commands[0][0]:
            return self.commands.pop(0)[1]
        raise Empty


class Passing:
    """A chain that only applies the shared ceiling, so levels can be read through."""

    def __init__(self):
        from sleight.level import Ceiling
        self.ceiling = Ceiling(44100)

    def ready(self):
        print("ready", flush=True)

    def handle(self, command):
        pass

    def process(self, dry):
        return dry * self.ceiling.envelope(np.abs(dry).max(axis=0)).astype("f4")


def rms_db(data):
    return 20 * np.log10(np.sqrt(np.mean(np.square(data, dtype=np.float64))) + 1e-30)


class Lines:
    def __init__(self):
        self.lines = []

    def __call__(self, *parts):
        self.lines.append(" ".join(str(p) for p in parts))

    def reports(self):
        return [json.loads(l.split(" ", 1)[1]) for l in self.lines if l.startswith("report ")]

    def problems(self):
        found = []
        for report in self.reports():
            code = (report.get("problem") or {}).get("code")
            if code and (not found or found[-1]["code"] != code):
                found.append(report["problem"])
        return found

    def last(self):
        return self.reports()[-1]


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="sleight-windows.")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "live-volumes.json"
        self.request = self.folder / "request.json"
        self.request.write_text(json.dumps({"preset": {}, "player": "", "input": None}))
        printing = patch("builtins.print")
        self.printed = printing.start()
        self.addCleanup(printing.stop)

    def go(self, world, seconds, chain=None, commands=(), events=()):
        lines = Lines()
        # The chain and its meters print. Read them in the same order.
        self.printed.side_effect = lambda *parts, **_: lines(*parts)
        code = run(self.request, platform=world, journal=Journal(self.path), chain=chain or Passing(),
                   output=lines, queue=Until(world.clock, world.clock() + seconds, commands, events))
        return code, lines


class Restoring(Base):
    def test_stdin_closing_restores_every_volume_and_clears_the_journal(self):
        world = World()
        player = world.add(20, "spotify", volume=.6)
        browser = world.add(30, "chrome", volume=1.)
        code, lines = self.go(world, 3)
        self.assertEqual(code, 0)
        self.assertAlmostEqual(player.level, .6, places=6)
        self.assertAlmostEqual(browser.level, 1., places=6)
        self.assertAlmostEqual(min(player.history), .6 * 1e-4, places=9)
        self.assertAlmostEqual(min(browser.history), 1e-4, places=9)
        self.assertFalse(self.path.exists())
        self.assertIsNone(lines.last()["problem"])
        self.assertTrue(world.outputs[0].closed)
        self.assertTrue(all(c.closed for c in world.captures.values()))

    def test_journal_holds_each_change_before_it_is_made(self):
        world = World()
        world.add(20, "spotify", volume=.5)
        seen = []

        def look(session, value):
            entries = json.loads(self.path.read_text())["entries"] if self.path.exists() else {}
            seen.append(entries.get(session.instance, {}).get("prior"))
        world.on_set = look
        self.go(world, 2)
        self.assertTrue(seen)
        self.assertTrue(all(prior == .5 for prior in seen), seen)

    def test_a_crash_at_any_point_of_the_ramp_is_undone_at_the_next_start(self):
        for crash_after in (0, 1, 7, 11, "playing"):
            world = World()
            player = world.add(20, "spotify", volume=.8)
            count = [0]

            def crash(session, value, limit=crash_after):
                if value < session.level and limit != "playing":
                    count[0] += 1
                    if count[0] > limit:
                        raise SystemExit("killed")
            world.on_set = crash

            class Dies(Passing):
                def process(self, dry, limit=crash_after):
                    if limit == "playing" and world.clock() > 102:
                        raise SystemExit("killed")
                    return super().process(dry)
            tap_ = Tap(world, Dies(), Journal(self.path), clock=world.clock, output=Lines())
            with self.assertRaises(SystemExit):
                tap_.run(Until(world.clock, world.clock() + 3))
            # The process is gone. Nothing restored it; the journal survives.
            world.on_set = None
            self.assertTrue(self.path.exists(), crash_after)
            found = recover(platform=world, journal=Journal(self.path))
            self.assertAlmostEqual(player.level, .8, places=6)
            self.assertEqual(found["code"], "sleight-live-windows-recovered")
            self.assertIn("I set spotify back", found["cause"])
            self.assertFalse(self.path.exists())

    def test_the_worker_restores_a_previous_crash_before_it_turns_anything_down(self):
        world = World()
        player = world.add(20, "spotify", volume=1e-4 * .7)
        journal = Journal(self.path)
        journal.hold(player, .7, .7e-4, ramping=False)
        code, lines = self.go(world, 1)
        first = lines.reports()[0]
        self.assertEqual(first["problem"]["code"], "sleight-live-windows-recovered")
        self.assertLess(lines.lines.index(next(l for l in lines.lines if l.startswith("report"))),
                        lines.lines.index("ready"))
        self.assertAlmostEqual(player.level, .7, places=6)
        self.assertEqual(code, 0)

    def test_an_error_mid_run_stops_and_says_volumes_went_back_only_when_they_did(self):
        world = World()
        player = world.add(20, "spotify")
        world.add(30, "chrome")
        code, lines = self.go(world, 3, events=[(102, lambda: world.read_error.update({20: -2004287484, 30: -1}))])
        self.assertEqual(code, 1)
        found = lines.last()["problem"]
        self.assertEqual((found["code"], found["final"]), ("sleight-live-windows-capture", True))
        self.assertIn("0x88890004", found["cause"])
        self.assertEqual(found["state"], "I stopped live and set every app's volume back.")
        self.assertAlmostEqual(player.level, 1.)

        world = World()
        stubborn = world.add(20, "spotify")
        code, lines = self.go(world, 3, events=[(102, lambda: (setattr(stubborn, "refuse", True),
                                                               world.read_error.update({20: -1})))])
        found = lines.last()["problem"]
        self.assertIn("spotify is still turned down", found["state"])
        self.assertIn("Volume mixer", found["cause"])
        self.assertTrue(self.path.exists())

    def test_an_unexpected_exception_still_restores(self):
        world = World()
        player = world.add(20, "spotify")

        class Broken(Passing):
            def process(self, dry):
                if world.clock() > 102:
                    raise ValueError("Invalid live output")
                return super().process(dry)
        with self.assertLogs("sleight.windows_tap", "ERROR"):
            code, lines = self.go(world, 3, chain=Broken())
        self.assertEqual((code, lines.last()["problem"]["code"]), (1, "sleight-live-windows-unexpected"))
        self.assertAlmostEqual(player.level, 1.)

    def test_a_volume_that_will_not_go_back_is_named_on_a_clean_stop(self):
        world = World()
        player = world.add(20, "spotify")
        code, lines = self.go(world, 2, events=[(101.9, lambda: setattr(player, "refuse", True))])
        self.assertEqual(code, 1)
        self.assertEqual(lines.last()["problem"]["code"], "sleight-live-windows-restore")

    def test_an_app_closed_while_turned_down_comes_back_whenever_it_reopens(self):
        world = World()
        player = world.add(20, "spotify", volume=.9)

        def closes():
            # An expired session may refuse the change. Windows then keeps the
            # quiet volume for the app's next launch.
            world.remove(player)
            player.refuse = True
        self.go(world, 2.5, events=[(102, closes)])
        self.assertLess(player.level, 1e-3)
        found = recover(platform=world, journal=Journal(self.path))
        self.assertIn("spotify is closed now", found["cause"])
        self.assertIn("Volume mixer", found["cause"])
        # Entries never expire: a year later it is still put back.
        entries = json.loads(self.path.read_text())["entries"]
        for entry in entries.values():
            entry["time"] -= 365 * 24 * 3600
        self.path.write_text(json.dumps({"entries": entries}))
        again = world.add(21, "spotify", volume=player.level)
        found = recover(platform=world, journal=Journal(self.path))
        self.assertIn("I set spotify back", found["cause"])
        self.assertAlmostEqual(again.level, .9, places=6)

    def test_journal_rules(self):
        world = World()
        moved = world.add(20, "spotify", volume=.3)
        held = world.add(30, "chrome", volume=1e-4)
        journal = Journal(self.path)
        journal.hold(moved, 1., 1e-4, ramping=False)
        journal.hold(held, 1., 1e-4, ramping=False)
        result = restore(journal, world.sessions(None), now=0)
        # Someone raised spotify since: theirs. Chrome still held what sleight set.
        self.assertEqual(moved.level, .3)
        self.assertEqual(held.level, 1.)
        self.assertEqual((result.restored, result.untouched, result.left), (["chrome"], ["spotify"], []))
        self.assertFalse(self.path.exists())
        journal.hold(moved, .4, .4e-4, ramping=False)
        second = Session(40, "spotify", volume=.4e-4, key=moved.key)
        self.assertEqual(journal.prior_for(second), .4)

    def test_a_volume_set_to_zero_just_before_stop_stays_at_zero(self):
        world = World()
        player = world.add(20, "spotify")
        code, lines = self.go(world, 2.6, events=[(102.55, lambda: setattr(player, "level", 0.))])
        self.assertEqual(player.level, 0.)

    def test_a_damaged_journal_keeps_what_it_can_and_sets_the_rest_to_full(self):
        world = World()
        kept = world.add(20, "spotify", volume=.5e-4)
        lost = world.add(30, "chrome", volume=1e-4)
        loud = world.add(40, "vlc", volume=.8)
        good = json.dumps({"session": kept.key, "name": "spotify", "pid": 20, "prior": .5, "set": .5e-4,
                           "ramping": False, "time": 1})
        self.path.write_text('{"entries": {"' + kept.instance + '": ' + good + ', "x": {"session": "chr')
        journal = Journal(self.path)
        self.assertTrue(journal.damaged)
        self.assertIn(kept.instance, journal.entries)
        self.assertTrue(list(self.folder.glob("live-volumes.json.damaged-*")))
        found = recover(platform=world, journal=journal)
        self.assertAlmostEqual(kept.level, .5)
        self.assertEqual(lost.level, 1.)
        self.assertEqual(loud.level, .8)
        self.assertIn("damaged", found["cause"])
        self.assertIn("chrome", found["cause"])

    def test_a_second_sleight_never_takes_the_live_entries_for_a_crash(self):
        world = World()
        player = world.add(20, "spotify", volume=.5)
        live = Journal(self.path)
        self.assertTrue(live.claim())
        live.hold(player, .5, .5e-4, ramping=False)
        player.level = .5e-4
        self.assertIsNone(recover(platform=world, journal=Journal(self.path)))
        self.assertEqual(player.level, .5e-4)
        with patch.object(tap.Journal, "claim", lambda self, wait=0., pause=None: False):
            code, lines = self.go(world, 1)
        self.assertEqual((code, lines.last()["problem"]["code"]), (1, "sleight-live-windows-busy"))
        self.assertEqual(player.history, [])
        live.let_go()
        self.assertEqual(recover(platform=world, journal=Journal(self.path))["code"], "sleight-live-windows-recovered")
        self.assertAlmostEqual(player.level, .5)

    def test_a_crash_halfway_back_up_is_still_put_back(self):
        world = World()
        player = world.add(20, "spotify", volume=.8)
        tap_ = Tap(world, Passing(), Journal(self.path), clock=world.clock, output=Lines())
        tap_.run(Until(world.clock, world.clock() + 2))
        ups = [0]

        def dies(session, value):
            if value > session.level:
                ups[0] += 1
                if ups[0] == 4:
                    raise SystemExit("killed")
        world.on_set = dies
        with self.assertRaises(SystemExit):
            tap_.close()
        world.on_set = None
        self.assertTrue(.8e-4 < player.level < .8)
        self.assertEqual(recover(platform=world, journal=Journal(self.path))["code"], "sleight-live-windows-recovered")
        self.assertAlmostEqual(player.level, .8, places=6)

    def test_a_closed_pipe_does_not_stop_the_clean_up(self):
        world = World()
        player = world.add(20, "spotify")
        state = {"closed": False}

        def output(*parts):
            if state["closed"]:
                raise BrokenPipeError(32, "Broken pipe")
        # Only the worker's own output meets the closed pipe; a traceback written to a log does not.
        self.printed.side_effect = lambda *parts, file=None, **_: output(*parts) if file is None else None
        queue = Until(world.clock, world.clock() + 3, events=[(102, lambda: state.update(closed=True))])
        with self.assertLogs("sleight.windows_tap", "ERROR") as logged:
            code = run(self.request, platform=world, journal=Journal(self.path), chain=Passing(),
                       output=output, queue=queue)
        self.assertIn("Live worker stopped on an unexpected error", logged.output[0])
        self.assertEqual(code, 1)
        self.assertAlmostEqual(player.level, 1.)
        self.assertFalse(self.path.exists())

    def test_console_close_stops_the_loop_which_puts_volumes_back(self):
        world = World()
        player = world.add(20, "spotify")
        code, lines = self.go(world, 30, events=[(102.5, lambda: world.stop())])
        self.assertTrue(world.done.is_set())
        self.assertLess(world.clock(), 104)
        self.assertAlmostEqual(player.level, 1.)

    def test_a_refused_ramp_write_never_becomes_the_remembered_volume(self):
        world = World()
        player = world.add(20, "spotify", volume=.6)
        writes = [0]

        def last_refused(session, value):
            if value < 1e-4 * .6 * 1.0001:
                writes[0] += 1
                if writes[0] <= 3:
                    raise AudioError(-1, "SetMasterVolume")
        world.on_set = last_refused
        self.go(world, 3)
        self.assertAlmostEqual(player.level, .6, places=6)
        self.assertGreater(writes[0], 3)

    def test_a_tree_given_back_mid_ramp_is_not_turned_down_again_in_that_pass(self):
        world = World()
        parent = world.add(20, "game", volume=.8)
        child = world.add(21, "game helper", parent=20, volume=.7)

        def refused(session, value):
            if session is parent and value < .8:
                raise AudioError(-1, "SetMasterVolume")
        world.on_set = refused
        self.go(world, 3)
        self.assertAlmostEqual(parent.level, .8, places=6)
        self.assertAlmostEqual(child.level, .7, places=6)

    def test_an_output_switch_forgets_captures_the_old_watcher_was_opening(self):
        from unittest.mock import MagicMock
        from sleight.windows_tap import Tap
        tap = Tap.__new__(Tap)
        tap.release_all, tap.watcher, tap.open_device, tap.set_status = MagicMock(), MagicMock(), MagicMock(), MagicMock()
        tap.output, tap.device_changes, tap.checked, tap.probe, tap.snapshot = None, 0, True, None, None
        tap.pending = {20, 31}
        tap.rebind()
        # The new watcher may open them again.
        self.assertEqual(tap.pending, set())
        tap.watcher.stop.assert_called_once_with()


class SignIn(Base):
    def test_sign_in_restore_waits_for_closed_apps_and_then_ends(self):
        world = World()
        running = world.add(20, "spotify", volume=.5e-4)
        journal = Journal(self.path)
        journal.hold(running, .5, .5e-4, ramping=False)
        closed = Session(30, "vlc", volume=1e-4, world=world)
        journal.hold(closed, 1., 1e-4, ramping=False)
        clock = Clock()

        def pause(seconds):
            clock.now += seconds
            if clock.now > 160 and closed not in world.all_sessions():
                world.by_device["speakers"].append(closed)
        said = windows_restore.sign_in(platform=world, path=self.path, clock=clock, pause=pause)
        self.assertAlmostEqual(running.level, .5)
        self.assertAlmostEqual(closed.level, 1.)
        self.assertFalse(self.path.exists())
        self.assertLess(clock.now, 170)
        self.assertIn("vlc is closed now", said[0]["cause"])

    def test_sign_in_restore_gives_up_after_an_hour_and_keeps_the_entry(self):
        world = World()
        journal = Journal(self.path)
        journal.hold(Session(30, "vlc", volume=1e-4, world=world), 1., 1e-4, ramping=False)
        clock = Clock()
        windows_restore.sign_in(platform=world, path=self.path, clock=clock,
                                pause=lambda s: setattr(clock, "now", clock.now + s))
        self.assertGreaterEqual(clock.now, 100 + windows_restore.PATIENCE)
        self.assertTrue(self.path.exists())

    def test_sign_in_restore_leaves_a_live_session_alone(self):
        world = World()
        player = world.add(20, "spotify", volume=.5e-4)
        live = Journal(self.path)
        live.claim()
        live.hold(player, .5, .5e-4, ramping=False)
        clock = Clock()
        windows_restore.sign_in(platform=world, path=self.path, clock=clock, patience=10,
                                pause=lambda s: setattr(clock, "now", clock.now + s))
        self.assertEqual(player.level, .5e-4)
        live.let_go()

    def test_start_menu_entry_says_what_it_did(self):
        heading, text = windows_restore.summary(self.path, None)
        self.assertIn("I changed nothing", text)
        world = World()
        player = world.add(20, "spotify", volume=1e-4)
        Journal(self.path).hold(player, 1., 1e-4, ramping=False)
        found = recover(platform=world, journal=Journal(self.path))
        heading, text = windows_restore.summary(self.path, found)
        self.assertEqual(heading, "Things half done")
        self.assertIn("I set spotify back", text)

    def test_quiet_restore_names_what_stays_down_inside_a_scratch_root(self):
        scratch = self.folder / "LocalAppData"
        world = World()
        running = world.add(20, "spotify", volume=1e-4)
        with patch.dict("os.environ", {"LOCALAPPDATA": str(scratch)}):
            journal = Journal(tap.journal_path())
            self.assertTrue(str(journal.path).startswith(str(scratch)))
            journal.hold(running, 1., 1e-4, ramping=False)
            journal.hold(Session(30, "vlc", volume=1e-4, world=world), 1., 1e-4, ramping=False)
            printed = []
            with patch("sleight.windows_tap.Wasapi", return_value=world), \
                    patch("builtins.print", side_effect=lambda *parts, **_: printed.append(" ".join(map(str, parts)))):
                self.assertEqual(windows_restore.main(["--quiet"]), 0)
        self.assertEqual(running.level, 1.)
        self.assertEqual(printed, ["vlc"])

    def test_an_open_sleight_sets_an_app_back_the_moment_it_reopens(self):
        world = World()
        journal = Journal(self.path)
        closed = Session(30, "vlc", volume=1e-4, world=world)
        journal.hold(closed, .9, .9e-4, ramping=False)
        told = []
        stopped = keep_watch(told.append, every=.01, platform=world, journal_file=self.path)
        self.addCleanup(stopped.set)
        clock_time.sleep(.05)
        self.assertEqual(told, [])
        world.by_device["speakers"].append(closed)
        for _ in range(300):
            if told:
                break
            clock_time.sleep(.01)
        stopped.set()
        self.assertAlmostEqual(closed.level, .9, places=6)
        self.assertEqual(len(told), 1)
        self.assertIn("I set vlc back", told[0]["cause"])


class Live(Base):
    def test_gain_brings_the_capture_back_and_the_ceiling_still_holds(self):
        world = World()
        world.add(20, "spotify")
        self.go(world, 3)
        heard = world.outputs[0].heard(after=102.5)
        self.assertAlmostEqual(rms_db(heard), 20 * np.log10(.2 / np.sqrt(2)), delta=.5)
        from sleight.live_worker import LiveChain
        from sleight.preset import Preset
        world = World()
        world.amplitude = 1.
        world.add(20, "spotify")
        world.add(30, "chrome")
        self.go(world, 3, chain=LiveChain(Preset()))
        self.assertLessEqual(np.abs(world.outputs[0].heard()).max(), 10 ** (-1 / 20) + 1e-6)

    def test_a_volume_someone_moves_shuts_the_stream_until_it_is_down_again(self):
        for events in (False, True):
            world = World()
            world.events_on = events
            player = world.add(20, "spotify", volume=1.)
            self.go(world, 4, events=[(102.5, lambda: world.someone_sets(player, .5))])
            heard = world.outputs[0].heard()
            # Never above the tone itself, let alone 80 dB above it.
            self.assertLessEqual(np.abs(heard).max(), .2 * 1.01, events)
            self.assertAlmostEqual(player.level, .5, places=6)
            self.assertGreater(np.abs(world.outputs[0].heard(after=103.5)).max(), .05, events)

    def test_a_second_quiet_session_is_never_raised_before_it_is_turned_down(self):
        world = World()
        world.add(20, "player", amp=0.)
        music = world.add(30, "spotify")
        quiet = []
        # The check passes on music, which then closes; the player opens a second, quiet session.
        self.go(world, 4, events=[(102.3, lambda: world.remove(music)),
                                  (102.5, lambda: quiet.append(world.add(20, "player", amp=1e-5)))])
        # 1e-5 raised 80 dB would be 0.1. Turned down first, it plays at 1e-5.
        self.assertLess(np.abs(world.outputs[0].heard(after=102.45)).max(), 1e-4)
        self.assertLess(min(quiet[0].history), 1e-3)

    def test_a_packet_too_loud_for_a_turned_down_app_holds_the_stream_shut(self):
        world = World()
        player = world.add(20, "spotify")
        code, lines = self.go(world, 4, events=[
            (102.5, lambda: setattr(player, "level", 1.)),
            (102.52, lambda: setattr(player, "level", 1e-4))])
        self.assertLessEqual(np.abs(world.outputs[0].heard()).max(), .2 * 1.01)
        self.assertGreater(max(r["tripped packets"] for r in lines.reports()), 0)

    def test_a_later_app_whose_capture_ignores_its_volume_gets_its_sound_back(self):
        world = World()
        world.add(20, "spotify")
        late = []

        def arrives():
            late.append(world.add(30, "game", volume=.8))

        def loud_capture():
            capture = world.captures.get(30)
            if capture is not None and not getattr(capture, "loud", False):
                capture.loud = True
                plain = capture.read
                capture.read = lambda: plain() / max(late[0].level, 1e-9) * .8 if late[0].level < .5 else plain()
        code, lines = self.go(world, 6, events=[(102.5, arrives), (103.2, loud_capture)])
        self.assertAlmostEqual(late[0].level, .8, places=6)
        self.assertIn("sleight-live-windows-given-back", [p["code"] for p in lines.problems()])
        self.assertLessEqual(np.abs(world.outputs[0].heard()).max(), .2 * 1.01 + .2 * .8)

    def test_which_sessions_are_borrowed(self):
        world = World()
        own = world.add(10, "python")
        grandparent = world.add(1, "explorer", parent=0)
        system = world.add(0, "system sounds", system=True)
        muted = world.add(40, "discord", muted=True)
        elsewhere = world.add(50, "teams", device="headphones")
        world.add(50, "teams")
        world.add(20, "spotify")
        child = world.add(21, "spotify-helper", parent=20)
        game = world.add(60, "game")
        world.add(61, "voice", device="headphones", parent=60)
        parents = world.parents()
        own_line = {10, 11, *tap.ancestors(10, parents)}
        taken = candidates(world.sessions("speakers"), own_line, world.foreign("speakers"))
        self.assertEqual({s.pid for s in taken}, {20, 21, 60})
        self.assertEqual(roots({20, 21}, parents), {20})
        self.go(world, 2.5)
        self.assertEqual(set(world.captures), {20})
        self.assertLess(min(child.history), 1e-3)
        for session in (own, grandparent, system, muted, elsewhere, game):
            self.assertEqual(session.history, [], session.name)

    def test_new_apps_join_and_closed_apps_leave(self):
        world = World()
        world.add(20, "spotify")
        late = []
        code, lines = self.go(world, 4, events=[
            (102, lambda: late.append(world.add(30, "chrome", volume=.5))),
            (103, lambda: world.remove(late[0]))])
        self.assertIn(30, world.captures)
        self.assertTrue(world.captures[30].closed)
        self.assertLess(min(late[0].history), 1e-3)
        self.assertIn(2, [r["apps captured"] for r in lines.reports()])
        self.assertEqual(lines.last()["apps captured"], 1)

    def test_a_new_default_output_moves_everything_and_counts_the_change(self):
        world = World()
        speakers = world.add(20, "spotify")
        headset = world.add(30, "chrome", device="headphones")
        code, lines = self.go(world, 4.5, events=[(102.5, lambda: setattr(world, "default", "headphones"))])
        self.assertEqual([o.device for o in world.outputs], ["speakers", "headphones"])
        self.assertTrue(world.outputs[0].closed)
        self.assertAlmostEqual(speakers.level, 1.)
        self.assertLess(min(headset.history), 1e-3)
        self.assertAlmostEqual(headset.level, 1.)
        last = lines.last()
        # A kind of output, never the device's name.
        self.assertEqual((last["output"], last["output rate"], last["output changes"]), ("headphones", 44100, 1))
        self.assertNotIn("Sam", json.dumps(lines.reports()))

    def test_a_parent_refused_leaves_the_child_captured(self):
        world = World()
        child = world.add(21, "helper", parent=20)
        world.process_parents[20] = 1
        seen = {}

        def look():
            seen.update(level=child.level, closed=world.captures[21].closed, heard=world.outputs[-1].heard(after=103.4))
        self.go(world, 4, events=[(102.5, lambda: (world.refuse_capture.update({20: -1}), world.add(20, "game"))),
                                  (103.8, look)])
        self.assertFalse(seen["closed"])
        self.assertLess(seen["level"], 1e-3)
        self.assertGreater(np.abs(seen["heard"]).max(), .05)
        self.assertAlmostEqual(child.level, 1.)

    def test_a_parent_taking_over_keeps_the_child_playing_without_doubling(self):
        world = World()
        world.add(21, "helper", parent=20)
        world.process_parents[20] = 1
        self.go(world, 5, events=[(102.5, lambda: world.add(20, "game", amp=0.))])
        self.assertTrue(world.captures[21].closed)
        self.assertIn(20, world.captures)
        output = world.outputs[-1]
        heard = output.heard(after=102.5)
        self.assertLessEqual(np.abs(heard).max(), .2 * 1.01)
        blocks = [np.abs(f).max() for f, t in zip(output.frames, output.times) if t > 102.5]
        gaps = max(len(run) for run in "".join("0" if b < .01 else "1" for b in blocks).split("1"))
        self.assertLessEqual(gaps, 4)

    # Meters

    def test_a_call_app_whose_capture_is_silent_is_never_turned_down(self):
        world = World()
        teams = world.add(20, "ms-teams")
        music = world.add(30, "spotify")
        world.deaf.add(20)
        code, lines = self.go(world, 3)
        self.assertEqual(teams.history, [])
        self.assertLess(min(music.history), 1e-3)
        self.assertIn("sleight-live-windows-given-back", [p["code"] for p in lines.problems()])
        self.assertEqual(lines.last()["apps given back"], 1)

    def test_a_call_that_starts_later_gets_its_sound_back_within_half_a_second(self):
        world = World()
        teams = world.add(20, "ms-teams")
        moments = {}

        def call_starts():
            world.deaf.add(20)

        def look():
            moments["level"] = teams.level
        self.go(world, 5, events=[(102.5, call_starts), (103.2, look)])
        self.assertLess(min(teams.history), 1e-3)
        self.assertAlmostEqual(moments["level"], 1.)
        # Left alone for the rest of the session: turned down once only.
        downs = sum(1 for a, b in zip([1.] + teams.history, teams.history) if a >= 1e-3 > b)
        self.assertEqual(downs, 1)

    def test_an_idle_app_stays_captured_and_resumes_processed(self):
        world = World()
        player = world.add(20, "spotify")

        def pause():
            player.amp = 0.
            world.no_packets.add(20)

        def resume():
            player.amp = .2
            world.no_packets.discard(20)
        code, lines = self.go(world, 7, events=[(102.5, pause), (105.5, resume)])
        self.assertEqual(lines.last()["stalled captures"], 0)
        self.assertFalse(world.captures[20].closed and world.clock() < 107)
        heard = world.outputs[0].heard(after=105.7)
        self.assertGreater(np.abs(heard).max(), .05)
        self.assertLess(player.history[-21] if len(player.history) > 20 else 1e-4, 1e-3)

    def test_without_a_meter_a_capture_that_stops_gives_its_app_back(self):
        world = World()
        world.meters = False
        player = world.add(20, "spotify", volume=.7)
        code, lines = self.go(world, 5, events=[(102.5, lambda: world.no_packets.add(20))])
        self.assertGreater(lines.last()["stalled captures"], 0)
        self.assertAlmostEqual(player.history[-1], .7)

    # The start-up check

    def test_start_up_check_measures_the_volume_ratio(self):
        world = World()
        world.add(20, "spotify")
        code, lines = self.go(world, 3)
        self.assertEqual(lines.last()["volume ratio"], "-80.0 dB (expected -80.0)")
        self.assertEqual(code, 0)

    def test_a_capture_that_ignores_the_volume_stops_cleanly(self):
        world = World()
        player = world.add(20, "spotify", volume=.6)
        world.model = "before volume"
        code, lines = self.go(world, 4)
        found = lines.last()["problem"]
        self.assertEqual((code, found["code"], found["action"]), (1, "sleight-live-windows-level-full", "live input"))
        self.assertAlmostEqual(player.level, .6)
        self.assertLess(np.abs(world.outputs[0].heard()).max(), 1e-6)

    def test_a_capture_that_vanishes_with_the_volume_stops_cleanly(self):
        world = World()
        player = world.add(20, "spotify")
        world.model = "silent when low"
        code, lines = self.go(world, 4)
        self.assertEqual(lines.last()["problem"]["code"], "sleight-live-windows-level-silent")
        self.assertAlmostEqual(player.level, 1.)

    def test_nothing_is_turned_down_until_a_playing_app_is_measured(self):
        world = World()
        world.amplitude = 0.
        quiet = world.add(20, "paused")
        before = []
        code, lines = self.go(world, 5, events=[(102.9, lambda: before.extend(quiet.history)),
                                                (103, lambda: (setattr(world, "amplitude", .2),
                                                               world.add(30, "chrome")))])
        self.assertEqual(before, [])
        self.assertTrue(quiet.history)
        self.assertEqual(lines.last()["volume ratio"], "-80.0 dB (expected -80.0)")

    def test_an_idle_first_capture_does_not_hold_the_check(self):
        world = World()
        idle = world.add(20, "paused", amp=0.)
        world.no_packets.add(20)
        player = world.add(30, "spotify")
        world.model = "before volume"
        code, lines = self.go(world, 4)
        self.assertEqual(lines.last()["problem"]["code"], "sleight-live-windows-level-full")
        self.assertIn("spotify", lines.last()["problem"]["cause"])
        self.assertAlmostEqual(player.level, 1.)
        self.assertEqual(idle.history, [])

    # Refusals

    def test_activation_refused_names_the_build_or_the_hresult(self):
        world = World(build=19045)
        player = world.add(20, "spotify")
        world.refuse_capture[20] = -2147024809
        code, lines = self.go(world, 2)
        found = lines.last()["problem"]
        self.assertEqual(found["code"], "sleight-live-windows-build")
        self.assertEqual(player.history, [])
        self.assertIn("19045", found["cause"])
        self.assertIn("0x80070057", found["cause"])
        world = World(build=26100)
        world.add(20, "spotify")
        world.refuse_capture[20] = -2147024809
        code, lines = self.go(world, 2)
        found = lines.last()["problem"]
        self.assertEqual(found["code"], "sleight-live-windows-activate")
        self.assertIn("spotify", found["cause"])

    def test_one_app_refusing_later_leaves_the_rest_playing(self):
        world = World()
        world.add(20, "spotify")
        code, lines = self.go(world, 3, events=[(102, lambda: (world.refuse_capture.update({30: -1}),
                                                               world.add(30, "protected", volume=.5)))])
        protected = next(s for s in world.all_sessions() if s.pid == 30)
        self.assertEqual(protected.history, [])
        self.assertEqual(code, 0)
        # The refusal has its own line; it is never paired with another problem's code.
        self.assertEqual((lines.last()["refused captures"] > 0, lines.last()["last refusal"]), (True, "0xFFFFFFFF"))

    def test_output_that_will_not_open(self):
        world = World()
        world.add(20, "spotify")
        world.output = lambda device: (_ for _ in ()).throw(AudioError(-2004287478, "Initialize output"))
        code, lines = self.go(world, 1)
        found = lines.last()["problem"]
        self.assertEqual(found["code"], "sleight-live-windows-output")
        self.assertIn("0x8889000A", found["cause"])
        self.assertIn("Speakers (Realtek Audio)", found["cause"])

    # Lines for the app

    def test_protocol_lines(self):
        world = World()
        world.devices["speakers"] = "Sam's AirPods Pro"
        code, lines = self.go(world, 8, events=[(106, lambda: world.add(20, "spotify"))],
                              commands=[(100.5, {"scene": [1]})])
        order = [l.split(" ")[0] for l in lines.lines]
        self.assertLess(order.index("ready"), order.index("waiting"))
        self.assertLess(order.index("waiting"), order.index("attached"))
        beats = [i for i, word in enumerate(order) if word == "heartbeat"]
        self.assertGreater(len(beats), 8 / tap.HEARTBEAT * .8)
        codes = [(r["problem"] or {}).get("code") for r in lines.reports()]
        quiet = codes.index("sleight-live-windows-quiet")
        self.assertIn(None, codes[quiet:])
        report = lines.last()
        self.assertEqual(report["output"], "AirPods")
        self.assertNotIn("Sam", json.dumps(lines.reports()))
        for key in ("system", "output", "output rate", "sound heard", "apps captured", "volume ratio", "dropouts",
                    "slow blocks", "output underruns", "tripped packets", "output changes", "recorder open"):
            self.assertIn(key, report)
        self.assertNotIn("spotify", json.dumps(report))
        self.assertTrue(any(l.startswith("timing ") for l in lines.lines))
        self.assertTrue(any(l.startswith("wave ") for l in lines.lines))

    def test_a_recorder_is_noted(self):
        world = World()
        world.add(20, "spotify")
        world.process_names[70] = "obs64"
        code, lines = self.go(world, 2)
        self.assertTrue(lines.last()["recorder open"])

    def test_every_code_has_a_message(self):
        for code, detail in [("sleight-live-windows-build", {"build": 19045, "hresult": "0x1"}),
                             ("sleight-live-windows-activate", {"app": "a", "hresult": "0x1"}),
                             ("sleight-live-windows-capture", {"app": "a", "hresult": "0x1", "left": ["a", "b"]}),
                             ("sleight-live-windows-output", {"device": "Speakers", "hresult": "0x1"}),
                             ("sleight-live-windows-level-full", {"app": "a", "ratio": -2.0}),
                             ("sleight-live-windows-level-silent", {"app": "a"}),
                             ("sleight-live-windows-busy", {}),
                             ("sleight-live-windows-restore", {"left": ["a"]}),
                             ("sleight-live-windows-unexpected", {}),
                             ("sleight-live-windows-quiet", {"device": "Speakers"}),
                             ("sleight-live-windows-given-back", {"app": "ms-teams"}),
                             ("sleight-live-windows-recovered", {"restored": ["a"], "waiting": ["b"]})]:
            found = problem(code, **detail).document()
            self.assertTrue(found["heading"].startswith("Things"), code)
            self.assertTrue(found["state"] and found["cause"], code)
            self.assertTrue(code.startswith("sleight-live"))
            if detail.get("left") or detail.get("waiting"):
                self.assertIn("Volume mixer", found["cause"])
        self.assertIn("a and b are still turned down", problem("sleight-live-windows-capture", left=["a", "b"]).state)

    def test_the_scan_thread_hands_results_to_the_loop(self):
        world = World()
        world.add(20, "spotify")
        watcher = Watcher(world, "speakers", True, world.clock)
        self.addCleanup(watcher.stop)
        watcher.request(20, 48000)
        found = []
        for _ in range(200):
            found.extend(watcher.poll(0))
            if {r[0] for r in found} >= {"snapshot", "capture"}:
                break
            clock_time.sleep(.01)
        self.assertEqual({r[0] for r in found}, {"snapshot", "capture"})


class ResamplerTests(unittest.TestCase):
    def test_blocks_join_without_seams_and_keep_pitch_and_level(self):
        rate, n = 44100, 44100
        tone = np.sin(2 * np.pi * 1000 * np.arange(n) / rate)
        stereo = np.stack([tone, tone])
        whole = Resampler(rate, 48000).process(stereo)
        pieces = Resampler(rate, 48000)
        joined = np.concatenate([pieces.process(stereo[:, i:i + 512]) for i in range(0, n, 512)], axis=1)
        self.assertLessEqual(abs(joined.shape[1] - 48000), 40)
        self.assertLess(np.max(np.abs(joined[:, :whole.shape[1]] - whole[:, :joined.shape[1]])), 1e-5)
        spectrum = np.abs(np.fft.rfft(joined[0, 1000:1000 + 48000 // 2]))
        self.assertAlmostEqual(np.argmax(spectrum) * 48000 / (48000 // 2), 1000, delta=4)
        self.assertAlmostEqual(np.sqrt(np.mean(joined[0, 1000:-1000] ** 2)), np.sqrt(.5), delta=.01)
        back = Resampler(48000, 44100).process(joined)
        self.assertAlmostEqual(np.sqrt(np.mean(back[0, 1000:-1000] ** 2)), np.sqrt(.5), delta=.01)


class PlatformTests(unittest.TestCase):
    def test_only_windows_offers_the_route(self):
        from sleight.system_audio import system_backend
        self.assertFalse(tap.available())
        with patch("sys.platform", "win32"):
            with patch("sys.getwindowsversion", create=True) as version:
                version.return_value.build = 22631
                self.assertTrue(tap.available())
                self.assertEqual(system_backend(), "sleight.windows_tap")
                version.return_value.build = 19000
                self.assertFalse(tap.available())

    def test_device_names_lose_their_owner_as_on_the_mac(self):
        from sleight import mac_tap
        for name in ("Sam's AirPods Pro", "Speakers (Realtek Audio)", "Headphones (Kim’s WH-1000XM5)", ""):
            self.assertEqual(tap.device_label(name), mac_tap.device_label(name))
            self.assertEqual(tap.device_kind(name), mac_tap.device_kind(name))

    def test_recover_does_nothing_without_a_journal(self):
        with patch.dict("os.environ", {"LOCALAPPDATA": tempfile.mkdtemp(prefix="sleight-empty.")}):
            self.assertIsNone(recover())


if __name__ == "__main__":
    unittest.main()
