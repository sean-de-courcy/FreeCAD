# SPDX-License-Identifier: LGPL-2.1-or-later
# ***************************************************************************
# *   Copyright (c) 2026 FreeCAD-CH contributors                            *
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# ***************************************************************************

"""Onshape's pattern and mirror rules (FreeCAD-CH ops#640, B3-3b, A-2' d, B3-6, E-1).

- A copy entirely off the part is dropped silently: no lump, no new part, no error; a copy that
  reaches the part, even partly, merges (B3-3b, Reapply features off).
- When no copy reaches the part (a mirror whose image is entirely off it), the feature is red,
  "Could not create all instances as entered.", and adds nothing (A-2' d).
- A feature that makes a part of its own (the first feature, or one touching nothing) keeps its
  copies: each is a part.
- A pattern or mirror with no features is red ("Select features to pattern." / "... to mirror.")
  and adds nothing; a MultiTransform's step, which has none of its own, stays valid.
- Centered and Skip instances (rank 8, E-1); Distance as the spacing keeps it when the count
  changes (B3-6).
- Reapply on: an original that makes nothing at every instance contributes nothing, with a
  warning (Onshape gives none), while another original is made; a pattern that makes nothing at
  all is refused (ops#640, a replica's circular pattern; Onshape builds it).
- Reapply on, an up-to face or vertex another original of the pattern made (ops#963 A): each
  instance reads its own copy of it; a maker listed after its reader is a warning; a face made
  together with an earlier feature is that feature's, outside (ops#992); an outside face stays
  the same face at every instance (Onshape O6).

Designed models, built by each test:
- Block: a 40 x 20 x 10 pad, x -20..20, y -10..10, z 0..10: 8000.
- Boss: a 5 x 5 x 5 pad on the block's top, x 9..14, y -2.5..2.5, z 10..15: 125. Its copies along
  X 10 apart are at x 19..24 (on the block's top for x 19..20: merged) and x 29..34 (in the air).
- Stub: a 4 x 4 x 5 pad on the block's top centred at the origin, z 10..15: 80.
- Square: a 40 x 40 x 10 pad centred at the origin (16000) with a 4 x 4 x 5 boss at x 12..16,
  y -2..2 (80), for the circular pattern about Z.
- Tunnelled block: a 40 x 40 x 5 block with a slot, a tunnel up to the slot's wall and a hole, for
  a half-turn pattern whose tunnel instance has no length (tunnelled()).
"""

import math
import os
import unittest

import FreeCAD as App
import Part

from PartDesignTests.Scenarios import models

V = App.Vector

BLOCK = 40 * 20 * 10
BOSS = 5 * 5 * 5
STUB = 4 * 4 * 5
SQUARE = 40 * 40 * 10


# -- FreeCAD-CH ops#1041: pattern copies' narrow gaps to the part closed ---------------------------
# Pattern copies stay rigid, and a narrow gap between an adding copy and the part is closed
# (FreeCAD-CH ops#1041; ops repo notes/pattern-gap-close-1041-design.md, tests C1-C24). Mixed into TestPatternRules (its setUp and tearDown).
#
# Onshape (RB120, RB143, RB151, RB152, RB156, RB157, RB158): a FEATURE pattern's copy is the seed's
# tool moved, never re-derived; with Reapply on, a copy's face that stands at most about 0.00825 off
# the part is closed (the gap becomes material), unless that face's edge on the part crosses the wall
# reaching more than about 0.0054 outside it or 0.015 inside it. A Remove's copies are never closed.
#
# Designed geometry only (INSTRUCTIONS 19). Two models:
# - the tilted post (scripts/repro_1041_tilted_post.py, sk1041's B rows): a flange r 15, a post r 12
#   tilted by t degrees, a lens ridge 0.25 high whose flat side is the post's trace at the flange,
#   patterned about z;
# - model G (RB143): flange r 15, post r 12 about (cx, cy), a lens ridge on the post's +x side whose
#   flat side is the post's circle about the origin, patterned twice over 360 (one copy at 180 deg).
# Expected gains come from integrators that use no boolean (scripts/repro_1041_refvol.py,
# scripts/pattern_gap_1041_vol.py, A(d) of sk1041) and from Onshape's rows.

# The tilted post (repro_1041_tilted_post.py's defaults)
R, H, RHO, DC = 12.0, 0.25, 1.0, 0.03
FL_R, FL_H, POST_H = 15.0, 2.0, 3.0


def kinds(shape):
    out = {}
    for face in shape.Faces:
        name = type(face.Surface).__name__
        out[name] = out.get(name, 0) + 1
    return out


def xyPlane(body):
    return [o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane"][0]


def planeSketch(body, name, z=0.0, rotation=None, base=None):
    sk = body.newObject("Sketcher::SketchObject", name)
    sk.AttachmentSupport = (xyPlane(body), [""])
    sk.MapMode = "FlatFace"
    sk.AttachmentOffset = App.Placement(base or V(0, 0, z), rotation or App.Rotation())
    return sk


def flange(body, radius=FL_R):
    sk = planeSketch(body, "FlangeSketch")
    sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), radius))
    pad = body.newObject("PartDesign::Pad", "Flange")
    pad.Profile = sk
    pad.Length = FL_H
    return sk, pad


def lensSketch(body, name, small, big, z=FL_H, rotation=None):
    """A lens: the arc of `small` outside `big`, closed by the arc of `big` inside `small`"""
    xy = lambda q: (q.X, q.Y) if hasattr(q, "X") else (q.x, q.y)
    pts = [V(x, y, 0) for x, y in (xy(q) for q in small.intersect(big))]
    assert len(pts) == 2, pts

    def arc(curve, p, q):
        a, b = curve.parameter(p), curve.parameter(q)
        if b < a:
            b += 2 * math.pi
        return a, b

    def mid(curve, a, b):
        return curve.value((a + b) / 2)

    sk = planeSketch(body, name, z)
    centre = small.Center
    for p, q in ((pts[0], pts[1]), (pts[1], pts[0])):
        a, b = arc(small, p, q)
        # the small circle's arc outside big: farther from big's centre than big's own points there
        m = mid(small, a, b)
        if (m - big.Center).Length > (pts[0] - big.Center).Length:
            sk.addGeometry(Part.ArcOfCircle(small, a, b))
            break
    for p, q in ((pts[0], pts[1]), (pts[1], pts[0])):
        a, b = arc(big, p, q)
        if (mid(big, a, b) - centre).Length < small.Radius:
            if isinstance(big, Part.Ellipse):
                sk.addGeometry(Part.ArcOfEllipse(big, a, b))
            else:
                sk.addGeometry(Part.ArcOfCircle(big, a, b))
            break
    assert sk.GeometryCount == 2, name
    if rotation is not None:
        sk.AttachmentOffset = App.Placement(V(0, 0, z), rotation)
    return sk


