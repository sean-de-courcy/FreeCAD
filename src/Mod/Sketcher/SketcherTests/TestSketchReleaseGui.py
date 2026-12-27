# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH (ops#1455): what an edit in the open sketch sets going, counted. The closed regions'
shading is built once, in the pause after the edit and not within it, and the pointer over a blank
spot recomputes the sketch once per change. Counts, not times; designed geometry only."""

import FreeCAD
import FreeCADGui
import Part
import Sketcher

from SketcherTests.GuiTestCase import QtCore, QtGui, SketcherGuiTestCase

V = FreeCAD.Vector
LEFT = QtCore.Qt.LeftButton
NONE = QtCore.Qt.NoButton
CAMERA = """#Inventor V2.1 ascii
OrthographicCamera {
  viewportMapping ADJUST_CAMERA
  position 10 5 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height 60
}
"""


class Writes:
    """Counts the writes of the sketch's InternalShape: one for each recompute that ran."""

    def __init__(self, sketch):
        self.sketch = sketch
        self.count = 0

    def slotChangedObject(self, obj, prop):
        if obj is self.sketch and prop == "InternalShape":
            self.count += 1


class TestSketchReleaseGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        general = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General")
        self.keymap = general.GetString("Keymap") if "Keymap" in general.GetStrings() else None
        general.SetString("Keymap", "Onshape")
        self.addCleanup(self.restore_keymap)
        self.doc = FreeCAD.newDocument("SketchRelease")
        self.doc.UndoMode = 1
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        # A 20 x 10 rectangle with its lower left corner on the origin: two free sizes
        corners = [V(0, 0, 0), V(20, 0, 0), V(20, 10, 0), V(0, 10, 0)]
        for i in range(4):
            self.sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
        self.sketch.addConstraint(
            [Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)]
            + [Sketcher.Constraint("Horizontal", i) for i in (0, 2)]
            + [Sketcher.Constraint("Vertical", i) for i in (1, 3)]
            + [Sketcher.Constraint("Coincident", 0, 1, -1, 1)]
        )
        self.doc.recompute()
        self.assertEqual(len(self.sketch.InternalShape.Faces), 1)
        self.writes = Writes(self.sketch)
        FreeCAD.addDocumentObserver(self.writes)
        self.addCleanup(FreeCAD.removeDocumentObserver, self.writes)

    def restore_keymap(self):
        general = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General")
        if self.keymap is None:
            general.RemString("Keymap")
        else:
            general.SetString("Keymap", self.keymap)

    def start_edit(self):
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.pump(200)
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, CAMERA)
        self.viewport = self.view.graphicsView().viewport()
        self.settle()

    def settle(self):
        """Longer than the pause the regions wait for, so none is due when a count starts."""
        self.pump(700)

    def screen(self, x, y):
        target = V(x, y, 0)
        guess = V(target)
        for _ in range(20):
            hit = self.view.getPointOnFocalPlane(self.view.getPointOnScreen(guess))
            error = V(target.x - hit.x, target.y - hit.y, 0)
            if error.Length < 1e-6:
                break
            guess += error
        return self.viewport_to_qpoint(self.view, self.viewport, self.view.getPointOnScreen(guess))

    def send(self, kind, pos, button=NONE, buttons=NONE):
        self.send_mouse(self.viewport, kind, pos, button, buttons)

    def drag_corner(self, x, y):
        """Drags the rectangle's upper right corner to (x, y) and lets go, with no event between
        the release and the return."""
        corner = self.sketch.getPoint(1, 2)
        start = self.screen(corner.x, corner.y)
        points = [
            self.screen(corner.x + (x - corner.x) * k / 4, corner.y + (y - corner.y) * k / 4)
            for k in range(1, 5)
        ]
        self.send(QtCore.QEvent.MouseMove, start)
        self.send(QtCore.QEvent.MouseButtonPress, start, LEFT, LEFT)
        for point in points:
            self.send(QtCore.QEvent.MouseMove, point, NONE, LEFT)
        self.send(QtCore.QEvent.MouseButtonRelease, points[-1], LEFT, NONE)
        moved = self.sketch.getPoint(1, 2)
        self.assertLess((moved - V(x, y, 0)).Length, 0.5, "Expected the corner dragged")

    def builds(self):
        return FreeCADGui.getMainWindow().property("sketchRegionBuilds") or 0

    def region_box(self):
        """(width, height) of the regions' shading as drawn."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(coin.SoType.fromName("SoSketchFaces"))
        search.setInterest(coin.SoSearchAction.FIRST)
        search.setSearchingAll(True)
        # The whole scene: in edit the sketch's own root is empty, its nodes under the editing root
        search.apply(FreeCADGui.ActiveDocument.ActiveView.getSceneGraph())
        self.assertIsNotNone(search.getPath(), "Expected the regions' node")
        action = coin.SoGetBoundingBoxAction(coin.SbViewportRegion())
        action.apply(search.getPath().getTail())
        box = action.getBoundingBox()
        low, high = box.getMin().getValue(), box.getMax().getValue()
        return (high[0] - low[0], high[1] - low[1])

    def assert_regions_follow(self):
        corner = self.sketch.getPoint(1, 2)
        width, height = self.region_box()
        self.assertAlmostEqual(width, corner.x, places=3)
        self.assertAlmostEqual(height, corner.y, places=3)

    def test_a_release_builds_the_regions_once_after_it(self):
        self.start_edit()
        before = self.builds()
        self.drag_corner(25, 13)
        self.assertEqual(self.builds(), before, "built within the release")
        self.settle()
        self.assertEqual(self.builds(), before + 1)
        self.assert_regions_follow()

    def test_two_edits_in_a_row_build_the_regions_once(self):
        self.start_edit()
        before = self.builds()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 22.0))
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", 1, 12.0))
        self.assertEqual(self.builds(), before)
        self.settle()
        self.assertEqual(self.builds(), before + 1)
        self.assert_regions_follow()

    def test_the_regions_wait_while_the_button_is_down(self):
        """An edit, then a press on the corner before the pause ends: nothing is built until the
        drag is over."""
        self.start_edit()
        before = self.builds()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 22.0))
        corner = self.sketch.getPoint(1, 2)
        at, to = self.screen(corner.x, corner.y), self.screen(corner.x, corner.y + 3)
        self.send(QtCore.QEvent.MouseMove, at)
        self.send(QtCore.QEvent.MouseButtonPress, at, LEFT, LEFT)
        self.send(QtCore.QEvent.MouseMove, to, NONE, LEFT)
        self.settle()
        self.assertEqual(self.builds(), before, "built during the drag")
        self.send(QtCore.QEvent.MouseButtonRelease, to, LEFT, NONE)
        self.settle()
        self.assertEqual(self.builds(), before + 1)
        self.assert_regions_follow()

    def test_a_tool_left_active_still_gets_its_regions(self):
        self.start_edit()
        FreeCADGui.runCommand("Sketcher_CreateLine")
        self.settle()
        before = self.builds()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 22.0))
        self.assertTrue(self.wait_until(lambda: self.builds() > before, 5000))
        self.assertEqual(self.builds(), before + 1)
        self.assert_regions_follow()

    def test_a_region_selected_before_the_pause_ends_is_the_new_one(self):
        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        before = self.builds()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 22.0))
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Edge1")
        self.assertEqual(self.builds(), before, "a line's selection built the regions")
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "InternalFace1")
        self.assertEqual(self.builds(), before + 1)
        self.assert_regions_follow()

    def test_a_solve_that_moves_nothing_builds_nothing(self):
        self.start_edit()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 22.0))
        self.settle()
        before = self.builds()
        shape = [(v.x, v.y) for g in self.sketch.Geometry for v in (g.StartPoint, g.EndPoint)]
        self.sketch.solve()
        self.settle()
        after = [(v.x, v.y) for g in self.sketch.Geometry for v in (g.StartPoint, g.EndPoint)]
        self.assertEqual(shape, after)
        self.assertEqual(self.builds(), before)
        # a line made construction changes the regions and no number
        self.sketch.toggleConstruction(1)
        self.sketch.solve()
        self.settle()
        self.assertEqual(self.builds(), before + 1)

    def hover_blank(self, moves=10):
        for k in range(moves):
            self.send(QtCore.QEvent.MouseMove, self.screen(8 + 0.4 * k, 5))
            QtGui.QApplication.processEvents()

    def test_hovering_a_blank_spot_recomputes_once_per_change(self):
        self.start_edit()
        self.drag_corner(25, 13)
        self.settle()
        self.writes.count = 0
        self.hover_blank()
        self.assertEqual(self.writes.count, 1)
        self.hover_blank()
        self.assertEqual(self.writes.count, 1)
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 22.0))
        self.hover_blank()
        self.assertEqual(self.writes.count, 2)
        self.assertAlmostEqual(self.sketch.InternalShape.BoundBox.XLength, 22.0, places=6)

    def test_a_variable_changed_outside_the_sketch_is_a_change(self):
        """The dimension reads another object's property: the hover's recompute follows it."""
        source = self.doc.addObject("App::FeaturePython", "Source")
        source.addProperty("App::PropertyLength", "Width")
        source.Width = 21.0
        index = self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 20.0))
        self.sketch.setExpression("Constraints[%d]" % index, "Source.Width")
        self.doc.recompute()
        self.start_edit()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceY", 1, 12.0))
        self.hover_blank()
        self.assertAlmostEqual(self.sketch.InternalShape.BoundBox.XLength, 21.0, places=6)
        source.Width = 24.0
        self.hover_blank()
        self.assertAlmostEqual(self.sketch.InternalShape.BoundBox.XLength, 24.0, places=6)

    def test_leaving_before_the_pause_ends_leaves_nothing_due(self):
        self.start_edit()
        self.sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 22.0))
        before = self.builds()
        FreeCADGui.ActiveDocument.resetEdit()
        self.settle()
        self.assertEqual(self.builds(), before)
        self.assertAlmostEqual(self.sketch.InternalShape.BoundBox.XLength, 22.0, places=6)
        self.assert_regions_follow()

    def test_cancel_after_a_hover_shows_the_old_regions(self):
        """The hover recomputes the edited sketch; Cancel undoes the edit, and the regions drawn go
        back with the curves."""
        self.start_edit()
        self.drag_corner(25, 13)
        self.hover_blank(1)
        FreeCADGui.Control.activeTaskDialog().reject()
        self.settle()
        self.assertIsNone(FreeCADGui.ActiveDocument.getInEdit())
        self.assertAlmostEqual(self.sketch.getPoint(1, 2).x, 20.0, places=6)
        self.assert_regions_follow()
