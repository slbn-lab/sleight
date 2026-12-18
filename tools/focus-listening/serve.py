"""Loopback-only listening test with atomic answers and a fixed Paseo handoff."""

import argparse
import hashlib
import json
import os
import secrets
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from session import trial, summarize


def atomic(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(tmp, path)


def serve(root, port, agent):
    manifest = json.loads((root / "manifest.json").read_text())
    digest = hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    record = root / "session.json"
    state = (
        json.loads(record.read_text())
        if record.exists()
        else dict(seed=secrets.randbits(48), answers=[], manifest=digest)
    )
    assert state["manifest"] == digest
    atomic(record, state)

    def view():
        t = trial(state["seed"], state["answers"])
        if t is None:
            return dict(done=True, sent=state.get("sent", False))
        audio = manifest["audio"][t["task"]]
        return dict(
            index=t["index"],
            stage=t["stage"],
            moving=t["task"] == "sweep",
            tracks=[audio[k] for k in t["keys"]],
            dry=audio["dry"],
        )

    def finish():
        report = root / "results.json"
        result = summarize(state["seed"], state["answers"])
        atomic(
            report,
            dict(
                **state,
                **result,
                conditions=manifest["modes"],
                source=manifest["song"],
                module=manifest["module"],
            ),
        )
        if agent and not state.get("sent"):
            prompt = f"Nova has completed the sleight headphone session. Read {report} and its sibling manifest.json. Use the raw blind trials and decision to continue the agreed Focus work automatically. Treat this as one listener. Report the outcome and verify the selected next implementation against the appropriate references."
            try:
                subprocess.run(
                    [
                        "paseo",
                        "send",
                        agent,
                        "--behavior",
                        "queue",
                        "--no-wait",
                        "--prompt",
                        prompt,
                    ],
                    check=True,
                    timeout=20,
                )
            except (OSError, subprocess.SubprocessError):
                return
            state["sent"] = True
            atomic(record, state)

    class Handler(BaseHTTPRequestHandler):
        def reply(self, data, mime="application/json", status=200):
            if not isinstance(data, bytes):
                data = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                return self.reply(
                    Path(__file__).with_name("index.html").read_bytes(),
                    "text/html; charset=utf-8",
                )
            if path == "/trial":
                return self.reply(view())
            if path == "/results.json" and (root / "results.json").exists():
                return self.reply((root / "results.json").read_bytes())
            names = {
                name for group in manifest["audio"].values() for name in group.values()
            }
            if path.startswith("/audio/") and path[7:] in names:
                return self.reply((root / path.lstrip("/")).read_bytes(), "audio/wav")
            return self.reply({}, status=404)

        def do_POST(self):
            origin = self.headers.get("Origin")
            if (
                origin != f"http://127.0.0.1:{port}"
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self.reply({}, status=403)
            if self.path == "/finish" and view().get("done"):
                finish()
                return self.reply(view())
            if self.path != "/answer":
                return self.reply({}, status=404)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size < 1024:
                    raise ValueError()
                data = json.loads(self.rfile.read(size))
                t = view()
                if data.pop("index") != t.get("index"):
                    return self.reply(t, status=409)
                expected = (
                    {"pick": (-1, 0, 1)}
                    if len(t["tracks"]) == 2
                    else {
                        "tone": range(1, 6),
                        "outside": range(1, 6),
                        **(
                            {"smooth": range(1, 6)}
                            if t["moving"]
                            else {
                                "direction": (
                                    "front",
                                    "behind",
                                    "above",
                                    "elsewhere",
                                    "unsure",
                                )
                            }
                        ),
                    }
                )
                if set(data) != set(expected) or any(
                    data[k] not in values for k, values in expected.items()
                ):
                    raise ValueError()
            except (TypeError, KeyError, ValueError):
                return self.reply({}, status=400)
            saved = {**state, "answers": [*state["answers"], data]}
            atomic(record, saved)
            state.update(saved)
            if view().get("done"):
                finish()
            self.reply(view())

    HTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--port", type=int, default=18746)
    p.add_argument("--agent")
    a = p.parse_args()
    serve(a.directory, a.port, a.agent)
