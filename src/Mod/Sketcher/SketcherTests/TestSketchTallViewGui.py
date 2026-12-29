# SPDX-License-Identifier: LGPL-2.1-or-later

"""A sketch in a 3D view taller than wide picks what is under the cursor (ops#1580).

Coin widens the camera's volume in such a view (ADJUST_CAMERA), which the sketch's own projection
left out: lines, points and constraint icons were looked for height / width times too far from the
view's centre. Where a point is drawn follows here from the camera alone: a top view on the origin
that shows HEIGHT mm across the shorter side of the view."""

import FreeCAD
import Part
import Sketcher
from PySide6 import QtCore, QtGui, QtTest, QtWidgets
from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

V = FreeCAD.Vector

KEYMAP_PARAMS = "User parameter:BaseApp/Preferences/General"
SKETCH_PARAMS = "User parameter:BaseApp/Preferences/Mod/Sketcher/General"
HEIGHT = 200.0
TOP_VIEW_CAMERA = f"""#Inventor V2.1 ascii
OrthographicCamera {{
  viewportMapping ADJUST_CAMERA
  position 0 0 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height {HEIGHT}
}}
"""


class TestSketchTallViewGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        if not QtGui.QFontDatabase.families():
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")
        group = FreeCAD.ParamGet(KEYMAP_PARAMS)
        self.keymap = group.GetString("Keymap") if "Keymap" in group.GetStrings() else None
        group.SetString("Keymap", "Onshape")
        FreeCADGui.activateWorkbench("SketcherWorkbench")
        self.doc = FreeCAD.newDocument("TestSketchTallViewGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        FreeCADGui.getMainWindow().show()
        self.view = FreeCADGui.ActiveDocument.ActiveView

    def tearDown(self):
        FreeCADGui.Selection.clearSelection()
        try:
            super().tearDown()
        finally:
            group = FreeCAD.ParamGet(KEYMAP_PARAMS)
            if self.keymap is None:
                group.RemString("Keymap")
            else:
                group.SetString("Keymap", self.keymap)

    # Helpers -------------------------------------------------------------------------------------

    def line(self, *ends):
        return self.sketch.addGeometry(Part.LineSegment(V(*ends[:2]), V(*ends[2:])), False)

    def enter(self, width=500, height=700):
        """The sketch open in a view width x height (logical pixels), as near as the window goes"""
        self.doc.recompute()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.flush_gui(200)
        window = FreeCADGui.getMainWindow()
        if getattr(self, "_saved_main_window_size", None) is None:  # tearDown restores it
            self._saved_main_window_size = window.size()
        self.viewport = self.view.graphicsView().viewport()
        for _ in range(4):
            window.resize(
                window.width() + width - self.viewport.width(),
                window.height() + height - self.viewport.height(),
            )
            self.flush_gui(100)
        self.set_camera(self.view, TOP_VIEW_CAMERA)
        self.width, self.height = self.view.getSize()

    def enter_tall(self):
        self.enter()
        self.ratio = self.height / self.width
        self.assertGreater(self.ratio, 1.2, f"the view is {self.width} x {self.height}")

    def drawn(self, x, y):
        """The viewport pixel (from the lower left) that shows the sketch's point (x, y)"""
        scale = min(self.width, self.height) / HEIGHT
        return round(self.width / 2 + x * scale), round(self.height / 2 + y * scale)

    def picked(self, pixel):
        import SketcherGui

        info = SketcherGui.getActiveSketchPreselection(pixel)
        return list(info["SubElementNames"]) if info else []

    def widget_point(self, x, y):
        return self.viewport_to_qpoint(self.view, self.viewport, self.drawn(x, y))

    # Tests ---------------------------------------------------------------------------------------

    def testTheProjectionIsTheDrawnOne(self):
        """getPointOnViewport and the view's own way back, getPointOnFocalPlane, agree with the
        camera: in a tall view, and in a wide one as before"""
        for size in ((500, 700), (900, 500)):
            with self.subTest(size=size):
                self.enter(*size)
                self.assertEqual(self.width < self.height, size[0] < size[1])
                for x, y in ((0, 0), (70, 40), (-60, 90)):
                    pixel = self.view.getPointOnViewport(V(x, y, 0))
                    for got, want in zip(pixel, self.drawn(x, y)):
                        self.assertLessEqual(abs(got - want), 1, f"({x}, {y}) at {pixel}")
                    back = self.view.getPointOnFocalPlane(pixel)
                    self.assertLess((V(back.x, back.y) - V(x, y)).Length, 1.0)
                FreeCADGui.ActiveDocument.resetEdit()
                self.flush_gui(100)

    def testTheLineUnderTheCursorIsPicked(self):
        """The second line stands where the first one was looked for"""
        self.enter_tall()
        FreeCADGui.ActiveDocument.resetEdit()
        self.line(50, -60, 50, 60)
        self.line(50 * self.ratio, -60, 50 * self.ratio, 60)
        self.enter_tall()
        self.assertEqual(self.picked(self.drawn(50, 25)), ["Edge1"])
        self.assertEqual(self.picked(self.drawn(50 * self.ratio, 25)), ["Edge2"])

    def testNothingIsPickedBesideALine(self):
        self.line(60, -60, 60, 60)
        self.enter_tall()
        self.assertEqual(self.picked(self.drawn(60, 25)), ["Edge1"])
        self.assertEqual(self.picked(self.drawn(60 * self.ratio, 25)), [])

    def testAPointIsPickedWhereItIsDrawn(self):
        self.sketch.addGeometry(Part.Point(V(55, 50, 0)), False)
        self.enter_tall()
        self.assertEqual(self.picked(self.drawn(55, 50)), ["Vertex1"])
        self.assertEqual(self.picked(self.drawn(55 * self.ratio, 50 * self.ratio)), [])

    def testAConstraintsIconIsPickedAtItsLine(self):
        """The Vertical's icon stands beside the line's middle. Shown for this test: the Onshape
        keymap hides the constraints by default"""
        group = FreeCAD.ParamGet(SKETCH_PARAMS)
        had, old = "ShowConstraints" in group.GetBools(), group.GetBool("ShowConstraints", False)
        group.SetBool("ShowConstraints", True)
        self.addCleanup(
            lambda: group.SetBool("ShowConstraints", old) if had else group.RemBool("ShowConstraints")
        )
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", self.line(80, 20, 80, 80)))
        self.enter_tall()
        x0, y0 = self.drawn(80, 50)
        hits = [
            (dx, dy)
            for dy in range(-40, 41, 4)
            for dx in range(-40, 41, 4)
            if "Constraint1" in self.picked((x0 + dx, y0 + dy))
        ]
        self.assertTrue(hits, "the icon isn't picked beside its line")

    def testABoxTakesWhatItEncloses(self):
        """A box around the first of two lines, drawn from left to right"""
        self.line(40, 20, 40, 60)
        self.line(40 * 1.4, 20, 40 * 1.4, 60)
        self.enter_tall()
        start, end = self.widget_point(30, 75), self.widget_point(48, 10)
        left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        self.move(self.viewport, start)
        self.send_mouse(self.viewport, QtCore.QEvent.MouseButtonPress, start, left, left)
        for i in range(1, 6):
            at = start + (end - start) * (i / 5)
            self.send_mouse(self.viewport, QtCore.QEvent.MouseMove, at, none, left)
            self.flush_gui(30)
        self.send_mouse(self.viewport, QtCore.QEvent.MouseButtonRelease, end, left, none)
        self.flush_gui(200)
        chosen = FreeCADGui.Selection.getSelectionEx(self.doc.Name)
        names = sorted(n for s in chosen for n in s.SubElementNames)
        self.assertEqual(names, ["Edge1", "Vertex1", "Vertex2"])

    def testAConflictInViewLeavesTheCamera(self):
        """The status line's link fits the view only to a conflict off screen: this one reaches
        close to the sides of the view, inside it"""
        line = self.line(-85, 30, 85, 30)
        for length in (170.0, 160.0):
            self.sketch.addConstraint(Sketcher.Constraint("Distance", line, length))
        self.enter_tall()
        camera = self.view.getCameraNode()
        before = camera.position.getValue().getValue(), camera.height.getValue()
        link = FreeCADGui.getMainWindow().findChildren(QtWidgets.QLabel, "labelStatusLink")[-1]
        self.assertTrue(link.isVisible())
        QtTest.QTest.mouseClick(link, QtCore.Qt.LeftButton)
        self.flush_gui(200)
        self.assertTrue(FreeCADGui.Selection.getSelectionEx(self.doc.Name), "the link did nothing")
        after = camera.position.getValue().getValue(), camera.height.getValue()
        self.assertEqual(after, before)
