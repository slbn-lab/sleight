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
                for shape in ("sleeve", "pocket", "pinwheel", "crossing"):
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
