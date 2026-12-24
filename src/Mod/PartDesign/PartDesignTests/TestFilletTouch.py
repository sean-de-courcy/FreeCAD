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
# The band from -1e-11 to -1e-9 builds by the exact construction's touch limit (R1,
# notes/dressup-band-plan-1471.md); -1e-6 still fails, its own item (R2).

import math
import os
import tempfile
import unittest

import FreeCAD
import Part

App = FreeCAD
V = App.Vector

# The dz at which the result must be dz=0's: either side of the touch, below the failing band
TOUCHING = (0.0, 1e-12, -1e-12, 1e-10, 1e-9, 1e-8, -1e-8, -1e-7)
TOUCH_POINTS = (V(40, 0, 18), V(-40, 0, 18))
# The chamfer's: from dz=1e-8 up, and at -1e-8 and below, the chamfer itself fails before the step
# (its own failure band, ops#1471's step 2); 1e-9 builds once the touch is cut before the result is
# judged
CHAMFER_TOUCHING = (0.0, 1e-12, -1e-12, 1e-10, 1e-9)
# The failure band (ops#1471 R1): OCCT's result invalid (-1e-11, -1e-10) or OCCT not done (-1e-9, and
# the chamfer's -1e-8), and the limit's rules refused; the touch limit builds them
BAND = (-1e-11, -1e-10, -1e-9)
CHAMFER_BAND = (-1e-11, -1e-10, -1e-9, -1e-8)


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


