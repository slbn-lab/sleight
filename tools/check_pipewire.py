"""Run only from check-pipewire.sh. Exercise actual player links and listen to virtual output."""

import json
import os
from pathlib import Path
import subprocess as sp
import sys
from threading import Thread
from time import monotonic, sleep

import numpy as np

from sleight.pipewire import RouteLease, pulse, send
from sleight.preset import Preset
from sleight.walls import DEFAULT_ROOM


def wait_for(check):
    deadline = monotonic() + 8
    while not check():
        if monotonic() > deadline:
            raise AssertionError(sp.check_output(["pw-link", "-l"], text=True))
        sleep(.05)


def feed(player):
    tone = np.zeros((4410, 2), "f4")
    tone[:, 0] = .07 * np.sin(2 * np.pi * 440 * np.arange(len(tone)) / 44100)
    try:
        while True:
            player.stdin.write(tone.tobytes())
    except BrokenPipeError:
        return


def destinations():
    nodes, ports, links, players = RouteLease("sleight-test").graph()
    return sorted(nodes[ports[dest]["node.id"]]["node.name"] for src, dest in links
                  if ports[src]["node.id"] in players)


def monitor(stream, events):
    # Bypass leaves the right channel silent. Listen for the return of the
    # right ear after each edit, including the monitor's own buffering.
    while data := stream.read(4096):
        events.append((monotonic(), float(np.max(np.abs(np.frombuffer(data, "<f4")[1::2])))))


def run(transport, example):
    preset = (Preset.comparison(2) if example else
              Preset(width_order=.5, low_bypass_hz=200, walls=DEFAULT_ROOM))
    path = Path.home() / "request.json"
    path.write_text(json.dumps(dict(preset=preset.document(), player="sleight-test",
                                    transport=transport, example=example)))
    messages, events, delays = [], [], []
    worker = sp.Popen([sys.executable, "-m", "sleight.pipewire", str(path)], stdin=sp.PIPE, stdout=sp.PIPE)
    reader = Thread(target=lambda: messages.extend(iter(worker.stdout.readline, b"")), daemon=True)
    reader.start()
    try:
        wait_for(lambda: b"attached\n" in messages)
        wait_for(lambda: any(line.startswith(b"wave ") and float(line.split()[1]) > .001 for line in messages))
        if example:
            assert destinations() == ["leftdesk"] * 2
            # The current live example receives v13 edits on the same worker.
            preset.placement_amount = .42
            preset.reflections = False
            start = len(messages)
            send(worker, {"scene": preset.scene_controls()})
            wait_for(lambda: any(line.startswith(b"wave ") and len(line.split()) == 13
                                 for line in messages[start:]))
            preset.reflections = True
            start = len(messages)
            send(worker, {"scene": preset.scene_controls()})
            wait_for(lambda: any(line.startswith(b"wave ") and len(line.split()) == 31
                                 for line in messages[start:]))
            return
        assert all(name.startswith("sleight_") for name in destinations()) and len(destinations()) == 2
        probe = sp.Popen(["parec", "--device=leftdesk.monitor", "--rate=44100", "--format=float32le",
                          "--channels=2", "--latency-msec=6", "--raw"], stdout=sp.PIPE, bufsize=0)
        thread = Thread(target=monitor, args=(probe.stdout, events), daemon=True)
        thread.start()
        try:
            wait_for(lambda: any(level > .001 for _, level in events))
            for i in range(24):
                send(worker, {"bypass": True})
                sleep(.15)
                assert events[-1][1] < .0001
                start = monotonic()
                send(worker, {"bypass": False})
                sleep(.15)
                delays.append(next((t-start)*1000 for t, level in events if t >= start and level > .001))
            before = [line.decode().split() for line in messages if line.startswith(b"timing ")][-1]
            for i in range(200):
                preset.focus = i / 200
                preset.stereo_width = 1 - i / 200
                send(worker, {"scene": preset.scene_controls()})
                sleep(.015)
        finally:
            probe.terminate()
            probe.wait()
            thread.join()
        reports = [line.decode().split() for line in messages if line.startswith(b"timing ")]
        assert int(reports[-1][1]) > 100
        pulse("set-default-sink", "rightdesk")
        sleep(1.2)
        links = sp.check_output(["pw-link", "-l"], text=True)
        assert "rightdesk:playback_FL" in links and "leftdesk:playback_FL" not in links, links
        return dict(name=transport, median=round(float(np.median(delays)), 2),
                    p95=round(float(np.percentile(delays, 95)), 2), timing=reports[-1],
                    drag_underruns=int(reports[-1][4]) - int(before[4]))
    finally:
        worker.stdin.close()
        assert worker.wait(timeout=6) == 0
        reader.join()


def main():
    assert os.environ["PULSE_SERVER"] == f"unix:{Path.home()}/pulse/native"
    assert {row.split()[1] for row in pulse("list", "sinks", "short").splitlines()} == {"leftdesk", "rightdesk"}
    results = []
    for transport in ("buffered", "native"):
        pulse("set-default-sink", "leftdesk")
        player = sp.Popen(["pacat", "--playback", "--raw", "--format=float32le", "--rate=44100",
                           "--channels=2", "--client-name=sleight-test"], stdin=sp.PIPE)
        Thread(target=feed, args=(player,), daemon=True).start()
        try:
            wait_for(lambda: destinations() == ["leftdesk"] * 2)
            run(transport, True)
            results.append(run(transport, False))
            wait_for(lambda: destinations() == ["rightdesk"] * 2)
        finally:
            player.terminate()
            player.wait()
    print(json.dumps(results))


if __name__ == "__main__":
    main()
