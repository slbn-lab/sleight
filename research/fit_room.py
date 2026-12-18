"""Offline calibration for the linked room. Run on Traverse with the study modules."""
import hashlib
from pathlib import Path

import numpy as np
from pedalboard import load_plugin

from discovery import discover
from fit_profiles import probe
from micro_material import MODULE_HASH, material_spectrum

TARGET = Path(__file__).resolve().parents[1] / "src/sleight/hrtf"


def sample(plugin, focus):
    rows = []
    for elevation in range(-90, 91, 5):
        count = max(1, round(72 * np.cos(np.deg2rad(elevation))))
        for j in range(count):
            azimuth = (180 - round(j * 360 / count)) % 360 - 180
            y = probe(plugin, azimuth, elevation, focus, reset=False)
            rows.append(y[:, 128:384])
    return np.array(rows)


def fit_head(key, full, timing):
    # At 15% the impulse peaks give ear times without the phase of the head.
    # Learn a shared set of components from the two ears. Keep the 192
    # strongest and quantize their coordinates, discarding the probe responses.
    x = full[:, :, :236].astype(float).reshape(-1, 236) / .89
    delay = abs(timing).argmax(axis=-1)
    u, s, v = np.linalg.svd(x, full_matrices=False)
    scale = np.max(abs(u[:, :192]), axis=0) / 32767
    weights = np.rint(u[:, :192] / scale).astype('<i2')
    basis = ((s[:192] * scale)[:, None] * v[:192]).astype('<f4')
    residual = np.linalg.norm(weights @ basis - x) / np.linalg.norm(x)
    print(key, 'relative error', residual)
    if not (residual < .0004 and delay.min() >= 48 and delay.max() <= 80):
        raise ArithmeticError(key)
    # The original phase branch unwraps after common spectral correction.
    # A tiny fitting error in a deep notch can change that by a whole turn.
    # Quantize the unwrapped residual before doing the low-rank projection.
    spectrum = np.fft.rfft(x.reshape(-1, 2, 236), 256)
    magnitude = np.maximum(np.sqrt(np.mean(abs(spectrum)**2, axis=1)), 10**(-.5))
    cep = np.fft.irfft(-np.log(magnitude))
    cep[:, 1:128] *= 2
    cep[:, 129:] = 0
    corrected = spectrum * np.exp(np.fft.rfft(cep))[:, None, :]
    residual_phase = np.unwrap(np.angle(corrected) + delay[:, :, None] * (np.arange(129)*np.pi/128))
    if np.max(abs(residual_phase)) > 10:
        raise ArithmeticError(key)
    # One versioned, non-pickle model per head.
    model = np.empty((), dtype=[('basis', '<f4', basis.shape), ('weights', '<i2', (1652, 2, 192)),
                                ('arrival', 'u1', (1652, 2)), ('phase', '<i2', (1652, 2, 129))])
    model['basis'] = basis
    model['weights'] = weights.reshape(1652, 2, -1)
    model['arrival'] = delay
    model['phase'] = np.rint(residual_phase * 3200)
    np.save(TARGET / f"room-{key}.npy", model)


def fit_bands(module):
    # Identify a low-order exponential model for each unit-band response
    # by realization of two shifted Hankel matrices.
    model = np.zeros((6, 2, 12), dtype='<c16')
    for i, unit in enumerate(np.eye(6)):
        y = np.fft.irfft(material_spectrum(module, 44100, unit, 256))
        hankel = np.lib.stride_tricks.sliding_window_view(y.astype(float), 128)
        u, s, v = np.linalg.svd(hankel[:-1])
        n = (s > s.max() * 2e-7).sum()
        state = (u[:, :n].T @ hankel[1:] @ v[:n].T) / s[:n]
        poles, modes = np.linalg.eig(state)
        weights = (u[0, :n] @ modes) * np.linalg.solve(modes, s[:n] * v[:n, 0])
        fit = (poles ** np.arange(256)[:, None] @ weights).real
        if abs(poles).max() >= 1 or abs(fit - y).max() > 1e-6:
            raise ArithmeticError(i)
        model[i, :, :n] = poles, weights
    np.save(TARGET / 'room-bands.npy', model)


def settle(target, start):
    """Integrate MICRO's two spring accumulators offline at 44.1 kHz."""
    omega = 2 * np.pi / 8820
    velocity = np.zeros_like(target)
    p = np.full_like(target, start)
    for _ in range(24576):
        velocity += ((target - p).astype(float) * (omega * omega)
                     - velocity.astype(float) * (2 * omega)).astype("f4")
        p += velocity
    return p


def fit_travel():
    # Every positive source coordinate has the same trajectory after
    # scaling by a power of two. Index its mantissa, keeping only the
    # offset in float32 steps. Walls start at ten, so use the size dial.
    x = np.linspace(1, 2, 16385, dtype="f4")
    shifts = x.view('i4') - settle(x, 0).view('i4')
    s = np.arange(200, 5001, dtype="f4") / 100
    box = np.array([.8*s, s, .6*s])
    walls = settle(box, 10)
    np.save(TARGET / 'room-travel.npy', np.concatenate([shifts.astype('f4'), walls.ravel()]))


if __name__ == '__main__':
    module = (Path.home() / '.local/share/sleight-study/binaries/dearVR MICRO.vst3').read_bytes()
    if hashlib.sha256(module).hexdigest() != MODULE_HASH:
        raise ValueError('Unexpected study build')
    fit_bands(module)
    plugin = load_plugin(discover()['micro'])
    plugin.width = 0
    plugin.size_m = 10
    plugin.reflection_enable = False
    for key, profile in (('vr', 'dearVR'), ('orbit', 'AMBEO Orbit')):
        plugin.hrtf = profile
        probe(plugin, 0, 0, 50)
        fit_head(key, sample(plugin, 100), sample(plugin, 15))
    fit_travel()
