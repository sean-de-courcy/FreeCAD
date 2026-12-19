# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: a fillet's or chamfer's band whose edge touches a hole within tolerance gets one
# topology, whichever side of the touch the input's last bits fall on (ops#1471).
#
# Designed geometry: a U channel (floor z=10, inner walls x=+-40) with a hole of radius 5 along X
# through both walls at height 23 + dz. The floor/wall round of radius 8 (or the chamfer of size 8)
# ends on each wall at z=18, the hole's bottom at dz=0: the band's edge touches the hole's circle at
# (+-40, 0, 18). For |dz| up to 1e-7 (Precision::Confusion) the two edges touch by the kernel's own
# rule, and the result must be the same one: the wall face's band edge and the hole's circle split
# at the touch point with one shared vertex, as OCCT builds it where the band overlaps the hole by a
# hair (dz=-1e-8). Before ops#1471 the topology flipped on noise: dz=+1e-9 gave 4 edges and
# 2 vertices fewer than dz=0, and an edit and its undo renumbered the features after the fillet.
# The band from -1e-11 to -1e-9 (and -1e-6) still fails, its own item.

import unittest

import FreeCAD
import Part

App = FreeCAD
V = App.Vector

# The dz at which the result must be dz=0's: either side of the touch, below the failing band
TOUCHING = (0.0, 1e-12, -1e-12, 1e-10, 1e-9, 1e-8, -1e-8, -1e-7)
TOUCH_POINTS = (V(40, 0, 18), V(-40, 0, 18))
# The chamfer's: from dz=1e-9 up, and at -1e-8 and below, the chamfer itself fails before the step
# (its own failure band, ops#1471's step 2)
CHAMFER_TOUCHING = (0.0, 1e-12, -1e-12, 1e-10)


def channel(dz):
    u = Part.makeBox(100, 50, 40, V(-50, -25, 0)).cut(Part.makeBox(80, 60, 40, V(-40, -30, 10)))
    return u.cut(Part.makeCylinder(5, 120, V(-60, 0, 23 + dz), V(1, 0, 0)))


def roundedChannel(dz):
    """The channel with its floor/wall rounds of radius 8 drawn in its profile (no dress-up), the
    hole cut at 23 + dz: a base whose touches are its own"""
    c = 8 * 0.5**0.5
    profile = Part.Wire(
        [
            Part.makePolygon([V(32, -25, 10), V(-32, -25, 10)]),
            Part.Arc(V(-32, -25, 10), V(-32 - c, -25, 18 - c), V(-40, -25, 18)).toShape(),
            Part.makePolygon(
                [
                    V(-40, -25, 18),
                    V(-40, -25, 40),
                    V(-50, -25, 40),
                    V(-50, -25, 0),
                    V(50, -25, 0),
                    V(50, -25, 40),
                    V(40, -25, 40),
                    V(40, -25, 18),
                ]
            ),
            Part.Arc(V(40, -25, 18), V(32 + c, -25, 18 - c), V(32, -25, 10)).toShape(),
        ]
    )
    u = Part.Face(profile).extrude(V(0, 50, 0))
    return u.cut(Part.makeCylinder(5, 120, V(-60, 0, 23 + dz), V(1, 0, 0)))


def footEdges(shape):
    """The floor/wall lines, z=10 at x=+-40"""
    names = []
    for i, e in enumerate(shape.Edges):
        b = e.BoundBox
        if (
            e.Curve.__class__.__name__ == "Line"
            and abs(b.ZMin - 10) < 1e-9
            and abs(b.ZMax - 10) < 1e-9
            and abs(abs(b.XMin) - 40) < 1e-9
            and b.YLength > 1
        ):
            names.append("Edge%d" % (i + 1))
    return names


def key(kind, element):
    """An element by its geometry, the same across a sub-tolerance edit"""
    c = element.Point if kind == "Vertex" else element.CenterOfMass
    size = 0.0 if kind == "Vertex" else (element.Length if kind == "Edge" else element.Area)
    return (kind, round(c.x, 4), round(c.y, 4), round(c.z, 4), round(size, 4))


