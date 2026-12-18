"""Development-only converter for one SADIE II head.

uv run --with h5py python tools/prepare-hrtf.py D2_44K_16bit_256tap_FIR_SOFA.sofa d2

Writes src/sleight/hrtf/sadie-NAME.npy. Add the head to HEADS in
src/sleight/binaural.py and its file, subject and SHA-256 to NOTICE.txt.
"""

import sys
from pathlib import Path

import h5py
import numpy as np

source_path, name = sys.argv[1], sys.argv[2].lower()
target = Path(__file__).resolve().parents[1] / f"src/sleight/hrtf/sadie-{name}.npy"
with h5py.File(source_path) as source:
    assert source["Data.SamplingRate"][0] == 44100 and not source["Data.Delay"][:].any()
    assert "University of York" in source.attrs["License"].decode()
    ir = source["Data.IR"][:]
    az, el = np.radians(source["SourcePosition"][:, :2]).T
    vectors = np.stack(
        [np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)], axis=1
    )
    grid, worst = [], 0.0
    for elevation in np.radians(np.arange(-90, 91, 15)):
        # Sleight uses positive right. SOFA uses positive left.
        ring = []
        for angle in np.radians(np.arange(0, 360, 10)):
            direction = [
                np.cos(elevation) * np.cos(angle),
                -np.cos(elevation) * np.sin(angle),
                np.sin(elevation),
            ]
            nearest = np.argmax(vectors @ direction)
            worst = max(worst, float(np.degrees(np.arccos(np.clip(vectors[nearest] @ direction, -1, 1)))))
            ring.append(ir[nearest])
        grid.append(ring)
    np.save(target, np.asarray(grid, dtype="<f4"))
    print(f"{target.name}: {len(ir)} measured directions, farthest grid point {worst:.1f} degrees away")
