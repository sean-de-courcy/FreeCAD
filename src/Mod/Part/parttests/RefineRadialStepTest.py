# SPDX-License-Identifier: LGPL-2.1-or-later

"""A cylinder group whose boundary has a piece that moves only radially is merged by the face
uniter, and a cylinder face built from wires that encircle the axis is kept when it is right
(FreeCAD-CH ops#1323).

`wireEncirclesAxis()` signs each piece of a linearised edge by its moment about the axis. A short
B-spline edge along the axis at the circle's extreme point projects to steps towards the axis, so
the moment is a null vector, and gp_Vec::IsOpposite() threw gp_VectorWithNullMagnitude. The throw
failed the refine of the whole shape: in FF1010 Case every coplanar face of the body stayed split
from feature 35 on. A null moment is now not against the axis, and a radial piece adds nothing.

With the throw gone such groups reach the branches of FaceTypedCylinder::buildFace() other than
the joined one, which kept their face unchecked; they now keep it only when valid, with no
tolerance grown past the allowance, and covering the group's area (coversGroup(), or within what
the measured gaps of its curves at the wire's vertices allow). The tests below show right merges
kept through each of the three branches (the walls with the bulging edge: no encircling wire; band
and part: two encircling wires; with the window: two encircling wires and an inner one).
No designed case refuses: the measured wrong build (a full band over a partial one with sliver
edges at the seam, 45 mm2 short) has no small designed equivalent yet. What follows a refusal is
tested with `Part.refineRefuseCylinders(True)`, which makes the check refuse every face: a refused
group stayed in all its pieces, where the UnifySameDomain fallback had merged them before the
check (FF1010 Case #35: 212 faces instead of 209, and a later Up to next read its profile as
partly inside). The fallback now runs after a refusal and is taken when it leaves fewer faces.

`Part.refineCounters()` says which path ran: "sewn n" means its sewnFaces rose by n across the
refine (the uniter merged), 0 that the uniter merged nothing. Every model is designed and every
expected value geometric."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector
R = 10.0


def counts():
    c = Part.refineCounters()
    return c["sewnFaces"], c["cylinderFacesRefused"]


def refine(shape, test=None):
    """The refined shape and how many faces the uniter sewed in; with a test, asserts that the
    cylinder face check refused none"""
    s0, r0 = counts()
    refined = shape.removeSplitter()
    s1, r1 = counts()
    if test is not None:
        test.assertEqual(r1 - r0, 0)
    return refined, s1 - s0


def cylinders(shape):
    return [f for f in shape.Faces if f.Surface.__class__.__name__ == "Cylinder"]


def half_band(z0, z1, bulge):
    """A half cylinder wall, r 10 about z, angles 0..pi, from z0 to z1. Its edge at angle 0, on the
    x axis where the circle's tangent is along y, is a B-spline along the axis whose middle pole
    stands `bulge` off the wall, outwards: well within tolerance, and every step between its sample
    points, projected on a plane normal to the axis, points along x, towards or away from it"""
    cylinder = Part.Cylinder()
    cylinder.Radius = R
    cylinder.Axis = V(0, 0, 1)

    def arc(z):
        return Part.ArcOfCircle(Part.Circle(V(0, 0, z), V(0, 0, 1), R), 0.0, math.pi).toShape()

    spline = Part.BSplineCurve()
    spline.buildFromPoles([V(R, 0, z0), V(R + bulge, 0, (z0 + z1) / 2), V(R, 0, z1)])
    side = Part.LineSegment(V(-R, 0, z0), V(-R, 0, z1)).toShape()
    wire = Part.Wire(Part.__sortEdges__([arc(z0), spline.toShape(), arc(z1), side]))
    face = Part.Face(cylinder, wire)
    face.fix(1e-7, 1e-7, 1e-7)
    return face


def band_and_part(start, span):
    """A full cylinder r 10 from z 1 to z 2 fused with a part of one from z 0 to z 1: angles start
    to start + span. The walls merge into one face bounded by two wires that encircle the axis (the
    full circle on top and the band's edge with the part's outline below)"""
    top = Part.makeCylinder(R, 1.0, V(0, 0, 1))
    part = Part.makeCylinder(R, 1.0, V(0, 0, 0), V(0, 0, 1), span)
    part.rotate(V(0, 0, 0), V(0, 0, 1), start)
    return top.fuse(part)


def sectors(z0, z1, cuts):
    """Wall pieces of a cylinder r 10 from z0 to z1: one solid sector per pair of successive
    angles in `cuts` (degrees), fused, so the wall stays split at each cut"""
    pieces = []
    for a0, a1 in zip(cuts, cuts[1:]):
        piece = Part.makeCylinder(R, z1 - z0, V(0, 0, z0), V(0, 0, 1), a1 - a0)
        piece.rotate(V(0, 0, 0), V(0, 0, 1), a0)
        pieces.append(piece)
    return pieces[0].fuse(pieces[1:]) if len(pieces) > 1 else pieces[0]


class RefineRadialStepTest(unittest.TestCase):
    def test_radial_step_merges_in_the_uniter(self):
        """Two half walls stacked, sharing their arc at z 1, each with the bulging edge at angle 0:
        one face of pi * r * 2, merged and sewn by the uniter (before ops#1323 the uniter threw and
        only the UnifySameDomain fallback merged them)"""
        shell = Part.Shell([half_band(0.0, 1.0, 1e-9), half_band(1.0, 2.0, 1e-9)])
        self.assertEqual(len(shell.Faces), 2)
        refined, sewnFaces = refine(shell, self)
        self.assertEqual(len(refined.Faces), 1)
        self.assertEqual(sewnFaces, 1)
        self.assertTrue(refined.isValid())
        self.assertAlmostEqual(refined.Area, math.pi * R * 2.0, places=6)

    def test_straight_edge_unchanged(self):
        """The same walls with a straight edge at angle 0 (no radial step): merged as before"""
        shell = Part.Shell([half_band(0.0, 1.0, 0.0), half_band(1.0, 2.0, 0.0)])
        refined, sewnFaces = refine(shell, self)
        self.assertEqual(len(refined.Faces), 1)
        self.assertEqual(sewnFaces, 1)
        self.assertAlmostEqual(refined.Area, math.pi * R * 2.0, places=6)

    def test_encircling_merges_kept(self):
        """Band and part, at several starts and spans: the walls merge into one face of
        2 pi r + span * r, the volume pi r^2 + span / 2 r^2, and the solid stays valid"""
        for start, span in ((0.0, 180.0), (30.0, 180.0), (0.0, 90.0), (45.0, 270.0)):
            with self.subTest(start=start, span=span):
                solid = band_and_part(start, span)
                self.assertEqual(len(cylinders(solid)), 2)
                refined, sewnFaces = refine(solid, self)
                walls = cylinders(refined)
                self.assertEqual(len(walls), 1)
                self.assertGreaterEqual(sewnFaces, 1)
                self.assertTrue(refined.isValid())
                angle = math.radians(span)
                self.assertAlmostEqual(walls[0].Area, 2.0 * math.pi * R + angle * R, places=6)
                self.assertAlmostEqual(
                    refined.Volume, math.pi * R * R + angle / 2.0 * R * R, places=6
                )

    def test_encircling_merge_with_a_window_kept(self):
        """Band and part (from 30 degrees) with a window cut through the band's wall (a box 4 wide,
        2 deep, z 1.3 to 1.7, at -y): the walls merge into one face with the window as a hole (built
        from two encircling wires and an inner one). Wall area 2 pi r + pi r less r * theta * 0.4,
        theta = 2 asin(2 / r); volume less 0.4 times the circular segment between y = -r and
        y = -r + 1, |x| <= 2"""
        solid = band_and_part(30.0, 180.0)
        box = Part.makeBox(4.0, 2.0, 0.4, V(-2.0, -R - 1.0, 1.3))
        cut = solid.cut(box)
        self.assertEqual(len(cylinders(cut)), 2)
        refined, sewnFaces = refine(cut, self)
        walls = cylinders(refined)
        self.assertEqual(len(walls), 1)
        # the face fix joins the two encircling loops along a new seam: one wire, and the window
        self.assertEqual(len(walls[0].Wires), 2)
        self.assertGreaterEqual(sewnFaces, 1)
        self.assertTrue(refined.isValid())
        theta = 2.0 * math.asin(2.0 / R)
        self.assertAlmostEqual(walls[0].Area, 3.0 * math.pi * R - R * theta * 0.4, places=6)

        def primitive(x):
            return x / 2.0 * math.sqrt(R * R - x * x) + R * R / 2.0 * math.asin(x / R)

        segment = primitive(2.0) - primitive(-2.0) - (R - 1.0) * 4.0
        volume = math.pi * R * R + math.pi / 2.0 * R * R - 0.4 * segment
        self.assertAlmostEqual(refined.Volume, volume, places=6)

    def test_refused_group_merged_by_the_fallback(self):
        """A wall in five pieces: a full band z 1..2 in two halves (cut at 0 and 180 degrees) over a
        part z 0..1 from 30 to 210 degrees in three (cut at 90 and 150). With every cylinder face
        refused the uniter leaves all five; the fallback merges them into one wall of 3 pi r,
        volume pi r^2 + pi / 2 r^2. Without the switch the uniter makes the same wall, as before"""
        solid = sectors(1.0, 2.0, (0.0, 180.0, 360.0)).fuse(sectors(0.0, 1.0, (30.0, 90.0, 150.0, 210.0)))
        self.assertEqual(len(cylinders(solid)), 5)
        volume = math.pi * R * R + math.pi / 2.0 * R * R
        self.assertAlmostEqual(solid.Volume, volume, places=6)
        previous = Part.refineRefuseCylinders(True)
        try:
            _, r0 = counts()
            refined = solid.removeSplitter()
            _, r1 = counts()
        finally:
            Part.refineRefuseCylinders(previous)
        self.assertGreaterEqual(r1 - r0, 1)
        walls = cylinders(refined)
        self.assertEqual(len(walls), 1)
        self.assertAlmostEqual(walls[0].Area, 3.0 * math.pi * R, places=6)
        # the wall, the top disk, the bottom half disk, the half disk of the step at z 1, and the
        # two radial faces at 30 and 210 degrees, coplanar through the axis, as one
        self.assertEqual(len(refined.Faces), 5)
        self.assertTrue(refined.isValid())
        self.assertAlmostEqual(refined.Volume, volume, places=6)
        self.assertAlmostEqual(refined.Area, solid.Area, places=6)
        # the switch is off again: the uniter merges the group into one wall
        refined, sewnFaces = refine(solid, self)
        self.assertEqual(len(cylinders(refined)), 1)
        self.assertGreaterEqual(sewnFaces, 1)
        self.assertAlmostEqual(cylinders(refined)[0].Area, 3.0 * math.pi * R, places=6)

    def refused(self, shape):
        """The shape refined with every cylinder face refused, and how many were"""
        previous = Part.refineRefuseCylinders(True)
        try:
            _, r0 = counts()
            refined = shape.removeSplitter()
            _, r1 = counts()
        finally:
            Part.refineRefuseCylinders(previous)
        return refined, r1 - r0

    def test_refused_groups_in_a_compound_merged_by_the_fallback(self):
        """A stepped shaft (r 10, z 0..2 in two halves cut at 0 and 180 degrees, under r 6, z 2..4
        in three sectors cut at 20, 140 and 260) beside a box 2 x 3 x 4, as a compound: with every
        cylinder face refused the fallback merges each wall (40 pi and 24 pi): 11 faces (the shaft
        5, the box 6), area 264 pi + 52, volume 272 pi + 24, 2 solids"""
        lower = sectors(0.0, 2.0, (0.0, 180.0, 360.0))
        upper = Part.makeCylinder(6.0, 2.0, V(0, 0, 2), V(0, 0, 1), 120.0)
        pieces = []
        for a0 in (20.0, 140.0, 260.0):
            piece = upper.copy()
            piece.rotate(V(0, 0, 0), V(0, 0, 1), a0)
            pieces.append(piece)
        shaft = lower.fuse(pieces)
        compound = Part.makeCompound([shaft, Part.makeBox(2.0, 3.0, 4.0, V(30, 0, 0))])
        self.assertEqual(len(cylinders(compound)), 5)
        refined, refusedFaces = self.refused(compound)
        self.assertGreaterEqual(refusedFaces, 1)
        walls = sorted(w.Area for w in cylinders(refined))
        self.assertEqual(len(walls), 2)
        self.assertAlmostEqual(walls[0], 24.0 * math.pi, places=6)
        self.assertAlmostEqual(walls[1], 40.0 * math.pi, places=6)
        self.assertEqual(len(refined.Faces), 11)
        self.assertEqual(len(refined.Solids), 2)
        self.assertTrue(refined.isValid())
        self.assertAlmostEqual(refined.Area, 264.0 * math.pi + 52.0, places=6)
        self.assertAlmostEqual(refined.Volume, 272.0 * math.pi + 24.0, places=6)

    def test_refused_group_in_an_open_shell_merged_by_the_fallback(self):
        """The five wall pieces of the band over the part as an open shell: with every cylinder
        face refused the fallback merges them into one face of 3 pi r"""
        solid = sectors(1.0, 2.0, (0.0, 180.0, 360.0)).fuse(sectors(0.0, 1.0, (30.0, 90.0, 150.0, 210.0)))
        shell = Part.Shell(cylinders(solid))
        self.assertEqual(len(shell.Faces), 5)
        refined, refusedFaces = self.refused(shell)
        self.assertGreaterEqual(refusedFaces, 1)
        self.assertEqual(len(refined.Faces), 1)
        self.assertTrue(refined.isValid())
        self.assertAlmostEqual(refined.Area, 3.0 * math.pi * R, places=6)
