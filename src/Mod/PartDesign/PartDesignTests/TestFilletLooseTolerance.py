# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH, ops#1136 (notes/ring-fillet-loose-tolerance-gypsum.md 3, 5): a fillet whose corners
# OCCT closes with loose patches is refused, loudly, not kept silently wrong.

"""Designed models: a regular 12-gon peg (circumradius 10, side 5.176) under a block (a 12-gon,
circumradius 80). The block's underside is flat (each ring vertex has 3 edges) or a shallow
12-sided pyramid with its apex 6 below the rim and its ridges over the peg's vertical edges (each
ring vertex has 4 edges: the two ring edges, the peg's edge and the ridge). The fillet picks the
12 ring edges where the peg meets the underside.

The check reads OCCT's corner faces (the faces it generates from a vertex of the base) at ring
vertices (at least 2 picked edges meet and at least 2 of the vertex's edges are not picked) and
refuses the fillet where they are looser than max(0.03 x the radius, 1e-3, 10 x the base's
tolerance).

Measured on OCCT (macOS arm64, the fork at integration bc1da649b0): on the flat underside OCCT's
ring is tight (new tolerances under 1e-6, 12 rounds, no corner faces). On the pyramid it adds 12
corner patches and closes them with tolerances of about 0.124 times the radius: 2.58 at a radius
of four sides, against the base's 1e-7 (FGH Gypsum #22's form: 5 mm); 0.054 to 0.142 times the radius
over apex depths 0.5 to 14 (from 16 OCCT builds no patches). Good corners at ring vertices (a
pyramid-roofed prism's) stay under 0.0103 times the radius; corners at vertices with fewer unpicked
edges are not read (an oblique apex's reach 0.138, an unequal-pitch hip's eaves 0.032). Onshape builds the ring as
12 rounds meeting in creases (note 1); until the fork builds that (change 2), the fillet fails with
a message, as Onshape's own refusals do."""

import math
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector

R = 10.0
SIDE = 2 * R * math.sin(math.pi / 12)


def ngon(radius, z, n=12):
    return [
        V(radius * math.cos(2 * math.pi * k / n), radius * math.sin(2 * math.pi * k / n), z)
        for k in range(n)
    ]


def ring_model(pyramid, depth=6.0):
    """The peg under the block; `pyramid`: the underside a 12-sided pyramid, apex `depth` below."""
    rim = ngon(80.0, 0.0)
    block = Part.Face(Part.makePolygon(rim + [rim[0]])).extrude(V(0, 0, 30))
    if pyramid:
        apex = V(0, 0, -depth)
        faces = [Part.Face(Part.makePolygon([rim[k], rim[(k + 1) % 12], apex, rim[k]])) for k in range(12)]
        faces.append(Part.Face(Part.makePolygon(rim + [rim[0]])))
        block = block.fuse(Part.Solid(Part.Shell(faces))).removeSplitter()
    foot = ngon(R, -60.0)
    peg = Part.Face(Part.makePolygon(foot + [foot[0]])).extrude(V(0, 0, 60))
    return block.fuse(peg).removeSplitter()


def ring_edges(shape):
    """The 12 edges where the peg meets the underside (both ends at the peg's corners, z above
    its foot)."""
    out = []
    for e in shape.Edges:
        a, b = e.Vertexes[0].Point, e.Vertexes[-1].Point
        if (
            abs(a.z - b.z) < 1e-9
            and a.z > -59
            and abs(math.hypot(a.x, a.y) - R) < 1e-6
            and abs(math.hypot(b.x, b.y) - R) < 1e-6
        ):
            out.append(e)
    return out


def apex_pyramid(n, scale):
    """A pyramid on a regular n-gon (circumradius 50, height 60), scaled"""
    rim = [
        V(50 * scale * math.cos(2 * math.pi * k / n), 50 * scale * math.sin(2 * math.pi * k / n), 0)
        for k in range(n)
    ]
    apex = V(0, 0, 60 * scale)
    faces = [Part.Face(Part.makePolygon([rim[k], rim[(k + 1) % n], apex, rim[k]])) for k in range(n)]
    faces.append(Part.Face(Part.makePolygon(rim + [rim[0]])))
    return Part.Solid(Part.Shell(faces))