def names(shape):
    found = {}
    for kind, elements in (("Vertex", shape.Vertexes), ("Edge", shape.Edges), ("Face", shape.Faces)):
        for i, element in enumerate(elements):
            mapped = shape.ElementReverseMap.get("%s%d" % (kind, i + 1))
            if isinstance(mapped, str):
                mapped = [mapped]
            k = key(kind, element)
            assert k not in found, k
            found[k] = sorted(mapped or [])
    return found


class TestFilletTouch(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("FilletTouch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def dressUp(self, kind, dz):
        base = self.doc.addObject("Part::Feature", "Channel")
        base.Shape = channel(dz)
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        feature = body.newObject("PartDesign::" + kind, kind)
        feature.Base = (base, footEdges(base.Shape))
        if kind == "Fillet":
            feature.Radius = 8
        else:
            feature.Size = 8
        self.doc.recompute()
        return base, feature

    def checkTouch(self, feature, dz, counts=(14, 40, 26), points=TOUCH_POINTS):
        what = "%s at dz=%g" % (feature.Name, dz)
        self.assertNotIn("Invalid", feature.State, what + ": " + feature.getStatusString())
        shape = feature.Shape
        self.assertTrue(shape.isValid(), what)
        self.assertEqual(
            (len(shape.Faces), len(shape.Edges), len(shape.Vertexes)), counts, what
        )
        # A vertex at each touch, shared by the band's edge and the hole's circle on the wall
        for point in points:
            near = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < 1e-6]
            self.assertEqual(len(near), 1, "%s: vertex at %s" % (what, point))
            edges = [e for e in shape.Edges if any(v.isSame(near[0]) for v in e.Vertexes)]
            self.assertEqual(len(edges), 4, "%s: edges at %s" % (what, point))

    def testFilletTouchesTheHole(self):
        """One topology on either side of the touch, as at dz=0"""
        for dz in TOUCHING:
            with self.subTest(dz=dz):
                base, fillet = self.dressUp("Fillet", dz)
                self.checkTouch(fillet, dz)

    def testFilletClearOfTheHole(self):
        """Clear of the hole by more than the tolerance: no vertex, OCCT's own result"""
        for dz in (1e-6, 1e-3):
            base, fillet = self.dressUp("Fillet", dz)
            self.assertNotIn("Invalid", fillet.State)
            shape = fillet.Shape
            self.assertEqual((len(shape.Faces), len(shape.Edges), len(shape.Vertexes)), (14, 36, 24))

    def testChamferTouchesTheHole(self):
        """A chamfer of the radius's size ends on the wall at the same line: one topology too"""
        base, chamfer = self.dressUp("Chamfer", 0.0)
        shape = chamfer.Shape
        counts = (len(shape.Faces), len(shape.Edges), len(shape.Vertexes))
        for dz in CHAMFER_TOUCHING:
            with self.subTest(dz=dz):
                base, chamfer = self.dressUp("Chamfer", dz)
                self.checkTouch(chamfer, dz, counts)

    def testPartFilletOnAPlacedBase(self):
        """The Part workbench's Fillet, on a base with a placement: its edges carry a location"""
        placement = App.Placement(V(5, 7, 3), App.Rotation(V(0, 0, 1), 30))
        points = tuple(placement.multVec(p) for p in TOUCH_POINTS)
        for dz in (0.0, 1e-9, -1e-8):
            with self.subTest(dz=dz):
                base = self.doc.addObject("Part::Feature", "Channel")
                base.Shape = channel(dz)
                base.Placement = placement
                fillet = self.doc.addObject("Part::Fillet", "PartFillet")
                fillet.Base = base
                fillet.Edges = [(int(n[4:]), 8.0, 8.0) for n in footEdges(channel(dz))]
                self.doc.recompute()
                self.checkTouch(fillet, dz, points=points)

    def testBaseTouchLeftAlone(self):
        """A touch the base already has, unsplit, stays as the base has it: the channel with its
        rounds of radius 8 in its profile, the hole cut at dz=1e-9 (both touches apart, no vertex
        there), then a fillet or chamfer on an outer bottom edge far from them gives OCCT's own
        result on that base"""
        raw = roundedChannel(1e-9)
        touched = lambda s: [
            p for p in TOUCH_POINTS if any(v.Point.distanceToPoint(p) < 1e-6 for v in s.Vertexes)
        ]
        self.assertEqual(touched(raw), [])
        # The base's touches are real: the band's edge and the hole's circle within Confusion there
        for point in TOUCH_POINTS:
            vertex = Part.Vertex(point)
            close = [e for e in raw.Edges if e.distToShape(vertex)[0] < 1e-7]
            self.assertEqual(len(close), 2, "edges at %s" % point)
            self.assertLess(close[0].distToShape(close[1])[0], 1e-7)
        far = [
            i
            for i, e in enumerate(raw.Edges)
            if e.BoundBox.ZMax < 1e-9 and abs(e.BoundBox.XMin - 50) < 1e-9 and e.BoundBox.XLength < 1e-9
        ]
        self.assertEqual(len(far), 1)
        for kind in ("Fillet", "Chamfer", "Part::Fillet", "Part::Chamfer"):
            with self.subTest(kind=kind):
                base = self.doc.addObject("Part::Feature", "Rounded")
                base.Shape = raw
                if kind.startswith("Part::"):
                    feature = self.doc.addObject(kind, "PartDressUp")
                    feature.Base = base
                    feature.Edges = [(far[0] + 1, 2.0, 2.0)]
                else:
                    body = self.doc.addObject("PartDesign::Body", "Body")
                    body.BaseFeature = base
                    feature = body.newObject("PartDesign::" + kind, kind)
                    feature.Base = (base, ["Edge%d" % (far[0] + 1)])
                    if kind == "Fillet":
                        feature.Radius = 2
                    else:
                        feature.Size = 2
                self.doc.recompute()
                self.assertNotIn("Invalid", feature.State, feature.getStatusString())
                shape = feature.Shape
                self.assertTrue(shape.isValid())
                self.assertEqual(touched(shape), [])
                plain = (raw.makeChamfer if kind.endswith("Chamfer") else raw.makeFillet)(2, [raw.Edges[far[0]]])
                self.assertEqual(
                    (len(shape.Faces), len(shape.Edges), len(shape.Vertexes)),
                    (len(plain.Faces), len(plain.Edges), len(plain.Vertexes)),
                )

    def testChamferNamesKept(self):
        """The chamfer's names across the dz it builds at"""
        base, chamfer = self.dressUp("Chamfer", 0.0)
        before = names(chamfer.Shape)
        for dz in CHAMFER_TOUCHING[1:] + (0.0,):
            with self.subTest(dz=dz):
                base.Shape = channel(dz)
                self.doc.recompute()
                after = names(chamfer.Shape)
                self.assertEqual(sorted(k for k in before if after.get(k) != before[k]), [])

    def testNamesRepeat(self):
        """The same input recomputed: the split pieces keep their names (twins in a fixed order)"""
        base, fillet = self.dressUp("Fillet", 1e-9)
        self.checkTouch(fillet, 1e-9)
        before = names(fillet.Shape)
        for i in range(4):
            fillet.touch()
            self.doc.recompute()
            self.assertEqual(names(fillet.Shape), before, "recompute %d" % (i + 1))

    def namesAcross(self, dzs):
        base, fillet = self.dressUp("Fillet", 0.0)
        self.checkTouch(fillet, 0.0)
        before = names(fillet.Shape)
        for dz in dzs + (0.0,):
            with self.subTest(dz=dz):
                base.Shape = channel(dz)
                self.doc.recompute()
                self.checkTouch(fillet, dz)
                after = names(fillet.Shape)
                changed = sorted(k for k in before if after.get(k) != before[k])
                self.assertEqual(changed, [], "dz=%g: %s" % (dz, [(before[k], after.get(k)) for k in changed][:3]))

    def testNamesKeptAcrossAnEdit(self):
        """The base edited by a sub-tolerance amount that stays on dz=0's route (the repair): every
        element keeps its names (an index may differ; a reference follows the name)"""
        self.namesAcross((1e-12, -1e-12, 1e-10))

    @unittest.expectedFailure
    def testNamesKeptAcrossTheTouch(self):
        """Known gap (ops#1471 follow-up): where the split is this step's (dz=1e-9, 1e-8) or OCCT's
        own (dz=-1e-8, -1e-7), the touch's 4 edge pieces and its vertex are named otherwise than by
        dz=0's repair; every other element keeps its names"""
        self.namesAcross((1e-9, 1e-8, -1e-8, -1e-7))

if __name__ == "__main__":
    unittest.main()
