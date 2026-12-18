"""A scoped Linux routing lease using PipeWire's PulseAudio service."""

import json
import os
import select
import shutil
import subprocess
import sys
import time
from contextlib import AbstractContextManager
from uuid import uuid4

from . import protocol


def pulse(*args):
    return subprocess.check_output(["pactl", *args], text=True, timeout=3).strip()


def records(kind):
    return json.loads(pulse("--format=json", "list", kind))


def available():
    if not sys.platform.startswith("linux") or not all(shutil.which(cmd) for cmd in ("pactl", "parec", "pacat", "pw-dump", "pw-link")):
        return False
    try:
        return "PipeWire" in pulse("info")
    except (OSError, subprocess.SubprocessError):
        return False


class RouteLease(AbstractContextManager):
    def __init__(self, application, native=False):
        self.native = native
        self.application = application.lower()
        self.sink = "sleight_" + uuid4().hex[:12]
        self.module = ""
        self.moved = {}

    def __enter__(self):
        if self.native:
            return self
        self.module = pulse("load-module", "module-null-sink", f"sink_name={self.sink}",
                            "format=float32le", "rate=44100", "channels=2",
                            "sink_properties=device.description=sleight")
        return self

    def graph(self):
        objects = json.loads(subprocess.check_output(["pw-dump"], timeout=3))
        nodes, ports, links = {}, {}, set()
        clients = {}
        for obj in objects:
            info = obj.get("info") or {}
            kind = obj["type"].rsplit(":", 1)[-1]
            props = info.get("props", {})
            if kind == "Node":
                nodes[obj["id"]] = props
            elif kind == "Client":
                clients[obj["id"]] = props
            elif kind == "Port":
                ports[obj["id"]] = props
            elif kind == "Link" and info.get("state") in ("active", "paused"):
                links.add((info["output-port-id"], info["input-port-id"]))
        players = set()
        for node, props in nodes.items():
            if props.get("media.class") != "Stream/Output/Audio":
                continue
            client = clients.get(props.get("client.id"), {})
            aliases = [p.get(k, "") for p in (props, client) for k in
                       ("application.name", "application.process.binary", "node.name")]
            if self.application in (str(name).lower() for name in aliases):
                players.add(node)
        return nodes, ports, links, players

    @staticmethod
    def link(source, destination, disconnect=False):
        args = ["pw-link", *(["-d"] if disconnect else []), str(source), str(destination)]
        # Nodes can disappear between a snapshot and a link request. Verify on
        # the next snapshot before removing an ordinary playback link.
        return subprocess.run(args, capture_output=True, timeout=3).returncode == 0

    def connect_filter(self, target, graph):
        nodes, ports, links, _ = graph

        def channels(name, direction):
            return {p.get("audio.channel"): key for key, p in ports.items()
                    if p.get("port.direction") == direction and
                    nodes.get(p.get("node.id"), {}).get("node.name") == name}

        outputs = channels(self.sink, "out")
        inputs = channels(target, "in")
        if not all(ch in inputs and ch in outputs for ch in ("FL", "FR")):
            return False
        desired = {(outputs[ch], inputs[ch]) for ch in ("FL", "FR")}
        for source, dest in links - desired:
            if source in outputs.values() and not self.link(source, dest, disconnect=True):
                return False
        for source, dest in desired - links:
            if not self.link(source, dest):
                return False
        return desired <= links

    def follow_player(self, graph=None):
        nodes, ports, links, players = graph or self.graph()
        inputs = {p.get("audio.channel"): port for port, p in ports.items()
                  if p.get("port.direction") == "in" and
                  nodes.get(p.get("node.id"), {}).get("node.name") == self.sink}
        outputs = {port: p for port, p in ports.items() if p.get("node.id") in players
                   and p.get("port.direction") == "out"}
        if not outputs:
            return False
        # Connect all source channels before taking away the ordinary route.
        if any(p.get("audio.channel") not in inputs for p in outputs.values()):
            return False
        complete = True
        for port, p in outputs.items():
            target = inputs[p["audio.channel"]]
            if (port, target) not in links:
                self.link(port, target)
                complete = False
        if not complete:
            return False
        moved = {}
        for source, dest in links:
            if source not in outputs or dest in inputs.values():
                continue
            destination = ports.get(dest, {})
            sink = nodes.get(destination.get("node.id"), {})
            if sink.get("media.class") != "Audio/Sink":
                continue
            # Use stable port serials across polls. PipeWire recycles graph IDs.
            if self.link(source, dest, disconnect=True):
                moved.setdefault(outputs[source]["object.serial"], set()).add(destination["object.serial"])
            else:
                complete = False
        # A new default may have given the player a new route mid-session.
        # Keep simultaneous destinations, but do not resurrect old speakers.
        self.moved.update(moved)
        return complete

    def __exit__(self, *_error):
        try:
            if self.moved:
                nodes, ports, links, _ = self.graph()
                current = {p.get("object.serial"): port for port, p in ports.items()}
                routed = {src for src, dst in links
                          if (sink := nodes.get(ports.get(dst, {}).get("node.id"), {})).get("media.class")
                          == "Audio/Sink" and sink.get("node.name") != self.sink}
                for source, destinations in self.moved.items():
                    if source in current and current[source] not in routed:
                        for dest in destinations:
                            if dest in current:
                                self.link(current[source], current[dest])
        finally:
            if self.module:
                pulse("unload-module", self.module)


