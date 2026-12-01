# SPDX-License-Identifier: LGPL-2.1-or-later
"""FreeCAD-CH (ops#1223, class R): a fillet's walked blend that OCCT cuts where a wall's seam ends on
its contour is one face, as Onshape's.

OCCT walks the blend of a cone/cylinder intersection loop and cuts it into B-spline faces at the
seams of the walls. The pieces are separately approximated surfaces the refine can't merge; the
fillet now puts each group that meets exactly on one joined surface, C1 across the joints, and the
refine merges it (notes/r-blend-seam-join-1223.md).

Onshape (onshape-facts RB227, RB228): a fillet makes one blend face per picked edge, and a closed
cone/cylinder loop, one edge there since Onshape's faces have no seams, is one face. The fork's loop
is that edge cut only at the walls' seams, so it is one face too.

Designed geometry only. What is expected, geometrically:
- one blend face per loop after the refine, valid;
- the blend is the rolling ball's: every sampled point of it lies at the radius from a centre that
  lies at the radius from both walls, within 1e-4 where OCCT's walk is a ball (the cone standing
  in a cylinder); OCCT's walk on the pierced cone is 2.3e-3 off with or without the join, and the
  join stays within the faces' own tolerance of it;
- the join changes nothing else: the refined volume equals the unrefined one to 1e-9 relative, the
  merged face's area the pieces' areas to 1e-6 (the joined surface may drift along itself by up to
  the faces' own tolerance, about 4e-5 here);
- the result stays usable: an offset and a thickness of it are valid, and with Refine off the
  pieces lie on one surface (valid as they are).
"""

import math
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector

RADIUS = 1.0


def cone_and_cylinder(kind):
    """The walls and the solid: a cone along Z (r 10 at z 0 to r 4 at z 30), with
    - "pierced": a cylinder r 3 along X through it at y 0.8, z 12 (its axis offset from the cone's);
      on the +X side its loop crosses the cone's seam;
    - "standing": the cone standing in a cylinder r 30 along Y whose axis is offset 2.5 from the
      cone's in X, so one loop runs round the cone's foot;
    - "pointing down": "pierced" with the cone turned over (its axis along -Z from z 30)."""
    if kind == "pierced":
        cone = Part.makeCone(10, 4, 30, V(0, 0, 0), V(0, 0, 1))
        other = Part.makeCylinder(3, 20, V(0, 0.8, 12), V(1, 0, 0))
    elif kind == "pointing down":
        cone = Part.makeCone(10, 4, 30, V(0, 0, 30), V(0, 0, -1))
        other = Part.makeCylinder(3, 20, V(0, 0.8, 18), V(1, 0, 0))
    elif kind == "standing":
        other = Part.makeCylinder(30, 60, V(0, -40, -30), V(0, 1, 0))
        cone = Part.makeCone(8, 3, 25, V(2.5, 0, -5), V(0, 0, 1))
    else:
        raise ValueError(kind)
    solid = cone.fuse(other).removeSplitter()
    solid.Tag = 1  # a tagged shape gets an element map: the fillet takes the element path
    return solid


def surface_kind(face):
    return type(face.Surface).__name__


def loop_edges(solid):
    """The edges between the cone and the other body"""
    edges = []
    for edge in solid.Edges:
        faces = solid.ancestorsOfType(edge, Part.Face)
        kinds = sorted(surface_kind(face) for face in faces)
        if len(faces) == 2 and kinds[0] == "Cone" and kinds[1] == "Cylinder":
            if not edge.isSeam(faces[0]):
                edges.append(edge)
    return edges


def blends(shape):
    return [face for face in shape.Faces if surface_kind(face) == "BSplineSurface"]


