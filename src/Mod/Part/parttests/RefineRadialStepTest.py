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
edges at the seam, 45 mm2 short) has no small designed equivalent yet.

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
