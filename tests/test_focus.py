import unittest
from unittest.mock import Mock

from sleight.app import Soundmap
from sleight.preset import Preset


class FocusTests(unittest.TestCase):
    def test_focus_reaches_the_scene_and_round_trips(self):
        controller = Mock()
        controller.preset = Preset()
        for setting in (0, 0.37, 1):
            Soundmap.setFocus(controller, setting)
            controller.preset = Preset.read(controller.preset.document())
            self.assertEqual(Soundmap.focus.fget(controller), setting)
            self.assertEqual(controller.preset.scene_controls()[-1], setting)
