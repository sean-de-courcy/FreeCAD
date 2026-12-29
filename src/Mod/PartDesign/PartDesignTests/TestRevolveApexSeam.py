# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1048)

"""A full revolve or groove whose cone has its apex on a cylinder wall, a round-off away from the
wall's seam, is right or fails loudly, never a silent wrong result.

OCCT finds no intersection between a cone and a cylinder when the cone's apex lies within 1e-12 to
1e-7 of the cylinder's seam line, on the side where the apex's u is just under 2 pi
(notes/kernel-robustness.md section 35). The fuse then added the whole cone over the base, or
nothing; the cut removed nothing; all Up-to-date.

Designed geometry, each model built by the test:
- Base: a cylinder of radius R = 10 about Z, z 0..6. Its seam is the line x = 10, y = 0.
- Triangle: in the plane y = delta, A = (10, delta, 2) and A0 = (10, delta, 5) on the wall, T = (12,
  delta, 5) outward at A0's height. Turned a full turn about A-A0, it is a cone of height 3 and base
  radius 2 with its apex A on the wall.
- Expected, geometric: the cone's part outside the cylinder is V_out, the integral over z of the
  area of a disc of radius r(z) = 2 (z - 2) / 3 centred on the wall, outside the circle of radius
  10 (Simpson, 20000 steps: 6.483319). A Revolution adds V_out; a Groove of the same triangle (the
  same cone) removes the cone's part inside, 4 pi - V_out.
- Fin: the base also carries a wedge behind the triangle (y from delta - 3 to delta), whose cap in
  the plane y = delta is the triangle widened 1 into the wall; the cap is the profile, its flank a
  line (or a degree-1 B-spline, which ops#768 rebuilds as a line). The wedge and the cylinder hold
  the cone's half y < delta, so the Revolution adds V_out / 2.
delta 0 is on the seam; -1e-9 and -1e-10 are in OCCT's window; +1e-9 and -1e-6 outside it; the
quarter-turn controls put the apex at (0, 10) on the wall, far from the seam.
"""

import math
import os
import sys
import tempfile
import unittest

import FreeCAD as App
import Part
import PartDesign

V = App.Vector
R, H = 10.0, 6.0
Z0, HC, W = 2.0, 3.0, 2.0
# ops#1324's elbow: hole radius, its centre's distance from the chord, the tool's and the removed
# volumes (elbowModel())
ER, ED = 12.125, 11.525
ELBOW_TOOL, ELBOW_REMOVED = 4181.2257287, 5.874


def outArea(r):
    """The area of a disc of radius r centred on the wall, outside the circle of radius R."""
    if r <= 0:
        return 0.0
    lens = (
        r * r * math.acos(r / (2 * R))
        + R * R * math.acos(1 - r * r / (2 * R * R))
        - 0.5 * r * math.sqrt(4 * R * R - r * r)
    )
    return math.pi * r * r - lens


def insideVolume(height, n=20000):
    """The cone's part inside the cylinder from the apex up to `height` (Simpson over z)."""
    h = height / n

    def area(z):
        r = W * z / HC
        return math.pi * r * r - outArea(r)

    weights = (1 if i in (0, n) else 4 if i % 2 else 2 for i in range(n + 1))
    return h / 3 * sum(w * area(h * i) for i, w in enumerate(weights))


def outsideVolume(n=20000):
    """V_out: the cone's part outside the cylinder (Simpson's rule over z)."""
    h = HC / n
    return (
        h
        / 3
        * sum((1 if i in (0, n) else 4 if i % 2 else 2) * outArea(W * i / n) for i in range(n + 1))
    )


V_OUT = outsideVolume()
CONE = math.pi * W * W * HC / 3


def lensArea(r, wall, apart):
    """The area common to a disc of radius r and one of radius `wall`, centres `apart`."""
    if r <= 0 or wall <= 0 or apart >= r + wall:
        return 0.0
    if apart <= abs(wall - r):
        return math.pi * min(r, wall) ** 2

    def angle(x):
        return math.acos(max(-1.0, min(1.0, x)))

    kite = (r + wall - apart) * (apart + r - wall) * (apart - r + wall) * (apart + r + wall)
    return (
        r * r * angle((apart**2 + r * r - wall * wall) / (2 * apart * r))
        + wall * wall * angle((apart**2 + wall * wall - r * r) / (2 * apart * wall))
        - 0.5 * math.sqrt(max(0.0, kite))
    )


def frustumInside(z, beside, height, width, scale=1, n=20000):
    """A cone's part inside the frustum of TestConeTipOnConicalWall, the frustum `scale` times as
    large (midpoint rule over height)."""
    step = abs(height) / n
    apart = 10 * scale - 4 * z / 6 + beside
    total = 0.0
    for i in range(n):
        along = (i + 0.5) * step
        level = z + math.copysign(along, height)
        if 0 <= level <= 6 * scale:
            total += lensArea(width * along / abs(height), 10 * scale - 4 * level / 6, apart)
    return total * step


def turned(point, quarter):
    """The point turned a quarter turn about Z when asked (the apex moved off the seam)."""
    return App.Rotation(V(0, 0, 1), 90 if quarter else 0).multVec(point)


