"""Borrow the whole PC's sound on Windows, with no driver and no administrator.

Windows has no call that captures an app and silences the original, so this
builds the effect in three moves, after HyperWhisper pull request 1895:

1. Turn every other app's session on the default output down by SCALE
   (-80 dB), each change written to a journal first.
2. Capture each of those apps with INCLUDE-mode process loopback. The
   capture is taken after the session volume, so it arrives 80 dB down too.
3. Gain it back by 1/SCALE, run it through the live chain and play it from
   sleight's own session, which nobody turns down.

INCLUDE per process tree rather than one EXCLUDE-self stream: process
loopback hears a process on every endpoint. EXCLUDE would also bring in
system sounds and apps playing to other devices, none of them turned down,
and raise them 80 dB.

Safety rests on two rules. A stream is raised only while every session in its
tree sits at the volume sleight set (the gate), and any packet louder than a
turned-down app can be is zeroed and holds the stream shut (the guard). An
app is turned down only while a capture replays it; one whose capture stays
silent while its own peak meter moves (a call app's communications stream)
gets its sound back for the rest of the session.

Run as ``python -m sleight.windows_tap request.json``. It speaks the live
protocol of ``device_input`` and the ``report {json}`` line of ``mac_tap``.
Logon restore and the Start-menu entry use ``sleight.windows_restore``.
"""

import json
import logging
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic, sleep, time

import numpy as np

from . import CONTACT, NAME, protocol

SCALE = 1e-4
GAIN = 1 / SCALE
RAMP = 0.05
RAMP_STEPS = 20
SCAN = 0.25
DEVICE_POLL = 0.5
QUIET_AFTER = 5.0
# A capture opens this long before its app is turned down, so a stream that
# is silent while its meter moves is found before anything changes.
AGREE = 0.5
# Silent capture while the session's meter moves, for this long, means the
# capture cannot hear the app. Its sound goes back to it.
DEAF_AFTER = 0.5
METER_ACTIVE = 1e-7
METER_EVERY = 0.05
# Without a meter, a turned-down app whose capture sends nothing this long
# gets its sound back and its capture is tried again later.
STALL = 2.0
RETRY = 5.0
# The guard. A turned-down app's packets peak below its own volume times
# SCALE. Anything louder is not turned down and is zeroed. The stream then
# stays shut this long, and for good if it keeps happening while settled.
HEADROOM = 2.0
# A stream whose level jumps tenfold may have gained a session nobody has
# turned down yet, too quiet for the guard. It waits for a scan taken after
# the jump. Below the floor a raise cannot be heard.
JUMP = 10.
JUMP_FLOOR = 1e-8
RECENT = 0.5
# The app ends a worker that has said `heartbeat` once and then goes quiet
# for five seconds.
HEARTBEAT = 0.5
HOLD = 0.3
LOUD_AFTER = 0.5
# Start-up check: measure the first app that plays for a window, turn it
# down, let the engine take the change, measure again.
PROBE_WAIT = 2.0
PROBE_WINDOW = 0.1
SETTLE = 0.15
AUDIBLE = 1e-3
# Expected ratio is SCALE (-80 dB). Music varies over a tenth of a second, so
# the verdicts sit 40 dB away on either side.
FULL_RATIO = 1e-2
SILENT_RATIO = 1e-7
MAX_STREAMS = 32
# A journal unreadable in part: any session at or below this is taken as one
# sleight left down and goes back to full volume.
NEAR_SCALE = 2.5 * SCALE
# Windows 10 2004. Process loopback is documented from build 20348; the start
# finds out on builds in between.
MIN_BUILD = 19041
DOCUMENTED_BUILD = 20348
TIMEOUT = -2147023436  # HRESULT_FROM_WIN32(ERROR_TIMEOUT)
# Programs that record other apps one by one. Endpoint recordings hear the
# replay; per-app recordings hear the app 80 dB down.
RECORDERS = {"obs64", "obs32", "obs", "sharex", "bdcam", "camtasia", "streamlabs obs", "xsplit.core"}
RESET = ("If an app stays quiet, open Settings, then System, Sound and Volume mixer, and press Reset beside "
         "\u201cReset sound devices and volumes for all apps to the recommended defaults\u201d. "
         f"That also resets which output each app uses. If one stays quiet after that, copy the report for {CONTACT}.")
# For failures a friend cannot settle alone.
REPORT = f"Copy the report for {CONTACT}."


def available():
    """Per-app capture may exist here. The start finds out for certain."""
    if sys.platform != "win32":
        return False
    try:
        return sys.getwindowsversion().build >= MIN_BUILD
    except (AttributeError, OSError):
        return False


def emit(*parts):
    print(*parts, flush=True)


class AudioError(OSError):
    def __init__(self, hresult, what):
        self.hresult = hresult
        super().__init__(f"{what} failed with {hresult_text(hresult)}")


def hresult_text(hresult):
    return f"0x{hresult & 0xFFFFFFFF:08X}" if hresult is not None else "none"


def device_label(name):
    # For messages on this PC only, as mac_tap.device_label: "Sam's AirPods" keeps the model.
    return re.sub(r"^.+?['\u2019]s\s+", "", name or "").strip()


def device_kind(name):
    """The report names a kind of output from the shared fixed list, never the device."""
    from .mac_tap import device_kind as kind
    return kind(name)


# Messages ------------------------------------------------------------------

class Problem(Exception):
    """A failure this module can name, with the message a person reads."""

    def __init__(self, code, heading, state, cause, action="", final=False):
        super().__init__(code)
        self.code, self.heading, self.state, self.cause, self.action = code, heading, state, cause, action
        self.final = final

    def document(self):
        return {"code": self.code, "heading": self.heading, "state": self.state,
                "cause": self.cause, "action": self.action, "final": self.final}


def joined(names):
    names = list(dict.fromkeys(names))
    if not names:
        return ""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def are(names):
    return "is" if len(set(names)) == 1 else "are"


def put_back(left):
    if not left:
        return "I stopped live and set every app's volume back."
    return (f"I stopped live. {joined(left)} {are(left)} still turned down. sleight sets "
            f"{'it' if len(set(left)) == 1 else 'them'} back when {'it opens' if len(set(left)) == 1 else 'they open'} "
            f"while sleight or the sign-in restore runs.")


ALONE = "I left every app's volume alone."


def problem(code, **detail):
    """The Problem for a code, from what was observed. It keeps the detail."""
    found = message(code, **detail)
    found.detail = detail
    return found


def message(code, **detail):
    app = detail.get("app") or "an app"
    hresult = detail.get("hresult") or "none"
    left = detail.get("left") or []
    tail = f" {RESET}" if left else ""
    if code == "sleight-live-windows-build":
        return Problem(code, "Things left as they were", ALONE,
                       f"Windows build {detail.get('build')} would not let me capture another program's sound "
                       f"(error {hresult}). Windows 11 can. Live input in setup takes a capture device instead.",
                       "live input")
    if code == "sleight-live-windows-activate":
        return Problem(code, "Things that did not answer", put_back(left),
                       f"Windows refused to let me capture {app} (error {hresult}).{tail or ' ' + REPORT}", "live")
    if code == "sleight-live-windows-capture":
        return Problem(code, "Things that did not answer", put_back(left),
                       f"Windows stopped giving me {app}'s sound (error {hresult}).{tail or ' ' + REPORT}", "live")
    if code == "sleight-live-windows-output":
        return Problem(code, "Things that did not answer", put_back(left),
                       f"{detail.get('device') or 'The default output'} would not play my sound "
                       f"(error {hresult}).{tail or ' ' + REPORT}", "live")
    if code == "sleight-live-windows-level-full":
        return Problem(code, "Things that do not agree", put_back(left),
                       f"I turned {app} down by 80 dB and its captured sound fell only {-(detail.get('ratio') or 0)} dB. "
                       "Played back, it would have been far too loud. Live input in setup takes a capture device "
                       f"instead.{tail or ' ' + REPORT}", "live input")
    if code == "sleight-live-windows-level-silent":
        return Problem(code, "Things that do not agree", put_back(left),
                       f"I turned {app} down by 80 dB and its captured sound went silent, so I would have played "
                       f"nothing. Live input in setup takes a capture device instead.{tail or ' ' + REPORT}", "live input")
    if code == "sleight-live-windows-busy":
        return Problem(code, "Things left as they were", ALONE,
                       "Another sleight window is already borrowing this PC's sound.", "")
    if code == "sleight-live-windows-restore":
        return Problem(code, "Things half done", put_back(left),
                       f"Windows would not take their volume back, or they closed first.{tail}", "")
    if code == "sleight-live-windows-unexpected":
        return Problem(code, "Things that did not answer", put_back(left),
                       f"Live stopped on an error I have no name for.{tail or ' ' + REPORT}", "live")
    if code == "sleight-live-windows-quiet":
        return Problem(code, "Things I could not find", "Live sound is on.",
                       f"No app is playing through {detail.get('device') or 'the default output'} yet. "
                       "I will take the first one that does.")
    if code == "sleight-live-windows-given-back":
        return Problem(code, "Things left as they were", f"I gave {app} its own sound back and left it alone.",
                       "Its sound reached me silent while it was playing. Call apps play that way. "
                       "Everything else stays live.")
    if code == "sleight-live-windows-recovered":
        restored, waiting, guessed = detail.get("restored") or [], detail.get("waiting") or [], detail.get("guessed") or []
        lines = []
        if restored:
            lines.append(f"I set {joined(restored)} back to {'its' if len(set(restored)) == 1 else 'their'} own volume.")
        if guessed:
            lines.append(f"My record of them was damaged, so I set {joined(guessed)} back to full volume.")
        if waiting:
            lines.append(f"{joined(waiting)} {are(waiting)} closed now and still turned down. sleight sets "
                         f"{'it' if len(set(waiting)) == 1 else 'them'} back when "
                         f"{'it opens' if len(set(waiting)) == 1 else 'they open'} while sleight or the sign-in "
                         f"restore runs. {RESET}")
        return Problem(code, "Things half done", "The last live session ended before it set volumes back.",
                       " ".join(lines))
    raise KeyError(code)


