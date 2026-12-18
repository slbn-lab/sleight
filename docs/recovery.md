# Independent recovery

The released reference builds are Polyverse Music Wider 2.0.0 and Dear Reality dearVR MICRO 1.0.3 (including AMBEO processing). The reconstruction code and fitted models are distributed under [GNU GPLv3](../LICENSE). See the [credits and licenses](../NOTICE.md) for the other materials. The two PE files, coefficient banks, disassembly and decompiler outputs are kept outside this repository.

| Windows x64 VST3 | Module SHA-256 | Ghidra-detected internal functions exported |
|---|---|---:|
| Wider | 1a8116de2e71390431080d7f25bb063f10637786b36d995982f981460f55430a | 10,399 |
| MICRO | acfe8fafcba19bcf0303b13e486c73d7ecbd34c3635feb4b244ca141aa9d9fee | 9,377 |

Ghidra 11.1.2 finished both full-module passes. Both manifests report zero failed function exports. Stripped identifiers, inferred signatures and warnings remain in the pseudocode. The private workspace is at ~/.local/share/sleight-study and includes both projects, function manifests, binaries, the export script and the material comparison fixture. Addresses below are module-relative.

## Wider

The VST float block at 0x10fc40 calls 0x281da0. Four second-order allpass sections per channel feed a fractional delay with four-point interpolation (0x282800). Amount controls delay up to 6 ms and side amplitude, which saturates at the midpoint. Left adds the generated contribution and right subtracts it. The optional crossover filters the widened and dry paths independently and adds the dry low band back. The control can be fully off. The measured core includes power, mono folding and parameter ramps.

Run research/verify_recovery.py with the project's Python environment, a C++17 compiler and the installed Wider reference. It compiles and exercises research/wider_core.cpp. The harness compares unshifted samples for seeded stereo noise including dual-mono and antiphase sections. It covers 44.1, 48 and 96 kHz, static settings and compound live changes including enabling low bypass during playback. The acceptance threshold is 0.000001 absolute peak difference. [Per-case errors](wider-recovery.json)

## MICRO

The listener routine 0x1771d0 invokes 0x17bfe0, which converts source coordinates and calls 0x181970. On a cache miss, the latter selects the elevation ring and azimuth entry (0x186650 and 0x1863c0), copies ear responses and delays, applies Clarity and caches the result. The build contains two 44.1 kHz banks of 1,652 directions × two ears × 236 samples. The banks are identified by the profile switch at 0x1874d0 and independent response comparisons.

research/micro_direct.py performs convolution directly on stereo input using the installed module only as a data file for this calculation. Its verifier also loads the VST for comparison. At Focus 100 with reflections off, a front impulse establishes one gain per profile. Eighteen held-out independent stereo noise comparisons use those same gains, a fixed 128-frame latency and the same original input in both processors. They cover horizontal and elevated positions and three nonzero stereo widths on the horizontal plane. The observed width behavior fits opposite offsets of 0.9 degrees per displayed unit on that plane. Off-grid transitions, nonzero stereo width with elevation, other sample rates and moving sources require further trials. [Direct results](micro-direct-recovery.json)

