# SPDX-License-Identifier: LGPL-2.1-or-later

"""A Boolean's tools display is meshed only when it can be seen (FreeCAD-CH ops#1303 fix 2b).

The tools display (`Display` = `Tools`) is a group of the tools' shapes in the Boolean's mode
switch. It was rebuilt, every tool meshed, on each property change of the Boolean, the open's
restores included, while `Display` was `Result` and nothing could show it (94 s of one open).
Now it is filled when `Display` is `Tools` or the switch moves onto it, and left stale otherwise.

Designed geometry (document B): a Body with a 20 x 20 x 10 box at the origin, cut by two tool
Bodies, a cylinder of radius 3 and height 20 at (5, 5, -5) and a sphere of radius 4 at
(15, 15, 10). The tools' bounding box is x and y 2..19, z -5..15; with the cylinder's radius 5 it
is x and y 0..19."""

import os
import tempfile
import unittest
import zipfile

import FreeCAD as App
import FreeCADGui as Gui

V = App.Vector
TOL = 0.5  # the meshes' deflection on these sizes is well under it


def pump(ms=100):
    from PySide import QtCore, QtWidgets

    end = QtCore.QDeadlineTimer(ms)
    while not end.hasExpired():
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


def meshes():
    import PartGui

    return PartGui.coinGeometryBuildCount()


