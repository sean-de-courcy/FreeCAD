# SPDX-License-Identifier: LGPL-2.1-or-later

"""A cut curve on an extruded ellipse stays one edge (FreeCAD-CH ops#1223 E2,
`notes\\ellipse-seam-e2-1223.md`).

OCCT splits the intersection of a plane square to the extrusion with a wall that is the extrusion of
an ellipse arc into two B-spline edges when the wall's range is centred on the ellipse's parameter
origin: the two meet smoothly at a vertex of their own, and a later pad of the floor face makes one
wall per piece. The boolean now joins the two into one edge on the wall's iso curve (the ellipse moved
along the direction) before its result is named.

Designed model: the arc (1.5 pi, 2.5 pi) of the ellipse of radii 2 (along x) and 1 about the origin,
closed by its chord x = 0, extruded 5 along z; the notch is the box x >= 1, z from 1.5 to 3.5. All
lengths times the scale s. The prism has 4 faces, 6 edges, 4 vertices. The notch removes the part of
the wall with cos u >= 1/2 (u from -pi/3 to pi/3) between z 1.5 and 3.5 and adds three plane faces
(floor, ceiling, side x = 1); the wall keeps a window and stays one face: 7 faces. New edges: two cut
curves, two straight wall edges at u = +-pi/3, the side's two lines: 12. New vertices 4: 8. The
removed volume is 2 x 2 (pi/3 - sqrt(3)/4) (the ellipse's segment x >= 1 is ab(t - sin t cos t) at
t = pi/3, times the height 2); the prism's is 5 pi. Before the join: 7 faces, 14 edges, 10 vertices.
"""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector
PI = math.pi


def fev(shape):
    return (len(shape.Faces), len(shape.Edges), len(shape.Vertexes))


def ellipse(s=1.0):
    return Part.Ellipse(V(0, 0, 0), 2.0 * s, 1.0 * s)


def prism(s=1.0, a=1.5 * PI, b=2.5 * PI, curve=None, height=5.0):
    """The arc (a, b) of `curve` (the ellipse by default), closed by its chord, extruded along z."""
    curve = curve if curve is not None else ellipse(s)
    arc = curve.toShape(a, b)
    p0 = arc.valueAt(arc.FirstParameter)
    p1 = arc.valueAt(arc.LastParameter)
    face = Part.Face(Part.Wire([arc, Part.makeLine(p1, p0)]))
    return face.extrude(V(0, 0, height * s))


def notch(s=1.0, z0=1.5, dz=2.0):
    return Part.makeBox(40 * s, 40 * s, dz * s, V(1 * s, -20 * s, z0 * s))


def cutCurves(shape, s=1.0, levels=(1.5, 3.5)):
    """The edges at z = 1.5 s or 3.5 s that are not lines: the cut curves (or their pieces)."""
    out = []
    for edge in shape.Edges:
        if isinstance(edge.Curve, Part.Line):
            continue
        zs = [v.Point.z for v in edge.Vertexes] + [edge.CenterOfMass.z]
        if any(all(abs(z - lv * s) < 1e-6 * max(1.0, s) for z in zs) for lv in levels):
            out.append(edge)
    return out


def removedVolume(s=1.0):
    return 4 * (PI / 3 - math.sqrt(3) / 4) * s**3


