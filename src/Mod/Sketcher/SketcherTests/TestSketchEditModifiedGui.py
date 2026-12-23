# SPDX-License-Identifier: LGPL-2.1-or-later

"""Entering a sketch and leaving it with no edit leaves a saved document unmodified (FreeCAD-CH
ops#1395, from the GUI gate V0).

Onshape: opening a sketch and closing it with nothing changed adds no history entry and changes
nothing. Here the document stays unmodified (no asterisk on its tab, no save prompt at close) and
no object is touched, whether the edit is left with the panel's Close (OK) or its Cancel.

Designed geometry: a 20 x 10 x 5 box (Pad of the Base sketch, a fully constrained 20 x 10
rectangle at the origin), saved to a temporary folder and opened again before each test."""

import os
import shutil
import tempfile

import FreeCAD
import Part
import Sketcher

from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

V = FreeCAD.Vector


class TestSketchEditModifiedGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        FreeCADGui.getMainWindow().show()
        FreeCADGui.activateWorkbench("PartDesignWorkbench")
        self.doc = FreeCAD.newDocument(type(self).__name__)
        self.doc.UndoMode = 1
        FreeCADGui.Selection.clearSelection()
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        xy = self.body.Origin.OriginFeatures[3]
        self.sketch = self.body.newObject("Sketcher::SketchObject", "Base")
        self.sketch.AttachmentSupport = [(xy, "")]
        self.sketch.MapMode = "FlatFace"
        self.rectangle(self.sketch, 20, 10)
        self.doc.recompute()
        self.pad = self.body.newObject("PartDesign::Pad", "Pad")
        self.pad.Profile = self.sketch
        self.pad.Length = 5.0
        self.doc.recompute()
        self.assertAlmostEqual(self.pad.Shape.Volume, 20 * 10 * 5, places=6)
        # saved, closed and opened again, as the gate's tour copy is
        self.folder = tempfile.mkdtemp(prefix="i1395-")
        path = os.path.join(self.folder, "box.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.flush_gui(50)
        self.doc = FreeCAD.openDocument(path)
        self.flush_gui(100)
        self.sketch = self.doc.getObject("Base")
        self.pad = self.doc.getObject("Pad")
        self.gdoc = FreeCADGui.getDocument(self.doc.Name)
        self.assert_unmodified("after the save")

    def tearDown(self):
        try:
            super().tearDown()
        finally:
            shutil.rmtree(getattr(self, "folder", ""), ignore_errors=True)

    def rectangle(self, sketch, width, height):
        corners = [V(0, 0, 0), V(width, 0, 0), V(width, height, 0), V(0, height, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
        for i in range(4):
            sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 2))
        sketch.addConstraint(Sketcher.Constraint("Vertical", 1))
        sketch.addConstraint(Sketcher.Constraint("Vertical", 3))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
        sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, width))
        sketch.addConstraint(Sketcher.Constraint("DistanceY", 1, 1, 1, 2, height))

    def touched(self):
        return [o.Name for o in self.doc.Objects if "Touched" in o.State]

    def assert_unmodified(self, when):
        self.assertFalse(self.gdoc.Modified, f"the document is marked modified {when}")
        self.assertEqual(self.touched(), [], f"objects touched {when}")

    def enter(self):
        self.gdoc.setEdit(self.sketch.Name)
        self.pump(200)
        self.assertIsNotNone(self.gdoc.getInEdit(), "Expected sketch edit mode")

    def leave(self, accept):
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog, "Expected the sketch's dialog")
        dialog.accept() if accept else dialog.reject()
        self.flush_gui(300)
        self.assertIsNone(self.gdoc.getInEdit(), "Expected the edit closed")

    def test_enter_and_close_leaves_the_document_unmodified(self):
        self.enter()
        self.assert_unmodified("on entering the sketch")
        self.leave(accept=True)
        self.assert_unmodified("after closing the sketch")
        self.assertAlmostEqual(self.pad.Shape.Volume, 20 * 10 * 5, places=6)

    def test_enter_and_cancel_leaves_the_document_unmodified(self):
        self.enter()
        self.leave(accept=False)
        self.assert_unmodified("after cancelling the sketch")

    def test_a_change_still_marks_the_document_modified(self):
        """The control: a dimension changed in the edit marks it, and Close recomputes the pad."""
        self.enter()
        self.sketch.setDatum(9, FreeCAD.Units.Quantity("30 mm"))
        self.sketch.solve()
        self.flush_gui(50)
        self.leave(accept=True)
        self.assertTrue(self.gdoc.Modified, "Expected a changed sketch to mark the document")
        self.assertAlmostEqual(self.pad.Shape.Volume, 30 * 10 * 5, places=6)
