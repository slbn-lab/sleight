"""Live system sound on macOS through a Core Audio process tap.

The tap takes every program's output except sleight's own. It starts
unmuted, so the Mac keeps playing while permission is unknown. Only when the
first sound arrives does sleight ask macOS to mute the originals while the
tap is read, and from then on the spatialised copy replaces them. When the
tap stops being read, macOS plays the originals again. Nothing is installed.

The tap, the output device, the default-output watch and the clock are passed
in, so the loop can be tested where Core Audio does not exist. No Mac has run
this module yet.

Besides the shared live protocol the worker prints `report <json>` whenever
what it knows changes. The app turns that into the problem sheet and the text
behind `copy report`. Messages for the problems below live here because only
this module knows what they mean.
"""

import fcntl
import importlib.util
import json
import logging
import os
import platform
import re
import signal
import sys
import traceback
from contextlib import ExitStack, contextmanager
from pathlib import Path
from queue import Empty, Full, Queue, SimpleQueue
from threading import Event, Thread
import tempfile
from time import monotonic, sleep

import numpy as np

from . import CONTACT, protocol
from .live_worker import LiveChain, LiveTiming, pending_controls
from .preset import Preset
from .wavefront import WavefrontMeter
from .worker import BLOCK, RATE

MINIMUM = (14, 2)
# Seconds of exact zeros before sleight says macOS may be withholding sound.
SILENT_AFTER = 8.0
# How long the loop waits for a buffer before it looks at stdin and the parent.
POLL = 0.1
# Counters in the report are refreshed at most this often.
REPORT_EVERY = 1.0
# Tap buffers waiting for the loop (about 0.7 s at 512 frames) and processed
# blocks waiting for the device (about 90 ms). Beyond either, audio is dropped
# and counted rather than piling up.
CAPTURE_DEPTH = 64
PLAYBACK_DEPTH = 8
# An output that has taken nothing for this long is treated as gone.
STALL = 1.0
# A tap that has delivered nothing for this long has stopped (sleep, a lost
# device). Before its first buffer it gets longer, for the permission prompt.
LOST_AFTER = 2.0
FIRST_BUFFER = 10.0
# Writes stay at most this far ahead of the device, so pedalboard's write
# never waits on a full buffer, where it spins a core.
LEAD = 0.04
HEARTBEAT = 1.0
ALONE = "I left the system sound alone."
RELEASED = "I stopped live and released the tap."


def mac_version():
    text = platform.mac_ver()[0]
    try:
        return tuple(int(part) for part in text.split(".")) if text else ()
    except ValueError:
        return ()


def available():
    """macOS 14.2 or later with the tap library installed. Opens nothing."""
    if sys.platform != "darwin" or mac_version() < MINIMUM:
        return False
    return importlib.util.find_spec("catap") is not None


class Problem(Exception):
    """A failure this module can name, with the message a person reads."""

    def __init__(self, code, heading, state, cause, action=""):
        super().__init__(code)
        self.code = code
        self.heading = heading
        self.state = state
        self.cause = cause
        self.action = action
        # True once the worker has stopped because of it.
        self.final = False

    def document(self):
        return {"code": self.code, "heading": self.heading, "state": self.state,
                "cause": self.cause, "action": self.action, "final": self.final}


def status_of(error):
    """Core Audio's status code in an error from catap, with its four letters."""
    status = getattr(error, "status", None)
    if status is None:
        found = re.search(r"status (-?\d+)", str(error))
        status = int(found.group(1)) if found else None
    if status is None:
        return ""
    letters = (status & 0xFFFFFFFF).to_bytes(4, "big")
    if all(32 <= byte < 127 for byte in letters):
        return f"{status} ('{letters.decode('ascii')}')"
    return str(status)


def too_old(version):
    shown = ".".join(map(str, version)) or "an unknown version"
    return Problem("sleight-live-mac-version", "Things left as they were", ALONE,
                   f"This Mac runs macOS {shown}. Borrowing the system's sound needs macOS 14.2 or later.\n"
                   "Live input in setup still takes a stereo capture device.", "setup")


