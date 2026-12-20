# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH ops#1455 1b revision 3: the side of a signed constraint on an external, after its
# source or the sketch moved. A source that kept its shape and only moved decides the side from
# the move (kept for a motion, inverted for a turn-over); a re-made source keeps today's rule.
# Designed geometry: a circle at signed Distance 5 from an external line, on the perpendicular
# through the line's middle (DoF 0); the expected centre is the move's image of the old one.

import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
Z = V(0, 0, 1)


def flat(v):
    return V(v.x, v.y, 0)


class TestSketchExternalFrames(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchExternalFrames")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _source(self, name, a, b):
        f = self.doc.addObject("Part::Feature", name)
        f.Shape = Part.LineSegment(a, b).toShape()
        return f

    def _circle(self, sk, geoId):
        """The circle at signed Distance 5 from the external geoId, DoF 0"""
        line = sk.ExternalGeo[-geoId - 1]
        d = line.EndPoint - line.StartPoint
        d.normalize()
        n = V(-d.y, d.x, 0)
        foot = (line.StartPoint + line.EndPoint) * 0.5
        i = sk.addGeometry(Part.Circle(foot + n * 5, Z, 2), False)
        j = sk.addGeometry(Part.LineSegment(foot, foot + n * 5), True)
        sk.addConstraint(
            [
                C("Radius", i, 2.0),
                C("Distance", i, 3, geoId, 5.0),
                C("Coincident", j, 2, i, 3),
                C("Symmetric", geoId, 1, geoId, 2, j, 1),
                C("Perpendicular", j, geoId),
            ]
        )
        return i

    def _model(self, a, b):
        f = self._source("L1", a, b)
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(f.Name, "Edge1")
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        return f, sk, i

    def _assertAt(self, sk, i, want, label):
        self.assertEqual(sk.solve(), 0, label)
        got = sk.Geometry[i].Center
        self.assertLess((got - want).Length, 1e-6, f"{label}: centre {got}, want {want}")

    def testSourceTurnedOverAboutX(self):
        """A source turned over in 3D: its projection is mirrored, and so is the circle (D4a-c)"""
        flip = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        for label, a, b in (
            ("on its carrier", V(0, 0, 0), V(10, 0, 0)),
            ("steep", V(3, 1, 0), V(4, 11, 0)),
            ("shallow", V(1, 3, 0), V(11, 4, 0)),
        ):
            with self.subTest(line=label):
                f, sk, i = self._model(a, b)
                c0 = V(sk.Geometry[i].Center)
                f.Placement = flip
                self.doc.recompute()
                self._assertAt(sk, i, flat(flip.multVec(c0)), label)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(f.Name)

    def testSourceTurnedInPlane(self):
        """Wide turns of the source by its Placement: the circle follows the turn"""
        for a, b in ((V(0, 0, 0), V(10, 0, 0)), (V(2, 1, 0), V(12, 3, 0))):
            for deg in (95, 120, 180, -90, -135):
                with self.subTest(line=(a, b), deg=deg):
                    f, sk, i = self._model(a, b)
                    c0 = V(sk.Geometry[i].Center)
                    at = App.Placement(V(1, 2, 0), App.Rotation(Z, deg), V(5, 0, 0))
                    f.Placement = at
                    self.doc.recompute()
                    self._assertAt(sk, i, flat(at.multVec(c0)), f"{deg}")
                    self.doc.removeObject(sk.Name)
                    self.doc.removeObject(f.Name)

    def testSketchTurnedOver(self):
        """MapReversed or AttachmentOffset turn the sketch over before the recompute: the circles
        keep their place on the model (s6 R; today's turn-over test does not see these)"""
        for how in ("MapReversed", "AttachmentOffset"):
            with self.subTest(how=how):
                doc = self.doc
                box = doc.addObject("Part::Box", "Box")
                box.Length, box.Width, box.Height = 20, 20, 5
                doc.recompute()
                sk = doc.addObject("Sketcher::SketchObject", "Sketch")
                sk.AttachmentSupport = [(box, "Face6")]
                sk.MapMode = "FlatFace"
                doc.recompute()
                sources = [
                    self._source("S", V(1, 3, 5), V(11, 4, 5)),
                    self._source("T", V(3, 1, 5), V(4, 11, 5)),
                ]
                doc.recompute()
                for f in sources:
                    sk.addExternal(f.Name, "Edge1")
                doc.recompute()
                circles = [self._circle(sk, -3 - k) for k in (0, 1)]
                doc.recompute()
                self.assertEqual(sk.solve(), 0)
                before = [sk.Placement.multVec(sk.Geometry[i].Center) for i in circles]
                if how == "MapReversed":
                    sk.MapReversed = True
                else:
                    sk.AttachmentOffset = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
                doc.recompute()
                self.assertEqual(sk.solve(), 0)
                for i, want in zip(circles, before):
                    got = sk.Placement.multVec(sk.Geometry[i].Center)
                    self.assertLess((got - want).Length, 1e-6, f"{how}: {got}, want {want}")
                for name in (sk.Name, box.Name) + tuple(f.Name for f in sources):
                    doc.removeObject(name)

    def testReversalWithMoveByPlacement(self):
        """The source re-made reversed and moved by its Placement in one recompute (s7 T): a
        re-made source keeps today's rule, which places these right"""
        for at in (
            App.Placement(V(0, 2, 0), App.Rotation()),
            App.Placement(V(0, 0.01, 0), App.Rotation()),
            App.Placement(V(0, 0, 0), App.Rotation(Z, 10), V(5, 0, 0)),
        ):
            with self.subTest(at=at):
                f, sk, i = self._model(V(0, 0, 0), V(10, 0, 0))
                c0 = V(sk.Geometry[i].Center)
                f.Shape = Part.LineSegment(V(10, 0, 0), V(0, 0, 0)).toShape()
                f.Placement = at
                self.doc.recompute()
                self._assertAt(sk, i, flat(at.multVec(c0)), str(at))
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(f.Name)

    def testUndoRedoAfterTurnOverWithLineOnItsAxis(self):
        """Undo and redo of a MapReversed flip, the external on the flip's axis (its projection
        comes back bit-identical): the sides are not inverted again (skeptic case C)"""
        doc = self.doc
        doc.UndoMode = 1
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 20, 20, 5
        doc.recompute()
        sk = doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.AttachmentSupport = [(box, "Face6")]
        sk.MapMode = "FlatFace"
        doc.recompute()
        pa = sk.Placement
        sk.MapReversed = True
        pb = sk.Placement
        sk.MapReversed = False
        doc.recompute()
        move = pb.inverse().multiply(pa)
        axis = move.Rotation.Axis
        f = self._source(
            "L1", pa.multVec(move.Base * 0.5), pa.multVec(move.Base * 0.5 + axis * 10)
        )
        doc.recompute()
        sk.addExternal(f.Name, "Edge1")
        doc.recompute()
        i = self._circle(sk, -3)
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        place = lambda: sk.Placement.multVec(sk.Geometry[i].Center)
        before = place()
        doc.openTransaction("flip")
        sk.MapReversed = True
        doc.recompute()
        doc.commitTransaction()
        self.assertLess((place() - before).Length, 1e-6, "flipped")
        doc.undo()
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertLess((place() - before).Length, 1e-6, "undone")
        doc.redo()
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertLess((place() - before).Length, 1e-6, "redone")

    def testPartDesignPlacementWithoutMotion(self):
        """A PartDesign feature's Placement follows the first sketch while its edges stay put:
        the circles stay (skeptic case A; the feature is re-made, so today's rule)"""
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        xy = [o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane"][0]

        def rect(s, x0, y0, x1, y1):
            pts = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
            for k in range(4):
                s.addGeometry(Part.LineSegment(pts[k], pts[(k + 1) % 4]))

        s1 = body.newObject("Sketcher::SketchObject", "S1")
        rect(s1, -10, -10, 10, 10)
        p1 = body.newObject("PartDesign::Pad", "Pad1")
        p1.Profile = s1
        p1.Length = 10
        p1.SideType = "Symmetric"
        doc.recompute()
        s2 = body.newObject("Sketcher::SketchObject", "S2")
        s2.AttachmentSupport = [(xy, "")]
        s2.MapMode = "FlatFace"
        rect(s2, 5, 0, 30, 5)
        p2 = body.newObject("PartDesign::Pad", "Pad2")
        p2.Profile = s2
        p2.Length = 20
        p2.SideType = "Symmetric"
        doc.recompute()
        s3 = body.newObject("Sketcher::SketchObject", "S3")
        s3.AttachmentSupport = [(xy, "")]
        s3.MapMode = "FlatFace"
        doc.recompute()
        names = []
        for y in (0, 5):
            for k, e in enumerate(p2.Shape.Edges):
                ends = {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
                if ends == {(5.0, float(y), 10.0), (30.0, float(y), 10.0)}:
                    names.append(f"Edge{k + 1}")
        self.assertEqual(len(names), 2)
        for n in names:
            s3.addExternal(p2.Name, n)
        doc.recompute()
        circles = [self._circle(s3, -3 - k) for k in (0, 1)]
        doc.recompute()
        self.assertEqual(s3.solve(), 0)
        before = [V(s3.Geometry[i].Center) for i in circles]
        s1.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        doc.recompute()
        self.assertEqual(s3.solve(), 0)
        for i, want in zip(circles, before):
            self.assertLess((s3.Geometry[i].Center - want).Length, 1e-6)


if __name__ == "__main__":
    unittest.main()
