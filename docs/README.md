# Spatial audio project guide

Start with [the listening guide](../README.md) or [the interactive map](soundmap.html).

## Explore the design

1. [See the accepted field and its predecessors](design/README.md). Begin with the working controls before exploring the studies.
2. [Read the open design questions](ideas.md). The name and scope of new effects are undecided.
3. [Use the app](../README.md). The Linux AppImage has been tested. Native Windows and macOS checks are pending.

## Find the behavior

- [Window, modes and dialogs](../src/sleight/qml/Main.qml) · [field gestures and projection](../src/sleight/qml/SoundField.qml) · [sliders and exact entries](../src/sleight/qml/DialRow.qml) · [interaction tests](../tests/test_field.py).
- [Controller](../src/sleight/app.py) owns edits, comparisons, playback and recalls. [Presets](../src/sleight/preset.py) store audio settings. Camera angles are local to the view.
- [File rendering](../src/sleight/worker.py) prepares a repeatable passage. [Live processing](../src/sleight/live_worker.py) applies changes while listening. [PipeWire](../src/sleight/pipewire.py) manages the player route on Linux. [Device input](../src/sleight/device_input.py) uses a chosen capture device.
- [Scene](../src/sleight/scene.py) and [binaural rendering](../src/sleight/binaural.py) implement placement and wall reflections. The [linked room](../src/sleight/linked_room.py) supports both fitted profiles and the four [SADIE II heads](../src/sleight/hrtf/NOTICE.txt). Playback and export compare the native scene with the unprocessed input.
- [Input and output measurements](../src/sleight/wavefront.py) drive the [waves](../src/sleight/qml/Wavefronts.qml). They summarize level, channel balance and stereo spread. The marker is an authored position. The waves cannot identify a singer's location in a mix.
- The [system graph](graph.json) records the earlier comparison host.
- [Its own log](../src/sleight/logbook.py) and [the worker line protocol](../src/sleight/protocol.py) are read defensively. [Releasing to a friend](release.md) makes the archive and checksum the install lines take; [the hosted workflow](../.github/workflows/installers.yml) is for the public repository only.

## What the evidence supports

The [initial reference record](reference.md) describes the original REAPER setup. Use its [measurements](reaper-reference-measurements.json), [parameter sweeps](spatial-reference-probes.json) and [Linux checks](traverse-evidence.json) to distinguish hosted playback from the [historical stereo pan measurements](scene-measurements.json) and [earlier placement probes](placement-probes.json).

[Independent reconstruction](recovery.md) has its own [research directory](../research/). The [Wider core](wider-recovery.json) passed the sampled comparisons. The [direct response](micro-direct-recovery.json) and [material](micro-material-recovery.json) checks cover specific stages. The [linked room comparison](recovery.md#linked-room) covers intermediate Focus, stereo placement, reflections, the complete serial chain and movement. Moving paths and stopping positions can still differ from MICRO.

The long listening trial ended early. In the shorter comparison, one listener heard both presentations to the right and above, with Focus 100 higher than Focus 0 at the same 60° azimuth and 30° elevation. This supported keeping Focus adjustable. It does not establish a universal best value. Keep future comparisons short and use material the listener can distinguish easily.

The [listening tools](../tools/focus-listening/) and summarized findings are included. Private recordings, session responses and vendor software are separate. See the [distribution notes](../NOTICE.md).
