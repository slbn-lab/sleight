"""sleight sends nothing anywhere: starting it and loading every worker opens no socket.

A Python audit hook sees every socket sleight's own Python code could
create, connect, bind or resolve, and every urllib request. It does not see
inside Qt's C++ (on Linux Qt itself may talk to the desktop's session bus),
so this holds for sleight's code and the Python libraries it loads.
PySide6.QtQml loads the PySide6.QtNetwork binding by itself on import; the
source scan below shows sleight's own code never reaches for it.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

WORKERS = ("worker", "live_worker", "device_input", "mac_tap", "windows_tap", "windows_restore", "pipewire")
CLIENTS = ("urllib.request", "http.client", "requests", "urllib3", "httpx", "aiohttp", "ftplib", "smtplib",
           "xmlrpc.client")
PROBE = f"""
import importlib, json, sys
seen = []
sys.addaudithook(lambda event, args: seen.append(event) if event.startswith(("socket.", "urllib.")) else None)
sys.argv = ["sleight", "--smoke"]
import sleight.app
for name in {WORKERS!r}:
    importlib.import_module("sleight." + name)
code = sleight.app.main()
print(json.dumps({{"code": code, "events": sorted(set(seen)),
                  "clients": sorted(name for name in {CLIENTS!r} if name in sys.modules)}}))
"""


class NoNetwork(unittest.TestCase):
    def test_start_and_workers_open_no_socket_and_load_no_client(self):
        with tempfile.TemporaryDirectory(prefix="sleight-network-test.") as root:
            env = {**os.environ, "HOME": root, "XDG_DATA_HOME": str(Path(root) / "data"),
                   "LOCALAPPDATA": str(Path(root) / "local"), "QT_QPA_PLATFORM": "offscreen",
                   "QT_QUICK_BACKEND": "software"}
            done = subprocess.run([sys.executable, "-c", PROBE], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        found = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(found, {"code": 0, "events": [], "clients": []})

    def test_sleight_s_own_code_names_no_network_api(self):
        imports = re.compile(r"(?m)^\s*(?:import|from)\s+(socket|urllib|http|requests|urllib3|httpx|aiohttp|ftplib|"
                             r"smtplib|xmlrpc|PySide6\.QtNetwork)\b")
        qt = re.compile(r"\b(QtNetwork|QNetwork\w*|XMLHttpRequest|WebSocket)\b")
        for path in sorted((ROOT / "src/sleight").rglob("*")):
            if path.suffix in (".py", ".qml", ".js") and "examples" not in path.parts:
                text = path.read_text(encoding="utf-8")
                self.assertEqual(imports.findall(text) + qt.findall(text), [], path.relative_to(ROOT))

if __name__ == "__main__":
    unittest.main()
