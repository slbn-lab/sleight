"""Exercise the actual Qt surface without claiming an audio device."""
import math
import os
import tempfile
from pathlib import Path
from unittest import TestCase
import json
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QObject, QPoint, QPointF, QSettings, Qt
from PySide6.QtQuick import QQuickItem
from PySide6.QtQml import QJSValue
from PySide6.QtTest import QTest
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from sleight.app import Soundmap
from sleight import mac_tap
from sleight.preset import Preset


class FieldTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.app.setOrganizationName("sleight-tests")
        cls.app.setApplicationName("sleight-tests")
        # Keep this run's colourway and shape to itself. Runs that share one
        # profile change each other's soundmap in the middle of a drag.
        cls.profile = tempfile.TemporaryDirectory(prefix="sleight-tests.")
        cls.addClassCleanup(cls.profile.cleanup)
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, cls.profile.name)
        QQuickStyle.setStyle("Basic")

    def setUp(self):
        with patch("sleight.controller.LoopOutput") as output, patch("sleight.controller.available", return_value=True):
            output.return_value.playing = False
            self.controller = Soundmap()
            self.controller.preset = Preset()
        self.engine = QQmlApplicationEngine()
        self.engine.rootContext().setContextProperty("soundmap", self.controller)
        self.engine.load(str(Path(__file__).resolve().parents[1] / "src/sleight/qml/Main.qml"))
        self.win = self.engine.rootObjects()[0]
        self.win.setProperty("reduced", True)
        QTest.qWait(40)
        self.field = self.item("soundField")
        # A wall coordinate on one design may be open floor on the next.
        self.addCleanup(QSettings().setValue, "shape", self.item("soundmapSurface").property("shapeName"))

    def tearDown(self):
        self.win.close()
        self.engine.deleteLater()
        QTest.qWait(10)

    def item(self, name):
        def walk(item):
            if item.objectName() == name:
                return item
            for child in item.childItems():
                found = walk(child)
                if found is not None:
                    return found
        result = walk(self.win.contentItem())
        self.assertIsInstance(result, QQuickItem, name)
        return result

    def drag(self, item, x, y, dx, dy, button=Qt.LeftButton, modifiers=Qt.NoModifier):
        p = item.mapToScene(QPointF(x, y)).toPoint()
        end = p + QPoint(dx, dy)
        QTest.mousePress(self.win, button, modifiers, p)
        QTest.mouseMove(self.win, end, 15)
        QTest.mouseRelease(self.win, button, modifiers, end)
        self.assertFalse(self.controller.gesturing)

    def test_unified_grips_comparisons_and_narrow_bank_keep_one_camera(self):
        c, f = self.controller, self.field
        c.preset = Preset.comparison(2)
        c.setPlacementAmount(.64)
        self.win.resize(540,480)
        QTest.qWait(55)
        center = f.mapToScene(QPointF(f.width()/2, f.height()/2))
        extent = f.size()
        for tab in ("room", "mix", "image"):
            self.item("sliders-"+tab).click()
            QTest.qWait(20)
            self.assertEqual(f.size(), extent)
            self.assertEqual(f.mapToScene(QPointF(f.width()/2,f.height()/2)), center)

        def grip(kind):
            value = f.property("paperGrips")
            grips = value.toVariant() if isinstance(value, QJSValue) else value
            return next(part["p"] for part in grips if part["kind"] == kind)

        for kind, direction, get in (("depth", (0, -28), lambda: c.placementAmount),
                                     ("breadth", (0, -24), lambda: c.breadth),
                                     ("wing", (-27, 0), lambda: c.matrix[0])):
            before = get()
            x,y = grip(kind)
            self.drag(f,x,y,*direction)
            self.assertGreater(get(), before, kind)

        # Cancel a thin, fine depth stroke after the paper has moved.
        saved = c.preset.document()
        pin = f.mapToScene(QPointF(*grip("depth"))).toPoint()
        QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, pin)
        QTest.mouseMove(self.win, pin+QPoint(0,24), 15)
        self.assertNotEqual(saved, c.preset.document())
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, pin)
        self.assertEqual(saved, c.preset.document())

        pose = QPointF(90,12)
        f.setProperty("camera", pose)
        self.item("presets").click()
        QTest.qWait(25)
        for name, amount in (("stereo",0.), ("3d",1.), ("breadth",1.)):
            self.assertTrue(self.item("compare-"+name).isVisible())
            self.item("compare-"+name).click()
            self.assertEqual(c.placementAmount, amount)
            self.assertEqual(f.property("camera"), pose)
        self.item("compare-return").click()
        self.assertEqual(c.preset.document(), saved)
        self.assertEqual(f.property("camera"), pose)

    def test_old_pin_keeps_its_route_until_a_unified_edit(self):
        c = self.controller
        old = Preset.listening()
        c.preset = old
        c.pin(1)
        c.preset = Preset.listening().unified()
        c.recall(1)
        self.assertTrue(c.unifiedView)
        self.assertEqual(c.preset.scene_controls(), old.scene_controls())
        self.assertEqual(c.breadth, 0)
        c.setPlacementAmount(.6)
        self.assertEqual(c.preset.document()["version"], 13)
        self.assertEqual(c.breadth, 0)
        self.assertEqual(c.room, old.room)
        old.binaural = False
        c.adopt_preset(old)
        c.recallEffect("open highs")
        self.assertEqual(c.placementAmount, 0)
        self.assertEqual(Preset.read(c.preset.document()), c.preset)

    def test_upright_headings_follow_their_groups_and_leave_room_for_the_field(self):
        self.controller.useClassic(False)
        self.win.resize(896, 716)
        QTest.qWait(50)
        colors = set()
        for subject, label in (("placement", "azimuth"), ("space", "room width"),
                               ("listening", "focus"), ("widening", "low bypass")):
            title = self.item("heading-" + subject)
            row = self.item("focusAmount" if label == "focus" else label + "Row")
            self.assertTrue(title.isVisible())
            self.assertAlmostEqual(title.x(), row.x(), delta=1)
            self.assertLessEqual(title.y() + title.height(), row.y() + 1)
            self.assertEqual(title.property("font").family(), "Andada Pro")
            self.assertFalse(title.property("font").italic())
            colors.add(title.property("color").name())
        self.assertEqual(len(colors), 4)
        self.assertEqual(self.item("azimuthEntry").property("font").family(), "Sometype Mono")
        for height in (480, 550, 600, 650, 716, 820):
            self.win.resize(896, height)
            QTest.qWait(35)
            bank = self.item("sliderBank")
            self.assertLessEqual(bank.height(), bank.parentItem().height())
        self.item("controlsButton").click()
        QTest.qWait(30)
        self.assertFalse(self.item("heading-placement").isVisible())

    def test_setup_keyboard_focus_emphasizes_upright_actions(self):
        self.controller.useClassic(False)
        self.open_setup()
        placement = self.item("stage-placement")
        self.assertTrue(self.item("heading-sound").isVisible())
        label = placement.property("contentItem")
        initial = label.property("font")
        width = placement.width()
        placement.forceActiveFocus(Qt.TabFocusReason)
        QTest.qWait(40)
        focused = label.property("font")
        self.assertEqual(focused.family(), "Radio Canada")
        self.assertFalse(focused.italic())
        self.assertGreater(focused.weight(), initial.weight())
        self.assertEqual(placement.width(), width)

    def test_hover_and_reversal_leave_every_slider_and_reading_in_place(self):
        names = ("azimuth", "elevation", "distance", "breadth", "room",
                 "wall softness", "focus", "low bypass")
        targets = [self.item(name+part) for name in names for part in ("Slider", "Entry")]
        targets += [self.item(name+"Row") for name in ("start", "loop")]
        before = self.controller.preset.document()

        def rectangles():
            return [(t.mapToScene(QPointF()), t.width(), t.height()) for t in targets]

        for width in (580, 779, 780, 1060):
            self.win.resize(width, 640)
            QTest.qWait(50)
            initial = rectangles()
            for target in targets:
                QTest.mouseMove(self.win, target.mapToScene(QPointF(6, 7)).toPoint())
                QTest.qWait(18)
                self.assertEqual(rectangles(), initial, (width, target.objectName()))
            self.win.setProperty("reduced", False)
            for name in ("wall softnessSlider", "roomSlider", "wall softnessEntry"):
                target = self.item(name)
                QTest.mouseMove(self.win, target.mapToScene(QPointF(6, 7)).toPoint())
                QTest.qWait(85)
                self.assertEqual(rectangles(), initial)
            QTest.qWait(220)
            self.assertEqual(rectangles(), initial)
            self.win.setProperty("reduced", True)
        self.assertEqual(self.controller.preset.document(), before)

    def open_setup(self):
        button = self.item("sourceButton")
        button.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Space)
        QTest.qWait(30)
        QTest.keyClick(self.win, Qt.Key_Up)
        self.assertEqual(self.win.activeFocusItem().property("text"), "setup")
        QTest.keyClick(self.win, Qt.Key_Return)
        QTest.qWait(30)

    def test_guide_is_independent_of_sliders_and_insignia_only_shows_themes(self):
        c = self.controller
        c.useClassic(False)
        before = c.preset.document()
        button = self.item("controlsButton")
        mark = self.item("guideTriangle")
        guide = self.item("guideButton")
        for w, reduced in [(580, True), (1080, False)]:
            self.win.resize(w, 590)
            self.win.setProperty("reduced", reduced)
            QTest.qWait(50)
            self.assertLessEqual(guide.x()+guide.width(), button.x())
            self.assertLessEqual(button.x()+button.width(), self.item("settings").x())
            button.forceActiveFocus()
            QTest.keyClick(self.win, Qt.Key_Space)
            # Wait for disclosure to settle even when software rendering
            # the larger canvas takes an extra frame.
            for _ in range(50):
                QTest.qWait(15)
                if button.property("progress") == 0:
                    break
            self.assertEqual(button.property("progress"), 0)
            self.assertEqual(mark.property("turn"), 0)
            self.assertTrue(guide.isVisible())
            self.assertFalse(self.item("sliderBank").isVisible())
            guide.forceActiveFocus()
            QTest.keyClick(self.win, Qt.Key_Space)
            QTest.qWait(40)
            if not reduced:
                self.assertTrue(0 < mark.property("turn") < 1)
                QTest.qWait(230)
            self.assertEqual(mark.property("turn"), 1)
            self.assertLess(self.field.opacity(), .1)
            self.assertLess(self.item("sourceButton").opacity(), guide.opacity())
            self.assertTrue(self.item("gestureCaption").isVisible())
            self.assertTrue(self.item("guidePage").hasActiveFocus())
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.qWait(270)
            self.assertTrue(guide.hasActiveFocus())
            self.assertEqual(self.field.opacity(), 1)
            self.assertEqual(self.item("sourceButton").opacity(), 1)
            self.assertEqual(mark.property("turn"), 0)
            self.assertFalse(self.item("sliderBank").isVisible())
            button.click()
            QTest.qWait(300)
        self.item("settings").click()
        QTest.qWait(40)
        self.assertTrue(self.item("shape-pocket").isVisible())
        self.assertTrue(self.item("finish-retraced").isVisible())
        self.assertIsNone(self.win.findChild(QQuickItem, "shape-round"))
        self.assertFalse(self.win.findChild(QObject, "setupSheet").property("visible"))
        self.assertFalse(self.win.findChild(QObject, "guideSheet").property("visible"))
        self.assertEqual(before, c.preset.document())

    def test_scene_header_and_comparison_hints(self):
        self.item("settings").click()
        QTest.qWait(40)
        for name in ("engineButton", "referenceSetup", "referenceBlock", "controlsSheet"):
            self.assertIsNone(self.win.findChild(QQuickItem, name))
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.controller.live_job = MagicMock()
        self.controller.live_device = None
        self.controller.changed.emit()
        self.win.resize(580, 590)
        QTest.qWait(40)
        hint = self.item("fieldHint")
        button = self.item("original")
        QTest.mouseMove(self.win, button.mapToScene(QPointF(10, 10)).toPoint())
        QTest.qWait(25)
        self.assertIn("without spatial effects", hint.property("text"))
        self.assertIn(" off ", hint.property("text"))
        self.assertFalse(hint.property("truncated"))
        self.assertFalse(self.controller.bypassed)
        self.open_setup()
        level = self.item("matchLevel")
        self.assertTrue(level.isVisible())
        self.assertEqual(level.property("text"), "match level on")
        level.click()
        self.assertFalse(self.controller.matchedLevel)
        self.assertEqual(level.property("text"), "match level off")
        level.click()
        self.assertTrue(self.controller.matchedLevel)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.controller.live_job = None
        self.controller.changed.emit()

    def test_linked_ink_stays_until_release(self):
        f, c = self.field, self.controller
        self.win.resize(1060, 690)
        QTest.qWait(60)
        before = c.preset.document()
        rows = [self.item(name+"Row") for name in
                ("azimuth", "elevation", "distance", "breadth", "room", "wall softness")]
        for reduced in (False, True):
            self.win.setProperty("reduced", reduced)
            for x, y, count in ((f.property("sx"), f.property("sy"), 0),
                                (f.width()*.9, f.height()/2, 3), (0, 0, 6)):
                QTest.mouseMove(self.win, f.mapToScene(QPointF(x, y)).toPoint())
                QTest.qWait(16 if reduced else 340)
                expected = [float(count <= i < count+3) for i in range(6)]
                self.assertEqual([r.property("emphasis") for r in rows], expected)
                QTest.qWait(100)
                self.assertEqual([r.property("emphasis") for r in rows], expected)
        self.assertEqual(c.preset.document(), before)

    def test_reverse_links_and_crescent_drag(self):
        f, c = self.field, self.controller
        self.win.resize(810, 692)
        c.setPlacement(1, 36)
        QTest.qWait(60)
        before = c.preset.document()
        stem = self.item("heightStem")
        self.assertFalse(stem.isVisible())  # Height projects to a point from above.
        f.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_V)
        self.assertTrue(stem.isVisible())
        for name, region in (("azimuthRow", "source"), ("elevationSlider", "source"),
                             ("distanceEntry", "source"), ("breadthRow", "wall"),
                             ("roomSlider", "wall"), ("wall softnessEntry", "wall"),
                             ("low bypassRow", "wall"), ("focusAmount", "listener")):
            item = self.item(name)
            pos = QPointF(10, 8) if name.endswith(("Row", "Amount")) else QPointF(item.width()/2, item.height()/2)
            QTest.mouseMove(self.win, item.mapToScene(pos).toPoint())
            QTest.qWait(20)
            for key in ("source", "wall", "listener"):
                self.assertEqual(f.property(key+"Light"), int(key == region), (name, key))
            self.assertEqual(stem.width(), 3 if region == "source" else 1)
        self.assertIn("crescent", self.item("fieldHint").property("text"))
        self.assertEqual(c.preset.document(), before)
        x, y = f.width()/2, f.height()/2
        QTest.mouseMove(self.win, f.mapToScene(QPointF(x, y)).toPoint())
        QTest.qWait(20)
        self.assertTrue(self.item("focusAmount").property("linked"))
        self.drag(f, x, y, 0, 60)
        self.assertAlmostEqual(c.focus, .8)
        self.assertEqual(f.property("yaw"), 0)
        self.assertEqual(c.placement[1], 36)

    def test_wheel_during_render_keeps_field_and_transport_fixed(self):
        from PySide6.QtGui import QWheelEvent
        f, c = self.field, self.controller
        transport, hint = self.item("transport"), self.item("fieldHint")
        def bounds(item):
            return item.mapToScene(QPointF()), item.width(), item.height()
        for width in (810, 580, 1040):
            self.win.resize(width, 630)
            QTest.qWait(40)
            initial = [bounds(i) for i in (f, transport, hint)]
            pt = f.mapToScene(QPointF(f.width()*.7, f.height()*.45))
            QTest.mouseMove(self.win, pt.toPoint())
            el = c.placement[1]
            with patch.object(c, "job", object()), patch.object(c, "pending", False):
                for n in range(1, 4):
                    event = QWheelEvent(pt, pt, QPoint(), QPoint(0, 120),
                                        Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
                    QGuiApplication.sendEvent(self.win, event)
                    QTest.qWait(30)
                    self.assertTrue(event.isAccepted())
                    self.assertEqual(c.placement[1], el+3*n)
                    self.assertEqual(hint.property("text"), c.note)
                    self.assertEqual([bounds(i) for i in (f, transport, hint)], initial)
            c.changed.emit()
            QTest.qWait(30)
            self.assertEqual([bounds(i) for i in (f, transport, hint)], initial)

    def test_colourways_keep_placement_and_restore_choice(self):
        surface = self.item("soundmapSurface")
        initial = surface.property("themeName")
        values = self.controller.preset.document()
        self.item("settings").click()
        QTest.qWait(40)
        try:
            for name in ("seasalt", "ribbon compote", "black cherry", "night honey",
                         "lime pickle", "copper kettle", "mustard seed", "paprika",
                         "mint chocolate", "blue corn", "beetroot", "ube", "black sesame"):
                button = self.item("theme-"+name)
                button.click()
                QTest.qWait(18)
                self.assertEqual(surface.property("themeName"), name)
                self.assertTrue(button.property("chosen"))
                self.assertFalse(self.win.grabWindow().isNull())
            self.assertEqual(self.controller.preset.document(), values)
        finally:
            self.item("theme-"+initial).click()

    def choose_shape(self, name):
        self.item("settings").click()
        QTest.qWait(40)
        button = self.item("shape-"+name)
        button.click()
        QTest.qWait(20)
        chosen = button.property("chosen")
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(40)
        return chosen

    def test_pencil_finishes_change_only_the_ink(self):
        surface = self.item("soundmapSurface")
        shape, theme = surface.property("shapeName"), surface.property("themeName")
        initial = surface.property("finishName")
        self.assertEqual(initial, "solid")
        values = self.controller.preset.document()

        def finish(name):
            self.item("settings").click()
            QTest.qWait(40)
            button = self.item("finish-"+name)
            button.click()
            self.assertTrue(button.property("chosen"))
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.qWait(60)
            self.assertEqual(surface.property("finishName"), name)
            self.assertEqual(surface.property("themeName"), theme)
            f = self.field
            top = f.mapToScene(QPointF()).toPoint()
            return self.win.grabWindow().copy(top.x(), top.y(), int(f.width()), int(f.height()))

        try:
            for name in ("sleeve", "pocket", "pinwheel", "crossing"):
                self.choose_shape(name)
                planes = self.field.property("planes").toVariant()
                retraced = finish("retraced")
                self.assertLess(self.item("listener").property("ink").lightness(), 80)
                hairline = finish("hairline")
                self.assertNotEqual(retraced, hairline)
                self.assertEqual(surface.property("shapeName"), name)
                self.assertEqual(self.field.property("planes").toVariant(), planes)
                self.assertEqual(self.controller.preset.document(), values)
            moon = self.item("listener")
            idle = moon.property("ink")
            focus = self.item("focusAmount")
            QTest.mouseMove(self.win, focus.mapToScene(QPointF(10, 8)).toPoint())
            QTest.qWait(30)
            self.assertNotEqual(idle, moon.property("ink"))
            self.assertEqual(self.controller.preset.document(), values)
            # Qt Settings buffers writes. Read it back from an independent engine.
            QTest.qWait(650)
            self.assertEqual(QSettings().value("finish"), "hairline")
            for stored, shown in (("hairline", "hairline"), ("unknown", "solid")):
                saved = QSettings()
                saved.setValue("finish", stored)
                saved.sync()
                engine = QQmlApplicationEngine()
                engine.rootContext().setContextProperty("soundmap", self.controller)
                engine.load(str(Path(__file__).resolve().parents[1] / "src/sleight/qml/Main.qml"))
                other = engine.rootObjects()[0]
                self.assertEqual(other.findChild(QQuickItem, "soundmapSurface").property("finishName"), shown)
                other.close()
                engine.deleteLater()
        finally:
            finish(initial)
            self.choose_shape(shape)

    def test_slider_names_explain_without_editing_or_click_through(self):
        c = self.controller
        sheet = self.win.findChild(QObject, "parameterSheet")
        for width, height, reduced, spatial, classic in (
            (540, 480, True, True, False), (1060, 750, False, True, True), (896, 716, True, False, False)
        ):
            self.win.resize(width, height)
            self.win.setProperty("reduced", reduced)
            c.preset = Preset(walls=(5.,) if not classic else (), width_order=None if classic else .5,
                              binaural=spatial)
            c.changed.emit()
            QTest.qWait(55)
            before = c.preset.document()
            for row in self.item("sliderBank").childItems():
                if not row.isVisible() or not row.property("region"):
                    continue
                name = row.property("label")
                point = row.mapToScene(QPointF(12, 7)).toPoint()
                QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point)
                QTest.qWait(20)
                self.assertTrue(sheet.property("visible"), name)
                self.assertTrue(sheet.property("modal"))
                self.assertLessEqual(sheet.property("height"), height)
                self.assertTrue(self.item("heading-" + name.lower()).isVisible())
                self.assertTrue(self.item("parameterText").property("text"))
                prompt = self.item("listeningPrompt").property("text")
                self.assertTrue(prompt, name)
                self.assertEqual(prompt, prompt.lower())
                self.assertNotIn("…", prompt)
                self.assertNotIn("...", prompt)
                self.assertTrue(self.item("reference-2").isVisible())
                QTest.keyClick(self.win, Qt.Key_Escape)
                self.assertFalse(sheet.property("visible"))
                self.assertEqual(c.preset.document(), before)
                self.assertFalse(c.gesturing)
            button = self.item("roomName")
            button.forceActiveFocus(Qt.TabFocusReason)
            QTest.keyClick(self.win, Qt.Key_Return)
            self.assertTrue(sheet.property("visible"))
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier,
                             self.item("azimuthRow" if spatial else "panRow").mapToScene(QPointF(20, 25)).toPoint())
            self.assertFalse(sheet.property("visible"))
            self.assertTrue(button.hasActiveFocus())
            self.assertEqual(c.preset.document(), before)

    def test_linked_room_listening_references(self):
        self.win.resize(540, 480)
        self.controller.preset = Preset(walls=(5.,), width_order=.5, micro_room=True)
        self.controller.changed.emit()
        QTest.qWait(55)
        before = self.controller.preset.document()
        for label, prompt, last in (
            ("reflections", "hearing someone call your name", ["+20 db", "in a tunnel"]),
            ("room size", "clapping your hands", ["50 m", "in a train station"]),
            ("wall softness", "dropping your keys", ["100%", "in a closet full of clothes"]),
        ):
            self.click_parameter_name(label + "Row")
            self.assertEqual(self.item("listeningPrompt").property("text"), prompt)
            self.assertEqual([item.property("text") for item in self.item("reference-4").childItems()], last)
            self.item("closeExplanation").click()
            self.assertEqual(self.controller.preset.document(), before)

    def test_name_drag_returns_to_the_value_without_opening_help(self):
        self.controller.useClassic(False)
        self.win.resize(896, 716)
        QTest.qWait(40)
        opener = self.item("3D widthName")
        track = self.item("3D widthSlider")
        self.assertLessEqual(opener.y()+opener.height(), track.y())
        before = self.controller.emitterAngle
        point = opener.mapToScene(QPointF(12, 7)).toPoint()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(self.controller.emitterAngle, before)
        QTest.mouseMove(self.win, point+QPoint(15, 0), 15)
        self.assertGreater(self.controller.emitterAngle, before)
        QTest.mouseMove(self.win, point, 15)
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, point)
        self.assertEqual(self.controller.emitterAngle, before)
        self.assertFalse(self.win.findChild(QObject, "parameterSheet").property("visible"))
        self.assertFalse(self.controller.gesturing)

    def test_setup_help_returns_to_the_open_row(self):
        c = self.controller
        c.preset = Preset(walls=(5.,), width_order=.5)
        c.changed.emit()
        self.open_setup()
        before = c.preset.document()
        for label in ("reflection level", "room size"):
            opener = self.item(label+"Name")
            opener.forceActiveFocus(Qt.TabFocusReason)
            QTest.keyClick(self.win, Qt.Key_Space)
            self.assertTrue(self.item("parameterText").isVisible())
            self.item("closeExplanation").click()
            self.assertTrue(opener.hasActiveFocus())
            self.assertEqual(c.preset.document(), before)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertFalse(self.win.findChild(QObject, "setupSheet").property("visible"))

    def calibrate_drag(self):
        # The second stroke is diagonal. Its length, 200, is the median.
        self.open_setup()
        self.item("calibrateDrag").click()
        QTest.qWait(20)
        area = self.item("dragSample")
        surface = self.item("soundmapSurface")
        for dx, dy in ((3, 6), (350, 0), (-120, 160)):
            self.drag(area, 170, 220, dx, dy)
            self.assertEqual(surface.property("dragSpan"), 0)
        self.drag(area, 170, 220, 0, -140)
        self.assertEqual(surface.property("dragSpan"), 200)
        self.assertTrue(self.item("calibrateDrag").hasActiveFocus())
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(20)
        self.addCleanup(QSettings().remove, "dragSpan")

    def test_calibration_persists_separately_and_can_be_canceled_or_reset(self):
        self.win.resize(540, 480)
        before = self.controller.preset.document()
        self.calibrate_drag()
        QTest.qWait(650)
        self.assertEqual(float(QSettings().value("dragSpan")), 200)
        self.open_setup()
        self.item("calibrateDrag").click()
        self.drag(self.item("dragSample"), 60, 100, 60, 0)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertEqual(self.field.property("dragSpan"), 200)
        self.item("calibrateDrag").click()
        self.item("resetDrag").click()
        self.assertEqual(self.field.property("dragSpan"), 0)
        self.assertEqual(self.controller.preset.document(), before)

    def test_calibrated_relative_map_and_name_drags_share_travel_and_fine_control(self):
        c, f = self.controller, self.field
        self.calibrate_drag()
        for width in (896, 1200):
            self.win.resize(width, 716)
            for button, fraction in ((Qt.LeftButton, .20), (Qt.RightButton, .05)):
                c.preset = Preset(walls=(5.,), width_order=.5, distance=3., focus=.5)
                c.changed.emit()
                QTest.qWait(60)
                x, y = f.property("contacts").toVariant()[1]
                self.drag(f, x, y, 40, 0, button)
                self.assertAlmostEqual(c.boundaries[0], 5+24*fraction, delta=.01)
                self.drag(self.item("wall distanceRow"), 12, 6, -40, 0, button)
                self.assertAlmostEqual(c.boundaries[0], 5, delta=.01)
                self.drag(f, f.width()/2, f.height()/2, 0, 40, button)
                self.assertAlmostEqual(c.focus, .5+fraction)
                self.drag(self.item("focusName"), 12, 7, 4, 40, button)
                self.assertAlmostEqual(c.focus, .5)
                self.drag(self.item("3D widthName"), 48, 7, 40, 5, button)
                self.assertEqual(c.emitterAngle, 54+180*fraction)
                self.drag(f, 80, 80, 0, -40, button, Qt.ShiftModifier)
                self.assertEqual(c.placement[1], 180*fraction)
                self.drag(f, 80, 80, 0, -40, button, Qt.AltModifier)
                self.assertAlmostEqual(self.item("low bypassSlider").property("position"), fraction, delta=.003)

    def test_calibrated_pan_two_wall_axes_and_curved_sliders(self):
        c, f = self.controller, self.field
        self.calibrate_drag()
        c.preset = Preset(room=.5, distance=1., low_bypass_hz=0)
        c.changed.emit()
        QTest.qWait(30)
        self.drag(self.item("distanceName"), 12, 7, 100, 0)
        self.assertAlmostEqual(c.placement[2], math.sqrt(6), delta=.01)
        self.drag(self.item("low bypassName"), 12, 7, 0, -200)
        self.assertEqual(c.cutoff, 20000)
        self.drag(self.item("low bypassName"), 12, 7, -200, 0)
        self.assertEqual(c.cutoff, 0)
        c.useBinaural(False)
        QTest.qWait(30)
        self.drag(f, f.property("sx"), f.property("sy"), 50, 0)
        self.assertAlmostEqual(c.position, .5)
        self.drag(f, f.width()/4, f.height()/2, -40, 20)
        self.assertAlmostEqual(c.breadth, .7)
        self.assertAlmostEqual(c.room, .4)

    def test_slider_track_is_horizontal_with_a_stable_grab_and_undo(self):
        self.win.resize(1080, 760)
        QTest.qWait(40)
        slider = self.item("focusSlider")
        c = self.controller
        c.setFocus(.5)
        for span in (0, 245):
            self.item("focusAmount").setProperty("dragSpan", span)
            travel = slider.width()-6
            start = slider.mapToScene(QPointF(3+travel/2+2, 7)).toPoint()
            for cancel in ("escape", "chord"):
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
                self.assertEqual(c.focus, .5)
                QTest.mouseMove(self.win, start+QPoint(1, -2))
                dx = round(travel/3)
                QTest.mouseMove(self.win, start+QPoint(dx, 0))
                self.assertAlmostEqual(c.focus, .5+dx/travel, delta=.0051)
                stop = start-QPoint(round(travel)+80, 0)
                QTest.mouseMove(self.win, stop)
                self.assertEqual(c.focus, 0)
                dx = round(travel/10)
                QTest.mouseMove(self.win, stop+QPoint(dx, 0))
                self.assertAlmostEqual(c.focus, dx/travel, delta=.0051)
                if cancel=="escape":
                    QTest.keyClick(self.win, Qt.Key_Escape)
                else:
                    QTest.mouseClick(self.win, Qt.RightButton, Qt.NoModifier, start)
                QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, start)
                self.assertEqual(c.focus, .5)
                self.assertFalse(c.gesturing)

            # A completed stroke can be regrabbed at its new thumb.
            self.drag(slider, 3+travel/2+2, 7, dx, 0)
            self.drag(slider, 3+c.focus*travel+2, 7, dx, 0)
            self.assertAlmostEqual(c.focus, .5+2*dx/travel, delta=.011)
            c.setFocus(.5)

    def test_calibrated_name_drag_waits_to_pick_an_axis(self):
        c = self.controller
        self.item("focusAmount").setProperty("dragSpan", 245)
        name = self.item("focusName")
        at = name.mapToScene(QPointF(12, 7)).toPoint()
        for delta in (QPoint(49, 0), QPoint(0, -49)):
            c.setFocus(.5)
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, at)
            QTest.mouseMove(self.win, at+QPoint(1, -2))
            self.assertEqual(c.focus, .5)
            QTest.mouseMove(self.win, at+delta)
            self.assertAlmostEqual(c.focus, .7)
            QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, at+delta)

    def click_parameter_name(self, row):
        point = self.item(row).mapToScene(QPointF(12, 7)).toPoint()
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point)
        QTest.qWait(20)

    def test_surface_menu_edits_all_distances_without_switching_or_changing_materials(self):
        c, f = self.controller, self.field
        self.win.resize(540, 480)
        c.preset = Preset(walls=(5.,), softness=.25, width_order=.5)
        c.changed.emit()
        self.calibrate_drag()
        sheet = self.win.findChild(QObject, "parameterSheet")
        self.click_parameter_name("wall distanceRow")
        QTest.qWait(35)
        self.assertEqual(c.wallCount, 1)
        self.assertLessEqual(sheet.property("height"), self.win.height())
        expected = c.boundaries
        for i, name in enumerate(c.faces):
            slider = self.item(name+"Slider")
            self.assertTrue(slider.isVisible())
            p = slider.mapToScene(QPointF(80, 8)).toPoint()
            self.assertTrue(0 < p.y() < self.win.height())
            self.drag(slider, 80, 8, 10*(i+1), 0)
            self.assertTrue(sheet.property("visible"))
            expected[i] = round(5+24*10*(i+1)/(slider.width()-6), 2)
            self.assertEqual([round(n, 8) for n in c.boundaries], expected)
        entry = self.item("rightEntry")
        entry.forceActiveFocus()
        for key in (Qt.Key_8, Qt.Key_Period, Qt.Key_4, Qt.Key_5):
            QTest.keyClick(self.win, key)
        QTest.keyClick(self.win, Qt.Key_Return)
        expected[1] = 8.45
        self.assertEqual([round(n, 8) for n in c.boundaries], expected)
        self.assertTrue(sheet.property("visible"))
        self.item("closeExplanation").click()
        self.assertFalse(sheet.property("visible"))
        self.assertEqual(f.property("face"), 0)
        self.assertAlmostEqual(self.item("wall distanceRow").property("amount"), expected[0])
        self.click_parameter_name("wall distanceRow")
        self.item("surface-1").click()
        self.assertEqual(f.property("face"), 1)
        self.assertEqual([round(n, 8) for n in c.boundaries], expected)
        self.click_parameter_name("wall distanceRow")
        self.item("surface-6").click()
        self.assertEqual(c.wallCount, 1)
        self.assertEqual([round(n, 8) for n in c.boundaries], [8.45]*6+[.25]*6)

    def test_surface_distance_undo_relinks_and_separate_edits_preserve_other_faces(self):
        c = self.controller
        c.preset = Preset(walls=(5.,), softness=.5, width_order=.5)
        c.changed.emit()
        QTest.qWait(35)
        self.click_parameter_name("wall distanceRow")
        sheet = self.win.findChild(QObject, "parameterSheet")
        slider = self.item("ceilingSlider")
        p = slider.mapToScene(QPointF(80, 8)).toPoint()
        before = c.preset.document()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(self.win, p+QPoint(60, 0), 15)
        self.assertEqual(c.wallCount, 12)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p)
        self.assertTrue(sheet.property("visible"))
        self.assertFalse(c.gesturing)
        self.assertEqual(c.preset.document(), before)
        self.item("surface-2").click()
        c.editWall(5, 7., .75)
        before = c.boundaries
        self.click_parameter_name("wall distanceRow")
        self.assertTrue(self.item("surface-2").hasActiveFocus())
        QTest.keyClick(self.win, Qt.Key_Down)
        self.assertTrue(self.item("surface-3").hasActiveFocus())
        self.item("floorSlider").forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Right)
        before[5] = 7.01
        self.assertEqual(c.boundaries, before)
        self.assertTrue(sheet.property("visible"))
        self.assertEqual(self.field.property("face"), 2)
        self.item("surface-7").click()
        self.assertEqual(c.wallCount, 0)
        self.click_parameter_name("wall softnessRow")
        self.item("surface-1").click()
        self.assertEqual(c.wallCount, 12)
        self.assertEqual(self.field.property("face"), 1)

    def test_material_name_and_reading_blend_and_stay_distinct_on_hover(self):
        c = self.controller
        c.preset = Preset(walls=(5.,), width_order=.5)
        c.changed.emit()
        self.win.resize(896, 716)
        QTest.qWait(40)
        row = self.item("wall softnessRow")
        lane = self.item("wall softnessSlider").parentItem()
        label = next(i for i in lane.childItems() if i.objectName() == "chooseSurface").property("contentItem")
        entry = self.item("wall softnessEntry")
        colors = []
        for target in (None, label, entry):
            point = target.mapToScene(QPointF(8, 7)).toPoint() if target else QPoint(2, 2)
            QTest.mouseMove(self.win, point)
            QTest.qWait(25)
            self.assertEqual(row.property("emphasis"), int(target is not None))
            stops = []
            for index, material in enumerate(c.materials):
                c.setSoftness(index/(len(c.materials)-1))
                self.assertEqual(label.property("text"), material)
                tint = label.property("color")
                self.assertEqual(tint.getRgb(), entry.property("color").getRgb())
                stops.append(tint)
            self.assertEqual(len({t.name() for t in stops}), len(c.materials))
            colors.append(stops)
            for index, (first, second) in enumerate(zip(stops, stops[1:])):
                c.setSoftness((index+.5)/(len(stops)-1))
                blend = label.property("color")
                self.assertEqual(blend.getRgb(), entry.property("color").getRgb())
                for a, b, value in zip(first.getRgb(), second.getRgb(), blend.getRgb()):
                    self.assertAlmostEqual(value, (a+b)/2, delta=1)
        self.assertEqual(colors[1], colors[2])
        for idle, hover in zip(colors[0], colors[1]):
            self.assertGreater(hover.lightness(), idle.lightness())
        c.chooseWalls(0, 0)
        c.editWall(0, 5., 0.)
        c.editWall(1, 5., 1.)
        self.assertEqual(label.property("color"), colors[1][0])
        self.field.setProperty("face", 1)
        self.assertEqual(label.property("color"), colors[1][-1])
        c.chooseWalls(-2, 1)
        self.assertFalse(row.property("tintLabel"))

    def test_material_cycle_blend_and_drag_are_distinct(self):
        f, c = self.field, self.controller
        self.win.resize(896, 716)
        c.preset = Preset(walls=(5.,), width_order=.5)
        c.changed.emit()
        QTest.qWait(50)
        x, y = f.property("contacts").toVariant()[1]
        p = f.mapToScene(QPointF(x, y)).toPoint()
        row = self.item("wall softnessRow")
        self.assertEqual(row.property("choice"), "glass")
        for step, name in enumerate(c.materials[1:] + ["glass"], 1):
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, p)
            self.assertEqual(row.property("choice"), name)
            self.assertEqual(c.boundaries, [5.]*6 + [(step % 5)/4]*6)
        QTest.mouseDClick(self.win, Qt.LeftButton, Qt.NoModifier, p)
        self.assertEqual(c.softness, .5)
        self.assertFalse(c.gesturing)
        self.roll(x, y, 120)
        self.assertAlmostEqual(c.softness, .55)
        self.assertIn("drywall / curtains", f.property("gestureHint"))
        self.drag(f, x, y, -28, 0)
        self.assertLess(c.boundaries[0], 5)
        self.assertEqual(c.boundaries[6:], [.55]*6)
        self.assertEqual((c.room, c.breadth), (1, .5))
        QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, row.mapToScene(QPointF(15, 7)).toPoint())
        self.assertEqual(c.softness, .55)
        self.assertIn("glass", self.item("parameterText").property("text"))
        self.item("nextMaterial").click()
        self.assertEqual(c.softness, .75)
        p = f.mapToScene(QPointF(*f.property("contacts").toVariant()[1])).toPoint()
        QTest.mouseDClick(self.win, Qt.RightButton, Qt.NoModifier, p)
        self.assertEqual(c.boundaries, [5.]*6 + [0.]*6)

    def test_single_surface_material_and_held_wheel_cancel(self):
        f, c = self.field, self.controller
        c.preset = Preset(walls=(5.,), width_order=.5)
        c.chooseWalls(0, 0)
        self.win.resize(896, 716)
        QTest.qWait(50)
        for face in range(6):
            x, y = f.property("contacts").toVariant()[face]
            p = f.mapToScene(QPointF(x, y)).toPoint()
            before = c.boundaries
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, p)
            before[6+face] = .25
            self.assertEqual(c.boundaries, before)
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
            self.roll(x, y, 120)
            self.assertAlmostEqual(c.boundaries[6+face], .30)
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p)
            self.assertEqual(c.boundaries, before)
            self.assertFalse(c.gesturing)

    def test_linked_name_and_hint_follow_the_whole_distance_row(self):
        c = self.controller
        c.preset = Preset(walls=(5.,), width_order=.5)
        c.changed.emit()
        QTest.qWait(40)
        before = c.preset.document()
        slider = self.item("wall distanceSlider")
        choice = next(child for child in slider.parentItem().childItems() if child.objectName() == "chooseSurface")
        hint = self.item("fieldHint")
        for width, reduced in ((540, True), (896, False), (1120, True)):
            self.win.resize(width, 640)
            self.win.setProperty("reduced", reduced)
            QTest.qWait(50)
            for item in (choice, slider, self.item("wall distanceEntry")):
                QTest.mouseMove(self.win, item.mapToScene(QPointF(12, item.height()/2)).toPoint())
                QTest.qWait(30 if reduced else 240)
                self.assertEqual(choice.property("emphasis"), 1)
                self.assertIn("six surfaces", hint.property("text"))
                self.assertFalse(hint.property("truncated"))
            QTest.mouseMove(self.win, QPoint(1, 1))
            QTest.qWait(30 if reduced else 240)
            self.assertEqual(choice.property("emphasis"), 0)
            self.assertNotIn("six surfaces", hint.property("text"))
        self.assertEqual(c.preset.document(), before)
        choice.forceActiveFocus(Qt.TabFocusReason)
        QTest.qWait(30)
        self.assertIn("six surfaces", hint.property("text"))
        QTest.keyClick(self.win, Qt.Key_Space)
        QTest.qWait(30)
        self.item("surface-1").click()
        QTest.qWait(30)
        QTest.mouseMove(self.win, slider.mapToScene(QPointF(12, 5)).toPoint())
        QTest.qWait(30)
        self.assertIn("only this surface", hint.property("text"))

    def test_six_contacts_drag_wheel_cancel_and_camera(self):
        f,c = self.field,self.controller
        self.win.resize(1060,720)
        c.preset=Preset(walls=(5.,),width_order=.5)
        c.changed.emit()
        QTest.qWait(60)
        row=self.item("wall distanceRow")
        QTest.mouseClick(self.win,Qt.LeftButton,Qt.NoModifier,row.mapToScene(QPointF(15,7)).toPoint())
        QTest.qWait(40)
        self.item("surface-1").click()
        QTest.qWait(40)
        self.assertEqual(c.wallCount,12)
        self.assertEqual(f.property("face"),1)
        for i in range(6):
            f.setProperty("tilt",45 if i>=4 else 90)
            x,y=f.property("contacts").toVariant()[i]
            self.assertEqual(self.hit(x,y),"walls",i)
            self.roll(x,y,120)
            self.assertAlmostEqual(c.boundaries[6+i],.05)
            self.drag(f,x,y,round((f.width()/2-x)*.12),round((f.height()/2-y)*.12))
            self.assertLess(c.boundaries[i],5.)
        before=c.preset.document()
        x,y=f.property("contacts").toVariant()[1]
        pos=f.mapToScene(QPointF(x,y)).toPoint()
        QTest.mousePress(self.win,Qt.RightButton,Qt.NoModifier,pos)
        QTest.mouseMove(self.win,pos-QPoint(40,0),15)
        self.assertNotEqual(c.preset.document(),before)
        QTest.keyClick(self.win,Qt.Key_Escape)
        QTest.mouseRelease(self.win,Qt.RightButton,Qt.NoModifier,pos)
        self.assertEqual(c.preset.document(),before)
        c.output.playing=True
        c.changed.emit()
        waves=self.item("wavefronts")
        for shape in ("pocket","sleeve","crossing","pinwheel"):
            self.choose_shape(shape)
            for yaw,tilt in ((0,90),(0,12),(90,12),(0,45),(63,33)):
                f.setProperty("yaw",yaw)
                f.setProperty("tilt",tilt)
                for x,y in f.property("contacts").toVariant():
                    self.assertGreater(math.hypot(x-f.width()/2,y-f.height()/2),1)
                c.waveFrame.emit([.2,0.,0.,.2,0.,0.]+[.03,.5,.01]*6+[.1,.05,.02]*2)
                self.assertEqual(len(waves.property("history").toVariant()[0]["rays"]),18)
                self.assertFalse(self.win.grabWindow().isNull())
        self.assertEqual(c.preset.document(),before)
        c.original()
        self.assertFalse(waves.property("history").toVariant())
        c.waveFrame.emit([.2,0.,0.,.2,0.,0.]+[.03,.5,.01]*6)
        self.assertFalse(waves.property("history").toVariant()[0]["rays"])

    def test_minimized_wave_canvas_discards_old_readings_and_resumes(self):
        waves = self.item("wavefronts")
        self.controller.output.playing = True
        self.controller.changed.emit()
        frame = [.2, 0., 0., .2, 0., 0.]
        self.controller.waveFrame.emit(frame)
        self.assertTrue(waves.property("history").toVariant())
        self.win.showMinimized()
        QTest.qWait(30)
        self.controller.waveFrame.emit(frame)
        self.assertFalse(waves.property("history").toVariant())
        self.win.showNormal()
        QTest.qWait(30)
        self.controller.waveFrame.emit(frame)
        self.assertEqual(len(waves.property("history").toVariant()), 1)

    def wave_image(self, waves):
        QTest.qWait(80)
        grab = waves.grabToImage()
        for _ in range(30):
            QTest.qWait(10)
            if not grab.image().isNull():
                break
        image = grab.image()
        self.assertFalse(image.isNull())
        return image

    def test_equal_level_tones_draw_different_staff_contours(self):
        import numpy as np
        from PySide6.QtGui import QImage

        waves = self.item("wavefronts")
        self.controller.output.playing = True
        self.controller.changed.emit()

        def contour(bands):
            self.controller.waveFrame.emit([.2, 0., 0.] * 2 + bands * 2)
            image = self.wave_image(waves).convertToFormat(QImage.Format.Format_Alpha8)
            pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1)
            return pixels[:, :image.width()] > 20

        # Compare silhouettes independently of hue. Changing the dominant
        # band should redraw the curves, even with travel switched off.
        bass, middle, high = (contour(band) for band in ([.2, 0., 0.], [0., .2, 0.], [0., 0., .2]))
        for first, second in ((bass, middle), (middle, high), (high, bass)):
            self.assertGreater((first ^ second).sum(), .35 * (first | second).sum())
        np.testing.assert_array_equal(bass, contour([.2, 0., 0.]))

    def test_slider_articulation_moves_only_the_output_and_respects_bypass(self):
        import numpy as np
        from PySide6.QtGui import QImage

        c = self.controller
        c.preset = Preset.comparison(2)
        c.output.playing = True
        c.changed.emit()
        waves = self.item("wavefronts")
        # Hold the signal constant to isolate the drawing from audio changes.
        tone = [.14, 0., .15]
        bands = [.09, .05, .03]

        def contour(output=True, ray=None):
            blank = [0.] * 3
            bus = blank + tone if output else tone + blank
            spectrum = blank + bands if output else bands + blank
            c.waveFrame.emit(bus + ([.025, .4, ray] * 6 if ray else []) + spectrum)
            frame = self.wave_image(waves).convertToFormat(QImage.Format.Format_Alpha8)
            pixels = np.frombuffer(frame.constBits(), np.uint8).reshape(frame.height(), -1)
            return pixels[:, :frame.width()].copy()

        def extent(image):
            y, x = np.nonzero(image > 18)
            return np.ptp(x), np.ptp(y)

        reference = contour(False)
        for change in (lambda v: c.setMap(v, c.room), c.setStereoWidth, c.setFocus,
                       c.setWidthOrder, lambda v: c.setMatrix(0, 2*v)):
            change(0.)
            first = contour()
            change(1.)
            second = contour()
            self.assertGreater(np.count_nonzero(first != second), 100)
            if change == c.setStereoWidth:
                self.assertGreater(extent(second)[0], extent(first)[0])
            if change == c.setFocus:
                self.assertLess(extent(second)[1], extent(first)[1])
            change(0.)
            np.testing.assert_array_equal(first, contour())
            c.preset = Preset.comparison(2)
            c.changed.emit()
        np.testing.assert_array_equal(reference, contour(False))
        self.assertGreater(contour(False, .04).sum(), contour(False, .002).sum())
        c.setStage("widening", False)
        neutral = contour()
        c.setWidthOrder(0.)
        c.setStereoWidth(1.)
        np.testing.assert_array_equal(neutral, contour())
        c.original()
        dry = contour()
        c.setFocus(0.)
        c.setMap(1., c.room)
        c.setMatrix(0, 0.)
        np.testing.assert_array_equal(dry, contour())

    def test_wave_turn_stays_with_the_note_when_order_reverses(self):
        c = self.controller
        c.preset = Preset.comparison(2)
        c.output.playing = True
        c.changed.emit()
        self.win.setProperty("reduced", False)
        waves = self.item("wavefronts")
        packet = [.15, 0., .12]*2 + [.03, .45, .02]*6 + [.1, .05, .02]*2
        for order in (0., 1., 0.):
            c.setWidthOrder(order)
            c.waveFrame.emit(packet)
        notes = waves.property("history").toVariant()
        self.assertLess(notes[0]["order"], 0)
        self.assertEqual(notes[0]["order"], -notes[1]["order"])
        self.assertEqual(notes[0]["order"], notes[2]["order"])
        self.assertTrue(all(n["rays"] == packet[6:24] for n in notes))
        c.setPlacementAmount(0.)
        c.waveFrame.emit(packet)
        latest = waves.property("history").toVariant()[-1]
        self.assertEqual(latest["focus"], 0.)
        self.assertLess(latest["order"], 0.)  # Stereo returns still pass through widening.
        c.setStage("reflections", False)
        c.waveFrame.emit(packet)
        self.assertEqual(waves.property("history").toVariant()[-1]["order"], 0.)
        c.setMono(True)
        c.waveFrame.emit(packet)
        self.assertEqual(waves.property("history").toVariant()[-1]["fan"], 0.)

    def test_colour_trail_keeps_the_previous_note_across_a_rest(self):
        waves = self.item("wavefronts")
        self.win.setProperty("reduced", False)
        self.controller.output.playing = True
        self.controller.changed.emit()
        emit = self.controller.waveFrame.emit
        emit([.2, 0., 0.] * 2 + [.2, 0., 0.] * 2)
        emit([0.] * 6)
        QTest.qWait(120)
        emit([.2, 0., 0.] * 2 + [0., 0., .2] * 2)
        now = waves.property("history").toVariant()[-1]["born"]
        rows = waves.traces(float(now)).toVariant()
        self.assertGreater(rows[0]["a"]["input"]["high"], 0)
        self.assertEqual(rows[1]["b"]["input"]["high"], 0)
        self.assertGreater(rows[1]["a"]["input"]["bass"], 0)
        self.assertFalse(rows[-1]["ready"])

    def test_low_views_open_the_wave_and_project_grips_without_moving_the_mix(self):
        import numpy as np
        from PySide6.QtGui import QImage

        c, f = self.controller, self.field
        self.win.resize(1100, 830)
        c.preset = Preset.comparison(2)
        c.output.playing = True
        c.changed.emit()
        waves = self.item("wavefronts")
        pair = self.item("fieldPair")
        handles = self.item("widthHandles")
        before = c.preset.document()
        QTest.qWait(55)

        def height():
            c.waveFrame.emit([.14, 0., .12]*2 + [.08, .06, .02]*2)
            image = self.wave_image(waves).convertToFormat(QImage.Format.Format_Alpha8)
            alpha = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1)
            return np.ptp(np.nonzero(alpha[:, :image.width()] > 18)[0])

        for pose in (QPointF(90, 12), QPointF(0, 12), QPointF(56, 35), QPointF(0, 90)):
            f.setProperty("camera", pose)
            QTest.qWait(50)
            self.assertEqual(pair.property("foreshortening"), self.item("listener").property("foreshortening"))
            mark = self.item("paperGrip0")
            corner = mark.mapToItem(f, QPointF())
            opposite = mark.mapToItem(f, QPointF(mark.width(), mark.height()))
            self.assertAlmostEqual((opposite.y()-corner.y()) / (8*math.sqrt(2)), f.property("gripDepth"), places=4)
            for grip in handles.property("points").toVariant()[:2]:
                point = grip["center"]
                self.assertEqual(self.hit(point.x(), point.y()), "spread", pose)
            self.assertEqual(self.hit(f.property("sx"), f.property("sy")), "source")
            self.assertEqual(before, c.preset.document())
            if pose.y() == 12:
                raised = height()
                c.setPlacementAmount(0.)
                flat = height()
                self.assertGreater(raised, flat*1.5, pose)
                c.setPlacementAmount(1.)
        self.assertEqual(pair.property("foreshortening"), 1.)
        self.assertEqual(before, c.preset.document())

    def test_vertical_wave_tips_stay_faint_in_front_and_side_views(self):
        waves = self.item("wavefronts")
        self.controller.output.playing = True
        self.controller.changed.emit()
        self.field.setProperty("tilt", 12)
        for yaw in (0, 90):
            self.field.setProperty("yaw", yaw)
            self.controller.waveFrame.emit([0., 0., 0., .9, 0., 0.])
            image = self.wave_image(waves)
            origin = waves.property("origin")
            scale = image.width()/waves.width()
            radius = self.field.property("scaleUnit")*self.field.property("zoom")*scale
            # A flat ring reaches only sin(12°) of its radius vertically.
            x = round(origin.x()*scale)
            y = round(origin.y()*scale)
            for sign in (-1, 1):
                peak = max(image.pixelColor(x, y+sign*d).alpha()
                           for d in range(round(.11*radius), round(.2*radius)))
                self.assertGreater(peak, 0, yaw)
                self.assertLess(peak, 65, yaw)
            self.assertAlmostEqual(waves.property("lateral"), 1 if yaw == 0 else math.sin(math.radians(12)))

    def test_direct_wave_stays_local_and_clips_to_each_blank(self):
        import numpy as np
        from PySide6.QtGui import QImage, QPainter, QPen, QPolygonF

        waves = self.item("wavefronts")
        f, c = self.field, self.controller
        c.output.playing = True
        c.changed.emit()
        for mode in (Preset(), Preset.listening()):
            c.preset = mode
            c.changed.emit()
            for name in ("pocket", "sleeve", "pinwheel", "crossing"):
                self.choose_shape(name)
                for tilt, elevation in ((90, 0), (12, 20)):
                    f.setProperty("tilt", tilt)
                    c.setPlacement(1, elevation)
                    c.placeSource(48, 6)
                    c.waveFrame.emit([.4, -.2, .4, .8, .2, .5])
                    image = self.wave_image(waves)
                    scale = image.width()/waves.width()
                    unit = f.property("scaleUnit")*f.property("zoom")*scale
                    center = waves.property("origin")*scale
                    # Rasterize each face independently with a one-pixel allowance
                    # at the cut. Any remaining pixel is outside the paper.
                    mask = QImage(image.size(), QImage.Format.Format_ARGB32)
                    mask.fill(Qt.transparent)
                    with QPainter(mask) as painter:
                        painter.setBrush(Qt.white)
                        painter.setPen(QPen(Qt.white, 2))
                        for face in f.property("planes").toVariant():
                            painter.drawPolygon(QPolygonF([QPointF(*p)*scale for p in face["points"]]))
                    def alpha(bitmap):
                        pixels = bitmap.convertToFormat(QImage.Format.Format_RGBA8888)
                        return np.frombuffer(pixels.constBits(), np.uint8).reshape(pixels.height(), -1, 4)[:, :, 3].copy()

                    ys, xs = np.nonzero(alpha(image))
                    self.assertGreater(len(xs), 0, (name, tilt))
                    self.assertLess(np.hypot(xs-center.x(), ys-center.y()).max(), .4*unit)
                    self.assertTrue(alpha(mask)[ys, xs].all(), (name, tilt))

    def test_wave_origin_tracks_elevated_triangle_during_rotation(self):
        waves = self.item("wavefronts")
        pair = self.item("fieldPair")
        self.controller.setPlacement(1, 36)
        self.field.setProperty("tilt", 30)
        for yaw in (0, 45, 90):
            self.field.setProperty("yaw", yaw)
            origin = waves.property("origin")
            self.assertEqual(origin, QPointF(pair.property("sourceX"), pair.property("sourceY")))
            self.assertNotEqual(origin.y(), self.field.property("floorY"))

    def test_visible_waves_follow_each_pair_even_when_another_app_has_focus(self):
        waves = self.item("wavefronts")
        surface = self.item("soundmapSurface")
        self.win.setProperty("reduced", False)
        self.controller.output.playing = True
        self.controller.changed.emit()

        def history():
            return waves.property("history").toVariant()

        emit = self.controller.waveFrame.emit
        left_to_right = [.2, -1., .5, .2, 1., .5]
        emit(left_to_right)
        surface.setProperty("hostActive", False)
        self.assertFalse(surface.property("motion"))
        self.assertTrue(waves.property("motion"))
        emit(left_to_right)
        emit([.2, -1., .5, .4, 0., 0.])
        first, steady, mono = history()
        self.assertLess(first["input"]["shift"], 0)
        self.assertGreater(first["output"]["shift"], 0)
        self.assertGreater(first["output"]["pressure"], steady["output"]["pressure"])
        self.assertEqual(steady["input"], mono["input"])
        self.assertGreater(mono["output"]["rise"], 0)
        self.assertEqual(mono["output"]["shift"], 0)
        self.assertLess(mono["output"]["spread"], steady["output"]["spread"])
        QTest.qWait(70)
        before = self.win.grabWindow()
        QTest.qWait(130)
        self.assertNotEqual(before, self.win.grabWindow())
        emit([0.] * 6)
        QTest.qWait(waves.property("lifetime") + 50)
        self.assertFalse(history())
        emit([0., 0., 0., .1, 0., 0.])
        self.assertIsNone(history()[0]["input"])
        self.assertGreater(history()[0]["output"]["rise"], 0)
        self.win.setProperty("reduced", True)
        emit(left_to_right)
        emit(left_to_right)
        self.assertEqual(len(history()), 1)
        self.assertEqual(history()[0]["output"]["rise"], 0)
        emit([0.] * 6)
        self.assertFalse(history())

    def test_file_ink_clears_between_playbacks(self):
        waves = self.item("wavefronts")
        self.controller.output.playing = True
        self.controller.changed.emit()
        self.assertTrue(waves.isVisible())
        self.controller.waveFrame.emit([.5, -.1, .5, .3, .2, .2])
        QTest.qWait(40)
        ink = self.win.grabWindow()
        self.assertEqual(len(waves.property("history").toVariant()), 1)
        self.controller.waveFrame.emit([0.] * 6)
        QTest.qWait(40)
        self.assertNotEqual(ink, self.win.grabWindow())
        self.controller.output.playing = False
        self.controller.changed.emit()
        self.assertFalse(waves.isVisible())
        self.assertFalse(waves.property("history").toVariant())

    def test_shapes_persist_apart_from_colourway_and_placement(self):
        from PySide6.QtCore import QSettings
        surface = self.item("soundmapSurface")
        shape, theme = surface.property("shapeName"), surface.property("themeName")
        values = self.controller.preset.document()
        try:
            for name in ("sleeve", "pocket", "pinwheel", "crossing"):
                self.assertTrue(self.choose_shape(name))
                self.assertEqual(surface.property("shapeName"), name)
                self.assertTrue(self.field.property("folded"))
                self.assertEqual(surface.property("themeName"), theme)
                self.assertFalse(self.win.grabWindow().isNull())
            self.choose_shape("pinwheel")
            self.item("settings").click()
            QTest.qWait(40)
            self.item("theme-seasalt").click()
            self.assertEqual(surface.property("shapeName"), "pinwheel")
            self.item("theme-"+theme).click()
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.qWait(40)
            self.assertEqual(self.controller.preset.document(), values)
            # A second window reads the stored choice. An unknown one falls back.
            for stored, shown in (("pinwheel", "pinwheel"), ("crane", "pocket"), ("round", "pocket")):
                saved = QSettings()
                saved.setValue("shape", stored)
                saved.sync()
                engine = QQmlApplicationEngine()
                engine.rootContext().setContextProperty("soundmap", self.controller)
                engine.load(str(Path(__file__).resolve().parents[1] / "src/sleight/qml/Main.qml"))
                other = engine.rootObjects()[0]
                self.assertEqual(other.findChild(QQuickItem, "soundmapSurface").property("shapeName"), shown)
                self.assertEqual(other.findChild(QQuickItem, "soundmapSurface").property("themeName"), theme)
                other.close()
                engine.deleteLater()
        finally:
            saved = QSettings()
            saved.setValue("shape", shape)
            saved.sync()
            self.choose_shape(shape)

    def test_folds_are_picked_where_they_are_painted(self):
        f, c = self.field, self.controller
        initial = self.item("soundmapSurface").property("shapeName")
        before = c.preset.document()

        def survey():
            """Return paper pixels and check each sampled point against its target."""
            QTest.mouseMove(self.win, QPoint(2, 2))
            QTest.qWait(50)
            image = self.win.grabWindow()
            scale = image.width()/self.win.width()
            def pixel(x, y):
                p = f.mapToScene(QPointF(x, y))
                return image.pixelColor(round(p.x()*scale), round(p.y()*scale))
            floor = pixel(f.width()/2+34, f.height()/2).lightness()
            self.assertGreater(floor, pixel(1, 1).lightness())
            paper = 0
            for row in range(1, 12):
                for column in range(1, 30):
                    x, y = f.width()*column/30, f.height()*row/12
                    QTest.mouseMove(self.win, f.mapToScene(QPointF(x, y)).toPoint())
                    target = f.property("contact")
                    if target in ("source", "focus"):
                        continue
                    lit = pixel(round(x), round(y)).lightness() > floor+6
                    paper += lit
                    self.assertTrue(target == "walls" or not lit, (x, y, target))
            # The sheet stays inside the field.
            for x, y in ((1, f.height()/2), (f.width()-2, f.height()/2), (f.width()/2, 1), (f.width()/2, f.height()-2)):
                self.assertLess(pixel(x, y).lightness(), floor)
            return paper

        try:
            for name in ("sleeve", "pocket", "pinwheel", "crossing"):
                self.choose_shape(name)
                for size, yaw, tilt in (((1060, 690), 0, 51), ((1060, 690), 58, 30),
                                        ((580, 590), -140, 90), ((810, 692), 0, 12)):
                    self.win.resize(*size)
                    f.setProperty("yaw", yaw)
                    f.setProperty("tilt", tilt)
                    self.assertGreater(survey(), 8, (name, size, yaw, tilt))
                self.win.resize(1060, 690)
                f.setProperty("yaw", 0)
                f.setProperty("tilt", 51)
                # Room draws the folds in. Breadth widens the sheet. Softness tints it.
                full = survey()
                c.setMap(.5, 0)
                self.assertLess(survey(), full)
                def left():
                    planes = f.property("planes")
                    planes = planes.toVariant() if hasattr(planes, "toVariant") else planes
                    return min(p[0] for plane in planes for p in plane["points"])
                edge = left()
                c.setMap(1, 1)
                self.assertLess(left(), edge-8)
                survey()
                c.setMap(.5, 1)
                # Find paper on the right, hold it, drag, roll and cancel.
                x = next(x for x in range(int(f.width())-4, int(f.width()/2), -4)
                         if self.hit(x, f.height()/2) == "walls")-12
                self.assertEqual(self.hit(x, f.height()/2), "walls")
                self.assertEqual(self.hit(f.width()/2, f.height()/2), "focus")
                self.assertEqual(self.hit(f.width()/2+60, f.height()/2+20), "orbit")
                self.drag(f, x, f.height()/2, 25, 24)
                self.assertGreater(c.breadth, .5)
                self.assertLess(c.room, 1)
                c.setMap(.5, 1)
                p = f.mapToScene(QPointF(x, f.height()/2)).toPoint()
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
                self.assertEqual(f.property("adjusting"), "walls")
                QTest.mouseMove(self.win, p+QPoint(30, 30), 5)
                self.assertNotEqual(c.preset.document(), before)
                QTest.keyClick(self.win, Qt.Key_Escape)
                QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p+QPoint(30, 30))
                self.assertEqual(c.preset.document(), before)
                f.forceActiveFocus()
                QTest.keyClick(self.win, Qt.Key_Left)
                self.assertAlmostEqual(c.breadth, .45)
                QTest.keyClick(self.win, Qt.Key_Right)
                self.assertEqual(self.item("listener").rotation(), 0)
                self.assertTrue(self.item("fieldPair").isVisible())
        finally:
            c.setMap(.5, 1)
            self.choose_shape(initial)

    def hit(self, x, y):
        QTest.mouseMove(self.win, QPoint(2, 2))
        QTest.mouseMove(self.win, self.field.mapToScene(QPointF(x, y)).toPoint())
        return self.field.property("contact")

    def test_single_ink_and_listener_survive_projection(self):
        f, c = self.field, self.controller
        self.win.resize(1060, 690)
        QTest.mouseMove(self.win, QPoint(5, 5))
        pair = self.item("fieldPair")

        def pixels():
            QTest.qWait(45)
            center = f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint()
            image = self.win.grabWindow()
            scale = image.width()/self.win.width()
            return lambda x, y: image.pixelColor(
                round((center.x()+x)*scale), round((center.y()+y)*scale))

        # On flat ground even the antialiased edges must blend *only* the
        # emission ink and ground. This catches a larger triangle behind it.
        for hovered in (False, True):
            if hovered:
                pos = QPointF(f.property("sx"), f.property("sy"))
                QTest.mouseMove(self.win, f.mapToScene(pos).toPoint())
            sample = pixels()
            ink = pair.property("sourceInk")
            self.assertEqual(sample(0, 0), ink)
            base = sample(-12, -12).getRgb()[:3]
            delta = [v-b for v, b in zip(ink.getRgb(), base)]
            for y in range(-12, 12):
                for x in range(-12, 12):
                    rgb = sample(x, y).getRgb()
                    coverage = (rgb[0]-base[0])/delta[0]
                    self.assertTrue(-.01 <= coverage <= 1.01)
                    for v, b, d in zip(rgb, base, delta):
                        self.assertAlmostEqual(v, b+coverage*d, delta=3)

        # At the default tilt these positions coincide exactly, even at
        # different audio Focus values. Neither glyph may disappear.
        c.setPlacement(1, -f.property("tilt"))
        for amount in (0, 1):
            c.setFocus(amount)
            sample = pixels()
            self.assertAlmostEqual(f.property("sy"), f.height()/2)
            amber = pair.property("sourceInk").rgb()
            self.assertEqual(sample(0, 0).rgb(), amber)
            # Both tips and the back of the crescent stay visible. Leave
            # ground between the solid source and the curve at coincidence.
            for cx, cy in ((-14, 8), (14, 8), (0, 12)):
                self.assertTrue(any(sample(cx+x, cy+y).lightness() > 200
                                    for x in range(-2, 3) for y in range(-2, 3)))
            ground = sample(-20, 0).rgb()
            for x, y in ((0, -13), (-10, 0), (10, 0), (0, 5)):
                self.assertEqual(sample(x, y).rgb(), ground)
            self.assertGreater(sum(sample(x, y).rgb() == amber
                                   for x in range(-10, 11) for y in range(-10, 11)), 15)

    def test_fold_light_and_height_foot_follow_the_camera(self):
        f, c = self.field, self.controller
        self.win.resize(1060, 690)
        c.setPlacement(1, 43)
        c.placeSource(45, 3)
        before = c.preset.document()
        foot = self.item("heightFoot")
        for name in ("pocket", "pinwheel", "sleeve", "crossing"):
            self.choose_shape(name)
            f.setProperty("yaw", 0)
            f.setProperty("tilt", 90)
            self.assertFalse(foot.isVisible())
            self.assertEqual(f.property("opening"), 0)
            f.setProperty("tilt", 45)
            self.assertTrue(foot.isVisible())
            angled = foot.height()
            self.assertGreater(f.property("opening"), 0)
            f.setProperty("tilt", 12)
            self.assertLess(foot.height(), angled)
            light = []
            for yaw in (0, 90, -137):
                f.setProperty("yaw", yaw)
                origin = foot.mapToItem(f, QPointF(foot.width()/2, foot.height()/2))
                self.assertAlmostEqual(origin.x(), f.property("sx"), places=3)
                self.assertAlmostEqual(origin.y(), f.property("floorY"), places=3)
                walls = [p for p in f.property("planes").toVariant() if p.get("upright")]
                self.assertTrue(walls)
                light.extend(wall["faceLight"] for wall in walls)
                self.assertEqual(c.preset.document(), before)
            self.assertGreater(max(light)-min(light), .5, name)

    def test_room_redistributes_the_same_flat_sheet(self):
        f, c = self.field, self.controller
        f.setProperty("tilt", 90)

        def area(face):
            pts = face["points"]
            return sum(b[0]*a[1]-a[0]*b[1] for a, b in zip(pts, pts[1:]+pts[:1]))/2

        for name in ("pocket", "pinwheel", "sleeve", "crossing"):
            self.choose_shape(name)
            total, floor = None, 0
            for room in (1, .85, .5, .25, .05, 0):
                c.setMap(.5, room)
                areas = [area(face) for face in f.property("paper").toVariant()]
                self.assertGreater(min(areas), 0, (name, room))
                self.assertGreater(areas[0], floor, (name, room))
                floor = areas[0]
                if total is None:
                    total = sum(areas)
                self.assertAlmostEqual(sum(areas), total, msg=(name, room))

    def test_paper_turns_on_shared_creases_without_stretching(self):
        f = self.field

        def paper(tilt):
            f.setProperty("tilt", tilt)
            return f.property("paper").toVariant()

        def edges(plane):
            pts = plane["points"]
            return [math.dist(a, b) for a, b in zip(pts, pts[1:]+pts[:1])]

        for name in ("pocket", "pinwheel", "sleeve", "crossing"):
            self.choose_shape(name)
            for yaw in (0, 90, -137):
                f.setProperty("yaw", yaw)
                flat = paper(90)
                self.assertTrue(all(p[2] == 0 for face in flat for p in face["points"]))
                partial = paper(45)
                opened = paper(12)
                # The visible closing edge of every flap is a full edge
                # of its parent, including the smaller turned tips.
                for pose in (flat, partial, opened):
                    self.assertEqual(len(pose), len(flat))
                    boundaries = set()
                    for face, base in zip(pose, flat):
                        pts = [tuple(p) for p in face["points"]]
                        self.assertEqual(face["ink"], base["ink"])
                        self.assertEqual(len(pts), len(base["points"]))
                        if face["ink"] != "floor":
                            self.assertIn((pts[0], pts[-1]), boundaries, name)
                        boundaries.update(zip(pts, pts[1:]+pts[:1]))
                        for before, after in zip(edges(base), edges(face)):
                            self.assertAlmostEqual(before, after)
                fixed = {tuple(p) for face in opened if not face.get("upright") for p in face["points"]}
                moving = set()
                for a, b in zip(partial, opened):
                    for first, last in zip(a["points"], b["points"]):
                        if last[2] == 0:
                            self.assertEqual(first, last)
                        else:
                            moving.add(tuple(last))
                            self.assertGreater(last[2], first[2])
                self.assertTrue(moving)
                seams = {tuple(p) for face in opened if face.get("upright") for p in face["points"] if not p[2]}
                self.assertGreaterEqual(len(seams), 2)
                self.assertLessEqual(seams, fixed)
                self.assertEqual(partial, paper(45))
                self.assertEqual(flat, paper(90))

    def test_listener_points_to_projected_front_without_turning_sound(self):
        f = self.field
        before = self.controller.preset.document()
        listener = self.item("listener")
        for tilt in (12, 51, 90):
            for yaw in (-140, -45, 0, 72):
                f.setProperty("tilt", tilt)
                f.setProperty("yaw", yaw)
                angle = math.radians(yaw)
                projected = math.atan2(f.property("radiusX") * math.sin(angle),
                                       f.property("radiusY") * math.cos(angle))
                self.assertAlmostEqual(listener.rotation(), math.degrees(projected))
        self.assertEqual(before, self.controller.preset.document())

    def test_hold_wall_roll_fine_reverse_limits_cancel_and_free_wheel(self):
        from PySide6.QtGui import QWheelEvent
        self.win.resize(1060, 690)
        QTest.qWait(40)
        f, c = self.field, self.controller
        pt = f.mapToScene(QPointF(f.width()*.88, f.height()/2))
        before = c.preset.document()
        for button, step in ((Qt.LeftButton, .05), (Qt.RightButton, .01)):
            def wheel(delta):
                QGuiApplication.sendEvent(self.win, QWheelEvent(
                    pt, pt, QPoint(), QPoint(0, delta), button, Qt.NoModifier, Qt.ScrollUpdate, False))
            QTest.mousePress(self.win, button, Qt.NoModifier, pt.toPoint())
            self.assertEqual(f.property("adjusting"), "walls")
            wheel(60)
            self.assertEqual(c.softness, 0)
            wheel(60)
            self.assertAlmostEqual(c.softness, step)
            QTest.mouseMove(self.win, pt.toPoint()+QPoint(22, -9))
            self.assertEqual(c.breadth, .5)
            wheel(-120)
            self.assertEqual(c.softness, 0)
            wheel(-120)
            self.assertEqual(c.softness, 0)
            wheel(12000)
            self.assertEqual(c.softness, 1)
            wheel(-120)
            self.assertAlmostEqual(c.softness, 1-step)
            self.assertEqual(c.placement[1], 0)
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.mouseRelease(self.win, button, Qt.NoModifier, pt.toPoint())
            self.assertEqual(c.preset.document(), before)
        # One rule: a free roll over a wall now softens it and leaves height alone.
        QGuiApplication.sendEvent(self.win, QWheelEvent(
            pt, pt, QPoint(), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False))
        self.assertAlmostEqual(c.softness, .05)
        self.assertEqual(c.placement[1], 0)
        entry = self.item("wall softnessEntry")
        entry.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_4)
        QTest.keyClick(self.win, Qt.Key_7)
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertEqual(c.softness, .47)
        c.useBinaural(False)
        self.assertTrue(entry.isVisible())

    def test_button_amplification_across_menus_and_motion_settings(self):
        self.win.resize(1060, 690)
        self.win.setProperty("reduced", False)
        before = self.controller.preset.document()
        QTest.qWait(40)

        def hover(item):
            center = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            QTest.mouseMove(self.win, center)

        button = self.item("presets")
        geometry = button.mapToScene(QPointF()), button.width(), button.height()
        hover(button)
        QTest.qWait(90)
        self.assertTrue(0 < button.property("emphasis") < 1)
        QTest.qWait(200)
        self.assertEqual(button.property("emphasis"), 1)
        self.assertEqual((button.mapToScene(QPointF()), button.width(), button.height()), geometry)
        self.assertEqual(self.item("transport").property("emphasis"), 0)
        button.click()
        QTest.qWait(30)
        first = self.win.activeFocusItem()
        second = first.nextItemInFocusChain(True)
        hover(second)
        QTest.qWait(260)
        self.assertEqual(first.property("emphasis"), 0)
        self.assertEqual(second.property("emphasis"), 1)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.win.setProperty("reduced", True)
        setup = self.item("settings")
        hover(setup)
        QTest.qWait(20)
        self.assertEqual(setup.property("emphasis"), 1)
        setup.click()
        QTest.qWait(40)
        self.assertEqual(self.item("settingsMark").rotation(), 0)
        theme = self.item("theme-blue corn")
        hover(theme)
        QTest.qWait(20)
        self.assertEqual(theme.property("emphasis"), 1)
        self.assertEqual(self.controller.preset.document(), before)

    def test_source_menu_offers_live_only_when_available(self):
        button = self.item("sourceButton")
        c = self.controller
        with patch.object(c, "start_live") as start:
            for available in (False, True):
                c.pipewire = available
                c.changed.emit()
                button.forceActiveFocus()
                QTest.keyClick(self.win, Qt.Key_Space)
                QTest.qWait(25)
                self.assertEqual(self.win.activeFocusItem().property("text"), "open a song")
                QTest.keyClick(self.win, Qt.Key_Down)
                # Without player routing the same place leads to the capture device in setup.
                self.assertEqual(self.win.activeFocusItem().property("text"),
                                 "live" if available else "live input")
                if not available:
                    QTest.keyClick(self.win, Qt.Key_Return)
                    QTest.qWait(40)
                    device = self.item("chooseInput")
                    self.assertTrue(device.hasActiveFocus())
                    # The chooser is inside the visible part of the scrolling sheet.
                    view = device.parentItem()
                    while view.metaObject().className().find("Flickable") < 0:
                        view = view.parentItem()
                    top = device.mapToItem(view, QPointF(0, 0)).y()
                    self.assertGreaterEqual(top, 0)
                    self.assertLessEqual(top+device.height(), view.height())
                    QTest.keyClick(self.win, Qt.Key_Escape)
                    QTest.qWait(40)
                    button.forceActiveFocus()
                else:
                    QTest.keyClick(self.win, Qt.Key_Escape)
                self.assertTrue(button.hasActiveFocus())
                start.assert_not_called()
            QTest.keyClick(self.win, Qt.Key_Space)
            QTest.qWait(25)
            QTest.keyClick(self.win, Qt.Key_Down)
            self.assertEqual(self.win.activeFocusItem().property("text"), "live")
            QTest.keyClick(self.win, Qt.Key_Return)
            start.assert_called_once_with()

    def test_mac_system_sound_offers_live_and_reports_what_it_saw(self):
        c = self.controller
        c.pipewire = False
        c.system = "sleight.mac_tap"
        c.changed.emit()
        button = self.item("sourceButton")
        button.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Space)
        QTest.qWait(25)
        QTest.keyClick(self.win, Qt.Key_Down)
        # The same live as PipeWire, with no player name to type.
        self.assertEqual(self.win.activeFocusItem().property("text"), "live")
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.open_setup()
        QTest.qWait(40)
        self.assertFalse(self.item("playerRow").isVisible())
        self.assertFalse(self.item("setupReport").isVisible())
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(40)
        # A file error from before live stays out of the live report.
        c.report("Things half done", "I stopped playback.", "The render failed.", "play again", "sleight-render-failed")
        c.dismiss()
        # The app starts the tap worker when no device was chosen.
        with patch("sleight.controller.QProcess") as process:
            c.live()
            self.assertIn("last problem: none", c.liveReport)
            job = process.return_value
            self.assertEqual(job.setArguments.call_args.args[0][:2], ["-m", "sleight.mac_tap"])
            self.assertEqual(c.status, "connecting to system sound")
        c.live_temp.cleanup()
        c.live_temp = MagicMock()

        def worker(*lines):
            fake = MagicMock()
            pending = [line.encode() for line in lines]
            fake.canReadLine.side_effect = lambda: bool(pending)
            fake.readLine.side_effect = lambda: pending.pop(0)
            c.live_job = fake
            c.live_ready()
            QTest.qWait(30)

        facts = mac_tap.Facts().values
        facts.update({"output": mac_tap.device_kind("Sam AirPods Pro"), "output rate": 48000})
        # A notice the worker raises while live and later stops seeing goes away.
        notice = mac_tap.Problem("sleight-live-mac-example", "Things left as they were", "Live runs.", "A notice.")
        worker("ready", "waiting", "report " + json.dumps(dict(facts, problem=notice.document())))
        self.assertTrue(c.problem.endswith("sleight-live-mac-example"))
        self.assertTrue(self.win.findChild(QObject, "problemSheet").property("visible"))
        # Its remedy is outside sleight, so the sheet offers no button for it.
        self.assertFalse(self.item("remedy").isVisible())
        # The sheet shows what copy report will copy, then copies exactly that.
        shown = self.item("problemReportText")
        self.assertTrue(shown.isVisible())
        self.assertEqual(shown.property("text"), c.liveReport)
        self.item("problemReport").click()
        copied = QGuiApplication.clipboard().text()
        self.assertEqual(copied, c.liveReport)
        for line in ("backend: sleight.mac_tap", "output: AirPods", "output rate: 48000",
                     "sound heard: no", "last problem: sleight-live-mac-example"):
            self.assertIn(line, copied)
        self.assertNotIn("Sam", copied)
        heard = dict(facts, **{"sound heard": True, "dropouts": 2})
        worker("attached", "heartbeat", "report " + json.dumps(heard))
        self.assertEqual(c.problem, "")
        self.assertFalse(self.win.findChild(QObject, "problemSheet").property("visible"))
        self.assertIn("dropouts: 2", c.liveReport)
        self.open_setup()
        QTest.qWait(40)
        self.assertTrue(self.item("setupReport").isVisible())
        self.assertEqual(self.item("setupReportText").property("text"), c.liveReport)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(40)
        # Silence ends live with the permission sheet, whose remedy starts live again.
        problem = mac_tap.withheld()
        problem.final = True
        worker("report " + json.dumps(dict(heard, problem=problem.document())))
        c.live_finished(1, None)
        self.assertTrue(c.problem.endswith("sleight-live-mac-permission"))
        self.assertIn("last problem: sleight-live-mac-permission", c.liveReport)
        self.assertTrue(self.item("problemReport").isVisible())
        remedy = self.item("remedy")
        self.assertEqual(remedy.property("text"), "live")
        with patch.object(c, "live") as again:
            remedy.click()
            again.assert_called_once_with()

    def test_a_system_sound_worker_that_will_not_stop_or_answer_is_ended(self):
        c = self.controller
        c.pipewire = False
        c.system = "sleight.mac_tap"
        for why, code in (("stop", "sleight-live-stop-forced"), ("hung", "sleight-live-unresponsive")):
            with self.subTest(why), patch("sleight.controller.QProcess"):
                c.live()
            job = c.live_job
            if why == "stop":
                c.stop_live()
                self.assertTrue(c.stop_deadline.isActive())
                self.assertEqual(c.stop_deadline.interval(), 3000)
                c.stop_deadline.timeout.emit()
            else:
                c.live_heartbeat = 0.0
                c.check_heartbeat()
            job.kill.assert_called_once_with()
            c.live_finished(-1, None)
            self.assertTrue(c.problem.endswith(code))
            self.assertFalse(c.stop_deadline.isActive())
            c.dismiss()
        # PipeWire restores routes on its way out and keeps its own pace.
        c.pipewire, c.system = True, ""
        with patch("sleight.controller.QProcess"):
            c.live()
        c.stop_live()
        self.assertFalse(c.stop_deadline.isActive())
        c.live_finished(0, None)

    def test_a_fault_or_an_unclosed_run_offers_the_report(self):
        import sys
        import threading
        from sleight import CONTACT
        from sleight.app import UNCLOSED, UNEXPECTED, show_faults
        c = self.controller
        c.log_excerpt = ["2026-12-14 10:00:00 ERROR app sleight.app", "  = ValueError at sleight/app.py:1 in f"]
        hooks = sys.excepthook, threading.excepthook
        self.addCleanup(lambda: (setattr(sys, "excepthook", hooks[0]), setattr(threading, "excepthook", hooks[1])))
        show_faults(c)
        with patch.object(c, "refresh_log"), patch("sys.stderr"):
            # What Qt hands Python for an exception in a slot.
            try:
                raise ValueError("Night Signals.flac")
            except ValueError:
                sys.excepthook(*sys.exc_info())
        QTest.qWait(40)
        self.assertTrue(c.problem.endswith(UNEXPECTED))
        self.assertIn(f"Copy the report for {CONTACT}.", c.problem)
        self.assertTrue(self.item("problemReport").isVisible())
        shown = self.item("problemReportText").property("text")
        self.assertEqual(shown, c.liveReport)
        self.item("problemReport").click()
        self.assertEqual(QGuiApplication.clipboard().text(), shown)
        for line in ("sleight report", "last problem: sleight-unexpected-error", "recent log:",
                     "  = ValueError at sleight/app.py:1 in f"):
            self.assertIn(line, shown)
        self.assertNotIn("Night Signals", shown)
        # A fault in another thread reaches the sheet on this one.
        c.dismiss()
        with patch.object(c, "refresh_log"), patch("sys.stderr"):
            thread = threading.Thread(target=lambda: 1 / 0)
            thread.start()
            thread.join()
            QTest.qWait(40)
        self.assertTrue(c.problem.endswith(UNEXPECTED))
        c.dismiss()
        # A notice already up at the start (volumes set back) comes first; this one follows it.
        with patch.object(c, "refresh_log"):
            c.report("Things half done", "Volumes.", "Set back.", "", "sleight-live-windows-recovered")
            c.last_run_unclosed("2026-12-14 09:00:00")
            self.assertTrue(c.problem.endswith("sleight-live-windows-recovered"))
            c.dismiss()
        QTest.qWait(40)
        self.assertTrue(c.problem.endswith(UNCLOSED))
        self.assertEqual(c.report_since, "2026-12-14 09:00:00")
        self.assertTrue(self.item("problemReport").isVisible())
        self.assertFalse(self.item("remedy").isVisible())
        # A file problem offers no report.
        c.report("Things half done", "I stopped playback.", "The render failed.", "play again", "sleight-render-failed")
        QTest.qWait(40)
        self.assertFalse(c.reportOffered)
        self.assertFalse(self.item("problemReport").isVisible())

    def test_the_report_reads_the_log_off_the_interface_thread(self):
        import threading
        from sleight import logbook
        with tempfile.TemporaryDirectory(prefix="sleight-log-test.") as place:
            setup = logbook.start("sleight.app", place, hooks=False)
            try:
                logbook.event("live worker ended", code=3)
                c = self.controller
                c.offer_report = True
                readers = []
                original = threading.Thread

                def thread(*args, **kwargs):
                    readers.append(kwargs.get("name"))
                    return original(*args, **kwargs)
                with patch("sleight.controller.threading.Thread", side_effect=thread):
                    c.refreshReport()
                for _ in range(100):
                    if c.log_excerpt:
                        break
                    QTest.qWait(10)
                self.assertEqual(readers[0], "sleight-report-log")
                self.assertTrue(c.log_excerpt[-1].endswith("INFO app live worker ended code=3"))
                self.assertIn("recent log:", c.liveReport)
            finally:
                setup.stop()

    def test_windows_live_input_remedy_and_a_problem_found_at_start(self):
        from sleight.windows_tap import problem
        c = self.controller
        c.live_backend = "sleight.windows_tap"
        found = problem("sleight-live-windows-level-full", app="spotify", ratio=-2.0).document()
        c.report(found["heading"], found["state"], found["cause"], found["action"], found["code"])
        QTest.qWait(40)
        self.assertTrue(self.win.findChild(QObject, "problemSheet").property("visible"))
        self.assertTrue(self.item("problemReport").isVisible())
        self.item("remedy").click()
        QTest.qWait(60)
        # The remedy lands on the capture device in setup.
        self.assertTrue(self.item("chooseInput").hasActiveFocus())
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(40)
        # A restore notice from before the window existed still shows when it opens.
        found = problem("sleight-live-windows-recovered", restored=["spotify"]).document()
        c.report(found["heading"], found["state"], found["cause"], found["action"], found["code"])
        self.win.close()
        self.engine.deleteLater()
        self.engine = QQmlApplicationEngine()
        self.engine.rootContext().setContextProperty("soundmap", c)
        self.engine.load(str(Path(__file__).resolve().parents[1] / "src/sleight/qml/Main.qml"))
        self.win = self.engine.rootObjects()[0]
        QTest.qWait(80)
        self.assertTrue(self.win.findChild(QObject, "problemSheet").property("visible"))

    def test_source_menu_always_has_a_name_and_keeps_it_still(self):
        label = self.item("sourceLabel")
        self.assertEqual(label.property("text"), "source")
        self.controller.source = "/song/six seconds.wav"
        self.controller.changed.emit()
        for width in (540, 1240):
            self.win.resize(width, 640)
            QTest.qWait(50)
            self.assertEqual(label.property("text"), "six seconds.wav")
            baseline = label.mapToScene(QPointF(0, label.baselineOffset()))
            self.item("sourceButton").click()
            QTest.qWait(40)
            self.assertEqual(label.mapToScene(QPointF(0, label.baselineOffset())), baseline)
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.qWait(40)

    def test_searchlight_follows_slider_focus_and_returns_to_the_header(self):
        button = self.item("controlsButton")
        lamp = self.item("searchlight")
        self.controller.useClassic(False)
        before = self.controller.preset.document()

        def location():
            return QPointF(lamp.property("targetX")+3, lamp.property("targetY")+3)

        def target(row):
            return row.mapToScene(QPointF(row.property("thumbX"), row.property("thumbY")))

        def point(row):
            QTest.mouseMove(self.win, row.mapToScene(QPointF(10, 8)).toPoint())

        top, bottom = self.item("azimuthRow"), self.item("width orderRow")
        for width, height in ((896, 716), (540, 480), (540, 850)):
            self.win.resize(width, height)
            QTest.mouseMove(self.win, QPoint(1, 1))
            QTest.qWait(70)
            home = location()
            self.assertEqual(lamp.property("deployed"), 1)
            self.assertFalse(self.item("sliderCue").isVisible())
            self.assertGreater(home.x(), width*.6)
            anchor = QPointF(lamp.property("sourceX"), lamp.property("sourceY"))
            self.assertEqual(home-anchor, QPointF(19, 19))
            # The complete resting mark fits the button, including the wing tips.
            self.assertTrue(button.contains(button.mapFromScene(anchor-QPointF(6.24, 6.24))))
            self.assertTrue(button.contains(button.mapFromScene(home+QPointF(3, 3))))
            for row in (top, bottom, top):
                point(row)
                QTest.qWait(25)
                self.assertLess((location()-target(row)).manhattanLength(), 1.1)
                self.assertEqual(row.property("emphasis"), 1)
                self.assertEqual(anchor, QPointF(lamp.property("sourceX"), lamp.property("sourceY")))
                self.assertTrue(self.item("sliderCue").isVisible())
                self.assertEqual(self.item("sliderCue").rotation(), 0)
                cue = self.item("sliderCue")
                self.assertAlmostEqual((cue.property("tip")-cue.property("notch"))*cue.property("rise"), 72)
                self.assertGreaterEqual(cue.x()+cue.property("back"), 0)
                ray = self.item("sliderCue").mapToItem(row, QPointF())
                self.assertLess(ray.x(), 0)
                self.assertAlmostEqual(ray.y(), self.item(row.property("label")+"Name").height()/2, delta=2)
                self.assertGreaterEqual(self.item("sliderCue").x(), 5)
            self.win.setProperty("reduced", False)
            for row in (bottom, top):
                point(row)
                QTest.qWait(60)
                self.assertTrue(target(top).y() < location().y() < target(bottom).y())
                dx = lamp.property("targetX") - lamp.property("sourceX")
                dy = lamp.property("targetY") - lamp.property("sourceY")
                self.assertAlmostEqual(lamp.property("angle"), math.atan2(dy, dx) - math.pi/4)
            self.win.setProperty("reduced", True)
            self.item("distanceEntry").forceActiveFocus(Qt.TabFocusReason)
            QTest.qWait(15)
            self.assertLess((location()-target(self.item("distanceRow"))).manhattanLength(), 1.1)
            button.forceActiveFocus()
            QTest.keyClick(self.win, Qt.Key_Space)
            self.assertEqual(location(), home)
            self.assertEqual(lamp.property("deployed"), 0)
            QTest.keyClick(self.win, Qt.Key_Space)
            QTest.qWait(20)
            self.assertTrue(self.item("sliderBank").isVisible())
            self.field.forceActiveFocus()
        self.assertEqual(before, self.controller.preset.document())

    def test_one_square_is_the_thumb_and_keeps_up_with_the_hand(self):
        self.win.resize(1060, 750)
        self.win.setProperty("reduced", False)
        QTest.qWait(80)
        lamp = self.item("searchlight")
        for name in ("room", "distance", "low bypass"):
            slider = self.item(name+"Slider")
            travel = slider.width()-6
            position = slider.property("position")
            track = slider.mapToScene(QPointF(3, 5)).toPoint()
            start = track+QPoint(round(position*travel), 0)
            self.assertIsNone(slider.property("background"))
            QTest.mouseMove(self.win, start)
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
            for fraction in (.25, .85, .4):
                point = track+QPoint(round(travel*fraction), 0)
                QTest.mouseMove(self.win, point)
                self.assertAlmostEqual(lamp.property("targetX")+3, point.x(), delta=2)
                self.assertGreater(lamp.property("targetY"), start.y())
                self.assertAlmostEqual(lamp.property("focusX"), lamp.property("goal").x())
            QTest.qWait(200)
            self.assertEqual(lamp.property("pressure"), 1)
            QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, point)
            self.assertFalse(self.controller.gesturing)

    def assert_preset_bearing(self, cue, pair):
        target = pair.mapToScene(QPointF(pair.property("targetX"), pair.property("targetY")))
        origin = cue.mapToScene(QPointF())
        angle = math.degrees(math.atan2(origin.y()-target.y(), origin.x()-target.x()))
        self.assertAlmostEqual(cue.rotation(), angle*self.win.property("presetDepth"), delta=.01)

    def test_presets_open_above_button_and_turn_the_chevron(self):
        before = self.controller.preset.document()
        bank, button = self.item("sliderBank"), self.item("presets")
        lamp = self.item("searchlight")
        for size in ((1060, 740), (540, 480), (540, 850), (1120, 480)):
            self.win.resize(*size)
            QTest.qWait(60)
            top = button.mapToScene(QPointF()).y()
            self.assertGreaterEqual(top, bank.mapToScene(QPointF(0, bank.height())).y())
            point = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
            QTest.mouseMove(self.win, point)
            QTest.qWait(30)
            anchor = QPointF(lamp.property("sourceX"), lamp.property("sourceY"))
            self.assertLess(self.item("sliderCue").x(), lamp.property("focusX"))
            self.assertAlmostEqual(self.item("sliderCue").y(), point.y(), delta=1)
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(40)
            pair = self.item("presetPair")
            cue = self.item("sliderCue")
            self.assertAlmostEqual(cue.property("notch"), cue.property("back"))
            self.assertAlmostEqual((cue.property("tip")-cue.property("notch"))*cue.property("rise"), 108)
            self.assertLessEqual(pair.mapToScene(QPointF(0, pair.height())).y(), top)
            self.assertGreaterEqual(pair.mapToScene(QPointF()).y(), 0)
            for name in ("pin-1", "effect-"+self.controller.effectPresets[1], "recall-2"):
                item = self.item(name)
                QTest.mouseMove(self.win, item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint())
                QTest.qWait(20)
                self.assertTrue(item.hasActiveFocus(), (name, size))
                self.assertEqual(anchor, QPointF(lamp.property("sourceX"), lamp.property("sourceY")))
                self.assertAlmostEqual(cue.y(), point.y(), delta=1)
                self.assertAlmostEqual(cue.x(), button.mapToScene(QPointF()).x()-12)
                self.assertAlmostEqual(pair.property("focusY"), item.mapToItem(pair, QPointF(0, item.height()/2)).y(), delta=1)
                self.assert_preset_bearing(cue, pair)
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point)
            QTest.qWait(40)
            self.assertTrue(button.hasActiveFocus())
            self.assertEqual(self.win.property("presetDepth"), 0)
        self.assertEqual(before, self.controller.preset.document())

    def test_preset_return_starts_at_the_moving_square(self):
        self.win.setProperty("reduced", False)
        button = self.item("presets")
        button.click()
        QTest.qWait(250)
        pair, cue = self.item("presetPair"), self.item("sliderCue")
        self.item("effect-more room").forceActiveFocus()
        QTest.qWait(45)
        interrupted = pair.property("position")
        self.assertNotEqual(interrupted, pair.property("goal"))
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(35)
        self.assertTrue(0 < self.win.property("presetDepth") < 1)
        self.assertEqual(pair.property("position"), interrupted)
        self.assert_preset_bearing(cue, pair)
        button.click()
        QTest.qWait(240)
        self.assertEqual(self.win.property("presetDepth"), 1)
        self.assertEqual(pair.property("position"), pair.property("goal"))
        self.assert_preset_bearing(cue, pair)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(240)
        self.assertTrue(button.hasActiveFocus())
        self.assertEqual(cue.rotation(), 0)

    def test_preset_aim_reverses_and_dismisses_without_acting(self):
        c = self.controller
        button = self.item("presets")
        before = c.preset.document()
        self.win.setProperty("reduced", False)
        button.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Space)
        QTest.qWait(30)
        aim = self.item("presetPair")

        source = self.item("searchlight")
        cue = self.item("sliderCue")
        anchor = QPointF(source.property("sourceX"), source.property("sourceY"))

        def check_bearing():
            self.assertEqual(anchor, QPointF(source.property("sourceX"), source.property("sourceY")))
            self.assert_preset_bearing(cue, aim)

        with patch.object(c.settings, "setValue") as write, patch.object(c.settings, "value") as read:
            for key in (Qt.Key_Down, Qt.Key_Down, Qt.Key_Up):
                QTest.keyClick(self.win, key)
                QTest.qWait(35)
                check_bearing()
            self.assertEqual(self.win.activeFocusItem().objectName(), "pin-2")
            self.win.setProperty("reduced", True)
            QTest.keyClick(self.win, Qt.Key_Down)
            self.assertEqual(aim.property("focusY"), aim.property("destination"))
            check_bearing()
            QTest.keyClick(self.win, Qt.Key_Escape)
            self.assertTrue(button.hasActiveFocus())
            self.assertEqual(self.win.property("presetDepth"), 0)
            self.assertEqual(before, c.preset.document())
            write.assert_not_called()
            read.assert_not_called()

    def test_view_menu_names_the_pose_and_only_offers_other_views(self):
        button, f = self.item("view"), self.field
        before = self.controller.preset.document()
        for width, height in ((540, 480), (884, 680), (540, 850)):
            self.win.resize(width, height)
            QTest.qWait(40)
            self.assertEqual(button.property("text"), "top")
            button.forceActiveFocus(Qt.TabFocusReason)
            QTest.keyClick(self.win, Qt.Key_Space)
            QTest.qWait(25)
            self.assertTrue(self.item("view-angled").hasActiveFocus())
            self.assertFalse(self.item("view-top").isVisible())
            QTest.keyClick(self.win, Qt.Key_Up)
            self.assertTrue(self.item("view-side").hasActiveFocus())
            QTest.keyClick(self.win, Qt.Key_Escape)
            self.assertTrue(button.hasActiveFocus())
            self.assertEqual(button.property("text"), "top")
            for name, tilt, yaw in (("front", 12, 0), ("side", 12, 90), ("angled", 45, 0), ("top", 90, 0)):
                button.click()
                QTest.qWait(25)
                option = self.item("view-"+name)
                self.assertTrue(option.isVisible())
                option.forceActiveFocus(Qt.TabFocusReason)
                QTest.keyClick(self.win, Qt.Key_Return)
                self.assertEqual(button.property("text"), name)
                self.assertEqual((f.property("tilt"), f.property("yaw")), (tilt, yaw))
        self.assertEqual(before, self.controller.preset.document())

    def test_fast_middle_clicks_and_v_share_the_requested_view(self):
        f, button = self.field, self.item("view")
        before = self.controller.preset.document()
        point = f.mapToScene(QPointF(f.width()/2, f.height()/2)).toPoint()
        for reduced in (False, True):
            self.win.setProperty("reduced", reduced)
            for label in ("angled", "front", "side"):
                QTest.mouseClick(self.win, Qt.MiddleButton, Qt.NoModifier, point)
                QTest.qWait(42)
                self.assertEqual(button.property("text"), label)
            QTest.qWait(280)
            self.assertEqual((f.property("tilt"), f.property("yaw")), (12, 90))
            QTest.keyClick(self.win, Qt.Key_V)
            self.assertEqual(button.property("text"), "top")
            QTest.qWait(45)
            QTest.mouseClick(self.win, Qt.MiddleButton, Qt.NoModifier, point)
            self.assertEqual(button.property("text"), "angled")
            self.win.setProperty("reduced", True)
            self.assertEqual((f.property("tilt"), f.property("yaw")), (45, 0))
            self.drag(f, f.width()/2, f.height()/2, 55, 18, Qt.MiddleButton)
            self.assertEqual(button.property("text"), "free")
            QTest.keyClick(self.win, Qt.Key_V)
            self.assertEqual((f.property("tilt"), f.property("yaw")), (90, 0))
        self.assertEqual(before, self.controller.preset.document())
        QTest.keyClick(self.win, Qt.Key_V)
        self.controller.useBinaural(False)
        self.assertFalse(button.isVisible())
        self.assertEqual(f.property("tilt"), 76)
        self.controller.useBinaural(True)
        self.assertEqual(button.property("text"), "top")

    def test_camera_source_and_numeric_entry(self):
        f = self.field
        before = self.controller.preset.document()
        self.drag(f, *self.spot("orbit"), 36, -18)
        self.assertNotEqual(f.property("yaw"), 0)
        QTest.keyClick(self.win, Qt.Key_V)
        self.assertEqual(f.property("tilt"), 90)
        self.assertEqual(before, self.controller.preset.document())
        self.drag(f, f.property("sx"), f.property("sy"), 75, -20)
        self.assertGreater(self.controller.placement[0], 0)
        self.assertGreater(self.controller.placement[2], 1.2)
        entry = self.item("azimuthEntry")
        self.assertEqual(float(entry.property("text")), round(self.controller.placement[0]))
        entry.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(self.win, Qt.Key_4)
        QTest.keyClick(self.win, Qt.Key_5)
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertEqual(self.controller.placement[0], 45)
        self.assertGreater(f.property("sx"), f.width()/2)
        QTest.keyClick(self.win, Qt.Key_Up)
        self.assertEqual(self.controller.placement[0], 46)

    def test_searchlight_reclaims_the_stage_and_restores_source_position(self):
        c, f = self.controller, self.field
        c.useClassic(False)
        c.source = "/song/" + "a very long song name " * 10 + ".wav"
        c.changed.emit()
        before = c.preset.document()
        toggle = self.item("controlsButton")
        self.assertEqual(toggle.property("text"), "")
        self.assertEqual(self.item("sliderBank").parentItem(), self.item("presets").parentItem())
        self.assertEqual(self.item("guideButton").property("text"), "")
        for width, height in ((540, 480), (580, 549), (720, 590), (820, 540),
                              (960, 480), (1080, 480), (1240, 820)):
            self.win.resize(width, height)
            QTest.qWait(45)
            self.assertEqual((self.win.width(), self.win.height()), (width, height))
            self.assertGreaterEqual(f.height(), 205)
            for name in ("sourceButton", "view", "controlsButton", "guideButton", "presets",
                         "settings", "soundField", "distanceEntry", "wall softnessSlider",
                         "width orderEntry", "transport", "loopEntry"):
                item = self.item(name)
                self.assertTrue(item.isVisible(), name)
                corner = item.mapToScene(QPointF(item.width(), item.height()))
                self.assertLessEqual(corner.x(), width, (width, name))
                self.assertLessEqual(corner.y(), height, (height, name))
            self.assertEqual(f.width(), f.height())
            self.assertGreater(f.width(), 300)
            self.assertAlmostEqual(f.property("radiusX")/f.property("radiusY"), 1, delta=.05)
            bank = self.item("sliderBank")
            corner = f.mapToScene(QPointF(f.width(), f.height()))
            start = bank.mapToScene(QPointF())
            self.assertTrue(corner.x() <= start.x() or start.y()+bank.height() <= f.mapToScene(QPointF()).y())

            def geometry():
                return f.width(), f.height(), f.mapToScene(QPointF(f.property("sx"), f.property("sy")))
            original = geometry()
            toggle.click()
            QTest.qWait(40)
            self.assertFalse(self.item("width orderSlider").isVisible())
            self.assertFalse(self.item("presets").isVisible())
            self.assertFalse(self.item("presets").isEnabled())
            stage = f.parentItem()
            self.assertEqual(f.height(), math.floor(min(stage.width(), stage.height())))
            self.assertLessEqual(f.width(), stage.width())
            self.assertGreaterEqual(f.width(), f.height())
            self.assertAlmostEqual(f.x()+f.width()/2, stage.width()/2, delta=.5)
            self.assertAlmostEqual(f.y()+f.height()/2, stage.height()/2, delta=.5)
            self.assertGreaterEqual(f.width(), original[0])
            self.assertTrue(self.item("transport").isVisible())
            source = f.mapToScene(QPointF(f.property("sx"), f.property("sy")))
            QTest.mouseMove(self.win, source.toPoint())
            QTest.qWait(20)
            self.assertTrue(self.item("widthGrip0").isVisible())
            toggle.click()
            QTest.qWait(40)
            self.assertTrue(self.item("presets").isVisible())
            self.assertEqual(geometry(), original)
            self.assertEqual(before, c.preset.document())

    def test_hidden_sliders_enlarge_painted_folds_and_keep_the_source_on_its_orbit(self):
        f, c = self.field, self.controller
        c.preset = Preset.comparison(2)
        c.changed.emit()
        self.win.resize(1280, 720)
        toggle = self.item("controlsButton")
        before = c.preset.document()

        def bounds():
            points = [p for plane in f.property("planes").toVariant() for p in plane["points"]]
            self.assertTrue(all(0 <= x <= f.width() and 0 <= y <= f.height() for x, y in points))
            return min(x for x, y in points), max(x for x, y in points)

        for shape in ("pocket", "sleeve", "pinwheel", "crossing"):
            self.choose_shape(shape)
            for yaw, tilt in ((90, 12), (-137, 32), (0, 90)):
                f.setProperty("camera", QPointF(yaw, tilt))
                QTest.qWait(25)
                left, right = bounds()
                toggle.click()
                QTest.qWait(25)
                a, b = bounds()
                self.assertGreater(b-a, 1.3*(right-left))
                self.assertEqual(self.hit(f.property("sx"), f.property("sy")), "source")
                toggle.click()
                QTest.qWait(25)
                self.assertEqual(bounds(), (left, right))
                self.assertEqual(c.preset.document(), before)

        toggle.click()
        QTest.qWait(30)
        x, y = f.property("sx"), f.property("sy")
        rx = f.property("radiusX") * f.property("zoom") * f.property("reach")
        ry = f.height()/2-y
        self.drag(f, x, y, round(rx/2), round(ry*(1-math.cos(math.pi/6))))
        self.assertAlmostEqual(c.placement[0], 30, delta=1)

    def test_short_live_window_leaves_the_map_clear_of_the_rows(self):
        c = self.controller
        c.useClassic(False)
        c.live_device = None
        c.live_job = MagicMock()
        c.changed.emit()
        self.win.resize(540, 480)
        QTest.qWait(60)
        f = self.field
        bank = self.item("sliderBank")
        original_width = f.width()
        first = bank.mapToScene(QPointF())
        self.assertGreaterEqual(f.width(), 190)
        self.assertLessEqual(first.y()+bank.height(), f.mapToScene(QPointF()).y())
        self.assertLessEqual(first.y()+bank.height(), self.item("mono").mapToScene(QPointF()).y())
        self.item("controlsButton").click()
        QTest.qWait(30)
        self.assertGreater(f.width(), original_width)
        c.live_job = None
        c.changed.emit()

    def test_live_searchlight_returns_the_hint_row_to_the_map(self):
        c, f = self.controller, self.field
        c.preset = Preset.listening().unified()
        c.live_job = MagicMock()
        self.addCleanup(setattr, c, "live_job", None)
        c.live_device = None
        c.changed.emit()
        for width in (920, 1280):
            self.win.resize(width, 660)
            QTest.qWait(50)
            side = f.width()
            preset = self.item("presets")
            controls = self.item("controlsButton")
            position = self.item("recordLive").mapToScene(QPointF())
            controls.click()
            QTest.qWait(45)
            self.assertGreater(f.width(), side)
            self.assertFalse(preset.isVisible())
            self.assertEqual(self.item("recordLive").mapToScene(QPointF()), position)
            controls.click()
            QTest.qWait(45)
            self.assertTrue(preset.isVisible())
            self.assertEqual(f.width(), side)

    def test_menu_square_marks_a_choice_then_tracks_guide_scroll(self):
        self.win.resize(540, 480)
        QTest.qWait(40)
        lamp = self.item("searchlight")
        self.item("settings").click()
        QTest.qWait(40)
        marker = self.item("themeFocus")
        self.assertEqual(lamp.property("focusInk").alpha(), 0)
        heading = self.item("heading-texture")
        top = heading.mapToScene(QPointF(0, heading.height())).y()
        dye = self.item("texture-dye")
        self.assertGreaterEqual(dye.mapToScene(QPointF()).y(), top)
        texture = self.item("soundmapSurface").property("textureName")
        for name in ("shape-sleeve", "texture-stock", "texture-dye"):
            choice = self.item(name)
            center = choice.mapToScene(QPointF(choice.width()/2, choice.height()/2))
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, center.toPoint())
            self.assertTrue(choice.property("chosen"))
            square = marker.mapToScene(marker.property("position"))
            self.assertAlmostEqual(square.y(), center.y(), delta=1)
            self.assertAlmostEqual(square.x(), choice.mapToScene(QPointF()).x(), delta=2)
        self.item("texture-"+texture).click()
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(30)
        self.assertGreater(lamp.property("focusInk").alpha(), 0)
        self.item("guideButton").click()
        QTest.qWait(45)
        page = self.item("guidePage")
        scroll = self.item("guideFocus")
        self.assertTrue(scroll.isVisible())
        self.assertEqual(lamp.property("focusInk").alpha(), 0)
        self.assertEqual(scroll.property("focusY"), 3)
        QTest.keyClick(self.win, Qt.Key_Down)
        self.assertGreater(scroll.property("focusY"), 3)
        page.setProperty("contentY", page.property("contentHeight")-page.height())
        self.assertEqual(scroll.property("focusY"), page.height()-3)
        QTest.keyClick(self.win, Qt.Key_Up)
        self.assertLess(scroll.property("focusY"), page.height()-3)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(30)
        self.assertGreater(lamp.property("focusInk").alpha(), 0)

    def test_guide_fades_in_place_and_returns_to_sliders(self):
        self.controller.useClassic(False)
        f = self.field
        for size in ((1240, 820), (752, 687), (540, 480)):
            self.win.resize(*size)
            QTest.qWait(70)
            rect = f.mapToScene(QPointF()), f.size()
            self.item("guideButton").click()
            QTest.qWait(45)
            page = self.item("guidePage")
            self.assertEqual((f.mapToScene(QPointF()), f.size()), rect)
            self.assertLess(f.opacity(), .1)
            if size[0] == 1240:
                self.assertLessEqual(page.property("contentHeight"), page.height()+1)
            if page.property("contentHeight") > page.height()+1:
                QTest.keyClick(self.win, Qt.Key_Down)
                self.assertGreater(page.property("contentY"), 0)
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.qWait(40)
            self.assertTrue(self.item("azimuthSlider").isVisible())
            self.assertEqual(f.opacity(), 1)
            self.assertEqual((f.mapToScene(QPointF()), f.size()), rect)

    def test_report_scrolls_without_pushing_actions_out_of_a_small_window(self):
        self.win.resize(540, 480)
        self.controller.log_excerpt = ["output"] * 60
        self.controller.unexpected()
        QTest.qWait(60)
        page = self.item("problemPage")
        button = self.item("problemReport")
        self.assertGreater(page.property("contentHeight"), page.height())
        bottom = page.mapToScene(QPointF(0, page.height())).y()
        self.assertLessEqual(bottom, button.mapToScene(QPointF()).y())
        self.assertLess(button.mapToScene(QPointF(0, button.height())).y(), self.win.height())
        page.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Down)
        self.assertGreater(page.property("contentY"), 0)

    def test_reflow_and_modes(self):
        for width in (580, 779, 780, 979, 980, 1280):
            self.win.resize(width, 590)
            QTest.qWait(35)
            for name in ("soundField", "low bypassEntry", "azimuthSlider", "loopEntry"):
                item = self.item(name)
                self.assertGreater(item.width(), 0)
                self.assertGreaterEqual(item.mapToScene(QPointF()).x(), 0)
                corner = item.mapToScene(QPointF(item.width(), item.height()))
                self.assertLessEqual(corner.x(), width+1)
                self.assertLessEqual(corner.y(), 591)
        slider = self.item("focusSlider")
        self.drag(slider, slider.width()-6, 12, -int(slider.width()/2), 0)
        self.assertTrue(.3 < self.controller.focus < .7, self.controller.focus)
        self.controller.useBinaural(False)
        self.assertFalse(slider.isVisible())
        self.assertTrue(self.item("panSlider").isVisible())
        self.field.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Left)
        self.assertAlmostEqual(self.controller.breadth, .45)

    def test_file_coalesces_while_live_sends_each_change(self):
        c = self.controller
        c.source = "test.wav"
        with patch("sleight.controller.QProcess") as process:
            c.gesture(True)
            c.placeSource(-20, 2)
            c.placeSource(20, 3)
            process.assert_not_called()
            c.gesture(False)
            process.return_value.start.assert_called_once()
            c.temp.cleanup()
            c.job = None
            c.live_job = process.return_value
            c.live_device = "device"
            c.gesture(True)
            c.setFocus(.64)
            c.setFocus(.51)
            c.gesture(False)
            self.assertEqual(c.live_job.write.call_count, 2)
            c.live_job = None

    def test_live_linked_sliders_publish_each_edit_and_batch_layout(self):
        c, f = self.controller, self.field
        self.win.resize(1100, 720)
        c.preset = Preset(walls=(5.,), width_order=.5, distance=3, focus=.6)
        c.live_job = MagicMock()
        self.addCleanup(setattr, c, "live_job", None)
        c.live_device = "example"
        c.changed.emit()
        f.setProperty("yaw", -35)
        f.setProperty("tilt", 35)
        QTest.qWait(40)
        before = c.preset.document()
        handles = self.item("widthHandles")
        events = []
        for obj, signal in ((handles, "pathsChanged"), (handles, "focusTrackChanged"),
                            (f, "contactsChanged"), (f, "foldsChanged"),
                            (f, "layersChanged"), (c, "changed"), (c, "mixChanged")):
            getattr(obj, signal).connect(lambda signal=signal: events.append(signal))
        for label, current in (("azimuth", lambda: c.placement[0]),
                               ("wall distance", lambda: c.boundaries[0]),
                               ("wall softness", lambda: c.boundaries[6]*100)):
            slider = self.item(label+"Slider")
            row = self.item(label+"Row")
            start = slider.mapToScene(QPointF(12, slider.height()/2)).toPoint()
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
            QTest.mouseMove(self.win, start+QPoint(6, 0), 0)
            QTest.qWait(30)
            for dx in (12, 20, 8):
                events.clear()
                c.live_job.write.reset_mock()
                previous = current()
                QTest.mouseMove(self.win, start+QPoint(dx, 0), 0)
                self.assertNotEqual(current(), previous, label)
                self.assertAlmostEqual(row.property("amount"), current())
                c.live_job.write.assert_called_once()
                QTest.qWait(15)
                self.assertEqual(events.count("mixChanged"), 1)
                self.assertNotIn("changed", events)
                self.assertNotIn("foldsChanged", events)
                self.assertEqual(events.count("layersChanged"), int(label == "wall distance"))
                self.assertEqual(events.count("contactsChanged"), int(label != "wall softness"))
                self.assertLessEqual(events.count("pathsChanged"), 1)
                self.assertEqual(events.count("pathsChanged"), events.count("focusTrackChanged"))
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, start)
            QTest.qWait(20)
            self.assertFalse(f.property("batchingLayout"))
            self.assertEqual(c.preset.document(), before)
            self.assertEqual(handles.property("source"), QPointF(f.property("sx"), f.property("sy")))

    def test_live_mix_drags_and_timing_keep_the_room_still(self):
        c, f = self.controller, self.field
        c.preset = Preset(distance=3, width_order=.5, walls=(5.,), focus=.5)
        c.live_job = MagicMock()
        self.addCleanup(setattr, c, "live_job", None)
        c.live_device = "example"
        c.changed.emit()
        QTest.qWait(40)
        rebuilds = []
        f.layersChanged.connect(lambda: rebuilds.append("room"))
        f.contactsChanged.connect(lambda: rebuilds.append("contacts"))
        for name, delta in (("focusGrip", QPoint(0, 6)), ("widthGrip1", QPoint(6, 0)),
                            ("widthGrip3", QPoint(6, -2)), ("widthGrip4", QPoint(0, 6))):
            grip = self.item(name)
            start = grip.mapToScene(QPointF(3, 3)).toPoint()
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
            try:
                rebuilds.clear()
                c.live_job.write.reset_mock()
                QTest.mouseMove(self.win, start+delta, 1)
                self.assertNotEqual(grip.mapToScene(QPointF(3, 3)).toPoint(), start, name)
                self.assertTrue(c.live_job.write.called)
                c.live_job.canReadLine.side_effect = [True, False]
                c.live_job.readLine.return_value = b"timing 61 0 steady -1"
                c.live_ready()
                self.assertIn("61", c.liveTiming)
                self.assertEqual(rebuilds, [], name)
            finally:
                QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, start+delta)

    def test_live_record_button_tracks_the_writer_and_keeps_the_current_destination(self):
        c = self.controller
        button = self.item("recordLive")
        waves = self.item("wavefronts")
        dot = self.item("recordingDot")
        check = self.item("takeSaved")
        self.assertFalse(button.isVisible())
        from PySide6.QtCore import QUrl
        with tempfile.TemporaryDirectory() as root, patch("sleight.controller.QProcess"):
            c.settings = QSettings(str(Path(root)/"session.ini"), QSettings.IniFormat)
            c.live()
            self.addCleanup(c.live_temp.cleanup)
            c.live_job.write.return_value = 1
            self.assertFalse(button.isEnabled())
            c.live_job.canReadLine.side_effect = [True, False]
            c.live_job.readLine.return_value = b"attached"
            c.live_ready()
            self.win.resize(540, 480)
            QTest.qWait(40)
            before = waves.property("outputInk")
            center = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
            QTest.mouseClick(self.win, Qt.RightButton, Qt.NoModifier, center)
            QTest.qWait(40)
            picker = self.win.findChild(QObject, "recordFolder")
            self.assertTrue(picker.property("visible"))
            picker.reject()
            self.win.requestActivate()
            QTest.qWait(240)
            self.assertFalse(c.take)
            c.setRecordingFolder(QUrl.fromLocalFile(root))
            self.assertEqual(c.settings.value("recordingFolder"), root)
            button.forceActiveFocus()
            QTest.keyClick(self.win, Qt.Key_Space)
            request = json.loads(c.live_job.write.call_args.args[0])
            self.assertEqual(request["folder"], root)
            self.assertFalse(dot.isVisible())
            receipt = Path(c.live_temp.name)/(request["record"] + ".json")
            receipt.write_text('{"state":"recording","frames":44100}')
            c.read_take()
            self.assertTrue(dot.isVisible())
            self.assertIn("0:01", button.property("text"))
            self.assertNotEqual(waves.property("outputInk"), before)
            c.setRecordingFolder(QUrl.fromLocalFile(c.live_temp.name))
            self.assertEqual(c.recordingLocation, root)
            button.click()
            self.assertEqual(json.loads(c.live_job.write.call_args.args[0]), {"record": ""})
            self.assertFalse(check.isVisible())
            self.assertFalse(button.isEnabled())
            receipt.write_text('{"state":"saved","frames":44100}')
            c.read_take()
            QTest.qWait(30)
            self.assertEqual(c.savedFolder.toLocalFile(), root)
            self.assertTrue(check.isVisible())
            self.assertEqual(check.property("done"), 1)
            self.assertEqual(waves.property("outputInk"), before)
            button.click()
            self.assertFalse(check.isVisible())
            self.assertEqual(c.recordingLocation, c.live_temp.name)
            receipt = Path(c.live_temp.name)/(c.take + ".json")
            receipt.write_text('{"state":"failed","frames":0}')
            c.read_take()
            self.assertTrue(c.problem.endswith("sleight-record-write"))
            self.assertTrue(c.canRecord)
            self.assertFalse(check.isVisible())
            c.live_job = None

    def test_live_footer_keeps_timing_and_connection_together(self):
        c = self.controller
        c.live_job = MagicMock()
        self.addCleanup(setattr, c, "live_job", None)
        c.live_device = None
        c.live_source = "live example"
        c.live_backend = "sleight.pipewire"
        c.underruns = 0
        c.last_underrun = ""
        c.live_job.canReadLine.side_effect = [True, True, False]
        c.live_job.readLine.side_effect = [b"attached", b"timing 1510 12 adjusting 0"]
        c.live_ready()
        note, timing, summary = (self.item(name) for name in
                                 ("liveConnection", "timingAction", "liveTimingReadout"))
        self.assertIn(c.live_source, note.property("text"))
        self.assertEqual(summary.property("text"), "1510 edits · 12 slow · 0 underruns")
        self.assertIn("during a control update", c.liveTiming)
        for width in (540, 920, 1160):
            self.win.resize(width, 540)
            QTest.qWait(40)
            self.assertFalse(note.property("truncated"))
            self.assertFalse(summary.property("truncated"))
            for item in (note, timing, summary):
                self.assertTrue(item.isVisible())
                self.assertAlmostEqual(item.y()+item.height()/2, timing.y()+timing.height()/2, delta=1)
            self.assertLessEqual(note.x()+note.width(), timing.x())
            self.assertLessEqual(timing.x()+timing.width(), summary.x())
            self.assertLessEqual(summary.mapToScene(QPointF(summary.width(), 0)).x(), width)
        timing.click()
        self.assertTrue(timing.property("chosen"))
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertFalse(timing.property("chosen"))
        c.live_job.canReadLine.side_effect = [True, False]
        c.live_job.readLine.side_effect = [b"timing 1511 13 steady -1"]
        c.live_ready()
        self.assertEqual(summary.property("text"), "1511 edits · 13 slow")

    def test_wall_reversal_and_live_readout(self):
        f = self.field
        x, y = f.width()*.83, f.height()/2
        self.drag(f, x, y, 25, 24)
        self.assertGreater(self.controller.breadth, .5)
        self.assertLess(self.controller.room, 1)
        self.drag(f, x+25, y+24, -25, -24)
        self.assertAlmostEqual(self.controller.breadth, .5)
        self.assertAlmostEqual(self.controller.room, 1)
        self.controller.live_job = object()
        self.controller.live_device = None
        self.controller.timing_text = "Output underruns 2"
        self.controller.changed.emit()
        waves = self.item("wavefronts")
        self.assertTrue(waves.isVisible())
        self.assertEqual(self.item("liveTimingReadout").property("text"), "Output underruns 2")
        self.controller.waveFrame.emit([.5, -.1, .5, .3, .2, .2])
        self.assertEqual(len(waves.property("history").toVariant()), 1)
        self.controller.live_job = None
        self.controller.changed.emit()
        self.assertFalse(waves.isVisible())
        self.assertFalse(waves.property("history").toVariant())

    def test_far_source_stays_on_the_sheet_and_rims_stand_in_front(self):
        f, c = self.field, self.controller
        self.win.resize(1060, 690)
        QTest.qWait(40)

        def planes():
            value = f.property("planes")
            return value.toVariant() if hasattr(value, "toVariant") else value

        def on_floor(x, y):
            def inside(points):
                hit, j = False, len(points)-1
                for i, a in enumerate(points):
                    b = points[j]
                    if (a[1] > y) != (b[1] > y) and x < a[0]+(b[0]-a[0])*(y-a[1])/(b[1]-a[1]):
                        hit = not hit
                    j = i
                return hit
            return any(inside(plane["points"]) for plane in planes() if plane["ink"] == "floor")

        try:
            for name in ("sleeve", "pocket", "pinwheel", "crossing"):
                self.choose_shape(name)
                c.setMap(0, 1)
                for yaw in (0, 55):
                    f.setProperty("yaw", yaw)
                    for azimuth in range(-180, 180, 15):
                        c.placeSource(azimuth, 6)
                        for dx, dy in ((0, 0), (-9, 0), (9, 0), (0, -9), (0, 9)):
                            self.assertTrue(on_floor(f.property("sx")+dx, f.property("sy")+dy), (name, yaw, azimuth))
                # A drag still follows the pointer on a sheet drawn back by a turn.
                c.setMap(1, 1)
                c.placeSource(0, 2)
                self.assertLessEqual(f.property("zoom"), 1)
                x, y = f.property("sx"), f.property("sy")
                self.drag(f, x, y, 40, 0)
                self.assertAlmostEqual(f.property("sx"), x+40, delta=4)
                f.setProperty("yaw", 0)
                flat = len(planes())
                f.setProperty("tilt", 12)
                self.assertEqual(len(planes()), flat)
                self.assertTrue(any(p.get("upright") for p in planes()))
                top = min(p[1] for plane in planes() for p in plane["points"])
                c.setMap(1, .2)
                self.assertGreater(min(p[1] for plane in planes() for p in plane["points"]), top)
                self.assertGreaterEqual(top, 0)
                f.setProperty("tilt", 51)
                self.assertEqual(len(planes()), flat)
        finally:
            c.setMap(.5, 1)
            c.placeSource(0, 1.2)
            self.choose_shape("pocket")
        self.assertEqual(f.property("zoom"), 1)

    def test_outward_wall_drag_widens_on_both_sides(self):
        f, c = self.field, self.controller
        self.win.resize(1060, 690)
        QTest.qWait(40)
        for name in ("pocket", "sleeve"):
            self.choose_shape(name)
            for side in (.83, .17):
                x, y, out = f.width()*side, f.height()/2, 25 if side > .5 else -25
                c.setMap(.5, 1)
                self.assertEqual(self.hit(x, y), "walls", (name, side))
                self.drag(f, x, y, out, 0)
                self.assertGreater(c.breadth, .5, (name, side))
                c.setMap(.5, 1)
                self.drag(f, x, y, -out, 0)
                self.assertLess(c.breadth, .5, (name, side))
        c.setMap(.5, 1)
        self.choose_shape("pocket")

    def test_slider_wheel_adds_fractions_to_whole_detents(self):
        from PySide6.QtGui import QWheelEvent
        c = self.controller
        self.win.resize(1060, 690)
        QTest.qWait(40)

        def roll(name, delta):
            row = self.item(name+"Row")
            pt = row.mapToScene(QPointF(12, 8))
            QTest.mouseMove(self.win, pt.toPoint())
            QGuiApplication.sendEvent(self.win, QWheelEvent(
                pt, pt, QPoint(), QPoint(0, delta), Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False))

        c.setMap(.5, 1)
        for _ in range(7):
            roll("breadth", 15)
        self.assertEqual(c.breadth, .5)
        roll("breadth", 15)
        self.assertAlmostEqual(c.breadth, .51)
        roll("breadth", -360)
        self.assertAlmostEqual(c.breadth, .48)
        roll("distance", 120)
        self.assertAlmostEqual(c.placement[2], 1.25)
        roll("low bypass", 120)
        self.assertEqual(c.cutoff, 20)
        for _ in range(6):
            roll("low bypass", 120)
        # Six sixths of an octave, each rounded to a whole hertz.
        self.assertAlmostEqual(c.cutoff, 40, delta=1)
        roll("low bypass", -120*7)
        self.assertEqual(c.cutoff, 0)
        c.setMap(.5, 1)
        c.placeSource(0, 1.2)

    def test_drag_inverts_the_painted_source_position_without_rounding(self):
        f, c = self.field, self.controller
        c.useClassic(False)
        for size in [(540, 480), (976, 688), (1240, 820)]:
            self.win.resize(*size)
            QTest.qWait(50)
            for angle, yaw, elevation in [(0, 0, 0), (36, 0, 25), (168, 30, -30), (179, 0, 0)]:
                f.setProperty("yaw", yaw)
                c.setPlacement(1, elevation)
                c.placeSource(angle, 2.5)
                x, y = f.property("sx"), f.property("sy")
                p = f.mapToScene(QPointF(x, y)).toPoint()
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
                self.assertEqual(f.property("adjusting"), "source")
                for dx, dy in [(1, 0), (2, 0), (7, -4), (-7, 3), (0, 0)]:
                    QTest.mouseMove(self.win, p+QPoint(dx, dy), 2)
                    self.assertAlmostEqual(f.property("sx"), x+dx, delta=.05)
                    self.assertAlmostEqual(f.property("sy"), y+dy, delta=.05)
                QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p)
                self.assertEqual(c.placement[:3], [angle, elevation, 2.5])

    def test_source_stroke_keeps_room_and_hidden_handles_still_until_release(self):
        f, c = self.field, self.controller
        c.preset = Preset(walls=(5.,), width_order=.5, distance=3, focus=.6)
        c.changed.emit()
        QTest.qWait(40)
        handles = self.item("widthHandles")
        azimuth, distance = self.item("azimuthRow"), self.item("distanceRow")
        before = c.preset.document()
        x, y = f.property("sx"), f.property("sy")
        start = f.mapToScene(QPointF(x, y)).toPoint()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
        rebuilds = []
        handles.pathsChanged.connect(lambda: rebuilds.append("paths"))
        f.layersChanged.connect(lambda: rebuilds.append("room"))
        f.contactsChanged.connect(lambda: rebuilds.append("contacts"))
        for dx in [*range(1, 32), *range(30, -32, -1)]:
            at = start + QPoint(dx, -4)
            QTest.mouseMove(self.win, at, 0)
            self.assertEqual(f.property("adjusting"), "source")
            self.assertAlmostEqual(f.property("sx"), x+dx, delta=.05)
            self.assertAlmostEqual(f.property("sy"), y-4, delta=.05)
            self.assertAlmostEqual(azimuth.property("amount"), c.preset.azimuth)
            self.assertAlmostEqual(distance.property("amount"), c.preset.distance)
        self.assertEqual(rebuilds, [])
        self.assertEqual(c.preset.document(), before | {"azimuth": c.preset.azimuth, "distance": c.preset.distance})
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, at)
        self.assertEqual(handles.property("source"), QPointF(f.property("sx"), f.property("sy")))
        handle = self.item("widthGrip1")
        target = handle.mapToScene(QPointF(3, 3)).toPoint()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, target)
        self.assertEqual(f.property("adjusting"), "spread")
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, target)

    def test_distance_limits_never_flip_and_release_on_first_pixel(self):
        f, c = self.field, self.controller
        for sign, bound in [(1, 1), (-1, 6)]:
            c.placeSource(0, 2)
            x, y = f.property("sx"), f.property("sy")
            p = f.mapToScene(QPointF(x, y)).toPoint()
            stop = p+QPoint(0, sign*300)
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
            QTest.mouseMove(self.win, stop, 10)
            self.assertEqual(c.placement[0], 0)
            self.assertAlmostEqual(c.placement[2], bound)
            edge = f.property("sy")
            QTest.mouseMove(self.win, stop-QPoint(0, sign), 10)
            self.assertAlmostEqual(f.property("sy"), edge-sign, delta=.05)
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, stop)
            self.assertEqual(c.placement[:3], [0, 0, 2])

    def test_source_travel_and_fine_drag(self):
        f, c = self.field, self.controller
        for width, height, depth in [(1060, 690, 2), (580, 590, 1)]:
            self.win.resize(width, height)
            QTest.qWait(50)
            x, y = f.property("sx"), f.property("sy")
            c.placeSource(10, 1.2)
            travel = f.property("sx") - x
            self.assertAlmostEqual(travel, f.property("radiusX") * f.property("reach") *
                                   f.property("zoom") * math.sin(math.radians(10)))
            c.placeSource(0, 1.3)
            self.assertGreater(y - f.property("sy"), depth)
            c.placeSource(0, 1.2)
            self.drag(f, x, y, 12, -6)
            normal = c.placement[:3]
            self.assertGreater(normal[0], 0)
            self.assertGreater(normal[2], 1.2)
            c.placeSource(0, 1.2)
            self.drag(f, x, y, 48, -24, Qt.RightButton)
            self.assertEqual(c.placement[:3], normal)
            c.placeSource(0, 1.2)

    def test_fine_wall_lift_and_orbit(self):
        self.win.resize(1060, 690)
        QTest.qWait(40)
        f, c = self.field, self.controller
        x, y = f.width()*.83, f.height()/2
        self.drag(f, x, y, 48, 40, Qt.RightButton)
        fine = (c.breadth, c.room)
        c.setMap(.5, 1)
        self.drag(f, x, y, 12, 10)
        self.assertEqual((c.breadth, c.room), fine)
        self.drag(f, f.property("sx"), f.property("sy"), 0, -60, Qt.RightButton, Qt.ShiftModifier)
        self.assertEqual(c.placement[1], round(15*180/f.height()))
        before = c.preset.document()
        self.drag(f, *self.spot("orbit"), 40, 0, Qt.RightButton)
        self.assertAlmostEqual(f.property("yaw"), 5.5)
        self.assertEqual(c.preset.document(), before)

    def test_orbit_coalesces_collision_layout_and_restores_picking(self):
        f, handles = self.field, self.item("widthHandles")
        self.controller.preset = Preset(walls=(5.,), width_order=.5, distance=3, focus=.6)
        self.controller.changed.emit()
        QTest.qWait(40)
        start = f.mapToScene(QPointF(f.width()/2, f.height()/2)).toPoint()
        initial = f.property("contacts").toVariant()
        QTest.mousePress(self.win, Qt.MiddleButton, Qt.NoModifier, start)
        QTest.qWait(20)
        paths, contacts, layers, focus = [], [], [], []
        f.layersChanged.connect(lambda: layers.append(True))
        handles.focusTrackChanged.connect(lambda: focus.append(True))
        handles.pathsChanged.connect(lambda: paths.append(True))
        f.contactsChanged.connect(lambda: contacts.append(True))
        QTest.mouseMove(self.win, start+QPoint(70, 50), 0)
        QTest.qWait(30)
        self.assertEqual((len(paths), len(contacts), len(layers), len(focus)), (1, 1, 1, 1))
        self.assertNotEqual(f.property("contacts").toVariant(), initial)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.mouseRelease(self.win, Qt.MiddleButton, Qt.NoModifier, start)
        QTest.qWait(20)
        self.assertEqual(f.property("contacts").toVariant(), initial)
        self.assertEqual(self.hit(f.property("sx"), f.property("sy")), "source")

    def test_middle_anywhere_click_or_drag_and_cancel(self):
        f, c = self.field, self.controller
        for x, y in [(f.property("sx"), f.property("sy")), (f.width()*.88, f.height()/2)]:
            before = c.preset.document()
            turn = f.property("yaw")
            self.drag(f, x, y, 64, -42, Qt.MiddleButton)
            self.assertNotEqual(turn, f.property("yaw"))
            self.assertEqual(before, c.preset.document())
        p = f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint()
        QTest.mouseClick(self.win, Qt.MiddleButton, Qt.NoModifier, p)
        self.assertEqual(f.property("yaw"), 0)
        for button in [Qt.LeftButton, Qt.RightButton, Qt.MiddleButton]:
            p = f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint()
            QTest.mousePress(self.win, button, Qt.NoModifier, p)
            QTest.mouseMove(self.win, p+QPoint(55, 10), 10)
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.mouseRelease(self.win, button, Qt.NoModifier, p+QPoint(55, 10))
            self.assertEqual(before, c.preset.document())
            self.assertEqual(f.property("yaw"), 0)
            self.assertFalse(c.gesturing)

    def test_poles_seam_and_coordinate_limits(self):
        f, c = self.field, self.controller
        for elevation in (-90, 0, 90):
            c.setPlacement(1, elevation)
            for angle in (-180, 0, 180):
                c.placeSource(angle, 1.2)
                for tilt in (12, 51, 90):
                    f.setProperty("tilt", tilt)
                    p = f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint()
                    QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, p)
                    QTest.mouseMove(self.win, p+QPoint(4, 4), 2)
                    # The pocket projects a shorter span than the old circle.
                    # Compare at the centimetre precision of placeSource.
                    self.assertLessEqual(round(abs(c.placement[2]-1.2), 2), .06)
                    QTest.mouseMove(self.win, p, 2)
                    QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, p)
                    self.assertEqual([angle, elevation, 1.2], c.placement[:3])
        c.setPlacement(1, 0)
        c.placeSource(90, 5)
        self.drag(f, f.property("sx"), f.property("sy"), 100, 0)
        self.assertEqual(c.placement[2], 6)

    def test_wheel_and_vertical_ranges(self):
        from PySide6.QtGui import QWheelEvent
        f, c = self.field, self.controller
        p = f.mapToScene(QPointF(f.width()/2, f.height()/2))
        def wheel(delta):
            QGuiApplication.sendEvent(self.win, QWheelEvent(
                p, p, QPoint(), QPoint(0, delta), Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False))
        # Rolling on the crescent changes focus. Open floor still lifts the source.
        wheel(-120)
        self.assertAlmostEqual(c.focus, .98)
        wheel(120)
        self.assertEqual(c.focus, 1)
        self.assertEqual(c.placement[1], 0)
        p = f.mapToScene(QPointF(f.width()/2+60, f.height()/2+20))
        self.assertEqual(self.hit(f.width()/2+60, f.height()/2+20), "orbit")
        wheel(120)
        self.assertEqual(c.placement[1], 3)
        wheel(-120)
        self.assertEqual(c.placement[1], 0)
        p = f.mapToScene(QPointF(f.width()/2, f.height()/2))
        for modifier, prop, low, high in [
                (Qt.AltModifier, lambda: c.cutoff, 0, 20000),
                (Qt.ControlModifier, lambda: c.focus, 0, 1),
                (Qt.ShiftModifier, lambda: c.placement[1], -90, 90)]:
            for dy, expected in ((800, low), (-800, high)):
                self.drag(f, 80, 80, 0, dy, Qt.LeftButton, modifier)
                self.assertEqual(prop(), expected)
            self.drag(f, 80, 80, 0, 60, Qt.RightButton, modifier)
            v = prop()
            self.drag(f, 80, 80, 0, -800, Qt.LeftButton, modifier)
            self.drag(f, 80, 80, 0, 15, Qt.LeftButton, modifier)
            self.assertEqual(prop(), v)
        c.useBinaural(False)
        # In stereo pan the field is all wall: a roll softens it. The triangle pans.
        wheel(120)
        self.assertAlmostEqual(c.softness, .05)
        self.assertEqual(c.position, 0)
        p = f.mapToScene(QPointF(f.property("sx"), f.property("sy")))
        wheel(-120)
        self.assertAlmostEqual(c.position, -.02)

    def test_mouse_chord_aborts_and_number_rejects_gap(self):
        f, c = self.field, self.controller
        p = f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint()
        before = c.preset.document()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(self.win, p+QPoint(70, -5), 10)
        self.assertNotEqual(c.preset.document(), before)
        QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, p)
        QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, p)
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p)
        self.assertEqual(c.preset.document(), before)
        entry = self.item("low bypassEntry")
        entry.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_9)
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertEqual(c.cutoff, 0)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertEqual(entry.property("text"), "off")

    def test_scene_axes_and_device_keyboard(self):
        c = self.controller
        c.setMap(.73, c.room)
        c.setMap(.73, .22)
        self.assertEqual((c.breadth, c.room), (.73, .22))
        self.open_setup()
        QTest.qWait(60)
        with patch("sleight.controller.AudioStream") as stream:
            stream.input_device_names = ["one", "two " * 32]
            device = self.item("chooseInput")
            device.forceActiveFocus()
            QTest.keyClick(self.win, Qt.Key_Space)
            QTest.qWait(60)
            view = self.item("deviceList")
            self.assertTrue(view.isVisible())
            QTest.keyClick(self.win, Qt.Key_Down)
            QTest.keyClick(self.win, Qt.Key_Return)
            QTest.qWait(40)
            self.assertEqual(device.property("text"), "two " * 32)
            self.assertFalse(c.liveOn)
            QTest.keyClick(self.win, Qt.Key_Escape)
            self.assertFalse(device.isVisible())

    def test_named_save_with_pointer_confirms_only_after_writing(self):
        c = self.controller
        c.kept = [("night", Preset().document())]
        c.preset = Preset.listening()
        c.changed.emit()
        self.win.resize(540, 480)
        self.win.setProperty("reduced", False)
        self.item("presets").click()
        QTest.qWait(60)
        field, save, mark = map(self.item, ("pinAsField", "saveNamed", "presetSaveMark"))

        def click(item):
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point)

        click(field)
        field.setProperty("text", "night")
        QTest.qWait(230)
        pair = self.item("presetPair")
        self.assertEqual(save.property("text"), "")
        self.assertTrue(mark.property("pending"))
        self.assertEqual(pair.property("focusInk").alpha(), 0)
        self.assertAlmostEqual(pair.property("focusX"), mark.mapToItem(pair, QPointF(mark.width()/2, 0)).x())
        click(save)
        self.assertEqual(save.property("text"), "replace")
        self.assertFalse(mark.property("saved"))
        self.assertEqual(c.named()[0][1], Preset().document())
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertFalse(save.isEnabled())
        click(field)
        field.setProperty("text", "night")
        click(save)
        click(save)
        QTest.qWait(80)
        self.assertTrue(mark.property("saved"))
        self.assertTrue(0 < mark.property("done") < 1)
        self.assertGreater(pair.property("focusInk").alpha(), 0)
        self.assertEqual(c.read_named(), [("night", c.preset.document())])
        click(field)
        self.assertEqual(mark.property("done"), 0)
        with patch.object(c, "store_named", return_value=False):
            field.setProperty("text", "another")
            click(save)
            self.assertFalse(mark.property("saved"))
            self.assertEqual(field.property("text"), "another")

    def test_named_presets_by_keyboard_in_a_narrow_sheet(self):
        import tempfile
        from PySide6.QtCore import QSettings
        c = self.controller
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        c.settings = QSettings(str(Path(root.name) / "isolated.ini"), QSettings.IniFormat)
        self.win.resize(580, 590)
        c.kept = [(f"take {n}", Preset(azimuth=n).document()) for n in range(1, 13)]
        c.changed.emit()
        QTest.qWait(40)
        button = self.item("presets")
        button.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Space)
        QTest.qWait(30)
        scroll, aim = self.item("namedPresets"), self.item("presetPair")
        sheet = scroll.parentItem()
        self.assertLessEqual(sheet.mapToScene(QPointF(0, sheet.height())).y(), 590)
        self.assertLess(scroll.height(), scroll.property("contentHeight"))
        for _ in range(4 + 12):
            QTest.keyClick(self.win, Qt.Key_Down)
        row = self.win.activeFocusItem()
        self.assertEqual(row.property("text"), "take 12")
        # The chosen row scrolls into the sheet and the aim follows it.
        top = row.mapToItem(scroll, QPointF()).y()
        self.assertGreaterEqual(top, -1)
        self.assertLessEqual(top + row.height(), scroll.height() + 1)
        self.assertAlmostEqual(aim.property("destination"), row.mapToItem(aim, QPointF(0, row.height()/2)).y(), delta=1)
        QTest.keyClick(self.win, Qt.Key_Down)
        self.assertEqual(self.win.activeFocusItem().property("text"), "effects")
        QTest.keyClick(self.win, Qt.Key_Up)
        # F2 opens the name in place. Esc leaves it and the sheet as they were.
        QTest.keyClick(self.win, Qt.Key_F2)
        field = self.win.activeFocusItem()
        self.assertEqual(field.objectName(), "renameField")
        for key in (Qt.Key_End, Qt.Key_X):
            QTest.keyClick(self.win, key)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertTrue(sheet.isVisible())
        self.assertEqual(c.namedPresets[-1], "take 12")
        self.assertEqual(self.win.activeFocusItem().property("text"), "take 12")
        # A name in use is replaced only on the second Enter.
        QTest.keyClick(self.win, Qt.Key_F2)
        QTest.keyClick(self.win, Qt.Key_A, Qt.ControlModifier)
        for key in (Qt.Key_T, Qt.Key_A, Qt.Key_K, Qt.Key_E, Qt.Key_Space, Qt.Key_1):
            QTest.keyClick(self.win, key)
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertEqual(len(c.namedPresets), 12)
        self.assertEqual(self.item("named-take 12").property("text"), "replace")
        QTest.keyClick(self.win, Qt.Key_Return)
        QTest.qWait(20)
        self.assertEqual(c.namedPresets, [f"take {n}" for n in range(2, 12)] + ["take 1"])
        self.assertEqual(self.win.activeFocusItem().property("text"), "take 1")
        # Delete asks once more, then removes and moves to a neighbour. A held
        # key repeats without confirming.
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        QTest.keyClick(self.win, Qt.Key_Delete)
        for _ in range(5):
            self.app.sendEvent(self.win, QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier, "", True))
        self.assertEqual(len(c.namedPresets), 11)
        self.assertEqual(self.item("remove").property("text"), "confirm")
        QTest.keyClick(self.win, Qt.Key_Delete)
        QTest.qWait(20)
        self.assertNotIn("take 1", c.namedPresets)
        self.assertEqual(self.win.activeFocusItem().property("text"), "take 11")
        # The name field precedes saved names. Empty names stay unsaved.
        for _ in range(10):
            QTest.keyClick(self.win, Qt.Key_Up)
        self.assertEqual(self.win.activeFocusItem().objectName(), "pinAsField")
        QTest.keyClick(self.win, Qt.Key_Space)
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertTrue(sheet.isVisible())
        self.assertFalse(c.problem)
        c.placeSource(33, 2)
        for key in (Qt.Key_N, Qt.Key_E, Qt.Key_W):
            QTest.keyClick(self.win, key)
        QTest.keyClick(self.win, Qt.Key_Return)
        QTest.qWait(30)
        self.assertTrue(sheet.isVisible())
        self.assertTrue(self.item("presetSaveMark").property("saved"))
        self.assertEqual(c.namedPresets[-1], "new")
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertTrue(button.hasActiveFocus())
        c.placeSource(-90, 5)
        button.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Space)
        QTest.qWait(30)
        self.item("named-new").click()
        self.assertEqual(c.preset.azimuth, 33)

    def test_searchlight_glides_through_both_halves_without_reallocating_ink(self):
        f, c = self.field, self.controller
        c.preset = Preset.comparison(2)
        c.output.playing = True
        c.changed.emit()
        toggle, wave = self.item("controlsButton"), self.item("wavefronts")
        before = c.preset.document()
        for size in ((1280, 720), (920, 660), (540, 480)):
            self.win.resize(*size)
            QTest.qWait(50)
            initial = f.size()
            # Sample the real disclosure clock in both directions, including
            # a reversal, without relying on this machine's refresh rate.
            widths = []
            for step in range(1, 10):
                toggle.setProperty("progress", 1-step/10)
                QTest.qWait(12)
                widths.append(f.width())
                self.assertEqual(wave.size(), initial)
                corner = wave.mapToItem(f, QPointF(wave.width(), wave.height()))
                self.assertAlmostEqual(corner.x(), f.width(), delta=.01)
                self.assertAlmostEqual(corner.y(), f.height(), delta=.01)
            toggle.setProperty("progress", .5)
            self.assertAlmostEqual(f.width(), widths[4])
            self.assertEqual(wave.size(), initial)
            toggle.setProperty("progress", 0.)
            QTest.qWait(45)
            self.assertEqual(wave.size(), f.size())
            frames = [initial.width(), *widths, f.width()]
            steps = [b-a for a, b in zip(frames, frames[1:])]
            self.assertGreater(min(steps), 0)
            self.assertLess(steps[0], steps[4]/3)
            for a, b in zip(steps, reversed(steps)):
                self.assertAlmostEqual(a, b, delta=.01)
            toggle.setProperty("progress", 1.)
            QTest.qWait(45)
            self.assertEqual(f.size(), initial)
        self.assertEqual(c.preset.document(), before)

    def test_searchlight_amplifies_the_real_rows_and_reverses_the_map(self):
        self.controller.useClassic(False)
        toggle = self.item("controlsButton")
        top, bottom = self.item("azimuthRow"), self.item("width orderRow")
        f = self.field
        before = self.controller.preset.document()
        bounds = f.mapToScene(QPointF()), f.width(), f.height()
        toggle.click()
        self.win.setProperty("reduced", False)
        toggle.click()
        QTest.qWait(100)
        self.assertTrue(0 < toggle.property("progress") < 1)
        self.assertGreater(top.opacity(), bottom.opacity())
        self.assertGreater(top.property("disclosure"), bottom.property("disclosure"))
        partial = f.mapToScene(QPointF())
        self.assertNotEqual(partial, bounds[0])
        turn = toggle.property("progress")
        toggle.click()
        self.assertEqual(toggle.property("progress"), turn)
        self.assertEqual(f.mapToScene(QPointF()), partial)
        QTest.qWait(40)
        self.assertLess(toggle.property("progress"), turn)
        toggle.click()
        for _ in range(60):
            QTest.qWait(15)
            if toggle.property("progress") == 1:
                break
        self.assertEqual(toggle.property("progress"), 1)
        self.assertEqual((f.mapToScene(QPointF()), f.width(), f.height()), bounds)
        self.assertEqual(bottom.opacity(), 1)
        self.assertEqual(top.property("disclosure"), 0)
        toggle.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(60)
        self.win.setProperty("reduced", True)
        self.assertEqual(toggle.property("progress"), 0)
        self.assertFalse(top.isVisible())
        toggle.click()
        self.assertEqual(toggle.property("progress"), 1)
        self.assertEqual(before, self.controller.preset.document())

    def test_guide_reverses_and_dismissal_does_not_click_through(self):
        button = self.item("guideButton")
        guide = self.win.findChild(QObject, "guideSheet")
        self.win.setProperty("reduced", False)

        def click(item):
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier, point)

        changes = []
        for signal in (self.field.widthChanged, self.field.heightChanged, self.field.xChanged, self.field.yChanged):
            signal.connect(lambda: changes.append(True))
        click(button)
        QTest.qWait(75)
        turn = guide.property("progress")
        self.assertTrue(0 < turn < 1)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(45)
        self.assertTrue(0 < guide.property("progress") < turn)
        click(button)
        QTest.qWait(270)
        self.assertEqual(guide.property("progress"), 1)
        self.assertEqual(self.item("gestureCaption").opacity(), 1)
        click(self.item("settings"))
        QTest.qWait(270)
        self.assertFalse(changes)
        self.assertTrue(button.hasActiveFocus())
        self.assertFalse(self.win.findChild(QObject, "themesSheet").property("visible"))

    def test_map_focus_glides_across_outline_changes_and_reverses_in_place(self):
        self.win.resize(940, 710)
        self.controller.preset = Preset.comparison(2)
        self.controller.changed.emit()
        QTest.qWait(90)
        fill = self.item("mapFocus0")

        def hover(name):
            grip = self.item(name)
            point = grip.mapToScene(QPointF(grip.width()/2, grip.height()/2)).toPoint()
            QTest.mouseMove(self.win, point)

        hover("widthGrip2")
        QTest.qWait(50)
        self.win.setProperty("reduced", False)
        hover("focusGrip")
        QTest.qWait(230)
        start = fill.property("position")
        hover("widthGrip0")
        end = fill.property("goal")
        self.assertNotEqual(start, end)
        QTest.qWait(55)
        middle = fill.property("position")
        self.assertNotIn(middle, (start, end))
        hover("focusGrip")
        self.assertEqual(fill.property("goal"), start)
        self.assertLess((fill.property("position")-middle).manhattanLength(),
                        (middle-start).manhattanLength()/2)
        self.win.setProperty("reduced", True)
        self.assertEqual(fill.property("position"), start)

    def test_two_map_fills_share_focus_with_the_slider_and_save(self):
        c, f = self.controller, self.field
        self.win.resize(940, 710)
        c.preset = Preset.comparison(2)
        c.changed.emit()
        QTest.qWait(60)
        before = c.preset.document()
        lamp = self.item("searchlight")
        fills = [self.item("mapFocus"+str(i)) for i in range(2)]
        marks = [self.item("widthGrip"+str(i)) for i in range(5)]
        rear = self.item("focusGrip")
        paper = [self.item("paperGrip"+str(i)) for i in range(4)]
        for mark in [*marks, rear, *paper]:
            self.assertEqual(mark.property("color").alpha(), 0)

        def center(item):
            return item.mapToScene(QPointF(item.width()/2, item.height()/2))

        def check(targets, row):
            self.assertEqual([fill.isVisible() for fill in fills], [i < len(targets) for i in range(2)],
                             (row, reduced, f.property("focusPart"), fills[0].property("scale")))
            for fill, mark in zip(fills, targets):
                self.assertEqual(center(fill), center(mark))
                self.assertEqual(fill.rotation(), mark.rotation())
            self.assertEqual(lamp.property("row"), self.item(row))
            self.assertGreater(lamp.property("focusInk").alpha(), 0)

        for reduced in (True, False):
            self.win.setProperty("reduced", reduced)
            QTest.mouseMove(self.win, center(f).toPoint())
            QTest.qWait(120)
            self.assertTrue(all(mark.isVisible() for mark in [rear, *marks[2:4]]))
            self.assertFalse(any(fill.isVisible() for fill in fills))
            for targets, row in ((marks[2:4], "wideningRow"), ([rear], "focusAmount"),
                                 (marks[:2], "source spreadRow"), ([marks[4]], "widening orderRow"),
                                 (paper[:2], "final widthRow"), ([paper[2]], "placementRow"),
                                 ([paper[3]], "breadthRow")):
                start = center(targets[-1]).toPoint()
                QTest.mouseMove(self.win, start)
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
                try:
                    QTest.mouseMove(self.win, start+QPoint(8, -6))
                    check(targets, row)
                    QTest.keyClick(self.win, Qt.Key_Escape)
                finally:
                    QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, start)
                self.assertEqual(before, c.preset.document())
        self.win.setProperty("reduced", True)
        c.audio = {"dry": object(), "scene": object()}
        c.gains = c.plain = {"dry": 1., "scene": 1.}
        c.changed.emit()
        QTest.mouseMove(self.win, center(self.item("saveAudio")).toPoint())
        self.assertTrue(self.item("saveMark").property("filled"))
        self.assertEqual(lamp.property("focusInk").alpha(), 0)
        self.assertFalse(any(fill.isVisible() for fill in fills))
        QTest.mouseMove(self.win, center(marks[3]).toPoint())
        self.assertFalse(self.item("saveMark").property("filled"))
        check(marks[2:4], "wideningRow")

    def test_width_squares_preview_the_edit_without_idle_motion(self):
        c = self.controller
        self.win.resize(1080, 760)
        c.useClassic(False)
        c.placeSource(0, 3)
        QTest.qWait(50)
        c.setFocus(0)  # At the pan endpoint the two grips travel horizontally.
        before = c.preset.document()
        grips = [self.item(f"widthGrip{i}") for i in range(5)]

        def center(item):
            return item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()

        def shown():
            return [i for i, mark in enumerate(grips) if mark.isVisible()]

        def positions():
            return [center(mark) for mark in grips]

        for reduced in (False, True):
            self.win.setProperty("reduced", reduced)
            for label, group, delta in (("3D width", [0, 1], QPoint(9, 0)),
                                        ("stereo width", [2, 3], QPoint(9, 0)),
                                        ("width order", [4], QPoint(0, 9))):
                slider = self.item(label+"Slider")
                initial = positions()
                start = initial[group[-1]]
                for hover in (center(slider), start):
                    QTest.mouseMove(self.win, hover)
                    QTest.qWait(25)
                    self.assertEqual(shown(), group)
                    self.assertEqual(positions(), initial)
                    self.assertEqual(c.preset.document(), before)
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
                try:
                    self.assertEqual(shown(), group)
                    self.assertEqual(positions(), initial)
                    QTest.mouseMove(self.win, start+delta)
                    moved = positions()
                    if label == "width order":
                        # Whole-percent steps can round to a neighboring pixel.
                        self.assertLessEqual((moved[4]-start-delta).manhattanLength(), 1)
                    else:
                        self.assertEqual(moved[group[-1]], start+delta)
                        self.assertEqual(moved[group[0]], initial[group[0]]-delta)
                    QTest.qWait(100)
                    self.assertEqual(positions(), moved)
                    QTest.mouseMove(self.win, start)
                    self.assertEqual(positions(), initial)
                    QTest.mouseMove(self.win, start+delta)
                    QTest.keyClick(self.win, Qt.Key_Escape)
                    self.assertEqual(positions(), initial)
                    self.assertEqual(shown(), [])
                finally:
                    QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, start+delta)
                self.assertEqual(c.preset.document(), before)
                point = center(slider)
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, point)
                try:
                    self.assertEqual(shown(), group)
                    halfway = positions()
                    QTest.mouseMove(self.win, point+QPoint(30, 0))
                    self.assertGreater((positions()[group[-1]]-halfway[group[-1]]).manhattanLength(), 0)
                    QTest.keyClick(self.win, Qt.Key_Escape)
                finally:
                    QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, point+QPoint(30, 0))
                self.assertEqual(shown(), group)
                QTest.mouseMove(self.win, QPoint(2, 2))
                self.assertEqual(shown(), [])
                self.assertEqual(c.preset.document(), before)

    def test_hover_from_marks_to_width_squares_in_compact_and_wide_views(self):
        c, f = self.controller, self.field
        c.useClassic(False)
        c.setStereoWidth(.74)
        grips = [self.item(f"widthGrip{i}") for i in range(5)]

        def center(item):
            return item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()

        for size, angle, distance in [((580, 590), 36, 2), ((580, 590), 62, 1.2),
                                      ((1080, 760), 0, 3), ((1080, 760), 90, 3)]:
            self.win.resize(*size)
            c.placeSource(angle, distance)
            QTest.qWait(50)
            source = f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint()
            ears = center(f)
            before = c.preset.document()
            for i, start in enumerate((source, source, ears, ears, (source+ears)/2)):
                end = center(grips[i])
                for step in range(13):
                    QTest.mouseMove(self.win, start+(end-start)*(step/12))
                    self.assertTrue(grips[i].isVisible(), (size, angle, i, step))
                    self.assertLessEqual(sum(g.isVisible() for g in grips), 3)
                    self.assertEqual(center(grips[i]), end)
                target = ("spread", "spread", "stereo", "stereo", "order")[i]
                self.assertEqual(f.property("contact"), target)
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, end)
                try:
                    self.assertEqual(f.property("adjusting"), target)
                    self.assertTrue(grips[i].isVisible())
                    self.assertEqual(center(grips[i]), end)
                finally:
                    QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, end)
            self.assertEqual(c.preset.document(), before)
            QTest.mouseMove(self.win, center(self.item("room widthSlider")))
            self.assertFalse(any(g.isVisible() for g in grips))

    def test_order_square_follows_the_projected_gap_and_drag(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        f.setProperty("dragSpan", 245)
        QTest.qWait(50)
        mark = self.item("widthGrip4")
        for angle, distance, tilt in ((0, 1.2, 90), (36, 2, 90), (90, 2, 90),
                                      (180, 3, 90), (36, 3, 45), (0, 1.2, 12)):
            f.setProperty("tilt", tilt)
            c.preset = Preset(width_order=.5, walls=(5.,), azimuth=angle, distance=distance)
            c.changed.emit()
            source = QPointF(f.property("sx"), f.property("sy"))
            ears = QPointF(f.width()/2, f.height()/2)
            gap = math.hypot((ears-source).x(), (ears-source).y())
            direction = (ears-source)/gap
            middle = (source+ears)/2
            centre = mark.mapToItem(f, QPointF(3, 3))
            offset = centre-middle
            if gap >= 80:
                self.assertLess(offset.manhattanLength(), .01, (angle, distance, tilt))
            else:
                self.assertLessEqual(math.hypot(offset.x(), offset.y()), 41)
                self.assertAlmostEqual(QPointF.dotProduct(offset, direction), 0, places=4)
            start = f.mapToScene(centre).toPoint()
            QTest.mouseMove(self.win, start)
            self.assertTrue(mark.isVisible())
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
            try:
                for n in (1, 4, 8, 5, 0, -4, 0):
                    delta = (direction*n).toPoint()
                    QTest.mouseMove(self.win, start+delta)
                    expected = centre+direction*QPointF.dotProduct(direction, QPointF(delta))
                    self.assertLess((mark.mapToItem(f, QPointF(3, 3))-expected).manhattanLength(), .01)
            finally:
                QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, start)
            self.assertAlmostEqual(c.widthOrder, .5)
            self.assertTrue(mark.isVisible())

    def test_order_gap_and_square_share_the_same_travel_after_calibration(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        f.setProperty("dragSpan", 245)
        c.preset = Preset(width_order=0, distance=2, walls=(5.,))
        c.changed.emit()
        QTest.qWait(50)
        mark = self.item("widthGrip4")
        before = mark.y()
        x, y = f.width()/2, (f.property("sy")+f.height()/2)/2
        self.drag(f, x, y, 0, 8)
        self.assertAlmostEqual(mark.y()-before, 8)
        self.drag(mark, 3, 3, 0, 8)
        self.assertAlmostEqual(mark.y()-before, 16)

    def test_width_order_is_reachable_away_from_its_current_value(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        c.useClassic(False)
        c.placeSource(0, 3)
        c.setWidthOrder(0)
        QTest.qWait(50)
        x, y = f.width()/2, (f.height()/2+f.property("sy"))/2
        self.assertEqual(self.hit(x, y), "order")
        self.drag(f, x, y, 0, 16)
        self.assertGreater(c.widthOrder, 0)
        self.assertEqual(self.hit(x, y), "order")
        self.roll(x, y, 120)
        self.assertTrue(self.item("widthGrip4").isVisible())
        QTest.qWait(500)
        self.assertTrue(self.item("widthGrip4").isVisible())
        QTest.mouseMove(self.win, QPoint(2, 2))
        self.assertFalse(self.item("widthGrip4").isVisible())

    def test_width_starts_on_the_painted_corners_in_both_finishes(self):
        c, f = self.controller, self.field
        c.useClassic(False)
        self.win.resize(1060, 744)
        c.placeSource(0, 3)
        for finish in ("solid", "retraced"):
            self.item("settings").click()
            QTest.qWait(40)
            self.item("finish-"+finish).click()
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.qWait(40)
            x, y = f.property("sx"), f.property("sy")
            scale = self.item("fieldPair").property("sizeFactor")
            for side in (-1, 1):
                corner = (x+side*7.3*scale, y+4.24*scale)
                self.assertEqual(self.hit(*corner), "spread", finish)
                angle = c.emitterAngle
                self.drag(f, *corner, side*4, 0)
                self.assertGreater(c.emitterAngle, angle)
                self.assertEqual(self.hit(x, y), "source")
            self.assertEqual(self.hit(x, y+23), "source")
            self.assertEqual(self.hit(x, f.height()/2-23), "focus")
            self.assertEqual(self.hit(x, (y+f.height()/2)/2), "order")

    def test_listener_triangle_unfolds_without_editing_either_width(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        c.preset = Preset(distance=3, width_order=.5, walls=(5.,), focus=0)
        c.changed.emit()
        QTest.qWait(50)
        apex = self.item("focusGrip")
        left, right = (self.item("widthGrip"+str(i)) for i in (2, 3))

        def point(mark):
            return mark.mapToScene(QPointF(3, 3)).toPoint()

        origin = f.mapToScene(QPointF(f.width()/2, f.height()/2)).toPoint()
        before = c.preset.document()
        self.assertFalse(apex.isVisible())
        QTest.mouseMove(self.win, origin)
        self.assertTrue(all(mark.isVisible() for mark in (apex, left, right)))
        rear = point(apex)
        self.assertEqual(rear.x(), origin.x())
        self.assertGreater(rear.y(), origin.y()+24)
        order = self.item("widthGrip4")
        self.assertLess(point(order).y(), origin.y())
        self.assertFalse(order.isVisible())
        self.assertEqual(point(left).y(), origin.y())
        self.assertEqual(point(right).y(), origin.y())
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, rear)
        far = rear+QPoint(0, 180)
        for dest in (far, rear, far):
            QTest.mouseMove(self.win, dest, 2)
            self.assertEqual(point(apex), dest)
            self.assertEqual(c.preset.document(), before | {"focus": float(dest == far)})
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, far)
        self.assertLess(point(left).y(), origin.y())
        self.assertEqual(point(left).y(), point(right).y())
        self.assertAlmostEqual(point(left).x()+point(right).x(), 2*origin.x(), delta=1)
        before = c.preset.document()
        start, peer = point(right), point(left)
        self.drag(right, 3, 3, 9, -5)
        self.assertEqual(point(apex), far)
        self.assertGreater(c.stereoWidth, .5)
        self.assertEqual(c.preset.document(), before | {"stereo_width": c.stereoWidth})
        self.assertGreater(point(right).x(), start.x())
        self.assertLess(point(left).x(), peer.x())
        self.assertLess(point(right).y(), start.y())
        self.assertEqual(point(left).y(), point(right).y())

    def test_direct_squares_follow_the_grab_and_can_be_regrabbed(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        self.choose_shape("pinwheel")
        finish = self.item("soundmapSurface").property("finishName")
        self.addCleanup(QSettings().setValue, "finish", finish)
        self.item("settings").click()
        self.item("finish-retraced").click()
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(40)
        grips = self.item("widthHandles")

        for span in (0, 245):
            f.setProperty("dragSpan", span)
            c.preset = Preset(distance=3, width_order=.5, walls=(5.,), focus=0)
            c.changed.emit()
            for index, param, target in ((1, "emitter_angle", "spread"), (3, "stereo_width", "stereo"),
                                          (4, "width_order", "order")):
                mark = self.item(f"widthGrip{index}")
                before = c.preset.document()
                rail = (grips.property("axis").toVariant() if index==4 else
                        grips.property("points").toVariant()[index])
                travel, angle = rail["travel"], rail["a"]
                length = 32 if index==4 else 60
                self.assertGreaterEqual(travel, 72 if index==4 else 160)
                direction = QPointF(math.cos(angle), math.sin(angle))
                delta = (direction*length).toPoint()
                start = mark.mapToScene(QPointF(4, 2)).toPoint()
                end = start+delta
                centre = mark.mapToScene(QPointF(3, 3))
                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
                self.assertEqual(f.property("adjusting"), target)
                self.assertEqual(c.preset.document(), before)
                QTest.mouseMove(self.win, end)
                expected = (delta.x()*direction.x()+delta.y()*direction.y())*direction
                self.assertLess((mark.mapToScene(QPointF(3, 3))-centre-expected).manhattanLength(), .01)
                QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, end)
                self.assertTrue(mark.isVisible())
                after = c.preset.document()
                self.assertGreater(after[param], before[param])
                self.assertEqual(after, before | {param: after[param]})

                QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, end)
                self.assertEqual(f.property("adjusting"), target)
                self.assertEqual(c.preset.document(), after)
                stop = end+(direction*260).toPoint()
                QTest.mouseMove(self.win, stop)
                limit = 180 if index==1 else 1
                self.assertEqual(c.preset.document()[param], limit)
                QTest.mouseMove(self.win, stop-direction.toPoint())
                self.assertLess(c.preset.document()[param], limit)
                QTest.mouseClick(self.win, Qt.RightButton, Qt.NoModifier, end)
                QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, end)
                self.assertEqual(c.preset.document(), after)

    def test_empty_width_track_leaves_the_floor_available(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        c.preset = Preset(distance=3, width_order=.5, walls=(5.,), focus=0, stereo_width=0)
        c.changed.emit()
        QTest.qWait(40)
        square = self.item("widthGrip3")
        empty = square.mapToItem(f, QPointF(3, 3))+QPointF(50, 0)
        self.assertEqual(self.hit(empty.x(), empty.y()), "orbit")
        p = f.mapToScene(empty).toPoint()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(self.win, p+QPoint(10, 0))
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p+QPoint(10, 0))
        self.assertNotEqual(f.property("yaw"), 0)
        self.assertEqual(c.stereoWidth, 0)

    def test_focus_square_and_crescent_agree_after_release_in_each_view(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        c.preset = Preset(distance=3, width_order=.5, walls=(5.,), focus=1)
        c.changed.emit()
        f.setProperty("dragSpan", 245)
        square = self.item("focusGrip")
        for tilt, yaw, outward in ((90, 0, QPoint(0, 1)), (45, 0, QPoint(0, 1)),
                                    (12, 0, QPoint(0, 1)), (12, 90, QPoint(-1, 0))):
            f.setProperty("tilt", tilt)
            f.setProperty("yaw", yaw)
            c.setFocus(1)
            QTest.qWait(30)
            start = square.mapToScene(QPointF(4, 3)).toPoint()
            end = start-outward*60
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
            self.assertEqual(f.property("adjusting"), "focus", (tilt, yaw, start))
            QTest.mouseMove(self.win, end)
            QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, end)
            self.assertAlmostEqual(c.focus, 1-60/180)
            self.assertTrue(square.isVisible())
            before = c.focus
            QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, end)
            self.assertEqual(f.property("adjusting"), "focus")
            QTest.mouseMove(self.win, end-outward*10)
            QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, end-outward*10)
            self.assertAlmostEqual(c.focus, before-10/180)
            before = c.focus
            self.drag(f, f.width()/2, f.height()/2, -outward.x()*10, -outward.y()*10)
            self.assertAlmostEqual(c.focus, before-10/245)

    def test_projected_focus_grip_keeps_precision_and_cancels(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        c.preset = Preset(width_order=.5, walls=(5.,), distance=3, focus=.75)
        c.changed.emit()
        f.setProperty("dragSpan", 200)
        apex, moon = self.item("focusGrip"), self.item("listener")
        before = c.preset.document()
        for tilt, yaw, delta in ((90, 0, QPoint(0, -40)), (45, 0, QPoint(0, -40)),
                                 (12, 0, QPoint(0, -40)), (12, 90, QPoint(40, 0))):
            f.setProperty("tilt", tilt)
            f.setProperty("yaw", yaw)
            QTest.qWait(15)
            self.assertEqual(moon.property("across") < 1, yaw == 90)
            self.assertEqual(moon.property("depth") < 1, tilt != 90 and yaw == 0)
            start = apex.mapToScene(QPointF(3, 3)).toPoint()
            QTest.mouseMove(self.win, start)
            self.assertTrue(apex.isVisible())
            for button, expected in ((Qt.RightButton, .70), (Qt.LeftButton, .75-40/180)):
                QTest.mousePress(self.win, button, Qt.NoModifier, start)
                QTest.mouseMove(self.win, start+delta, 5)
                self.assertEqual(f.property("adjusting"), "focus")
                self.assertAlmostEqual(c.focus, expected)
                QTest.keyClick(self.win, Qt.Key_Escape)
                QTest.mouseRelease(self.win, button, Qt.NoModifier, start+delta)
                self.assertEqual(c.preset.document(), before)
                self.assertEqual(apex.mapToScene(QPointF(3, 3)).toPoint(), start)
        c.useClassic(True)
        self.assertFalse(apex.isVisible())

    def test_compact_listener_and_source_keep_separate_targets_at_width_limits(self):
        c, f = self.controller, self.field
        self.win.resize(540, 480)
        QTest.qWait(50)
        expected = ["spread", "spread", "stereo", "stereo", "order", "focus"]
        marks = [self.item(f"widthGrip{i}") for i in range(5)] + [self.item("focusGrip")]
        for tilt, yaw, az, el in [(90, 0, 180, 0), (51, 39, 45, -51),
                                  (12, 90, 60, 0), (12, 0, -150, 0), (12, 0, -135, 0),
                                  (90, 0, -165, -90), (12, 0, 0, -12), (90, 38, -101, -17), (45, 161, -44, 27)]:
            f.setProperty("tilt", tilt)
            f.setProperty("yaw", yaw)
            for amount in (0, 1):
                c.preset = Preset(width_order=.5, walls=(5.,), azimuth=az, elevation=el,
                                  emitter_angle=180*amount, stereo_width=amount)
                c.changed.emit()
                for focus in (0, .25, 1):
                    c.setFocus(focus)
                    locations = [mark.mapToItem(f, QPointF(3, 3)) for mark in marks]
                    for i, (pt, target) in enumerate(zip(locations, expected)):
                        self.assertGreaterEqual(min(pt.x(), pt.y(), f.width()-pt.x(), f.height()-pt.y()), 10)
                        for peer in locations[:i]:
                            self.assertGreaterEqual(math.hypot((pt-peer).x(), (pt-peer).y()), 15)
                        self.assertEqual(self.hit(pt.x(), pt.y()), target, (tilt, yaw, az, amount, focus))
                    self.assertEqual(self.hit(f.property("sx"), f.property("sy")), "source")

    def test_independent_width_handles(self):
        c, f = self.controller, self.field
        self.win.resize(1080, 760)
        c.useClassic(False)
        c.placeSource(0, 3)
        QTest.qWait(40)

        def grip(index):
            mark = self.item("widthGrip"+str(index))
            point = mark.mapToItem(f, QPointF(mark.width()/2, mark.height()/2))
            return point.x(), point.y()

        for index, target, key, dx, dy in [
            (0, "spread", "emitter_angle", -8, 0), (1, "spread", "emitter_angle", 8, 0),
            (2, "stereo", "stereo_width", -6, 0), (3, "stereo", "stereo_width", 6, 0),
            (4, "order", "width_order", 0, 12)
        ]:
            x, y = grip(index)
            self.assertEqual(self.hit(x, y), target)
            before = c.preset.document()
            self.drag(f, x, y, dx, dy)
            after = c.preset.document()
            self.assertGreater(after.pop(key), before.pop(key))
            self.assertEqual(after, before)
            c.output.configure.assert_called_with(c.preset.scene_controls())

        # Outside the central marks width order stays available even
        # with coincident projections or a fully rotated camera.
        for size in ((580, 590), (780, 590), (1080, 760)):
            self.win.resize(*size)
            QTest.qWait(40)
            for tilt, yaw, el in [(51, 0, -51), (12, 0, 0), (90, 90, 0), (51, 170, 45)]:
                f.setProperty("tilt", tilt)
                f.setProperty("yaw", yaw)
                c.setPlacement(1, el)
                QTest.qWait(10)
                for i, target in enumerate(["spread", "spread", "stereo", "stereo", "order"]):
                    x, y = grip(i)
                    self.assertTrue(0 < x < f.width() and 0 < y < f.height())
                    self.assertEqual(self.hit(x, y), target, (size, tilt, yaw, i))
                self.assertEqual(self.hit(f.property("sx"), f.property("sy")), "source")

        c.setPlacement(1, 0)
        f.setProperty("yaw", 0)
        c.setStereoWidth(.5)
        c.setFocus(0)
        QTest.qWait(20)
        x, y = grip(3)
        point = f.mapToScene(QPointF(x, y)).toPoint()
        QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, point)
        QTest.mouseMove(self.win, point+QPoint(16, 0), 15)
        self.assertAlmostEqual(c.stereoWidth, .5+4/180)
        # A slow drag can leave the hit area. The squares still follow the value.
        QTest.mouseMove(self.win, point+QPoint(48, 28), 15)
        self.assertTrue(self.item("widthGrip3").isVisible())
        self.assertAlmostEqual(grip(3)[0]-x, 12, delta=.25)
        self.assertAlmostEqual(grip(3)[1], y)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, point)
        self.assertEqual(c.stereoWidth, .5)
        c.useClassic(True)
        self.assertFalse(self.item("widthHandles").isVisible())
        c.useClassic(False)
        c.useBinaural(False)
        self.assertFalse(self.item("widthHandles").isVisible())

    def test_width_order_slider(self):
        c = self.controller
        c.useClassic(False)
        slider = self.item("width orderSlider")
        for width in (580, 780, 1060):
            self.win.resize(width, 590)
            QTest.qWait(40)
            self.assertTrue(slider.isVisible())
            self.assertLess(slider.mapToScene(QPointF(0, slider.height())).y(),
                            self.item("transport").mapToScene(QPointF()).y())
        slider.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Right)
        self.assertAlmostEqual(c.widthOrder, .51)
        c.output.configure.assert_called_with(c.preset.scene_controls())
        self.open_setup()
        QTest.qWait(30)
        self.item("classic").click()
        self.assertFalse(slider.isVisible())
        self.item("classic").click()
        self.assertAlmostEqual(c.widthOrder, .51)
        c.useBinaural(False)
        self.assertFalse(slider.isVisible())

    def test_stereo_display_and_nudges_use_the_full_scale(self):
        c = self.controller
        c.useClassic(False)
        c.setStereoWidth(.74)
        QTest.qWait(30)
        entry = self.item("stereo widthEntry")
        self.assertEqual(entry.property("text"), "148")
        self.assertEqual(self.item("width orderSlider").property("to"), 100)
        entry.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Up)
        self.assertAlmostEqual(c.preset.stereo_width, .745)
        self.assertEqual(entry.property("text"), "149")

    def test_micro_size_grows_and_folds_every_sheet_without_moving_the_source(self):
        f, c = self.field, self.controller
        c.preset = Preset.listening()
        c.changed.emit()
        self.win.resize(950, 650)

        def lengths(face):
            pts = face["points"]
            return [math.dist(a, b) for a, b in zip(pts, pts[1:]+pts[:1])]

        wave = self.item("wavefronts")
        for shape in ("pocket", "sleeve", "pinwheel", "crossing"):
            self.choose_shape(shape)
            for width, height, tilt, yaw in ((580, 650, 90, 0), (1024, 730, 45, 0),
                                             (1024, 730, 12, 0), (580, 650, 12, 90),
                                             (1024, 730, 32, -137)):
                self.win.resize(width, height)
                f.setProperty("camera", QPointF(yaw, tilt))
                QTest.qWait(20)
                anchor = wave.property("origin")
                contacts = f.property("contacts").toVariant()
                previous_width = 0
                samples = {}
                for size in (2, 10, 30, 50, 30, 10, 2):
                    c.editWall(0, size/2, c.softness)
                    planes = f.property("planes").toVariant()
                    paper = f.property("paper").toVariant()
                    points = [pt for plane in planes for pt in plane["points"]]
                    self.assertTrue(all(0 <= x <= f.width() and 0 <= y <= f.height() for x, y in points),
                                    (shape, tilt, yaw, size))
                    self.assertEqual(anchor, wave.property("origin"))
                    self.assertEqual(contacts, f.property("contacts").toVariant())
                    if size in samples:
                        self.assertEqual(samples[size], (paper, planes))
                        continue
                    samples[size] = (paper, planes)
                    base = samples[2][0]
                    self.assertEqual(paper[0], base[0])
                    self.assertEqual(planes[0], samples[2][1][0])
                    seams = set()
                    for index, (face, reference) in enumerate(zip(paper, base)):
                        vertices = [tuple(pt) for pt in face["points"]]
                        if index:
                            self.assertIn((vertices[0], vertices[-1]), seams)
                        seams.update(zip(vertices, vertices[1:]+vertices[:1]))
                        for here, initial in zip(lengths(face), lengths(reference)):
                            self.assertAlmostEqual(here, initial, msg=(shape, tilt, yaw, size))
                    if tilt == 90:
                        width = max(x for x, y in points) - min(x for x, y in points)
                        self.assertGreater(width, previous_width, (shape, size))
                        previous_width = width

                # Returns meet material hinges, including beside the crossing's open edges.
                large_paper, large_planes = samples[50]
                hinges = [(view["points"][0], view["points"][-1])
                          for world, view in zip(large_paper[1:], large_planes[1:])
                          if world["points"][0][2] == world["points"][-1][2] == 0]
                for contact in contacts:
                    miss = min(math.dist(a, contact)+math.dist(contact, b)-math.dist(a, b)
                               for a, b in hinges)
                    self.assertAlmostEqual(miss, 0, msg=(shape, tilt, yaw, contact))

                # At a grazing angle the far hinges stand up as room grows.
                if tilt == 12:
                    small, large = samples[2][0], samples[50][0]
                    roots = [i for i, face in enumerate(small[1:], 1)
                             if all(p[2] == 0 for p in (face["points"][0], face["points"][-1]))]
                    far = max(roots, key=lambda i: small[i]["points"][0][1]+small[i]["points"][-1][1])
                    self.assertGreater(max(p[2] for p in large[far]["points"]),
                                       max(p[2] for p in small[far]["points"]))
                c.setReflectionDb(-18)
                c.setMap(.1, .1)
                self.assertEqual(planes, f.property("planes").toVariant())
                c.setReflectionDb(0)
                c.setMap(.5, 1)

    def test_linked_pointer_loop_tracks_one_turn_at_any_radius(self):
        f, c = self.field, self.controller
        self.win.resize(1024, 730)
        c.preset = Preset.listening()
        c.changed.emit()
        QTest.qWait(45)
        for yaw, tilt, el, scale, button in [
            (0, 90, 0, 1.8, Qt.LeftButton), (32, 45, 25, .65, Qt.LeftButton),
            (90, 12, 0, 1.3, Qt.LeftButton), (0, 90, 0, 1.8, Qt.RightButton),
        ]:
            f.setProperty("camera", QPointF(yaw, tilt))
            c.setPlacement(1, el)
            c.placeSource(-yaw, 1.2)
            start = f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint()
            radius = f.property("scaleUnit")*f.property("zoom")*f.property("reach")*math.cos(math.radians(el))
            vertical = radius*math.sin(math.radians(tilt))
            QTest.mousePress(self.win, button, Qt.NoModifier, start)
            self.assertEqual(f.property("adjusting"), "source")
            try:
                for deg in range(0, 361, 10):
                    t = math.radians(deg)
                    p = start + QPoint(round(radius*scale*math.sin(t)), round(vertical*(1-scale*math.cos(t))))
                    QTest.mouseMove(self.win, p, 1)
                    expected = deg/4 if button == Qt.RightButton else deg
                    error = math.remainder(c.placement[0]+yaw-expected, 360)
                    self.assertAlmostEqual(error, 0, delta=2, msg=(yaw, tilt, deg, c.placement))
                    self.assertEqual(c.placement[1:3], [el, 1.2])
            finally:
                QTest.mouseRelease(self.win, button, Qt.NoModifier, start)

    def test_sideways_wall_drag_changes_only_reflections(self):
        f, c = self.field, self.controller
        self.win.resize(1024, 730)
        c.preset = Preset.listening()
        c.changed.emit()
        QTest.qWait(40)
        waves = self.item("wavefronts")
        self.assertTrue(waves.property("reflecting"))
        before = c.preset.document()
        x, y = f.property("contacts").toVariant()[1]
        self.drag(f, x, y, 0, 40)
        level = c.reflectionDb
        self.assertGreater(level, 4)
        self.assertEqual(c.preset.document(), before | {"reflection_db": level})
        c.setReflectionDb(0)
        self.drag(f, x, y, 0, 40, Qt.RightButton)
        self.assertAlmostEqual(c.reflectionDb, level/4, delta=.1)
        c.setReflectionDb(0)
        p = f.mapToScene(QPointF(x, y)).toPoint()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(self.win, p+QPoint(0, -28))
        self.assertEqual(f.property("adjusting"), "reflections")
        self.assertTrue(self.item("reflectionsRow").property("linked"))
        self.assertLess(c.reflectionDb, 0)
        QTest.mouseMove(self.win, p+QPoint(-60, -28))
        self.assertEqual(c.boundaries[0], 5)
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p)
        self.assertEqual(c.preset.document(), before)
        self.drag(f, x, y, 32, 4)
        self.assertGreater(c.boundaries[0], 5)
        self.assertEqual(c.reflectionDb, 0)

    def test_linked_waves_ignore_legacy_mix_but_follow_stage(self):
        c = self.controller
        c.preset = Preset.listening()
        c.setMap(0, 0)
        waves = self.item("wavefronts")
        self.assertTrue(waves.property("reflecting"))
        for stage in ("reflections", "placement"):
            c.setStage(stage, False)
            self.assertFalse(waves.property("reflecting"))
            c.setStage(stage, True)
            self.assertTrue(waves.property("reflecting"))
        c.original()
        self.assertFalse(waves.property("reflecting"))
        c.original()
        c.setStage("scaled_room", False)
        self.assertFalse(waves.property("reflecting"))
        c.setMap(.5, 1)
        self.assertTrue(waves.property("reflecting"))

    def test_universal_opens_video_only_on_explicit_artist_activation(self):
        from PySide6.QtCore import QUrl, Slot
        from PySide6.QtGui import QDesktopServices
        from sleight.library import ARTISTS

        c = self.controller
        visits = []

        class Browser(QObject):
            @Slot(QUrl)
            def visit(self, url):
                visits.append((url.toString(), c.preset.matrix))

        browser = Browser()
        QDesktopServices.setUrlHandler("https", browser, "visit")
        self.addCleanup(QDesktopServices.unsetUrlHandler, "https")
        self.win.resize(540, 480)
        QTest.qWait(50)
        for name in ("Utada Hikaru", "universal"):
            self.item("presets").click()
            QTest.qWait(40)
            self.item("browse-artists").click()
            row = self.item("artist-"+name)
            row.forceActiveFocus()
            QTest.qWait(40)
            self.assertEqual(visits, [])
            QTest.mouseClick(self.win, Qt.LeftButton, Qt.NoModifier,
                             row.mapToScene(QPointF(row.width()/2, row.height()/2)).toPoint())
            QTest.qWait(50)
            self.assertEqual(c.preset.matrix, ARTISTS[name].matrix)
        self.assertEqual(visits, [("https://www.youtube.com/watch?v=dQw4w9WgXcQ", ARTISTS["universal"].matrix)])
        self.assertEqual((c.preset.matrix[6], c.preset.matrix[4]), (1.16, 65))

    def test_preset_catalog_scroll_and_switch_before_recall(self):
        from sleight.library import ARTISTS
        c = self.controller
        self.win.resize(540, 480)
        c.preset = Preset(start=7, length=9, whole=True).unified()
        c.changed.emit()
        before = c.preset.document()
        QTest.qWait(50)
        self.item("presets").click()
        QTest.qWait(30)
        self.assertEqual(self.item("factoryRoom").property("text"), "default")
        self.assertIsNone(self.item("pinAsField").property("background"))
        self.item("browse-effects").click()
        catalog, aim = self.item("presetCatalog"), self.item("presetPair")

        def check(name):
            QTest.qWait(30)
            row = self.win.activeFocusItem()
            self.assertEqual(row.property("text"), name)
            y = row.mapToItem(catalog, QPointF()).y()
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(y+row.height(), catalog.height()+.01)
            self.assertAlmostEqual(aim.property("focusY"), row.mapToItem(aim, QPointF(0, row.height()/2)).y(), delta=1)
            self.assertEqual(c.preset.document(), before)

        check(c.effectPresets[0])
        from PySide6.QtGui import QWheelEvent
        pt = catalog.mapToScene(QPointF(85, 80))
        QTest.mouseMove(self.win, pt.toPoint())
        check(c.effectPresets[2])
        for delta, index in ((-120, 3), (-120, 4), (120, 3)):
            self.app.sendEvent(self.win, QWheelEvent(
                pt, pt, QPoint(), QPoint(0, delta), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
            check(c.effectPresets[index])
        QTest.keyClick(self.win, Qt.Key_PageDown)
        check(c.effectPresets[3+round(catalog.height()/self.win.activeFocusItem().height())])
        QTest.keyClick(self.win, Qt.Key_Home)
        check(c.effectPresets[0])
        gutter = self.item("presetSkim")
        self.drag(gutter, 5, 16, 0, gutter.height()-16)
        check(c.effectPresets[-1])
        QTest.keyClick(self.win, Qt.Key_Right)
        check(c.artistPresets[0])
        QTest.keyClick(self.win, Qt.Key_End)
        check(c.artistPresets[-1])
        QTest.keyClick(self.win, Qt.Key_Left)
        check(c.effectPresets[-1])
        QTest.keyClick(self.win, Qt.Key_Home)
        check(c.effectPresets[0])
        QTest.keyClick(self.win, Qt.Key_Right)
        check(c.artistPresets[-1])
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertEqual(c.preset.matrix, ARTISTS[c.artistPresets[-1]].matrix)
        self.assertEqual((c.preset.start, c.preset.length, c.preset.whole), (7, 9, True))

    def test_effect_menu_recalls_scene_without_replacing_passage_or_pins(self):
        c = self.controller
        self.win.resize(540, 480)
        c.preset = Preset(start=7, length=9, whole=True)
        c.kept = [("shoegaze", Preset().document())]
        c.changed.emit()
        QTest.qWait(40)
        saved = c.named()
        scenes = set()
        for effect in c.effectPresets:
            self.item("presets").click()
            QTest.qWait(20)
            row = self.item("effect-"+effect)
            self.assertEqual(row.property("text"), effect)
            row.forceActiveFocus()
            self.assertTrue(self.item("listeningCue").property("text"))
            row.click()
            self.assertTrue(c.microRoom)
            self.assertTrue(self.item("sliderBank").isVisible())
            self.assertTrue(any(item.isVisible() and item.property("label")==c.presetControl(effect)
                                for item in self.item("sliderBank").childItems()), effect)
            self.assertEqual((c.preset.start, c.preset.length, c.preset.whole), (7, 9, True))
            self.assertEqual(c.named(), saved)
            self.assertEqual(Preset.read(c.preset.document()), c.preset)
            scenes.add(c.preset.scene_controls())
        self.assertEqual(len(scenes), len(c.effectPresets))
        self.item("presets").click()
        self.item("factoryRoom").click()
        from dataclasses import replace
        self.assertEqual(c.preset, replace(Preset.listening().unified(), start=7, length=9, whole=True))
        self.assertEqual(c.named(), saved)

    def test_wall_textures_render_without_changing_the_scene(self):
        c, f = self.controller, self.field
        c.preset = Preset.listening()
        c.changed.emit()
        before = c.preset.document()
        self.win.resize(540, 480)
        QTest.qWait(45)
        images = []
        initial = self.item("soundmapSurface").property("textureName")
        for name in ("stock", "selvedge", "dye", initial):
            self.item("settings").click()
            QTest.qWait(30)
            button = self.item("texture-"+name)
            self.assertLessEqual(button.mapToScene(QPointF(0, button.height())).y(), self.win.height())
            button.click()
            self.assertTrue(button.property("chosen"))
            QTest.keyClick(self.win, Qt.Key_Escape)
            QTest.qWait(50)
            top = f.mapToScene(QPointF()).toPoint()
            images.append(self.win.grabWindow().copy(top.x(), top.y(), int(f.width()), int(f.height())))
            self.assertEqual(c.preset.document(), before)
        self.assertNotEqual(images[0], images[1])
        self.assertNotEqual(images[1], images[2])
        self.assertNotEqual(images[0], images[2])

    def test_live_micro_size_drag_updates_one_projection_and_reverses(self):
        f, c = self.field, self.controller
        c.preset = Preset.listening()
        c.live_job = MagicMock()
        self.addCleanup(setattr, c, "live_job", None)
        c.live_device = "example"
        c.changed.emit()
        self.win.resize(1024, 730)
        f.setProperty("tilt", 45)
        QTest.qWait(45)
        slider = self.item("room sizeSlider")
        start = slider.mapToScene(QPointF(15, slider.height()/2)).toPoint()
        before = f.property("planes").toVariant()
        events = []
        f.layersChanged.connect(lambda: events.append("layer"))
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(self.win, start+QPoint(20, 0))
        QTest.qWait(30)
        for dx in (55, 110, 55):
            events.clear()
            c.live_job.write.reset_mock()
            previous = f.property("planes").toVariant()
            QTest.mouseMove(self.win, start+QPoint(dx, 0))
            QTest.qWait(15)
            self.assertNotEqual(f.property("planes").toVariant(), previous)
            self.assertEqual(events, ["layer"])
            c.live_job.write.assert_called_once()
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, start)
        self.assertEqual(f.property("planes").toVariant(), before)

    def test_micro_room_and_legacy_switch_preserve_widths(self):
        c = self.controller
        c.preset = Preset.listening()
        c.changed.emit()
        self.win.resize(960, 720)
        QTest.qWait(50)
        self.assertTrue(c.microRoom)
        self.assertTrue(self.item("room sizeRow").isVisible())
        self.assertFalse(self.item("distanceRow").isVisible())
        self.assertFalse(self.item("wall distanceRow").isVisible())
        c.setWidthOrder(.73)
        c.setStereoWidth(.81)
        c.setEmitterAngle(136)
        c.placeSource(-35, 6)
        self.assertEqual(c.placement[:3], [-35, 0, 1.2])
        self.field.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Right)
        self.assertEqual(self.item("room sizeRow").property("amount"), 11)
        QTest.keyClick(self.win, Qt.Key_Down)
        self.assertEqual(c.reflectionDb, -1)
        before = c.preset.document()
        self.open_setup()
        self.item("distanceTiming").click()
        self.assertFalse(c.microRoom)
        self.assertTrue(self.item("wall distanceRow").isVisible())
        self.item("microTiming").click()
        self.assertTrue(c.microRoom)
        self.assertEqual(c.preset.document(), before)
        QTest.keyClick(self.win, Qt.Key_Escape)
        for name in ("3D width", "stereo width", "width order"):
            self.assertTrue(self.item(name+"Row").isVisible())

    def test_setup_stages_and_linked_size_keep_independent_values(self):
        c = self.controller
        c.preset = Preset(width_order=.5, walls=(5.,))
        c.changed.emit()
        self.win.resize(540, 480)
        QTest.qWait(45)
        self.open_setup()

        def enter(name, value):
            entry = self.item(name+"Entry")
            entry.forceActiveFocus()
            entry.selectAll()
            for digit in value:
                QTest.keyClick(self.win, ord(digit))
            QTest.keyClick(self.win, Qt.Key_Return)

        enter("room size", "50")
        self.assertEqual(c.boundaries[:6], [25.]*6)
        enter("reflection level", "-12.4")
        self.item("scaledTiming").click()
        self.item("head-orbit").click()
        self.assertEqual((c.head, c.scaledRoom, c.reflectionDb), ("orbit", True, -12.4))
        self.item("stage-placement").click()
        self.assertFalse(self.item("stage-reflections").property("chosen"))
        self.assertTrue(c.reflectionsOn)
        self.item("stage-placement").click()
        self.assertTrue(self.item("stage-reflections").property("chosen"))
        self.item("stage-reflections").click()
        self.item("stage-placement").click()
        self.item("stage-widening").click()
        self.assertEqual(c.preset.scene_controls(), (-1, 0., 0))
        self.assertFalse(c.reflectionsOn)
        self.assertEqual(c.reflectionDb, -12.4)
        for name in ("placement", "widening", "reflections"):
            self.item("stage-"+name).click()
        self.assertEqual(c.preset.scene_controls()[:3], (-3, 1, -12.4))
        QTest.keyClick(self.win, Qt.Key_Escape)
        QTest.qWait(40)
        enter("stereo width", "129.821")
        enter("low bypass", "20000")
        self.assertAlmostEqual(c.stereoWidth, .649105)
        self.assertEqual(c.cutoff, 20000)

    def test_right_click_latches_mono_without_changing_saves(self):
        c = self.controller
        c.audio = {"dry": object(), "scene": object()}
        c.changed.emit()
        QTest.qWait(30)
        button = self.item("mono")
        p = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
        saved = c.export_mix()
        QTest.mouseClick(self.win, Qt.RightButton, Qt.NoModifier, p)
        self.assertTrue(c.monoLatched and c.output.monitor.held)
        self.item("soundmapSurface").setProperty("hostActive", False)
        self.assertTrue(c.mono)
        self.assertEqual(c.export_mix(), saved)
        QTest.mouseClick(self.win, Qt.RightButton, Qt.NoModifier, p)
        self.assertFalse(c.monoLatched or c.mono)
        button.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_M)
        self.assertTrue(c.mono)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertFalse(c.mono)

    def test_mono_only_follows_the_hold_and_releases_on_deactivation(self):
        c = self.controller
        c.audio = {"dry": object(), "scene": object()}
        c.changed.emit()
        QTest.qWait(30)
        button = self.item("mono")
        p = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
        saved = c.export_mix()
        QTest.mousePress(self.win, Qt.LeftButton, Qt.NoModifier, p)
        self.assertTrue(c.mono and c.output.monitor.held)
        self.assertEqual(c.export_mix(), saved)
        QTest.mouseRelease(self.win, Qt.LeftButton, Qt.NoModifier, p)
        self.assertFalse(c.mono or c.output.monitor.held)
        button.forceActiveFocus()
        QTest.keyPress(self.win, Qt.Key_Space)
        self.assertTrue(c.mono)
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertFalse(c.mono)
        QTest.keyRelease(self.win, Qt.Key_Space)
        c.live_job = MagicMock()
        c.live_device = None
        c.changed.emit()
        QTest.qWait(30)
        button.forceActiveFocus()
        QTest.keyPress(self.win, Qt.Key_Space)
        self.assertTrue(c.mono)
        self.item("soundmapSurface").setProperty("hostActive", False)
        self.assertFalse(c.mono)
        QTest.keyRelease(self.win, Qt.Key_Space)
        messages = [json.loads(call.args[0])["mono"] for call in c.live_job.write.call_args_list]
        self.assertEqual(messages, [True, False])
        c.live_job = None

    def test_playback_and_export_bookend_the_hint_without_moving(self):
        names = ("transport", "startRow", "loopRow", "mono", "original", "saveAudio")
        items = [self.item(name) for name in names]
        hint = self.item("fieldHint")

        def left(item):
            return item.mapToScene(QPointF()).x()

        for width in (540, 752, 1119, 1120, 1240):
            self.win.resize(width, 640)
            QTest.qWait(45)
            for a, b in zip(items, items[1:]):
                self.assertLessEqual(left(a)+a.width(), left(b))
            self.assertLessEqual(left(items[-1])+items[-1].width(), width)
            if width >= 1120:
                self.assertGreaterEqual(left(hint), left(items[2])+items[2].width())
                self.assertLessEqual(left(hint)+hint.width(), left(items[3]))
            else:
                self.assertLess(hint.mapToScene(QPointF(0, hint.height())).y(),
                                items[0].mapToScene(QPointF()).y())
            positions = list(map(left, items))
            self.controller.setPassage(86400, 0)
            QTest.qWait(25)
            self.assertEqual(self.item("loopEntry").property("text"), "all")
            self.assertEqual(list(map(left, items)), positions)
            self.controller.setPassage(0, 6)

    def test_save_squares_join_on_confirmation_and_hold_their_target(self):
        c = self.controller
        self.win.resize(540, 480)
        mark, button = self.item("saveMark"), self.item("saveAudio")
        c.audio = {"dry": object(), "scene": object()}
        c.gains = c.plain = {"dry": 1., "scene": 1.}
        c.changed.emit()
        QTest.qWait(40)

        def bounds():
            return button.mapToScene(QPointF()), button.width(), button.height()

        def confirm():
            c.written_mix = c.export_mix()
            c.changed.emit()
            c.audioSaveConfirmed.emit()

        initial = bounds()
        self.assertEqual(mark.property("done"), 0)
        self.assertEqual(mark.property("phase"), -1)
        self.win.setProperty("reduced", False)
        QTest.qWait(160)
        self.assertGreaterEqual(mark.property("phase"), 0)
        confirm()
        phase = mark.property("phase")
        QTest.qWait(70)
        self.assertTrue(0 < mark.property("done") < 1)
        self.assertEqual(mark.property("phase"), phase)
        self.assertEqual(bounds(), initial)
        c.match()
        self.assertEqual(mark.property("done"), 0)
        c.match()
        self.assertEqual(mark.property("done"), 1)
        c.match()
        confirm()
        QTest.qWait(300)
        self.assertEqual(mark.property("done"), 1)
        self.win.setProperty("reduced", True)
        c.match()
        confirm()
        self.assertEqual(mark.property("done"), 1)
        self.assertEqual(bounds(), initial)
        for edit in (lambda: c.setMap(c.breadth, .83),
                     lambda: c.setSoftness(.83),
                     lambda: c.setPlacement(0, 83)):
            c.gesture(True)
            edit()
            self.assertFalse(mark.property("saved"))
            c.cancelGesture()
            self.assertTrue(mark.property("saved"))

    def test_head_loop_all_and_save_audio_controls(self):
        c = self.controller
        save = self.item("saveAudio")
        self.assertFalse(save.property("enabled"))
        c.audio = {"dry": __import__("numpy").zeros((4, 2), "f4"), "scene": __import__("numpy").zeros((4, 2), "f4")}
        c.gains = c.plain = {"dry": 1., "scene": 1.}
        c.changed.emit()
        self.assertTrue(save.property("enabled"))
        c.saver = object()
        c.changed.emit()
        self.assertFalse(save.property("enabled"))
        self.assertTrue(c.note.startswith("saving audio"))
        c.saver = None
        entry = self.item("loopEntry")
        entry.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClick(self.win, Qt.Key_0)
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertTrue(c.wholeSong)
        self.field.forceActiveFocus()
        self.assertEqual(entry.property("text"), "all")
        c.output.song.assert_called()
        # Moving the start keeps the song playing to its end.
        start = self.item("startEntry")
        start.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Up)
        self.assertEqual(c.start, 1)
        self.assertTrue(c.wholeSong)
        entry.forceActiveFocus()
        QTest.keyClick(self.win, Qt.Key_Up)
        self.assertFalse(c.wholeSong)
        self.assertEqual(c.length, 1)
        self.open_setup()
        QTest.qWait(30)
        heads = self.item("heads")
        self.assertTrue(heads.isVisible())
        self.item("head-d2").click()
        self.assertEqual(c.preset.head, "d2")
        self.assertTrue(self.item("head-d2").property("chosen"))
        c.useBinaural(False)
        self.assertFalse(heads.isVisible())

    # One rule for the mouse: drag a thing to move it, roll on it to change its
    # third quality, use the right button to do either slowly, double-click to
    # put it back.

    def roll(self, x, y, delta, buttons=Qt.NoButton):
        from PySide6.QtGui import QWheelEvent
        p = self.field.mapToScene(QPointF(x, y))
        event = QWheelEvent(p, p, QPoint(), QPoint(0, delta), buttons, Qt.NoModifier, Qt.ScrollUpdate, False)
        QGuiApplication.sendEvent(self.win, event)
        self.assertTrue(event.isAccepted())

    def spot(self, target):
        f = self.field
        for row in range(2, 22):
            for column in range(2, 40):
                x, y = f.width()*column/41, f.height()*row/23
                if self.hit(x, y) == target:
                    return x, y
        self.fail(target)

    def test_wheel_works_on_what_is_under_the_pointer(self):
        f, c = self.field, self.controller
        initial = self.item("soundmapSurface").property("shapeName")
        self.win.resize(1060, 690)
        QTest.qWait(40)
        try:
            for shape in ("pocket", "pinwheel"):
                self.choose_shape(shape)
                c.preset = Preset()
                c.changed.emit()
                QTest.qWait(20)
                wall, floor = self.spot("walls"), self.spot("orbit")
                source = f.property("sx"), f.property("sy")
                crescent = f.width()/2, f.height()/2
                self.assertEqual(self.hit(*source), "source")
                self.assertEqual(self.hit(*crescent), "focus")
                self.hit(*wall)
                self.roll(*wall, 120)
                self.assertAlmostEqual(c.softness, .05, msg=shape)
                self.assertEqual(c.placement[1], 0)
                self.hit(*crescent)
                self.roll(*crescent, -240)
                self.assertAlmostEqual(c.focus, .96)
                self.hit(*source)
                self.roll(*source, 120)
                self.assertEqual(c.placement[1], 3)
                self.hit(*floor)
                self.roll(*floor, -120)
                self.assertEqual(c.placement[1], 0)
                self.assertEqual(f.property("yaw"), 0)
                # Half a detent never lands on a different control.
                self.hit(*wall)
                self.roll(*wall, 60)
                self.hit(*crescent)
                self.roll(*crescent, 60)
                self.assertAlmostEqual(c.softness, .05)
                self.assertAlmostEqual(c.focus, .96)
                self.roll(*crescent, 30)
                self.roll(*crescent, 30)
                self.assertAlmostEqual(c.focus, .98)
                self.assertAlmostEqual(c.softness, .05)
                # Hold right and roll: one point of focus, one degree of height.
                # A slip of the hand during the hold moves nothing else.
                for (x, y), value, delta, step in ((crescent, lambda: c.focus, -120, -.01),
                                                   (floor, lambda: c.placement[1], 120, 1)):
                    p = f.mapToScene(QPointF(x, y)).toPoint()
                    start, document = value(), c.preset.document()
                    QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, p)
                    self.roll(x, y, delta, Qt.RightButton)
                    self.assertAlmostEqual(value(), start+step)
                    QTest.mouseMove(self.win, p+QPoint(30, 40), 5)
                    self.assertAlmostEqual(value(), start+step)
                    self.assertEqual(f.property("yaw"), 0)
                    self.assertEqual(f.property("tilt"), 90)
                    QTest.keyClick(self.win, Qt.Key_Escape)
                    QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, p+QPoint(30, 40))
                    self.assertEqual(c.preset.document(), document)
                    self.assertFalse(c.gesturing)
        finally:
            self.choose_shape(initial)

    def test_wings_follow_output_and_audition_only_while_held(self):
        f,c = self.field,self.controller
        c.preset = Preset.listening()
        c.output.playing = True
        c.useBinaural(False)
        QTest.qWait(40)
        w = self.item("stereoWings")
        self.assertTrue(w.isVisible())
        self.assertFalse(self.item("wavefronts").isVisible())
        for sign in (-1,1):
            c.waveFrame.emit([.1,0.,0.,.2,float(sign),.5])
            self.assertEqual(w.property("leftLevel" if sign==1 else "rightLevel"),0.)
            self.assertAlmostEqual(w.property("rightLevel" if sign==1 else "leftLevel"),.2*math.sqrt(2))
            self.assertEqual(w.property("separation"),.5)
            self.assertEqual(w.property("phase"),0)
        self.assertEqual(w.property("correlation"),"—")
        for balance,side,expected in [(0,0,"+1.00"),(0,1,"−1.00"),(.6,.3,"+0.50")]:
            c.waveFrame.emit([.1,0.,0.,.2,balance,side])
            self.assertEqual(w.property("correlation"),expected)
        center = f.mapToScene(QPointF(f.width()/2, f.property("earY"))).toPoint()
        before = c.preset.document()
        for escape in (False,True):
            QTest.mousePress(self.win,Qt.LeftButton,Qt.NoModifier,center)
            self.assertTrue(c.mono)
            if escape:
                QTest.keyClick(self.win,Qt.Key_Escape)
                self.assertFalse(c.mono)
            QTest.mouseRelease(self.win,Qt.LeftButton,Qt.NoModifier,center)
            self.assertFalse(c.mono)
            self.assertEqual(before,c.preset.document())
        c.output.playing = False
        c.changed.emit()
        self.assertEqual(w.property("rightLevel"),0.)

    def test_wing_pull_reversal_and_effect_recall(self):
        f,c = self.field,self.controller
        c.preset = Preset.listening()
        c.useBinaural(False)
        QTest.qWait(40)
        w = self.item("stereoWings")
        for sign in (-1,1):
            x = f.width()/2+sign*w.property("reach")*.86
            y = f.height()*.43
            self.assertEqual(self.hit(x,y),"wing")
            p = f.mapToScene(QPointF(x,y)).toPoint()
            QTest.mousePress(self.win,Qt.LeftButton,Qt.NoModifier,p)
            QTest.mouseMove(self.win,p+QPoint(sign*35,0),15)
            self.assertGreater(c.matrix[0],1)
            QTest.mouseMove(self.win,p-QPoint(sign*35,0),15)
            self.assertLess(c.matrix[0],1)
            QTest.keyClick(self.win,Qt.Key_Escape)
            QTest.mouseRelease(self.win,Qt.LeftButton,Qt.NoModifier,p)
            self.assertEqual(c.matrix[0],1)
        self.drag(f,x,y,40,0)
        self.assertGreater(c.matrix[0],1)
        self.assertEqual(c.preset.walls,(5.,))
        self.assertEqual(c.room,1.)
        c.pin(1)
        saved = c.preset.document()
        choices = set()
        for effect in c.effectPresets:
            c.recallEffect(effect)
            self.assertFalse(c.binaural)
            choices.add(c.preset.scene_controls())
        self.assertEqual(len(choices),len(c.effectPresets))
        c.recall(1)
        self.assertEqual(saved,c.preset.document())

    def test_stereo_rows_and_reduced_motion_reversal(self):
        c = self.controller
        c.preset = Preset.listening()
        self.win.setProperty("reduced",False)
        c.useBinaural(False)
        QTest.qWait(65)
        c.useBinaural(True)
        QTest.qWait(35)
        c.useBinaural(False)
        self.win.setProperty("reduced",True)
        QTest.qWait(25)
        self.assertEqual(self.field.property("unfolding"),1)
        for width,height in ((540,480),(720,610),(940,690),(1024,790),(1200,900)):
            self.win.resize(width,height)
            QTest.qWait(35)
            bank = self.item("sliderBank")
            self.assertLessEqual(bank.height(),bank.parentItem().height())
            for index,label in enumerate(("width","center","sides","balance","bass focus","low width","mid width","high width")):
                slider = self.item(label+"Slider")
                self.assertTrue(slider.isVisible())
                self.assertLess(slider.mapToScene(QPointF(0,slider.height())).y(),self.item("transport").mapToScene(QPointF()).y())
                slider.forceActiveFocus()
                before = c.matrix[index]
                QTest.keyClick(self.win,Qt.Key_Right)
                self.assertGreater(c.matrix[index],before,label)
        c.useBinaural(True)
        self.assertFalse(self.item("widthSlider").isVisible())

    def test_wing_pinch_and_escape(self):
        f,c = self.field,self.controller
        c.preset = Preset.listening()
        c.useBinaural(False)
        QTest.qWait(50)
        device = QTest.createTouchDevice()
        center = f.mapToScene(QPointF(f.width()/2,f.height()/2)).toPoint()
        touch = QTest.touchEvent(self.win,device,False)

        def move(method,v):
            method(0,center-QPoint(v,0),self.win)
            method(1,center+QPoint(v,0),self.win)
            touch.commit()
            QTest.qWait(25)

        for abort in (True,False):
            move(touch.press,110)
            for v in (90,75,50):
                move(touch.move,v)
            self.assertLess(c.matrix[0],1)
            if abort:
                QTest.keyClick(self.win,Qt.Key_Escape)
            move(touch.move,130)
            move(touch.release,130)
            if abort:
                self.assertEqual(c.matrix[0],1)
            else:
                self.assertGreater(c.matrix[0],1)
            self.assertFalse(c.gesturing)
            self.assertEqual(c.preset.walls,(5.,))

    def test_wheel_in_stereo_pan(self):
        f, c = self.field, self.controller
        c.useBinaural(False)
        QTest.qWait(20)
        source = f.property("sx"), f.property("sy")
        for x, y in ((f.width()/2, f.height()/2), (40, 40), (f.width()*.9, f.height()*.8)):
            self.assertEqual(self.hit(x, y), "walls")
        self.roll(40, 40, 240)
        self.assertAlmostEqual(c.softness, .1)
        self.assertEqual(self.hit(*source), "source")
        self.roll(*source, 120)
        self.assertAlmostEqual(c.position, .02)
        self.assertAlmostEqual(c.softness, .1)

    def test_double_click_puts_each_thing_back_in_one_render(self):
        f, c = self.field, self.controller
        self.win.resize(1060, 690)
        QTest.qWait(40)
        c.source = "test.wav"
        with patch("sleight.controller.QProcess") as process:
            def edited():
                c.placeSource(70, 3)
                c.setPlacement(1, 30)
                c.setMap(.8, .3)
                c.setSoftness(.4)
                c.setFocus(.6)
                f.setProperty("yaw", 40)
                f.setProperty("tilt", 80)
                if c.job is not None:
                    c.temp.cleanup()
                c.job, c.pending = None, False
                process.reset_mock()
                QTest.qWait(10)
            for target, check in (
                    ("source", lambda: c.placement[:3] == [0, 0, 1.2] and c.breadth == .8 and c.focus == .6),
                    ("walls", lambda: (c.breadth, c.room, c.softness) == (.5, 1, 0) and c.placement[0] == 70),
                    ("focus", lambda: c.focus == 1 and c.softness == .4 and c.placement[0] == 70)):
                edited()
                x, y = (f.property("sx"), f.property("sy")) if target == "source" else \
                       (f.width()/2, f.height()/2) if target == "focus" else self.spot("walls")
                self.assertEqual(self.hit(x, y), target)
                QTest.mouseDClick(self.win, Qt.LeftButton, Qt.NoModifier, f.mapToScene(QPointF(x, y)).toPoint())
                QTest.qWait(10)
                self.assertTrue(check(), target)
                self.assertFalse(c.gesturing)
                self.assertEqual(process.return_value.start.call_count, 1, target)
                self.assertFalse(c.pending)
                self.assertEqual((f.property("yaw"), f.property("tilt")), (40, 80))
            # The open floor resets the view and changes no sound.
            edited()
            document = c.preset.document()
            x, y = self.spot("orbit")
            QTest.mouseDClick(self.win, Qt.LeftButton, Qt.NoModifier, f.mapToScene(QPointF(x, y)).toPoint())
            QTest.qWait(10)
            self.assertEqual((f.property("yaw"), f.property("tilt")), (0, 90))
            self.assertEqual(c.preset.document(), document)
            process.return_value.start.assert_not_called()
            # Middle clicks still cycle views, even in quick succession.
            QTest.mouseDClick(self.win, Qt.MiddleButton, Qt.NoModifier, f.mapToScene(QPointF(x, y)).toPoint())
            QTest.qWait(10)
            self.assertEqual(f.property("tilt"), 12)
            self.assertEqual(c.preset.document(), document)
            if c.job is not None:
                c.temp.cleanup()
            c.job = None
        c.source = ""
        # Stereo pan centres the source.
        c.useBinaural(False)
        c.setScene(0, .5)
        QTest.mouseDClick(self.win, Qt.LeftButton, Qt.NoModifier,
                          f.mapToScene(QPointF(f.property("sx"), f.property("sy"))).toPoint())
        self.assertEqual(c.position, 0)
        self.assertFalse(c.gesturing)

    def test_overlap_aims_at_the_nearer_mark_and_a_resting_hand_rolls_slowly(self):
        f, c = self.field, self.controller
        self.win.resize(810, 692)
        c.setPlacement(1, -f.property("tilt"))
        QTest.qWait(40)
        cx, cy, sx, sy = f.width()/2, f.height()/2, f.property("sx"), f.property("sy")
        self.assertLess(math.hypot(sx-cx, sy-cy), 26)
        self.assertEqual(self.hit(sx, sy), "source")
        self.assertEqual(self.hit(cx, cy+16), "focus")
        self.roll(cx, cy+16, -120)
        self.assertAlmostEqual(c.focus, .98)
        self.assertEqual(c.placement[1], -f.property("tilt"))
        c.setPlacement(1, 0)
        QTest.qWait(20)
        # A pixel or two of slip during a right hold still rolls one step.
        for (x, y), value, delta, step in (((cx, cy), lambda: c.focus, -120, -.01),
                                           ((f.property("sx"), f.property("sy")), lambda: c.placement[1], 120, 1)):
            p = f.mapToScene(QPointF(x, y)).toPoint()
            start, document = value(), c.preset.document()
            QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, p)
            QTest.mouseMove(self.win, p+QPoint(2, 1), 2)
            self.roll(x+2, y+1, delta, Qt.RightButton)
            # The slip's own edit goes back to the press; only the roll stays.
            self.assertAlmostEqual(value(), start+step)
            QTest.mouseMove(self.win, p+QPoint(40, 30), 5)
            self.assertAlmostEqual(value(), start+step)
            QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, p+QPoint(40, 30))
            self.assertFalse(c.gesturing)
            changed = {k for k in document if document[k] != c.preset.document()[k]}
            self.assertEqual(changed, {"focus"} if (x, y) == (cx, cy) else {"elevation"})
        # A slip on a wall or the floor leaves breadth, room and the camera at the press.
        for (x, y), names in ((self.spot("walls"), {"softness"}), (self.spot("orbit"), {"elevation"})):
            p = f.mapToScene(QPointF(x, y)).toPoint()
            document, view = c.preset.document(), (f.property("yaw"), f.property("tilt"))
            QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, p)
            QTest.mouseMove(self.win, p+QPoint(3, -2), 2)
            # Send the wheel at the same pixel as the mouse move.
            slip = f.mapFromScene(QPointF(p+QPoint(3, -2)))
            self.roll(slip.x(), slip.y(), 120, Qt.RightButton)
            QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, p+QPoint(3, -2))
            after = c.preset.document()
            self.assertEqual({k for k in document if document[k] != after[k]}, names)
            self.assertEqual((f.property("yaw"), f.property("tilt")), view)
        # Further away the drag keeps the wheel off its values.
        p = f.mapToScene(QPointF(cx, cy)).toPoint()
        QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, p)
        QTest.mouseMove(self.win, p+QPoint(0, 20), 5)
        moved = c.focus
        self.roll(cx, cy+20, -120, Qt.RightButton)
        self.assertEqual(c.focus, moved)
        QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, p+QPoint(0, 20))

    def test_hints_speak_the_rule_and_hide_modifiers(self):
        f, c = self.field, self.controller
        hint = self.item("fieldHint")
        words = ("shift", "ctrl", "alt-", "alt ", "middle", "modifier")
        def read():
            text = hint.property("text")
            self.assertFalse(any(w in text.lower() for w in words), text)
            for name in ("Esc", "V"):
                text = text.replace(name, "")
            self.assertEqual(text, text.lower())
            return hint.property("text")
        for width, height in ((1120, 690), (1060, 690), (580, 590)):
            self.win.resize(width, height)
            QTest.qWait(40)
            seen = {}
            for target in ("source", "walls", "focus", "orbit"):
                x, y = self.spot(target) if target in ("walls", "orbit") else \
                       (f.property("sx"), f.property("sy")) if target == "source" else (f.width()/2, f.height()/2)
                self.hit(x, y)
                seen[target] = read()
                self.assertIn("double-click resets", seen[target])
                self.assertFalse(hint.property("truncated"), (width, seen[target]))
            self.assertIn("roll for height", seen["source"])
            self.assertIn("roll for softness", seen["walls"])
            self.assertIn("drag or roll for focus", seen["focus"])
            self.assertIn("turn the view", seen["orbit"])
            p = f.mapToScene(QPointF(*self.spot("walls"))).toPoint()
            QTest.mousePress(self.win, Qt.RightButton, Qt.NoModifier, p)
            self.assertIn("slowly", read())
            self.assertIn("other button undoes", read())
            QTest.mouseRelease(self.win, Qt.RightButton, Qt.NoModifier, p)
        c.useBinaural(False)
        QTest.qWait(20)
        self.hit(40, 40)
        self.assertIn("roll for softness", read())
        self.hit(f.property("sx"), f.property("sy"))
        self.assertIn("drag or roll for pan", read())
        self.assertFalse(hint.property("truncated"))
        self.item("guideButton").click()
        QTest.qWait(40)
        text = self.item("gestureCaption").property("text")
        self.assertIn("Double-click", text)
        self.assertIn("Double-click", self.item("gestureCaption").property("text"))
        self.assertIn("right button", text)
        self.assertFalse(any(w in text.lower() for w in words), text)
        self.assertLessEqual(text.count(". "), 3)

    def test_modifiers_and_middle_button_still_work_untaught(self):
        f, c = self.field, self.controller
        self.drag(f, 80, 80, 0, -60, Qt.LeftButton, Qt.ShiftModifier)
        self.assertGreater(c.placement[1], 0)
        self.drag(f, 80, 80, 0, 60, Qt.LeftButton, Qt.ControlModifier)
        self.assertLess(c.focus, 1)
        self.drag(f, 80, 80, 0, -60, Qt.LeftButton, Qt.AltModifier)
        self.assertGreater(c.cutoff, 0)
        before = c.preset.document()
        self.drag(f, f.property("sx"), f.property("sy"), 50, 0, Qt.MiddleButton)
        self.assertNotEqual(f.property("yaw"), 0)
        self.assertEqual(c.preset.document(), before)
