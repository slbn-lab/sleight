"""The controller's side of the Windows route: putting volumes back from the app.

The live report protocol itself is the Mac branch's and is tested in
tests/test_field.py. These cases cover what only a backend with a volume
journal adds: a restore at start, after any abnormal end including the stop
deadline, and while sleight stays open.
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from sleight.app import Soundmap
from sleight.preset import Preset
from sleight.windows_tap import problem

SET_BACK = problem("sleight-live-windows-recovered", restored=["spotify"], waiting=[]).document()
STILL_CLOSED = problem("sleight-live-windows-recovered", restored=[], waiting=["vlc"]).document()


class SystemLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def make(self, recovered=None, order=None, watch=None):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        record = order if order is not None else []
        with patch.dict(os.environ, {"ASSEMBLY_MODE": "accepted"}), patch("sleight.controller.LoopOutput") as output, \
                patch("sleight.controller.available", return_value=False), \
                patch("sleight.controller.system_backend", return_value="sleight.windows_tap"), \
                patch("sleight.windows_tap.keep_watch", side_effect=watch or (lambda report: record.append("watch"))), \
                patch("sleight.windows_tap.recover", side_effect=lambda: record.append("recover") or recovered):
            output.return_value.playing = False
            c = Soundmap()
        c.settings = QSettings(str(Path(root.name) / "isolated.ini"), QSettings.IniFormat)
        c.preset = Preset()
        self.addCleanup(c.close)
        return c

    def start(self, c, *lines):
        with patch("sleight.controller.QProcess"):
            c.live()
        fake = MagicMock()
        pending = [line.encode() for line in lines]
        fake.canReadLine.side_effect = lambda: bool(pending)
        fake.readLine.side_effect = lambda: pending.pop(0)
        c.live_job = fake
        c.live_ready()

    def finish(self, c, code, recovered):
        with patch("sleight.windows_tap.recover", return_value=recovered) as recover:
            c.live_finished(code, None)
        return recover

    def test_the_whole_system_route_needs_no_player_name(self):
        c = self.make()
        self.assertTrue(c.supportsLive)
        self.assertFalse(c.routesPlayer)
        with patch("sleight.controller.QProcess") as process:
            c.live()
        self.assertEqual(process.return_value.setArguments.call_args.args[0][:2], ["-m", "sleight.windows_tap"])
        c.live_job = None
        c.live_temp.cleanup()

    def test_start_restores_a_previous_crash_before_anything_else(self):
        order = []
        c = self.make(recovered=SET_BACK, order=order)
        self.assertEqual(order[0], "recover")
        self.assertTrue(c.problem.endswith("sleight-live-windows-recovered"))
        self.assertIn("I set spotify back", c.problem)
        self.assertIn("last problem: sleight-live-windows-recovered", c.liveReport)

    def test_a_killed_worker_is_followed_by_a_restore(self):
        c = self.make()
        self.start(c, "ready", "heartbeat")
        # The stop deadline or a hung worker: the app kills it.
        c.live_forced = "stop"
        recover = self.finish(c, 9, SET_BACK)
        recover.assert_called_once_with()
        self.assertTrue(c.problem.endswith("sleight-live-windows-recovered"))
        c.dismiss()
        self.start(c, "ready")
        c.live_forced = "stop"
        self.finish(c, 9, None)
        self.assertTrue(c.problem.endswith("sleight-live-stop-forced"))

    def test_apps_still_closed_do_not_replace_the_workers_diagnosis(self):
        c = self.make()
        final = dict(problem("sleight-live-windows-output", device="Speakers", hresult="0x8889000A").document(),
                     final=True)
        self.start(c, "ready", "report " + json.dumps({"output": "speakers", "problem": final}))
        self.finish(c, 1, STILL_CLOSED)
        self.assertTrue(c.problem.endswith("sleight-live-windows-output"))

    def test_a_crash_after_a_notice_still_restores(self):
        c = self.make()
        quiet = problem("sleight-live-windows-quiet", device="Speakers").document()
        self.start(c, "ready", "report " + json.dumps({"problem": quiet}), "report " + json.dumps({"problem": None}))
        recover = self.finish(c, 1, SET_BACK)
        recover.assert_called_once_with()
        self.assertTrue(c.problem.endswith("sleight-live-windows-recovered"))

    def test_an_open_sleight_reports_an_app_set_back_while_not_live(self):
        reports = []
        c = self.make(watch=lambda report: reports.append(report) or None)
        self.assertEqual(len(reports), 1)
        # The watch thread emits; the controller shows it on its own thread.
        reports[0](SET_BACK)
        QTest.qWait(20)
        self.assertTrue(c.problem.endswith("sleight-live-windows-recovered"))

    def test_closing_stops_the_watch(self):
        stopped = MagicMock()
        c = self.make(watch=lambda report: stopped)
        c.close()
        stopped.set.assert_called_once_with()

    def test_signing_out_closes_live_first(self):
        import sleight.app as app
        source = Path(app.__file__).read_text()
        self.assertIn("app.commitDataRequest.connect(lambda _manager: controller.close())", source)


if __name__ == "__main__":
    unittest.main()
