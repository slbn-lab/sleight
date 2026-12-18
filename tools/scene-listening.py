"""Render a self-contained listening comparison from a local stereo passage."""

import argparse
import base64
import io
import json
import wave
from pathlib import Path

import numpy as np

from sleight.example import example
from sleight.preset import Preset
from sleight.scene import Scene
from sleight.worker import (
    RATE,
    matching_gains,
    read_passage,
)


def encoded(data):
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((2, 2, RATE, 0, "NONE", ""))
        wav.writeframes(np.round(data.T * 32767).astype("<i2").tobytes())
    return base64.b64encode(output.getvalue()).decode()


def breadth_tracks(dry):
    variants = {}
    for name, order in (("Classic 3D", None), ("Source", 0), ("Halfway", .5), ("Ears", 1)):
        preset = Preset(breadth=.65, stereo_width=.65, focus=.66, low_bypass_hz=200, width_order=order)
        variants[name] = Scene(RATE, preset.scene_controls()).process(dry)
    return variants


def placement_tracks(dry):
    variants = {}
    for label, azimuth, elevation in (
        ("front", 0, 0),
        ("right", 60, 0),
        ("above", 0, 60),
        ("behind", 180, 0),
    ):
        preset = Preset(azimuth=azimuth, elevation=elevation, breadth=0, width_order=.5)
        variants["sleight · " + label] = Scene(RATE, preset.scene_controls()).process(
            dry
        )
    return variants


def render(target, dry, placement=False):
    variants = (
        placement_tracks(dry)
        if placement
        else breadth_tracks(dry)
    )
    gains = matching_gains(variants)
    scale = min(
        1,
        0.98 / max(1e-9, *(abs(sound).max() * gains[name] for name, sound in variants.items())),
    )
    tracks = {
        name: encoded(sound * gains[name] * scale) for name, sound in variants.items()
    }
    prompt = (
        "Use headphones. Compare front, right, above and behind with reflections off."
        if placement
        else "Use headphones at low volume. Does the melody stay in place as the ticks spread?"
    )
    target.write_text(
        """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>sleight · listening comparison</title>
<style>
body{font:18px/1.5 system-ui;background:#101421;color:#dce6f8;max-width:36em;margin:8vh auto;padding:1em}
button{font:inherit;color:inherit;background:none;border:0;outline:none;padding:.6em;cursor:pointer;display:block;text-align:left}
button:hover,button:active{color:#ffb27a}button:focus-visible{font-style:italic;color:#ffe3a4}
button[aria-pressed=true],#play{color:#82ded0;font-weight:bold}#play:focus-visible{color:#ffe3a4}button:disabled{opacity:.55}
</style>
<main><p>"""
        + prompt
        + """
The same passage loops at matched stereo RMS. Switching preserves its position.</p>
<button id="play" disabled>play</button><div id="takes"></div><div role="status"></div></main>
<script>const tracks="""
        + json.dumps(tracks)
        + """;
const takes=document.querySelector('#takes'), play=document.querySelector('#play');
let ctx, active, origin, offset=0, selected=Object.keys(tracks)[0];const buffers={};
function choose(name){
  const resume=!!active;
  if(resume)stop();
  selected=name;
  for(const button of takes.children)button.setAttribute('aria-pressed',button.textContent===name);
  if(resume)start();
}
for(const name in tracks){
  const button=document.createElement('button');
  button.textContent=name;button.onclick=()=>choose(name);takes.append(button)
}
choose(selected);
async function prepare(){ctx=new AudioContext();for(const [k,v] of Object.entries(tracks)){
const bytes=Uint8Array.from(atob(v),c=>c.charCodeAt(0));buffers[k]=await ctx.decodeAudioData(bytes.buffer)}play.disabled=false}
function start(){const s=ctx.createBufferSource();s.buffer=buffers[selected];s.loop=true;s.connect(ctx.destination);
origin=ctx.currentTime-offset;s.start(0,offset%s.buffer.duration);active=s;play.textContent='pause'}
function stop(){offset=ctx.currentTime-origin;active.stop();active.disconnect();active=null;play.textContent='play'}
function failed(){
 const status=document.querySelector('[role=status]');
 status.textContent='Things that did not answer';
 for(const line of ['I kept your selection.','I could not open the audio in this browser.']){
   const p=document.createElement('p');p.textContent=line;status.append(p)
 }
 const retry=document.createElement('button');retry.textContent='reload';retry.onclick=()=>location.reload();
 status.append(retry,'sleight-audition-audio')
}
play.onclick=async()=>{try{await ctx.resume();if(active)stop();else start()}catch{failed()}};
prepare().catch(failed)</script></html>""",
        encoding="utf-8",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--placement", action="store_true")
    args = parser.parse_args()
    render(
        args.output,
        read_passage(args.source, 0, 6) if args.source else example(),
        args.placement,
    )
