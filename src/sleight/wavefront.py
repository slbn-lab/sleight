"""Summarize the signal before and after processing over short audio windows."""

import math

import numpy as np

from .stereo import BAND_EDGES


class WavefrontMeter:
    def __init__(self, rate):
        # Publish on the first whole audio block at or beyond 40 ms.
        self.window = round(rate * 0.04)
        self.rate = rate
        self.samples = []
        self.blocks = []
        self.fft_size = 1 << (self.window - 1).bit_length()
        hz = np.fft.rfftfreq(self.fft_size, 1/rate)
        self.cuts = hz.searchsorted(BAND_EDGES)
        self.image = None
        self.ray_source = None
        self.frames = 0
        self.energy = np.zeros((2, 3), dtype=np.float64)

    def echoes(self, image):
        """Power-weight the two emitters at each surface. Retain travel
        time and contact fraction separately from the return's strength.
        This estimates incident energy before widening, trim and summation.
        """
        size = 1024
        if self.image is not image:
            self.image = image
            self.transfer = np.array([
                (abs(np.fft.rfft(ears, n=size))**2).mean(axis=0)
                for _, _, _, _, ears in image.paths
            ])
            if image.cutoff:
                hz = np.fft.rfftfreq(size, 1/self.rate)
                self.transfer *= (hz**2/(hz**2 + image.cutoff**2))**2
        data = np.concatenate(self.samples, axis=1)
        frames = data.shape[1]
        if hasattr(image, "pan"):
            data[image.near] += image.pan[1]*data[image.far]
            data[image.far] *= image.pan[0]
            data /= math.sqrt(1 + image.pan[1])
        data = np.pad(data, ((0,0),(0,-data.shape[1] % size)))
        power = (abs(np.fft.rfft(data.reshape(2,-1,size)))**2).sum(axis=1)
        power[:,[0,-1]] *= .5
        energies = np.array([(transfer*power[ch]).sum()
                             for transfer, (_, ch, _, _, _) in zip(self.transfer, image.paths)])
        totals = np.zeros((6, 3))
        for energy, (face, _, length, contact, _) in zip(energies, image.paths):
            totals[face] += (energy, energy*length, energy*length*contact)
        result = []
        for total, distance, contact in totals:
            if not total or not distance:
                result.extend((0.,0.,0.))
                continue
            result.extend((distance/(343*total), contact/distance, math.sqrt(total*2/(size*frames))))
        return result

    def measure(self, original, output, source=None):
        scene = getattr(source, "scene", None)
        image = scene.image if scene and not getattr(source, "bypass", False) else None
        if image is not self.ray_source:
            # Ray estimates use the newest pose's input only. The dry
            # and wet readings below still cover the entire meter window.
            self.samples.clear()
            self.ray_source = image
        if image and image.paths:
            self.samples.append(original.copy())
        else:
            self.samples.clear()
        for totals, stereo in zip(self.energy, (original, output)):
            left, right = stereo
            totals += (np.dot(left, left), np.dot(right, right), np.dot(left, right))
        self.frames += original.shape[1]
        if self.frames < self.window:
            return None

        frame = []
        for left, right, shared in self.energy:
            total = left + right
            level = math.sqrt(total / (2 * self.frames))
            balance = (right - left) / total if total else 0
            side = (total - 2 * shared) / (2 * total) if total else 0
            frame.extend((level, balance, max(0, min(1, side))))
        if self.samples and frame[0] >= .0001:
            frame.extend(self.echoes(image))
        self.samples.clear()
        self.frames = 0
        self.energy.fill(0)
        return frame

    def visual_frame(self, original, output, source=None):
        """Append dry and wet bass, middle and high RMS after any ray triples."""
        self.blocks.append(np.stack((original, output)))
        frame = self.measure(original, output, source)
        if frame is None:
            return None
        blocks, self.blocks = self.blocks, []
        if max(frame[0], frame[3]) < .0001:
            return frame
        # Sum power, not channels (opposite stereo phases must survive).
        # Keep a fixed transform size even when the last block overshoots.
        data = np.concatenate(blocks, axis=2)
        count = data.shape[2]
        data = np.pad(data, ((0, 0), (0, 0), (0, -count % self.fft_size)))
        spectra = np.fft.rfft(data.reshape(2, -1, self.fft_size))
        power = (abs(spectra)**2).sum(axis=1)
        power[:, [0, -1]] *= .5
        bands = np.stack([band.sum(axis=1) for band in np.split(power, self.cuts, axis=1)], axis=1)
        frame.extend(np.sqrt(bands / (count * self.fft_size)).ravel().tolist())
        return frame

    def publish(self, original, output, source=None):
        frame = self.visual_frame(original, output, source)
        if frame is not None:
            print("wave", *(round(value, 5) for value in frame), flush=True)
