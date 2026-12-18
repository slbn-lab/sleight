"""Real-time scene processing and loudness comparison."""

import io
import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic

import numpy as np

from . import protocol
from .level import Ceiling, MonoMonitor, follower, k_weighting
from .binaural import HEADS
from .preset import UNIFIED_SCENE, Preset, unified_controls, valid_matrix
from .scene import Scene
from .recording import Recorder
from .wavefront import WavefrontMeter
from .worker import BLOCK, RATE


def scene_takes(values):
    """Whether ``values`` is a scene control tuple a valid preset could give.

    The reverse of ``Preset.scene_controls``, by length, checked by
    ``Preset.read`` so the live chain accepts exactly what a preset may hold.
    """
    if not values or not all(protocol.number(v) for v in values):
        return False
    if values[0] == UNIFIED_SCENE:
        try:
            unified_controls(values)
        except ValueError:
            return False
        return True
    if values[0] == -1:
        return len(values) == 3 and 0 <= values[1] <= 1 and (values[2] == 0 or 20 <= values[2] <= 20000)
    if values[0] == -5:
        if len(values) not in (15, 16, 27, 28) or not valid_matrix(values[1:9]):
            return False
        values = (-2, *values[9:])
    scaled = values[0] == -3
    if (scaled or values[0] == -4) and (len(values) != 28 or len(set(values[-12:-6])) != 1 or len(set(values[-6:])) != 1):
        return False
    if values[0] == -4 and values[11] != values[-1]:
        return False
    if values[0] in (-2, -3, -4):
        if len(values) < 7 or values[1] not in (0, 1) or not -25 <= values[2] <= 20:
            return False
        values = values[3:]
    extra = dict(version=10, walls=[], scaled_room=scaled, widening=True, placement=True, reflections=True, reflection_db=0.)
    if len(values) >= 16:
        extra["walls"] = list(values[-12:])
        values = values[:-12]
    names = ["breadth", "room", "low_bypass_hz", "position"]
    fields = {"binaural": len(values) >= 8, "softness": 0.0, "head": "d1"}
    if len(values) not in (4, 5, 8, 9, 10, 11, 13):
        return False
    if len(values) >= 8:
        names += ["azimuth", "elevation", "distance", "focus"]
    if len(values) in (5, 9, 10, 11, 13):
        names.append("softness")
    fields.update(zip(names, values))
    if len(values) >= 11:
        fields["width_order"] = values[10]
    if len(values) == 13:
        fields["stereo_width"], fields["emitter_angle"] = values[11:]
    if len(values) >= 10:
        index = values[9]
        if not (type(index) is int and (0 if len(values) >= 11 else 1) <= index < len(HEADS)):
            return False
        fields["head"] = list(HEADS)[index]
    try:
        Preset.read({**Preset().document(), **fields, **extra})
    except ValueError:
        return False
    return True


class LiveChain:
    def __init__(self, preset):
        self.scene = Scene(RATE, preset.scene_controls())
        self.bypass = False
        self.match = False
        self.weights = [k_weighting(), k_weighting()]
        self.powers = np.zeros(2)
        self.levels = np.ones(2)
        self.ceiling = Ceiling(RATE)
        self.monitor = MonoMonitor(RATE)
        self.recorder = Recorder()

    def ready(self):
        print("ready", flush=True)

    def handle(self, command):
        self.monitor.held = command.get("mono", self.monitor.held)
        self.match = command.get("match", self.match)
        self.bypass = command.get("bypass", self.bypass)
        if "scene" in command and scene_takes(tuple(command["scene"])):
            self.scene.configure(tuple(command["scene"]))

    def process(self, dry):
        wet = self.scene.process(dry)
        if wet.shape != dry.shape or not np.isfinite(wet).all():
            raise ValueError("Invalid live output")
        # Follow the loudness of both signals even during bypass, with the
        # BS.1770 weighting. Attenuate only, over half a second.
        n = dry.shape[1]
        power = np.array([np.mean(weight.process(x, RATE, reset=False).astype("f8") ** 2)
                          for weight, x in zip(self.weights, (dry, wet))])
        self.powers += (power - self.powers) * follower(n, .5, RATE)
        target = np.ones(2)
        if self.match and self.powers.min() > 1e-10:
            target = np.sqrt(self.powers.min() / self.powers)
        gains = self.levels + (target - self.levels) * follower(n, .05, RATE)
        ramps = [np.linspace(a, b, n) for a, b in zip(self.levels, gains)]
        self.levels = gains
        # One ceiling protects both sides of the comparison, so switching
        # between them never changes the trim.
        trim = self.ceiling.envelope(np.maximum(*(abs(x).max(axis=0) * ramp
                                                  for x, ramp in zip((dry, wet), ramps))))
        index = 0 if self.bypass else 1
        limited = (dry, wet)[index] * (ramps[index] * trim).astype("f4")
        self.recorder.push(limited)
        return self.monitor.process(limited)