def hip_roof_house(scale):
    """A 100 x 60 x 30 box under a hip roof (ridge 40 long, 25 high): 4 edges meet at each eave
    corner, 3 of them the roof's"""
    s = scale
    roof = Part.Solid(
        Part.Shell(
            [
                Part.Face(Part.makePolygon(q))
                for q in [
                    [V(0, 0, 0), V(100 * s, 0, 0), V(70 * s, 30 * s, 25 * s), V(30 * s, 30 * s, 25 * s), V(0, 0, 0)],
                    [V(100 * s, 0, 0), V(100 * s, 60 * s, 0), V(70 * s, 30 * s, 25 * s), V(100 * s, 0, 0)],
                    [V(100 * s, 60 * s, 0), V(0, 60 * s, 0), V(30 * s, 30 * s, 25 * s), V(70 * s, 30 * s, 25 * s), V(100 * s, 60 * s, 0)],
                    [V(0, 60 * s, 0), V(0, 0, 0), V(30 * s, 30 * s, 25 * s), V(0, 60 * s, 0)],
                    [V(0, 0, 0), V(0, 60 * s, 0), V(100 * s, 60 * s, 0), V(100 * s, 0, 0), V(0, 0, 0)],
                ]
            ]
        )
    )
    return Part.makeBox(100 * s, 60 * s, 30 * s, V(0, 0, -30 * s)).fuse(roof).removeSplitter()


def oblique_pyramid(n, radius, apex):
    """A pyramid on a regular n-gon with its apex anywhere above the base."""
    rim = ngon(radius, 0.0, n)
    faces = [Part.Face(Part.makePolygon([rim[k], rim[(k + 1) % n], apex, rim[k]])) for k in range(n)]
    faces.append(Part.Face(Part.makePolygon(rim + [rim[0]])))
    return Part.Solid(Part.Shell(faces))


def unequal_hip_house(s, ridge_height, end_run, length=100.0):
    """A length x 60 x 30 box under a hip roof whose ends run `end_run` in from the gables and whose
    ridge is `ridge_height` high: the end and side slopes differ in pitch."""
    L, h, e = length * s, ridge_height * s, end_run * s
    quads = [
        [V(0, 0, 0), V(L, 0, 0), V(L - e, 30 * s, h), V(e, 30 * s, h)],
        [V(L, 0, 0), V(L, 60 * s, 0), V(L - e, 30 * s, h)],
        [V(L, 60 * s, 0), V(0, 60 * s, 0), V(e, 30 * s, h), V(L - e, 30 * s, h)],
        [V(0, 60 * s, 0), V(0, 0, 0), V(e, 30 * s, h)],
        [V(0, 0, 0), V(0, 60 * s, 0), V(L, 60 * s, 0), V(L, 0, 0)],
    ]
    roof = Part.Solid(Part.Shell([Part.Face(Part.makePolygon(q + [q[0]])) for q in quads]))
    return Part.makeBox(L, 60 * s, 30 * s, V(0, 0, -30 * s)).fuse(roof).removeSplitter()


def peg_on_a_roof():
    """The ring inverted: the 12-gon peg rises from a 12-sided pyramid roof (rim radius 80, apex 6
    above the rim) on a 12-gon prism; each ring vertex has the two ring edges, the peg's edge and
    the ridge."""
    rim = ngon(80.0, 0.0)
    prism = Part.Face(Part.makePolygon(ngon(80.0, -30.0) + [ngon(80.0, -30.0)[0]])).extrude(V(0, 0, 30))
    apex = V(0, 0, 6.0)
    faces = [Part.Face(Part.makePolygon([rim[k], rim[(k + 1) % 12], apex, rim[k]])) for k in range(12)]
    faces.append(Part.Face(Part.makePolygon(rim + [rim[0]])))
    roof = prism.fuse(Part.Solid(Part.Shell(faces))).removeSplitter()
    foot = ngon(R, 0.0)
    peg = Part.Face(Part.makePolygon(foot + [foot[0]])).extrude(V(0, 0, 60))
    return roof.fuse(peg).removeSplitter()


