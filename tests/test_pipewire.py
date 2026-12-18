import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, patch

from sleight.live_worker import pcm
from sleight.pipewire import RouteLease
from sleight.preset import Preset


class PipeWireTests(TestCase):
    @patch("sleight.live_worker.subprocess.Popen")
    def test_capture_and_playback_have_separate_buffers(self, popen):
        for direction, latency in (("--record", "--latency=4096"), ("--playback", "--latency-msec=32")):
            pcm(MagicMock(), "pcm", "device", direction)
            self.assertIn(latency, popen.call_args.args[0])

    def setUp(self):
        self.route = RouteLease("test", native=True)
        self.route.link = MagicMock(return_value=True)
        self.nodes = {1: {"node.name": self.route.sink}, 2: {"node.name": "player"},
                      3: {"node.name": "one", "media.class": "Audio/Sink"},
                      4: {"node.name": "two", "media.class": "Audio/Sink"}}
        self.ports = {}
        for base, node, direction in [(10, 1, "in"), (12, 1, "out"), (20, 2, "out"),
                                      (30, 3, "in"), (40, 4, "in")]:
            for i, ch in enumerate(("FL", "FR")):
                self.ports[base+i] = {"node.id": node, "audio.channel": ch,
                                      "port.direction": direction, "object.serial": 100+base+i}

    def graph(self, *links):
        return self.nodes, self.ports, set(links), {2}

    def test_connect_output_before_taking_player(self):
        self.assertFalse(self.route.connect_filter("missing", self.graph()))
        self.route.link.assert_not_called()
        self.assertFalse(self.route.connect_filter("one", self.graph()))
        self.route.link.assert_any_call(12, 30)
        self.route.link.assert_any_call(13, 31)
        self.assertTrue(self.route.connect_filter("one", self.graph((12, 30), (13, 31))))
        self.assertFalse(self.route.connect_filter("two", self.graph((12, 30), (13, 31))))
        self.route.link.assert_any_call(12, 30, disconnect=True)
        self.route.link.assert_any_call(13, 41)

    def test_no_disconnect_until_both_player_channels_reach_the_filter(self):
        self.assertFalse(self.route.follow_player(self.graph((20, 10), (20, 30), (21, 31))))
        self.route.link.assert_called_once_with(21, 11)

    def test_restore_only_the_latest_output_when_the_default_moves(self):
        for dest in (30, 40):
            self.route.follow_player(self.graph((20, 10), (21, 11), (20, dest), (21, dest+1)))
        self.route.link.reset_mock()
        self.route.graph = lambda: self.graph((20, 40))
        self.route.__exit__()
        self.route.link.assert_called_once_with(21, 41)


class LiveExampleTests(TestCase):
    def test_trial_transport_does_not_borrow_a_player(self):
        import os
        import tempfile
        from PySide6.QtCore import QSettings
        from PySide6.QtGui import QGuiApplication
        from sleight.app import Soundmap
        app = QGuiApplication.instance() or QGuiApplication([])
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, ASSEMBLY_MODE="trial"), \
                patch("sleight.controller.LoopOutput"), patch("sleight.controller.available", return_value=True), \
                patch("sleight.native_filter.available", return_value=True), patch("sleight.controller.QProcess"):
            c = Soundmap()
            c.settings = QSettings(str(Path(temp) / "test.ini"), QSettings.IniFormat)
            c.preset = Preset(width_order=.5)
            self.assertFalse(c.routesPlayer)
            c.live()
            self.assertFalse(c.liveOn)
            for native in (False, True):
                c.setNativeFilter(native)
                c.liveExample()
                self.assertEqual(c.live_backend, "sleight.pipewire")
                request = json.loads((Path(c.live_temp.name) / "request.json").read_text())
                self.assertTrue(request["example"])
                self.assertEqual(request["transport"], "native" if native else "buffered")
                c.setNativeFilter(not native)
                self.assertEqual(c.nativeFilter, native)
                c.live_finished(0, None)
            c.close()
            app.processEvents()