def chamferedChannel(dz):
    """The channel with its floor/wall corners chamfered 8 x 8 in its profile (no dress-up), the hole
    cut at 23 + dz: the chamfer's expected solid"""
    profile = Part.makePolygon(
        [
            V(32, -25, 10),
            V(-32, -25, 10),
            V(-40, -25, 18),
            V(-40, -25, 40),
            V(-50, -25, 40),
            V(-50, -25, 0),
            V(50, -25, 0),
            V(50, -25, 40),
            V(40, -25, 40),
            V(40, -25, 18),
            V(32, -25, 10),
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


def bandReach(dz):
    """How far from the touch point the band's vertex may lie where the hole dips by d = -dz: the
    curves cross sqrt(2 r d) either side of it and are tangent between, so a vertex anywhere there
    is on both within the tolerance (the turned base puts it at a crossing)"""
    return 1e-6 + 2 * (2 * 5 * abs(min(dz, 0.0))) ** 0.5


def topology(shape):
    return (len(shape.Faces), len(shape.Edges), len(shape.Vertexes))


def near(found, k):
    """found's entry for the element at key k, matched within 1e-3: an element the edit moves by
    up to 1e-7 can round to a neighbouring key"""
    if k in found:
        return found[k]
    for other, value in found.items():
        if other[0] == k[0] and all(abs(x - y) < 1e-3 for x, y in zip(other[1:], k[1:])):
            return value
    return None


class TestFilletTouch(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("FilletTouch")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # The model as given (None), placed (its shape at a placement: a location), or turned (its
    # geometry transformed: no location)
    placement = None
    turn = False

    def base(self, dz):
        shape = channel(dz)
        if self.placement is None:
            return shape
        if self.turn:
            shape = shape.copy()
            shape.transformShape(self.placement.toMatrix(), True)
        else:
            shape.Placement = self.placement
        return shape

    def points(self):
        if self.placement is None:
            return TOUCH_POINTS
        return tuple(self.placement.multVec(p) for p in TOUCH_POINTS)

    def dressUp(self, kind, dz):
        base = self.doc.addObject("Part::Feature", "Channel")
        base.Shape = self.base(dz)
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        feature = body.newObject("PartDesign::" + kind, kind)
        # The foot edges by index on the model as built (a turn or a placement keeps the order)
        feature.Base = (base, footEdges(channel(dz)))
        if kind == "Fillet":
            feature.Radius = 8
        else:
            feature.Size = 8
        self.doc.recompute()
        return base, feature

    def checkTouch(self, feature, dz, counts=(14, 40, 26), points=TOUCH_POINTS, reach=1e-6):
        what = "%s at dz=%g" % (feature.Name, dz)
        self.assertNotIn("Invalid", feature.State, what + ": " + feature.getStatusString())
        shape = feature.Shape
        self.assertTrue(shape.isValid(), what)
        self.assertEqual(
            (len(shape.Faces), len(shape.Edges), len(shape.Vertexes)), counts, what
        )
        # A vertex at each touch, shared by the band's edge and the hole's circle on the wall
        for point in points:
            atPoint = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < reach]
            self.assertEqual(len(atPoint), 1, "%s: vertex at %s" % (what, point))
            edges = [e for e in shape.Edges if any(v.isSame(atPoint[0]) for v in e.Vertexes)]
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

    def checkBand(self, feature, dz, counts, volume):
        """The band's result: dz=0's topology with a vertex at each touch (checkTouch), the volume of
        dz=0's within 1e-6 relative, and no face of the hole's lens on the walls below the band's
        edge (z 18, a plane face in x=+-40 whose top is at or under it)"""
        self.checkTouch(feature, dz, counts, points=self.points(), reach=bandReach(dz))
        shape = feature.Shape
        # Each touch's vertex on both the hole's circle (on the wall, about (x, 0, 23 + dz), r 5) and
        # the band's edge (z 18) within the tolerance, in the model's own frame
        back = self.placement.inverse() if self.placement is not None else App.Placement()
        for point in self.points():
            vertex = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < bandReach(dz)][0]
            p = back.multVec(vertex.Point)
            self.assertLess(abs(abs(p.x) - 40), 2e-7, "dz=%g: off the wall" % dz)
            self.assertLess(abs(p.z - 18), 2e-7, "dz=%g: off the band's edge" % dz)
            self.assertLess(
                abs((p.y**2 + (p.z - 23 - dz) ** 2) ** 0.5 - 5), 2e-7, "dz=%g: off the hole" % dz
            )
        self.assertAlmostEqual(shape.Volume / volume, 1.0, delta=1e-6, msg="dz=%g" % dz)
        if self.placement is None:
            lens = [
                f
                for f in shape.Faces
                if f.Surface.__class__.__name__ == "Plane"
                and abs(abs(f.BoundBox.XMin) - 40) < 1e-6
                and f.BoundBox.XLength < 1e-6
                and f.BoundBox.ZMax <= 18 + 1e-6
            ]
            self.assertEqual(lens, [], "dz=%g: a lens face on the wall" % dz)

    def testFilletBandBuilds(self):
        """ops#1471 R1: in the failure band the fillet builds dz=0's form (it failed before: OCCT's
        result invalid and the repair refused, or OCCT not done, and then not at the limit)"""
        base, fillet = self.dressUp("Fillet", 0.0)
        volume = fillet.Shape.Volume
        self.assertAlmostEqual(volume / roundedChannel(0.0).Volume, 1.0, delta=1e-9)
        for dz in BAND:
            with self.subTest(dz=dz):
                base, fillet = self.dressUp("Fillet", dz)
                self.checkBand(fillet, dz, (14, 40, 26), volume)

    def testChamferBandBuilds(self):
        """ops#1471 R1: the chamfer's band (to -1e-8; from -1e-7 a strip's overflow refuses too)"""
        base, chamfer = self.dressUp("Chamfer", 0.0)
        shape = chamfer.Shape
        counts = (len(shape.Faces), len(shape.Edges), len(shape.Vertexes))
        volume = shape.Volume
        self.assertAlmostEqual(volume / chamferedChannel(0.0).Volume, 1.0, delta=1e-9)
        for dz in CHAMFER_BAND:
            with self.subTest(dz=dz):
                base, chamfer = self.dressUp("Chamfer", dz)
                self.checkBand(chamfer, dz, counts, volume)

    def testPastTheBandStillFails(self):
        """ops#1471 R1's guard: where the hole dips into the band by more than the tolerance (dz=-1e-6,
        a lens 6.3e-3 long on the wall), the touch limit doesn't hold and the fillet fails as before
        (R2's case: a contact face left after the fuse)"""
        base, fillet = self.dressUp("Fillet", -1e-6)
        self.assertIn("Invalid", fillet.State)

    def testBandNamesKept(self):
        """ops#1471 R1: the base edited from dz=0 into the band: every element but the touches' own
        keeps its names, and no piece at a touch carries a repair (MAK) name"""
        self.namesAcross(BAND, skipTouches=True, makFree=True)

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

    def testPartMakersCutTheTouch(self):
        """Part's Python makeFillet and makeChamfer give the same form as the features at dz=0 (where
        OCCT's own result is invalid): one form for every caller"""
        for dz in (0.0, 1e-9):
            raw = channel(dz)
            edges = [raw.Edges[int(n[4:]) - 1] for n in footEdges(raw)]
            for maker in ("makeFillet", "makeChamfer"):
                if maker == "makeChamfer" and dz not in CHAMFER_TOUCHING:
                    continue
                with self.subTest(maker=maker, dz=dz):
                    shape = getattr(raw, maker)(8, edges)
                    self.assertTrue(shape.isValid())
                    self.assertEqual((len(shape.Faces), len(shape.Edges), len(shape.Vertexes)), (14, 40, 26))
                    for point in TOUCH_POINTS:
                        atPoint = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < 1e-6]
                        self.assertEqual(len(atPoint), 1, point)

    def testPartFilletNamesKept(self):
        """The Part workbench's Fillet keeps every name, the touch's own too, across the split route"""
        base = self.doc.addObject("Part::Feature", "Channel")
        base.Shape = channel(0.0)
        fillet = self.doc.addObject("Part::Fillet", "PartFillet")
        fillet.Base = base
        fillet.Edges = [(int(n[4:]), 8.0, 8.0) for n in footEdges(channel(0.0))]
        self.doc.recompute()
        self.checkTouch(fillet, 0.0)
        before = names(fillet.Shape)
        for dz in (1e-9, 1e-8, 0.0):
            with self.subTest(dz=dz):
                base.Shape = channel(dz)
                self.doc.recompute()
                self.checkTouch(fillet, dz)
                after = names(fillet.Shape)
                self.assertEqual(sorted(k for k in before if near(after, k) != before[k]), [])

    def testNamesKeptAfterReload(self):
        """A document saved on each route reopens with the same names, and a recompute keeps them"""
        for dz in (0.0, 1e-9, -1e-8):
            with self.subTest(dz=dz):
                base, fillet = self.dressUp("Fillet", dz)
                self.checkTouch(fillet, dz)
                before = names(fillet.Shape)
                name = fillet.Name
                handle, path = tempfile.mkstemp(suffix=".FCStd", prefix="FilletTouchReload")
                os.close(handle)
                try:
                    self.doc.saveAs(path)
                    App.closeDocument(self.doc.Name)
                    self.doc = App.openDocument(path)
                    fillet = self.doc.getObject(name)
                    self.assertEqual(names(fillet.Shape), before, "as loaded")
                    fillet.touch()
                    self.doc.recompute()
                    self.assertEqual(names(fillet.Shape), before, "recomputed")
                finally:
                    App.closeDocument(self.doc.Name)
                    os.remove(path)
                    self.doc = App.newDocument("FilletTouch")

    def testBaseTouchLeftAlone(self):
        """A touch the base already has stays as the base has it: the channel with its rounds of
        radius 8 in its profile and the hole cut at dz=1e-9 (the Boolean splits both touches, a
        vertex at each), then a fillet or chamfer on an outer bottom edge far from them keeps each
        touch's vertex and its 4 edges, and gives what Part's own makers give on that base. (A
        valid base with an unsplit touch can't be built: BRepCheck refuses a planar face whose
        wires touch within tolerance, "Invalid imbrication of wires".)"""
        raw = roundedChannel(1e-9)
        self.assertTrue(raw.isValid())

        def atTouches(s):
            found = []
            for point in TOUCH_POINTS:
                atPoint = [v for v in s.Vertexes if v.Point.distanceToPoint(point) < 1e-6]
                edges = [e for e in s.Edges if atPoint and any(v.isSame(atPoint[0]) for v in e.Vertexes)]
                found.append((len(atPoint), len(edges)))
            return found

        self.assertEqual(atTouches(raw), [(1, 4), (1, 4)])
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
                self.assertEqual(atTouches(shape), [(1, 4), (1, 4)])
                plain = (raw.makeChamfer if kind.endswith("Chamfer") else raw.makeFillet)(2, [raw.Edges[far[0]]])
                self.assertEqual(
                    (len(shape.Faces), len(shape.Edges), len(shape.Vertexes)),
                    (len(plain.Faces), len(plain.Edges), len(plain.Vertexes)),
                )

    def testChamferNamesKept(self):
        """The chamfer's names across the dz it builds at"""
        base, chamfer = self.dressUp("Chamfer", 0.0)
        self.assertNotIn("Invalid", chamfer.State)
        counts = topology(chamfer.Shape)
        before = names(chamfer.Shape)
        self.assertTrue(before)
        for dz in CHAMFER_TOUCHING[1:] + (0.0,):
            with self.subTest(dz=dz):
                base.Shape = self.base(dz)
                self.doc.recompute()
                # built at this dz, not the last shape kept by a failed recompute (review r1 1)
                self.assertNotIn("Invalid", chamfer.State)
                self.assertEqual(topology(chamfer.Shape), counts)
                self.checkTouch(chamfer, dz, counts=counts, points=self.points())
                after = names(chamfer.Shape)
                self.assertEqual(sorted(k for k in before if after.get(k) != before[k]), [])

    def testNamesRepeat(self):
        """The same input recomputed: the split pieces keep their names (twins in a fixed order)"""
        base, fillet = self.dressUp("Fillet", 1e-9)
        self.checkTouch(fillet, 1e-9, points=self.points())
        before = names(fillet.Shape)
        for i in range(4):
            fillet.touch()
            self.doc.recompute()
            self.assertEqual(names(fillet.Shape), before, "recompute %d" % (i + 1))

    def namesAcross(self, dzs, skipTouches=False, swapBand=False, refine=False, makFree=False):
        base, fillet = self.dressUp("Fillet", 0.0)
        if refine:
            fillet.Refine = True
            self.doc.recompute()
        self.checkTouch(fillet, 0.0, points=self.points())
        before = names(fillet.Shape)
        # swapBand: the band's two pieces at each touch (the lines there) are expected to carry each
        # other's names
        partner = {}
        if swapBand:
            shape = fillet.Shape
            for point in self.points():
                vertex = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < 1e-6][0]
                lines = [
                    key("Edge", e)
                    for e in shape.Edges
                    if e.Curve.__class__.__name__ == "Line" and any(v.isSame(vertex) for v in e.Vertexes)
                ]
                self.assertEqual(len(lines), 2, "band pieces at %s" % point)
                partner[lines[0]] = lines[1]
                partner[lines[1]] = lines[0]
        if skipTouches:
            # The touches' own elements: the vertex at each touch point and the 4 edge pieces at it
            shape = fillet.Shape
            for point in self.points():
                vertex = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < 1e-6][0]
                del before[key("Vertex", vertex)]
                for edge in shape.Edges:
                    if any(v.isSame(vertex) for v in edge.Vertexes):
                        del before[key("Edge", edge)]
        for dz in dzs + (0.0,):
            with self.subTest(dz=dz):
                base.Shape = self.base(dz)
                self.doc.recompute()
                self.checkTouch(
                    fillet, dz, points=self.points(), reach=bandReach(dz) if makFree else 1e-6
                )
                after = names(fillet.Shape)
                swap = partner if dz != 0.0 else {}
                expected = {k: before[swap.get(k, k)] for k in before}
                changed = sorted(k for k in before if near(after, k) != expected[k])
                if makFree and dz != 0.0:
                    shape = fillet.Shape
                    for point in self.points():
                        vertex = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < bandReach(dz)][0]
                        atTouch = [("Vertex", vertex)] + [
                            ("Edge", e) for e in shape.Edges if any(v.isSame(vertex) for v in e.Vertexes)
                        ]
                        for kind, element in atTouch:
                            mapped = near(after, key(kind, element))
                            self.assertTrue(mapped, "dz=%g: an unnamed %s at a touch" % (dz, kind))
                            for name in mapped:
                                self.assertNotIn(";MAK", name, "dz=%g: a repair name" % dz)
                self.assertEqual(changed, [], "dz=%g: %s" % (dz, [(before[k], near(after, k)) for k in changed][:3]))

    def testNamesKeptAcrossAnEdit(self):
        """The base edited by a sub-tolerance amount that stays on dz=0's route (the repair): every
        element keeps its names (an index may differ; a reference follows the name)"""
        self.namesAcross((1e-12, -1e-12, 1e-10))

    def testNamesKeptOnTheSplitRoute(self):
        """The base edited across the touch onto the route where the split is this step's
        (dz=1e-9, 1e-8): every element but the touches' own keeps its names (the guard on the rest
        of the model that testNamesKeptAcrossTheTouch's expected failure can't give)"""
        self.namesAcross((1e-9, 1e-8), skipTouches=True)

    def testNamesKeptAcrossTheTouch(self):
        """Where the split is this step's (dz=1e-9, 1e-8): every element keeps dz=0's names, the
        touch's own 4 edge pieces and its vertex too (one cut before the naming on both routes)"""
        self.namesAcross((1e-9, 1e-8))

    def testNamesKeptWithRefine(self):
        """With Refine on, the same: the touch's vertex holds 4 edges, so the refine joins none of
        its pieces"""
        self.namesAcross((1e-9, 1e-8, 1e-12), refine=True)

    def testOcctRouteSwapsTheBandTwins(self):
        """Named debt (ops#1471): where OCCT splits the touch itself (dz=-1e-8, -1e-7) it builds the
        band face the other way along the wall, so the band's two pieces at each touch take each
        other's names (their <k>of2 follows the face's direction); a reference to one re-binds to
        the other with no error. Every other element, the hole's two pieces and the vertex
        included, keeps dz=0's names"""
        self.namesAcross((-1e-8, -1e-7), swapBand=True)

