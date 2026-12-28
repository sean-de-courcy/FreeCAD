# SPDX-License-Identifier: LGPL-2.1-or-later

"""A merged plane with holes is built directly, from its group's own edges, and goes into the shell
in place of its group, unsewn (FreeCAD-CH ops#1144, notes/refine-mesh40-speed.md).

On a body of 22940 faces two merged planes of about 5700 holes each took 265 s and 526 s through
ShapeFix_Face and its check, and sewing them back into the shell took 423 s; built directly, each
face takes a second, and the shell built in place has the same faces and edges as the sewn one.
Any guard that misses (another plane, an opposite normal, touching wires, an edge with no 3D curve,
an INTERNAL edge, the area or, with at most 100 wires, the shape check) sends the group down the
old path, as before.

`Part.refineCounters()` says which path ran: "direct n" below means its directPlaneFaces rose by n
across the refine, "old path" that it rose by 0. Every model is designed and every expected value
geometric."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector

PLATE_VOLUME = 100.0 * 100.0 * 10.0


def counters():
    c = Part.refineCounters()
    return c["directPlaneFaces"], c["sewnFaces"]


def refine(shape):
    """The refined shape, and how many plane faces went in directly and how many faces were sewn"""
    d0, s0 = counters()
    refined = shape.removeSplitter()
    d1, s1 = counters()
    return refined, d1 - d0, s1 - s0


def splitPlate(dz=0.0):
    """Two boxes 50 x 100 x 10 side by side, fused without refine (top, bottom, front and back are
    two faces each)"""
    left = Part.makeBox(50, 100, 10, V(0, 0, dz))
    right = Part.makeBox(50, 100, 10, V(50, 0, dz))
    return left.fuse(right)


def squarePockets(n, z=8.0, size=2.0, depth=2.0, x0=10.0, y0=10.0, pitch=4.0, avoid=50.0):
    """n x n blind square pockets from the top, none across x = avoid"""
    tools = []
    for i in range(n):
        for j in range(n):
            x = x0 + pitch * i
            if x >= avoid - size:
                x += 1  # past x = avoid: as RefinePlaneHolesTest's plate
            tools.append(Part.makeBox(size, size, depth, V(x, y0 + pitch * j, z)))
    return Part.makeCompound(tools)


def planeFaces(shape, axis, level):
    """The plane faces of the shape whose axis is along `axis` (x, y or z) at that level"""
    out = []
    for f in shape.Faces:
        if f.Surface.__class__.__name__ != "Plane":
            continue
        a = f.Surface.Axis
        comp = {"x": a.x, "y": a.y, "z": a.z}[axis]
        c = f.Vertexes[0].Point
        at = {"x": c.x, "y": c.y, "z": c.z}[axis]
        if abs(abs(comp) - 1) < 1e-9 and abs(at - level) < 1e-6:
            out.append(f)
    return out


def holed(outer, holes=()):
    """A plane face with holes, each hole running against the outer wire (cutHoles() leaves the
    holes as they are given)"""
    face = Part.makeFace([outer] + list(holes), "Part::FaceMakerBullseye")
    assert face.isValid()
    return face


def upsideDown():
    """A box 50 x 100 x 10 at the origin turned over: its top is its old bottom, a face whose plane
    axis points down"""
    box = Part.makeBox(50, 100, 10)
    box.rotate(V(25, 50, 5), V(1, 0, 0), 180)
    return box


def pointOn(face):
    """A point inside the face and the face's outward normal there"""
    pts, tris = face.tessellate(0.5)
    best = None
    for t in tris:
        a, b, c = (pts[k] for k in t)
        area = (b - a).cross(c - a).Length
        if best is None or area > best[0]:
            best = (area, (a + b + c) * (1.0 / 3.0))
    p = best[1]
    u, v = face.Surface.parameter(p)
    return p, face.normalAt(u, v)


