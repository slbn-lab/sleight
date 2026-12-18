"""The one-paste install lines in README.md, run as pasted inside a scratch root.

Each line gets a fake sleight archive whose installer only records how it was
called. curl and the archive server are local; TMPDIR and TEMP point into the
scratch root, so every folder a line makes is visible and must be gone after.
The Windows line and the PowerShell parse need ``pwsh`` (PowerShell 7) on
PATH or in SLEIGHT_PWSH and are skipped without it; PowerShell 7's parser is
not Windows PowerShell 5.1's, which the hosted workflow parses with.
"""
import hashlib
import http.server
import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
SYSTEM = ("bash", "zsh", "sed", "head", "cat", "cp", "mkdir", "rm", "mktemp", "tar", "gzip", "cut", "sha256sum", "env",
          "printf", "dirname", "ls")
PWSH = os.environ.get("SLEIGHT_PWSH") or shutil.which("pwsh")


def line(language):
    section = README[README.index("## On a Mac" if language == "sh" else "## On Windows"):]
    return re.search(rf"```{language}\n(.+?)\n```", section, re.S).group(1)


def quoted(path):
    """A PowerShell single-quoted string."""
    return "'" + str(path).replace("'", "''") + "'"


def archive(installer_path, installer):
    """A sleight archive as git archive --prefix=sleight/ makes it."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        body = installer.encode()
        info = tarfile.TarInfo(f"sleight/{installer_path}")
        info.size, info.mode = len(body), 0o755
        tar.addfile(info, io.BytesIO(body))
    return data.getvalue()


class Scratch(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="sleight-line-test."))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.tmp = self.scratch / "tmp"
        self.tmp.mkdir()
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        for name in SYSTEM:
            found = shutil.which(name, path="/usr/bin:/bin")
            if found:
                (self.bin / name).symlink_to(found)

    def tool(self, name, body):
        path = self.bin / name
        if path.is_symlink():
            path.unlink()
        path.write_text(f"#!/bin/bash\n{body}\n")
        path.chmod(0o755)

    def leftovers(self):
        return sorted(path.name for path in self.tmp.iterdir())


@unittest.skipUnless(os.name == "posix", "pastes into bash and zsh")
class MacLine(Scratch):
    def setUp(self):
        super().setUp()
        self.archive = self.scratch / "served.tar.gz"
        self.archive.write_bytes(archive("tools/mac/install.sh",
                                         'printf "%s\\n" "$@" > "$SCRATCH/installed"\nexit "${FAKE_EXIT:-0}"\n'))
        self.tool("curl", 'while [[ $# -gt 0 && $1 != -o ]]; do shift; done\ncp "$SCRATCH/served.tar.gz" "$2"')
        self.tool("shasum", 'if [[ -x $SCRATCH/bin/sha256sum ]]; then shift 2; exec "$SCRATCH/bin/sha256sum" "$@"; fi\n'
                            'exec /usr/bin/shasum "$@"')

    def paste(self, shell, digest, **env):
        text = line("sh").replace("ARCHIVE_URL", "https://example.invalid/sleight.tar.gz").replace("ARCHIVE_SHA256", digest)
        command = [str(self.bin / shell), "-f" if shell == "zsh" else "--norc", "-c", text]
        return subprocess.run(command, capture_output=True, text=True, timeout=30, cwd=self.scratch,
                              env={"PATH": str(self.bin), "HOME": str(self.scratch), "TMPDIR": str(self.tmp),
                                   "SCRATCH": str(self.scratch), **env})

    def test_the_line_runs_the_installer_only_after_the_checksum_matches(self):
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        shells = [shell for shell in ("bash", "zsh") if (self.bin / shell).exists()]
        self.assertIn("bash", shells)
        for shell in shells:
            with self.subTest(shell):
                done = self.paste(shell, digest)
                self.assertEqual(done.returncode, 0, done.stderr)
                source, kept = (self.scratch / "installed").read_text().splitlines()
                self.assertTrue(source.startswith(str(self.tmp) + "/") and source.endswith("/src"), source)
                self.assertEqual(kept, str(Path(source).parent / "sleight.tar.gz"))
                self.assertEqual(self.leftovers(), [])
                (self.scratch / "installed").unlink()
                # A refusal from the installer still leaves no folder behind.
                # The line's own status is its clean-up's; the result is in the state left.
                self.paste(shell, digest, FAKE_EXIT="1")
                self.assertTrue((self.scratch / "installed").exists())
                self.assertEqual(self.leftovers(), [])
                (self.scratch / "installed").unlink()
                # A mismatch changes nothing and runs nothing from the download.
                done = self.paste(shell, "0" * 64)
                self.assertFalse((self.scratch / "installed").exists())
                self.assertEqual(done.stderr.splitlines(), [
                    "", "Things left as they were", "", "I installed nothing.",
                    "The download does not match the checksum you were given.",
                    "Paste the line again. If this returns, ask for a new link and checksum.", "", "sleight-install-checksum"])
                self.assertEqual(self.leftovers(), [])

    def test_the_line_names_no_fixed_folder(self):
        text = line("sh")
        self.assertNotIn("/tmp", text)
        self.assertIn("mktemp -d", text)
        self.assertTrue(text.endswith('; rm -rf "$t"'))


class WindowsLine(Scratch):
    @unittest.skipUnless(PWSH and os.name == "posix", "uses a shell stand-in for the installed Python")
    def test_uninstall_preserves_pending_volume_recovery(self):
        # Redirect Windows shell folders before running the actual script.
        # The native restore itself is exercised in test_windows_tap.
        root = self.scratch / "sleight"
        copy = root / "copies/one"
        init = copy / "src/sleight/__init__.py"
        init.parent.mkdir(parents=True)
        shutil.copy(ROOT / "src/sleight/__init__.py", init)
        journal = root / "live-volumes.json"
        journal.write_text("pending")
        shortcut = self.scratch / "sleight restore volumes.lnk"
        shortcut.touch()
        script = self.scratch / "uninstall.ps1"
        source = (ROOT / "tools/windows/uninstall.ps1").read_text()
        for folder in ("Programs", "Startup", "Desktop"):
            source = source.replace(f"[Environment]::GetFolderPath('{folder}')", "$env:LOCALAPPDATA")
        self.assertNotIn("GetFolderPath", source)
        script.write_text(source.replace("Get-CimInstance Win32_Process", "@()"))

        def remove(*args):
            return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-File", str(script), *args],
                                  cwd=self.scratch, text=True, capture_output=True, timeout=30,
                                  env={**os.environ, "LOCALAPPDATA": str(self.scratch),
                                       "USERPROFILE": str(self.scratch), "HOME": str(self.scratch)})

        python = copy / ".venv/Scripts/python.exe"
        python.parent.mkdir(parents=True)
        for body in (None, "exit 1", "echo player"):
            if body:
                python.write_text("#!/bin/sh\n" + body + "\n")
                python.chmod(0o755)
            stopped = remove()
            self.assertEqual(stopped.returncode, 1, stopped.stderr)
            self.assertTrue(stopped.stdout.rstrip().endswith("sleight-uninstall-quiet-apps"), stopped)
            self.assertEqual(journal.read_text(), "pending")
            self.assertTrue(shortcut.exists() and init.exists())
        unrelated = root / "mix.wav"
        unrelated.write_bytes(b"keep")
        kept = remove("-KeepRecovery")
        self.assertEqual(kept.returncode, 0, kept.stderr)
        self.assertTrue(kept.stdout.rstrip().endswith("sleight-uninstall-volumes-kept"))
        self.assertEqual(set(root.iterdir()), {journal, unrelated})
        self.assertEqual(unrelated.read_bytes(), b"keep")
        unrelated.unlink()
        self.assertFalse(shortcut.exists())
        # A subsequent successful recovery clears the journal. A lock file
        # alone must not prevent complete removal.
        init.parent.mkdir(parents=True)
        shutil.copy(ROOT / "src/sleight/__init__.py", init)
        python.parent.mkdir(parents=True)
        python.write_text('#!/bin/sh\n/bin/rm "$LOCALAPPDATA/sleight/live-volumes.json"\n')
        python.chmod(0o755)
        (root / "live-volumes.json.lock").touch()
        done = remove()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(root.exists())

    @unittest.skipUnless(PWSH, "PowerShell 7 (pwsh) is not on this machine")
    def test_every_powershell_script_parses(self):
        script = self.scratch / "parse.ps1"
        script.write_text("""param([string[]]$Paths)
