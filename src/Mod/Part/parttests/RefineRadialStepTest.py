# SPDX-License-Identifier: LGPL-2.1-or-later

"""A cylinder group whose boundary has a piece that moves only radially is merged by the face uniter,
and a cylinder face built from wires that encircle the axis is kept when it is right (FreeCAD-CH
ops#1323).

`wireEncirclesAxis()` signs each piece of a linearised edge by its moment about the axis. A short
B-spline edge along the axis at the circle's extreme point projects to steps towards the axis, so
the moment is a null vector, and gp_Vec::IsOpposite() threw gp_VectorWithNullMagnitude. The throw
failed the refine of the whole shape: in FF1010 Case every coplanar face of the body stayed split
from feature 35 on. A null moment now counts as with the axis.

With the throw gone such groups reach the branches that build a face from two encircling wires,
which kept it unchecked; they now keep it only when valid, with no tolerance grown past the
allowance, and covering the group's area to 1e-4.

`Part.refineCounters()` says which path ran: "sewn n" means its sewnFaces rose by n across the
refine (the uniter merged), 0 that the uniter merged nothing. Every model is designed and every
expected value geometric."""

import math
import unittest

import FreeCAD as App
import Part

V = App.Vector
R = 10.0


def sewn():
    return Part.refineCounters()["sewnFaces"]


def refine(shape):
    """The refined shape and how many faces the uniter sewed in"""
    s0 = sewn()
    refined = shape.removeSplitter()
    return refined, sewn() - s0


def cylinders(shape):
    return [f for f in shape.Faces if f.Surface.__class__.__name__ == "Cylinder"]


def half_band(z0, z1, bulge):
    """A half cylinder wall, r 10 about z, angles 0..pi, from z0 to z1. Its edge at angle 0, on the
    x axis where the circle's tangent is along y, is a B-spline along the axis whose middle pole
    stands `bulge` off the wall, outwards: well within tolerance, and every step between its sample
    points, projected on a plane normal to the axis, points along x, towards or away from the axis"""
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
        refined, sewnFaces = refine(shell)
        self.assertEqual(len(refined.Faces), 1)
        self.assertEqual(sewnFaces, 1)
        self.assertTrue(refined.isValid())
        self.assertAlmostEqual(refined.Area, math.pi * R * 2.0, places=6)

    def test_straight_edge_unchanged(self):
        """The same walls with a straight edge at angle 0 (no radial step): merged as before"""
        shell = Part.Shell([half_band(0.0, 1.0, 0.0), half_band(1.0, 2.0, 0.0)])
        refined, sewnFaces = refine(shell)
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
                refined, sewnFaces = refine(solid)
                walls = cylinders(refined)
                self.assertEqual(len(walls), 1)
                self.assertGreaterEqual(sewnFaces, 1)
                self.assertTrue(refined.isValid())
                angle = math.radians(span)
                self.assertAlmostEqual(walls[0].Area, 2.0 * math.pi * R + angle * R, places=6)
                self.assertAlmostEqual(
                    refined.Volume, math.pi * R * R + angle / 2.0 * R * R, places=6
                )
