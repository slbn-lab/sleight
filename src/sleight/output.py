"""Playback negotiated with the current system audio device."""

from queue import Empty, Full, Queue
from threading import Event, Thread

import numpy as np
from pedalboard.io import StreamResampler
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from .level import Ceiling, Following, MonoMonitor
from .scene import Scene
from .wavefront import WavefrontMeter
from .worker import PLAYBACK_BLOCK, RATE, chunks, eased, edge

FORMATS = {
    QAudioFormat.SampleFormat.Float: (np.float32, 1),
    QAudioFormat.SampleFormat.Int32: (np.int32, 2147483647),
    QAudioFormat.SampleFormat.Int16: (np.int16, 32767),
}


def output_format(device):
    preferred = device.preferredFormat()
    for rate, sample in ((RATE, QAudioFormat.SampleFormat.Float),
                         (preferred.sampleRate(), QAudioFormat.SampleFormat.Float),
                         (preferred.sampleRate(), preferred.sampleFormat())):
        fmt = QAudioFormat()
        fmt.setSampleRate(rate)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(sample)
        if sample in FORMATS and device.isFormatSupported(fmt):
            return fmt
    return None


class Passage:
    """One looped source: fixed frames, or the dry passage through a running scene."""

    failed = False

    def __init__(self, frames, gain=1., controls=None):
        self.frames = np.ascontiguousarray(frames, dtype=np.float32)
        self.gain = self.target = float(gain)
        self.scene = Scene(RATE, tuple(controls)) if controls is not None and len(self.frames) else None
        # Ease the two ends of the loop so its seam cannot tick.
        self.edge = edge(len(self.frames))

    @property
    def length(self):
        return len(self.frames)

    def close(self):
        pass

    def prime(self, cursor):
        """Fill a new scene's delays with what was just heard, so its
        reflections and distant arrivals are present from its first sample."""
        if self.scene is not None:
            count = min(len(self.frames), self.scene.history_frames)
            index = (cursor - count + np.arange(count)) % len(self.frames)
            self.scene.process(self.frames[index].T.copy())

    def follows(self, frames, controls):
        return (self.scene is not None and controls is not None
                and self.frames.shape == np.shape(frames) and np.array_equal(self.frames, frames))

    def read(self, cursor, count):
        length = len(self.frames)
        index = (cursor + np.arange(count)) % length
        block = self.frames[index].T.copy()
        nearest = np.minimum(index, length - 1 - index)
        inside = nearest < len(self.edge)
        if inside.any():
            block[:, inside] *= self.edge[nearest[inside]]
        self.dry = block
        if self.scene is not None:
            block = self.scene.process(block)
        level = np.linspace(self.gain, self.target, count, dtype=np.float32)
        self.gain = self.target
        return block * level


class SongPassage:
    """The song from its start to the end through a running scene, begun
    again from the start when it ends.

    A thread decodes it a block at a time, about a second and a half ahead,
    so opening and seeking a long compressed file never holds up the window
    and the return to the start is queued before it is needed. With no
    whole-song render to measure, its level follows the loudness of both
    versions over half a second, as live playback does.
    """

    BLOCK = 8192
    AHEAD = 8
    length = 0

    def __init__(self, path, start, controls, bypass=False, match=True):
        self.path, self.start = path, start
        self.scene = Scene(RATE, tuple(controls))
        self.bypass, self.match = bypass, match
        self.failed = False
        # Seconds read() may wait for the decoder. Playback never waits; it
        # plays silence until the first blocks arrive.
        self.patience = 0.
        self.buffer = np.empty((2, 0), dtype=np.float32)
        self.following = Following(RATE, bypass)
        self.blocks = Queue(self.AHEAD)
        self.stopping = Event()
        Thread(target=self.decode, name="sleight song", daemon=True).start()

    def follows(self, frames, controls):
        return False

    def close(self):
        self.stopping.set()

    def put(self, item):
        while not self.stopping.is_set():
            try:
                self.blocks.put(item, timeout=.1)
                return
            except Full:
                continue

    def decode(self):
        try:
            while not self.stopping.is_set():
                played = False
                # eased() holds one block back and joins a short last block
                # to the one before, so the end fade is always whole.
                for block in eased(chunks(self.path, self.start, self.BLOCK)):
                    played = True
                    self.put(block)
                    if self.stopping.is_set():
                        return
                if not played:
                    raise ValueError("Nothing to play after the start")
        except Exception:
            # A file can fail partway through. Playback falls silent and says so.
            self.put(None)

    def fill(self, count):
        while self.buffer.shape[1] < count:
            try:
                block = self.blocks.get(timeout=self.patience) if self.patience else self.blocks.get_nowait()
            except Empty:
                return
            if block is None:
                self.failed = True
                self.close()
                return
            self.buffer = np.concatenate((self.buffer, block), axis=1)

    def read(self, cursor, count):
        if not self.failed:
            self.fill(count)
        dry = np.zeros((2, count), dtype=np.float32)
        ready = min(count, self.buffer.shape[1])
        dry[:, :ready], self.buffer = self.buffer[:, :ready], self.buffer[:, ready:]
        self.dry = dry
        return self.following.apply(dry, self.scene.process(dry), self.match, self.bypass)


