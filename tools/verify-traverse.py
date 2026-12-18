"""Exercise a silent PipeWire route through sleight."""

import json
import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from sleight.pipewire import pulse, records
from sleight.preset import Preset, write_json


def wait_for(check):
    for _ in range(70):
        result = check()
        if result:
            return result
        time.sleep(.1)
    raise AssertionError("PipeWire check timed out")


def streams(name):
    return [item for item in records("sink-inputs") if item["properties"].get("application.name") == name]


def feed_silence(process):
    try:
        while process.poll() is None:
            process.stdin.write(bytes(4096))
            process.stdin.flush()
    except BrokenPipeError:
        pass


def verify_live(request_file, failure=False, restart=False):
    number = lambda sink: next((s["index"] for s in records("sinks") if s["name"] == sink), None)
    physical = pulse("get-default-sink")
    owner = number(physical)
    def start_player():
        player = subprocess.Popen(
            ["pacat", "--playback", "--raw", "--format=float32le", "--rate=44100", "--channels=2",
             "--client-name=sleight-verification-player"], stdin=subprocess.PIPE,
        )
        Thread(target=feed_silence, args=(player,), daemon=True).start()
        return player

    player = start_player()
    launch = lambda: subprocess.Popen([sys.executable, "-m", "sleight.pipewire", str(request_file)],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        ordinary = wait_for(lambda: streams("sleight-verification-player"))[0]["sink"]
        route = launch()
        try:
            ready, _, _ = select.select([route.stdout], [], [], 24)
            assert ready and route.stdout.readline() == b"ready\n"
            routed = wait_for(lambda: next((s for s in streams("sleight-verification-player") if any(x["name"].startswith("sleight_") and x["index"] == s["sink"] for x in records("sinks"))), None))
            leased = next(s["name"] for s in records("sinks") if s["index"] == routed["sink"])
            assert leased.startswith("sleight_")
            try:
                wait_for(lambda: any(item["sink"] == owner for item in streams("sleight")))
            except AssertionError:
                print([(x["sink"], x["properties"].get("application.name"), x["properties"].get("target.object")) for x in records("sink-inputs")], flush=True)
                raise
            reattached = None
            if restart:
                player.terminate()
                player.wait(timeout=3)
                player = start_player()
                try:
                    wait_for(lambda: any(s["sink"] == number(leased) for s in streams("sleight-verification-player")))
                    reattached = True
                except AssertionError:
                    reattached = False
            route.stdin.write(b'{"bypass": true}\n')
            route.stdin.flush()
            if failure:
                children_file = Path(f"/proc/{route.pid}/task/{route.pid}/children")
                child = int(children_file.read_text().split()[0])
                cmdline = Path(f"/proc/{child}/cmdline").read_bytes()
                assert b"sleight.live_worker" in cmdline
                fd = os.pidfd_open(child)
                try:
                    signal.pidfd_send_signal(fd, signal.SIGKILL)
                finally:
                    os.close(fd)
                assert route.wait(timeout=10) != 0
            else:
                route.stdin.close()
                assert route.wait(timeout=10) == 0
            regular_sinks = {item["index"]: item["name"] for item in records("sinks")
                             if not item["name"].startswith("sleight_")}
            recovered = wait_for(lambda: next((regular_sinks[s["sink"]] for s in streams("sleight-verification-player")
                                                if s["sink"] in regular_sinks), None))
            assert number(leased) is None
            assert pulse("get-default-sink") == physical
            return {"physicalSink": physical, "initialSink": regular_sinks.get(ordinary),
                    "restoredSink": recovered, "recovered": True, "playerRestart": reattached, "workerFailure": failure}
        finally:
            if route.poll() is None:
                route.stdin.close()
                route.wait(timeout=10)
    finally:
        player.terminate()
        player.wait(timeout=3)


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        request = {"preset": Preset().document(), "player": "sleight-verification-player"}
        path = Path(folder) / "request.json"
        write_json(path, request)
        evidence = {
            "liveQuit": verify_live(path),
            "liveWorkerFailure": verify_live(path, failure=True),
            "livePlayerRestart": verify_live(path, restart=True),
        }
        print(json.dumps(evidence, indent=2), flush=True)
