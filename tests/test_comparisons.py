"""The return target belongs to one uninterrupted series of auditions."""
import json
import os
import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication
from sleight.app import Soundmap
from sleight.library import ARTISTS, EFFECTS
from sleight.preset import Preset


class Comparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        with (patch.dict(os.environ, ASSEMBLY_MODE="trial"), patch("sleight.controller.LoopOutput"),
              patch("sleight.controller.available", return_value=False)):
            self.c = Soundmap()
        self.addCleanup(self.c.close)

    def test_live_switches_return_to_latest_edit_even_after_dragging(self):
        c = self.c
        c.live_job = MagicMock()
        c.setPan(-.5)
        c.compareScene(0)
        c.gesture(True)
        c.setPlacementAmount(.31)
        c.gesture(False)
        self.assertEqual(c.comparisonIndex, -1)
        edited = c.preset.document()
        c.compareScene(-1)
        self.assertEqual(c.preset.document(), edited)

        for index in (2, 1, 0, 2):
            c.compareScene(index)
            self.assertEqual(c.preset, Preset.comparison(index))
        c.compareScene(-1)
        self.assertEqual(c.preset.document(), edited)
        packet = json.loads(c.live_job.write.call_args.args[0])
        self.assertEqual(packet["scene"], list(c.preset.scene_controls()))

    def test_passage_and_canceled_drag_keep_the_original_return_target(self):
        c = self.c
        old = replace(Preset.listening(), focus=.75, widening=False)
        c.adopt_preset(old)
        c.compareScene(1)
        c.setPassage(4, 9)
        c.gesture(True)
        c.setFocus(.4)
        c.compareScene(0)
        c.cancelGesture()
        self.assertEqual(c.comparisonIndex, 1)
        c.compareScene(2)
        c.compareScene(-1)
        self.assertEqual(c.preset, replace(old, start=4, length=9))
        self.assertTrue(c.unifiedView)

    def test_direct_edit_and_preset_recall_retire_the_old_mix(self):
        c = self.c
        c.compareScene(1)
        c.setPan(.17)
        c.setPan(0)
        self.assertEqual(c.comparisonIndex, -1)
        c.compareScene(2)
        c.compareScene(-1)
        self.assertEqual(c.preset, Preset.comparison(1))
        c.compareScene(0)
        c.recallEffect("more room")
        effect = c.preset.document()
        c.compareScene(-1)
        self.assertEqual(c.preset.document(), effect)
        c.compareScene(1)
        c.compareScene(-1)
        self.assertEqual(c.preset.document(), effect)

    def test_examples_keep_the_teaching_control_at_every_placement(self):
        c = self.c
        c.live_job = MagicMock()
        for amount in (0., .5, 1.):
            base = replace(Preset.listening().unified(), placement_amount=amount, start=4, length=9)
            c.preset = base
            for bank, choose in ((EFFECTS, c.recallEffect), (ARTISTS, c.recallArtist)):
                for name, template in bank.items():
                    c.live_job.write.reset_mock()
                    choose(name)
                    packet = json.loads(c.live_job.write.call_args.args[0])
                    self.assertEqual(packet["scene"], list(c.preset.scene_controls()))
                    self.assertEqual(c.preset, replace(template, placement_amount=amount, start=4, length=9))
                    changed = sum(x != y for x, y in zip(base.scene_controls(), c.preset.scene_controls()))
                    self.assertEqual(changed, 2 if name in ("Kanye West", "universal") else 1, name)
                    self.assertTrue(c.presetCue(name))
                    c.recallDefault()
                    self.assertEqual(c.preset, base)
