"""Prepare the private, level-matched Focus audition on Traverse."""

import argparse
import hashlib
import json
import sys
import wave
import subprocess
from pathlib import Path
import numpy as np
from pedalboard import load_plugin
from sleight.binaural import measurements
from sleight.worker import RATE, read_passage

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "research"))
from discovery import discover
from micro_direct import ear_filters
from micro_material import MODULE_HASH

BANKS = ["SADIE D1", "dearVR", "AMBEO Orbit"]
DIRECTIONS = {"front": (0, 0), "behind": (180, 0), "above": (0, 60)}
STEP = 2048


def speech(folder, name, words, voice):
    path = folder / (name + ".wav")
    subprocess.run(
        ["espeak-ng", "-v", voice, "-s", "157", "-w", path, words], check=True
    )
    return read_passage(path, 0, 5).mean(axis=0)


def correct(ir):
    # One shared correction preserves the frequency-by-frequency ratio of ears.
    spec = np.fft.rfft(ir, 1024)
    energy = np.sqrt(np.mean(abs(spec) ** 2, axis=0))
    # Smooth over neighbouring bins to reduce correction of narrow notches.
    broad = np.convolve(
        np.pad(20 * np.log10(np.maximum(energy, 1e-8)), 8, mode="edge"),
        np.ones(17) / 17,
        mode="valid",
    )
    gain = np.clip((np.median(broad[8:280]) - broad) * 0.5, -4, 4)
    cep = np.fft.irfft(gain * np.log(10) / 20)
    cep[1:512] *= 2
    cep[513:] = 0
    return np.fft.irfft(spec * np.exp(np.fft.rfft(cep)))


def normalize(audio):
    return audio / np.sqrt(np.mean(audio.astype("f8") ** 2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["folder", "module", "song"]:
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    root = args.folder
    root.mkdir(parents=True, exist_ok=True)
    bank = args.module.read_bytes()
    assert hashlib.sha256(bank).hexdigest() == MODULE_HASH
    micro = load_plugin(discover()["micro"])
    micro.width = 0
    micro.reflection_enable = False
    practice = speech(root, "voice-a", "A little rain fell across the garden.", "en-us")
    held = speech(
        root, "voice-b", "The morning train arrived beside the river.", "en-gb"
    )
    song = read_passage(args.song, 0, 5).mean(axis=0)

    def passage(voice, music):
        return (
            np.concatenate([normalize(voice), np.zeros(RATE // 5), normalize(music)])
            * 0.07
        )

    train = passage(practice, song[: 2 * RATE])
    hold = passage(held, song[2 * RATE :])
    variants = {}

    def render(mode, x, az, el):
        kind, profile, setting = mode
        if kind == "micro":
            micro.hrtf, micro.focus = profile, setting
            micro.azimuth, micro.elevation = az, el
            dry = np.repeat(np.pad(x, (8192, 512))[None, :], 2, axis=0).astype("f4")
            return micro.process(dry, RATE, reset=True)[
                :, 8192 + 128 : 8192 + 128 + len(x)
            ]
        if profile == BANKS[0]:
            ir = measurements()[round((el + 90) / 15), round((az % 360) / 10) % 36]
        else:
            ir = ear_filters(bank, profile, az, el)
        if setting:
            ir = correct(ir)
        return np.stack([np.convolve(x, kernel)[: len(x)] for kernel in ir])

    modes = {
        f"r{i}{v}": ("micro", p, v)
        for i, p in enumerate(BANKS[1:])
        for v in (25, 66, 100)
    }
    modes.update(
        {f"p{i}{v}": ("sleight", p, v) for i, p in enumerate(BANKS) for v in (0, 1)}
    )
    sources = {
        "train": train,
        "front": hold,
        "behind": hold,
        "above": hold,
        "sweep": hold,
    }
    for task, x in sources.items():
        variants[(task, "dry")] = np.stack([x, x])
        for key, mode in modes.items():
            if task != "sweep":
                az, el = DIRECTIONS.get(task, (45, 30))
                y = render(mode, x, az, el)
            else:
                # Crossfade identical static keyframes for all conditions so the
                # moving audition tests perceived continuity on the same trajectory.
                y = np.zeros((2, len(x)))
                grid = np.linspace(0, len(x) - 1, 13)
                for n, az in enumerate(np.linspace(180, 0, 13)):
                    weight = np.maximum(
                        0, 1 - abs(np.arange(len(x)) - grid[n]) / (grid[1] - grid[0])
                    )
                    y += render(mode, x, az, 0) * weight
            variants[(task, key)] = y
    out = root / "audio"
    out.mkdir(exist_ok=True)
    index = {}
    for task in sources:
        group = {key: normalize(y) for (t, key), y in variants.items() if t == task}
        scale = min(0.09, 0.92 / max(np.max(abs(y)) for y in group.values()))
        for key, y in group.items():
            pcm = np.round(y.T * scale * 32767).astype("<i2").tobytes()
            name = hashlib.sha256(pcm).hexdigest()[:24] + ".wav"
            with wave.open(str(out / name), "wb") as f:
                f.setparams((2, 2, RATE, 0, "NONE", ""))
                f.writeframes(pcm)
            index.setdefault(task, {})[key] = name
    (root / "manifest.json").write_text(
        json.dumps(
            dict(
                audio=index,
                modes=modes,
                song=args.song.name,
                module=MODULE_HASH,
                revision=subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], text=True
                ).strip(),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
