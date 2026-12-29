# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1552: a tool that a Boolean has to repair gives the result the names a valid one gives.

Half an ellipsoid with a blind hole in its flat side is cut from a plate. The flat side runs through
both poles of the ellipsoid, so its face has a zero-length edge at each pole. In the valid tool those
edges span the half turn that is left; in the spoiled one they span the whole turn, as an uncut
ellipsoid's do. Nothing else differs, but the spoiled one fails OCCT's check and the Boolean repairs
it. The repair rebuilds the ellipsoid's face without a history: it was named from its edges then,
the edge it makes in the plate changed its name with it, and a reference to that edge was lost once
an edit had moved it.

A real model comes to the same by a sketch solved again from its last solution: 1e-11 mm decide
which range the edges get.

Designed geometry only.
"""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector


def halfEllipsoid():
    """Semi-axes 10, 10 and 6 (its poles on z), y > 0, with a hole of r 2, 3 deep, along y."""
    scale = App.Matrix()
    scale.scale(10, 10, 6)
    whole = Part.makeSphere(1).transformGeometry(scale)
    half = whole.cut(Part.makeBox(30, 30, 30, V(-15, -30, -15)))
    return half.cut(Part.makeCylinder(2, 3, V(0, 0, 0), V(0, 1, 0))).Solids[0]


def reread(text):
    shape = Part.Shape()
    shape.importBrepFromString(text)
    return shape


def spoiled(text):
    """The shape of a BREP text, the curves of its zero-length edges on their face lengthened from
    half a turn to a whole one, and how many were."""
    lines = text.split("\n")
    count = 0
    start = next(i for i, line in enumerate(lines) if line.startswith("TShapes"))
    for i in range(start, len(lines)):
        # an edge: its tolerance and flags (the last one: degenerated), then its curves up to a 0
        if lines[i].strip() != "Ed" or lines[i + 1].split()[3] != "1":
            continue
        i += 2
        while lines[i].split()[0] != "0":
            words = lines[i].split()
            if words[0] == "2" and abs(float(words[5]) - math.pi) < 1e-9:
                lines[i] = " ".join(words[:5] + [repr(2 * math.pi)])
                count += 1
            i += 1
    return reread("\n".join(lines)), count


class TestRepairedToolNames(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("RepairedTool")
        self.doc.HistoryAlgorithm = "V2"
        text = halfEllipsoid().exportBrepToString()
        self.valid = reread(text)
        self.invalid, count = spoiled(text)
        self.assertEqual(count, 2)
        self.assertTrue(self.valid.isValid())
        self.assertFalse(self.invalid.isValid())
        for shape in (self.valid, self.invalid):
            names = {}
            for kind in ("Face", "Edge", "Vertex"):
                for i in range(len(getattr(shape, "Vertexes" if kind == "Vertex" else kind + "s"))):
                    names[f"Tool{kind}{i + 1}"] = f"{kind}{i + 1}"
            shape.ElementMap = names
        plate = self.doc.addObject("Part::Box", "Plate")
        plate.Length, plate.Width, plate.Height = 40, 30, 40
        plate.Placement.Base = V(-20, 1, -20)
        self.tool = self.doc.addObject("Part::Feature", "Tool")
        self.tool.Shape = self.valid
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = plate
        toolBody = self.doc.addObject("PartDesign::Body", "ToolBody")
        toolBody.BaseFeature = self.tool
        self.doc.recompute()
        self.cut = body.newObject("PartDesign::Boolean", "Cut")
        self.cut.Type = "Cut"
        self.cut.setObjects([toolBody])
        self.doc.recompute()
        self.assertCut()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def setTool(self, shape, x=0.0):
        self.tool.Shape = shape
        self.tool.Placement.Base = V(x, 0, 0)
        self.doc.recompute()
        self.assertCut()

    def assertCut(self):
        self.assertTrue(self.cut.isValid())
        self.assertTrue(self.cut.Shape.isValid())
        # half the ellipsoid from y = 1 on, without the hole's last 2 mm
        removed = math.pi * 60 * (10 - 1 - (1000 - 1) / 300) - math.pi * 4 * 2
        self.assertAlmostEqual(self.cut.Shape.Volume, 48000 - removed, delta=1e-3)

    def names(self):
        return dict(self.cut.Shape.ElementReverseMap)

    def rim(self, x=0.0):
        """The ellipsoid's edge in the plate's front, y = 1, found by where it is."""
        found = [
            f"Edge{i + 1}"
            for i, edge in enumerate(self.cut.Shape.Edges)
            if abs(edge.BoundBox.YMax - 1) < 1e-4
            and abs(edge.BoundBox.YMin - 1) < 1e-4
            and abs(edge.BoundBox.XLength - 20 * math.sqrt(0.99)) < 1e-2
        ]
        self.assertEqual(len(found), 1)
        middle = self.cut.Shape.getElement(found[0]).BoundBox.Center
        self.assertAlmostEqual(middle.x, x, delta=1e-3)
        return found[0]

    def testSameNames(self):
        first = self.names()
        self.setTool(self.invalid)
        self.assertEqual(self.names(), first)
        self.setTool(self.valid)
        self.assertEqual(self.names(), first)

    def testEditAndBack(self):
        """The tool moves by 0.1, then goes back and needs the repair now."""
        reader = self.doc.addObject("App::FeaturePython", "Reader")
        reader.addProperty("App::PropertyLinkSubList", "Refs")
        reader.Refs = [(self.cut, [self.rim()])]
        self.doc.recompute()
        for shape, x in ((self.valid, 0.1), (self.invalid, 0.0), (self.valid, 0.0)):
            self.setTool(shape, x)
            self.assertEqual([s for _, subs in reader.Refs for s in subs], [self.rim(x)])
            guessed = [r for r in App.getReferenceReport(reader) if r.get("guess_kind")]
            self.assertEqual(guessed, [])


if __name__ == "__main__":
    unittest.main()