# Volume journal ------------------------------------------------------------

def journal_path():
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / NAME / "live-volumes.json"


ENTRY = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"\s*:\s*(\{[^{}]*\})')


class Journal:
    """Every session volume sleight changed, saved before the change.

    Windows keeps an app's session volume across runs, so an app left at
    -80 dB stays quiet until someone raises it. Entries never expire: an app
    closed while turned down is set back the next time it opens while sleight
    or the sign-in restore runs. Entries are keyed by session instance and
    also matched by the app's session identifier, which survives a restart.
    """

    def __init__(self, path):
        self.path = Path(path)
        self.damaged = False
        self.entries = self.load()
        self.lock = None

    def load(self):
        try:
            text = self.path.read_bytes().decode("utf-8", errors="replace")
        except FileNotFoundError:
            return {}
        except OSError:
            self.damaged = True
            return {}
        try:
            data = json.loads(text)
            entries = data["entries"]
            if isinstance(entries, dict):
                kept = {key: entry for key, entry in entries.items() if isinstance(key, str) and valid(entry)}
                # An entry that could not be read may be an app still turned
                # down: the journal is damaged, so the fallback runs.
                self.damaged = bool(data.get("damaged")) or len(kept) != len(entries)
                return kept
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            pass
        # Keep what can still be read; every other session left near -80 dB
        # is taken as sleight's. The unreadable file stays beside for a person.
        entries = {}
        for key, body in ENTRY.findall(text):
            try:
                entry, key = json.loads(body), json.loads(f'"{key}"')
            except ValueError:
                continue
            if valid(entry):
                entries[key] = entry
        try:
            self.path.replace(self.path.with_name(f"{self.path.name}.damaged-{int(time())}"))
        except OSError:
            pass
        self.damaged = True
        self.entries = entries
        self.save()
        return entries

    def save(self):
        if not self.entries and not self.damaged:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        draft = self.path.with_name(self.path.name + ".new")
        draft.write_text(json.dumps({"entries": self.entries, "damaged": self.damaged}, indent=1), encoding="utf-8")
        os.replace(draft, self.path)

    def claim(self, wait=0., pause=sleep):
        """Hold the journal for this process alone, or answer False.

        A live worker holds it for its whole run, so another sleight starting
        meanwhile never mistakes the live entries for a crash's.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = monotonic() + wait
        while True:
            handle = open(self.path.with_name(self.path.name + ".lock"), "a+b")
            try:
                if sys.platform == "win32":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                handle.close()
                if monotonic() >= deadline:
                    return False
                pause(.1)
                continue
            self.lock = handle
            # What another process wrote before it let go.
            self.damaged = False
            self.entries = self.load()
            return True

    def let_go(self):
        if self.lock is not None:
            self.lock.close()
            self.lock = None

    def prior_for(self, session):
        """A second session of an app already turned down keeps the first prior."""
        entry = self.entries.get(session.instance)
        if entry is None:
            entry = next((e for e in self.entries.values() if e["session"] == session.key), None)
        return None if entry is None else float(entry["prior"])

    def hold(self, session, prior, target, ramping):
        self.entries[session.instance] = {
            "session": session.key, "name": session.name, "pid": session.pid,
            "prior": float(prior), "set": float(target), "ramping": ramping, "time": time()}
        self.save()


def valid(entry):
    # An entry without a name is kept, named "an app": recovery and its
    # messages name every entry.
    try:
        return isinstance(entry, dict) and 0 <= float(entry["prior"]) <= 1 and 0 <= float(entry["set"]) <= 1 \
            and isinstance(entry["session"], str) and isinstance(entry.setdefault("name", "an app"), str)
    except (KeyError, TypeError, ValueError):
        return False


def mine(entry, current):
    """The session still holds what sleight set, or was caught mid-ramp.

    A volume someone has moved since is theirs, and stays.
    """
    if entry.get("ramping"):
        return current <= float(entry["prior"]) + 1e-6
    target = float(entry["set"])
    return abs(current - target) <= .5 * target + 1e-7


@dataclass
class Restored:
    restored: list = field(default_factory=list)
    waiting: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    untouched: list = field(default_factory=list)
    guessed: list = field(default_factory=list)

    @property
    def left(self):
        return self.waiting + self.failed


def restore(journal, sessions, now, steps=1, pause=None, guess=False):
    """Put back every volume the journal holds that is still sleight's.

    With ``guess``, a damaged journal's lost entries are made good: any other
    session at or below NEAR_SCALE goes back to full volume.
    """
    result = Restored()
    by_instance = {s.instance: s for s in sessions}
    by_key = {}
    for session in sessions:
        by_key.setdefault(session.key, []).append(session)
    plan = []
    for instance, entry in list(journal.entries.items()):
        matches = [by_instance[instance]] if instance in by_instance else by_key.get(entry["session"], [])
        if not matches:
            if entry["name"] not in result.waiting:
                # Closed apps come back at the next start that finds them open.
                result.waiting.append(entry["name"])
            continue
        # Who owns each volume is decided before anything is marked or moved.
        owned, theirs, failed = [], 0, False
        for session in matches:
            try:
                if mine(entry, session.volume()):
                    owned.append(session)
                else:
                    theirs += 1
            except OSError:
                failed = True
        plan.append((instance, entry, owned, theirs, failed))
    if steps > 1 and any(owned for _, _, owned, _, _ in plan):
        # The ramp writes values between the two the journal knows. Marked
        # in transition, a crash or a refusal halfway is still put back.
        for _, entry, owned, _, _ in plan:
            if owned:
                entry["ramping"] = True
        journal.save()
    broken = set()
    for step in range(1, steps + 1):
        for _instance, entry, owned, _, _ in plan:
            prior, target = float(entry["prior"]), max(float(entry["set"]), 1e-9)
            for session in owned:
                if id(session) in broken:
                    continue
                try:
                    level = prior if step == steps else min(prior, target * (prior / target) ** (step / steps))
                    session.set_volume(level)
                except OSError:
                    broken.add(id(session))
        if pause and step < steps:
            pause(RAMP / steps)
    for instance, entry, owned, theirs, failed in plan:
        if failed or any(id(session) in broken for session in owned):
            if entry["name"] not in result.failed:
                result.failed.append(entry["name"])
            continue
        journal.entries.pop(instance, None)
        if owned and entry["name"] not in result.restored:
            result.restored.append(entry["name"])
        elif theirs and not owned:
            # Moved by someone since. Theirs to keep.
            result.untouched.append(entry["name"])
    if guess and journal.damaged:
        named = {instance for instance, *_ in plan}
        for session in sessions:
            if session.instance in named or session.system or session.pid == 0:
                continue
            try:
                if 0 < session.volume() <= NEAR_SCALE:
                    session.set_volume(1.)
                    if session.name not in result.guessed:
                        result.guessed.append(session.name)
            except OSError:
                pass
    journal.save()
    return result


# Resampling ----------------------------------------------------------------

class Resampler:
    """Streaming windowed-sinc rate change, block by block without seams."""

    def __init__(self, source, target, channels=2, half=16, beta=8.6):
        self.source, self.target = source, target
        self.step = source / target
        self.cut = min(1., target / source) * .96
        self.half = half
        self.beta = beta
        # Taps reach half a kernel each way. Beyond that every weight is zero,
        # so where floor() lands at an exact integer does not change a sample.
        self.keep = 2 * half + 2
        self.history = np.zeros((channels, self.keep), dtype=np.float64)
        self.position = float(half + 1)
        self.offsets = np.arange(-half, half + 1)

    def process(self, block):
        if self.source == self.target:
            return np.asarray(block, dtype=np.float32)
        buffer = np.concatenate((self.history, block), axis=1)
        length = buffer.shape[1]
        last = length - 1 - self.half
        count = int(np.floor((last - self.position) / self.step)) + 1 if last >= self.position else 0
        if count > 0:
            points = self.position + np.arange(count) * self.step
            base = np.floor(points).astype(np.int64)
            distance = (points - base)[:, None] - self.offsets[None, :]
            inside = np.abs(distance) < self.half
            # A Kaiser window lowered to reach zero at its edge, so it is continuous there.
            window = (np.i0(self.beta * np.sqrt(np.clip(1 - (distance / self.half) ** 2, 0, 1))) - 1) / (np.i0(self.beta) - 1)
            weights = self.cut * np.sinc(self.cut * distance) * window * inside
            taps = buffer[:, base[:, None] + self.offsets[None, :]]
            out = np.einsum("cki,ki->ck", taps, weights)
        else:
            out = np.zeros((buffer.shape[0], 0))
        dropped = length - self.keep
        self.position += count * self.step - dropped
        self.history = buffer[:, -self.keep:]
        return out.astype(np.float32)


# Which processes to borrow -------------------------------------------------

def ancestors(pid, parents):
    seen = []
    while pid and pid in parents and parents[pid] not in seen and parents[pid] != pid:
        pid = parents[pid]
        seen.append(pid)
    return seen


def roots(pids, parents):
    """Capture a process tree once. INCLUDE on a parent already hears its children."""
    chosen = set(pids)
    return {pid for pid in chosen if not chosen.intersection(ancestors(pid, parents))}


def audible(session):
    """A session that can make sound now: not expired, muted or at zero."""
    if session.state == 2 or session.muted:
        return False
    try:
        return session.volume() > 0
    except OSError:
        return False


def candidates(sessions, own, foreign):
    """Sessions sleight may turn down."""
    take = []
    for session in sessions:
        if session.pid == 0 or session.system or session.pid in own:
            continue
        if session.pid in foreign:
            # Also playing on another output. Its capture would carry that
            # untouched sound too.
            continue
        if audible(session):
            take.append(session)
    return take


# The scan thread ---------------------------------------------------------------

@dataclass
class Snapshot:
    sessions: list
    foreign: set
    parents: dict
    names: dict
    taken: float = 0.


class Watcher:
    """Session scans and capture activation, off the audio loop.

    Both can take seconds on a busy machine. The loop picks up their results
    each pass and never waits for them. ``threaded=False`` does the same work
    inline for tests driven by a fake clock.
    """

    def __init__(self, platform, device, threaded, clock):
        self.platform, self.device, self.threaded, self.clock = platform, device, threaded, clock
        self.requests = SimpleQueue()
        self.results = SimpleQueue()
        self.next = 0.
        self.stopped = Event()
        self.wake = Event()
        self.thread = None
        if threaded:
            self.thread = Thread(target=self.work, daemon=True, name="sleight-scan")
            self.thread.start()

    def scan(self):
        platform, taken = self.platform, self.clock()
        return Snapshot(platform.sessions(self.device), platform.foreign(self.device),
                        platform.parents(), platform.names(), taken)

    def activate(self, pid, rate):
        try:
            return pid, self.platform.capture(pid, rate)
        except AudioError as error:
            return pid, error

    def request(self, pid, rate):
        self.requests.put((pid, rate))
        self.wake.set()

    def soon(self):
        self.next = 0.
        self.wake.set()

    def work(self):
        getattr(self.platform, "thread_init", lambda: None)()
        while not self.stopped.is_set():
            self.step(monotonic(), self.results.put)
            self.wake.wait(SCAN)
            self.wake.clear()

    def step(self, now, deliver):
        while True:
            try:
                pid, rate = self.requests.get_nowait()
            except Empty:
                break
            deliver(("capture",) + self.activate(pid, rate))
        if now >= self.next:
            self.next = now + SCAN
            try:
                deliver(("snapshot", self.scan()))
            except OSError as error:
                deliver(("error", error))

    def poll(self, now):
        found = []
        if not self.threaded:
            self.step(now, found.append)
            return found
        while True:
            try:
                found.append(self.results.get_nowait())
            except Empty:
                return found

    def stop(self):
        self.stopped.set()
        self.wake.set()
        if self.thread is not None:
            # A daemon thread; an activation still waiting ends with the process.
            self.thread.join(.5)
        # A capture opened after the loop stopped listening is closed here.
        while True:
            try:
                result = self.results.get_nowait()
            except Empty:
                return
            if result[0] == "capture" and not isinstance(result[2], AudioError):
                try:
                    result[2].close()
                except OSError:
                    pass


# The tap -------------------------------------------------------------------

class Stream:
    def __init__(self, pid, name, capture, rate, now):
        self.pid = pid
        self.name = name
        self.capture = capture
        self.resampler = Resampler(rate, 44100)
        self.fifo = np.zeros((2, 0), dtype=np.float32)
        self.primed = False
        self.level = 0.
        self.heard = False
        self.trips = 0
        self.errors = 0
        self.opened = now
        self.last_packet = now
        self.hold_until = 0.
        self.loud_since = None
        self.deaf_since = None
        self.window_peak = 0.
        self.open = False
        self.recent = 0.
        self.recent_at = now
        self.suspect_since = None


class Turned:
    """A session sleight turned down, and its ramp from start to target."""

    def __init__(self, session, prior, start, began):
        self.session = session
        self.prior = prior
        self.target = prior * SCALE
        self.start = start
        self.began = began
        self.step = 0
        self.written = start
        self.failures = 0
        self.settled = False

    def aim(self, prior, start, began):
        self.prior, self.target, self.start, self.began = prior, prior * SCALE, start, began
        self.step, self.settled, self.failures = 0, False, 0


class Probe:
    """Measure once whether the capture follows the session volume."""

    def __init__(self, pid, began):
        self.pid = pid
        self.began = began
        self.phase = "listen"
        self.energy = [0., 0.]
        self.frames = [0, 0]
        self.when = None
        self.asked = None


def peak(data):
    return float(np.max(np.abs(data), initial=0.))


def db(ratio):
    return round(20 * float(np.log10(ratio)), 1) if ratio else None


class Tap:
    def __init__(self, platform, chain, journal, clock=monotonic, rate=44100, block=512, output=emit,
                 threaded=False):
        from .live_worker import LiveTiming
        from .wavefront import WavefrontMeter
        self.platform = platform
        self.chain = chain
        self.journal = journal
        self.clock = clock
        self.rate = rate
        self.block = block
        self.say = output
        self.threaded = threaded
        self.meter = WavefrontMeter(rate)
        self.timing = LiveTiming()
        self.own = set(platform.own)
        self.streams = {}
        self.turned = {}
        self.failed = {}
        self.pending = set()
        self.excluded = set()
        self.given_back = []
        self.snapshot = None
        self.audible = {}
        self.unsettled = set()
        self.names_wanted = {}
        self.recorder = False
        self.output = None
        self.watcher = None
        self.device = None
        self.device_name = ""
        self.device_rate = 0
        self.ratio = None
        self.probe = None
        self.checked = False
        self.dropouts = 0
        self.device_changes = 0
        self.refusals = 0
        self.last_refusal = ""
        self.stalls = 0
        self.captures_opened = 0
        self.status = ""
        self.quiet_said = False
        self.notice = None
        self.sent = None
        self.next_report = 0.
        self.next_meter = 0.
        self.closed = None
        self.stop_requested = Event()

    # Lifecycle

    def open_device(self):
        self.device, self.device_name = self.platform.default_device()
        try:
            self.output = self.platform.output(self.device)
        except AudioError as error:
            raise problem("sleight-live-windows-output", device=device_label(self.device_name),
                          hresult=hresult_text(error.hresult)) from error
        self.device_rate = self.output.rate
        self.out_resampler = Resampler(self.rate, self.device_rate)
        self.need = int(np.ceil(self.block * self.device_rate / self.rate)) + 2
        parents = self.platform.parents()
        self.parents = parents
        self.own_line = set(self.own)
        for pid in list(self.own):
            # A capture of an ancestor's tree would include sleight itself.
            self.own_line.update(ancestors(pid, parents))
        self.watcher = Watcher(self.platform, self.device, self.threaded, self.clock)
        self.platform.watch_sessions(self.device)
        self.publish(force=True)

    def run(self, queue):
        from .live_worker import pending_controls
        self.open_device()
        self.began = self.clock()
        self.chain.ready()
        self.set_status("waiting")
        next_device = 0.
        beat = -HEARTBEAT
        edited = False
        while True:
            command = pending_controls(queue)
            if command is None or self.stop_requested.is_set():
                return
            if command:
                self.chain.handle(command)
                edited = True
            now = self.clock()
            if now - beat >= HEARTBEAT:
                self.say("heartbeat")
                beat = now
            if now >= next_device:
                next_device = now + DEVICE_POLL
                if self.platform.default_device()[0] != self.device:
                    self.rebind()
            for result in self.watcher.poll(now):
                self.take(result, now)
            for event in self.platform.events():
                self.event(event, now)
            self.ramp(now)
            if now >= self.next_meter:
                self.next_meter = now + METER_EVERY
                self.listen(now)
            self.pull(now)
            self.watch_probe(now)
            produced = False
            try:
                while self.output.space() >= self.need:
                    self.render(edited, self.clock())
                    edited = False
                    produced = True
            except AudioError:
                # The output went away under us: the same as a new default.
                self.rebind()
            heard = any(stream.heard for stream in self.streams.values())
            if heard and self.notice and self.notice.code == "sleight-live-windows-quiet":
                self.tell(None)
            if not heard and not self.quiet_said and now - self.began >= QUIET_AFTER:
                self.quiet_said = True
                self.tell(problem("sleight-live-windows-quiet", device=device_label(self.device_name)))
            self.publish()
            if not produced:
                self.platform.sleep(.003)

    def rebind(self):
        self.release_all()
        self.watcher.stop()
        # Captures the stopped watcher was still opening never report back.
        self.pending.clear()
        if self.output is not None:
            self.output.close()
            self.output = None
        self.device_changes += 1
        if not self.checked:
            self.probe = None
        self.snapshot = None
        self.open_device()
        self.set_status("waiting")

    def close(self):
        """Stop the replay before the volumes come back, or the app is heard twice."""
        if self.closed is not None:
            return self.closed
        if self.output is not None:
            try:
                self.output.close()
            except OSError:
                pass
            self.output = None
        # Volumes first: the app ends a system worker three seconds after it
        # asks it to stop, and a capture activation can hold the scan thread.
        result = self.release_all(steps=RAMP_STEPS)
        self.closed = result
        if self.watcher is not None:
            self.watcher.stop()
        return result

    def release_all(self, steps=1):
        for pid in list(self.streams):
            self.drop(pid)
        sessions = [turned.session for turned in self.turned.values()]
        for turned in self.turned.values():
            self.platform.unwatch(turned.session)
        self.turned.clear()
        return restore(self.journal, sessions, time(), steps=steps, pause=self.platform.sleep)

    # Results from the scan thread

    def take(self, result, now):
        kind = result[0]
        if kind == "snapshot":
            self.snapshot = result[1]
            self.apply(result[1], now)
        elif kind == "capture":
            self.attached(result[1], result[2], now)

    def event(self, event, now):
        kind = event[0]
        if kind == "created":
            # A new session: scan now rather than at the next quarter second.
            self.watcher.soon()
            return
        if kind == "volume":
            _, instance, volume, muted, ours = event
            turned = self.turned.get(instance)
            if turned is not None and not ours:
                self.moved(turned, volume, now)
            elif turned is None and not muted and volume > 0:
                # A session that was quiet or muted can now sound. Its tree
                # shuts until it is turned down too.
                self.unsettled.add(instance)
                self.watcher.soon()

    def apply(self, snapshot, now):
        self.parents = snapshot.parents
        self.unsettled = set()
        take = candidates(snapshot.sessions, self.own_line, snapshot.foreign)
        pids = {s.pid for s in take}
        # INCLUDE takes the whole tree. If any process in it plays on another
        # output, or was given its sound back, leave the tree alone.
        everyone = set(self.parents) | pids
        blocked = set()
        for root in roots(pids, self.parents):
            tree = {p for p in everyone if p == root or root in ancestors(p, self.parents)}
            if tree & (snapshot.foreign | self.excluded):
                blocked |= tree
        take = [s for s in take if s.pid not in blocked]
        pids = {s.pid for s in take}
        present = {s.instance for s in take}
        self.audible = {s.instance: s for s in snapshot.sessions if s.pid not in self.own_line and not s.system
                        and s.pid != 0 and audible(s)}
        self.recorder = any(name.lower() in RECORDERS for name in snapshot.names.values())
        # Volumes moved by someone while sleight held them, for sessions
        # without volume events.
        for turned in self.turned.values():
            if turned.settled and turned.session.instance in present:
                try:
                    current = turned.session.volume()
                except OSError:
                    continue
                if abs(current - turned.written) > .5 * turned.written + 1e-7:
                    self.moved(turned, current, now)
        for pid in sorted(roots(pids, self.parents)):
            if self.owner(pid) is not None and self.owner(pid).pid == pid:
                continue
            if pid in self.pending or self.failed.get(pid, 0) > now or len(self.streams) >= MAX_STREAMS:
                continue
            self.pending.add(pid)
            self.names_wanted[pid] = next(s.name for s in take if s.pid == pid)
            self.watcher.request(pid, self.device_rate)
        for pid in [p for p in self.streams if p not in pids and not self.tree_has(p, pids)]:
            self.drop(pid)
        # Every session left turned down must have a capture replaying it.
        # Closed, muted, moved elsewhere or no longer captured: put it back.
        for instance in [i for i, t in self.turned.items() if i not in present or self.owner(t.session.pid) is None]:
            self.give(self.turned.pop(instance))
        if not any(stream.heard for stream in self.streams.values()) and self.status == "attached":
            self.set_status("waiting")
        probe = self.probe
        for session in take:
            if session.instance in self.turned:
                continue
            stream = self.owner(session.pid)
            if stream is None or now - stream.opened < AGREE or stream.deaf_since is not None:
                continue
            if not self.checked:
                # Until the check passes only the measured app is turned down.
                if probe is None or probe.phase == "listen" or stream.pid != probe.pid:
                    continue
            self.turn_down(session, now)

    def tree_has(self, root, pids):
        return any(root in ancestors(pid, self.parents) for pid in pids)

    def owner(self, pid):
        """The open stream whose capture carries this process, nearest ancestor first."""
        for candidate in (pid, *ancestors(pid, self.parents)):
            if candidate in self.streams:
                return self.streams[candidate]
        return None

    def tree_sessions(self, stream):
        """Sessions that can sound now and that this stream's capture carries."""
        return [s for s in self.audible.values()
                if s.pid == stream.pid or stream.pid in ancestors(s.pid, self.parents)]

    def gate(self, stream, now):
        """Raise a stream only while every session it carries sits where sleight set it."""
        if now < stream.hold_until or stream.pid in self.excluded or not stream.primed:
            return False
        if stream.suspect_since is not None:
            if self.snapshot is None or self.snapshot.taken <= stream.suspect_since:
                return False
            stream.suspect_since = None
        return self.settled(stream)

    def settled(self, stream):
        """Every session this stream carries is turned down and at its target."""
        sessions = self.tree_sessions(stream)
        if not sessions:
            return False
        for session in sessions:
            turned = self.turned.get(session.instance)
            if turned is None or not turned.settled or session.instance in self.unsettled:
                return False
        return True

    def allowed(self, stream):
        """The loudest packet a turned-down tree can send."""
        priors = [t.prior for t in self.turned.values() if self.owner(t.session.pid) is stream]
        return HEADROOM * SCALE * max(priors, default=1.)

    def attached(self, pid, result, now):
        self.pending.discard(pid)
        name = self.names_wanted.get(pid, "an app")
        first = self.captures_opened == 0
        if isinstance(result, AudioError):
            hresult = hresult_text(result.hresult)
            if first and self.platform.build < DOCUMENTED_BUILD:
                raise problem("sleight-live-windows-build", build=self.platform.build, hresult=hresult) from result
            if first:
                raise problem("sleight-live-windows-activate", app=name, hresult=hresult) from result
            # One app refusing does not stop the others. Try it again later.
            self.refusals += 1
            self.last_refusal = hresult
            self.failed[pid] = now + RETRY
            self.publish(force=True)
            return
        if pid in self.streams or self.snapshot is None:
            result.close()
            return
        self.captures_opened += 1
        self.streams[pid] = Stream(pid, name, result, self.device_rate, now)
        self.publish(force=True)

    def drop(self, pid):
        stream = self.streams.pop(pid, None)
        if stream is None:
            return
        try:
            stream.capture.close()
        except OSError:
            pass
        if self.probe is not None and self.probe.pid == pid and self.probe.phase != "done":
            self.probe = None

    def give(self, turned):
        """Put one session back as it was."""
        self.platform.unwatch(turned.session)
        restore(self.journal, [turned.session], time())

    def give_back(self, stream, now, exclude):
        """This stream cannot replay its app. The app gets its own sound back."""
        for instance in [i for i, t in self.turned.items() if self.owner(t.session.pid) is stream]:
            self.give(self.turned.pop(instance))
        self.drop(stream.pid)
        if exclude:
            self.excluded.add(stream.pid)
            self.given_back.append(stream.name)
            self.tell(problem("sleight-live-windows-given-back", app=stream.name))
        else:
            self.failed[stream.pid] = now + RETRY
        self.watcher.soon()
        self.publish(force=True)

    def turn_down(self, session, now):
        prior = self.journal.prior_for(session)
        if prior is None:
            prior = session.volume()
        turned = Turned(session, prior, session.volume(), now)
        # Written before the first change, so a crash mid-ramp is undone too.
        self.journal.hold(session, prior, turned.target, ramping=True)
        self.turned[session.instance] = turned
        self.platform.watch(session)

    def moved(self, turned, volume, now):
        """Someone set this session's volume while sleight held it: their new level."""
        if abs(volume - turned.written) <= .5 * turned.written + 1e-7:
            return
        prior = min(1., volume)
        self.journal.hold(turned.session, prior, prior * SCALE, ramping=True)
        turned.aim(prior, volume, now)
        turned.written = volume

    def ramp(self, now):
        for turned in list(self.turned.values()):
            # Given back earlier in this pass, with its whole tree: no longer ours to touch.
            if turned.settled or self.turned.get(turned.session.instance) is not turned:
                continue
            # The engine reads a session volume about every 10 ms, so one
            # write would be a step and a click. Walk down in decibels.
            step = min(RAMP_STEPS, int((now - turned.began) / RAMP * RAMP_STEPS) + 1)
            if step <= turned.step:
                continue
            ratio = turned.target / max(turned.start, 1e-9)
            level = turned.target if step == RAMP_STEPS else turned.start * ratio ** (step / RAMP_STEPS)
            try:
                turned.session.set_volume(level)
            except OSError:
                # The step is kept and tried again. Five refusals in a row
                # give the app back rather than leave it half way.
                turned.failures += 1
                if turned.failures >= 5:
                    stream = self.owner(turned.session.pid)
                    if stream is not None:
                        self.give_back(stream, now, exclude=False)
                    elif self.turned.pop(turned.session.instance, None) is not None:
                        self.give(turned)
                continue
            turned.failures = 0
            turned.step = step
            turned.written = level
            if step == RAMP_STEPS:
                self.journal.hold(turned.session, turned.prior, turned.target, ramping=False)
                turned.settled = True
                probe = self.probe
                stream = self.owner(turned.session.pid)
                if probe and probe.phase == "turning" and stream is not None and stream.pid == probe.pid:
                    probe.when = now

    # Audio

    def listen(self, now):
        """Compare each stream with its sessions' own meters."""
        for stream in list(self.streams.values()):
            sessions = self.tree_sessions(stream)
            captured, stream.window_peak = stream.window_peak, 0.
            readings = []
            for session in sessions:
                try:
                    readings.append(session.peak())
                except OSError:
                    readings.append(None)
            known = [r for r in readings if r is not None]
            turned = any(s.instance in self.turned for s in sessions)
            if not known:
                # No meter: fall back on packets that stop.
                if turned and now - stream.last_packet > STALL:
                    self.stalls += 1
                    self.give_back(stream, now, exclude=False)
                continue
            if max(known) > METER_ACTIVE and captured == 0:
                stream.deaf_since = stream.deaf_since or now
                if now - stream.deaf_since >= DEAF_AFTER:
                    probe = self.probe
                    if probe is not None and probe.pid == stream.pid and probe.phase in ("turning", "measure"):
                        # The check's own app went silent once turned down.
                        raise problem("sleight-live-windows-level-silent", app=stream.name)
                    self.give_back(stream, now, exclude=True)
            else:
                stream.deaf_since = None

    def pull(self, now):
        for stream in list(self.streams.values()):
            try:
                data = stream.capture.read()
            except AudioError as error:
                stream.errors += 1
                if stream.errors > 1:
                    raise problem("sleight-live-windows-capture", app=stream.name,
                                  hresult=hresult_text(error.hresult)) from error
                continue
            if data.shape[0] == 0:
                continue
            stream.last_packet = now
            raw = np.ascontiguousarray(data.T[:2], dtype=np.float32)
            loudest = peak(raw)
            stream.window_peak = max(stream.window_peak, loudest)
            decayed = stream.recent * float(np.exp(-(now - stream.recent_at) / RECENT))
            if loudest > JUMP_FLOOR and loudest > JUMP * decayed:
                stream.suspect_since = now
                self.watcher.soon()
            stream.recent, stream.recent_at = max(loudest, decayed), now
            if not self.checked and self.probe is None and loudest >= AUDIBLE and stream.pid not in self.excluded:
                # The first app actually playing is the one measured.
                self.probe = Probe(stream.pid, now)
            self.check(stream, raw, now)
            open_now = self.gate(stream, now)
            if loudest > self.allowed(stream):
                # The guard: louder than a turned-down app can be. Whatever
                # the cause, it is not played, and the stream holds shut.
                raw = np.zeros_like(raw)
                if any(s.instance in self.turned for s in self.tree_sessions(stream)):
                    stream.trips += 1
                if self.settled(stream):
                    stream.loud_since = stream.loud_since or now
                    if now - stream.loud_since >= LOUD_AFTER:
                        # Settled and still loud: this capture ignores the volume.
                        self.give_back(stream, now, exclude=True)
                        continue
                stream.hold_until = now + HOLD
            else:
                stream.loud_since = None
                if not open_now:
                    raw = np.zeros_like(raw)
                elif loudest > 0 and not stream.heard:
                    stream.heard = True
                    self.set_status("attached")
            stream.fifo = np.concatenate((stream.fifo, stream.resampler.process(raw)), axis=1)
            if stream.fifo.shape[1] > 8 * self.block:
                # The capture ran ahead of the output. Keep latency bounded.
                stream.fifo = stream.fifo[:, -2 * self.block:]
            if not stream.primed and stream.fifo.shape[1] >= 2 * self.block:
                stream.primed = True

    def check(self, stream, raw, now):
        probe = self.probe
        if probe is None or probe.pid != stream.pid or probe.phase == "done":
            return
        frames = raw.shape[1]
        energy = float(np.sum(raw.astype(np.float64) ** 2) / 2)
        window = PROBE_WINDOW * self.device_rate
        if probe.phase == "listen":
            probe.energy[0] += energy
            probe.frames[0] += frames
            if probe.frames[0] >= window:
                # Measured at its own volume. The next scan turns it down.
                probe.phase = "turning"
                probe.asked = now
                self.watcher.soon()
            return
        if probe.phase == "turning":
            if probe.when is None or now - probe.when < SETTLE:
                return
            probe.phase = "measure"
        probe.energy[1] += energy
        probe.frames[1] += frames
        if probe.frames[1] < window:
            return
        self.conclude(stream.name)

    def watch_probe(self, now):
        """A capture that sends no packets cannot leave the check waiting."""
        probe = self.probe
        if probe is None or probe.phase == "done":
            return
        if probe.phase == "listen":
            if now - probe.began > PROBE_WAIT:
                # It stopped before a full window. The next app that plays is measured.
                self.probe = None
            return
        if now - probe.asked > RAMP + SETTLE + PROBE_WAIT + AGREE:
            stream = self.streams.get(probe.pid)
            if probe.frames[1]:
                self.conclude(stream.name if stream else "an app")
            elif stream is not None:
                # Paused just then, with its meter still: measure the next app.
                self.give_back(stream, now, exclude=False)
                self.probe = None

    def conclude(self, name):
        probe = self.probe
        before = np.sqrt(probe.energy[0] / probe.frames[0])
        after = np.sqrt(probe.energy[1] / probe.frames[1])
        self.ratio = after / before if before > 0 else 0.
        probe.phase = "done"
        self.checked = True
        self.watcher.soon()
        self.publish(force=True)
        if self.ratio > FULL_RATIO:
            raise problem("sleight-live-windows-level-full", app=name, ratio=db(self.ratio))
        if self.ratio < SILENT_RATIO:
            raise problem("sleight-live-windows-level-silent", app=name)

    def render(self, edited, now):
        mix = np.zeros((2, self.block), dtype=np.float32)
        gates = {pid: self.gate(stream, now) for pid, stream in self.streams.items()}
        # A child's capture gives way once the parent that carries it is open,
        # in the same block, so its sound is never heard twice.
        covered = {pid for pid in self.streams if any(gates.get(a) for a in ancestors(pid, self.parents))}
        for stream in list(self.streams.values()):
            open_now = gates[stream.pid] and stream.pid not in covered
            if not stream.primed:
                # Filling its first two blocks.
                continue
            take = stream.fifo[:, :self.block]
            stream.fifo = stream.fifo[:, self.block:]
            if take.shape[1] < self.block:
                # This app's sound arrived late. Count the gap and fill it.
                self.dropouts += 1
            take = np.pad(take, ((0, 0), (0, self.block - take.shape[1])))
            target = GAIN if open_now else 0.
            ramp = np.linspace(stream.level, target, self.block, dtype=np.float32)
            stream.level = target
            stream.open = open_now
            mix += take * ramp
        for pid in covered:
            self.drop(pid)
        started = monotonic()
        out = self.chain.process(mix)
        self.meter.publish(mix, out, self.chain)
        self.timing.record(started, edited, self.output.underruns)
        self.output.write(np.ascontiguousarray(self.out_resampler.process(out).T))

    # Lines for the app

    def set_status(self, status):
        if status != self.status:
            self.status = status
            self.say(status)

    def tell(self, found):
        self.notice = found
        self.publish(force=True)

    def facts(self):
        return {
            "system": f"Windows build {self.platform.build}",
            "output": device_kind(self.device_name),
            "output rate": self.device_rate,
            "capture rate": self.device_rate,
            "sound heard": any(s.heard for s in self.streams.values()),
            "apps captured": len(self.streams),
            "apps given back": len(self.given_back),
            "volume ratio": "not measured" if self.ratio is None else f"{db(self.ratio)} dB (expected -80.0)",
            "dropouts": self.dropouts,
            "slow blocks": self.timing.slow,
            "output underruns": self.output.underruns if self.output is not None else 0,
            "tripped packets": sum(s.trips for s in self.streams.values()),
            "stalled captures": self.stalls,
            "output changes": self.device_changes,
            "refused captures": self.refusals,
            "last refusal": self.last_refusal or "none",
            "recorder open": self.recorder,
            "problem": self.notice.document() if self.notice else None,
        }

    def publish(self, force=False):
        now = self.clock()
        if not force and now < self.next_report:
            return
        facts = self.facts()
        if facts != self.sent:
            self.say("report", json.dumps(facts, ensure_ascii=False))
            self.sent = facts
        self.next_report = now + 1.