def no_library():
    return Problem("sleight-live-mac-library", "Things I could not find", ALONE,
                   "The tap library catap is missing from sleight's installation.\n"
                   "Running the install line again puts it back.")


def refused(error, state=ALONE):
    status = status_of(error)
    said = f" with status {status}" if status else ""
    return Problem("sleight-live-mac-tap", "Things that did not answer", state,
                   f"macOS refused to create the system tap{said}.\n"
                   f"Quit sleight and start it again. If it happens again, copy the report for {CONTACT}.")


def unseen_self():
    return Problem("sleight-live-mac-self", "Things that did not answer", ALONE,
                   "macOS had not registered sleight's own output, so the tap would have caught it and muted it.\n"
                   "Choose live again.")


def no_output(name, error):
    status = status_of(error)
    said = f" (status {status})" if status else ""
    return Problem("sleight-live-mac-output", "Things that did not answer", ALONE,
                   f"The output device {name or 'set as default'} did not open{said}.\n"
                   "Choose another output in System Settings → Sound, then choose live again.")


def unreadable(state=ALONE):
    return Problem("sleight-live-mac-format", "Things that do not agree", state,
                   "macOS offers the system tap in a layout I cannot read.\n"
                   f"Copy the report for {CONTACT}.")


def gone_quiet(name, abandoned=False):
    problem = Problem("sleight-live-mac-stalled", "Things that did not answer", RELEASED,
                      f"The output {name or 'device'} took no audio for a second, as an unplugged device does.\n"
                      "Choose an output in System Settings → Sound, then choose live again.")
    # The stream is still inside a write. Closing or reopening it in this
    # process is unsafe, so the worker ends instead.
    problem.abandoned = abandoned
    return problem


def unnamed(state):
    return Problem("sleight-live-mac-unexpected", "Things half done", state,
                   "Something in the live route failed that I have no name for. The report says where.\n"
                   f"Copy the report for {CONTACT}.")


def where(error):
    """The failing line in sleight's own code, as `ValueError at mac_tap.py:120`. No other paths."""
    frames = [frame for frame in traceback.extract_tb(error.__traceback__)
              if Path(frame.filename).parent.name == "sleight"]
    place = f" at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else ""
    return type(error).__name__ + place


def wrong_format(form):
    kind = "float" if form.is_float else "integer"
    return Problem("sleight-live-mac-format", "Things that do not agree", RELEASED,
                   f"The tap delivered {form.num_channels}-channel {form.bits_per_sample}-bit {kind} audio. "
                   "I read only 32-bit float.")


def stalled(seconds):
    minutes, rest = divmod(int(seconds), 60)
    return Problem("sleight-live-mac-dropped", "Things half done", f"{RELEASED} It ran for {minutes}:{rest:02d}.",
                   "The tap stopped delivering audio: its queue overflowed or the tap vanished.\n"
                   "Choose live again.")


def stuck(error):
    status = status_of(error)
    said = f" (status {status})" if status else ""
    return Problem("sleight-live-mac-release", "Things half done", "I stopped live.",
                   f"macOS would not release the tap{said}. Other sound may stay muted until sleight quits.\n"
                   "Quit sleight.")


GRANT = ("In System Settings open Privacy & Security, then Screen & System Audio Recording, and turn on "
         "Terminal where apps may record audio only (reported as System Audio Recording Only on recent macOS). "
         "Anything you start from Terminal may then record system audio until you turn it off there. "
         "Use the Terminal that comes with the Mac.")


def withheld():
    return Problem("sleight-live-mac-permission", "Things not permitted",
                   f"{RELEASED} For eight seconds macOS sent me only silence.",
                   "If something was playing, Terminal may not record system audio yet, and macOS sends silence "
                   "in its place. If nothing was playing, start something first.\n"
                   f"{GRANT} Then choose live again. If it stays silent, quit Terminal and open sleight again.",
                   "live")


