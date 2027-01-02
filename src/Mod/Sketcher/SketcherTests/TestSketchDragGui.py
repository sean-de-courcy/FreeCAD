# SPDX-License-Identifier: LGPL-2.1-or-later

"""A drag in the sketch editor, with the mouse (ops#1455, audit row 9).

What a drag moves is tested in TestSketchDrag; this is the window's own path (a press, several
steps, the release), and its undo step: none when nothing moved.
"""

import math

import FreeCAD
import Part
import Sketcher
from PySide import QtCore, QtGui
from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase
from SketcherTests.TestDimensionInPlaceGui import TOP_VIEW_CAMERA

V = FreeCAD.Vector
START, END, MID = 1, 2, 3


class TestSketchDragGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        if not QtGui.QFontDatabase.families():
            # as TestDimensionInPlaceGui: the constraint icons need fonts
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")
        FreeCADGui.activateWorkbench("SketcherWorkbench")
        self.doc = FreeCAD.newDocument("TestSketchDragGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()

    def start_edit(self):
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.pump(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, TOP_VIEW_CAMERA)
        self.viewport = self.view.graphicsView().viewport()
        # the task dialog's open transaction counts in UndoCount: read it after setEdit
        self.undo_start = self.doc.UndoCount

    def at(self, x, y):
        return self.viewport_to_qpoint(
            self.view, self.viewport, self.view.getPointOnScreen(V(x, y, 0))
        )

    def press(self, x, y):
        self.move(self.viewport, self.at(x, y))
        self.send(QtCore.QEvent.MouseButtonPress, x, y, QtCore.Qt.LeftButton)

    def send(self, kind, x, y, button, held=QtCore.Qt.LeftButton):
        self.send_mouse(self.viewport, kind, self.at(x, y), button, held)
        self.pump(60)

    def drag(self, start, end, steps=8):
        """the mouse from start to end; the button stays down"""
        self.press(*start)
        for i in range(1, steps + 1):
            x, y = (a + (b - a) * i / steps for a, b in zip(start, end))
            self.send(QtCore.QEvent.MouseMove, x, y, QtCore.Qt.NoButton)

    def release(self, x, y):
        self.send(
            QtCore.QEvent.MouseButtonRelease, x, y, QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        )
        self.pump(120)

    def assertAt(self, geo, pos, x, y, tolerance=1e-6):
        p = self.sketch.getPoint(geo, pos)
        self.assertLess(math.hypot(p.x - x, p.y - y), tolerance, f"({geo}, {pos}) at {p}")

    def held_line(self):
        """from (0, 2) to (10, 6), its start on a blocked point"""
        self.sketch.addGeometry(Part.LineSegment(V(0, 2), V(10, 6)), False)
        self.sketch.addGeometry(Part.Point(V(0, 2)), True)
        self.sketch.addConstraint(Sketcher.Constraint("Block", 1))
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, START, 1, START))
        self.doc.recompute()

    def test01_a_held_line_stays_and_leaves_no_undo_step(self):
        self.held_line()
        self.start_edit()
        self.drag((6, 4.4), (6, 9))
        self.release(6, 9)
        self.assertAt(0, START, 0, 2)
        self.assertAt(0, END, 10, 6)
        self.assertEqual(self.doc.UndoCount, self.undo_start)
        # and the sketch is as usable as before: the line's free end still turns it
        self.drag((10, 6), (10, 9))
        self.release(10, 9)
        self.assertAt(0, START, 0, 2)
        self.assertGreater(self.sketch.getPoint(0, END).y, 8)
        self.assertEqual(self.doc.UndoCount, self.undo_start + 1)
        self.doc.undo()
        self.assertAt(0, END, 10, 6)

    def test02_an_arcs_other_end_stays_through_a_long_drag(self):
        """long enough for the drag to start anew on the way"""
        circle = Part.Circle(V(2, 2), V(0, 0, 1), 5)
        self.sketch.addGeometry(Part.ArcOfCircle(circle, 0, math.pi / 2), False)
        self.doc.recompute()
        self.start_edit()
        self.drag((2, 7), (4, 14), 40)
        self.release(4, 14)
        self.assertAt(0, START, 7, 2)
        self.assertGreater(self.sketch.getPoint(0, END).y, 12)
        self.assertEqual(self.doc.UndoCount, self.undo_start + 1)

    def test03_escape_in_a_body_drag_puts_the_line_back(self):
        self.sketch.addGeometry(Part.LineSegment(V(0, 2), V(10, 6)), False)
        self.doc.recompute()
        self.start_edit()
        self.drag((6, 4.4), (6, 9))
        self.key_click(self.viewport, QtCore.Qt.Key_Escape)
        self.release(6, 9)
        self.assertAt(0, START, 0, 2)
        self.assertAt(0, END, 10, 6)
        self.assertEqual(self.doc.UndoCount, self.undo_start)
        # nothing of the drag is left: the next one takes the line along
        self.drag((6, 4.4), (6, 7.4))
        self.release(6, 7.4)
        start = self.sketch.getPoint(0, START)
        self.assertGreater(start.y, 4)
        self.assertAt(0, END, start.x + 10, start.y + 4)

    def test04_a_value_typed_back_after_a_drag_that_moved_nothing(self):
        """ops#1551: 20, 28, the held line dragged, 20: three lines between the origin and the x axis, with
        one free direction, are where they were at the first 20"""
        self.held_line()
        s = self.sketch
        p, r = V(12, 16), V(40, 0)
        # 30 from p and 25 from r, above
        apart = (r - p).Length
        along = (apart**2 + 30**2 - 25**2) / (2 * apart)
        u = (r - p) * (1 / apart)
        q = p + u * along + V(-u.y, u.x) * math.sqrt(30**2 - along**2)
        s.addGeometry([Part.LineSegment(V(), p), Part.LineSegment(p, q), Part.LineSegment(q, r)])
        s.addConstraint(
            [
                Sketcher.Constraint("Coincident", -1, START, 2, START),
                Sketcher.Constraint("Coincident", 2, END, 3, START),
                Sketcher.Constraint("Coincident", 3, END, 4, START),
                Sketcher.Constraint("PointOnObject", 4, END, -1),
                Sketcher.Constraint("Distance", 3, 30.0),
                Sketcher.Constraint("Distance", 4, 25.0),
                Sketcher.Constraint("DistanceX", -1, START, 4, END, 40.0),
                Sketcher.Constraint("Distance", 2, 20.0),
            ]
        )
        length = s.ConstraintCount - 1
        self.doc.recompute()
        first = [s.getPoint(geo, END) for geo in (2, 3, 4)]
        s.setDatum(length, 28)
        self.doc.recompute()
        self.assertGreater(s.getPoint(2, END).distanceToPoint(first[0]), 1)
        self.start_edit()
        self.drag((6, 4.4), (6, 9))
        self.release(6, 9)
        self.assertEqual(self.doc.UndoCount, self.undo_start)
        s.setDatum(length, 20)
        self.doc.recompute()
        for was, geo in zip(first, (2, 3, 4)):
            self.assertAt(geo, END, was.x, was.y, 1e-9)

    # -- a press soon after a click (ops#1623) ------------------------------------------------------
    def quick_presses(self):
        """every press of the test falls within the double click's interval of the click before it"""
        was = QtGui.QApplication.doubleClickInterval()
        QtGui.QApplication.setDoubleClickInterval(5000)
        self.addCleanup(QtGui.QApplication.setDoubleClickInterval, was)

    def click(self, x, y):
        self.press(x, y)
        self.release(x, y)

    def free_line(self):
        self.sketch.addGeometry(Part.LineSegment(V(0, 2), V(10, 6)), False)
        self.doc.recompute()

    def test05_a_drag_right_after_a_click_elsewhere(self):
        self.free_line()
        self.quick_presses()
        self.start_edit()
        self.click(3, 12)
        self.drag((10, 6), (10, 9))
        self.assertAt(0, END, 10, 6)  # the sketch itself changes at the release
        self.release(10, 9)
        self.assertAt(0, START, 0, 2)
        self.assertAt(0, END, 10, 9, 0.2)
        self.assertEqual(self.doc.UndoCount, self.undo_start + 1)

    def test06_a_drag_right_after_a_click_on_the_same_point(self):
        self.free_line()
        self.quick_presses()
        self.start_edit()
        self.click(10, 6)
        self.drag((10, 6), (10, 9))
        self.release(10, 9)
        self.assertAt(0, END, 10, 9, 0.2)

    def test07_drags_one_right_after_the_other(self):
        self.free_line()
        self.quick_presses()
        self.start_edit()
        self.drag((10, 6), (10, 9))
        self.release(10, 9)
        self.drag((0, 2), (0, 4))
        self.release(0, 4)
        self.drag((10, 9), (12, 9))
        self.release(12, 9)
        self.assertAt(0, START, 0, 4, 0.2)
        self.assertAt(0, END, 12, 9, 0.3)

    def test08_a_double_click_moves_nothing(self):
        """the second press within a few pixels: two clicks, which take the pick back"""
        self.free_line()
        self.quick_presses()
        self.start_edit()
        self.click(10, 6)
        self.assertEqual(len(FreeCADGui.Selection.getSelectionEx()), 1)
        self.press(10, 6)
        at = self.at(10, 6) + QtCore.QPoint(1, 1)
        self.send_mouse(
            self.viewport, QtCore.QEvent.MouseMove, at, QtCore.Qt.NoButton, QtCore.Qt.LeftButton
        )
        self.release(10, 6)
        self.assertAt(0, END, 10, 6, 1e-12)
        self.assertEqual(self.doc.UndoCount, self.undo_start)
        self.assertEqual(FreeCADGui.Selection.getSelectionEx(), [])

    # -- past what the sketch allows (ops#1623) ---------------------------------------------------
    def two_bars(self):
        """6 and 4 long, from the origin: along x, then up"""
        self.sketch.addGeometry(
            [Part.LineSegment(V(), V(6, 0)), Part.LineSegment(V(6, 0), V(6, 4))], False
        )
        self.sketch.addConstraint(
            [
                Sketcher.Constraint("Coincident", 0, START, -1, START),
                Sketcher.Constraint("Coincident", 1, START, 0, END),
                Sketcher.Constraint("Distance", 0, 6.0),
                Sketcher.Constraint("Distance", 1, 4.0),
            ]
        )
        self.doc.recompute()

    def test09_past_the_limit_it_stays_at_the_limit(self):
        self.two_bars()
        self.start_edit()
        self.drag((6, 4), (9, 16), 25)
        self.release(9, 16)
        end = self.sketch.getPoint(1, END)
        self.assertGreater(end.Length, 9.9)  # of 10: both bars stretched out
        self.assertLess(end.Length, 10.0001)
        self.assertLess(math.degrees(end.getAngle(V(9, 16))), 3)
        self.assertEqual(self.doc.UndoCount, self.undo_start + 1)

    def test10_back_from_the_limit_it_follows_again(self):
        self.two_bars()
        self.start_edit()
        self.drag((6, 4), (9, 16), 12)
        for i in range(1, 13):
            self.send(
                QtCore.QEvent.MouseMove, 9 - 4 * i / 12, 16 - 11 * i / 12, QtCore.Qt.NoButton
            )
        self.release(5, 5)
        self.assertAt(1, END, 5, 5, 0.2)

    def test11_escape_in_a_point_drag_puts_it_back(self):
        """past the limit and within it"""
        self.two_bars()
        self.start_edit()
        for to in ((9, 16), (5, 5)):
            with self.subTest(to=to):
                self.drag((6, 4), to, 12)
                self.key_click(self.viewport, QtCore.Qt.Key_Escape)
                self.release(*to)
                self.assertAt(1, START, 6, 0)
                self.assertAt(1, END, 6, 4)
                self.assertEqual(self.doc.UndoCount, self.undo_start)
        self.drag((6, 4), (5, 5))  # and the next drag starts from there
        self.release(5, 5)
        self.assertAt(1, END, 5, 5, 0.2)
