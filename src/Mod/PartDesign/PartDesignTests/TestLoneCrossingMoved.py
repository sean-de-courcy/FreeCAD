# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1497: a moved lone crossing with a role keeps its name, warned, when its sides are kept.

A vertex where an edge of one input goes through a face of the other is named by the side the
edge goes to (`...;FUS;out;V;0;GEN,ORD` or `;in;`). Saved alone and alone now, moved with nothing
at its old place, it broke ("a twin, 1 saved, 1 now", the literal stop of PR 390 round 2d). It now
resolves to the vertex its name gives, with a warning, when the vertex's sides (the directions of
its edges away from it) are the saved ones; with other sides it still breaks.

ops#1455: on a round wall every move turns the edges at the crossing. The record also names the
three edges and says which way round they stand, so a crossing that slid along the wall is kept,
warned, and the edge's other crossing, the mirror image, still breaks. A binder that carries the
vertex alone hands its support's corner on.

Quiet where geometry allows one crossing: a straight edge meets a plane once, so when every face
at the vertex is a plane and every edge a line, and the move is shorter than each of those edges,
the reference follows its vertex without a record or a warning, as in Onshape. A longer move, a
curved face or edge, or a reference that already holds a record stays warned.

Designed geometry only. V2: a plate 20 x 20 x 10 (Pad0) and Pad1, the rectangle x 15..25, y
Y0..25 (Y0 = 15) from z = 5 to 15: its low edge (y = Y0, z = 5) leaves the plate through the face
x = 20 at A = (20, Y0, 5) (`out`), and the plate's top edge (x = 20, z = 10) enters Pad1 through
its face y = Y0 at B = (20, Y0, 10) (`in`). A sketch S2 on XY takes a crossing as external
geometry, with a point on it.
"""

import math
import os
import re
import shutil
import tempfile
import unittest
import zipfile
from xml.etree import ElementTree

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
# The kind of the record a moved lone crossing kept by its name leaves (ops#1497)
KEPT = "moved"
# Y0 for a move of A by 7, longer than its shortest edge (5): kept with a warning
LONG = 8


def rect(sk, x0, y0, x1, y1):
    """A rectangle; its constraints 8, 9, 10, 11 are x0, y0, x1, y1."""
    p = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
    for i in range(4):
        sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
    sk.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
    sk.addConstraint([C("Horizontal", 0), C("Horizontal", 2), C("Vertical", 1), C("Vertical", 3)])
    sk.addConstraint(
        [
            C("DistanceX", -1, 1, 0, 1, x0),
            C("DistanceY", -1, 1, 0, 1, y0),
            C("DistanceX", -1, 1, 1, 2, x1),
            C("DistanceY", -1, 1, 1, 2, y1),
        ]
    )


def sidesAt(shape, point):
    """The directions of the edges of `shape` away from its vertex at `point`."""
    sides = []
    for e in shape.Edges:
        for end, sign in ((e.FirstParameter, 1), (e.LastParameter, -1)):
            if e.valueAt(end).distanceToPoint(point) < 1e-7:
                t = e.tangentAt(end) * sign
                t.normalize()
                sides.append(t)
    return sides


def sidesAgree(a, b, tol=1e-6):
    if len(a) != len(b):
        return False
    left = list(b)
    for d in a:
        k = next((i for i, e in enumerate(left) if (d - e).Length < tol), None)
        if k is None:
            return False
        left.pop(k)
    return True


class TestLoneCrossingMoved(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("LoneCrossingMoved")
        self.doc.UndoMode = 1
        self.folder = tempfile.mkdtemp(prefix="LoneCrossing")

    def tearDown(self):
        for name in list(App.listDocuments()):
            if name.startswith("LoneCrossingMoved"):
                App.closeDocument(name)
        shutil.rmtree(self.folder, True)

    # -- the models --------------------------------------------------------------------------

    def build(self, base="plate", r=(15, 15, 25, 25), z1=5, l1=10, refine=True, pattern=None, chamfer=None):
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        xy = body.Origin.OriginFeatures[3]
        if base == "torus":
            pad0 = body.newObject("PartDesign::AdditiveTorus", "Torus")
            pad0.Radius1 = 20
            pad0.Radius2 = 5
        else:
            s0 = body.newObject("Sketcher::SketchObject", "S0")
            s0.AttachmentSupport = (xy, [""])
            s0.MapMode = "FlatFace"
            if base == "disc":
                s0.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10.0))
                s0.addConstraint([C("Coincident", 0, 3, -1, 1), C("Radius", 0, 10.0)])
            else:
                rect(s0, 0, 0, 20, 20)
            pad0 = body.newObject("PartDesign::Pad", "Pad0")
            pad0.Profile = s0
            pad0.Length = 10
        if chamfer:
            doc.recompute()
            [edge] = [
                "Edge%d" % (i + 1)
                for i, e in enumerate(pad0.Shape.Edges)
                if all(abs(v.X - 20) < 1e-7 and abs(v.Z - 10) < 1e-7 for v in e.Vertexes)
            ]
            cut = body.newObject("PartDesign::Chamfer", "Chamfer")
            cut.Base = (pad0, [edge])
            cut.Size = chamfer
        s1 = body.newObject("Sketcher::SketchObject", "S1")
        s1.AttachmentSupport = (xy, [""])
        s1.MapMode = "FlatFace"
        s1.AttachmentOffset = App.Placement(V(0, 0, z1), App.Rotation())
        rect(s1, *r)
        pad1 = body.newObject("PartDesign::Pad", "Pad1")
        pad1.Profile = s1
        pad1.Length = l1
        pad1.Refine = refine
        tip = pad1
        if pattern:
            pat = body.newObject("PartDesign::LinearPattern", "Pattern")
            pat.Originals = [pad1]
            pat.Direction = (doc.getObject("V_Axis") or body.Origin.OriginFeatures[1], [""])
            pat.Reversed = True
            pat.Length = 12
            pat.Occurrences = pattern
            pat.Refine = refine
            body.Tip = pat
            tip = pat
        doc.recompute()
        self.assertTrue(tip.isValid(), tip.getStatusString())
        self.body, self.s1, self.tip = body, s1, tip
        return tip

    def vertexAt(self, point):
        sh = self.tip.Shape
        [name] = [
            "Vertex%d" % (i + 1)
            for i, v in enumerate(sh.Vertexes)
            if v.Point.distanceToPoint(point) < 1e-7
        ]
        return name, sh.getElementMappedName(name)

    def external(self, point, role="out"):
        """S2 on XY: the crossing at `point` as external geometry, a point on it."""
        vertex, mapped = self.vertexAt(point)
        # the name ends in the role (a later encoder change must not empty these tests)
        self.assertTrue(mapped.rstrip(";_").endswith(";%s;V;0;GEN,ORD" % role), mapped)
        s2 = self.body.newObject("Sketcher::SketchObject", "S2")
        s2.AttachmentSupport = (self.body.Origin.OriginFeatures[3], [""])
        s2.MapMode = "FlatFace"
        s2.addExternal(self.tip.Name, vertex)
        s2.addGeometry(Part.Point(V(point.x - 1, point.y - 1, 0)))
        s2.addConstraint(C("Coincident", 0, 1, -3, 1))
        self.doc.recompute()
        self.s2, self.mapped = s2, mapped
        self.assertClean(point.x, point.y)
        return s2

    def setDatum(self, k, value, sketch=None):
        (sketch or self.s1).setDatum(k, App.Units.Quantity("%.9g mm" % value))

    def edit(self, *datums):
        for k, value in datums:
            self.setDatum(k, value)
        self.doc.recompute()

    # -- what is asserted ----------------------------------------------------------------------

    def link(self, sketch=None):
        [(obj, subs)] = (sketch or self.s2).ExternalGeometry
        return subs[0]

    def savedLink(self, sketch=None):
        """The attributes of the sketch's first ExternalGeometry link, as the document saves it."""
        sketch = sketch or self.s2
        path = os.path.join(self.folder, "Saved.FCStd")
        sketch.Document.saveCopy(path)
        with zipfile.ZipFile(path) as archive:
            root = ElementTree.fromstring(archive.read("Document.xml"))
        for obj in root.iter("Object"):
            if obj.get("name") != sketch.Name:
                continue
            for prop in obj.iter("Property"):
                if prop.get("name") == "ExternalGeometry":
                    return dict(next(prop.iter("Link")).attrib)
        raise AssertionError("no ExternalGeometry saved")

    def point(self, sketch=None):
        g = (sketch or self.s2).Geometry[0]
        return (g.X, g.Y) if hasattr(g, "X") else (g.Center.x, g.Center.y)

    def assertAt(self, x, y, sketch=None):
        px, py = self.point(sketch)
        self.assertAlmostEqual(px, x, delta=1e-7)
        self.assertAlmostEqual(py, y, delta=1e-7)

    def assertClean(self, x, y, sketch=None):
        sketch = sketch or self.s2
        self.assertAt(x, y, sketch)
        self.assertNotIn("Warning", sketch.State)
        self.assertFalse(self.link(sketch).startswith("?"), self.link(sketch))
        self.assertEqual(App.getReferenceReport(sketch), [])
        self.assertNotIn("guess", self.savedLink(sketch))

    def assertWarned(self, x, y, fresh=True, sketch=None, kind=KEPT):
        """Bound with a warning: a record, the Warning state, no `?`; right after the solving
        recompute also the report's entry (tier 4, the block's evidence)."""
        sketch = sketch or self.s2
        self.assertAt(x, y, sketch)
        self.assertFalse(self.link(sketch).startswith("?"), self.link(sketch))
        self.assertIn("Warning", sketch.State)
        self.assertIn("guess", self.savedLink(sketch))
        report = App.getReferenceReport(sketch)
        if fresh:
            self.assertEqual(len(report), 1, report)
            [entry] = report
            self.assertNotEqual(entry["status"], "broken", entry)
            self.assertEqual(entry["tier"], 4, entry)
            self.assertIn("a lone crossing", entry["evidence"])
        if report:
            self.assertEqual(report[0]["guess_kind"], kind, report)

    def assertBroken(self, *words, sketch=None):
        sketch = sketch or self.s2
        self.assertTrue(self.link(sketch).startswith("?"), self.link(sketch))
        [entry] = App.getReferenceReport(sketch)
        self.assertEqual(entry["status"], "broken", entry)
        for w in words:
            self.assertIn(w, entry["evidence"])

    # -- the tests ---------------------------------------------------------------------------

    def testOutCrossingSlides(self):
        """P1: A, Y0 15 -> 16: the crossing slides along the plate's face, its name kept: one
        straight edge through one plane, so quiet."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, 16))
        self.assertClean(20, 16)

    def testCrossingOfAChamfersPlane(self):
        """The pierced face made by a chamfer, its name a level deeper: Pad1's low edge (z = 8) leaves
        the plate through the slanted plane of a 4 x 4 chamfer at (18, Y0, 8). Y0 15 -> 16: quiet;
        15 -> 8: warned."""
        self.build(z1=8, chamfer=4)
        self.external(V(18, 15, 8))
        self.edit((9, 16))
        self.assertClean(18, 16)
        self.assertEqual(self.vertexAt(V(18, 16, 8))[1], self.mapped)
        self.edit((9, 15))
        self.assertClean(18, 15)
        self.edit((9, LONG))
        self.assertWarned(18, LONG)

    def testNotchedCornerFollowsALineOfTheOldCorner(self):
        """Bar A's corner (4, 15) cut by a notch 2 x 3: two corners have the old one's sides, (6, 15) and
        (4, 18). Neither keeps the old corner's name: the reference breaks, never on the notch's inner
        corner (6, 18) or on bar B."""
        bar, n = self.bars()
        vertex, mapped = self.vertexAt(V(4, 15, 10))
        bar.delConstraint(3)  # line 3's end on line 0's start; the datums x0, y0, x1, y1 are 7 to 10 now
        self.setDatum(7, 6, sketch=bar)
        bar.addConstraint([C("DistanceX", -1, 1, 3, 2, 4), C("DistanceY", -1, 1, 3, 2, 18)])
        k = bar.GeometryCount
        bar.addGeometry(Part.LineSegment(V(4, 18, 0), V(6, 18, 0)))
        bar.addGeometry(Part.LineSegment(V(6, 18, 0), V(6, 15, 0)))
        for ends in ((3, 2, k, 1), (k, 2, k + 1, 1), (k + 1, 2, 0, 1)):
            bar.addConstraint(C("Coincident", *ends))
        self.doc.recompute()
        self.assertTrue(self.tip.isValid())
        heirs = [p for p in (V(6, 15, 10), V(4, 18, 10)) if self.vertexAt(p)[1] == mapped]
        self.assertEqual(heirs, [])
        self.assertTrue(self.link(n).startswith("?"), self.link(n))

    def testLongMoveIsWarned(self):
        """P1, Y0 15 -> 8: 7 away, further than the vertex's shortest edge (5): warned."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        self.assertWarned(20, LONG)

    def testPlaneMoves(self):
        """The plate's width 20 -> 21 (S0's x1): the plane moves along the edge, quiet."""
        self.build()
        self.external(V(20, 15, 5))
        self.setDatum(10, 21, sketch=self.doc.getObject("S0"))
        self.doc.recompute()
        self.assertClean(21, 15)

    def testInCrossingSlides(self):
        """P2: B (`in`), Y0 15 -> 15.35."""
        self.build()
        self.external(V(20, 15, 10), role="in")
        self.edit((9, 15.35))
        self.assertClean(20, 15.35)

    def testPatternCrossingSlides(self):
        """P3: the second occurrence's crossing (20, 3, 5) of a LinearPattern, moved 1. The first
        occurrence's crossing has the same sides (a pattern's twins, as ops#1455 section 10's
        ambiguous corpus cases): the name gives the element, the sides only veto it. Warned: a
        copy's number can pass to another copy (testMultiTransformStepDeleted)."""
        tip = self.build(pattern=2)
        self.assertTrue(sidesAgree(sidesAt(tip.Shape, V(20, 3, 5)), sidesAt(tip.Shape, V(20, 15, 5))))
        self.external(V(20, 3, 5))
        self.edit((9, 16))
        self.assertWarned(20, 4)

    def testPatternCountChangedKeepsItsOccurrence(self):
        """P3 variant: occurrences 2 -> 3 over the same length, the referenced crossing (20, 3, 5)
        unmoved (now the third occurrence's): exact or loud, never bound to the occurrence at
        (20, 9, 5)."""
        tip = self.build(pattern=2)
        self.external(V(20, 3, 5))
        tip.Occurrences = 3
        self.doc.recompute()
        px, py = self.point()
        self.assertNotAlmostEqual(py, 9, delta=1e-3)
        if not self.link().startswith("?"):
            self.assertAt(20, 3)

    def testRefineOff(self):
        """P4: A with Refine off, moved 2."""
        self.build(refine=False)
        self.external(V(20, 15, 5))
        self.edit((9, 17))
        self.assertClean(20, 17)

    def testBarThroughPlate(self):
        """P5 (ops#1455 N1, 053's vertex): a bar 10 x 10 x 30 through a plate 40 x 40 x 10; the
        crossing of its edge at (X0, 15) with the plate's top, a circle centred on it; X0 12 -> 13.
        The plate's corner at the origin has the same three sides: the name decides, not the
        sides."""
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        xy = body.Origin.OriginFeatures[3]
        plate = body.newObject("Sketcher::SketchObject", "Plate")
        plate.AttachmentSupport = (xy, [""])
        plate.MapMode = "FlatFace"
        rect(plate, 0, 0, 40, 40)
        pad = body.newObject("PartDesign::Pad", "PadPlate")
        pad.Profile = plate
        pad.Length = 10
        bar = body.newObject("Sketcher::SketchObject", "Bar")
        bar.AttachmentSupport = (xy, [""])
        bar.MapMode = "FlatFace"
        rect(bar, 12, 15, 22, 25)
        padBar = body.newObject("PartDesign::Pad", "PadBar")
        padBar.Profile = bar
        padBar.Length = 30
        doc.recompute()
        self.body, self.s1, self.tip = body, bar, padBar
        self.assertTrue(
            sidesAgree(sidesAt(padBar.Shape, V(12, 15, 10)), sidesAt(padBar.Shape, V(0, 0, 0)))
        )
        vertex, mapped = self.vertexAt(V(12, 15, 10))
        self.assertTrue(mapped.rstrip(";_").endswith("GEN,ORD"), mapped)
        n = body.newObject("Sketcher::SketchObject", "N")
        n.AttachmentSupport = (xy, [""])
        n.MapMode = "FlatFace"
        n.AttachmentOffset = App.Placement(V(0, 0, 10), App.Rotation())
        n.addExternal(padBar.Name, vertex)
        n.addGeometry(Part.Circle(V(12, 15, 0), V(0, 0, 1), 2), False)
        n.addConstraint(C("Coincident", 0, 3, -3, 1))
        n.addConstraint(C("Radius", 0, 2))
        doc.recompute()
        self.assertClean(12, 15, sketch=n)
        # x0 and x1 together: the bar keeps its width
        self.setDatum(10, 23, sketch=bar)
        self.setDatum(8, 13, sketch=bar)
        doc.recompute()
        self.assertClean(13, 15, sketch=n)
        self.assertEqual(n.DoF, 0)
        self.assertTrue(n.isValid())

    def testMirroredThroughADiscBreaks(self):
        """P6: the 1 -> 1 case the stop still guards, and the corner with it. A disc of radius 10; Pad1 x 0..15, y -6..-2
        at z = 5: its low edge leaves the cylinder at (8, -6, 5), `out`, lone. x1 15 -> -15: the
        same edge leaves at (-8, -6, 5) under the same name, 16 mm away. Its sides differ, so it
        breaks. Printed on integration 750f2eab58 (ops#1497): the record's sides `0.6,0.8,0/0,0,1/
        1,0,0` (twins `_,1`); the vertex's now (0, 0, 1), (-0.6, 0.8, 0), (-1, 0, 0)."""
        tip = self.build(base="disc", r=(0, -6, 15, -2))
        self.external(V(8, -6, 5))
        saved = sidesAt(tip.Shape, V(8, -6, 5))
        self.edit((10, -15))
        now = sidesAt(tip.Shape, V(-8, -6, 5))
        self.assertFalse(sidesAgree(saved, now))
        self.assertBroken("1 saved, 1 now", "its sides differ")

    def testSetBackIsExactAgain(self):
        """P7: a warned move, then Y0 back to 15: no record, no warning. The same after a quiet
        move."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        self.assertWarned(20, LONG)
        self.edit((9, 15))
        self.assertClean(20, 15)
        self.edit((9, 16))
        self.assertClean(20, 16)
        self.edit((9, 15))
        self.assertClean(20, 15)

    def testSecondRecomputeAndSecondEdit(self):
        """P8: a warned move, a recompute with nothing changed, then a move of 1: still warned,
        since a small move does not answer for the one the user was warned of."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        self.assertWarned(20, LONG)
        self.s2.touch()
        self.doc.recompute()
        self.assertWarned(20, LONG, fresh=False)
        self.edit((9, LONG + 1))
        self.assertWarned(20, LONG + 1, fresh=False)

    def testManySmallMoves(self):
        """Six moves of 1, each quiet, on the one vertex its name gives."""
        self.build()
        self.external(V(20, 15, 5))
        for y in range(14, 8, -1):
            self.edit((9, y))
            self.assertClean(20, y)
            self.assertEqual(self.vertexAt(V(20, y, 5))[1], self.mapped)

    def testUndoWithTheRecomputeInside(self):
        """P9: the edit and its recompute in one transaction: undo gives the original back clean;
        redo the warned pick."""
        self.build()
        self.external(V(20, 15, 5))
        self.doc.openTransaction("edit")
        self.edit((9, LONG))
        self.doc.commitTransaction()
        self.assertWarned(20, LONG)
        self.doc.undo()
        self.doc.recompute()
        self.assertClean(20, 15)
        self.doc.redo()
        self.doc.recompute()
        self.assertWarned(20, LONG, fresh=False)

    def testUndoWithTheRecomputeOutside(self):
        """P9: the edit in a transaction, the recompute after it: undo then recompute is P7."""
        self.build()
        self.external(V(20, 15, 5))
        self.doc.openTransaction("edit")
        self.setDatum(9, LONG)
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertWarned(20, LONG)
        self.doc.undo()
        self.doc.recompute()
        self.assertClean(20, 15)

    def testUndoAQuietMove(self):
        """P9 on a quiet move: undo and redo are both clean."""
        self.build()
        self.external(V(20, 15, 5))
        self.doc.openTransaction("edit")
        self.edit((9, 16))
        self.doc.commitTransaction()
        self.assertClean(20, 16)
        self.doc.undo()
        self.doc.recompute()
        self.assertClean(20, 15)
        self.doc.redo()
        self.doc.recompute()
        self.assertClean(20, 16)

    def testSaveQuietAndReopen(self):
        """P10 on a quiet move: clean after the reopen, and the next small move is quiet too."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, 16))
        self.assertClean(20, 16)
        path = os.path.join(self.folder, "Quiet.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        self.s1, self.s2 = self.doc.getObject("S1"), self.doc.getObject("S2")
        self.doc.recompute()
        self.assertClean(20, 16)
        self.edit((9, 17))
        self.assertClean(20, 17)

    def testSaveWarnedAndReopen(self):
        """P10: a warned move saved and reopened: the same point, still warned."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        self.assertWarned(20, LONG)
        path = os.path.join(self.folder, "Warned.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        self.s2 = self.doc.getObject("S2")
        self.doc.recompute()
        self.assertWarned(20, LONG, fresh=False)

    def testDrawnTheOtherWayInPlace(self):
        """P11: S1's x datums swapped (the edge drawn the other way, in place): `out` becomes `in`
        at the same place; resolved by geometry with a warning, to the same vertex, as before."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((8, 26), (10, 15), (8, 25))
        self.assertWarned(20, 15, fresh=False, kind="tier3")
        self.assertTrue(self.vertexAt(V(20, 15, 5))[1].rstrip(";_").endswith(";in;V;0;GEN,ORD"))

    # -- the corner on a round wall (ops#1455): the disc of P6, radius 10, and Pad1 x 0..15, y -6..-2,
    # whose low edge leaves the wall at (8, -6, 5)

    def bar(self):
        self.build(base="disc", r=(0, -6, 15, -2))
        self.external(V(8, -6, 5))

    def assertCorner(self, x, y, sketch=None):
        """Kept with today's warning, by the corner."""
        self.assertWarned(x, y, sketch=sketch)
        [entry] = App.getReferenceReport(sketch or self.s2)
        self.assertIn("its corner kept", entry["evidence"])

    def assertCarriedCorner(self, x, y):
        """The same through a binder. A binder sets its shape twice in one recompute; the second solve finds
        the reference exact and drops the entry of the first, so the evidence is the record's: its kind,
        "moved", which a vertex gets from this rule alone, on a target without edges, so without sides."""
        [(target, _)] = self.s2.ExternalGeometry
        self.assertEqual((len(target.Shape.Vertexes), len(target.Shape.Edges)), (1, 0))
        self.assertWarned(x, y, fresh=False)
        [entry] = App.getReferenceReport(self.s2)
        self.assertNotEqual(entry["status"], "broken", entry)
        self.assertEqual((entry["tier"], entry["guess_kind"]), (4, KEPT), entry)

    def testSlideAlongACylinder(self):
        """P12: Pad1 y -6..-2 -> -7..-3: the crossing slides along the cylinder to (7.141, -7, 5) and
        the section arc turns: other sides, the same corner."""
        self.bar()
        self.edit((9, -7), (11, -3))
        self.assertCorner(math.sqrt(51), -7)

    def testFarSlidesAlongACylinder(self):
        """The low edge to y = -5, then in one step to y = -9.5, where it runs 18 degrees off the
        wall, and back to -6: exact again, no record."""
        self.bar()
        self.edit((9, -5))
        self.assertCorner(math.sqrt(75), -5)
        self.edit((9, -9.5))
        self.assertCorner(math.sqrt(9.75), -9.5)
        self.edit((9, -6))
        self.assertClean(8, -6)

    def testDiscGrows(self):
        """The disc's radius 10 -> 10.5: the wall itself changes."""
        self.bar()
        self.setDatum(1, 10.5, sketch=self.doc.getObject("S0"))
        self.doc.recompute()
        self.assertCorner(math.sqrt(10.5**2 - 36), -6)

    def testBarTurnedHalfRound(self):
        """Pad1's rectangle turned by 180 degrees about the disc's axis, x 0..-15 and y 6..2: the
        same crossing, at (-8, 6), not the mirror image of testMirroredThroughADiscBreaks."""
        self.bar()
        self.edit((10, -15), (9, 6), (11, 2))
        self.assertCorner(-8, 6)

    def testOtherCrossingStillBreaks(self):
        """The edge's other crossing under the same name, with the wall or the line moved in the same
        edit; and the bar's two sides exchanged, so that the edge is the upper one."""
        alone = ("1 saved, 1 now", "its sides differ")
        for edits, radius, words in (
            (((10, -15),), 10.5, alone),
            (((10, -15), (9, -9)), 10, alone),
            (((9, -2), (11, -6)), 10, ("sits where it was",)),
        ):
            with self.subTest(edits=edits, radius=radius):
                self.tearDown()
                self.setUp()
                self.bar()
                for k, value in edits:
                    self.setDatum(k, value)
                self.setDatum(1, radius, sketch=self.doc.getObject("S0"))
                self.doc.recompute()
                self.assertBroken(*words)

    def seamBar(self):
        """A bar along x through the disc's wall, its profile a slot (two lines, two arcs tangent to them):
        S2 takes the crossing (sqrt(91), -3, 4) of a seam between a flat and a rounded side."""
        self.build(base="disc", r=(0, -6, 15, -2))
        s = self.body.newObject("Sketcher::SketchObject", "Slot")
        s.AttachmentSupport = (self.body.Origin.OriginFeatures[5], [""])
        s.MapMode = "FlatFace"
        a, b, c, d = V(-3, 4, 0), V(3, 4, 0), V(3, 6, 0), V(-3, 6, 0)
        for part in (
            Part.LineSegment(a, b),
            Part.Arc(b, V(4, 5, 0), c),
            Part.LineSegment(c, d),
            Part.Arc(d, V(-4, 5, 0), a),
        ):
            s.addGeometry(part)
        pad = self.body.newObject("PartDesign::Pad", "SlotPad")
        pad.Profile = s
        pad.Length = 15
        self.doc.getObject("Pad1").Suppressed = True
        self.doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())
        self.tip, self.slot = pad, pad
        self.external(V(math.sqrt(91), -3, 4), role="out")

    def testSmoothSeamHasNoCorner(self):
        """Two of the seam crossing's edges are opposite, so its corner has no hand: the record holds none,
        and the crossing moved along the wall breaks as before, on this side or on the other one."""
        for turned in (False, True):
            with self.subTest(turned=turned):
                self.tearDown()
                self.setUp()
                self.seamBar()
                self.assertFalse(self.savedLink()["fp"].startswith("12|"), self.savedLink()["fp"])
                self.slot.Reversed = turned
                self.setDatum(1, 10.5, sketch=self.doc.getObject("S0"))
                self.doc.recompute()
                self.assertTrue(self.slot.isValid())
                self.assertTrue(self.link().startswith("?"), self.link())

    def testLineTouchesTheWallAndLeavesIt(self):
        """The low edge to y = -10, where it touches the wall: no crossing, the reference breaks."""
        self.bar()
        self.edit((9, -10))
        self.assertTrue(self.link().startswith("?"), self.link())

    def testCornerUndoAndReopen(self):
        """The kept corner: undone it is clean, redone warned; saved and opened again still warned at
        the same point, and the next move is judged from there."""
        self.bar()
        self.doc.openTransaction("slide")
        self.edit((9, -5))
        self.doc.commitTransaction()
        self.assertCorner(math.sqrt(75), -5)
        self.doc.undo()
        self.doc.recompute()
        self.assertClean(8, -6)
        self.doc.redo()
        self.doc.recompute()
        self.assertWarned(math.sqrt(75), -5, fresh=False)
        self.reopen("Corner")
        self.assertWarned(math.sqrt(75), -5, fresh=False)
        self.edit((9, -4))
        self.assertCorner(math.sqrt(84), -4)

    # -- files saved without a corner

    def reopen(self, name, change=None):
        """Saves the document, changes its Document.xml, and opens it."""
        path = os.path.join(self.folder, name + ".FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        if change:
            with zipfile.ZipFile(path) as archive:
                parts = [(i, archive.read(i)) for i in archive.infolist()]
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                for info, data in parts:
                    if info.filename == "Document.xml":
                        data = change(data.decode("utf-8")).encode("utf-8")
                    archive.writestr(info, data)
        self.doc = App.openDocument(path)
        self.s1, self.s2 = self.doc.getObject("S1"), self.doc.getObject("S2")
        self.body, self.tip = self.doc.getObject("Body"), self.doc.getObject("Pad1")

    @staticmethod
    def withoutCorners(xml):
        """The records as the build before the corner wrote them: version 8 to 11."""
        def older(match):
            fields = match.group(1).split("|")[:-1]
            version = 11
            while version > 8 and fields[-1] == "_":
                fields.pop()
                version -= 1
            return 'fp="%d|%s"' % (version, "|".join(fields[1:]))

        text, count = re.subn(r'fp="(12\|[^"]*)"', older, xml)
        assert count, "no record with a corner"
        return text

    def testOlderFilesFirstEdit(self):
        """A file whose records have no corner: opening it writes them, without marking the document
        changed, so its first edit is judged by them."""
        self.bar()
        self.assertTrue(self.savedLink()["fp"].startswith("12|"), self.savedLink()["fp"])
        self.reopen("Older", self.withoutCorners)
        self.assertEqual(self.doc.getObject("S2").State, ["Up-to-date"])
        self.assertTrue(self.savedLink()["fp"].startswith("12|"), self.savedLink()["fp"])
        self.edit((9, -5))
        self.assertCorner(math.sqrt(75), -5)

    def testOlderFileSavedBeforeItsRecompute(self):
        """The same file saved with the edit made and not recomputed: its record can't be taken from
        the model the edit left behind, so the reference breaks as it did, never on another vertex;
        with the corner in the file it is kept."""
        for change in (self.withoutCorners, None):
            with self.subTest(older=bool(change)):
                self.tearDown()
                self.setUp()
                self.bar()
                self.setDatum(9, -5)
                self.reopen("Pending", change)
                self.doc.recompute()
                if change is None:
                    self.assertWarned(math.sqrt(75), -5)
                elif self.link().startswith("?"):
                    self.assertBroken("1 saved, 1 now")
                else:
                    self.assertWarned(math.sqrt(75), -5)

    # -- through a binder of the vertex alone

    def carried(self, body=None, relative=True, chain=1):
        """S2 on a SubShapeBinder of the vertex that external() would take, in `body`."""
        vertex, self.mapped = self.vertexAt(self.at)
        body = body or self.body
        target, name = self.tip, vertex
        for _ in range(chain):
            binder = body.newObject("PartDesign::SubShapeBinder", "Binder")
            binder.Relative = relative
            binder.Support = [(target, (name,))]
            self.doc.recompute()
            target, name = binder, "Vertex1"
        self.assertEqual((len(binder.Shape.Vertexes), len(binder.Shape.Edges)), (1, 0))
        s2 = body.newObject("Sketcher::SketchObject", "S2")
        s2.AttachmentSupport = (body.Origin.OriginFeatures[3], [""])
        s2.MapMode = "FlatFace"
        s2.addExternal(binder.Name, "Vertex1")
        s2.addGeometry(Part.Point(V(1, 1, 0)))
        s2.addConstraint(C("Coincident", 0, 1, -3, 1))
        self.doc.recompute()
        self.s2, self.binder = s2, binder
        return s2

    def carriedBar(self, r=(0, -6, 15, -2), **more):
        self.build(base="disc", r=r)
        self.at = V(8, -6, 5)
        self.carried(**more)

    def testCarriedPlainCrossing(self):
        """The plate's crossing A through a binder, in the same body and in another: Y0 15 -> 16.
        And back: exact, no warning."""
        for other in (False, True):
            with self.subTest(other=other):
                self.tearDown()
                self.setUp()
                self.build()
                self.at = V(20, 15, 5)
                self.carried(self.doc.addObject("PartDesign::Body", "Body2") if other else None)
                self.assertClean(20, 15)
                self.edit((9, 16))
                self.assertCarriedCorner(20, 16)
                self.edit((9, 15))
                self.assertClean(20, 15)

    def testCarriedAlongACylinder(self):
        """The disc's crossing through a binder, a binder of a binder, and one with Relative off."""
        for more in ({}, {"chain": 2}, {"relative": False}):
            with self.subTest(**more):
                self.tearDown()
                self.setUp()
                self.carriedBar(**more)
                self.assertClean(8, -6)
                self.edit((9, -5))
                self.assertCarriedCorner(math.sqrt(75), -5)

    def testCarriedPairSlides(self):
        """Pad1 through the whole disc: the edge has two crossings, the binder carries one."""
        self.carriedBar(r=(-15, -6, 15, -2))
        self.edit((9, -5))
        self.assertCarriedCorner(math.sqrt(75), -5)

    def testCarriedIntoATurnedBody(self):
        """The binder in a second body, moved and turned by 90 degrees about z: the point there."""
        for relative in (True, False):
            with self.subTest(relative=relative):
                self.tearDown()
                self.setUp()
                self.build(base="disc", r=(0, -6, 15, -2))
                self.at = V(8, -6, 5)
                other = self.doc.addObject("PartDesign::Body", "Body2")
                other.Placement = App.Placement(V(30, 40, 0), App.Rotation(V(0, 0, 1), 90))
                self.carried(other, relative=relative)
                was = other.Placement.inverse().multVec(V(8, -6, 0))
                self.assertClean(was.x, was.y)
                self.edit((9, -5))
                now = other.Placement.inverse().multVec(V(math.sqrt(75), -5, 0))
                self.assertCarriedCorner(now.x, now.y)

    def testCarriedOtherCrossingStillBreaks(self):
        """testMirroredThroughADiscBreaks through a binder: no reference to (-8, -6) without a word."""
        self.carriedBar()
        self.edit((10, -15))
        lost = [s for _, subs in self.binder.Support for s in subs if s.startswith("?")]
        self.assertTrue(lost or self.link().startswith("?"), (self.binder.Support, self.link()))

    def testCarriedCornersOfTheTwoCrossings(self):
        """The records on a binder of (8, -6, 5) and, the bar drawn to the other side, of (-8, -6, 5): the
        same name and edges, the other hand. The sign alone tells the two apart."""
        found = []
        self.build(base="disc", r=(0, -6, 15, -2))
        for x1 in (15, -15):  # in one document: a name holds its features' ids
            self.edit((10, x1))
            self.at = V(math.copysign(8, x1), -6, 5)
            self.carried()
            fields = self.savedLink()["fp"].split("|")
            self.assertEqual(fields[0], "12", fields)
            found.append((self.mapped, *fields[-1].rsplit(",", 1)))
        (name, edges, hand), (otherName, otherEdges, otherHand) = found
        self.assertEqual((name, edges), (otherName, otherEdges))
        self.assertEqual({hand, otherHand}, {"+", "-"})

    def testCarriedPairDrawnTheOtherWay(self):
        """ops#1510's edit through a binder: the rectangle drawn the other way and moved, so that each
        role sits on the other crossing. The binder follows there quietly (ops#1510's own defect); the
        sketch on it still breaks."""
        self.carriedBar(r=(-15, -6, 15, -2))
        self.edit((8, 20), (10, -15), (8, 15), (9, -5))
        self.assertBroken("1 saved, 1 now")

    def testSupportRecomputedAlone(self):
        """The support made again by itself, the binder not: the record keeps the corner it was saved
        with, and the recompute that follows keeps the reference."""
        self.carriedBar()
        self.setDatum(9, -5)
        self.s1.recompute()
        self.tip.recompute()
        self.assertAt(8, -6)
        self.assertTrue(self.savedLink()["fp"].startswith("12|"), self.savedLink()["fp"])
        self.doc.recompute()
        self.assertCarriedCorner(math.sqrt(75), -5)

    def testFrozenBinderStaysClean(self):
        """A frozen binder holds the old vertex: nothing moved, nothing to say."""
        self.carriedBar()
        self.binder.BindMode = "Frozen"
        self.edit((9, -5))
        self.assertClean(8, -6)

    def testCarriedSavedAndOpened(self):
        """A binder's file without corners in its records: its first edit after opening."""
        self.carriedBar()
        self.assertTrue(self.savedLink()["fp"].startswith("12|"), self.savedLink()["fp"])
        self.reopen("OlderCarried", self.withoutCorners)
        self.edit((9, -5))
        self.assertCarriedCorner(math.sqrt(75), -5)

    def testCrossingGoneAfterAWarnedMove(self):
        """P13: P1, then Pad1's x1 25 -> 19 (Pad1 inside the plate's x: no edge through the face
        x = 20, the name gone), then back to 25: broken while gone, and clean at (20, 16) when back,
        where it was last held."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, 16))
        self.assertClean(20, 16)
        self.edit((10, 19))
        self.assertTrue(self.link().startswith("?"), self.link())
        self.edit((10, 25))
        self.assertClean(20, 16)

    def testCrossingBackElsewhereIsWarned(self):
        """P13, but the crossing comes back 1 away from where it was lost: a reference that was
        broken is not healed without a word."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((10, 19))
        self.assertTrue(self.link().startswith("?"), self.link())
        self.edit((9, 16), (10, 25))
        self.assertAt(20, 16)
        self.assertIn("Warning", self.s2.State)

    def testAcceptedWarningIsQuiet(self):
        """P14: a warned move, then the warning accepted: no entry; a further move of 1 is quiet,
        a long one warns again."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        self.assertWarned(20, LONG)
        App.acceptReference(self.s2, "ExternalGeometry", 0)
        self.assertEqual(App.getReferenceReport(self.s2), [])
        self.assertNotIn("guess", self.savedLink())
        self.edit((9, LONG + 1))
        self.assertClean(20, LONG + 1)
        self.edit((9, 16))
        self.assertWarned(20, 16)

    def testSameFaceLeftAgainFurtherOn(self):
        """P15, the accepted residual: a torus about Z (R 20, r 5); Pad1 x 0..4, y -20..-10 at
        z = 2, length 2: its edge x = 0, z = 2 crosses the tube's face at (0, -15.417, 2), `in`
        (the edge runs from y1 to y0), lone. y -> 20..30: the same edge leaves the same face at (0, 24.583, 2), 40 mm
        away, with the same sides. It is "this edge leaves this face": bound, with a warning,
        never quiet."""
        self.build(base="torus", r=(0, -20, 4, -10), z1=2, l1=2)
        y = -(20 - 21**0.5)
        self.external(V(0, y, 2), role="in")
        self.edit((11, 30), (9, 20))
        self.assertWarned(0, 20 + 21**0.5)

    def testWarnedRecordOfAnInPlaceRedraw(self):
        """P16: P11's record (its original `out`, the reference holding `in`), then Y0 15 -> 16:
        warned at (20, 16), the record's original still the `out` name."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((8, 26), (10, 15), (8, 25))
        self.edit((9, 16))
        self.assertAt(20, 16)
        self.assertIn("Warning", self.s2.State)
        self.assertFalse(self.link().startswith("?"))
        [entry] = App.getReferenceReport(self.s2)
        self.assertTrue(entry["original"]["name"].rstrip(";_").endswith(";out;V;0;GEN,ORD"), entry)

    def bars(self, a=(4, 14), b=(24, 34)):
        """Two bars 10 x 10 x 30 through a plate 40 x 40 x 10, A at x 4..14, B at x 24..34, y 15..25;
        N on A's crossing (4, 15, 10)."""
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        xy = body.Origin.OriginFeatures[3]
        plate = body.newObject("Sketcher::SketchObject", "Plate")
        plate.AttachmentSupport = (xy, [""])
        plate.MapMode = "FlatFace"
        rect(plate, 0, 0, 40, 40)
        pad = body.newObject("PartDesign::Pad", "PadPlate")
        pad.Profile = plate
        pad.Length = 10
        bar = body.newObject("Sketcher::SketchObject", "Bar")
        bar.AttachmentSupport = (xy, [""])
        bar.MapMode = "FlatFace"
        rect(bar, a[0], 15, a[1], 25)
        g = bar.GeometryCount
        p = [V(b[0], 15, 0), V(b[1], 15, 0), V(b[1], 25, 0), V(b[0], 25, 0)]
        for i in range(4):
            bar.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
        bar.addConstraint([C("Coincident", g + i, 2, g + (i + 1) % 4, 1) for i in range(4)])
        padBar = body.newObject("PartDesign::Pad", "PadBar")
        padBar.Profile = bar
        padBar.Length = 30
        doc.recompute()
        self.body, self.s1, self.tip = body, bar, padBar
        vertex, mapped = self.vertexAt(V(4, 15, 10))
        n = body.newObject("Sketcher::SketchObject", "N")
        n.AttachmentSupport = (xy, [""])
        n.MapMode = "FlatFace"
        n.AttachmentOffset = App.Placement(V(0, 0, 10), App.Rotation())
        n.addExternal(padBar.Name, vertex)
        n.addGeometry(Part.Point(V(3, 14, 0)))
        n.addConstraint(C("Coincident", 0, 1, -3, 1))
        doc.recompute()
        self.assertClean(4, 15, sketch=n)
        return bar, n

    def testGoneTwinsIdsGivenToAnotherBar(self):
        """ops#1455 section 11, `twin`, the known residual: bar A deleted and bar B's lines given A's
        geometry ids. B's corner (24, 15, 10) now holds A's crossing's name, 20 mm away, with the
        same sides: the name and the sides cannot tell it from the gone one. Bound with a warning
        (tier 4), never quiet: the move is longer than the bar's own edges (10)."""
        bar, n = self.bars()
        ids = [bar.getGeometryId(i) for i in range(4)]
        bar.delGeometries([0, 1, 2, 3])
        bar.setGeometryIds([(i, ids[i]) for i in range(4)])
        self.doc.recompute()
        self.assertWarned(24, 15, sketch=n)

    def giveIds(self, bar):
        """Bar A deleted, and bar B's lines given its geometry ids, as only a script can."""
        ids = [bar.getGeometryId(i) for i in range(4)]
        bar.delGeometries([0, 1, 2, 3])
        bar.setGeometryIds([(i, ids[i]) for i in range(4)])
        self.doc.recompute()

    def testGoneTwinsIdsGivenToTheNextBar(self):
        """The same with the bars 0.5 apart: 10.5 away, still longer than the bar is wide."""
        bar, n = self.bars(b=(14.5, 24.5))
        self.giveIds(bar)
        self.assertWarned(14.5, 15, sketch=n)

    def testNarrowBarsIdsGivenToAWideOne(self):
        """The known residual of the quiet rule: a bar 1 wide deleted and one 10 wide, 2 away, given its
        ids. The result is the narrow bar moved by 2 and widened, which is quiet: nothing in it
        tells the two apart. Only a script gives ids away."""
        bar, n = self.bars(a=(4, 5), b=(6, 16))
        self.giveIds(bar)
        self.assertClean(6, 15, sketch=n)

    def testMoveAsLongAsTheShortestEdge(self):
        """Y0 15 -> 10: 5, the shortest edge's length, is not shorter: warned."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, 10))
        self.assertWarned(20, 10)

    def testPatternCountChangedInAFixedLength(self):
        """Occurrences 2 -> 3 and the length 12 -> 23 in one edit: the second occurrence's crossing goes
        from (20, 3, 5) to (20, 3.5, 5), the old place empty. The reference follows the occurrence."""
        tip = self.build(pattern=2)
        self.external(V(20, 3, 5))
        tip.Occurrences, tip.Length = 3, 23
        self.doc.recompute()
        self.assertWarned(20, 3.5)
        self.assertEqual(self.vertexAt(V(20, 3.5, 5))[1], self.mapped)

    def testMultiTransformStepDeleted(self):
        """A chevron (tip at x = 0, arms at 45 degrees) through a plate 10 high that ends at x = 13,
        copied by a MultiTransform's steps A (X, 2 at 2) and B (X, 2 at 12). S2 is on the tip of A's
        copy, (2, 0, 10), the only copy with its tip on the plate. A is deleted: B's copy, its tip
        at 12, takes A's number and with it the crossing's name. The move, 10, is shorter than the
        edges there (20 and 28.3): the wrong copy, never without a warning."""
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        pads = []
        chevron = [(0, 0), (-20, 20), (-23, 20), (-3, 0), (-23, -20), (-20, -20)]
        for name, points, length in (
            ("Plate", [(-40, -30), (13, -30), (13, 30), (-40, 30)], 10),
            ("Chevron", chevron, 30),
        ):
            sketch = body.newObject("Sketcher::SketchObject", name)
            sketch.AttachmentSupport = (body.Origin.OriginFeatures[3], [""])
            sketch.MapMode = "FlatFace"
            for p, q in zip(points, points[1:] + points[:1]):
                sketch.addGeometry(Part.LineSegment(V(*p, 0), V(*q, 0)))
            pad = body.newObject("PartDesign::Pad", "Pad" + name)
            pad.Profile = sketch
            pad.Length = length
            pads.append(pad)
        doc.recompute()
        multi = body.newObject("PartDesign::MultiTransform", "Multi")
        steps = []
        for name, length in (("StepA", 2), ("StepB", 12)):
            step = doc.addObject("PartDesign::LinearPattern", name)
            step.Direction = (body.Origin.OriginFeatures[0], [""])
            step.Length, step.Occurrences = length, 2
            body.addObject(step)
            steps.append(step)
        multi.Originals = [pads[1]]
        multi.Transformations = steps
        body.Tip = multi
        doc.recompute()
        self.assertTrue(multi.isValid(), multi.getStatusString())
        self.body, self.tip = body, multi
        self.external(V(2, 0, 10))
        multi.Transformations = steps[1:]
        doc.removeObject("StepA")
        doc.recompute()
        self.assertEqual(self.vertexAt(V(12, 0, 10))[1], self.mapped)
        self.assertWarned(12, 0)

    def testDraftPointArrayFirstPointDeleted(self):
        """The same chevron and plate as Part features, copied by a Draft point array without links at
        x = 2 and x = 100: the first copy carries no mark in its name. One sketch edit deletes the
        first point and moves the other to 12: the second copy takes the first one's names. The
        wrong copy, never without a warning."""
        import Draft

        doc = self.doc
        chevron = [(0, 0), (-20, 20), (-23, 20), (-3, 0), (-23, -20), (-20, -20)]
        solids = []
        for name, points, length in (
            ("Plate", [(-40, -30), (13, -30), (13, 30), (-40, 30)], 10),
            ("Chevron", chevron, 30),
        ):
            sketch = doc.addObject("Sketcher::SketchObject", name)
            for p, q in zip(points, points[1:] + points[:1]):
                sketch.addGeometry(Part.LineSegment(V(*p, 0), V(*q, 0)))
            solid = doc.addObject("Part::Extrusion", "Solid" + name)
            solid.Base, solid.DirMode, solid.Dir = sketch, "Custom", V(0, 0, 1)
            solid.LengthFwd, solid.Solid = length, True
            solids.append(solid)
        points = doc.addObject("Sketcher::SketchObject", "Points")
        for x in (2, 100):
            points.addGeometry(Part.Point(V(x, 0, 0)))
        doc.recompute()
        array = Draft.make_point_array(solids[1], points, use_link=False)
        doc.recompute()
        fuse = doc.addObject("Part::Fuse", "Fusion")
        fuse.Base, fuse.Tool = solids[0], array
        doc.recompute()
        self.assertTrue(fuse.isValid(), fuse.getStatusString())
        self.tip = fuse
        name, mapped = self.vertexAt(V(2, 0, 10))
        reader = doc.addObject("Sketcher::SketchObject", "Reader")
        reader.addExternal(fuse.Name, name)
        reader.addGeometry(Part.Point(V(1, -1, 0)))
        reader.addConstraint(C("Coincident", 0, 1, -3, 1))
        doc.recompute()
        self.s2 = reader
        self.assertClean(2, 0)
        points.delGeometry(0)
        points.Geometry = [Part.Point(V(12, 0, 0))]
        doc.recompute()
        self.assertEqual(self.vertexAt(V(12, 0, 10))[1], mapped)
        self.assertWarned(12, 0, fresh=False)  # reported as the saved guess

    def testUnmarkedSecondInstance(self):
        """A chevron Body (tip at x = 2), a second instance of it 10 further on that a feature makes
        without a mark in the names, and a plate with a hole round the second tip, in a MultiFuse. S2
        is on the only tip crossing, (2, 0, 10). The hole moves to the first tip: that crossing goes,
        the second's comes and has its name. The wrong instance, never without a warning."""

        def clone(doc, bar):
            body = doc.addObject("PartDesign::Body", "CloneBody")
            base = doc.addObject("PartDesign::FeatureBase", "Clone")
            body.Group = [base]
            body.Tip = base
            base.BaseFeature = bar
            return body

        def binder(doc, bar):
            obj = doc.addObject("PartDesign::SubShapeBinder", "Binder")
            obj.Support = [(bar, "")]
            return obj

        def group(doc, bar):
            obj = doc.addObject("App::LinkGroup", "Group")
            obj.setLink([bar])
            return obj

        def fuse(doc, bar):
            box = doc.addObject("Part::Box", "Box")
            box.Placement.Base = V(100, 0, 0)
            obj = doc.addObject("Part::Fuse", "Moved")
            obj.Base, obj.Tool = bar, box
            return obj

        chevron = [(2, 0), (-18, 20), (-21, 20), (-1, 0), (-21, -20), (-18, -20)]
        plate = [(-40, -30), (40, -30), (40, 30), (-40, 30)]
        for second in (clone, binder, group, fuse):
            with self.subTest(second.__name__):
                doc = App.newDocument("Second" + second.__name__)
                try:
                    solids = []
                    for name, points, length in (("Plate", plate, 10), ("Bar", chevron, 30)):
                        body = doc.addObject("PartDesign::Body", "Body" + name)
                        sketch = body.newObject("Sketcher::SketchObject", name)
                        for p, q in zip(points, points[1:] + points[:1]):
                            sketch.addGeometry(Part.LineSegment(V(*p, 0), V(*q, 0)))
                        if name == "Plate":
                            sketch.addGeometry(Part.Circle(V(12, 0, 0), V(0, 0, 1), 1.5))
                        pad = body.newObject("PartDesign::Pad", "Pad" + name)
                        pad.Profile = sketch
                        pad.Length = length
                        solids.append(body)
                    doc.recompute()
                    other = second(doc, solids[1])
                    doc.recompute()
                    other.Placement = App.Placement(V(10, 0, 0), App.Rotation())
                    multi = doc.addObject("Part::MultiFuse", "Fusion")
                    multi.Shapes = solids + [other]
                    doc.recompute()
                    self.assertTrue(multi.isValid(), multi.getStatusString())
                    self.tip = multi
                    vertex, mapped = self.vertexAt(V(2, 0, 10))
                    reader = doc.addObject("Sketcher::SketchObject", "Reader")
                    reader.addExternal(multi.Name, vertex)
                    reader.addGeometry(Part.Point(V(1, -1, 0)))
                    reader.addConstraint(C("Coincident", 0, 1, -3, 1))
                    doc.recompute()
                    self.assertClean(2, 0, sketch=reader)
                    doc.Plate.moveGeometry(4, 3, V(2, 0, 0), False)
                    doc.recompute()
                    self.assertEqual(self.vertexAt(V(12, 0, 10))[1], mapped)
                    self.assertWarned(12, 0, fresh=False, sketch=reader)
                finally:
                    App.closeDocument(doc.Name)

    def testCrossingGoneAfterALongMove(self):
        """P13 after a warned move: gone, then back: still warned."""
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        self.assertWarned(20, LONG)
        self.edit((10, 19))
        self.assertTrue(self.link().startswith("?"), self.link())
        self.edit((10, 25))
        self.assertWarned(20, LONG, fresh=False)

    def testGoneTwinBreaksOrIsGuessed(self):
        """ops#1455 section 11, `twindel`: bar A deleted, B keeps its own ids: the name is gone, so
        the block is never reached; never bound quietly to B's corner."""
        bar, n = self.bars()
        bar.delGeometries([0, 1, 2, 3])
        self.doc.recompute()
        self.assertTrue(self.link(n).startswith("?") or "Warning" in n.State, n.State)

    def testEdgeDrawnTheOtherWayAndMoved(self):
        """ops#1455 section 11, `rev1`: the bar's bottom edge drawn the other way (its ids kept) and
        X0 12 -> 13: the vertical edge's name changes, the saved name is gone; as before, a guess
        by geometry (`nearest`) to the right corner."""
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        xy = body.Origin.OriginFeatures[3]
        plate = body.newObject("Sketcher::SketchObject", "Plate")
        plate.AttachmentSupport = (xy, [""])
        plate.MapMode = "FlatFace"
        rect(plate, 0, 0, 40, 40)
        pad = body.newObject("PartDesign::Pad", "PadPlate")
        pad.Profile = plate
        pad.Length = 10
        bar = body.newObject("Sketcher::SketchObject", "Bar")
        bar.AttachmentSupport = (xy, [""])
        bar.MapMode = "FlatFace"
        rect(bar, 12, 15, 22, 25)
        padBar = body.newObject("PartDesign::Pad", "PadBar")
        padBar.Profile = bar
        padBar.Length = 30
        doc.recompute()
        self.body, self.s1, self.tip = body, bar, padBar
        vertex, mapped = self.vertexAt(V(12, 15, 10))
        n = body.newObject("Sketcher::SketchObject", "N")
        n.AttachmentSupport = (xy, [""])
        n.MapMode = "FlatFace"
        n.AttachmentOffset = App.Placement(V(0, 0, 10), App.Rotation())
        n.addExternal(padBar.Name, vertex)
        n.addGeometry(Part.Point(V(11, 14, 0)))
        n.addConstraint(C("Coincident", 0, 1, -3, 1))
        doc.recompute()
        ids = [bar.getGeometryId(i) for i in range(4)]
        bar.deleteAllGeometry()
        p = [V(13, 15, 0), V(23, 15, 0), V(23, 25, 0), V(13, 25, 0)]
        bar.addGeometry(Part.LineSegment(p[1], p[0]))
        for i in range(1, 4):
            bar.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
        bar.addConstraint(
            [C("Coincident", 0, 1, 1, 1), C("Coincident", 1, 2, 2, 1), C("Coincident", 2, 2, 3, 1),
             C("Coincident", 3, 2, 0, 2)]
        )
        bar.setGeometryIds([(i, ids[i]) for i in range(4)])
        doc.recompute()
        self.assertIsNone(padBar.Shape.ElementMap.get(mapped))
        self.assertWarned(13, 15, fresh=False, sketch=n, kind="nearest")

    # -- rejected (ops#1503): the crossing at (20, 15, 5), kept by its name at Y0 = LONG with a warning, then marked broken --

    def rejected(self):
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        self.assertIn("Warning", self.s2.State)
        held = self.link()
        App.markReferenceBroken(self.s2, "ExternalGeometry", 0)
        self.missing = self.link()
        self.assertNotEqual(self.missing, held)
        return held

    def assertStaysRejected(self, sketch=None):
        sketch = sketch or self.s2
        self.assertEqual(self.link(sketch), self.missing)
        [entry] = App.getReferenceReport(sketch)
        self.assertEqual((entry["status"], entry["guess_kind"]), ("broken", "rejected"))

    def testRejectedMovedCrossingStaysRejected(self):
        """The element rejected holds the original's own name: the name coming back is no reason
        to take it again, at a recompute or at any later edit."""
        self.rejected()
        self.doc.recompute()
        self.assertStaysRejected()
        for y in (17, 18):
            self.edit((9, y))
            self.assertStaysRejected()

    def testRejectedMovedCrossingStaysRejectedAfterReopening(self):
        self.rejected()
        self.doc.recompute()
        path = os.path.join(self.folder, "rejected.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        s2 = self.doc.getObject("S2")
        self.assertStaysRejected(s2)  # before any recompute
        s2.touch()
        s2.recompute()  # the sketch alone
        self.assertStaysRejected(s2)
        self.doc.recompute(None, True)
        self.assertStaysRejected(s2)

    def testRejectedCrossingBackAtItsPlaceHeals(self):
        """At Y0 = 15 the name gives the original as saved: taken plainly, without a warning."""
        self.rejected()
        self.edit((9, 17))
        self.edit((9, 15))
        self.assertClean(20, 15)

    def testRejectedCrossingPickedAgainByHand(self):
        held = self.rejected()
        self.doc.recompute()
        App.repairReference(self.s2, "ExternalGeometry", 0, held)
        self.doc.recompute()
        self.assertClean(20, LONG)

    def testRejectedCrossingPickedAgainThroughItsProperty(self):
        """The pick is newer than the rejection: it stays, also at the next edits and after reopening."""
        self.build()
        vertex, _ = self.vertexAt(V(20, 15, 5))
        cs = self.body.newObject("PartDesign::CoordinateSystem", "Frame")
        cs.AttachmentSupport = [(self.tip, vertex)]
        cs.MapMode = "Translate"
        self.doc.recompute()
        self.edit((9, LONG))
        self.assertIn("Warning", cs.State)
        App.markReferenceBroken(cs, "AttachmentSupport", 0)
        self.edit((9, 17))
        self.assertTrue(cs.AttachmentSupport[0][1][0].startswith("?"), cs.AttachmentSupport)
        vertex, _ = self.vertexAt(V(20, 17, 5))
        cs.AttachmentSupport = [(self.tip, vertex)]
        self.doc.recompute()
        for y in (17, 18, 19):
            self.edit((9, y))
            self.assertFalse(cs.AttachmentSupport[0][1][0].startswith("?"), cs.AttachmentSupport)
            self.assertLess((cs.Placement.Base - V(20, y, 5)).Length, 1e-6)
        for x in (19, 25):  # gone, and back
            self.edit((10, x))
        self.assertFalse(cs.AttachmentSupport[0][1][0].startswith("?"), cs.AttachmentSupport)
        self.assertLess((cs.Placement.Base - V(20, 19, 5)).Length, 1e-6)
        path = os.path.join(self.folder, "picked.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        cs = self.doc.getObject("Frame")
        self.doc.recompute(None, True)
        self.assertFalse(cs.AttachmentSupport[0][1][0].startswith("?"), cs.AttachmentSupport)

    def testRejectedCrossingHealsUnderASuppressedFeature(self):
        """A feature suppressed since before the pick says nothing about the original."""
        self.build(chamfer=1)
        self.doc.Chamfer.Suppressed = True
        self.doc.recompute()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        App.markReferenceBroken(self.s2, "ExternalGeometry", 0)
        self.missing = self.link()
        self.edit((9, 17))
        self.assertStaysRejected()
        self.edit((9, 15))
        self.assertClean(20, 15)

    def testRejectedCrossingCopied(self):
        """The copy keeps the rejection, under its own names, and heals as the source does."""
        self.rejected()
        self.doc.recompute()
        other = App.newDocument("LoneCrossingCopy")
        try:
            other.ReferenceSolver = True
            other.copyObject(self.body, True)
            other.recompute()
            self.s1, sketch = other.getObject("S1"), other.getObject("S2")
            for y, clean in ((LONG, False), (17, False), (15, True)):
                self.setDatum(9, y)
                other.recompute()
                if clean:
                    self.assertFalse(self.link(sketch).startswith("?"), self.link(sketch))
                    self.assertNotIn("Warning", sketch.State)
                else:
                    self.assertTrue(self.link(sketch).startswith("?"), self.link(sketch))
        finally:
            App.closeDocument(other.Name)

    def testRejectUndone(self):
        self.build()
        self.external(V(20, 15, 5))
        self.edit((9, LONG))
        held = self.link()
        self.doc.UndoMode = 1
        self.doc.openTransaction("reject")
        App.markReferenceBroken(self.s2, "ExternalGeometry", 0)
        self.doc.commitTransaction()
        self.doc.recompute()
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(self.link(), held)
        self.edit((9, 17))
        self.assertWarned(20, 17)

    def testRejectedCrossingOnAMovedTarget(self):
        """The pad's own placement changes before its shape does: rejected in both updates."""
        self.rejected()
        self.doc.recompute()
        self.doc.S0.AttachmentOffset = App.Placement(V(0, 1, 0), App.Rotation())
        self.doc.recompute()
        self.assertTrue(self.link().startswith("?"), self.link())
        self.edit((9, 17))
        self.assertStaysRejected()
