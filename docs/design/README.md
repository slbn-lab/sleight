# How the field took shape

## Counterpoint · 15 December 2026

Open [the pencil study](ink.html) offline. It opens paused at 1.78 seconds with **G pencil**, **pocket** and **seasalt**. That frame from `1fc2962` was the preferred reference. Counterpoint, L in the older wave study at `5c7b6b2`, remains the only wave treatment.

Compare **H hairline**, **I nib**, **J drafting**, **K retraced** and **L engraved** along the upper left crease. They change the line on the same paper. **M porcelain** and **N graphite** keep G’s line and change the shading of the folded planes. **Earlier** brings back the first map finishes, A–G.

Choose **map only** to compare the planes without waves, then **show lines** to return at the current beat. Choose **play** for silent motion or **hear loop** for audio. **Pause** holds the same instant across finishes.

The folds keep their original geometry from [Folds.js](../../src/sleight/qml/Folds.js). Shape and [colourway](../../src/sleight/qml/Theme.qml) remain independent. The floor retains the lighter paper from the ink study for contrast with the bare crescent. The round option is an approximation. Breadth stretches the sheet and room opens its folds. Playback leaves the paper still.

Choose **hear loop**. Bass and melody keep their original counterpoint strokes. The ticks are audible only, so isolating **ticks** leaves the map clear. Drag the triangle to move the source. Hover the crescent or **focus** to highlight both. Focus remains a gesture study.

The loop recreates [the six-second example](../../src/sleight/example.py) with separate parts and seeded noise. The audio clock drives the lines. **Sleight** previews panning and two quiet delayed returns in Web Audio. The native renderer and live input remain outside the study.

## Seven soundmaps · 15 December 2026

Open [the motion study](soundmap-studies.html) offline. It revisits A–G from seven fields with the same simulated signal in each view. Drag the speaker, then switch styles to keep its position. Point at the dark crescent or the focus slider to light both. Roll on the crescent to change focus. Pause holds the wave in place while you adjust the controls.

Compare **original** with **sleight**. The speaker colour follows the source. Breadth spreads the second colour, and room gives it a delayed return when breadth is above zero. These are visual analogies. The study plays no audio and uses no measured positions or reflections.

[Ableton Live’s Echo Tunnel](https://www.ableton.com/en/live-manual/12/live-audio-effect-reference/#echo) uses spacing to show time between repeats. That suggested keeping the return behind the direct pulse. [teamLab’s Flow Reaches Far](https://www.teamlab.art/jp/press/artsciencemuseum260908/) carries movement into the surrounding field. That suggested letting the speaker move the whole current in A. Compare the two layers with room at zero and then at full strength.

## Accepted field · af0f71b

![Accepted field with a centered source and seven exact controls](accepted.png)

The listener anchors the center. Drag the source to set direction and distance. Shift-drag changes elevation. Drag a side to adjust breadth and room. Drag open space or press V with the field focused to change perspective without altering audio. Right-drag gives a quarter of the usual movement per pixel. The [compact layout](accepted-compact.png) keeps the controls below the same field.

The first listening session confirmed placement, elevation, independent camera motion, wall movement, live comparison and timing in the [first trial](first-trial.png) at `f7812a6`. Small changes took too much mouse precision. The accepted revision gave the room more space and enlarged the source target. Both wide images are offscreen Qt captures at 1060 × 690 with the same starting settings. They show layout only.

## Earlier studies · 10 December 2026

Open the HTML files locally in a browser. They use simulated signals or historical source excerpts.

- [Project map](project-map.html) traces the older `dabb514` version. Its paths and source excerpts describe that revision. The current [project guide](../README.md) points to the working implementation.
- [Five concepts](concepts.html) compared different arrangements. Concepts 1 and 5 informed the design, but their views felt too separate. The correction was to manipulate one field from different perspectives, with sliders and the field updating each other.
- [Seven fields](seven-fields.html) explored themes and gestures on one surface. No theme was selected as a whole. Demo controls and simulated data belong to the studies.

An earlier live trial also exposed a distinction worth keeping. A control change, a slow processing block and an output underrun are different events. Keep the measured input and output visible for comparison and preserve the timing readout when reshaping the field.
