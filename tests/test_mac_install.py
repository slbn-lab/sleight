"""Rehearse the Mac installer and uninstaller inside a scratch root.

HOME, TMPDIR, the downloads folder and every tool the scripts call point
into the scratch root: PATH holds only the fakes (uname, sw_vers, osascript,
uv, shasum, defaults, curl) and links to the named system tools below, so no
real uv or network is reached and nothing touches this machine's own files.
No Mac has run these scripts.
"""
import hashlib
import io
import os
import shutil
import tarfile
import subprocess
import tempfile
import unittest
from pathlib import Path

from sleight import CONTACT, mac_tap

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "tools/mac/install.sh"
UNINSTALL = ROOT / "tools/mac/uninstall.sh"
WORDS = {2: "two", 5: "five", 8: "eight", 10: "ten"}

# Real tools the scripts may use, linked into the scratch PATH by name.
SYSTEM = ("bash", "sed", "head", "cat", "mkdir", "date", "cp", "rm", "grep", "mv", "awk", "mktemp", "tar",
          "gzip", "chmod", "cut", "env", "dirname", "sha256sum", "id", "pgrep", "basename", "rmdir", "ls")
# The fake shasum answers through sha256sum where there is one (Linux), the real shasum otherwise (macOS).
SHASUM = '''if [[ -x $SCRATCH/sys/sha256sum ]]; then shift 2; exec "$SCRATCH/sys/sha256sum" "$@"; fi
exec /usr/bin/shasum "$@"'''

TOOLS = {
    "uname": 'case ${1:-} in -m) echo "${FAKE_ARCH:-arm64}" ;; *) echo Darwin ;; esac',
    # FAKE_UV_ARCHIVE is what github.com serves; without it the download fails.
    "curl": '''printf '%s\\n' "$*" >> "$SCRATCH/curl.log"
while [[ $# -gt 0 && $1 != -o ]]; do shift; done
[[ -n ${FAKE_UV_ARCHIVE:-} ]] || exit 22
cp "$FAKE_UV_ARCHIVE" "$2"''',
    "sw_vers": "echo 15.3.1",
    "shasum": SHASUM,
    "defaults": "exit 1",
    # FAKE_DIALOG: install, stop or fail (no GUI). The text it was given is kept.
    "osascript": '''shift; printf '%s' "$1" > "$SCRATCH/dialog.txt"
case ${FAKE_DIALOG:-install} in
    install) echo install ;;
    stop) echo "execution error: User canceled. (-128)" >&2; exit 1 ;;
    *) echo "No user interaction allowed. (-1713)" >&2; exit 1 ;;
esac''',
    # Records every call. FAKE_LIVE is what the new copy's live check prints.
    "uv": '''printf '%s\\n' "$*" >> "$SCRATCH/uv.log"
case "$1 $2" in
    "python find") exit 1 ;;
    "python dir") echo "$SCRATCH/uv-python" ;;
esac
case "$*" in
    *"python -c"*) echo "${FAKE_LIVE:-yes}" ;;
esac
exit 0''',
}


