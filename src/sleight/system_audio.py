"""Which program borrows the whole system's sound on this platform."""

import importlib
import sys

BACKENDS = {"darwin": "sleight.mac_tap", "win32": "sleight.windows_tap"}


def system_backend():
    """Module to run for live system audio here, or an empty string."""
    name = BACKENDS.get(sys.platform, "")
    if not name:
        return ""
    try:
        return name if importlib.import_module(name).available() else ""
    except Exception:
        return ""
