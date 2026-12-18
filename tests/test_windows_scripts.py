"""The Windows installer, uninstaller and paste line, read rather than run.

No PowerShell runs here, so these checks hold what a reading can: the pins
match the Mac installer, the paste line asks about Smart App Control before
it downloads, nothing needs an administrator, and no variable is silently
overwritten (PowerShell names ignore case).
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALL = (ROOT / "tools/windows/install.ps1").read_text(encoding="utf-8")
UNINSTALL = (ROOT / "tools/windows/uninstall.ps1").read_text(encoding="utf-8")
MAC = (ROOT / "tools/mac/install.sh").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
WARNING = (ROOT / "tools/windows/warning.txt").read_text(encoding="utf-8")


def paste_line():
    section = README[README.index("## On Windows"):]
    return re.search(r"```powershell\n(.+?)\n```", section, re.S).group(1)


class Scripts(unittest.TestCase):
    def test_pins_match_the_mac_installer(self):
        python = re.search(r"PYTHON=(\S+)", MAC).group(1)
        self.assertIn(f"$PythonVersion = '{python}'", INSTALL)
        self.assertIn("sync --locked --no-dev", INSTALL)
        self.assertIn("UV_PYTHON_PREFERENCE = 'only-managed'", INSTALL)
        # uv's version and hashes live in one file both installers read.
        uv = re.search(r"(?m)^version (\S+)$", (ROOT / "tools/uv-release.txt").read_text()).group(1)
        self.assertIn("$UvVersion = Uv-Pin 'version'", INSTALL)
        self.assertIn("tools/uv-release.txt", MAC)
        self.assertNotRegex(INSTALL + MAC, r"0\.12\.\d+")
        self.assertEqual(README.count(f"downloads uv {uv} from uv's GitHub release"), 2)

    def test_uv_is_compared_with_its_pinned_hash_before_it_runs(self):
        block = INSTALL[INSTALL.index("if (-not $uv) {"):INSTALL.index('if (-not (Test-Path $uv))')]
        self.assertNotIn("Invoke-Expression", INSTALL)
        self.assertNotIn("astral.sh", INSTALL)
        self.assertIn('Invoke-WebRequest "https://github.com/astral-sh/uv/releases/download/$UvVersion/$zip"', block)
        order = [block.index(marker) for marker in ("Invoke-WebRequest", "Get-FileHash", "Expand-Archive",
                                                     "Remove-Item -Recurse -Force $work", "sleight-install-uv-checksum")]
        self.assertEqual(order, sorted(order))
        self.assertIn("[guid]::NewGuid()", block)
        for arch in ("'AMD64' = 'x86_64-pc-windows-msvc'", "'ARM64' = 'aarch64-pc-windows-msvc'",
                     "'x86' = 'i686-pc-windows-msvc'"):
            self.assertIn(arch, block)

    def test_uninstall_trusts_only_what_the_installer_could_have_written(self):
        self.assertIn("$ownUv = Join-Path $env:USERPROFILE '.local\\bin\\uv.exe'", UNINSTALL)
        self.assertIn('$saved.uv_ours -eq $true -and "$($saved.uv)" -eq $ownUv', UNINSTALL)
        self.assertIn(""""$($saved.python)" -match '^\\d+\\.\\d+\\.\\d+$'""", UNINSTALL)

    def test_paste_line_compares_the_checksum_before_it_unpacks(self):
        line = paste_line()
        order = [line.index(marker) for marker in ("Invoke-WebRequest", "Get-FileHash", "-ne $h", "tar -xf",
                                                   "install.ps1", "finally { Remove-Item -Recurse -Force $t")]
        self.assertEqual(order, sorted(order))
        self.assertIn("sleight-install-checksum", line)

    def test_no_variable_is_overwritten_by_another_spelling(self):
        for text in (INSTALL, UNINSTALL, paste_line()):
            groups = {}
            for name in re.findall(r"\$([A-Za-z_][A-Za-z0-9_]*)", text):
                groups.setdefault(name.lower(), set()).add(name)
            self.assertEqual({k: v for k, v in groups.items() if len(v) > 1}, {})

    def test_brackets_balance(self):
        for text in (INSTALL, UNINSTALL, paste_line()):
            stripped = re.sub(r"'[^']*'|\"(?:`.|[^\"`])*\"|#[^\n]*|<#.*?#>", "", text, flags=re.S)
            for opening, closing in ("{}", "()", "[]"):
                self.assertEqual(stripped.count(opening), stripped.count(closing), opening)

    def test_paste_line_downloads_only_the_archive_then_runs_the_installer(self):
        line = paste_line()
        self.assertIn("ARCHIVE_URL", line)
        self.assertNotIn("git+", line)
        self.assertEqual(line.count("Invoke-WebRequest"), 1)
        self.assertIn(r"tools\windows\install.ps1", line)
        self.assertNotIn("uv", line.replace("UseBasicParsing", ""))

    def test_the_warning_comes_before_smart_app_control_and_before_any_install(self):
        order = [INSTALL.index(marker) for marker in (
            '"sleight-install-not-windows"', '"sleight-install-source"', "Ask-Install $warning",
            "$smart = Smart-App-Control", "Stop-Sleight\n", "Invoke-WebRequest", "Copy-Item -Recurse")]
        self.assertEqual(order, sorted(order))

    def test_the_warning_text(self):
        lines = WARNING.strip().split("\n")
        self.assertEqual(lines[0], "Things not yet tried on Windows")
        self.assertEqual(lines[-1], "sleight-install-untested-windows")
        self.assertEqual(lines[2], "I have installed nothing yet.")
        self.assertIn("press copy report in sleight's setup or on its message and send the text to {contact}.", WARNING)
        self.assertIn("choose remove sleight in the Start menu", WARNING)
        self.assertIn("run sleight restore volumes from the Start menu", WARNING)
        self.assertIn(".Replace('{contact}', $contact)", INSTALL)

    def test_stop_installs_nothing_and_ends_cleanly(self):
        stop = INSTALL[INSTALL.index("if (-not (Ask-Install $warning))"):]
        stop = stop[:stop.index("}")]
        self.assertIn('"I installed nothing."', stop)
        self.assertIn("exit 0", stop)
        self.assertIn("$form.AcceptButton = $no", INSTALL)
        self.assertIn("$yes.Text = 'install'", INSTALL)
        self.assertIn("$no.Text = 'stop'", INSTALL)
        # Without a desktop the same text needs a typed yes.
        self.assertIn('(Read-Host "Type yes to install, or press Enter to stop") -eq \'yes\'', INSTALL)

    def test_the_rehearsal_switch_is_not_told_to_friends(self):
        self.assertIn("SLEIGHT_INSTALL_REHEARSAL", INSTALL)
        for text in (README, WARNING, paste_line()):
            self.assertNotIn("SLEIGHT_INSTALL_REHEARSAL", text)

    def test_smart_app_control_prompt(self):
        prompt = INSTALL[INSTALL.index("if ($smart -eq 1)"):INSTALL.index("Stop-Sleight\n")]
        self.assertIn('"Things Smart App Control blocks"', prompt)
        self.assertIn("Windows will block the Python that sleight brings, so sleight would not start.", prompt)
        self.assertIn("sleight-install-smart-app-control", prompt)
        self.assertIn("Type yes to install anyway, or press Enter to stop", prompt)
        self.assertNotIn("22869", prompt)

    def test_the_retired_heading_is_gone(self):
        for path in [*ROOT.joinpath("tools/windows").iterdir(), ROOT / "README.md",
                     *ROOT.joinpath("src/sleight").glob("windows_*.py")]:
            self.assertNotIn("Things that need " + "your eye", path.read_text(encoding="utf-8"), path.name)

    def test_every_script_reads_the_one_contact(self):
        from sleight import CONTACT
        self.assertRegex((ROOT / "src/sleight/__init__.py").read_text(), r'(?m)^CONTACT = "(.*)"$')
        # Refused, never a second default.
        self.assertNotIn("whoever gave you sleight", INSTALL + UNINSTALL)
        self.assertIn('"sleight-install-source"', INSTALL[INSTALL.index("$contact = Get-Contact"):])
        self.assertIn("sleight-uninstall-source", UNINSTALL)
        self.assertLess(UNINSTALL.index("sleight-uninstall-source"), UNINSTALL.index("CloseMainWindow"))
        pattern = """'(?m)^CONTACT = "(.*)"\\r?$'"""
        self.assertIn(pattern, INSTALL)
        self.assertIn(pattern, UNINSTALL)
        from sleight.windows_tap import RESET, problem
        self.assertIn(CONTACT, RESET)
        self.assertIn(CONTACT, problem("sleight-live-windows-capture", app="a", hresult="0x1").cause)

    def test_nothing_needs_an_administrator_or_changes_security(self):
        for text in (INSTALL, UNINSTALL, paste_line()):
            self.assertNotRegex(text, r"(?i)runas|Set-ItemProperty\s+'?HKLM|Set-ExecutionPolicy|Unblock-File")
            # Under 'Stop', Windows PowerShell 5.1 turns a redirected native error stream into a failure.
            self.assertNotIn("2>", text)

    def test_update_and_uninstall_restore_before_they_replace(self):
        self.assertLess(INSTALL.index("Stop-Sleight\n"), INSTALL.index("Copy-Item -Recurse"))
        self.assertLess(UNINSTALL.index("windows_restore --quiet"), UNINSTALL.index("Remove-Item"))
        self.assertIn("CloseMainWindow", INSTALL)
        self.assertIn("CloseMainWindow", UNINSTALL)

    def test_shortcuts_made_are_the_shortcuts_removed(self):
        made = set(re.findall(r"Join-Path \$(\w+) '([^']+\.lnk)'", INSTALL))
        removed = set(re.findall(r"Join-Path \$(\w+) '([^']+\.lnk)'", UNINSTALL))
        self.assertEqual(made, removed)
        self.assertIn(("startup", "sleight restore volumes.lnk"), made)
        self.assertIn(("programs", "remove sleight.lnk"), made)
        self.assertIn("uninstall.ps1`\" -FromMenu", INSTALL)
        self.assertIn("-m sleight.windows_restore --sign-in", INSTALL)

    def test_uv_goes_only_if_the_installer_brought_it(self):
        self.assertIn("uv_ours", INSTALL)
        self.assertIn("$saved.uv_ours", UNINSTALL)

    def test_python_goes_only_if_the_installer_brought_it(self):
        found = INSTALL.index("& $uv python find --managed-python $PythonVersion")
        self.assertLess(found, INSTALL.index("& $uv python install $PythonVersion"))
        self.assertIn("python_ours = $pythonOurs", INSTALL)
        block = UNINSTALL[UNINSTALL.index("if ($saved.python_ours -eq $true)"):]
        self.assertLess(block.index("python uninstall"), block.index("}"))


if __name__ == "__main__":
    unittest.main()