class TestFilletTouchTurned(TestFilletTouch):
    """The same tests on the channel turned 30 degrees about a skew axis: the twins' order is in
    the shape's own terms, not the world's"""

    placement = App.Placement(V(7, -3, 11), App.Rotation(V(1, 2, 3), 30))
    turn = True


class TestFilletTouchPlaced(TestFilletTouch):
    """The same tests on the channel at a placement (a located shape)"""

    placement = App.Placement(V(7, -3, 11), App.Rotation(V(1, 2, 3), 30))


# The turned and placed variants run the name tests, and the band's (ops#1471 R1: a located base)
NAME_TESTS = {
    "testFilletBandBuilds",
    "testChamferBandBuilds",
    "testBandNamesKept",
    "testChamferNamesKept",
    "testNamesRepeat",
    "testNamesKeptAcrossAnEdit",
    "testNamesKeptOnTheSplitRoute",
    "testNamesKeptAcrossTheTouch",
    "testOcctRouteSwapsTheBandTwins",
    "testNamesKeptWithRefine",
}
for variant in (TestFilletTouchTurned, TestFilletTouchPlaced):
    for name in dir(TestFilletTouch):
        if name.startswith("test") and name not in NAME_TESTS:
            setattr(variant, name, None)



class TestFilletTouchOnSpline(unittest.TestCase):
    """A round's contact on a wall touching a hole there, where the contact is a B-spline (ops#1471,
    the second skeptic's item 3): the block x -20..20, y -10..10 under the twisted lid
    z = 20 + 0.03 x y (as RoundOnASplineLidEndingInAHoleTest), its edge between the lid and the
    front y = -10 rounded with r = 1.5, and a hole of radius 3 along y through the front, tangent
    below the round's contact at x = 0.

    The contact OCCT builds lies 2.6e-3 off the rolling ball's (closed form in that test), and the
    feature corrects it to the ball's only where no touch splits it: here OCCT's contact is the one
    the hole touches. It is read off the round built with the correction switched off
    (FREECAD_CH_ROLLINGBALL=off), with no hole: the hole does not change it.

    Expected: at the touch (the hole d below it, d within Precision::Confusion()) one valid solid,
    the contact and the circle each cut in two at one vertex, and the contact left as OCCT built it
    (the correction declines a contact split at a vertex where another edge arrives, with a
    warning). OCCT's curve of the contact on the front lies up to 5.6e-7 off its 3D curve, and
    crossed the circle three times over 6.8e-4 in the front's plane: the cut rebuilds it there."""

    twist, radius, hole = 0.03, 1.5, 3.0

    def block(self, centre=None):
        k = self.twist
        lid = Part.BSplineSurface()
        poles = [
            [V(-45, -25, 20 + k * 45 * 25), V(-45, 25, 20 - k * 45 * 25)],
            [V(45, -25, 20 - k * 45 * 25), V(45, 25, 20 + k * 45 * 25)],
        ]
        lid.buildFromPolesMultsKnots(poles, [2, 2], [2, 2], [0, 1], [0, 1], False, False, 1, 1)
        lid.increaseDegree(3, 3)
        body = Part.makeBox(40, 20, 40, V(-20, -10, 0)).cut(lid.toShape().extrude(V(0, 0, 40)))
        if centre is not None:
            body = body.cut(Part.makeCylinder(self.hole, 6, centre, V(0, 1, 0)))
        return body

    @staticmethod
    def lidEdge(body):
        edges = [
            e
            for e in body.Edges
            if len(e.Vertexes) == 2
            and all(abs(v.Point.y + 10) < 1e-7 and v.Point.z > 5 for v in e.Vertexes)
            and abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) > 1
        ]
        return edges

    @staticmethod
    def contact(shape):
        """The round's contact on the front: its edges in y = -10 above z = 10 that are no lines"""
        found = []
        for e in shape.Edges:
            points = [e.valueAt(e.FirstParameter + (e.LastParameter - e.FirstParameter) * t / 8) for t in range(9)]
            if (
                all(abs(p.y + 10) < 1e-6 and p.z > 10 for p in points)
                and abs(points[0].x - points[-1].x) > 1
                and "Line" not in e.Curve.TypeId
            ):
                found.append(e)
        return found

    def rounded(self, body):
        edges = self.lidEdge(body)
        self.assertEqual(len(edges), 1)
        return body.makeFillet(self.radius, edges)

    def occtContact(self):
        old = os.environ.get("FREECAD_CH_ROLLINGBALL")
        os.environ["FREECAD_CH_ROLLINGBALL"] = "off"
        try:
            raw = self.rounded(self.block())
        finally:
            if old is None:
                del os.environ["FREECAD_CH_ROLLINGBALL"]
            else:
                os.environ["FREECAD_CH_ROLLINGBALL"] = old
        edges = self.contact(raw)
        self.assertEqual(len(edges), 1)
        return edges[0]

    def touchAt(self, contact, x):
        """The touch point on \a contact at about x, and the hole's centre d below it"""
        u = contact.Curve.parameter(V(x, -10, 18.4))
        point = contact.Curve.value(u)
        tangent = contact.Curve.tangent(u)[0]
        down = V(tangent.z, 0, -tangent.x)
        if down.z > 0:
            down = -down
        down.normalize()
        return point, down

    def testTouchOnASplineContactIsCut(self):
        contact = self.occtContact()
        point, down = self.touchAt(contact, 0.0)
        for d in (0.0, 1e-12, 1e-8):
            with self.subTest(d=d):
                centre = point + down * (self.hole + d)
                shape = self.rounded(self.block(V(centre.x, -10, centre.z)))
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                pieces = self.contact(shape)
                self.assertEqual(len(pieces), 2)
                at = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < 1e-5]
                self.assertEqual(len(at), 1)
                self.assertEqual(len(shape.ancestorsOfType(at[0], Part.Edge)), 4)
                # left as OCCT built it: the pieces lie on OCCT's contact, not the ball's
                for piece in pieces:
                    for t in range(9):
                        p = piece.valueAt(piece.FirstParameter + (piece.LastParameter - piece.FirstParameter) * t / 8)
                        self.assertLess(contact.distToShape(Part.Vertex(p))[0], 1e-6)

    def testContactCorrectedWithoutTheHole(self):
        # the debt above in numbers: without a touch the contact moves to the ball's
        contact = self.occtContact()
        corrected = self.contact(self.rounded(self.block()))
        self.assertEqual(len(corrected), 1)
        moved = max(
            contact.distToShape(Part.Vertex(corrected[0].valueAt(
                corrected[0].FirstParameter + (corrected[0].LastParameter - corrected[0].FirstParameter) * t / 20
            )))[0]
            for t in range(21)
        )
        self.assertGreater(moved, 1e-3)



