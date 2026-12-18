"""Generate the two standalone copies from the same immutable source."""
import argparse
import ast
import base64
import io
import json
import subprocess
import wave
from pathlib import Path

import numpy as np
from sleight.example import example
from sleight.preset import Preset
from sleight.scene import Scene
from sleight.worker import RATE, matching_gains

here = Path(__file__).resolve().parent
root = here.parents[1]
revision = (here / "revision").read_text().strip()


def blob(path):
    return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=root)


def source(ref):
    file, interval, *symbol = ref.split(":")
    if "/" not in file:
        file += ".py"
    if not file.startswith(("tools/", "tests/", "research/")):
        file = "src/sleight/" + file
    first, last = map(int, interval.split("-"))
    text = blob(file).decode()
    lines = text.splitlines(keepends=True)
    assert 1 <= first <= last <= len(lines), ref
    if not symbol:
        symbol = [node.name for node in ast.walk(ast.parse(text))
                  if isinstance(node, (ast.ClassDef, ast.FunctionDef))
                  and node.lineno <= first <= node.end_lineno]
    assert symbol, ref
    return dict(file=file, lines=interval, symbol=".".join(symbol),
                text="".join(lines[first-1:last]))


def samples():
    # The camera has no DSP input. Both view buttons play the same capture.
    for module in ("example", "worker", "scene", "preset", "binaural"):
        file = f"src/sleight/{module}.py"
        assert blob(file) == (root / file).read_bytes()
    grid = "src/sleight/hrtf/sadie-d1.npy"
    assert blob(grid) == (root / grid).read_bytes()
    dry = example()[:, :RATE * 2].copy()
    dry[:, -512:] *= np.linspace(1, 0, 512)
    wet = {az: Scene(RATE, Preset(azimuth=az).scene_controls()).process(dry)
           for az in (0, 60)}
    gains = matching_gains(wet)
    result = {}
    for az, data in wet.items():
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setparams((2, 2, RATE, 0, "NONE", ""))
            wav.writeframes(np.round(data.T * gains[az] * 16384).astype("<i2").tobytes())
        result[az] = base64.b64encode(buf.getvalue()).decode()
    assert result[0] != result[60]
    return result


def build(palette):
    nodes = {}
    for line in (here / "stations.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        key, kind, lane, y, name, method, refs = line.split("|")
        assert key not in nodes and kind in ("work", "human", "decision")
        nodes[key] = dict(kind=kind, lane=int(lane), y=int(y), name=name, method=method,
                          refs=[source(ref) for ref in refs.split(",")])
    edges = []
    for line in (here / "edges.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        a, b, role, *caption = line.split()
        assert a in nodes and b in nodes and role in palette["colors"]
        edges.append([a, b, role, " ".join(caption)])
    data = dict(nodes=nodes, edges=edges, revision=revision, audio=samples())
    roles = {"ground": palette["background"], **palette["colors"]}
    css = ";".join(f"--{key}:{value}" for key, value in roles.items())
    html = (here / "template.html").read_text().replace("/*PALETTE*/", css)
    return html.replace("/*DATA*/", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("palette", type=Path)
    args = parser.parse_args()
    (here.parent / "soundmap.html").write_text(build(json.loads(args.palette.read_text())))
