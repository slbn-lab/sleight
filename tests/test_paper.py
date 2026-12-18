"""Check the inverse for each grip, and exercise the app without any predecessor."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from sleight.paper.form import Form
from sleight.values import VALUES


class Paper(unittest.TestCase):
    def test_ribbon_corner_angles(self):
        from math import degrees, atan2, hypot
        from PySide6.QtCore import QRectF
        from sleight.paper.sheet import CORNERS, ray_tip, ribbon

        self.assertEqual(CORNERS, ("image", "room", "mix", "presets"))
        for width, height in ((106, 30), (128, 61), (100, 32)):
            face = ribbon(QRectF(0, 0, width, height))
            angles = []
            area = 0
            for i in range(4):
                tip, wing, notch = ray_tip(face, i)
                self.assertEqual(tip, face[i])
                self.assertAlmostEqual(wing.y(), tip.y())
                for end in (tip, wing):
                    self.assertGreater(abs(wing.x() - tip.x()), hypot(end.x() - notch.x(), end.y() - notch.y()))
                self.assertEqual(wing.x() > tip.x(), i in (0, 3))
                self.assertEqual(notch.y() > tip.y(), i < 2)
                piece = abs((wing.x() - tip.x()) * (notch.y() - tip.y())) / 2
                self.assertAlmostEqual(piece, 9)
                area += piece
                a = face[(i - 1) % 4] - face[i]
                b = face[(i + 1) % 4] - face[i]
                angles.append(degrees(atan2(abs(a.x() * b.y() - a.y() * b.x()), a.x() * b.x() + a.y() * b.y())))
            self.assertEqual([round(v) for v in angles], [120, 60, 120, 60])
            self.assertAlmostEqual(sum(angles), 360.0)
            self.assertAlmostEqual(area, 6 * 6)

    def test_grip_curves_meet_their_printed_positions(self):
        for linked in (True, False):
            for fraction in (0, 0.42, 1):
                values = {v.id: v.low + (v.high - v.low) * fraction for v in VALUES}
                form = Form(values, linked=linked, micro=linked)
                for shape in ("sleeve", "pocket", "pinwheel", "crossing", "moth", "lotus", "fan"):
                    form.shape = shape
                    model = form.fold()
                    self.assertEqual(len({g.id for g in model.grips}), len(model.grips))
                    for grip in model.grips:
                        if grip.curve:
                            with self.subTest(shape=shape, grip=grip.id, fraction=fraction, linked=linked):
                                for a, b in zip(grip.point, grip.curve(values[grip.value])):
                                    self.assertAlmostEqual(a, b)

    def test_stereo_folds_follow_the_mix_with_the_camera_still(self):
        values = {v.id: (v.low + v.high) / 2 for v in VALUES}
        for key in ("final-width", "breadth", "placement", "source-spread", "focus", "room-size"):
            v = next(v for v in VALUES if v.id == key)
            poses = [Form({**values, key: v.low + (v.high - v.low) * i / 4}).fold() for i in range(5)]
            for a, b in zip(poses, poses[1:]):
                self.assertNotEqual(a.faces, b.faces, key)
                if key != "room-size":
                    for mark in ("listener", "source"):
                        self.assertEqual(a.marks[mark], b.marks[mark], key)
            if key == "final-width":
                tips = [max(x for _, _, _, face in pose.faces for x, _, _ in face) for pose in poses]
                self.assertTrue(all(a < b for a, b in zip(tips, tips[1:])))

    def test_moth_lotus_and_fan_are_their_own_shapes(self):
        from sleight.paper.form import SIDES, SPAN

        values = {v.id: (v.low + v.high) / 2 for v in VALUES}

        def folded(shape, opening=1.0, **changes):
            form = Form({**values, **changes})
            form.shape, form.opening = shape, opening
            return form, form.fold()

        shapes = ("pocket", "sleeve", "pinwheel", "crossing", "moth", "lotus", "fan")
        open_faces = {shape: folded(shape)[1].faces for shape in shapes}
        self.assertEqual(len({str(faces) for faces in open_faces.values()}), len(shapes))
        for shape in ("moth", "lotus", "fan"):
            form, model = folded(shape)
            # The leaves still find all four seams and every tag its wing.
            self.assertEqual(set(form.seams), set(SIDES))
            self.assertTrue(set(SIDES) <= set(model.marks))
            self.assertTrue(all(abs(n) < 2000 for *_, points in model.faces for pt in points for n in pt))
            # Closed, a new shape keeps the common pocket's four corners.
            closed, rest = folded(shape, 0.0), folded("sleeve", 0.0)
            self.assertEqual(closed[0].seams, rest[0].seams)

            def drawn(model):
                # Faces with any area. A facet folded to a line or a point shows nothing.
                def area(points):
                    total = [0.0, 0.0, 0.0]
                    for (ax, ay, az), (bx, by, bz) in zip(points, points[1:] + points[:1]):
                        total[0] += (ay - by) * (az + bz)
                        total[1] += (az - bz) * (ax + bx)
                        total[2] += (ax - bx) * (ay + by)
                    return sum(n * n for n in total)

                return [face for face in model.faces if area(list(face[3])) > 1e-9]

            self.assertEqual(drawn(closed[1]), drawn(rest[1]))
            # Nothing reaches past the frame at the widest settings, from any quarter turn.
            wide = {v.id: v.high for v in VALUES if v.id in ("final-width", "source-spread", "placement", "widening")}
            reach = max(abs(n) for *_, points in folded(shape, **wide)[1].faces for pt in points for n in pt[:2])
            self.assertLessEqual(reach, 301 * SPAN[shape])
        # The antennae stay on the head when the source spread narrows it.
        form, model = folded("moth", **{"source-spread": 0})
        head = [pt for name, _, _, points in model.faces[:8] if name == "room" for pt in points]
        feelers = [points for name, _, shade, points in model.faces if name == "room" and shade == 0.2 and len(points) == 3]
        self.assertEqual(len(feelers), 2)
        for points in feelers:
            self.assertIn(points[0], head)

        def span(shape, name, width):
            return max(abs(pt[0]) for side, _, _, points in folded(shape, **{"final-width": width})[1].faces
                       if side == name for pt in points)

        # The moth's wingspan and the fan's spread are the stereo width.
        self.assertGreater(span("moth", "mix", 180), span("moth", "mix", 60))
        self.assertGreater(span("fan", "room", 180), span("fan", "room", 60))

    def test_dots_hold_still_while_paper_moves(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QGuiApplication, QImage, QPainter, QPolygonF
        from sleight.paper.pencil import screenprint

        app = QGuiApplication.instance() or QGuiApplication([])

        def lay(shift, origin):
            image = QImage(140, 140, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            p = QPainter(image)
            screenprint(p, QPolygonF(QRectF(20 + shift, 20 + shift, 70, 70)), "#000000", 255, origin)
            p.end()
            return image

        def patch(image, x, y):
            return [image.pixelColor(x + i, y + j).alpha() for i in range(40) for j in range(40)]

        def apart(a, b):
            # The rasteriser may round one level either way from a new span start.
            return max(abs(x - y) for x, y in zip(a, b))

        rest, carried, drifted = lay(0, QPointF()), lay(17, QPointF()), lay(0, QPointF(5, 3))
        self.assertGreater(max(patch(rest, 42, 42)) - min(patch(rest, 42, 42)), 200)
        # The same dots show wherever both sheets cover the same place.
        self.assertLessEqual(apart(patch(rest, 42, 42), patch(carried, 42, 42)), 2)
        # Moving the world moves the dots under paper that stayed put.
        self.assertGreater(apart(patch(rest, 42, 42), patch(drifted, 42, 42)), 100)
        self.assertLessEqual(apart(patch(rest, 42, 42), patch(drifted, 47, 45)), 2)
        self.assertEqual(rest.pixelColor(10, 10).alpha() + drifted.pixelColor(10, 10).alpha(), 0)
        del app

    def test_replacement_without_qml(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as name:
            target = Path(name) / "sleight"
            shutil.copytree(root / "src/sleight", target, ignore=shutil.ignore_patterns("qml", "__pycache__"))
            env = dict(
                os.environ,
                PYTHONPATH=name,
                HOME=name,
                XDG_CONFIG_HOME=name,
                XDG_DATA_HOME=name,
                QT_QPA_PLATFORM="offscreen",
                ASSEMBLY_MODE="trial",
                ASSEMBLY_MARKS_REVISION="",
                ASSEMBLY_QT_MARKS_HOOK=str(root / "tests/test_trial.py"),
                ASSEMBLY_NATIVE_MARKS="qt",
            )
            probe = subprocess.run(
                [sys.executable, "-m", "sleight.app"], cwd=name, env=env, capture_output=True, text=True, timeout=35
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.assertIn("widget-trial-verified", probe.stdout, probe.stderr)
            self.assertNotIn("Traceback", probe.stderr)
