"""Exercise the packaged native entry point, including real passage rendering."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def attach(app):
    from PySide6.QtCore import QTimer, Qt, QPoint, QUrl
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel
    from sleight.app import build_revision
    from sleight.paper.window import Window

    assert isinstance(app, QApplication)
    assert not any(w.isVisible() for w in app.topLevelWidgets())

    def inspect():
        window = next(w for w in app.topLevelWidgets() if isinstance(w, Window))
        c = window.c
        assert c.trial and not c.captureAllowed
        stamp = window.statusBar().findChild(QLabel, "trialRevision")
        assert stamp.isVisible() and stamp.toolTip() == build_revision()
        assert stamp.text() in window.windowTitle()
        assert not window.windowIcon().isNull()
        assert app.desktopFileName() == "sleight-trial"
        assert "PySide6.QtQuickWidgets" not in sys.modules
        for _ in range(400):
            if not c.working:
                break
            QTest.qWait(20)
        assert c.canPlay and not c.working, c.problem
        initial = c.preset.document()
        view = window.stage

        def click(name):
            QTest.mouseClick(window.buttons[name], Qt.LeftButton)
            QTest.qWait(245)

        def grip(name):
            return next(q.toPoint() for q, g in view.hits if g.id == name)

        def sweep(name, delta, button=Qt.LeftButton):
            pt = grip(name)
            QTest.mousePress(view, button, Qt.NoModifier, pt)
            QTest.mouseMove(view, pt + delta, 15)
            assert c.gesturing and c.preset.document() != initial, name
            QTest.keyClick(view, Qt.Key_Escape)
            QTest.mouseRelease(view, button, Qt.NoModifier, pt + delta)
            QTest.qWait(30)
            assert not c.gesturing and initial == c.preset.document(), name

        desk = window.centralWidget()
        outside = ("source", "fold", "view", "all", "guide", "controls", "setup", "close", "play", "start", "loop")
        outside += ("mono", "original", "save audio")

        def structure():
            # Nothing lives beside the paper. Each control outside the
            # leaves sits on a strip of the structure and takes its click.
            assert desk.layout() is None and window.sheet.parentWidget() is desk
            strips = (desk.source, desk.nav, desk.time, desk.listen, desk.status, *desk.tools)
            for b in [window.buttons[key] for key in outside] + [window.note]:
                assert b.isVisible() and b.parentWidget() in strips, b.objectName()
                assert desk.rect().contains(b.parentWidget().geometry()), b.objectName()
                assert desk.childAt(b.mapTo(desk, b.rect().center())) is b, b.objectName()
            assert window.note.text()
            for upper, lower in ((desk.source, desk.nav), (desk.time, desk.listen)):
                assert upper.geometry().bottom() < lower.y()
            assert desk.nav.geometry().bottom() < window.sheet.y()
            assert desk.time.y() > window.sheet.geometry().bottom()
            return [strip.geometry() for strip in (*desk.tools, desk.status)]

        structure()
        mono = window.buttons["mono"]
        QTest.mousePress(mono, Qt.LeftButton)
        assert c.mono and c.output.monitor.held
        QTest.mouseRelease(mono, Qt.LeftButton)
        assert not c.mono and not c.output.monitor.held
        QTest.mouseClick(mono, Qt.RightButton)
        assert c.monoLatched
        QTest.keyClick(mono, Qt.Key_Escape)
        assert not c.monoLatched
        assert window.page == "folded" and view.look["finish"] == "retraced"
        assert view.opening == 0
        # A fresh trial exposes the size control before the floor opens.
        size = window.quick["room"]
        original = view.model.faces
        point = size.rect().center()
        QTest.mousePress(size, Qt.LeftButton, Qt.NoModifier, point)
        QTest.mouseMove(size, point - QPoint(0, 24), 15)
        assert view.model.faces != original and c.gesturing
        QTest.keyClick(size, Qt.Key_Escape)
        QTest.mouseRelease(size, Qt.LeftButton)
        assert view.model.faces == original and c.preset.document() == initial
        tip = window.buttons["image"]
        QTest.mousePress(tip, Qt.LeftButton)
        QTest.mouseMove(tip, QPoint(-45, 54), 15)
        assert 0 < view.opening < 1
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.mouseRelease(tip, Qt.LeftButton, Qt.NoModifier, QPoint(-45, 54))
        QTest.qWait(300)
        assert view.opening == 0 and c.preset.document() == initial
        # Pull the actual front face, then hit each exposed tab by position.
        p = view.pixel(view.model.marks["room"]).toPoint()
        assert window.sheet.childAt(view.pos() + p) is view
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, p)
        QTest.mouseMove(view, p - QPoint(0, 70), 10)
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, p - QPoint(0, 70))
        QTest.qWait(305)
        assert window.page == "map" and c.preset.document() == initial
        for a,b in (("image","room"),("presets","mix")):
            left,right=(window.buttons[name].geometry() for name in (a,b))
            assert left.y()==right.y() and 0 < right.left()-left.right() < 6
        for name in ("room", "mix", "image", "presets"):
            tab = window.buttons[name]
            assert window.sheet.childAt(tab.geometry().center()) is tab
            assert not view.wall(tab.geometry().center() - view.pos())
        # The tools and the status tab hang beside the map, clear of it.
        beside = structure()
        column, status = beside[:-1], beside[-1]
        assert len(column) == 4 and len({g.x() for g in column}) == 1
        assert all(a.y() < b.y() for a, b in zip(column, column[1:]))
        edges = [view.pixel(pt).x() + view.x() for *_, face in view.model.faces for pt in face]
        assert status.right() < min(edges) and column[0].left() > max(edges)
        click("image")
        QTest.qWait(300)
        from PySide6.QtCore import QPointF

        # A leaf needs the sides, so both move to opposite outer corners.
        row, status = structure()[:-1], structure()[-1]
        assert len({g.y() for g in row}) == 1 and all(a.x() < b.x() for a, b in zip(row, row[1:]))
        assert row[0].bottom() < window.sheet.y() and row[-1].right() > desk.nav.geometry().right()
        assert status.y() > window.sheet.geometry().bottom() and status.right() < desk.time.x()

        assert view.opening == 1 and all(p.isVisible() for p in window.panes)
        view.hover("azimuth")
        # Contact on the paper reaches its linked rows, nearest first.
        lit = {r.v.id: r for r in window.rows if r.rise.goal}
        assert {"azimuth", "elevation"} <= set(lit) and "final-width" not in lit
        assert lit["azimuth"].direct and not lit["elevation"].direct
        assert lit["azimuth"].rise.wait.remainingTime() < lit["elevation"].rise.wait.remainingTime()
        QTest.qWait(46)
        view.hover("final-width")
        QTest.qWait(230)
        assert [r.v.id for r in window.rows if r.rise.goal] == ["final-width"]
        assert next(r for r in window.rows if r.v.id == "final-width").rise.amount == 1
        guide = window.buttons["guide"]
        assert guide.turn.amount == 0 and window.page == "image"
        row = next(r for r in window.rows if r.v.id == "final-width")
        assert window.focusRay.subject is row

        def aligned():
            return (window.focusRay.point - row.mapTo(window, QPointF(row.thumb(), 35))).manhattanLength() < 1

        assert aligned()
        faces = view.model.faces
        QTest.mousePress(row, Qt.LeftButton, Qt.NoModifier, QPoint(22, 16))
        QTest.mouseMove(row, QPoint(74, 16), 12)
        assert c.gesturing and c.preset.document() != initial and aligned()
        assert view.model.faces != faces
        QTest.keyClick(row, Qt.Key_Escape)
        QTest.mouseRelease(row, Qt.LeftButton, Qt.NoModifier, QPoint(74, 16))
        assert not c.gesturing and c.preset.document() == initial
        assert view.model.faces == faces
        # A grab at the edge of the thumb preserves the current mix.
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QMouseEvent

        def move(x, modifiers=Qt.NoModifier):
            pos = QPointF(x, 35)
            app.sendEvent(
                row, QMouseEvent(QEvent.MouseMove, pos, row.mapToGlobal(pos), Qt.NoButton, Qt.LeftButton, modifiers)
            )
            assert aligned()

        before_width = row.v.get(c)
        grip_x = round(row.thumb()) + 5
        QTest.mousePress(row, Qt.LeftButton, Qt.NoModifier, QPoint(grip_x, 35))
        assert initial == c.preset.document()
        move(row.width() + 60)
        assert row.v.get(c) == row.v.high
        move(grip_x)
        assert row.v.get(c) == before_width
        move(grip_x + 39)
        normal = row.v.get(c)
        move(grip_x + 40, Qt.ShiftModifier)
        assert abs(row.v.get(c) - normal) <= 1
        move(grip_x + 45, Qt.ShiftModifier)
        fine = row.v.get(c)
        assert 0 < fine - normal <= 2
        move(grip_x + 46)
        assert abs(row.v.get(c) - fine) <= 2
        QTest.keyClick(row, Qt.Key_Escape)
        QTest.mouseRelease(row, Qt.LeftButton)
        assert initial == c.preset.document()
        view.span = 300
        QTest.mouseClick(row, Qt.LeftButton, Qt.NoModifier, QPoint(9, 35))
        assert row.v.get(c) == row.v.low
        row.v.set(c, before_width)
        view.span = 0
        assert initial == c.preset.document()
        number = QPoint(row.width() - 20, 15)
        QTest.mousePress(row, Qt.LeftButton, Qt.NoModifier, number)
        QTest.mouseMove(row, number - QPoint(25, 0), 12)
        assert not row.edit.isVisible() and c.preset.document() != initial
        QTest.keyClick(row, Qt.Key_Escape)
        QTest.mouseRelease(row, Qt.LeftButton)
        QTest.mouseClick(row, Qt.LeftButton, Qt.NoModifier, number)
        assert row.edit.isVisible()
        QTest.keyClick(row.edit, Qt.Key_Escape)
        assert initial == c.preset.document()
        click("all")
        assert len({r.v.id for r in window.rows}) == 22
        from PySide6.QtGui import QFontInfo

        def spread():
            assert window.page == "all" and view.isVisible()
            for key in ("fold", "view", "all"):
                tab = window.buttons[key]
                assert tab.fontMetrics().horizontalAdvance(tab.text()) <= tab.width()
            structure()
            assert all(pane.mask().isEmpty() for pane in window.panes)
            assert all(row.mask().isEmpty() for row in window.topRows)
            controls = [window.buttons[n] for n in ("room", "image", "mix", "presets")]
            # The exposed names live beyond the control paper on every
            # side, even when the upper and lower leaves lap over the sides.
            room, image, mix, presets = controls
            assert set(window.sheet.supports.values()) == set(controls)
            assert room.geometry().bottom() < min(row.y() for row in window.topRows)
            assert image.geometry().bottom() < window.panes[0].y()
            assert mix.y() > window.panes[1].geometry().bottom()
            assert image.x() < room.x() and presets.x() < mix.x()
            assert presets.y() > max(b.geometry().bottom() for b in window.shelf)
            for b in [*controls, *window.scenes, *window.shelf, *window.topRows]:
                assert b.isVisible() and window.sheet.rect().contains(b.geometry()), b.objectName()
                assert window.sheet.childAt(b.geometry().center()) is b
                assert QFontInfo(b.font()).family() == "Radio Canada"
            assert max(r.geometry().bottom() for r in window.topRows) < view.y()
            assert min(b.y() for b in window.scenes) > view.geometry().bottom()
            return [b.geometry() for b in controls]

        QTest.qWait(90)
        positions = spread()
        # Reverse the leaves mid-flight, then settle immediately if reduced
        # motion is requested before the opening animation finishes.
        window.go("map")
        assert window.sheet.span == 1
        window.sheet.unfold.setCurrentTime(70)
        window.sheet.travel.setCurrentTime(70)
        assert 0 < window.sheet.span < 1
        window.go("all")
        window.stage.reduced = True
        window.sheet.reveal()
        assert window.sheet.span == window.sheet.pose.y() == 1
        window.stage.reduced = False
        assert spread() == positions
        view.view(-24, 52)
        QTest.qWait(420)
        assert spread() == positions and initial == c.preset.document()
        view.view(0, 90)
        QTest.qWait(420)
        click("room")
        QTest.mouseClick(window.sheet.edges[0], Qt.LeftButton)
        QTest.qWait(270)
        spread()
        click("presets")
        assert window.page == "map"
        click("presets")
        spread()
        click("presets")
        assert window.page == "map" and initial == c.preset.document()
        click("presets")
        spread()
        for section in ("effects", "artists", "manage", "effects"):
            click(section)
            assert window.page == section
            assert window.sheet.supports == {"presets": window.buttons["presets"]}
            assert window.buttons["presets"].y() > max(b.geometry().bottom() for b in window.shelf)
            assert all(b.isVisible() for b in [*window.scenes, *window.shelf])
            assert c.preset.document() == initial
        QTest.keyClick(window, Qt.Key_Escape)
        QTest.qWait(275)
        spread()
        assert initial == c.preset.document()
        click("image")
        click("view")
        QTest.qWait(240)
        from PySide6.QtWidgets import QPushButton

        QTest.mouseClick(
            next(b for b in window.findChildren(QPushButton) if b.isVisible() and b.text() == "side"), Qt.LeftButton
        )
        QTest.qWait(350)
        assert view.camera.yaw == 90
        QTest.mouseClick(view, Qt.MiddleButton)
        QTest.qWait(350)
        assert view.camera.pitch == 90 and c.preset.document() == initial
        sweep("dart", QPoint(40, 0))
        sweep("widening-right", QPoint(35, 22), Qt.RightButton)
        sweep("spread-left", QPoint(-32, 9))
        sweep("bead", QPoint(0, 12))
        click("room")
        sweep("slide-left", QPoint(-24, 0))
        click("mix")
        sweep("mid-right", QPoint(15, 0))
        click("image")
        row = next(r for r in window.rows if r.v.id == "azimuth")
        row.begin()
        row.edit.setText("42")
        QTest.keyClick(row.edit, Qt.Key_Escape)
        assert initial == c.preset.document()
        window.resize(540, 480)
        QTest.qWait(45)
        assert window.width() == 540 and view.width() > 100
        structure()
        window.go("room")
        QTest.qWait(200)
        pane = window.panes[0]
        option = window.materials[0][1]
        option.setFocus()
        pane.ensureWidgetVisible(option)
        scroll = pane.verticalScrollBar().value()
        bounds = view.geometry()
        QTest.mouseClick(option, Qt.LeftButton)
        turn = window.sheet.turnover
        assert turn.isVisible() and view.geometry() == bounds
        turn.clock.setCurrentTime(90)
        assert 0 < turn.progress < 1 and bounds.width() < view.width() < window.sheet.width()
        assert turn.mask().contains(QPoint(16, 90))
        assert not turn.mask().contains(window.sheet.rect().center())
        assert window.sheet.childAt(window.sheet.edges[0].geometry().center()) is window.sheet.edges[0]
        assert window.page == "materials"
        edge = window.sheet.edges[0]
        for amount, abort in ((25, False), (123, True), (123, False)):
            assert window.page == "materials" and edge.isVisible()
            point = QPoint(12, 90)
            QTest.mousePress(edge, Qt.LeftButton, Qt.NoModifier, point)
            QTest.mouseMove(edge, point + QPoint(amount, 0), 15)
            assert edge.width() > 24
            if abort:
                QTest.keyClick(window, Qt.Key_Escape)
            QTest.mouseRelease(edge, Qt.LeftButton, Qt.NoModifier, point + QPoint(amount, 0))
            QTest.qWait(170)
        assert window.page == "room" and window.focusWidget() == window.materials[0][1]
        assert pane.verticalScrollBar().value() == scroll
        window.go("materials")
        turn.clock.setCurrentTime(80)
        halfway = view.geometry()
        window.rows[0].setFocus()
        QTest.keyClick(window.rows[0], Qt.Key_Left, Qt.AltModifier)
        assert window.page == "room" and initial == c.preset.document()
        assert view.geometry() == halfway and turn.returning
        view.reduced = True
        window.sheet.reveal()
        assert turn.printing is None and not turn.isVisible()
        view.reduced = False
        QTest.mouseClick(edge, Qt.LeftButton)
        assert window.page == "map"
        window.go("image")
        QTest.qWait(245)
        click("all")
        QTest.qWait(90)
        spread()
        click("image")
        width = view.width()
        click("controls")
        assert view.width() > width
        click("controls")
        for name in ["presets", "artists", "effects", "guide", "setup", "source", "listening", "calibrate drag"]:
            window.go(name)
            QTest.qWait(220)
            assert window.page == ("all" if name == "presets" else name)
            QTest.keyClick(window, Qt.Key_Escape)
            QTest.qWait(220)
            assert window.page == "image"
        assert initial == c.preset.document()
        with tempfile.TemporaryDirectory() as directory:
            path = QUrl.fromLocalFile(str(Path(directory) / "mix.json"))
            c.importPreset(path)
            QTest.qWait(30)
            assert window.page == "problem" and c.problem.endswith("sleight-preset-unreadable")
            window.back()
            c.exportPreset(path)
            c.chooseWalls(0, 0)
            c.editWall(4, 7, 0.25)
            assert c.boundaries[4] == 7 and c.boundaries[10] == 0.25
            window.go("ceiling")
            window.back()
            c.importPreset(path)
            assert initial == c.preset.document()
        for _ in range(400):
            if not c.working:
                break
            QTest.qWait(20)
        assert c.canPlay and not c.working
        assert not c.problem, c.problem
        # No frame and no ground. Where no paper lies, the window is clear.
        from PySide6.QtGui import QImage, QPainter, QRegion
        from PySide6.QtWidgets import QWidget

        assert window.windowFlags() & Qt.FramelessWindowHint
        assert window.testAttribute(Qt.WA_TranslucentBackground)

        def drawn():
            image = QImage(window.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            brush = QPainter(image)
            window.render(brush, QPoint(), QRegion(), QWidget.DrawChildren)
            brush.end()
            return image

        paper, clear = desk.source.geometry().center(), QPoint(2, 2)
        still = drawn()
        assert still.pixelColor(paper).alpha() == 255 and still.pixelColor(clear).alpha() == 0
        # The pointer reaches the system only where paper is, once paper rests.
        window.shaped = True
        window.loosen()
        assert not window.tight
        QTest.qWait(450)
        cut = window.windowHandle().mask()
        assert window.tight and cut.contains(paper) and not cut.contains(clear)
        window.sheet.arrange()
        assert not window.tight and window.windowHandle().mask().isEmpty()
        # A repaint that lays the map down anew loosens it without any arranging.
        QTest.qWait(450)
        assert window.tight
        view.cached = None
        view.repaint()
        assert not window.tight
        window.rest.stop()
        window.shaped = False
        window.windowHandle().setMask(QRegion())
        # The dots stand in a world behind the paper. Moving that world
        # moves them and leaves every edge of the structure where it was.
        window.style_choice("finish", "screenprint")
        held = drawn()
        view.drift += QPointF(6, 0)
        moved = drawn()
        assert moved != held

        def clear_count(image):
            return bytes(image.convertToFormat(QImage.Format_Alpha8).constBits()).count(0)

        assert clear_count(moved) == clear_count(held)
        assert not window.current.isActive()
        window.style_choice("dots", "drifting")
        assert window.current.isActive()
        window.style_choice("dots", "held")
        window.style_choice("finish", "retraced")
        assert not window.current.isActive()
        print("widget-trial-verified", flush=True)
        app.quit()

    QTimer.singleShot(400, inspect)
    QTimer.singleShot(22000, app.quit)


class TrialTests(unittest.TestCase):
    def launch(self, hook, revision=""):
        with tempfile.TemporaryDirectory() as profile:
            env = dict(
                os.environ,
                HOME=profile,
                XDG_CONFIG_HOME=profile,
                QT_QPA_PLATFORM="offscreen",
                QT_QUICK_BACKEND="software",
                ASSEMBLY_MODE="trial",
                ASSEMBLY_NATIVE_MARKS="qt",
                ASSEMBLY_MARKS_REVISION=revision,
                ASSEMBLY_QT_MARKS_HOOK=hook,
            )
            return subprocess.run(
                [sys.executable, "-m", "sleight.app"], env=env, capture_output=True, text=True, timeout=28
            )

    def test_required_hook_precedes_visible_trial(self):
        result = self.launch(str(Path(__file__).resolve()))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("widget-trial-verified", result.stdout, result.stderr)

    def test_missing_hook_stops_before_show(self):
        result = self.launch("")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("native-marks-required", result.stderr)

    def test_card_cannot_open_a_different_revision(self):
        result = self.launch(str(Path(__file__).resolve()), "0" * 40)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sleight-trial-revision", result.stderr)
        self.assertNotIn("widget-trial-verified", result.stdout)
