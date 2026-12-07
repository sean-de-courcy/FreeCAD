# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: fork PR 646's migration of saved vertex references (ops#1374).

"""A TangentPlane on the crease's vertex of a mitred fillet corner: its origin and normal are the
round's, and its x axis is the round's u direction, which 646's round runs the other way from
OCCT's.

PR 646 mitres a vertex where two picked edges meet (Onshape's crease) where fork-2.0.0 built
OCCT's corner blend. A reference that 2.0.0 saved on a vertex of that corner binds again at the
saved point, with a Warning (ops#1374, `notes/sides-guard-3e-1374.md` section 10). The Mac's gate
measured one change beyond the binding: a TangentPlane on such a vertex comes back with the same
origin and normal and its x axis reversed (a 180 degree turn about the normal), from the round's
parametrization. This test pins that geometry, so the record's claim stays true.

Designed geometry (FilletNotchCrease's notch, `Compat/models_changes.py`): a gable slab x, y
-50..50, z -20 up to the eaves z 0 at y = +-50 and the ridge along x at z 2.5, fused with the
square peg |x| + |y| <= 10, z -5..40. The peg's corner X = (10, 0, 2.5) sits on the ridge: a
4-edge vertex where the picked edges p (X to (0, 10, 2)) and q (X to (0, -10, 2)) meet. A Part
Fillet of radius 5 on the 4 peg|roof edges mitres X. OCCT's round of p alone (no mitre: X has one
picked edge then) lies on the same carrier."""

import unittest

import FreeCAD as App
import Part

V = App.Vector
TOL = 1e-6
X = V(10, 0, 2.5)
P_END = V(0, 10, 2.0)


def notchShape():
    def profile(x):
        return [V(x, -50, -20), V(x, 50, -20), V(x, 50, 0), V(x, 0, 2.5), V(x, -50, 0)]

    a, b = profile(-50.0), profile(50.0)
    faces = [a, b] + [[a[k], a[(k + 1) % 5], b[(k + 1) % 5], b[k]] for k in range(5)]
    shell = Part.Shell([Part.Face(Part.makePolygon(f + [f[0]])) for f in faces])
    shell.sewShape()
    slab = Part.Solid(shell)
    if slab.Volume < 0:
        slab.reverse()
    square = [V(10, 0, -5), V(0, 10, -5), V(-10, 0, -5), V(0, -10, -5)]
    peg = Part.Face(Part.makePolygon(square + [square[0]])).extrude(V(0, 0, 45))
    return slab.fuse(peg).removeSplitter()


def picked(shape):
    return [
        i
        for i, edge in enumerate(shape.Edges)
        if all(abs(v.Point.x) + abs(v.Point.y) <= 10 + 1e-6 and -1e-6 <= v.Point.z < 39 for v in edge.Vertexes)
    ]


def roundOfP(shape):
    """The curved face along p: the one whose centre of mass is nearest p's midpoint"""
    middle = (X + P_END) * 0.5
    curved = [(i, f) for i, f in enumerate(shape.Faces) if not isinstance(f.Surface, Part.Plane)]
    return min(curved, key=lambda c: (c[1].CenterOfMass - middle).Length)


def frameAt(face, point):
    """The face's normal and unit u direction at `point`, which lies on its surface"""
    u, v = face.Surface.parameter(point)
    normal = face.normalAt(u, v)
    du = face.derivative1At(u, v)[0]
    du.normalize()
    return normal, du


class TestMitreMigration(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestMitreMigration")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def testTangentPlaneOnTheCreaseTurnsItsXAxis(self):
        notch = self.doc.addObject("Part::Feature", "Notch")
        notch.Shape = notchShape()
        edges = picked(notch.Shape)
        self.assertEqual(len(edges), 4)
        fillet = self.doc.addObject("Part::Fillet", "Fillet")
        fillet.Base = notch
        fillet.Edges = [(i + 1, 5.0, 5.0) for i in edges]
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        # The crease (646): 16 faces, OCCT's blends gave 18 (FilletNotchCrease)
        self.assertEqual(len(fillet.Shape.Faces), 16)
        index, crease = roundOfP(fillet.Shape)
        w = min(crease.Vertexes, key=lambda vertex: (vertex.Point - X).Length).Point
        vertexIndex = min(
            range(len(fillet.Shape.Vertexes)),
            key=lambda k: (fillet.Shape.Vertexes[k].Point - w).Length,
        )
        # OCCT's round of p alone, on the same carrier
        p = min(
            (notch.Shape.Edges[i] for i in edges),
            key=lambda e: (e.CenterOfMass - (X + P_END) * 0.5).Length,
        )
        _, blend = roundOfP(notch.Shape.makeFillet(5.0, [p]))
        self.assertLess(blend.distToShape(Part.Vertex(w))[0], TOL)
        normal, du = frameAt(crease, w)
        normalBefore, duBefore = frameAt(blend, w)
        self.assertAlmostEqual(normal.dot(normalBefore), 1.0, delta=TOL)
        self.assertAlmostEqual(du.dot(duBefore), -1.0, delta=TOL)
        # The TangentPlane on the crease's round and vertex: origin W, normal the round's, x axis
        # the round's u, the reverse of what OCCT's round gave
        plane = self.doc.addObject("Part::DatumPlane", "TangentPlane")
        plane.AttachmentSupport = [
            (fillet, "Face%d" % (index + 1)),
            (fillet, "Vertex%d" % (vertexIndex + 1)),
        ]
        plane.MapMode = "TangentPlane"
        self.doc.recompute()
        self.assertTrue(plane.isValid(), plane.getStatusString())
        rotation = plane.Placement.Rotation
        self.assertLess((plane.Placement.Base - w).Length, TOL)
        self.assertAlmostEqual(abs(rotation.multVec(V(0, 0, 1)).dot(normal)), 1.0, delta=TOL)
        self.assertAlmostEqual(rotation.multVec(V(1, 0, 0)).dot(du), 1.0, delta=TOL)
        self.assertAlmostEqual(rotation.multVec(V(1, 0, 0)).dot(duBefore), -1.0, delta=TOL)


if __name__ == "__main__":
    unittest.main()
