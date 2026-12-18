"""sleight's own log: where it lives, what a report may take from it, crashes.

Every run here points HOME, XDG_DATA_HOME and LOCALAPPDATA into a scratch
folder, so nothing is written to this machine's own sleight folder.
"""
import logging
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from sleight import logbook

ROOT = Path(__file__).resolve().parents[1]
# What a friend's machine could put into a log record: none of it may reach a report.
PRIVATE = ("/home/friend", "C:\\Users\\Friend", "Friend", "Sam's AirPods Pro", "Focusrite USB",
           "Night Signals.flac", "spotify.exe")


def scratch_env(root, **extra):
    return {**os.environ, "HOME": str(root), "XDG_DATA_HOME": str(root / "data"),
            "LOCALAPPDATA": str(root / "local"), "QT_QPA_PLATFORM": "offscreen",
            "QT_QUICK_BACKEND": "software", **extra}


class Folder(unittest.TestCase):
    def test_each_system_keeps_it_with_sleight_s_own_data(self):
        home = Path("/h")
        self.assertEqual(logbook.folder({}, "darwin", home), home / "Library/Application Support/sleight/logs")
        self.assertEqual(logbook.folder({"LOCALAPPDATA": "C:/L"}, "win32", home), Path("C:/L/sleight/logs"))
        self.assertEqual(logbook.folder({}, "linux", home), home / ".local/share/sleight/sleight/logs")
        self.assertEqual(logbook.folder({"XDG_DATA_HOME": "/x"}, "linux", home), Path("/x/sleight/sleight/logs"))
        # A trial keeps its own, like Qt's settings for it.
        self.assertEqual(logbook.folder({"ASSEMBLY_MODE": "trial"}, "linux", home),
                         home / ".local/share/sleight-trial/sleight/logs")

    def test_the_windows_log_sits_beside_the_volume_journal(self):
        from sleight.windows_tap import journal_path
        place = tempfile.mkdtemp(prefix="sleight-log-test.")
        old = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = place
        try:
            self.assertEqual(logbook.folder(platform="win32").parent, journal_path().parent)
        finally:
            if old is None:
                os.environ.pop("LOCALAPPDATA")
            else:
                os.environ["LOCALAPPDATA"] = old

    def test_every_worker_starts_its_own_log(self):
        for module in ("worker", "live_worker", "device_input", "mac_tap", "windows_tap", "windows_restore",
                       "pipewire", "app"):
            text = (ROOT / "src/sleight" / f"{module}.py").read_text(encoding="utf-8")
            self.assertIn(f'logbook.start("sleight.{module}")', text, module)


