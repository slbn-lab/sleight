"""Audit the dependencies sleight ships for known vulnerabilities.

    uv run --locked python tools/audit.py

Exports the locked runtime set (no dev tools) with its hashes, every
platform's markers included, and asks pip-audit about each pin. pip-audit
asks PyPI's vulnerability data over the network. Without a connection to
pypi.org this prints a line starting DEPENDENCY AUDIT SKIPPED and exits 0, so
an offline line run still finishes and its log says the audit did not happen.
The hosted workflow runs the same script where the network is always there.
"""

import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def online(host="pypi.org", port=443, timeout=5):
    try:
        socket.create_connection((host, port), timeout=timeout).close()
        return True
    except OSError:
        return False


def main():
    with tempfile.TemporaryDirectory(prefix="sleight-audit.") as folder:
        requirements = Path(folder) / "requirements.txt"
        subprocess.run(["uv", "export", "--locked", "--no-dev", "--no-emit-project", "--format", "requirements-txt",
                        "--quiet", "-o", str(requirements)], cwd=ROOT, check=True)  # noqa: S607 - uv runs this check
        if not online():
            print("DEPENDENCY AUDIT SKIPPED: pypi.org could not be reached, so no package was checked.", flush=True)
            return 0
        done = subprocess.run([sys.executable, "-m", "pip_audit", "--disable-pip", "--require-hashes", "--progress-spinner",
                               "off", "-r", str(requirements)], cwd=ROOT)
        return done.returncode


if __name__ == "__main__":
    raise SystemExit(main())