class TestBooleanToolsDisplayGui(unittest.TestCase):
    def setUp(self):
        if not App.GuiUp:
            self.skipTest("GUI not available")
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        self.dir = tempfile.mkdtemp(prefix="booltools")
        self.docs = []
        doc = self.newdoc(type(self).__name__)
        box = doc.addObject("PartDesign::Body", "Block")
        prim = box.newObject("PartDesign::AdditiveBox", "Box")
        prim.Length, prim.Width, prim.Height = 20, 20, 10
        cyl = doc.addObject("PartDesign::Body", "CylTool")
        c = cyl.newObject("PartDesign::AdditiveCylinder", "Cyl")
        c.Radius, c.Height = 3, 20
        c.Placement = App.Placement(V(5, 5, -5), App.Rotation())
        sph = doc.addObject("PartDesign::Body", "SphTool")
        s = sph.newObject("PartDesign::AdditiveSphere", "Sph")
        s.Radius = 4
        s.Placement = App.Placement(V(15, 15, 10), App.Rotation())
        boolean = box.newObject("PartDesign::Boolean", "Boolean_Cut")
        boolean.Type = "Cut"
        boolean.addObjects([cyl, sph])
        doc.recompute()
        self.assertTrue(boolean.isValid(), boolean.getStatusString())
        self.doc, self.boolean = doc, boolean

    def tearDown(self):
        pump(50)
        for name in self.docs:
            if name in App.listDocuments():
                App.closeDocument(name)

    def newdoc(self, name):
        doc = App.newDocument(name)
        doc.UndoMode = 1
        self.docs.append(doc.Name)
        return doc

    def reopen(self, guiDocument=True):
        """Saves from the GUI and opens again, with or without GuiDocument.xml"""
        path = os.path.join(self.dir, "b%d.FCStd" % len(self.docs))
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        pump(50)
        if not guiDocument:
            stripped = path[:-6] + "-app.FCStd"
            with zipfile.ZipFile(path) as src, zipfile.ZipFile(stripped, "w") as dst:
                for item in src.infolist():
                    if item.filename != "GuiDocument.xml":
                        dst.writestr(item, src.read(item.filename))
            path = stripped
        self.doc = App.openDocument(path)
        self.docs.append(self.doc.Name)
        pump(100)
        self.boolean = self.doc.getObject("Boolean_Cut")

    def group(self):
        """The tools display: the first child of the mode switch (the constructor adds it first)"""
        node = self.boolean.ViewObject.SwitchNode.getChild(0)
        self.assertEqual(node.getTypeId().getName().getString(), "Group")
        return node

    def toolsBox(self):
        from pivy import coin

        action = coin.SoGetBoundingBoxAction(coin.SbViewportRegion(100, 100))
        action.apply(self.group())
        box = action.getBoundingBox()
        return box.getMin().getValue(), box.getMax().getValue()

    def assertToolsBox(self, lo, hi):
        got = self.toolsBox()
        for a, b in zip(got[0] + got[1], lo + hi):
            self.assertAlmostEqual(a, b, delta=TOL, msg="tools box %s, expected %s %s" % (got, lo, hi))

    def assertToolsShown(self, lo=(2, 2, -5), hi=(19, 19, 15)):
        self.assertEqual(self.group().getNumChildren(), len(self.boolean.Group))
        self.assertToolsBox(lo, hi)

    def test_result_open_leaves_tools_unmeshed(self):
        """B1: Display = Result, after the open the tools display is empty (was 2 meshes)"""
        self.assertEqual(self.boolean.ViewObject.Display, "Result")
        self.reopen()
        self.assertEqual(self.boolean.ViewObject.Display, "Result")
        self.assertEqual(self.group().getNumChildren(), 0)

    def test_result_open_without_gui_document(self):
        """B1 on a file without GuiDocument.xml (the App restores alone trigger it there)"""
        self.reopen(guiDocument=False)
        self.assertEqual(self.boolean.ViewObject.Display, "Result")
        self.assertEqual(self.group().getNumChildren(), 0)

    def test_label_change_meshes_nothing(self):
        """B2: a property change of the Boolean while Display = Result meshes nothing (was 2)"""
        before = meshes()
        self.boolean.Label = "x"
        pump(50)
        self.assertEqual(meshes() - before, 0)

    def test_tools_display_fills_and_follows(self):
        """B3: Display = Tools shows both tools, follows a tool's change, and survives a reopen"""
        before = meshes()
        self.boolean.ViewObject.Display = "Tools"
        self.assertEqual(meshes() - before, 2)
        self.assertToolsShown()
        self.doc.getObject("Cyl").Radius = 5
        self.doc.recompute()
        pump(50)
        self.assertToolsShown(lo=(0, 0, -5))
        self.reopen()
        self.assertEqual(self.boolean.ViewObject.Display, "Tools")
        self.assertToolsShown(lo=(0, 0, -5))

    def test_back_and_forth(self):
        """B4: Result -> Tools -> Result -> change a tool -> Tools shows the changed tool"""
        vo = self.boolean.ViewObject
        vo.Display = "Tools"
        self.assertToolsShown()
        vo.Display = "Result"
        self.doc.getObject("Cyl").Radius = 5
        self.doc.recompute()
        pump(50)
        vo.Display = "Tools"
        self.assertToolsShown(lo=(0, 0, -5))

    def shown(self):
        """The mode switch's child that is drawn: 0 the tools, above it the result, -1 nothing"""
        return self.boolean.ViewObject.SwitchNode.whichChild.getValue()

    def test_tools_are_drawn(self):
        """Display = Tools draws the tools, not the result, and Result the result again; after a hide
        and show, another DisplayMode and a reopen too (ops#1500: the result stayed drawn)"""
        vo = self.boolean.ViewObject
        result = self.shown()
        self.assertGreater(result, 0)
        vo.Display = "Tools"
        self.assertEqual(self.shown(), 0)
        vo.hide()
        self.assertEqual(self.shown(), -1)
        vo.show()
        self.assertEqual(self.shown(), 0)
        vo.DisplayMode = "Wireframe"
        self.assertEqual(self.shown(), 0)
        vo.DisplayMode = "Flat Lines"
        self.assertEqual(self.shown(), 0)
        vo.Display = "Result"
        self.assertEqual(self.shown(), result)
        vo.Display = "Tools"
        self.reopen()
        self.assertEqual(self.shown(), 0)
        self.assertToolsShown()

    def test_display_of_a_hidden_boolean(self):
        """Display changed while the Boolean is hidden does not show it (ops#1500)"""
        vo = self.boolean.ViewObject
        vo.hide()
        for display, drawn in (("Tools", 0), ("Result", 1)):
            vo.Display = display
            self.assertEqual(self.shown(), -1, display)
            vo.show()
            self.assertEqual(min(self.shown(), 1), drawn, display)
            vo.hide()

    def test_display_while_a_tool_body_is_active(self):
        """Display changed while a tool's Body is active is drawn at once and stays when that Body
        is no longer active; a hidden Boolean stays hidden (ops#1500)"""
        vo = self.boolean.ViewObject
        view = Gui.ActiveDocument.ActiveView
        result = self.shown()
        for display, drawn in (("Tools", 0), ("Result", result)):
            view.setActiveObject("pdbody", self.doc.getObject("CylTool"))
            vo.Display = display
            self.assertEqual(self.shown(), drawn, display)
            view.setActiveObject("pdbody", None)
            self.assertEqual(self.shown(), drawn, display)
        vo.hide()
        view.setActiveObject("pdbody", self.doc.getObject("CylTool"))
        for display in ("Tools", "Result"):
            vo.Display = display
            self.assertEqual(self.shown(), -1, display)
        view.setActiveObject("pdbody", None)
        self.assertEqual(self.shown(), -1)

    def test_visibility_activation_undo(self):
        """B5: with Tools, the display matches Group after hide/show, a Body's activation and undo/redo"""
        vo = self.boolean.ViewObject
        vo.Display = "Tools"
        vo.hide()
        vo.show()
        pump(50)
        self.assertToolsShown()
        view = Gui.ActiveDocument.ActiveView
        view.setActiveObject("pdbody", self.doc.getObject("CylTool"))
        pump(50)
        view.setActiveObject("pdbody", None)
        pump(50)
        self.assertToolsShown()
        self.doc.openTransaction("remove")
        self.boolean.removeObject(self.doc.getObject("SphTool"))
        self.doc.commitTransaction()
        self.doc.recompute()
        pump(50)
        self.assertEqual(self.group().getNumChildren(), 1)
        self.assertToolsBox((2, 2, -5), (8, 8, 15))
        self.doc.undo()
        self.doc.recompute()
        pump(50)
        self.assertToolsShown()
        self.doc.redo()
        self.doc.recompute()
        pump(50)
        self.assertEqual(self.group().getNumChildren(), 1)
