"""One stereo take at a time, written outside the live processing loop."""

import logging
import wave
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread

import numpy as np

from .preset import write_json
from .worker import RATE

# RIFF uses a 32-bit size. Leave room for the header.
MAX_FRAMES = (2**32 - 64) // 6


def pcm24(block):
    samples = np.rint(block.T * 8388608).clip(-8388608, 8388607)
    return np.ascontiguousarray(samples, dtype="<i4").view("u1").reshape(-1, 4)[:, :3].tobytes()


class Take:
    def __init__(self, folder, receipt, name):
        self.path = Path(folder) / (name + ".wav")
        self.receipt = receipt
        self.blocks = Queue(maxsize=256)
        self.ended = Event()
        self.overflow = False
        self.finished = False
        self.writer = Thread(target=self.write, daemon=True)
        self.writer.start()

    def push(self, block):
        # LiveChain owns a fresh limited array on every call.
        if not self.ended.is_set():
            try:
                self.blocks.put_nowait(block)
            except Full:
                self.overflow = True
                self.ended.set()

    def write(self):
        frames = 0
        result = "empty"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("xb") as raw, wave.open(raw, "wb") as wav:
                wav.setparams((2, 3, RATE, 0, "NONE", ""))
                while not self.ended.is_set() or not self.blocks.empty():
                    try:
                        block = self.blocks.get(timeout=.05)
                    except Empty:
                        continue
                    if frames + block.shape[1] > MAX_FRAMES:
                        result = "limit"
                        break
                    wav.writeframes(pcm24(block))
                    if not frames or frames // RATE != (frames + block.shape[1]) // RATE:
                        raw.flush()
                        write_json(self.receipt, {"state": "recording", "frames": frames + block.shape[1]})
                    frames += block.shape[1]
                    result = "saved"
            if not frames:
                self.path.unlink()
            if self.overflow:
                result = "slow"
        except Exception:
            logging.getLogger(__name__).exception("Live recording failed")
            result = "failed"
        finally:
            self.ended.set()
        self.finished = True
        # A private receipt survives EOF on the audio pipe, including when
        # the PipeWire supervisor has already stopped forwarding events.
        try:
            write_json(self.receipt, {"state": result, "frames": frames})
        except OSError:
            # A full temp volume must not leave a stale red recording state.
            self.receipt.unlink(missing_ok=True)
            logging.getLogger(__name__).exception("Could not report live recording result")


class Recorder:
    def __init__(self):
        self.take = None
        self.lock = Lock()
        self.closed = False

    def controls(self, queue, path):
        """Handle recording on the stdin thread even on an idle device.

        Only mix snapshots may be coalesced by pending_controls. The audio
        thread never takes the lifecycle lock or waits on disk.
        """
        self.queue = queue
        self.directory = Path(path).parent
        return self

    def put(self, command):
        if command is None or "record" not in command:
            self.queue.put(command)
            return
        with self.lock:
            name = command["record"]
            if self.closed:
                return
            if not name:
                if self.take is not None:
                    self.take.ended.set()
            elif self.take is None or self.take.finished:
                self.take = Take(command["folder"], self.directory / (name + ".json"), name)

    def push(self, block):
        take = self.take
        if take is not None:
            take.push(block)

    def close(self):
        with self.lock:
            self.closed = True
            if self.take is not None:
                self.take.ended.set()
                self.take.writer.join(timeout=1.5)
