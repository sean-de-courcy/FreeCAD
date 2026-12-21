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


if __name__ == "__main__":
    unittest.main()
