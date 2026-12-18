import configparser
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform.startswith("linux"), "the Linux desktop entry")
class DesktopEntryTest(unittest.TestCase):
    def test_menu_follows_assembly_lifecycle(self):
        script = Path(__file__).resolve().parents[1] / "tools/prepare-desktop.sh"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cli = root / "assembly"
            cli.touch(mode=0o755)
            menu = root / "applications"
            accepted = menu / "sleight.desktop"
            trial = menu / "sleight-trial.desktop"

            def prepare(build, mode, *args):
                tree = root / build
                (tree / "dist").mkdir(parents=True, exist_ok=True)
                (tree / "dist/sleight.AppImage").touch()
                subprocess.run(
                    ["bash", script, *args], check=True, cwd=tree,
                    env=dict(os.environ, ASSEMBLY_MODE=mode, XDG_DATA_HOME=folder,
                             ASSEMBLY_CANDIDATE="sleight-test", PATH=f"{root}:{os.environ['PATH']}"),
                )
                return tree

            prepare("first trial", "trial")
            self.assertFalse(accepted.exists())
            prepare("stable", "accepted")
            original = accepted.read_bytes()
            tree = prepare("next trial", "trial")
            prepare("first trial", "trial", "remove")
            config = configparser.ConfigParser(interpolation=None)
            config.read(trial)
            entry = config["Desktop Entry"]
            self.assertEqual(entry["Name"], "sleight trial")
            icon = Path(entry["Icon"]).relative_to(tree)
            self.assertEqual(icon.as_posix(), "src/sleight/listener-moon.png")
            self.assertTrue((script.parents[1] / icon).is_file())
            self.assertEqual(entry["Path"], str(tree))
            self.assertEqual(entry["Exec"], f'"{cli}" launch sleight-test')
            logs = {mode: root / mode / "sleight/logs" for mode in ("sleight", "sleight-trial")}
            for place in logs.values():
                place.mkdir(parents=True)
                (place / "app.log").write_text("log")
            prepare("next trial", "trial", "remove")
            self.assertFalse(trial.exists())
            # The trial's log goes with it; the accepted app's stays.
            self.assertFalse(logs["sleight-trial"].exists())
            self.assertTrue((logs["sleight"] / "app.log").exists())
            self.assertEqual(accepted.read_bytes(), original)
            for _ in range(2):
                prepare("next trial", "accepted")
            self.assertIn("Exec=bash tools/launch-desktop.sh\n", accepted.read_text())
            self.assertIn("Name=sleight\n", accepted.read_text())
            self.assertIn(f"Path={tree}\n", accepted.read_text())
            self.assertEqual((tree / "dist/mode").read_text(), "accepted\n")
