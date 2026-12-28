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