class IsoCurveJoinTest(unittest.TestCase):
    def assertOneEllipseEdge(self, shape, edge, s, z):
        """`edge` is the cut curve at z: one Ellipse edge over u in [-pi/3, pi/3], a line on the wall"""
        self.assertIsInstance(edge.Curve, Part.Ellipse)
        self.assertAlmostEqual(edge.LastParameter - edge.FirstParameter, 2 * PI / 3, places=7)
        mid = edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)
        self.assertLess((mid - V(2 * s, 0, z * s)).Length, 1e-7 * max(1.0, s))
        for v in edge.Vertexes:
            self.assertAlmostEqual(v.Point.x, 1.0 * s, delta=1e-6 * max(1.0, s))
        self.assertLessEqual(edge.Tolerance, 1e-4 * max(1.0, s))
        walls = [
            f
            for f in shape.Faces
            if isinstance(f.Surface, Part.SurfaceOfExtrusion) and any(edge.isSame(e) for e in f.Edges)
        ]
        self.assertEqual(len(walls), 1)
        pcurve = edge.curveOnSurface(0) if edge.curveOnSurface(0) else None
        found = False
        for k in (0, 1):
            info = edge.curveOnSurface(k)
            if info and isinstance(info[1], Part.SurfaceOfExtrusion):
                self.assertIsInstance(info[0], Part.Geom2d.Line2d)
                found = True
        self.assertTrue(found, pcurve)

    def notched(self, s):
        p = prism(s)
        r = p.cut(notch(s))
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (7, 12, 8))
        curves = cutCurves(r, s)
        self.assertEqual(len(curves), 2)
        for edge in curves:
            z = 1.5 if abs(edge.CenterOfMass.z - 1.5 * s) < 1e-6 * max(1.0, s) else 3.5
            self.assertOneEllipseEdge(r, edge, s, z)
        self.assertAlmostEqual(r.Volume, p.Volume - removedVolume(s), delta=1e-6 * p.Volume)
        self.assertAlmostEqual(p.Volume, 5 * PI * s**3, delta=1e-9 * p.Volume)
        return r

    def testNotch(self):
        self.notched(1.0)

    def testScales(self):
        for s in (0.02, 200.0):
            with self.subTest(scale=s):
                self.notched(s)

    def testPadOfTheFloor(self):
        """The floor face (z = 1.5, x >= 1) is bounded by the cut curve and the side's line: its
        pad has 2 caps and 2 sides, 4 faces, 6 edges, 4 vertices (5, 9, 6 with the split)."""
        for s in (1.0, 0.02, 200.0):
            with self.subTest(scale=s):
                r = self.notched(s)
                floors = [
                    f
                    for f in r.Faces
                    if isinstance(f.Surface, Part.Plane)
                    and abs(f.CenterOfMass.z - 1.5 * s) < 1e-6 * max(1.0, s)
                ]
                self.assertEqual(len(floors), 1)
                self.assertEqual(len(floors[0].Edges), 2)
                pad = floors[0].extrude(V(0, 0, 0.5 * s))
                self.assertTrue(pad.isValid())
                self.assertEqual(fev(pad), (4, 6, 4))

    def testPeriodicBSplineWall(self):
        """The wall on a periodic B-spline through the ellipse's points, its range centred on the
        B-spline's origin: counts as the ellipse's, each cut curve one edge on the B-spline."""
        bs = Part.BSplineCurve()
        pts = [V(2 * math.cos(2 * PI * k / 16), math.sin(2 * PI * k / 16), 0) for k in range(16)]
        bs.interpolate(pts, PeriodicFlag=True)
        first, last = bs.FirstParameter, bs.LastParameter
        period = last - first
        p = prism(1.0, first + 0.75 * period, first + 1.25 * period, curve=bs)
        r = p.cut(notch())
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (7, 12, 8))
        curves = cutCurves(r)
        self.assertEqual(len(curves), 2)
        for edge in curves:
            self.assertIsInstance(edge.Curve, Part.BSplineCurve)

    def testNotchFromBelow(self):
        """The box x >= 1, z from -1 to 1.5: faces bottom, top, chord, wall (one face, a notch from
        below), ceiling, side: 6. Edges: top arc and chord, bottom chord, the chord's two verticals;
        the bottom arc in two; the side's bottom line, two wall verticals, the cut curve, the side's
        top line: 12. Vertices: 4 and 2 at z = 0 and 2 at z = 1.5: 8."""
        r = prism().cut(notch(1.0, -1.0, 2.5))
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (6, 12, 8))
        curves = cutCurves(r, 1.0, (1.5,))
        self.assertEqual(len(curves), 1)
        self.assertOneEllipseEdge(r, curves[0], 1.0, 1.5)

    def testCommon(self):
        """The prism's common with the notch box: the wall's piece, floor, ceiling, side: 4 faces;
        two cut curves, two wall verticals, two side lines: 6 edges; 4 vertices."""
        r = prism().common(notch())
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (4, 6, 4))
        self.assertAlmostEqual(r.Volume, removedVolume(), delta=1e-6)
        for edge in cutCurves(r):
            self.assertIsInstance(edge.Curve, Part.Ellipse)

    def testFuse(self):
        """The prism fused with the notch box. Faces: the prism's 4 (the wall with a window); the
        box's bottom, top, x = 41 and y = +-20, and its side x = 1 in two (the prism fills
        |y| < sqrt(3)/2 over its whole height): 11. Edges: the prism's 6; the box's 12 with the two
        x = 1 lines in two each: 14; the two cut curves and two wall verticals: 24. Vertices: 4, 8
        and the 4 where the wall meets the side's lines: 16."""
        r = prism().fuse(notch())
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (11, 24, 16))
        curves = cutCurves(r)
        self.assertEqual(len(curves), 2)
        for edge in curves:
            self.assertIsInstance(edge.Curve, Part.Ellipse)

    def testTwoPrismsInACompound(self):
        """Two prisms (the second at y + 10) in one compound, notched by one box: twice the count."""
        p = prism()
        q = prism()
        q.translate(V(0, 10, 0))
        r = Part.Compound([p, q]).cut(notch())
        self.assertTrue(r.isValid())
        self.assertEqual(len(r.Solids), 2)
        self.assertEqual(fev(r), (14, 24, 16))
        self.assertTrue(all(isinstance(e.Curve, Part.Ellipse) for e in cutCurves(r)))

    def testHalfTurnedEllipse(self):
        """The same wall on the ellipse turned half a turn (range centred on pi): not split."""
        e = ellipse()
        e.rotate(App.Placement(V(), App.Rotation(V(0, 0, 1), 180)))
        r = prism(1.0, 0.5 * PI, 1.5 * PI, curve=e).cut(notch())
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (7, 12, 8))
        self.assertEqual(len(cutCurves(r)), 2)

    # Unchanged

    def testRangeOffCentre(self):
        """Range (1.4 pi, 2.5 pi): OCCT's own single edges, the same counts."""
        r = prism(1.0, 1.4 * PI, 2.5 * PI).cut(notch())
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (7, 12, 8))
        self.assertEqual(len(cutCurves(r)), 2)

    def testWholeEllipseAcrossItsSeam(self):
        """The whole ellipse extruded (3 faces, 3 edges, 2 vertices) notched: the cut curves cross
        the wall's seam at u = 0, where a third edge (the seam's piece) meets them: they stay two
        pieces each. Faces 3 + 3; edges: two ellipses, the seam in two, four cut pieces, two wall
        verticals, two side lines: 12; vertices: two on the ellipses, four at u = +-pi/3, two on the
        seam: 8."""
        whole = Part.Face(Part.Wire([ellipse().toShape()])).extrude(V(0, 0, 5))
        self.assertEqual(fev(whole), (3, 3, 2))
        r = whole.cut(notch())
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (6, 12, 8))
        self.assertEqual(len(cutCurves(r)), 4)

    def testTiltedTool(self):
        """A tool tilted by 0.1 degree: the pieces are off any one iso curve (1.7e-3): left split,
        7 faces, 14 edges, 10 vertices (filed, not chased)."""
        tool = notch()
        tool.rotate(V(1, 0, 2.5), V(0, 1, 0), 0.1)
        r = prism().cut(tool)
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (7, 14, 10))

    def testCylinderToolLoop(self):
        """A round hole along x through the chord and the wall: its loop on the wall is no iso
        curve, nothing is joined (no Ellipse edge but the prism's two arcs)."""
        p = prism()
        r = p.cut(Part.makeCylinder(0.4, 10, V(-1, 0, 2.5), V(1, 0, 0)))
        self.assertTrue(r.isValid())
        ellipses = [e for e in r.Edges if isinstance(e.Curve, Part.Ellipse)]
        self.assertEqual(len(ellipses), 2)
        self.assertTrue(all(abs(e.CenterOfMass.z) < 1e-9 or abs(e.CenterOfMass.z - 5) < 1e-9 for e in ellipses))
        self.assertAlmostEqual(r.Volume, p.Volume - PI * 0.16 * 2 * 1.0, delta=0.05)

    def testToolEdgeThroughTheJoint(self):
        """The tool is two boxes (y < 0 and y > 0) fused without a refine: its floor, ceiling and
        side are two faces each, their edge y = 0 meets the cut curve at u = 0, a third edge there:
        the cut curves stay in two. Faces 4 + 6; edges: the 12 of the notch, each cut curve and side
        line in two (+4), the y = 0 edges on floor, ceiling and side (+3): 19; vertices 8 and the
        four at y = 0: 12."""
        a = Part.makeBox(40, 20, 2, V(1, -20, 1.5))
        b = Part.makeBox(40, 20, 2, V(1, 0, 1.5))
        tool = a.fuse(b)
        r = prism().cut(tool)
        self.assertTrue(r.isValid())
        self.assertEqual(fev(r), (10, 19, 12))
        self.assertEqual(len(cutCurves(r)), 4)