# Entry points --------------------------------------------------------------

def recover(platform=None, journal=None):
    """Put back volumes a run that died left down. Returns a problem document or None.

    Leaves the journal alone while a live worker holds it. Runs on its own
    thread so COM there is multithreaded whatever the caller's thread uses,
    and returns within ten seconds.
    """
    if journal is None and not journal_path().exists():
        return None
    answer = {}

    def work():
        nonlocal platform, journal
        try:
            if journal is None:
                journal = Journal(journal_path())
            if not journal.claim():
                return
            try:
                if journal.entries or journal.damaged:
                    if platform is None:
                        platform = Wasapi()
                    answer["result"] = restore(journal, platform.sessions(None), time(), guess=True)
            finally:
                journal.let_go()
        except Exception:
            logging.getLogger(__name__).exception("Volume recovery stopped on an unexpected error")

    thread = Thread(target=work, daemon=True)
    thread.start()
    thread.join(10)
    result = answer.get("result")
    if result is None or not (result.restored or result.guessed or result.left):
        return None
    return problem("sleight-live-windows-recovered", restored=result.restored, guessed=result.guessed,
                   waiting=result.left).document()


def keep_watch(report, every=2., stopped=None, platform=None, journal_file=None):
    """While sleight is open, set back an app the moment it reappears.

    Only acts when the journal holds entries no live worker owns. ``report``
    gets a problem document whenever something was set back.
    """
    stopped = stopped or Event()

    def work():
        known = None
        while not stopped.wait(every):
            path = Path(journal_file) if journal_file else journal_path()
            if not path.exists():
                continue
            found = recover(platform=platform, journal=Journal(path))
            if found is None:
                continue
            # Say it only when something changed, not every pass while an app stays closed.
            if found["cause"] != known and ("I set " in found["cause"] or "full volume" in found["cause"]):
                report(found)
            known = found["cause"]

    thread = Thread(target=work, daemon=True, name="sleight-keep-watch")
    thread.start()
    return stopped