class LoopOutput(QObject):
    waveFrame = Signal("QVariantList")

    # Qt's own ring buffer defaults to 250 ms and is written from this thread.
    # 80 ms rides out a slow frame and still lets a drag be heard as it moves.
    BUFFER = .08

    def __init__(self, on_problem, parent=None):
        super().__init__(parent)
        self.on_problem = on_problem
        self.cursor = 0
        self.passage = Passage(np.empty((0, 2), dtype=np.float32))
        self.leaving = None
        self.pending_controls = None
        self.carry = b""
        self.format = None
        self.sink = self.stream = self.resampler = None
        self.meter = WavefrontMeter(RATE)
        self.ceiling = Ceiling(RATE)
        self.monitor = MonoMonitor(RATE)
        self.noise = np.random.default_rng()
        self.timer = QTimer(self, interval=10)
        self.timer.timeout.connect(self.feed)
        self.devices = None

    @property
    def playing(self):
        return self.sink is not None

    def select(self, frames, gain=1., controls=None):
        """Play these frames at this gain. With controls they are the dry
        passage, and the scene runs as they play."""
        if self.passage.follows(frames, controls):
            self.passage.target = float(gain)
            self.configure(controls)
            return
        self.replace(Passage(frames, gain, controls))
        self.cursor %= max(1, self.passage.length)
        self.passage.prime(self.cursor)

    def replace(self, passage):
        self.pending_controls = None
        # Carry the listener across the change instead of cutting to it.
        if self.leaving is not None:
            self.leaving.close()
        self.leaving = self.passage if self.playing and (self.passage.length or isinstance(self.passage, SongPassage)) else None
        if self.leaving is None:
            self.passage.close()
        self.passage = passage

    def song(self, path, start, controls, bypass, match):
        """Play the song from start through the running scene until it ends."""
        if isinstance(self.passage, SongPassage) and (self.passage.path, self.passage.start) == (path, start):
            self.configure(controls)
            self.passage.bypass, self.passage.match = bypass, match
            return
        self.replace(SongPassage(path, start, controls, bypass, match))

    def configure(self, controls):
        # A burst of edits between audio blocks has one audible destination.
        # Keep the whole scene together and prime its history just once.
        if self.passage.scene is not None:
            self.pending_controls = tuple(controls)

    def render(self, count):
        if self.pending_controls is not None:
            self.passage.scene.configure(self.pending_controls)
            self.pending_controls = None
        block = self.passage.read(self.cursor, count)
        if self.leaving is not None:
            old = self.leaving.read(self.cursor, count)
            span = min(count, round(RATE * .012))
            rise = (np.arange(1, span + 1) / span).astype(np.float32)
            block[:, :span] = old[:, :span] + rise * (block[:, :span] - old[:, :span])
            self.leaving.close()
            self.leaving = None
        self.cursor = (self.cursor + count) % max(1, self.passage.length)
        limited = block * self.ceiling.envelope(abs(block).max(axis=0)).astype(np.float32)
        return self.monitor.process(limited)

    def encode(self, block):
        if self.resampler is not None:
            block = self.resampler.process(block)
        dtype, scale = FORMATS[self.format.sampleFormat()]
        samples = np.clip(block.T, -1, 1)
        if scale == 1:
            return np.ascontiguousarray(samples, dtype=dtype).tobytes()
        samples = samples.astype(np.float64) * scale
        if dtype is np.int16:
            # Triangular dither of one step keeps quiet tails free of distortion.
            samples += self.noise.random(samples.shape) - self.noise.random(samples.shape)
        return np.clip(np.rint(samples), -scale, scale).astype(dtype).tobytes()

    @property
    def ready(self):
        return isinstance(self.passage, SongPassage) or self.passage.length > 0

    def play(self):
        if not self.ready or self.playing:
            return
        # Editing and rendering a passage should not need a running audio server.
        if self.devices is None:
            self.devices = QMediaDevices(self)
            self.devices.audioOutputsChanged.connect(self.follow_default)
        device = self.devices.defaultAudioOutput()
        fmt = None if device.isNull() else output_format(device)
        if fmt is None:
            self.on_problem()
            return
        self.format = fmt
        self.resampler = StreamResampler(RATE, fmt.sampleRate(), 2) if fmt.sampleRate() != RATE else None
        self.carry = b""
        if self.leaving is not None:
            self.leaving.close()
        self.leaving = None
        self.meter = WavefrontMeter(RATE)
        self.ceiling = Ceiling(RATE)
        self.sink = QAudioSink(device, fmt, self)
        self.sink.setBufferSize(round(self.BUFFER * fmt.sampleRate()) * fmt.bytesPerFrame())
        self.stream = self.sink.start()
        if self.stream is None:
            self.stop()
            self.on_problem()
            return
        self.timer.start()
        self.feed()

    def stop(self):
        self.timer.stop()
        if self.sink is not None:
            self.sink.stop()
            self.sink.deleteLater()
        self.stream = self.sink = self.resampler = None

    def follow_default(self):
        if self.playing:
            self.stop()
            self.play()

    def feed(self):
        if self.stream is None or not self.ready:
            return
        size = self.format.bytesPerFrame()
        room = self.sink.bytesFree() // size - len(self.carry) // size
        # Leave a few frames for the resampler's rounding.
        count = min(PLAYBACK_BLOCK, int((room - 8) * RATE / self.format.sampleRate()))
        if count >= 32:
            block = self.render(count)
            self.carry += self.encode(block)
            if self.passage.failed:
                self.stop()
                self.on_problem("song")
                return
            frame = self.meter.visual_frame(self.passage.dry, block, self.passage)
            if frame is not None:
                self.waveFrame.emit([float(value) for value in frame])
        if not self.carry:
            return
        sent = self.stream.write(self.carry)
        if sent < 0:
            self.stop()
            self.on_problem()
        else:
            self.carry = self.carry[sent:]
