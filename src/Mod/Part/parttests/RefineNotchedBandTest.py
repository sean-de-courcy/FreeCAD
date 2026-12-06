# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine leaves a cylinder band notched up to its full end circle in its pieces (FreeCAD-CH
ops#1223 class T, ops#1297).

A pin of radius 5 and height 3 on Z is made of two sectors (fused, so its lateral is two faces on
one cylinder that meet along one line). A wedge cuts a notch into the lateral from the bottom: its
two plane sides contain one line through the point (5, 0, 3) of the top circle, so the notch's two
sides (ellipse arcs) rise from the bottom circle to meet the top circle there, at one vertex. The
sectors meet at angle 0 too, so the two lateral faces touch only at that vertex there.

The lateral's boundary is two closed loops that both go round the axis and share that vertex: the
top circle, and the bottom circle's arc with the notch's sides. As one face its boundary touches
itself at that vertex, with no seam edge across it; OCCT's booleans on such a face (on OCCT's own
too, where the notch is on the cylinder's seam) fail or come out invalid where a later tool touches
the vertex, and the merged faces refine built came out invalid or off in volume under a slab cut
across the band. Onshape has one face there; the refine keeps the two, as
ShapeUpgrade_UnifySameDomain does, and those booleans are right.

Expected, geometrically: the lateral stays two faces; the refined shape is valid with the unrefined
one's volume and area, and a box with a corner at the vertex cuts it as it cuts the unrefined shape.
With the notch's apex just below the top circle (the loops apart) the lateral is a band, one face.
The same for the pin placed off the axes, for a notch from the top meeting the bottom one's apex,
with blind holes through the band (each hole stays out of the faces, in its place), and for the
notched pin's shape as a bore in a block."""

import unittest

import FreeCAD as App
import Part

V = App.Vector

R = 5.0
H = 3.0
PLACED = App.Placement(V(5, -3, 2), App.Rotation(V(1, 1, 0), 30))


def relativelyEqual(a, b, tolerance=1e-6):
    return abs(a - b) <= tolerance * max(abs(a), abs(b), 1.0)


def wedge(k, s, drop=0.0):
    """The notch's tool: below the planes z = H - drop - k (R - x) -+ s y, a prism along the line
    of the two planes through (R, 0, H - drop) toward -X and down (slope k); far beyond the pin
    everywhere else."""
    width = 50.0
    length = 2 * R + H / k
    apex = V(R, 0, H - drop)
    down = V(-1, 0, -k)
    front = apex + V(1, 0, k)
    back = apex + down * length
    side1 = V(0, width, -s * width)
    side2 = V(0, -width, -s * width)

    def face(*points):
        return Part.Face(Part.makePolygon(list(points) + [points[0]]))

    shell = Part.Shell(
        [
            face(front, back, back + side1, front + side1),
            face(front, front + side2, back + side2, back),
            face(back, back + side2, back + side1),
            face(front, front + side1, front + side2),
            face(front + side1, back + side1, back + side2, front + side2),
        ]
    )
    solid = Part.Solid(shell)
    if solid.Volume < 0:
        solid.reverse()
    return solid


def pin(split):
    """The pin, its lateral in two faces: sectors 0 to `split` degrees and `split` to 360"""
    one = Part.makeCylinder(R, H, V(), V(0, 0, 1), split)
    two = Part.makeCylinder(R, H, V(), V(0, 0, 1), 360 - split)
    two.rotate(V(), V(0, 0, 1), split)
    return one.fuse(two)


def hole(angle):
    """A blind radial hole of radius 0.6 into the lateral at `angle` degrees, at half height"""
    tool = Part.makeCylinder(0.6, 2.0, V(R - 1.0, 0, H / 2), V(1, 0, 0))
    tool.rotate(V(), V(0, 0, 1), angle)
    return tool


def onLateral(angle, z):
    return App.Rotation(V(0, 0, 1), angle).multVec(V(R, 0, z))


def lateral(shape):
    return [
        f
        for f in shape.Faces
        if isinstance(f.Surface, Part.Cylinder) and abs(f.Surface.Radius - R) < 1e-7
    ]