class PatternGapCloseCases:
    """ops#1041's cases (C1-C24), run as TestPatternRules' own"""

    # -- models ----------------------------------------------------------------------------------

    def tiltedPost(self, tilt=2.0, n=40, angle=360.0, refine=True, reapply=True, pocket=False,
                   seedTurn=0.0, post=POST_H, removeToo=False):
        """sk1041's B model: returns (body, ridge, pattern), recomputed"""
        tr = math.radians(tilt)
        off = H * math.tan(tr)
        a = R / math.cos(tr)
        body = self.doc.addObject("PartDesign::Body", "Body")
        sk0, _ = flange(body)
        axis = V(math.sin(tr), 0, math.cos(tr))
        start = V(-off, 0, FL_H) - axis * 1.0
        sk1 = body.newObject("Sketcher::SketchObject", "PostSketch")
        sk1.AttachmentSupport = (xyPlane(body), [""])
        sk1.MapMode = "FlatFace"
        sk1.AttachmentOffset = App.Placement(start, App.Rotation(V(0, 1, 0), tilt))
        sk1.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), R))
        padPost = body.newObject("PartDesign::Pad", "Post")
        padPost.Profile = sk1
        padPost.Length = post + 1.0
        self.doc.recompute()
        ell = Part.Ellipse(V(-off, 0, 0), a, R) if tilt else Part.Circle(V(0, 0, 0), V(0, 0, 1), R)
        circ = Part.Circle(V(-off + a - DC, 0, 0), V(0, 0, 1), RHO)
        if seedTurn:
            # the sketch's frame turned about z, its curves turned back: the same lens in another frame
            back = App.Placement(V(), App.Rotation(V(0, 0, 1), -seedTurn))
            ell.transform(back.toMatrix())
            circ.transform(back.toMatrix())
        sk2 = lensSketch(body, "RidgeSketch", circ, ell,
                         rotation=App.Rotation(V(0, 0, 1), seedTurn) if seedTurn else None)
        if pocket:
            # cut 0.25 down into the flange: the floors at z 1.75 (RB148 K1.2)
            ridge = body.newObject("PartDesign::Pocket", "Ridge")
            ridge.Profile = sk2
            ridge.Length = H
        else:
            ridge = body.newObject("PartDesign::Pad", "Ridge")
            ridge.Profile = sk2
            ridge.Length = H
        originals = [ridge]
        if removeToo:
            originals.append(self.clearHole(body))
        self.doc.recompute()
        pat = body.newObject("PartDesign::PolarPattern", "Ring")
        pat.Originals = originals
        pat.Axis = (sk2, ["N_Axis"])
        pat.Angle = angle
        pat.Occurrences = n
        pat.Refine = refine
        pat.Reapply = reapply
        body.Tip = pat
        self.doc.recompute()
        return body, ridge, pat

    def clearHole(self, body):
        """A Remove clear of the ridges: a small hole through the flange near the axis"""
        sk = planeSketch(body, "HoleSketch")
        sk.addGeometry(Part.Circle(V(6, 0, 0), V(0, 0, 1), 0.1))
        hole = body.newObject("PartDesign::Pocket", "Hole")
        hole.Profile = sk
        hole.Type = "ThroughAll"
        hole.Reversed = True
        return hole

    def modelG(self, cx, cy, reapply=True, external=False, ridgeLift=0.0, post="solid",
               mirror=False, roundCorner=False):
        """RB143's model G: returns (body, ridge, pattern), recomputed"""
        body = self.doc.addObject("PartDesign::Body", "Body")
        sk0, _ = flange(body)
        sk1 = planeSketch(body, "PostSketch", FL_H)
        sk1.addGeometry(Part.Circle(V(cx, cy, 0), V(0, 0, 1), 12))
        if post == "tube":
            # a wall 0.005 thick: thinner than the slab's depth (g 0.004 + m 0.01)
            sk1.addGeometry(Part.Circle(V(cx, cy, 0), V(0, 0, 1), 11.995))
        padPost = body.newObject("PartDesign::Pad", "Post")
        padPost.Profile = sk1
        padPost.Length = 3
        self.doc.recompute()
        if post == "hole":
            # a hole 0.1 deep just behind the wall the copy faces (x cx - 12), under a skin 0.003 thick: the
            # rays see the wall, the slab's far face (0.014 in) lies in the hole
            skh = planeSketch(body, "PostHoleSketch", FL_H + 3)
            skh.addGeometry(Part.Circle(V(cx - 12 + 0.053, cy, 0), V(0, 0, 1), 0.05))
            hole = body.newObject("PartDesign::Pocket", "PostHole")
            hole.Profile = skh
            hole.Length = 3.5
            self.doc.recompute()
        # the seed's flat side lies on the post; its copy at 180 deg stands 2 cx off it at -x
        big = Part.Circle(V(cx, cy, 0), V(0, 0, 1), 12)
        small = Part.Circle(V(cx + 11.97, cy, 0), V(0, 0, 1), 1)
        if roundCorner:
            sk2 = self.roundedLens(body, small, big, 0.02, FL_H + ridgeLift)
        else:
            sk2 = lensSketch(body, "RidgeSketch", small, big, z=FL_H + ridgeLift)
        if external:
            sk2.addExternal("PostSketch", "Edge1")
        ridge = body.newObject("PartDesign::Pad", "Ridge")
        ridge.Profile = sk2
        ridge.Length = 0.25
        self.doc.recompute()
        last = ridge
        if mirror:
            pat = body.newObject("PartDesign::Mirrored", "Ring")
            pat.Originals = [last]
            pat.MirrorPlane = (sk0, ["V_Axis"])
        else:
            pat = body.newObject("PartDesign::PolarPattern", "Ring")
            pat.Originals = [last]
            pat.Axis = (sk0, ["N_Axis"])
            pat.Angle = 360
            pat.Occurrences = 2
        pat.Reapply = reapply
        body.Tip = pat
        self.doc.recompute()
        return body, ridge, pat

    def roundedLens(self, body, small, big, r, z):
        """The lens with its +y tip rounded by a circle r tangent to both arcs (inside small, outside big)"""
        cs, cb = small.Center, big.Center
        rs, rb = small.Radius - r, big.Radius + r
        # the fillet centre: |c - cs| = rs and |c - cb| = rb, the +y solution
        d = (cs - cb).Length
        ex = (cs - cb) * (1 / d)
        ey = V(-ex.y, ex.x, 0)
        x = (rb * rb - rs * rs + d * d) / (2 * d)
        y = math.sqrt(rb * rb - x * x)
        c = cb + ex * x + ey * (y if (cb + ey * y).y > (cb - ey * y).y else -y)
        ts = cs + (c - cs) * (small.Radius / rs)
        tb = cb + (c - cb) * (big.Radius / rb)
        xy = lambda q: (q.X, q.Y) if hasattr(q, "X") else (q.x, q.y)
        low = min((V(*xy(q), 0) for q in small.intersect(big)), key=lambda q: q.y)
        sk = planeSketch(body, "RidgeSketch", z)

        def ccw(curve, p, q):
            a0, b0 = curve.parameter(p), curve.parameter(q)
            return (a0, b0 + 2 * math.pi) if b0 < a0 else (a0, b0)
        sk.addGeometry(Part.ArcOfCircle(small, *ccw(small, low, ts)))
        corner = Part.Circle(c, V(0, 0, 1), r)
        sk.addGeometry(Part.ArcOfCircle(corner, *ccw(corner, ts, tb)))
        sk.addGeometry(Part.ArcOfCircle(big, *ccw(big, low, tb)))
        return sk

    # -- checks ----------------------------------------------------------------------------------

    def assertBuilds(self, pat, faces=None, kindsWanted=None, gain=None, base=None, tol=2e-4,
                     warning=False):
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Shells), 1)
        if faces is not None:
            self.assertEqual(len(shape.Faces), faces, kinds(shape))
        if kindsWanted is not None:
            self.assertEqual(kinds(shape), kindsWanted)
        if gain is not None:
            self.assertAlmostEqual(self.added(shape, base), gain, delta=tol)
        if not warning:
            self.assertNotIn("Warning", pat.State, pat.getStatusString())
        return shape

    @staticmethod
    def added(shape, base):
        """The material the pattern added over the part: read from the difference itself, since shape.Volume less
        the part's volume loses about 4e-4 on the tilted ring at 20 copies (OCCT's volume of a large part)"""
        return shape.cut(base.Shape).Volume

    def flatSides(self, shape, cx, cy):
        """The copy's own flat side in model G: a cylinder r 12 about (-cx, -cy)"""
        return [
            f for f in shape.Faces
            if isinstance(f.Surface, Part.Cylinder) and abs(f.Surface.Radius - 12) < 1e-6
            and math.hypot(f.Surface.Center.x + cx, f.Surface.Center.y + cy) < 1e-7
        ]

    @staticmethod
    def gainG(g):
        """The closed copy of model G: a quarter of A(11.97 + g), sk1041's closed form (RB143)"""
        return {0.002: 0.385651, 0.004: 0.386650, 0.007: 0.388150, 0.008: 0.388650,
                0.00825: 0.388775}[g]

    # -- C1-C5: the tilted-post ring ---------------------------------------------------------------

    def testC1Ring40(self):
        body, ridge, pat = self.tiltedPost(2.0)
        shape = self.assertBuilds(pat, faces=46, kindsWanted={"Cylinder": 42, "Plane": 4},
                                  gain=14.707297, base=ridge)
        self.assertNotIn("SurfaceOfExtrusion", kinds(shape))

    def testC2FirstN(self):
        gains = {2: 0.377645, 3: 0.755461, 5: 1.511923, 8: 2.648811, 12: 4.164764, 20: 7.169232, 39: 14.334549}
        previous = 0.0
        for n, gain in gains.items():
            body, ridge, pat = self.tiltedPost(2.0, n=n, angle=9.0 * (n - 1))
            self.assertBuilds(pat, faces=7 + (n - 1), gain=gain, base=ridge)
            self.assertGreater(gain, previous)
            previous = gain
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")
        # 39 to 40 rises by one more copy (B3)
        self.assertAlmostEqual(14.707297 - previous, 0.372748, delta=2e-6)

    def testC3Ring20AndRefineOff(self):
        body, ridge, pat = self.tiltedPost(2.0, n=20)
        self.assertBuilds(pat, faces=45, kindsWanted={"Cylinder": 22, "Plane": 23},
                          gain=7.259784, base=ridge)
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")
        body, ridge, pat = self.tiltedPost(2.0, refine=False)
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Shells), 1)
        self.assertAlmostEqual(self.added(shape, ridge), 14.707297, delta=2e-4)

    def testC4OtherTilts(self):
        for tilt, gain in ((0.5, 14.764341), (3.0, 14.714238)):
            body, ridge, pat = self.tiltedPost(tilt)
            shape = self.assertBuilds(pat, faces=46, gain=gain, base=ridge)
            self.assertNotIn("SurfaceOfExtrusion", kinds(shape))
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC5UprightUnchanged(self):
        for n, faces, gain in ((40, 46, 14.801327), (20, 45, 7.308369)):
            body, ridge, pat = self.tiltedPost(0.0, n=n)
            self.assertBuilds(pat, faces=faces, gain=gain, base=ridge)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC5RidgeAndRingRowsUnchanged(self):
        """B9 (RB51's ridge) and B10 (sk1126b's rows): no near-coincident sides, so the fix changes nothing"""
        for reapply in (True, False):
            body = self.doc.addObject("PartDesign::Body", "Body")
            sk0 = planeSketch(body, "BaseSketch")
            self.rectangle(sk0, -15, -15, 15, 15)
            base = body.newObject("PartDesign::Pad", "Base")
            base.Profile = sk0
            base.Length = 3
            sk1 = planeSketch(body, "SeedSketch", 3)
            self.rectangle(sk1, 4, -0.75, 14, 0.75)
            pad = body.newObject("PartDesign::Pad", "Seed")
            pad.Profile = sk1
            pad.Length = 2
            self.doc.recompute()
            pat = body.newObject("PartDesign::PolarPattern", "Ring")
            pat.Originals = [pad]
            pat.Axis = (self.zAxisThrough(body, 3.0), ["Edge"])
            pat.Angle = 360
            pat.Occurrences = 40
            pat.Reapply = reapply
            body.Tip = pat
            self.doc.recompute()
            shape = self.assertBuilds(pat, faces=168)
            self.assertAlmostEqual(shape.Volume - 2730.0, 711.92465, delta=1e-2)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")
        for w, faces, volume in ((2.0, 123, 4893.272375), (0.5, 163, 2005.413826)):
            body = self.doc.addObject("PartDesign::Body", "Body")
            sk0 = planeSketch(body, "BaseSketch")
            sk0.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 10))
            sk0.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 6))
            base = body.newObject("PartDesign::Pad", "Base")
            base.Profile = sk0
            base.Length = 5
            sk1 = planeSketch(body, "SeedSketch")
            self.rectangle(sk1, 8, -w / 2, 20, w / 2)
            pad = body.newObject("PartDesign::Pad", "Seed")
            pad.Profile = sk1
            pad.Length = 5
            self.doc.recompute()
            pat = body.newObject("PartDesign::PolarPattern", "Ring")
            pat.Originals = [pad]
            pat.Axis = (sk0, ["N_Axis"])
            pat.Angle = 360
            pat.Occurrences = 40
            pat.Reapply = True
            body.Tip = pat
            self.doc.recompute()
            shape = self.assertBuilds(pat, faces=faces)
            self.assertAlmostEqual(shape.Volume, volume, delta=1e-2)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def zAxisThrough(self, body, x):
        """A datum line along z through (x, 0, 0)"""
        line = body.newObject("PartDesign::Line", "Axis")
        line.MapMode = "Deactivated"
        line.Placement = App.Placement(V(x, 0, 0), App.Rotation())
        self.doc.recompute()
        return line

    # -- C6-C10, C13, C14, C16: model G ------------------------------------------------------------

    def testC6ClosedUpToTheLimit(self):
        for g in (0.002, 0.004, 0.008, 0.00825):
            cx = g / 2
            body, ridge, pat = self.modelG(cx, 0)
            shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + 2, gain=self.gainG(g),
                                      base=ridge)
            self.assertEqual(self.flatSides(shape, cx, 0), [])
            self.assertTrue(shape.isInside(V(-12, 0, 2.1), 1e-9, False))
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC6OpenOverTheLimit(self):
        for g in (0.0085, 0.02, 0.2):
            cx = g / 2
            body, ridge, pat = self.modelG(cx, 0)
            shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + 3, gain=0.384651,
                                      base=ridge)
            flat = self.flatSides(shape, cx, 0)
            self.assertEqual(len(flat), 1)
            self.assertAlmostEqual(flat[0].Area, 0.500546, delta=1e-5)
            self.assertFalse(shape.isInside(V(-12, 0, 2.1), 1e-9, False))
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC7ExternalGeometry(self):
        for g, closed in ((0.002, True), (0.2, False)):
            body, ridge, pat = self.modelG(g / 2, 0, external=True)
            shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + (2 if closed else 3))
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC8CrossingEdge(self):
        for w, closed in ((0.001, True), (0.003, True), (0.005, True), (0.0055, False),
                          (0.006, False)):
            body, ridge, pat = self.modelG(0, 6 * w)
            shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + (2 if closed else 3))
            self.assertEqual(len(self.flatSides(shape, 0, 6 * w)), 0 if closed else 1, w)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC9DeepInsideStaysOpen(self):
        body, ridge, pat = self.modelG(-0.004, 0.072)
        shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + 3, gain=0.380835, base=ridge)
        flat = self.flatSides(shape, -0.004, 0.072)
        self.assertEqual(len(flat), 1)
        self.assertAlmostEqual(flat[0].Area, 0.101805, delta=1e-5)

    def testC9bShallowInsideCloses(self):
        for cx, cy in ((-0.002, 0.036), (-0.001, 0.030), (-0.0005, 0.018)):
            body, ridge, pat = self.modelG(cx, cy)
            shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + 2)
            self.assertEqual(self.flatSides(shape, cx, cy), [])
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC10CrossingBetweenSamples(self):
        body, ridge, pat = self.modelG(0.001675, 0.0219)
        shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + 3)
        self.assertEqual(len(self.flatSides(shape, 0.001675, 0.0219)), 1)

    def assertCantClose(self, pat, what=None):
        """R5a as the design's literal stop (reviews pr1041-r1 to r4): a gap that qualifies but can't be closed
        exactly is an error on the pattern, never silent"""
        self.assertFalse(pat.isValid(), what)
        self.assertIn("can't be closed exactly", pat.getStatusString(), what)

    def testC13UnsoundSlabStops(self):
        for post, corner in (("tube", False), ("hole", False), ("solid", True)):
            body, ridge, pat = self.modelG(0.002, 0, post=post, roundCorner=corner)
            self.assertCantClose(pat, post)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC14TouchesNothing(self):
        body, ridge, pat = self.modelG(0.002, 0, ridgeLift=0.005)
        self.assertFalse(pat.isValid())
        self.assertIn("touches nothing", pat.getStatusString())

    def testC16ReapplyOffMirror(self):
        body, ridge, pat = self.modelG(0.001, 0, reapply=False)
        shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + 3)
        self.assertEqual(len(self.flatSides(shape, 0.001, 0)), 1)
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")
        body, ridge, pat = self.modelG(0.001, 0, mirror=True)
        shape = self.assertBuilds(pat, faces=len(ridge.Shape.Faces) + 2)

    def rectangle(self, sk, x0, y0, x1, y1):
        pts = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))

    def testC17Corner(self):
        """A block's copy lands in a corner: 0.004 off one wall (closed), 0.02 off the other (kept)"""
        body = self.doc.addObject("PartDesign::Body", "Body")
        sk0 = planeSketch(body, "FlangeSketch")
        self.rectangle(sk0, -3, -3, 10, 4)
        flangePad = body.newObject("PartDesign::Pad", "Flange")
        flangePad.Profile = sk0
        flangePad.Length = FL_H
        # an L of two walls: x >= 6.004 and y <= -0.02
        skw = planeSketch(body, "WallSketch", FL_H)
        pts = [V(3, -2, 0), V(8, -2, 0), V(8, 3, 0), V(6.004, 3, 0), V(6.004, -0.02, 0), V(3, -0.02, 0)]
        for i in range(len(pts)):
            skw.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % len(pts)]))
        walls = body.newObject("PartDesign::Pad", "Walls")
        walls.Profile = skw
        walls.Length = 3
        self.doc.recompute()
        self.assertTrue(walls.isValid(), walls.getStatusString())
        skb = planeSketch(body, "BlockSketch", FL_H)
        self.rectangle(skb, 0, 0, 1, 1)
        block = body.newObject("PartDesign::Pad", "Block")
        block.Profile = skb
        block.Length = 0.25
        self.doc.recompute()
        pat = body.newObject("PartDesign::LinearPattern", "Row")
        pat.Originals = [block]
        pat.Direction = (sk0, ["H_Axis"])
        pat.Length = 5
        pat.Occurrences = 2
        pat.Reapply = True
        body.Tip = pat
        self.doc.recompute()
        shape = self.assertBuilds(pat, gain=0.25 + 0.004 * 0.25, base=block, tol=1e-6)
        planes = [f for f in shape.Faces if isinstance(f.Surface, Part.Plane)]

        def at(axis, value):
            return [f for f in planes if abs(getattr(f.Surface.Axis, axis)) > 0.999
                    and abs(getattr(f.CenterOfMass, axis) - value) < 1e-7
                    and 5 < f.CenterOfMass.x < 6.1 and 0 <= f.CenterOfMass.y <= 1]
        self.assertEqual(at("x", 6.0), [], "the 0.004 gap is closed")
        self.assertEqual(len(at("y", 0.0)), 1, "the 0.02 gap is kept")
        self.assertTrue(shape.isInside(V(6.002, 0.5, 2.1), 1e-9, False))
        self.assertFalse(shape.isInside(V(5.5, -0.01, 2.1), 1e-9, False))

    def testC18ReferenceSurvivesTheCount(self):
        """A reference to copy 7's outer cylinder made at 40 copies follows copy 7 to 41 and back"""
        body, ridge, pat = self.tiltedPost(2.0)
        self.assertTrue(pat.isValid(), pat.getStatusString())
        angle = math.radians(6 * 9.0)
        best = None
        for i, face in enumerate(pat.Shape.Faces):
            if isinstance(face.Surface, Part.Cylinder) and abs(face.Surface.Radius - RHO) < 1e-6:
                c = face.Surface.Center
                d = abs(math.atan2(c.y, c.x) - angle)
                if best is None or d < best[0]:
                    best = (d, "Face%d" % (i + 1))
        self.assertLess(best[0], 0.05)
        point = body.newObject("PartDesign::Point", "OnCopy7")
        point.AttachmentSupport = (pat, [best[1]])
        point.MapMode = "CenterOfMass"
        self.doc.recompute()
        self.assertTrue(point.isValid(), point.getStatusString())

        def turn():
            p = point.Placement.Base
            return math.degrees(math.atan2(p.y, p.x))
        at40 = turn()
        self.assertAlmostEqual(at40, 54.0, delta=1.0)
        pat.Occurrences = 41
        self.doc.recompute()
        self.assertTrue(point.isValid(), point.getStatusString())
        self.assertAlmostEqual(turn(), at40 * 40 / 41, delta=0.2)
        pat.Occurrences = 40
        self.doc.recompute()
        self.assertTrue(point.isValid(), point.getStatusString())
        self.assertAlmostEqual(turn(), at40, delta=1e-6)

    def testC19ReapplyOffStaysLoud(self):
        """R1, R2: with Reapply off nothing is closed, and the tilted ring stays loud, never silent"""
        for n in (40, 8):
            body, ridge, pat = self.tiltedPost(2.0, n=n, angle=360.0 if n == 40 else 9.0 * (n - 1),
                                               reapply=False)
            if pat.isValid():
                shape = pat.Shape
                self.assertEqual(len(shape.Solids), 1, n)
                gain = shape.Volume - ridge.Shape.Volume
                self.assertGreater(gain, 0.0, n)
                self.assertLessEqual(gain, (n - 1) * ridge.AddSubShape.Volume + 1e-6, n)
            else:
                self.assertTrue(pat.getStatusString(), n)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    # -- C11, C12, C15: removes, steep tilts, the instance path -----------------------------------

    def testC11RemoveStaysRigid(self):
        """RB148 K1.2: a Remove's copies cut rigidly. Every copy and the seed keep their flat side, and the 40 floors
        are one plane at z 1.75. Onshape: 87 faces (CYL 42, EXTRUDED 40, PLANE 5), the flat sides EXTRUDED
        0.44182..0.500547 at z 1.75..2: the strips (0.0294) left between overlapping neighbouring walls are merged
        into the flat sides, as refine's elliptic-extrusion type does. Not asserted, open (ops#1373): the fork makes
        7 planes where Onshape makes 5"""
        body, ridge, pat = self.tiltedPost(2.0, pocket=True)
        if not pat.isValid():
            return  # loud before the fix as well: filed, never silent
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        ext = [f for f in shape.Faces if type(f.Surface).__name__ == "SurfaceOfExtrusion"]
        areas = sorted(f.Area for f in ext)
        self.assertEqual(len(ext), 40, (kinds(shape), areas))
        for f in ext:
            self.assertTrue(0.44182 - 1e-4 < f.Area < 0.500547 + 1e-4, (f.Area, areas))
            self.assertGreater(f.BoundBox.ZMin, 1.75 - 1e-6)
            self.assertLess(f.BoundBox.ZMax, 2.0 + 1e-6)
        self.assertAlmostEqual(areas[0], 0.44182, delta=1e-4)
        self.assertAlmostEqual(areas[-1], 0.500547, delta=1e-4)
        floors = [f for f in shape.Faces if isinstance(f.Surface, Part.Plane)
                  and abs(f.BoundBox.ZMax - 1.75) < 1e-7 and abs(f.BoundBox.ZMin - 1.75) < 1e-7]
        self.assertEqual(len(floors), 1)
        self.assertAlmostEqual(floors[0].Area, 60.739, delta=5e-3)

    def testC12SteepTiltNeverSilent(self):
        tr = math.radians(5.0)
        for n in (40, 3, 5, 8):
            body, ridge, pat = self.tiltedPost(5.0, n=n, angle=360.0 if n == 40 else 9.0 * (n - 1),
                                               post=POST_H + 2.0)
            if pat.isValid():
                shape = pat.Shape
                self.assertEqual(len(shape.Solids), 1, n)
                gain = shape.Volume - ridge.Shape.Volume
                self.assertGreater(gain, 0.0)
                # rigid copies plus, per copy, at most its flat side (about 0.5) x T_gap
                self.assertLess(gain, (n - 1) * (ridge.AddSubShape.Volume + 0.5 * 0.008375) + 1e-6)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    def testC15InstancePathAndSeedTurn(self):
        body, ridge, pat = self.tiltedPost(2.0, removeToo=True)
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertNotIn("SurfaceOfExtrusion", kinds(shape))
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")
        for turn in (45.0, 180.0):
            body, ridge, pat = self.tiltedPost(2.0, seedTurn=turn)
            shape = self.assertBuilds(pat)
            self.assertNotIn("SurfaceOfExtrusion", kinds(shape))
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    # -- C20: rule 3a holds between the samples (review pr1041-r1 T1) -----------------------------

    SLOT_BETWEEN = (10, 2.525, 10.006, 2.565)  # open to the gap, 0.006 deep, between the face's samples
    SLOT_BEHIND = (10.0065, 2.5, 10.011, 3.5)  # a void behind a skin 0.0065 thick, short of the slab's far face
    SLOT_BEHIND_NARROW = (10.0065, 2.5, 10.011, 2.52)  # the same, 0.02 wide: 8.1e-5, wholly beyond T_gap
    SLOT_BEHIND_NEAR = (10.001, 2.1, 10.005, 2.6)  # behind a skin 0.001 thick, 0.0015 to 0.0078 in front of the face

    def slotRow(self, slot):
        """A block's copy (LinearPattern, Reapply on) whose +x face slants from 0.0005 to 0.008 off a wall; with
        `slot` (x0, y0, x1, y1), a slot in the wall from its top down to z 2.1"""
        def poly(points):
            return [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in zip(points, points[1:] + points[:1])]

        def box(x0, y0, x1, y1):
            return poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])

        body = self.doc.addObject("PartDesign::Body", "Body")
        for name, geo, z, length, kind in (("Plate", box(0, 0, 20, 10), 0, 2, "Pad"),
                                           ("Wall", box(10, 0, 12, 10), 2, 3, "Pad")):
            sk = planeSketch(body, name + "Sketch", z)
            sk.addGeometry(geo, False)
            feat = body.newObject("PartDesign::" + kind, name)
            feat.Profile = sk
            feat.Length = length
        if slot:
            sk = planeSketch(body, "SlotSketch", 5)
            sk.addGeometry(box(*slot), False)
            pocket = body.newObject("PartDesign::Pocket", "Slot")
            pocket.Profile = sk
            pocket.Length = 2.9
        sk = planeSketch(body, "SeedSketch", 2)
        sk.addGeometry(poly([(2, 2), (4, 2), (3.9925, 4), (2, 4)]), False)
        seed = body.newObject("PartDesign::Pad", "Seed")
        seed.Profile = sk
        seed.Length = 1
        self.doc.recompute()
        pat = body.newObject("PartDesign::LinearPattern", "Row")
        pat.Originals = [seed]
        pat.Direction = ([o for o in body.Origin.OriginFeatures if o.Role == "X_Axis"][0], [""])
        pat.Length = 5.9995
        pat.Occurrences = 2
        pat.Reapply = True
        pat.Refine = True
        body.Tip = pat
        self.doc.recompute()
        return seed, pat

    def testC20SlotBetweenSamples(self):
        # in front of the slot the wall is 0.0065 to 0.0145 away, over T_gap where the gap exceeds 0.002375:
        # the face is not closed (rule 3a): the pattern stops with the error, never fills the slot
        seed, pat = self.slotRow(self.SLOT_BETWEEN)
        self.assertCantClose(pat)
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")
        # control: no slot, the face is closed (the gap is material)
        seed, pat = self.slotRow(None)
        shape = self.assertBuilds(pat)
        self.assertTrue(shape.isInside(V(9.999, 2.545, 2.5), 1e-7, True))

    def testC21VoidBehindSkin(self):
        """Review pr1041-r2 T1: a void in the wall behind a skin 0.0065 thick, 0.0089 or more in front of the face
        and nearer than the slab's far face: never filled. An error on the pattern (Onshape would close the gap
        and keep the void: not modelled, loud here)"""
        seed, pat = self.slotRow(self.SLOT_BEHIND)
        self.assertCantClose(pat)

    def bigRow(self, ly, h, hole=None, cut=None):
        """slotRow's block and wall, the copy's face ly x h (y 2 .. 2 + ly, z 2 .. 2 + h), a wedge gap 0.0005 to
        0.008. `hole` (y, z, side): a square hole through the wall. `cut` (y0, y1): a Pocket ahead of the Pad in
        the tree, both originals, whose copy cuts the wall x 10 .. 10.5 in front of the pad copy's face"""
        def poly(points):
            return [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in zip(points, points[1:] + points[:1])]

        def box(x0, y0, x1, y1):
            return poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])

        length = 5.9995
        body = self.doc.addObject("PartDesign::Body", "Body")
        for name, geo, z, depth in (("Plate", box(0, 0, 20, ly + 4), 0, 2), ("Wall", box(10, 0, 12, ly + 4), 2, h + 3)):
            sk = planeSketch(body, name + "Sketch", z)
            sk.addGeometry(geo, False)
            feat = body.newObject("PartDesign::Pad", name)
            feat.Profile = sk
            feat.Length = depth
        originals = []
        if hole:
            y, z, side = hole
            sk = planeSketch(body, "HoleSketch", rotation=App.Rotation(V(1, 1, 1), 120), base=V(11, 0, 0))
            sk.addGeometry(box(y - side / 2, z - side / 2, y + side / 2, z + side / 2), False)
            feat = body.newObject("PartDesign::Pocket", "Hole")
            feat.Profile = sk
            feat.Length = 2.5
            feat.Midplane = True
        if cut:
            sk = planeSketch(body, "CutSketch", 5)
            sk.addGeometry(box(10 - length, cut[0], 10.5 - length, cut[1]), False)
            feat = body.newObject("PartDesign::Pocket", "Cut")
            feat.Profile = sk
            feat.Length = 3.5
            originals.append(feat)
        sk = planeSketch(body, "SeedSketch", 2)
        sk.addGeometry(poly([(2, 2), (10 - 0.0005 - length, 2), (10 - 0.008 - length, 2 + ly), (2, 2 + ly)]), False)
        seed = body.newObject("PartDesign::Pad", "Seed")
        seed.Profile = sk
        seed.Length = h
        originals.append(seed)
        self.doc.recompute()
        pat = body.newObject("PartDesign::LinearPattern", "Row")
        pat.Originals = originals
        pat.Direction = ([o for o in body.Origin.OriginFeatures if o.Role == "X_Axis"][0], [""])
        pat.Length = length
        pat.Occurrences = 2
        pat.Reapply = True
        pat.Refine = True
        body.Tip = pat
        self.doc.recompute()
        return seed, pat

    def testC23HoleInWallNotPlugged(self):
        """Review pr1041-r4 T1: a hole 0.1 x 0.1 through the wall in front of a face 200 x 100, between the samples
        (its section under 1e-6 of the face): never plugged. Control: the same hole above the face closes"""
        seed, pat = self.bigRow(200.0, 100.0, hole=(2 + 0.27 * 200, 2 + 0.42 * 100, 0.1))
        self.assertCantClose(pat)
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")
        seed, pat = self.bigRow(200.0, 100.0, hole=(2 + 0.27 * 200, 2 + 1.015 * 100, 0.1))
        shape = self.assertBuilds(pat)
        self.assertTrue(shape.isInside(V(9.998, 2 + 0.6 * 200, 2 + 0.37 * 100), 1e-7, True))

    def testC24SiblingPocketCopyNotRefilled(self):
        """Review pr1041-r4 T2: a Pocket's copy (an earlier original of the same instance) cuts the wall in front of
        the Pad copy's face: the slab is checked against that part too, never refills the cut. Control: the cut
        clear of the face closes"""
        seed, pat = self.bigRow(2.0, 1.0, cut=(2.3, 2.6))
        self.assertCantClose(pat)
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")
        seed, pat = self.bigRow(2.0, 1.0, cut=(5.0, 5.3))
        shape = self.assertBuilds(pat)
        self.assertFalse(shape.isInside(V(10.003, 5.15, 2.5), 1e-7, True))
        self.assertTrue(shape.isInside(V(9.997, 3.5, 2.5), 1e-7, True))

    # -- ops#1116: the slab's volume bound (notes/gap-close-bound-1116.md) -------------------------------------------

    def renew(self):
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")

    def gapRow(self, gap, slant=0.0, concave=False, scale=1.0, clearPocket=False):
        """slotRow's plate, a copy (LinearPattern of 2, length 6, Reapply on) whose +x face stands a constant `gap` off
        the wall, every length but the gap times `scale`. Flat: the face on x = 10 - gap, y 2 .. 4, z 2 .. 3, its +y
        side face running back `slant` over its 2 or so (under 90 deg to the face). Concave: the face a cylinder of
        radius 5 + gap around the wall's convex cylinder of radius 5 about (15, 3). `clearPocket`: a Pocket through
        the plate clear of the copy, ahead of the Pad among the originals (the instance-by-instance path)"""
        s = scale

        def seg(a, b):
            return Part.LineSegment(V(a[0], a[1], 0), V(b[0], b[1], 0))

        def poly(points):
            return [seg(a, b) for a, b in zip(points, points[1:] + points[:1])]

        length = 6.0 * s
        body = self.doc.addObject("PartDesign::Body", "Body")
        sk = planeSketch(body, "PlateSketch")
        sk.addGeometry(poly([(0, 0), (20 * s, 0), (20 * s, 6 * s), (0, 6 * s)]), False)
        plate = body.newObject("PartDesign::Pad", "Plate")
        plate.Profile = sk
        plate.Length = 2 * s
        sk = planeSketch(body, "WallSketch", 2 * s)
        if concave:
            beta = math.asin(2.0 / 5.0)
            x = 15 * s - 5 * s * math.cos(beta)
            arc = Part.ArcOfCircle(Part.Circle(V(15 * s, 3 * s, 0), V(0, 0, 1), 5 * s), math.pi - beta, math.pi + beta)
            sk.addGeometry([arc, seg((x, s), (12 * s, s)), seg((12 * s, s), (12 * s, 5 * s)),
                            seg((12 * s, 5 * s), (x, 5 * s))], False)
        else:
            sk.addGeometry(poly([(10 * s, s), (12 * s, s), (12 * s, 5 * s), (10 * s, 5 * s)]), False)
        wall = body.newObject("PartDesign::Pad", "Wall")
        wall.Profile = sk
        wall.Length = 4 * s
        originals = []
        if clearPocket:
            sk = planeSketch(body, "CutSketch", 2 * s)
            sk.addGeometry(poly([(4 * s, 0.3 * s), (4.5 * s, 0.3 * s), (4.5 * s, 0.8 * s), (4 * s, 0.8 * s)]), False)
            cut = body.newObject("PartDesign::Pocket", "Cut")
            cut.Profile = sk
            cut.Length = s
            originals.append(cut)
        sk = planeSketch(body, "SeedSketch", 2 * s)
        if concave:
            r = 5 * s + gap
            alpha = math.asin(s / r)
            x = 15 * s - length - r * math.cos(alpha)
            arc = Part.ArcOfCircle(Part.Circle(V(15 * s - length, 3 * s, 0), V(0, 0, 1), r), math.pi - alpha,
                                   math.pi + alpha)
            sk.addGeometry([arc, seg((x, 2 * s), (2 * s, 2 * s)), seg((2 * s, 2 * s), (2 * s, 4 * s)),
                            seg((2 * s, 4 * s), (x, 4 * s))], False)
        else:
            x = 10 * s - gap - length
            sk.addGeometry(poly([(2 * s, 2 * s), (x, 2 * s), (x, 4 * s), (2 * s, 4 * s - slant * s)]), False)
        seed = body.newObject("PartDesign::Pad", "Seed")
        seed.Profile = sk
        seed.Length = s
        originals.append(seed)
        self.doc.recompute()
        pat = body.newObject("PartDesign::LinearPattern", "Row")
        pat.Originals = originals
        pat.Direction = ([o for o in body.Origin.OriginFeatures if o.Role == "X_Axis"][0], [""])
        pat.Length = length
        pat.Occurrences = 2
        pat.Reapply = True
        pat.Refine = True
        body.Tip = pat
        self.doc.recompute()
        return seed, pat

    @staticmethod
    def gapRowGain(gap, slant=0.0, concave=False, scale=1.0):
        """The gap gapRow's copy closes, in closed form: H x (L g + g^2 cot / 2) flat; H x the strip between the
        circles of radius 5 and 5 + g over |y - 3| <= 1 concave"""
        s = scale
        if concave:
            def strip(radius):
                return 2 * (s / 2 * math.sqrt(radius * radius - s * s) + radius * radius / 2 * math.asin(s / radius))
            return s * (strip(5 * s + gap) - strip(5 * s))
        cot = slant * s / (2 * s - gap)
        return s * (2 * s * gap + gap * gap * cot / 2)

    def assertGapRowCloses(self, gap, **kw):
        seed, pat = self.gapRow(gap, **kw)
        what = f"{gap} {kw}"
        shape = self.assertBuilds(pat)
        s = kw.get("scale", 1.0)
        self.assertTrue(shape.isInside(V(10 * s - gap / 2, 3 * s, 2.5 * s), 1e-7, True), what)
        if not kw.get("clearPocket"):
            gain = self.added(shape, seed) - seed.AddSubShape.Volume
            want = self.gapRowGain(gap, kw.get("slant", 0.0), kw.get("concave", False), s)
            self.assertAlmostEqual(gain, want, delta=max(2e-4 * s ** 3, 2e-3 * want), msg=what)
        self.renew()

    def flareRig(self, gap=0.006, angle=90.0, wedge=None, groove=None, undercut=False, cut=None, back=0.3,
                 step=False, cove=None):
        """Review pr1041-r5fix's rig: a plate, a wall x 30 .. 45, y 1 .. 13, z 2 .. 9, and a copy (LinearPattern of 2,
        length 20, Reapply on) whose +x face F (x 30 - gap, y 2 .. 12, z 2 .. 6) stands `gap` off the wall (`wedge`
        (g0, g1): from g0 at y 2 to g1 at y 12). F's +y side at `angle` deg to F, running back `back`.
        `groove` (y0, y1, deep): a groove in the wall beside F, y 12 + y0 .. 12 + y1. `undercut`: a cavity
        x 30.001 .. 30.002, y 7 .. 7.65 behind a skin 0.001 thick, open to the gap by a neck y 7.4 .. 7.45 (between
        the samples: the edges' at y 7.30 and 7.61, the grid's at 7.0; a sample in the neck reads g as the cavity's
        depth, the filed remainder of notes/gap-close-bound-1116.md 4).
        `cut` (y0, y1, deep): a Pocket ahead of the Pad whose copy cuts the wall x 30 .. 30 + deep, y0 .. y1.
        `step`: the wall steps down to F's plane beside F (x 30 - gap .. 30, y 12 .. 13), filling the flare's place.
        `cove` (chord, rise): F's +y side a concave arc through F's corner whose circle, past F's edge, rises `rise`
        above F's plane and comes back to it `chord` past the edge (review pr1116-r1's CoveCap)"""
        W, T, y1, height, L1 = 30.0, 15.0, 12.0, 4.0, 20.0
        body = models.body(self.doc)
        models.pad(body, models.sketch(self.doc, "PlateSketch", models.rectangle(0, 0, W + T + 1, 14), body), 2,
                   "Plate")
        if groove:
            y0, ya, deep = groove
            wall = models.polygon([(W, 1), (W + T, 1), (W + T, y1 + 1), (W, y1 + 1), (W, y1 + ya), (W + deep, y1 + ya),
                                   (W + deep, y1 + y0), (W, y1 + y0)])
        elif undercut:
            wall = models.polygon([(W, 1), (W + T, 1), (W + T, y1 + 1), (W, y1 + 1), (W, 7.45), (W + 0.001, 7.45),
                                   (W + 0.001, 7.65), (W + 0.002, 7.65), (W + 0.002, 7.0), (W + 0.001, 7.0),
                                   (W + 0.001, 7.4), (W, 7.4)])
        elif step:
            wall = models.polygon([(W, 1), (W + T, 1), (W + T, y1 + 1), (W - gap, y1 + 1), (W - gap, y1), (W, y1)])
        else:
            wall = models.rectangle(W, 1, W + T, y1 + 1)
        models.pad(body, models.sketch(self.doc, "WallSketch", wall, body, z=2), height + 3, "Wall")
        originals = []
        if cut:
            x = W - L1
            sk = models.sketch(self.doc, "CutSketch", models.rectangle(x, cut[0], x + cut[2], cut[1]), body,
                               z=height + 5)
            originals.append(models.pocket(body, sk, height + 3.5, "Cut"))
        g0, g1 = wedge or (gap, gap)
        x0, x1 = W - g0 - L1, W - g1 - L1
        if cove:
            chord, rise = cove
            r = (chord ** 2 / 4 + rise ** 2) / (2 * rise)
            c = V(x1 - (r - rise), y1 + chord / 2, 0)
            a0 = math.atan2(y1 - c.y, x1 - c.x)
            arc = Part.ArcOfCircle(Part.Circle(c, V(0, 0, 1), r), a0 - math.radians(30), a0)
            corner, end = arc.EndPoint, arc.StartPoint
            seedProfile = (models.polyline([(2, end.y), (2, 2), (x0, 2), (corner.x, corner.y)]) + [arc]
                           + models.polyline([(end.x, end.y), (2, end.y)]))
        elif angle >= 90.0:
            seedProfile = models.polygon([(2, 2), (x0, 2), (x1, y1), (2, y1)])
        else:
            drop = back / math.tan(math.radians(angle))
            seedProfile = models.polygon([(2, 2), (x0, 2), (x1, y1), (x1 - back, y1 - drop), (2, y1 - drop)])
        seed = models.pad(body, models.sketch(self.doc, "SeedSketch", seedProfile, body, z=2), height, "Seed")
        originals.append(seed)
        self.doc.recompute()
        pat = body.newObject("PartDesign::LinearPattern", "Row")
        pat.Originals = originals
        pat.Direction = (models.originFeature(body, "X_Axis"), [""])
        pat.Length = L1
        pat.Occurrences = 2
        pat.Reapply = True
        pat.Refine = True
        body.Tip = pat
        self.doc.recompute()
        return seed, pat

    def testC25ConstantGapSlantedNeighbourCloses(self):
        """Review pr1041-r5 L1, ops#1116 B1: a face a constant 0.006 off the wall, its +y side face at about 83 and
        89.9 deg to it: the slab, bounded by that side's plane, holds more than the face's area x g, and none of it
        lies deeper than g: the gap is closed, the flare beside the face included. Control: the side square"""
        for slant in (0.25, 0.0025, 0.0):
            self.assertGapRowCloses(0.006, slant=slant)

    def testC26ConcaveFaceAroundConvexWallCloses(self):
        """Review pr1041-r5 L1, ops#1116 B1: a concave cylindrical face 0.006 and 0.002 around a convex wall of radius
        5: the gap, the strip between the two circles, is closed"""
        for gap in (0.006, 0.002):
            self.assertGapRowCloses(gap, concave=True)

    def testC27FlareClosesGrooveAndCavityStay(self):
        """ops#1116 B1, B2: the side at 20 and at 10 deg to F (the flare 2.75 and 5.7 x g past F's edge, within the
        slab's widening) closes with its flare. With a groove in the wall beside F under the flare (deeper than g),
        or a cavity behind a skin joined to the gap by a neck, the pattern stops with the error"""
        g = 0.006
        for angle in (20.0, 10.0):
            seed, pat = self.flareRig(g, angle)
            shape = self.assertBuilds(pat)
            self.assertTrue(shape.isInside(V(30 - g / 2, 7, 3.48), 1e-7, True), angle)
            flare = g / math.tan(math.radians(angle))
            self.assertTrue(shape.isInside(V(30 - g / 4, 12 + flare / 4, 3.48), 1e-7, True), angle)
            gain = self.added(shape, seed) - seed.AddSubShape.Volume
            self.assertAlmostEqual(gain, 4 * (10 * g + g * flare / 2), delta=1e-5, msg=angle)
            self.renew()
        seed, pat = self.flareRig(g, 20.0, groove=(0.008, 0.04, 0.002))
        self.assertCantClose(pat, "groove")
        self.renew()
        seed, pat = self.flareRig(g, 90.0, undercut=True)
        self.assertCantClose(pat, "undercut")

    def testC28SiblingPocketShallowNotRefilled(self):
        """ops#1116 B3: a sibling Pocket's copy cuts 0.002 into the wall in front of F, on a constant gap and at the
        narrow end of a wedge 0.0005 to 0.008 (its empty space under area x g): the pattern stops with the error,
        never refills the cut. Control: the cut clear of F closes and stays cut"""
        for wedge in (None, (0.0005, 0.008)):
            seed, pat = self.flareRig(wedge=wedge, cut=(1.5, 7.5, 0.002))
            self.assertCantClose(pat, wedge)
            self.renew()
        seed, pat = self.flareRig(cut=(12.3, 12.7, 0.002))
        shape = self.assertBuilds(pat)
        self.assertTrue(shape.isInside(V(30 - 0.003, 7, 3.48), 1e-7, True))
        self.assertFalse(shape.isInside(V(30.001, 12.5, 3.48), 1e-7, True))

    def testC29FlarePastTheWideningStops(self):
        """ops#1116 B2: the side at 5 deg to F, its flare (11.4 x g) past the slab's widening (4 x (g + 0.01)): the
        error, on a constant gap and on the wedge, where the slab would close it chopped at its edge"""
        for wedge in (None, (0.0005, 0.008)):
            seed, pat = self.flareRig(angle=5.0, wedge=wedge)
            self.assertCantClose(pat, wedge)
            self.renew()

    def testC30InstancePathSizesAndThinGap(self):
        """ops#1116: C25 and C26 on the instance-by-instance path (a clear Pocket ahead of the Pad); C25 at size 600;
        C25 and C26 at 3000; C25 at g 0.0005. At 4000 the automatic fuzzy value (about 4.4e-3) nears g and the
        slab's cut by the part keeps the whole slab: the error, as on integration (filed, notes/gap-close-bound-1116.md 3)"""
        self.assertGapRowCloses(0.006, slant=0.25, clearPocket=True)
        self.assertGapRowCloses(0.006, concave=True, clearPocket=True)
        self.assertGapRowCloses(0.006, slant=0.25, scale=30.0)
        self.assertGapRowCloses(0.006, concave=True, scale=30.0)
        self.assertGapRowCloses(0.006, slant=0.25, scale=150.0)
        self.assertGapRowCloses(0.006, concave=True, scale=150.0)
        self.assertGapRowCloses(0.0005, slant=0.25)

    def testC32ConcentricLensCloses(self):
        """ops#1116 B1 on a ridge-size curved face: model G made concentric (the post r 12 on the pattern's axis, the
        ridge's flat side an arc of r 12.004 about it), its lens ends at about 86 deg to the flat side: the copy at
        180 deg closes its gap"""
        g = 0.004
        body = self.doc.addObject("PartDesign::Body", "Body")
        sk0, _ = flange(body)
        sk1 = planeSketch(body, "PostSketch", FL_H)
        sk1.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 12))
        post = body.newObject("PartDesign::Pad", "Post")
        post.Profile = sk1
        post.Length = 3
        self.doc.recompute()
        big = Part.Circle(V(0, 0, 0), V(0, 0, 1), 12 + g)
        small = Part.Circle(V(12 + g - 0.03, 0, 0), V(0, 0, 1), 1)
        sk2 = lensSketch(body, "RidgeSketch", small, big, z=FL_H)
        ridge = body.newObject("PartDesign::Pad", "Ridge")
        ridge.Profile = sk2
        ridge.Length = 0.25
        self.doc.recompute()
        pat = body.newObject("PartDesign::PolarPattern", "Ring")
        pat.Originals = [ridge]
        pat.Axis = (sk0, ["N_Axis"])
        pat.Angle = 360
        pat.Occurrences = 2
        pat.Reapply = True
        body.Tip = pat
        self.doc.recompute()
        shape = self.assertBuilds(pat)
        self.assertTrue(shape.isInside(V(-(12 + g / 2), 0, FL_H + 0.125), 1e-7, True))

    def testC33SmallPartCloses(self):
        """ops#1116 B4: C25 on a part under 100 mm^3 (step 6's own slack, 1e-6 of the part, no longer hides the
        allowance): the flare's empty space over area x g is allowed"""
        self.assertGapRowCloses(0.006, slant=0.25, scale=0.25)

    def testC34CurvedNeighbourFlarePastTheWideningStops(self):
        """Review pr1116-r1 T1, ops#1116 B2: F's +y side a cove meeting F at about 21 deg, whose circle past F's edge
        stays under the wall within g and comes back to F's plane past the slab's widening (4 x 0.018 at g 0.008,
        4 x 0.016 at g 0.006). The gap's empty space reaches the slab's side face: the error, never a fill chopped at
        the widening's edge (the side's tangent alone reads a flare of 2.6 g, which fits)"""
        for gap, cove in ((0.008, (0.08, 0.0075)), (0.006, (0.07, 0.0055))):
            seed, pat = self.flareRig(gap, cove=cove)
            self.assertCantClose(pat, gap)
            self.renew()

    def testC35FlareInThePartCloses(self):
        """Review pr1116-r1 T2, ops#1116 B2: the side at 5 and 20 deg to F, with the wall stepping down to F's plane
        beside F so the flare's place is part: the gap over F alone is empty, and it closes (area x g)"""
        g = 0.006
        for angle in (5.0, 20.0):
            seed, pat = self.flareRig(g, angle, step=True)
            shape = self.assertBuilds(pat)
            self.assertTrue(shape.isInside(V(30 - g / 2, 7, 3.48), 1e-7, True), angle)
            gain = self.added(shape, seed) - seed.AddSubShape.Volume
            self.assertAlmostEqual(gain, 4 * 10 * g, delta=1e-5, msg=angle)
            self.renew()

    def testC22VoidBehindSkinAnySize(self):
        """Review pr1041-r3 T1 and T2: a void behind a skin is never filled, however small (8.1e-5, wholly beyond
        T_gap) and however near (behind a skin 0.001 thick, within T_gap of the face): the literal stop, as C21"""
        for slot in (self.SLOT_BEHIND_NARROW, self.SLOT_BEHIND_NEAR):
            seed, pat = self.slotRow(slot)
            self.assertCantClose(pat, slot)
            App.closeDocument(self.doc.Name)
            self.doc = App.newDocument("PartDesignTestPatternRules")

    # -- C25: copies buried in a part of many faces (ops#1303) -------------------------------------

    def buriedPegs(self, n=6, gap=0.004, post=False):
        """ops#1303 (ops repo corpus/perf/gapclose_bigpart.py, notes/gap-close-speed-1303.md): a plate 60 x 60,
        z 0 .. 10, with n x n blind pockets in its underside (z 0 .. 1: faces only), a boss 20 x 20, z 10 .. 13,
        and a peg padded from a sketch at z 4, inside the plate, x 10 + gap .. 14 + gap, y -2 .. 2, z 4 .. 12,
        patterned 4 over 360 about z with Reapply on. Each copy's lower 6 mm are buried in the plate; above it
        the side toward the boss stands `gap` off the boss. Returns (peg, pattern), recomputed"""
        body = self.doc.addObject("PartDesign::Body", "Body")

        def rect(sk, x0, y0, x1, y1):
            p = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
            for i in range(4):
                sk.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))

        def pad(name, sk, length):
            f = body.newObject("PartDesign::Pad", name)
            f.Profile = sk
            f.Length = length
            return f

        sk = planeSketch(body, "PlateSketch")
        rect(sk, -30, -30, 30, 30)
        pad("Plate", sk, 10.0)
        sk = planeSketch(body, "PocketSketch", 1.0)
        pitch = 60.0 / n
        for i in range(n):
            for j in range(n):
                x, y = -30 + (i + 0.25) * pitch, -30 + (j + 0.25) * pitch
                rect(sk, x, y, x + pitch / 2, y + pitch / 2)
        pockets = body.newObject("PartDesign::Pocket", "Pockets")
        pockets.Profile = sk
        pockets.Length = 1.0
        sk = planeSketch(body, "BossSketch", 10.0)
        rect(sk, -10, -10, 10, 10)
        pad("Boss", sk, 3.0)
        pegSketch = planeSketch(body, "PegSketch", 4.0)
        rect(pegSketch, 10 + gap, -2, 14 + gap, 2)
        if post:
            sk = planeSketch(body, "PostSketch", 10.0)
            rect(sk, -16, 20, -10 - gap, 26)
            pad("Post", sk, 3.0)
        peg = pad("Peg", pegSketch, 8.0)
        self.doc.recompute()
        pat = body.newObject("PartDesign::PolarPattern", "Ring")
        pat.Originals = [peg]
        pat.Axis = (pegSketch, ["N_Axis"])
        pat.Angle = 360
        pat.Occurrences = 4
        pat.Reapply = True
        body.Tip = pat
        self.doc.recompute()
        return peg, pat

    def testC25BuriedCopiesOnManyFaces(self):
        """ops#1303: a copy face buried in the part has no gap, whatever the part's size: it is left without
        asking which side each of its samples is on. The three copies' gaps to the boss (0.004 over z 10 .. 12,
        y -2 .. 2) are closed, the seed's stays; a gap over T_gap (0.02) stays open on every copy"""
        n = 6
        plate = 36000.0 - n * n * (30.0 / n) ** 2 + 1200.0
        peg, pat = self.buriedPegs(n, 0.004)
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        # the part 6 + 5 n^2, the boss 5, the seed above the plate 5, each closed copy 4 (no side toward the boss)
        self.assertEqual(len(shape.Faces), 6 + 5 * n * n + 5 + 5 + 3 * 4)
        self.assertAlmostEqual(shape.Volume, plate + 4 * 32.0 + 3 * 8.0 * 0.004, delta=2e-4)
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("PartDesignTestPatternRules")
        peg, pat = self.buriedPegs(n, 0.02)
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), 6 + 5 * n * n + 5 + 4 * 5)
        self.assertAlmostEqual(shape.Volume, plate + 4 * 32.0, delta=2e-4)

    def testC25ProbeCastsAtPlaneFaceCopies(self):
        """ops#1303 (notes/gap-close-speed-1303.md 6): the gap probe casts its rays at a private copy
        of each plane face of the part, whose curves on the plane are stored once, and answers as
        on the face itself. Each of the three copies' gaps faces another wall of the boss, so at
        least three plane faces are copied; the result is C25's, in closed form"""
        if os.environ.get("FREECAD_CH_GAP_PCURVES") == "off":
            self.skipTest("FREECAD_CH_GAP_PCURVES=off: the probe makes no copies")
        n = 6
        plate = 36000.0 - n * n * (30.0 / n) ** 2 + 1200.0
        Part.stepTimes(True)
        peg, pat = self.buriedPegs(n, 0.004)
        counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), 6 + 5 * n * n + 5 + 5 + 3 * 4)
        self.assertAlmostEqual(shape.Volume, plate + 4 * 32.0 + 3 * 8.0 * 0.004, delta=2e-4)
        self.assertGreaterEqual(counts.get("gap.planeCurvesCopies", 0), 3, counts)

    def testC25SeatedAskedOnlyWhereTheReachCrosses(self):
        """ops#1493 (notes/gap-close-speed-1303.md 9): rule 3 line b excludes a face only at an edge
        that is seated and whose reach crosses the wall. Each closed copy's gap face (4 x 8, 0.004
        off the boss, parallel to it) has four edges with a neighbour; its plane never crosses the
        boss's wall, so no edge can exclude it and none is asked whether it is seated (86 solid
        classifier calls a copy before). The result is C25's, in closed form"""
        if os.environ.get("FREECAD_CH_GAP_LINEB") == "old":
            self.skipTest("FREECAD_CH_GAP_LINEB=old: seated is asked first")
        n = 6
        plate = 36000.0 - n * n * (30.0 / n) ** 2 + 1200.0
        Part.stepTimes(True)
        peg, pat = self.buriedPegs(n, 0.004)
        counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), 6 + 5 * n * n + 5 + 5 + 3 * 4)
        self.assertAlmostEqual(shape.Volume, plate + 4 * 32.0 + 3 * 8.0 * 0.004, delta=2e-4)
        self.assertEqual(counts.get("gap.seatedSkipped", 0), 3 * 4, counts)
        self.assertEqual(counts.get("gap.seatedAsked", 0), 0, counts)

    def testC25APlaneInTheGapFacesOwnPlaneIsAskedLast(self):
        """ops#1516: a plane of the part that the gap ray meets at its own sample is asked last, and only
        where another face's hit is beyond the tolerance. Here a post on the plate has a side in the plane
        of the 180 degree copy's gap face, away from it: the ray meets both that plane, at 0, and the boss's
        wall, 0.004 off. The gap is closed as without the post (5.996 x 6 x 3, five faces): a guard, the same
        before ops#1516"""
        n = 6
        plate = 36000.0 - n * n * (30.0 / n) ** 2 + 1200.0
        peg, pat = self.buriedPegs(n, 0.004, post=True)
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), 6 + 5 * n * n + 5 + 5 + 3 * 4 + 5)
        self.assertAlmostEqual(
            shape.Volume, plate + 4 * 32.0 + 3 * 8.0 * 0.004 + 5.996 * 6 * 3, delta=2e-4)

    def testC25CopiesLyingOnThePartsPlanesAskNone(self):
        """ops#1516: a copy whose faces lie in the part's own planes has no gap there, and the part's faces
        in those planes, each answer a walk along all their edges, are not asked. A plate 60 x 60 x 10
        with a tab 4 x 10 past the middle of one side, its foot 2 inside the plate and its top and bottom
        in the plate's, repeated on the four sides: 36000 + 4 * 4 * 10 * 10, refined to a top, a bottom,
        two pieces of each side and three sides of each tab. Also 100 times smaller, where the tolerance
        (10 x the diagonal x 1e-7: 9e-7) is under the 1e-6 the probe allows for rounding"""
        for scale in (1.0, 0.01):
            with self.subTest(scale=scale):
                App.closeDocument(self.doc.Name)
                self.doc = App.newDocument("PartDesignTestPatternRules")
                body = self.doc.addObject("PartDesign::Body", "Body")

                def pad(name, x0, y0, x1, y1):
                    sk = planeSketch(body, name + "Sketch", 0.0)
                    p = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
                    for i in range(4):
                        sk.addGeometry(Part.LineSegment(p[i] * scale, p[(i + 1) % 4] * scale))
                    f = body.newObject("PartDesign::Pad", name)
                    f.Profile = sk
                    f.Length = 10.0 * scale
                    return sk, f

                sketch, _ = pad("Plate", -30, -30, 30, 30)
                _, tab = pad("Tab", 28, -5, 34, 5)
                self.doc.recompute()
                pat = body.newObject("PartDesign::PolarPattern", "Ring")
                pat.Originals = [tab]
                pat.Axis = (sketch, ["N_Axis"])
                pat.Angle = 360
                pat.Occurrences = 4
                pat.Reapply = True
                pat.Refine = True
                body.Tip = pat
                Part.stepTimes(True)
                self.doc.recompute()
                counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
                self.assertTrue(pat.isValid(), pat.getStatusString())
                shape = pat.Shape
                self.assertEqual(len(shape.Solids), 1)
                self.assertEqual(len(shape.Faces), 1 + 1 + 4 * 2 + 4 * 3)
                volume = (36000.0 + 4 * 4 * 10 * 10) * scale ** 3
                self.assertAlmostEqual(shape.Volume, volume, delta=1e-7 * volume)
                if os.environ.get("FREECAD_CH_GAP_ORDER") not in ("off", "verify"):
                    self.assertGreater(counts.get("gap.planesNotAsked", 0), 0, counts)

    def testC26ProbeStoresPlaneCurvesOnAPartBase(self):
        """ops#1303 (review prsp10b-r1): C25's pegs on a Part base whose plane faces lack some
        curves on the plane, so the probe's copies store them. The base: a plate 60 x 60, z 0 .. 10,
        with 20 through holes 5 x 5 (a 6 x 6 grid of pitch 10 less its middle 4 x 4), fused with a
        boss 20 x 20, z 10 .. 13, cut by 8 tunnels 1 x 1 at z 10.5 .. 11.5 across the boss, centred
        at x or y = +-2.6 and +-6, away from the pegs. Volume 36000 - 20 * 250 + 1200 - (8 * 20 - 16)
        + 4 pegs' 32 above the plate + the three copies' closed gaps 3 * 8 * 0.004"""
        if os.environ.get("FREECAD_CH_GAP_PCURVES") == "off":
            self.skipTest("FREECAD_CH_GAP_PCURVES=off: the probe makes no copies")

        def square(x0, y0, x1, y1, z):
            p = [V(x0, y0, z), V(x1, y0, z), V(x1, y1, z), V(x0, y1, z)]
            return Part.makePolygon(p + [p[0]])

        holes = []
        for i in range(6):
            for j in range(6):
                x, y = -27.5 + 10 * i, -27.5 + 10 * j
                if abs(x + 2.5) < 16 and abs(y + 2.5) < 16:
                    continue
                holes.append(square(x, y, x + 5, y + 5, 0).reversed())
        self.assertEqual(len(holes), 20)
        plate = Part.Face([square(-30, -30, 30, 30, 0)] + holes).extrude(V(0, 0, 10))
        boss = Part.Face(square(-10, -10, 10, 10, 10)).extrude(V(0, 0, 3))
        tunnels = []
        for c in (6.0, -6.0, 2.6, -2.6):
            tunnels.append(Part.makeBox(30, 1, 1, V(-15, c - 0.5, 10.5)))
            tunnels.append(Part.makeBox(1, 30, 1, V(c - 0.5, -15, 10.5)))
        base = plate.fuse(boss).cut(Part.makeCompound(tunnels)).Solids
        self.assertEqual(len(base), 1)
        feature = self.doc.addObject("Part::Feature", "Base")
        feature.Shape = base[0]
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = feature
        pegSketch = planeSketch(body, "PegSketch", 4.0)
        gap = 0.004
        p = [V(10 + gap, -2, 0), V(14 + gap, -2, 0), V(14 + gap, 2, 0), V(10 + gap, 2, 0)]
        for i in range(4):
            pegSketch.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
        peg = body.newObject("PartDesign::Pad", "Peg")
        peg.Profile = pegSketch
        peg.Length = 8.0
        peg.Refine = False  # refined faces carry their curves: the probe would store none
        self.doc.recompute()
        pat = body.newObject("PartDesign::PolarPattern", "Ring")
        pat.Originals = [peg]
        pat.Axis = (pegSketch, ["N_Axis"])
        pat.Angle = 360
        pat.Occurrences = 4
        pat.Reapply = True
        pat.Refine = False
        body.Tip = pat
        Part.stepTimes(True)
        self.doc.recompute()
        counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
        self.assertTrue(pat.isValid(), pat.getStatusString())
        shape = pat.Shape
        self.assertEqual(len(shape.Solids), 1)
        expected = 36000.0 - 20 * 250.0 + 1200.0 - (8 * 20.0 - 16.0) + 4 * 32.0 + 3 * 8.0 * gap
        self.assertAlmostEqual(shape.Volume, expected, delta=2e-4)
        self.assertGreater(counts.get("gap.planeCurvesStored", 0), 0, counts)