class TestRevolveApexSeam(unittest.TestCase):
    def setUp(self):
        self.opened = []

    def tearDown(self):
        docs = App.listDocuments()
        for name in self.opened:
            if name in docs:
                App.closeDocument(name)

    def newDoc(self):
        """A fresh document per model"""
        doc = App.newDocument("TestRevolveApexSeam")
        self.opened.append(doc.Name)
        return doc

    def checkResult(self, feature, baseVolume, expected, label):
        """Right within 1e-6 of the base, or failed loudly; never a wrong Up-to-date result."""
        if not feature.isValid():
            return "loud"
        self.assertFalse(feature.Shape.isNull(), label)
        self.assertTrue(feature.Shape.isValid(), label)
        self.assertEqual(len(feature.Shape.Solids), 1, label)
        change = feature.Shape.Volume - baseVolume
        self.assertAlmostEqual(change, expected, delta=1e-6 * baseVolume, msg=label)
        return "right"

    def sketchModel(self, delta, groove=False, quarter=False):
        doc = self.newDoc()
        body = doc.addObject("PartDesign::Body", "Body")
        circle = body.newObject("Sketcher::SketchObject", "Circle")
        circle.AttachmentSupport = [(body.Origin.OriginFeatures[3], "")]
        circle.MapMode = "FlatFace"
        circle.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), R))
        doc.recompute()
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = circle
        pad.Length = H
        doc.recompute()
        baseVolume = pad.Shape.Volume
        tri = body.newObject("Sketcher::SketchObject", "Tri")
        # sketch x along x, sketch y along z, in the plane y = delta (turned with the apex)
        tri.Placement = App.Placement(
            turned(V(0, delta, 0), quarter),
            App.Rotation(V(0, 0, 1), 90 if quarter else 0).multiply(App.Rotation(V(1, 0, 0), 90)),
        )
        points = [V(R, Z0, 0), V(R, Z0 + HC, 0), V(R + W, Z0 + HC, 0)]
        for i in range(3):
            tri.addGeometry(Part.LineSegment(points[i], points[(i + 1) % 3]))
        doc.recompute()
        rev = body.newObject("PartDesign::Groove" if groove else "PartDesign::Revolution", "Rev")
        rev.Profile = tri
        rev.ReferenceAxis = (tri, ["Edge1"])
        rev.Angle = 360
        doc.recompute()
        expected = -(CONE - V_OUT) if groove else V_OUT
        return rev, baseVolume, expected

    def finModel(self, delta, bspline):
        doc = self.newDoc()
        slope = HC / W
        P = [V(R - 1, delta, Z0 - slope), V(R + W, delta, Z0 + HC), V(R - 1, delta, Z0 + HC)]
        flank = Part.LineSegment(P[0], P[1])
        edges = [
            flank.toBSpline().toShape() if bspline else flank.toShape(),
            Part.LineSegment(P[1], P[2]).toShape(),
            Part.LineSegment(P[2], P[0]).toShape(),
        ]
        wedge = Part.Face(Part.Wire(edges)).extrude(V(0, -3.0, 0))
        base = Part.makeCylinder(R, H).fuse(wedge)
        feature = doc.addObject("Part::Feature", "Base")
        feature.Shape = base
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = feature
        doc.recompute()
        tip = body.Tip
        shape = tip.Shape
        caps = [
            i
            for i, f in enumerate(shape.Faces)
            if f.Surface.__class__.__name__ == "Plane"
            and abs(f.BoundBox.YMax - delta) < 1e-6
            and abs(f.BoundBox.YMin - delta) < 1e-6
        ]
        ends = [
            j
            for j, v in enumerate(shape.Vertexes)
            if abs(v.Point.x - R) < 1e-6
            and abs(v.Point.y - delta) < 1e-6
            and (abs(v.Point.z - Z0) < 1e-6 or abs(v.Point.z - Z0 - HC) < 1e-6)
        ]
        self.assertEqual(len(caps), 1)
        self.assertEqual(len(ends), 2)
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.AttachmentSupport = [
            (tip, "Vertex%d" % (ends[0] + 1)),
            (tip, "Vertex%d" % (ends[1] + 1)),
        ]
        axis.MapMode = "TwoPointLine"
        rev = body.newObject("PartDesign::Revolution", "Rev")
        rev.Profile = (tip, ["Face%d" % (caps[0] + 1)])
        rev.ReferenceAxis = (axis, [""])
        rev.Angle = 360
        doc.recompute()
        return rev, base.Volume, V_OUT / 2

    def coneGrooveModel(self, delta):
        """Review r1: a Groove of the same triangle on a conical base, cone Part.makeCone(10, 6,
        6), whose wall leans in at atan(4 / 6), the tool's half angle: the tool lies outside and
        touches the wall along one line, so it removes nothing."""
        doc = self.newDoc()
        base = Part.makeCone(10, 6, 6)
        feature = doc.addObject("Part::Feature", "Base")
        feature.Shape = base
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = feature
        doc.recompute()
        r = 10 - 4 * Z0 / 6
        xa = math.sqrt(r * r - delta * delta)
        tri = body.newObject("Sketcher::SketchObject", "Tri")
        tri.Placement = App.Placement(V(0, delta, 0), App.Rotation(V(1, 0, 0), 90))
        points = [V(xa, Z0, 0), V(xa, Z0 + HC, 0), V(xa + W, Z0 + HC, 0)]
        for i in range(3):
            tri.addGeometry(Part.LineSegment(points[i], points[(i + 1) % 3]))
        doc.recompute()
        groove = body.newObject("PartDesign::Groove", "Groove")
        groove.Profile = tri
        groove.ReferenceAxis = (tri, ["Edge1"])
        groove.Angle = 360
        doc.recompute()
        return groove, base.Volume, 0.0

    def testGrooveTangentToConeWallAtSeam(self):
        """Review r1: removes nothing and stays one valid solid (the point check refused it, and
        the retry left two sliver faces, Up-to-date)."""
        for delta in (0.0, -1e-10, -1e-9, 1e-9):
            groove, base, expected = self.coneGrooveModel(delta)
            label = "cone groove delta %g" % delta
            self.assertEqual(self.checkResult(groove, base, expected, label), "right", label)

    @unittest.skipIf(App.GuiUp, "the console goes elsewhere")
    def testAKeptFirstResultIsNoWarning(self):
        """ops#1592: the retry only confirms the first result: nothing to tell, so nothing among
        the warnings. A result the retry really built is still told."""
        for delta in (-1e-10, -1e-9, 1e-9):
            groove, _base, _expected = self.coneGrooveModel(delta)
            groove.touch()
            log = self.recomputeCapturingStderr(groove.Document)
            self.assertTrue(groove.isValid())
            self.assertNotIn("OCCT missed", log, "cone groove delta %g" % delta)
        groove, _base, _expected = self.discGrooveModel(-1e-9, 8.0)
        groove.touch()
        log = self.recomputeCapturingStderr(groove.Document)
        self.assertIn("surfaces at the apex (built)", log)

    def discGrooveModel(self, delta, radius):
        """Review r3: the cone's apex part under a disc of the given radius, grooved into a
        cylinder of height Z0 + 1 (the profile from A: (0, 0), (0, 3), (radius, 3), (radius, 1.5),
        (1, 1.5)): the tool is hundreds of times the change, the cone's part inside the wall up to
        z = Z0 + 1."""
        doc = self.newDoc()
        base = Part.makeCylinder(R, Z0 + 1)
        feature = doc.addObject("Part::Feature", "Base")
        feature.Shape = base
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = feature
        doc.recompute()
        xa = math.sqrt(R * R - delta * delta)
        tri = body.newObject("Sketcher::SketchObject", "Disc")
        tri.Placement = App.Placement(V(0, delta, 0), App.Rotation(V(1, 0, 0), 90))
        offsets = [(0, 0), (0, HC), (radius, HC), (radius, HC / 2), (W / 2, HC / 2)]
        points = [V(xa + dx, Z0 + dz, 0) for dx, dz in offsets]
        for i in range(len(points)):
            tri.addGeometry(Part.LineSegment(points[i], points[(i + 1) % len(points)]))
        doc.recompute()
        groove = body.newObject("PartDesign::Groove", "Groove")
        groove.Profile = tri
        groove.ReferenceAxis = (tri, ["Edge1"])
        groove.Angle = 360
        doc.recompute()
        return groove, base.Volume, -insideVolume(1.0)

    def testGrooveUnderALargeToolBesideSeam(self):
        """Review r3: a large tool's small miss is not kept as agreeing with the retry."""
        for delta in (-1e-9, -1e-10):
            for radius in (8.0, 20.0):
                groove, base, expected = self.discGrooveModel(delta, radius)
                label = "disc %g groove delta %g" % (radius, delta)
                self.assertEqual(self.checkResult(groove, base, expected, label), "right", label)

    def testExpectedVolumes(self):
        """The geometric expectations themselves: V_out lies between 0 and the cone."""
        self.assertAlmostEqual(V_OUT, 6.483319, places=5)
        self.assertGreater(CONE - V_OUT, 0)
        self.assertAlmostEqual(insideVolume(1.0), 0.230241, places=5)
        self.assertAlmostEqual(insideVolume(HC), CONE - V_OUT, places=6)

    def testSketchRevolutionApexBesideSeam(self):
        """A sketch triangle's cone, apex in OCCT's window: adds V_out, not the whole cone."""
        for delta in (-1e-9, -1e-10):
            rev, base, expected = self.sketchModel(delta)
            self.assertEqual(self.checkResult(rev, base, expected, "delta %g" % delta), "right")

    def testSketchGrooveApexBesideSeam(self):
        """The same cone as a Groove removes its part inside the wall, not nothing."""
        for delta in (-1e-9, -1e-10):
            rev, base, expected = self.sketchModel(delta, groove=True)
            self.assertEqual(
                self.checkResult(rev, base, expected, "groove delta %g" % delta), "right"
            )

    def testFinRevolutionApexBesideSeam(self):
        """A wedge's cap revolved, apex in OCCT's window (the real row's shape): adds V_out / 2."""
        for delta, bspline in ((-1e-9, False), (-1e-10, False), (-1e-10, True), (-1e-9, True)):
            rev, base, expected = self.finModel(delta, bspline)
            label = "fin %s delta %g" % ("bspline" if bspline else "line", delta)
            self.assertEqual(self.checkResult(rev, base, expected, label), "right")

    def testControlsUnchanged(self):
        """Apex on the seam, outside OCCT's window, or a quarter turn away: right, as before."""
        cases = []
        for delta in (0.0, 1e-9, -1e-6):
            cases.append(("sketch delta %g" % delta, self.sketchModel, (delta,), {}))
            cases.append(("groove delta %g" % delta, self.sketchModel, (delta,), {"groove": True}))
            cases.append(("fin line delta %g" % delta, self.finModel, (delta, False), {}))
            cases.append(("fin bspline delta %g" % delta, self.finModel, (delta, True), {}))
        for delta in (0.0, -1e-9):
            cases.append(
                ("quarter delta %g" % delta, self.sketchModel, (delta,), {"quarter": True})
            )
            cases.append(
                (
                    "quarter groove delta %g" % delta,
                    self.sketchModel,
                    (delta,),
                    {"groove": True, "quarter": True},
                )
            )
        for label, build, args, kwargs in cases:
            rev, base, expected = build(*args, **kwargs)
            self.assertEqual(self.checkResult(rev, base, expected, label), "right", label)

    def elbowModel(self, noise, boreDepth=25.0, seam=0.0, unify=False):
        """ops#1324: a Groove joining two holes of radius ER, tangent to both along its arcs.

        A block holds a vertical bore whose mouth is on the top face z = 0 and a hole through
        the sketch plane, which contains the x axis and is tilted 45 degrees down. The profile is
        that hole's section cut by the chord on the x axis (its major segment), so the arc's ends
        are the revolution's poles. Turned 45 degrees about the chord, it ends as the major segment
        of the bore's mouth.
        The removed region is two horns at the poles, ELBOW_REMOVED (an integral over the tool in
        its own coordinates: 5.87 to 5.91; Monte Carlo 5.849 +- 0.12). The sketch is turned by
        `noise` radians about a skew axis, far inside the modeling tolerance. The bore's seam is
        turned by `seam` degrees about its axis; `unify` merges the base's faces as the refine's
        UnifySameDomain fallback does (ops#1323)."""
        doc = self.newDoc()
        s2 = math.sqrt(0.5)
        u0 = V(0, s2, -s2)  # the sketch's y: down the tilted plane
        n = V(0, s2, s2)  # the sketch normal, the tilted hole's axis
        block = Part.makeBox(80, 80, 40, V(-40, -40, -40))
        bore = Part.makeCylinder(ER, boreDepth, V(0, ED, -boreDepth), V(0, 0, 1))
        bore.rotate(V(0, ED, 0), V(0, 0, 1), seam)
        hole = Part.makeCylinder(ER, 30, u0 * ED - n * 15, n)
        stock = doc.addObject("Part::Feature", "Stock")
        shape = block.cut(bore).cut(hole)
        if unify:
            unifier = Part.ShapeUpgrade.UnifySameDomain(shape)
            unifier.build()
            shape = unifier.shape()
        stock.Shape = shape
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = stock
        doc.recompute()
        baseVolume = stock.Shape.Volume
        sk = body.newObject("Sketcher::SketchObject", "Elbow")
        tilt = App.Rotation(V(1, 0, 0), -45)
        if noise:
            tilt = App.Rotation(V(0.3, 0.5, math.sqrt(0.66)), math.degrees(noise)).multiply(tilt)
        sk.Placement = App.Placement(V(0, 0, 0), tilt)
        a = math.sqrt(ER * ER - ED * ED)
        start = math.atan2(-ED, a)
        sk.addGeometry(
            Part.ArcOfCircle(Part.Circle(V(0, ED, 0), V(0, 0, 1), ER), start, math.pi - start)
        )
        sk.addGeometry(Part.LineSegment(V(-a, 0, 0), V(a, 0, 0)))
        doc.recompute()
        groove = body.newObject("PartDesign::Groove", "Groove")
        groove.Profile = sk
        xAxis = [f for f in body.Origin.OriginFeatures if f.Name.startswith("X_Axis")][0]
        groove.ReferenceAxis = (xAxis, [""])  # the chord's line
        groove.Angle = 45
        return groove, baseVolume

    @staticmethod
    def recomputeCapturingStderr(doc):
        """Recompute, returning what went to the process's stderr meanwhile (the console's
        warnings under FreeCADCmd; empty where the console goes elsewhere, as in the GUI)."""
        with tempfile.TemporaryFile() as sink:
            sys.stderr.flush()
            saved = os.dup(2)
            os.dup2(sink.fileno(), 2)
            try:
                doc.recompute()
            finally:
                sys.stderr.flush()
                os.dup2(saved, 2)
                os.close(saved)
            sink.seek(0)
            return sink.read().decode("utf-8", "replace")

    def testGrooveTangentAtArcPoles(self):
        """ops#1324: right (one valid solid, ELBOW_REMOVED taken away) or refused by the result checks;
        never a wrong Up-to-date solid. The ops#1048 retry is skipped (the poles are an arc's ends,
        no straight edge revolves into a cone): every refusal by the apex check says so."""
        for noise in (0.0, 1e-15, 1e-13, 1e-11):
            groove, base = self.elbowModel(noise)
            label = "elbow noise %g" % noise
            log = self.recomputeCapturingStderr(groove.Document)
            self.assertNotIn("rebuilt with revolution surfaces at the apex (", log, label)
            if "OCCT missed where the revolution's apex meets the base; no straight" in log:
                self.assertIn("so it is not rebuilt with revolution surfaces (refused)", log, label)
            tool = groove.AddSubShape
            self.assertAlmostEqual(tool.Volume, ELBOW_TOOL, delta=1e-6 * ELBOW_TOOL, msg=label)
            # the tool turns towards the bore's mouth: it stays below the top face
            self.assertLess(max(v.Point.z for v in tool.Vertexes), 1e-6, label)
            if not groove.isValid():
                self.assertIn(
                    "Could not combine the revolution with the base", groove.getStatusString(), label
                )
                continue
            shape = groove.Shape
            self.assertTrue(shape.isValid(), label)
            self.assertEqual(len(shape.Solids), 1, label)
            # Measured on Windows only: OCCT's cut here flips on the last bits (ops#1324), which
            # other compilers and libms round differently
            if sys.platform == "win32":
                self.assertAlmostEqual(base - shape.Volume, ELBOW_REMOVED, delta=0.06, msg=label)

    def testGrooveOnBoreAcrossItsSeam(self):
        """ops#1324: the elbow on a base whose bore is one face across its surface's u origin, with
        no edge there (the refine's fallback merged FF1010 Case's bore so, and #77's cut then removed
        nothing). A bore of depth 10 is open where the 45-degree hole takes its wall under the
        chord, so the merge spans the seam. Every case is right (one valid solid, ELBOW_REMOVED taken
        away) or refused by the result checks; a retry on the base split at the origin, which logs
        its line, gives a right result."""
        across = 0
        for seam in (0, 60, 120, 180, 240, 300):
            for noise in (0.0, 1e-15, 1e-13):
                groove, base = self.elbowModel(noise, boreDepth=10.0, seam=seam, unify=True)
                label = "seam %d noise %g" % (seam, noise)
                bores = [
                    f
                    for f in groove.BaseFeature.Shape.Faces
                    if f.Surface.__class__.__name__ == "Cylinder"
                    and abs(abs(f.Surface.Axis.z) - 1) < 1e-9
                    and abs(f.Surface.Radius - ER) < 1e-9
                ]
                across += any(
                    f.ParameterRange[0] < -1e-6 or f.ParameterRange[1] > 2 * math.pi + 1e-6
                    for f in bores
                )
                log = self.recomputeCapturingStderr(groove.Document)
                if not groove.isValid():
                    self.assertIn(
                        "Could not combine the revolution with the base", groove.getStatusString(), label
                    )
                    continue
                shape = groove.Shape
                self.assertTrue(shape.isValid(), label)
                self.assertEqual(len(shape.Solids), 1, label)
                if sys.platform == "win32" or "periodic surfaces' origin" in log:
                    self.assertAlmostEqual(base - shape.Volume, ELBOW_REMOVED, delta=0.06, msg=label)
        # the merged bore spans its seam in at least one of the turns (the case it guards)
        self.assertGreaterEqual(across, 1)

    def testRotationRoundOffSnapped(self):
        """ops#1324: a quaternion component within 1e-15 of 0 (cos 90 deg round-off, as FF1010
        Case's sketch carries) is 0 in the rotation's matrix, so in a shape's location; a real
        component of 1e-14 is kept, and the Rotation itself keeps its component."""
        noisy = App.Rotation(0.0, 0.3826834323650898, 0.9238795325112867, 6.123233995736766e-17)
        exact = App.Rotation(0.0, 0.3826834323650898, 0.9238795325112867, 0.0)
        self.assertNotEqual(noisy.Q[3], 0.0)
        # the terms built from the round-off component: 0 in the exact turn
        terms = (1, 2, 4, 8)
        noisyBox = Part.makeBox(1, 2, 3)
        noisyBox.Placement = App.Placement(V(5, 6, 7), noisy)
        exactBox = Part.makeBox(1, 2, 3)
        exactBox.Placement = App.Placement(V(5, 6, 7), exact)
        self.assertEqual(noisyBox.Matrix.A, exactBox.Matrix.A)
        for i in terms:
            self.assertEqual(noisy.toMatrix().A[i], 0.0, i)
            self.assertEqual(noisyBox.Matrix.A[i], 0.0, i)
        self.assertNotEqual(noisy.Q[3], 0.0)
        real = App.Rotation(0.0, 0.3826834323650898, 0.9238795325112867, 1e-14)
        self.assertTrue(any(real.toMatrix().A[i] != 0.0 for i in terms))

    def testElbowWithConvertersRoundOff(self):
        """ops#1324: the elbow whose sketch carries a quaternion round-off like FF1010 Case's (a
        component of 6.1e-17 that is 0 in the exact turn; matrix terms 4.7e-17 and 1.1e-16 where
        the exact matrix has 0) makes the same tool and the same result as with the exact
        placement: the round-off is snapped away where the placement becomes the sketch's
        location."""
        exact, _ = self.elbowModel(0.0)
        noisy, _ = self.elbowModel(0.0)
        q = list(noisy.Profile[0].Placement.Rotation.Q)
        self.assertEqual(q[1], 0.0)
        # both sketches through the same constructor, one with the round-off component
        for groove, q1 in ((exact, 0.0), (noisy, 6.123233995736766e-17)):
            sk = groove.Profile[0]
            sk.Placement = App.Placement(sk.Placement.Base, App.Rotation(q[0], q1, q[2], q[3]))
        qe = exact.Profile[0].Placement.Rotation.Q
        qn = noisy.Profile[0].Placement.Rotation.Q
        self.assertEqual((qe[0], qe[2], qe[3]), (qn[0], qn[2], qn[3]))
        self.assertEqual(qe[1], 0.0)
        self.assertNotEqual(qn[1], 0.0)
        self.recomputeCapturingStderr(exact.Document)
        self.recomputeCapturingStderr(noisy.Document)
        # the Rotation keeps its component through the recompute
        self.assertNotEqual(noisy.Profile[0].Placement.Rotation.Q[1], 0.0)
        # the tool, whether the cut is accepted or refused
        self.assertFalse(exact.AddSubShape.isNull())
        self.assertEqual(exact.AddSubShape.Volume, noisy.AddSubShape.Volume)
        self.assertEqual(
            [tuple(v.Point) for v in exact.AddSubShape.Vertexes],
            [tuple(v.Point) for v in noisy.AddSubShape.Vertexes],
        )
        self.assertEqual(exact.isValid(), noisy.isValid())
        if exact.isValid():
            self.assertEqual(exact.Shape.Volume, noisy.Shape.Volume)
            self.assertEqual(len(exact.Shape.Faces), len(noisy.Shape.Faces))