def refused_mute(error):
    status = status_of(error)
    said = f" (status {status})" if status else ""
    return Problem("sleight-live-mac-permission", "Things not permitted", RELEASED,
                   f"macOS would not let me mute the originals{said}, which it refuses without permission.\n"
                   f"{GRANT} Then choose live again.", "live")


def never_started():
    return Problem("sleight-live-mac-no-audio", "Things that did not answer", RELEASED,
                   "macOS sent nothing from the system tap for ten seconds.\n"
                   "If macOS asked about Terminal, answer it, then choose live again.", "live")


def lost():
    return Problem("sleight-live-mac-lost", "Things that did not answer", RELEASED,
                   "macOS stopped sending audio from the system tap for two seconds, as after sleep or when "
                   "an output goes away.\n"
                   "Choose live again.", "live")


def busy():
    return Problem("sleight-live-mac-busy", "Things left as they were", ALONE,
                   "Another sleight on this Mac is already live. Two would mute each other.\n"
                   "Stop live in the other window first.")


KINDS = (("airpods", "AirPods"), ("beats", "Beats"), ("headphone", "headphones"), ("speaker", "speakers"),
         ("hdmi", "display"), ("displayport", "display"), ("display", "display"), ("airplay", "AirPlay"),
         ("usb", "USB device"), ("blackhole", "virtual device"), ("loopback", "virtual device"),
         ("aggregate", "aggregate device"), ("multi-output", "multi-output device"))


def device_kind(name):
    """What sort of output this is, never its name.

    People rename devices ("Sam AirPods Pro"), so the report keeps a kind
    chosen from a fixed list and nothing typed by the owner of the Mac.
    """
    lowered = (name or "").casefold()
    return next((kind for word, kind in KINDS if word in lowered), "other output" if lowered else "")


def device_label(name):
    # For messages on this Mac only: drop a possessive prefix ("Sam's").
    return re.sub(r"^.+?['’]s\s+", "", name or "").strip()


class Facts:
    """What the report says. Printed whenever it changes, counters at most once a second."""

    def __init__(self, clock=monotonic):
        self.clock = clock
        version = ".".join(map(str, mac_version()))
        self.values = {"system": f"macOS {version}" if version else platform.system(),
                       "output": "", "output rate": 0, "tap rate": 0, "sound heard": False,
                       "dropouts": 0, "slow blocks": 0, "output rebuilds": 0, "problem": None}
        self.sent = None
        self.next = 0.0

    def update(self, **values):
        self.values.update(values)
        counters = {"dropouts", "slow blocks"}
        if self.sent is None or any(self.values[key] != self.sent.get(key) for key in self.values.keys() - counters):
            self.publish()
        elif self.values != self.sent and self.clock() >= self.next:
            self.publish()

    def problem(self, problem):
        self.update(problem=problem.document() if problem else None)

    def publish(self):
        print("report", json.dumps(self.values, ensure_ascii=False), flush=True)
        self.sent = dict(self.values)
        self.next = self.clock() + REPORT_EVERY


class Capture:
    """Receives tap buffers on catap's worker thread and hands them over."""

    def __init__(self, depth=CAPTURE_DEPTH):
        self.queue = Queue(maxsize=depth)
        self.next_time = None
        self.gaps = 0

    def hand_over(self, item):
        try:
            self.queue.put_nowait(item)
        except Full:
            # The loop is behind. Dropping keeps latency and memory bounded.
            self.gaps += 1

    def on_buffer(self, buffer):
        form = buffer.format
        if not form.is_float or form.bits_per_sample != 32 or form.num_channels < 1:
            self.hand_over(wrong_format(form))
            return
        frames = np.frombuffer(buffer.data, dtype="<f4").reshape(-1, form.num_channels).T
        if form.num_channels == 1:
            frames = np.repeat(frames, 2, axis=0)
        # A tap with more channels than a stereo mixdown still carries the
        # front pair first.
        stereo = np.ascontiguousarray(frames[:2], dtype=np.float32)
        when = buffer.input_sample_time
        if when is not None:
            if self.next_time is not None and abs(when - self.next_time) >= 1:
                self.gaps += 1
            self.next_time = when + buffer.frame_count
        self.hand_over((float(form.sample_rate), stereo))


