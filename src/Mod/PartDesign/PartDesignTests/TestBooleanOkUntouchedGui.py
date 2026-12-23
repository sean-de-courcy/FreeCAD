# SPDX-License-Identifier: LGPL-2.1-or-later

"""OK on a Boolean's dialog with nothing changed leaves it recomputed (FreeCAD-CH ops#1395, from
the GUI gate V0, where `Boolean_Cut` stayed Touched until the next recompute).

Onshape: opening a feature and confirming it with nothing changed regenerates it; nothing is left
to regenerate. Here no object is touched after the OK, and the result is as before.

Designed geometry: a Body with a 20 x 20 x 10 block (a 20 x 20 rectangle at the origin, padded
10) and a tool Body with a 10 x 10 x 20 bar standing in its corner (0..10 in x and
y, z -5..15). The Cut leaves 20*20*10 - 10*10*10 = 3000."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
import Sketcher

V = App.Vector
CUT = 20 * 20 * 10 - 10 * 10 * 10


def pump(ms=100):
    from PySide import QtCore, QtWidgets

    end = QtCore.QDeadlineTimer(ms)
    while not end.hasExpired():
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


class TestBooleanOkUntouchedGui(unittest.TestCase):
    def setUp(self):
        if not App.GuiUp:
            self.skipTest("GUI not available")
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        self.doc = App.newDocument(type(self).__name__)
        self.doc.UndoMode = 1
        Gui.Selection.clearSelection()
        tool = self.body("Tool", 0, 0, 10, 10, 20, -5)
        self.target = self.body("Block", 0, 0, 20, 20, 10, 0)
        self.boolean = self.target.newObject("PartDesign::Boolean", "Boolean_Cut")
        self.boolean.Type = "Cut"
        self.boolean.addObjects([tool])
        self.doc.recompute()
        self.assertTrue(self.boolean.isValid(), self.boolean.getStatusString())
        self.assertAlmostEqual(self.boolean.Shape.Volume, CUT, places=6)
        self.assertEqual(self.touched(), [])
        self.gdoc = Gui.getDocument(self.doc.Name)

    def tearDown(self):
        if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
            Gui.ActiveDocument.resetEdit()
        pump(50)
        App.closeDocument(self.doc.Name)

    def body(self, name, x0, y0, x1, y1, length, z):
        body = self.doc.addObject("PartDesign::Body", name)
        sketch = body.newObject("Sketcher::SketchObject", name + "_Sketch")
        sketch.AttachmentSupport = [(body.Origin.OriginFeatures[3], "")]
        sketch.MapMode = "FlatFace"
        sketch.AttachmentOffset = App.Placement(V(0, 0, z), App.Rotation())
        corners = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
        for i in range(4):
            sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
        pad = body.newObject("PartDesign::Pad", name + "_Pad")
        pad.Profile = sketch
        pad.Length = length
        self.doc.recompute()
        return body

    def touched(self):
        return [o.Name for o in self.doc.Objects if "Touched" in o.State]

    def test_ok_with_nothing_changed_leaves_nothing_touched(self):
        self.gdoc.setEdit(self.boolean, 0)
        pump(300)
        dialog = Gui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog, "Expected the Boolean's dialog")
        dialog.accept()
        pump(300)
        self.assertIsNone(self.gdoc.getInEdit(), "Expected the dialog closed")
        self.assertEqual(self.touched(), [], "objects left touched by the OK")
        self.assertFalse(self.doc.mustExecute(), "Expected nothing left to recompute")
        self.assertAlmostEqual(self.boolean.Shape.Volume, CUT, places=6)