class TestConeTipOnConicalWall(unittest.TestCase):
    """A cone whose tip lies on or just beside a conical wall is right or fails loudly (ops#1607).

    OCCT intersects two cones along the first one's lines, and the line through the other's tip
    meets it in a double point. Rounding noise, which changes with the angle about the base's axis,
    then decides the section: the result was valid, one solid, without a message, and its volume
    wrong, by up to 39 % of the cone with the tip on the wall and 98 % with it 1e-5 beside.

    Designed geometry, each model built by the test:
    - Base: a frustum about Z, radius 10 at z 0 and 6 at z 6.
    - Tool: a right triangle turned a full turn about its upright edge: a cone with its tip at
      height z, `beside` the wall (outward positive), of height h (negative: downward) and radius w
      there. The triangle's plane is turned about Z by an angle, which changes no volume.
    - Expected, geometric: the cone's part inside the frustum is the integral over height of the
      area common to two discs (frustumInside()). A Groove removes it, a Revolution adds the rest.
    - The same on a frustum ten times as large: measured inside a box round the cone, since a whole
      part's volume is known to about 1e-6 of it, more there than a small cone's error.
    """

    # z, beside, h, w, angle about Z
    ADDED = (
        (1.5, 0.0, 1.5, 2.0, 75),
        (1.5, 0.0, 2.0, 1.5, 285),
        (1.5, 0.0, 2.0, 1.5, 90),
        (2.5, 0.0, -1.5, 2.0, 210),
        (1.5, -1e-3, 2.0, 1.5, 60),
        (1.5, 1e-3, 1.5, 2.0, 60),
        (1.5, 1e-5, 2.0, 1.5, 30),
    )
    REMOVED = (
        (1.5, 0.0, 2.0, 1.5, 90),
        (1.5, 0.0, 1.5, 2.0, 255),
        (2.5, 0.0, -1.5, 2.0, 300),
    )
    # a frustum of radius 100 at z 0 and 60 at z 60: right on every build. The whole volumes of the
    # result and of the one it is checked against differ by 2e-4 to 4e-4 of the cone, those in a box
    # round the cone by 5e-7
    LARGE = (
        (20.0, -0.05, 4.0, 5.0, 330),
        (20.0, -0.05, -2.0, 5.0, 345),
        (40.0, -0.2, 2.0, 3.0, 315),
        (40.0, -0.2, -2.0, 5.0, 270),
    )
    # right on every build: nothing may change here
    CONTROLS = ((1.5, 0.0, 1.5, 2.0, 60), (3.0, 0.1, 2.0, 1.5, 30))

    def setUp(self):
        self.doc = App.newDocument("TestConeTipOnConicalWall")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def build(self, model, groove, scale=1):
        """The feature, the volume it adds (negative: removes), the right one and the cone's."""
        z, beside, h, w, angle = model
        frustum = Part.makeCone(10 * scale, 6 * scale, 6 * scale)
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = frustum
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        self.doc.recompute()
        triangle = body.newObject("Sketcher::SketchObject", "Triangle")
        triangle.Placement = App.Placement(
            V(0, 0, 0),
            App.Rotation(V(0, 0, 1), angle).multiply(App.Rotation(V(1, 0, 0), 90)),
        )
        tip = 10 * scale - 4 * z / 6 + beside
        points = [V(tip, z, 0), V(tip, z + h, 0), V(tip + w, z + h, 0)]
        for i in range(3):
            triangle.addGeometry(Part.LineSegment(points[i], points[(i + 1) % 3]))
        self.doc.recompute()
        kind = "PartDesign::Groove" if groove else "PartDesign::Revolution"
        turn = body.newObject(kind, "Turn")
        turn.Profile = triangle
        turn.ReferenceAxis = (triangle, ["Edge1"])
        turn.Angle = 360
        self.doc.recompute()
        cone = math.pi * w * w * abs(h) / 3
        inside = frustumInside(z, beside, h, w, scale)
        change = None
        if turn.isValid() and scale == 1:
            change = turn.Shape.Volume - frustum.Volume
        elif turn.isValid():
            box = turn.AddSubShape.BoundBox
            box.enlarge(1)
            box = Part.makeBox(
                box.XLength, box.YLength, box.ZLength, V(box.XMin, box.YMin, box.ZMin)
            )
            change = turn.Shape.common(box).Volume - frustum.common(box).Volume
        return turn, change, -inside if groove else cone - inside, cone

    def check(self, models, groove, atLeast, scale=1):
        built = 0
        for model in models:
            with self.subTest(model=model, groove=groove):
                turn, change, right, cone = self.build(model, groove, scale)
                if change is None:
                    self.assertIn("Could not combine the revolution", turn.getStatusString())
                    continue
                self.assertTrue(turn.Shape.isValid())
                self.assertEqual(len(turn.Shape.Solids), 1)
                self.assertAlmostEqual(change, right, delta=3e-4 * cone)
                built += 1
        self.assertGreaterEqual(built, atLeast)

    def testConeAdded(self):
        self.check(self.ADDED, False, 5)

    def testConeRemoved(self):
        self.check(self.REMOVED, True, 2)

    def testIntersect(self):
        """Right on every build: an Intersect keeps the cone's part inside the frustum. Nothing of the
        frustum is left outside it, and the check must not look for that."""
        for model in self.CONTROLS:
            with self.subTest(model=model):
                turn, _change, _right, cone = self.build(model, False)
                turn.Operation = "Common"
                self.doc.recompute()
                self.assertTrue(turn.isValid(), turn.getStatusString())
                self.assertAlmostEqual(
                    turn.Shape.Volume, frustumInside(*model[:4]), delta=3e-4 * cone
                )

    def testControls(self):
        for groove in (False, True):
            self.check(self.CONTROLS, groove, len(self.CONTROLS))

    def testTouchOnAnySize(self):
        """A groove whose cone leans as the frustum's wall does and touches it along a line, on the
        wall's seam and just beside it: it removes nothing, and is no failure on a large frustum."""
        for scale in (1, 1.4, 3, 10):
            for beside in (0.0, -1e-9, 1e-9):
                with self.subTest(scale=scale, beside=beside):
                    angle = math.degrees(beside / (10 * scale - 4 / 3))
                    model = (2.0, 0.0, 3.0, 2.0, angle)
                    turn = self.build(model, True, scale)[0]
                    self.assertTrue(turn.isValid(), turn.getStatusString())
                    self.assertTrue(turn.Shape.isValid())
                    self.assertEqual(len(turn.Shape.Solids), 1)
                    self.assertEqual(len(turn.Shape.Faces), 3)
                    whole = Part.makeCone(10 * scale, 6 * scale, 6 * scale).Volume
                    self.assertAlmostEqual(turn.Shape.Volume, whole, delta=1e-9 * whole)

    def testLargeBase(self):
        for groove in (False, True):
            self.check(self.LARGE, groove, len(self.LARGE), scale=10)


