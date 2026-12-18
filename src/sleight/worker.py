"""File source and spatial rendering in a disposable process."""

import json
import sys
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import numpy as np
from pedalboard.io import AudioFile

from .level import CEILING, Ceiling, Following, loudness, true_peak
from .preset import Preset
from .scene import Scene

RATE = 44100
BLOCK = 512
# Frames playback asks for at a time, at most; an export of a whole song uses the same.
PLAYBACK_BLOCK = 4096


@contextmanager
def opened(path):
    """A readable file at the scene's rate."""
    with AudioFile(str(path)) as source:
        if source.samplerate == RATE:
            yield source
            return
        with source.resampled_to(RATE) as resampled:
            yield resampled


def stereo(audio):
    if audio.shape[0] == 1:
        audio = np.repeat(audio, 2, axis=0)
    if audio.shape[0] != 2 or audio.shape[1] == 0:
        raise ValueError("The passage must contain mono or stereo audio")
    return audio


def read_passage(path, start, length):
    if not 0 <= start or not 0 < length <= 30:
        raise ValueError("Invalid passage")
    with opened(path) as source:
        return read_frames(source, start, length)


def read_frames(source, start, length):
    source.seek(round(start * RATE))
    return stereo(source.read(min(round(length * RATE), max(0, source.frames - source.tell()))))


def chunks(path, start, size=RATE):
    """Stereo blocks from start to the end of the file, one at a time."""
    with opened(path) as source:
        first = round(start * RATE)
        if not 0 <= first < source.frames:
            raise ValueError("The start lies beyond the file")
        source.seek(first)
        while True:
            block = source.read(size)
            if block.shape[1] == 0:
                return
            yield stereo(block)


def level_gains(levels, peaks):
    """Equal BS.1770 loudness, attenuating only, under one shared true-peak trim."""
    heard = [level for level in levels.values() if np.isfinite(level)]
    target = min(heard, default=0)
    gains = {key: 10 ** ((target - level) / 20) if np.isfinite(level) else 1 for key, level in levels.items()}
    # One trim for every version preserves the match even with a high crest factor.
    ceiling = max(peaks[key] * gains[key] for key in levels)
    trim = CEILING / max(CEILING, ceiling)
    return {key: gain * trim for key, gain in gains.items()}


def plain_gains(peaks):
    # Without matching each version plays at its own level under the same ceiling.
    return {key: CEILING / max(CEILING, peak) for key, peak in peaks.items()}


def matching_gains(variants):
    return level_gains({key: loudness(data, RATE) for key, data in variants.items()},
                       {key: true_peak(data) for key, data in variants.items()})


def render_variants(request, preset):
    dry = read_passage(request["source"], preset.start, preset.length)
    variants = {"dry": dry}
    variants["scene"] = Scene(RATE, preset.scene_controls()).process(dry)
    if {data.shape for data in variants.values()} != {dry.shape} or not all(np.isfinite(data).all() for data in variants.values()):
        raise ValueError("Host returned an invalid audio buffer")
    return variants


def run(request):
    preset = Preset.read(request["preset"])
    variants = render_variants(request, preset)
    gains = matching_gains(variants)
    folder = Path(request["output"])
    np.savez(folder / "audio.npz", **{key: np.ascontiguousarray(data.T) for key, data in variants.items()})
    plain = plain_gains({key: true_peak(data) for key, data in variants.items()})
    (folder / "result.json").write_text(json.dumps({"gains": gains, "plain": plain}), encoding="utf-8")


# The 5 ms ease the loop gives its seam.
EDGE = round(RATE * .005)