def commands(queue):
    for command in protocol.controls(sys.stdin.buffer):
        queue.put(command)
    queue.put(None)


def say_safely(output, *parts):
    """The app may have gone. Its pipe closing must not stop the clean-up."""
    try:
        output(*parts)
    except (OSError, ValueError):
        pass


def run(request_path, platform=None, journal=None, chain=None, output=emit, queue=None, threaded=None):
    from .live_worker import LiveChain
    from .preset import Preset
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    journal = journal or Journal(journal_path())
    # The watch in an open sleight may hold it for a moment.
    if not journal.claim(wait=3.):
        say_safely(output, "report", json.dumps({"problem": dict(problem("sleight-live-windows-busy").document(),
                                                                 final=True)}))
        return 1
    try:
        made = platform is None
        platform = platform or Wasapi()
        return borrow(request, platform, journal, chain, output, queue, LiveChain, Preset, request_path,
                      made if threaded is None else threaded)
    finally:
        journal.let_go()


def borrow(request, platform, journal, chain, output, queue, LiveChain, Preset, request_path, threaded):
    tap = Tap(platform, chain or LiveChain(Preset.read(request["preset"])), journal,
              clock=getattr(platform, "clock", monotonic), output=output, threaded=threaded)
    # Before anything else: a run that died may have left apps turned down.
    if journal.entries or journal.damaged:
        result = restore(journal, platform.sessions(None), time(), guess=True)
        if result.restored or result.left or result.guessed:
            tap.notice = problem("sleight-live-windows-recovered", restored=result.restored,
                                 guessed=result.guessed, waiting=result.left)
    if queue is None:
        queue = SimpleQueue()
        controls = tap.chain.recorder.controls(queue, request_path)
        Thread(target=commands, args=(controls,), daemon=True).start()
    done = Event()
    # Console close asks the loop to stop and waits; the loop alone touches
    # streams, volumes and the journal.
    platform.on_stop(tap.stop_requested.set, done)
    stop = None
    try:
        tap.run(queue)
    except Problem as error:
        stop = error
    except KeyboardInterrupt:
        pass
    except Exception:
        logging.getLogger(__name__).exception("Live worker stopped on an unexpected error")
        stop = problem("sleight-live-windows-unexpected")
    finally:
        # The facts are the session's, taken before its streams close, and
        # said only once every volume has been dealt with.
        last = tap.facts()
        result = tap.close()
        done.set()
        if chain is None:
            tap.chain.recorder.close()
    if stop is None and result.left:
        stop = problem("sleight-live-windows-restore", left=result.left)
    elif stop is not None:
        # Rebuilt with what actually went back.
        detail = {"left": result.left}
        stop = remade(stop, detail)
    if stop is not None:
        stop.final = True
        last["problem"] = stop.document()
    elif last["problem"] and not last["problem"].get("final"):
        last["problem"] = None
    say_safely(output, "report", json.dumps(last, ensure_ascii=False))
    return 1 if stop is not None else 0