# ops#1485: the touch cut and the refusal checks. In case X (OCCT's raw result invalid, the touches'
# cut valid, notes/touch-cut-refusal-1485.md) the checks before the cut were masked by "invalid";
# a flagged result keeps the invalid route's tries (part 1), and where every construction refuses
# OCCT's cut result stands with a warning instead of the flag's error (part 2, way 2). Each model
# is a designed model with one hole added whose circle touches the band's edge at one point for
# dz=0; dz=+1e-9 is the reference (apart). The contract trace is read once per process, so each
# model is built in a child FreeCADCmd; its trace names the route (the "rawInvalid" label is X).

REFUSAL_CHILD = r'''
import json, math, os, tempfile
import FreeCAD as App
import Part
from parttests import FilletFallbackTest as models
V = App.Vector
case = json.loads(os.environ["FC_CASE"])
report = os.environ["FREECAD_CH_FILLET_CONTRACT"]


def size():
    return os.path.getsize(report) if os.path.isfile(report) else 0


def captured(action):
    statuses = {k: App.Console.GetStatus("Console", k) for k in ("Wrn", "Err")}
    for k in statuses:
        App.Console.SetStatus("Console", k, True)
    saved = os.dup(2)
    with tempfile.TemporaryFile() as caught:
        os.dup2(caught.fileno(), 2)
        try:
            result = action()
        finally:
            os.dup2(saved, 2)
            os.close(saved)
            for k, s in statuses.items():
                App.Console.SetStatus("Console", k, bool(s))
        caught.seek(0)
        return result, caught.read().decode("utf-8", "replace")


def measured(shape, point):
    at = [v for v in shape.Vertexes if v.Point.distanceToPoint(point) < 1e-6]
    return {
        "valid": shape.isValid(),
        "solids": len(shape.Solids),
        "volume": shape.Volume,
        "area": shape.Area,
        "faces": len(shape.Faces),
        "tori": [f.Area for f in shape.Faces if "Toroid" in f.Surface.TypeId],
        "touch": [len(shape.ancestorsOfType(v, Part.Edge)) for v in at],
    }


def turnsBase(dz, rh=1.0):
    """concaveRunEndingWhereItsChainTurnsConvex's base, a hole r 1 through the plate whose circle
    touches the inner line's round on the plate's top at (20, t + r, h)"""
    c = t = 1.5875
    h, r = 10.0, t / 2
    plate = Part.Face(Part.makePolygon([V(0, 0, h), V(0, c, h - c), V(0, 20, h - c), V(0, 20, h), V(0, 0, h)]))
    plate = plate.extrude(V(40, 0, 0))
    stadium = Part.Wire([
        Part.makeLine(V(10, 0, h), V(30, 0, h)),
        Part.Arc(V(30, 0, h), V(30 + r, r, h), V(30, t, h)).toShape(),
        Part.makeLine(V(30, t, h), V(10, t, h)),
        Part.Arc(V(10, t, h), V(10 - r, r, h), V(10, 0, h)).toShape(),
    ])
    base = plate.fuse(Part.Face(stadium).extrude(V(0, 0, 4))).removeSplitter()
    assert len(base.Faces) == 11, len(base.Faces)
    base = base.cut(Part.makeCylinder(rh, c + 2, V(20, t + r + rh + dz, h - c - 1)))
    run = []
    for e in base.Edges:
        if not all(abs(v.Point.z - h) < 1e-9 for v in e.Vertexes) or abs(e.CenterOfMass.z - h) > 1e-9:
            continue
        if "Circle" in e.Curve.TypeId and abs(e.Curve.Radius - rh) < 1e-9:
            continue
        p = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
        if 1e-7 < p.y < t + 1e-7:
            run.append(e)
    assert len(run) == 3, len(run)
    return base, run, V(20, t + r, h), r


def build(name, dz, rh=None):
    if name in ("turns", "turnsLine"):
        base, run, point, r = turnsBase(dz, rh or 1.0)
        if name == "turnsLine":
            run = [e for e in run if "Line" in e.Curve.TypeId]
            assert len(run) == 1
        return base, point, lambda: base.makeFillet(r, run)
    if name == "reflex":
        box = Part.makeBox(20, 20, 3)
        disc = Part.makeCylinder(12, 3, V(20, 10, 0))
        rh, rr = rh or 2.0, case.get("r") or 1.0
        plate = box.fuse(disc).removeSplitter().cut(Part.makeCylinder(rh, 5, V(rr + rh + dz, 10, -1)))
        edges = [e for e in models.edges_at(plate, 3.0)
                 if not ("Circle" in e.Curve.TypeId and abs(e.Curve.Radius - rh) < 1e-9)]
        pick = case.get("pick")
        if pick == "noArc":
            edges = [e for e in edges if "Line" in e.Curve.TypeId]
        elif pick == "line":
            edges = [e for e in edges if "Line" in e.Curve.TypeId and e.BoundBox.XMax < 1e-9]
        elif pick == "lineArc":
            edges = [e for e in edges if "Circle" in e.Curve.TypeId or e.BoundBox.XMax < 1e-9]
        elif pick == "noBack":
            edges = [e for e in edges if not ("Line" in e.Curve.TypeId and e.BoundBox.XMax < 1e-9)]
        return plate, V(rr, 10, 3), lambda: plate.makeFillet(rr, edges)
    if name in ("wrongWay", "wrongWayChamfer"):
        shape, _rim = models.VolumeSignTest.prism(100)
        inner = 1 / math.tan(math.pi / 100)
        a = math.pi / 100
        rh = rh or 1.0
        d = inner - 0.2 - rh - dz
        shape = shape.cut(Part.makeCylinder(rh, 5, V(d * math.cos(a), d * math.sin(a), -1)))
        rim = [e for e in shape.Edges if abs(e.BoundBox.ZMin - 3) < 1e-9 and abs(e.BoundBox.ZMax - 3) < 1e-9
               and not ("Circle" in e.Curve.TypeId and abs(e.Curve.Radius - rh) < 1e-9)]
        assert len(rim) == 100, len(rim)
        point = V((inner - 0.2) * math.cos(a), (inner - 0.2) * math.sin(a), 3)
        if name == "wrongWay":
            return shape, point, lambda: shape.makeFillet(0.2, rim)
        return shape, point, lambda: shape.makeChamfer(0.2, rim)
    raise ValueError(name)


def refusedProfile(dz, rh=2.0):
    """testRoundOverANarrowStripOntoADipIsThePlainRound's profile, a hole r 2 along X through the
    wall whose circle touches the round's contact on the wall at (0, setback, 10)"""
    from math import radians, sin, cos, tan
    r, L, a, s, Rd, H = 10.0, 20.0, radians(16.0), 3.0, 12.0, 25.0
    p0 = V(0, 0, 0)
    d1 = V(cos(a), -sin(a), 0)
    p1 = p0 + d1 * s
    c1 = p1 + V(sin(a), cos(a), 0) * Rd
    p2 = V(2 * c1.x - p1.x, p1.y, 0)
    p3 = p2 + V(cos(a), sin(a), 0) * s
    c2 = p3 - V(-sin(a), cos(a), 0) * Rd
    p4 = V(2 * c2.x - p3.x, p3.y, 0)
    p5 = p4 + V(cos(a), -sin(a), 0) * 6.0
    profile = [Part.makeLine(V(0, H, 0), p0), Part.makeLine(p0, p1)]
    profile.append(Part.Arc(p1, c1 + V(0, -Rd, 0), p2).toShape())
    profile.append(Part.makeLine(p2, p3))
    profile.append(Part.Arc(p3, c2 + V(0, Rd, 0), p4).toShape())
    corners = [p4, p5, V(p5.x, -15, 0), V(-8, -15, 0), V(-8, H, 0), V(0, H, 0)]
    profile += [Part.makeLine(corners[i], corners[i + 1]) for i in range(len(corners) - 1)]
    shape = Part.Face(Part.Wire(profile)).extrude(V(0, 0, L))
    opening = math.pi / 2 + a
    setback = r / tan(opening / 2)
    shape = shape.cut(Part.makeCylinder(rh, 10, V(-9, setback + rh + dz, 10), V(1, 0, 0)))
    ta, tb = V(0, setback, 0), d1 * setback
    bisector = (V(0, 1, 0) + d1).normalize()
    centre = bisector * (r / sin(opening / 2))
    fill = Part.Face(Part.Wire([
        Part.makeLine(p0, ta), Part.Arc(ta, centre - bisector * r, tb).toShape(), Part.makeLine(tb, p0)
    ])).extrude(V(0, 0, L))
    return shape, fill, V(0, setback, 10), r, L


rows = []
for dz in case["dz"]:
    start = size()
    row = {"dz": dz}
    try:
        if case["model"] == "refused":
            shape, fill, point, r, L = refusedProfile(dz, case.get("hole") or 2.0)
            expected = shape.fuse(fill).removeSplitter()
            row["base"] = shape.Volume
            row["expected"] = {"volume": expected.Volume, "faces": len(expected.Faces)}
            doc = App.newDocument("TouchRefused")
            try:
                (fillet, _n), text = captured(
                    lambda: models.dressed_in_a_body(doc, "Fillet", shape, ((0, 0, 0), (0, 0, L)), r))
                row["warnings"] = text
                if fillet.isValid():
                    row.update(measured(fillet.Shape, point))
                    row["symdiff"] = models.symmetric_difference(fillet.Shape, expected)
                else:
                    row["error"] = fillet.getStatusString()
            finally:
                App.closeDocument(doc.Name)
        else:
            base, point, action = build(case["model"], dz, case.get("hole"))
            row["base"] = base.Volume
            row["baseArea"] = base.Area
            try:
                result, text = captured(action)
                row["warnings"] = text
                row.update(measured(result, point))
            except Exception as e:
                row["error"] = str(e)
                row["warnings"] = ""
            if case["model"] == "reflex":
                box = Part.makeBox(20, 20, 3)
                disc = Part.makeCylinder(12, 3, V(20, 10, 0))
                rr = case.get("r") or 1.0
                rule = (box.makeFillet(rr, models.edges_at(box, 3.0))
                        .fuse(disc.cut(models.rim_ring(V(20, 10, 0), 12, rr, 3.0))).removeSplitter())
                row["rule"] = {"volume": rule.Volume, "area": rule.Area, "faces": len(rule.Faces),
                               "torus": sum(f.Area for f in rule.Faces if "Toroid" in f.Surface.TypeId)}
    except Exception as e:
        row["setup"] = repr(e)
    row["trace"] = [start, size()]
    rows.append(row)
with open(os.environ["FC_OUT"], "w") as fh:
    json.dump(rows, fh)
'''