class Resampler:
    def __init__(self, source, target, factory=None):
        self.same = source == target
        if not self.same:
            if factory is None:
                from pedalboard.io import StreamResampler as factory
            self.inner = factory(source, target, 2)

    def process(self, frames):
        return frames if self.same else self.inner.process(frames)


class Fifo:
    def __init__(self):
        self.parts = []
        self.size = 0

    def push(self, frames):
        if frames.shape[1]:
            self.parts.append(frames)
            self.size += frames.shape[1]

    def take(self, count):
        if self.size < count:
            return None
        joined = np.concatenate(self.parts, axis=1) if len(self.parts) > 1 else self.parts[0]
        block, rest = joined[:, :count], joined[:, count:]
        self.parts = [rest] if rest.shape[1] else []
        self.size -= count
        return np.ascontiguousarray(block)


@contextmanager
def system_tap(on_buffer, exclude):
    """A system-wide tap excluding these process IDs, unmuted until `mute()`.

    The first ID is this process, which must already be playing.
    """
    try:
        import catap
    except ImportError as error:
        raise no_library() from error
    processes = [catap.find_process_by_pid(pid) for pid in exclude]
    if processes[0] is None:
        # Without its own audio object the tap would carry sleight's output
        # back into itself and mute it.
        raise unseen_self()
    processes = [process for process in processes if process is not None]
    session = catap.record_system_audio(
        exclude=processes, mute=catap.TapMuteBehavior.UNMUTED, on_buffer=on_buffer)
    try:
        session.start()
    except Exception as error:
        # catap can raise with the recorder or tap still to clean up.
        made = bool(session.needs_cleanup)
        release(session)
        state = RELEASED if made else ALONE
        if isinstance(error, catap.UnsupportedTapFormatError):
            raise unreadable(state) from error
        raise refused(error, state) from error
    tap = Tap(session, catap.TapMuteBehavior.MUTED_WHEN_TAPPED)
    try:
        yield tap
    finally:
        try:
            release(session)
        finally:
            tap.dropped_by_catap = getattr(session, "dropped_by_catap", 0)


class Tap:
    """A started catap session as the bridge uses it."""

    def __init__(self, session, muted):
        self.session = session
        self.muted = muted
        self.dropped_by_catap = 0

    @property
    def capture_failed(self):
        return self.session.capture_failed

    def mute(self):
        # catap changes the live tap's description in place: the same tap
        # keeps flowing, so nothing is rebuilt.
        try:
            self.session.set_mute_behavior(self.muted)
        except (PermissionError, OSError) as error:
            raise refused_mute(error) from error


DROPPED = re.compile(r"Dropped (\d+) (?:native )?audio buffer\(s\)[^.]*")


def dropped_in(error):
    """Buffers catap says it dropped before they reached sleight, from its stop error."""
    texts = [str(error), *getattr(error, "__notes__", ())]
    return sum(int(found.group(1)) for found in {m.group(0): m for text in texts
                                                  for m in DROPPED.finditer(text)}.values())


def release(session):
    # catap leaves cleanup pending when Core Audio refuses a step. A muted tap
    # must never outlive this process, so try again before giving up.
    # catap's own overflow count arrives only in the error it raises here.
    session.dropped_by_catap = 0
    for attempt in range(3):
        try:
            session.close()
        except Exception as error:
            session.dropped_by_catap += dropped_in(error)
            if attempt == 2:
                raise stuck(error) from error
        if not session.needs_cleanup:
            return