def pending_controls(queue):
    # The UI sends complete control snapshots. A device swap travels separately.
    latest = {}
    while True:
        try:
            command = queue.get_nowait()
        except Empty:
            return latest
        if command is None:
            return None
        latest.update(command)


class LiveTiming:
    def __init__(self, frames=BLOCK):
        self.frames = frames
        self.edits = 0
        self.slow = 0
        self.last_slow = "none"
        self.reported = None
        self.next_report = 0

    def record(self, started, edited, underruns=-1):
        now = monotonic()
        self.edits += int(edited)
        if now - started > self.frames / RATE:
            self.slow += 1
            self.last_slow = "adjusting" if edited else "steady"
        state = (self.edits, self.slow, self.last_slow, underruns)
        if state != self.reported and now >= self.next_report:
            print("timing", *state, flush=True)
            self.reported = state
            self.next_report = now + 0.25


def playback_events(stderr, events):
    # pacat prints timing updates with carriage returns and event lines with LF.
    with io.TextIOWrapper(stderr, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if line.startswith("Stream underrun."):
                events.put(1)


def pcm(exit_stack, program, target, direction, events=None):
    flags = {"stdin": subprocess.PIPE} if direction == "--playback" else {"stdout": subprocess.PIPE}
    options = []
    if events is not None:
        options.append("--verbose")
        flags.update(stderr=subprocess.PIPE, env={**os.environ, "LC_ALL": "C"})
    # Ask for exactly one stereo float block. Rounding up to 12 ms
    # periodically delivers two blocks together instead of one per read.
    latency = f"--latency={BLOCK * 8}" if direction == "--record" else "--latency-msec=32"
    proc = subprocess.Popen([program, *options, direction, "--raw", "--format=float32le",
                             f"--rate={RATE}", "--channels=2", latency,
                             f"--device={target}", "--client-name=sleight", "--property=node.dont-move=true"], **flags)
    if events is not None:
        Thread(target=playback_events, args=(proc.stderr, events), daemon=True).start()
    exit_stack.callback(stop, proc)
    return proc


def stop(process):
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def commands(queue, capture, finished):
    for command in protocol.controls(sys.stdin.buffer):
        queue.put(command)
    finished.set()
    if capture is not None:
        stop(capture)


def work(path, sink, target):
    request = json.loads(Path(path).read_text(encoding="utf-8"))
    preset = Preset.read(request["preset"])
    chain = LiveChain(preset)
    queue = SimpleQueue()
    native = request.get("transport") == "native"
    timing = LiveTiming(RATE // 100 if native else BLOCK)
    example = None
    if request.get("example"):
        from .device_input import ExampleInput
        example = ExampleInput()
    meter = WavefrontMeter(RATE)
    events = SimpleQueue()
    underruns = 0
    with ExitStack() as capture_stack, ExitStack() as playback_stack:
        capture_stack.callback(chain.recorder.close)
        bridge = incoming = None
        if native:
            from .native_filter import NativeFilter
            bridge = capture_stack.enter_context(NativeFilter(sink))
        else:
            incoming = pcm(capture_stack, "parec", sink + ".monitor", "--record")
            outgoing = pcm(playback_stack, "pacat", target, "--playback", events)
        finished = Event()
        Thread(target=commands, args=(chain.recorder.controls(queue, path), incoming, finished), daemon=True).start()
        chain.ready()
        while not finished.is_set():
            if native:
                dry = bridge.read()
                if dry is None:
                    continue
            else:
                data = incoming.stdout.read(BLOCK * 8)
                if len(data) != BLOCK * 8:
                    return
                dry = np.frombuffer(data, dtype="<f4").reshape(BLOCK, 2).T.copy()
            if example:
                dry = example.read(dry.shape[1])
            command = pending_controls(queue)
            if command is None:
                return
            if not native and "target" in command:
                playback_stack.close()
                outgoing = pcm(playback_stack, "pacat", command.pop("target"), "--playback", events)
            while not events.empty():
                underruns += events.get_nowait()
            started = monotonic()
            if command:
                chain.handle(command)
            output = chain.process(dry)
            meter.publish(dry, output, chain)
            if native:
                underruns = bridge.write(output)
            timing.record(started, bool(command), underruns)
            if native:
                continue
            outgoing.stdin.write(np.ascontiguousarray(output.T, dtype="<f4").tobytes())
            outgoing.stdin.flush()


if __name__ == "__main__":
    from . import logbook
    logbook.start("sleight.live_worker")
    work(*sys.argv[1:4])
