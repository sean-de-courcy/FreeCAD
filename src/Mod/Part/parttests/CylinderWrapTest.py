# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1082: Booleans of two cylinders whose axes are a few degrees apart.

OCCT's analytic cylinder/cylinder intersection missed or misplaced the curves of such pairs, and the
result was valid but wrong (a thin disc leaning 0.05-15 deg from a larger cylinder's axis, crossing
its wall: about half of the positions around the cylinder lost or kept a quarter of the disc). The
Boolean now intersects each such face pair again through a wrapper surface of the smaller cylinder
(FCBRepAlgoAPI_BooleanOperation.cpp, CrossingFiller). Designed geometry only: a solid cylinder r 10
along y, discs crossing its wall; the expected volumes come from a quadrature over the disc that
uses no OCCT (notes/gasket-volume-class-v.md sections 7.4 and 7.8).
"""

import math
import unittest

import numpy as np

import FreeCAD as App
import Part

R = 10.0  # the large cylinder, along y
LENGTH = 8.0


def frame(phi, tilt_deg, lean):
    """The radial direction at angle phi about y, and a disc axis leaning tilt_deg from y towards
    the radial direction (lean "r") or the tangential one ("t")"""
    radial = np.array([math.cos(phi), 0.0, math.sin(phi)])
    tangential = np.array([-math.sin(phi), 0.0, math.cos(phi)])
    a = math.radians(tilt_deg)
    axis = math.cos(a) * np.array([0.0, 1.0, 0.0]) + math.sin(a) * (
        radial if lean == "r" else tangential
    )
    return radial, axis / np.linalg.norm(axis)


def outsideVolume(rd, dist, h, tiltDeg, lean, nr=200, nt=400):
    """The volume of the disc (radius rd, height h, centred dist from the y axis) outside the
    solid cylinder r R about y: over the disc's base, the length of each segment along the disc's
    axis with x^2 + z^2 > R^2, solved as a quadratic. Gauss-Legendre in the radius, midpoints in
    the angle"""
    radial, n = frame(0.0, tiltDeg, lean)
    c = dist * radial - 0.5 * h * n
    e1 = np.cross(n, [1.0, 0.0, 0.0])
    if np.linalg.norm(e1) < 1e-6:
        e1 = np.cross(n, [0.0, 0.0, 1.0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    xg, wg = np.polynomial.legendre.leggauss(nr)
    rho = 0.5 * rd * (xg + 1.0)
    weights = 0.5 * rd * wg * rho
    theta = (np.arange(nt) + 0.5) * 2 * math.pi / nt
    RHO, TH = np.meshgrid(rho, theta, indexing="ij")
    P = c + RHO[..., None] * (np.cos(TH)[..., None] * e1 + np.sin(TH)[..., None] * e2)
    qx, qz = P[..., 0], P[..., 2]
    a = n[0] * n[0] + n[2] * n[2]
    if a < 1e-30:  # the disc's axis along y: each segment wholly in or out
        inside = np.where(qx * qx + qz * qz < R * R, h, 0.0)
    else:
        b = 2 * (qx * n[0] + qz * n[2])
        cc = qx * qx + qz * qz - R * R
        disc = b * b - 4 * a * cc
        ok = disc > 0
        s = np.sqrt(np.where(ok, disc, 0.0))
        lo = np.clip((-b - s) / (2 * a), 0.0, h)
        hi = np.clip((-b + s) / (2 * a), 0.0, h)
        inside = np.where(ok, np.maximum(hi - lo, 0.0), 0.0)
    return float(np.sum((h - inside) * weights[:, None]) * 2 * math.pi / nt)


def discAt(rd, dist, h, tiltDeg, lean, phi):
    radial, n = frame(phi, tiltDeg, lean)
    c = dist * radial - 0.5 * h * n
    return Part.makeCylinder(rd, h, App.Vector(*c), App.Vector(*n))


def volume(shape):
    # Read on B-spline faces: Shape.Volume misreads analytic faces bounded by B-spline edges by up
    # to a few 1e-5 of a large solid (a separate defect, note section 7.8 item 3)
    return shape.toNurbs().Volume


def tube():
    return Part.makeCylinder(R, LENGTH, App.Vector(0, -LENGTH / 2, 0), App.Vector(0, 1, 0))


class CylinderWrapTest(unittest.TestCase):
    """Fuse, Cut and Common of a thin disc and the large cylinder at small angles"""

    POSITIONS = 8  # about y; about half of them failed before

    def checkRow(self, rd, dist, h, lean, tilts, ops=("fuse", "cut", "common"), positions=None):
        big = tube()
        vt = volume(big)
        vd = math.pi * rd * rd * h
        positions = positions or self.POSITIONS
        for tilt in tilts:
            vout = outsideVolume(rd, dist, h, tilt, lean)
            expected = {"fuse": vt + vout, "cut": vout, "common": vd - vout}
            for k in range(positions):
                phi = 2 * math.pi * (k + 0.25) / positions
                disc = discAt(rd, dist, h, tilt, lean, phi)
                for op in ops:
                    with self.subTest(rd=rd, h=h, lean=lean, tilt=tilt, k=k, op=op):
                        if op == "fuse":
                            result = big.fuse(disc)
                            self.assertEqual(len(result.Solids), 1)
                        elif op == "cut":
                            result = disc.cut(big)
                        else:
                            result = disc.common(big)
                        self.assertTrue(result.isValid())
                        # gross misses were 0.25-1.2 of the disc; the quadrature and the
                        # readout agree to about 5e-5 of it
                        self.assertAlmostEqual(volume(result), expected[op], delta=1e-3 * vd)
                        kinds = {f.Surface.__class__.__name__ for f in result.Faces}
                        self.assertLessEqual(kinds, {"Cylinder", "Plane"})

    def testThinDiscLeaningRadially(self):
        self.checkRow(0.75, 10.3, 0.2, "r", (0.05, 1.0, 2.0, 5.0, 10.0))

    def testSmallThinDisc(self):
        self.checkRow(0.3, 10.12, 0.2, "r", (0.5, 2.0))

    def testLargerDiscs(self):
        self.checkRow(2.0, 10.8, 0.2, "r", (1.0, 12.0), ops=("common",))
        self.checkRow(3.5, 11.4, 2.0, "t", (15.0,), ops=("cut",))

    def testParallelAndCrossingAxes(self):
        """Outside the band (parallel axes, 45 and 90 deg): OCCT's own path, right before too"""
        self.checkRow(0.75, 10.3, 0.2, "r", (0.0, 45.0, 90.0), ops=("common",), positions=4)

    def testPatternFuse(self):
        """23 separate discs fused at once (a polar pattern's fuse): one solid, 23 discs' gain"""
        big = tube()
        vt = volume(big)
        for tilt in (1.0, 2.0):
            with self.subTest(tilt=tilt):
                discs = [
                    discAt(0.75, 10.3, 0.2, tilt, "r", 2 * math.pi * k / 23) for k in range(23)
                ]
                result = big.fuse(discs)
                self.assertEqual(len(result.Solids), 1)
                self.assertTrue(result.isValid())
                gain = 23 * outsideVolume(0.75, 10.3, 0.2, tilt, "r")
                vd = math.pi * 0.75 * 0.75 * 0.2
                self.assertAlmostEqual(volume(result) - vt, gain, delta=1e-3 * vd)

    def testEveryElementNamed(self):
        """The result's history is OCCT's own: every face, edge and vertex has a mapped name"""
        doc = App.newDocument("CylinderWrapTest")
        try:
            radial, n = frame(math.radians(10.0), 2.0, "r")
            c = 10.3 * radial - 0.1 * n
            big = doc.addObject("Part::Cylinder", "Tube")
            big.Radius = R
            big.Height = LENGTH
            big.Placement = App.Placement(
                App.Vector(0, -LENGTH / 2, 0),
                App.Rotation(App.Vector(0, 0, 1), App.Vector(0, 1, 0)),
            )
            disc = doc.addObject("Part::Cylinder", "Disc")
            disc.Radius = 0.75
            disc.Height = 0.2
            disc.Placement = App.Placement(
                App.Vector(*c), App.Rotation(App.Vector(0, 0, 1), App.Vector(*n))
            )
            fuse = doc.addObject("Part::MultiFuse", "Fuse")
            fuse.Shapes = [big, disc]
            doc.recompute()
            shape = fuse.Shape
            vout = outsideVolume(0.75, 10.3, 0.2, 2.0, "r")
            self.assertAlmostEqual(
                volume(shape), volume(tube()) + vout, delta=1e-3 * math.pi * 0.75**2 * 0.2
            )
            named = set(shape.ElementReverseMap.keys())
            for kind, count in (
                ("Face", len(shape.Faces)),
                ("Edge", len(shape.Edges)),
                ("Vertex", len(shape.Vertexes)),
            ):
                for i in range(1, count + 1):
                    self.assertIn(f"{kind}{i}", named)
        finally:
            App.closeDocument(doc.Name)


if __name__ == "__main__":
    unittest.main()