class DefaultOutput:
    """The default output device, opened at the rate it already runs at."""

    def __init__(self, rate):
        from pedalboard.io import AudioStream

        self.name = ""
        try:
            self.name = AudioStream.default_output_device_name or ""
            self.stream = AudioStream(output_device_name=self.name, num_output_channels=2,
                                      sample_rate=rate, buffer_size=BLOCK)
            self.rate = float(self.stream.sample_rate)
        except Exception as error:
            raise no_output(device_label(self.name), error) from error

    def __enter__(self):
        self.stream.__enter__()
        return self

    def __exit__(self, *details):
        # Never close a stream whose writer is still inside a write.
        if getattr(self, "abandoned", False):
            return
        closing = Thread(target=self.stream.__exit__, args=details, daemon=True)
        closing.start()
        closing.join(STALL)
        if closing.is_alive():
            # A close that does not finish leaves the device in an unknown
            # state, so nothing is reopened in this process.
            raise gone_quiet(device_label(self.name), abandoned=True)

    def write(self, frames):
        self.stream.write(np.ascontiguousarray(frames, dtype=np.float32), self.rate)


class Player:
    """Writes to the output on its own thread, so a stuck device never holds the loop.

    AudioStream.write waits for room without a timeout, spinning a core. The
    writer stays at most LEAD ahead of the device so it rarely waits, and
    while it does wait the loop keeps reading stdin, the parent and the device
    watch, and the tap stays releasable.
    """

    def __init__(self, output, depth=PLAYBACK_DEPTH, name="", clock=monotonic, pause=None):
        self.output = output
        self.rate = output.rate
        self.clock = clock
        self.pause = pause or (lambda seconds: sleep(seconds))
        self.name = name
        self.queue = Queue(maxsize=depth)
        self.stop = Event()
        self.dropped = 0
        # When the write in progress began, or None between writes.
        self.writing_since = None
        self.failure = None
        self.thread = Thread(target=self.drain, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, kind, *details):
        if kind is None:
            # A clean stop plays what is queued, at most PLAYBACK_DEPTH blocks.
            deadline = monotonic() + STALL / 2
            while not self.queue.empty() and self.thread.is_alive() and monotonic() < deadline:
                sleep(0.005)
        # An event rather than a queued sentinel, which a full queue would drop.
        self.stop.set()
        self.thread.join(STALL)
        if self.thread.is_alive():
            self.output.abandoned = True
            raise gone_quiet(self.name, abandoned=True)

    def drain(self):
        anchor = None
        written = 0
        try:
            while not self.stop.is_set():
                try:
                    frames = self.queue.get(timeout=0.05)
                except Empty:
                    continue
                now = self.clock()
                if anchor is None:
                    anchor = now
                ahead = written / self.rate - (now - anchor)
                if ahead < -LEAD:
                    # The device ran dry; measure from here.
                    anchor, written, ahead = now, 0, 0
                if ahead > LEAD:
                    self.pause(ahead - LEAD)
                if self.stop.is_set():
                    return
                self.writing_since = self.clock()
                self.output.write(frames)
                self.writing_since = None
                written += frames.shape[1]
        except Exception as error:
            self.failure = error

    def write(self, frames):
        if self.failure is not None:
            raise self.failure
        try:
            self.queue.put_nowait(frames)
        except Full:
            self.dropped += 1

    def stalled(self):
        # Measured on the write itself, so it fires even when capture has
        # stopped and the queue never fills.
        since = self.writing_since
        return since is not None and self.clock() - since >= STALL


def default_output_rate():
    try:
        from catap import list_audio_devices
    except ImportError as error:
        raise no_library() from error
    for device in list_audio_devices():
        if device.is_default_output and device.output_streams:
            return float(device.output_streams[0].sample_rate)
    raise no_output("", None)


@contextmanager
def watch_default_output(callback):
    from catap import events

    with events.watch_default_output_device(lambda _event: callback()):
        yield


def say(*words):
    print(*words, flush=True)


