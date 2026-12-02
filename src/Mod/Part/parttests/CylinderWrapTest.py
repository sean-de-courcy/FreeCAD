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
import os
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


def outsideVolume(rd, dist, h, tiltDeg, lean, nr=200, nt=400, R=R):
    """The volume of the disc (radius rd, height h, centred dist from the y axis) outside the
    solid cylinder of radius R about y: over the disc's base, the length of each segment along the disc's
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


def tube(radius=R):
    return Part.makeCylinder(radius, LENGTH, App.Vector(0, -LENGTH / 2, 0), App.Vector(0, 1, 0))


def wrapCounts():
    """(pairs intersected through the wrapper, of those left with OCCT's curves), since the start"""
    return Part.__cylinderWrapCounts__()


class Counts:
    """The wrapper's counts over a with block"""

    def __enter__(self):
        self.start = wrapCounts()
        return self

    def __exit__(self, *args):
        end = wrapCounts()
        self.pairs = end[0] - self.start[0]
        self.failed = end[1] - self.start[1]
        return False


def crossingCommon(r1, r2, g, theta):
    """|A n B| of two long solid cylinders crossing at theta (deg), axes g apart:
    (1/sin t) integral 4 sqrt(r1^2-x^2) sqrt(r2^2-(x-g)^2) dx, Gauss-Legendre (no OCCT)"""
    lo, hi = max(-r1, g - r2), min(r1, g + r2)
    t, w = np.polynomial.legendre.leggauss(4000)
    t, w = t * math.pi / 2, w * math.pi / 2
    mid, half = (lo + hi) / 2, (hi - lo) / 2
    x = mid + half * np.sin(t)
    f = (
        4
        * np.sqrt(np.clip(r1 * r1 - x * x, 0, None))
        * np.sqrt(np.clip(r2 * r2 - (x - g) ** 2, 0, None))
    )
    return float(np.sum(f * half * np.cos(t) * w)) / math.sin(math.radians(theta))


def crossingPipes(r1, r2, g, theta):
    """Two solid cylinders crossing at theta (deg), axes g apart, long enough that the common
    region clears their ends"""
    t = math.radians(theta)
    length = 4.4 * max(r1, r2) / math.sin(t)
    y = App.Vector(0, 1, 0)
    d = App.Vector(math.sin(t), math.cos(t), 0)
    a = Part.makeCylinder(r1, length, y * (-length / 2), y)
    b = Part.makeCylinder(r2, length, d * (-length / 2) + App.Vector(0, 0, g), d)
    return a, b


class Environment:
    """Environment variables set over a with block (the wrapper's test switches), then restored"""

    def __init__(self, **values):
        self.values = values

    def __enter__(self):
        self.old = {name: os.environ.get(name) for name in self.values}
        os.environ.update(self.values)
        return self

    def __exit__(self, *args):
        for name, value in self.old.items():
            if value is None:
                del os.environ[name]
            else:
                os.environ[name] = value
        return False


def edgeKinds(shape):
    return sorted(e.Curve.__class__.__name__ for e in shape.Edges)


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
                        with Counts() as counts:
                            if op == "fuse":
                                result = big.fuse(disc)
                                self.assertEqual(len(result.Solids), 1)
                            elif op == "cut":
                                result = disc.cut(big)
                            else:
                                result = disc.common(big)
                        # no pair in the band fell back to OCCT's curves
                        self.assertEqual(counts.failed, 0)
                        if 0 < tilt <= 30:
                            self.assertGreater(counts.pairs, 0)
                        else:
                            self.assertEqual(counts.pairs, 0)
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

    def testBandEdge(self):
        """30 deg is the band's edge: 29.9 deg is in it, 30.1 deg isn't (checkRow reads the counts);
        right either way"""
        self.checkRow(0.75, 10.3, 0.2, "r", (29.9, 30.1), ops=("common",), positions=2)

    def testAxesParallelUpToRounding(self):
        """1e-10 rad apart: parallel for the band, OCCT's own path"""
        big = tube()
        a = 1e-10
        disc = Part.makeCylinder(
            0.75, 0.2, App.Vector(10.3, -0.1, 0), App.Vector(math.sin(a), math.cos(a), 0)
        )
        with Counts() as counts:
            result = disc.common(big)
        self.assertEqual(counts.pairs, 0)
        self.assertAlmostEqual(
            volume(result),
            math.pi * 0.75**2 * 0.2 - outsideVolume(0.75, 10.3, 0.2, 0.0, "r"),
            delta=1e-3 * math.pi * 0.75**2 * 0.2,
        )

    def testOperandOrders(self):
        """Fuse and Common in both orders, Cut both ways"""
        rd, dist, h, tilt = 0.75, 10.3, 0.2, 2.0
        big = tube()
        vt = volume(big)
        vd = math.pi * rd * rd * h
        vout = outsideVolume(rd, dist, h, tilt, "r")
        for k in range(4):
            phi = 2 * math.pi * (k + 0.25) / 4
            disc = discAt(rd, dist, h, tilt, "r", phi)
            for name, result, expected in (
                ("disc+big", disc.fuse(big), vt + vout),
                ("big&disc", big.common(disc), vd - vout),
                ("big-disc", big.cut(disc), vt - (vd - vout)),
                ("disc-big", disc.cut(big), vout),
            ):
                with self.subTest(k=k, op=name):
                    self.assertTrue(result.isValid())
                    self.assertAlmostEqual(volume(result), expected, delta=1e-3 * vd)

    def testMirroredDiscAndFarFromOrigin(self):
        """A mirrored disc (a left-handed cylinder) and the whole model 5e4 from the origin (past
        1e5, where OCCT moves face pairs to the origin, OCCT's path and the wrapper both go wrong:
        ops#1270)"""
        rd, dist, h, tilt = 0.75, 10.3, 0.2, 2.0
        vd = math.pi * rd * rd * h
        vout = outsideVolume(rd, dist, h, tilt, "r")
        for k in range(4):
            phi = 2 * math.pi * (k + 0.25) / 4
            # mirrored in the plane through the y axis at phi: the same disc, left-handed
            normal = App.Vector(-math.sin(phi), 0, math.cos(phi))
            disc = discAt(rd, dist, h, tilt, "r", phi).mirror(App.Vector(), normal)
            with self.subTest(k=k, case="mirrored"):
                with Counts() as counts:
                    result = disc.common(tube())
                self.assertGreater(counts.pairs, 0)
                self.assertEqual(counts.failed, 0)
                self.assertAlmostEqual(volume(result), vd - vout, delta=1e-3 * vd)
            far = App.Vector(5e4, 0, 0)
            disc = discAt(rd, dist, h, tilt, "r", phi).translated(far)
            with self.subTest(k=k, case="far"):
                with Counts() as counts:
                    result = disc.common(tube().translated(far))
                self.assertGreater(counts.pairs, 0)
                self.assertEqual(counts.failed, 0)
                self.assertAlmostEqual(volume(result), vd - vout, delta=1e-3 * vd)

    def testTessellatedFirst(self):
        """The gate reads exact boxes: the same Boolean with or without a tessellation"""
        rd, dist, h, tilt = 0.75, 10.3, 0.2, 2.0
        vd = math.pi * rd * rd * h
        vout = outsideVolume(rd, dist, h, tilt, "r")
        phi = 2 * math.pi * 0.25 / 8
        for tessellate in (False, True):
            big = tube()
            disc = discAt(rd, dist, h, tilt, "r", phi)
            if tessellate:
                big.tessellate(1.0)
                disc.tessellate(1.0)
            with self.subTest(tessellate=tessellate):
                with Counts() as counts:
                    result = disc.common(big)
                self.assertGreater(counts.pairs, 0)
                self.assertAlmostEqual(volume(result), vd - vout, delta=1e-3 * vd)

    def testHollowTubes(self):
        """A ring (rd 0.75, hole 0.3) through both walls of a hollow tube (r 10, inner 9.3): by
        linearity, the ring's volume inside the wall is out(9.3) - out(10) of the disc less the
        hole's"""
        dist, h, tilt = 9.6, 0.2, 3.0
        wall = tube().cut(tube(9.3))

        def inWall(rd):
            return outsideVolume(rd, dist, h, tilt, "r", R=9.3) - outsideVolume(
                rd, dist, h, tilt, "r"
            )

        expected = inWall(0.75) - inWall(0.3)
        vd = math.pi * (0.75**2 - 0.3**2) * h
        for k in range(4):
            phi = 2 * math.pi * (k + 0.25) / 4
            ring = discAt(0.75, dist, h, tilt, "r", phi).cut(discAt(0.3, dist, h, tilt, "r", phi))
            with self.subTest(k=k):
                with Counts() as counts:
                    result = ring.common(wall)
                self.assertGreater(counts.pairs, 0)
                self.assertEqual(counts.failed, 0)
                self.assertTrue(result.isValid())
                self.assertAlmostEqual(volume(result), expected, delta=1e-3 * vd)

    def testEqualRadiusMeetingAxes(self):
        """Equal radii with meeting axes (crossing pipes, a mitred bend at 15, 22.5 and 30 deg):
        OCCT's exact ellipses, not the wrapper. |A n B| = 16 r^3 / (3 sin theta)"""
        r, length = 5.0, 300.0
        y = App.Vector(0, 1, 0)
        for theta in (15.0, 22.5, 30.0):
            d = App.Vector(math.sin(math.radians(theta)), math.cos(math.radians(theta)), 0)
            a = Part.makeCylinder(r, length, y * (-length / 2), y)
            b = Part.makeCylinder(r, length, d * (-length / 2), d)
            common = 16 * r**3 / (3 * math.sin(math.radians(theta)))
            with self.subTest(theta=theta, case="crossing"):
                with Counts() as counts:
                    result = a.common(b)
                self.assertEqual(counts.pairs, 0)
                self.assertAlmostEqual(volume(result), common, delta=1e-7 * common)
                self.assertEqual(edgeKinds(result).count("Ellipse"), 8)
            # the bend: two segments of 60 cut at the bisecting plane
            n = y + d
            n.normalize()
            rotation = App.Rotation(App.Vector(0, 0, 1), n)
            below = Part.makeBox(800, 800, 400, App.Vector(-400, -400, -400))
            below.Placement = App.Placement(App.Vector(), rotation)
            above = Part.makeBox(800, 800, 400, App.Vector(-400, -400, 0))
            above.Placement = App.Placement(App.Vector(), rotation)
            s1 = Part.makeCylinder(r, 80, y * -60, y).common(below)
            s2 = Part.makeCylinder(r, 80, d * -20, d).common(above)
            with self.subTest(theta=theta, case="mitre"):
                with Counts() as counts:
                    result = s1.fuse(s2)
                self.assertEqual(counts.pairs, 0)
                self.assertEqual(len(result.Solids), 1)
                self.assertAlmostEqual(volume(result), 120 * math.pi * r * r, delta=1e-6)
                self.assertEqual(edgeKinds(result).count("Ellipse"), 2)

    def testLargeCrossingPipes(self):
        """Long large pipes crossing at a small angle. Radii equal up to 1e-6, or axes 0.06 apart:
        near-equal with meeting axes, on OCCT's path (WrapEqualDr, WrapEqualGap). Radii 1000 and
        1010: wrapped, and right since the wrapper's v is in units of the radius (the extrusion of
        the circle went wrong from a face length of about 13000). |A n B| = (1/sin t) integral
        4 sqrt(r1^2-x^2) sqrt(r2^2-(x-g)^2) dx"""


        y = App.Vector(0, 1, 0)
        for r, dr, g, length, theta, wrapped in (
            (300.0, 1e-6, 0.0, 6000.0, 15.0, False),
            (300.0, 0.0, 0.06, 18000.0, 15.0, False),
            (1000.0, 10.0, 0.0, 30000.0, 10.0, True),
            (1000.0, 10.0, 0.0, 30000.0, 20.0, True),
        ):
            t = math.radians(theta)
            d = App.Vector(math.sin(t), math.cos(t), 0)
            a = Part.makeCylinder(r, length, y * (-length / 2), y)
            b = Part.makeCylinder(r + dr, length, d * (-length / 2) + App.Vector(0, 0, g), d)
            common = crossingCommon(r, r + dr, g, theta)
            for op in ("common", "fuse", "cut"):
                with self.subTest(r=r, dr=dr, g=g, theta=theta, op=op):
                    with Counts() as counts:
                        result = getattr(a, op)(b)
                    self.assertEqual(counts.pairs, 1 if wrapped else 0)
                    self.assertEqual(counts.failed, 0)
                    self.assertTrue(result.isValid())
                    expected = {
                        "common": common,
                        "fuse": a.Volume + b.Volume - common,
                        "cut": a.Volume - common,
                    }[op]
                    self.assertAlmostEqual(volume(result), expected, delta=1e-5 * common)

    def testWrapperFailureFallsBack(self):
        """A pair the wrapper fails on keeps OCCT's curves when they pass the backstop's check,
        and is counted (with a console warning): forced with FREECAD_CH_WRAP_FAIL. At a tilt of
        12 deg OCCT is right (curve tolerance 1e-7)"""
        disc = discAt(0.75, 10.3, 0.2, 12.0, "r", 0.0)
        with Environment(FREECAD_CH_WRAP_FAIL="on"):
            with Counts() as counts:
                result = disc.common(tube())
        self.assertGreater(counts.pairs, 0)
        self.assertEqual(counts.failed, counts.pairs)
        self.assertTrue(result.isValid())

    def testBothFailRefused(self):
        """A pair the wrapper fails on, where OCCT's curves fail the check too, is refused: the
        Boolean raises, naming the pair, and returns nothing. At a tilt of 2 deg OCCT's curve has a
        tolerance of about 0.4 (it misses the disc's crossing, the defect the wrapper fixes).
        Forced with FREECAD_CH_WRAP_FAIL"""
        disc = discAt(0.75, 10.3, 0.2, 2.0, "r", 0.0)
        with Environment(FREECAD_CH_WRAP_FAIL="on"):
            with self.assertRaisesRegex(Part.OCCError, "Boolean refused.*ops#1082"):
                disc.common(tube())
        # The same pair without the forced failure: the wrapper's curves pass and are right
        with Counts() as counts:
            result = disc.common(tube())
        self.assertGreater(counts.pairs, 0)
        self.assertEqual(counts.failed, 0)
        self.assertTrue(result.isValid())

    def testCheckBound(self):
        """The backstop's bound: with the check's bound forced to 0 every curve set fails, so a
        pair OCCT gets right and the wrapper gets right is refused; the default bound refuses no
        pair of a small disc (r 0.001) and no pair of a large one (r 3000)"""
        disc = discAt(0.75, 10.3, 0.2, 12.0, "r", 0.0)
        with Environment(FREECAD_CH_WRAP_CHECK_REL="0", FREECAD_CH_WRAP_CHECK_FLOOR="0"):
            with self.assertRaises(Part.OCCError):
                disc.common(tube())
        for scale in (0.001 / 0.75, 3000.0 / 0.75):
            # A similarity (Shape.scale), which keeps the cylinders analytic
            small = disc.copy()
            small.scale(scale)
            wall = tube()
            wall.scale(scale)
            with self.subTest(scale=scale):
                with Counts() as counts:
                    result = small.common(wall)
                self.assertGreater(counts.pairs, 0)
                self.assertEqual(counts.failed, 0)
                self.assertTrue(result.isValid())

    def assertCrossingVolume(self, result, common):
        """Both volume readouts: Shape.Volume to 1e-5, and toNurbs().Volume to 5e-5, which reads
        long wrapped crossings up to 1.2e-5 off while Shape.Volume reads them to 6e-7 (each readout
        misreads some shapes: note section 7.8 item 3, ops#1265)"""
        self.assertAlmostEqual(result.Volume, common, delta=1e-5 * common)
        self.assertAlmostEqual(volume(result), common, delta=5e-5 * common)

    def testNearEqualBounds(self):
        """Near-equal radii with meeting axes take OCCT's path (WrapEqualDr, WrapEqualGap: 1e-3 of
        the radius each); just past either bound they are wrapped. r 300 at 1 deg, where the
        wrapper went wrong up to a difference of 3e-4 r and a gap of 1e-4 r"""
        r, theta = 300.0, 1.0
        for dr, g, wrapped in (
            (3e-4 * r, 0.0, False),
            (0.0, 1e-4 * r, False),
            (2e-3 * r, 0.0, True),
            (0.0, 1e-2 * r, True),
        ):
            a, b = crossingPipes(r, r + dr, g, theta)
            common = crossingCommon(r, r + dr, g, theta)
            with self.subTest(dr=dr, g=g):
                with Counts() as counts:
                    result = a.common(b)
                self.assertEqual(counts.pairs, 1 if wrapped else 0)
                self.assertEqual(counts.failed, 0)
                self.assertTrue(result.isValid())
                self.assertCrossingVolume(result, common)

    def testNearTangentOutsidePipes(self):
        """Pipes nearly touching outside (axis gap r1 + r2 - d) take OCCT's path when the depth d is
        at most WrapTangentDepth (0.05) of the smaller radius: there the common is a sliver, and the
        wrapper's curves moved its volume by 1e-4 to 5e-2 where OCCT was right (r3 review); deeper
        they are wrapped"""
        for r1, r2, theta, f, wrapped in (
            (30.0, 30.0, 3.0, 1e-3, False),
            (300.0, 300.0, 25.0, 1e-3, False),
            (30.0, 30.0, 12.0, 0.05, False),
            (300.0, 300.0, 3.0, 0.1, True),
            (300.0, 100.0, 3.0, 0.1, True),
        ):
            g = r1 + r2 - f * min(r1, r2)
            a, b = crossingPipes(r1, r2, g, theta)
            common = crossingCommon(r1, r2, g, theta)
            with self.subTest(r1=r1, r2=r2, theta=theta, f=f):
                with Counts() as counts:
                    result = a.common(b)
                self.assertEqual(counts.pairs, 1 if wrapped else 0)
                self.assertEqual(counts.failed, 0)
                self.assertTrue(result.isValid())
                self.assertCrossingVolume(result, common)

    def testNearTangentPipes(self):
        """Radii 100 and 101, axes 0.99 apart at 1 deg (nearly tangent inside): OCCT lost 6e-3 of
        the common; the wrapper is right"""
        a, b = crossingPipes(100.0, 101.0, 0.99, 1.0)
        common = crossingCommon(100.0, 101.0, 0.99, 1.0)
        with Counts() as counts:
            result = a.common(b)
        self.assertEqual(counts.pairs, 1)
        self.assertEqual(counts.failed, 0)
        self.assertTrue(result.isValid())
        self.assertCrossingVolume(result, common)

    def testNearlyParallelAxes(self):
        """Axes 1e-6 and 1e-5 deg apart (above the band's 1e-9 rad): OCCT went wrong there (to 1e-2
        of the disc); the wrapper is right"""
        rd, dist, h = 0.75, 10.3, 0.2
        vd = math.pi * rd * rd * h
        for tilt in (1e-6, 1e-5):
            vout = outsideVolume(rd, dist, h, tilt, "r")
            for k in range(2):
                disc = discAt(rd, dist, h, tilt, "r", 2 * math.pi * k / 2)
                with self.subTest(tilt=tilt, k=k):
                    with Counts() as counts:
                        result = disc.common(tube())
                    self.assertGreater(counts.pairs, 0)
                    self.assertEqual(counts.failed, 0)
                    self.assertTrue(result.isValid())
                    self.assertAlmostEqual(volume(result), vd - vout, delta=1e-4 * vd)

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