class TestStudioConeTip(unittest.TestCase):
    """The same revolutions as a studio's, combined with the part by a step: right or failed with a
    message, never silently wrong (ops#1611). The step had none of the checks a Body's revolution has.

    Models and expected volumes: TestConeTipOnConicalWall (a cone's tip by a frustum's wall) and
    TestRevolveApexSeam (a cone's apex by a cylinder's seam, sketchModel(); a tool that only touches a
    cone's wall and removes nothing, coneGrooveModel())."""

    def setUp(self):
        self.doc = App.newDocument("TestStudioConeTip")
        self.count = 0

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def change(self, base, placement, points, groove, **values):
        """What the studio's revolution of the outline about its first edge adds to a part of shape
        `base` (negative: removes); None where the feature or its step failed."""
        from PartDesignTests.TestStudioList import studioList
        from PartDesignTests.TestStudioOwner import makeOwner

        if self.count:
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("TestStudioConeTip")
        self.count += 1
        solid = self.doc.addObject("Part::Feature", "Base")
        solid.Shape = base
        studio = self.doc.addObject("App::Part", "S")
        body = self.doc.addObject("PartDesign::Body", "Body")
        studio.addObject(body)
        body.BaseFeature = solid
        self.doc.recompute()
        studioList(self.doc)
        profile = self.doc.addObject("Sketcher::SketchObject", "Profile")
        studio.addObject(profile)
        profile.Placement = placement
        for i in range(len(points)):
            profile.addGeometry(Part.LineSegment(points[i], points[(i + 1) % len(points)]))
        self.doc.recompute()
        turn = makeOwner(
            self.doc,
            studio,
            "Groove" if groove else "Revolution",
            "Turn",
            profile,
            ("Body",),
            ReferenceAxis=(profile, ["Edge1"]),
            Angle=360,
            **values,
        )
        self.doc.recompute()
        step = PartDesign.studioStepOf(turn, body)
        if not turn.isValid() or step is None or not step.isValid():
            return None
        self.assertTrue(step.Shape.isValid())
        self.assertEqual(len(step.Shape.Solids), 1)
        return step.Shape.Volume - base.Volume

    def checkTips(self, models, groove, atLeast):
        built = 0
        for z, beside, h, w, angle in models:
            with self.subTest(model=(z, beside, h, w, angle), groove=groove):
                tip = 10 - 4 * z / 6 + beside
                upright = App.Rotation(V(0, 0, 1), angle).multiply(App.Rotation(V(1, 0, 0), 90))
                change = self.change(
                    Part.makeCone(10, 6, 6),
                    App.Placement(V(0, 0, 0), upright),
                    [V(tip, z, 0), V(tip, z + h, 0), V(tip + w, z + h, 0)],
                    groove,
                )
                if change is None:
                    continue
                cone = math.pi * w * w * abs(h) / 3
                inside = frustumInside(z, beside, h, w)
                right = -inside if groove else cone - inside
                self.assertAlmostEqual(change, right, delta=3e-4 * cone)
                built += 1
        self.assertGreaterEqual(built, atLeast)

    def testTipOnConicalWall(self):
        self.checkTips(TestConeTipOnConicalWall.ADDED, False, 2)
        self.checkTips(TestConeTipOnConicalWall.REMOVED, True, 1)

    def testTipControls(self):
        """Right on every build."""
        self.checkTips(TestConeTipOnConicalWall.CONTROLS, False, 2)

    def apexChange(self, delta, groove, base, at):
        outline = [V(at, Z0, 0), V(at, Z0 + HC, 0), V(at + W, Z0 + HC, 0)]
        placement = App.Placement(V(0, delta, 0), App.Rotation(V(1, 0, 0), 90))
        return self.change(base, placement, outline, groove)

    def testApexBesideTheSeam(self):
        for groove, right in ((False, V_OUT), (True, V_OUT - CONE)):
            for delta in (0.0, -1e-10, -1e-9, 1e-9, -1e-6):
                with self.subTest(groove=groove, delta=delta):
                    change = self.apexChange(delta, groove, Part.makeCylinder(R, H), R)
                    if change is None:
                        # outside OCCT's window it is right on every build
                        self.assertIn(delta, (-1e-10, -1e-9))
                    else:
                        self.assertAlmostEqual(change, right, delta=3e-4 * CONE)

    def testIntersect(self):
        """Right on every build, as TestConeTipOnConicalWall's."""
        for z, beside, h, w, angle in TestConeTipOnConicalWall.CONTROLS:
            with self.subTest(z=z, angle=angle):
                tip = 10 - 4 * z / 6 + beside
                upright = App.Rotation(V(0, 0, 1), angle).multiply(App.Rotation(V(1, 0, 0), 90))
                base = Part.makeCone(10, 6, 6)
                change = self.change(
                    base,
                    App.Placement(V(0, 0, 0), upright),
                    [V(tip, z, 0), V(tip, z + h, 0), V(tip + w, z + h, 0)],
                    False,
                    Operation="Common",
                )
                self.assertIsNotNone(change)
                inside = frustumInside(z, beside, h, w)
                self.assertAlmostEqual(change + base.Volume, inside, delta=3e-3)

    def testLargeToolSmallCut(self):
        """A disc of radius 40 over the apex part, of which only the cone's tip reaches the wall: a
        groove that misses that differs by 3e-5 of its tool (discGrooveModel())."""
        points = [(0, 0), (0, HC), (40, HC), (40, HC / 2), (W / 2, HC / 2)]
        removed = insideVolume(1.0)
        for delta in (-1e-9, -1e-10, 1e-9):
            with self.subTest(delta=delta):
                change = self.change(
                    Part.makeCylinder(R, Z0 + 1),
                    App.Placement(V(0, delta, 0), App.Rotation(V(1, 0, 0), 90)),
                    [V(R + x, Z0 + z, 0) for x, z in points],
                    True,
                )
                if change is not None:
                    self.assertAlmostEqual(change, -removed, delta=0.02 * removed)

    def testToolThatOnlyTouches(self):
        """Right on every build, though the check at the apex alone refuses some of these."""
        for delta in (0.0, -1e-10, -1e-9, 1e-9):
            with self.subTest(delta=delta):
                r = 10 - 4 * Z0 / 6
                at = math.sqrt(r * r - delta * delta)
                change = self.apexChange(delta, True, Part.makeCone(10, 6, 6), at)
                self.assertIsNotNone(change)
                self.assertAlmostEqual(change, 0.0, delta=3e-4 * CONE)


if __name__ == "__main__":
    unittest.main()