class Bridge:
    """Tap → 44.1 kHz bus → live chain → default output, rebuilt on device change."""

    def __init__(self, chain, commands, tap, output, watch, device_rate, clock=monotonic,
                 parent_alive=lambda: True, resampler=Resampler, silent_after=SILENT_AFTER, facts=None,
                 playback_depth=PLAYBACK_DEPTH, capture_depth=CAPTURE_DEPTH):
        self.chain = chain
        self.commands = commands
        self.tap = tap
        self.output = output
        self.watch = watch
        self.device_rate = device_rate
        self.clock = clock
        self.parent_alive = parent_alive
        self.resampler = resampler
        self.silent_after = silent_after
        self.facts = facts or Facts(clock)
        self.playback_depth = playback_depth
        self.capture_depth = capture_depth
        # Whether a tap was ever made, so a failure can say if one was released.
        self.tapped = False
        self.meter = WavefrontMeter(RATE)
        self.timing = LiveTiming()
        self.heard = False
        self.gaps = 0
        self.counting = []
        self.session = None
        self.rebuilds = 0

    def run(self):
        self.chain.ready()
        say("waiting")
        self.started = self.clock()
        self.facts.publish()
        try:
            while self.connect():
                self.rebuilds += 1
                self.facts.update(**{"output rebuilds": self.rebuilds})
                say("rebuilt")
        finally:
            # Counters are throttled; the last word carries their final values.
            self.facts.values.update(**{"dropouts": self.dropped(), "slow blocks": self.timing.slow})
            if self.facts.values != self.facts.sent:
                self.facts.publish()

    def dropped(self):
        return self.gaps + sum(source.gaps if hasattr(source, "gaps") else source.dropped
                               for source in self.counting)

    def connect(self):
        """One tap and one output. True when the default output moved."""
        try:
            return self.connection()
        finally:
            # Keep this connection's dropouts once its counters are gone,
            # including buffers catap dropped before sleight saw them.
            self.gaps = self.dropped() + getattr(self.session, "dropped_by_catap", 0)
            self.counting = []
            self.session = None

    def connection(self):
        moved = Event()
        capture = Capture(self.capture_depth)
        # Dropouts from earlier connections are already in self.gaps.
        self.counting = [capture]
        with ExitStack() as stack:
            stack.enter_context(self.watch(moved.set))
            # Open the output at the rate the device already runs at, so the
            # Mac's own setting is left alone, and before the tap, so this
            # process is known to Core Audio and kept out of it.
            device = stack.enter_context(self.output(self.device_rate()))
            name = device_label(getattr(device, "name", ""))
            self.facts.update(**{"output": device_kind(getattr(device, "name", "")),
                                 "output rate": round(device.rate)})
            outward = self.resampler(RATE, device.rate)
            # One block of silence gives this process its Core Audio identity.
            device.write(np.zeros((2, BLOCK), dtype=np.float32))
            output = stack.enter_context(Player(device, self.playback_depth, name))
            self.counting.append(output)
            self.tapped = True
            session = self.session = stack.enter_context(self.tap(capture.on_buffer))
            inward = rate = edit = None
            muted = False
            opened = last = beat = self.clock()
            bus = Fifo()
            while not moved.is_set():
                if not self.parent_alive():
                    return False
                try:
                    item = capture.queue.get(timeout=POLL)
                except Empty:
                    item = None
                now = self.clock()
                if now - beat >= HEARTBEAT:
                    # The app ends a worker that stops saying this.
                    say("heartbeat")
                    beat = now
                if item is not None:
                    last = now
                elif rate is None and now - opened >= FIRST_BUFFER:
                    raise never_started()
                elif rate is not None and now - last >= LOST_AFTER:
                    raise lost()
                command = pending_controls(self.commands)
                if command is None:
                    return False
                command.pop("target", None)
                if command:
                    # The time spent applying an edit counts toward the next
                    # block, and that block counts as an applied update.
                    began = self.clock()
                    self.chain.handle(command)
                    edit = (edit or 0) + self.clock() - began
                self.notice_silence(item)
                if isinstance(item, Exception):
                    raise item
                if getattr(session, "capture_failed", False):
                    raise stalled(self.clock() - self.started)
                if output.stalled():
                    raise gone_quiet(name)
                if item is None:
                    continue
                source, frames = item
                if rate is None:
                    rate = source
                    inward = self.resampler(rate, RATE)
                    self.facts.update(**{"tap rate": round(rate)})
                    say("rate", round(rate))
                elif source != rate:
                    return True
                if not muted:
                    if not np.any(frames):
                        # The Mac still plays the original; nothing to replace yet.
                        continue
                    # Real sound proves permission. Mute the originals now and
                    # play from this buffer on, so nothing is heard twice.
                    session.mute()
                    muted = True
                bus.push(inward.process(frames))
                while (dry := bus.take(BLOCK)) is not None:
                    self.play(dry, output, outward, edit)
                    edit = None
                self.facts.update(**{"dropouts": self.dropped(), "slow blocks": self.timing.slow})
        return True

    def notice_silence(self, item):
        if self.heard:
            return
        if isinstance(item, tuple) and np.any(item[1]):
            self.heard = True
            say("attached")
            self.facts.update(**{"sound heard": True})
        elif self.clock() - self.started >= self.silent_after:
            # Exact zeros are what macOS sends without permission, and also
            # what a quiet system sends. The message names both. Live ends,
            # so the Mac is never left marked live with nothing to show.
            raise withheld()

    def play(self, dry, output, outward, edit=None):
        started = self.clock() - (edit or 0)
        wet = self.chain.process(dry)
        self.meter.publish(dry, wet, self.chain)
        self.timing.record(started, edit is not None)
        played = outward.process(np.ascontiguousarray(wet, dtype=np.float32))
        if played.shape[1]:
            output.write(played)


