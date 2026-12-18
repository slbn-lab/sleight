"""Find user-installed VST3 bundles for the current platform."""

import os
import sys
from pathlib import Path

PLUGINS = {
    "micro": ("dearVR MICRO", "ABCDEF019182FAEB70726F6A64656D69"),
    "wider": ("Wider", "56535450765772776964657200000000"),
}


def vst_roots(platform=None, home=None, env=None):
    platform = sys.platform if platform is None else platform
    home = Path.home() if home is None else Path(home)
    env = os.environ if env is None else env
    if platform == "win32":
        common = Path(env.get("CommonProgramFiles", r"C:\Program Files\Common Files"))
        local = Path(env.get("LOCALAPPDATA", home / "AppData" / "Local"))
        return (local / "Programs" / "Common" / "VST3", common / "VST3")
    if platform == "darwin":
        return (home / "Library/Audio/Plug-Ins/VST3", Path("/Library/Audio/Plug-Ins/VST3"))
    return (home / ".vst3/yabridge", home / ".vst3", Path("/usr/lib/vst3"), Path("/usr/local/lib/vst3"))


def discover(overrides=None, roots=None):
    overrides = overrides or {}
    roots = vst_roots() if roots is None else roots
    found = {}
    for key, (name, _) in PLUGINS.items():
        # A place that can no longer be read counts as empty. Later places are still searched.
        def located(search):
            try:
                return search()
            except (OSError, RuntimeError):
                return None

        if key in overrides:
            path = Path(overrides[key]).expanduser()
            chosen = located(lambda path=path: str(path.resolve()) if path.exists() and path.suffix.lower() == ".vst3" else None)
            if chosen:
                found[key] = chosen
            continue
        for root in roots:
            def search(root=root, name=name):
                direct = root / f"{name}.vst3"
                candidates = [direct] if direct.exists() else sorted(root.glob(f"*/{name}.vst3"))
                candidate = next((item for item in candidates if item.exists()), None)
                return str(candidate.resolve()) if candidate else None
            candidate = located(search)
            if candidate:
                found[key] = candidate
                break
    return found