def edge(length):
    """The rising half of a seam for a passage this long. A passage under
    10 ms gets half its length, so the two ends never overlap."""
    size = min(length // 2, EDGE)
    return np.sin(np.pi / 2 * (np.arange(size) + .5) / max(1, size)) ** 2


def seam(audio):
    """(2, n) audio eased at both ends as the playing loop eases them."""
    audio = np.array(audio, dtype="f4")
    ramp = edge(audio.shape[1]).astype("f4")
    if len(ramp):
        audio[:, :len(ramp)] *= ramp
        audio[:, audio.shape[1] - len(ramp):] *= ramp[::-1]
    return audio


def eased(blocks):
    """Ease the first and last EDGE frames of a stream of (2, n) blocks."""
    ramp = (np.sin(np.pi / 2 * (np.arange(EDGE) + .5) / EDGE) ** 2).astype("f4")
    pending, first = None, True
    for block in blocks:
        block = np.asarray(block, dtype="f4")
        if pending is not None and block.shape[1] < EDGE:
            pending = np.concatenate((pending, block), axis=1)
            continue
        if pending is not None:
            if first:
                pending[:, :EDGE] *= ramp[:pending.shape[1]]
                first = False
            yield pending
        pending = block.copy()
    if pending is not None:
        if first:
            pending[:, :EDGE] *= ramp[:pending.shape[1]]
        size = min(EDGE, pending.shape[1])
        pending[:, -size:] *= ramp[:size][::-1]
        yield pending


def write_audio(target, part, blocks):
    """24-bit WAV at the scene rate, written to part and moved onto target
    only once complete. The caller names part so it can remove it if the
    worker is stopped."""
    target, part = Path(target), Path(part)
    try:
        sink = AudioFile(str(part), "w", RATE, 2, bit_depth=24)
    except Exception as error:
        raise Unwritable(target) from error
    try:
        with sink:
            for block in blocks:
                sink.write(np.asarray(block, dtype="f4"))
        try:
            part.replace(target)
        except OSError as error:
            raise Unwritable(target) from error
    finally:
        part.unlink(missing_ok=True)


def save(request):
    """Write what is heard, made the way playback makes it.

    A loop is saved as a repeat pass: the dry passage, eased at its seam,
    through a scene carrying reflections over from the pass before, at the
    loop's gain, through the same sample ceiling. The original
    is the eased fixed frames at their gain. A whole song streams once
    from its start through the same scene, loudness following and ceiling
    as whole-song playback, in blocks of the same size.
    """
    preset = Preset.read(request["preset"])
    key, match = request["key"], request["match"]
    write = partial(write_audio, request["target"], request["partial"])

    def progress(done):
        print(f"progress {min(1, done):.3f}", flush=True)
    if not request["whole"]:
        variants = render_variants(request, preset)
        peaks = {name: true_peak(data) for name, data in variants.items()}
        gains = (level_gains({name: loudness(data, RATE) for name, data in variants.items()}, peaks)
                 if match else plain_gains(peaks))
        gain = np.float32(gains[key])
        progress(.5)
        if key == "scene":
            dry = seam(variants["dry"])
            scene = Scene(RATE, preset.scene_controls())
            passes = [scene.process(dry) * gain, scene.process(dry) * gain]
        else:
            passes = [seam(variants[key]) * gain] * 2
        heard = np.concatenate(passes, axis=1)
        heard *= Ceiling(RATE).envelope(abs(heard).max(axis=0)).astype("f4")
        write([heard[:, passes[0].shape[1]:]])
        progress(1)
        return
    if key not in ("dry", "scene"):
        raise ValueError("Only the scene engine plays a whole song")
    with opened(request["source"]) as source:
        total = max(1, source.frames - round(preset.start * RATE))
    scene, following, ceiling = Scene(RATE, preset.scene_controls()), Following(RATE, key == "dry"), Ceiling(RATE)

    def blocks():
        done = 0
        for block in eased(chunks(request["source"], preset.start, BLOCK * 8)):
            done += block.shape[1]
            progress(done / total)
            for at in range(0, block.shape[1], PLAYBACK_BLOCK):
                dry = block[:, at:at + PLAYBACK_BLOCK]
                heard = following.apply(dry, scene.process(dry), match, key == "dry")
                yield heard * ceiling.envelope(abs(heard).max(axis=0)).astype("f4")
    write(blocks())


class Unwritable(OSError):
    """The destination refused the file."""


if __name__ == "__main__":
    from . import logbook
    logbook.start("sleight.worker")
    with Path(sys.argv[1]).open(encoding="utf-8") as handle:
        request = json.load(handle)
    try:
        (save if "target" in request else run)(request)
    except Unwritable:
        raise SystemExit(3) from None