The internal Clarity control splits at its midpoint (0x195720). The frequency stage (0x1957f0) operates on the two complex ear spectra. The phase stage (0x195dc0) adjusts their phases and delays. With a source 60 degrees right and reflections off, Focus 0 aligns the ear peaks at frame 176 on both profiles. At Focus 50 the peaks are 22 or 23 frames apart. The upper half retains nearly the same interaural phase across the measured band. These measurements support a reversed relation between Focus and internal Clarity. The [linked room](#linked-room) implements the later recovery of this mapping. [Focus sweep](micro-focus-recovery.json)

The material constructor at 0x17b050 converts six absorption values to six reflection weights. Routine 0x17b3a0 weights six FIR prototypes, sums them and transforms the result for convolution. Unit weights take a direct identity branch. research/micro_material.py implements this calculation. On Linux it compares against private spectra produced by calling the original material routine with the same inputs. A mixed set of weights and the unit case were tested at every rate in the rate switch, with 513 complex bins per result. These are stage measurements. The later end-to-end comparisons below include the room. [Material results](micro-material-recovery.json)

To repeat on Linux, run the following from the checkout with the project dependencies installed:

```sh
study="$HOME/.local/share/sleight-study"
python research/verify_recovery.py
python research/micro_direct.py "$study/binaries/dearVR MICRO.vst3"
python research/probe_focus.py
python research/micro_material.py "$study"
```

No listening verdict or vendor sound-quality improvement follows from these numerical comparisons. The independent reconstructions are research targets. The current desktop scene and hosted comparisons remain documented in the README. A fusion experiment requires complete solo references for both processors, especially intermediate Focus settings and the full room return.

A further Focus experiment used the common spectral RMS, the floor of 10^−0.5 recovered from 0x1957f0, and a minimum-phase correction derived via the real cepstrum (0x196620). At Focus 50 and 60 degrees right the 256-point candidate still differed from the vendor impulse by 5.37% relative RMS for dearVR and 3.72% for AMBEO after fitting one scalar gain to each output. This candidate fails solo parity. The filter normalization, FFT preparation and remaining phase branch require tracing before it belongs in a listening build.

## Standalone profiles

The desktop app uses two fitted models for the dearVR and AMBEO Orbit settings in MICRO 1.0.3. It reads no installed plugin, private bank or recorded probe. The four SADIE II heads still use their own measured data. The following measurements describe the earlier profiles retained for pins through version 10.

With the reference available, run `python research/fit_profiles.py` in the project environment to regenerate both fits. It plays a centred stereo impulse through the direct path with width zero at 44.1 kHz, across 12 Focus settings and a 10° × 15° direction grid. For each ear, keep a tapered envelope of 49 real cepstral coefficients and one delay estimated from low-frequency phase. Discard the reference latency and remaining phase. Interpolate directions and Focus before synthesizing each filter. Apply one diffuse-power correction per head at full Focus.

Run `python research/check_profiles.py` to repeat the [probe comparison](spatial-recovery.json). The 90 checks per head mix on-grid and intermediate angles and Focus settings. Compare left minus right peak times in samples and mean power in eight-bin bands per ear after removing one overall gain difference per profile. Both heads have zero median peak-gap error. Individual bands can differ by up to 6.82 dB. The checks cover static cues and do not establish perceptual equivalence.

For the room comparison, subtract the direct-only render and measure reflected energy relative to direct energy. Use a centred source, dearVR, width 30, Focus 66, Curtains, six sizes from 7 to 50 m and three gain settings. In sleight use the corresponding material, scaled timing, 54° separation and no added widening. The level difference stays below 0.16 dB in these cases. Scaled timing approximates return spacing with a normalized six-plane room. Other directions, materials and individual echo waveforms can differ. The earlier distance model continues to use the actual source and plane positions.

## Linked room

Version 11 uses the linked room for combined 3D with a single size. The fitted heads follow the 1,652 measured bearings on each grid, including the elevation-dependent spacing. The four SADIE II choices retain their own ear filters. Version 10 and earlier use the previous renderer.

For size S, the room spans (0.8 S, S, 0.6 S) metres. The listener sits at (0.4 S + 0.1, 0.6 S, 0.24 S). The two sources share elevation and a radius of 0.21 S. Their bearings differ by the displayed 3D width in degrees, equivalent to 1.8 times MICRO's width setting. Each input feeds its direct ear filters in parallel with six single reflections. Paths share 128 frames of processing delay. A reflection adds the excess distance over its direct path at 343 m/s, a radius-to-path gain, reflection level and the six-band material response. Glass uses the identity response. The blends between material stops are sleight's own.

Focus operates on the direct filters alone. From full Focus to halfway, remove the common ear magnitude progressively with a minimum-phase correction. Below halfway the squared control curve blends the unwrapped residual phase and spectrum toward panning, then brings the two arrival times together. The serial endpoint at 100% width order feeds the whole room result into the existing Wider reconstruction. At 0% widening acts on the stereo input. The default 50% mixes both endpoints equally.

During motion the fitted heads use a 128-sample tapered overlap, continuously varying travel times and a 200 ms size gain ramp. The spring trajectory is evaluated in blocks. When motion settles the renderer returns to the fixed convolution used on a fresh render. That choice makes the final response repeatable across playback and export. Changes of head, stage or route still crossfade. The map uses the destination paths for its estimates.

### Repeating the measurements

With the private study module and installed plug-ins on Linux, run from the repository root in the project environment. The first command regenerates the four model files and is optional for verification.

```sh
PYTHONPATH=src python research/fit_room.py
PYTHONPATH=src python research/check_room.py > /tmp/linked-room.json
```

Calibration uses two synthetic impulses per direction at Focus 100 and 15. The head models retain 192 components, arrival samples and quantized residual phase. The material model fits stable exponential modes to the recovered unit-band responses. The travel table simulates the float32 spring from reset. Only the fitted models and simulated lookup ship with the desktop app. The plug-ins, private study data and Wine stay outside the runtime.

[Comparison summary](linked-room.json) reports unshifted stereo RMS of the error divided by RMS of the reference. The installed VST3s ran through the local bridge at 44.1 kHz and 512 frames per block. No gain or time alignment was fitted. This tests the processors before level matching, limiting and playback. The REAPER host and physical output were outside this test.

- For 120 seeded stereo cases after reset and settling, vary both fitted profiles, all five materials, azimuth, elevation, width, Focus, size (7–50 m), reflection gain, Wider amount and low bypass at matched whole-Hz settings. At 100% width order the median chain error was 0.00596% and the maximum was 0.02423%. This sample does not guarantee the same bound at every bearing or size.
- In separate MICRO-only sweeps, move from 0° to 89°, Focus 66 to 4, or 10 to 36 m during 89 blocks of stereo noise. During the edits the direct turn and Focus differed by about 0.05%, the turn with returns by 3.35% and resizing by 4.55%. After the turn with returns the stopped interval differed by 22.19%. Moving two of the twelve reflected paths by one sample each in opposite directions reduced that interval's error to 0.0122% in diagnosis. No direction-specific correction is applied. The reference can settle differently after motion than after reset. These numbers measure waveform differences and cannot establish audibility.