@unittest.skipUnless(os.name == "posix", "rehearses bash scripts")
class Rehearsal(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="sleight-install-test."))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        bin_ = self.scratch / "bin"
        bin_.mkdir()
        system = self.scratch / "sys"
        system.mkdir()
        for name in SYSTEM:
            found = shutil.which(name, path="/usr/bin:/bin")
            if found:
                (system / name).symlink_to(found)
        for name, body in TOOLS.items():
            tool = bin_ / name
            tool.write_text(f"#!/bin/bash\n{body}\n")
            tool.chmod(0o755)
        for name in ("home/Desktop", "tmp", "downloads"):
            (self.scratch / name).mkdir(parents=True)
        self.home = self.scratch / "home"
        self.downloads = self.scratch / "downloads"
        self.source = self.downloads / "sleight-src"
        self.archive = self.downloads / "sleight.tar.gz"
        self.make_source()
        self.support = self.home / "Library/Application Support/sleight"

    def make_source(self):
        """What the install line unpacks, as far as the installer reads it."""
        for part in ("pyproject.toml", "src/sleight/__init__.py", "src/sleight/app.py", "tools/mac/uninstall.sh",
                     "tools/uv-release.txt"):
            (self.source / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / part, self.source / part)
        self.archive.write_bytes(b"archive")

    def run_script(self, script, *args, answer="", bins=("bin",), cwd=None, **env):
        path = ":".join(str(self.scratch / name) for name in (*bins, "sys"))
        environment = {"PATH": path, "HOME": str(self.home), "TMPDIR": str(self.scratch / "tmp"),
                       "SCRATCH": str(self.scratch), **env}
        return subprocess.run([str(self.scratch / "sys/bash"), str(script), *map(str, args)], input=answer,
                              capture_output=True, text=True, env=environment, timeout=60, cwd=cwd or self.scratch)

    def install(self, **env):
        return self.run_script(INSTALL, self.source, self.archive, **env)

    def uv_calls(self):
        log = self.scratch / "uv.log"
        return log.read_text().splitlines() if log.exists() else []

    def test_the_warning_comes_first_and_stop_installs_nothing(self):
        done = self.install(FAKE_DIALOG="stop")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "I installed nothing.\n")
        self.assertFalse(self.support.exists())
        self.assertEqual(self.uv_calls(), [])
        self.assertTrue(self.archive.exists())
        text = (self.scratch / "dialog.txt").read_text()
        lines = text.splitlines()
        self.assertEqual(lines[0], "Things not yet tried on a Mac")
        self.assertEqual(lines[-1], "sleight-install-untested-mac")
        self.assertIn(f"send the text to {CONTACT}.", text)
        self.assertIn("bash ~/Library/Application\\ Support/sleight/uninstall.sh", text)

    def test_the_warning_states_the_code_as_it_stands(self):
        text = INSTALL.read_text()
        # The silence and no-audio limits in the warning are the worker's own.
        self.assertIn(f"stops after {WORDS[int(mac_tap.SILENT_AFTER)]} seconds, "
                      f"or {WORDS[int(mac_tap.FIRST_BUFFER)]} if macOS sends nothing at all", text)
        self.assertIn("Once live hears sound, it silences every other app", text)
        self.assertNotIn("need your eye", text)
        # The app's own messages name the same person as the installer.
        for problem in (mac_tap.unnamed(mac_tap.ALONE), mac_tap.unreadable(), mac_tap.refused(OSError("x"))):
            self.assertIn(f"for {CONTACT}.", problem.cause)

    def test_install_continues_only_after_install_or_a_typed_yes(self):
        done = self.install(FAKE_DIALOG="fail", answer="no\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Things not yet tried on a Mac", done.stdout)
        self.assertTrue(done.stdout.endswith("I installed nothing.\n"))
        self.assertFalse(self.support.exists())
        # No terminal to answer from counts as stop.
        done = self.install(FAKE_DIALOG="fail")
        self.assertTrue(done.stdout.endswith("I installed nothing.\n"))
        self.assertFalse(self.support.exists())
        done = self.install(FAKE_DIALOG="fail", answer="yes\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("sleight is installed.", done.stdout)
        for launcher in ("Desktop/sleight.command", "Applications/sleight.command"):
            self.assertIn("# sleight launcher", (self.home / launcher).read_text())
        self.assertTrue((self.support / "uninstall.sh").exists())
        # The install line removes its own folder; the installer leaves it to the line.
        self.assertTrue(self.archive.exists())
        self.assertEqual(list((self.scratch / "tmp").iterdir()), [])
        self.assertIn("sync --locked --no-dev --project", "\n".join(self.uv_calls()))
        launcher = (self.home / "Desktop/sleight.command").read_text()
        self.assertIn("run --locked --no-dev --project", launcher)

    def test_the_dialog_install_button_and_the_rehearsal_switch(self):
        done = self.install(FAKE_DIALOG="install", FAKE_LIVE="yes")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Live system sound is available on macOS 15.3.1.", done.stdout)
        self.assertIn("uninstall.sh", done.stdout)
        (self.scratch / "dialog.txt").unlink()
        self.make_source()
        done = self.install(SLEIGHT_INSTALL_REHEARSAL="1")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((self.scratch / "dialog.txt").exists())

    def test_contact_is_read_from_the_package(self):
        init = self.source / "src/sleight/__init__.py"
        init.write_text(init.read_text().replace(CONTACT, "sleight@example.org"))
        self.install(FAKE_DIALOG="stop")
        self.assertIn("send the text to sleight@example.org.", (self.scratch / "dialog.txt").read_text())
        # A refusal after the warning names the same person.
        failed = self.install(FAKE_DIALOG="install", FAKE_LIVE="library")
        self.assertIn("sleight-install-library", failed.stderr)
        self.assertIn("send it to sleight@example.org.", failed.stderr)
        init.write_text("NAME = \"sleight\"\n")
        missing = self.install(FAKE_DIALOG="install")
        self.assertEqual(missing.returncode, 1)
        self.assertTrue(missing.stderr.rstrip().endswith("sleight-install-source"))

    def test_uninstall_removes_what_was_brought_and_keeps_the_rest(self):
        self.assertEqual(self.install(FAKE_DIALOG="install").returncode, 0)
        temp = self.scratch / "tmp"
        unrelated = ("sleight.wav", "sleight.notes", "sleight-live.a", "sleight-save.b", "sleight-trial.c")
        for name in unrelated:
            (temp / name).write_text("keep")
        (temp / "sleight.abc").mkdir()
        (temp / "sleight.abc/notes").write_text("keep")
        (temp / "sleight-live-x").mkdir()
        (temp / "unrelated.txt").write_text("keep")
        (self.support / "logs").mkdir()
        (self.support / "logs/app.log").write_text("log")
        done = self.run_script(UNINSTALL)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(self.support.exists())
        self.assertFalse((self.home / "Desktop/sleight.command").exists())
        self.assertFalse((self.home / "Applications/sleight.command").exists())
        for name in (*unrelated, "sleight.abc/notes"):
            self.assertEqual((temp / name).read_text(), "keep")
        self.assertTrue((temp / "unrelated.txt").exists())
        self.assertTrue((temp / "sleight-live-x").exists())
        # The Python it installed goes; uv was already on PATH, so it stays.
        self.assertIn("python uninstall 3.12.14", self.uv_calls())
        self.assertNotIn("cache clean", self.uv_calls())
        self.assertIn("uv was here before sleight, so it stays.", done.stdout)
        self.assertIn("Screen & System Audio Recording: turn off Terminal.", done.stdout)

    def fake_uv_archive(self, target="aarch64-apple-darwin"):
        """What uv's GitHub release holds for this Mac: uv and uvx in one folder."""
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            for tool in ("uv", "uvx"):
                body = f"#!/bin/bash\n{TOOLS['uv']}\n".encode()
                info = tarfile.TarInfo(f"uv-{target}/{tool}")
                info.size, info.mode = len(body), 0o755
                archive.addfile(info, io.BytesIO(body))
        path = self.scratch / "uv-release.tar.gz"
        path.write_bytes(data.getvalue())
        return path

    def pin(self, file, digest):
        pins = self.source / "tools/uv-release.txt"
        lines = [line for line in pins.read_text().splitlines() if not line.endswith("  " + file)]
        pins.write_text("\n".join(lines + [f"{digest}  {file}"]) + "\n")

    def test_a_missing_uv_comes_from_its_release_only_when_the_checksum_matches(self):
        archive = self.fake_uv_archive()
        no_uv = self.scratch / "no-uv"
        no_uv.mkdir()
        for tool in (self.scratch / "bin").iterdir():
            if tool.name != "uv":
                (no_uv / tool.name).symlink_to(tool)
        # The pinned hash is the real release's, so this archive is refused.
        done = self.install(FAKE_DIALOG="install", FAKE_UV_ARCHIVE=str(archive), bins=("no-uv",))
        self.assertEqual(done.returncode, 1)
        self.assertTrue(done.stderr.rstrip().endswith("sleight-install-uv-checksum"), done.stderr)
        self.assertIn("I installed nothing.", done.stderr)
        self.assertFalse((self.home / ".local/bin/uv").exists())
        self.assertFalse(self.support.exists())
        self.assertEqual(list((self.scratch / "tmp").iterdir()), [])
        self.assertEqual((self.scratch / "curl.log").read_text().split()[-3:-2],
                         ["https://github.com/astral-sh/uv/releases/download/0.12.19/uv-aarch64-apple-darwin.tar.gz"])
        # No download at all.
        done = self.install(FAKE_DIALOG="install", bins=("no-uv",))
        self.assertTrue(done.stderr.rstrip().endswith("sleight-install-uv-download"), done.stderr)
        self.assertFalse(self.support.exists())
        # With the archive's own hash pinned, uv is installed where Astral's installer puts it.
        self.pin("uv-aarch64-apple-darwin.tar.gz", hashlib.sha256(archive.read_bytes()).hexdigest())
        done = self.install(FAKE_DIALOG="install", FAKE_UV_ARCHIVE=str(archive), bins=("no-uv",))
        self.assertEqual(done.returncode, 0, done.stderr)
        for tool in ("uv", "uvx"):
            self.assertTrue(os.access(self.home / ".local/bin" / tool, os.X_OK))
        manifest = (self.support / "installed-by-sleight").read_text()
        self.assertIn(f"uv={self.home}/.local/bin/uv\nuv_ours=yes", manifest)
        self.assertEqual(list((self.scratch / "tmp").iterdir()), [])
        # An Intel Mac asks for its own archive.
        self.make_source()
        self.install(FAKE_DIALOG="install", FAKE_ARCH="x86_64", bins=("no-uv",), HOME=str(self.scratch / "intel"))
        self.assertIn("uv-x86_64-apple-darwin.tar.gz", (self.scratch / "curl.log").read_text())

    def test_the_uv_pins_are_the_release_s_own(self):
        pins = (ROOT / "tools/uv-release.txt").read_text()
        self.assertIn("version 0.12.19\n", pins)
        self.assertIn("https://github.com/astral-sh/uv/releases/tag/0.12.19", pins)
        for line in pins.splitlines():
            if not line.startswith(("#", "version")):
                self.assertRegex(line, r"^[0-9a-f]{64}  uv-[a-z0-9_-]+\.(tar\.gz|zip)$")
        for target in ("aarch64-apple-darwin.tar.gz", "x86_64-apple-darwin.tar.gz", "x86_64-pc-windows-msvc.zip",
                       "aarch64-pc-windows-msvc.zip", "i686-pc-windows-msvc.zip"):
            self.assertIn("  uv-" + target, pins)
        self.assertNotIn("astral.sh/uv", INSTALL.read_text())
        self.assertNotIn("| sh", INSTALL.read_text())


if __name__ == "__main__":
    unittest.main()