$bad = 0
foreach ($path in $Paths) {
    $tokens = $null; $errors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$errors)
    foreach ($e in $errors) { Write-Host "${path}:$($e.Extent.StartLineNumber): $($e.Message)"; $bad++ }
}
exit $bad
""")
        pasted = self.scratch / "pasted.ps1"
        pasted.write_text(line("powershell"), encoding="utf-8")
        paths = [*map(str, sorted(ROOT.glob("tools/windows/*.ps1"))), str(pasted)]
        done = subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command",
                               f"& {quoted(script)} -Paths {','.join(map(quoted, paths))}; exit $LASTEXITCODE"],
                              capture_output=True, text=True, timeout=120, env={**os.environ, "NO_COLOR": "1"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    @unittest.skipUnless(PWSH and os.name == "posix", "needs pwsh, and bash to stand in for powershell.exe")
    def test_the_line_runs_the_installer_only_after_the_checksum_matches(self):
        served = archive("tools/windows/install.ps1", "")
        digest = hashlib.sha256(served).hexdigest().upper()

        class Serve(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(served)))
                self.end_headers()
                self.wfile.write(served)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Serve)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # Windows' powershell.exe, as far as the line uses it.
        self.tool("powershell", 'printf "%s\\n" "$@" > "$SCRATCH/installed"\nexit "${FAKE_EXIT:-0}"')

        def paste(digest):
            text = (line("powershell").replace("ARCHIVE_URL", f"http://127.0.0.1:{server.server_port}/sleight.tar.gz")
                    .replace("ARCHIVE_SHA256", digest))
            return subprocess.run([PWSH, "-NoProfile", "-NonInteractive", "-Command", text], capture_output=True,
                                  text=True, timeout=120, cwd=self.scratch,
                                  env={**os.environ, "NO_COLOR": "1", "TEMP": str(self.tmp), "TMPDIR": str(self.tmp),
                                       "PATH": f"{self.bin}:{os.environ['PATH']}", "SCRATCH": str(self.scratch)})

        for case in (digest, digest.lower()):
            done = paste(case)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            called = (self.scratch / "installed").read_text().splitlines()
            folder = called[called.index("-Source") + 1]
            self.assertRegex(folder.replace("\\", "/"), rf"^{re.escape(str(self.tmp))}/sleight-[0-9a-f]{{32}}/src$")
            self.assertEqual(called[called.index("-File") + 1].replace("\\", "/"), folder.replace("\\", "/") + "/tools/windows/install.ps1")
            self.assertEqual(self.leftovers(), [])
            (self.scratch / "installed").unlink()
        done = paste("0" * 64)
        self.assertFalse((self.scratch / "installed").exists())
        self.assertEqual(done.stdout.splitlines()[-7:], [
            "Things left as they were", "", "I installed nothing.",
            "The download does not match the checksum you were given.",
            "Paste the line again. If this returns, ask for a new link and checksum.", "", "sleight-install-checksum"])
        self.assertEqual(self.leftovers(), [])

    def test_the_line_names_no_fixed_folder(self):
        text = line("powershell")
        self.assertNotIn("'sleight-src'", text)
        self.assertIn("[guid]::NewGuid()", text)
        self.assertIn("} finally { Remove-Item -Recurse -Force $t", text)


if __name__ == "__main__":
    unittest.main()
