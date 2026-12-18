"""Portable live input for interfaces and user-configured virtual cables."""

import json
from contextlib import closing, nullcontext
import sys
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
from time import monotonic

import numpy as np
from pedalboard.io import AudioStream

from . import protocol
from .live_worker import LiveChain, LiveTiming, pending_controls
from .preset import Preset
from .wavefront import WavefrontMeter
from .worker import BLOCK, RATE


def commands(queue):
    for command in protocol.controls(sys.stdin.buffer):
        queue.put(command)
    queue.put(None)


class ExampleInput:
    """The trial feeds the ordinary live bus without opening an input."""
    running = True
    sample_rate = RATE

    def __init__(self):
        from .example import room_example
        self.data = room_example() * .5
        self.position = 0

    def read(self, count):
        indices = np.arange(self.position, self.position + count) % self.data.shape[1]
        self.position = (self.position + count) % self.data.shape[1]
        return self.data[:, indices].copy()


def run(request_path):
    request = json.loads(Path(request_path).read_text(encoding="utf-8"))
    source = request["input"]
    target = request.get("device") or AudioStream.default_output_device_name
    example = request.get("example", False)
    if not example and source == target:
        raise ValueError("Choose distinct live input and output devices")
    chain = LiveChain(Preset.read(request["preset"]))
    queue = SimpleQueue()
    timing = LiveTiming()
    meter = WavefrontMeter(RATE)
    with (
        closing(chain.recorder),
        (nullcontext(ExampleInput()) if example else
         AudioStream(input_device_name=source, num_input_channels=2,
                     sample_rate=RATE, buffer_size=BLOCK)) as capture,
        AudioStream(output_device_name=target, num_output_channels=2,
                    sample_rate=RATE, buffer_size=BLOCK) as playback,
    ):
        if capture.sample_rate != RATE or playback.sample_rate != RATE:
            raise ValueError("Both devices must accept 44.1 kHz stereo")
        capture.ignore_dropped_input = True
        Thread(target=commands, args=(chain.recorder.controls(queue, request_path),), daemon=True).start()
        chain.ready()
        while capture.running and playback.running:
            data = capture.read(BLOCK)
            command = pending_controls(queue)
            if command is None:
                return
            started = monotonic()
            if command:
                chain.handle(command)
            output = chain.process(data)
            meter.publish(data, output, chain)
            timing.record(started, bool(command))
            playback.write(np.ascontiguousarray(output), RATE)


if __name__ == "__main__":
    from . import logbook
    logbook.start("sleight.device_input")
    run(sys.argv[1])
