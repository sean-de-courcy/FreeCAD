# SPDX-License-Identifier: LGPL-2.1-or-later

"""A Body and its Tip, whose Shape it copies, are meshed for the display once (FreeCAD-CH ops#1303).

The first of the two to be rendered is meshed; the other takes its mesh, face by face, where it is
the one it would get itself (Part::copyMesh, tests/src/Mod/Part/App/MeshCopy.cpp). So what a Body
draws doesn't change; `ViewObject.MeshCopiedFaces` tells how many faces were taken.

Designed geometry: Body `Part`, a 20 x 16 x 10 box (`Box`) with a cylinder of radius 3 and height 15
at its corner (`Boss`, the Tip)."""

import os
import tempfile
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from pivy import coin  # noqa: F401 (RootNode needs it loaded)


def points(obj):
    """The points the object's own node draws"""
    root = obj.ViewObject.RootNode
    for i in range(root.getNumChildren()):
        node = root.getChild(i)
        if node.getTypeId().getName().getString() == "Coordinate3":
            return [tuple(p.getValue()) for p in node.point.getValues()]
    return None


class TestBodyTipMeshGui(unittest.TestCase):
    def setUp(self):
        if not App.GuiUp:
            self.skipTest("GUI not available")
        self.dir = tempfile.TemporaryDirectory(prefix="bodytipmesh")
        self.addCleanup(self.dir.cleanup)
        self.doc = App.newDocument("BodyTipMesh")
        self.addCleanup(lambda: App.closeDocument(self.doc.Name))
        body = self.doc.addObject("PartDesign::Body", "Part")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 20, 16, 10
        boss = body.newObject("PartDesign::AdditiveCylinder", "Boss")
        boss.Radius, boss.Height = 3, 15
        self.doc.recompute()
        self.assertTrue(boss.isValid())
        self.assertEqual(body.Tip, boss)

    def copied(self, name):
        return self.doc.getObject(name).ViewObject.MeshCopiedFaces

    def assertDrawnAsMeshedAlone(self):
        """The Body draws what the same shape draws that has no Tip"""
        body = self.doc.Part
        alone = self.doc.addObject("Part::Feature", "Alone")
        alone.ViewObject.Deviation = body.ViewObject.Deviation
        alone.ViewObject.AngularDeflection = body.ViewObject.AngularDeflection
        alone.Shape = body.Shape.copy()
        self.assertEqual(alone.ViewObject.MeshCopiedFaces, 0)
        drawn, expected = points(body), points(alone)
        self.doc.removeObject("Alone")
        self.assertGreater(len(expected), 50)
        self.assertEqual(drawn, expected)

    def testBodyTakesTheTipsMesh(self):
        self.assertEqual(self.copied("Part"), len(self.doc.Part.Shape.Faces))
        self.assertEqual(self.copied("Boss"), 0)
        self.assertDrawnAsMeshedAlone()

    def testAnEditIsDrawn(self):
        self.doc.Box.Length = 30
        self.doc.recompute()
        self.assertEqual(self.copied("Part"), len(self.doc.Part.Shape.Faces))
        self.assertAlmostEqual(max(p[0] for p in points(self.doc.Part)), 30, delta=1e-4)
        self.assertDrawnAsMeshedAlone()

    def testOpenMeshesOnce(self):
        path = os.path.join(self.dir.name, "body.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        faces = len(self.doc.Part.Shape.Faces)
        self.assertEqual(sorted((self.copied("Part"), self.copied("Boss"))), [0, faces])
        self.assertDrawnAsMeshedAlone()

    def testStaleBodyKeepsItsOwnShape(self):
        """The Tip recomputed alone: the Body still has the solid from before, and draws it"""
        self.doc.Box.Length = 30
        self.doc.Box.recompute()
        self.doc.Boss.recompute()
        body = self.doc.Part
        self.assertAlmostEqual(max(v.X for v in self.doc.Boss.Shape.Vertexes), 30)
        self.assertAlmostEqual(max(v.X for v in body.Shape.Vertexes), 20)
        body.ViewObject.Deviation = 0.2
        self.assertAlmostEqual(
            max(p[0] for p in points(body)), max(v.X for v in body.Shape.Vertexes), delta=1e-4
        )
        self.assertDrawnAsMeshedAlone()

    def testMovedBodyIsMeshedItself(self):
        """The Body placed and turned, its mesh made in that place: not the Tip's"""
        body = self.doc.Part
        body.Placement = App.Placement(App.Vector(5, 0, 0), App.Rotation(App.Vector(1, 1, 0), 30))
        self.doc.Box.Length = 25
        self.doc.recompute()
        self.assertEqual(self.copied("Part"), 0)
        self.assertGreater(len(points(body)), 50)


if __name__ == "__main__":
    unittest.main()