def remade(found, detail):
    """The same problem, its state now saying what went back."""
    if found.code in ("sleight-live-windows-build", "sleight-live-windows-busy"):
        return found
    kept = getattr(found, "detail", None) or {}
    try:
        return problem(found.code, **{**kept, **detail})
    except KeyError:
        return found


# Windows Core Audio through ctypes -------------------------------------------
#
# Raw vtable calls, no comtypes: nothing to install and nothing apartment-bound
# that a Qt thread could disagree with. Indices follow mmdeviceapi.h,
# audiopolicy.h and audioclient.h.

class Wasapi:  # pragma: no cover - needs Windows
    def __init__(self):
        import ctypes
        import uuid
        from ctypes import (POINTER, WINFUNCTYPE, Structure, byref, c_float, c_int, c_long, c_longlong,
                            c_ubyte, c_uint, c_ulong, c_ushort, c_void_p, c_wchar_p, cast, sizeof)
        self.c = ctypes
        self.T = dict(POINTER=POINTER, WINFUNCTYPE=WINFUNCTYPE, byref=byref, c_float=c_float, c_int=c_int,
                      c_long=c_long, c_longlong=c_longlong, c_uint=c_uint, c_ulong=c_ulong, c_void_p=c_void_p,
                      c_wchar_p=c_wchar_p, cast=cast, sizeof=sizeof)

        class GUID(Structure):
            _fields_ = [("a", c_ulong), ("b", c_ushort), ("c", c_ushort), ("d", c_ubyte * 8)]

        def guid(text):
            return GUID.from_buffer_copy(uuid.UUID(text).bytes_le)

        class BlobVariant(Structure):
            _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                        ("size", c_ulong), ("data", c_void_p)]

        class Variant(Structure):
            _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                        ("value", c_void_p), ("extra", c_void_p)]

        class LoopbackParams(Structure):
            _fields_ = [("kind", c_int), ("pid", c_ulong), ("mode", c_int)]

        class WaveFormat(Structure):
            _pack_ = 1
            _fields_ = [("tag", c_ushort), ("channels", c_ushort), ("rate", c_ulong), ("bytes", c_ulong),
                        ("align", c_ushort), ("bits", c_ushort), ("extra", c_ushort)]

        class PropertyKey(Structure):
            _fields_ = [("fmtid", GUID), ("pid", c_ulong)]

        class ProcessEntry(Structure):
            _fields_ = [("size", c_ulong), ("usage", c_ulong), ("pid", c_ulong), ("heap", c_void_p),
                        ("module", c_ulong), ("threads", c_ulong), ("parent", c_ulong), ("priority", c_long),
                        ("flags", c_ulong), ("exe", ctypes.c_wchar * 260)]

        self.GUID, self.guid = GUID, guid
        self.BlobVariant, self.Variant, self.LoopbackParams = BlobVariant, Variant, LoopbackParams
        self.WaveFormat, self.ProcessEntry = WaveFormat, ProcessEntry
        self.IID_IAudioClient = guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
        self.IID_IAudioCaptureClient = guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
        self.IID_IAudioRenderClient = guid("F294ACFC-3146-4483-A7BF-ADDCA7C260E2")
        self.IID_IAudioSessionManager2 = guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
        self.IID_IAudioSessionControl2 = guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
        self.IID_ISimpleAudioVolume = guid("87CE5498-68D6-44E5-9215-6DA47EF883D8")
        self.IID_IMMDeviceEnumerator = guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
        self.CLSID_MMDeviceEnumerator = guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
        self.PKEY_FriendlyName = PropertyKey(guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)
        self.context = guid("5C1F4B2E-8E0A-4C7B-9B57-51E1647A0A3D")
        self.ole32 = ctypes.WinDLL("ole32")
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.mmdevapi = ctypes.WinDLL("Mmdevapi")
        self.ole32.CoTaskMemFree.argtypes = [c_void_p]
        self.ole32.CoInitializeEx.argtypes = [c_void_p, c_ulong]
        self.ole32.CoInitializeEx.restype = c_long
        hr = self.ole32.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
        if hr < 0 and hr & 0xFFFFFFFF != 0x80010106:
            raise AudioError(hr, "CoInitializeEx")
        self.ole32.CoCreateInstance.argtypes = [c_void_p, c_void_p, c_ulong, c_void_p, c_void_p]
        self.ole32.CoCreateInstance.restype = c_long
        self.ole32.PropVariantClear.argtypes = [c_void_p]
        self.kernel32.CreateEventW.restype = c_void_p
        self.kernel32.CreateEventW.argtypes = [c_void_p, c_int, c_int, c_wchar_p]
        self.kernel32.CloseHandle.argtypes = [c_void_p]
        self.kernel32.CreateToolhelp32Snapshot.restype = c_void_p
        self.kernel32.CreateToolhelp32Snapshot.argtypes = [c_ulong, c_ulong]
        self.kernel32.Process32FirstW.argtypes = [c_void_p, c_void_p]
        self.kernel32.Process32NextW.argtypes = [c_void_p, c_void_p]
        self.activate = self.mmdevapi.ActivateAudioInterfaceAsync
        self.activate.argtypes = [c_wchar_p, c_void_p, c_void_p, c_void_p, c_void_p]
        self.activate.restype = c_long
        enumerator = c_void_p()
        self.check(self.ole32.CoCreateInstance(byref(self.CLSID_MMDeviceEnumerator), None, 23,
                                               byref(self.IID_IMMDeviceEnumerator), byref(enumerator)),
                   "CoCreateInstance")
        self.enumerator = enumerator
        self.build = sys.getwindowsversion().build
        self.own = {os.getpid(), os.getppid()}
        self.handlers = []
        self.queue = SimpleQueue()
        self.session_watch = None
        self.IID_IAudioMeterInformation = guid("C02216F6-8C67-4B5B-9D00-D008E73E0064")
        self.console_handler = None
        self.watch_console()
        try:
            avrt = ctypes.WinDLL("avrt")
            avrt.AvSetMmThreadCharacteristicsW.argtypes = [c_wchar_p, c_void_p]
            avrt.AvSetMmThreadCharacteristicsW("Pro Audio", byref(c_ulong()))
        except (OSError, AttributeError):
            pass

    # COM plumbing

    def check(self, hr, what):
        if hr < 0:
            raise AudioError(hr, what)
        return hr

    def call(self, pointer, index, argtypes, *args, restype=None, what="COM call"):
        T = self.T
        address = pointer.value if isinstance(pointer, T["c_void_p"]) else pointer
        vtable = T["cast"](address, T["POINTER"](T["c_void_p"]))[0]
        function = T["cast"](vtable, T["POINTER"](T["c_void_p"]))[index]
        prototype = T["WINFUNCTYPE"](restype or T["c_long"], T["c_void_p"], *argtypes)
        result = prototype(function)(address, *args)
        if restype is None:
            self.check(result, what)
        return result

    def release(self, pointer):
        if pointer and (pointer.value if hasattr(pointer, "value") else pointer):
            self.call(pointer, 2, (), restype=self.T["c_ulong"])

    def query(self, pointer, iid):
        out = self.T["c_void_p"]()
        self.call(pointer, 0, (self.T["c_void_p"], self.T["c_void_p"]), self.T["byref"](iid),
                  self.T["byref"](out), what="QueryInterface")
        return out

    def text_out(self, pointer, index, what):
        out = self.T["c_void_p"]()
        self.call(pointer, index, (self.T["c_void_p"],), self.T["byref"](out), what=what)
        value = self.T["cast"](out, self.T["c_wchar_p"]).value or ""
        self.ole32.CoTaskMemFree(out)
        return value

    # Devices

    def default_device(self):
        T = self.T
        device = T["c_void_p"]()
        self.call(self.enumerator, 4, (T["c_int"], T["c_int"], T["c_void_p"]), 0, 1, T["byref"](device),
                  what="GetDefaultAudioEndpoint")
        try:
            return self.text_out(device, 5, "GetId"), self.friendly(device)
        finally:
            self.release(device)

    def friendly(self, device):
        T = self.T
        store = T["c_void_p"]()
        try:
            self.call(device, 4, (T["c_ulong"], T["c_void_p"]), 0, T["byref"](store), what="OpenPropertyStore")
            value = self.Variant()
            self.call(store, 5, (T["c_void_p"], T["c_void_p"]), T["byref"](self.PKEY_FriendlyName),
                      T["byref"](value), what="GetValue")
            name = T["cast"](value.value, T["c_wchar_p"]).value if value.vt == 31 else ""
            self.ole32.PropVariantClear(T["byref"](value))
            return name or ""
        except AudioError:
            return ""
        finally:
            self.release(store)

    def devices(self):
        T = self.T
        collection, count = T["c_void_p"](), T["c_uint"]()
        self.call(self.enumerator, 3, (T["c_int"], T["c_ulong"], T["c_void_p"]), 0, 1,
                  T["byref"](collection), what="EnumAudioEndpoints")
        self.call(collection, 3, (T["c_void_p"],), T["byref"](count), what="GetCount")
        found = []
        for index in range(count.value):
            device = T["c_void_p"]()
            self.call(collection, 4, (T["c_uint"], T["c_void_p"]), index, T["byref"](device), what="Item")
            found.append((self.text_out(device, 5, "GetId"), device))
        self.release(collection)
        return found

    def open_device(self, device_id):
        T = self.T
        device = T["c_void_p"]()
        self.call(self.enumerator, 5, (T["c_wchar_p"], T["c_void_p"]), device_id, T["byref"](device),
                  what="GetDevice")
        return device

    # Sessions

    def sessions(self, device_id):
        """Render sessions on one endpoint, or on every active one for None."""
        if device_id is None:
            found = []
            for _, device in self.devices():
                found.extend(self.device_sessions(device))
                self.release(device)
            return found
        device = self.open_device(device_id)
        try:
            return self.device_sessions(device)
        finally:
            self.release(device)

    def device_sessions(self, device):
        T = self.T
        manager, listing, count = T["c_void_p"](), T["c_void_p"](), T["c_int"]()
        self.call(device, 3, (T["c_void_p"], T["c_ulong"], T["c_void_p"], T["c_void_p"]),
                  T["byref"](self.IID_IAudioSessionManager2), 23, None, T["byref"](manager), what="Activate")
        try:
            self.call(manager, 5, (T["c_void_p"],), T["byref"](listing), what="GetSessionEnumerator")
            self.call(listing, 3, (T["c_void_p"],), T["byref"](count), what="GetCount")
            names = self.process_names()
            found = []
            for index in range(count.value):
                control = T["c_void_p"]()
                self.call(listing, 4, (T["c_int"], T["c_void_p"]), index, T["byref"](control), what="GetSession")
                try:
                    found.append(WasapiSession(self, control, names))
                except AudioError:
                    pass
                finally:
                    self.release(control)
            return found
        finally:
            self.release(listing)
            self.release(manager)

    def foreign(self, device_id):
        """Processes audible on another output, which their capture would carry."""
        pids = set()
        for other, device in self.devices():
            if other != device_id:
                for session in self.device_sessions(device):
                    try:
                        if session.state == 1 and not session.muted and session.volume() > 0:
                            pids.add(session.pid)
                    except OSError:
                        pass
            self.release(device)
        return pids

    def snapshot(self):
        T = self.T
        handle = self.kernel32.CreateToolhelp32Snapshot(2, 0)
        entries = {}
        if not handle or handle == T["c_void_p"](-1).value:
            return entries
        entry = self.ProcessEntry()
        entry.size = T["sizeof"](self.ProcessEntry)
        ok = self.kernel32.Process32FirstW(handle, T["byref"](entry))
        while ok:
            entries[entry.pid] = (entry.parent, entry.exe)
            ok = self.kernel32.Process32NextW(handle, T["byref"](entry))
        self.kernel32.CloseHandle(handle)
        return entries

    def parents(self):
        return {pid: parent for pid, (parent, _) in self.snapshot().items()}

    def process_names(self):
        return {pid: Path(exe).stem for pid, (_, exe) in self.snapshot().items()}

    # Streams

    def float_format(self, rate):
        return self.WaveFormat(3, 2, rate, rate * 8, 8, 32, 0)

    def capture(self, pid, rate):
        return WasapiCapture(self, pid, rate)

    def output(self, device_id):
        return WasapiOutput(self, device_id)

    def sleep(self, seconds):
        sleep(seconds)

    def thread_init(self):
        """A thread that calls Core Audio joins the multithreaded apartment first."""
        self.ole32.CoInitializeEx(None, 0)

    def names(self):
        return self.process_names()

    # Notifications. Callbacks run on Windows' threads: they only queue an
    # event for the loop and never call back into Core Audio.

    def events(self):
        found = []
        while True:
            try:
                found.append(self.queue.get_nowait())
            except Empty:
                return found

    def watch_sessions(self, device_id):
        T = self.T
        self.unwatch_sessions()
        device = self.open_device(device_id)
        manager, listing = T["c_void_p"](), T["c_void_p"]()
        try:
            self.call(device, 3, (T["c_void_p"], T["c_ulong"], T["c_void_p"], T["c_void_p"]),
                      T["byref"](self.IID_IAudioSessionManager2), 23, None, T["byref"](manager), what="Activate")
            # Microsoft's sample asks for the enumerator before registering.
            self.call(manager, 5, (T["c_void_p"],), T["byref"](listing), what="GetSessionEnumerator")
            self.release(listing)
            handler = ComObject(self, {"641DD20B-4D41-49CC-ABA3-174B9477BB08"}, [
                ((T["c_void_p"],), lambda _this, _control: self.queue.put(("created",)) or 0)])
            self.call(manager, 6, (T["c_void_p"],), handler.pointer, what="RegisterSessionNotification")
            self.session_watch = (manager, handler)
        except AudioError:
            self.release(manager)
        finally:
            self.release(device)

    def unwatch_sessions(self):
        watch = getattr(self, "session_watch", None)
        if watch:
            manager, handler = watch
            try:
                self.call(manager, 7, (self.T["c_void_p"],), handler.pointer, what="UnregisterSessionNotification")
            except AudioError:
                pass
            self.release(manager)
        self.session_watch = None

    def watch(self, session):
        session.watch()

    def unwatch(self, session):
        session.unwatch()

    # Exits other than stdin closing

    def on_stop(self, stop, done):
        self.stop, self.done = stop, done

    def watch_console(self):
        T = self.T
        prototype = T["WINFUNCTYPE"](T["c_int"], T["c_ulong"])

        def handler(_kind):
            # Console close, logoff or shutdown run this on a thread of their
            # own. Ask the live loop to stop, then wait while it puts the
            # volumes back; Windows allows about five seconds.
            if self.stop is not None:
                self.stop()
                self.done.wait(4.5)
            return 0

        self.stop = self.done = None
        self.console_handler = prototype(handler)
        self.kernel32.SetConsoleCtrlHandler(self.console_handler, 1)