class TestPatternRules(PatternGapCloseCases, unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("PartDesignTestPatternRules")
        App.ConfigSet("SuppressRecomputeRequiredDialog", "True")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    # -- models ----------------------------------------------------------------------------------

    def block(self, x0=-20, y0=-10, x1=20, y1=10):
        self.body = models.body(self.doc)
        sketch = models.sketch(self.doc, "BlockSketch", models.rectangle(x0, y0, x1, y1), self.body)
        self.blockPad = models.pad(self.body, sketch, 10, name="Block")
        return self.blockPad

    def topPad(self, name, x0, y0, x1, y1):
        sketch = models.sketch(
            self.doc, name + "Sketch", models.rectangle(x0, y0, x1, y1), self.body, z=10
        )
        return models.pad(self.body, sketch, 5, name=name)

    def bossed(self):
        self.block()
        self.boss = self.topPad("Boss", 9, -2.5, 14, 2.5)
        self.recompute()
        self.assertAlmostEqual(self.body.Shape.Volume, BLOCK + BOSS, places=6)
        return self.boss

    def stubbed(self):
        self.block()
        self.stub = self.topPad("Stub", -2, -2, 2, 2)
        self.recompute()
        self.assertAlmostEqual(self.body.Shape.Volume, BLOCK + STUB, places=6)
        return self.stub

    def axis(self, role):
        return (models.originFeature(self.body, role), [""])

    def linear(self, original, length, occurrences, name="LinearPattern"):
        """A linear pattern along X, Extent mode: `occurrences` over `length`."""
        pattern = self.body.newObject("PartDesign::LinearPattern", name)
        pattern.Originals = [original]
        pattern.Direction = self.axis("X_Axis")
        pattern.Mode = "Extent"
        pattern.Length = length
        pattern.Occurrences = occurrences
        self.body.Tip = pattern
        return pattern

    def spaced(self, original, offset, occurrences, name="LinearPattern"):
        """A linear pattern along X, Spacing mode: neighbours `offset` apart."""
        pattern = self.body.newObject("PartDesign::LinearPattern", name)
        pattern.Originals = [original]
        pattern.Direction = self.axis("X_Axis")
        pattern.Mode = "Spacing"
        pattern.Offset = offset
        pattern.Occurrences = occurrences
        self.body.Tip = pattern
        return pattern

    def mirror(self, original, plane, name="Mirrored"):
        mirrored = self.body.newObject("PartDesign::Mirrored", name)
        mirrored.Originals = [original]
        mirrored.MirrorPlane = self.axis(plane)
        self.body.Tip = mirrored
        return mirrored

    def recompute(self):
        self.doc.recompute()

    def assertValid(self, feature):
        self.assertTrue(feature.isValid(), f"{feature.Name}: {feature.getStatusString()}")

    def assertFailed(self, feature, text):
        self.assertFalse(feature.isValid(), f"{feature.Name} is valid")
        self.assertIn(text, feature.getStatusString())

    def assertBody(self, volume, solids=1):
        self.assertAlmostEqual(self.body.Shape.Volume, volume, places=4)
        self.assertEqual(len(self.body.Shape.Solids), solids)

    def inside(self, x, y, z):
        return self.body.Shape.isInside(V(x, y, z), 1e-7, True)

    # -- off the part (B3-3b, A-2' d) ------------------------------------------------------------

    def testCopyEntirelyOffThePartIsDropped(self):
        """The boss, 3 occurrences 10 apart: the copy at x 19..24 reaches the block's top and
        merges; the one at x 29..34 is in the air and is dropped. Valid, one part, 8000 + 2 x 125."""
        boss = self.bossed()
        pattern = self.linear(boss, 20, 3)
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(BLOCK + 2 * BOSS)
        self.assertTrue(self.inside(21.5, 0, 12.5))
        self.assertFalse(self.inside(31.5, 0, 12.5))

    def testPatternWithEveryCopyOffThePartFails(self):
        """The boss, 3 occurrences 30 apart: both copies (x 39..44, 69..74) are in the air. No copy
        is made: red, Onshape's message, and the Body is the block and the boss."""
        boss = self.bossed()
        pattern = self.linear(boss, 60, 3)
        self.recompute()
        self.assertFailed(pattern, "Could not create all instances as entered.")
        self.assertBody(BLOCK + BOSS)

    def testMirrorImageOffThePartFails(self):
        """The boss mirrored in the XY plane: its image (z -15..-10) touches nothing. Red, no lump,
        no new part (A-2' d)."""
        boss = self.bossed()
        mirrored = self.mirror(boss, "XY_Plane")
        self.recompute()
        self.assertFailed(mirrored, "Could not create all instances as entered.")
        self.assertBody(BLOCK + BOSS)
        self.assertFalse(self.inside(11.5, 0, -12.5))

    def testMirrorImageOnThePartMerges(self):
        """The boss mirrored in the YZ plane: its image (x -14..-9) sits on the block. Valid."""
        boss = self.bossed()
        mirrored = self.mirror(boss, "YZ_Plane")
        self.recompute()
        self.assertValid(mirrored)
        self.assertBody(BLOCK + 2 * BOSS)
        self.assertTrue(self.inside(-11.5, 0, 12.5))

    def testPatternOfAPartOfItsOwnKeepsItsCopies(self):
        """The block itself (the first feature), 2 occurrences 50 apart: the copy (x 30..70) is a
        part of its own, as the block is. Valid, two parts, 2 x 8000."""
        block = self.block()
        self.recompute()
        pattern = self.linear(block, 50, 2)
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(2 * BLOCK, solids=2)

    # -- no features -----------------------------------------------------------------------------

    def testPatternsAndMirrorWithNoFeaturesAreRed(self):
        """A linear pattern, a circular pattern and a mirror with nothing to pattern: each red,
        with Onshape's kind of message, and the Body is unchanged (they add nothing)."""
        self.bossed()
        linear = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        linear.Direction = self.axis("X_Axis")
        polar = self.body.newObject("PartDesign::PolarPattern", "PolarPattern")
        polar.Axis = self.axis("Z_Axis")
        mirrored = self.body.newObject("PartDesign::Mirrored", "Mirrored")
        mirrored.MirrorPlane = self.axis("YZ_Plane")
        self.recompute()
        self.assertFailed(linear, "Select features to pattern.")
        self.assertFailed(polar, "Select features to pattern.")
        self.assertFailed(mirrored, "Select features to mirror.")
        self.assertEqual(self.body.Tip, self.boss)
        self.assertValid(self.body)
        self.assertBody(BLOCK + BOSS)

        # Given its feature, the linear pattern computes
        linear.Originals = [self.boss]
        linear.Length = 10
        linear.Occurrences = 2
        self.body.Tip = linear
        self.recompute()
        self.assertValid(linear)
        self.assertBody(BLOCK + 2 * BOSS)

    def testMultiTransformStepWithNoFeaturesOfItsOwnStaysValid(self):
        """A MultiTransform of the boss with one linear step (10 along X): the step has no
        Originals of its own and is valid; the copy at x 19..24 merges."""
        boss = self.bossed()
        multi = self.body.newObject("PartDesign::MultiTransform", "MultiTransform")
        multi.Originals = [boss]
        self.body.Tip = multi
        step = self.body.newObject("PartDesign::LinearPattern", "Step")
        step.Direction = self.axis("X_Axis")
        step.Length = 10
        step.Occurrences = 2
        multi.Transformations = [step]
        self.recompute()
        self.assertValid(step)
        self.assertValid(multi)
        self.assertBody(BLOCK + 2 * BOSS)

    # -- Direction: a cylindrical face (rank 27, E-2) --------------------------------------------

    def testCylindricalFaceDirectionStepsAlongItsAxis(self):
        """A post (circle r 2 at (-10, 0) padded 10 on the block's top: its side face's axis is Z)
        and the boss; the boss patterned along the post's side face, Spacing 5, 2 occurrences: the
        copy steps along Z (onto the boss, x 9..14, z 15..20, or, if the axis points down, into
        the block), never along X or Y. Valid."""
        import Part

        self.block()
        postSketch = models.sketch(self.doc, "PostSketch", [models.circle(-10, 0, 2)], self.body, z=10)
        post = models.pad(self.body, postSketch, 10, name="Post")
        boss = self.topPad("Boss", 9, -2.5, 14, 2.5)
        self.recompute()
        side = None
        for index, face in enumerate(post.Shape.Faces, 1):
            if isinstance(face.Surface, Part.Cylinder):
                side = f"Face{index}"
        self.assertIsNotNone(side)
        pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [boss]
        pattern.Direction = (post, [side])
        pattern.Mode = "Spacing"
        pattern.Offset = 5
        pattern.Occurrences = 2
        self.body.Tip = pattern
        self.recompute()
        self.assertValid(pattern)
        post_volume = math.pi * 2 * 2 * 10
        up = self.inside(11.5, 0, 17.5)
        if up:
            self.assertBody(BLOCK + post_volume + 2 * BOSS)
        else:
            self.assertBody(BLOCK + post_volume + BOSS)
        self.assertFalse(self.inside(16.5, 0, 12.5))
        self.assertFalse(self.inside(11.5, 5, 12.5))

    # -- Centered, Skip, Distance as spacing (rank 8) --------------------------------------------

    def testDistanceAsSpacingKeepsItWhenTheCountChanges(self):
        """The stub, Spacing 10, 2 occurrences, then 3: the pattern gets longer (x 0, 10, 20);
        the spacing stays 10 (B3-6)."""
        stub = self.stubbed()
        pattern = self.spaced(stub, 10, 2)
        self.recompute()
        self.assertBody(BLOCK + 2 * STUB)
        pattern.Occurrences = 3
        self.recompute()
        self.assertValid(pattern)
        self.assertAlmostEqual(pattern.Offset.Value, 10)
        self.assertBody(BLOCK + 3 * STUB)
        self.assertTrue(self.inside(10, 0, 12.5))
        self.assertTrue(self.inside(19, 0, 12.5))

    def testCenteredLinearPatternRunsBothWays(self):
        """The stub, Spacing 8, 3 occurrences, Centered: Onshape's count is per side, the seed
        included (oracle 9j), so x -16, -8, 0, 8, 16: five stubs, none at 24."""
        stub = self.stubbed()
        pattern = self.spaced(stub, 8, 3)
        pattern.Centered = True
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(BLOCK + 5 * STUB)
        for x in (-16, -8, 8, 16):
            self.assertTrue(self.inside(x, 0, 12.5), x)
        self.assertFalse(self.inside(-12, 0, 12.5))

    def testCenteredLinearPatternWithAnEvenCount(self):
        """The stub, Spacing 5, 4 occurrences, Centered: seven stubs, x -15 to 15, the seed the
        middle one (oracle 9j: count 4 gives 7), nothing past either end."""
        stub = self.stubbed()
        pattern = self.spaced(stub, 5, 4)
        pattern.Centered = True
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(BLOCK + 7 * STUB)
        for x in (-15, -10, -5, 5, 10, 15):
            self.assertTrue(self.inside(x, 0, 12.5), x)
        self.assertFalse(self.inside(-18, 0, 12.5))
        self.assertFalse(self.inside(18, 0, 12.5))

    def testSkippedLinearInstanceIsNotMade(self):
        """The stub, Spacing 10, 3 occurrences, instance (1, 0) skipped: x 0 and 20 only."""
        stub = self.stubbed()
        pattern = self.spaced(stub, 10, 3)
        pattern.SkippedInstances = [1, 0]
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(BLOCK + 2 * STUB)
        self.assertFalse(self.inside(10, 0, 12.5))
        self.assertTrue(self.inside(19, 0, 12.5))

        # The original is never skipped; a pair out of range is ignored
        pattern.SkippedInstances = [0, 0, 7, 0]
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(BLOCK + 3 * STUB)

    def squareWithBoss(self):
        self.block(-20, -20, 20, 20)
        self.squareBoss = self.topPad("Boss", 12, -2, 16, 2)
        self.recompute()
        self.assertAlmostEqual(self.body.Shape.Volume, SQUARE + STUB, places=6)
        return self.squareBoss

    def polar(self, original, angle, occurrences):
        pattern = self.body.newObject("PartDesign::PolarPattern", "PolarPattern")
        pattern.Originals = [original]
        pattern.Axis = self.axis("Z_Axis")
        pattern.Mode = "Extent"
        pattern.Angle = angle
        pattern.Occurrences = occurrences
        self.body.Tip = pattern
        return pattern

    def testSkippedCircularInstanceIsNotMade(self):
        """The square's boss, 360 deg, 4 occurrences, instance 2 (at 180 deg) skipped."""
        boss = self.squareWithBoss()
        pattern = self.polar(boss, 360, 4)
        pattern.SkippedInstances = [2]
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(SQUARE + 3 * STUB)
        self.assertTrue(self.inside(0, 14, 12.5))
        self.assertTrue(self.inside(0, -14, 12.5))
        self.assertFalse(self.inside(-14, 0, 12.5))

    def testCenteredCircularPatternRunsBothWays(self):
        """The square's boss, 90 deg over 3 occurrences, Centered: Onshape's count is per side,
        the seed included, the angle the extent each way (oracle 9j): 0, +-45 and +-90 deg, five
        bosses, none at 180."""
        boss = self.squareWithBoss()
        pattern = self.polar(boss, 90, 3)
        pattern.Centered = True
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(SQUARE + 5 * STUB)
        r = 14 / math.sqrt(2)
        for x, y in ((r, r), (r, -r), (0, 14), (0, -14)):
            self.assertTrue(self.inside(x, y, 12.5), (x, y))
        self.assertFalse(self.inside(-14, 0, 12.5))

    def testCenteredCircularPatternWithAnEvenCount(self):
        """The square's boss, 120 deg over 4 occurrences, Centered: +-40, +-80, +-120 deg around
        the seed (oracle 9j's case), seven bosses, none at 180."""
        boss = self.squareWithBoss()
        pattern = self.polar(boss, 120, 4)
        pattern.Centered = True
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(SQUARE + 7 * STUB)
        for degrees in (-120, -80, -40, 40, 80, 120):
            a = math.radians(degrees)
            self.assertTrue(self.inside(14 * math.cos(a), 14 * math.sin(a), 12.5), degrees)
        self.assertFalse(self.inside(-14, 0, 12.5))

    # -- Reapply: an original that makes nothing at every instance (ops#640) ---------------------

    def tunnelled(self):
        """A block x, y -20..20, z 0..5 (8000) with a through-all slot x 12..18, y -12..-10 (-60).
        The slot's wall on y = -10 is the Tunnel's up-to face: a 2 x 2 rectangle x
        14..16, z 1..3 in a sketch on the plane y = 10 (its normal -y), a Pocket up to that wall,
        y -10..10 (-80). The Hole: a through-all 2 x 2 square at (0, 15), on z = 5 (-20)."""
        self.block(-20, -20, 20, 20)
        self.blockPad.Length = 5
        slotSketch = models.sketch(
            self.doc, "SlotSketch", models.rectangle(12, -12, 18, -10), self.body, z=5
        )
        self.slot = models.pocketThroughAll(self.body, slotSketch, name="Slot")
        self.recompute()
        self.assertBody(8000 - 60)
        wall = [
            index + 1
            for index, face in enumerate(self.slot.Shape.Faces)
            if abs(face.CenterOfMass.y + 10) < 1e-9 and abs(face.CenterOfMass.x - 15) < 1e-9
        ]
        self.assertEqual(len(wall), 1)
        tunnelSketch = models.sketch(
            self.doc,
            "TunnelSketch",
            models.rectangle(14, 1, 16, 3),
            self.body,
            placement=App.Placement(V(0, 10, 0), App.Rotation(V(1, 0, 0), 90)),
        )
        self.tunnel = self.body.newObject("PartDesign::Pocket", "Tunnel")
        self.tunnel.Profile = tunnelSketch
        self.tunnel.Type = "UpToFace"
        self.tunnel.UpToFace = (self.slot, [f"Face{wall[0]}"])
        self.recompute()
        self.assertValid(self.tunnel)
        self.assertBody(8000 - 60 - 80)
        self.assertFalse(self.inside(15, 0, 2))
        holeSketch = models.sketch(
            self.doc, "HoleSketch", models.rectangle(-1, 14, 1, 16), self.body, z=5
        )
        self.hole = models.pocketThroughAll(self.body, holeSketch, name="Hole")
        self.recompute()
        self.assertBody(8000 - 60 - 80 - 20)
        self.seeded = self.body.Shape.Volume

    def halfTurn(self, originals, reapply):
        """A polar pattern of the originals about Z (a datum line at the origin), 360 deg, 2
        occurrences: instance 2 is the originals turned 180 deg. The Tunnel's sketch lies there on
        y = -10, the plane of its up-to face, so its re-run there has no length."""
        line = self.body.newObject("PartDesign::Line", "ZLine")
        pattern = self.body.newObject("PartDesign::PolarPattern", "PolarPattern")
        pattern.Originals = originals
        pattern.Axis = (line, [""])
        pattern.Mode = "Extent"
        pattern.Angle = 360
        pattern.Occurrences = 2
        pattern.Reapply = reapply
        self.body.Tip = pattern
        self.recompute()
        return pattern

    def testReapplyOriginalMakingNothingAtEveryInstanceIsDropped(self):
        """Onshape (ops#640, a replica's circular pattern): with Reapply on, an original whose
        re-run fails at every instance contributes nothing there, while another original is made.
        Onshape gives no message; the fork warns (ops#963 A: never silent about a dropped
        instance). Tunnel and Hole turned 180 deg: the Hole at (0, -15), -20; the Tunnel's
        instance makes nothing (before: refused, "can't be made at any instance")."""
        self.tunnelled()
        pattern = self.halfTurn([self.tunnel, self.hole], reapply=True)
        self.assertValid(pattern)
        self.assertWarning(pattern, "isn't made at 1 of 1 instances")
        self.assertBody(self.seeded - 20)
        self.assertFalse(self.inside(0, -15, 2.5))
        self.assertTrue(self.inside(-15, 0, 2))

    def testReapplyOriginalMakingNothingControls(self):
        """The Hole alone, Reapply on: -20 (the same as above). Tunnel and Hole with Reapply off:
        the Tunnel's prism is copied, x -16..-14, y -10..10 (-80), with the Hole's (-20)."""
        self.tunnelled()
        pattern = self.halfTurn([self.hole], reapply=True)
        self.assertValid(pattern)
        self.assertBody(self.seeded - 20)
        pattern.Originals = [self.tunnel, self.hole]
        pattern.Reapply = False
        self.recompute()
        self.assertValid(pattern)
        self.assertBody(self.seeded - 100)
        self.assertFalse(self.inside(-15, 0, 2))
        self.assertFalse(self.inside(0, -15, 2.5))

    def testReapplyPatternMakingNothingAtAllFailsLoudly(self):
        """With Reapply on, a pattern none of whose originals is made at any instance stays
        refused: the Tunnel alone turned 180 deg."""
        self.tunnelled()
        pattern = self.halfTurn([self.tunnel], reapply=True)
        self.assertFailed(pattern, "can't be made at any instance")
        self.assertFailed(pattern, "instance 2")


    # -- Reapply: an up-to reference another original made (ops#963 A) ---------------------------

    def walled(self, half=50):
        """The plate 100 x 2 half x 10 about the origin, z 0..10 (100000 for half 50), and the
        Pocket 10 x 10, x 30..40, y -5..5, 6 deep from the top (-600): its walls x = 30 and x = 40,
        y = +-5, its floor z = 4. self.wall is the Pocket's wall on x = 30 (60 = 10 x 6)."""
        self.block(-50, -half, 50, half)
        pocketSketch = models.sketch(
            self.doc, "PocketSketch", models.rectangle(30, -5, 40, 5), self.body, z=10
        )
        self.pocket = models.pocket(self.body, pocketSketch, 6, name="WallPocket")
        self.recompute()
        self.assertBody(100 * 2 * half * 10 - 600)
        self.wall = self.faceOf(self.pocket, V(30, 0, 7), 60)

    def faceOf(self, feature, centre, area):
        faces = [
            index + 1
            for index, face in enumerate(feature.Shape.Faces)
            if (face.CenterOfMass - centre).Length < 1e-9 and abs(face.Area - area) < 1e-6
        ]
        self.assertEqual(len(faces), 1, f"{feature.Name}: {faces}")
        return f"Face{faces[0]}"

    def xSketch(self, name, x, geometry):
        """A sketch on the plane x = x: sketch x along y, sketch y along z, its normal +x."""
        return models.sketch(
            self.doc,
            name,
            geometry,
            self.body,
            placement=App.Placement(V(x, 0, 0), App.Rotation(V(1, 1, 1), 120)),
        )

    def barUpTo(self, link, kind="UpToFace", added=40):
        """The Bar: a 4 x 2 pad (y -2..2, z 6..8) from the plane x = 35 towards -x, up to link
        (the Pocket's wall x = 30): x 30..35 inside the Pocket, +40. Reversed is whichever way
        this build's sketch normal needs."""
        sketch = self.xSketch("BarSketch", 35, models.rectangle(-2, 6, 2, 8))
        bar = self.body.newObject("PartDesign::Pad", "Bar")
        bar.Profile = sketch
        bar.Type = kind
        bar.UpToFace = link
        before = self.body.Shape.Volume
        for reversed_ in (True, False):
            bar.Reversed = reversed_
            self.recompute()
            if bar.isValid() and abs(self.body.Shape.Volume - before - added) < 1e-6:
                break
        self.assertValid(bar)
        self.assertBody(before + added)
        return bar

    def quarterTurns(self, originals, reapply=True):
        """A polar pattern about Z, 4 over 360 deg, refined."""
        pattern = self.body.newObject("PartDesign::PolarPattern", "PolarPattern")
        pattern.Originals = originals
        pattern.Axis = self.axis("Z_Axis")
        pattern.Angle = 360
        pattern.Occurrences = 4
        pattern.Refine = True
        pattern.Reapply = reapply
        self.body.Tip = pattern
        self.recompute()
        return pattern

    def assertNoWarning(self, feature):
        self.assertNotIn("Warning", feature.State, feature.getStatusString())

    def assertWarning(self, feature, *texts):
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertIn("Warning", feature.State)
        for text in texts:
            self.assertIn(text, feature.getStatusString())

    def testReapplyUpToAWallAnotherOriginalMade(self):
        """ops#963 A (scripts/repro_963_reapply_upto_face.py): the Bar ends on the Pocket's wall;
        both turned a quarter four times, Reapply on. Each instance's Bar ends on its own
        instance's wall, as Onshape's Reapply features (the team's studio): 100000 - 4 x 600 +
        4 x 40 = 97760, 6 + 4 x (5 of the pocket + 5 of the bar) = 46 faces, no warning. Before:
        97680 and 36 faces (the instances at 90 and 270 deg dropped, silently)."""
        self.walled()
        bar = self.barUpTo((self.pocket, [self.wall]))
        pattern = self.quarterTurns([self.pocket, bar])
        self.assertValid(pattern)
        self.assertNoWarning(pattern)
        self.assertBody(97760)
        self.assertEqual(len(self.body.Shape.Faces), 46)
        for x, y in ((32.5, 0), (0, 32.5), (-32.5, 0), (0, -32.5)):
            self.assertTrue(self.inside(x, y, 7), f"no bar at ({x}, {y})")

    def testReapplyUpToAWallControlOff(self):
        """The same with Reapply off (each instance a copy): 97760 too."""
        self.walled()
        bar = self.barUpTo((self.pocket, [self.wall]))
        pattern = self.quarterTurns([self.pocket, bar], reapply=False)
        self.assertValid(pattern)
        self.assertBody(97760)

    def testReapplyUpToAFloorControl(self):
        """A column up to the Pocket's floor (a 4 x 4 pad x 33..37, y -2..2 from the top down to
        z = 4, +96), which a turn about Z leaves in its plane: 100000 - 2400 + 4 x 96 = 97984,
        Reapply on, as before ops#963."""
        self.walled()
        floor = self.faceOf(self.pocket, V(35, 0, 4), 100)
        sketch = models.sketch(
            self.doc, "ColumnSketch", models.rectangle(33, -2, 37, 2), self.body, z=10
        )
        column = self.body.newObject("PartDesign::Pad", "Column")
        column.Profile = sketch
        column.Type = "UpToFace"
        column.UpToFace = (self.pocket, [floor])
        self.body.Tip = column
        for reversed_ in (True, False):
            column.Reversed = reversed_
            self.recompute()
            if column.isValid() and abs(column.Shape.Volume - 100000 + 600 - 96) < 1e-6:
                break
        self.assertBody(100000 - 600 + 96)
        pattern = self.quarterTurns([self.pocket, column])
        self.assertValid(pattern)
        self.assertNoWarning(pattern)
        self.assertBody(97984)

    def testReapplyUpToTheWallPickedOnALaterFeature(self):
        """The wall picked on a later feature's shape (the usual pick in the GUI: the tip), here a
        stud padded elsewhere after the Pocket (4 x 4 x 5 at x -32..-28, y -2..2, +80): the face's
        maker is still the Pocket, so each instance's Bar ends on its own wall: 97760 + 80."""
        self.walled()
        stud = self.topPad("Stud", -32, -2, -28, 2)
        self.recompute()
        self.assertBody(100000 - 600 + 80)
        wall = self.faceOf(stud, V(30, 0, 7), 60)
        sketch = self.xSketch("BarSketch", 35, models.rectangle(-2, 6, 2, 8))
        bar = self.body.newObject("PartDesign::Pad", "Bar")
        bar.Profile = sketch
        bar.Type = "UpToFace"
        bar.UpToFace = (stud, [wall])
        for reversed_ in (True, False):
            bar.Reversed = reversed_
            self.recompute()
            if bar.isValid() and abs(self.body.Shape.Volume - 100000 + 600 - 80 - 40) < 1e-6:
                break
        self.assertBody(100000 - 600 + 80 + 40)
        pattern = self.quarterTurns([self.pocket, bar])
        self.assertValid(pattern)
        self.assertNoWarning(pattern)
        self.assertBody(97760 + 80)

    def testReapplyUpToAVertexAnotherOriginalMade(self):
        """Up to a vertex the Pocket made, its wall's corner (30, 5, 4): the plane x = 30 at each
        instance, as the wall: 97760, no warning (the own path and its guard, FeatureExtrude.cpp
        distanceTo). Integration gets 97760 here too: the vertex it carries back gives a plane
        (x = +-5, -30) whose longer bar runs only through solid."""
        self.walled()
        vertices = [
            index + 1
            for index, vertex in enumerate(self.pocket.Shape.Vertexes)
            if (vertex.Point - V(30, 5, 4)).Length < 1e-9
        ]
        self.assertEqual(len(vertices), 1)
        bar = self.barUpTo((self.pocket, [f"Vertex{vertices[0]}"]), kind="UpToVertex")
        pattern = self.quarterTurns([self.pocket, bar])
        self.assertValid(pattern)
        self.assertNoWarning(pattern)
        self.assertBody(97760)

    def testReapplyMakerMissingAtAnInstanceWarns(self):
        """The plate 100 x 50 (y -25..25, 50000): turned a quarter, the Pocket lies off it (y
        30..40) and cuts nothing, so that instance has no wall and its Bar isn't made there (the
        guard: the instance's own copy of the wall must be on the part). The pattern warns (Onshape:
        that instance's feature fails and contributes nothing). The Pocket and the Bar at 0 and 180
        deg: 50000 - 2 x 600 + 2 x 40 = 48880. (The Originals are read in the Body's order, so a
        maker can't be listed after its reader. With the plate's edge at y = 30, in the turned
        wall's plane, the guard finds the wall on the plate's side and the bar runs to it.)"""
        self.walled(half=25)
        bar = self.barUpTo((self.pocket, [self.wall]))
        pattern = self.quarterTurns([self.pocket, bar])
        self.assertWarning(pattern, "isn't made at 2 of 3", "isn't there")
        self.assertBody(48880)
        self.assertTrue(self.inside(-32.5, 0, 7))
        self.assertFalse(self.inside(0, 32.5, 7))

    def testReapplyUpToAFaceMadeTogetherWithTheBaseIsOutside(self):
        """ops#992 (the team's mirrored case walls): a face refine merged from an original's face
        and an earlier feature's is the earlier feature's, as Onshape names it, so it stays outside
        (the same face at every instance, Onshape O6). The plate x -50..50, y -50..50, z 0..10
        (100000) and the Wall on it, x -50..50, y 40..50, z 10..20 (10000): its front y = 40. The
        Step on the Wall, x 20..30, y 40..50, z 20..25 (500, refined): its front merges with the
        Wall's into one face. The Rib, x 22..28, z 12..14, from the plane y = 30 up to that face
        (y 30..40, 120). Mirrored across YZ with Reapply: the Step and the Rib at x -30..-20, the Rib
        up to the mirrored part's y = 40: 100000 + 10000 + 2 x (500 + 120) = 111240, no warning.
        Before: refused ("made together"). Where the pattern moves such a face off its plane it is
        read as outside too, as 1.0.4 did (coordinator c797's ruling; what Onshape does there is
        an open oracle question, ops#992's follow-up)."""
        self.block(-50, -50, 50, 50)
        wallSketch = models.sketch(
            self.doc, "WallSketch", models.rectangle(-50, 40, 50, 50), self.body, z=10
        )
        models.pad(self.body, wallSketch, 10, name="Wall")
        stepSketch = models.sketch(
            self.doc, "StepSketch", models.rectangle(20, 40, 30, 50), self.body, z=20
        )
        step = models.pad(self.body, stepSketch, 5, name="Step")
        step.Refine = True
        self.recompute()
        self.assertBody(110500)
        front = self.faceOf(step, V(50 * 25 / 1050, 40, (1000 * 15 + 50 * 22.5) / 1050), 1050)
        # A sketch on the plane y = 30: sketch x along x, sketch y along z, its normal -y
        sketch = models.sketch(
            self.doc,
            "RibSketch",
            models.rectangle(22, 12, 28, 14),
            self.body,
            placement=App.Placement(V(0, 30, 0), App.Rotation(V(1, 0, 0), 90)),
        )
        rib = self.body.newObject("PartDesign::Pad", "Rib")
        rib.Profile = sketch
        rib.Type = "UpToFace"
        rib.UpToFace = (step, [front])
        for reversed_ in (True, False):
            rib.Reversed = reversed_
            self.recompute()
            if rib.isValid() and abs(self.body.Shape.Volume - 110620) < 1e-6:
                break
        self.assertValid(rib)
        self.assertBody(110620)
        mirrored = self.body.newObject("PartDesign::Mirrored", "Mirrored")
        mirrored.Originals = [step, rib]
        mirrored.MirrorPlane = self.axis("YZ_Plane")
        mirrored.Refine = True
        mirrored.Reapply = True
        self.body.Tip = mirrored
        self.recompute()
        self.assertValid(mirrored)
        self.assertNoWarning(mirrored)
        self.assertBody(111240)
        for x in (25, -25):
            self.assertTrue(self.inside(x, 35, 13), f"no rib at x = {x}")
            self.assertTrue(self.inside(x, 45, 22.5), f"no step at x = {x}")

    def testReapplyUpToAnOutsideFaceWithATurnedTwin(self):
        """Onshape O6q (oracle963b, 11-22): an outside face stays the same face at every instance
        of a quarter turn too, even on a part the turn maps onto itself. The plate is square, so a quarter turn maps
        its side x = 50 onto y = 50. A pad up to the plate's side (an outside face: the plate made
        it) from x = 35 in the Pocket (y -2..2, z 6..8; x 35..40 in the Pocket's air, +40) stays
        outside: at each instance it re-runs up to the seed's face carried back, never its turned
        twin. At 90 and 270 deg that face is parallel to the pad: not made, with a warning (Onshape
        makes the whole pattern an error there, PATTERN_FEATURE_FAILED; the same geometry: only
        the seed's bar). With the twin read as own every instance would have its bar (97760)."""
        self.walled()
        side = self.faceOf(self.blockPad, V(50, 0, 5), 1000)
        bar = self.barUpTo((self.blockPad, [side]), added=40)
        pattern = self.quarterTurns([self.pocket, bar])
        self.assertWarning(pattern, "isn't made at 2 of 3", "parallel")
        self.assertNotAlmostEqual(self.body.Shape.Volume, 97760, places=4)
        self.assertFalse(self.inside(0, 37.5, 7))

    def testReapplyHoleUpToAWallAnotherOriginalMade(self):
        """A hole up to the Pocket's wall: d 2, from the plane x = 20 at (y 0, z 5) towards +x, up
        to x = 30 (pi x 10 removed). Each instance's hole ends on its own wall: 100000 - 2400 -
        4 x 10 pi, no warning."""
        self.walled()
        sketch = self.xSketch("HoleSketch", 20, [models.circle(0, 5, 1)])
        hole = self.body.newObject("PartDesign::Hole", "Hole")
        hole.Profile = sketch
        hole.Diameter = 2
        hole.DrillPoint = "Flat"
        hole.DepthType = "UpToFace"
        hole.UpToFace = (self.pocket, [self.wall])
        want = 100000 - 600 - 10 * math.pi
        for reversed_ in (False, True):
            hole.Reversed = reversed_
            self.recompute()
            if hole.isValid() and abs(self.body.Shape.Volume - want) < 1e-6:
                break
        self.assertBody(want)
        pattern = self.quarterTurns([self.pocket, hole])
        self.assertValid(pattern)
        self.assertNoWarning(pattern)
        self.assertBody(100000 - 2400 - 40 * math.pi)

    def testReapplyUpToARingCapAnotherOriginalMade(self):
        """Review pr963a-r1 T1: an ellipse pad (centre (30, 20), semi-axes 4 and 2) from the
        plate's top up to the top of a ring Boss (radii 8 and 4 about (30, 0), z 10..20), both
        turned a quarter four times, Reapply on. An ellipse takes the up-to plane's blind shortcut
        (ops#751), and the ring's top plane has its origin at the ring's centre, in its hole, off
        the face: the face itself is on each instance's part, so every instance's pad is made,
        no warning: 100000 + 4 x 480 pi (rings) + 4 x 80 pi (pads). Before: the point guard ran
        on the plane's origin and dropped the instances at 90, 180 and 270 deg."""
        self.block(-50, -50, 50, 50)
        ringSketch = models.sketch(
            self.doc,
            "RingSketch",
            [models.circle(30, 0, 8), models.circle(30, 0, 4)],
            self.body,
            z=10,
        )
        ring = models.pad(self.body, ringSketch, 10, name="Ring")
        self.recompute()
        top = self.faceOf(ring, V(30, 0, 20), 48 * math.pi)
        ellipse = Part.Ellipse(V(34, 20, 0), V(30, 22, 0), V(30, 20, 0))
        sketch = models.sketch(self.doc, "EllipseSketch", [ellipse], self.body, z=10)
        pad = self.body.newObject("PartDesign::Pad", "EllipsePad")
        pad.Profile = sketch
        pad.Type = "UpToFace"
        pad.UpToFace = (ring, [top])
        self.recompute()
        self.assertValid(pad)
        self.assertBody(100000 + 480 * math.pi + 80 * math.pi)
        pattern = self.quarterTurns([ring, pad])
        self.assertValid(pattern)
        self.assertNoWarning(pattern)
        self.assertBody(100000 + 4 * 480 * math.pi + 4 * 80 * math.pi)
        for x, y in ((30, 20), (-20, 30), (-30, -20), (20, -30)):
            self.assertTrue(self.inside(x, y, 15), f"no pad at ({x}, {y})")

    def testReapplyUpToAWholeDatumPlaneAfterAnOriginal(self):
        """Review pr963a-r1 T2: a 10 x 10 pad (x -40..-30, y 20..30) from the plate's top up to a
        datum plane z = 25 as a whole object (UpToShape), the datum made after the Pocket (x
        -40..-30, y -5..5, 6 deep); both patterned along X, 3 over 40, Reapply on. The pattern
        neither makes nor moves the datum plane, so it is outside: each instance's pad ends on z =
        25, no warning: 100000 + 3 x (1500 - 600). Before: refused as a whole object made after
        an original."""
        self.block(-50, -50, 50, 50)
        pocketSketch = models.sketch(
            self.doc, "PocketSketch", models.rectangle(-40, -5, -30, 5), self.body, z=10
        )
        pocket = models.pocket(self.body, pocketSketch, 6, name="Pocket")
        datum = self.body.newObject("PartDesign::Plane", "DatumPlane")
        datum.AttachmentSupport = [(models.originFeature(self.body, "XY_Plane"), "")]
        datum.MapMode = "FlatFace"
        datum.AttachmentOffset = App.Placement(V(0, 0, 25), App.Rotation())
        sketch = models.sketch(
            self.doc, "PadSketch", models.rectangle(-40, 20, -30, 30), self.body, z=10
        )
        pad = self.body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = sketch
        pad.Type = "UpToShape"
        pad.UpToShape = [(datum, [""])]
        self.recompute()
        self.assertValid(pad)
        self.assertBody(100000 - 600 + 1500)
        pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
        pattern.Originals = [pocket, pad]
        pattern.Direction = self.axis("X_Axis")
        pattern.Mode = "Extent"
        pattern.Length = 40
        pattern.Occurrences = 3
        pattern.Reapply = True
        self.body.Tip = pattern
        self.recompute()
        self.assertValid(pattern)
        self.assertNoWarning(pattern)
        self.assertBody(100000 + 3 * (1500 - 600))
        for x in (-35, -15, 5):
            self.assertTrue(self.inside(x, 25, 20), f"no pad at x {x}")


    def testReapplyUpToAnOwnFaceThePatternMoves(self):
        """Review pr963a-r2 SideCap: a Block (x -10..10, y -30..-20, z 10..20) and a pad from the
        plane y = -50 along +y up to the Block's side y = -30 (20 long; an ellipse, semi-axes 4 and
        2 about (x 0, z 15): the blind shortcut; a 10 x 6 rectangle: the up-to prism), both patterned
        along Y, 2 over 60, Reapply on. The second instance's pad ends on its own Block's side (y =
        30): 100000 + 2 x 2000 + 2 x 20 x area, no warning. Integration carries the seed's face to
        the instance and the pad runs to y = -30 there, the wrong length (105256.6 against 105005.3
        for the ellipse)."""
        for ellipse in (True, False):
            with self.subTest(ellipse=ellipse):
                if hasattr(self, "body"):
                    App.closeDocument(self.doc.Name)
                    self.doc = App.newDocument("PartDesignTestPatternRules")
                self.block(-50, -50, 50, 50)
                block = self.topPad("SideBlock", -10, -30, 10, -20)
                block.Length = 10
                self.recompute()
                side = self.faceOf(block, V(0, -30, 15), 200)
                if ellipse:
                    geometry = [Part.Ellipse(V(4, -15, 0), V(0, -13, 0), V(0, -15, 0))]
                    area = 8 * math.pi
                else:
                    geometry = models.rectangle(-5, -18, 5, -12)
                    area = 60
                sketch = models.sketch(
                    self.doc,
                    "SideSketch",
                    geometry,
                    self.body,
                    placement=App.Placement(V(0, -50, 0), App.Rotation(V(1, 0, 0), -90)),
                )
                pad = self.body.newObject("PartDesign::Pad", "SidePad")
                pad.Profile = sketch
                pad.Type = "UpToFace"
                pad.UpToFace = (block, [side])
                want = 100000 + 2000 + 20 * area
                for reversed_ in (False, True):
                    pad.Reversed = reversed_
                    self.recompute()
                    if pad.isValid() and abs(self.body.Shape.Volume - want) < 1e-6:
                        break
                self.assertBody(want)
                pattern = self.body.newObject("PartDesign::LinearPattern", "LinearPattern")
                pattern.Originals = [block, pad]
                pattern.Direction = self.axis("Y_Axis")
                pattern.Mode = "Extent"
                pattern.Length = 60
                pattern.Occurrences = 2
                pattern.Reapply = True
                self.body.Tip = pattern
                self.recompute()
                self.assertValid(pattern)
                self.assertNoWarning(pattern)
                self.assertBody(100000 + 2 * 2000 + 2 * 20 * area)
                self.assertTrue(self.inside(0, 20, 15), "no pad at the second instance")


if __name__ == "__main__":
    unittest.main()