class RefineNotchedBandTest(unittest.TestCase):
    def check(self, raw, faces):
        self.assertEqual(len(lateral(raw)), 2)
        refined = raw.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(lateral(refined)), faces)
        self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))
        self.assertTrue(relativelyEqual(refined.Area, raw.Area))
        self.assertTrue(
            relativelyEqual(sum(f.Area for f in lateral(refined)), sum(f.Area for f in lateral(raw)))
        )
        for face in lateral(refined):
            # every edge of the merged face is one of the shell's, shared with a neighbour (a
            # seam, with itself)
            for edge in face.Edges:
                users = [f for f in refined.Faces if any(edge.isSame(e) for e in f.Edges)]
                ends = edge.Vertexes[-1].Point - edge.Vertexes[0].Point
                seam = len(users) == 1 and ends.cross(face.Surface.Axis).Length < 1e-9
                self.assertTrue(len(users) == 2 or seam)
        return refined

    def testNotchUpToTheCircle(self):
        for split in (270, 90, 180):
            for k, s in ((1.5, 1.0), (1.0, 2.0)):
                with self.subTest(split=split, k=k, s=s):
                    refined = self.check(pin(split).cut(wedge(k, s)), 2)
                    # the top disc, the bottom disc with its notch, the wedge's two sides, the
                    # lateral's two pieces
                    self.assertEqual(len(refined.Faces), 6)

    def testCornerAtTheApex(self):
        # ops#1297: a box with a corner at the notch's apex, the vertex the two loops share, in
        # each of the eight ways round it, cuts the refined shape as it cuts the unrefined one
        apex = V(R, 0, H)
        for split in (270, 90):
            raw = pin(split).cut(wedge(1.5, 1.0))
            refined = raw.removeSplitter()
            for dx in (0, -2):
                for dy in (0, -2):
                    for dz in (0, -2):
                        with self.subTest(split=split, corner=(dx, dy, dz)):
                            box = Part.makeBox(2, 2, 2, apex + V(dx, dy, dz))
                            expected = raw.cut(box)
                            self.assertTrue(expected.isValid())
                            cut = refined.cut(box)
                            self.assertTrue(cut.isValid())
                            self.assertTrue(relativelyEqual(cut.Volume, expected.Volume, 1e-9))

    def testPlaced(self):
        raw = pin(270).cut(wedge(1.5, 1.0))
        raw.Placement = PLACED
        self.check(raw, 2)

    def testNotchBelowTheCircle(self):
        # the loops apart: a band between two wires round the axis, as before
        self.check(pin(270).cut(wedge(1.5, 1.0, drop=0.25)), 1)

    def testNotchesMeeting(self):
        # a notch from the bottom and one from the top, meeting at (R, 0, H / 2): the lateral is
        # one region still (round the back), pinched to that vertex; its two loops round the axis
        # (each circle's arc with its notch's sides) share it
        upper = wedge(1.5, 1.0, drop=H / 2)
        lower = upper.mirror(V(0, 0, H / 2), V(0, 0, 1))
        self.check(pin(270).cut(upper).cut(lower), 2)

    def testHoles(self):
        # one hole opposite the apex, one either side of it, three at once, none on the sectors'
        # line at `split`: each stays an inner wire of the piece it is in
        for angles in ((180,), (135,), (300,), (45, 180, 225)):
            for split in (270, 90):
                with self.subTest(angles=angles, split=split):
                    raw = pin(split).cut(wedge(1.5, 1.0))
                    for angle in angles:
                        raw = raw.cut(hole(angle))
                    refined = self.check(raw, 2)
                    pieces = lateral(refined)
                    self.assertEqual(sum(len(face.Wires) for face in pieces), 2 + len(angles))

                    def inside(point):
                        return any(face.isInside(point, 1e-7, True) for face in pieces)

                    for angle in angles:
                        self.assertFalse(inside(onLateral(angle, H / 2)))
                        self.assertTrue(inside(onLateral(angle + 12, H / 2)))
                    self.assertTrue(inside(onLateral(135, 0.3)))
                    self.assertFalse(inside(onLateral(0, 0.3)))

    def testBore(self):
        for split in (270, 90):
            with self.subTest(split=split):
                block = Part.makeBox(20, 20, H + 2, V(-10, -10, 0))
                raw = block.cut(pin(split).cut(wedge(1.5, 1.0)))
                refined = self.check(raw, 2)
                back = onLateral(180, H / 2)
                face = [f for f in lateral(refined) if f.isInside(back, 1e-7, True)][0]
                # the wall faces the axis: its normal at the back points to it
                u, v = face.Surface.parameter(back)
                normal = face.normalAt(u, v)
                self.assertGreater(normal.x, 0.99)

    def testConeFlattenedToItsCircle(self):
        # The known class T divergence on a cone (ops#1303 site U, u1; notes/refine-classes-1223.md):
        # a frustum widening upward from radius 5 to 10 over height 5, its lateral split on its seam
        # line (u = 0), cut by a plane parallel to the axis at x = -5, tangent to the radius-5
        # circle. The two hyperbolas the plane leaves meet at one vertex on that circle, so the
        # lateral's boundary touches itself there: the refine keeps its two faces, where Onshape
        # has one. With the plane 0.001 off the circle (no shared vertex) the lateral is one face.
        # Pinned to today's split: face-count debt (ops#1223; Sean's ruling via c909, ops#673
        # 7448296473: "Okay for now, goes as debt with the rest of the face number work").
        def flattened(x):
            cone = Part.makeCone(5, 10, 5)
            blade = Part.Face(
                Part.makePolygon([V(0, 0, -1), V(20, 0, -1), V(20, 0, 7), V(0, 0, 7), V(0, 0, -1)])
            )
            pieces = cone.generalFuse([blade])[0]
            kept = [
                f
                for f in pieces.Faces
                if not (
                    f.Surface.TypeId == "Part::GeomPlane"
                    and abs(abs(f.Surface.Axis.y) - 1) < 1e-9
                    and abs(f.Surface.Position.y) < 1e-9
                )
            ]
            split = Part.Solid(Part.Shell(kept))
            return split.cut(Part.makeBox(40, 40, 20, V(x - 40, -20, -5)))

        for x, faces in ((-5.0, 2), (-4.999, 1), (-5.001, 1)):
            with self.subTest(x=x):
                raw = flattened(x)
                self.assertTrue(raw.isValid())
                refined = raw.removeSplitter()
                self.assertTrue(refined.isValid())
                cones = [f for f in refined.Faces if f.Surface.TypeId == "Part::GeomCone"]
                self.assertEqual(len(cones), faces)
                self.assertTrue(relativelyEqual(refined.Volume, raw.Volume))
                self.assertTrue(relativelyEqual(refined.Area, raw.Area))


if __name__ == "__main__":
    unittest.main()