class WasapiSession:  # pragma: no cover - needs Windows
    def __init__(self, api, control, names):
        T = api.T
        self.api = api
        self.control = api.query(control, api.IID_IAudioSessionControl2)
        self.simple = api.query(control, api.IID_ISimpleAudioVolume)
        state, pid = T["c_int"](), T["c_ulong"]()
        api.call(self.control, 3, (T["c_void_p"],), T["byref"](state), what="GetState")
        self.state = state.value
        self.key = api.text_out(self.control, 12, "GetSessionIdentifier")
        self.instance = api.text_out(self.control, 13, "GetSessionInstanceIdentifier")
        # A session shared by several processes answers with a success code and no pid.
        shared = api.call(self.control, 14, (T["c_void_p"],), T["byref"](pid), restype=T["c_long"])
        api.check(shared, "GetProcessId")
        # AUDCLNT_S_NO_SINGLE_PROCESS still fills in the creator's pid, but the
        # session is shared by others outside its tree. Pid 0 leaves it alone.
        self.pid = 0 if shared & 0xFFFFFFFF == 0x0889000D else pid.value
        self.system = api.call(self.control, 15, (), restype=T["c_long"]) == 0
        self.name = names.get(self.pid, "system sounds" if self.system else "an app")
        muted = T["c_int"]()
        api.call(self.simple, 6, (T["c_void_p"],), T["byref"](muted), what="GetMute")
        self.muted = bool(muted.value)
        self.meter = None
        self.sink = None

    def peak(self):
        """This session's own peak meter, or None where it has none."""
        T = self.api.T
        if self.meter is None:
            try:
                self.meter = self.api.query(self.control, self.api.IID_IAudioMeterInformation)
            except AudioError:
                self.meter = False
        if not self.meter:
            return None
        value = T["c_float"]()
        self.api.call(self.meter, 3, (T["c_void_p"],), T["byref"](value), what="GetPeakValue")
        return value.value

    def watch(self):
        """Volume and mute changes by anyone else arrive as events."""
        api, T = self.api, self.api.T
        if self.sink is not None:
            return
        instance = self.instance
        ours = bytes(api.context)

        def volume_changed(_this, value, muted, context):
            mine = bool(context) and api.c.string_at(context, 16) == ours
            api.queue.put(("volume", instance, float(value), bool(muted), mine))
            return 0

        def state_changed(_this, state):
            api.queue.put(("created",))
            return 0
        nothing = lambda *_: 0
        self.sink = ComObject(api, {"24918ACC-64B3-37C1-8CA9-74A66E9957A8"}, [
            ((T["c_void_p"], T["c_void_p"]), nothing),                               # OnDisplayNameChanged
            ((T["c_void_p"], T["c_void_p"]), nothing),                               # OnIconPathChanged
            ((T["c_float"], T["c_int"], T["c_void_p"]), volume_changed),             # OnSimpleVolumeChanged
            ((T["c_ulong"], T["c_void_p"], T["c_ulong"], T["c_void_p"]), nothing),   # OnChannelVolumeChanged
            ((T["c_void_p"], T["c_void_p"]), nothing),                               # OnGroupingParamChanged
            ((T["c_int"],), state_changed),                                          # OnStateChanged
            ((T["c_int"],), state_changed),                                          # OnSessionDisconnected
        ])
        try:
            api.call(self.control, 10, (T["c_void_p"],), self.sink.pointer, what="RegisterAudioSessionNotification")
        except AudioError:
            self.sink = None

    def unwatch(self):
        if self.sink is not None:
            try:
                self.api.call(self.control, 11, (self.api.T["c_void_p"],), self.sink.pointer,
                              what="UnregisterAudioSessionNotification")
            except AudioError:
                pass
            self.sink = None

    def volume(self):
        T = self.api.T
        value = T["c_float"]()
        self.api.call(self.simple, 4, (T["c_void_p"],), T["byref"](value), what="GetMasterVolume")
        return value.value

    def set_volume(self, value):
        T = self.api.T
        self.api.call(self.simple, 3, (T["c_float"], T["c_void_p"]), float(value), T["byref"](self.api.context),
                      what="SetMasterVolume")

    def __del__(self):
        try:
            self.unwatch()
            if self.meter:
                self.api.release(self.meter)
            self.api.release(self.simple)
            self.api.release(self.control)
        except Exception:  # noqa: S110 - a finalizer has no one to tell
            pass