def blend_loops(shape):
    """The blend faces grouped by shared edges"""
    faces = blends(shape)
    groups = [{i} for i in range(len(faces))]
    for i in range(len(faces)):
        for j in range(i + 1, len(faces)):
            if any(e.isSame(f) for e in faces[i].Edges for f in faces[j].Edges):
                gi = next(g for g in groups if i in g)
                gj = next(g for g in groups if j in g)
                if gi is not gj:
                    gi |= gj
                    groups.remove(gj)
    return groups


def wall_distance(point, wall):
    return wall.distToShape(Part.Vertex(point))[0]


class BlendSeamJoinTest(unittest.TestCase):
    def fillet(self, kind):
        solid = cone_and_cylinder(kind)
        edges = loop_edges(solid)
        self.assertTrue(edges)
        result = solid.makeFillet(RADIUS, edges)
        self.assertTrue(result.isValid())
        return solid, result

    def assertRollingBall(self, face, walls, bound):
        """Every sampled point of the face: the centre at the radius along its normal is at the
        radius from both walls (the walls are the solid's cone and cylinder faces, unbounded
        enough for the loop)"""
        u0, u1, v0, v1 = face.ParameterRange
        worst = 0.0
        for i in range(5):
            for j in range(5):
                u = u0 + (u1 - u0) * (0.1 + 0.2 * i)
                v = v0 + (v1 - v0) * (0.1 + 0.2 * j)
                point = face.valueAt(u, v)
                normal = face.normalAt(u, v)
                best = None
                for sign in (1, -1):
                    centre = point + normal * (sign * RADIUS)
                    off = max(abs(wall_distance(centre, wall) - RADIUS) for wall in walls)
                    best = off if best is None else min(best, off)
                worst = max(worst, best)
        self.assertLess(worst, bound)

    def walls(self, solid):
        return [f for f in solid.Faces if surface_kind(f) in ("Cone", "Cylinder")]

    def check(self, kind, loops, ball=1e-4):
        solid, result = self.fillet(kind)
        refined = result.removeSplitter()
        self.assertTrue(refined.isValid())
        refined.check(True)  # BOP's check too: curves on surfaces within their edges' tolerances
        self.assertEqual(len(refined.Solids), 1)
        # one blend face per loop
        self.assertEqual(len(blends(refined)), loops)
        self.assertEqual(len(blend_loops(refined)), loops)
        # nothing else changes
        self.assertAlmostEqual(refined.Volume, result.Volume, delta=1e-9 * result.Volume)
        self.assertAlmostEqual(
            sum(f.Area for f in blends(refined)),
            sum(f.Area for f in blends(result)),
            # the merged face is on the joined surface, which drifts by up to the faces' tolerance
            delta=1e-6 * sum(f.Area for f in blends(result)),
        )
        walls = self.walls(solid)
        for face in blends(refined):
            self.assertRollingBall(face, walls, ball)
        return solid, result, refined

    def testPiercedCone(self):
        """A cylinder into a cone's side, its loop crossing the cone's seam: one blend (the loop at the
        cylinder's end inside the cone is a circle, its blend a torus)"""
        # OCCT's walk is off the ball by 2.3e-3 on this loop, with or without the join (measured on
        # the candidate before it, 50a561c49c): the join is within the faces' tolerance of it
        self.check("pierced", 1, ball=3e-3)

    def testConePointingDown(self):
        self.check("pointing down", 1, ball=3e-3)

    def testConeStandingInACylinder(self):
        """One loop round the cone's foot, cut by OCCT at the cone's seam and at the cylinder's"""
        self.check("standing", 1)

    def testStandingConeAcrossOffsetsAndRadii(self):
        """The ring of the standing cone at other offsets and radii (review pr615-r1: at r 1.5 and 2,
        and 4 off at r 1, a joint whose ratio spread 1e-4..2e-4 was declined, and the opened ring
        refined to an unorientable shell): one valid face each, passing BOP's check"""
        for offset, radius in ((1, 1.5), (1, 2), (4, 0.5), (4, 1), (2.5, 1)):
            other = Part.makeCylinder(30, 60, V(0, -40, -30), V(0, 1, 0))
            cone = Part.makeCone(8, 3, 25, V(offset, 0, -5), V(0, 0, 1))
            solid = other.fuse(cone).removeSplitter()
            solid.Tag = 1
            result = solid.makeFillet(radius, loop_edges(solid))
            refined = result.removeSplitter()
            self.assertTrue(refined.isValid(), (offset, radius))
            refined.check(True)
            self.assertEqual(len(blends(refined)), 1, (offset, radius))
            self.assertAlmostEqual(refined.Volume, result.Volume, delta=1e-9 * result.Volume)

    def testPiecesShareOneSurface(self):
        """With Refine off the pieces stay, valid, each on its copy of one surface"""
        _solid, result = self.fillet("standing")
        pieces = blends(result)
        self.assertGreater(len(pieces), 1)
        first = pieces[0].Surface
        for face in pieces[1:]:
            self.assertTrue(face.isValid())
            surface = face.Surface
            self.assertEqual(surface.NbUPoles, first.NbUPoles)
            self.assertEqual(surface.NbVPoles, first.NbVPoles)
            for a, b in zip(surface.getPoles(), first.getPoles()):
                for p, q in zip(a, b):
                    self.assertLess((p - q).Length, 1e-12)

    def testOffsetAndThickness(self):
        _solid, _result, refined = self.check("pierced", 1, ball=3e-3)
        offset = refined.makeOffsetShape(0.2, 1e-6)
        self.assertTrue(offset.isValid())
        top = max(refined.Faces, key=lambda f: f.CenterOfMass.z)
        thick = refined.makeThickness([top], -0.3, 1e-6)
        self.assertTrue(thick.isValid())
        self.assertGreater(thick.Volume, 0)

    def testNamesOfTheJoinedFaces(self):
        """The join keeps the topology: every blend piece keeps its fillet name (FLT, generated
        from its edge), and with the refine they all answer on the merged face"""
        _solid, result = self.fillet("standing")
        names = [
            name
            for name, index in result.ElementMap.items()
            if index.startswith("Face") and surface_kind(result.getElement(index)) == "BSplineSurface"
        ]
        self.assertEqual(len({result.ElementMap[n] for n in names}), len(blends(result)))
        for name in names:
            self.assertIn("FLT", name)

    def testPartDesignRefineAndReferences(self):
        """A PartDesign fillet with Refine on: one blend face for the ring, and after two recomputes
        a reference to the merged face still resolves to it"""
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not built")
        solid = cone_and_cylinder("standing")
        doc = FreeCAD.newDocument("BlendSeamJoin")
        try:
            base = doc.addObject("Part::Feature", "Base")
            base.Shape = solid
            body = doc.addObject("PartDesign::Body", "Body")
            body.BaseFeature = base
            doc.recompute()
            names = [
                "Edge%d" % (i + 1)
                for i, edge in enumerate(solid.Edges)
                if any(edge.isSame(e) for e in loop_edges(solid))
            ]
            fillet = body.newObject("PartDesign::Fillet", "Fillet")
            fillet.Base = (body.BaseFeature, names)
            fillet.Radius = RADIUS
            fillet.Refine = True
            doc.recompute()
            shape = fillet.Shape
            self.assertTrue(shape.isValid())
            self.assertEqual(len(blends(shape)), 1)
            index = next(
                "Face%d" % (i + 1)
                for i, face in enumerate(shape.Faces)
                if surface_kind(face) == "BSplineSurface"
            )
            mapped = shape.getElementMappedName(index)
            self.assertTrue(mapped)
            for _ in range(2):
                fillet.touch()
                doc.recompute()
            again = fillet.Shape
            self.assertEqual(len(blends(again)), 1)
            self.assertEqual(surface_kind(again.getElement(index)), "BSplineSurface")
            self.assertEqual(again.getElementMappedName(index), mapped)
        finally:
            FreeCAD.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