class RefineDirectPlanesTest(unittest.TestCase):
    def assertSolid(self, shape, volume):
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * abs(volume) + 1e-6)

    def assertNormalsOut(self, solid):
        """Every face's normal points out of the solid: a point 1e-3 along it is outside"""
        for k, f in enumerate(solid.Faces):
            p, n = pointOn(f)
            self.assertFalse(solid.isInside(p + n * 1e-3, 1e-7, False), "face %d" % k)
            self.assertTrue(solid.isInside(p - n * 1e-3, 1e-7, False), "face %d" % k)

    def plateWithPockets(self, n=20):
        return splitPlate().cut(squarePockets(n))

    # 1
    def testAPlateWithFourHundredPocketsIsBuiltDirectly(self):
        cut = self.plateWithPockets()
        refined, direct, _ = refine(cut)
        self.assertEqual(direct, 1)
        self.assertSolid(refined, PLATE_VOLUME - 400 * 8)
        self.assertEqual(len(refined.Faces), 1 + 1 + 4 + 400 + 1600)
        top = planeFaces(refined, "z", 10)
        self.assertEqual(len(top), 1)
        self.assertEqual(len(top[0].Wires), 401)
        self.assertEqual(len(top[0].OuterWire.Edges), 4)
        self.assertTrue(all(w.isClosed() for w in top[0].Wires))
        self.assertTrue(top[0].isValid())
        self.assertAlmostEqual(top[0].Area, 100 * 100 - 400 * 4, delta=1e-6)

    # 2
    def testMirroredAndOtherFacesKeepTheirNormalsOut(self):
        cut = splitPlate().cut(squarePockets(3))
        mirrored = cut.mirror(V(0, 0, 0), V(1, 0, 0))
        refined, direct, _ = refine(mirrored)
        self.assertEqual(direct, 1)
        self.assertSolid(refined, PLATE_VOLUME - 9 * 8)
        self.assertNormalsOut(refined)
        # pockets in the bottom and in the front instead: those two merge directly
        bottom = squarePockets(3, z=0.0)
        front = Part.makeCompound(
            [Part.makeBox(2, 2, 2, V(10 + 4 * i, 0, 4)) for i in range(3)]
            + [Part.makeBox(2, 2, 2, V(60 + 4 * i, 0, 4)) for i in range(3)]
        )
        cut = splitPlate().cut(bottom).cut(front)
        refined, direct, _ = refine(cut)
        self.assertEqual(direct, 2)
        self.assertSolid(refined, PLATE_VOLUME - 15 * 8)
        self.assertNormalsOut(refined)

    # 3
    def testFacesWithOppositePlaneAxesAndOneOutwardNormalMergeDirectly(self):
        upside = upsideDown()
        normal = Part.makeBox(50, 100, 10, V(50, 0, 0))
        tools = [Part.makeBox(2, 2, 2, V(10, 10, 8)), Part.makeBox(2, 2, 2, V(70, 10, 8))]
        cut = upside.fuse(normal).cut(Part.makeCompound(tools))
        top = planeFaces(cut, "z", 10)
        self.assertEqual(len(top), 2)
        self.assertLess(top[0].Surface.Axis.z * top[1].Surface.Axis.z, 0)
        refined, direct, _ = refine(cut)
        self.assertGreaterEqual(direct, 1)
        self.assertEqual(len(planeFaces(refined, "z", 10)), 1)
        self.assertSolid(refined, PLATE_VOLUME - 2 * 8)
        self.assertNormalsOut(refined)

    def testAPlateAndItsMirrorImageMergeDirectly(self):
        """ops#1516: a mirrored plane is left-handed, so its face's normal is against the plane's axis.
        A holed plate 40 x 4 ny x 2 fused with its mirror image over one side: the top and the bottom,
        each a right- and a left-handed plane, merge directly, whichever comes first, below and above
        the 100 wires up to which the direct face gets the shape check. The merged face takes the first
        face's plane and orientation: all four kinds lead a group here, a reversed left-handed one too"""

        def kind(face):
            s = face.Surface
            return ("left" if s.normal(0, 0).dot(s.Axis) < 0 else "right", face.Orientation)

        leads = {
            ("plate", 0): ("right", "Reversed"),
            ("plate", 2): ("right", "Forward"),
            ("image", 0): ("left", "Forward"),
            ("image", 2): ("left", "Reversed"),
        }
        for ny in (4, 8):
            holes = [
                Part.makeBox(2, 2, 2, V(4 * i + 1, 4 * j + 1, 0)) for i in range(10) for j in range(ny)
            ]
            plate = Part.makeBox(40, 4 * ny, 2).cut(Part.makeCompound(holes))
            image = plate.mirror(V(0, 0, 0), V(1, 0, 0))
            count = 2 * len(holes)
            for name, first, second in (("plate", plate, image), ("image", image, plate)):
                with self.subTest(ny=ny, first=name):
                    fused = first.fuse(second)
                    refined, direct, _ = refine(fused)
                    self.assertEqual(direct, 2)
                    for z in (0, 2):
                        self.assertEqual(kind(planeFaces(fused, "z", z)[0]), leads[name, z])
                        self.assertEqual(kind(planeFaces(refined, "z", z)[0]), leads[name, z])
                    self.assertEqual(len(refined.Faces), 6 + 4 * count)
                    self.assertSolid(refined, (80 * 4 * ny - 4 * count) * 2)
                    top = planeFaces(refined, "z", 2)
                    self.assertEqual(len(top), 1)
                    self.assertEqual(len(top[0].Wires), 1 + count)
                    self.assertTrue(top[0].isValid())
                    self.assertAlmostEqual(top[0].Area, 80 * 4 * ny - 4 * count, delta=1e-6)
                    # the merged faces only: a point test per wall of every hole took four minutes
                    for z, out in ((0, -1), (2, 1)):
                        p, n = pointOn(planeFaces(refined, "z", z)[0])
                        self.assertAlmostEqual(n.z, out, delta=1e-9)
                        self.assertFalse(refined.isInside(p + n * 1e-3, 1e-7, False))
                        self.assertTrue(refined.isInside(p - n * 1e-3, 1e-7, False))

    def testAMirroredPlaneWithTheSameNormalMergesDirectly(self):
        """ops#1516: a right- and a left-handed plane, both faces forward, one normal and opposite axes: the
        axes alone read as opposite normals, and the pair went the old way. (Two opposite normals can't be
        shown here: Part.Shell() turns one of the faces.)"""

        def square(x0, y0, x1, y1):
            return Part.makePolygon([V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0), V(x0, y0, 0)])

        left = holed(square(0, 0, 50, 100), [square(10, 10, 20, 20)])
        right = holed(square(50, 0, 100, 100), [square(60, 10, 70, 20)])
        right = right.mirror(V(0, 0, 0), V(0, 0, 1)).Faces[0]
        shell = Part.Shell([left, right])
        faces = shell.Faces
        self.assertEqual([f.Orientation for f in faces], ["Forward", "Forward"])
        self.assertLess(faces[0].Surface.Axis.z * faces[1].Surface.Axis.z, -0.999)
        normal = pointOn(faces[0])[1]
        self.assertGreater(normal.dot(pointOn(faces[1])[1]), 0.999)
        refined, direct, _ = refine(shell)
        self.assertEqual(direct, 1)
        self.assertEqual(len(refined.Faces), 1)
        self.assertEqual(len(refined.Faces[0].Wires), 3)
        self.assertTrue(refined.isValid())
        self.assertAlmostEqual(refined.Area, 100 * 100 - 200, delta=1e-6)
        self.assertGreater(pointOn(refined.Faces[0])[1].dot(normal), 0.999)

    def touchingPlate(self):
        """A square pocket turned 45 degrees with a corner on the front side, and two pockets
        sharing one corner"""
        half = 2.0
        diamond = Part.Face(
            Part.makePolygon(
                [V(20, 0, 8), V(20 + half, half, 8), V(20, 2 * half, 8), V(20 - half, half, 8), V(20, 0, 8)]
            )
        ).extrude(V(0, 0, 2))
        corner = [Part.makeBox(2, 2, 2, V(70, 20, 8)), Part.makeBox(2, 2, 2, V(72, 22, 8))]
        volume = PLATE_VOLUME - 2 * half * half * 2 - 2 * 8
        return splitPlate().cut(diamond).cut(Part.makeCompound(corner)), volume

    # 4, 10
    def testTouchingWiresGoTheOldWay(self):
        cut, volume = self.touchingPlate()
        refined, direct, sewn = refine(cut)
        self.assertEqual(direct, 0)
        self.assertGreater(sewn, 0)
        self.assertLess(len(refined.Faces), len(cut.Faces))
        self.assertSolid(refined, volume)
        self.assertTrue(refined.Shells[0].isClosed())

    # 5
    def testAGroupWithAnInternalEdgeGoesTheOldWay(self):
        cut = splitPlate().cut(squarePockets(2))
        line = Part.LineSegment(V(30, 40, 10), V(35, 45, 10)).toShape()
        fused = cut.generalFuse([line])[0]
        solid = fused.Solids[0]
        top = planeFaces(solid, "z", 10)
        self.assertTrue(any(e.Orientation == "Internal" for f in top for e in f.Edges))
        refined, direct, _ = refine(solid)
        self.assertEqual(direct, 0)
        self.assertSolid(refined, PLATE_VOLUME - 4 * 8)

    # 6
    def testPlanesAndACylinderMergeInOnePass(self):
        r, h = 10.0, 5.0
        cyl = Part.makeCylinder(r, h, V(50, 50, 10))
        halves = [cyl.common(Part.makeBox(50, 100, 20)), cyl.common(Part.makeBox(50, 100, 20, V(50, 0, 0)))]
        body = splitPlate().fuse(halves).cut(squarePockets(2))
        self.assertGreaterEqual(len([f for f in body.Faces if f.Surface.__class__.__name__ == "Cylinder"]), 2)
        refined, direct, sewn = refine(body)
        self.assertEqual(direct, 1)
        self.assertGreater(sewn, 0)
        self.assertEqual(len([f for f in refined.Faces if f.Surface.__class__.__name__ == "Cylinder"]), 1)
        self.assertEqual(len(planeFaces(refined, "z", 10)), 1)
        self.assertEqual(len(planeFaces(refined, "z", 15)), 1)
        self.assertSolid(refined, PLATE_VOLUME - 4 * 8 + math.pi * r * r * h)

    # 7a
    def testTheMergedFaceTakesItsGroupsPlaceWithoutSewing(self):
        def square(x0, y0, x1, y1, z=0.0):
            return Part.makePolygon([V(x0, y0, z), V(x1, y0, z), V(x1, y1, z), V(x0, y1, z), V(x0, y0, z)])

        left = holed(square(0, 0, 50, 100), [square(10, 10, 20, 20)])
        right = holed(square(50, 0, 100, 100), [square(60, 10, 70, 20)])
        wall = Part.Face(Part.makePolygon([V(0, 0, 0), V(0, 100, 0), V(0, 100, 10), V(0, 0, 10), V(0, 0, 0)]))
        far = Part.Face(Part.makePolygon([V(100, 0, 0), V(100, 100, 0), V(100, 100, 10), V(100, 0, 10), V(100, 0, 0)]))
        shell = Part.Shell([wall, left, far, right])
        refined, direct, sewn = refine(shell)
        self.assertEqual(direct, 1)
        self.assertEqual(sewn, 0)
        self.assertEqual(len(refined.Faces), 3)
        self.assertAlmostEqual(refined.Faces[0].Area, wall.Area, delta=1e-9)
        self.assertAlmostEqual(refined.Faces[1].Area, 100 * 100 - 200, delta=1e-6)
        self.assertAlmostEqual(refined.Faces[2].Area, far.Area, delta=1e-9)
        again, _, _ = refine(shell)
        self.assertEqual([round(f.Area, 6) for f in again.Faces], [round(f.Area, 6) for f in refined.Faces])

    # 7b
    def testADirectAndAnOldPathGroupInOnePass(self):
        cut, volume = self.touchingPlate()
        cut = cut.cut(squarePockets(3, z=0.0))
        refined, direct, sewn = refine(cut)
        self.assertEqual(direct, 1)  # the bottom's pockets
        self.assertGreater(sewn, 0)  # the top's touching wires, the front, the back
        self.assertEqual(len(planeFaces(refined, "z", 0)), 1)
        self.assertEqual(len(planeFaces(refined, "z", 10)), 1)
        self.assertSolid(refined, volume - 9 * 8)
        self.assertNormalsOut(refined)

    # 8
    def testNamesOnTheMergedFaceHold(self):
        """A Body: a pad 50 x 100 x 10, three pockets in it, a pad beside it whose refine merges the
        top (directly); a boss sketched on the merged top, a fillet on the top's front edge. Then
        the pockets deeper: every feature recomputes, none with a broken reference"""
        doc = App.newDocument("RefineDirectNames")
        try:
            body = doc.addObject("PartDesign::Body", "Body")
            xy = [o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane"][0]

            def sketch(name, rects, support=None, z=0.0):
                sk = body.newObject("Sketcher::SketchObject", name)
                sk.AttachmentSupport = support or (xy, [""])
                sk.MapMode = "FlatFace"
                if support is None:
                    sk.AttachmentOffset = App.Placement(V(0, 0, z), App.Rotation())
                for x0, y0, x1, y1 in rects:
                    p = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
                    for i in range(4):
                        sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
                return sk

            pad1 = body.newObject("PartDesign::Pad", "Pad1")
            pad1.Profile = sketch("S1", [(0, 0, 50, 100)])
            pad1.Length = 10
            pad1.Refine = False
            pocket = body.newObject("PartDesign::Pocket", "Pocket")
            pocket.Profile = sketch("S2", [(10, 10, 12, 12), (20, 10, 22, 12), (30, 10, 32, 12)], z=10)
            pocket.Length = 2
            pocket.Refine = False
            pad2 = body.newObject("PartDesign::Pad", "Pad2")
            pad2.Profile = sketch("S3", [(50, 0, 100, 100)])
            pad2.Length = 10
            pad2.Refine = True
            d0, _ = counters()
            doc.recompute()
            self.assertGreaterEqual(counters()[0] - d0, 1)
            tops = [k for k, f in enumerate(pad2.Shape.Faces) if f.Surface.__class__.__name__ == "Plane"
                    and abs(f.Surface.Axis.z) > 0.999 and abs(f.Vertexes[0].Point.z - 10) < 1e-6]
            self.assertEqual(len(tops), 1)
            boss = body.newObject("PartDesign::Pad", "Boss")
            boss.Profile = sketch("S4", [(60, 60, 70, 70)], support=(pad2, ["Face%d" % (tops[0] + 1)]))
            boss.Length = 3
            doc.recompute()
            front = [k for k, e in enumerate(boss.Shape.Edges) if abs(e.Length - 100) < 1e-6
                     and all(abs(v.Point.y) < 1e-6 and abs(v.Point.z - 10) < 1e-6 for v in e.Vertexes)]
            self.assertEqual(len(front), 1)
            fillet = body.newObject("PartDesign::Fillet", "Fillet")
            fillet.Base = (boss, ["Edge%d" % (front[0] + 1)])
            fillet.Radius = 1
            doc.recompute()
            for o in (pad2, boss, fillet):
                self.assertTrue(o.isValid(), o.Name)
            volume = fillet.Shape.Volume
            pocket.Length = 3
            doc.recompute()
            for o in (pad2, boss, fillet):
                self.assertTrue(o.isValid(), o.Name)
            self.assertAlmostEqual(fillet.Shape.Volume, volume - 3 * 4, delta=1e-6)
        finally:
            App.closeDocument(doc.Name)

    # 9
    def testAReversedALocatedAndAReversedFirstFaceShell(self):
        cut = splitPlate().cut(squarePockets(3))
        shell = cut.Shells[0]
        plain, direct, _ = refine(shell)
        self.assertEqual(direct, 1)
        plainSolid = Part.Solid(plain)
        self.assertAlmostEqual(plainSolid.Volume, PLATE_VOLUME - 72, delta=1e-6)

        reversed_, direct, _ = refine(shell.reversed())
        self.assertEqual(direct, 1)
        # the shell's own signed volume: Part.Solid() would turn the shell outward
        self.assertAlmostEqual(reversed_.Volume, -(PLATE_VOLUME - 72), delta=1e-6)
        self.assertEqual(reversed_.Orientation, "Forward")
        self.assertNormalsOut(Part.Solid(reversed_.reversed()))

        moved = shell.copy()
        moved.Placement = App.Placement(V(5, 7, 11), App.Rotation(V(0, 0, 1), 30))
        located, direct, _ = refine(moved)
        self.assertEqual(direct, 1)
        solid = Part.Solid(located)
        self.assertAlmostEqual(solid.Volume, PLATE_VOLUME - 72, delta=1e-6)
        expected = moved.Placement.multVec(plainSolid.CenterOfMass)
        self.assertLess((solid.CenterOfMass - expected).Length, 1e-6)
        self.assertNormalsOut(solid)

        # the group's first face REVERSED in the shell: a box made upside down on the left
        upside = upsideDown()
        normal = Part.makeBox(50, 100, 10, V(50, 0, 0))
        cut = upside.fuse(normal).cut(squarePockets(3))
        refined, direct, _ = refine(cut)
        self.assertGreaterEqual(direct, 1)
        self.assertSolid(refined, PLATE_VOLUME - 72)
        self.assertNormalsOut(refined)

    # 11
    def testAPlaneTiltedWithinPlanesEqualsToleranceGoesTheOldWay(self):
        def poly(pts):
            return Part.makePolygon([V(*p) for p in pts + [pts[0]]])

        flat = holed(poly([(900, 0, 10), (1000, 0, 10), (1000, 100, 10), (900, 100, 10)]),
                     [poly([(920, 20, 10), (930, 20, 10), (930, 30, 10), (920, 30, 10)])])
        tilted = Part.Plane(V(0, 0, 10), V(0.9e-7, 0, 1))

        def onTilt(x, y):
            return (x, y, tilted.value(*tilted.parameter(V(x, y, 10))).z)

        outer = poly([(1000, 0, 10), onTilt(1100, 0), onTilt(1100, 100), (1000, 100, 10)])
        hole = poly([onTilt(1020, 20), onTilt(1030, 20), onTilt(1030, 30), onTilt(1020, 30)])
        other = Part.Face(tilted, [outer, hole.reversed()])
        other.fix(1e-3, 1e-3, 1e-3)
        shell = Part.Shell([flat, other])
        refined, direct, _ = refine(shell)
        self.assertEqual(direct, 0)
        self.assertAlmostEqual(refined.Area, 2 * 100 * 100 - 200, delta=1e-2)

    # 12a
    def testAnArcAcrossTheSplitStaysOneEdgeOnTheDirectFace(self):
        arc = Part.Arc(V(0, 0, 0), V(50, -10, 0), V(100, 0, 0)).toShape()
        profile = Part.Wire([arc, Part.makeLine(V(100, 0, 0), V(100, 100, 0)),
                             Part.makeLine(V(100, 100, 0), V(0, 100, 0)), Part.makeLine(V(0, 100, 0), V(0, 0, 0))])
        prism = Part.Face(profile).extrude(V(0, 0, 10))
        left = prism.common(Part.makeBox(50, 200, 20, V(0, -50, -5)))
        right = prism.common(Part.makeBox(50, 200, 20, V(50, -50, -5)))
        cut = left.fuse(right).cut(squarePockets(3))
        refined, direct, _ = refine(cut)
        self.assertEqual(direct, 1)
        self.assertSolid(refined, prism.Volume - 72)
        top = planeFaces(refined, "z", 10)
        self.assertEqual(len(top), 1)
        self.assertEqual(len(top[0].OuterWire.Edges), 5)  # today's: the arc's halves stay apart (conic edges are not fused)
        # a two-span B-spline instead: valid, direct
        spline = Part.BSplineCurve()
        spline.interpolate([V(0, 0, 0), V(25, -6, 0), V(50, -8, 0), V(75, -5, 0), V(100, 0, 0)])
        profile = Part.Wire([spline.toShape(), Part.makeLine(V(100, 0, 0), V(100, 100, 0)),
                             Part.makeLine(V(100, 100, 0), V(0, 100, 0)), Part.makeLine(V(0, 100, 0), V(0, 0, 0))])
        prism = Part.Face(profile).extrude(V(0, 0, 10))
        left = prism.common(Part.makeBox(50, 200, 20, V(0, -50, -5)))
        right = prism.common(Part.makeBox(50, 200, 20, V(50, -50, -5)))
        cut = left.fuse(right).cut(squarePockets(3))
        refined, direct, _ = refine(cut)
        self.assertEqual(direct, 1)
        self.assertSolid(refined, prism.Volume - 72)

    # 12b
    def testARoundPocketAcrossTheSplit(self):
        r1, r2 = 5.0, 3.0
        tools = [Part.makeCylinder(r1, 2, V(50, 50, 8)), Part.makeCylinder(r2, 2, V(20, 50, 8))]
        cut = splitPlate().cut(Part.makeCompound(tools))
        refined, direct, _ = refine(cut)
        self.assertEqual(direct, 1)
        top = planeFaces(refined, "z", 10)
        self.assertEqual(len(top), 1)
        self.assertEqual(len(top[0].Wires), 3)
        self.assertSolid(refined, PLATE_VOLUME - math.pi * (r1 * r1 + r2 * r2) * 2)
        self.assertEqual(sorted(len(w.Edges) for w in top[0].Wires), HOLE_EDGES_12B)

    # 13
    def testTheInputIsLeftAsItWas(self):
        cut = splitPlate().cut(squarePockets(3))

        def state(shape):
            out = []
            for e in shape.Edges:
                n = 0
                while True:
                    try:
                        e.curveOnSurface(n)
                    except Exception:
                        break
                    n += 1
                    if n > 8:
                        break
                out.append((round(e.Tolerance, 12), n))
            return out

        before = state(cut)
        refined, direct, _ = refine(cut)
        self.assertEqual(direct, 1)
        self.assertEqual(state(cut), before)
        self.assertTrue(cut.isValid())

    # 14
    def testAGeometricTouchWithoutSharedTopologyGetsTheCheck(self):
        def poly(pts):
            return Part.makePolygon([V(x, y, 0) for x, y in pts + [pts[0]]])

        g = 5e-8
        plane = Part.Plane()
        left = Part.Face(plane, [poly([(0, 0), (50, 0), (50, 100), (0, 100)]), poly([(40, 45), (50 - g / 2, 50), (40, 55)]).reversed()])
        right = Part.Face(plane, [poly([(50, 0), (100, 0), (100, 100), (50, 100)]),
                                  poly([(50 + g / 2, 40), (60, 40), (60, 60), (50 + g / 2, 60)]).reversed()])
        for f in (left, right):
            self.assertAlmostEqual(f.Area, 5000 - (50 if f is left else 200), delta=1e-4)
        shell = Part.Shell([left, right])
        refined, direct, _ = refine(shell)
        self.assertEqual(direct, 0)
        # today's result (integration b9ea381403, the old path unchanged): 9950, the square hole lost
        # where the wires touch; the direct path changes nothing here
        self.assertAlmostEqual(refined.Area, TOUCH_AREA_14, delta=1e-4)

    # 15
    def testABoundaryEdgeWithNoCurveGoesTheOldWay(self):
        """An open shell of two squares with a hole each; the left one's edge on x = 0 has only its
        curve on the plane (its 3D curve taken out of the BRep text)"""

        def poly(pts):
            return Part.makePolygon([V(x, y, 0) for x, y in pts + [pts[0]]])

        left = holed(poly([(0, 0), (50, 0), (50, 100), (0, 100)]), [poly([(10, 10), (20, 10), (20, 20), (10, 20)])])
        right = holed(poly([(50, 0), (100, 0), (100, 100), (50, 100)]), [poly([(60, 10), (70, 10), (70, 20), (60, 20)])])
        shell = Part.Shell([left, right])
        stripped = withoutCurve3d(shell, lambda p, d: abs(p.x) < 1e-9 and abs(d.x) < 1e-9 and abs(p.z) < 1e-9)
        self.assertEqual(sum(1 for e in stripped.Edges if not hasCurve3d(e)), 1)
        # today's result (integration b9ea381403): the refine of this shell fails, as it does here
        d0, _ = counters()
        with self.assertRaises(Part.OCCError):
            stripped.removeSplitter()
        self.assertEqual(counters()[0], d0)

    # 16
    def testASolidWithACavity(self):
        """A box 100 with a void 40 x 40 x 40 made of two boxes side by side (its floor at z 30 is
        two faces), two pockets into the floor; with the boss, a cylinder standing on the floor
        across the split, in two halves"""

        def cavityBody(boss):
            outer = Part.makeBox(100, 100, 100)
            void = Part.makeCompound([Part.makeBox(20, 40, 40, V(30, 30, 30)), Part.makeBox(20, 40, 40, V(50, 30, 30))])
            body = outer.cut(void)
            body = body.cut(Part.makeCompound([Part.makeBox(2, 2, 2, V(35, 40, 28)), Part.makeBox(2, 2, 2, V(60, 40, 28))]))
            volume = 100**3 - 40**3 - 2 * 8
            if boss:
                cyl = Part.makeCylinder(5, 5, V(50, 60, 30))
                halves = [cyl.common(Part.makeBox(20, 40, 10, V(30, 30, 30))), cyl.common(Part.makeBox(20, 40, 10, V(50, 30, 30)))]
                body = body.fuse(halves)
                volume += math.pi * 25 * 5
            return body, volume

        for boss in (False, True):
            body, volume = cavityBody(boss)
            self.assertEqual(len(planeFaces(body, "z", 30)), 2 if not boss else 2)
            for asCompound in (False, True):
                with self.subTest(boss=boss, compound=asCompound):
                    shape = Part.makeCompound([body]) if asCompound else body
                    refined, direct, sewn = refine(shape)
                    self.assertGreaterEqual(direct, 1)
                    solid = refined.Solids[0]
                    self.assertTrue(solid.isValid())
                    self.assertAlmostEqual(solid.Volume, volume, delta=1e-6 * volume)
                    self.assertFalse(solid.isInside(V(50, 50, 50), 1e-7, True))
                    self.assertTrue(solid.isInside(V(10, 10, 10), 1e-7, True))
                    self.assertEqual(len(planeFaces(solid, "z", 30)), 1)

    # 17
    def testOppositeOutwardNormalsOnOnePlaneGoTheOldWay(self):
        lower = Part.makeBox(50, 50, 10)
        upper = Part.makeBox(50, 50, 10, V(50, 50, 10))
        # pockets so the group has holes: the top of the lower box and the bottom of the upper
        tools = [Part.makeBox(2, 2, 2, V(10, 10, 8)), Part.makeBox(2, 2, 2, V(60, 60, 10))]
        shape = lower.cut(tools[0]).fuse(upper.cut(tools[1]))
        z10 = planeFaces(shape, "z", 10)
        self.assertEqual(len(z10), 2)
        refined, direct, _ = refine(shape)
        self.assertEqual(direct, 0)
        self.assertAlmostEqual(refined.Volume, shape.Volume, delta=1e-6)

    # 18
    def testAnEdgeUsedTwiceByOneFaceCancels(self):
        def poly(pts):
            return Part.makePolygon([V(x, y, 0) for x, y in pts + [pts[0]]])

        # the left face: its outer square and a hole, joined by a bridge edge used twice
        outer = [V(0, 0, 0), V(50, 0, 0), V(50, 100, 0), V(0, 100, 0)]
        hole = [V(20, 40, 0), V(20, 60, 0), V(30, 60, 0), V(30, 40, 0)]
        edges = []
        for k in range(4):
            edges.append(Part.makeLine(outer[k], outer[(k + 1) % 4]))
        bridge = Part.makeLine(V(0, 0, 0), hole[0])
        hedges = [Part.makeLine(hole[k], hole[(k + 1) % 4]) for k in range(4)]
        wire = Part.Wire(edges[:] + [bridge] + hedges + [bridge.reversed()])
        left = Part.Face(Part.Plane(), wire)
        left.fix(1e-7, 1e-7, 1e-7)
        right = holed(poly([(50, 0), (100, 0), (100, 100), (50, 100)]), [poly([(60, 40), (70, 40), (70, 60), (60, 60)])])
        self.assertAlmostEqual(left.Area, 5000 - 200, delta=1e-6)
        shell = Part.Shell([left, right])
        refined, direct, _ = refine(shell)
        self.assertEqual(direct, 1)
        self.assertEqual(len(refined.Faces), 1)
        self.assertEqual(len(refined.Faces[0].Wires), 3)
        self.assertAlmostEqual(refined.Area, 100 * 100 - 200 - 200, delta=1e-6)
        self.assertTrue(refined.isValid())

    # 19
    def testAnOpenShellAndTheTwoFaceShell(self):
        def poly(pts, z=0.0):
            return Part.makePolygon([V(x, y, z) for x, y in pts + [pts[0]]])

        left = holed(poly([(0, 0), (50, 0), (50, 100), (0, 100)]), [poly([(10, 10), (20, 10), (20, 20), (10, 20)])])
        right = Part.Face(poly([(50, 0), (100, 0), (100, 100), (50, 100)]))
        shell = Part.Shell([left, right])
        refined, direct, _ = refine(shell)
        self.assertEqual(direct, 1)
        self.assertEqual(len(refined.Faces), 1)
        self.assertEqual(refined.isClosed(), shell.isClosed())
        self.assertAlmostEqual(refined.Area, 100 * 100 - 100, delta=1e-6)

        cut = splitPlate().cut(squarePockets(3))
        openBox = Part.Shell([f for f in cut.Faces if not planeFaces(Part.Compound([f]), "z", 0)])
        self.assertFalse(openBox.isClosed())
        refined, direct, _ = refine(openBox)
        self.assertEqual(direct, 1)
        self.assertFalse(refined.isClosed())
        self.assertEqual(len(planeFaces(refined, "z", 10)), 1)
        self.assertAlmostEqual(refined.Area, openBox.Area, delta=1e-6)

    # 20
    def testUnequalTolerancesTakeTheLargest(self):
        cut = splitPlate().cut(squarePockets(3))
        top = planeFaces(cut, "z", 10)
        second = top[1]
        second.fixTolerance(1e-6, Part.Vertex)
        refined, direct, _ = refine(cut)
        self.assertEqual(direct, 1)
        self.assertTrue(refined.isValid())
        merged = planeFaces(refined, "z", 10)[0]
        self.assertGreaterEqual(merged.Tolerance + 1e-15, max(f.Tolerance for f in top))

    # 21
    def testAComplementProbe(self):
        def poly(pts):
            return Part.makePolygon([V(x, y, 0) for x, y in pts + [pts[0]]])

        # a frame 0..100 split at x = 50, its hole 5..95 x 5..95: the hole is larger than the frame
        left = Part.Face(poly([(0, 0), (50, 0), (50, 5), (5, 5), (5, 95), (50, 95), (50, 100), (0, 100)]))
        right = Part.Face(poly([(50, 0), (100, 0), (100, 100), (50, 100), (50, 95), (95, 95), (95, 5), (50, 5)]))
        shell = Part.Shell([left, right])
        refined, direct, _ = refine(shell)
        self.assertEqual(direct, 1)
        self.assertEqual(len(refined.Faces), 1)
        self.assertAlmostEqual(refined.Area, 100 * 100 - 90 * 90, delta=1e-6)
        p, n = pointOn(refined.Faces[0])
        self.assertGreater(n.z, 0)


def hasCurve3d(edge):
    try:
        return edge.Curve is not None
    except Exception:
        return False


def withoutCurve3d(shape, which):
    """The shape read back from its BRep text with the 3D curve of the edges on the line `which`
    (a test on the line's point and direction) taken out"""
    text = shape.exportBrepToString()
    lines = text.split("\n")
    start = next(k for k, l in enumerate(lines) if l.startswith("Curves "))
    count = int(lines[start].split()[1])
    chosen = set()
    for k in range(count):
        f = lines[start + 1 + k].split()
        if f[0] == "1":  # a line: point, direction
            p = V(*map(float, f[1:4]))
            d = V(*map(float, f[4:7]))
            if which(p, d):
                chosen.add(k + 1)
    shapes = next(k for k, l in enumerate(lines) if l.startswith("TShapes "))
    out = lines[:shapes]
    for l in lines[shapes:]:
        f = l.split()
        if len(f) == 5 and f[0] == "1" and int(f[1]) in chosen:
            continue
        out.append(l)
    result = Part.Shape()
    result.importBrepFromString("\n".join(out))
    return result


TOUCH_AREA_14 = 100 * 100 - 50  # today's
# the whole circle, the split one (one edge since ops#1428: whole circles in pieces on a merged face are fused;
# integration b9ea381403 had 3), the outer wire
HOLE_EDGES_12B = [1, 1, 4]


if __name__ == "__main__":
    unittest.main()