def send(process, command):
    process.stdin.write((json.dumps(command) + "\n").encode("utf-8"))
    process.stdin.flush()


def supervise(request_path):
    if not available():
        return 2
    with open(request_path, encoding="utf-8") as handle:
        request = json.load(handle)
    physical = pulse("get-default-sink")
    native = request.get("transport") == "native"
    example = request.get("example", False)
    with RouteLease(request.get("player", "tauon"), native) as route:
        worker = subprocess.Popen(
            [sys.executable, "-m", "sleight.live_worker", request_path, route.sink, physical],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
        )
        try:
            deadline = time.monotonic() + 20
            connected = False
            last_attached = None
            next_route_check = 0
            pending = b""
            while worker.poll() is None:
                now = time.monotonic()
                if not connected and now >= deadline:
                    return 3
                if connected and now >= next_route_check:
                    target = pulse("get-default-sink")
                    graph = route.graph()
                    if native:
                        if not route.connect_filter(target, graph):
                            if now > deadline:
                                return 3
                            next_route_check = now + .05
                            continue
                        deadline = now + 2
                    elif target != physical and target != route.sink:
                        send(worker, {"target": target})
                        physical = target
                    # A trial only supplies its generated phrase. It never
                    # links or disconnects another application's stream.
                    attached = example or route.follow_player(graph)
                    if attached != last_attached:
                        print("attached" if attached else "waiting", flush=True)
                        last_attached = attached
                    next_route_check = now + (.05 if not attached and graph[3] else .3)
                inputs = [sys.stdin, worker.stdout]
                wait = max(0, min(.3, next_route_check - now)) if connected else .3
                ready, _, _ = select.select(inputs, [], [], wait)
                if sys.stdin in ready:
                    chunk = os.read(sys.stdin.fileno(), 65536)
                    if not chunk:
                        return 0
                    # A drag can deliver several complete controls in one read.
                    lines = (pending + chunk).split(b"\n")
                    pending = lines.pop()
                    if len(pending) > protocol.LINE_LIMIT:
                        pending = b""
                    for line in lines:
                        command = protocol.command_from(protocol.object_from(line.decode("utf-8", errors="replace")))
                        if command is not None:
                            send(worker, command)
                if worker.stdout in ready:
                    event = worker.stdout.readline()
                    if connected and event.startswith((b"timing ", b"wave ")):
                        print(event.decode("utf-8", errors="replace").strip(), flush=True)
                        continue
                    if event != b"ready\n":
                        return 3
                    connected = True
                    print("ready", flush=True)
            return worker.returncode or 3
        finally:
            worker.stdin.close()
            try:
                worker.wait(timeout=2)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()


if __name__ == "__main__":
    from . import logbook
    logbook.start("sleight.pipewire")
    raise SystemExit(supervise(sys.argv[1]))
