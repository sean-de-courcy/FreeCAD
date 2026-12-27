# SPDX-License-Identifier: LGPL-2.1-or-later

"""A Body that shows its members does not mesh its own Shape (FreeCAD-CH ops#1303 fix 8).

In "Through" mode a Body draws its members, but its own nodes were filled too, with a copy of its
Tip's solid: at every open and at every recompute (77 s of one open). They are filled now when they
come to be drawn, or when an edge or vertex of the Body itself is asked for.

Designed geometry: Body `Part`, a 20 x 20 x 10 box with a cylinder of radius 2 and height 5 on top
at (15, 15) (`Boss`, the Tip), so its solid is 15 high; Body `Other`, a 5 x 5 x 5 box at x = 40;
`Link1` links `Part`. `Round`, made where it is needed: a cylinder of radius 7, so 14 wide; the box of
its display mesh is narrower."""

import json
import os
import struct
import tempfile
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from pivy import coin  # noqa: F401 (RootNode needs it loaded)

V = App.Vector
TOL = 0.5


def pump(ms=100):
    from PySide import QtCore, QtWidgets

    end = QtCore.QDeadlineTimer(ms)
    while not end.hasExpired():
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


def ownMesh(obj):
    """The size of the box of the provider's own mesh, or None when its node holds no point"""
    root = obj.ViewObject.RootNode
    for i in range(root.getNumChildren()):
        node = root.getChild(i)
        if node.getTypeId().getName().getString() == "Coordinate3":
            points = [p.getValue() for p in node.point.getValues()]
            if not points:
                return None
            return tuple(max(p[k] for p in points) - min(p[k] for p in points) for k in range(3))
    return None