class TestTouchCutRefusal(unittest.TestCase):
    """ops#1485 (notes/touch-cut-refusal-1485.md section 4): where only the touches' cut makes
    OCCT's result valid (case X), every construction a build before the cut returned still
    builds, and where all refuse, OCCT's cut result stands with a warning, never the flag's error.
    A test of X asserts first that it reaches X: the trace has "rawInvalid" at dz=0."""

    KEPT = "kept as it was built before the touches were cut"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="touch-refusal-")
        self.addCleanup(self.tmp.cleanup)
        self.work = self.tmp.name

    def child(self, model, dzs=(0.0, 1e-9), hole=None, r=None, pick=None):
        import json
        import subprocess

        from PartDesignTests.TestNamingDump import _freecadCmd

        script = os.path.join(self.work, "child.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(REFUSAL_CHILD)
        out = os.path.join(self.work, "out.json")
        report = os.path.join(self.work, "contract.tsv")
        env = {k: v for k, v in os.environ.items() if not k.startswith("FREECAD_CH_FILLET_CONTRACT")}
        env.update(
            FREECAD_CH_FILLET_CONTRACT=report,
            FC_OUT=out,
            FC_CASE=json.dumps({"model": model, "dz": list(dzs), "hole": hole, "r": r, "pick": pick}),
        )
        run = subprocess.run(
            [_freecadCmd(), script],
            env=env,
            cwd=self.work,
            timeout=900,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log = run.stdout.decode("utf-8", "replace")
        self.assertTrue(os.path.isfile(out), log)
        with open(out, encoding="utf-8") as fh:
            rows = json.load(fh)
        text = b""
        if os.path.isfile(report):
            with open(report, "rb") as fh:
                text = fh.read()
        for row in rows:
            self.assertNotIn("setup", row, log)
            start, end = row["trace"]
            row["labels"] = set()
            for line in text[start:end].decode("utf-8", "replace").splitlines():
                cells = line.split("\t")
                if len(cells) > 7:
                    row["labels"].update(cells[7].split(","))
        return {row["dz"]: row for row in rows}

    def assertInX(self, row, *flags):
        self.assertIn("rawInvalid", row["labels"], row)
        for flag in flags:
            self.assertIn(flag, row["labels"], row)

    def assertTouch(self, row):
        """One vertex at the touch point, with 4 edges on it (TestFilletTouch.checkTouch's rule)"""
        self.assertEqual(row["touch"], [4], row)

    def assertSolid(self, row):
        self.assertNotIn("error", row, row)
        self.assertTrue(row["valid"], row)
        self.assertEqual(row["solids"], 1, row)

    def assertPinned(self, rows, faces=True):
        """The touch's result is the result apart: kind, volume (1e-6 relative) and, unless the
        route differs, face count. dz=+1e-9 is within the touch's tolerance (1e-7, as
        TestFilletTouch's TOUCHING), so the reference apart is 1e-5"""
        at, apart = rows[0.0], rows[1e-5]
        self.assertEqual("error" in at, "error" in apart, rows)
        if "error" not in at:
            self.assertAlmostEqual(at["volume"], apart["volume"], delta=1e-6 * apart["volume"])
            if faces:
                self.assertEqual(at["faces"], apart["faces"], rows)
        else:
            self.assertEqual(at["error"], apart["error"])

    def testReflexCornerWithAHoleIsTheMitre(self):
        # T-reflex (case f; X with the reflex flag, the construction builds): testReflexCornerWithACircle's
        # plate at r 1, a hole r 2 touching the round of the edge x=0 on the top at (1, 10, 3). The
        # rule's solid less the hole (12 pi; the area gains the wall 12 pi and loses two discs 8 pi),
        # one face more for the hole's wall. At the touch the construction builds the disc's rim
        # round in pieces (two tori, the rule's ring between them), where OCCT's result apart is one
        rows = self.child("reflex", (0.0, 1e-9, 1e-5))
        self.assertInX(rows[0.0], "reflex", "constructed")
        for row in rows.values():
            self.assertSolid(row)
            rule = row["rule"]
            self.assertAlmostEqual(row["volume"], rule["volume"] - 12 * math.pi, delta=1e-3)
            self.assertAlmostEqual(row["area"], rule["area"] + 4 * math.pi, delta=1e-4)
            self.assertAlmostEqual(sum(row["tori"]), rule["torus"], delta=1e-5)
            self.assertEqual(row["faces"], rule["faces"] + 1 + len(row["tori"]) - 1, row)
            self.assertNotIn(self.KEPT, row["warnings"])
        for dz in (0.0, 1e-9):
            self.assertTouch(rows[dz])
        self.assertEqual(rows[0.0]["faces"], rows[1e-9]["faces"])
        self.assertPinned(rows, faces=False)

    # The models below were designed to reach X with a flag (cases b, e, g, the design note's
    # T-turns, T-refuses, T-wrongWay, T-refused); none does at any hole radius tried (0.25 to 5):
    # OCCT's raw result at their touch is valid, or the cut stays invalid. They pin the touch's
    # result to the result apart, which is what ops#1485 restores in X

    def testTurningChainAtATouchIsItsConstruction(self):
        # concaveRunEndingWhereItsChainTurnsConvex's 3-edge run, a hole r 1 touching the inner line's
        # round on the plate's top: Onshape's solid (1358.018700) less the hole's pi r^2 c, 14 faces
        # + the hole's wall, the tori as without the hole
        rows = self.child("turns", (0.0, 1e-5))
        for row in rows.values():
            self.assertSolid(row)
            self.assertAlmostEqual(row["volume"], 1358.018700 - math.pi * 1.5875, delta=2e-3)
            self.assertEqual(row["faces"], 15, row)
            self.assertEqual(len(row["tori"]), 2, row)
            for torus in row["tori"]:
                self.assertAlmostEqual(torus, 3.883267, delta=1e-5)
        self.assertTouch(rows[0.0])
        self.assertPinned(rows)

    def testTurningLineAloneAtATouchIsRefused(self):
        # The inner line alone, which every construction refuses: the turn's error at the touch as
        # apart (OCCT's result there is valid, so not way 2's case)
        rows = self.child("turnsLine", (0.0, 1e-5))
        for row in rows.values():
            self.assertIn("turns from concave to convex", row.get("error", ""), row)
        self.assertPinned(rows)

    def testRimOfAHundredSidesAtATouchRemovesTheRound(self):
        # VolumeSignTest's 100-gon rim, r 0.2, a hole r 1 touching the round 0.2 inside side 0: the
        # rim's round removes removed(100, 0.2) = 1.714405, or the volume sign's error
        from parttests.FilletFallbackTest import VolumeSignTest

        removed = VolumeSignTest.removed(100, 0.2)
        rows = self.child("wrongWay", (0.0, 1e-5))
        for row in rows.values():
            if "error" in row:
                self.assertIn("adds material", row["error"])
            else:
                self.assertSolid(row)
                self.assertAlmostEqual(row["base"] - row["volume"], removed, delta=1e-5)
        self.assertTouch(rows[0.0])
        self.assertPinned(rows)

    def testRoundOverANarrowStripAtATouchIsThePlainRound(self):
        # testRoundOverANarrowStripOntoADipIsThePlainRound's profile in a body, a hole r 2 through
        # the wall touching the round's contact at (0, 7.535541, 10): the plain round, the base with
        # the hole fused with the test's fill
        rows = self.child("refused", (0.0, 1e-5))
        for row in rows.values():
            self.assertSolid(row)
            self.assertAlmostEqual(
                row["volume"] - row["base"], row["expected"]["volume"] - row["base"], delta=1e-6
            )
            self.assertLess(row["symdiff"], 1e-6)
            self.assertEqual(row["faces"], row["expected"]["faces"], row)
        self.assertTouch(rows[0.0])
        self.assertPinned(rows)


class TestTouchDeclinedRunWarns(TestFilletTouchOnSpline):
    """ops#1485 section 5: the rolling ball declines a run whose contact the touch split, and says
    so once per such run, also where the fillet's other runs are corrected. The spline lid's block
    with the hole at the front's touch, its front and back lid edges rounded: two runs. The back's
    contact moves to the ball's; the front's stays OCCT's; one warning."""

    testTouchOnASplineContactIsCut = None
    testContactCorrectedWithoutTheHole = None

    @staticmethod
    def backEdge(body):
        return [
            e
            for e in body.Edges
            if len(e.Vertexes) == 2
            and all(abs(v.Point.y - 10) < 1e-7 and v.Point.z > 5 for v in e.Vertexes)
            and abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) > 1
        ]

    @staticmethod
    def backContact(shape):
        found = []
        for e in shape.Edges:
            points = [e.valueAt(e.FirstParameter + (e.LastParameter - e.FirstParameter) * t / 8) for t in range(9)]
            if (
                all(abs(p.y - 10) < 1e-6 and p.z > 10 for p in points)
                and abs(points[0].x - points[-1].x) > 1
                and "Line" not in e.Curve.TypeId
            ):
                found.append(e)
        return found

    def both(self, body):
        edges = self.lidEdge(body) + self.backEdge(body)
        self.assertEqual(len(edges), 2)
        return body.makeFillet(self.radius, edges)

    def consoleOutput(self, action):
        from PartDesignTests.TestNamingSolver import TestNamingSolver

        return TestNamingSolver.consoleOutput(self, action)

    def testDeclinedRunWarnsBesideACorrectedOne(self):
        old = os.environ.get("FREECAD_CH_ROLLINGBALL")
        os.environ["FREECAD_CH_ROLLINGBALL"] = "off"
        try:
            raw = self.both(self.block())
        finally:
            if old is None:
                del os.environ["FREECAD_CH_ROLLINGBALL"]
            else:
                os.environ["FREECAD_CH_ROLLINGBALL"] = old
        front, back = self.contact(raw), self.backContact(raw)
        self.assertEqual((len(front), len(back)), (1, 1))
        point, down = self.touchAt(front[0], 0.0)
        centre = point + down * self.hole
        made = []
        text = self.consoleOutput(lambda: made.append(self.both(self.block(V(centre.x, -10, centre.z)))))
        shape = made[0]
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(text.count("left as OCCT built it on one run"), 1, text)
        self.assertIn("a contact edge split at a vertex", text)
        # the back run is corrected: its contact leaves OCCT's
        corrected = self.backContact(shape)
        self.assertEqual(len(corrected), 1)
        moved = max(
            back[0].distToShape(
                Part.Vertex(
                    corrected[0].valueAt(
                        corrected[0].FirstParameter
                        + (corrected[0].LastParameter - corrected[0].FirstParameter) * t / 20
                    )
                )
            )[0]
            for t in range(21)
        )
        self.assertGreater(moved, 1e-3)
        # the front run stays OCCT's
        for piece in self.contact(shape):
            for t in range(9):
                p = piece.valueAt(piece.FirstParameter + (piece.LastParameter - piece.FirstParameter) * t / 8)
                self.assertLess(front[0].distToShape(Part.Vertex(p))[0], 1e-6)


if __name__ == "__main__":
    unittest.main()
