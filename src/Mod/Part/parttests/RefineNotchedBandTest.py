# SPDX-License-Identifier: LGPL-2.1-or-later

"""Refine merges a cylinder band notched up to its full end circle (FreeCAD-CH ops#1223, class T).

A pin of radius 5 and height 3 on Z is made of two sectors (fused, so its lateral is two faces on
one cylinder that meet along one line). A wedge cuts a notch into the lateral from the bottom: its
two plane sides contain one line through the point (5, 0, 3) of the top circle, so the notch's two
sides (ellipse arcs) rise from the bottom circle to meet the top circle there, at one vertex. The
sectors meet at angle 0 too, so the two lateral faces touch only at that vertex there.

The lateral's boundary is two closed loops that both go round the axis and share that vertex: the
top circle, and the bottom circle's arc with the notch's sides. Refine built a band from the two as
two wires: an invalid face with no area, so the lateral stayed in two faces.

Expected, geometrically: the lateral, one connected region of one cylinder, is one face; the refined
shape is valid with the unrefined one's volume and area. The same for the notch's apex just below
the top circle (the loops apart: a band, built before too), for the pin placed off the axes, and for
a notch from the top meeting the bottom one's apex (the lateral pinched to a vertex there). With
blind holes through the band (inner wires of the merged face) each hole stays out of the face, in
its place; the notched pin's shape as a bore in a block (the group Reversed) merges the same way."""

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
                    refined = self.check(pin(split).cut(wedge(k, s)), 1)
                    # the top disc, the bottom disc with its notch, the wedge's two sides
                    self.assertEqual(len(refined.Faces), 5)

    def testPlaced(self):
        raw = pin(270).cut(wedge(1.5, 1.0))
        raw.Placement = PLACED
        self.check(raw, 1)

    def testNotchBelowTheCircle(self):
        # the loops apart: a band between two wires round the axis, as before
        self.check(pin(270).cut(wedge(1.5, 1.0, drop=0.25)), 1)

    def testNotchesMeeting(self):
        # a notch from the bottom and one from the top, meeting at (R, 0, H / 2): the lateral is
        # one region still (round the back), pinched to that vertex; its two loops round the axis
        # (each circle's arc with its notch's sides) share it
        upper = wedge(1.5, 1.0, drop=H / 2)
        lower = upper.mirror(V(0, 0, H / 2), V(0, 0, 1))
        self.check(pin(270).cut(upper).cut(lower), 1)

    def testHoles(self):
        # one hole opposite the apex, one either side of it, three at once. Not on the sectors'
        # line at `split`: a hole across it, where the merged face's surface (a copy of one
        # sector's) has its u 0, comes out 6e-7 of the area off the group's (its edges are
        # approximated), past the area check: the group stays two faces, as before
        for angles in ((180,), (135,), (300,), (45, 180, 225)):
            for split in (270, 90):
                with self.subTest(angles=angles, split=split):
                    raw = pin(split).cut(wedge(1.5, 1.0))
                    for angle in angles:
                        raw = raw.cut(hole(angle))
                    refined = self.check(raw, 1)
                    face = lateral(refined)[0]
                    self.assertEqual(len(face.Wires), 1 + len(angles))
                    for angle in angles:
                        self.assertFalse(face.isInside(onLateral(angle, H / 2), 1e-7, True))
                        self.assertTrue(face.isInside(onLateral(angle + 12, H / 2), 1e-7, True))
                    self.assertTrue(face.isInside(onLateral(135, 0.3), 1e-7, True))
                    self.assertFalse(face.isInside(onLateral(0, 0.3), 1e-7, True))

    def testBore(self):
        for split in (270, 90):
            with self.subTest(split=split):
                block = Part.makeBox(20, 20, H + 2, V(-10, -10, 0))
                raw = block.cut(pin(split).cut(wedge(1.5, 1.0)))
                refined = self.check(raw, 1)
                face = lateral(refined)[0]
                # the wall faces the axis: its normal at the back points to it
                u, v = face.Surface.parameter(onLateral(180, H / 2))
                normal = face.normalAt(u, v)
                self.assertGreater(normal.x, 0.99)


if __name__ == "__main__":
    unittest.main()