class IsoCurveJoinNamesTest(unittest.TestCase):
    """The cut edge has the same name whether the boolean split it or not, and a fillet on it
    survives the arc's end moving 2.5 pi, 2.4 pi, 2.5 pi (the split comes and goes)."""

    def setUp(self):
        self.doc = App.newDocument("IsoCurveJoinNamesTest")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    @staticmethod
    def floorCut(shape):
        """(index name, mapped name) of the cut curve at z = 1.5"""
        found = []
        for i, edge in enumerate(shape.Edges, 1):
            if isinstance(edge.Curve, Part.Line):
                continue
            if all(abs(v.Point.z - 1.5) < 1e-6 for v in edge.Vertexes) and edge.CenterOfMass.x > 1:
                found.append(("Edge%d" % i, shape.ElementReverseMap.get("Edge%d" % i)))
        return found

    def warned(self, obj):
        return any(
            entry.get("warning_level") not in (None, "", "none") or entry.get("status") == "guessed"
            for entry in App.getReferenceReport(obj)
        )

    def setEnd(self, degrees):
        """The arc runs from 270 degrees (1.5 pi) to `degrees` (past a turn); the chord
        follows its end"""
        self.ellipse.Angle2 = degrees
        a = math.radians(degrees)
        self.line.X2, self.line.Y2 = 2 * math.cos(a), math.sin(a)

    def testNameAndFilletAcrossTheSplit(self):
        doc = self.doc
        # Parametric sources, so the wall keeps its name while the arc's end moves
        self.ellipse = doc.addObject("Part::Ellipse", "Ellipse")
        self.ellipse.MajorRadius, self.ellipse.MinorRadius = 2, 1
        self.ellipse.Angle1 = 270  # with Angle2 = 90 OCCT trims (1.5 pi, 2.5 pi)
        self.line = doc.addObject("Part::Line", "Chord")
        self.line.X1, self.line.Y1, self.line.Z1, self.line.Z2 = 0, -1, 0, 0
        self.setEnd(90)  # the range (1.5 pi, 2.5 pi), centred on the origin: split
        face = doc.addObject("Part::Face", "Profile")
        face.Sources = [self.ellipse, self.line]
        ext = doc.addObject("Part::Extrusion", "Extrusion")
        ext.Base = face
        ext.DirMode = "Custom"
        ext.Dir = V(0, 0, 1)
        ext.LengthFwd = 5
        ext.Solid = True
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 40, 40, 2
        box.Placement.Base = V(1, -20, 1.5)
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base = ext
        cut.Tool = box
        doc.recompute()
        self.assertTrue(cut.isValid(), cut.getStatusString())
        self.assertEqual(fev(cut.Shape), (7, 12, 8))
        first = self.floorCut(cut.Shape)
        self.assertEqual(len(first), 1, first)
        self.assertTrue(first[0][1])
        fillet = doc.addObject("Part::Fillet", "Fillet")
        fillet.Base = cut
        fillet.Edges = [(int(first[0][0][len("Edge"):]), 0.2, 0.2)]
        doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        rounded = fillet.Shape.Volume
        for degrees in (72, 90):  # 2.4 pi (not split), back to 2.5 pi
            self.setEnd(degrees)
            doc.recompute()
            now = self.floorCut(cut.Shape)
            self.assertEqual(len(now), 1, now)
            self.assertEqual(now[0][1], first[0][1], degrees)
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
            self.assertFalse(self.warned(fillet))
            self.assertEqual(len(fillet.Shape.Solids), 1)
        self.assertAlmostEqual(fillet.Shape.Volume, rounded, places=6)

if __name__ == "__main__":
    unittest.main()