REFUSAL = "as OCCT builds it closes its corners with patches of tolerance"


def largest_new_tolerance(result, base):
    """The largest tolerance of a vertex, edge or face of `result` that is not `base`'s."""
    largest = 0.0
    for kind in ("Vertexes", "Edges", "Faces"):
        known = getattr(base, kind)
        for s in getattr(result, kind):
            if not any(s.isSame(k) for k in known):
                largest = max(largest, s.Tolerance)
    return largest


class TestFilletLooseTolerance(unittest.TestCase):
    def setUp(self):
        self.doc = FreeCAD.newDocument("TestFilletLooseTolerance")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def testTheModels(self):
        """12 ring edges; 3 edges at a ring vertex on the flat underside, 4 on the pyramid."""
        for pyramid, count in ((False, 3), (True, 4)):
            base = ring_model(pyramid)
            edges = ring_edges(base)
            self.assertEqual(len(edges), 12, pyramid)
            self.assertAlmostEqual(edges[0].Length, SIDE, places=9)
            vertex = edges[0].Vertexes[0]
            meeting = [e for e in base.Edges if any(v.isSame(vertex) for v in e.Vertexes)]
            self.assertEqual(len(meeting), count, pyramid)

    def assertRefused(self, base, radius):
        with self.assertRaises(Exception) as raised:
            base.makeFillet(radius, ring_edges(base))
        text = str(raised.exception)
        self.assertIn(REFUSAL, text)
        self.assertIn("ops#1136", text)

    def testRingOnAPyramidIsRefused(self):
        """4-edge vertices, radius 0.1, 2 and 4 sides: OCCT's corner patches at about 0.124 times
        the radius (4 times the bound of 0.03 r; 0.064 mm at 0.1 side, under the first version's
        0.1 mm) are refused at every size, with the reason."""
        base = ring_model(True)
        for sides in (0.1, 2.0, 4.0):
            with self.subTest(sides=sides):
                self.assertRefused(base, sides * SIDE)

    def testRingOnSteeperAndShallowerPyramidsIsRefused(self):
        """The apex 1 and 12 below the rim: patches at 0.088 and 0.056 times the radius."""
        for depth in (1.0, 12.0):
            with self.subTest(depth=depth):
                self.assertRefused(ring_model(True, depth), 2 * SIDE)

    def testRingOnAFlatUndersideIsKept(self):
        """3-edge vertices, radius 4 sides: OCCT's ring is tight and kept as before: one valid
        solid, 12 faces more than the base, nothing new looser than 1e-3, material added."""
        base = ring_model(False)
        result = base.makeFillet(4 * SIDE, ring_edges(base))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), len(base.Faces) + 12)
        self.assertLess(largest_new_tolerance(result, base), 1e-3)
        self.assertGreater(result.Volume, base.Volume)

    def testLooseBaseDecides(self):
        """Control: the pyramid's model with every tolerance raised to 0.2, radius 0.5 side: OCCT's
        patches (about 0.32) stay under 10 times the base's tolerance (2.0), which decides over
        0.03 r (0.078): kept, as before ops#1136."""
        base = ring_model(True)
        base.fixTolerance(0.2)
        result = base.makeFillet(0.5 * SIDE, ring_edges(base))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(base.Faces) + 24)
        self.assertGreater(largest_new_tolerance(result, base), 0.03 * 0.5 * SIDE)

    def testCornersOcctBuildsWellAreKept(self):
        """Controls with corner faces: a box's 12 edges (8 tight corners); a square pyramid's 4
        side edges at 120 mm (1 corner at 0.0033 r); a hip roof's 9 roof edges at 120 mm (6
        corners at 0.012 r, 3 of the 4 edges picked at the eaves)."""
        box = Part.makeBox(10, 20, 30)
        pyramid = apex_pyramid(4, 40.0)
        house = hip_roof_house(40.0)
        cases = (
            ("box", box, box.Edges, 2.0, 20),
            (
                "apex",
                pyramid,
                [e for e in pyramid.Edges if max(v.Point.z for v in e.Vertexes) > 1e-6],
                120.0,
                5,
            ),
            (
                "hip",
                house,
                [e for e in house.Edges if min(v.Point.z for v in e.Vertexes) > -1e-6 * 40],
                120.0,
                15,
            ),
        )
        for name, base, edges, radius, added in cases:
            with self.subTest(name=name):
                result = base.makeFillet(radius, edges)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Faces), len(base.Faces) + added)

    def testRingOnAPyramidRoofIsRefused(self):
        """The ring inverted: the peg rising from a pyramid roof, radius one side: the ring
        vertices have 2 unpicked edges (the peg's and the ridge) and OCCT's patches sit at about
        0.124 times the radius (0.64 against the bound of 0.155): refused."""
        base = peg_on_a_roof()
        edges = [e for e in ring_edges(base) if e.Vertexes[0].Point.z < 59]
        self.assertEqual(len(edges), 12)
        with self.assertRaises(Exception) as raised:
            base.makeFillet(SIDE, edges)
        self.assertIn(REFUSAL, str(raised.exception))

    def testCornersAtVerticesWithFewUnpickedEdgesAreNotRead(self):
        """Corners outside ring vertices are kept, however loose (note 3, the unpicked-edge
        clause): an oblique pentagonal pyramid (circumradius 30, apex at (45, 5, 30)) with its 5
        side edges filleted at radius 1 (every edge at the apex picked; OCCT's corner at about
        0.138 times the radius), and a hip roof with unequal pitches at 600 mm (ends run 60 in,
        ridge 150 high) with its 9 roof edges filleted at radius 18 (1 unpicked edge at each eave
        corner; about 0.030 times the radius): both build as before ops#1136."""
        pyramid = oblique_pyramid(5, 30.0, V(45, 5, 30))
        house = unequal_hip_house(6.0, 25.0, 10.0)
        cases = (
            ("oblique apex", pyramid, [e for e in pyramid.Edges if max(v.Point.z for v in e.Vertexes) > 1e-6], 1.0),
            ("unequal hip", house, [e for e in house.Edges if min(v.Point.z for v in e.Vertexes) > -1e-6 * 6], 18.0),
        )
        for name, base, edges, radius in cases:
            with self.subTest(name=name):
                result = base.makeFillet(radius, edges)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                self.assertLess(result.Volume, base.Volume)

    def testChamferCornersAreNotRead(self):
        """Chamfers are outside the check (note 3: their corner patches overlap the ring's
        ratio, and Onshape's answer is O8's): a square pyramid's side edges chamfered by 18 at
        300 mm build as before, whatever their patch's tolerance."""
        pyramid = apex_pyramid(4, 6.0)
        edges = [e for e in pyramid.Edges if max(v.Point.z for v in e.Vertexes) > 1e-6]
        result = pyramid.makeChamfer(18.0, edges)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(pyramid.Faces) + 5)

    def body(self, pyramid):
        feature = self.doc.addObject("Part::Feature", "Base")
        feature.Shape = ring_model(pyramid)
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = feature
        self.doc.recompute()
        names = [
            "Edge%d" % i
            for i, e in enumerate(feature.Shape.Edges, 1)
            if any(e.isSame(r) for r in ring_edges(feature.Shape))
        ]
        self.assertEqual(len(names), 12)
        return body, names

    def testPartDesignFilletFailsLoudly(self):
        """FGH Gypsum #22's form as a feature: the Fillet of the pyramid's ring at 4 sides fails
        with the reason (before ops#1136: valid, with OCCT's corner patches, silently)."""
        body, names = self.body(True)
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (body.BaseFeature, names)
        fillet.Radius = 4 * SIDE
        self.doc.recompute()
        self.assertFalse(fillet.isValid())
        self.assertIn(REFUSAL, fillet.getStatusString())

    def testPartDesignFilletOnAFlatUndersideBuilds(self):
        body, names = self.body(False)
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (body.BaseFeature, names)
        fillet.Radius = 4 * SIDE
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Faces), len(body.BaseFeature.Shape.Faces) + 12)