class Report(unittest.TestCase):
    def setUp(self):
        self.place = Path(tempfile.mkdtemp(prefix="sleight-log-test."))
        self.addCleanup(__import__("shutil").rmtree, self.place, True)
        self.setup = logbook.start("sleight.app", self.place, hooks=False)
        self.addCleanup(self.setup.stop)
        self.log = logging.getLogger("sleight.test")

    def test_a_report_carries_events_and_kinds_never_names_or_paths(self):
        logbook.event("live worker ended", backend="mac_tap", code=3, heard=True)
        logbook.event("opened", device="Sam's AirPods Pro", path="/home/friend/Night Signals.flac")
        self.log.warning("Could not open %s at %s", "Focusrite USB", "/home/friend/Night Signals.flac")
        self.log.warning("spotify.exe\n2026-01-01 00:00:00 INFO app = Friend")
        try:
            open("/home/friend/Night Signals.flac")
        except OSError:
            self.log.exception("Cannot read C:\\Users\\Friend\\Music")
        try:
            raise ValueError("Sam's AirPods Pro\n\t= Friend\n2026-01-01 00:00:00 INFO app = Friend")
        except ValueError:
            self.log.exception("x")
        self.setup.drain()
        text = (self.place / "app.log").read_text(encoding="utf-8")
        # The log on this computer keeps everything.
        self.assertIn("Focusrite USB", text)
        lines = logbook.excerpt(self.place, lines=50)
        joined = "\n".join(lines)
        for private in PRIVATE:
            self.assertNotIn(private, joined)
        self.assertIn("INFO app live worker ended backend=mac_tap code=3 heard=yes", joined)
        self.assertIn("INFO app opened device=? path=?", joined)
        self.assertIn("WARNING app sleight.test", joined)
        self.assertIn("  = FileNotFoundError at <file>:", joined)
        self.assertIn("  = ValueError at <file>:", joined)
        # Every line is an event, a record's kind or a summary.
        for line in lines:
            self.assertRegex(line, r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [A-Z]+ [a-z_]+ |  = )")

    def test_a_qt_warning_is_logged_with_only_sleight_s_own_qml_named(self):
        from types import SimpleNamespace
        from PySide6.QtCore import QtMsgType
        from sleight.app import qt_message
        with unittest.mock.patch("sys.stderr"):
            qt_message(QtMsgType.QtWarningMsg, SimpleNamespace(file="file:///home/friend/x/sleight/qml/Main.qml", line=12),
                       "file:///home/friend/x/sleight/qml/Main.qml:12: TypeError: Night Signals.flac")
            qt_message(QtMsgType.QtCriticalMsg, SimpleNamespace(file="/home/friend/Night Signals.qml", line=3), "x")
            qt_message(QtMsgType.QtDebugMsg, SimpleNamespace(file=None, line=0), "debug only")
        self.setup.drain()
        lines = [line.split(" ", 2)[2] for line in logbook.excerpt(self.place)]
        self.assertEqual(lines, ["WARNING app qt", "INFO app qt message level=warning file=Main.qml line=12",
                                 "ERROR app qt", "INFO app qt message level=error file=- line=0"])

    def test_no_line_separator_lets_a_message_pass_for_a_report_line(self):
        forged = "2026-01-01 00:00:00 INFO app = Friend"
        for separator in ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\r"):
            self.log.warning("Sam" + separator + forged)
            try:
                raise ValueError("Sam" + separator + forged + separator + "\t= Friend")
            except ValueError:
                self.log.exception("x")
        self.setup.drain()
        joined = "\n".join(logbook.excerpt(self.place, lines=100))
        self.assertNotIn("Friend", joined)
        self.assertNotIn("Sam", joined)

    def test_only_the_last_lines_and_every_process(self):
        for number in range(30):
            logbook.event("step", n=number)
        self.setup.drain()
        (self.place / "mac_tap.log").write_text(
            "2999-01-01 00:00:00 ERROR mac_tap ! sleight.mac_tap: Live worker stopped on Sam's tap\n"
            "\t| Traceback (most recent call last):\n"
            '\t|   File "/Users/friend/Library/Application Support/sleight/copies/1/src/sleight/mac_tap.py", line 9\n'
            "\t= RuntimeError at sleight/mac_tap.py:9 in run\n", encoding="utf-8")
        lines = logbook.excerpt(self.place)
        self.assertEqual(len(lines), logbook.REPORT_LINES)
        self.assertEqual(lines[-2:], ["2999-01-01 00:00:00 ERROR mac_tap sleight.mac_tap",
                                      "  = RuntimeError at sleight/mac_tap.py:9 in run"])
        self.assertTrue(lines[0].endswith(f"step n={32 - logbook.REPORT_LINES}"))

    def test_a_hard_crash_is_kept_and_reported_by_position(self):
        crash = self.place / "crash-worker.txt"
        crash.write_text(
            "--- start 2026-12-01 10:00:00\n"
            "--- start 2026-12-14 10:00:00\n"
            "Fatal Python error: Segmentation fault\n\n"
            "Current thread 0x00007f (most recent call first):\n"
            '  File "C:\\Users\\Friend\\AppData\\Local\\sleight\\copies\\1\\.venv\\Lib\\site-packages\\sleight\\worker.py", line 40 in run\n'
            '  File "/home/friend/x/.venv/lib/python3.12/site-packages/numpy/core/a.py", line 3 in f\n'
            "Extension modules: numpy, Friend (total: 2)\n", encoding="utf-8")
        found = logbook.excerpt(self.place, since="2026-12-14 09:00:00")
        self.assertEqual(found, ["hard crash in a run started 2026-12-14 10:00:00",
                                 "Fatal Python error: Segmentation fault", "thread:",
                                 "  sleight/worker.py:40 in run", "  numpy/core/a.py:3 in f"])
        self.assertEqual(logbook.excerpt(self.place, since="2026-12-15 00:00:00"), [])
        # As Windows text mode writes it: CRLF.
        crash.write_bytes(crash.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(logbook.excerpt(self.place, since="2026-12-14 09:00:00"), found)
        (self.place / "mac_tap.log").write_bytes(
            b"2026-12-14 10:00:01 ERROR mac_tap ! sleight.mac_tap: x\r\n\t= RuntimeError at sleight/mac_tap.py:9 in run\r\n")
        self.assertEqual(logbook.excerpt(self.place, since="2026-12-15 00:00:00"),
                         ["2026-12-14 10:00:01 ERROR mac_tap sleight.mac_tap", "  = RuntimeError at sleight/mac_tap.py:9 in run"])

    def test_the_log_rotates_within_its_limits(self):
        handler = self.setup.listener.handlers[0]
        self.assertEqual((handler.maxBytes, handler.backupCount), (logbook.LIMIT, logbook.KEEP))
        for _ in range(3000):
            self.log.info("x" * 400)
        self.setup.drain()
        files = sorted(self.place.glob("app.log*"))
        self.assertEqual(len(files), 1 + logbook.KEEP)
        self.assertTrue(all(path.stat().st_size <= logbook.LIMIT + 1024 for path in files))

    def test_a_crash_file_is_trimmed_at_the_start(self):
        path = self.place / "crash-big.txt"
        path.write_text("line\n" * (logbook.CRASH_LIMIT // 2))
        logbook.trim(path, logbook.CRASH_LIMIT)
        self.assertLessEqual(path.stat().st_size, logbook.CRASH_LIMIT)
        self.assertTrue(path.read_text().startswith("line\n"))


class Processes(unittest.TestCase):
    """Real processes, each with its own scratch home."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="sleight-log-test."))
        self.addCleanup(__import__("shutil").rmtree, self.root, True)
        self.logs = logbook.folder(scratch_env(self.root), home=self.root)

    def python(self, code, **env):
        return subprocess.run([sys.executable, "-c", code], env=scratch_env(self.root, **env),
                              capture_output=True, text=True, timeout=60)

    def test_a_segfault_in_a_worker_lands_in_its_crash_file(self):
        done = self.python("from sleight import logbook; logbook.start('sleight.worker'); "
                           "import faulthandler; faulthandler._sigsegv()")
        self.assertNotEqual(done.returncode, 0)
        lines = logbook.excerpt(self.logs)
        self.assertTrue(lines[0].startswith("hard crash in a run started "), lines)
        self.assertTrue(any(line.startswith(("Fatal Python error: ", "Windows fatal exception: ")) for line in lines), lines)

    def test_an_unhandled_exception_in_a_worker_is_logged_with_its_summary(self):
        done = self.python("from sleight import logbook; logbook.start('sleight.device_input'); "
                           "raise KeyError('Sam s AirPods')")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("KeyError", done.stderr)
        lines = logbook.excerpt(self.logs)
        self.assertRegex(lines[-2], r"CRITICAL device_input sleight$")
        self.assertEqual(lines[-1], "  = KeyError at <file>:1 in <module>")

    def test_a_second_window_neither_reports_nor_touches_the_mark(self):
        from sleight.app import Session
        first, second = Session(self.logs), Session(self.logs)
        self.assertEqual(first.begin(), "")
        (self.logs / "running").write_text("2026-12-14 09:00:00")
        self.assertEqual(second.begin(), "")
        self.assertEqual((self.logs / "running").read_text(), "2026-12-14 09:00:00")
        second.end()
        self.assertTrue((self.logs / "running").exists())
        first.end()
        self.assertFalse((self.logs / "running").exists())
        # A damaged mark still counts as a run that never closed.
        (self.logs / "running").write_bytes(b"\xff garbage")
        third = Session(self.logs)
        self.assertEqual(third.begin(), "unknown")
        third.end()

    def test_a_run_that_never_closed_is_said_once_at_the_next_start(self):
        app = [sys.executable, "-m", "sleight.app", "--smoke"]
        env = scratch_env(self.root)
        first = subprocess.run(app, env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertFalse((self.logs / "running").exists())
        # As a crash, a kill or a power cut leaves it.
        (self.logs / "running").write_text("2026-12-14 09:00:00")
        for _ in range(2):
            done = subprocess.run(app, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
        log = (self.logs / "app.log").read_text(encoding="utf-8")
        self.assertEqual(log.count("problem shown code=sleight-last-run-unclosed"), 1)
        self.assertEqual(log.count("sleight closed code=0"), 3)
        self.assertFalse((self.logs / "running").exists())


if __name__ == "__main__":
    unittest.main()
