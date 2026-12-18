"""Worker side of the Linux filter. One library instance per worker process."""

import ctypes
import os
import select
from pathlib import Path
from time import monotonic, sleep

import numpy as np
from pedalboard.io import StreamResampler

from .worker import RATE

LIBRARY = Path(__file__).with_name("filter.so")


def available():
    if not LIBRARY.is_file():
        return False
    try:
        ctypes.CDLL(str(LIBRARY))
    except OSError:
        return False
    return True


class NativeFilter:
    def __init__(self, name):
        self.name = name
        self.lib = ctypes.CDLL(str(LIBRARY))
        channel = np.ctypeslib.ndpointer(dtype=np.float32, ndim=1, flags="C_CONTIGUOUS")
        self.lib.sleight_read.argtypes = [channel, channel]
        self.lib.sleight_write.argtypes = [channel, channel, ctypes.c_uint]
        self.lib.sleight_start.argtypes = [ctypes.c_char_p]
        self.lib.sleight_stop.restype = None
        self.buffer = np.empty((2, 1920), dtype="f4")
        self.rate = None

    def __enter__(self):
        self.fd = self.lib.sleight_start(self.name.encode())
        deadline = monotonic() + 4
        while self.fd >= 0 and self.lib.sleight_state() == 0 and monotonic() < deadline:
            sleep(.01)
        if self.fd < 0 or self.lib.sleight_state() != 1:
            self.lib.sleight_stop()
            raise RuntimeError("PipeWire filter startup")
        return self

    def __exit__(self, *_):
        self.lib.sleight_stop()

    def read(self):
        if self.lib.sleight_state() < 0:
            raise RuntimeError("PipeWire filter disconnected or clock changed")
        rate = self.lib.sleight_read(*self.buffer)
        if not rate:
            if select.select([self.fd], [], [], .05)[0]:
                os.eventfd_read(self.fd)
            return None
        if self.rate is None:
            self.rate = rate
            if rate != RATE:
                self.inward = StreamResampler(rate, RATE, 2)
                self.outward = StreamResampler(RATE, rate, 2)
        # A new owned array also keeps the meter's previous windows intact.
        block = self.buffer[:, :rate // 100].copy()
        return self.inward.process(block) if rate != RATE else block

    def write(self, frames):
        if self.rate != RATE:
            frames = self.outward.process(frames)
        frames = np.ascontiguousarray(frames, dtype="f4")
        if self.lib.sleight_write(*frames, frames.shape[1]) < 0:
            raise RuntimeError("PipeWire filter queue full")
        return self.lib.sleight_misses()