def commands(queue, stream=None):
    for command in protocol.controls(stream or sys.stdin.buffer):
        queue.put(command)
    queue.put(None)


def leave(signum, _frame):
    # Unwinding releases the tap, so the Mac plays its own sound again.
    raise SystemExit(128 + signum)


def native_library():
    """Load catap's capture library now, not when live is pressed and the tap is made."""
    try:
        from catap._native_coreaudio import load_native_coreaudio

        load_native_coreaudio()
    except Exception as error:
        raise no_library() from error


def hold_live_lock(folder=None):
    """One live sleight per Mac user. The lock goes with the process."""
    path = Path(folder or tempfile.gettempdir()) / f"sleight-live-{os.getuid()}.lock"
    handle = path.open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        handle.close()
        raise busy() from error
    return handle


def run(request_path):
    facts = Facts()
    bridge = None
    try:
        if mac_version() < MINIMUM:
            raise too_old(mac_version())
        if importlib.util.find_spec("catap") is None:
            raise no_library()
        native_library()
        # Held until the process ends.
        lock = hold_live_lock()  # noqa: F841
        request = json.loads(Path(request_path).read_text(encoding="utf-8"))
        chain = LiveChain(Preset.read(request["preset"]))
        for name in ("SIGTERM", "SIGHUP", "SIGINT"):
            signal.signal(getattr(signal, name), leave)
        queue = SimpleQueue()
        Thread(target=commands, args=(chain.recorder.controls(queue, request_path),), daemon=True).start()
        parent = os.getppid()
        # Core Audio knows a process only once it has opened audio, so the
        # exclusion is resolved when the tap is created. The parent plays files.
        bridge = Bridge(chain, queue,
                        tap=lambda on_buffer: system_tap(on_buffer, (os.getpid(), parent)),
                        output=DefaultOutput, watch=watch_default_output, device_rate=default_output_rate,
                        parent_alive=lambda: os.getppid() == parent, facts=facts)
        try:
            bridge.run()
        finally:
            chain.recorder.close()
    except Problem as problem:
        # Raised after the tap and output have unwound, so the message can say so.
        problem.final = True
        facts.problem(problem)
        if getattr(problem, "abandoned", False):
            # A writer is stuck in native code. The tap is released; leave
            # without waiting for it.
            sys.stdout.flush()
            os._exit(1)
        sys.exit(1)
    except Exception as error:
        logging.getLogger(__name__).exception("Live worker stopped on an unexpected error")
        problem = unnamed(RELEASED if bridge is not None and bridge.tapped else ALONE)
        problem.final = True
        facts.update(error=where(error))
        facts.problem(problem)
        sys.exit(1)


if __name__ == "__main__":
    from . import logbook
    logbook.start("sleight.mac_tap")
    run(sys.argv[1])