class ComObject:  # pragma: no cover - needs Windows
    """A COM object written out by hand: IUnknown, IAgileObject and given methods.

    Reference counts are fixed and every object lives as long as the process,
    so Windows may call or release it at any time. The audio service refuses
    a handler that is not agile.
    """

    def __init__(self, api, iids, methods):
        import uuid
        c, T = api.c, api.T
        QI = T["WINFUNCTYPE"](T["c_long"], T["c_void_p"], T["c_void_p"], T["POINTER"](T["c_void_p"]))
        REF = T["WINFUNCTYPE"](T["c_ulong"], T["c_void_p"])
        prototypes = [T["WINFUNCTYPE"](T["c_long"], T["c_void_p"], *args) for args, _ in methods]
        accepted = {uuid.UUID(text).bytes_le for text in iids} | {
            uuid.UUID("00000000-0000-0000-C000-000000000046").bytes_le,  # IUnknown
            uuid.UUID("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90").bytes_le}  # IAgileObject

        class Table(c.Structure):
            _fields_ = [("query", QI), ("addref", REF), ("release", REF)] + [
                (f"m{index}", prototype) for index, prototype in enumerate(prototypes)]

        class Object(c.Structure):
            _fields_ = [("table", T["POINTER"](Table))]

        def query(this, iid, out):
            if c.string_at(iid, 16) in accepted:
                out[0] = this
                return 0
            out[0] = None
            return -2147467262  # E_NOINTERFACE

        def guarded(function):
            def call(*args):
                try:
                    return function(*args) or 0
                except Exception:
                    return 0
            return call

        self.table = Table(QI(query), REF(lambda _this: 1), REF(lambda _this: 1),
                           *[prototype(guarded(function)) for prototype, (_, function) in zip(prototypes, methods)])
        self.object = Object(c.pointer(self.table))
        self.pointer = T["c_void_p"](c.addressof(self.object))
        api.handlers.append(self)