class TestBodyOwnMeshGui(unittest.TestCase):
    def setUp(self):
        if not App.GuiUp:
            self.skipTest("GUI not available")
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        self.dir = tempfile.mkdtemp(prefix="bodymesh")
        self.docs = []
        doc = App.newDocument(type(self).__name__)
        doc.UndoMode = 1
        self.docs.append(doc.Name)
        body = doc.addObject("PartDesign::Body", "Part")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 20, 20, 10
        boss = body.newObject("PartDesign::AdditiveCylinder", "Boss")
        boss.Radius, boss.Height = 2, 5
        boss.Placement = App.Placement(V(15, 15, 10), App.Rotation())
        other = doc.addObject("PartDesign::Body", "Other")
        cube = other.newObject("PartDesign::AdditiveBox", "Cube")
        cube.Length = cube.Width = cube.Height = 5
        cube.Placement = App.Placement(V(40, 0, 0), App.Rotation())
        link = doc.addObject("App::Link", "Link1")
        link.LinkedObject = body
        link.Placement = App.Placement(V(0, 40, 0), App.Rotation())
        doc.recompute()
        self.doc = doc
        for name in ("Part", "Boss", "Other", "Cube"):
            self.assertTrue(doc.getObject(name).isValid(), name)

    def tearDown(self):
        pump(50)
        for name in self.docs:
            if name in App.listDocuments():
                App.closeDocument(name)

    def addRound(self):
        body = self.doc.addObject("PartDesign::Body", "Round")
        cylinder = body.newObject("PartDesign::AdditiveCylinder", "Cylinder")
        cylinder.Radius, cylinder.Height = 7, 9
        cylinder.Placement = App.Placement(V(0, 80, 0), App.Rotation())
        self.doc.recompute()
        return body

    def reopen(self):
        path = os.path.join(self.dir, "b%d.FCStd" % len(self.docs))
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        pump(50)
        self.doc = App.openDocument(path)
        self.docs.append(self.doc.Name)
        pump(100)

    def assertMesh(self, name, size):
        mesh = ownMesh(self.doc.getObject(name))
        if size is None:
            self.assertIsNone(mesh, name)
            return
        self.assertIsNotNone(mesh, name)
        for got, expected in zip(mesh, size):
            self.assertAlmostEqual(got, expected, delta=TOL, msg="%s %s" % (name, mesh))

    def testOpenMeshesTheTipOnly(self):
        self.reopen()
        self.assertMesh("Part", None)
        self.assertMesh("Other", None)
        self.assertMesh("Boss", (20, 20, 15))
        self.assertMesh("Cube", (5, 5, 5))

    def testTipModeMeshesTheBody(self):
        self.reopen()
        part = self.doc.Part
        part.ViewObject.DisplayModeBody = "Tip"
        self.assertMesh("Part", (20, 20, 15))
        # back, changed, and to Tip again: the new solid
        part.ViewObject.DisplayModeBody = "Through"
        self.doc.Box.Length = 30
        self.doc.recompute()
        self.assertMesh("Boss", (30, 20, 15))
        self.assertMesh("Part", (20, 20, 15))
        part.ViewObject.DisplayModeBody = "Tip"
        self.assertMesh("Part", (30, 20, 15))

    def testHiddenBodyIsMeshedWhenShown(self):
        self.reopen()
        part = self.doc.Part
        part.ViewObject.Visibility = False
        part.ViewObject.DisplayModeBody = "Tip"
        part.ViewObject.Visibility = True
        self.assertMesh("Part", (20, 20, 15))

    def testSavedInTipModeOpensMeshed(self):
        self.doc.Part.ViewObject.DisplayModeBody = "Tip"
        self.reopen()
        self.assertEqual(self.doc.Part.ViewObject.DisplayModeBody, "Tip")
        self.assertMesh("Part", (20, 20, 15))
        self.assertMesh("Other", None)

    def testLinkDoesNotMeshTheBody(self):
        self.reopen()
        link = self.doc.Link1
        # hidden, so that only the Link asks for the Body's nodes
        self.doc.Part.ViewObject.Visibility = False
        link.ViewObject.Visibility = False
        link.ViewObject.Visibility = True
        pump(50)
        self.assertMesh("Part", None)
        # and the Link draws the solid, 40 along y
        box = link.ViewObject.getBoundingBox()
        self.assertAlmostEqual(box.YMin, 40, delta=TOL)
        self.assertAlmostEqual(box.ZLength, 15, delta=TOL)

    def testOnlyTheBodysOwnEdgeAsksForItsMesh(self):
        self.reopen()
        name = self.doc.Name
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(name, "Part", "Boss.Edge1")
        pump(50)
        self.assertMesh("Part", None)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(name, "Part", "Edge1")
        pump(50)
        self.assertMesh("Part", (20, 20, 15))
        Gui.Selection.clearSelection()

    def testMappedNameOfTheBodysEdgeAsksForItsMesh(self):
        self.reopen()
        mapped = self.doc.Part.Shape.getElementMappedName("Edge1")
        mapped = mapped[0] if isinstance(mapped, tuple) else mapped
        self.assertNotEqual(mapped, "Edge1")
        self.assertMesh("Part", None)
        Gui.Selection.addSelection(self.doc.Name, "Part", ";" + mapped.lstrip(";") + ".Edge1")
        pump(50)
        self.assertMesh("Part", (20, 20, 15))
        Gui.Selection.clearSelection()

    def testPickOverAMemberDoesNotMeshTheBody(self):
        self.reopen()
        self.doc.Link1.ViewObject.Visibility = False
        view = Gui.getDocument(self.doc.Name).activeView()
        view.viewTop()
        view.fitAll()
        pump(200)
        info = view.getObjectInfo(view.getPointOnViewport(V(5, 5, 10)))
        self.assertIsNotNone(info, "nothing under the point")
        self.assertIn("Face", info["Component"])
        self.assertMesh("Part", None)

    def testExportsAMeshToGltf(self):
        """A shown Body, a hidden one and its Tip alone export the same mesh, and keep none"""
        import ImportGui

        self.addRound()
        self.reopen()

        def points(objects):
            path = os.path.join(self.dir, "out.glb")
            ImportGui.export(objects, path)
            with open(path, "rb") as fh:
                data = fh.read()
            size = struct.unpack("<I", data[12:16])[0]
            content = json.loads(data[20 : 20 + size])
            return sum(
                content["accessors"][primitive["attributes"]["POSITION"]]["count"]
                for mesh in content.get("meshes", [])
                for primitive in mesh["primitives"]
            )

        # A cylinder: more points than the 24 a box has
        shown = points([self.doc.Round])
        self.assertGreater(shown, 24)
        self.assertEqual(points([self.doc.Cylinder]), shown)
        self.doc.Round.ViewObject.Visibility = False
        self.assertEqual(points([self.doc.Round]), shown)
        self.assertMesh("Round", None)
        self.assertAlmostEqual(self.doc.Round.Shape.BoundBox.YLength, 14, delta=1e-6)

    def testBoxOfTheBodysShapeIsExact(self):
        """And stays so when an edge of the Body is highlighted: what is computed from it is saved"""
        self.addRound()
        self.reopen()
        width = self.doc.addObject("Part::Box", "Width")
        width.setExpression("Length", "Round.Shape.BoundBox.YLength")
        self.doc.recompute()
        self.assertAlmostEqual(width.Length.Value, 14, delta=1e-6)
        Gui.Selection.addSelection(self.doc.Name, "Round", "Edge1")
        pump(50)
        Gui.Selection.clearSelection()
        self.assertMesh("Round", (14, 14, 9))
        self.assertAlmostEqual(self.doc.Round.Shape.BoundBox.YLength, 14, delta=1e-6)
        width.touch()
        self.doc.recompute()
        self.assertAlmostEqual(width.Length.Value, 14, delta=1e-6)

    def testLinkToAHiddenBodySwitchedToTip(self):
        self.reopen()
        part = self.doc.Part
        part.ViewObject.Visibility = False
        part.ViewObject.DisplayModeBody = "Tip"
        self.doc.Box.Length = 30
        self.doc.recompute()
        pump(50)
        box = self.doc.Link1.ViewObject.getBoundingBox()
        self.assertAlmostEqual(box.XLength, 30, delta=TOL)
        self.assertAlmostEqual(box.YMin, 40, delta=TOL)
        self.assertMesh("Part", (30, 20, 15))

    def testBooleanPutsItsToolBodyBack(self):
        """A hidden tool Body in "Tip", put on its members while it is the active Body and changed
        meanwhile: a Link to it draws its new solid after"""
        self.reopen()
        doc, part, other = self.doc, self.doc.Part, self.doc.Other
        doc.Cube.Placement = App.Placement(V(18, 0, 0), App.Rotation())
        part.ViewObject.DisplayModeBody = "Tip"
        boolean = other.newObject("PartDesign::Boolean", "Boolean")
        boolean.Type = "Fuse"
        boolean.addObjects([part])
        doc.recompute()
        self.assertTrue(boolean.isValid())
        part.ViewObject.Visibility = False
        view = Gui.getDocument(doc.Name).activeView()
        view.setActiveObject("pdbody", part)
        pump(100)
        doc.Box.Length = 30
        doc.recompute()
        pump(50)
        view.setActiveObject("pdbody", other)
        pump(100)
        self.assertEqual(part.ViewObject.DisplayModeBody, "Tip")
        self.assertMesh("Part", (30, 20, 15))
        self.assertAlmostEqual(doc.Link1.ViewObject.getBoundingBox().XLength, 30, delta=TOL)

    def testStoppedBodyAndItsRepair(self):
        self.reopen()
        body = self.doc.Part
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (self.doc.Boss, ["Edge1"])
        fillet.Radius = 500
        self.doc.recompute()
        self.assertFalse(fillet.isValid())
        self.assertMesh("Part", None)
        fillet.Radius = 0.5
        self.doc.recompute()
        self.assertTrue(fillet.isValid())
        self.assertMesh("Part", None)
        self.assertMesh("Fillet", (20, 20, 15))

    def testDeviationIsKeptForLater(self):
        self.addRound()
        self.reopen()
        body = self.doc.Round

        def count():
            root = body.ViewObject.RootNode
            for i in range(root.getNumChildren()):
                node = root.getChild(i)
                if node.getTypeId().getName().getString() == "Coordinate3":
                    return node.point.getNum()
            return 0

        body.ViewObject.DisplayModeBody = "Tip"
        coarse = count()
        body.ViewObject.DisplayModeBody = "Through"
        body.ViewObject.AngularDeflection = 5
        self.assertEqual(count(), coarse)
        body.ViewObject.DisplayModeBody = "Tip"
        self.assertGreater(count(), 2 * coarse)

    def testDrawStyleKeepsTheMembers(self):
        self.reopen()
        before = self.doc.Part.ViewObject.getBoundingBox()
        self.addCleanup(Gui.runCommand, "Std_DrawStyle", 0)
        Gui.runCommand("Std_DrawStyle", 3)
        pump(50)
        after = self.doc.Part.ViewObject.getBoundingBox()
        for side in ("XLength", "YLength", "ZLength"):
            self.assertAlmostEqual(getattr(after, side), getattr(before, side), delta=TOL)
        self.assertMesh("Part", None)