class CompletionHandler:  # pragma: no cover - needs Windows
    """IActivateAudioInterfaceCompletionHandler."""

    def __init__(self, api):
        T = api.T
        self.done = Event()
        self.object = ComObject(api, {"41D949AB-9862-444A-80F6-C261334DA5EB"}, [
            ((T["c_void_p"],), lambda _this, _operation: self.done.set())])
        self.pointer = self.object.pointer


class WasapiCapture:  # pragma: no cover - needs Windows
    def __init__(self, api, pid, rate):
        T = api.T
        self.api = api
        self.client = self.service = None
        params = api.LoopbackParams(1, pid, 0)  # PROCESS_LOOPBACK, INCLUDE_TARGET_PROCESS_TREE
        variant = api.BlobVariant(65, 0, 0, 0, T["sizeof"](params), api.c.addressof(params))  # VT_BLOB
        handler = CompletionHandler(api)
        # The system may release the handler after this returns; keep it for the process.
        api.handlers.append(handler)
        operation = T["c_void_p"]()
        api.check(api.activate("VAD\\Process_Loopback", T["byref"](api.IID_IAudioClient), T["byref"](variant),
                               handler.pointer, T["byref"](operation)), "ActivateAudioInterfaceAsync")
        try:
            if not handler.done.wait(3):
                raise AudioError(TIMEOUT, "process loopback activation")
            result, unknown = T["c_long"](), T["c_void_p"]()
            api.call(operation, 3, (T["c_void_p"], T["c_void_p"]), T["byref"](result), T["byref"](unknown),
                     what="GetActivateResult")
            api.check(result.value, "process loopback activation")
        finally:
            api.release(operation)
        self.client = api.query(unknown, api.IID_IAudioClient)
        api.release(unknown)
        fmt = api.float_format(rate)
        # LOOPBACK | EVENTCALLBACK | AUTOCONVERTPCM | SRC_DEFAULT_QUALITY, 200 ms.
        # Process loopback refuses NOPERSIST.
        api.call(self.client, 3, (T["c_int"], T["c_ulong"], T["c_longlong"], T["c_longlong"], T["c_void_p"],
                                  T["c_void_p"]),
                 0, 0x00020000 | 0x00040000 | 0x80000000 | 0x08000000, 2_000_000, 0, T["byref"](fmt), None,
                 what="Initialize capture")
        # Start refuses without an event, though packets are polled.
        self.event = api.kernel32.CreateEventW(None, 0, 0, None)
        api.call(self.client, 13, (T["c_void_p"],), self.event, what="SetEventHandle")
        self.service = T["c_void_p"]()
        api.call(self.client, 14, (T["c_void_p"], T["c_void_p"]), T["byref"](api.IID_IAudioCaptureClient),
                 T["byref"](self.service), what="GetService capture")
        volume = T["c_void_p"]()
        try:
            api.call(self.client, 14, (T["c_void_p"], T["c_void_p"]), T["byref"](api.IID_ISimpleAudioVolume),
                     T["byref"](volume), what="GetService volume")
            api.call(volume, 3, (T["c_float"], T["c_void_p"]), 1.0, None, what="SetMasterVolume capture")
        except AudioError:
            pass
        finally:
            api.release(volume)
        api.call(self.client, 10, (), what="Start capture")

    def read(self):
        api, T = self.api, self.api.T
        packets = []
        size, data, frames, flags = T["c_uint"](), T["c_void_p"](), T["c_uint"](), T["c_ulong"]()
        api.call(self.service, 5, (T["c_void_p"],), T["byref"](size), what="GetNextPacketSize")
        while size.value:
            api.call(self.service, 3, (T["c_void_p"], T["c_void_p"], T["c_void_p"], T["c_void_p"], T["c_void_p"]),
                     T["byref"](data), T["byref"](frames), T["byref"](flags), None, None, what="GetBuffer")
            count = frames.value
            if flags.value & 2 or not data.value:  # AUDCLNT_BUFFERFLAGS_SILENT
                packets.append(np.zeros((count, 2), dtype=np.float32))
            else:
                packets.append(np.frombuffer(api.c.string_at(data.value, count * 8), dtype=np.float32)
                               .reshape(count, 2).copy())
            api.call(self.service, 4, (T["c_uint"],), count, what="ReleaseBuffer")
            api.call(self.service, 5, (T["c_void_p"],), T["byref"](size), what="GetNextPacketSize")
        return np.concatenate(packets) if packets else np.zeros((0, 2), dtype=np.float32)

    def close(self):
        api = self.api
        if self.client:
            try:
                api.call(self.client, 11, (), what="Stop capture")
            except AudioError:
                pass
        api.release(self.service)
        api.release(self.client)
        self.client = self.service = None
        if getattr(self, "event", None):
            api.kernel32.CloseHandle(self.event)
            self.event = None


class WasapiOutput:  # pragma: no cover - needs Windows
    def __init__(self, api, device_id):
        T = api.T
        self.api = api
        self.underruns = 0
        self.empty = False
        self.started = False
        device = api.open_device(device_id)
        self.client = T["c_void_p"]()
        try:
            api.call(device, 3, (T["c_void_p"], T["c_ulong"], T["c_void_p"], T["c_void_p"]),
                     T["byref"](api.IID_IAudioClient), 23, None, T["byref"](self.client), what="Activate output")
        finally:
            api.release(device)
        mix = T["c_void_p"]()
        api.call(self.client, 8, (T["c_void_p"],), T["byref"](mix), what="GetMixFormat")
        self.rate = api.WaveFormat.from_address(mix.value).rate
        api.ole32.CoTaskMemFree(mix)
        fmt = api.float_format(self.rate)
        # EVENTCALLBACK | NOPERSIST | AUTOCONVERTPCM | SRC_DEFAULT_QUALITY, 40 ms.
        api.call(self.client, 3, (T["c_int"], T["c_ulong"], T["c_longlong"], T["c_longlong"], T["c_void_p"],
                                  T["c_void_p"]),
                 0, 0x00040000 | 0x00080000 | 0x80000000 | 0x08000000, 400_000, 0, T["byref"](fmt), None,
                 what="Initialize output")
        self.event = api.kernel32.CreateEventW(None, 0, 0, None)
        api.call(self.client, 13, (T["c_void_p"],), self.event, what="SetEventHandle")
        size = T["c_uint"]()
        api.call(self.client, 4, (T["c_void_p"],), T["byref"](size), what="GetBufferSize")
        self.size = size.value
        self.target = min(self.size, int(self.rate * .03))
        self.service = T["c_void_p"]()
        api.call(self.client, 14, (T["c_void_p"], T["c_void_p"]), T["byref"](api.IID_IAudioRenderClient),
                 T["byref"](self.service), what="GetService render")
        self.write(np.zeros((self.target // 2, 2), dtype=np.float32))
        api.call(self.client, 10, (), what="Start output")
        self.started = True

    def space(self):
        T = self.api.T
        padding = T["c_uint"]()
        self.api.call(self.client, 6, (T["c_void_p"],), T["byref"](padding), what="GetCurrentPadding")
        if self.started and padding.value == 0:
            if not self.empty:
                self.underruns += 1
            self.empty = True
        else:
            self.empty = False
        return max(0, self.target - padding.value)

    def write(self, frames):
        api, T = self.api, self.api.T
        frames = np.clip(np.ascontiguousarray(frames, dtype=np.float32), -1, 1)
        count = frames.shape[0]
        if not count:
            return
        data = T["c_void_p"]()
        api.call(self.service, 3, (T["c_uint"], T["c_void_p"]), count, T["byref"](data), what="GetBuffer render")
        api.c.memmove(data.value, frames.ctypes.data, count * 8)
        api.call(self.service, 4, (T["c_uint"], T["c_ulong"]), count, 0, what="ReleaseBuffer render")

    def close(self):
        api = self.api
        if self.client:
            try:
                api.call(self.client, 11, (), what="Stop output")
            except AudioError:
                pass
        api.release(self.service)
        api.release(self.client)
        self.client = self.service = None
        if self.event:
            api.kernel32.CloseHandle(self.event)
            self.event = None


if __name__ == "__main__":
    from . import logbook
    logbook.start("sleight.windows_tap")
    raise SystemExit(run(sys.argv[1]))
