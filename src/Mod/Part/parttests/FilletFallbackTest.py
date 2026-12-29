# SPDX-License-Identifier: LGPL-2.1-or-later

"""The fillets and chamfers OCCT refuses, built exactly (ops#300).

OCCT fails whenever a fillet's or chamfer's new edge would land on an existing edge (a full round,
a chamfer to an edge). makeFillet and makeChamfer then build them as exact Booleans. Designed
models; the expectations are analytic volumes.
"""

import math
import time
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector


def fillet_section(r):
    return r * r * (1 - math.pi / 4)


def fillet_centroid(r):
    return r * (10 - 3 * math.pi) / (12 - 3 * math.pi)


def edge_between(shape, p, q):
    p, q = V(*p), V(*q)
    for edge in shape.Edges:
        a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
        if ((a - p).Length < 1e-7 and (b - q).Length < 1e-7) or (
            (a - q).Length < 1e-7 and (b - p).Length < 1e-7
        ):
            return edge
    raise RuntimeError("no edge between %s and %s" % (p, q))


def top_edges(box):
    """The long top edges of the box 30 x 4 x 20"""
    return [edge_between(box, (0, 0, 20), (30, 0, 20)), edge_between(box, (0, 4, 20), (30, 4, 20))]


def half_space(point, normal, size=100.0):
    """A box filling the side of the plane the normal points to, within size of the point"""
    normal = V(*normal).normalize()
    rotation = FreeCAD.Rotation(V(0, 0, 1), normal)
    box = Part.makeBox(2 * size, 2 * size, size)
    box.Placement = FreeCAD.Placement(V(*point) - rotation.multVec(V(size, size, 0)), rotation)
    return box


def gauss_legendre(f, a, b, n=32):
    """The integral of f over [a, b], its nodes by Newton's method"""
    total = 0.0
    for i in range(1, n + 1):
        x = math.cos(math.pi * (i - 0.25) / (n + 0.5))
        for _ in range(100):
            p0, p1 = 1.0, x
            for k in range(2, n + 1):
                p0, p1 = p1, ((2 * k - 1) * x * p1 - (k - 1) * p0) / k
            derivative = n * (x * p1 - p0) / (x * x - 1)
            step = p1 / derivative
            x -= step
            if abs(step) < 1e-16:
                break
        total += 2 / ((1 - x * x) * derivative * derivative) * f((a + b) / 2 + (b - a) / 2 * x)
    return total * (b - a) / 2


def plate_top_removed(a, b, alpha, r, depth):
    """What rounds of r on the four top edges of a plate remove: its top the rectangle a x b, its
    sides (x = 0, x = a, y = 0, y = b) meeting the top at the dihedral angles alpha. A slice at the
    depth z = r (1 - cos theta) is the rectangle with each side z cot(alpha) in from the top's,
    and it loses a band along each side, w = r cot(alpha / 2) - r sin theta - z cot(alpha) wide,
    down to theta = pi - alpha: the union of the rounds (their miter where the angles are equal)"""

    def removed(theta):
        z = r * (1 - math.cos(theta))
        outer = [z / math.tan(angle) for angle in alpha]
        inner = [
            o
            + (
                r / math.tan(angle / 2) - r * math.sin(theta) - o
                if theta <= math.pi - angle
                else 0.0
            )
            for o, angle in zip(outer, alpha)
        ]
        area = (a - outer[0] - outer[1]) * (b - outer[2] - outer[3])
        return (area - (a - inner[0] - inner[1]) * (b - inner[2] - inner[3])) * r * math.sin(theta)

    last = math.acos(1 - min(depth, 2 * r) / r)
    ends = sorted({0.0, last} | {min(max(math.pi - angle, 0.0), last) for angle in alpha})
    return sum(gauss_legendre(removed, p, q) for p, q in zip(ends, ends[1:]) if q > p)


def wave_prism(waves):
    """A prism over a cosine wave (ops#414). Its section in the plane z = 0: x from -5 to the wave
    x = 1.5 (1 - cos(2 pi y / 20)), interpolated by one cubic B-spline through points 1 mm apart
    (20 spans per wave), for y from 0 to the wave's length; extruded by 10"""
    length = 20 * waves
    points = [V(1.5 * (1 - math.cos(2 * math.pi * y / 20)), y, 0) for y in range(length + 1)]
    spline = Part.BSplineCurve()
    spline.interpolate(points)
    corners = [V(0, length, 0), V(-5, length, 0), V(-5, 0, 0), V(0, 0, 0)]
    edges = [spline.toShape()] + [Part.makeLine(a, b) for a, b in zip(corners, corners[1:])]
    return Part.Face(Part.Wire(edges)).extrude(V(0, 0, 10))


def ribbed_wave_prism(waves):
    """The wave prism with a rib along its flat side: the box x in [-9, -5], z in [3, 7] along the
    whole length. Its top x = -9 is 4 wide, so a round or chamfer of 2 on its two long edges is at
    the limit"""
    return wave_prism(waves).fuse(Part.makeBox(4, 20 * waves, 4, V(-9, 0, 3)))


def rim_edges(shape, z):
    return [
        e
        for e in shape.Edges
        if abs(e.BoundBox.ZMin - z) < 1e-9 and abs(e.BoundBox.ZMax - z) < 1e-9
    ]


def polar(radius, degrees, z=0.0):
    a = math.radians(degrees)
    return V(radius * math.cos(a), radius * math.sin(a), z)


def rim_ring(centre, rho, r, top):
    """The tool of a round r on the whole top rim of a solid vertical cylinder of radius rho about
    centre: the section (rim corner, quarter arc) revolved a full turn"""
    a = V(centre.x + rho, centre.y, top)
    b = V(centre.x + rho - r, centre.y, top)
    c = V(centre.x + rho, centre.y, top - r)
    q = V(centre.x + rho - r + r / math.sqrt(2), centre.y, top - r + r / math.sqrt(2))
    wire = Part.Wire([Part.makeLine(a, b), Part.Arc(b, q, c).toShape(), Part.makeLine(c, a)])
    return Part.Face(wire).revolve(V(centre.x, centre.y, 0), V(0, 0, 1), 360)


def tooth_on_a_round_root(height=6.0):
    """Oracle 18's FT2: a disc R 30, one tooth to R 34 over 84..96 degrees, its flanks arcs of
    radius 4 centred on the root circle (tangent to the tip), which meet the root at reflex
    corners. Returns the solid, and its pieces as (solid, centre, radius of its rim)"""
    centre = V(0, 0, 0)
    disc = Part.makeCylinder(30, height)
    flanks = [Part.makeCylinder(4, height, polar(30, a)) for a in (84, 96)]
    tip = Part.makeCylinder(34, height, centre, V(0, 0, 1), 12).rotated(centre, V(0, 0, 1), 84)
    tooth = disc.fuse(flanks + [tip]).removeSplitter()
    pieces = [(disc, centre, 30), (flanks[0], polar(30, 84), 4), (flanks[1], polar(30, 96), 4)]
    return tooth, pieces + [(tip, centre, 34)]


def toothed_wheel(teeth, pitch=11.25, height=3.0):
    """A disc R 30 with small teeth at the pitch (degrees): each tooth a tip arc R 31 over 2 degrees
    between two flanks of radius 1 centred on the root circle, which meet the root at reflex
    corners; with a rim round of 0.5 the flanks' tori are horn tori. Returns the solid and its top
    rim's edges"""
    centre = V(0, 0, 0)
    parts = []
    for k in range(teeth):
        a = k * pitch
        parts += [
            Part.makeCylinder(1.0, height, polar(30, a - 1.0)),
            Part.makeCylinder(1.0, height, polar(30, a + 1.0)),
            Part.makeCylinder(31, height, centre, V(0, 0, 1), 2.0).rotated(
                centre, V(0, 0, 1), a - 1.0
            ),
        ]
    wheel = Part.makeCylinder(30, height)
    if parts:
        wheel = wheel.fuse(parts).removeSplitter()
    return wheel, rim_edges(wheel, height)


def bump_on_an_edge(rho):
    """A 10 x 4 x 2 box with a half-disc bump of radius rho centred on its edge y = 4: the bump's
    rim meets the box's at two reflex corners. Returns the solid, the box and the bump"""
    box = Part.makeBox(10, 4, 2)
    bump = Part.makeCylinder(rho, 2, V(5, 4, 0))
    return box.fuse(bump).removeSplitter(), box, bump


def bump_rim_removed(rho, r):
    """What a round r of the whole top rim of bump_on_an_edge(rho) removes by Onshape's rule: at
    a plan point the round of each body that holds it removes h(depth behind that body's wall),
    h(d) = r - sqrt(r^2 - (r - d)^2) up to d = r, and the least of them is removed. That is the
    box's rim alone (closed form, mitres at its four corners), the bump's upper half ring
    (Pappus), and over the bump's lower half disc the difference min(h_box, h_bump) - h_box,
    integrated in polar coordinates about the bump's centre"""

    def h(d):
        return r - math.sqrt(max(r * r - (r - d) ** 2, 0.0)) if d < r else 0.0

    def over(f, a, b, panels=48):
        step = (b - a) / panels
        return sum(gauss_legendre(f, a + i * step, a + (i + 1) * step, 8) for i in range(panels))

    def ring(t):
        def f(x):
            behind_box = -x * math.sin(t)
            return (min(h(behind_box), h(rho - x)) - h(behind_box)) * x

        return over(f, 0, rho - r) + over(f, rho - r, rho)

    section = fillet_section(r)
    box_rim = section * (28 - 4 * 2 * fillet_centroid(r))
    upper_half = section * math.pi * (rho - fillet_centroid(r))
    return box_rim + upper_half + over(ring, math.pi, 2 * math.pi)


class FilletFallbackTest(unittest.TestCase):
    def assertExact(self, shape, volume):
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertFalse([face for face in shape.Faces if face.Area < 1e-7])
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * volume)

    def testFullRound(self):
        box = Part.makeBox(30, 4, 20)
        box.Tag = 1  # a tagged shape gets an element map
        edges = top_edges(box)
        result = box.makeFillet(2, edges)
        self.assertExact(result, 2400 - 2 * fillet_section(2) * 30)
        # The two rounds are one half cylinder, as Onshape's (ops#900)
        self.assertEqual(len(result.Faces), 6)
        # Names as a fillet's: the round face is generated by its edges
        rounds = [
            name
            for name, index in result.ElementMap.items()
            if index.startswith("Face")
            and result.getElement(index).Surface.TypeId == "Part::GeomCylinder"
        ]
        # one face, which answers to each round's name (testFullRoundAnswersToEachRoundsName)
        self.assertEqual(len(rounds), 2)
        self.assertEqual(len({result.ElementMap[name] for name in rounds}), 1)
        for name in rounds:
            self.assertIn("FLT", name)
            self.assertIn("GEN", name)

    def testFullRoundAnswersToEachRoundsName(self):
        # Onshape keeps a reference to either round on the merged face at the limit, and it goes
        # back to its own round below; one made on the merged face goes to the round of the edge
        # first in the body's edge order, here the front one (oracle941 and oracle900r8, ops#900
        # R1-R8). So the merged face carries the names both rounds have below the limit, the front
        # round's first, and nothing else changes name
        box = Part.makeBox(30, 4, 20)
        box.Tag = 1
        edges = top_edges(box)
        below = box.makeFillet(1.9, edges)
        at = box.makeFillet(2, edges)

        def rounds(shape):
            return {
                name: index
                for name, index in shape.ElementMap.items()
                if index.startswith("Face")
                and shape.getElement(index).Surface.TypeId == "Part::GeomCylinder"
            }

        before = rounds(below)
        self.assertEqual(len(set(before.values())), 2)
        front = next(n for n, i in before.items() if below.getElement(i).CenterOfMass.y < 2)
        merged = rounds(at)
        self.assertEqual(set(merged), set(before))
        self.assertEqual(len(set(merged.values())), 1)
        first = at.getElementMappedName(merged[front])
        self.assertEqual(first[0] if isinstance(first, tuple) else first, front)
        # The faces the merge leaves alone keep their names: the ends, the sides, the bottom
        planes = lambda s: {n for n, i in s.ElementMap.items() if i.startswith("Face")} - set(
            rounds(s)
        )
        self.assertEqual(planes(at) - planes(below), set())
        self.assertEqual(len(planes(at)), 5)

    # The rib 30 x 4 x 20 drawn three ways (oracle900r8, ops#900 R8 by order: V1-V5b), with the
    # long edge of the segment drawn first: front for the first two, back for the others
    RIBS = (
        ("front first", [(0, 0), (30, 0), (30, 4), (0, 4)], "front"),
        ("back first", [(0, 4), (30, 4), (30, 0), (0, 0)], "back"),
        ("left, back, right, front", [(0, 0), (0, 4), (30, 4), (30, 0)], "back"),
    )

    def fullRoundFirstName(self, drawn, order):
        """The first name of the merged face of the rib's full round at r 2, as the round it
        names at r 1.9: "front" or "back", and the name itself"""
        points = [V(x, y, 0) for x, y in drawn]
        prism = Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, 0, 20))
        prism.Tag = 1
        sides = {
            "front": edge_between(prism, (0, 0, 20), (30, 0, 20)),
            "back": edge_between(prism, (0, 4, 20), (30, 4, 20)),
        }
        edges = [sides[side] for side in order]
        below = prism.makeFillet(1.9, edges)
        at = prism.makeFillet(2, edges)
        merged = [
            f"Face{i}" for i, f in enumerate(at.Faces, 1) if f.Surface.TypeId == "Part::GeomCylinder"
        ]
        self.assertEqual(len(merged), 1)
        first = at.getElementMappedName(merged[0])
        first = first[0] if isinstance(first, tuple) else first
        y = below.getElement(below.ElementMap[first]).CenterOfMass.y
        return ("front" if y < 2 else "back"), first

    def testFullRoundIsNamedByTheEdgeDrawnFirst(self):
        # Onshape names the merged face after the round of the edge that comes first in the body's
        # edge order, the segment drawn first (oracle900r8, V1, V3, V5)
        for label, drawn, named in self.RIBS:
            with self.subTest(drawn=label):
                self.assertEqual(self.fullRoundFirstName(drawn, ("front", "back"))[0], named)

    def testFullRoundNameIgnoresTheSelectionOrder(self):
        # Selecting the edges the other way round gives the merged face the same name (oracle900r8,
        # V1/V2, V3/V4, V5/V5b): the selection order only turns the face in Onshape
        for label, drawn, named in self.RIBS:
            with self.subTest(drawn=label):
                forward = self.fullRoundFirstName(drawn, ("front", "back"))
                backward = self.fullRoundFirstName(drawn, ("back", "front"))
                self.assertEqual(backward, forward)
                self.assertEqual(backward[0], named)

    def testFullRoundOverTwoFilletsKeepsTheFirstFilletsName(self):
        # Two fillets, one long edge each, at r 2 (oracle900r8, V6, V7): the face of the first
        # fillet's round keeps its name, and the second's round never takes it. Onshape merges the
        # two rounds into one face named after the first fillet's; the fork keeps two faces on one
        # cylinder (ops#900, the merge across features is filed apart)
        rib = Part.Face(
            Part.makePolygon([V(0, 0, 0), V(30, 0, 0), V(30, 4, 0), V(0, 4, 0), V(0, 0, 0)])
        ).extrude(V(0, 0, 20))
        rib.Tag = 1
        ends = {"front": ((0, 0, 20), (30, 0, 20)), "back": ((0, 4, 20), (30, 4, 20))}

        def roundNames(shape):
            return {
                name
                for name, index in shape.ElementMap.items()
                if index.startswith("Face")
                and shape.getElement(index).Surface.TypeId == "Part::GeomCylinder"
            }

        for first, second in (("front", "back"), ("back", "front")):
            with self.subTest(first=first):
                one = rib.makeFillet(2, [edge_between(rib, *ends[first])])
                one.Tag = 2
                (own,) = roundNames(one)
                two = one.makeFillet(2, [edge_between(one, *ends[second])])
                self.assertIn(own, two.ElementMap)
                face = two.getElement(two.ElementMap[own])
                self.assertEqual(face.Surface.TypeId, "Part::GeomCylinder")
                y = face.CenterOfMass.y
                self.assertLess(y if first == "front" else 4 - y, 2)
                for name in roundNames(two) - {own}:
                    self.assertNotEqual(two.ElementMap[name], two.ElementMap[own])

    def testFilletAsHighAsThePlate(self):
        plate = Part.makeBox(30, 20, 4)
        result = plate.makeFillet(4, [edge_between(plate, (0, 0, 4), (30, 0, 4))])
        self.assertExact(result, 2400 - fillet_section(4) * 30)

    def testTubeFullRound(self):
        tube = Part.makeCylinder(10, 10).cut(Part.makeCylinder(6, 10))
        top = [
            edge
            for edge in tube.Edges
            if edge.Curve.TypeId == "Part::GeomCircle" and abs(edge.Vertexes[0].Point.z - 10) < 1e-7
        ]
        c = fillet_centroid(2)
        removed = 2 * math.pi * ((10 - c) + (6 + c)) * fillet_section(2)
        result = tube.makeFillet(2, top)
        self.assertExact(result, math.pi * 64 * 10 - removed)
        # The two rounds are one torus, as Onshape's (ops#900)
        self.assertEqual(
            sorted(f.Surface.TypeId for f in result.Faces).count("Part::GeomToroid"), 1
        )

    def fullRoundOfAPlate(self, rho, r=1.5, faces=1):
        """Cause C4 (ops#640), designed tests B3 and C3: a 30 x 20 plate 2 r thick, its vertical
        corners rounded 4 and the one at (30, 0) rounded rho, both rims rounded r. The wall
        vanishes, so OCCT fails and the exact construction builds the rounds. At the rho corner
        the round's torus has the major radius M = rho - r: a spindle (M < r) or a horn (M = r)"""
        radii = [4.0, rho, 4.0, 4.0]
        corners = [(0, 0), (30, 0), (30, 20), (0, 20)]
        plate = Part.makeBox(30, 20, 2 * r)
        for (x, y), radius in zip(corners, radii):
            plate = plate.makeFillet(radius, [edge_between(plate, (x, y, 0), (x, y, 2 * r))])
        volume = (600 - (1 - math.pi / 4) * sum(x * x for x in radii)) * 2 * r
        self.assertAlmostEqual(plate.Volume, volume, delta=1e-9 * volume)
        rims = [
            e
            for e in plate.Edges
            if abs(e.BoundBox.ZLength) < 1e-9 and abs(e.BoundBox.ZMin - r) > r / 2
        ]
        self.assertEqual(len(rims), 16)
        result = plate.makeFillet(r, rims)
        # Pappus per rim: straight runs and arcs, each arc at its centroid's radius
        straight = 100 - 2 * sum(radii)
        arcs = sum(math.pi / 2 * (x - fillet_centroid(r)) for x in radii)
        self.assertExact(result, volume - 2 * fillet_section(r) * (straight + arcs))
        # The rounds at the rho corner: every point at r from the circle of radius M about the
        # corner's axis, in the plate's middle plane (the kernel stores them as surfaces of
        # revolution, so the points are checked, not the type)
        centre, major = V(30 - rho, rho, r), rho - r
        rounds = 0
        for face in result.Faces:
            box = face.BoundBox
            if (
                face.Surface.TypeId in ("Part::GeomPlane", "Part::GeomCylinder")
                or box.XMin < 30 - rho - 1e-7
                or box.YMax > rho + 1e-7
            ):
                continue
            rounds += 1
            u0, u1, v0, v1 = face.ParameterRange
            for a in range(6):
                for b in range(6):
                    q = face.valueAt(u0 + (u1 - u0) * (a + 0.5) / 6, v0 + (v1 - v0) * (b + 0.5) / 6)
                    if not face.isInside(q, 1e-7, True):
                        continue
                    radial = math.hypot(q.x - centre.x, q.y - centre.y) - major
                    self.assertAlmostEqual(math.hypot(radial, q.z - centre.z), r, delta=1e-6)
        # The two rims' rounds at the corner are one face, as Onshape's (ops#900), but on a spindle:
        # its rounds are surfaces of revolution, not tori, and stay two (`faces`)
        self.assertEqual(rounds, faces)

    def testFullRoundWithASpindleTorus(self):
        self.fullRoundOfAPlate(2.4, faces=2)  # B3: M 0.9 < r 1.5

    def testFullRoundWithAHornTorus(self):
        self.fullRoundOfAPlate(3.0)  # C3: M = r = 1.5

    def testFullRoundWithARingTorus(self):
        self.fullRoundOfAPlate(4.0)  # N2, the control: M 2.5 > r

    def testFullRoundOfADiskWithSpindleTori(self):
        # Closed circles: a disk of radius 2.4, 3 thick, both rims rounded 1.5 (M 0.9 < r)
        rho, r = 2.4, 1.5
        disk = Part.makeCylinder(rho, 2 * r)
        rims = [e for e in disk.Edges if e.Curve.TypeId == "Part::GeomCircle"]
        self.assertEqual(len(rims), 2)
        result = disk.makeFillet(r, rims)
        removed = 2 * fillet_section(r) * 2 * math.pi * (rho - fillet_centroid(r))
        self.assertExact(result, math.pi * rho * rho * 2 * r - removed)

    def testFullRoundOfABlindHoleWithASpindleTorus(self):
        # A concave circle, its tool fused: a hole of radius 2.4, 3 deep, in a block, its top rim
        # (a ring torus about the hole's axis, M 3.9) and its floor edge (a spindle, M 0.9) both
        # rounded 1.5, so the hole's wall vanishes
        rho, r = 2.4, 1.5
        block = Part.makeBox(10, 10, 6).cut(Part.makeCylinder(rho, 2 * r, V(5, 5, 6 - 2 * r)))
        rims = [e for e in block.Edges if e.Curve.TypeId == "Part::GeomCircle"]
        self.assertEqual(len(rims), 2)
        result = block.makeFillet(r, rims)
        top = fillet_section(r) * 2 * math.pi * (rho + fillet_centroid(r))
        floor = fillet_section(r) * 2 * math.pi * (rho - fillet_centroid(r))
        self.assertExact(result, 600 - math.pi * rho * rho * 2 * r - top + floor)

    # Rounds that meet at a reflex corner with a circle (ops#640, FSLC #50; fillet-tight-arc 8).
    # Onshape's rule: the body is the union of each wall's own body rounded along its whole rim,
    # so each round runs on past the corner, the higher one is kept where both reach, and the
    # corner has no face of its own. OCCT's own result there is valid and wrong (a patch at a horn
    # or spindle torus, a misplaced mitre at a ring torus), so the construction is asked first.
    def assertNoPatch(self, result):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        kinds = {face.Surface.TypeId for face in result.Faces}
        self.assertFalse(kinds & {"Part::GeomBSplineSurface", "Part::GeomBezierSurface"})

    def roundedTooth(self, r):
        tooth, pieces = tooth_on_a_round_root()
        rims = rim_edges(tooth, 6.0)
        self.assertEqual(len(rims), 6)  # the root's circle and a flank's are split at a seam
        result = tooth.makeFillet(r, rims)
        self.assertNoPatch(result)
        # (OCCT's volume of a body with such large trimmed tori is good to about 1e-3; its areas
        # to 1e-6)
        return tooth, result, pieces

    def testReflexCornersOfAToothWithHornTori(self):
        # r 2 on flanks of radius 4 (M = r): OCCT puts a B-spline patch at each root corner and
        # removes 0.281 less than Onshape (FT2)
        tooth, result, pieces = self.roundedTooth(2.0)
        self.assertAlmostEqual(result.Volume - tooth.Volume, -164.87904283, delta=2e-3)
        self.assertAlmostEqual(result.Area - tooth.Area, -168.40358530, delta=5e-5)

    def testReflexCornersOfAToothWithRingTori(self):
        # r 1 (M 3): Onshape's FT2 values
        tooth, result, pieces = self.roundedTooth(1.0)
        self.assertAlmostEqual(result.Volume - tooth.Volume, -41.46289585, delta=2e-3)
        self.assertAlmostEqual(result.Area - tooth.Area, -83.83556069, delta=1e-5)
        # Each flank's round, a torus about the flank's axis: 9.89499328 in Onshape (OCCT's own
        # mitre makes one of them 9.897019)
        for angle in (84, 96):
            centre = polar(30, angle)
            area = sum(
                face.Area
                for face in result.Faces
                if face.Surface.TypeId == "Part::GeomToroid"
                and face.Surface.Center.distanceToPoint(V(centre.x, centre.y, 5.0)) < 1e-6
            )
            self.assertAlmostEqual(area, 9.89499328, delta=1e-5)

    def testReflexCornersOfAToothNearTheHornTorus(self):
        # r 1.9 (M 2.1, still a ring torus): OCCT's result has only tori and is 0.22 off the
        # rule, which is built here from the pieces, each rounded along its own whole rim
        tooth, result, pieces = self.roundedTooth(1.9)
        rounded = [solid.cut(rim_ring(centre, rho, 1.9, 6.0)) for solid, centre, rho in pieces]
        rule = rounded[0].fuse(rounded[1:]).removeSplitter()
        self.assertAlmostEqual(result.Volume, rule.Volume, delta=2e-3)
        self.assertAlmostEqual(result.Area, rule.Area, delta=1e-5)

    def testReflexCornersOfABump(self):
        # A half-disc bump on a straight edge. The round half its radius (a horn torus, M = r):
        # OCCT fails. A quarter of it (a ring torus): OCCT's own result is the rule too
        for rho, r in ((0.4, 0.2), (1.0, 0.5), (0.4, 0.1)):
            with self.subTest(rho=rho, r=r):
                base, box, bump = bump_on_an_edge(rho)
                rims = rim_edges(base, 2.0)
                self.assertEqual(len(rims), 6)
                result = base.makeFillet(r, rims)
                self.assertNoPatch(result)
                removed = bump_rim_removed(rho, r)
                # (the integral above is good to about 1e-6 of it)
                self.assertAlmostEqual(base.Volume - result.Volume, removed, delta=1e-5 * removed)

    def testReflexCornersOfAWheelsTeeth(self):
        # The same tooth at two places of a wheel, each with two reflex corners of a horn torus.
        # OCCT stores a horn's round as a torus or as a surface of revolution by the last digit of
        # its major radius as it comes out at the tooth's place (0 and 11.25 degrees differ), and
        # its Booleans are wrong on the latter: the second tooth made the construction refuse.
        # Each tooth removes the same: 0.07166 by the rule (the height field, integrated), on top
        # of the plain rim's ring (Pappus)
        r = 0.5
        ring = fillet_section(r) * 2 * math.pi * (30 - fillet_centroid(r))
        removed = []
        # One face per arc of the rim: the root's arc that the second tooth leaves in two pieces
        # on one wall gets one round, as in Onshape (19 faces while each piece had its own)
        for teeth, faces in ((1, 10), (2, 18)):
            wheel, rims = toothed_wheel(teeth)
            result = wheel.makeFillet(r, rims)
            self.assertNoPatch(result)
            self.assertEqual(len(result.Faces), faces)
            removed.append(wheel.Volume - result.Volume)
        self.assertAlmostEqual(removed[0] - ring, 0.07166, delta=3e-4)
        self.assertAlmostEqual(removed[1] - removed[0], removed[0] - ring, delta=1e-4)

    def testReflexCornersOfAWholeWheel(self):
        # All 32 teeth, 64 reflex corners: whole rim loops on a plane face are built directly, each
        # round a torus and each mitre the crossing of its two walls' offsets, without a Boolean
        # (ops#640, notes/boolean-free-mitre.md). The rule by the height field: the plain rim's
        # ring and 0.07166 (+-1.5e-4) for each tooth; one round for each of the rim's 128 arcs
        r = 0.5
        ring = fillet_section(r) * 2 * math.pi * (30 - fillet_centroid(r))
        wheel, rims = toothed_wheel(32)
        result = wheel.makeFillet(r, rims)
        self.assertNoPatch(result)
        self.assertEqual(len(result.Faces), len(wheel.Faces) + 128)
        self.assertAlmostEqual(wheel.Volume - result.Volume, ring + 32 * 0.07166, delta=32 * 1.5e-4)

    def testReflexCornersBesideALoopOutOfTheDirectScope(self):
        # The wheel's rim with a countersunk hole's rim (a cone's, which the direct builder does
        # not take) in one fillet: the wheel's loop is built directly and the hole's rim is
        # rounded on the result, so the two remove what each removes alone, and one loop out of
        # scope does not send 64 corners to the construction by Booleans (FSLC #50, ops#640)
        r = 0.5
        wheel, rims = toothed_wheel(32)
        wheel = wheel.cut(Part.makeCone(2, 4, 3, V(0, 0, 0))).Solids[0]
        top = rim_edges(wheel, 3.0)
        hole = [
            e
            for e in top
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - 4) < 1e-9
            and e.Curve.Center.distanceToPoint(V(0, 0, 3)) < 1e-9
        ]
        self.assertEqual(len(hole), 1)
        outer = [e for e in top if not e.isSame(hole[0])]
        alone = [wheel.Volume - wheel.makeFillet(r, edges).Volume for edges in (hole, outer)]
        result = wheel.makeFillet(r, top)
        self.assertNoPatch(result)
        self.assertEqual(len(result.Faces), len(wheel.Faces) + 128 + 1)
        self.assertAlmostEqual(wheel.Volume - result.Volume, sum(alone), delta=1e-6)

    def assertFailsAtAReflexCorner(self, shape, r, reason):
        """The fillet fails, and its error names the reflex corner and why it was not built: OCCT's
        own result there is not Onshape's, and is never returned"""
        with self.assertRaises(Exception) as raised:
            shape.makeFillet(r, rim_edges(shape, 2.0))
        message = str(raised.exception)
        self.assertIn("reflex corner with a circle", message)
        self.assertIn(reason, message)

    def testReflexCornerWithASpindleTorusFails(self):
        # The round three quarters of the bump's radius (a spindle torus, M < r): the mitre runs
        # on to the corner's mirror image, which is not built yet. OCCT's result (valid, two
        # B-spline patches, 0.002 short of the rule's 0.54125010) is not returned
        base, box, bump = bump_on_an_edge(0.4)
        self.assertAlmostEqual(bump_rim_removed(0.4, 0.3), 0.54125010, delta=1e-6)
        self.assertFailsAtAReflexCorner(base, 0.3, "do not close within their run on")

    def testReflexCornersOfARidgeStripFail(self):
        # A row of bumps on a straight edge with valleys between them, each bump meeting its
        # valleys at right angles: the end bumps' reflex corners are built, the convex corners of
        # a bump with a valley are not yet (and OCCT fails there too)
        rho = valley = 0.4
        pitch = 2 * math.hypot(rho, valley)
        strip = Part.makeBox(4 * pitch, 4, 2).fuse(
            [Part.makeCylinder(rho, 2, V(pitch * (i + 1), 4, 0)) for i in range(3)]
        )
        strip = strip.removeSplitter().cut(
            [Part.makeCylinder(valley, 2, V(pitch * (i + 1.5), 4, 0)) for i in range(2)]
        )
        with self.assertRaises(Exception):
            strip.removeSplitter().makeFillet(0.2, rim_edges(strip.removeSplitter(), 2.0))

    def testReflexCornerOfStraightEdges(self):
        # An L plate's inner corner: OCCT's own mitre, left alone (closed form)
        outline = [V(0, 0, 0), V(20, 0, 0), V(20, 8, 0), V(8, 8, 0), V(8, 20, 0), V(0, 20, 0)]
        plate = Part.Face(Part.makePolygon(outline + outline[:1])).extrude(V(0, 0, 5))
        r = 0.5
        result = plate.makeFillet(r, rim_edges(plate, 5.0))
        mitres = (-5 + 1) * 2 * fillet_centroid(r)  # five convex corners, one reflex
        self.assertExact(result, plate.Volume - fillet_section(r) * (80 + mitres))

    def testStepOgee(self):
        step = Part.makeBox(30, 20, 10).fuse(Part.makeBox(30, 10, 4, V(0, 10, 10))).removeSplitter()
        edges = [
            edge_between(step, (0, 10, 10), (30, 10, 10)),
            edge_between(step, (0, 10, 14), (30, 10, 14)),
        ]
        self.assertExact(step.makeFillet(2, edges), 7200)

    def testBaseWithALongSplineFace(self):
        # The construction's checks compare volumes: the base's, and the volume each Boolean
        # removes against its closed form. OCCT's default integration under-samples a face with
        # many curved B-spline spans (the wave's side, and the top and bottom it bounds), so it
        # refused every one of these: the base's volume came out negative at 30 and 50 waves, and
        # the cut "removed" 343.200 instead of 343.363 at 10. Part's mass-properties helper
        # integrates those faces adaptively (ops#414). Shape.Volume still reads OCCT's default, so
        # the volume is checked on the rib's side of x = -5, where no face carries the spline
        for waves in (10, 30, 50):
            length = 20 * waves
            base = ribbed_wave_prism(waves)
            edges = [
                edge_between(base, (-9, 0, 3), (-9, length, 3)),
                edge_between(base, (-9, 0, 7), (-9, length, 7)),
            ]
            rib_side = Part.makeBox(5, length + 2, 12, V(-10, -1, -1))
            # The rib's section, 4 x 4, less what the rounds or the chamfers remove
            for kind, section in (("fillet", 16 - 2 * fillet_section(2)), ("chamfer", 16 - 4)):
                with self.subTest(waves=waves, kind=kind):
                    if kind == "fillet":
                        result = base.makeFillet(2, edges)
                    else:
                        result = base.makeChamfer(2, edges)
                    self.assertTrue(result.isValid())
                    self.assertEqual(len(result.Solids), 1)
                    # the rib's top is gone, one full round (ops#900) or two chamfers in its place
                    added = 0 if kind == "fillet" else 1
                    self.assertEqual(len(result.Faces), len(base.Faces) + added)
                    self.assertFalse(
                        [face for face in result.Faces if abs(face.CenterOfMass.x + 9) < 1e-7]
                    )
                    rib = result.common(rib_side)
                    self.assertAlmostEqual(rib.Volume, section * length, delta=1e-6 * length)

    def testCutAcrossLongSplineFaces(self):
        # A short rib standing on the flat side, y in [3, 7], full height, refined into the prism's
        # top and bottom, which the wave bounds. Each Boolean trims those faces, so the volume it
        # removes, a difference of whole volumes, carries their integration error. The helper's
        # adaptive method with one integration per knot span is fine enough for the 1e-6 check;
        # without the spans it was off by 3e-6 (500 spans) and 3e-4 (1000), and every case was
        # refused, "the cut removed 17.16820164 instead of 17.16814693" (ops#414)
        for waves in (25, 50):
            length = 20 * waves
            base = wave_prism(waves).fuse(Part.makeBox(4, 4, 10, V(-9, 3, 0))).removeSplitter()
            edges = [
                edge_between(base, (-9, 3, 0), (-9, 3, 10)),
                edge_between(base, (-9, 7, 0), (-9, 7, 10)),
            ]
            rib_side = Part.makeBox(5, length + 2, 12, V(-10, -1, -1))
            for kind, section in (("fillet", 16 - 2 * fillet_section(2)), ("chamfer", 16 - 4)):
                with self.subTest(waves=waves, kind=kind):
                    if kind == "fillet":
                        result = base.makeFillet(2, edges)
                    else:
                        result = base.makeChamfer(2, edges)
                    self.assertTrue(result.isValid())
                    self.assertEqual(len(result.Solids), 1)
                    # one full round (ops#900) or two chamfers
                    added = 0 if kind == "fillet" else 1
                    self.assertEqual(len(result.Faces), len(base.Faces) + added)
                    self.assertFalse(
                        [face for face in result.Faces if abs(face.CenterOfMass.x + 9) < 1e-7]
                    )
                    rib = result.common(rib_side)
                    self.assertAlmostEqual(rib.Volume, section * 10, delta=1e-9 * section * 10)

    def testRoundAlongALongSplineIsQuick(self):
        # A round of 1 on the wave's top edge, which OCCT builds; FilletFallback then reads the area
        # of each new face. In round 2 of ops#414 the side face, trimmed by the round, was converted
        # to NURBS and integrated adaptively along its B-spline boundaries: 9.5 s at 500 spans, 18 s
        # at 1000, for an OCCT fillet of 0.14 s and 0.24 s. Its boundary integral takes milliseconds
        for waves in (25, 50):
            with self.subTest(waves=waves):
                prism = wave_prism(waves)
                top = [
                    edge
                    for edge in prism.Edges
                    if edge.Curve.TypeId == "Part::GeomBSplineCurve"
                    and abs(edge.Vertexes[0].Point.z - 10) < 1e-9
                ]
                self.assertEqual(len(top), 1)
                start = time.perf_counter()
                result = prism.makeFillet(1, top)
                elapsed = time.perf_counter() - start
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Faces), len(prism.Faces) + 1)
                self.assertLess(elapsed, 2.0)

    def testChamfers(self):
        box = Part.makeBox(30, 4, 20)
        edges = top_edges(box)
        self.assertExact(box.makeChamfer(2, edges), 2400 - 4 * 30)
        self.assertExact(box.makeChamfer(4, edges[:1]), 2400 - 8 * 30)

    def testCorners(self):
        # Corners where selected edges meet, with equal sizes: miters, sphere patches named after
        # their vertex, and a box corner's chamfer triangle
        cube = Part.makeBox(4, 4, 4)
        cube.Tag = 1
        ball = cube.makeFillet(2, cube.Edges)
        self.assertExact(ball, 32 * math.pi / 3)
        spheres = [
            name
            for name, index in ball.ElementMap.items()
            if index.startswith("Face")
            and ball.getElement(index).Surface.TypeId == "Part::GeomSphere"
        ]
        self.assertEqual(len(spheres), 8)
        for name in spheres:
            self.assertIn("Vertex", name)
            self.assertIn("FLT", name)
        plate = Part.makeBox(30, 20, 4)
        top = [e for e in plate.Edges if all(abs(v.Point.z - 4) < 1e-7 for v in e.Vertexes)]
        miter = 5.0 / 3 - math.pi / 2
        self.assertExact(
            plate.makeFillet(4, top), 2400 - (100 * fillet_section(4) - 4 * 64 * miter)
        )
        self.assertExact(
            plate.makeChamfer(2, plate.Edges), 2400 - (8 * 5 * 8 / 6 + 4 * (26 + 16) * 2)
        )

    def testUnequalCorners(self):
        # The plate's end x = 30 leans in by 10 degrees: its top edge meets the long top edges at
        # 100 degrees against their 90. The top edges at r = t: the rounds meet there in an
        # ellipse on the plane bisecting their axes, not on the faces' bisector plane: the union
        # of the two rounds, each generated by its edge
        lean = 4 * math.tan(math.radians(10))
        profile = [V(0, 0, 0), V(30, 0, 0), V(30 - lean, 0, 4), V(0, 0, 4)]
        leaning = Part.Face(Part.makePolygon(profile + profile[:1])).extrude(V(0, 20, 0))
        leaning.Tag = 1
        top = [e for e in leaning.Edges if all(abs(v.Point.z - 4) < 1e-7 for v in e.Vertexes)]
        self.assertEqual(len(top), 4)
        alpha = [math.pi / 2, math.radians(100), math.pi / 2, math.pi / 2]
        removed = plate_top_removed(30 - lean, 20, alpha, 4, 4)
        result = leaning.makeFillet(4, top)
        self.assertExact(result, 2 * 20 * (60 - lean) - removed)
        rounds = [
            name
            for name, index in result.ElementMap.items()
            if index.startswith("Face")
            and result.getElement(index).Surface.TypeId == "Part::GeomCylinder"
        ]
        self.assertEqual(len(rounds), 4)
        for name in rounds:
            self.assertIn("FLT", name)
            self.assertIn("GEN", name)

    def testRefusalsKeepOcctsError(self):
        # A corner of two concave edges with unequal dihedral angles (the boss's wall x = 25
        # leans in by 10 degrees), variable radius. (Rounds just over the limit build since S3:
        # OverflowTest.testRoundsJustPastTheLimit)
        boss = Part.makeBox(10, 10, 2, V(15, 15, 4)).cut(
            half_space((25, 15, 4), (math.cos(math.radians(10)), 0, math.sin(math.radians(10))))
        )
        drafted = Part.makeBox(40, 40, 4).fuse(boss).removeSplitter()
        base = [
            e
            for e in drafted.Edges
            if all(
                abs(v.Point.z - 4) < 1e-7 and 14 < v.Point.x < 26 and 14 < v.Point.y < 26
                for v in e.Vertexes
            )
        ]
        self.assertEqual(len(base), 4)
        with self.assertRaises(Part.OCCError):
            drafted.makeFillet(2, base)
        box = Part.makeBox(30, 4, 20)
        edges = top_edges(box)
        with self.assertRaises(Part.OCCError):
            box.makeFillet(1, 2, edges)

    def testWholeOutlineOfAFusedStadium(self):
        # ops#298: OCCT "succeeds" on the whole top outline at r = 2 and d = 2 (half the width),
        # keeping the top face with area 0, also at r = 2 - 1e-8. makeFillet and makeChamfer
        # build the full round and the ridge exactly instead (the full round in 9 faces, its rounds
        # one face per run, ops#900; the ridge in 10: the half circle at x = 20 is in two)
        plate, outline = fused_stadium()
        plate.Tag = 1
        self.assertEqual(len(outline), 5)
        for r in (2, 2 - 1e-8):
            result = plate.makeFillet(r, outline)
            self.assertExact(result, fused_stadium_rounded(r))
            self.assertEqual(len(result.Faces), 9)
            self.assertGreater(narrowest(result, plate), 0.5)
        result = plate.makeChamfer(2, outline)
        self.assertExact(result, 20 * 4 * 3 + math.pi * 12 - 80 - 2 * math.pi * (2 - 2 / 3) * 2)
        self.assertEqual(len(result.Faces), 10)
        # At r = 2 - 1e-7 OCCT's top is a sliver 2e-7 wide, twice its tolerance: a face OCCT
        # built correctly, kept
        result = plate.makeFillet(2 - 1e-7, outline)
        self.assertExact(result, fused_stadium_rounded(2 - 1e-7))
        self.assertEqual(len(result.Faces), 11)
        self.assertAlmostEqual(narrowest(result, plate), 2e-7, delta=1e-9)

    def testSliversNarrowerThanTheirTolerance(self):
        # Just below the full round of the 4 mm top, OCCT leaves the top 2 (2 - r) wide. Under
        # its tolerance (1e-7) the exact construction builds the full round; from 2e-7 on the
        # sliver is a face OCCT built correctly
        box = Part.makeBox(30, 4, 20)
        box.Tag = 1
        edges = top_edges(box)
        for r in (2 - 1e-9, 2 - 1e-8):
            result = box.makeFillet(r, edges)
            self.assertExact(result, 2400 - 2 * fillet_section(r) * 30)
            self.assertEqual(len(result.Faces), 6)
        for r in (2 - 1e-7, 2 - 1e-5):
            result = box.makeFillet(r, edges)
            self.assertExact(result, 2400 - 2 * fillet_section(r) * 30)
            self.assertEqual(len(result.Faces), 8)
            self.assertAlmostEqual(narrowest(result, box), 2 * (2 - r), delta=1e-9)


def rib_against_wall():
    """A rib 30 x 4 x 20 against a wall as high as the rib, and its free top edge"""
    rib = Part.makeBox(30, 4, 20).fuse(Part.makeBox(5, 24, 20, V(-5, -10, 0))).removeSplitter()
    return rib, [edge_between(rib, (0, 0, 20), (30, 0, 20))]


def stadium_plate():
    """A plate 4 thick whose outline is two half discs of radius 5 and two straight sides 20
    long, and the edges of both outlines"""
    arcs = [
        Part.makeCircle(5, V(20, 0, 0), V(0, 0, 1), -90, 90),
        Part.makeCircle(5, V(0, 0, 0), V(0, 0, 1), 90, 270),
    ]
    lines = [Part.makeLine(V(20, 5, 0), V(0, 5, 0)), Part.makeLine(V(0, -5, 0), V(20, -5, 0))]
    plate = Part.Face(Part.Wire(Part.__sortEdges__(arcs + lines))).extrude(V(0, 0, 4))
    loops = [e for e in plate.Edges if e.BoundBox.ZLength < 1e-9]
    return plate, loops


def fused_stadium():
    """The stadium plate of ops#298: a box 20 x 4 x 3 fused with two cylinders of radius 2, and
    its whole top outline. The half circle at x = 20 is split at its cylinder's seam (22, 2), a
    vertex of two edges on two faces: five edges"""
    plate = (
        Part.makeBox(20, 4, 3)
        .fuse([Part.makeCylinder(2, 3, V(0, 2, 0)), Part.makeCylinder(2, 3, V(20, 2, 0))])
        .removeSplitter()
    )
    return plate, [e for e in plate.Edges if all(abs(v.Point.z - 3) < 1e-7 for v in e.Vertexes)]


def fused_stadium_rounded(r):
    """The fused stadium's volume after rounds of r on its whole top outline (Pappus for the
    half circles)"""
    return 20 * 4 * 3 + math.pi * 4 * 3 - 2 * fillet_section(r) * 20 - (
        2 * math.pi * (2 - fillet_centroid(r)) * fillet_section(r)
    )


def narrowest(shape, base):
    """The smallest width of the shape's faces that aren't faces of the base: that of the
    rectangle with the face's area and perimeter (a strip's width, a square's side)"""
    widths = []
    for face in shape.Faces:
        if any(face.isSame(old) for old in base.Faces):
            continue
        area = abs(face.Area)
        quarter = sum(e.Length for e in face.Edges) / 4
        widths.append(area / (quarter + math.sqrt(max(0.0, quarter * quarter - area))))
    return min(widths)


def disk():
    """A disk of radius 10, 2 thick, and its two rims"""
    cylinder = Part.makeCylinder(10, 2)
    return cylinder, [e for e in cylinder.Edges if e.Curve.TypeId == "Part::GeomCircle"]


def notched_block(k=1, size=(24, 16, 10)):
    """A block 24 x 16 x 10 with a notch 8 x 6 x 6 in its front top, and four edges: the front
    bottom edge and the notch floor's front edge, 4 apart on the front face, the right bottom
    edge and the notch floor's left edge. With k, the notch is k times as big and 4 k above the
    bottom, in the front left corner of a block of the given size."""
    length, width, height = size
    block = Part.makeBox(length, width, height).cut(
        Part.makeBox(8 * k, 6 * k, height, V(8 * k, 0, 4 * k))
    )
    ends = [
        ((0, 0, 0), (length, 0, 0)),
        ((8 * k, 0, 4 * k), (16 * k, 0, 4 * k)),
        ((length, 0, 0), (length, width, 0)),
        ((8 * k, 0, 4 * k), (8 * k, 6 * k, 4 * k)),
    ]
    return block, [edge_between(block, p, q) for p, q in ends]


def with_back_face_reversed(shape):
    """The shape, made invalid away from the notch: its back face reversed"""
    back = max(shape.Faces, key=lambda face: face.BoundBox.YMin)
    return Part.Solid(Part.Shell([f.reversed() if f.isSame(back) else f for f in shape.Faces]))


def pyramid():
    """A pyramid on a 20 x 20 square, 10 high, and the four edges at its apex"""
    apex = V(10, 10, 10)
    corners = [V(0, 0, 0), V(20, 0, 0), V(20, 20, 0), V(0, 20, 0)]
    faces = [Part.Face(Part.makePolygon(corners + corners[:1]))]
    faces += [
        Part.Face(Part.makePolygon([p, q, apex, p]))
        for p, q in zip(corners, corners[1:] + corners[:1])
    ]
    solid = Part.Solid(Part.Shell(faces))
    return solid, [e for e in solid.Edges if any(v.Point.isEqual(apex, 1e-9) for v in e.Vertexes)]


def pyramid_edge_rounds(r):
    """The volume four rounds of radius r would remove along the full length of the pyramid's
    apex edges (10 sqrt 3 long, where the faces meet at 120 degrees), counting their overlap at
    the apex four times: more than the fillet removes"""
    section = r * r * (1 / math.sqrt(3) - math.pi / 6)
    return 4 * section * 10 * math.sqrt(3)


def cube_with_fin():
    """A 10 mm cube with a fin (ops#12): a square face hanging inward at 45 degrees from the
    front bottom edge, so that three faces meet at the edge. Invalid; a dress-up passes the fin
    on, and ShapeFix moves it into an open shell beside the solid"""
    cube = Part.makeBox(10, 10, 10)
    edge = edge_between(cube, (0, 0, 0), (10, 0, 0))
    p0, p1, q0, q1 = V(0, 0, 0), V(10, 0, 0), V(0, 5, 5), V(10, 5, 5)
    fin = Part.Face(
        Part.Wire([edge, Part.makeLine(p1, q1), Part.makeLine(q1, q0), Part.makeLine(q0, p0)])
    )
    bottom = next(face for face in cube.Faces if face.CenterOfMass.z < 1e-6)
    # The same face on the same edges; a new face, so that the replacement keeps it
    new_bottom = Part.Face(bottom.Surface, bottom.OuterWire)
    if bottom.Orientation == "Reversed":
        new_bottom = new_bottom.reversed()
    return cube.replaceShape([(bottom, Part.Compound([new_bottom, fin]))])


class InvalidDressUpTest(unittest.TestCase):
    """OCCT (8.0.1) sometimes returns an invalid fillet or chamfer without an error (ops#297).

    makeFillet and makeChamfer build such a result by the exact construction where they can;
    otherwise they return OCCT's result as it is, and Part::Fillet and Part::Chamfer check it: they
    repair it if the repair keeps its solids and its faces, or fail.
    """

    def setUp(self):
        self.doc = FreeCAD.newDocument("InvalidDressUpTest")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def dressUp(self, kind, shape, edges, sizes):
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        feature = self.doc.addObject("Part::" + kind, kind)
        feature.Base = base
        indices = [
            next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(edge)) for edge in edges
        ]
        feature.Edges = [(i, s[0], s[1]) for i, s in zip(indices, sizes)]
        self.doc.recompute()
        return feature

    def assertExact(self, shape, volume):
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * volume)

    def assertFails(self, feature):
        self.assertFalse(feature.isValid())
        self.assertEqual(feature.getStatusString(), "Resulting shape is invalid")

    def testRibAgainstWallAtTheLimit(self):
        # A round as wide as the rib's top, ending against the wall: OCCT's result is invalid
        # (unorientable faces), the exact construction builds it
        rib, edges = rib_against_wall()
        expected = 4800 - fillet_section(4) * 30
        self.assertExact(rib.makeFillet(4, edges), expected)
        feature = self.dressUp("Fillet", rib, edges, [(4, 4)])
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertExact(feature.Shape, expected)

    @staticmethod
    def dressUpShape(kind, shape, size, edges):
        if kind == "Fillet":
            return shape.makeFillet(size, edges)
        return shape.makeChamfer(size, edges)

    def assertShapeRaises(self, kind, shape, size, edges):
        """The Python API never returns OCCT's invalid result (decision 418, ops#640): it raises,
        with why the exact construction refused"""
        with self.assertRaises(Part.OCCError) as raised:
            self.dressUpShape(kind, shape, size, edges)
        self.assertIn("is not a valid shape (exact construction refused: ", str(raised.exception))

    def testOverlongFullRoundsFail(self):
        # Just over a full round, OCCT builds two invalid solids with more volume than the base,
        # which no fillet can have. (Debt, ops#640: Onshape builds them, K2E. The chamfers build
        # since S3: OverflowTest.testOverlongFullChamfers)
        for kind in ("Fillet",):
            for model, size in ((stadium_plate, 2.0002), (disk, 1.00001)):
                shape, edges = model()
                self.assertShapeRaises(kind, shape, size, edges)
                feature = self.dressUp(kind, shape, edges, [(size, size)] * len(edges))
                self.assertFails(feature)

    def testOverlappingRoundsFail(self):
        # Rounds or chamfers of 2.65 on two edges 4 apart overlap on the face between them: no
        # dress-up exists. OCCT's result has a self-intersecting wire; its repair adds two faces
        # (and 16.75 mm2 for the fillet)
        for kind in ("Fillet", "Chamfer"):
            block, edges = notched_block()
            self.assertShapeRaises(kind, block, 2.65, edges)
            self.assertFails(self.dressUp(kind, block, edges, [(2.65, 2.65)] * 4))

    def testOverlappingRoundsOnALargePartFail(self):
        # The notch at a tenth of the size in a block 1000 x 1000 x 1: the repair's added area
        # (0.17 mm2) is far below a millionth of the block's (2 m2)
        for kind in ("Fillet", "Chamfer"):
            block, edges = notched_block(0.1, (1000, 1000, 1))
            self.assertShapeRaises(kind, block, 0.265, edges)
            self.assertFails(self.dressUp(kind, block, edges, [(0.265, 0.265)] * 4))

    def testOverlappingRoundsOnAnInvalidBaseFail(self):
        # The base made invalid away from the notch (its back face reversed): the repair may
        # remove what the base passes on, but not add the two faces
        for kind in ("Fillet", "Chamfer"):
            block, _ = notched_block()
            base = with_back_face_reversed(block)
            self.assertFalse(base.isValid())
            _, edges = notched_block()
            edges = [
                edge_between(base, e.Vertexes[0].Point, e.Vertexes[-1].Point) for e in edges
            ]
            self.assertFails(self.dressUp(kind, base, edges, [(2.65, 2.65)] * 4))

    def testRepairKeepingTheSurface(self):
        # Four rounds or chamfers meeting at the pyramid's apex: OCCT's faces are misoriented
        # (negative volume); the repair reorients them and keeps every face and its area. Rounds
        # or chamfers along the full length of the four edges (10 sqrt 3, faces at 120 degrees)
        # remove a little more: their overlap at the apex counts four times
        chamfers = 4 * math.sqrt(3) / 4 * 10 * math.sqrt(3)  # section d * d * sin(120 deg) / 2
        bounds = {
            "Fillet": (0.98 * pyramid_edge_rounds(1), pyramid_edge_rounds(1)),
            "Chamfer": (0.9 * chamfers, chamfers),
        }
        for kind in ("Fillet", "Chamfer"):
            solid, edges = pyramid()
            self.assertShapeRaises(kind, solid, 1, edges)
            feature = self.dressUp(kind, solid, edges, [(1, 1)] * 4)
            self.assertTrue(feature.isValid(), feature.getStatusString())
            shape = feature.Shape
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
            # OCCT's faces, each kept: the pyramid's 5, a face per edge, and the apex's. A wrong
            # repair adds faces (the notch: two)
            self.assertEqual(len(shape.Faces), 10)
            removed = 4000 / 3 - shape.Volume
            self.assertGreater(removed, bounds[kind][0])
            self.assertLess(removed, bounds[kind][1])

    def testRepairDropsTheFinOfAnInvalidBase(self):
        # The fin cube's fillet or chamfer: OCCT's result keeps the fin and is invalid, and its
        # repair is the dressed-up cube plus the fin in an open shell, a valid compound. On the
        # front top edge its volume counted the fin (974.3 for 997.9); the result is the solid
        base = cube_with_fin()
        self.assertFalse(base.isValid())
        removed = {"Fillet": fillet_section(1) * 10, "Chamfer": 0.5 * 10}
        for kind in ("Fillet", "Chamfer"):
            for ends in (((0, 0, 10), (10, 0, 10)), ((0, 10, 10), (10, 10, 10))):
                feature = self.dressUp(kind, base, [edge_between(base, *ends)], [(1, 1)])
                self.assertTrue(feature.isValid(), feature.getStatusString())
                shape = feature.Shape
                self.assertEqual(shape.ShapeType, "Solid")
                self.assertEqual(len(shape.Faces), 7)
                self.assertExact(shape, 1000 - removed[kind])

    def testRepairDropsTheFinOfAnInvalidBaseAtTheLimit(self):
        # At the limit (a fillet of 10, a chamfer within 1e-6 of 10) OCCT's result keeps the fin
        # as a second, open shell of its solid, which BRepCheck accepts, and a later cut through
        # the fin gave 500.0001 for 496 (ops#303). The feature repairs it as an invalid result:
        # the solid without the fin, and a cut through the fin as on the plain cube
        base = cube_with_fin()
        cube = Part.makeBox(10, 10, 10)
        d = 10 - 1e-6
        ends = (
            ((0, 0, 10), (10, 0, 10)),
            ((0, 10, 10), (10, 10, 10)),
            ((0, 10, 0), (10, 10, 0)),
        )
        cases = (
            ("Fillet", 10, fillet_section(10) * 10, 5),
            ("Chamfer", d, d * d / 2 * 10, 7),
        )
        through_fin = Part.makeBox(2, 2, 2, V(2, 1, 1))
        for kind, size, removed, faces in cases:
            for end in ends:
                feature = self.dressUp(kind, base, [edge_between(base, *end)], [(size, size)])
                self.assertTrue(feature.isValid(), feature.getStatusString())
                shape = feature.Shape
                self.assertEqual(shape.ShapeType, "Solid")
                self.assertEqual(len(shape.Shells), 1)
                self.assertEqual(len(shape.Faces), faces)
                self.assertExact(shape, 1000 - removed)
                tool = self.doc.addObject("Part::Feature", "Tool")
                tool.Shape = through_fin
                cut = self.doc.addObject("Part::Cut", "Cut")
                cut.Base, cut.Tool = feature, tool
                self.doc.recompute()
                self.assertTrue(cut.isValid(), cut.getStatusString())
                plain = self.dressUpShape(kind, cube, size, [edge_between(cube, *end)])
                self.assertExact(cut.Shape, plain.cut(through_fin).Volume)
        # The issue's case, the chamfer on the back bottom edge in the fin's plane: the box's half
        # z >= y - 1e-6 remains
        self.assertAlmostEqual(cut.Shape.Volume, 1000 - d * d / 2 * 10 - 4, delta=1e-4)

    def testRepairDropsTheFinOfABaseWithALooseFace(self):
        # The fin cube beside a loose square face: OCCT's result drops the face, a solid with the
        # fin, and its repair is the same compound with the fin outside the solid. The repair
        # keeps the solid, and the face is put back (ops#303)
        corners = [V(20, 0, 0), V(30, 0, 0), V(30, 10, 0), V(20, 10, 0)]
        loose = Part.Face(Part.makePolygon(corners, True))
        base = Part.Compound([cube_with_fin(), loose])
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        for kind, removed in (("Fillet", fillet_section(1) * 10), ("Chamfer", 0.5 * 10)):
            feature = self.dressUp(kind, base, [edge], [(1, 1)])
            self.assertTrue(feature.isValid(), feature.getStatusString())
            shape = feature.Shape
            self.assertEqual(shape.ShapeType, "Compound")
            self.assertEqual(len(shape.Solids), 1)
            self.assertEqual(len(shape.Solids[0].Faces), 7)
            self.assertExact(shape.Solids[0], 1000 - removed)
            faces, edges, vertices = loose_parts(shape)
            self.assertEqual((len(faces), len(edges), len(vertices)), (1, 0, 0))
            self.assertAlmostEqual(faces[0].Area, 100, delta=1e-9)
            self.assertTrue(faces[0].BoundBox.isInside(V(25, 5, 0)))

    def testPartFeaturesAtTheLimit(self):
        # Part::Fillet and Part::Chamfer build what OCCT refuses as makeFillet does (ops#300)
        box = Part.makeBox(30, 4, 20)
        edges = top_edges(box)
        fillet = self.dressUp("Fillet", box, edges, [(2, 2)] * 2)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertExact(fillet.Shape, 2400 - 2 * fillet_section(2) * 30)
        chamfer = self.dressUp("Chamfer", box, edges, [(2, 2)] * 2)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertExact(chamfer.Shape, 2400 - 4 * 30)

    def assertSameShape(self, shape, other):
        self.assertEqual(len(shape.Faces), len(other.Faces))
        self.assertEqual(len(shape.Edges), len(other.Edges))
        points = [
            sorted(tuple(round(c, 9) for c in v.Point) for v in s.Vertexes) for s in (shape, other)
        ]
        self.assertEqual(points[0], points[1])
        self.assertAlmostEqual(shape.Volume, other.Volume, delta=1e-9 * other.Volume)

    def testPartFeaturesBelowTheLimit(self):
        # OCCT's own result, the same as makeFillet's and makeChamfer's
        box = Part.makeBox(30, 4, 20)
        edges = top_edges(box)
        fillet = self.dressUp("Fillet", box, edges, [(1.5, 1.5)] * 2)
        self.assertSameShape(fillet.Shape, box.makeFillet(1.5, edges))
        self.assertExact(fillet.Shape, 2400 - 2 * fillet_section(1.5) * 30)
        chamfer = self.dressUp("Chamfer", box, edges, [(1.5, 1)] * 2)
        self.assertSameShape(chamfer.Shape, box.makeChamfer(1.5, 1, edges))
        self.assertExact(chamfer.Shape, 2400 - 2 * 0.75 * 30)

    def testPartFeaturesUnequalCorner(self):
        # The plate's top edges, the long ones at r = t and the short ones at 3: OCCT fails, and
        # a corner of unequal radii keeps its error
        plate = Part.makeBox(30, 20, 4)
        long_edges = [
            edge_between(plate, (0, 0, 4), (30, 0, 4)),
            edge_between(plate, (0, 20, 4), (30, 20, 4)),
        ]
        short_edges = [
            edge_between(plate, (0, 0, 4), (0, 20, 4)),
            edge_between(plate, (30, 0, 4), (30, 20, 4)),
        ]
        fillet = self.dressUp(
            "Fillet", plate, long_edges + short_edges, [(4, 4)] * 2 + [(3, 3)] * 2
        )
        self.assertFalse(fillet.isValid())
        self.assertEqual(fillet.getStatusString(), "BRep_API: command not done")
        # The same corners with equal radii are built
        fillet = self.dressUp("Fillet", plate, long_edges + short_edges, [(4, 4)] * 4)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        miter = 5.0 / 3 - math.pi / 2
        self.assertExact(fillet.Shape, 2400 - (100 * fillet_section(4) - 4 * 64 * miter))

    def testPartFeaturesPerEdgeSizes(self):
        # Different sizes per edge: OCCT's maker as before, with the check
        box = Part.makeBox(30, 4, 20)
        edges = top_edges(box)
        fillet = self.dressUp("Fillet", box, edges, [(1, 1), (1.5, 1.5)])
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertExact(fillet.Shape, 2400 - (fillet_section(1) + fillet_section(1.5)) * 30)
        chamfer = self.dressUp("Chamfer", box, edges, [(1, 1), (1.5, 1.5)])
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertExact(chamfer.Shape, 2400 - (0.5 + 1.125) * 30)

    def testPartFeaturesThinFace(self):
        # ops#298: Part::Fillet and Part::Chamfer build the fused stadium's whole outline
        # exactly, where OCCT keeps a face of area 0. With a size per edge they use OCCT's maker,
        # and fail on a top left narrower than its tolerance (rounds of 2 - 1e-8 and 2 - 2e-8 on
        # the 4 mm top)
        plate, outline = fused_stadium()
        fillet = self.dressUp("Fillet", plate, outline, [(2, 2)] * 5)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertExact(fillet.Shape, fused_stadium_rounded(2))
        self.assertGreater(narrowest(fillet.Shape, plate), 0.5)
        chamfer = self.dressUp("Chamfer", plate, outline, [(2, 2)] * 5)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertGreater(narrowest(chamfer.Shape, plate), 0.5)
        box = Part.makeBox(30, 4, 20)
        fillet = self.dressUp("Fillet", box, top_edges(box), [(2 - 1e-8,) * 2, (2 - 2e-8,) * 2])
        self.assertFalse(fillet.isValid())
        self.assertIn("face of zero width", fillet.getStatusString())
        fillet = self.dressUp("Fillet", box, top_edges(box), [(2 - 1e-5,) * 2, (2 - 2e-5,) * 2])
        self.assertTrue(fillet.isValid(), fillet.getStatusString())


def loose_parts(shape):
    """The shape's faces outside its shells, edges outside its faces and vertices outside its
    edges"""
    shell_faces = [f for s in shape.Shells for f in s.Faces]
    faces = [f for f in shape.Faces if not any(f.isSame(g) for g in shell_faces)]
    face_edges = [e for f in shape.Faces for e in f.Edges]
    edges = [e for e in shape.Edges if not any(e.isSame(g) for g in face_edges)]
    edge_vertices = [v for e in shape.Edges for v in e.Vertexes]
    vertices = [v for v in shape.Vertexes if not any(v.isSame(w) for w in edge_vertices)]
    return faces, edges, vertices


def cube_beside_loose_parts():
    """A 10 mm cube in a compound with a 10 mm square face, a 10 mm line, a wire of two 10 mm
    lines and a vertex, all outside it"""
    square = [V(20, 0, 0), V(30, 0, 0), V(30, 10, 0), V(20, 10, 0)]
    return Part.Compound(
        [
            Part.makeBox(10, 10, 10),
            Part.Face(Part.makePolygon(square, True)),
            Part.makeLine(V(40, 0, 0), V(50, 0, 0)),
            Part.makePolygon([V(60, 0, 0), V(70, 0, 0), V(70, 10, 0)]),
            Part.Vertex(V(80, 0, 0)),
        ]
    )


def pad_on_dressed_up_base(doc, kind, size):
    """A PartDesign Body with Allow Compound whose BaseFeature is cube_beside_loose_parts(); a
    Fillet or Chamfer of the cube's front top edge; a Pad 3 high of a 4 mm square on its top, clear
    of the dress-up. Returns the Pad (for the PartDesign tests)"""
    base = doc.addObject("Part::Feature", "Base")
    base.Shape = cube_beside_loose_parts()
    body = doc.addObject("PartDesign::Body", "Body")
    body.AllowCompound = True
    body.BaseFeature = base
    doc.recompute()
    dressed = body.newObject("PartDesign::" + kind, kind)
    edge = edge_between(base.Shape, (0, 0, 10), (10, 0, 10))
    index = next(i for i, e in enumerate(base.Shape.Edges, 1) if e.isSame(edge))
    dressed.Base = (body.BaseFeature, ["Edge%d" % index])
    if kind == "Fillet":
        dressed.Radius = size
    else:
        dressed.Size = size
    doc.recompute()
    sketch = body.newObject("Sketcher::SketchObject", "Sketch")
    sketch.Placement = FreeCAD.Placement(V(0, 0, 10), FreeCAD.Rotation())
    corners = [V(2, 2, 0), V(6, 2, 0), V(6, 6, 0), V(2, 6, 0)]
    for i in range(4):
        sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
    pad = body.newObject("PartDesign::Pad", "Pad")
    pad.Profile = sketch
    pad.Length = 3
    doc.recompute()
    return pad


def cube_with_void(origin, size):
    """A 10 mm cube with a box-shaped void"""
    return Part.makeBox(10, 10, 10).cut(Part.makeBox(*size, V(*origin)))


def cube_with_moved_void(shell):
    """The 10 mm cube with a 2 mm void whose shell is replaced: an invalid solid"""
    solid = cube_with_void((4, 6, 6), (2, 2, 2))
    void = next(s for s in solid.Shells if s.BoundBox.XLength < 3)
    return solid.replaceShape([(void, shell(void))])


class DroppedBasePartsTest(unittest.TestCase):
    """OCCT's fillet and chamfer drop parts of the base they leave alone (ops#303): its faces,
    wires, edges and vertices outside its shells, and the shells of a solid they change that don't
    bound the rebuilt solid. Part::Fillet and Part::Chamfer put the loose parts back, and fail
    where a lost shell bounds material or a lost void is now inside material.
    """

    setUp = InvalidDressUpTest.setUp
    tearDown = InvalidDressUpTest.tearDown
    dressUp = InvalidDressUpTest.dressUp
    assertFails = InvalidDressUpTest.assertFails

    def testLoosePartsOfTheBaseStay(self):
        base = cube_beside_loose_parts()
        front = edge_between(base, (0, 0, 10), (10, 0, 10))
        back = edge_between(base, (0, 10, 10), (10, 10, 10))
        # One size, and a size per edge (OCCT's maker in Part::Fillet itself)
        two = [(1, 1), (0.5, 0.5)]
        for kind, edges, sizes, removed in (
            ("Fillet", [front], [(1, 1)], fillet_section(1) * 10),
            ("Chamfer", [front], [(1, 1)], 0.5 * 10),
            ("Fillet", [front, back], two, (fillet_section(1) + fillet_section(0.5)) * 10),
            ("Chamfer", [front, back], two, (0.5 + 0.125) * 10),
        ):
            feature = self.dressUp(kind, base, edges, sizes)
            self.assertTrue(feature.isValid(), feature.getStatusString())
            shape = feature.Shape
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
            self.assertAlmostEqual(shape.Solids[0].Volume, 1000 - removed, delta=1e-6)
            faces, edges, vertices = loose_parts(shape)
            self.assertEqual((len(faces), len(edges), len(vertices)), (1, 3, 1))
            self.assertAlmostEqual(faces[0].Area, 100, delta=1e-9)
            self.assertAlmostEqual(sum(e.Length for e in edges), 30, delta=1e-9)
            self.assertEqual(len(shape.Wires), len(shape.Solids[0].Wires) + 2)
            self.assertTrue(vertices[0].Point.isEqual(V(80, 0, 0), 1e-12))

    def testSecondOuterShellFails(self):
        # The cube's solid with a second outer shell, a 5 mm cube beside it: OCCT's result is the
        # dressed-up cube alone, valid, without the 125 mm3 of the second shell
        base = cube_with_moved_void(lambda void: Part.makeBox(5, 5, 5, V(20, 0, 0)).Shells[0])
        self.assertAlmostEqual(base.Volume, 1125, delta=1e-9)
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        for kind in ("Fillet", "Chamfer"):
            self.assertFails(self.dressUp(kind, base, [edge], [(1, 1)]))

    def testChamferIntoAVoidFails(self):
        # A void 4 x 2 x 2 under the front top edge, which a chamfer of 3 cuts into: OCCT's result
        # has no void and the volume of the plain cube's chamfer, as if material filled it. A
        # fillet of 3 stays clear of the void ((3 - y)^2 + (z - 7)^2 <= 8 there), and keeps it
        base = cube_with_void((3, 1, 7), (4, 2, 2))
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        self.assertFails(self.dressUp("Chamfer", base, [edge], [(3, 3)]))
        fillet = self.dressUp("Fillet", base, [edge], [(3, 3)])
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(len(fillet.Shape.Shells), 2)
        self.assertAlmostEqual(fillet.Shape.Volume, 1000 - fillet_section(3) * 10 - 16, delta=1e-6)

    def testChamferIntoACurvedVoidFails(self):
        # A void a chamfer cuts into where no vertex or edge of it is (PR 341 review): a bore along
        # the edge, and a sphere centred on the chamfer's plane with its seam away from the cut.
        # OCCT's result has no void and the plain cube's chamfer volume
        cube = Part.makeBox(20, 20, 20)
        bore = cube.cut(Part.makeCylinder(1.9, 12, V(4, 1.95, 18.05), V(1, 0, 0)))
        edge = edge_between(bore, (0, 0, 20), (20, 0, 20))
        self.assertFails(self.dressUp("Chamfer", bore, [edge], [(6, 6)]))
        sphere = Part.makeSphere(2, V(0, 0, 0), V(1, 0, 0))
        sphere.translate(V(5, 3, 7))
        base = Part.makeBox(10, 10, 10).cut(sphere)
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        self.assertFails(self.dressUp("Chamfer", base, [edge], [(6, 6)]))

    def testVoidsOfSeveralSolids(self):
        # Two cubes with a void each: A's 4 x 2 x 2 void under its front top edge, which a chamfer
        # of 3 cuts into and a fillet of 3 clears; B's 2 mm void away from its edges
        a = cube_with_void((3, 1, 7), (4, 2, 2))
        b = Part.makeBox(10, 10, 10, V(20, 0, 0)).cut(Part.makeBox(2, 2, 2, V(24, 4, 4)))
        base = Part.Compound([a, b])
        front_a = edge_between(base, (0, 0, 10), (10, 0, 10))
        front_b = edge_between(base, (20, 0, 10), (30, 0, 10))
        self.assertFails(self.dressUp("Chamfer", base, [front_a], [(3, 3)]))
        for kind, edge, removed in (
            ("Chamfer", front_b, 4.5 * 10),
            ("Fillet", front_a, fillet_section(3) * 10),
            ("Fillet", front_b, fillet_section(3) * 10),
        ):
            feature = self.dressUp(kind, base, [edge], [(3, 3)])
            self.assertTrue(feature.isValid(), feature.getStatusString())
            self.assertEqual(len(feature.Shape.Solids), 2)
            self.assertEqual(len(feature.Shape.Shells), 4)
            self.assertAlmostEqual(feature.Shape.Volume, 2000 - 16 - 8 - removed, delta=1e-6)

    def testIslandInACavityFails(self):
        # A 20 mm cube's solid with an 8 mm cavity and a 2 mm island inside it, a third shell of the
        # same solid (invalid): OCCT's dress-up of an outer edge drops the island and its material
        hollow = Part.makeBox(20, 20, 20).cut(Part.makeBox(8, 8, 8, V(6, 6, 6)))
        hollow = hollow.cut(Part.makeBox(1, 1, 1, V(1, 1, 1)))
        small = next(s for s in hollow.Shells if s.BoundBox.XLength < 1.5)
        base = hollow.replaceShape([(small, Part.makeBox(2, 2, 2, V(9, 9, 9)).Shells[0])])
        self.assertAlmostEqual(base.Volume, 8000 - 512 + 8, delta=1e-9)
        edge = edge_between(base, (0, 0, 20), (20, 0, 20))
        for kind in ("Fillet", "Chamfer"):
            self.assertFails(self.dressUp(kind, base, [edge], [(3, 3)]))

    def testSolidInsideARemovedVoidStays(self):
        # The void the chamfer of 3 removes with its material, holding a 1 x 0.2 x 0.2 box, another
        # solid of the compound: the box was there in the base, so it fills nothing (PR 341 round 1
        # verification)
        cube = cube_with_void((3, 0.2, 9.3), (4, 0.5, 0.5))
        base = Part.Compound([cube, Part.makeBox(1, 0.2, 0.2, V(4, 0.35, 9.45))])
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        feature = self.dressUp("Chamfer", base, [edge], [(3, 3)])
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertEqual(len(feature.Shape.Solids), 2)
        self.assertAlmostEqual(feature.Shape.Volume, 1000 - 4.5 * 10 + 0.04, delta=1e-6)

    def testVoidRemovedWithItsMaterialStaysRemoved(self):
        # A void 4 x 0.5 x 0.5 inside the wedge a chamfer or fillet of 3 removes, and a void moved
        # outside the cube (an invalid solid): neither bounds what is left, and the result is the
        # plain cube's
        consumed = cube_with_void((3, 0.2, 9.3), (4, 0.5, 0.5))
        outside = cube_with_moved_void(lambda void: void.translated(V(20, 0, 0)))
        # A sphere's space and the solid around it share its face, where OCCT's Common warns
        sphere = Part.makeBox(10, 10, 10).cut(Part.makeSphere(0.2, V(5, 0.5, 9.5)))
        for base in (consumed, outside, sphere):
            edge = edge_between(base, (0, 0, 10), (10, 0, 10))
            for kind, removed in (("Fillet", fillet_section(3) * 10), ("Chamfer", 4.5 * 10)):
                feature = self.dressUp(kind, base, [edge], [(3, 3)])
                self.assertTrue(feature.isValid(), feature.getStatusString())
                self.assertEqual(len(feature.Shape.Shells), 1)
                self.assertAlmostEqual(feature.Shape.Volume, 1000 - removed, delta=1e-6)


def front_top_removed(kind, size):
    """What a fillet or chamfer of the size on the front top edge of the 10 mm cube removes: the
    prism z > 10 - size + y, or the square y < r, z > 10 - r outside the round's cylinder (1 mm past
    the cube's sides)"""
    if kind == "Chamfer":
        corners = [V(-1, 0, 10 - size), V(-1, size, 10), V(-1, -1, 10), V(-1, -1, 10 - size)]
        return Part.Face(Part.makePolygon(corners, True)).extrude(V(12, 0, 0))
    square = Part.makeBox(12, size + 1, size + 1, V(-1, -1, 10 - size))
    return square.cut(Part.makeCylinder(size, 12, V(-1, size, 10 - size), V(1, 0, 0)))


def concave_block():
    """The 10 mm cube without its quarter y > 5, z > 5: an L whose concave edge runs along x at
    y = z = 5"""
    return Part.makeBox(10, 10, 10).cut(Part.makeBox(12, 6, 6, V(-1, 5, 5)))


def concave_added(kind, size):
    """What a fillet or chamfer of the size on concave_block()'s concave edge adds: the square
    5 < y, z < 5 + r outside the round's cylinder, or the triangle y + z < 10 + size"""
    if kind == "Chamfer":
        corners = [V(0, 5, 5), V(0, 5 + size, 5), V(0, 5, 5 + size)]
        return Part.Face(Part.makePolygon(corners, True)).extrude(V(10, 0, 0))
    square = Part.makeBox(10, size, size, V(0, 5, 5))
    return square.cut(Part.makeCylinder(size, 10, V(0, 5 + size, 5 + size), V(1, 0, 0)))


# The round on rounded_concave_block()'s outer floor edge: its axis runs along x at y = 6, z = 1
FLOOR_ROUND = 4


def rounded_concave_block():
    """concave_block() with its outer floor edge (y = 10, z = 5) rounded 4: the floor ends at
    y = 6 and runs on into the round, tangentially"""
    block = concave_block()
    return block.makeFillet(FLOOR_ROUND, [edge_between(block, (0, 10, 5), (10, 10, 5))])


def concave_added_onto_round(kind, size):
    """What a fillet or chamfer of the size (over 1) on rounded_concave_block()'s concave edge adds,
    its band running on from the floor onto the round: under the rolling ball of the size that
    touches the wall y = 5 and the round, or under the chord from the wall at z = 5 + size to the
    round's point at the size's distance from the edge"""
    R = FLOOR_ROUND
    axis_y, axis_z = 10 - R, 5 - R
    if kind == "Chamfer":
        # The round's point (axis_y + R sin t, axis_z + R cos t) at the distance size from
        # (5, 5): a sin t + b cos t = k
        a, b = 2 * R * (axis_y - 5), 2 * R * (axis_z - 5)
        k = size**2 - (axis_y - 5) ** 2 - (axis_z - 5) ** 2 - R**2
        t = math.asin(k / math.hypot(a, b)) - math.atan2(b, a)
        y, z = axis_y + R * math.sin(t), axis_z + R * math.cos(t)
        corners = [V(0, 5, 5 + size), V(0, y, z), V(0, y, 3), V(0, 5, 3)]
        return Part.Face(Part.makePolygon(corners, True)).extrude(V(10, 0, 0))
    ball_y = 5 + size
    ball_z = axis_z + math.sqrt((R + size) ** 2 - (ball_y - axis_y) ** 2)
    contact_y = axis_y + (ball_y - axis_y) * R / (R + size)
    box = Part.makeBox(10, contact_y - 5, ball_z - 3, V(0, 5, 3))
    return box.cut(Part.makeCylinder(size, 10, V(0, ball_y, ball_z), V(1, 0, 0)))


def dimpled(shape, x, y, top):
    """The shape with a spherical dimple r 1 at (x, y, top - 0.4) in its face z = top, the dimple's
    rim rounded 0.15: the face, the rim and the dimple each join the next smoothly"""
    dimpled = shape.cut(Part.makeSphere(1, V(x, y, top - 0.4)))
    rim = [
        e
        for e in dimpled.Edges
        if abs(e.BoundBox.ZMin - top) < 1e-6
        and abs(e.BoundBox.ZMax - top) < 1e-6
        and x - 1.01 < e.BoundBox.XMin
        and e.BoundBox.XMax < x + 1.01
        and y - 1.01 < e.BoundBox.YMin
        and e.BoundBox.YMax < y + 1.01
    ]
    return dimpled.makeFillet(0.15, rim)


def smoothly_dimpled_block():
    """concave_block() with its wall's top edge (y = 5, z = 10) rounded 1, and that block with a
    dimpled() at (5, 1.2) in its top face: the wall, the round, the top face, the rim and the dimple
    each join the next smoothly. Returns both"""
    block = concave_block()
    block = block.makeFillet(1, [edge_between(block, (0, 5, 10), (10, 5, 10))])
    return block, dimpled(block, 5, 1.2, 10)


def deep_concave_block():
    """The block 10 x 14 x 10 without its part y > 5, z > 5: an L like concave_block() whose floor
    (z = 5) runs on to y = 14"""
    return Part.makeBox(10, 14, 10).cut(Part.makeBox(12, 10, 6, V(-1, 5, 5)))


def outer_floor_removed(kind, size):
    """What a fillet or chamfer of the size on deep_concave_block()'s outer floor edge (y = 14,
    z = 5) removes: the prism y + z > 19 - size, or the square y > 14 - r, z > 5 - r outside the
    round's cylinder (1 mm past the block's sides)"""
    if kind == "Chamfer":
        corners = [
            V(-1, 14 - size, 5),
            V(-1, 14 - size, 6),
            V(-1, 15, 6),
            V(-1, 15, 5 - size),
            V(-1, 14, 5 - size),
        ]
        return Part.Face(Part.makePolygon(corners, True)).extrude(V(12, 0, 0))
    square = Part.makeBox(12, size + 1, size + 1, V(-1, 14 - size, 5 - size))
    return square.cut(Part.makeCylinder(size, 12, V(-1, 14 - size, 5 - size), V(1, 0, 0)))


def upright_concave_block():
    """The 10 mm cube without its quarter x > 5, y > 5: its concave edge runs along z at x = y = 5"""
    return Part.makeBox(10, 10, 10).cut(Part.makeBox(6, 6, 12, V(5, 5, -1)))


def upright_concave_added(kind, size):
    """What a fillet or chamfer of the size on upright_concave_block()'s concave edge adds: the
    square 5 < x, y < 5 + r outside the round's cylinder, or the triangle x + y < 10 + size"""
    if kind == "Chamfer":
        corners = [V(5, 5, 0), V(5 + size, 5, 0), V(5, 5 + size, 0)]
        return Part.Face(Part.makePolygon(corners, True)).extrude(V(0, 0, 10))
    square = Part.makeBox(size, size, 10, V(5, 5, 0))
    return square.cut(Part.makeCylinder(size, 10, V(5 + size, 5 + size, 0)))


def dressed_up_in_a_body(doc, kind, recess, size):
    """A PartDesign Body whose BaseFeature is the 10 mm cube without the recess, and a Fillet or
    Chamfer of the size on the cube's front top edge (for the PartDesign tests). Returns the
    feature and the edge's name"""
    shape = Part.makeBox(10, 10, 10).cut(recess)
    return dressed_in_a_body(doc, kind, shape, ((0, 0, 10), (10, 0, 10)), size)


def dressed_in_a_body(doc, kind, shape, ends, size, *more):
    """A PartDesign Body whose BaseFeature is the shape, and a Fillet or Chamfer of the size on its
    edge between the two points (and on those between more pairs). Returns the feature and the
    (first) edge's name"""
    base = doc.addObject("Part::Feature", "Base")
    base.Shape = shape
    body = doc.addObject("PartDesign::Body", "Body")
    body.BaseFeature = base
    doc.recompute()
    dressed = body.newObject("PartDesign::" + kind, kind)
    names = []
    for pair in (ends,) + more:
        edge = edge_between(base.Shape, *pair)
        index = next(i for i, e in enumerate(base.Shape.Edges, 1) if e.isSame(edge))
        names.append("Edge%d" % index)
    dressed.Base = (body.BaseFeature, names)
    if kind == "Fillet":
        dressed.Radius = size
    else:
        dressed.Size = size
    doc.recompute()
    return dressed, names[0]


class FilledRecessTest(unittest.TestCase):
    """OCCT's fillet and chamfer cover the opening of a recess their band crosses in a face next to
    the edge (a blind pocket, a notch, a hole), and fill the recess under the new face: a valid
    solid with the volume of the plain dress-up (ops#393). The result must be the Boolean
    construction (the base without the recess, dressed up, without the recess again), or the
    feature fails naming the edge.
    """

    doc = None  # the document InvalidDressUpTest.setUp opens
    setUp = InvalidDressUpTest.setUp
    tearDown = InvalidDressUpTest.tearDown
    dressUp = InvalidDressUpTest.dressUp

    def assertExactOrFails(self, feature, base, edge, expected):
        if feature.isValid():
            self.assertTrue(feature.Shape.isValid())
            self.assertAlmostEqual(feature.Shape.Volume, expected, delta=1e-6)
            return
        index = next(i for i, e in enumerate(base.Edges, 1) if e.isSame(edge))
        self.assertTrue(
            feature.getStatusString().startswith(
                "The %s fills a recess of the base next to Edge%d:"
                % (feature.TypeId[6:].lower(), index)
            ),
            feature.getStatusString(),
        )

    def assertFront(self, recess, kinds=("Chamfer", "Fillet")):
        """The cube without the recess, dressed up 3 on its front top edge"""
        base = Part.makeBox(10, 10, 10).cut(recess)
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        for kind in kinds:
            with self.subTest(kind=kind):
                expected = Part.makeBox(10, 10, 10).cut(front_top_removed(kind, 3)).cut(recess)
                feature = self.dressUp(kind, base, [edge], [(3, 3)])
                self.assertExactOrFails(feature, base, edge, expected.Volume)

    def testConcavePastItsFaceIntoARingFillsNothing(self):
        # Case Base #46 designed (ring_corner()), as a feature: the dress-up clipped by the ring
        # lies on the ring's outer wall and under its underside, faces beside the wall at the edge,
        # on the strip's side of them; the check for a filled recess lets it pass (it refused it,
        # "fills a recess ... next to" the edge), and nothing is added in the well
        for kind in ("Fillet", "Chamfer"):
            with self.subTest(kind=kind):
                base, ends, added, well = ring_corner(kind)
                feature, _ = dressed_in_a_body(self.doc, kind, base, ends, 10)
                self.assertTrue(feature.isValid(), feature.getStatusString())
                self.assertTrue(feature.Shape.isValid())
                self.assertAlmostEqual(feature.Shape.Volume, base.Volume + added, delta=1e-6)
                self.assertLess(feature.Shape.common(well).Volume, 1e-9)

    def testConcaveRoundRolledOnOverATangentEdgeFillsNothing(self):
        # Case Base #47 designed (rounded_ring_corner()), as a feature: the round rolled on over
        # the r 10 round's tangent edge onto the wall x 0 fills no recess, and adds Onshape's
        # +337.099410 (oracle 16, FR2)
        base, ends, added, _ = rounded_ring_corner()
        feature, _ = dressed_in_a_body(self.doc, "Fillet", base, ends, 6.5)
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertTrue(feature.Shape.isValid())
        self.assertEqual(len(feature.Shape.Faces), 14)
        self.assertAlmostEqual(feature.Shape.Volume, base.Volume + added, delta=1e-6)

    def testConcaveRoundRolledOnAtOrPastTheCornersRadius(self):
        # ops#757: at r >= the corner's R1 10, OCCT's fillet returned an invalid shape that the
        # limited validity check passed, so the exact construction was never asked. The round
        # rolls on over the r 10 round's tangent edge onto the wall x 0 as at r 6.5: its section
        # over z 4..10 is the r 10 round from the crease to (0, -10), the wall x 0 down to the
        # ball's touch, the ball's arc (centre (r, -1 - sqrt((15 + r)^2 - (19 - r)^2))) and the
        # ring back to the crease; 6 times its area (work/nudge/s47.py, plan())
        base, ends, _, _ = rounded_ring_corner()
        for r, added in ((10.0, 553.869536), (12.0, 668.123999), (16.0, 882.173238)):
            with self.subTest(r=r):
                feature, _ = dressed_in_a_body(self.doc, "Fillet", base, ends, r)
                self.assertTrue(feature.isValid(), feature.getStatusString())
                self.assertTrue(feature.Shape.isValid())
                self.assertEqual(len(feature.Shape.Faces), 14)
                self.assertAlmostEqual(feature.Shape.Volume, base.Volume + added, delta=1e-5)

    def testConcaveRoundRolledOnOntoAStepFillsNothing(self):
        # rounded_ring_corner(step=True): the rolled round's flat bottom (z 4) lands on the step's
        # top, a floor in the plane of the edge's end face (the ring's underside) beside the wall
        # it rolls onto, as Onshape's #47 does on its own input. It fills no recess: the base plus
        # the same region
        base, ends, added, _ = rounded_ring_corner(step=True)
        self.assertAlmostEqual(added, 337.099410, delta=1e-6)
        feature, _ = dressed_in_a_body(self.doc, "Fillet", base, ends, 6.5)
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertTrue(feature.Shape.isValid())
        self.assertAlmostEqual(feature.Shape.Volume, base.Volume + added, delta=1e-6)

    def testBandAcrossABlindPocket(self):
        # The issue's pocket, open at the top: chamfer 951 (OCCT 955), fillet 973.439 (980.686)
        self.assertFront(Part.makeBox(4, 1, 2, V(3, 1.5, 8)))

    def testBandAcrossAShallowerPocket(self):
        # z0 = 8.5, dz = 1.5: chamfer 953 (OCCT 955), fillet 975.439 (980.686)
        self.assertFront(Part.makeBox(4, 1, 1.5, V(3, 1.5, 8.5)))

    def testBandAcrossANotchInTheSideFace(self):
        # Open on the top and the right face: the top face has no inner wire. Chamfer 953, fillet
        # 977.062 (OCCT 955, 980.686)
        self.assertFront(Part.makeBox(2, 1, 2, V(8, 1.5, 8)))

    def testBandAcrossAPocketInTheFrontFace(self):
        # Open on the front face, under the edge: chamfer 954.5, fillet 975.881 (OCCT 955, 980.686)
        self.assertFront(Part.makeBox(4, 2, 1, V(3, 0, 8.5)))

    def testBandAcrossARoundHole(self):
        # A blind hole r 0.6, 2 deep: chamfer 953.869, fillet 978.638 (OCCT 955, 980.686)
        self.assertFront(Part.makeCylinder(0.6, 2, V(5, 2, 8)))

    def testBandAcrossAPocketWithASizePerEdge(self):
        # The front edge 3 and the back one 1: Part's own maker (a size per edge), not makeFillet
        recess = Part.makeBox(4, 1, 2, V(3, 1.5, 8))
        base = Part.makeBox(10, 10, 10).cut(recess)
        front = edge_between(base, (0, 0, 10), (10, 0, 10))
        back = edge_between(base, (0, 10, 10), (10, 10, 10))
        for kind, back_removed in (("Chamfer", 0.5 * 10), ("Fillet", fillet_section(1) * 10)):
            with self.subTest(kind=kind):
                cut = Part.makeBox(10, 10, 10).cut(front_top_removed(kind, 3)).cut(recess)
                feature = self.dressUp(kind, base, [front, back], [(3, 3), (1, 1)])
                self.assertExactOrFails(feature, base, front, cut.Volume - back_removed)

    def testConcaveBandOverAPocket(self):
        # A pocket 4 x 1 x 1 in the L's floor under the round of 2 on its concave edge: OCCT's
        # result has the pocket filled (758.584 for 754.584; the chamfer 770 for 766). The
        # material a concave edge adds in its corner and the filled pocket are one piece
        recess = Part.makeBox(4, 1, 1, V(3, 5.5, 4))
        base = concave_block().cut(recess)
        edge = edge_between(base, (0, 5, 5), (10, 5, 5))
        for kind in ("Fillet", "Chamfer"):
            with self.subTest(kind=kind):
                expected = concave_block().fuse(concave_added(kind, 2)).cut(recess)
                feature = self.dressUp(kind, base, [edge], [(2, 2)])
                self.assertExactOrFails(feature, base, edge, expected.Volume)

    def testConcaveBandStays(self):
        # The concave edge's round or chamfer adds material: right, and kept, also beside a
        # pocket the band doesn't reach (y 8 to 9; the band ends at y = 7)
        for recess in (None, Part.makeBox(4, 1, 1, V(3, 8, 4))):
            base = concave_block() if recess is None else concave_block().cut(recess)
            edge = edge_between(base, (0, 5, 5), (10, 5, 5))
            for kind in ("Fillet", "Chamfer"):
                with self.subTest(kind=kind, recess=recess is not None):
                    expected = base.fuse(concave_added(kind, 2)).Volume
                    feature = self.dressUp(kind, base, [edge], [(2, 2)])
                    self.assertTrue(feature.isValid(), feature.getStatusString())
                    self.assertAlmostEqual(feature.Shape.Volume, expected, delta=1e-6)

    def testConcaveBandOntoATangentRound(self):
        # The L's floor ends in a round R4 at y = 6, and a concave round or chamfer of 1.5 to 2.5
        # runs on from the floor onto it. The round holds no vertex of the edge and the dress-up
        # trims it, so the check runs: the material added on the round is the corner's, not a
        # filled recess (PR 346 review, H1; 153729a478 failed all six with "fills a recess")
        base = rounded_concave_block()
        edge = edge_between(base, (0, 5, 5), (10, 5, 5))
        for kind in ("Fillet", "Chamfer"):
            for size in (1.5, 2, 2.5):
                with self.subTest(kind=kind, size=size):
                    expected = base.fuse(concave_added_onto_round(kind, size)).Volume
                    feature = self.dressUp(kind, base, [edge], [(size, size)])
                    self.assertTrue(feature.isValid(), feature.getStatusString())
                    self.assertAlmostEqual(feature.Shape.Volume, expected, delta=1e-5)

    def testConcaveBandWhileTheCheckRuns(self):
        # The L's concave edge 2 and its front top edge 1, with a pocket 2 x 0.15 x 0.4 at the top
        # that the front's round or chamfer removes whole: its faces go, so the check runs, and
        # the concave edge's material passes (PR 346 review, L4; 756.438 and 765)
        recess = Part.makeBox(2, 0.15, 0.4, V(4, 0.05, 9.85))
        base = concave_block().cut(recess)
        edges = [
            edge_between(base, (0, 5, 5), (10, 5, 5)),
            edge_between(base, (0, 0, 10), (10, 0, 10)),
        ]
        for kind in ("Fillet", "Chamfer"):
            with self.subTest(kind=kind):
                added = concave_block().fuse(concave_added(kind, 2))
                expected = added.cut(front_top_removed(kind, 1)).Volume
                feature = self.dressUp(kind, base, edges, [(2, 2), (1, 1)])
                self.assertTrue(feature.isValid(), feature.getStatusString())
                # The L's 8 faces and the two new ones: the pocket's are gone
                self.assertEqual(len(feature.Shape.Faces), 10)
                self.assertAlmostEqual(feature.Shape.Volume, expected, delta=1e-6)

    def testConvexBandOverASmoothDimple(self):
        # The front top edge's chamfer or round of 2.5 crosses smoothly_dimpled_block()'s dimple,
        # with the concave edge's of 1 in the same feature. Every face from the concave edge's wall
        # to the dimple joins the next smoothly, but the faces the concave edge's material may lie
        # on grow only through faces the dress-up changes, and it leaves the wall's round alone:
        # the filled dimple is still caught. OCCT fills it (721.604 for 721.239, the fillet 736.587
        # for 734.550), and 8e642b9516 let both pass (PR 346 round 2)
        block, base = smoothly_dimpled_block()
        dimple = block.cut(base)
        front = edge_between(base, (0, 0, 10), (10, 0, 10))
        concave = edge_between(base, (0, 5, 5), (10, 5, 5))
        for kind in ("Chamfer", "Fillet"):
            with self.subTest(kind=kind):
                dressed = block.cut(front_top_removed(kind, 2.5)).fuse(concave_added(kind, 1))
                feature = self.dressUp(kind, base, [front, concave], [(2.5, 2.5), (1, 1)])
                self.assertExactOrFails(feature, base, front, dressed.cut(dimple).Volume)

    def testConvexBandOverASmoothDimpleInTheConcaveEdgesFace(self):
        # A dimpled() face under a convex edge's band of 2.5 that holds a vertex of a concave edge
        # dressed 1 in the same feature: deep_concave_block()'s floor under its outer floor edge's
        # band, or upright_concave_block()'s top face under its front top edge's. The face is one
        # the concave edge's material may lie on, and the dimple's faces join it smoothly and change
        # as the dimple is filled. OCCT fills it (floor 923.750 for 923.385, the fillet 938.733 for
        # 936.696; top 723.750 for 723.385, 738.733 for 736.695), and 2b534f9017 let all four pass:
        # the filled dimple lies apart from the concave edge (PR 346 round 3)
        floor = (
            deep_concave_block(),
            (5, 12.8, 5),
            ((0, 14, 5), (10, 14, 5)),
            outer_floor_removed,
            ((0, 5, 5), (10, 5, 5)),
            concave_added,
        )
        top = (
            upright_concave_block(),
            (3, 1.2, 10),
            ((0, 0, 10), (10, 0, 10)),
            front_top_removed,
            ((5, 5, 0), (5, 5, 10)),
            upright_concave_added,
        )
        for name, (block, at, convex, removed, concave, added) in (("floor", floor), ("top", top)):
            base = dimpled(block, *at)
            dimple = block.cut(base)  # pylint: disable=no-member
            edges = [edge_between(base, *convex), edge_between(base, *concave)]  # pylint: disable=not-an-iterable
            for kind in ("Chamfer", "Fillet"):
                with self.subTest(face=name, kind=kind):
                    dressed = block.cut(removed(kind, 2.5)).fuse(added(kind, 1))  # pylint: disable=no-member
                    feature = self.dressUp(kind, base, edges, [(2.5, 2.5), (1, 1)])
                    self.assertExactOrFails(feature, base, edges[0], dressed.cut(dimple).Volume)

    def testPocketOutOfReachStays(self):
        # A pocket 4 x 1 x 2 at y 6 to 7, beyond the band (y < 3): untouched, 947 and 972.686
        recess = Part.makeBox(4, 1, 2, V(3, 6, 8))
        base = Part.makeBox(10, 10, 10).cut(recess)
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        for kind, removed in (("Chamfer", 4.5 * 10), ("Fillet", fillet_section(3) * 10)):
            with self.subTest(kind=kind):
                feature = self.dressUp(kind, base, [edge], [(3, 3)])
                self.assertTrue(feature.isValid(), feature.getStatusString())
                self.assertEqual(len(feature.Shape.Faces), len(base.Faces) + 1)
                self.assertAlmostEqual(feature.Shape.Volume, 1000 - 8 - removed, delta=1e-6)

    def testPocketTheChamferRemovesStaysRemoved(self):
        # A pocket 4 x 1 x 0.5 at the top, y 0.5 to 1.5: above the chamfer's plane, so the chamfer
        # removes it with its material (955). Its faces go, which sends the result to the Boolean
        recess = Part.makeBox(4, 1, 0.5, V(3, 0.5, 9.5))
        base = Part.makeBox(10, 10, 10).cut(recess)
        edge = edge_between(base, (0, 0, 10), (10, 0, 10))
        feature = self.dressUp("Chamfer", base, [edge], [(3, 3)])
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertAlmostEqual(feature.Shape.Volume, 1000 - 4.5 * 10, delta=1e-6)


def sketched_rectangle(body, support, x0, y0, x1, y1, z):
    """A sketch of the rectangle (global x0..x1, y0..y1 at height z) on the support, a plane or a
    (feature, face) pair"""
    import Sketcher

    sketch = body.newObject("Sketcher::SketchObject", "Sketch")
    sketch.AttachmentSupport = support
    sketch.MapMode = "FlatFace"
    body.Document.recompute()
    local = sketch.Placement.inverse()
    a = local.multVec(V(x0, y0, z))
    b = local.multVec(V(x1, y1, z))
    lo = V(min(a.x, b.x), min(a.y, b.y), 0)
    hi = V(max(a.x, b.x), max(a.y, b.y), 0)
    corners = [lo, V(hi.x, lo.y, 0), hi, V(lo.x, hi.y, 0)]
    for i in range(4):
        sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
    for i in range(4):
        sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
    return sketch


def on_outline(p):
    """Whether the point lies on the 40 x 40 outline of a stepped body's Pad1"""
    return min(abs(p.x), abs(p.x - 40), abs(p.y), abs(p.y - 40)) < 1e-9


def top_outer_edges(shape, which, height):
    """Pad1's four top outer edges, or the one at y = 0"""
    return [
        e
        for e in shape.Edges
        if all(abs(v.Point.z - height) < 1e-9 for v in e.Vertexes)
        and on_outline(e.CenterOfMass)
        and (which == "four" or abs(e.CenterOfMass.y) < 1e-9)
    ]


def stepped_body(doc, kind, size, inset, which="four", height=10.0):
    """A PartDesign Body of two Pads from sketches: Pad1 40 x 40 x height, and Pad2 10 high on its
    top face, a rectangle whose walls lie inset from Pad1's outline (with one edge, only the wall
    facing it, y = inset; the others at 5). A Fillet or Chamfer of the size on Pad1's four top outer
    edges, or on the one at y = 0. Returns the feature and its base's shape (ops#603)"""
    body = doc.addObject("PartDesign::Body", "Body")
    lower = sketched_rectangle(body, (body.Origin.OriginFeatures[3], [""]), 0, 0, 40, 40, 0)
    pad1 = body.newObject("PartDesign::Pad", "Pad1")
    pad1.Profile = lower
    pad1.Length = height
    doc.recompute()
    top = next(
        i for i, f in enumerate(pad1.Shape.Faces, 1) if abs(f.CenterOfMass.z - height) < 1e-9
    )
    walls = (inset, inset, 40 - inset, 40 - inset) if which == "four" else (5, inset, 35, 35)
    upper = sketched_rectangle(body, (pad1, ["Face%d" % top]), *walls, height)
    pad2 = body.newObject("PartDesign::Pad", "Pad2")
    pad2.Profile = upper
    pad2.Length = 10
    doc.recompute()
    base = pad2.Shape
    names = [
        "Edge%d" % next(i for i, e in enumerate(base.Edges, 1) if e.isSame(edge))
        for edge in top_outer_edges(base, which, height)
    ]
    dressed = body.newObject("PartDesign::" + kind, kind)
    dressed.Base = (pad2, names)
    if kind == "Fillet":
        dressed.Radius = size
    else:
        dressed.Size = size
    doc.recompute()
    return dressed, base


def stepped_expected(kind, size, which, base, height=10.0):
    """The step's dress-up: the base without what the same dress-up removes from Pad1 alone, which
    the step doesn't reach"""
    block = Part.makeBox(40, 40, height)
    edges = top_outer_edges(block, which, height)
    dressed = block.makeFillet(size, edges) if kind == "Fillet" else block.makeChamfer(size, edges)
    return base.Volume - (block.Volume - dressed.Volume)


class LostStepTest(unittest.TestCase):
    """OCCT's fillet and chamfer stopping a hair (1e-9 to 5e-7 mm) short of a step return a valid
    solid without the step's upper Pad (ops#603). The result must keep it, or the feature fails
    saying it drops a part of the base. The error of a dress-up the exact construction refused says
    why (ops#601).
    """

    def setUp(self):
        self.doc = FreeCAD.newDocument("LostStepTest")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    dressUp = InvalidDressUpTest.dressUp

    def assertKeptOrFails(self, feature, expected):
        kind = feature.TypeId.split("::")[1].lower()
        if feature.isValid():
            self.assertTrue(feature.Shape.isValid())
            self.assertAlmostEqual(feature.Shape.Volume, expected, delta=1e-4)
            return
        self.assertTrue(
            feature.getStatusString().startswith("The %s drops a part of the base: Face" % kind),
            feature.getStatusString(),
        )

    def assertStepKeptOrFails(self, kind, inset, which, height=10.0):
        feature, base = stepped_body(self.doc, kind, 5, inset, which, height)
        self.assertKeptOrFails(feature, stepped_expected(kind, 5, which, base, height))

    def assertBuilds(self, kind, inset, which, height=10.0):
        feature, base = stepped_body(self.doc, kind, 5, inset, which, height)
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertTrue(feature.Shape.isValid())
        self.assertAlmostEqual(
            feature.Shape.Volume, stepped_expected(kind, 5, which, base, height), delta=1e-4
        )

    def testFourEdgesAHairShortOfTheStep(self):
        # OCCT returned Pad1 dressed alone: fillet 15189.53 for 24189.53, chamfer 14166.67 for
        # 23166.67
        for kind in ("Fillet", "Chamfer"):
            for d in (1e-9, 1e-8, 1e-7, 5e-7):
                with self.subTest(kind=kind, d=d):
                    self.assertStepKeptOrFails(kind, 5 + d, "four")

    def testOneEdgeAHairShortOfTheStep(self):
        # One edge with the wall facing it 5 + d in: on the 10 mm block (15785.40 for 24785.40
        # with all four walls in), and on the 25 mm one (39785.40 for 48785.40, chamfer 39500 for
        # 48500)
        for kind in ("Fillet", "Chamfer"):
            for d in (1e-9, 5e-7):
                for height in (10.0, 25.0):
                    with self.subTest(kind=kind, d=d, height=height):
                        self.assertStepKeptOrFails(kind, 5 + d, "one", height)

    def testAtAndNearTheStepStillBuild(self):
        # The exact step (the exact construction builds the limit shape), the round stopping 1e-6
        # or 1e-5 short (OCCT leaves a sliver of the ring) and well short (1 mm)
        for kind in ("Fillet", "Chamfer"):
            for which in ("four", "one"):
                for d in (0, 1e-6, 1e-5, 1):
                    with self.subTest(kind=kind, which=which, d=d):
                        self.assertBuilds(kind, 5 + d, which)
            with self.subTest(kind=kind, height=25):
                self.assertBuilds(kind, 5, "one", 25.0)

    def testDistanceAngleChamferAHairShortOfTheStep(self):
        # ops#622: a distance-angle chamfer had no lost-material check. At 45 degrees it is the
        # equal distance chamfer of 5, a hair short of the step: OCCT drops the step. At 30 and 60
        # degrees its other distance is 5 tan(a) or 5 / tan(a), with the walls that far in plus d:
        # either way the step (a boss above y = inset) must stay whole, or the feature fails
        for angle in (45.0, 30.0, 60.0):
            for d in (1e-9, 1e-7, 5e-7):
                for which in ("four", "one"):
                    reach = 5 * max(math.tan(math.radians(angle)), 1 / math.tan(math.radians(angle)))
                    inset = 5 + d if angle == 45.0 else reach + d
                    with self.subTest(angle=angle, d=d, which=which):
                        doc = FreeCAD.newDocument("LostStepDA")
                        try:
                            feature, base = stepped_body(doc, "Chamfer", 5, inset, which)
                            feature.ChamferType = "Distance and Angle"
                            feature.Angle = angle
                            doc.recompute()
                            if not feature.isValid():
                                self.assertKeptOrFails(feature, None)
                                continue
                            self.assertTrue(feature.Shape.isValid())
                            if which == "one":
                                # A triangle of legs 5 and 5 tan(a) along the 40 mm edge, which
                                # ever face takes the distance (a Boolean common with a boss
                                # whose faces lie on the step's is unreliable at 1e-7)
                                removed = 0.5 * 5 * 5 * math.tan(math.radians(angle)) * 40
                                self.assertAlmostEqual(
                                    feature.Shape.Volume, base.Volume - removed, delta=1e-4
                                )
                                continue
                            walls = (
                                (inset, inset, 40 - inset, 40 - inset)
                                if which == "four"
                                else (5, inset, 35, 35)
                            )
                            boss = Part.makeBox(
                                walls[2] - walls[0], walls[3] - walls[1], 10,
                                V(walls[0], walls[1], 10),
                            )
                            self.assertAlmostEqual(
                                feature.Shape.common(boss).Volume, boss.Volume, delta=1e-4
                            )
                        finally:
                            FreeCAD.closeDocument(doc.Name)

    def testRibWithinTheReachAHairBeyondTheBand(self):
        # ops#612: Pad1 40 x 40 x 10 and a rib 30 x 2 x 10 on it, its front wall d behind the band
        # of a fillet (or chamfer) of 5 on Pad1's front top edge. OCCT dropped the rib in a valid
        # solid (fillet 15785.40 for 16385.40), and the rib lies within the generous reach
        # 5 (1 + sqrt 2) everywhere. Between planes the band's far side is known (5): the rib must
        # stay, or the feature fails. Onshape keeps it (Parasolid; ops#603)
        for kind in ("Fillet", "Chamfer"):
            for d in (1e-9, 1e-7, 5e-7, 1e-3, 1.0):
                with self.subTest(kind=kind, d=d):
                    doc = FreeCAD.newDocument("RibInReach")
                    try:
                        body = doc.addObject("PartDesign::Body", "Body")
                        lower = sketched_rectangle(
                            body, (body.Origin.OriginFeatures[3], [""]), 0, 0, 40, 40, 0
                        )
                        pad1 = body.newObject("PartDesign::Pad", "Pad1")
                        pad1.Profile = lower
                        pad1.Length = 10
                        doc.recompute()
                        top = next(
                            i
                            for i, f in enumerate(pad1.Shape.Faces, 1)
                            if abs(f.CenterOfMass.z - 10) < 1e-9
                        )
                        upper = sketched_rectangle(
                            body, (pad1, ["Face%d" % top]), 5, 5 + d, 35, 7 + d, 10
                        )
                        rib = body.newObject("PartDesign::Pad", "Rib")
                        rib.Profile = upper
                        rib.Length = 10
                        doc.recompute()
                        base = rib.Shape
                        name = "Edge%d" % next(
                            i
                            for i, e in enumerate(base.Edges, 1)
                            if all(
                                abs(v.Point.z - 10) < 1e-9 and abs(v.Point.y) < 1e-9
                                for v in e.Vertexes
                            )
                        )
                        dressed = body.newObject("PartDesign::" + kind, kind)
                        dressed.Base = (rib, [name])
                        if kind == "Fillet":
                            dressed.Radius = 5
                        else:
                            dressed.Size = 5
                        doc.recompute()
                        block = Part.makeBox(40, 40, 10)
                        edges = top_outer_edges(block, "one", 10.0)
                        cut = block.makeFillet(5, edges) if kind == "Fillet" else block.makeChamfer(5, edges)
                        self.assertKeptOrFails(dressed, base.Volume - (block.Volume - cut.Volume))
                    finally:
                        FreeCAD.closeDocument(doc.Name)

    def testPartFeaturesAHairShortOfTheStep(self):
        # Part::Fillet and Part::Chamfer on the Body's shape, with one size (the exact
        # construction's route) and with a size per edge (OCCT's maker alone)
        d = 1e-7
        _, shape = stepped_body(self.doc, "Fillet", 5, 5 + d, "four")
        edges = top_outer_edges(shape, "four", 10.0)
        self.assertEqual(len(edges), 4)
        boss = Part.makeBox(30 - 2 * d, 30 - 2 * d, 10, V(5 + d, 5 + d, 10))
        for kind in ("Fillet", "Chamfer"):
            for sizes in ([(5, 5)] * 4, [(5, 5)] * 3 + [(4.5, 4.5)]):
                with self.subTest(kind=kind, last=sizes[-1][0]):
                    feature = self.dressUp(kind, shape, edges, sizes)
                    if not feature.isValid():
                        self.assertKeptOrFails(feature, None)
                        continue
                    # The dress-up doesn't reach the boss: all of it is kept
                    self.assertTrue(feature.Shape.isValid())
                    self.assertAlmostEqual(
                        feature.Shape.common(boss).Volume, boss.Volume, delta=1e-4
                    )

    def testErrorSaysWhyTheConstructionRefused(self):
        # r = 5.01 at the exact step on the four edges: OCCT fails, and the exact construction
        # refuses: at the ledge's corners two picked edges meet with both strips past the ledge's
        # outer loop, Onshape's *_OVERLAPS_EDGE_LOOP (K1; ops#601; Onshape fails too,
        # notes/fillet-parity.md 3.5x). PartDesign words it as Onshape does, the reason after it
        # (ops#640 F2)
        for kind in ("Fillet", "Chamfer"):
            with self.subTest(kind=kind):
                feature, _ = stepped_body(self.doc, kind, 5.01, 5, "four")
                self.assertFalse(feature.isValid())
                status = feature.getStatusString()
                self.assertTrue(
                    status.startswith("Failed to %s selections: " % kind.lower()), status
                )
                self.assertNotIn("command not done", status)
                self.assertIn("run past the face's outer loop", status)

    def testOneEdgeJustPastTheStepIsTrimmedByTheWall(self):
        # r = 5.01 on the one edge: its strip runs 0.01 past the ledge onto the step's wall (x 5..35,
        # y 5). Onshape trims the dress-up by the wall's plane run on under the ledge (Q-LEDGE
        # LD1-LD3): the base less the dress-up of Pad1 alone, but for the tool's sliver past y 5
        # under the wall, which stays
        r, a = 5.01, 0.01
        for kind, kept in (
            ("Chamfer", a * a / 2),
            ("Fillet", r * a - (a / 2 * math.sqrt(r * r - a * a) + r * r / 2 * math.asin(a / r))),
        ):
            with self.subTest(kind=kind):
                feature, base = stepped_body(self.doc, kind, r, 5, "one")
                self.assertTrue(feature.isValid(), feature.getStatusString())
                self.assertTrue(feature.Shape.isValid())
                self.assertAlmostEqual(
                    feature.Shape.Volume,
                    stepped_expected(kind, r, "one", base) + 30 * kept,
                    delta=1e-6,
                )


def front_top(shape):
    """The block's front top edges (y = 0, z = 10): one, or its pieces where a feature splits it"""
    return [
        e
        for e in shape.Edges
        if e.Curve.TypeId == "Part::GeomLine"
        and all(abs(v.Point.y) < 1e-9 and abs(v.Point.z - 10) < 1e-9 for v in e.Vertexes)
    ]


def filleted_in_a_body(doc, shape, select, radius):
    """A PartDesign Body whose BaseFeature is the shape, and a Fillet of the radius on the edges
    select() picks of the BaseFeature's shape"""
    base = doc.addObject("Part::Feature", "Base")
    base.Shape = shape
    body = doc.addObject("PartDesign::Body", "Body")
    body.BaseFeature = base
    doc.recompute()
    fillet = body.newObject("PartDesign::Fillet", "Fillet")
    shape = base.Shape
    fillet.Base = (
        body.BaseFeature,
        [
            "Edge%d" % next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(edge))
            for edge in select(shape)
        ],
    )
    fillet.Radius = radius
    doc.recompute()
    return fillet


def symmetric_difference(a, b):
    return a.cut(b).Volume + b.cut(a).Volume


class BridgedRecessTest(unittest.TestCase):
    """Where a round's band crosses a hole, a slot or a round boss in the face next to its edge,
    OCCT builds a B-spline bridge over the gap: a valid solid, slightly wrong (ops#604 gap 3a,
    decision 283). The fillet fails instead, naming the face. The block 30 x 20 x 10, its front top
    edge r 2; the right result is the plain block's round with the feature applied afterwards.
    """

    doc = None  # the document InvalidDressUpTest.setUp opens
    setUp = InvalidDressUpTest.setUp
    tearDown = InvalidDressUpTest.tearDown

    def assertBridgeFails(self, shape, top_face=True):
        fillet = filleted_in_a_body(self.doc, shape, front_top, 2)
        self.assertFalse(fillet.isValid())
        status = fillet.getStatusString()
        self.assertTrue(
            status.startswith("The fillet's band crosses a hole or pocket on Face"), status
        )
        self.assertTrue(status.endswith("; a round that rolls through it is not built yet"), status)
        if top_face:
            # The hole is in the top face
            top = next(
                i
                for i, f in enumerate(shape.Faces, 1)
                if f.Surface.TypeId == "Part::GeomPlane"
                and abs(f.BoundBox.ZMin - 10) < 1e-9
                and abs(f.BoundBox.ZMax - 10) < 1e-9
            )
            self.assertIn("on Face%d;" % top, status)

    def assertRight(self, shape, right):
        fillet = filleted_in_a_body(self.doc, shape, front_top, 2)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertLess(symmetric_difference(fillet.Shape, right), 1e-6)

    def rounded(self):
        block = Part.makeBox(30, 20, 10)
        return block.makeFillet(2, front_top(block))

    def testThroughHoleAcrossTheBand(self):
        # O1: the hole's rim 1 mm from the edge; OCCT's bridge is 0.75 mm3 off. The exact
        # construction builds Onshape's shape (ops#993)
        hole = Part.makeCylinder(3, 10, V(15, 4, 0))
        self.assertRight(Part.makeBox(30, 20, 10).cut(hole), self.rounded().cut(hole))

    def testThroughHoleNearTheEdge(self):
        # O1 with the rim 0.5 mm from the edge (OCCT's bridge 1.34 mm3 off): the construction builds
        # Onshape's shape. (Its volume checks refused it while the changed faces measured off; they
        # measure the material taken too since ops#1216 D)
        hole = Part.makeCylinder(3, 10, V(15, 3.5, 0))
        self.assertRight(Part.makeBox(30, 20, 10).cut(hole), self.rounded().cut(hole))

    def testBlindHoleAcrossTheBand(self):
        # O2: 4 deep
        hole = Part.makeCylinder(3, 4, V(15, 4, 6))
        self.assertRight(Part.makeBox(30, 20, 10).cut(hole), self.rounded().cut(hole))

    def testSlotAcrossTheBand(self):
        # O4: a stadium 3 deep, 1 mm from the edge
        slot = (
            Part.makeBox(8, 4, 3, V(11, 1, 7))
            .fuse([Part.makeCylinder(2, 3, V(11, 3, 7)), Part.makeCylinder(2, 3, V(19, 3, 7))])
            .removeSplitter()
        )
        self.assertRight(Part.makeBox(30, 20, 10).cut(slot), self.rounded().cut(slot))

    def testRoundBossAcrossTheBand(self):
        # O5: its wall 1 mm from the edge. The boss's foot is an inner wire of the top face
        # Builds, unmeasured: the construction keeps the material under the boss's foot, which is
        # this oracle's boss extended to the bottom (notes/fillet-parity.md 2.2 in the ops
        # repository); Onshape's own result is not measured yet (ops#993 review, finding 1)
        boss = Part.makeBox(30, 20, 10).fuse(Part.makeCylinder(3, 4, V(15, 4, 10))).removeSplitter()
        extended = Part.makeCylinder(3, 14, V(15, 4, 0))
        self.assertRight(boss, self.rounded().fuse(extended).removeSplitter())

    def testHoleBreakingTheEdgeStillBuilds(self):
        # O1 with the hole through the front face: the edge's two pieces end at the hole's wall
        hole = Part.makeCylinder(3, 10, V(15, 2.5, 0))
        shape = Part.makeBox(30, 20, 10).cut(hole)
        self.assertEqual(len(front_top(shape)), 2)
        self.assertRight(shape, self.rounded().cut(hole))

    def testRibAcrossTheEdgeStillBuilds(self):
        # O7 and O8: a rib 5 or 1 high across the edge; the oracle has the rib to the bottom
        for height in (5, 1):
            with self.subTest(height=height):
                shape = (
                    Part.makeBox(30, 20, 10)
                    .fuse(Part.makeBox(4, 20, height, V(13, 0, 10)))
                    .removeSplitter()
                )
                rib = Part.makeBox(4, 20, 10 + height, V(13, 0, 0))
                self.assertRight(shape, self.rounded().fuse(rib).removeSplitter())

    def testCornersAndSpaceCurvesAreNotChecked(self):
        # 1.11: the D plate's top loop, a line meeting an arc at an angle (a corner: OCCT's torus
        # patch); 1.13: the pipe T's junction, a space curve between two cylinders (its round is a
        # B-spline). Both build
        plate = (
            Part.makeBox(20, 20, 4).fuse(Part.makeCylinder(12, 4, V(20, 10, 0))).removeSplitter()
        )

        def top(shape):
            return [e for e in shape.Edges if all(abs(v.Point.z - 4) < 1e-9 for v in e.Vertexes)]

        tee = (
            Part.makeCylinder(5, 30, V(0, 0, 0), V(1, 0, 0))
            .fuse(Part.makeCylinder(4, 15, V(15, 0, 0), V(0, 0, 1)))
            .removeSplitter()
        )

        def junction(shape):
            return [
                e
                for e in shape.Edges
                if e.Curve.TypeId not in ("Part::GeomLine", "Part::GeomCircle")
            ]

        self.assertTrue(junction(tee))
        for name, shape, edges in (("D plate", plate, top), ("pipe T", tee, junction)):
            with self.subTest(name=name):
                fillet = filleted_in_a_body(self.doc, shape, edges, 1)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertTrue(fillet.Shape.isValid())

    def testPartFilletAcrossAHole(self):
        # Part::Fillet with one radius builds the same (ops#993), near the edge too (ops#1216 D)
        hole = Part.makeCylinder(3, 10, V(15, 4, 0))
        shape = Part.makeBox(30, 20, 10).cut(hole)
        feature = InvalidDressUpTest.dressUp(self, "Fillet", shape, front_top(shape), [(2, 2)])
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertLess(symmetric_difference(feature.Shape, self.rounded().cut(hole)), 1e-6)
        hole = Part.makeCylinder(3, 10, V(15, 3.5, 0))
        shape = Part.makeBox(30, 20, 10).cut(hole)
        feature = InvalidDressUpTest.dressUp(self, "Fillet", shape, front_top(shape), [(2, 2)])
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertLess(symmetric_difference(feature.Shape, self.rounded().cut(hole)), 1e-6)

    def rimBlock(self, sink_y=None):
        # ops#932: the block 60 x 40 x 10 with its 4 vertical edges rounded r 6, and a countersink
        # (a cone r 4 at the top face to r 2 at depth 2, then a through hole r 2) whose axis is at
        # x 30, y sink_y
        block = Part.makeBox(60, 40, 10)
        block = block.makeFillet(6, [e for e in block.Edges if abs(e.BoundBox.ZLength - 10) < 1e-9])
        if sink_y is None:
            return block, None
        sink = (
            Part.makeCone(2, 4, 2, V(30, sink_y, 8))
            .fuse(Part.makeCylinder(2, 10, V(30, sink_y, 0)))
            .removeSplitter()
        )
        return block.cut(sink), sink

    @staticmethod
    def rim(shape):
        """The top face's outer loop: its 4 lines and 4 arcs at z 10 (an arc's centre of mass is
        2.18 from the sides; the countersink's circle, 5 or more)"""
        return [
            e
            for e in shape.Edges
            if all(abs(v.Point.z - 10) < 1e-9 for v in e.Vertexes)
            and min(abs(e.CenterOfMass.x), abs(e.CenterOfMass.x - 60), abs(e.CenterOfMass.y),
                    abs(e.CenterOfMass.y - 40)) < 3
        ]

    def testRimWithRoundedCornersAcrossACountersink(self):
        # The countersink's rim 1 mm from the long side: the rim round's band (2 wide) crosses it.
        # The picked loop runs round tangent corners, whose walls are tangent to the sides; the
        # check used to stop there and OCCT's B-spline bridge was kept (DSH front lid #14). The
        # exact construction builds the plain round cut by the countersink (ops#993)
        shape, sink = self.rimBlock(5)
        self.assertEqual(len(self.rim(shape)), 8)
        fillet = filleted_in_a_body(self.doc, shape, self.rim, 2)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        rounded, _ = self.rimBlock()
        right = rounded.makeFillet(2, self.rim(rounded)).cut(sink)
        kinds = {f.Surface.TypeId for f in fillet.Shape.Faces}
        self.assertNotIn("Part::GeomBSplineSurface", kinds)
        self.assertLess(symmetric_difference(fillet.Shape, right), 1e-6)

    def testRimWithRoundedCornersClearOfACountersinkBuilds(self):
        # The countersink's rim 6 mm from the side, clear of the band; and no countersink: the
        # rim round builds, analytic faces only, the plain block's round with the sink cut after
        rounded, _ = self.rimBlock()
        plain = rounded.makeFillet(2, self.rim(rounded))
        for sink_y in (None, 10):
            with self.subTest(sink_y=sink_y):
                shape, sink = self.rimBlock(sink_y)
                fillet = filleted_in_a_body(self.doc, shape, self.rim, 2)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                kinds = {f.Surface.TypeId for f in fillet.Shape.Faces}
                self.assertNotIn("Part::GeomBSplineSurface", kinds)
                right = plain if sink is None else plain.cut(sink)
                self.assertLess(symmetric_difference(fillet.Shape, right), 1e-6)

    @staticmethod
    def cornerPlate(small, sink=False):
        """ops#968: the plate 60 x 40 x 3, its vertical edges rounded r 5 but the one at x 0, y 40,
        rounded r small; with rimBlock()'s countersink at x 30, y 5 (its rim 1 mm from the front
        side, a cone r 4 at the top to r 2 at depth 2, then a through hole r 2)"""
        plate = Part.makeBox(60, 40, 3)
        vertical = [e for e in plate.Edges if abs(e.BoundBox.ZLength - 3) < 1e-9]
        corner = [e for e in vertical if e.BoundBox.XMax < 1e-9 and e.BoundBox.YMin > 40 - 1e-9]
        plate = plate.makeFillet(5, [e for e in vertical if not e.isSame(corner[0])])
        corner = [
            e
            for e in plate.Edges
            if e.BoundBox.XMax < 1e-9 and e.BoundBox.YMin > 40 - 1e-9 and e.BoundBox.ZLength > 1
        ]
        plate = plate.makeFillet(small, corner)
        if sink:
            plate = plate.cut(
                Part.makeCone(2, 4, 2, V(30, 5, 1))
                .fuse(Part.makeCylinder(2, 3, V(30, 5, 0)))
                .removeSplitter()
            )
        return plate

    @staticmethod
    def topRim(shape):
        """The top face's outer loop: its 4 lines and 4 arcs"""
        top = next(
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.BoundBox.ZMin - 3) < 1e-9
            and abs(f.BoundBox.ZMax - 3) < 1e-9
        )
        return list(top.OuterWire.Edges)

    def testRimWithACornerArcBelowTheRadiusBuilds(self):
        # ops#968 (NS88 Case Vial Well #74): the corner r 1 is convex and below the round's r 1.6,
        # so the ball's centre circle there would have a negative radius: OCCT's round over it is
        # a B-spline, and right, not a bridge. The top face is the outline offset inwards by 1.6,
        # where the small arc vanishes into a sharp corner: (60 - 2R)(40 - 2R) - 3(1 - pi/4)(5 - R)^2
        R = 1.6
        shape = self.cornerPlate(1)
        rim = self.topRim(shape)
        self.assertEqual(len(rim), 8)
        fillet = filleted_in_a_body(self.doc, shape, self.topRim, R)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        result = fillet.Shape
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), len(shape.Faces) + 8)
        top = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.BoundBox.ZMin - 3) < 1e-9
            and abs(f.BoundBox.ZMax - 3) < 1e-9
        ]
        self.assertEqual(len(top), 1)
        area = (60 - 2 * R) * (40 - 2 * R) - 3 * (1 - math.pi / 4) * (5 - R) ** 2
        self.assertAlmostEqual(top[0].Area, area, delta=1e-3)
        # A round removes material only
        self.assertLess(result.Volume, shape.Volume)
        self.assertAlmostEqual(result.common(shape).Volume, result.Volume, delta=1e-6)

    def testRimWithEveryArcAtOrAboveTheRadiusBuildsAsBefore(self):
        # ops#968's controls: the radius below the small arc (r 0.8), no small arc, and the arc
        # equal to the radius (a sphere): built, as before
        for small, R in ((1, 0.8), (5, 1.6), (1.6, 1.6)):
            with self.subTest(small=small, R=R):
                shape = self.cornerPlate(small)
                fillet = filleted_in_a_body(self.doc, shape, self.topRim, R)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertEqual(len(fillet.Shape.Faces), len(shape.Faces) + 8)
                self.assertNotIn(
                    "Part::GeomBSplineSurface", {f.Surface.TypeId for f in fillet.Shape.Faces}
                )

    def testRimWithEveryArcAtOrAboveTheRadiusAcrossACountersinkBuilds(self):
        # ops#968: the check still runs on a rim loop whose arcs are all at or above the radius,
        # the arc equal to it included: the round r 2's band crosses the countersink's rim, where
        # OCCT bridges it with a B-spline. As in rimBlock()'s case, the exact construction then
        # builds the plain round cut by the countersink (ops#993)
        sink = (
            Part.makeCone(2, 4, 2, V(30, 5, 1))
            .fuse(Part.makeCylinder(2, 3, V(30, 5, 0)))
            .removeSplitter()
        )
        for small in (5, 2):
            with self.subTest(small=small):
                shape = self.cornerPlate(small, sink=True)
                fillet = filleted_in_a_body(self.doc, shape, self.topRim, 2)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                kinds = {f.Surface.TypeId for f in fillet.Shape.Faces}
                self.assertNotIn("Part::GeomBSplineSurface", kinds)
                plain = self.cornerPlate(small)
                right = plain.makeFillet(2, self.topRim(plain)).cut(sink)
                self.assertLess(symmetric_difference(fillet.Shape, right), 1e-6)

    @staticmethod
    def pocketBlock(hole=False):
        """Review pr516-r3: the block 60 x 40 x 6 with a pocket 30 x 20 (x 15..45, y 10..30, floor
        z 2), its corners r 1; with a through hole r 1.5 in the floor at x 30, y 12.2, 0.7 from the
        pocket's front wall"""
        tool = Part.makeBox(30, 20, 5, V(15, 10, 2))
        tool = tool.makeFillet(1, [e for e in tool.Edges if abs(e.BoundBox.ZLength - 5) < 1e-9])
        block = Part.makeBox(60, 40, 6).cut(tool)
        if hole:
            block = block.cut(Part.makeCylinder(1.5, 2, V(30, 12.2, 0)))
        return block

    @staticmethod
    def floorRim(shape):
        """The pocket floor's outer loop: its 4 lines and 4 concave arcs"""
        floor = next(
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.BoundBox.ZMin - 2) < 1e-9
            and abs(f.BoundBox.ZMax - 2) < 1e-9
        )
        return list(floor.OuterWire.Edges)

    def testPocketFloorArcBelowTheRadiusBuilds(self):
        # ops#968 on the concave side: the floor's arcs r 1 are below the round's r 1.6, the ball
        # rolls on their axis side, and OCCT's round there is a B-spline. The floor is the pocket's
        # outline offset inwards by R, with sharp corners: (30 - 2R)(20 - 2R)
        R = 1.6
        shape = self.pocketBlock()
        self.assertEqual(len(self.floorRim(shape)), 8)
        fillet = filleted_in_a_body(self.doc, shape, self.floorRim, R)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        floor = [
            f
            for f in fillet.Shape.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.BoundBox.ZMin - 2) < 1e-9
            and abs(f.BoundBox.ZMax - 2) < 1e-9
        ]
        self.assertEqual(len(floor), 1)
        self.assertAlmostEqual(floor[0].Area, (30 - 2 * R) * (20 - 2 * R), delta=1e-3)
        # A concave round adds material only
        self.assertGreater(fillet.Shape.Volume, shape.Volume)
        self.assertAlmostEqual(fillet.Shape.common(shape).Volume, shape.Volume, delta=1e-6)

    def testPocketFloorArcBelowTheRadiusAcrossAHoleFails(self):
        # Review pr516-r3, PocketFloorSmallArcHole: the same round's band crosses the floor's hole,
        # far from the small arcs, and OCCT bridges it. The arcs' own B-spline rounds are excused,
        # the bridge is not: the fillet fails
        shape = self.pocketBlock(hole=True)
        self.assertEqual(len(self.floorRim(shape)), 8)
        fillet = filleted_in_a_body(self.doc, shape, self.floorRim, 1.6)
        self.assertFalse(fillet.isValid())
        status = fillet.getStatusString()
        self.assertTrue(
            status.startswith("The fillet's band crosses a hole or pocket on Face"), status
        )

    def testMixedRadiiAcrossACountersinkFails(self):
        # A Part::Fillet with the plate's top rim at rim_r (its arcs r 1.5) and a block's top edge
        # at block_r; the rim's band crosses a countersink 0.5 from the front side, where OCCT
        # bridges it. Review pr968pre-r1, MixedRadiusBridge (rim 1, block 2): the arcs are above
        # their own radius, and the larger radius elsewhere must not excuse them. Review
        # pr968pre-r2, P6 (rim 2, block 1.6): the arcs are below every radius, and only their own
        # rounds are excused, not the bridge far from them. The fillet fails in both
        base = Part.makeBox(60, 40, 3)
        base = base.makeFillet(1.5, [e for e in base.Edges if abs(e.BoundBox.ZLength - 3) < 1e-9])
        base = base.fuse(Part.makeBox(10, 10, 3, V(45, 25, 3))).removeSplitter()
        base = base.cut(
            Part.makeCone(2, 4, 2, V(30, 4.5, 1))
            .fuse(Part.makeCylinder(2, 3, V(30, 4.5, 0)))
            .removeSplitter()
        )
        for rim_r, block_r in ((1.0, 2.0), (2.0, 1.6)):
            with self.subTest(rim_r=rim_r, block_r=block_r):
                feature = self.doc.addObject("Part::Feature", "Base")
                feature.Shape = base
                shape = feature.Shape
                rim = self.topRim(shape)
                self.assertEqual(len(rim), 8)
                edges = []
                for i, e in enumerate(shape.Edges, 1):
                    b = e.BoundBox
                    if any(e.isSame(x) for x in rim):
                        edges.append((i, rim_r, rim_r))
                    elif (
                        abs(b.ZMin - 6) < 1e-6 and abs(b.ZMax - 6) < 1e-6 and abs(b.YMax - 25) < 1e-6
                    ):
                        edges.append((i, block_r, block_r))
                self.assertEqual(len(edges), 9)
                fillet = self.doc.addObject("Part::Fillet", "Fillet")
                fillet.Base = feature
                fillet.Edges = edges
                self.doc.recompute()
                self.assertFalse(fillet.isValid())
                status = fillet.getStatusString()
                self.assertTrue(
                    status.startswith("The fillet's band crosses a hole or pocket on Face"), status
                )

    @staticmethod
    def plateWithBlock(sink=False):
        """Review pr516-r4, T1: the plate 60 x 40 x 3, its vertical corners r 1.5, with a block
        30 x 20 x 12 on it (x 25..55, y 15..35); with a countersink (a cone r 2 at depth 2 to r 4 at
        the top, then a through hole r 2) at x 12, y 4.5, its rim 0.5 from the front side and 6.5
        and more from the corner arc at x 0, y 0"""
        base = Part.makeBox(60, 40, 3)
        base = base.makeFillet(1.5, [e for e in base.Edges if abs(e.BoundBox.ZLength - 3) < 1e-9])
        base = base.fuse(Part.makeBox(30, 20, 12, V(25, 15, 3))).removeSplitter()
        if sink:
            base = base.cut(
                Part.makeCone(2, 4, 2, V(12, 4.5, 1))
                .fuse(Part.makeCylinder(2, 3, V(12, 4.5, 0)))
                .removeSplitter()
            )
        return base

    def partFilletRimAndBlock(self, shape, rim_r, block_r):
        """A Part::Fillet of the plate's top rim at rim_r and the block's top front edge at block_r"""
        feature = self.doc.addObject("Part::Feature", "Base")
        feature.Shape = shape
        shape = feature.Shape
        rim = self.topRim(shape)
        self.assertEqual(len(rim), 8)
        edges = []
        for i, e in enumerate(shape.Edges, 1):
            b = e.BoundBox
            if any(e.isSame(x) for x in rim):
                edges.append((i, rim_r, rim_r))
            elif abs(b.ZMin - 15) < 1e-6 and abs(b.ZMax - 15) < 1e-6 and abs(b.YMax - 15) < 1e-6:
                edges.append((i, block_r, block_r))
        self.assertEqual(len(edges), 9)
        fillet = self.doc.addObject("Part::Fillet", "Fillet")
        fillet.Base = feature
        fillet.Edges = edges
        self.doc.recompute()
        return fillet

    def testMixedRadiiALargerRadiusElsewhereDoesNotWidenASmallArcsRound(self):
        # Review pr516-r4, PartFilletSmallArcFarRadiusSink: the rim r 2 (its arcs r 1.5, below it)
        # and the block's edge r 8. The round over each small arc is bounded by its own radius 2,
        # not by the block's reach (19.3), so OCCT's bridge over the countersink, 6.5 from the
        # arc, is no such round: the fillet fails. Without the countersink it builds, the block's
        # r 8 and r 1.6 alike (the arcs' rounds measured against their own r 2)
        fillet = self.partFilletRimAndBlock(self.plateWithBlock(sink=True), 2.0, 8.0)
        self.assertFalse(fillet.isValid())
        status = fillet.getStatusString()
        self.assertTrue(
            status.startswith("The fillet's band crosses a hole or pocket on Face"), status
        )
        for block_r in (8.0, 1.6):
            with self.subTest(block_r=block_r):
                fillet = self.partFilletRimAndBlock(self.plateWithBlock(), 2.0, block_r)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertTrue(fillet.Shape.isValid())

    @staticmethod
    def pocketBlockWithRidge(hole=False):
        """Review pr516-r4, T1: pocketBlock()'s pocket, with a ridge away from it: a prism
        (x 52..58, y 32..38) whose top edge at x 58 lies between a face at 60 degrees and a
        vertical one (a 30 degree edge); with a through hole r 1.5 in the floor at x 19.5, y 12.2,
        0.7 from the pocket's front wall and 2 and more from the corner arc ending at x 16, y 10"""
        top = 6 + 6 * math.sqrt(3)
        section = Part.makePolygon([V(52, 32, 6), V(58, 32, 6), V(58, 32, top), V(52, 32, 6)])
        prism = Part.Face(section).extrude(V(0, 6, 0))
        block = BridgedRecessTest.pocketBlock().fuse(prism).removeSplitter()
        if hole:
            block = block.cut(Part.makeCylinder(1.5, 2, V(19.5, 12.2, 0)))
        return block

    def floorRimAndRidge(self, shape):
        """The pocket floor's outer loop and the ridge's top edge"""
        top = 6 + 6 * math.sqrt(3)
        ridge = [
            e
            for e in shape.Edges
            if abs(e.BoundBox.ZMin - top) < 1e-9 and abs(e.BoundBox.ZMax - top) < 1e-9
        ]
        return self.floorRim(shape) + ridge

    def testASharpEdgeElsewhereDoesNotWidenASmallArcsRound(self):
        # Review pr516-r4, PocketFloorSmallArcRidgeHole: one radius 1.6 on the floor's rim (its
        # arcs r 1) and the ridge's 30 degree edge, whose reach is 4.86 R. The rounds over the
        # small arcs are bounded by their own corner, so OCCT's bridge over the hole is no such
        # round: the fillet fails. Without the hole it builds
        shape = self.pocketBlockWithRidge(hole=True)
        self.assertEqual(len(self.floorRimAndRidge(shape)), 9)
        fillet = filleted_in_a_body(self.doc, shape, self.floorRimAndRidge, 1.6)
        self.assertFalse(fillet.isValid())
        status = fillet.getStatusString()
        self.assertTrue(
            status.startswith("The fillet's band crosses a hole or pocket on Face"), status
        )
        shape = self.pocketBlockWithRidge()
        fillet = filleted_in_a_body(self.doc, shape, self.floorRimAndRidge, 1.6)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertTrue(fillet.Shape.isValid())

    def testASmallArcAtASharpCornerBuilds(self):
        # Review pr516-r4, T2: the 30-60-90 plate, its legs 40 and 40 tan 30 deg, 3 thick, its
        # vertical corners r 0.3, its top rim rounded r 1.6. The round over the small arc at the
        # 30 degree corner reaches sqrt(((R - r) / tan 15 deg)^2 + R^2) = 5.11 from it, beyond the
        # rim's reach (2.414 R): its own corner bounds it, and the fillet builds. The top face is
        # the triangle offset inwards by R, with sharp corners: the triangle scaled about its
        # incentre by (rho - R) / rho, rho its inradius
        R = 1.6
        b = 40 * math.tan(math.pi / 6)
        plate = Part.Face(Part.makePolygon([V(0, 0, 0), V(40, 0, 0), V(0, b, 0), V(0, 0, 0)]))
        plate = plate.extrude(V(0, 0, 3))
        plate = plate.makeFillet(
            0.3, [e for e in plate.Edges if abs(e.BoundBox.ZLength - 3) < 1e-9]
        )
        self.assertEqual(len(self.topRim(plate)), 6)
        fillet = filleted_in_a_body(self.doc, plate, self.topRim, R)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        result = fillet.Shape
        self.assertTrue(result.isValid())
        top = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.BoundBox.ZMin - 3) < 1e-9
            and abs(f.BoundBox.ZMax - 3) < 1e-9
        ]
        self.assertEqual(len(top), 1)
        c = math.hypot(40, b)
        rho = (40 + b - c) / 2
        self.assertAlmostEqual(top[0].Area, 40 * b / 2 * ((rho - R) / rho) ** 2, delta=1e-3)
        # A round removes material only
        self.assertLess(result.Volume, plate.Volume)
        self.assertAlmostEqual(result.common(plate).Volume, result.Volume, delta=1e-6)

    def testBandOffOntoARoundAnotherPickBordersIsNotARecess(self):
        # Review pri931-r3, SplitRoundSelection: the block 40 x 20 x 5, its bottom front edge
        # rounded r 4, a groove x 20..22, z 0..2 through that round. The top front edge's band
        # (r 1.5) runs off its front wall onto the round; the groove walls' arcs on the round are
        # picked too. Their faces are faces of chain edges, but not of edges meeting the top
        # front edge, so the band still leaves the chain there: no hole is crossed, and the
        # round builds with one arc picked or both, as before ops#932
        block = Part.makeBox(40, 20, 5)
        block = block.makeFillet(
            4, [e for e in block.Edges if abs(e.BoundBox.YMax) < 1e-9 and abs(e.BoundBox.ZMax) < 1e-9]
        )
        block = block.cut(Part.makeBox(2, 20, 2, V(20, 0, 0))).removeSplitter()
        for walls in ((20.0,), (20.0, 22.0)):
            with self.subTest(walls=walls):

                def picked(shape, walls=walls):
                    edges = []
                    for e in shape.Edges:
                        b = e.BoundBox
                        top = abs(b.YMax) < 1e-9 and abs(b.ZMin - 5) < 1e-9 and b.XLength > 30
                        arc = (
                            b.XLength < 1e-9
                            and any(abs(b.XMin - x) < 1e-9 for x in walls)
                            and isinstance(e.Curve, Part.Circle)
                        )
                        if top or arc:
                            edges.append(e)
                    return edges

                self.assertEqual(len(picked(block)), 1 + len(walls))
                fillet = filleted_in_a_body(self.doc, block, picked, 1.5)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertEqual(len(fillet.Shape.Solids), 1)


class RimAcrossCountersinkTest(unittest.TestCase):
    """A rim round whose band crosses countersinks (ops#993; DSH lids, notes/rim-band-countersink-993.md
    in the ops repository): a plate 10 thick whose vertical edges are rounded r 6, its top rim (lines
    and arcs, tangent) rounded r 1.5875, and a countersink (a cone r 4 at the top face to r 2 at
    depth 2, then a hole r 2 through) whose rim lies 1.25 from a side, so the band overlaps it by
    0.3375. OCCT bridges the bite with B-spline patches; Onshape's result is the plain plate's
    round with the countersink cut afterwards, which the exact construction builds. The bite lies
    within one line's round (mid-side), or runs across the junction of a side's line and a corner's
    arc (the lid's case, where 1.0.4 kept OCCT's bridge silently).
    """

    radius = 1.5875
    rectangle = [V(0, 0, 0), V(60, 0, 0), V(60, 40, 0), V(0, 40, 0)]
    # An L plate: one reflex corner, its arc concave
    ell = [V(0, 0, 0), V(60, 0, 0), V(60, 20, 0), V(30, 20, 0), V(30, 40, 0), V(0, 40, 0)]

    setUp = InvalidDressUpTest.setUp
    tearDown = InvalidDressUpTest.tearDown

    @staticmethod
    def plate(points):
        solid = Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, 0, 10))
        return solid.makeFillet(6, [e for e in solid.Edges if abs(e.BoundBox.ZLength - 10) < 1e-9])

    @staticmethod
    def sink(x):
        # Its rim (r 4) 1.25 from the side y = 0
        y = 5.25
        return (
            Part.makeCone(2, 4, 2, V(x, y, 8))
            .fuse(Part.makeCylinder(2, 12, V(x, y, -1)))
            .removeSplitter()
        )

    @staticmethod
    def rim(shape):
        """The top face's outer loop: its lines and the corners' arcs r 6 at z 10"""
        return [
            e
            for e in shape.Edges
            if all(abs(v.Point.z - 10) < 1e-9 for v in e.Vertexes)
            and (e.Curve.TypeId == "Part::GeomLine" or abs(e.Curve.Radius - 6) < 1e-9)
        ]

    def cases(self):
        # The corner arc at (60, 0) starts at x 54 on y 0: the sink at x 53 bites across it
        for name, points in (("rectangle", self.rectangle), ("L plate", self.ell)):
            for where, x in (("mid-side", 15.0), ("junction", 53.0)):
                yield "%s, %s" % (name, where), points, x

    def expected(self, points, x):
        plain = self.plate(points)
        return plain.makeFillet(self.radius, self.rim(plain)).cut(self.sink(x)).removeSplitter()

    def assertOnshapes(self, result, right):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertNotIn("Part::GeomBSplineSurface", {f.Surface.TypeId for f in result.Faces})
        self.assertLess(symmetric_difference(result, right), 1e-6)
        refined = result.removeSplitter()
        self.assertEqual(len(refined.Faces), len(right.Faces))
        self.assertEqual(len(refined.Edges), len(right.Edges))

    def testMakeFilletFromPython(self):
        # Part's makeFillet from Python runs no bridge check. Mid-side, OCCT's stretch over the
        # bite was recognised and could not be made exact with OCCT's topology, which raised (the
        # lid's other edge order): the exact construction builds it now. Across a junction OCCT's
        # bridge isn't recognised and is returned as it is (extra material, B-spline faces; debt,
        # as before ops#993): the features check it
        for name, points, x in self.cases():
            with self.subTest(case=name):
                shape = self.plate(points).cut(self.sink(x))
                result = shape.makeFillet(self.radius, self.rim(shape))
                if "junction" in name:
                    self.assertIn(
                        "Part::GeomBSplineSurface", {f.Surface.TypeId for f in result.Faces}
                    )
                    self.assertGreater(result.Volume - self.expected(points, x).Volume, 1e-3)
                else:
                    self.assertOnshapes(result, self.expected(points, x))

    def testRimRoundAcrossACountersinkInABody(self):
        for name, points, x in self.cases():
            with self.subTest(case=name):
                shape = self.plate(points).cut(self.sink(x))
                self.assertEqual(len(self.rim(shape)), len(points) * 2)
                fillet = filleted_in_a_body(self.doc, shape, self.rim, self.radius)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertOnshapes(fillet.Shape, self.expected(points, x))

    def testRimPickedByOneEdge(self):
        # One line of the rim picked: tangent propagation carries the round round the loop, and
        # the construction rounds the whole loop as OCCT's contour has it
        shape = self.plate(self.rectangle).cut(self.sink(53.0))

        def one(s):
            return [
                e
                for e in self.rim(s)
                if e.Curve.TypeId == "Part::GeomLine" and abs(e.BoundBox.YMax - 40) < 1e-9
            ]

        self.assertEqual(len(one(shape)), 1)
        fillet = filleted_in_a_body(self.doc, shape, one, self.radius)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertOnshapes(fillet.Shape, self.expected(self.rectangle, 53.0))

    def testPartFilletAcrossACountersink(self):
        # Part::Fillet with one radius on every edge, the same
        shape = self.plate(self.ell).cut(self.sink(53.0))
        edges = self.rim(shape)
        feature = InvalidDressUpTest.dressUp(
            self, "Fillet", shape, edges, [(self.radius, self.radius)] * len(edges)
        )
        self.assertTrue(feature.isValid(), feature.getStatusString())
        self.assertOnshapes(feature.Shape, self.expected(self.ell, 53.0))

    def testPartFilletOfTwoRadiiStillFails(self):
        # Two radii: the construction takes one, and the bridge stays an error
        shape = self.plate(self.rectangle).cut(self.sink(15.0))
        edges = self.rim(shape)
        sizes = [(self.radius, self.radius)] * len(edges)
        other = next(
            i
            for i, e in enumerate(edges)
            if e.Curve.TypeId == "Part::GeomLine" and abs(e.BoundBox.YMax - 40) < 1e-9
        )
        sizes[other] = (1.0, 1.0)
        feature = InvalidDressUpTest.dressUp(self, "Fillet", shape, edges, sizes)
        self.assertFalse(feature.isValid())
        self.assertTrue(
            feature.getStatusString().startswith(
                "The fillet's band crosses a hole or pocket on Face"
            ),
            feature.getStatusString(),
        )


def tolerances(shape):
    return [s.Tolerance for s in shape.Vertexes + shape.Edges + shape.Faces]


class BaseToleranceTest(unittest.TestCase):
    """OCCT's fillet and chamfer maker raises its input's tolerances in place, to 1e-4 at the
    vertices where a round or chamfer ends against a wall, and a Part::Fillet's or Part::Chamfer's
    input shares its TShapes with the base feature's stored Shape. The maker runs on a copy: the
    base keeps its own tolerances, and the result those the maker raised (ops#345).
    """

    def setUp(self):
        self.doc = FreeCAD.newDocument("BaseToleranceTest")

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)

    def base(self, placement=None):
        rib, _ = rib_against_wall()
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = rib
        if placement:
            base.Placement = placement
        self.doc.recompute()
        self.assertLess(max(tolerances(base.Shape)), 1e-6)
        return base

    def dressUp(self, kind, base, sizes):
        feature = self.doc.addObject("Part::" + kind, kind)
        feature.Base = base
        # The rib's top edges found where it was built, a placed Base's included
        unplaced = base.Shape.copy()
        unplaced.Placement = FreeCAD.Placement()
        indices = [
            next(i for i, e in enumerate(unplaced.Edges, 1) if e.isSame(edge))
            for edge in top_edges(unplaced)
        ]
        feature.Edges = [(i, s, s) for i, s in zip(indices, sizes)]
        self.doc.recompute()
        self.assertTrue(feature.isValid(), feature.getStatusString())
        return feature

    def testBaseKeepsItsTolerances(self):
        # The rib's two top edges just under the limit and below it, with one size (makeFillet's
        # and makeChamfer's path) and a size per edge (OCCT's maker in the feature)
        for kind in ("Chamfer", "Fillet"):
            for sizes in ([2 - 1e-5] * 2, [1.5] * 2, [2 - 1e-5, 2 - 2e-5]):
                with self.subTest(kind=kind, sizes=sizes):
                    base = self.base()
                    before = tolerances(base.Shape)
                    feature = self.dressUp(kind, base, sizes)
                    self.assertEqual(tolerances(base.Shape), before)
                    self.assertGreater(max(tolerances(feature.Shape)), 1e-5)

    def testPlacedBaseKeepsItsTolerances(self):
        # A Base with a placement: the selected edges are found in the copy of the placed shape,
        # and the result lies where the base does (PR 318 review, low 3)
        placement = FreeCAD.Placement(
            FreeCAD.Vector(7, -3, 2), FreeCAD.Rotation(FreeCAD.Vector(1, 2, 3), 35)
        )
        for kind in ("Chamfer", "Fillet"):
            for sizes in ([2 - 1e-5] * 2, [2 - 1e-5, 2 - 2e-5]):
                with self.subTest(kind=kind, sizes=sizes):
                    base = self.base(placement)
                    before = tolerances(base.Shape)
                    feature = self.dressUp(kind, base, sizes)
                    self.assertEqual(tolerances(base.Shape), before)
                    unplaced = self.dressUp(kind, self.base(), sizes)
                    self.assertAlmostEqual(feature.Shape.Volume, unplaced.Shape.Volume, places=9)
                    moved = unplaced.Shape.copy()
                    moved.Placement = placement.multiply(moved.Placement)
                    # A dress-up's shape is a compound of the one solid
                    self.assertAlmostEqual(
                        feature.Shape.Solids[0].CenterOfMass.distanceToPoint(
                            moved.Solids[0].CenterOfMass
                        ),
                        0,
                        places=7,
                    )

    def testSecondDressUpOnTheSameBase(self):
        # A second chamfer on the same base starts from the base's own tolerances, as the first
        # did: the check for merged faces takes its thresholds from them (PR 314 review, item 2)
        base = self.base()
        before = tolerances(base.Shape)
        first = self.dressUp("Chamfer", base, [2 - 1e-5] * 2)
        self.assertEqual(tolerances(base.Shape), before)
        second = self.dressUp("Chamfer", base, [2 - 1e-5] * 2)
        self.assertEqual(tolerances(base.Shape), before)
        self.assertEqual(tolerances(second.Shape), tolerances(first.Shape))


def finned_block(spline_back):
    """FilletFallbackTest's fin cube (a square face hanging inward at 45 degrees from the front
    bottom edge: invalid) made from the yz-profile extruded 10 along x, its back side a line or a
    B-spline through (y, z) = (11, 5), the same topology either way. Returns (the solid without the
    fin, the finned shape) (PR review r1, T1)"""
    if spline_back:
        curve = Part.BSplineCurve()
        curve.interpolate([V(0, 10, 0), V(0, 11, 5), V(0, 10, 10)])
        back = curve.toShape()
    else:
        back = Part.makeLine(V(0, 10, 0), V(0, 10, 10))
    wire = Part.Wire(
        [
            Part.makeLine(V(0, 0, 0), V(0, 10, 0)),
            back,
            Part.makeLine(V(0, 10, 10), V(0, 0, 10)),
            Part.makeLine(V(0, 0, 10), V(0, 0, 0)),
        ]
    )
    solid = Part.Solid(Part.Shell(Part.Face(wire).extrude(V(10, 0, 0)).Faces))
    if solid.Volume < 0:
        solid.reverse()
    hinge = next(
        e
        for e in solid.Edges
        if all(abs(v.Point.y) < 1e-9 and abs(v.Point.z) < 1e-9 for v in e.Vertexes)
    )
    fin = Part.Face(
        Part.Wire(
            [
                hinge,
                Part.makeLine(V(10, 0, 0), V(10, 5, 5)),
                Part.makeLine(V(10, 5, 5), V(0, 5, 5)),
                Part.makeLine(V(0, 5, 5), V(0, 0, 0)),
            ]
        )
    )
    bottom = next(
        f for f in solid.Faces if isinstance(f.Surface, Part.Plane) and abs(f.BoundBox.ZMax) < 1e-9
    )
    new_bottom = Part.Face(bottom.Surface, bottom.OuterWire)
    if bottom.Orientation == "Reversed":
        new_bottom = new_bottom.reversed()
    return solid, solid.replaceShape([(bottom, Part.Compound([new_bottom, fin]))])


def hexagonal_prism_with_pockets():
    """A hexagonal prism (circumradius 40, 20 high: its vertical edges are 120 degree corners), with
    a pocket 0.4 deep in each side face at the vertex (40, 0), 22.5 to 24.5 from its edge along the
    face, z 5 to 15. Returns the shape, the vertex's edge, and the two faces' directions from it
    (PR review r1, T2)"""
    corners = [
        V(40 * math.cos(math.radians(60 * k)), 40 * math.sin(math.radians(60 * k)), 0)
        for k in range(6)
    ]
    prism = Part.Face(Part.makePolygon(corners + [corners[0]])).extrude(V(0, 0, 20))
    corner = V(40, 0, 0)
    sides = []
    for sign in (1, -1):
        along = V(-0.5, sign * math.sqrt(3) / 2, 0)
        outward = V(math.sqrt(3) / 2, sign * 0.5, 0)
        sides.append(along)
        a = corner + along * 22.5 + V(0, 0, 5)
        b = corner + along * 24.5 + V(0, 0, 5)
        inward = outward * -0.4
        quad = [a + outward, b + outward, b + inward, a + inward]
        prism = prism.cut(Part.Face(Part.makePolygon(quad + [quad[0]])).extrude(V(0, 0, 10)))
    edge = next(
        e
        for e in prism.Edges
        if all(abs(v.Point.x - 40) < 1e-9 and abs(v.Point.y) < 1e-9 for v in e.Vertexes)
    )
    return prism, edge, sides


class DressUpCheckLimitsTest(unittest.TestCase):
    """What the result checks of ops#603 and ops#604 leave alone (PR review r1): a repaired result
    (its geometry copied) whose base has a B-spline face away from the round, and a distance-angle
    chamfer on an obtuse edge, whose far side lies beyond any reach taken from its size alone.
    """

    setUp = InvalidDressUpTest.setUp
    tearDown = InvalidDressUpTest.tearDown

    def testRepairedResultBesideASplineFace(self):
        # T1: the fin cube's repair copies the geometry, so no result face shares a base surface;
        # the B-spline back side is no bridge
        plain, finned = finned_block(True)
        fillet = filleted_in_a_body(self.doc, finned, front_top, 1)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        right = plain.makeFillet(1, front_top(plain))
        self.assertLess(symmetric_difference(fillet.Shape, right), 1e-6)

    def testDistanceAngleChamferOnAnObtuseEdge(self):
        # T2: Size 10, Angle 45 on the 120 degree edge: 10 along one face and
        # 10 sin 45 / sin 165 = 27.32 along the other, which removes that face's pocket whole
        shape, edge, sides = hexagonal_prism_with_pockets()
        base = self.doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        self.doc.recompute()
        stored = base.Shape
        name = next(
            "Edge%d" % i
            for i, e in enumerate(stored.Edges, 1)
            if all(abs(v.Point.x - 40) < 1e-9 and abs(v.Point.y) < 1e-9 for v in e.Vertexes)
        )
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (body.BaseFeature, [name])
        chamfer.ChamferType = "Distance and Angle"
        chamfer.Size = 10
        chamfer.Angle = 45
        self.doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        far = 10 * math.sin(math.radians(45)) / math.sin(math.radians(165))
        corner = V(40, 0, -1)
        rights = []
        for one, other in ((sides[0], sides[1]), (sides[1], sides[0])):
            points = [corner, corner + one * 10, corner + other * far]
            wedge = Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, 0, 22))
            rights.append(shape.cut(wedge))
        self.assertLess(min(symmetric_difference(chamfer.Shape, right) for right in rights), 1e-6)


def plate_with_holes(size, centres, radius=1.45):
    """A plate of the given size at the origin, with through holes of the radius at the centres
    (x, y), and the holes' top rims"""
    length, width, thickness = size
    plate = Part.makeBox(length, width, thickness)
    for x, y in centres:
        plate = plate.cut(Part.makeCylinder(radius, thickness + 2, V(x, y, -1)))
    rims = [
        e
        for e in plate.Edges
        if e.Curve.TypeId == "Part::GeomCircle"
        and abs(e.Curve.Radius - radius) < 1e-9
        and abs(e.Curve.Center.z - thickness) < 1e-9
    ]
    return plate, rims


def wall_on_base():
    """A base 20 x 10 x 2 with a wall 1.5 wide and 6 tall on it (x 0..20, y 4.25..5.75, z 2..8),
    and the wall's top edge at y 4.25"""
    wall = Part.makeBox(20, 10, 2).fuse(Part.makeBox(20, 1.5, 6, V(0, 4.25, 2))).removeSplitter()
    return wall, [edge_between(wall, (0, 4.25, 8), (20, 4.25, 8))]


class OverflowTest(unittest.TestCase):
    """Fillets and chamfers past their faces, and bands that meet or overlap (ops#640, S3).

    Onshape builds them all: the result is the base minus the union of the full section tools,
    trimmed by the base's own faces (notes/onshape-facts.md KP1, KP3, K2A-K2E in the ops repository).
    The expected volumes and face counts are Onshape's; the closed forms are given where they are
    short. OCCT 8.0.1 refuses most of these, and so did the exact construction before S3.
    """

    def assertBuilt(self, shape, volume, faces=None):
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=2e-3)
        if faces is not None:
            self.assertEqual(len(shape.Faces), faces)

    def dressUp(self, kind, shape, size, edges):
        if kind == "Fillet":
            return shape.makeFillet(size, edges)
        return shape.makeChamfer(size, edges)

    def testRimsWhoseBandsMeetOrOverlap(self):
        # K2A, KP2: two holes 6 apart, 3.1 of land between the rims: the bands meet at 1.55
        plate, rims = plate_with_holes((30, 20, 5), [(12, 10), (18, 10)])
        for kind, size, volume in (
            ("Chamfer", 1.55, 2904.260),
            ("Chamfer", 1.5501, 2904.256),
            ("Chamfer", 1.56, 2903.825),
            ("Chamfer", 2.0, 2881.118),
            ("Fillet", 1.55, 2922.310),
            ("Fillet", 1.57, 2921.9784),  # oracle 9
            ("Fillet", 1.6, 2921.4703),
        ):
            with self.subTest(kind=kind, size=size):
                self.assertBuilt(self.dressUp(kind, plate, size, rims), volume, 10)

    def testRimsWhoseTipVerticesHaveRaisedTolerances(self):
        # ops#669: two rims' rounds meet the top face nearly tangentially at their lens's tips;
        # OCCT 8.0.1's cut leaves vertices of tolerance up to 4e-5 there, the faces' pcurve loops
        # open by that much, and the integrated volume is up to 1.3e-4 of the tool off: more than
        # 1e-6 of it (macOS refused K2A's fillet 1.6 so; on Windows these). The volumes: the plate
        # less the two rounds (Pappus) plus their lens (quadrature)
        for gap, size, volume in (
            (6.0, 1.62, 2921.1248),
            (6.0, 1.625, 2921.0376),
            (5.9, 1.54, 2922.4743),
            (5.9, 1.545, 2922.3925),
            (5.9, 1.565, 2922.0619),
            (5.8, 1.5, 2923.1168),
            (5.8, 1.505, 2923.0377),
        ):
            with self.subTest(gap=gap, size=size):
                plate, rims = plate_with_holes(
                    (30, 20, 5), [(15 - gap / 2, 10), (15 + gap / 2, 10)]
                )
                self.assertBuilt(plate.makeFillet(size, rims), volume, 10)

    def testRimsAtTwentyTimesWhoseLensIsBelowTheVolumesNoise(self):
        # ops#669: K2A's fillet 1.6 at 20x (holes r 29, 120 apart, fillet 32). The raised tolerances
        # (3.2e-4) put the integrated volume 0.099 off the closed form, and the lens the rounds share
        # is 0.105: the volume check can't tell a lens left from a lens removed (the construction
        # checks it by points). The shape is right: the material in a box around the lens is the
        # analytic 3105.6097 (midpoint quadrature of the material's height over x, y; 4000 x 4000
        # and 2000 x 2000 agree to 2e-7), and nothing of the lens is left
        plate, rims = plate_with_holes((600, 400, 100), [(240, 200), (360, 200)], 29)
        shape = plate.makeFillet(32, rims)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(len(shape.Faces), 10)
        # The plate less the two rounds (Pappus) plus the lens, to the measurement's noise: the
        # adaptive readout (SC7, ops#640) reads 0.28 under (1.2e-8), the default was 0.099 off
        self.assertAlmostEqual(shape.Volume, 23371762.554, delta=0.4)
        half = math.sqrt(61**2 - 58.6**2) + 0.4  # the lens's half length (to x 301.4), plus 0.4
        box = Part.makeBox(2.8, 2 * half, 32, V(298.6, 200 - half, 68))
        self.assertAlmostEqual(shape.common(box).Volume, 3105.6097, delta=0.01)
        # Points inside the lens (removed by both rounds; it is 0.0156 thick at its middle, x 300,
        # y 200, and ends 11 to either side): outside the result
        for x, y, z in ((300, 200, 99.995), (300, 198, 99.995), (300.3, 200, 99.995)):
            self.assertFalse(shape.isInside(V(x, y, z), 1e-6, True), (x, y, z))

    def testRimsWhoseRoundsBarelyOverlapFail(self):
        # Debt (ops#640): Onshape builds K2A's fillet 1.56 (2922.145). Where two rounds overlap by
        # less than about 0.02, each is within 1e-5 of the plate's top in the lens they share, and
        # OCCT 8.0.1's cut leaves a piece of the second tool's top face: the construction refuses
        plate, rims = plate_with_holes((30, 20, 5), [(12, 10), (18, 10)])
        with self.assertRaises(Part.OCCError):
            plate.makeFillet(1.56, rims)

    def testRimPastTheLandToASide(self):
        # KP1, K2B: a hole 1.55 from the plate's side: the band runs onto the side face
        plate, rims = plate_with_holes((20, 20, 5), [(3, 10)])
        for size, volume in ((1.56, 1951.913), (1.6, 1951.024)):
            with self.subTest(size=size):
                self.assertBuilt(self.dressUp("Chamfer", plate, size, rims), volume, 8)
        plate, rims = plate_with_holes((30, 20, 5), [(3, 10)])
        self.assertBuilt(self.dressUp("Chamfer", plate, 2.0, rims), 2940.559, 8)
        # OCCT builds this one itself, with a B-spline patch where the round meets the side: 10
        # faces against Onshape's 8, the same volume
        self.assertBuilt(self.dressUp("Fillet", plate, 1.6, rims), 2960.735)

    def testRimThroughAThinPlate(self):
        # K2C: a chamfer deeper than the plate consumes the hole's wall
        plate, rims = plate_with_holes((20, 20, 1.55), [(10, 10)])
        for size, volume in ((1.6, 593.823), (2.0, 584.181)):
            with self.subTest(size=size):
                self.assertBuilt(self.dressUp("Chamfer", plate, size, rims), volume, 7)

    def testWallTopPastItsWidth(self):
        # K2D: the top consumed, the band clipped by the far side (the base is 580; the chamfer
        # removes 20 (w^2 / 2 - (w - 1.5)^2 / 2))
        wall, edges = wall_on_base()
        for kind, size, volume in (
            ("Chamfer", 2.0, 580 - 20 * (2 - 0.5**2 / 2)),
            ("Chamfer", 3.0, 580 - 20 * (4.5 - 1.5**2 / 2)),
            ("Fillet", 2.0, 563.042),
        ):
            with self.subTest(kind=kind, size=size):
                self.assertBuilt(self.dressUp(kind, wall, size, edges), volume, 10)

    def testRoundsJustPastTheLimit(self):
        # The two long top edges of a box 30 x 4 x 20 rounded past half its width (the rounds
        # overlap), and one rounded past the whole width (KP3): 30 times the section's area
        box = Part.makeBox(30, 4, 20)
        edges = top_edges(box)
        for size, count in ((2.1, 2), (2.01, 2), (4.01, 1)):
            with self.subTest(size=size, edges=count):
                # One round's width at depth r (1 - cos t) is r (1 - sin t), t from 0 to pi / 2
                def section(t):
                    width = min(4.0, count * size * (1 - math.sin(t)))
                    return width * size * math.sin(t)

                kink = math.asin(max(0.0, 1 - 4.0 / count / size))
                area = gauss_legendre(section, 0, kink, 64) + gauss_legendre(section, kink, math.pi / 2, 64)
                self.assertBuilt(box.makeFillet(size, edges[:count]), 2400 - 30 * area, 7 if count == 2 else 6)

    def testOverlongFullChamfers(self):
        # Chamfers just past a full round of a stadium plate 4 thick and a disk 2 thick: the
        # two chamfers of a side face meet in a ridge. Removed: the straight sides' length times
        # the section, and the section about the arcs' axis (Pappus, by quadrature in u, the
        # distance in from the side)
        for model, size, thickness, straight, radius in ((stadium_plate, 2.0002, 4, 40, 5), (disk, 1.00001, 2, 0, 10)):
            with self.subTest(model=model.__name__):
                shape, edges = model()
                width = lambda u: min(thickness, 2 * (size - u))
                kink = size - thickness / 2
                removed = sum(
                    gauss_legendre(lambda u: (straight + 2 * math.pi * (radius - u)) * width(u), a, b, 32)
                    for a, b in ((0, kink), (kink, size))
                )
                self.assertBuilt(shape.makeChamfer(size, edges), shape.Volume - removed, 10 if straight else 4)

    def testEdgePastItsFace(self):
        # KP3: a box 10 x 10 x 2, a top edge rounded past the face's height
        box = Part.makeBox(10, 10, 2)
        edge = [edge_between(box, (0, 0, 2), (10, 0, 2))]
        self.assertBuilt(self.dressUp("Fillet", box, 2.1, edge), 190.537, 6)

    def testTwoBandsOverlappingOnOneFace(self):
        # K2E: both edges of a face 10 high: the chamfers meet in a ridge,
        # 20 (2 w^2 / 2 - (2 w - 10)^2 / 4)
        box = Part.makeBox(20, 20, 10)
        edges = [edge_between(box, (0, 0, 10), (20, 0, 10)), edge_between(box, (0, 0, 0), (20, 0, 0))]
        for size in (5.5, 6):
            with self.subTest(size=size):
                removed = 20 * (size**2 - (2 * size - 10) ** 2 / 4)
                self.assertBuilt(self.dressUp("Chamfer", box, size, edges), 4000 - removed, 7)
        for size, volume in ((5.5, 3740.483), (6, 3692.089)):
            with self.subTest(size=size):
                self.assertBuilt(self.dressUp("Fillet", box, size, edges), volume, 7)

    def testPastAConcaveEdgeTheWallGrows(self):
        # Q-LEDGE S1-S5 (oracle 12, notes/onshape-facts.md LD1-LD3): a step, top z 10 over y 4..10,
        # wall y 4 down to z 10 - h, ledge z 10 - h; the top's edge above the wall dressed up 1.0.
        # Past h the strip runs onto the ledge, and Onshape trims the dress-up by the ledge's plane:
        # the ledge grows under it, F stays 8. Volumes are Onshape's
        for case, h, kind, volume, ledge in (
            ("S1", 0.963, "Chamfer", 1912.97369, 4.037),
            ("S2", 0.5, "Chamfer", 1952.50000, 4.5),
            ("S3", 0.963, "Fillet", 1918.66813, 5 - math.sqrt(1 - 0.037**2)),
            ("S4", 0.5, "Fillet", 1956.14185, 5 - math.sqrt(0.75)),
            ("S5", 1.0, "Chamfer", 1910.00000, 4.0),
        ):
            with self.subTest(case=case):
                base = Part.makeBox(20, 10, 10).cut(Part.makeBox(22, 5, h + 1, V(-1, -1, 10 - h)))
                shape = self.dressUp(kind, base, 1.0, [edge_between(base, (0, 4, 10), (20, 4, 10))])
                self.assertBuilt(shape, volume, 8)
                self.assertAlmostEqual(shape.Volume, volume, delta=1e-5)
                floor = [f for f in shape.Faces if abs(f.BoundBox.ZMin - (10 - h)) < 1e-9
                         and f.BoundBox.ZLength < 1e-9]
                self.assertEqual(len(floor), 1)
                self.assertAlmostEqual(floor[0].BoundBox.YMax, ledge, delta=1e-6)

    def testAnArcAcrossItsCirclesSeamGetsOneRound(self):
        # Case Base #105's R 1 arcs rounded at r 1 (ops#640): a plate 10 x 10 x 1 with the corner at (10, 10)
        # rounded R 1, its top edges along x 10, the arc and y 10 rounded 1.0 (at the limit: the plate is 1
        # thick, so OCCT refuses). The arc's round is an octant of a sphere. Where the arc lies across its
        # circle's seam (the circle's X axis at 45 or 60 degrees: the arc runs 5.5..7.07), the round came in
        # two faces, split at the sphere's seam: F 8. On #105's body OCCT's cut by such a tool left an invalid
        # face. One face wherever the seam is: F 7. The volume: the plate less two prisms 9 long and the
        # quarter cylinder less the octant, pi / 4 - pi / 6
        for seam in (0.0, math.pi / 4, math.pi / 3, -math.pi / 2):
            with self.subTest(seam=seam):
                circle = Part.Circle(V(9, 9, 0), V(0, 0, 1), 1)
                circle.AngleXU = seam
                arc = Part.ArcOfCircle(circle, -seam, math.pi / 2 - seam).toShape()
                corners = [V(9, 10, 0), V(0, 10, 0), V(0, 0, 0), V(10, 0, 0), V(10, 9, 0)]
                lines = [Part.makeLine(a, b) for a, b in zip(corners, corners[1:])]
                base = Part.Face(Part.Wire([arc] + lines)).extrude(V(0, 0, 1))
                edges = [
                    edge_between(base, (10, 0, 1), (10, 9, 1)),
                    edge_between(base, (10, 9, 1), (9, 10, 1)),
                    edge_between(base, (9, 10, 1), (0, 10, 1)),
                ]
                shape = self.dressUp("Fillet", base, 1.0, edges)
                volume = 100 - (1 - math.pi / 4) - 18 * (1 - math.pi / 4) - math.pi / 12
                self.assertBuilt(shape, volume, 7)
                self.assertAlmostEqual(shape.Volume, volume, delta=1e-5)
                self.assertEqual(len([f for f in shape.Faces if f.Surface.TypeId == "Part::GeomSphere"]), 1)

    def testASphereRoundWhoseArcIsALastDigitOffItsRadius(self):
        # Case Base #105 on the fork's own #104 (ops#640): the R 1 arcs there have the radius 1 + 7e-15, so
        # the round's centre is 7e-15 off the arc's axis. The tool was a revolved ring less a sphere, and
        # OCCT's cut returned the ring whole, without an error: "a tool's volume 0.92 differs from its
        # closed form 0.31". The seam test's plate with the corner's radius a few last digits off 1, either
        # way: the round's section is revolved itself (no Boolean), an octant of a sphere, the seam test's
        # volume and F 7
        for off in (7e-15, -7e-15, 4e-15, 2e-12):
            with self.subTest(off=off):
                rho = 1 + off
                arc = Part.ArcOfCircle(Part.Circle(V(9, 9, 0), V(0, 0, 1), rho), 0, math.pi / 2).toShape()
                corners = [V(9, 9 + rho, 0), V(0, 9 + rho, 0), V(0, 0, 0), V(9 + rho, 0, 0), V(9 + rho, 9, 0)]
                lines = [Part.makeLine(a, b) for a, b in zip(corners, corners[1:])]
                base = Part.Face(Part.Wire([arc] + lines)).extrude(V(0, 0, 1))
                edges = [
                    e
                    for e in base.Edges
                    if abs(e.BoundBox.ZMin - 1) < 1e-9 and (e.BoundBox.XMin > 8.5 or e.BoundBox.YMin > 8.5)
                ]
                self.assertEqual(len(edges), 3)
                shape = self.dressUp("Fillet", base, 1.0, edges)
                volume = 100 - (1 - math.pi / 4) - 18 * (1 - math.pi / 4) - math.pi / 12
                self.assertBuilt(shape, volume, 7)
                self.assertAlmostEqual(shape.Volume, volume, delta=1e-5)
                self.assertEqual(len([f for f in shape.Faces if f.Surface.TypeId == "Part::GeomSphere"]), 1)

    def testAnArcStoredAsASplineIsRefused(self):
        # Case Base #105 on the fork's own body (ops#640): its R 1 corner arcs are B-spline curves within 1e-7
        # of a circle, on B-spline faces within as much of a cylinder (OCCT's fillet of an earlier feature;
        # Onshape's are arcs on cylinders), and the fillet fails with this message. The seam test's plate with
        # its corner arc stored as a B-spline, exact (rational) or interpolated through 41 points: the corner
        # face is then an extrusion of it. Not built yet: the construction knows lines and circles only, and
        # refuses, loudly. Built, it is the seam test's result (its volume, F 7)
        for how in ("rational", "interpolated"):
            with self.subTest(how=how):
                arc = Part.ArcOfCircle(Part.Circle(V(9, 9, 0), V(0, 0, 1), 1), 0, math.pi / 2)
                if how == "rational":
                    curve = arc.toBSpline()
                else:
                    curve = Part.BSplineCurve()
                    curve.interpolate(
                        [arc.value(math.pi / 2 * i / 40) for i in range(41)],
                        InitialTangent=V(0, 1, 0),
                        FinalTangent=V(-1, 0, 0),
                    )
                corners = [V(9, 10, 0), V(0, 10, 0), V(0, 0, 0), V(10, 0, 0), V(10, 9, 0)]
                lines = [Part.makeLine(a, b) for a, b in zip(corners, corners[1:])]
                base = Part.Face(Part.Wire([curve.toShape()] + lines)).extrude(V(0, 0, 1))
                self.assertTrue(base.isValid())
                edges = [
                    edge_between(base, (10, 0, 1), (10, 9, 1)),
                    edge_between(base, (10, 9, 1), (9, 10, 1)),
                    edge_between(base, (9, 10, 1), (0, 10, 1)),
                ]
                self.assertEqual(edges[1].Curve.TypeId, "Part::GeomBSplineCurve")
                with self.assertRaises(Part.OCCError) as refused:
                    self.dressUp("Fillet", base, 1.0, edges)
                # NEW-165: the refusal says OCCT failed on the curve, not that the edge is not allowed
                self.assertIn("the exact construction covers lines and circles", str(refused.exception))

    @staticmethod
    def tiltedLedge(h, t, wall, second=None):
        # testPastAConcaveEdgeTheWallGrows' step with its ledge tilted about the wall's foot (the line y 4,
        # z 10 - h): z = 10 - h + (y - 4) t, so the ledge is not square to the wall y 4 above it.
        # "plane": the ledge is a plane. "nurbs": the same plane as a bilinear B-spline patch that runs on
        # under the step (to y 6). "short": the patch ends at the wall's foot (y 4). "split": two such
        # patches, which meet at x 10, the middle of the dressed-up edge; the second tilted by `second`
        # (t if None: one plane)
        if wall == "plane":
            zl = lambda y: 10 - h + (y - 4) * t
            section = [V(-1, -1, zl(-1)), V(-1, 4, 10 - h), V(-1, 4, 11), V(-1, -1, 11)]
            air = Part.Face(Part.makePolygon(section + section[:1])).extrude(V(22, 0, 0))
            return Part.makeBox(20, 10, 10).cut(air)
        y1 = 6 if wall == "nurbs" else 4
        lower = []
        if wall == "split":
            patches = ((-5, 10, t), (10, 25, t if second is None else second))
        else:
            patches = ((-5, 25, t),)
        for x0, x1, tilt in patches:
            zl = lambda y: 10 - h + (y - 4) * tilt
            patch = Part.BSplineSurface()
            patch.buildFromPolesMultsKnots(
                [[V(x0, -1, zl(-1)), V(x0, y1, zl(y1))], [V(x1, -1, zl(-1)), V(x1, y1, zl(y1))]],
                [2, 2], [2, 2], [0, 1], [0, 1], False, False, 1, 1,
            )
            lower.append(patch.toShape().extrude(V(0, 0, -12)).common(Part.makeBox(20, 4, 10)))
        return Part.makeBox(20, 6, 10, V(0, 4, 0)).fuse(lower).removeSplitter()

    @staticmethod
    def tiltedLedgeResult(kind, h, t):
        # The base: the box less the air above the ledge, 20 int_0^4 (h - (y - 4) t) dy. The dress-up 1.0
        # removes its section above the ledge's plane run on under it (u = y - 4): the ledge grows to u,
        # where its line z = 10 - h + u t meets the dress-up. Returns the volume and that u
        base = 2000 - 20 * (4 * h + 8 * t)
        if kind == "Chamfer":
            # the triangle (0, 10), (1, 10), (0, 9) less its part under the line: 1 - h on u = 0, u wide
            u = (1 - h) / (1 - t)
            return base - 20 * (0.5 - (1 - h) * u / 2), u
        # the round's arc about (1, 9), z = 9 + sqrt(1 - (1 - u)^2), meets the line at the smaller root of
        # (1 + t^2) u^2 + 2 ((1 - h) t - 1) u + (1 - h)^2 = 0. Under the line up to there, then under the
        # arc: int_u^1 (1 - sqrt(1 - (1 - u)^2)) du = w - (w sqrt(1 - w^2) + asin w) / 2, w = 1 - u
        a, b, c = 1 + t * t, 2 * ((1 - h) * t - 1), (1 - h) ** 2
        u = (-b - math.sqrt(b * b - 4 * a * c)) / (2 * a)
        w = 1 - u
        return base - 20 * (h * u - t * u * u / 2 + w - (w * math.sqrt(1 - w * w) + math.asin(w)) / 2), u

    def testPastAConcaveEdgeATiltedWallGrows(self):
        # Case Base #105 (ops#640): a round's strip runs off its face over a concave edge into a wall that
        # does not rise square from the face (#103's blend, at 87 degrees). Onshape cuts the round off by the
        # wall, as by a square one (Q-LEDGE, testPastAConcaveEdgeTheWallGrows); the rule here is that result's,
        # the tilted ledge itself was not asked. The dress-up is trimmed by the ledge's own surface run on
        # under it: the ledge grows, F stays 8. Where the ledge's surface ends at the wall's foot ("short")
        # it is extended, and the part under the dress-up lies past the surface's bounds: the ledge moves
        # onto the extended surface and grows there, F 8 as with the patch that runs on (ops#1220 class F:
        # the part stayed a face of its own, F 9, as 4 slivers in Case Base V2 #48)
        for wall, faces in (("plane", 8), ("nurbs", 8), ("short", 8)):
            for kind in ("Chamfer", "Fillet"):
                for h, degrees in ((0.5, 5), (0.5, -5), (0.963, 3)):
                    with self.subTest(wall=wall, kind=kind, h=h, degrees=degrees):
                        t = math.tan(math.radians(degrees))
                        base = self.tiltedLedge(h, t, wall)
                        self.assertAlmostEqual(base.Volume, 2000 - 20 * (4 * h + 8 * t), delta=1e-6)
                        self.assertEqual(len(base.Faces), 8)
                        shape = self.dressUp(kind, base, 1.0, [edge_between(base, (0, 4, 10), (20, 4, 10))])
                        volume, u = self.tiltedLedgeResult(kind, h, t)
                        self.assertBuilt(shape, volume, faces)
                        self.assertAlmostEqual(shape.Volume, volume, delta=1e-5)
                        ledge = [
                            f for f in shape.Faces
                            if all(abs(v.Point.z - (10 - h + (v.Point.y - 4) * t)) < 1e-6 for v in f.Vertexes)
                        ]
                        self.assertEqual(len(ledge), faces - 7)
                        # by its vertices: a B-spline face's bound box is its surface's
                        reach = max(v.Point.y for f in ledge for v in f.Vertexes)
                        self.assertAlmostEqual(reach, 4 + u, delta=1e-6)

    def testATiltedWallThatWouldCutUncheckedIsRefused(self):
        # Review r1 of the tilted wall's trim (ops#640): two cases that the wall's surface would cut, with
        # nothing to check the result against. They are refused.
        # S1, two walls on two surfaces along one foot ("split": two patches that meet under the edge's
        # middle): the first patch, run on past its end, would cut the dress-up off in front of the second
        # too (a second patch twisted to -5 degrees came out 0.117 mm3 wrong, built). The second patch
        # here meets the first's 5 degrees at a crease: at -5 degrees the two are no tangent neighbours
        # and refuse wall by wall; at 4.9 they are tangent neighbours within ops#898 T's tolerance (1e-2
        # rad), and its joint trim (trimByTangentWalls) refuses them for the same reason
        # S2, a steep ledge (30 degrees over a wall 0.3 high): its plane would cut the whole chamfer or
        # round away and narrow the strip on the top face (it built a shape with no dress-up face)
        for wall, h, degrees, second, message in (
            ("split", 0.5, 5, -5, "in front of another wall"),
            ("split", 0.5, 5, 4.9, "in front of another wall"),
            ("plane", 0.3, 30, None, "on its other face"),
            ("plane", 0.3, 60, None, "on its other face"),
        ):
            for kind in ("Chamfer", "Fillet"):
                with self.subTest(wall=wall, kind=kind, degrees=degrees, second=second):
                    base = self.tiltedLedge(
                        h,
                        math.tan(math.radians(degrees)),
                        wall,
                        None if second is None else math.tan(math.radians(second)),
                    )
                    # the wall above a crease is two faces
                    self.assertEqual(len(base.Faces), 10 if wall == "split" else 8)
                    with self.assertRaises(Part.OCCError) as refused:
                        self.dressUp(kind, base, 1.0, [edge_between(base, (0, 4, 10), (20, 4, 10))])
                    self.assertIn(message, str(refused.exception))

    def testATiltedWallInTwoTangentPatchesIsTrimmedAsOne(self):
        # S1's split with both patches on one plane (ops#1240): the two walls are tangent neighbours,
        # which ops#898 T trims together, each over its own stretch of the foot. The result is the one
        # plane ledge's, by its closed-form volume and by shape
        h, t = 0.5, math.tan(math.radians(5))
        base = self.tiltedLedge(h, t, "split")
        self.assertEqual(len(base.Faces), 9)
        plane = self.tiltedLedge(h, t, "plane")
        for kind in ("Chamfer", "Fillet"):
            with self.subTest(kind=kind):
                shape = self.dressUp(kind, base, 1.0, [edge_between(base, (0, 4, 10), (20, 4, 10))])
                volume, _ = self.tiltedLedgeResult(kind, h, t)
                self.assertBuilt(shape, volume)
                self.assertAlmostEqual(shape.Volume, volume, delta=1e-5)
                one = self.dressUp(kind, plane, 1.0, [edge_between(plane, (0, 4, 10), (20, 4, 10))])
                self.assertLess(shape.cut(one).Volume + one.cut(shape).Volume, 1e-5)

    def testConcavePastItsFaceIsClippedAtTheRibsTop(self):
        # A concave round past its face: r 8 at a rib's foot, the rib 4 high. Onshape clips it at
        # the rib's top (the face its strip reaches first, run on; ops#640, Case Base #46's rule):
        # the base plus the round's corner below z 14
        base = Part.makeBox(40, 20, 10).fuse(Part.makeBox(10, 20, 4, V(15, 0, 10))).removeSplitter()
        edge = [edge_between(base, (15, 0, 10), (15, 20, 10))]
        corner = Part.makeBox(8, 20, 8, V(7, 0, 10)).cut(
            Part.makeCylinder(8, 20, V(7, 0, 18), V(0, 1, 0))
        )
        added = corner.common(Part.makeBox(8, 20, 4, V(7, 0, 10))).Volume
        shape = base.makeFillet(8, edge)
        self.assertBuilt(shape, base.Volume + added)
        self.assertAlmostEqual(shape.Volume, base.Volume + added, delta=1e-6)
        self.assertLessEqual(shape.BoundBox.ZMax, 14 + 1e-6)

    def channel(self, wall):
        # A U channel 20 long in z: left wall x -5..0, slot floor x 0..2 at y 0, right wall x 2..2+wall, up to y 10
        base = (
            Part.makeBox(5, 15, 20, V(-5, -5, 0))
            .fuse([Part.makeBox(2, 5, 20, V(0, -5, 0)), Part.makeBox(wall, 15, 20, V(2, -5, 0))])
            .removeSplitter()
        )
        return base, [edge_between(base, (0, 0, 0), (0, 0, 20))]

    @staticmethod
    def slotSection(kind, size):
        # The dress-up's section (legs `size` on the floor and the left wall) inside the slot x 0..2
        if kind == "Chamfer":
            return 2 * size - 2
        # a fillet's: under y = size - sqrt(size^2 - (size - x)^2), x 0..2; u = size - x
        r = size
        prim = lambda u: u / 2 * math.sqrt(r * r - u * u) + r * r / 2 * math.asin(u / r)
        return 2 * r - (prim(r) - prim(r - 2))

    def testConcaveThroughAThinWallIsClipped(self):
        # Integrator 11 T2: the slot's floor edge dressed up at 6, wider than the slot (2): the
        # floor strip runs off the floor into the right wall. A wall 3 thick ends at x 5, so the
        # strip goes on into the air (x 5..6). Onshape clips the dress-up by the wall's back face
        # (oracle 9d): one solid with nothing past x 5, the base plus the section inside the slot.
        # The construction clips the tool by the wall's face its strip reaches first (x 2, ops#640
        # Case Base #46), the same result: the wall absorbs the rest
        for kind in ("Chamfer", "Fillet"):
            with self.subTest(kind=kind):
                base, edges = self.channel(3)
                shape = self.dressUp(kind, base, 6, edges)
                expected = base.Volume + 20 * self.slotSection(kind, 6)
                self.assertLessEqual(shape.BoundBox.XMax, 5 + 1e-6)
                self.assertBuilt(shape, expected)
                self.assertAlmostEqual(shape.Volume, expected, delta=1e-6)

    def testConcaveIntoAThickWallBuilds(self):
        # The control: a wall 10 thick (x 2..12) holds the strip's end (x 6): it builds, the base plus the slot's section
        for kind in ("Chamfer", "Fillet"):
            with self.subTest(kind=kind):
                base, edges = self.channel(10)
                shape = self.dressUp(kind, base, 6, edges)
                self.assertLessEqual(shape.BoundBox.XMax, 12 + 1e-6)
                self.assertBuilt(shape, base.Volume + 20 * self.slotSection(kind, 6))

    def testConcavePastItsFaceIntoARingIsClippedByTheRing(self):
        # The native replica's Case Base #46 (ops#640), designed (ring_corner()): Onshape clips the
        # dress-up by the cylinder its strip reaches first, R 15 above the ring's underside, r 12
        # under it (#46, read off Onshape's own result), so nothing is added inside the well. The
        # tool fused whole would leave a fin there
        for kind in ("Fillet", "Chamfer"):
            with self.subTest(kind=kind):
                base, ends, added, well = ring_corner(kind)
                shape = self.dressUp(kind, base, 10, [edge_between(base, *ends)])
                self.assertBuilt(shape, base.Volume + added)
                self.assertAlmostEqual(shape.Volume, base.Volume + added, delta=1e-6)
                self.assertLess(shape.common(well).Volume, 1e-9)


    def testConcaveRoundRollsOnOverATangentEdge(self):
        # The native replica's Case Base #47 (ops#640), designed (rounded_ring_corner()): r 6.5 on
        # the crease between the corner's r 10 round and the ring. No ball touches both faces, so
        # it rolls on over the round's tangent edge onto the wall x 0, as Onshape's does (oracle
        # 16, FR2): one round r 6.5 about (6.5, -18.4929) tangent to the wall and the ring, the r
        # 10 round left only under the ring (z 2..4, A 25.347863), 14 faces, +337.099410
        base, ends, added, axis = rounded_ring_corner()
        self.assertAlmostEqual(added, 337.099410, delta=1e-6)
        shape = base.makeFillet(6.5, [edge_between(base, *ends)])
        self.assertBuilt(shape, base.Volume + added, faces=14)
        self.assertAlmostEqual(shape.Volume, base.Volume + added, delta=1e-6)
        rounds = [
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - 6.5) < 1e-7
        ]
        self.assertEqual(len(rounds), 1)
        self.assertAlmostEqual(rounds[0].Surface.Center.x, axis[0], delta=1e-6)
        self.assertAlmostEqual(rounds[0].Surface.Center.y, axis[1], delta=1e-6)
        left = [
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - 10) < 1e-7
        ]
        self.assertEqual(len(left), 1)
        self.assertAlmostEqual(left[0].BoundBox.ZMin, 2, delta=1e-6)
        self.assertAlmostEqual(left[0].BoundBox.ZMax, 4, delta=1e-6)
        self.assertAlmostEqual(left[0].Area, 25.347863, delta=1e-5)

    def testConcaveRoundPastItsFacesTangentEdgeRollsOn(self):
        # Review r1 of #47 (small_round_ring_corner()): the ball of r 2 between the wall y 0 and the
        # ring would touch the wall's plane past the wall's end, over the tangent edge onto the
        # corner's r 3 round. It rolls on onto that round (13.762038), never left absorbed in its
        # material (4.836788, a crease of 22.85 degrees with the round)
        base, ends, added = small_round_ring_corner()
        self.assertAlmostEqual(added, 13.762038, delta=1e-5)
        shape = base.makeFillet(2, [edge_between(base, *ends)])
        self.assertBuilt(shape, base.Volume + added)
        self.assertAlmostEqual(shape.Volume, base.Volume + added, delta=1e-6)

    def testConcaveRoundAsBigAsTheRoundItLeavesRollsOn(self):
        # Nudge sweep of #47, gap 1 (ops#640): rounded_ring_corner()'s crease with r at and above the
        # corner's r 10. No ball that big rolls inside the r 10 round at all; OCCT returns a shape
        # that is not valid. The rule is the same as below r 10: the ball rolls on over the round's
        # tangent edge onto the wall x 0, one round tangent to the wall and the ring
        for corner, r in ((10, 10), (10, 12), (10, 22), (7, 9), (13, 14)):
            with self.subTest(corner=corner, r=r):
                base, ends, added, axis = rolled_ring_corner(corner, r)
                shape = base.makeFillet(r, [edge_between(base, *ends)])
                self.assertBuilt(shape, base.Volume + added)
                self.assertAlmostEqual(shape.Volume, base.Volume + added, delta=1e-6)
                rounds = [
                    f
                    for f in shape.Faces
                    if f.Surface.TypeId == "Part::GeomCylinder"
                    and abs(f.Surface.Radius - r) < 1e-7
                    and abs(f.Surface.Center.x - axis[0]) < 1e-6
                    and abs(f.Surface.Center.y - axis[1]) < 1e-6
                ]
                self.assertEqual(len(rounds), 1)

    def testConcaveRoundAsBigAsTheRoundItLeavesAsAFeature(self):
        # The same through the PartDesign feature (it refused: "Resulting shape is invalid"), and
        # the corner r 7 with r 4 (gap 2): the rolled round covers the r 7 round beyond the band
        # the check for lost material allows a direct round, which refused it ("drops a part of the
        # base"); the construction measured what it fused against its closed form
        for corner, r in ((10, 12), (7, 4)):
            with self.subTest(corner=corner, r=r):
                base, ends, added, _ = rolled_ring_corner(corner, r)
                doc = FreeCAD.newDocument("RollOnAsBig")
                try:
                    feature, _ = dressed_in_a_body(doc, "Fillet", base, ends, r)
                    self.assertTrue(feature.isValid(), feature.getStatusString())
                    self.assertTrue(feature.Shape.isValid())
                    self.assertAlmostEqual(feature.Shape.Volume, base.Volume + added, delta=1e-6)
                finally:
                    FreeCAD.closeDocument(doc.Name)

    def testInvalidResultTheConstructionRefusesRaises(self):
        # Decision 418 (ops#640): where OCCT builds a shape that is not valid and the construction
        # refuses, the dress-up raises with the construction's reason; it never returns the invalid
        # shape. small_round_ring_corner() with r 2.5: the ball would roll on over two faces (the
        # r 3 round and the wall x 0 beyond it), which the construction does not build
        base, ends, _ = small_round_ring_corner()
        with self.assertRaises(Part.OCCError) as raised:
            base.makeFillet(2.5, [edge_between(base, *ends)])
        self.assertIn("is not a valid shape (exact construction refused: ", str(raised.exception))

    def testConcaveRoundPastASharpEndIsAbsorbedByTheWall(self):
        # Review r2 of #47: ring_corner()'s base, sharp corner, r 5 on the crease between the wall
        # y 0 and the ring. The ball (centre on y -5, 20 from the ring's axis) touches the wall's
        # plane at x -0.596, past the wall's end at x 0, a sharp concave edge onto the wall x 0: no
        # tangent edge to roll over. As past the limit (#46), the wall's material absorbs the part
        # past its end: the base plus the region between the walls, the ring and the ball
        base, _, _, _ = ring_corner("Fillet")
        x = 19 - math.sqrt(224)
        cx = 19 - math.sqrt(20**2 - 4**2)
        c = V(cx, -5, 0)
        b = V(19, -1, 0)
        touch = c + (b - c) * (5 / (b - c).Length)
        points = [V(cx, 0, 4), V(cx, -5, 4), V(touch.x, touch.y, 4), V(19, -1, 4), V(19, 0, 4), V(cx, 0, 4)]
        region = Part.Face(Part.makePolygon(points)).extrude(V(0, 0, 6))
        region = region.cut(Part.makeCylinder(5, 8, V(cx, -5, 3))).cut(Part.makeCylinder(15, 8, V(19, -1, 3)))
        added = region.cut(base).Volume
        self.assertAlmostEqual(added, 24.126342, delta=1e-5)
        shape = base.makeFillet(5, [edge_between(base, (x, 0, 4), (x, 0, 10))])
        self.assertBuilt(shape, base.Volume + added)
        self.assertAlmostEqual(shape.Volume, base.Volume + added, delta=1e-6)

    def testConcaveRoundPastAShortTangentEdgeFails(self):
        # Review r3 of #47: small_round_ring_corner(top=8), the corner rounded r 3 only up to z 8.
        # The wall's tangent edge onto that round runs z 2..8, the crease z 4..10: the ball of r 2
        # would roll on below z 8 and not above it (a mixed round the construction can't build).
        # It refuses, rather than leave the strip absorbed in the round's material (+4.867757, at a
        # crease of 22.85 degrees with the round)
        base, ends, _ = small_round_ring_corner(top=8)
        with self.assertRaises(Part.OCCError):
            shape = base.makeFillet(2, [edge_between(base, *ends)])
            if not shape.isValid():
                raise Part.OCCError("invalid")

    def testConvexRoundRollsOnOverATangentEdge(self):
        # rounded_ring_corner_mirror(): the convex mirror of Case Base #47's designed model. Onshape
        # builds it as the concave one, rolled on onto the wall x 0 (oracle 18, FR3): -337.099410,
        # 11 -> 12 faces, one r 6.5 face about (6.5, -18.4929), the r 10 round left at z 2..4
        base, ends, removed, axis = rounded_ring_corner_mirror()
        self.assertEqual(len(base.Faces), 11)
        shape = base.makeFillet(6.5, [edge_between(base, *ends)])
        self.assertBuilt(shape, base.Volume - removed, faces=12)
        self.assertAlmostEqual(shape.Volume, base.Volume - removed, delta=1e-6)
        rounds = [
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - 6.5) < 1e-7
        ]
        self.assertEqual(len(rounds), 1)
        self.assertAlmostEqual(rounds[0].Surface.Center.x, axis[0], delta=1e-6)
        self.assertAlmostEqual(rounds[0].Surface.Center.y, axis[1], delta=1e-6)
        self.assertAlmostEqual(rounds[0].Area, 85.458319, delta=1e-5)
        left = [
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - 10) < 1e-7
        ]
        self.assertEqual(len(left), 1)
        self.assertAlmostEqual(left[0].Area, 25.347863, delta=1e-5)

    def testConvexRoundRolledOnAsAFeature(self):
        # The same as a PartDesign feature: the checks for lost material and filled recesses pass
        base, ends, removed, _ = rounded_ring_corner_mirror()
        doc = FreeCAD.newDocument("ConvexRollOn")
        try:
            feature, _ = dressed_in_a_body(doc, "Fillet", base, ends, 6.5)
            self.assertTrue(feature.isValid(), feature.getStatusString())
            self.assertTrue(feature.Shape.isValid())
            self.assertEqual(len(feature.Shape.Faces), 12)
            self.assertAlmostEqual(feature.Shape.Volume, base.Volume - removed, delta=1e-6)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testConvexRolledRoundAgainstALedgeFails(self):
        # Review of the convex roll-on: rounded_ring_corner_mirror() with a block outside the wall
        # x 0 (x -3..0, y -40..-15, z 8..10), a ledge on the face the round rolls onto. The rules
        # for a strip past a ledge are Onshape's for direct rounds only: the rolled round refuses,
        # rather than build trimmed by the block's walls (15 faces, a 57.5 degree crease)
        base, ends, _, _ = rounded_ring_corner_mirror()
        base = base.fuse(Part.makeBox(3, 25, 2, V(-3, -40, 8))).removeSplitter()
        with self.assertRaises(Part.OCCError):
            shape = base.makeFillet(6.5, [edge_between(base, *ends)])
            if not shape.isValid():
                raise Part.OCCError("invalid")

    def testRoundOverANarrowStripFailsTruthfully(self):
        # A 100 x 100 x 2.6 plate, its outer top edges rounded r 1.5 (its top face ends 48.5 from
        # the middle), with a rounded rectangle hole (corners r 5) whose long side lies `gap` from
        # that round. One straight edge of the hole's top loop picked: OCCT's tangent chain runs
        # round the whole loop. A round r 1 across a 0.06 strip would run onto the outer round,
        # which neither OCCT nor the construction builds: the error says so, with the strip's
        # width and the radius, and no longer blames the tangent chain (ops#640)
        t = 2.6

        def holed(gap):
            plate = Part.makeBox(100, 100, t, V(-50, -50, 0))
            plate = plate.makeFillet(1.5, edges_at(plate, t))
            h = 2 * (48.5 - gap)
            hole = Part.makeBox(50.6, h, t + 2, V(-39.3, -h / 2, -1))
            hole = hole.makeFillet(5, [e for e in hole.Edges if e.BoundBox.ZLength > 1])
            return plate.cut(hole).removeSplitter()

        def hole_side(shape):
            return [
                e
                for e in edges_at(shape, t)
                if e.Curve.TypeId == "Part::GeomLine"
                and abs(e.CenterOfMass.x + 39.3) < 1e-6
                and abs(e.CenterOfMass.y) < 1e-6
            ]

        for gap in (3.0, 0.8):
            with self.subTest(gap=gap):
                shape = holed(gap)
                result = shape.makeFillet(1, hole_side(shape))
                self.assertTrue(result.isValid())
                self.assertLess(result.Volume, shape.Volume)
        shape = holed(0.06)
        self.assertTrue(shape.makeFillet(0.5, hole_side(shape)).isValid())
        with self.assertRaises(Part.OCCError) as caught:
            shape.makeFillet(1, hole_side(shape))
        message = str(caught.exception)
        self.assertNotIn("tangent chain", message)
        self.assertIn("round of radius 1 mm would overflow a strip of face 0.06 mm wide", message)
        self.assertIn("onto the neighbouring round", message)


def ring_corner(kind, size=10):
    """The native replica's Case Base #46, designed: a pocket's concave corner (x 0, y 0; floor z 2,
    top z 10) whose dress-up of the size is wider than the wall y 0 on its right: a ring (centre
    (19, -1), R 15, r 12, z 4..10) stands 4.03 from the corner, and under it (z 2..4) the ring's
    well, cut from z 2, ends the wall at 7.04. Returns the base, the corner edge's ends, the volume
    Onshape's dress-up adds (its corner, less the base, less everything inside the well's
    cylinder) and the well"""

    def cylinder(r, z0, z1):
        return Part.makeCylinder(r, z1 - z0, V(19, -1, z0))

    well = cylinder(12, 2, 10)
    base = (
        Part.makeBox(45, 60, 10, V(-5, -40, 0))
        .cut(Part.makeBox(40, 40, 8, V(0, -40, 2)))
        .fuse(cylinder(15, 4, 10))
        .cut(well)
        .removeSplitter()
    )
    if kind == "Fillet":
        arc = Part.ArcOfCircle(
            Part.Circle(V(size, -size, 2), V(0, 0, 1), size), math.pi / 2, math.pi
        ).toShape()
        rim = [
            Part.makeLine(V(0, 0, 2), V(size, 0, 2)),
            arc,
            Part.makeLine(V(0, -size, 2), V(0, 0, 2)),
        ]
    else:
        rim = [
            Part.makeLine(V(0, 0, 2), V(size, 0, 2)),
            Part.makeLine(V(size, 0, 2), V(0, -size, 2)),
            Part.makeLine(V(0, -size, 2), V(0, 0, 2)),
        ]
    prism = Part.Face(Part.Wire(rim)).extrude(V(0, 0, 8))
    added = prism.cut(base).cut(cylinder(12, 1, 11)).Volume
    return base, ((0, 0, 2), (0, 0, 10)), added, well

def rounded_ring_corner(step=False):
    """The native replica's Case Base #47, designed: ring_corner()'s base with its corner rounded
    r 10 as Onshape builds it (oracle 16: the round less the base and the well), and the crease
    between that round and the ring's outer wall (R 15), z 4..10. No ball of r 6.5 touches both: its
    centre would be 3.5 from the round's axis (10, -10) and 21.5 from the ring's (19, -1), 12.73
    apart. Onshape rolls it on over the round's tangent edge (x 0, y -10) onto the wall x 0: one
    round tangent to the wall and the ring, centre (6.5, -18.4929), with a flat bottom at z 4
    (oracle 16, FR2: +337.099410, 14 faces). Returns the base, the crease's ends, the volume the
    round adds (the region between the wall, the ring, that round and the base, over z 4..10) and
    the round's axis in the plane.

    With step, a step 3 wide along the wall from y -15 on, up to the ring's underside (z 4): the
    round's flat bottom lands on its top, a floor in the plane of the edge's end face that faces it
    (Onshape's #47 on its own input lands 1.345 of it on such a floor, z 3.075)"""
    base, ends, _, well = ring_corner("Fillet")
    if step:
        base = base.fuse(Part.makeBox(3, 25, 2, V(0, -40, 2))).removeSplitter()
    arc = Part.ArcOfCircle(Part.Circle(V(10, -10, 2), V(0, 0, 1), 10), math.pi / 2, math.pi)
    rim = [Part.makeLine(V(0, 0, 2), V(10, 0, 2)), arc.toShape(), Part.makeLine(V(0, -10, 2), V(0, 0, 2))]
    corner = Part.Face(Part.Wire(rim)).extrude(V(0, 0, 8)).cut(base)
    corner = corner.cut(Part.makeCylinder(12, 10, V(19, -1, 1)))
    rounded = base.fuse(corner).removeSplitter()
    crease = [
        e
        for e in rounded.Edges
        if e.Curve.TypeId == "Part::GeomLine"
        and abs(e.Length - 6) < 1e-7
        and sorted(
            round(f.Surface.Radius, 6)
            for f in rounded.ancestorsOfType(e, Part.Face)
            if f.Surface.TypeId == "Part::GeomCylinder"
        )
        == [10, 15]
    ]
    assert len(crease) == 1, crease
    a, b = (tuple(v.Point) for v in crease[0].Vertexes)
    y = -1 - math.sqrt(21.5**2 - 12.5**2)
    centre = V(6.5, y, 0)
    toward = V(19, -1, 0) - centre
    toward.normalize()
    touch = centre + toward * 6.5
    region = Part.Face(
        Part.makePolygon([V(0, y, 4), V(6.5, y, 4), V(touch.x, touch.y, 4), V(19, -1, 4), V(0, -1, 4), V(0, y, 4)])
    ).extrude(V(0, 0, 6))
    region = region.cut(Part.makeCylinder(6.5, 8, V(6.5, y, 3))).cut(Part.makeCylinder(15, 8, V(19, -1, 3)))
    return rounded, (a, b), region.cut(rounded).Volume, (6.5, y)


def rolled_ring_corner(corner, r):
    """rounded_ring_corner()'s body with its corner rounded r `corner`, and the crease between that
    round and the ring's outer wall (R 15, about (19, -1)), z 4..10, for a round of r that rolls on
    over the round's tangent edge (x 0, y -corner) onto the wall x 0: its centre is r from the wall
    and 15 + r from the ring's axis. Returns the base, the crease's ends, the volume the round adds
    (the region between the wall, the ring, the round and the base, over z 4..10) and the round's
    axis in the plane"""
    base, _, _, _ = ring_corner("Fillet")
    arc = Part.ArcOfCircle(Part.Circle(V(corner, -corner, 2), V(0, 0, 1), corner), math.pi / 2, math.pi)
    rim = [
        Part.makeLine(V(0, 0, 2), V(corner, 0, 2)),
        arc.toShape(),
        Part.makeLine(V(0, -corner, 2), V(0, 0, 2)),
    ]
    filled = Part.Face(Part.Wire(rim)).extrude(V(0, 0, 8)).cut(base)
    filled = filled.cut(Part.makeCylinder(12, 10, V(19, -1, 1)))
    rounded = base.fuse(filled).removeSplitter()
    # the crease: the left crossing of the round's circle (about (corner, -corner)) and the ring's
    a, b = V(corner, -corner, 0), V(19, -1, 0)
    d = (b - a).Length
    along = (corner**2 - 15**2 + d**2) / (2 * d)
    u = (b - a) * (1 / d)
    w = V(-u.y, u.x, 0)
    h = math.sqrt(corner**2 - along**2)
    cross = min((a + u * along + w * h, a + u * along - w * h), key=lambda p: p.x)
    ends = ((cross.x, cross.y, 4), (cross.x, cross.y, 10))
    y = -1 - math.sqrt((15 + r) ** 2 - (19 - r) ** 2)
    centre = V(r, y, 0)
    toward = b - centre
    toward.normalize()
    touch = centre + toward * r
    region = Part.Face(
        Part.makePolygon(
            [V(0, y, 4), V(r, y, 4), V(touch.x, touch.y, 4), V(19, -1, 4), V(19, 0, 4), V(0, 0, 4), V(0, y, 4)]
        )
    ).extrude(V(0, 0, 6))
    region = region.cut(Part.makeCylinder(r, 8, V(r, y, 3))).cut(Part.makeCylinder(15, 8, V(19, -1, 3)))
    return rounded, ends, region.cut(rounded).Volume, (r, y)


def rounded_ring_corner_mirror():
    """rounded_ring_corner()'s mirror: its box (45 x 60 x 10 from (-5, -40, 0)) less that body, so
    the pocket is the material and the crease between the r 10 round and the ring's wall is convex.
    The ball of r 6.5, now in the material, can't touch both faces either, and Onshape rolls it on
    over the same tangent edge onto the wall x 0 (oracle 18, FR3: -337.099410, 11 -> 12 faces, one
    r 6.5 face about (6.5, -18.4929), the r 10 round left at z 2..4 with A 25.347863). Returns the
    base, the crease's ends, the volume the round removes and its axis in the plane"""
    body, ends, added, axis = rounded_ring_corner()
    mirror = Part.makeBox(45, 60, 10, V(-5, -40, 0)).cut(body).removeSplitter()
    return mirror, ends, added, axis


def small_round_ring_corner(top=10):
    """ring_corner()'s base with its corner rounded r 3 (by Booleans, as rounded_ring_corner()), and
    the crease between the wall y 0 and the ring's outer wall (R 15) at x 19 - sqrt(224), z 4..10:
    the wall ends at x 3 in the r 3 round's tangent edge (review r1 of #47). A ball of r 2 tangent to
    the wall's plane and the ring would touch the plane at x 2.03, past the wall's end; by #47's rule
    it rolls on onto the r 3 round, tangent to it and to the ring. Returns the base, the crease's
    ends, and the volume that round adds: the region between the base, the ring and the ball, whose
    centre is 1 from the round's axis (3, -3) and 17 from the ring's (19, -1). With top under 10,
    the corner is rounded only up to z top, and sharp above it"""
    base, _, _, _ = ring_corner("Fillet")
    arc = Part.ArcOfCircle(Part.Circle(V(3, -3, 2), V(0, 0, 1), 3), math.pi / 2, math.pi)
    rim = [Part.makeLine(V(0, 0, 2), V(3, 0, 2)), arc.toShape(), Part.makeLine(V(0, -3, 2), V(0, 0, 2))]
    corner = Part.Face(Part.Wire(rim)).extrude(V(0, 0, top - 2)).cut(base)
    corner = corner.cut(Part.makeCylinder(12, 10, V(19, -1, 1)))
    rounded = base.fuse(corner).removeSplitter()
    x = 19 - math.sqrt(224)
    ends = ((x, 0, 4), (x, 0, 10))
    # the ball's centre: on the circle r 1 about A (3, -3) and the circle r 17 about B (19, -1), the
    # crossing on the corner's side (y above A's)
    a, b = V(3, -3, 0), V(19, -1, 0)
    d = (b - a).Length
    along = (1 - 17**2 + d**2) / (2 * d)
    u = (b - a) * (1 / d)
    w = V(-u.y, u.x, 0)
    c = a + u * along + w * math.sqrt(1 - along**2)
    touch_round = a + (c - a) * (3 / (c - a).Length)
    touch_ring = c + (b - c) * (2 / (b - c).Length)
    points = [touch_round, c, touch_ring, b, V(19, 0, 0), V(0, 0, 0), touch_round]
    region = Part.Face(Part.makePolygon([V(q.x, q.y, 4) for q in points])).extrude(V(0, 0, 6))
    region = region.cut(Part.makeCylinder(2, 8, V(c.x, c.y, 3))).cut(Part.makeCylinder(15, 8, V(19, -1, 3)))
    return rounded, ends, region.cut(rounded).Volume


def keyhole_ridge(arc_wall=1.0, leg_wall=0.963, height=3.0):
    """A keyhole-shaped wall (the native replica's #15, designed): the opening is a disc r 6.35
    and a slot toward +x; the wall's inner arc is 27.625 long and meets the slot's sides, each
    10.738 long, at sharp convex corners. The wall is arc_wall thick around the arc and leg_wall
    along the slot, whose ends are flat. Returns the solid and its inner top edges"""
    radius = 6.35
    half = (2 * math.pi - 27.625 / radius) / 2
    side = radius * math.sin(half)
    length = radius * math.cos(half) + 10.738
    outer = Part.makeCylinder(radius + arc_wall, height).fuse(
        Part.makeBox(length, 2 * (side + leg_wall), height, V(0, -side - leg_wall, 0))
    )
    opening = Part.makeCylinder(radius, height + 2, V(0, 0, -1)).fuse(
        Part.makeBox(length + 1, 2 * side, height + 2, V(0, -side, -1))
    )
    wall = outer.cut(opening).removeSplitter()
    edges = [
        e
        for e in wall.Edges
        if all(abs(v.Point.z - height) < 1e-9 for v in e.Vertexes)
        and (
            (e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Radius - radius) < 1e-9)
            or (e.Curve.TypeId == "Part::GeomLine" and abs(abs(e.CenterOfMass.y) - side) < 1e-9)
        )
    ]
    return wall, edges


def keyhole_groove(floor=2.6, height=0.8):
    """A plate 40 x 40 x 6 with a keyhole bore through it (a circle r 5 and a slot |x| < 3 open
    to y = -20) and a groove in the bore's wall from z = floor, height high (a circle r 6 and a
    slot |x| < 4). Returns the solid and the groove bottom's concave edges at the wall (the arc r 6
    and the two legs x = +-4), which meet at corners convex in the material"""

    def keyhole(r, h, z0, z1):
        y = -math.sqrt(r * r - h * h)
        arc = Part.Arc(V(h, y, z0), V(0, r, z0), V(-h, y, z0)).toShape()
        wire = Part.Wire(
            [
                arc,
                Part.makeLine(V(-h, y, z0), V(-h, -25, z0)),
                Part.makeLine(V(-h, -25, z0), V(h, -25, z0)),
                Part.makeLine(V(h, -25, z0), V(h, y, z0)),
            ]
        )
        return Part.Face(wire).extrude(V(0, 0, z1 - z0))

    plate = Part.makeBox(40, 40, 6, V(-20, -20, 0))
    plate = plate.cut(keyhole(5, 3, -1, 7)).cut(keyhole(6, 4, floor, floor + height)).removeSplitter()
    edges = [
        e
        for e in edges_at(plate, floor)
        if (e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Radius - 6) < 1e-9)
        or (
            e.Curve.TypeId == "Part::GeomLine"
            and abs(abs(e.BoundBox.XMin) - 4) < 1e-9
            and e.BoundBox.XLength < 1e-9
        )
    ]
    return plate, edges


def edges_at(shape, z):
    """The shape's edges in the plane at the height z"""
    return [
        e
        for e in shape.Edges
        if all(abs(v.Point.z - z) < 1e-9 for v in e.Vertexes) and abs(e.CenterOfMass.z - z) < 1e-9
    ]


def half_disc(thickness):
    return Part.makeCylinder(10, thickness).common(Part.makeBox(20, 20, thickness, V(0, -10, 0))).removeSplitter()


def lens(thickness):
    return Part.makeCylinder(10, thickness, V(-6, 0, 0)).common(
        Part.makeCylinder(10, thickness, V(6, 0, 0))
    ).removeSplitter()


class CornerWithACircleTest(unittest.TestCase):
    """Two-edge corners where an edge is a circle, at and past the limit (ops#640, the native
    replica's #15: a chamfer of a keyhole wall's inner top edges, as wide as the wall at the arc
    and wider than it along the slot; Onshape builds it).

    The expected shape is defined by OCCT's own dress-up, which builds these corners below the
    limit: the same edges on a base whose faces reach farther (a thicker wall, a taller plate), cut
    back to the base. At the limit or past it that is the base minus the dress-up's tools, as
    Onshape's results are (OverflowTest)."""

    def assertSameAs(self, shape, base, reference, faces):
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        expected = reference.common(base)
        # 1e-5: the readouts integrate adaptively only on free-form faces, and the reference's faces
        # may be analytic where the result's aren't. The chamfered lens: closed form 132.5514217
        # (the shrunken lenses' areas integrated over the depth), the result 1e-7 off it, the
        # reference's default integration 3.4e-6 off (SC7, ops#640)
        self.assertAlmostEqual(shape.Volume, expected.Volume, delta=1e-5)
        self.assertLess(symmetric_difference(shape, expected), 1e-6)
        self.assertEqual(len(shape.Faces), faces)

    def testKeyholeWallPastItsWidth(self):
        wall, edges = keyhole_ridge()
        wide, wideEdges = keyhole_ridge(1.6, 1.6)
        self.assertEqual(len(edges), 5)  # the arc in three pieces, at the cylinders' seams
        for kind in ("Chamfer", "Fillet"):
            with self.subTest(kind=kind, size=1.0):
                if kind == "Chamfer":
                    shape, reference = wall.makeChamfer(1.0, edges), wide.makeChamfer(1.0, wideEdges)
                else:
                    shape, reference = wall.makeFillet(1.0, edges), wide.makeFillet(1.0, wideEdges)
                # The wall's top is consumed: 10 faces, less the top, plus one per edge
                self.assertSameAs(shape, wall, reference, 14)
        # Past the arc's wall Onshape refuses (oracle 9e, CHAMFER/FILLET_OVERLAPS_EDGE_LOOP from
        # 1.001 on): the arc's strip and a leg's meet at a corner convex in the material, both
        # running past the top's outer loop. So does a wall 1.0 thick on the legs too
        legs = keyhole_ridge(1.0, 1.0)
        for name, solid, picked, size in (
            ("Chamfer", wall, edges, 1.05),
            ("Fillet", wall, edges, 1.05),
            ("Chamfer", wall, edges, 1.001),
            ("Chamfer", legs[0], legs[1], 1.001),
            ("Fillet", legs[0], legs[1], 1.05),
        ):
            with self.subTest(kind=name, size=size, legWall=solid is legs[0]):
                with self.assertRaises(Part.OCCError):
                    if name == "Chamfer":
                        solid.makeChamfer(size, picked)
                    else:
                        solid.makeFillet(size, picked)
        # Onshape (oracle 9, this wall): removed 25.0539 and 10.6857, area -30.2078 and -21.2981;
        # 12 faces, its arc being one edge
        for kind, removed, area in (("Chamfer", 25.0539, -30.2078), ("Fillet", 10.6857, -21.2981)):
            with self.subTest(onshape=kind):
                shape = wall.makeChamfer(1.0, edges) if kind == "Chamfer" else wall.makeFillet(1.0, edges)
                self.assertAlmostEqual(wall.Volume - shape.Volume, removed, delta=2e-4)
                self.assertAlmostEqual(shape.Area - wall.Area, area, delta=2e-4)

    def testKeyholeWallPartlyPastItsWidth(self):
        # Onshape (oracle 9e) builds a strip past the outer loop where no picked corner convex in
        # the material has such strips on both sides: the arc alone, one leg, both legs, thick legs.
        # Its volumes, to its 4 decimals; the faces differ, its arc being one edge
        wall, edges = keyhole_ridge()
        arc = [e for e in edges if e.Curve.TypeId == "Part::GeomCircle"]
        left = [e for e in edges if e.Curve.TypeId == "Part::GeomLine" and e.CenterOfMass.y > 0]
        right = [e for e in edges if e.Curve.TypeId == "Part::GeomLine" and e.CenterOfMass.y < 0]
        self.assertEqual((len(arc), len(left), len(right)), (3, 1, 1))
        self.assertAlmostEqual(wall.Volume, 149.6516, delta=1e-4)
        thick, thickEdges = keyhole_ridge(1.0, 1.775)
        # Debt (ops#676): the arc alone and the thick legs differ from Onshape, whose volumes are
        # in the comments; the current results are pinned (5e-4) so a change shows
        for name, solid, picked, kind, volume in (
            ("arc", wall, arc, "Fillet", 142.75744),  # Onshape 142.7221
            ("leg", wall, left, "Chamfer", 143.429),
            ("leg", wall, right, "Fillet", 147.019),
            ("legs", wall, left + right, "Chamfer", 137.2064),
            ("thick legs", thick, thickEdges, "Chamfer", 176.32184),  # Onshape 176.3182
        ):
            with self.subTest(picked=name, kind=kind):
                if kind == "Chamfer":
                    shape = solid.makeChamfer(1.05, picked)
                else:
                    shape = solid.makeFillet(1.05, picked)
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertAlmostEqual(shape.Volume, volume, delta=5e-4)
        # The arc's chamfer alone, as Onshape's (V 133.1013, ops#676): its ends on the slot's sides,
        # planes that miss the arc's axis, trim it past the corners (ops#888 A2)
        alone = wall.makeChamfer(1.05, arc)
        self.assertTrue(alone.isValid())
        self.assertAlmostEqual(alone.Volume, 133.1013, delta=1e-4)
        # The arc and one leg: Onshape fails (CHAMFER_FAILED)
        with self.assertRaises(Part.OCCError):
            wall.makeChamfer(1.05, arc + left)

    def testRingAndUPastTheirWalls(self):
        # Onshape (oracle 9e) builds these at 1.05 on walls 1.0 thick, the top consumed: a ring's
        # inner top circle, and a U's three inner top edges, whose corners are concave
        ring = Part.makeCylinder(7.35, 3).cut(Part.makeCylinder(6.35, 5, V(0, 0, -1)))
        u = Part.makeBox(12, 12, 3).cut(Part.makeBox(10, 12, 5, V(1, 1, -1)))
        uEdges = [
            e
            for e in u.Edges
            if all(abs(v.Point.z - 3) < 1e-9 for v in e.Vertexes)
            and 0.75 < e.CenterOfMass.x < 11.25
            and 0.75 < e.CenterOfMass.y
        ]
        self.assertEqual(len(uEdges), 3)
        for name, solid, picked, kind, volume in (
            ("ring", ring, None, "Chamfer", 105.9712),
            ("ring", ring, None, "Fillet", 119.3319),
            ("U", u, uEdges, "Chamfer", 83.6333),
            ("U", u, uEdges, "Fillet", 94.2077),
        ):
            with self.subTest(solid=name, kind=kind):
                if name == "ring":
                    picked = [e for e in edges_at(solid, 3.0) if abs(e.Curve.Radius - 6.35) < 1e-9]
                    self.assertEqual(len(picked), 1)
                if kind == "Chamfer":
                    shape = solid.makeChamfer(1.05, picked)
                else:
                    shape = solid.makeFillet(1.05, picked)
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertAlmostEqual(shape.Volume, volume, delta=1e-3)

    def testKeyholeWallAtItsWidth(self):
        wall, edges = keyhole_ridge(1.0, 1.0)
        wide, wideEdges = keyhole_ridge(1.6, 1.6)
        self.assertSameAs(wall.makeChamfer(1.0, edges), wall, wide.makeChamfer(1.0, wideEdges), 14)

    def testPlatesWithArcsChamferedThrough(self):
        # A half disc (a line and an arc at right angles) and a lens (two arcs), the whole top
        # loop chamfered as deep as the plate: the side faces vanish
        for maker in (half_disc, lens):
            with self.subTest(plate=maker.__name__):
                plate = maker(3.0)
                tall = maker(6.0)
                tall.translate(V(0, 0, -3))
                reference = tall.makeChamfer(3.0, edges_at(tall, 3.0))
                self.assertSameAs(plate.makeChamfer(3.0, edges_at(plate, 3.0)), plate, reference, 5)

    def assertKeyholeGrooveChamfer(self, size, added, area):
        plate, edges = keyhole_groove()
        self.assertEqual(len(edges), 3)
        shape = plate.makeChamfer(size, edges)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume - plate.Volume, added, delta=2e-4)
        self.assertAlmostEqual(shape.Area - plate.Area, area, delta=2e-4)
        self.assertEqual(len(shape.Faces), len(plate.Faces))

    def testKeyholeGrooveChamferAtTheLimit(self):
        # A groove 0.8 high cut into a keyhole bore's wall (ops#640, #15, designed): its bottom's
        # concave edges, an arc r 6 and two legs x = +-4 that meet it at corners convex in the
        # material, chamfered as wide as the groove is high. OCCT builds up to 0.79 (a sharp miter
        # at the corners) and refuses from 0.8 on. Onshape (oracle 9d) builds it with the sharp
        # miter: the walls vanish (one cone, two planes: faces +0)
        self.assertKeyholeGrooveChamfer(0.8, 18.94097, -27.87796)
        # A concave fillet there is not known from Onshape yet: OCCT's error
        plate, edges = keyhole_groove()
        with self.assertRaises(Part.OCCError):
            plate.makeFillet(0.8, edges)

    def testKeyholeGrooveChamferPastTheLimit(self):
        # Past the limit Onshape clips the chamfer by the groove's top (oracle 9d): one cone, two
        # planes, and the plate's side face whole, though the legs' ends rise past the groove's
        # top into the plate there (faces +0)
        self.assertKeyholeGrooveChamfer(0.81, 19.41115, -29.07163)

    def testReflexCornerWithACircle(self):
        # fillet-parity L8: a plate fused with a disc that bulges past its sides, the top loop
        # rounded as deep as the plate; Onshape builds it. The rounds meet past the reflex corners
        # of the outline, in Onshape's mitre (ops#640, fillet-tight-arc 8): the body is the plate
        # and the disc, each rounded along its own whole rim, fused
        box = Part.makeBox(20, 20, 3)
        disc = Part.makeCylinder(12, 3, V(20, 10, 0))
        plate = box.fuse(disc).removeSplitter()
        edges = edges_at(plate, 3.0)
        for r in (3.0, 1.0):
            with self.subTest(r=r):
                result = plate.makeFillet(r, edges)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                rule = (
                    box.makeFillet(r, edges_at(box, 3.0))
                    .fuse(disc.cut(rim_ring(V(20, 10, 0), 12, r, 3.0)))
                    .removeSplitter()
                )
                self.assertAlmostEqual(result.Volume, rule.Volume, delta=1e-3)
                self.assertAlmostEqual(result.Area, rule.Area, delta=1e-4)
        # A chamfer there is not built yet: OCCT's error
        with self.assertRaises(Part.OCCError):
            plate.makeChamfer(3.0, edges)


def wall_end_round(inner, outer, height):
    """A full round of a curved wall's flat end, r = half the wall: the volume it removes and the
    area the wall's end, cylinders and new blend change by. Between the end and the meridian of
    the rounds' common centre (sin beta = r / Rm), the annular sector goes and a half disc stays;
    the end face (t h) and the cylinders' strips ((Ri + Ro) beta h) give way to a half cylinder
    (pi r h). The caps' change (the section, on each face the round ends on) is the caller's."""
    r = (outer - inner) / 2
    beta = math.asin(r / ((inner + outer) / 2))
    section = beta * (outer**2 - inner**2) / 2 - math.pi * r * r / 2
    side = height * ((outer - inner) + (inner + outer) * beta - math.pi * r)
    return section, height * section, side


def curved_wall_on_base(start=0.0, refined=False):
    """ops#640 F1 (the replica's row 150): a curved wall R 10..11.5, 0..90 deg, z 2..6, joined to
    a base R 8..13.5, z 0..2, that starts at the angle `start`. At 0 the wall's end (y = 0) is
    flush with the base's; unrefined, they stay two faces in one plane, so four edges meet at the
    foot of each straight edge of the wall's end. Below 0 the wall's end stands on the base.
    Returns the solid and the two straight edges of the wall's end."""
    base = Part.makeCylinder(13.5, 2, V(0, 0, 0), V(0, 0, 1), 90 - start).cut(
        Part.makeCylinder(8, 4, V(0, 0, -1))
    )
    base.rotate(V(0, 0, 0), V(0, 0, 1), start)
    wall = Part.makeCylinder(11.5, 4, V(0, 0, 2), V(0, 0, 1), 90).cut(
        Part.makeCylinder(10, 6, V(0, 0, 1))
    )
    shape = base.fuse(wall)
    if refined:
        shape = shape.removeSplitter()
    edges = [edge_between(shape, (x, 0, 2), (x, 0, 6)) for x in (10, 11.5)]
    return shape, edges


def edge_count_at(shape, point):
    """The number of the shape's edges with a vertex at the point"""
    return sum(
        1 for e in shape.Edges if any((v.Point - V(*point)).Length < 1e-7 for v in e.Vertexes)
    )


class RoundUnderALipTest(unittest.TestCase):
    """A round that ends under a lip is built on the piece of the base in front of the lip's
    underside (ops#640, Case Base #103): only where every group of edges ends under one, and only
    where the round removes material."""

    C = 11.3125
    U = 21.225
    R = 0.79375

    # ops#1496: an origin where the route's first three tries fail and its fourth built a solid
    # with vertices of tolerance 0.911 and 0.434 mm
    ORIGIN09 = V(100 / 3, 1000 / 7, -500 / 9)

    def underLip(self, o):
        # A block with a corner rounded r 11.3125 about z, scooped below z 21.225 by an ellipsoid
        # under a 1 mm lip, and a 45 degree ramp rising on its top from the line x = -10; its
        # origin at o
        c, u, top = self.C, self.U, self.U + 1
        block = Part.makeBox(40 + c, 40 + c, top, V(-40, -c, 0) + o)
        block = block.cut(Part.makeBox(c, c, top, V(0, -c, 0) + o).cut(Part.makeCylinder(c, top, o)))
        m = FreeCAD.Matrix()
        m.scale(8, 8, 14)
        m.move(V(6, -6, 21.667) + o)
        scoop = Part.makeSphere(1).transformGeometry(m)
        shape = block.cut(scoop.common(Part.makeBox(200, 200, u + 50, V(-100, -100, -50) + o)))
        shape = shape.cut(Part.makeCylinder(7.658, 2, V(6, -6, u) + o, V(0, 0, 1)))
        ramp = [V(-10, -c, top), V(-20, -c, top + 10), V(-40, -c, top + 10), V(-40, -c, top)]
        ramp = Part.makePolygon([p + o for p in ramp + ramp[:1]])
        return shape.fuse(Part.Face(ramp).extrude(V(0, 40 + c, 0))).removeSplitter()

    def model(self, o=V(0, 0, 0)):
        c, top = self.C, self.U + 1
        base = self.underLip(o)

        def ends(e):
            return [v.Point - o for v in e.Vertexes]

        def kinds(e):
            return [f.Surface.TypeId for f in base.ancestorsOfType(e, Part.Face)]

        lip = [
            e
            for e in base.Edges
            if "Part::GeomCylinder" in kinds(e)
            and any(k not in ("Part::GeomPlane", "Part::GeomCylinder") for k in kinds(e))
        ]
        back = [
            e
            for e in base.Edges
            if len(ends(e)) == 2
            and all(abs(q.y - 40) < 1e-7 and abs(q.z - top) < 1e-7 for q in ends(e))
            and abs(min(q.x for q in ends(e)) + 10) < 1e-7
            and abs(max(q.x for q in ends(e)) - c) < 1e-7
        ]
        foot = [
            e
            for e in base.Edges
            if len(ends(e)) == 2 and all(abs(q.x + 10) < 1e-7 and abs(q.z - top) < 1e-7 for q in ends(e))
        ]
        self.assertEqual((len(lip), len(back), len(foot)), (2, 1, 1))
        return base, lip, back, foot

    def testNoResultCarriesABlownUpTolerance(self):
        # ops#1496: at ORIGIN09 the route's fourth try built one valid solid of the right volume
        # with two vertices of tolerance 0.911 and 0.434 mm (the largest elsewhere is 1e-4); the
        # base less it then came out as 69364 mm3 instead of nothing, and the PartDesign Fillet
        # said it fills a recess. A result is either refused or one valid solid of small
        # tolerances that the next Boolean cuts right
        base, lip, _, _ = self.model(self.ORIGIN09)
        try:
            shape = base.makeFillet(self.R, lip)
        except Part.OCCError:
            return
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        largest = max(x.Tolerance for x in shape.Vertexes + shape.Edges)
        self.assertLessEqual(largest, 1e-2)
        self.assertLess(shape.cut(base).Volume, 1e-3)

    def testTheRoundBuildsAtAnOffOrigin(self):
        # ops#1496: at ORIGIN09 the route's fifth try (the round copied, fuzzy 1e-4) builds once the
        # fourth's blown-up result is refused: the round removes what it removes at the origin,
        # and the next Boolean cuts it right. (The form differs from the origin's: 50 edges, not
        # 53; not checked until measured on macOS too)
        at = {}
        for o in (V(0, 0, 0), self.ORIGIN09):
            base, lip, _, _ = self.model(o)
            shape = base.makeFillet(self.R, lip)
            self.assertTrue(shape.isValid())
            self.assertEqual(len(shape.Solids), 1)
            self.assertLess(shape.cut(base).Volume, 1e-3)
            at[o == self.ORIGIN09] = base.Volume - shape.Volume
        self.assertAlmostEqual(at[False], 16.665, delta=1e-3)
        self.assertAlmostEqual(at[True], at[False], delta=1e-3)

    def testAConcaveEdgeInAnotherGroupIsNotLost(self):
        # Review pr103lip-r1, F1: with the lip's edges, a convex edge and the concave edge at the
        # ramp's foot (one group, no lip) came out valid without the foot's round: 0.69 mm3 of
        # material missing. The foot's round fills the point just inside the corner.
        base, lip, back, foot = self.model()
        inFoot = V(-9.95, 0, self.U + 1.05)
        alone = base.makeFillet(self.R, lip)
        self.assertTrue(alone.isValid())
        self.assertAlmostEqual(base.Volume - alone.Volume, 16.6663, delta=2e-3)
        others = base.makeFillet(self.R, back + foot)
        self.assertTrue(others.isValid())
        self.assertTrue(others.isInside(inFoot, 1e-7, True))
        expected = (base.Volume - alone.Volume) + (base.Volume - others.Volume)
        try:
            shape = base.makeFillet(self.R, lip + back + foot)
        except Part.OCCError:
            return
        if shape.isValid():
            self.assertTrue(shape.isInside(inFoot, 1e-7, True))
            self.assertAlmostEqual(base.Volume - shape.Volume, expected, delta=2e-3)


class ScoopRimUnderALipTest(unittest.TestCase):
    """ops#1053: a round along a scoop's rim that ends under a lip, a strip's width from the corner
    cylinder's tangent line (sk1126's SR model, Onshape RB46). The route under the overhang
    misclassified near-coincident faces in its Booleans by the base's own tolerances (what the
    round removes came out with most of the piece in it); its second try with fuzzy Booleans
    builds it, and the result must not depend on the base's edge tolerances."""

    def model(self, s, lip=1.0):
        # SR(s, L): block x -40..12, y -12..40, z 0..22 + lip, its vertical edge at (12, -12)
        # rounded r 12 about the z axis; a unit sphere scaled (a, a, 14) about (6, -6, 22), cut below
        # z 22 only, its rim ending on the cylinder an arc length s from each tangent line; a
        # cylinder of radius a - 0.4 about (6, -6) through the lip
        t = s / 12.0
        a = math.hypot(12 * math.sin(t) - 6, 6 - 12 * math.cos(t))
        top = 22 + lip
        block = Part.makeBox(52, 52, top, V(-40, -12, 0))
        block = block.cut(Part.makeBox(12, 12, top, V(0, -12, 0)).cut(Part.makeCylinder(12, top)))
        m = FreeCAD.Matrix()
        m.scale(a, a, 14)
        m.move(V(6, -6, 22))
        scoop = Part.makeSphere(1).transformGeometry(m).common(Part.makeBox(200, 200, 72, V(-100, -100, -50)))
        base = block.cut(scoop).cut(Part.makeCylinder(a - 0.4, lip + 1, V(6, -6, 22), V(0, 0, 1)))
        base = base.removeSplitter()

        def kinds(e):
            return [f.Surface.TypeId for f in base.ancestorsOfType(e, Part.Face)]

        rim = [
            e
            for e in base.Edges
            if "Part::GeomCylinder" in kinds(e)
            and any(k not in ("Part::GeomPlane", "Part::GeomCylinder") for k in kinds(e))
        ]
        # The rim's ends on the cylinder at (12 sin t, -12 cos t, 22) and its mirror
        ends = [V(12 * math.sin(t), -12 * math.cos(t), 22), V(12 * math.cos(t), -12 * math.sin(t), 22)]
        for end in ends:
            self.assertTrue(any((v.Point - end).Length < 1e-6 for e in rim for v in e.Vertexes))
        return base, rim

    @staticmethod
    def lip_underside(shape):
        # The planar faces at z 22 facing down: the lip's underside
        return sum(
            f.Area
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.CenterOfMass.z - 22) < 1e-7
            and f.normalAt(*f.Surface.parameter(f.CenterOfMass)).z < -0.999
        )

    def testStripUnderHalfTheRadius(self):
        # RB46 row 4 (L): s 0.3, r 0.8. Onshape: dV -20.466719, the lip underside +1.223935. OCCT's
        # blend on these spline walls is within 0.5 % of Onshape's (LP0: 0.09 % in area; the fork's
        # dV here 0.21 %)
        base, rim = self.model(0.3)
        at = [i for i, e in enumerate(base.Edges) if any(e.isSame(r) for r in rim)]
        results = []
        for tolerance in (None, 1e-6, 3e-6, 7e-6, 1e-5, 3e-5):
            shape = base.copy()
            if tolerance:
                shape.fixTolerance(tolerance, Part.Edge)
            edges = [shape.Edges[i] for i in at]
            with self.subTest(tolerance=tolerance):
                out = shape.makeFillet(0.8, edges)
                self.assertTrue(out.isValid())
                self.assertEqual(len(out.Solids), 1)
                dV = out.Volume - shape.Volume
                self.assertAlmostEqual(dV, -20.466719, delta=0.005 * 20.466719)
                grow = self.lip_underside(out) - self.lip_underside(shape)
                self.assertAlmostEqual(grow, 1.223935, delta=0.005 * 1.223935)
                results.append(out.Volume)
        # The result does not depend on the base's edge tolerances
        for volume in results[1:]:
            self.assertAlmostEqual(volume, results[0], delta=1e-6 * results[0])


class SplineScoopRimUnderALipTest(unittest.TestCase):
    """ops#1471: a round along the rim of a scoop with a B-spline wall, on a convex corner cylinder,
    that ends under a lip a strip's width from the cylinder's tangent lines. What the round removes
    came out of OCCT's cut with the whole piece in it, at strip widths in no order; and with that
    left out the result could have a vertex of tolerance over 0.01 mm. Both refused."""

    @staticmethod
    def ceiling(shape):
        # The lip's underside: the planar faces at z 20 facing down
        return sum(
            f.Area
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.CenterOfMass.z - 20) < 1e-7
            and f.normalAt(*f.Surface.parameter(f.CenterOfMass)).z < -0.999
        )

    @staticmethod
    def model(r, strip, slope):
        # A block of 40, z 0..22, its corner rounded r 10; a scoop 12 deep below z 20, cut along the
        # corner's diagonal u by a biquadratic wall u = h(s, dz) (s across it, dz below z 20). Its rim
        # ends on the cylinder strip * r short of the tangent lines, with du/ds = slope there; the U
        # closes 12 below z 20
        axis, u, w = V(30, 30, 0), V(1, 1, 0).normalize(), V(-1, 1, 0).normalize()
        p = [V(0, 0, 0), V(40, 0, 0), V(40, 30, 0), V(30, 40, 0), V(0, 40, 0)]
        outline = Part.Wire(
            [
                Part.makePolygon(p[:3]),
                Part.Arc(p[2], axis + u * 10, p[3]).toShape(),
                Part.makePolygon([p[3], p[4], p[0]]),
            ]
        )
        block = Part.Face(outline).extrude(V(0, 0, 22))
        angle = math.pi / 4 - strip * r / 10
        across, along = 10 * math.sin(angle), 10 * math.cos(angle)
        c = slope / (2 * across)
        h0 = along - c * across**2
        a = (10 - h0 - 0.09 * 12) / 12**2

        def point(i, j):
            t, z = -12 + 12 * i, 4 + 9 * j
            dz = 20 - z
            return axis + u * (h0 + c * t * t + 0.09 * dz + a * dz * dz) + w * t + V(0, 0, z)

        def poles(f0, fm, f1):
            # A quadratic's poles from its values at 0, 1/2 and 1
            return [f0, fm * 2 - (f0 + f1) * 0.5, f1]

        rows = [poles(*[point(i, j) for j in range(3)]) for i in range(3)]
        net = [list(n) for n in zip(*[poles(*[rows[i][j] for i in range(3)]) for j in range(3)])]
        wall = Part.BSplineSurface()
        wall.buildFromPolesMultsKnots(net, [3, 3], [3, 3], [0, 1], [0, 1], False, False, 2, 2)
        scoop = wall.toShape().extrude(u * 40)
        scoop = scoop.common(Part.makeBox(200, 200, 16, V(-50, -50, 4)))
        base = block.cut(scoop)
        kinds = ["Part::GeomBSplineSurface", "Part::GeomCylinder"]
        rim = [
            e
            for e in base.Edges
            if sorted(f.Surface.TypeId for f in base.ancestorsOfType(e, Part.Face)) == kinds
        ]
        assert len(rim) == 1, "the scoop's rim on the cylinder is one edge"
        return base, rim

    def rounded(self, r, strip, slope):
        base, rim = self.model(r, strip, slope)
        out = base.makeFillet(r, rim)
        self.assertTrue(out.isValid())
        self.assertEqual(len(out.Solids), 1)
        # The lip's underside grows over what the round removed, by less than a band r wide
        grown = self.ceiling(out) - self.ceiling(base)
        self.assertGreater(grown, 0)
        self.assertLess(grown, rim[0].Length * r)
        self.assertLessEqual(max(v.Tolerance for v in out.Vertexes), 1e-2)
        return base.Volume - out.Volume, len(out.Faces)

    def testEveryStripWidthBuilds(self):
        # The rim gets shorter as the strip widens: what the round removes falls steadily
        removed, faces = [], set()
        for k in range(4, 14):  # strips of 2.0 to 6.5 % of the radius
            with self.subTest(strip=k * 0.005):
                volume, count = self.rounded(1.0, k * 0.005, 1.5)
                removed.append(volume)
                faces.add(count)
        self.assertEqual(len(removed), 10)
        self.assertEqual(len(faces), 1)
        for before, after in zip(removed, removed[1:]):
            self.assertGreater(before, after)
        for i in range(1, 9):
            self.assertAlmostEqual(removed[i], (removed[i - 1] + removed[i + 1]) / 2, delta=2e-4)

    def testOtherRadiiAndSlopes(self):
        for r, strip, slope in (
            (1.0, 0.029, 1.5),
            (1.0, 0.06, 1.55),
            (1.0, 0.025, 1.6),
            (2.0, 0.05, 1.4),
            (2.0, 0.07, 1.5),
            (0.7, 0.05, 1.6),
        ):
            with self.subTest(r=r, strip=strip, slope=slope):
                volume, _ = self.rounded(r, strip, slope)
                self.assertGreater(volume, 0)

    def testNoLooseEdgeInAFace(self):
        # ops#1553: a piece of the round's tangent intersection with the wall stayed in the round's
        # face as a wire of INTERNAL edges (1, 4, 1 and 8 edges here before)
        for r, strip, slope in (
            (3.0, 0.126, 1.92),
            (1.0, 0.053, 1.06),
            (0.8, 0.22, 1.65),
            (2.0, 0.334, 1.18),
        ):
            with self.subTest(r=r, strip=strip, slope=slope):
                base, rim = self.model(r, strip, slope)
                out = base.makeFillet(r, rim)
                self.assertTrue(out.isValid())
                self.assertEqual(len(out.Solids), 1)
                loose = [
                    e
                    for f in out.Faces
                    for w in f.Wires
                    for e in w.Edges
                    if e.Orientation in ("Internal", "External")
                ]
                self.assertEqual(loose, [])
                # Every edge bounds two faces (or one twice, a seam)
                for e in out.Edges:
                    uses = sum(x.isSame(e) for f in out.Faces for w in f.Wires for x in w.Edges)
                    self.assertEqual(uses, 2)


class CurvedWallEndTest(unittest.TestCase):
    """A full round of a curved wall's flat end (ops#640, the native replica's #150; Onshape's FR1,
    exact): the end's two straight edges lie between the end face and a cylinder, and rounds of
    half the wall's thickness share their centre, at the wall's middle radius Rm, r from the end.
    The end face is consumed: between the end and the centre's meridian the annular sector goes and
    a half disc stays, h (beta (Ro^2 - Ri^2) / 2 - pi r^2 / 2) with sin beta = r / Rm."""

    def wall(self, inner, outer, height):
        sector = Part.makeCylinder(outer, height, V(0, 0, 0), V(0, 0, 1), 90).cut(
            Part.makeCylinder(inner, height + 2, V(0, 0, -1))
        )
        edges = [
            e
            for e in sector.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.Vertexes[0].Point.y) < 1e-9
            and abs(e.Vertexes[1].Point.y) < 1e-9
            and abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) < 1e-9
        ]
        self.assertEqual(len(edges), 2)
        return sector, edges

    def testFullRoundOfACurvedWallsEnd(self):
        for inner, outer, height, volume in ((10, 11.5, 4, 100.34700), (10, 12, 3, None)):
            with self.subTest(inner=inner, outer=outer):
                sector, edges = self.wall(inner, outer, height)
                r = (outer - inner) / 2
                beta = math.asin(r / ((inner + outer) / 2))
                removed = height * (beta * (outer**2 - inner**2) / 2 - math.pi * r * r / 2)
                if volume is not None:
                    self.assertAlmostEqual(sector.Volume - removed, volume, delta=1e-5)  # FR1
                shape = sector.makeFillet(r, edges)
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertAlmostEqual(shape.Volume, sector.Volume - removed, delta=1e-6)

    def testChamferOfACurvedWallsEndIsTheChordRule(self):
        # ops#987: OCCT fails; the construction builds each edge's chamfer by Onshape's chord rule
        # (on the end face at w from the edge, on the cylinder at the same straight-line distance
        # w). Per edge, h times the triangle of the corner and the two points, plus the outer
        # cylinder's segment over its chord, less the inner's. At w = half the wall's thickness the
        # two chamfers meet on the end face's middle line and the end face goes (7 faces)
        sector, edges = self.wall(10, 11.5, 4)
        for w, faces in ((0.5, 8), (0.75, 7)):
            with self.subTest(w=w):
                removed = 0.0
                for R, inside in ((11.5, True), (10.0, False)):
                    theta = 2 * math.asin(w / (2 * R))
                    segment = R * R * (theta - math.sin(theta)) / 2
                    along = R - w if inside else R + w
                    triangle = abs((along - R) * R * math.sin(theta)) / 2
                    removed += 4 * (triangle + segment if inside else triangle - segment)
                shape = sector.makeChamfer(w, edges)
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertEqual(len(shape.Faces), faces)
                self.assertAlmostEqual(sector.Volume - shape.Volume, removed, delta=1e-6)

    def testFullRoundOfAWallOnABase(self):
        # ops#640 F1. The round ends square on the base's top: it removes the section over the
        # wall's height, the wall's top loses the section and the base's top gains it, and a half
        # cylinder takes the wall's end. Flush with the base's end and unrefined,
        # four edges meet at each foot (the end face and the base's are two faces in one plane);
        # refined (as Onshape's bodies are) or standing on the base, three.
        section, removed, side = wall_end_round(10, 11.5, 4)
        self.assertAlmostEqual(removed, 101.3164 - 100.3470, delta=1e-4)  # Onshape's FR1
        for start, refined, meeting in ((0, False, 4), (0, True, 3), (-10, False, 3)):
            with self.subTest(start=start, refined=refined):
                shape, edges = curved_wall_on_base(start, refined)
                self.assertEqual(edge_count_at(shape, (10, 0, 2)), meeting)
                self.assertEqual(edge_count_at(shape, (11.5, 0, 2)), meeting)
                result = shape.makeFillet(0.75, edges)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                self.assertAlmostEqual(result.Volume, shape.Volume - removed, delta=1e-6)
                self.assertAlmostEqual(result.Area, shape.Area - side, delta=1e-6)
                # One blend face, the half cylinder, as Onshape's (ops#900), and the wall's end
                # face goes unless it is also the base's (refined and flush)
                blends = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCylinder"
                          and abs(f.Surface.Radius - 0.75) < 1e-7]
                self.assertEqual(len(blends), 1)
                self.assertAlmostEqual(sum(f.Area for f in blends), math.pi * 0.75 * 4, delta=1e-6)
                shared = refined and start == 0
                self.assertEqual(len(result.Faces), len(shape.Faces) + (1 if shared else 0))
                # The base is untouched: below its top the result is the base
                below = result.common(Part.makeBox(40, 40, 2, V(-20, -20, 0)))
                base = shape.common(Part.makeBox(40, 40, 2, V(-20, -20, 0)))
                self.assertAlmostEqual(below.Volume, base.Volume, delta=1e-6)

    def testWallFlushWithItsBaseStillRefusesAChain(self):
        # A split on the wall's own cylinder too (the base's inner radius the wall's): the base's
        # straight edge below the foot runs on from the picked one, and the round would have to
        # run on down it. Still refused, loudly, as before F1
        base = Part.makeCylinder(13.5, 2, V(0, 0, 0), V(0, 0, 1), 90).cut(
            Part.makeCylinder(10, 4, V(0, 0, -1))
        )
        wall = Part.makeCylinder(11.5, 4, V(0, 0, 2), V(0, 0, 1), 90).cut(
            Part.makeCylinder(10, 6, V(0, 0, 1))
        )
        shape = base.fuse(wall)
        edges = [edge_between(shape, (x, 0, 2), (x, 0, 6)) for x in (10, 11.5)]
        with self.assertRaises(Part.OCCError):
            shape.makeFillet(0.75, edges)


def wall_on_a_chamfered_rim(inset=0.0, chamfer=1.5):
    """ops#640 (the replica's #150, a full round at half a wall on a chamfered rim): a plate z -t..0
    (t 1.5), a box (y >= 0) and a half disc (y < 0) of radius Ro (11) whose rim is chamfered through
    the whole thickness (a cone from Ro - chamfer at z -t to Ro at z 0), and a wall of thickness t,
    -135..-45 deg, z 0..4, whose outer cylinder is `inset` inside the rim. At 0 it stands flush on
    the rim, and each outer end edge's foot has four edges and four faces: the wall's end, its outer
    cylinder, the plate's top and the cone. Returns the solid, the wall's four end edges, and the
    wall's inner and outer radii."""
    t = 1.5
    outer = 11.0
    h = 4.0
    wo = outer - inset
    wi = wo - t
    box = Part.makeBox(2 * outer, 15.0, t, V(-outer, 0, -t))
    cone = Part.makeCone(outer - chamfer, outer, t, V(0, 0, -t))
    half = cone.common(Part.makeBox(2 * outer + 2, outer + 1, t + 2, V(-outer - 1, -outer - 1, -t - 1)))
    plate = box.fuse(half).removeSplitter()
    ring = Part.makeCylinder(wo, h, V(0, 0, 0), V(0, 0, 1), 360).cut(
        Part.makeCylinder(wi, h, V(0, 0, 0))
    )
    sector = ring.common(
        Part.makeCylinder(wo + 1, h, V(0, 0, 0), V(0, 0, 1), 90).rotated(V(0, 0, 0), V(0, 0, 1), -135)
    )
    shape = plate.fuse(sector).removeSplitter()
    edges = []
    for e in shape.Edges:
        if e.Curve.TypeId != "Part::GeomLine" or len(e.Vertexes) != 2:
            continue
        a, b = e.Vertexes[0].Point, e.Vertexes[1].Point
        if abs(a.x - b.x) > 1e-9 or abs(a.y - b.y) > 1e-9 or abs(abs(a.z - b.z) - h) > 1e-9:
            continue
        if min(abs(math.hypot(a.x, a.y) - r) for r in (wo, wi)) < 1e-6 and a.y < 0:
            edges.append(e)
    return shape, edges, wi, wo


class WallOnAChamferedRimTest(unittest.TestCase):
    """A full round at half a wall whose outer face stands flush on a chamfered rim (ops#640, the
    replica's #150, refused by F1 as "a vertex where 4 edges meet"). The cone meets each outer
    foot only through the rim, which lies in the plate's top, and lies wholly below it; the round
    ends on the plate's top as it does on a plain plate (FR1 at each end), and the plate, its cone
    included, is untouched."""

    def check(self, inset, chamfer, feet):
        shape, edges, wi, wo = wall_on_a_chamfered_rim(inset, chamfer)
        self.assertEqual(len(edges), 4)
        self.assertEqual(
            sorted(edge_count_at(shape, min(e.Vertexes, key=lambda v: v.Point.z).Point) for e in edges),
            feet,
        )
        section, removed, side = wall_end_round(wi, wo, 4.0)
        result = shape.makeFillet((wo - wi) / 2, edges)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        expected = shape.Volume - 2 * removed
        self.assertAlmostEqual(result.Volume, expected, delta=1e-6 * expected)
        # The plate is untouched: below its top the result is the plate, the cone's area unchanged
        below = Part.makeBox(40, 40, 1.5, V(-20, -20, -1.5))
        self.assertAlmostEqual(
            result.common(below).Volume, shape.common(below).Volume, delta=1e-6 * expected
        )
        def cones(s):
            return sum(f.Area for f in s.Faces if f.Surface.TypeId == "Part::GeomCone")
        self.assertGreater(cones(shape), 0)
        self.assertAlmostEqual(cones(result), cones(shape), delta=1e-6)
        # The PartDesign feature refines; the raw result keeps the boolean's splits
        self.assertEqual(len(result.removeSplitter().Faces), len(shape.Faces))
        return result, cones(result)

    def testFullRoundOfAWallFlushOnAChamferedRim(self):
        for chamfer in (1.5, 0.8):
            with self.subTest(chamfer=chamfer):
                result, cone = self.check(0.0, chamfer, [3, 3, 4, 4])
                if chamfer == 1.5:
                    # Closed form (Onshape's check, oracle 14, notes/onshape-facts.md PB2): faces
                    # 13 -> 13; A 1281.195348 -> 1276.034170, the plate (top, bottom, sides, the two
                    # c t / 2 triangles at y = 0, the cone) and the wall (h (pi/2 (Ri + Ro) + 2 t))
                    # less wall_end_round's side at each end; the cone's area, half a frustum
                    # pi (2 R - c) sqrt(c^2 + t^2) / 2, 68.309325 unchanged
                    self.assertEqual(len(result.removeSplitter().Faces), 13)
                    self.assertAlmostEqual(result.Area, 1276.034170, delta=1e-6 * 1276.034170)
                    self.assertAlmostEqual(cone, 68.309325, delta=1e-6 * 68.309325)

    def testFullRoundOfAWallInsideAChamferedRim(self):
        # The control: the wall 0.2 inside the rim, three edges at every foot (F1 built it)
        self.check(0.2, 1.5, [3, 3, 3, 3])


def cusped_chamfer_volume(r, a, b):
    """The triangle (a on the end wall, b along the tunnel) swept round the half circle r and cut
    by the planes y = +-r: the integral over rho in [r, r + a] of 2 rho asin(r / rho) b (r + a - rho) / a."""

    def s(p):
        return math.sqrt(p * p - r * r)

    def f1(p):
        return p * p / 2 * math.asin(r / p) + r / 2 * s(p)

    def f2(p):
        return p**3 / 3 * math.asin(r / p) + r / 6 * (p * s(p) + r * r * math.log(p + s(p)))

    def g(p):
        return 2 * (r + a) * f1(p) - 2 * f2(p)

    return b / a * (g(r + a) - g(r))


class CuspTest(unittest.TestCase):
    """Case Base #76, designed (oracle 17 Q-CUSP, facts CU1-CU5): a tunnel r 5 along x through a block,
    and a slot as wide as the tunnel above its axis from x 15 on. The tunnel's upper half circle on the
    slot's end wall ends in cusps, where the slot's walls are tangent to the tunnel. Onshape chamfers
    it and ends the chamfer face on the wall planes y = +-5; OCCT left a face of zero width (two
    distances), or built a valid result removing ten times as much (equal distance)."""

    def slot(self, seam):
        V = FreeCAD.Vector
        block = Part.makeBox(30, 30, 20, V(0, -15, 0))
        tunnel = Part.makeCylinder(5, 32, V(-1, 0, 10), V(1, 0, 0))
        # turn the tunnel about its axis until its seam (a line edge) lies along `seam`
        line = [e for e in tunnel.Edges if e.Curve.TypeId == "Part::GeomLine"][0]
        p = line.Vertexes[0].Point
        now = V(0, p.y, p.z - 10)
        angle = math.degrees(math.atan2(now.cross(seam).x, now.dot(seam)))
        tunnel.rotate(V(0, 0, 10), V(1, 0, 0), angle)
        shape = block.cut(tunnel).cut(Part.makeBox(16, 10, 11, V(15, -5, 10)))
        rim = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.BoundBox.XMin - 15) < 1e-7
            and abs(e.BoundBox.XMax - 15) < 1e-7
            and e.BoundBox.ZMin > 10 - 1e-7
        ]
        return shape, rim

    def testChamfersAsOnshape(self):
        V = FreeCAD.Vector
        # the seam below the rim, on its top (the rim in two pieces), and on the cusp (as in Case Base)
        for seam in (V(0, 0, -1), V(0, 0, 1), V(0, 1, 0)):
            shape, rim = self.slot(seam)
            for wall, tunnel in ((1, 1), (1, 3), (3, 1)):
                with self.subTest(seam=tuple(seam), wall=wall, tunnel=tunnel):
                    if wall == tunnel:
                        result = shape.makeChamfer(wall, rim)
                    else:
                        # The first distance is on the edge's first face, here the tunnel
                        first = shape.ancestorsOfType(rim[0], Part.Face)[0]
                        on_tunnel = first.Surface.TypeId == "Part::GeomCylinder"
                        result = shape.makeChamfer(
                            tunnel if on_tunnel else wall, wall if on_tunnel else tunnel, rim
                        )
                    self.assertTrue(result.isValid())
                    expected = cusped_chamfer_volume(5, wall, tunnel)
                    self.assertAlmostEqual(shape.Volume - result.Volume, expected, delta=1e-6 * expected)
                    self.assertEqual(len(result.Faces), len(shape.Faces) + len(rim))

    def testStripEndingOnAnElbow(self):
        """Case Base #76 as built: the tunnel ends 3 behind the end wall in an elbow turning up, and
        the 3 along the tunnel ends exactly on the tangent edge into it. The elbow only gains the
        cusps' vertices on that edge; the chamfer is CU1's (Onshape's on the replica's own body)"""
        V = FreeCAD.Vector
        block = Part.makeBox(30, 30, 20, V(0, -15, 0))
        tunnel = Part.makeCylinder(5, 19, V(12, 0, 10), V(1, 0, 0))
        disc = Part.Face(Part.Wire(Part.makeCircle(5, V(12, 0, 10), V(1, 0, 0))))
        elbow = disc.revolve(V(12, 0, 18), V(0, 1, 0), 90)
        riser = Part.makeCylinder(5, 3, V(4, 0, 18), V(0, 0, 1))
        shape = block.cut(tunnel).cut(elbow).cut(riser).cut(Part.makeBox(16, 10, 11, V(15, -5, 10)))
        shape = shape.removeSplitter()
        self.assertTrue(shape.isValid())
        rim = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.BoundBox.XMin - 15) < 1e-7
            and abs(e.BoundBox.XMax - 15) < 1e-7
            and e.BoundBox.ZMin > 10 - 1e-7
        ]
        self.assertTrue(rim)
        first = shape.ancestorsOfType(rim[0], Part.Face)[0]
        on_tunnel = first.Surface.TypeId == "Part::GeomCylinder"
        result = shape.makeChamfer(3 if on_tunnel else 1, 1 if on_tunnel else 3, rim)
        self.assertTrue(result.isValid())
        expected = cusped_chamfer_volume(5, 1, 3)
        self.assertAlmostEqual(shape.Volume - result.Volume, expected, delta=1e-6 * expected)
        self.assertEqual(len(result.Faces), len(shape.Faces) + len(rim))

class CuspRefusalTest(unittest.TestCase):
    """Kernel layer step 1 (notes/kernel-layer.md P5, ops#640): a chamfer whose edge ends in a cusp is
    the exact construction's or an error that names the edge. OCCT's result, valid or not, is never
    kept where the construction refuses (Sean's ruling of 11-13: build like Onshape, else refuse
    loudly); it was, with no warning at all (Case Base #76)."""

    def slotWithACone(self):
        """CuspTest's slot with a cone frustum (r 3 to 2, 4 high) standing on the block's top away
        from the slot. Returns the body, the cusped rim and the frustum's top circle: an edge on a
        cone, which the construction refuses and OCCT chamfers (5.326054 removed at 1, alone)."""
        slot, _ = CuspTest().slot(V(0, 0, -1))
        shape = slot.fuse(Part.makeCone(3, 2, 4, V(6, 10, 20))).removeSplitter()
        circles = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomCircle"]
        rim = [
            e
            for e in circles
            if abs(e.BoundBox.XMin - 15) < 1e-7
            and abs(e.BoundBox.XMax - 15) < 1e-7
            and e.BoundBox.ZMin > 10 - 1e-7
        ]
        top = [e for e in circles if abs(e.BoundBox.ZMin - 24) < 1e-7]
        self.assertEqual((len(rim), len(top)), (1, 1))
        return shape, rim, top

    def testAChamferTheConstructionRefusesRaisesNamingTheEdge(self):
        # The rim and the cone's edge in one chamfer of 1: the construction refuses the selection
        # for the cone, and OCCT built both, valid, taking 45.885194 at the rim where the cusped
        # section is 6.608946. makeChamfer returned that; now the error names the rim, not the cone
        shape, rim, top = self.slotWithACone()
        alone = shape.makeChamfer(1, top)
        self.assertTrue(alone.isValid())
        self.assertAlmostEqual(shape.Volume - alone.Volume, 5.326054, delta=1e-4)
        name = "Edge%d" % next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(rim[0]))
        with self.assertRaises(Exception) as caught:
            shape.makeChamfer(1, rim + top)
        message = str(caught.exception)
        self.assertIn("The chamfer of %s ends in a cusp" % name, message)
        self.assertIn("exact construction refused", message)

    def testTheFeatureFailsWithTheSameError(self):
        shape, rim, top = self.slotWithACone()
        doc = FreeCAD.newDocument("CuspRefusalTest")
        try:
            base = doc.addObject("Part::Feature", "Base")
            base.Shape = shape
            chamfer = doc.addObject("Part::Chamfer", "Chamfer")
            chamfer.Base = base
            picked = [
                next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(edge)) for edge in rim + top
            ]
            chamfer.Edges = [(i, 1, 1) for i in picked]
            doc.recompute()
            self.assertFalse(chamfer.isValid())
            self.assertIn("ends in a cusp", chamfer.getStatusString())
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testChamfersPastTheTopAreCutOffByIt(self):
        # The slot alone, 6 on both faces: the strip on the end wall runs past the block's top (10
        # above the tunnel's axis) and is cut off by it. The cusped section's integral, over the
        # wall's part below the top (the midpoint rule on 2000 x 400 cells, good to 1e-4)
        shape, rim = CuspTest().slot(V(0, 0, -1))
        r, a, top, n, m = 5.0, 6.0, 10.0, 2000, 400
        expected = 0.0
        for i in range(n):
            y = -r + (i + 0.5) * 2 * r / n
            z0 = math.sqrt(r * r - y * y)
            z1 = min(math.sqrt((r + a) ** 2 - y * y), top)
            for j in range(m):
                z = z0 + (j + 0.5) * (z1 - z0) / m
                expected += (r + a - math.hypot(y, z)) * (z1 - z0) / m * 2 * r / n
        result = shape.makeChamfer(6, rim)
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(shape.Volume - result.Volume, expected, delta=1e-3)

    def testChamfersTheConstructionBuildsStay(self):
        # The control: within the wall the construction builds them, exact (CuspTest's values)
        shape, rim = CuspTest().slot(V(0, 0, -1))
        for size in (1, 4, 4.9):
            with self.subTest(size=size):
                result = shape.makeChamfer(size, rim)
                self.assertTrue(result.isValid())
                expected = cusped_chamfer_volume(5, size, size)
                self.assertAlmostEqual(shape.Volume - result.Volume, expected, delta=1e-6 * expected)
                self.assertEqual(len(result.Faces), len(shape.Faces) + 1)


class VolumeSignTest(unittest.TestCase):
    """The dress-up's volume-sign post-condition (kernel layer, ops#762): a round or chamfer of convex
    edges only removes material. OCCT's round of a regular 100-gon prism's top rim (sides 2, r 0.2)
    passes isValid() with every round face untrimmed at the 3.6 degree corners, and adds 5.39 mm3
    where 1.714 is removed; makeFillet returned it. Now it is built right or refused."""

    @staticmethod
    def prism(n, side=2.0, height=3.0):
        radius = side / (2 * math.sin(math.pi / n))
        points = [
            V(radius * math.cos(2 * math.pi * k / n), radius * math.sin(2 * math.pi * k / n), 0)
            for k in range(n)
        ]
        shape = Part.Face(Part.makePolygon(points + points[:1])).extrude(V(0, 0, height))
        rim = [e for e in shape.Edges if abs(e.BoundBox.ZMin - height) < 1e-9]
        return shape, rim

    @staticmethod
    def removed(n, r, side=2.0):
        """The rim's round of a regular n-gon prism: at the depth h below the top the section is the
        polygon offset inward by d = r - sqrt(r^2 - (r - h)^2), its area A - P d + n tan(pi/n) d^2
        (the rounds meet in mitres over the corners). Integrated over h in [0, r]."""
        return n * side * r * r * (1 - math.pi / 4) - n * math.tan(math.pi / n) * r**3 * (
            5 / 3 - math.pi / 2
        )

    def testARimOfFiftySidesIsOcctsAndRight(self):
        shape, rim = self.prism(50)
        self.assertEqual(len(rim), 50)
        result = shape.makeFillet(0.2, rim)
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(shape.Volume - result.Volume, self.removed(50, 0.2), delta=1e-5)

    def testARimOfAHundredSidesIsRightOrRefused(self):
        shape, rim = self.prism(100)
        self.assertEqual(len(rim), 100)
        self.assertAlmostEqual(self.removed(100, 0.2), 1.714405, delta=1e-6)
        try:
            result = shape.makeFillet(0.2, rim)
        except Exception as e:
            self.assertIn("adds material", str(e))
            self.assertIn("where a dress-up of convex edges only removes it", str(e))
            return
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(shape.Volume - result.Volume, self.removed(100, 0.2), delta=1e-5)

    def testTheFeatureIsRightOrFailsToo(self):
        shape, rim = self.prism(100)
        doc = FreeCAD.newDocument("VolumeSignTest")
        try:
            base = doc.addObject("Part::Feature", "Base")
            base.Shape = shape
            fillet = doc.addObject("Part::Fillet", "Fillet")
            fillet.Base = base
            fillet.Edges = [
                (i, 0.2, 0.2) for i, e in enumerate(shape.Edges, 1) if any(e.isSame(x) for x in rim)
            ]
            doc.recompute()
            if fillet.isValid():
                removed = shape.Volume - fillet.Shape.Volume
                self.assertAlmostEqual(removed, self.removed(100, 0.2), delta=1e-5)
            else:
                self.assertIn("adds material", fillet.getStatusString())
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testConcaveEdgesAddAndConvexRemove(self):
        # Controls: the sign rule passes OCCT's ordinary results both ways
        box = Part.makeBox(10, 10, 10)
        edge = edge_between(box, (0, 0, 10), (10, 0, 10))
        self.assertAlmostEqual(
            box.Volume - box.makeFillet(1, [edge]).Volume, fillet_section(1) * 10, delta=1e-6
        )
        step = box.cut(Part.makeBox(10, 5, 5, V(0, 0, 5)))
        inner = edge_between(step, (0, 5, 5), (10, 5, 5))
        self.assertAlmostEqual(
            step.makeFillet(1, [inner]).Volume - step.Volume, fillet_section(1) * 10, delta=1e-6
        )
        self.assertAlmostEqual(step.makeChamfer(1, [inner]).Volume - step.Volume, 5, delta=1e-6)


def tight_plate(radii, scoop=False):
    """A 30 x 20 x 5 plate whose four vertical corners are rounded radii, at (0, 0), (30, 0),
    (30, 20) and (0, 20). With scoop, a vertical cylinder R 7.5 about (27, 3) is cut out first,
    and radii[1] rounds its two edges against the walls."""
    box = Part.makeBox(30, 20, 5)
    if scoop:
        box = box.cut(Part.makeCylinder(7.5, 7, V(27, 3, -1), V(0, 0, 1)))

    def vertical(shape):
        return [
            e
            for e in shape.Edges
            if abs(e.BoundBox.ZLength - 5) < 1e-9
            and e.BoundBox.XLength < 1e-9
            and e.BoundBox.YLength < 1e-9
        ]

    shape = box
    for (x, y), radius in zip(((0, 0), (30, 0), (30, 20), (0, 20)), radii):
        if scoop and (x, y) == (30, 0):
            edges = [
                e
                for e in vertical(shape)
                if (abs(e.BoundBox.YMin) < 1e-6 and 1 < e.BoundBox.XMin < 29)
                or (abs(e.BoundBox.XMin - 30) < 1e-6 and 1 < e.BoundBox.YMin < 19)
            ]
        else:
            edges = [
                e
                for e in vertical(shape)
                if abs(e.BoundBox.XMin - x) < 1e-6 and abs(e.BoundBox.YMin - y) < 1e-6
            ]
        shape = shape.makeFillet(radius, edges)
    return shape


class TightWallArcTest(unittest.TestCase):
    """The top rim's round r = 1.5 of a plate whose wall arc rho is below r (ops#640, C4 shape A,
    notes/fillet-tight-arc.md): no ball of radius r fits the arc, and Onshape's corner is the canal
    surface of a ball of radius rho whose centre keeps the same depth from both neighbouring walls,
    rising from the wall arc at depth r to the apex on the top, where the neighbours' rounds' top
    edges cross. OCCT's own result is valid but wrong there. Expected values: Onshape's (oracle 17,
    Q-TIGHT TA1-TA3: volume, area, faces, the corner face's area); the wall arc stays a circle."""

    def round(self, base, r=1.5):
        top = [
            e
            for e in base.Edges
            if abs(e.BoundBox.ZMin - 5) < 1e-9 and abs(e.BoundBox.ZMax - 5) < 1e-9
        ]
        return base.makeFillet(r, top)

    def check(self, shape, onshape, apexes, arcs, r=1.5, rho=1.0):
        volume, area, faces, cornerArea = onshape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-3)
        self.assertAlmostEqual(shape.Area, area, delta=1e-3)
        refined = shape.removeSplitter()
        self.assertEqual(len(refined.Faces), faces)
        free = [
            f.Area
            for f in refined.Faces
            if f.Surface.TypeId
            not in ("Part::GeomPlane", "Part::GeomCylinder", "Part::GeomToroid", "Part::GeomSurfaceOfRevolution")
        ]
        self.assertEqual(len(free), len(apexes))
        for a in free:
            self.assertAlmostEqual(a, cornerArea, delta=1e-4)
        for apex in apexes:
            self.assertLess(min((v.Point - apex).Length for v in shape.Vertexes), 1e-6)
        def wallArc(edge, centre):
            try:
                curve = edge.Curve
            except TypeError:  # a curve type without a Python wrapper: not a circle
                return False
            return (
                curve.TypeId == "Part::GeomCircle"
                and abs(curve.Radius - rho) < 1e-9
                and abs(edge.BoundBox.ZMin - (5 - r)) < 1e-9
                and abs(edge.BoundBox.ZMax - (5 - r)) < 1e-9
                and (V(curve.Center.x, curve.Center.y, 0) - centre).Length < 1e-9
            )

        for centre in arcs:
            # The wall arc at depth r survives whole, a circle
            self.assertTrue(any(wallArc(e, centre) for e in shape.Edges))

    def testWallArcBelowTheRound(self):
        # TA1 (rho 1) and TA2 (rho 0.5): the neighbours are the plate's straight walls
        for rho, onshape in (
            (1.0, (2902.820914, 1589.230881, 18, 2.435593)),
            (0.5, (2903.543273, 1590.464844, 18, 1.257495)),
        ):
            with self.subTest(rho=rho):
                shape = self.round(tight_plate([4.0, rho, 4.0, 4.0]))
                apex = V(30 - 1.5, 1.5, 5)
                self.check(shape, onshape, [apex], [V(30 - rho, rho, 0)], rho=rho)

    def testWallArcsBetweenAScoopAndAWall(self):
        # TA3: a concave scoop R 7.5 about (27, 3) between the walls, joined to each by an arc
        # rho 1; the arcs' centres at 1 from the wall and 8.5 from the scoop's axis
        shape = self.round(tight_plate([4.0, 1.0, 4.0, 4.0], scoop=True))
        s = math.sqrt(8.5**2 - 2**2)
        centres = [V(29, 3 + s, 0), V(27 - s, 1, 0)]
        # The apexes at 1.5 from the wall and 9 from the scoop's axis
        t = math.sqrt(9**2 - 1.5**2)
        apexes = [V(28.5, 3 + t, 5), V(27 - t, 1.5, 5)]
        self.check(shape, (2416.468426, 1380.349941, 22, 2.821144), apexes, centres)

    def scalloped(self, hole):
        """A plate 60 x 40 x 6: two opposite corners rounded 5, the other two scalloped by a
        concave cylinder R 8 about the corner's edge, joined to both walls by arcs rho 1: four wall
        arcs tighter than the round 1.5875, each between a plane and the scoop. With hole, a
        through hole R 4 that touches both straight top edges of the round beside a rounded corner
        (the lid's hole). Returns the plate, its top rim (without the hole's) and the round."""
        lx, ly, top, big, scoop, rho, r = 60.0, 40.0, 6.0, 5.0, 8.0, 1.0, 1.5875
        k = math.sqrt((scoop + rho) ** 2 - rho**2)
        a = math.degrees(math.atan2(rho, k))

        def arc(cx, cy, radius, a0, a1):
            circle = Part.Circle(V(cx, cy, 0), V(0, 0, 1), radius)
            return Part.ArcOfCircle(circle, math.radians(a0), math.radians(a1)).toShape()

        def half():
            return [
                Part.makeLine(V(big, 0, 0), V(lx - k, 0, 0)),
                arc(lx - k, rho, rho, -90, -a),
                arc(lx, 0, scoop, 90 + a, 180 - a),
                arc(lx - rho, k, rho, -(90 - a), 0),
                Part.makeLine(V(lx, k, 0), V(lx, ly - big, 0)),
                arc(lx - big, ly - big, big, 0, 90),
            ]

        other = half()
        for e in other:
            e.rotate(V(lx / 2, ly / 2, 0), V(0, 0, 1), 180)
        plate = Part.Face(Part.Wire(Part.__sortEdges__(half() + other))).extrude(V(0, 0, top))
        if hole:
            centre = V(lx - r - 4, ly - r - 4, -1)
            plate = plate.cut(Part.makeCylinder(4, top + 2, centre, V(0, 0, 1)))
        rim = [
            e
            for e in plate.Edges
            if abs(e.BoundBox.ZMin - top) < 1e-9
            and abs(e.BoundBox.ZMax - top) < 1e-9
            and not (abs(e.BoundBox.XLength - 8) < 1e-6 and abs(e.BoundBox.YLength - 8) < 1e-6)
        ]
        return plate, rim, r

    def testFourWallArcsOnOneRim(self):
        # Case Lid #121's rim, designed (probes/c4/rim_four.py): the whole top rim of the scalloped
        # plate, 12 edges with four tight wall arcs. A whole loop on a plane face with walls square
        # to it is assembled directly (notes/boolean-free-mitre.md): each tight arc's face is the
        # canal patch, its sides the neighbouring rounds' ends, and the neighbours' top edges cross
        # in one vertex, at r from the wall and 8 + r from the scoop's axis. One face per rim
        # edge; the four patches are equal by the model's symmetries. The patch's area and the
        # volume have no closed form: they are the construction by Booleans' on the same model
        # (lx6 adf71674be, where it took 60 s), whose patches lie on the canal surface to 2e-14.
        # With the hole, its rim touches two top edges: the top plane comes out in two faces, as
        # in Onshape, the smaller between the hole and the corner's top edges:
        # 4^2 - 4 pi - (5 - r)^2 (1 - pi/4)
        for hole, volume in ((False, 13627.9151), (True, 13326.3222)):
            with self.subTest(hole=hole):
                plate, rim, r = self.scalloped(hole)
                self.assertEqual(len(rim), 12)
                result = plate.makeFillet(r, rim)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                self.assertEqual(len(result.Faces), len(plate.Faces) + 12 + (1 if hole else 0))
                analytic = ("Part::GeomPlane", "Part::GeomCylinder", "Part::GeomToroid")
                free = [f for f in result.Faces if f.Surface.TypeId not in analytic]
                self.assertEqual(len(free), 4)
                for f in free:
                    self.assertEqual(f.Surface.TypeId, "Part::GeomBSplineSurface")
                    self.assertAlmostEqual(f.Area, 2.364206, delta=1e-5)
                self.assertAlmostEqual(result.Volume, volume, delta=1e-3)
                t = math.sqrt((8 + r) ** 2 - r**2)
                for apex in (V(60 - t, r, 6), V(60 - r, t, 6), V(t, 40 - r, 6), V(r, 40 - t, 6)):
                    self.assertLess(min((v.Point - apex).Length for v in result.Vertexes), 1e-6)
                tops = [
                    f
                    for f in result.Faces
                    if f.Surface.TypeId == "Part::GeomPlane"
                    and abs(f.BoundBox.ZMin - 6) < 1e-9
                    and abs(f.BoundBox.ZMax - 6) < 1e-9
                ]
                self.assertEqual(len(tops), 2 if hole else 1)
                if hole:
                    island = 16 - 4 * math.pi - (5 - r) ** 2 * (1 - math.pi / 4)
                    self.assertAlmostEqual(min(f.Area for f in tops), island, delta=1e-6)

    def testAHoleCrossingTheTopEdgeIsNotBuiltDirectly(self):
        # The same plate with the hole 0.5 further out: its rim crosses the round's top edges, so
        # the hole's wall cuts into the round. That is not the direct assembly's case (it refuses,
        # and the construction by Booleans or OCCT answers): whatever is returned is valid and
        # removes material from the plate, and nothing is pinched off the top
        plate, rim, r = self.scalloped(False)
        centre = V(60 - r - 4 + 0.5, 40 - r - 4 + 0.5, -1)
        plate = plate.cut(Part.makeCylinder(4, 8, centre, V(0, 0, 1)))
        rim = [
            e
            for e in plate.Edges
            if abs(e.BoundBox.ZMin - 6) < 1e-9
            and abs(e.BoundBox.ZMax - 6) < 1e-9
            and not (abs(e.BoundBox.XLength - 8) < 1e-6 and abs(e.BoundBox.YLength - 8) < 1e-6)
        ]
        self.assertEqual(len(rim), 12)
        try:
            result = plate.makeFillet(r, rim)
        except (Part.OCCError, FreeCAD.Base.CADKernelError):
            # ops#1027: the round overflows the strip to the hole (1.087) while its chain turns
            # round the wall arcs rho 1 < r: refused by RB25's rule
            return
        self.assertTrue(result.isValid())
        self.assertLess(result.Volume, plate.Volume)

    def testAHoleInAReflexCornersRunOnIsNotBuiltDirectly(self):
        # An L-plate 60 x 40 x 6 (the notch x > 30, y > 20) with one wall arc rho 1 tighter than
        # the round r 1.5875, and a through hole R 0.5 inside the reflex corner's run-on: the
        # rounds of the walls x = 30 and y = 20 run on past the corner to where their top edges
        # cross, at r from both, and the hole touches both top edges from the rounds' side. Its
        # wall cuts through both rounds, which is not the direct assembly's case (a body built as
        # if the hole only pinched the top plane was valid and wrong). At depths d1, d2 behind
        # the two walls the rounds take min(h(d1), h(d2)) off the top, h(d) = r - sqrt(r^2 -
        # (r - d)^2): the plate with the hole loses that much less than the plate without it,
        # integrated over the hole's circle
        r, hole = 1.5875, 0.5

        def removed(withHole):
            plate = self.ell()
            if withHole:
                centre = V(30 - r + hole, 20 - r + hole, -1)
                cylinder = Part.makeCylinder(hole, 8, centre, V(0, 0, 1))
                # The hole's seam turned away from the top edges it touches
                cylinder.rotate(V(centre.x, centre.y, 0), V(0, 0, 1), 200)
                plate = plate.cut(cylinder)
            rim = [
                e
                for e in plate.Edges
                if abs(e.BoundBox.ZMin - 6) < 1e-9
                and abs(e.BoundBox.ZMax - 6) < 1e-9
                and not e.isClosed()  # the hole's rim
            ]
            self.assertEqual(len(rim), 7)
            result = plate.makeFillet(r, rim)
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            return plate.Volume - result.Volume

        def height(d):
            return r - math.sqrt(r * r - (r - d) ** 2) if d < r else 0.0

        inHole, rings, spokes = 0.0, 200, 400
        for i in range(rings):
            rho = hole * (i + 0.5) / rings
            for j in range(spokes):
                phi = 2 * math.pi * (j + 0.5) / spokes
                d1 = r - hole + rho * math.cos(phi)
                d2 = r - hole + rho * math.sin(phi)
                inHole += min(height(d1), height(d2)) * rho
        inHole *= (hole / rings) * (2 * math.pi / spokes)
        self.assertAlmostEqual(inHole, 0.041565, delta=2e-6)
        self.assertAlmostEqual(removed(False) - removed(True), inHole, delta=1e-4)

    def testABodyPartUnderTheRimIsNotBuiltThrough(self):
        # The same L-plate, hollowed from below 0.2 r from the wall y = 0 and from the top: (a) a
        # cavity 40 long, (b) a blind hole R 1. The hollow's top corner lies inside what the round
        # removes (anything nearer than r (1 - 1/sqrt 2) to both the wall and the top does), so
        # the round opens into it: the body loses less than the plain plate does, by the heights
        # above the hollow's top, h(d) - t for d from t to 0.4 r (where the round is t deep),
        # times the hollow's width there (1.82489 for the cavity, 0.036437 for the hole). The
        # direct assembly knows the plane face and the walls only: it built the round through
        # the hollow, valid and with the plain plate's volume. Now it refuses (another face
        # within r of the rim); the construction by Booleans refuses too, and OCCT's own round,
        # which runs through the hollow as well, is not returned: an error that names the cause
        r, top = 1.5875, 6.0
        t = 0.2 * r
        rim = lambda body: [
            e for e in body.Edges if abs(e.BoundBox.ZMin - top) < 1e-9 and abs(e.BoundBox.ZMax - top) < 1e-9
        ]
        plain = self.ell()
        self.assertTrue(plain.makeFillet(r, rim(plain)).isValid())
        self.assertLess(t, r * (1 - math.sqrt(0.5)))
        cavity = Part.makeBox(40, 10 - t, top - t + 1, V(10, t, -1))
        hole = Part.makeCylinder(1.0, top - t + 1, V(20, t + 1.0, -1), V(0, 0, 1))
        for name, tool in (("cavity", cavity), ("hole", hole)):
            with self.subTest(hollow=name):
                body = plain.cut(tool)
                self.assertEqual(len(rim(body)), 7)
                with self.assertRaisesRegex(FreeCAD.Base.CADKernelError, "a part of the body under its rim"):
                    body.makeFillet(r, rim(body))

    def ell(self):
        """An L-plate 60 x 40 x 6 (the notch x > 30, y > 20) with one wall arc rho 1 at (59, 19)."""
        circle = Part.Circle(V(59, 19, 0), V(0, 0, 1), 1.0)
        outline = [
            Part.makeLine(V(0, 0, 0), V(60, 0, 0)),
            Part.makeLine(V(60, 0, 0), V(60, 19, 0)),
            Part.ArcOfCircle(circle, 0, math.pi / 2).toShape(),
            Part.makeLine(V(59, 20, 0), V(30, 20, 0)),
            Part.makeLine(V(30, 20, 0), V(30, 40, 0)),
            Part.makeLine(V(30, 40, 0), V(0, 40, 0)),
            Part.makeLine(V(0, 40, 0), V(0, 0, 0)),
        ]
        return Part.Face(Part.Wire(outline)).extrude(V(0, 0, 6))


class CurvedEndTrimTest(unittest.TestCase):
    """Case Base #105, designed (notes r105-curved-end-trim): a block x -10..10, y 0..8, z 0..5 with
    a notch below z = 4, open at the front and the bottom, under a lip 1 tall. The lip's front-bottom
    chord (y 0, z 4, x -4..4) is rounded with r 1, the lip's height: the round is at its limit. The
    notch's wall meets the front at the chord's ends, the underside coming to a spike of 53.13 deg,
    narrower than r near the ends: the wall's surface cuts the round off there, as Onshape's #105
    ("cut off by #103's blend"), and grows by the round's section where it passes. The wall is the
    cylinder x^2 + (y + 3)^2 = 25, analytic or as a B-spline surface (as #105's end face); the control
    is two slanted planes with the same spike.

    In the section (y, z - 4) the round removes the corner of the unit square outside the circle about
    (1, 1), h(y) = 1 - sqrt(1 - (1 - y)^2) tall, kept where y < s(x), the underside's depth:
    dV = -int A(min(s, 1)) dx, A(w) = w - pi/4 + ((1 - w) sqrt(1 - (1 - w)^2) + asin(1 - w)) / 2;
    dA = blend int min(acos(1 - s), pi/2) dx - front band 8 - underside int min(s, 1) dx + the wall's
    growth int h(y) ds along the wall; faces +2 (the blend, and the front face split in two)."""

    rho, d = 5.0, 3.0

    def body(self, wall):
        rho, d = self.rho, self.d
        block = Part.makeBox(20, 8, 5, V(-10, 0, 0))
        if wall == "plane":
            c = math.sqrt(rho * rho - d * d)
            top = c * math.tan(math.acos(d / rho))
            w = Part.makePolygon([V(-c, 0, -1), V(c, 0, -1), V(0, top, -1), V(-c, 0, -1)])
            notch = Part.Face(w).extrude(V(0, 0, 5))
            notch = notch.fuse(Part.makeBox(2 * c, 1, 5, V(-c, -1, -1))).removeSplitter()
        else:
            # the seam turned out of the block (to -y)
            notch = Part.makeCylinder(rho, 7 if wall == "bsp" else 5, V(0, -d, -1))
            notch.rotate(V(0, -d, 0), V(0, 0, 1), -90)
            if wall == "bsp":
                # a B-spline surface whose domain runs on past the lip
                notch = notch.toNurbs().common(Part.makeBox(4 * rho, 4 * rho, 6, V(-2 * rho, -d - 2 * rho, -2)))
        body = block.cut(notch).removeSplitter()
        chord = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Point.y) < 1e-9 and abs(v.Point.z - 4) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(chord), 1)
        return body, chord[0]

    def depth(self, wall, x):
        rho, d = self.rho, self.d
        if wall == "plane":
            c = math.sqrt(rho * rho - d * d)
            return (c - abs(x)) * math.tan(math.acos(d / rho))
        return -d + math.sqrt(max(rho * rho - x * x, 0.0))

    def expected(self, wall):
        rho, d = self.rho, self.d
        c = math.sqrt(rho * rho - d * d)
        alpha = math.acos(d / rho)
        x1 = math.sqrt(rho * rho - (1 + d) ** 2) if wall != "plane" else c - 1 / math.tan(alpha)

        def h(y):
            return 1 - math.sqrt(max(1 - (1 - y) ** 2, 0.0))

        def section(w):
            u = 1 - min(max(w, 0.0), 1.0)
            return 1 - u - math.pi / 4 + (u * math.sqrt(max(1 - u * u, 0.0)) + math.asin(u)) / 2

        def graded(f, a, b, at_b=True):
            # the integral over [a, b], graded towards a square root's end point (b, else a)
            total = 0.0
            for k in range(40):
                lo, hi = 1 - 2.0**-k, 1 - 2.0 ** -(k + 1)
                if at_b:
                    total += gauss_legendre(f, a + (b - a) * lo, a + (b - a) * hi)
                else:
                    total += gauss_legendre(f, b - (b - a) * hi, b - (b - a) * lo)
            return total

        def integral(f):
            # smooth pieces, split where s = 1; acos(1 - s) goes as sqrt(s) towards the spikes
            middle = sum(gauss_legendre(f, -x1 + 2 * x1 * k / 8, -x1 + 2 * x1 * (k + 1) / 8) for k in range(8))
            return middle + graded(f, x1, c) + graded(f, -c, -x1, at_b=False)

        s = lambda x: self.depth(wall, x)
        dV = -integral(lambda x: section(s(x)))
        blend = integral(lambda x: min(math.acos(max(1 - s(x), -1.0)), math.pi / 2))
        under = -integral(lambda x: min(s(x), 1.0))
        # h goes as sqrt(y) at y = 0, where the wall meets the front
        if wall == "plane":
            grown = 2 * graded(h, 0.0, 1.0, at_b=False) / math.sin(alpha)
        else:
            f0, f1 = math.acos((1 + d) / rho), alpha
            grown = 2 * rho * graded(lambda f: h(-d + rho * math.cos(f)), f0, f1)
        return dV, blend - 2 * c + under + grown

    def testRoundCutOffByTheEndFacesSurface(self):
        # closed forms (notes r105-curved-end-trim): cylinder -1.636982 / -2.985847, plane -1.644912 / -3.003319
        known = {"cyl": (-1.636982, -2.985847), "plane": (-1.644912, -3.003319)}
        for wall in ("cyl", "bsp", "plane"):
            with self.subTest(wall=wall):
                body, chord = self.body(wall)
                dV, dA = self.expected(wall)
                self.assertAlmostEqual(dV, known["plane" if wall == "plane" else "cyl"][0], delta=1e-6)
                self.assertAlmostEqual(dA, known["plane" if wall == "plane" else "cyl"][1], delta=1e-6)
                shape = body.makeFillet(1.0, [chord])
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertAlmostEqual(shape.Volume - body.Volume, dV, delta=1e-5)
                self.assertAlmostEqual(shape.Area - body.Area, dA, delta=1e-5)
                self.assertEqual(len(shape.Faces), len(body.Faces) + 2)

    def testAnEndWallTangentToTheEdge(self):
        # Case Base #105 on the fork's own body (ops#640): the end blend runs out tangent to the lip's side,
        # so at the round's end the end face's normal is square to the edge (refused: "an end face that is
        # not a plane, tangent to the edge"; Onshape's STEP body passed that test on its noise, 1.8e-6).
        # The notch's wall here leaves the front tangentially at both ends of the chord: arcs R 3 about
        # (+-4, 3) from (+-4, 0) to (+-1, 3), joined by a half circle R 1 about (0, 3). The underside's depth
        # is s = 3 - sqrt(9 - t^2) at t = 4 - |x| from the end (a cusp of angle 0), 1 at t = sqrt(5). The
        # class's closed form with that s; on the arcs x = 4 - 3 sin(f), the wall's arc length 3 df
        block = Part.makeBox(20, 8, 5, V(-10, 0, 0))

        def arc(centre, r, a0, a1):
            circle = Part.Circle(V(centre[0], centre[1], -1), V(0, 0, 1), r)
            return Part.ArcOfCircle(circle, math.radians(a0), math.radians(a1)).toShape()

        corners = [V(4, 0, -1), V(4, -1, -1), V(-4, -1, -1), V(-4, 0, -1)]
        edges = [arc((4, 3), 3, 180, 270), arc((0, 3), 1, 0, 180), arc((-4, 3), 3, 270, 360)]
        edges += [Part.makeLine(a, b) for a, b in zip(corners, corners[1:])]
        notch = Part.Face(Part.Wire(Part.__sortEdges__(edges))).extrude(V(0, 0, 5))
        body = block.cut(notch).removeSplitter()
        chord = [
            e
            for e in body.Edges
            if e.Length > 7.9 and all(abs(v.Point.y) < 1e-9 and abs(v.Point.z - 4) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(chord), 1)

        def h(y):
            return 1 - math.sqrt(max(1 - (1 - y) ** 2, 0.0))

        def section(w):
            u = 1 - min(max(w, 0.0), 1.0)
            return 1 - u - math.pi / 4 + (u * math.sqrt(max(1 - u * u, 0.0)) + math.asin(u)) / 2

        def s(x):
            t = 4 - abs(x)
            return 3 - math.sqrt(9 - t * t)

        f1 = math.acos(2 / 3)  # where s = 1
        x1 = 4 - 3 * math.sin(f1)

        def pieces(g):
            return sum(gauss_legendre(g, f1 * k / 16, f1 * (k + 1) / 16) for k in range(16))

        def ends(g):
            # both ends' parts, where s < 1
            return 2 * pieces(lambda f: g(4 - 3 * math.sin(f)) * 3 * math.cos(f))

        dV = -(ends(lambda x: section(s(x))) + 2 * x1 * section(1.0))
        blend = ends(lambda x: math.acos(1 - s(x))) + 2 * x1 * math.pi / 2
        under = -(ends(s) + 2 * x1)
        grown = 2 * 3 * pieces(lambda f: h(3 * (1 - math.cos(f))))
        dA = blend - 8 + under + grown
        self.assertAlmostEqual(dV, -1.280342, delta=1e-6)
        self.assertAlmostEqual(dA, -2.277730, delta=1e-6)
        shape = body.makeFillet(1.0, chord)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertAlmostEqual(shape.Volume - body.Volume, dV, delta=1e-5)
        self.assertAlmostEqual(shape.Area - body.Area, dA, delta=1e-5)
        self.assertEqual(len(shape.Faces), len(body.Faces) + 2)

    def testBelowTheLimitAsOcct(self):
        # Below the limit OCCT builds, and trims at the wall's surface: the fallback isn't asked
        for wall in ("cyl", "bsp"):
            with self.subTest(wall=wall):
                body, chord = self.body(wall)
                shape = body.makeFillet(0.9, [chord])
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Faces), len(body.Faces) + 1)


class CurvedEndOnwardTest(unittest.TestCase):
    """ops#1471 F047, designed: a curved end face's surface that cuts a round off along a short line
    and runs on past the R 1 arc after it, into the tool of the line after that.

    CurvedEndTrimTest's body (x -10..10, y 0..8, z 0..5, a notch below z = 4 whose wall is the
    cylinder x^2 + (y + 3)^2 = 25), with a slot through the lip (z 4..5) from x = xj to xj + 3 and
    y < 1.4, its corner at (xj + 1, 0) rounded R 1 about (xj, 1). The chain at z = 4 is rounded with
    r 1, the lip's height: the front line (y 0, x -4..xj), the R 1 quarter arc, the side line (x = xj +
    1, y 1..1.4). The wall meets the front at x = -4 and crosses the arc's far ray (y = 1) at x = -3:
    for xj < -3 its surface reaches past the arc's far end into the side line's tool.

    Expected, defined geometrically: the body less T & C, where T is the union of the three unit
    tools (the unit square outside its inscribed quarter circle, swept along the lines, and the R 1
    quadrant outside the sphere about (xj, 1, 5) along the arc) and C the wall's solid cylinder."""

    back = 1.4

    def body(self, xj, mirrored=False):
        block = Part.makeBox(20, 8, 5, V(-10, 0, 0))
        notch = Part.makeCylinder(5, 5, V(0, -3, -1))
        notch.rotate(V(0, -3, 0), V(0, 0, 1), -90)
        arc = Part.ArcOfCircle(Part.Circle(V(xj, 1, 4), V(0, 0, 1), 1.0), 1.5 * math.pi, 2 * math.pi).toShape()
        edges = [
            Part.makeLine(V(xj, -1, 4), V(xj, 0, 4)),
            arc,
            Part.makeLine(V(xj + 1, 1, 4), V(xj + 1, self.back, 4)),
            Part.makeLine(V(xj + 1, self.back, 4), V(xj + 3, self.back, 4)),
            Part.makeLine(V(xj + 3, self.back, 4), V(xj + 3, -1, 4)),
            Part.makeLine(V(xj + 3, -1, 4), V(xj, -1, 4)),
        ]
        slot = Part.Face(Part.Wire(Part.__sortEdges__(edges))).extrude(V(0, 0, 2))
        if mirrored:
            slot = slot.fuse(slot.mirror(V(0, 0, 0), V(1, 0, 0)))
        body = block.cut(notch).cut(slot).removeSplitter()
        self.assertTrue(body.isValid())
        return body

    def chain(self, body, xj):
        # the front line, the R 1 arc and the side line beside the slot at xj
        found = []
        for e in body.Edges:
            if not all(abs(v.Point.z - 4) < 1e-9 for v in e.Vertexes):
                continue
            m = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
            if e.Curve.TypeId == "Part::GeomLine" and abs(m.y) < 1e-9 and (m.x < xj if xj < 0 else m.x > xj):
                found.append(e)
            elif e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Radius - 1) < 1e-9 and abs(m.x - xj) < 1:
                found.append(e)
            elif e.Curve.TypeId == "Part::GeomLine" and abs(abs(m.x - xj) - 1) < 1e-9 and 1 < m.y < self.back:
                found.append(e)
        self.assertEqual(len(found), 3)
        return found

    def removed(self, body, xj):
        b = self.back
        front = Part.makeBox(xj + 5, 1, 1, V(-5, 0, 4)).cut(Part.makeCylinder(1, xj + 5, V(-5, 1, 5), V(1, 0, 0)))
        side = Part.makeBox(1, b - 1, 1, V(xj, 1, 4)).cut(Part.makeCylinder(1, b - 1, V(xj, 1, 5), V(0, 1, 0)))
        quadrant = Part.makeCylinder(1, 1, V(xj, 1, 4)).common(Part.makeBox(1, 1, 1, V(xj, 0, 4)))
        arc = quadrant.cut(Part.makeSphere(1, V(xj, 1, 5)))
        tools = front.fuse([arc, side])
        return body.common(tools.common(Part.makeCylinder(5, 3, V(0, -3, 3))))

    def testRoundOnPastTheArcsFarEnd(self):
        # -2.95: the wall's surface ends inside the arc's tool (as before); -3.05 and -3.3: it runs on
        # past the arc's far end into the side line's tool (before ops#1471 F047, refused)
        for xj in (-2.95, -3.05, -3.3):
            with self.subTest(xj=xj):
                body = self.body(xj)
                shape = body.makeFillet(1.0, self.chain(body, xj))
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                removed = self.removed(body, xj)
                self.assertAlmostEqual(body.Volume - shape.Volume, removed.Volume, delta=1e-6)
                expected = body.cut(removed)
                self.assertAlmostEqual(shape.Area, expected.Area, delta=1e-5)

    def testTwoChainsBuild(self):
        # The slot mirrored in x = 0: two such chains, each trimmed as one alone
        xj = -3.05
        body = self.body(xj, mirrored=True)
        shape = body.makeFillet(1.0, self.chain(body, xj) + self.chain(body, -xj))
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        removed = self.removed(body, xj)
        self.assertAlmostEqual(body.Volume - shape.Volume, 2 * removed.Volume, delta=2e-6)

    def outline(self, body, xj):
        # the slot's outline at z = 4 with the front line before it: five edges, one arc
        lo, hi = sorted((xj, xj + 3 if xj < 0 else xj - 3))
        found = []
        for e in body.Edges:
            if not all(abs(v.Point.z - 4) < 1e-9 for v in e.Vertexes):
                continue
            m = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
            if abs(m.y) < 1e-9:
                if e.Curve.TypeId == "Part::GeomLine" and (m.x < xj if xj < 0 else m.x > xj):
                    found.append(e)
            elif lo - 1e-9 <= m.x <= hi + 1e-9 and m.y <= self.back + 1e-9:
                found.append(e)
        self.assertEqual(len(found), 5)
        return found

    def testNotNotchMouthsTheConstructionsReason(self):
        # Two five-edge chains on one plane, as two notch mouths' would be, but with one cylinder
        # section each: not notch mouths, so the notch mouth template's reason is not the selection's
        xj = -3.05
        body = self.body(xj, mirrored=True)
        edges = self.outline(body, xj) + self.outline(body, -xj)
        try:
            shape = body.makeFillet(1.0, edges)
        except Part.OCCError as e:
            self.assertNotIn("notch mouths in one selection", str(e))
        else:
            self.assertTrue(shape.isValid())


class CurvedEndRoundOnwardTest(unittest.TestCase):
    """ops#1471 F047, designed: a curved end face whose surface ends just past the R 1 arc's far end,
    inside the cusp of the side line's tool, where that tool's own wall runs on tangent to it.

    CurvedEndOnwardTest's chain at xj = -3.02 (the front line y 0, the R 1 quarter arc about (xj, 1),
    the side line x = xj + 1, y 1..1.4, all at z = 4, rounded with r 1, the lip's height), under a
    different notch (z -1..4): its wall is the plane x = -3 for y >= 1, w = 0.98 from the side line,
    and before that a vertical round of radius 1.25 about (-4.25, 1), tangent to the plane at
    (-3, 1) on the arc's far ray. The round is a B-spline patch whose surface runs on past z = 4 and
    ends s (arc length) past that joint: behind the plane, inside the side line's tool only within
    that tool's cusp (the 0.02 its strip overruns the wall, about 2e-4 high). Its surface can't divide
    that tool: it ends there.

    Expected, defined geometrically: the body less T & C, where T is the union of the three unit
    tools (as CurvedEndOnwardTest's) and C the notch's own region run up through the lip. What the
    dangling surface leaves of the side line's tool behind the round (under s x 1.3e-6 mm3) stays."""

    xj = -3.02
    back = 1.4
    rho = 1.25
    wall = 0.98  # the wall plane's distance from the side line

    def notch(self, s, z0=-1.0, z1=4.0):
        xw = self.xj + 1 - self.wall
        cx, cy, rho = xw - self.rho, 1.0, self.rho
        th0 = 1.5 * math.pi + math.acos(1.0 / rho) - 0.3  # below y = 0, outside the block
        th1 = 2 * math.pi + s / rho  # where the patch's surface ends: s past the joint
        p = lambda a, z: V(cx + rho * math.cos(a), cy + rho * math.sin(a), z)
        circle = lambda z: Part.Circle(V(cx, cy, z), V(0, 0, 1), rho)
        lo = Part.ArcOfCircle(circle(-1), th0, th1).toBSpline()
        hi = Part.ArcOfCircle(circle(6), th0, th1).toBSpline()
        surface = Part.makeRuledSurface(lo.toShape(), hi.toShape()).Surface
        u0, u1 = surface.parameter(p(th0, 0))[0], surface.parameter(p(2 * math.pi, 0))[0]
        v0, v1 = surface.parameter(p(th0, z0))[1], surface.parameter(p(th0, z1))[1]
        faces = [surface.toShape(u0, u1, v0, v1)]
        a = p(th0, 0)
        plan = [V(a.x, a.y), V(1.5, a.y), V(1.5, 2), V(xw, 2), V(xw, 1)]
        for q0, q1 in zip(plan, plan[1:]):
            faces.append(Part.Face(Part.makePolygon([V(q0.x, q0.y, z0), V(q1.x, q1.y, z0), V(q1.x, q1.y, z1), V(q0.x, q0.y, z1), V(q0.x, q0.y, z0)])))
        for z in (z0, z1):
            edges = Part.makePolygon([V(q.x, q.y, z) for q in plan]).Edges
            edges.append(Part.ArcOfCircle(circle(z), th0, 2 * math.pi).toShape())
            faces.append(Part.Face(Part.Wire(Part.__sortEdges__(edges))))
        shell = Part.Shell(faces)
        shell.sewShape()
        notch = Part.Solid(Part.Shell(shell.Faces))
        if notch.Volume < 0:
            notch.reverse()
        self.assertTrue(notch.isValid())
        return notch

    def body(self, s):
        xj = self.xj
        block = Part.makeBox(20, 8, 5, V(-10, 0, 0))
        arc = Part.ArcOfCircle(Part.Circle(V(xj, 1, 4), V(0, 0, 1), 1.0), 1.5 * math.pi, 2 * math.pi).toShape()
        edges = [
            Part.makeLine(V(xj, -1, 4), V(xj, 0, 4)),
            arc,
            Part.makeLine(V(xj + 1, 1, 4), V(xj + 1, self.back, 4)),
            Part.makeLine(V(xj + 1, self.back, 4), V(xj + 3, self.back, 4)),
            Part.makeLine(V(xj + 3, self.back, 4), V(xj + 3, -1, 4)),
            Part.makeLine(V(xj + 3, -1, 4), V(xj, -1, 4)),
        ]
        slot = Part.Face(Part.Wire(Part.__sortEdges__(edges))).extrude(V(0, 0, 2))
        body = block.cut(self.notch(s)).cut(slot).removeSplitter()
        self.assertTrue(body.isValid())
        return body

    def removed(self, body, s):
        xj, b = self.xj, self.back
        front = Part.makeBox(xj + 6, 1, 1, V(-6, 0, 4)).cut(Part.makeCylinder(1, xj + 6, V(-6, 1, 5), V(1, 0, 0)))
        side = Part.makeBox(1, b - 1, 1, V(xj, 1, 4)).cut(Part.makeCylinder(1, b - 1, V(xj, 1, 5), V(0, 1, 0)))
        quadrant = Part.makeCylinder(1, 1, V(xj, 1, 4)).common(Part.makeBox(1, 1, 1, V(xj, 0, 4)))
        tools = front.fuse([quadrant.cut(Part.makeSphere(1, V(xj, 1, 5))), side])
        return body.common(tools.common(self.notch(s, 3.0, 6.0)))

    def testRoundOnEndingInTheNextToolsCusp(self):
        # s 0: the patch's surface ends at the joint; 1e-3 and 3e-3 past it, under 1% of the side
        # line (before ops#1471 F047's onward rule, refused: the surface can't divide that tool)
        for s in (0.0, 1e-3, 3e-3):
            with self.subTest(s=s):
                body = self.body(s)
                shape = body.makeFillet(1.0, CurvedEndOnwardTest.chain(self, body, self.xj))
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                removed = self.removed(body, s)
                # the side line's whole cusp behind the wall is 0.02^3 / 6 x 0.4, 5.3e-7: kept
                self.assertAlmostEqual(body.Volume - shape.Volume, removed.Volume, delta=1e-7)
                self.assertAlmostEqual(shape.Area, body.cut(removed).Area, delta=1e-5)
                self.assertEqual([f.Area for f in shape.Faces if f.Area < 1e-6], [])
                # the cusp's height at the side line's two ends, (1 - 0.98)^2 / 2: no shorter edge
                tiny = sorted(e.Length for e in shape.Edges if e.Length < 1e-3)
                self.assertEqual(len(tiny), 2)
                for length in tiny:
                    self.assertAlmostEqual(length, 2e-4, delta=1e-5)

    def testRoundOnTooFarIntoTheNextToolRefuses(self):
        # s 5e-3 and 1e-2, over 1% of the side line (0.4): run on that far, the section it leaves
        # is not known to stay the one that entered
        for s in (5e-3, 1e-2):
            with self.subTest(s=s):
                body = self.body(s)
                with self.assertRaisesRegex(Part.OCCError, "runs on into a tangent edge's tool it does not cut"):
                    body.makeFillet(1.0, CurvedEndOnwardTest.chain(self, body, self.xj))

    def testWhatItLeavesOverTheVolumeToleranceRefuses(self):
        # The wall at 0.93 from the side line: the section that enters is 0.07^3 / 6, 5.7e-5, and run
        # on s 3e-3 (under the 1% cap) it leaves about 1.7e-7 of a tool of 0.086, over 1e-6 of it
        self.wall = 0.93
        body = self.body(3e-3)
        with self.assertRaisesRegex(Part.OCCError, "runs on into a tangent edge's tool it does not cut"):
            body.makeFillet(1.0, CurvedEndOnwardTest.chain(self, body, self.xj))


class BlendEndTrimTest(unittest.TestCase):
    """Case Base #105's ends, designed (notes r105-curved-end-trim): a round at its limit cut off by an
    earlier blend's continuation past the blend's own face.

    A block x -10..10, y 0..8, z 0..4 + h0 with a notch below z = 4 under a lip h0 tall. The notch is
    the ball of radius 5 about (0, -d, 2): its wall is a sphere that meets the front (y = 0) along a
    circle about (0, 0, 2). Those two wall/front edges get an OCCT fillet r_b, which ends at the lip's
    underside and which OCCT stores as a B-spline surface. The blend widens the underside's front edge
    by two stubs that run into the blend tangentially (as #105's 0.74 lines). The lip is then
    thickened to h (a slab fused on top, as a later feature would), and the three edges are rounded
    with r = h, the round's limit: the blend cuts the round off at both ends, above its own face.

    The blend's exact continuation is a torus (the ball rolls on the plane and the sphere): its axis
    goes through the sphere's centre along y, the centres' circle lies in the plane y = r_b with
    radius sqrt((5 + r_b)^2 - (d + r_b)^2), and the minor radius is r_b. Expected, defined
    geometrically: every point of the round's edges on the blend lies on that torus.

    OCCT's own blend surface past its face is the blend only as far as the fillet needed it (about to
    the lip's top as it was then, 2e-6), and then continues the spine straight (7.6e-4 off 0.1
    further, 6.3e-3 off 0.2 further). Cut by that surface, the round of d 1, r_b 1, h 0.6 over h0 0.1
    was built 3.8e-4 off the torus, silently, and the other two cases were refused."""

    rho, zc = 5.0, 2.0

    def torusDeviation(self, p, d, rb):
        major = math.sqrt((self.rho + rb) ** 2 - (d + rb) ** 2)
        return abs(math.hypot(math.hypot(p.x, p.z - self.zc) - major, p.y - rb) - rb)

    def blended(self, d, rb, h, h0):
        block = Part.makeBox(20, 8, 4 + h0, V(-10, 0, 0))
        ball = Part.makeSphere(self.rho, V(0, -d, self.zc))
        notch = ball.common(Part.makeBox(40, 40, 10, V(-20, -20, -6)))  # below z = 4
        body = block.cut(notch).removeSplitter()

        def onFront(e):
            middle = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
            return abs(middle.y) < 1e-7 and all(abs(v.Point.y) < 1e-7 for v in e.Vertexes)

        arcs = [e for e in body.Edges if onFront(e) and e.Curve.TypeId != "Part::GeomLine"]
        self.assertEqual(len(arcs), 2)
        blended = body.makeFillet(rb, arcs)
        self.assertTrue(blended.isValid())
        if h > h0:
            blended = blended.fuse(Part.makeBox(20, 8, h - h0, V(-10, 0, 4 + h0))).removeSplitter()
            self.assertTrue(blended.isValid())
        chain = [
            e
            for e in blended.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Point.y) < 1e-7 and abs(v.Point.z - 4) < 1e-7 for v in e.Vertexes)
        ]
        # the chord and its two stubs; one edge once the slab's refine has merged them
        self.assertEqual(len(chain), 3 if h == h0 else 1)
        return blended, chain

    def check(self, d, rb, h, h0, allowed):
        blended, chain = self.blended(d, rb, h, h0)
        shape = blended.makeFillet(h, chain)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        worst = 0.0
        cut = 0
        for f in shape.Faces:
            s = f.Surface
            if s.TypeId != "Part::GeomCylinder" or abs(s.Radius - h) > 1e-9:
                continue
            for e in f.Edges:
                if e.Curve.TypeId != "Part::GeomBSplineCurve":
                    continue  # the round's own lines and section arcs
                cut += 1
                for k in range(17):
                    p = e.valueAt(e.FirstParameter + (e.LastParameter - e.FirstParameter) * k / 16.0)
                    worst = max(worst, self.torusDeviation(p, d, rb))
        self.assertGreaterEqual(cut, 2)  # a cut edge at each end
        self.assertLess(worst, allowed)
        return shape, blended

    def testARoundWithinTheBlendSurfacesOwnRunOn(self):
        # the lip as tall as when the blend was made: the cut lies where OCCT's surface is still the
        # blend, on the wall's own surface (measured 1e-8; the blend, the front split, two grown walls)
        shape, blended = self.check(3.0, 0.5, 0.1, 0.1, 1e-6)
        self.assertEqual(len(shape.Faces), len(blended.Faces) + 4)

    def testARoundPastTheBlendSurfacesOwnRunOn(self):
        # d, r_b, h, h0. On 17c18a4dc3: the first built 3.8e-4 off (2 new faces), the other two refused
        # ("the surface of an end face that is not a plane leaves 0 pieces beside its edge").
        # Measured 7.5e-7, 2.9e-6, 4.0e-6: the blend's own surface is that far from the torus inside
        # its face. Each end's continuation is one face more than the blend (Onshape: one face).
        # The third blend (4.4e-6 off) is made a rolling ball when it is built (RollingBallBlend,
        # ops#640): its own surface is then the blend past its face too, the round is cut by it and
        # each end is one face, as Onshape's. The other two blends are left as OCCT built them
        for d, rb, h, h0, more in (
            (1.0, 1.0, 0.6, 0.1, 4),
            (0.0, 1.5, 1.0, 0.2, 4),
            (0.0, 1.0, 0.8, 0.2, 2),
        ):
            with self.subTest(d=d, rb=rb, h=h):
                shape, blended = self.check(d, rb, h, h0, 1e-5)
                self.assertEqual(len(shape.Faces), len(blended.Faces) + more)


class RoundOnASplineLidEndingInAHoleTest(unittest.TestCase):
    """A rolling-ball round whose ends lie in a hole (ops#640, the review of the blend's run-on).

    A block x -20..20, y -10..10 under the twisted lid z = 20 + 0.03 x y (a bicubic B-spline), with
    a hole of radius R about the vertical axis through (0, -10): it crosses the edge between the lid
    and the front y = -10 and leaves two edges, each ending on the hole's wall. They are rounded
    with r = 1.5.

    Expected, in closed form: the ball's centre p - r n of every point p of a round lies r from the
    lid (Newton on the graph) and r behind the front. A blend's surface is run on past its end by
    twice its radius where it can; in a hole of radius 4 the ball gets only 2.5 clear of the wall,
    and marched on to the hole's axis the end could not be found: the round was refused where it
    had been built. The run-on now stops where the clearance stops growing."""

    twist, radius = 0.03, 1.5

    def lidDistance(self, a, b, h):
        k = self.twist
        x, y = a, b
        for _ in range(60):
            g = 20 + k * x * y - h
            fx = (x - a) + g * k * y
            fy = (y - b) + g * k * x
            fxx = 1 + k * k * y * y
            fyy = 1 + k * k * x * x
            fxy = g * k + k * k * x * y
            det = fxx * fyy - fxy * fxy
            dx = (fx * fyy - fy * fxy) / det
            dy = (fy * fxx - fx * fxy) / det
            x -= dx
            y -= dy
            if abs(dx) + abs(dy) < 1e-15:
                break
        return math.sqrt((x - a) ** 2 + (y - b) ** 2 + (20 + k * x * y - h) ** 2)

    def rounded(self, hole):
        k = self.twist
        lid = Part.BSplineSurface()
        poles = [
            [V(-45, -25, 20 + k * 45 * 25), V(-45, 25, 20 - k * 45 * 25)],
            [V(45, -25, 20 - k * 45 * 25), V(45, 25, 20 + k * 45 * 25)],
        ]
        lid.buildFromPolesMultsKnots(poles, [2, 2], [2, 2], [0, 1], [0, 1], False, False, 1, 1)
        lid.increaseDegree(3, 3)
        body = Part.makeBox(40, 20, 40, V(-20, -10, 0)).cut(lid.toShape().extrude(V(0, 0, 40)))
        body = body.cut(Part.makeCylinder(hole, 60, V(0, -10, -5)))
        edges = [
            e
            for e in body.Edges
            if len(e.Vertexes) == 2
            and all(abs(v.Point.y + 10) < 1e-7 and v.Point.z > 5 for v in e.Vertexes)
            and abs(e.valueAt((e.FirstParameter + e.LastParameter) / 2).y + 10) < 1e-7
            and abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) > 1e-3
        ]
        self.assertEqual(len(edges), 2)
        return body, body.makeFillet(self.radius, edges)

    def testTheEndsInAHoleAreFound(self):
        # 2.0 (ops#779): the ball gets 0.5 clear, less than two spacings, and the arc passes the
        # hole's axis, where the foot on the far wall read as clear all along the round
        for hole in (2.0, 4.0, 6.0):
            with self.subTest(hole=hole):
                body, shape = self.rounded(hole)
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertEqual(len(shape.Faces), len(body.Faces) + 2)
                rounds = [
                    f
                    for f in shape.Faces
                    if f.Surface.TypeId == "Part::GeomBSplineSurface" and f.Area < 100
                ]
                self.assertEqual(len(rounds), 2)
                worst = 0.0
                for f in rounds:
                    u0, u1, v0, v1 = f.ParameterRange
                    for i in range(15):
                        for j in range(15):
                            u = u0 + (u1 - u0) * (i + 0.5) / 15
                            v = v0 + (v1 - v0) * (j + 0.5) / 15
                            p = f.valueAt(u, v)
                            if not f.isInside(p, 1e-7, True):
                                continue
                            c = p - f.normalAt(u, v) * self.radius
                            worst = max(
                                worst,
                                abs(self.lidDistance(c.x, c.y, c.z) - self.radius),
                                abs(c.y + 10 - self.radius),
                            )
                self.assertLess(worst, 1e-6)


class RoundBetweenCylindersTest(unittest.TestCase):
    """A round of a straight edge between two cylinders along it (ops#640, Case Base #104), on two
    cylinders R, height h, axes d apart: fused (two concave edges) and their common part, a lens
    (two convex edges). The exact round is a cylinder of radius r touching both, as Onshape's.
    OCCT's is valid, but a B-spline face between B-spline edges, so a later dress-up over one of
    its ends met "a selected edge that is neither a line nor a circle" (#105): the construction
    runs first. Closed forms: the plane figure between the two circles and the round's arc."""

    R, D = 10.0, 12.0

    def bodies(self, h):
        a = Part.makeCylinder(self.R, h)
        b = Part.makeCylinder(self.R, h, V(self.D, 0, 0))
        return a.fuse(b), a.common(b)

    def straight_edges(self, shape):
        y = math.sqrt(self.R**2 - self.D**2 / 4)
        edges = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Point.x - self.D / 2) < 1e-7 for v in e.Vertexes)
            and all(abs(abs(v.Point.y) - y) < 1e-7 for v in e.Vertexes)
        ]
        self.assertEqual(len(edges), 2)
        return edges

    @staticmethod
    def segment(radius, angle):
        return radius * radius * (angle - math.sin(angle)) / 2

    def concave(self, r):
        """What a round r fills at the concave edge of the fused discs (area); its arc's angle"""
        R, half = self.R, self.D / 2
        py = math.sqrt(R * R - half * half)  # the edge, at (half, py)
        cy = math.sqrt((R + r) ** 2 - half * half)  # the ball's centre, at (half, cy)
        tx, ty = R * half / (R + r), R * cy / (R + r)  # where it touches the disc at the origin
        triangle = (self.D - 2 * tx) * (ty - py) / 2
        on_disc = math.atan2(cy, half) - math.atan2(py, half)
        angle = 2 * math.asin(half / (R + r))
        return triangle - 2 * self.segment(R, on_disc) - self.segment(r, angle), angle

    def convex(self, r):
        """What a round r removes at the convex edge of the lens (area), and its arc's angle"""
        R, half = self.R, self.D / 2
        py = math.sqrt(R * R - half * half)
        cy = math.sqrt((R - r) ** 2 - half * half)
        tx, ty = R * half / (R - r), R * cy / (R - r)  # on the disc at the origin, past x = half
        kite = 2 * (tx - half) * (py - cy) / 2
        on_disc = math.atan2(py, half) - math.atan2(cy, half)
        angle = 2 * math.asin(half / (R - r))
        return kite + 2 * self.segment(R, on_disc) - r * r * angle / 2, angle

    def assertAnalytic(self, shape):
        for face in shape.Faces:
            self.assertNotIn("BSpline", face.Surface.TypeId)
        for edge in shape.Edges:
            self.assertIn(edge.Curve.TypeId, ("Part::GeomLine", "Part::GeomCircle"))

    def testTheRoundIsACylinder(self):
        h, r = 5.0, 2.0
        self.assertAlmostEqual(self.concave(r)[0], 0.269200651, delta=1e-9)
        self.assertAlmostEqual(self.convex(r)[0], 0.812864436, delta=1e-9)
        fused, lens = self.bodies(h)
        for name, base, (section, angle), sign in (
            ("fused", fused, self.concave(r), 1),
            ("lens", lens, self.convex(r), -1),
        ):
            with self.subTest(name):
                result = base.makeFillet(r, self.straight_edges(base))
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                added = result.Volume - base.Volume
                self.assertAlmostEqual(added, sign * 2 * h * section, delta=1e-6)
                self.assertAnalytic(result)
                rounds = [
                    f
                    for f in result.Faces
                    if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - r) < 1e-9
                ]
                self.assertAlmostEqual(sum(f.Area for f in rounds), 2 * h * r * angle, delta=1e-6)

    def testARoundOverItsEndsBuilds(self):
        # #105's kind: the lens h tall with its two edges rounded r, then its top rim rounded h, the
        # wall's whole height. OCCT fails at that limit; the construction takes the rim only if
        # the first rounds' ends are circles. The rim's round removes its section s along the
        # rim, by Pappus s (P - 2 pi c): P the rim's length, c the section's centroid from the wall
        h, r = 1.0, 2.0
        lens = self.bodies(h)[1]
        rounded = lens.makeFillet(r, self.straight_edges(lens))
        self.assertAnalytic(rounded)
        rim = [
            e
            for e in rounded.Edges
            if abs(e.BoundBox.ZMin - h) < 1e-7 and abs(e.BoundBox.ZMax - h) < 1e-7
        ]
        angle = self.convex(r)[1]
        length = 2 * self.R * (math.pi - angle) + 2 * r * angle
        self.assertAlmostEqual(sum(e.Length for e in rim), length, delta=1e-6)
        result = rounded.makeFillet(h, rim)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        removed = fillet_section(h) * (length - 2 * math.pi * fillet_centroid(h))
        self.assertAlmostEqual(result.Volume, rounded.Volume - removed, delta=1e-6)
        for face in result.Faces:
            self.assertNotIn("BSpline", face.Surface.TypeId)

    # ops#1085: a round on a tip, two pocket corners of radius R back to back (their cylinders
    # tangent along the edge, normals opposite), ending in the pockets' end walls: two faces of one
    # plane touching at each end vertex (5 edges, 5 faces). Onshape (RB153): one cylinder r, its axis
    # d = sqrt(2 R r + r^2) behind the tip; each end wall and the tip's section one face. Models and
    # closed forms below the classes (tipPockets(), tipRemoved())

    def testTipInPocketWallsIsOnshapes(self):
        base = tipPockets()
        self.assertEqual(len(base.Faces), 15)
        for r, wall in ((0.5, 89.698582), (1.0, 90.225783), (2.0, 91.202559)):
            removed, d, phi = tipRemoved(5, r, 10)
            res = base.makeFillet(r, [tipEdge(base)])
            self.assertTrue(res.isValid())
            self.assertEqual(len(res.Solids), 1)
            self.assertAlmostEqual(base.Volume - res.Volume, removed, delta=1e-6)
            self.assertEqual(faceKinds(res), {"Plane": 11, "Cylinder": 3})
            self.assertEqual(len(res.Edges), 38)
            rounds = [f for f in res.Faces if isinstance(f.Surface, Part.Cylinder) and abs(f.Surface.Radius - r) < 1e-9]
            self.assertEqual(len(rounds), 1)
            self.assertAlmostEqual(rounds[0].Area, r * (math.pi - 2 * phi) * 10, delta=1e-6)
            self.assertLess(abs(rounds[0].Surface.Center.y), 1e-7)
            self.assertAlmostEqual(rounds[0].Surface.Center.z, -d, delta=1e-7)
            for x in (5, 15):
                walls = [f for f in res.Faces if isinstance(f.Surface, Part.Plane) and abs(f.BoundBox.XMin - x) < 1e-7 and abs(f.BoundBox.XMax - x) < 1e-7]
                self.assertEqual(len(walls), 1, x)
                self.assertAlmostEqual(walls[0].Area, wall, delta=1e-5)

    def testTipWithOneEndOutOfTheBlock(self):
        # the pockets run out through the block's side at x 20: one end wall, one plain end
        base = tipPockets(x1=25.0)
        for r in (0.5, 1.0, 2.0):
            removed, d, phi = tipRemoved(5, r, 15)
            res = base.makeFillet(r, [tipEdge(base)])
            self.assertTrue(res.isValid())
            self.assertAlmostEqual(base.Volume - res.Volume, removed, delta=1e-6)
            self.assertEqual(faceKinds(res).get("Cylinder"), 3)

    def testTipOnAFrameFaceNeedsTheReach(self):
        # the issue's model: R 10, L 40, the outer plane one face framing both pockets, rising past
        # the walls' plane 30 mm from the vertex; as built and turned about a skew axis
        base = tipFrame()
        for r in (0.5, 1.0, 2.0, 4.0):
            removed, d, phi = tipRemoved(10, r, 40)
            for turned in (False, True):
                shape = base.copy()
                if turned:
                    shape.rotate(V(1, 2, 3), V(0.3, -0.5, 0.8), 37)
                res = shape.makeFillet(r, [tipEdge(shape)])
                self.assertTrue(res.isValid(), (r, turned))
                self.assertAlmostEqual(shape.Volume - res.Volume, removed, delta=1e-6 * shape.Volume)
                self.assertEqual(len(res.Faces), len(shape.Faces) - 1, (r, turned))
                self.assertEqual(faceKinds(res).get("Cylinder"), 3, (r, turned))

    def testTipWithPlainEndsStillBuilds(self):
        # two cylinders cut through the whole block: the tip ends on its side faces (3 edges)
        block = Part.makeBox(10, 30, 12, V(0, -15, -12))
        base = block.cut([Part.makeCylinder(5, 14, V(-2, s * 5, 0), V(1, 0, 0)) for s in (-1, 1)])
        for r in (0.5, 1.0):
            removed, d, phi = tipRemoved(5, r, 10)
            for shape in (base, base.mirror(V(0, 0, 0), V(0, 0, 1))):
                res = shape.makeFillet(r, [tipEdge(shape)])
                self.assertTrue(res.isValid())
                self.assertAlmostEqual(shape.Volume - res.Volume, removed, delta=1e-6)
                self.assertEqual(len(res.Faces), len(shape.Faces) + 1)

    def testTipTooDeepForItsMaterialStaysLoud(self):
        # L4: the block 3 deep; a round 2 reaches down to its touches past the bottom. It raises,
        # with the construction's own reason (not "would overflow a strip"), or builds the closed form
        base = tipPockets(bottom=-3.0)
        removed, d, phi = tipRemoved(5, 2.0, 10)
        try:
            res = base.makeFillet(2.0, [tipEdge(base)])
        except Part.OCCError as e:
            self.assertNotIn("would overflow a strip", str(e))
        else:
            self.assertTrue(res.isValid())
            self.assertAlmostEqual(base.Volume - res.Volume, removed, delta=1e-6)


    def assertTipCut(self, base, res, tool):
        """res is base less tool: same volume, and nothing of one outside the other"""
        expected = base.cut(tool)
        self.assertTrue(res.isValid())
        self.assertEqual(len(res.Solids), 1)
        self.assertAlmostEqual(res.Volume, expected.Volume, delta=1e-6)
        self.assertLess(res.cut(expected).Volume, 1e-7)
        self.assertLess(expected.cut(res).Volume, 1e-7)

    def testTipOfUnequalRadiiIsTheBallsCut(self):
        # cases 5 and 8: RB153's layout with corners R 5 and 5, and R 5 and 3. The result is the base
        # less the prism of the section between the two circles and the ball tangent to both, built
        # here from the circles (no Onshape row for unequal radii)
        for R2 in (5.0, 3.0):
            base = tipLayout([(-5, 0, 5, -1), (R2, 0, R2, 1)])
            for r in (0.5, 1.0):
                res = base.makeFillet(r, [tipEdge(base)])
                self.assertTipCut(base, res, tipTool((-5, 0), 5, (R2, 0), R2, r, 5, 15))
                self.assertEqual(faceKinds(res), {"Plane": 11, "Cylinder": 3}, (R2, r))

    def testTipNotOfThisShapeStaysLoud(self):
        # L1 end walls drafted 10 degrees; L2 end walls on different planes (pocket B 5..13); L3 a rib
        # leaning past the walls' plane at the vertex; L7 a real angle between the cylinders (centres
        # (y -+4, z 3)). Each raises, without the strip reason, or builds the base less the ball's
        # prism ended on the walls (today: OCCT's own result, a B-spline round, equal to it)
        t = math.tan(math.radians(10))
        draft = Part.Face(Part.makePolygon([V(5 - t, -12, 1), V(15 + t, -12, 1), V(15 - 11 * t, -12, -10),
                                            V(5 + 11 * t, -12, -10), V(5 - t, -12, 1)])).extrude(V(0, 24, 0))
        rib = Part.Face(Part.makePolygon([V(2, -1, 0), V(5, -1, 0), V(6, -1, 2), V(2, -1, 2), V(2, -1, 0)])).extrude(V(0, 2, 0))
        cases = [
            ("L1", tipLayout([(-5, 0, 5, -1), (5, 0, 5, 1)], 3, 17, clip=draft),
             lambda r: tipTool((-5, 0), 5, (5, 0), 5, r, 3, 17).common(draft), (0.5, 1.0)),
            ("L2", tipLayout([(-5, 0, 5, -1), (5, 0, 5, 1, 13.0)]),
             lambda r: tipTool((-5, 0), 5, (5, 0), 5, r, 5, 13), (0.5, 1.0)),
            ("L3", tipLayout([(-5, 0, 5, -1), (5, 0, 5, 1)]).fuse(rib).removeSplitter(),
             lambda r: tipTool((-5, 0), 5, (5, 0), 5, r, 5, 15), (0.5, 1.0)),
            ("L7", tipLayout([(-4, 3, 5, -1), (4, 3, 5, 1)]),
             lambda r: tipTool((-4, 3), 5, (4, 3), 5, r, 5, 15), (0.5, 1.0, 2.0)),
        ]
        for name, base, tool, radii in cases:
            edge = [e for e in base.Edges if all(abs(v.Point.y) < 1e-6 and abs(v.Point.z) < 1e-6 for v in e.Vertexes)
                    and e.CenterOfMass.x < 10.5]
            self.assertEqual(len(edge), 1, name)
            for r in radii:
                with self.subTest(case=name, r=r):
                    try:
                        res = base.makeFillet(r, edge)
                    except (Part.OCCError, FreeCAD.Base.CADKernelError) as e:
                        self.assertNotIn("would overflow a strip", str(e))
                    else:
                        self.assertTipCut(base, res, tool(r))


    def testAirCuspBetweenAHoleAndABossStillFills(self):
        # review pr1085-r1 C1: a boss R 5 tangent inside a hole R 8 along a line (y 0, z 0), the hole's
        # lower half filled. The cusp of air above the line has the tip's opposite normals but is
        # concave: it is filled (the base with the fill's prism added), as built, mirrored and turned
        R1, R2, L = 8.0, 5.0, 10.0
        disc = Part.makeCylinder(R1, L, V(0, -R1, 0), V(1, 0, 0))
        block = Part.makeBox(L, 3 * R1, 3 * R1, V(0, -2.5 * R1, -1.5 * R1))
        lower = disc.common(Part.makeBox(L, 4 * R1, 2 * R1, V(0, -3 * R1, -2 * R1)))
        base = block.cut(disc).fuse([Part.makeCylinder(R2, L, V(0, -R2, 0), V(1, 0, 0)), lower]).removeSplitter()

        def turned(shape):
            shape = shape.copy()
            shape.rotate(V(1, 2, 3), V(0.3, -0.5, 0.8), 37)
            return shape

        for name, place in (("built", lambda x: x.copy()), ("mirrored", lambda x: x.mirror(V(0, 0, 0), V(0, 0, 1))),
                            ("turned", turned)):
            shape = place(base)
            edge = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomLine" and len(shape.ancestorsOfType(e, Part.Face)) == 2
                    and e.Length > L - 1e-6 and all(f.Surface.__class__.__name__ == "Cylinder" for f in shape.ancestorsOfType(e, Part.Face))]
            self.assertEqual(len(edge), 1, name)
            for r in (0.3, 1.0):
                with self.subTest(case=name, r=r):
                    fill = place(tipTool((-R1, 0), R1, (-R2, 0), R2, r, 0, L, a=R1 - r, b=R2 + r, upper=True))
                    res = shape.makeFillet(r, edge)
                    expected = shape.fuse(fill)
                    self.assertTrue(res.isValid())
                    self.assertAlmostEqual(res.Volume, expected.Volume, delta=1e-6)
                    self.assertLess(res.cut(expected).Volume, 1e-7)
                    self.assertLess(expected.cut(res).Volume, 1e-7)

    @unittest.expectedFailure
    def testPlaneAndCylinderTipStaysOutsideTheGate(self):
        # L5: a plane tangent to a cylinder along the edge is outside ops#1085's fold (two cylinders
        # only). Today OCCT's result is valid but keeps only a sliver of the part (ops#1118, silent on
        # integration too): this asserts the right outcome, so drop the decorator with ops#1118's fix
        base = Part.makeBox(10, 10, 10, V(0, 0, -10)).cut(Part.makeCylinder(5, 14, V(-2, 0, -5), V(1, 0, 0)))
        edge = [e for e in base.Edges if all(abs(v.Point.y) < 1e-7 and abs(v.Point.z) < 1e-7 for v in e.Vertexes)]
        self.assertEqual(len(edge), 1)
        try:
            res = base.makeFillet(0.5, edge)
        except (Part.OCCError, FreeCAD.Base.CADKernelError):
            return
        self.assertTrue(res.isValid())
        self.assertLess(base.Volume - res.Volume, 1.0)

class RoundOverASliverTest(unittest.TestCase):
    """A round of a convex straight edge between two cylinders, where the ball can't stay on one of
    them (ops#640, Case Base #104). A plate H thick with one vertical corner rounded R about
    a = (R, R), and a hole rho about m, the middle of the corner's arc. The hole leaves two slivers
    of the corner's cylinder, each from an edge E to the tangent edge T where the cylinder runs
    into its wall plane; the two vertical edges at E are rounded r.

    The round between the two cylinders would touch the corner's cylinder past T (3.4 degrees past
    it here), 0.018 mm inside the wall plane. Onshape's ball rolls on over T: the round is a
    cylinder tangent to the wall plane and the hole, and the sliver vanishes (oracle 19's face
    dumps before and after Case Base #104 fit this closed form to 1e-12: the round's centre, its
    area and the volume removed). OCCT builds the same shape with a B-spline round."""

    R, H, r = 10.0, 1.0, 1.0
    SLIVER = math.radians(5.0)  # the sliver's angle about a

    def geometry(self):
        R, r = self.R, self.r
        a = (R, R)
        m = (R - R / math.sqrt(2), R - R / math.sqrt(2))
        theta = math.radians(45.0) - self.SLIVER
        rho = 2 * R * math.sin(theta / 2)
        at = math.radians(225.0) - theta
        E = (a[0] + R * math.cos(at), a[1] + R * math.sin(at))
        T = (0.0, R)
        # The rolled-on round's centre: r from the wall x = 0, rho + r from m
        c = (r, m[1] + math.sqrt((rho + r) ** 2 - (r - m[0]) ** 2))
        P1 = (0.0, c[1])
        P2 = (m[0] + rho * (c[0] - m[0]) / (rho + r), m[1] + rho * (c[1] - m[1]) / (rho + r))
        return dict(a=a, m=m, rho=rho, E=E, T=T, c=c, P1=P1, P2=P2)

    @staticmethod
    def turned(centre, p, q):
        a0 = math.atan2(p[1] - centre[1], p[0] - centre[0])
        a1 = math.atan2(q[1] - centre[1], q[0] - centre[0])
        return (a1 - a0 + math.pi) % (2 * math.pi) - math.pi

    def section(self, g):
        """The area the round removes: the sliver's arc E-T, the wall T-P1, the round's arc P1-P2
        and the hole's arc P2-E (the polygon, plus each arc's signed segment)"""
        pieces = [
            (g["E"], g["T"], g["a"]),
            (g["T"], g["P1"], None),
            (g["P1"], g["P2"], g["c"]),
            (g["P2"], g["E"], g["m"]),
        ]
        o = pieces[0][0]
        area = 0.0
        for p, q, centre in pieces:
            area += ((p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])) / 2
            if centre is not None:
                radius = math.dist(centre, p)
                t = self.turned(centre, p, q)
                area += radius * radius * (t - math.sin(t)) / 2
        return abs(area)

    def body(self, g):
        R, H, size = self.R, self.H, 40.0
        mid = V(g["m"][0], g["m"][1], 0)
        outline = Part.Wire(
            [
                Part.makeLine(V(R, 0, 0), V(size, 0, 0)),
                Part.makeLine(V(size, 0, 0), V(size, size, 0)),
                Part.makeLine(V(size, size, 0), V(0, size, 0)),
                Part.makeLine(V(0, size, 0), V(0, R, 0)),
                Part.Arc(V(0, R, 0), mid, V(R, 0, 0)).toShape(),
            ]
        )
        plate = Part.Face(outline).extrude(V(0, 0, H))
        hole = Part.makeCylinder(g["rho"], H, mid)
        return plate.cut(hole)

    def picks(self, body, g):
        ex, ey = g["E"]
        edges = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.Length - self.H) < 1e-7
            and all(
                min(
                    math.hypot(v.Point.x - ex, v.Point.y - ey),
                    math.hypot(v.Point.x - ey, v.Point.y - ex),
                )
                < 1e-6
                for v in e.Vertexes
            )
        ]
        self.assertEqual(len(edges), 2)
        return edges

    def testTheClosedForm(self):
        g = self.geometry()
        self.assertAlmostEqual(g["rho"], 6.840402866513, delta=1e-9)
        self.assertAlmostEqual(g["c"][1], 10.528349121216, delta=1e-9)
        self.assertAlmostEqual(self.section(g), 0.418488287552, delta=1e-9)
        angle = abs(self.turned(g["c"], g["P1"], g["P2"]))
        self.assertAlmostEqual(angle, 1.819372996450, delta=1e-9)
        # The premise: the round between the two cylinders touches the corner's cylinder past T
        R, r = self.R, self.r
        d = math.dist(g["a"], g["m"])
        x = (d * d + (R - r) ** 2 - (g["rho"] + r) ** 2) / (2 * d)
        h = math.sqrt((R - r) ** 2 - x * x)
        ux, uy = (g["m"][0] - g["a"][0]) / d, (g["m"][1] - g["a"][1]) / d
        between = min(
            ((g["a"][0] + x * ux - s * h * uy, g["a"][1] + x * uy + s * h * ux) for s in (1, -1)),
            key=lambda p: math.dist(p, g["E"]),
        )
        touch = math.degrees(math.atan2(between[1] - g["a"][1], between[0] - g["a"][0])) % 360
        self.assertLess(touch, 180.0)  # the sliver runs from 185 (E) to 180 (T)
        self.assertAlmostEqual(touch, 176.609094764, delta=1e-6)

    def testTheRoundRollsOnOntoTheWall(self):
        g = self.geometry()
        body = self.body(g)
        self.assertTrue(body.isValid())
        slivers = [
            f
            for f in body.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - self.R) < 1e-9
        ]
        self.assertEqual(len(slivers), 2)
        for f in slivers:
            self.assertAlmostEqual(f.Area, self.R * self.SLIVER * self.H, delta=1e-7)
        result = body.makeFillet(self.r, self.picks(body, g))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        removed = 2 * self.H * self.section(g)
        self.assertAlmostEqual(result.Volume, body.Volume - removed, delta=1e-6)
        for face in result.Faces:
            self.assertNotIn("BSpline", face.Surface.TypeId)
        for edge in result.Edges:
            self.assertIn(edge.Curve.TypeId, ("Part::GeomLine", "Part::GeomCircle"))
        # The slivers are gone, and two rounds took their place
        self.assertEqual(len(result.Faces), len(body.Faces))
        left = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - self.R) < 1e-9
        ]
        self.assertEqual(left, [])
        rounds = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - self.r) < 1e-9
        ]
        self.assertEqual(len(rounds), 2)
        angle = abs(self.turned(g["c"], g["P1"], g["P2"]))
        self.assertAlmostEqual(sum(f.Area for f in rounds), 2 * self.H * self.r * angle, delta=1e-6)
        # Each round's axis is r from its wall plane: (r, c) and (c, r)
        cx, cy = g["c"]
        for f in rounds:
            axis = f.Surface.Axis
            self.assertAlmostEqual(abs(axis.z), 1.0, delta=1e-9)
            p = f.Surface.Center
            off = min(math.hypot(p.x - cx, p.y - cy), math.hypot(p.x - cy, p.y - cx))
            self.assertLess(off, 1e-7)


class RoundAlongASplineEdgeTest(unittest.TestCase):
    """A constant round along a spline edge is OCCT's (NEW-165, ops#640, notes/fillet-spline-edge.md).

    A prism of height 8 over a convex G1 stadium: two straight sides of 30 at y = +-10, and caps that
    are cubic Bezier curves with poles (+-15, -+10), (+-27, -+10), (+-27, +-10), (+-15, +-10). The
    round of the whole top rim has the same section everywhere, square to the rim; Pappus over the
    closed convex rim, whose inward offset by d has length P - 2 pi d, gives the removed volume
    r^2 (1 - pi/4) (P - 2 pi k r), k = (5/6 - pi/4) / (1 - pi/4), and the round's area
    (pi r / 2) (P - 2 pi r + 4 r). Faces: the 6 base faces plus 4 rounds, two of them cylinders and
    two B-splines (the pipe about the cap's offset). The least radius of curvature on a cap is
    7.9609: past it no round exists, and the failure names OCCT and the curve kind."""

    H = 8.0
    LIMIT = 7.9609

    def rim(self, z):
        def bezier(poles):
            curve = Part.BezierCurve()
            curve.setPoles([V(x, y, z) for x, y in poles])
            return curve.toShape()

        return Part.Wire(
            [
                Part.makeLine(V(-15, -10, z), V(15, -10, z)),
                bezier([(15, -10), (27, -10), (27, 10), (15, 10)]),
                Part.makeLine(V(15, 10, z), V(-15, 10, z)),
                bezier([(-15, 10), (-27, 10), (-27, -10), (-15, -10)]),
            ]
        )

    def prism(self, walls):
        if walls == "extrusion":
            return Part.Face(self.rim(0)).extrude(V(0, 0, self.H))
        # A ruled loft: the caps' walls are B-spline surfaces, #165's kind
        return Part.makeLoft([self.rim(0), self.rim(self.H)], True, True)

    def top(self, body):
        return [
            e
            for e in body.Edges
            if abs(e.BoundBox.ZMin - self.H) < 1e-9 and abs(e.BoundBox.ZMax - self.H) < 1e-9
        ]

    def testRoundAsClosedForm(self):
        k = (5 / 6 - math.pi / 4) / (1 - math.pi / 4)
        for walls in ("extrusion", "loft"):
            body = self.prism(walls)
            self.assertTrue(body.isValid())
            P = self.rim(0).Length
            for r in (0.5, 2.0, 4.0):
                with self.subTest(walls=walls, r=r):
                    shape = body.makeFillet(r, self.top(body))
                    self.assertTrue(shape.isValid())
                    self.assertEqual(len(shape.Solids), 1)
                    self.assertEqual(len(shape.Faces), 10)
                    removed = r * r * (1 - math.pi / 4) * (P - 2 * math.pi * k * r)
                    # Shape.Volume is OCCT's default integration, which is 1e-4 mm3 off on these
                    # bodies either way (measured against the adaptive one: the loft at r 0.5 reads
                    # 7097.58318 as the ball's and 7097.58299 as OCCT's, for 7097.58310 both). At
                    # r 0.5 that is more than 1e-5 of what the round removes
                    self.assertAlmostEqual(
                        (body.Volume - shape.Volume) / removed, 1.0, delta=1e-5 + 2e-4 / removed
                    )
                    # By their corners: a spline face's box is its poles', which the compact fit
                    # of the ball's surface takes below the round
                    rounds = [
                        f
                        for f in shape.Faces
                        if all(v.Point.z > self.H - r - 1e-7 for v in f.Vertexes)
                        and f.Surface.TypeId != "Part::GeomPlane"
                    ]
                    self.assertEqual(len(rounds), 4)
                    area = math.pi * r / 2 * (P - 2 * math.pi * r + 4 * r)
                    self.assertAlmostEqual(sum(f.Area for f in rounds) / area, 1.0, delta=1e-5)
                    kinds = sorted(f.Surface.TypeId for f in rounds)
                    self.assertEqual(kinds.count("Part::GeomCylinder"), 2)
                    self.assertEqual(kinds.count("Part::GeomBSplineSurface"), 2)

    def testPastTheCurvatureLimitFailsTruthfully(self):
        for walls in ("extrusion", "loft"):
            with self.subTest(walls=walls):
                body = self.prism(walls)
                with self.assertRaises(Part.OCCError) as caught:
                    body.makeFillet(1.05 * self.LIMIT, self.top(body))
                message = str(caught.exception)
                self.assertNotIn("neither a line nor a circle", message)
                self.assertIn("OCCT failed on a round along", message)
                self.assertTrue("Bezier" in message or "B-spline" in message, message)


def ribbed_slot(rib_height, sketched=True):
    """A block 24 x 12 x 10 with a stadium slot 3 deep (centres x 20 and 32, radius 4) and a rib
    2 wide across it (x 25 to 27) standing rib_height on the floor at z 7, and the slot's top rim.
    sketched: the outline as a sketch gives it (line, three-point arc, line, three-point arc);
    otherwise its arcs are half circles from their centres, whose seams differ"""
    if sketched:
        edges = [
            Part.LineSegment(V(20, 4, 7), V(32, 4, 7)).toShape(),
            Part.Arc(V(32, 4, 7), V(36, 0, 7), V(32, -4, 7)).toShape(),
            Part.LineSegment(V(32, -4, 7), V(20, -4, 7)).toShape(),
            Part.Arc(V(20, -4, 7), V(16, 0, 7), V(20, 4, 7)).toShape(),
        ]
        wire = Part.Wire(edges)
    else:
        edges = [
            Part.makeCircle(4, V(20, 0, 7), V(0, 0, 1), 90, 270),
            Part.makeLine(V(20, -4, 7), V(32, -4, 7)),
            Part.makeCircle(4, V(32, 0, 7), V(0, 0, 1), -90, 90),
            Part.makeLine(V(32, 4, 7), V(20, 4, 7)),
        ]
        wire = Part.Wire(Part.__sortEdges__(edges))
    slot = Part.Face(wire).extrude(V(0, 0, 3))
    body = Part.makeBox(24, 12, 10, V(14, -6, 0)).cut(slot).removeSplitter()
    body = body.fuse(Part.makeBox(2, 10, rib_height, V(25, -5, 7))).removeSplitter()
    body = Part.Solid(body.Shells[0])
    rim = [
        e
        for e in body.Edges
        if abs(e.BoundBox.ZMin - 10) < 1e-9
        and abs(e.BoundBox.ZMax - 10) < 1e-9
        and e.BoundBox.XMin > 15.9
        and e.BoundBox.XMax < 36.1
        and abs(e.BoundBox.YMax) < 4.1
    ]
    return body, rim


def ribbed_slot_volume(rib_height):
    """The ribbed slot's block before the round: the block, less the slot, plus the rib"""
    return 24 * 12 * 10 - (math.pi * 16 + 8 * 12) * 3 + 2 * 8 * rib_height


def slot_rim_removed(r):
    """What a round of r on the slot's whole rim removes: the straight sides, and the half
    circles by Pappus (the section lies outside the radius 4)"""
    return fillet_section(r) * (2 * 12 + 2 * math.pi * (4 + fillet_centroid(r)))


class TangentLineStepTest(unittest.TestCase):
    """ops#806: a rib in a slot whose top is level with the rim round's lower tangent line. The
    slot's wall then has an edge on the round's contact line for part of its length, where
    OCCT 8.0.1's fillet read an edge curve that is not set and the process died (SIGSEGV in
    BRepBlend_SurfRstConstRad::Values). Onshape rounds it, or fails with an error, never a crash.
    The rib stays below the round, so the round is the rim's as without the rib."""

    def testRoundAtTheTangentLineIsExact(self):
        r = 1.0
        for sketched in (True, False):
            with self.subTest(sketched=sketched):
                body, rim = ribbed_slot(3 - r, sketched)
                self.assertTrue(body.isValid())
                self.assertEqual(len(rim), 4)
                self.assertAlmostEqual(body.Volume, ribbed_slot_volume(3 - r), delta=1e-6)
                # Must not crash: a round, exact, or an error
                try:
                    shape = body.makeFillet(r, rim)
                except Part.OCCError as e:
                    self.fail("the round at the tangent line failed: %s" % e)
                self.assertTrue(shape.isValid())
                self.assertEqual(len(shape.Solids), 1)
                self.assertAlmostEqual(
                    body.Volume - shape.Volume, slot_rim_removed(r), delta=1e-6
                )
                # The rib's top keeps its edge on the wall: nothing of the rib is rounded
                self.assertTrue(
                    any(
                        abs(f.BoundBox.ZMin - 9) < 1e-9
                        and abs(f.BoundBox.ZMax - 9) < 1e-9
                        and abs(f.Area - 16) < 1e-6
                        for f in shape.Faces
                    )
                )

    def testOneSideAtTheTangentLineIsRightOrLoud(self):
        # One straight side alone: OCCT's contour would run on along the tangent chain (its
        # error), never a crash
        body, rim = ribbed_slot(2.0)
        side = [e for e in rim if abs(e.BoundBox.YMin + 4) < 1e-9 and abs(e.BoundBox.YMax + 4) < 1e-9]
        self.assertEqual(len(side), 1)
        try:
            shape = body.makeFillet(1.0, side)
        except (Part.OCCError, FreeCAD.Base.CADKernelError) as e:
            self.assertIn("tangent", str(e))
            return
        self.assertTrue(shape.isValid())
        self.assertAlmostEqual(body.Volume - shape.Volume, 12 * fillet_section(1.0), delta=1e-6)

    def testNearTheTangentLineIsUnchanged(self):
        # Just below the line OCCT builds the same round; the check leaves it to OCCT
        body, rim = ribbed_slot(2.0 - 1e-3)
        shape = body.makeFillet(1.0, rim)
        self.assertTrue(shape.isValid())
        self.assertAlmostEqual(body.Volume - shape.Volume, slot_rim_removed(1.0), delta=1e-6)


def bent_block(turn, reflex=False, length=10.0, height=5.0):
    """A prism whose front wall turns by `turn` degrees at the origin, to the inside (a convex
    corner in plan) or, reflex, to the outside. The two top edges of the front, each `length`
    long, meet at (0, 0, height); each ends on a wall square to it."""
    a = math.radians(turn) * (-1 if reflex else 1)
    along = V(math.cos(a), math.sin(a), 0)
    square = V(-math.sin(a), math.cos(a), 0)
    end = along * length
    outline = [V(-length, 0, 0), V(0, 0, 0), end, end + square * 15, V(-length, 20, 0)]
    shape = Part.Face(Part.makePolygon(outline + outline[:1])).extrude(V(0, 0, height))
    top = [
        e
        for e in shape.Edges
        if abs(e.BoundBox.ZMin - height) < 1e-9
        and any(v.Point.distanceToPoint(V(0, 0, height)) < 1e-9 for v in e.Vertexes)
    ]
    top.sort(key=lambda e: e.CenterOfMass.x)
    return shape, top


def bent_removed(turn, size, reflex=False, length=10.0, chamfer=False):
    """What a round r (or a chamfer c) of both top edges of bent_block() removes. At the depth h
    the section loses a strip of width d along both edges, meeting in a mitre at the corner: the
    area 2 L d - d^2 tan(turn / 2) (plus, at a reflex corner). d = r - sqrt(r^2 - (r - h)^2) for
    the round, c - h for the chamfer, integrated over the depth."""
    first = size * size / 2 if chamfer else size * size * (1 - math.pi / 4)
    second = size**3 / 3 if chamfer else size**3 * (5 / 3 - math.pi / 2)
    corner = math.tan(math.radians(turn) / 2) * second
    return 2 * length * first + (corner if reflex else -corner)


class KinkedContourTest(unittest.TestCase):
    """ops#762, the root cause: OCCT 8.0.1 carries a fillet's or chamfer's contour on past a vertex
    wherever the faces at the vertex's other edges meet within 0.1 rad (5.73 degrees), whatever the
    two edges' own directions. Each edge's strip then ends in a cross-section at the vertex and the
    wedge between the cross-sections is closed with planes: a valid solid with a tooth at the
    corner, short of the mitre by up to 2 % of the removed volume here, with no error. From 0.1 rad
    on OCCT builds the mitre itself. Onshape mitres both."""

    def testARoundOverASlightCornerMitres(self):
        for turn in (5.0, 3.0, 1.0):
            for reflex in (False, True):
                with self.subTest(turn=turn, reflex=reflex):
                    shape, top = bent_block(turn, reflex)
                    self.assertEqual(len(top), 2)
                    result = shape.makeFillet(1.0, top)
                    self.assertTrue(result.isValid())
                    self.assertEqual(len(result.Solids), 1)
                    self.assertAlmostEqual(
                        shape.Volume - result.Volume, bent_removed(turn, 1.0, reflex), delta=1e-6
                    )

    def testAChamferOverASlightCornerMitres(self):
        for turn in (5.0, 3.0, 1.0):
            for reflex in (False, True):
                with self.subTest(turn=turn, reflex=reflex):
                    shape, top = bent_block(turn, reflex)
                    result = shape.makeChamfer(1.0, top)
                    self.assertTrue(result.isValid())
                    self.assertEqual(len(result.Solids), 1)
                    self.assertAlmostEqual(
                        shape.Volume - result.Volume,
                        bent_removed(turn, 1.0, reflex, chamfer=True),
                        delta=1e-6,
                    )

    def testFromOcctsOwnLimitOnAsBefore(self):
        # Control: at 6 degrees OCCT ends its contours at the corner and mitres them itself
        shape, top = bent_block(6.0)
        result = shape.makeFillet(1.0, top)
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(shape.Volume - result.Volume, bent_removed(6.0, 1.0), delta=1e-5)

    def testATangentChainIsStillOne(self):
        # Control: a turn below OCCT's own tangency (0.01 rad) stays a tangent chain, as before:
        # picking one edge rounds both
        shape, top = bent_block(0.3)
        one = shape.makeFillet(1.0, top[:1])
        both = shape.makeFillet(1.0, top)
        self.assertTrue(one.isValid())
        self.assertAlmostEqual(one.Volume, both.Volume, delta=1e-9)

    def testOneEdgeOfTheCornerRunsStraightOn(self):
        # One edge picked: the round does not carry on past the corner (Onshape's propagation
        # doesn't either); it runs straight on and leaves the body where the wall turns away,
        # as OCCT's does from 0.1 rad on. Past the corner it takes the wedge between the wall
        # and the strip: d^2 / (2 tan(turn)) at each depth (r 0.5: the wedge, r / tan(turn) long,
        # ends before the second edge does)
        r = 0.5
        for turn in (5.0, 3.0, 6.0):
            with self.subTest(turn=turn):
                shape, top = bent_block(turn)
                result = shape.makeFillet(r, top[:1])
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                self.assertLess(r / math.tan(math.radians(turn)), 10)
                expected = 10 * r * r * (1 - math.pi / 4) + r**3 * (5 / 3 - math.pi / 2) / (
                    2 * math.tan(math.radians(turn))
                )
                self.assertAlmostEqual(shape.Volume - result.Volume, expected, delta=1e-5)

    def testAPolygonsRimMitresAtEveryCorner(self):
        # The issue's model: OCCT's contours close round the rim from 63 sides on
        for sides in (63, 100):
            with self.subTest(sides=sides):
                shape, rim = VolumeSignTest.prism(sides)
                self.assertEqual(len(rim), sides)
                result = shape.makeFillet(0.2, rim)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Faces), 2 * sides + 2)
                self.assertAlmostEqual(
                    shape.Volume - result.Volume, VolumeSignTest.removed(sides, 0.2), delta=1e-6
                )
                chamfered = shape.makeChamfer(0.2, rim)
                self.assertTrue(chamfered.isValid())
                expected = sides * 2.0 * 0.02 - sides * math.tan(math.pi / sides) * 0.008 / 3
                self.assertAlmostEqual(shape.Volume - chamfered.Volume, expected, delta=1e-6)

    @staticmethod
    def flushWall(bend):
        """A plate 40 x 30 x 4 with a wall 10 high on it, whose round end (R 2) stands flush on the
        plate's end x = 20 and whose +y side turns by bend degrees at x = 14 (> 0: the wall is convex
        there). The shape, and its foot's edges on that side: the +y arc, which meets the plate's
        border tangentially at (20, 2), and the lines"""
        V = FreeCAD.Vector
        low = 4 - 4 * math.tan(math.radians(bend))
        arc = Part.Arc(V(18, 0), V(20, 2), V(18, 4)).toShape()
        corner = Part.Arc(V(18, 0), V(18 + math.sqrt(2), 2 - math.sqrt(2)), V(20, 2)).toShape()
        plate = Part.Wire(
            [corner] + Part.makePolygon([V(20, 2), V(20, 30), V(-20, 30), V(-20, 0), V(18, 0)]).Edges
        )
        side = [V(18, 4), V(14, 4), V(10, low)] if bend else [V(18, 4), V(10, 4)]
        wall = Part.Wire([arc] + Part.makePolygon(side + [V(10, 0), V(18, 0)]).Edges)
        shape = Part.Face(plate).extrude(V(0, 0, 4)).fuse(Part.Face(wall).extrude(V(0, 0, 14)))
        shape = shape.removeSplitter()
        foot = [
            e
            for e in shape.Edges
            if all(abs(v.Z - 4) < 1e-6 for v in e.Vertexes)
            and 10.1 < e.CenterOfMass.x < 19.9
            and 3 < e.CenterOfMass.y < 5
        ]
        return shape, foot

    @staticmethod
    def flushAdded(bend, r):
        """What a round r of flushWall()'s foot adds: the section (r x r less the quarter disc)
        turned about the arc's axis and cut at the plate's end x = 20, and carried along the lines,
        mitred at the bend and cut at the wall's end x = 10"""
        area, moment = r * r * (1 - math.pi / 4), r**3 * (5 / 6 - math.pi / 4)
        turned = graded_integral(
            lambda d: (r - math.sqrt(max(0.0, d * (2 * r - d)))) * (2 + d) * math.asin(2 / (2 + d)),
            0.0,
            r,
            at_b=False,
        )
        b = math.radians(bend)
        return turned + 4 * area * (1 + 1 / math.cos(b)) + moment * (2 * math.tan(b / 2) - math.tan(b))

    def testAFootFlushOnTheBorderBuildsOverASlightCorner(self):
        # ops#1471: without the bend the round builds (with the wider scope, where OCCT fails); with
        # it the kink's route asked the plain request alone and refused "an end face parallel to the
        # edge"
        for bend in (0.0, 2.0, -2.0, 5.0, 0.8):
            with self.subTest(bend=bend):
                shape, foot = self.flushWall(bend)
                self.assertTrue(shape.isValid())
                self.assertEqual(len(foot), 3 if bend else 2)
                result = shape.makeFillet(0.5, foot)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                self.assertAlmostEqual(
                    result.Volume - shape.Volume, self.flushAdded(bend, 0.5), delta=1e-5
                )

    def testAnArcEndingAtTheCornerIsStillRefused(self):
        # ops#1471: the arc and its tangent line on the other side picked, the line past the slight
        # corner not: the wider scope would run the round on to that line's wall, an end not known
        # from Onshape
        V = FreeCAD.Vector
        for turn in (2.0, -2.0, 5.0):
            with self.subTest(turn=turn):
                low = 4 - 8 * math.tan(math.radians(turn))
                arc = Part.Arc(V(18, 0), V(20, 2), V(18, 4)).toShape()
                rest = Part.makePolygon([V(18, 4), V(10, low), V(10, 0), V(18, 0)]).Edges
                wall = Part.Face(Part.Wire([arc] + rest)).extrude(V(0, 0, 14))
                shape = Part.makeBox(60, 60, 4, V(-20, -30, 0)).fuse(wall).removeSplitter()
                foot = [
                    e
                    for e in shape.Edges
                    if isinstance(e.Curve, Part.Circle) and abs(e.CenterOfMass.z - 4) < 1e-6
                ]
                self.assertEqual(len(foot), 1)
                with self.assertRaisesRegex(Exception, "slight corner.*does not contain its axis"):
                    shape.makeFillet(0.5, foot)
                shape, foot = self.flushWall(turn)
                foot = [e for e in foot if e.CenterOfMass.x > 14.5]
                self.assertEqual(len(foot), 2)
                with self.assertRaisesRegex(Exception, "slight corner.*parallel to the edge$"):
                    shape.makeFillet(0.5, foot)

    def testTwoRadiiOverTheCornerAreRefused(self):
        # Part::Fillet with a radius per edge runs OCCT's maker alone: it fails, never the tooth
        shape, top = bent_block(5.0)
        doc = FreeCAD.newDocument("KinkedContourTest")
        try:
            base = doc.addObject("Part::Feature", "Base")
            base.Shape = shape
            fillet = doc.addObject("Part::Fillet", "Fillet")
            fillet.Base = base
            picked = [i for i, e in enumerate(shape.Edges, 1) if any(e.isSame(x) for x in top)]
            self.assertEqual(len(picked), 2)
            fillet.Edges = [(picked[0], 1.0, 1.0), (picked[1], 0.5, 0.5)]
            doc.recompute()
            self.assertFalse(fillet.isValid())
            self.assertIn("slight corner", fillet.getStatusString())
            fillet.Edges = [(picked[0], 1.0, 1.0), (picked[1], 1.0, 1.0)]
            doc.recompute()
            self.assertTrue(fillet.isValid())
            self.assertAlmostEqual(
                shape.Volume - fillet.Shape.Volume, bent_removed(5.0, 1.0), delta=1e-6
            )
        finally:
            FreeCAD.closeDocument(doc.Name)


def graded_integral(f, a, b, at_b=True, levels=40):
    """The integral of f over [a, b], graded towards an end point where f has a square root's kink"""
    total = 0.0
    for k in range(levels):
        lo, hi = 1 - 2.0**-k, 1 - 2.0 ** -(k + 1)
        if at_b:
            total += gauss_legendre(f, a + (b - a) * lo, a + (b - a) * hi)
        else:
            total += gauss_legendre(f, b - (b - a) * hi, b - (b - a) * lo)
    return total


class ArcEndPlaneTest(unittest.TestCase):
    """ops#888 A2, designed: a boss of radius R = 10 and height H = 2, cut by the chord plane x = c = 5
    (the material x <= c), its top arc chamfered or rounded. OCCT fails from the limit (the size H) up,
    and the arc's ends lie on the chord plane, which does not contain the axis. Onshape's dress-up
    surface (the cone or torus) runs on to the chord face, which trims it: the result is the boss
    minus the ring of the section revolved about the axis, cut by the chord's half-space. Past
    R - c = 5 the section reaches in past the chord's distance from the axis, and the face runs on
    across the chord in one piece. With a second plane through the axis, y >= 0, only one end is on
    the chord: half the boss and half of what goes.

    In a slice at the depth z below the top the section spans the radii rho1(z)..R (the chamfer's
    rho1 = R - d + z, the round's R - d + sqrt(d^2 - (d - z)^2)); the ring takes pi (R^2 - rho1^2)
    of it, less the part beyond the chord, F(R) - F(max(c, rho1)) with
    F(rho) = rho^2 acos(c / rho) - c sqrt(rho^2 - c^2), the integral of 2 rho acos(c / rho)."""

    R, H, c = 10.0, 2.0, 5.0
    unit = 1.0  # the sizes below are in units of R / 10 (ArcEndPlaneAt600Test)

    def body(self, half=False):
        R, H, c = self.R, self.H, self.c
        keep = Part.makeBox(4 * R, 4 * R, 4 * H, V(c - 4 * R, -2 * R, -H))
        if half:
            keep = keep.common(Part.makeBox(4 * R, 4 * R, 4 * H, V(-2 * R, 0, -H)))
        body = Part.makeCylinder(R, H).common(keep).removeSplitter()
        arcs = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - R) < 1e-9
            and all(abs(v.Point.z - H) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(arcs), 1)
        return body, arcs[0]

    def removed(self, kind, d, half=False):
        R, c = self.R, self.c
        top = min(self.H, d)

        def F(rho):
            return rho * rho * math.acos(c / rho) - c * math.sqrt(rho * rho - c * c)

        def slice_area(rho1):
            return math.pi * (R * R - rho1 * rho1) - (F(R) - F(max(c, rho1)))

        if kind == "chamfer":
            rho = lambda z: R - d + z
            f = lambda z: slice_area(rho(z))
            a, b = 0.0, top
            split = d - (R - c)  # where rho1 = c
        else:
            # z = d (1 - cos t): rho1 = R - d + d sin t, dz = d sin t dt
            f = lambda t: slice_area(R - d + d * math.sin(t)) * d * math.sin(t)
            a, b = 0.0, math.acos(1 - top / d)
            s = 1 - (R - c) / d
            split = math.asin(s) if 0 < s < 1 else -1.0
        if a < split < b:
            total = graded_integral(f, a, split) + graded_integral(f, split, b, at_b=False)
        else:
            total = graded_integral(f, a, b)
        return total / 2 if half else total

    def ring(self, kind, d):
        """The section at the rim in the half-plane y = 0, x > 0, revolved a whole turn"""
        R, H = self.R, self.H
        if kind == "chamfer":
            section = Part.Face(Part.makePolygon([V(R, 0, H), V(R - d, 0, H), V(R, 0, H - d), V(R, 0, H)]))
        else:
            square = Part.makePolygon(
                [V(R, 0, H), V(R - d, 0, H), V(R - d, 0, H - d), V(R, 0, H - d), V(R, 0, H)]
            )
            ball = Part.Face(Part.Wire(Part.makeCircle(d, V(R - d, 0, H - d), V(0, 1, 0))))
            section = Part.Face(square).cut(ball)
        return section.revolve(V(0, 0, 0), V(0, 0, 1), 360)

    def check(self, kind, d, half=False, faces=None):
        d *= self.unit
        body, arc = self.body(half)
        result = body.makeChamfer(d, [arc]) if kind == "chamfer" else body.makeFillet(d, [arc])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        # The shape: the boss less the ring, which the boss's own faces cut
        expected = body.cut(self.ring(kind, d))
        cube = self.unit**3
        self.assertLess(result.cut(expected).Volume, 1e-6 * cube)
        self.assertLess(expected.cut(result).Volume, 1e-6 * cube)
        # The volume in closed form; OCCT integrates a trimmed torus's volume only to about 5e-6
        removed = self.removed(kind, d, half)
        tolerance = 1e-6 * cube if kind == "chamfer" else 1e-5 * removed
        self.assertAlmostEqual(body.Volume - result.Volume, removed, delta=tolerance)
        if faces is not None:
            self.assertEqual(len(result.Faces), faces)
        # Nothing beyond the chord, whose face is one: the tool's end there merged into it
        chord = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomPlane" and abs(f.normalAt(0, 0).x - 1) < 1e-9
        ]
        self.assertEqual(len(chord), 1)
        self.assertLessEqual(result.optimalBoundingBox().XMax, self.c + 1e-6 * self.unit)
        return result

    def testChamferToTheLimit(self):
        # the cone takes the whole wall: top, bottom, chord and cone
        self.check("chamfer", 2.0, faces=4)

    def testChamferPastItsStrip(self):
        # 4 on a strip 2 wide: the cone runs out through the bottom, past the vertex to the chord
        self.check("chamfer", 4.0, faces=4)

    def testChamferAcrossTheChord(self):
        # 6: the cone reaches in to radius 4 at the top, inside the chord's distance 5: one face across it
        result = self.check("chamfer", 6.0, faces=4)
        cones = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCone"]
        self.assertEqual(len(cones), 1)

    def testRoundToTheLimit(self):
        self.check("fillet", 2.0, faces=4)

    def testRoundPastItsStrip(self):
        self.check("fillet", 4.0, faces=4)

    def testRoundAcrossTheChord(self):
        self.check("fillet", 6.0, faces=4)

    def testOneEndOnTheChord(self):
        # half the boss: one end on the plane y = 0 through the axis, the other on the chord
        for kind in ("chamfer", "fillet"):
            with self.subTest(kind=kind):
                self.check(kind, 4.0, half=True, faces=5)

    def testSplitBySeamAsOneArc(self):
        # The cylinder turned half a turn: its seam splits the top arc in two. The same boss, so
        # the same result, the ring across the chord (6) as one tool for both arcs (ops#888)
        R, H, c = self.R, self.H, self.c
        keep = Part.makeBox(4 * R, 4 * R, 4 * H, V(c - 4 * R, -2 * R, -H))
        cylinder = Part.makeCylinder(R, H)
        cylinder.rotate(V(0, 0, 0), V(0, 0, 1), 180)
        body = cylinder.common(keep).removeSplitter()
        arcs = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - R) < 1e-9
            and all(abs(v.Point.z - H) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(arcs), 2)
        cube = self.unit**3
        for kind in ("chamfer", "fillet"):
            for d in (2.0, 4.0, 6.0):
                with self.subTest(kind=kind, size=d):
                    one = self.check(kind, d)
                    size = d * self.unit
                    two = body.makeChamfer(size, arcs) if kind == "chamfer" else body.makeFillet(size, arcs)
                    self.assertTrue(two.isValid())
                    self.assertEqual(len(two.Solids), 1)
                    self.assertLess(two.cut(one).Volume, 1e-6 * cube)
                    self.assertLess(one.cut(two).Volume, 1e-6 * cube)

    def testOneEndOnTheChordAcrossItIsRefused(self):
        # 6 with one end on the chord: the turn on past it never reaches the chord's far side
        body, arc = self.body(half=True)
        with self.assertRaises(Exception) as caught:
            body.makeChamfer(6.0 * self.unit, [arc])
        self.assertIn("never reaches the end plane", str(caught.exception))


class ArcEndPlaneAt600Test(ArcEndPlaneTest):
    """ArcEndPlaneTest at 30 times the size (R 300 mm): a trimmed torus's volume integrates to about
    2e-6 of it there, which the construction's balance check allows (review of ops#888 A2)"""

    R, H, c = 300.0, 60.0, 150.0
    unit = 30.0


class ArcEndConsumedSegmentTest(unittest.TestCase):
    """A D-shaped boss: a cylinder R 10, H 3 cut by the chord plane x = 8 (the material x >= c), so
    its top face is the minor segment between the top arc and the chord, sagitta s = R - c = 2.
    The top arc is chamfered or rounded at d. Where d > s the section's inner circle (radius R - d)
    lies wholly beyond the chord plane: the dress-up surface runs on across the whole segment and
    consumes the top face, as Onshape's does (FGF-FF1010 Case #48, ops#1246). The result is the
    boss less the ring of the section revolved about the axis: no top plane left, one cone (or
    torus) face, the solid's highest point on the cone over the chord's middle, z = H - (d - s).
    Below s the top face stays (the control)."""

    R, H, c = 10.0, 3.0, 8.0
    unit = 1.0
    # The cylinder's seam turned to x = -R, away from the segment: one top arc
    seamTurn, pieces = 180, 1
    # The wall split this far below the arc (two stacked pieces, no refine), or not at all
    wallSplit = None

    def body(self):
        R, H, c = self.R, self.H, self.c
        keep = Part.makeBox(4 * R, 4 * R, 4 * H, V(c, -2 * R, -H))
        if self.wallSplit is None:
            cylinder = Part.makeCylinder(R, H)
            cylinder.rotate(V(0, 0, 0), V(0, 0, 1), self.seamTurn)
            body = cylinder.common(keep).removeSplitter()
        else:
            low = Part.makeCylinder(R, H - self.wallSplit)
            high = Part.makeCylinder(R, self.wallSplit, V(0, 0, H - self.wallSplit))
            for piece in (low, high):
                piece.rotate(V(0, 0, 0), V(0, 0, 1), self.seamTurn)
            body = low.common(keep).fuse(high.common(keep))
        arcs = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - R) < 1e-9
            and all(abs(v.Point.z - H) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(arcs), self.pieces)
        return body, arcs

    def ring(self, kind, d):
        """The section at the rim in the half-plane y = 0, x > 0, revolved a whole turn"""
        R, H = self.R, self.H
        if kind == "chamfer":
            section = Part.Face(Part.makePolygon([V(R, 0, H), V(R - d, 0, H), V(R, 0, H - d), V(R, 0, H)]))
        else:
            square = Part.makePolygon(
                [V(R, 0, H), V(R - d, 0, H), V(R - d, 0, H - d), V(R, 0, H - d), V(R, 0, H)]
            )
            ball = Part.Face(Part.Wire(Part.makeCircle(d, V(R - d, 0, H - d), V(0, 1, 0))))
            section = Part.Face(square).cut(ball)
        return section.revolve(V(0, 0, 0), V(0, 0, 1), 360)

    def check(self, kind, d):
        d *= self.unit
        body, arcs = self.body()
        result = body.makeChamfer(d, arcs) if kind == "chamfer" else body.makeFillet(d, arcs)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        expected = body.cut(self.ring(kind, d))
        cube = self.unit**3
        self.assertLess(result.cut(expected).Volume, 1e-6 * cube)
        self.assertLess(expected.cut(result).Volume, 1e-6 * cube)
        if self.wallSplit is not None:
            # No sliver (the revolved ring's own seam splits the expected solid's faces, so its
            # face count is no reference)
            self.assertGreater(min(f.Area for f in result.Faces), 1e-2 * self.unit**2)
        tops = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.normalAt(0, 0).z - 1) < 1e-9
            and abs(f.CenterOfMass.z - self.H) < 1e-9 * self.unit
        ]
        return result, tops

    def testChamferWiderThanTheSagittaConsumesTheTop(self):
        s = (self.R - self.c) / self.unit
        for d in (2.1, 2.5, 2.9):
            with self.subTest(size=d):
                result, tops = self.check("chamfer", d)
                self.assertEqual(tops, [])
                # top face out, cone in: bottom, wall, chord, cone
                if self.wallSplit is None:
                    self.assertEqual(len(result.Faces), 4)
                cones = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCone"]
                self.assertEqual(len(cones), 1)
                self.assertAlmostEqual(
                    result.optimalBoundingBox().ZMax, self.H - (d - s) * self.unit, delta=1e-6 * self.unit
                )
                # The chord wall's top edge is the cone's section, not a line
                chord = [
                    f
                    for f in result.Faces
                    if f.Surface.TypeId == "Part::GeomPlane" and abs(f.normalAt(0, 0).x + 1) < 1e-9
                ]
                # (two pieces where the wall is split)
                self.assertEqual(len(chord), 1 if self.wallSplit is None else 2)
                self.assertTrue(any(e.Curve.TypeId != "Part::GeomLine" for f in chord for e in f.Edges))

    def testRoundWiderThanTheSagittaConsumesTheTop(self):
        result, tops = self.check("fillet", 2.5)
        self.assertEqual(tops, [])
        if self.wallSplit is None:
            self.assertEqual(len(result.Faces), 4)

    def testChamferNarrowerThanTheSagittaKeepsTheTop(self):
        result, tops = self.check("chamfer", 1.5)
        self.assertEqual(len(tops), 1)


class ArcEndConsumedSegmentAt300Test(ArcEndConsumedSegmentTest):
    """ArcEndConsumedSegmentTest at 30 times the size"""

    R, H, c = 300.0, 90.0, 240.0
    unit = 30.0


class ArcEndConsumedSplitSegmentTest(ArcEndConsumedSegmentTest):
    """ArcEndConsumedSegmentTest with the cylinder's seam at x = R, inside the segment: the top arc
    is two arcs of one circle meeting tangentially at the seam's vertex, both picked, a chain whose
    free ends are on the chord plane (ringChains). The same result: the chain's one ring consumes
    the top face (ops#898, FGF-FF1010 Case #48, ops#1246's segment split by the seam)"""

    seamTurn, pieces = 0, 2


class ArcEndConsumedSplitSegmentAt300Test(ArcEndConsumedSplitSegmentTest):
    """ArcEndConsumedSplitSegmentTest at 30 times the size"""

    R, H, c = 300.0, 90.0, 240.0
    unit = 30.0


class ArcEndConsumedSplitWallTest(ArcEndConsumedSegmentTest):
    """ArcEndConsumedSegmentTest with the boss's wall split 2 below the arc (two stacked pieces, as
    two pads without refine give): the chamfer's leg on the wall, 2.1 to 2.9, runs past the split
    onto the lower piece of the same cylinder and chord plane, a split Onshape's bodies never have.
    The same result as the unsplit boss (ops#898, FGF-FF1010 Case #48: a 5.5 chamfer over a 5 mm
    strip); the 1.5 control stays on the upper piece"""

    H = 3.0
    wallSplit = 2.0


class ArcEndConsumedSplitWallSeamTest(ArcEndConsumedSplitWallTest):
    """ArcEndConsumedSplitWallTest with the top arc split by the seam too, both picked (#48's form)"""

    seamTurn, pieces = 0, 2


class ArcEndConsumedSplitWallAt300Test(ArcEndConsumedSplitWallSeamTest):
    """ArcEndConsumedSplitWallSeamTest at 30 times the size"""

    R, H, c = 300.0, 90.0, 240.0
    wallSplit = 60.0
    unit = 30.0


class SplitWallDressUpTest(unittest.TestCase):
    """A block 10 x 10 x 8 of two stacked boxes (z 0..6 and 6..8, no refine): each side wall is two
    coplanar faces split at z 6. The top edge at y = 0 chamfered or rounded at 2.5: the leg on the
    wall runs past the split (z 5.5) onto the lower piece of the same plane, which is no wall
    (ops#898). The result is the block less the prism of the dress-up's section along the edge, as
    for the unsplit block; at 1.5 the leg stays on the upper piece"""

    def body(self):
        body = Part.makeBox(10, 10, 6).fuse(Part.makeBox(10, 10, 2, V(0, 0, 6)))
        edges = [
            e
            for e in body.Edges
            if abs(e.BoundBox.ZMin - 8) < 1e-9
            and abs(e.BoundBox.ZMax - 8) < 1e-9
            and abs(e.BoundBox.YMax) < 1e-9
        ]
        self.assertEqual(len(edges), 1)
        return body, edges

    def section(self, kind, d):
        corner = Part.Face(Part.makePolygon([V(0, 0, 8), V(0, d, 8), V(0, 0, 8 - d), V(0, 0, 8)]))
        if kind == "fillet":
            square = Part.makePolygon([V(0, 0, 8), V(0, d, 8), V(0, d, 8 - d), V(0, 0, 8 - d), V(0, 0, 8)])
            ball = Part.Face(Part.Wire(Part.makeCircle(d, V(0, d, 8 - d), V(1, 0, 0))))
            corner = Part.Face(square).cut(ball)
        return corner.extrude(V(10, 0, 0))

    def check(self, kind, d):
        body, edges = self.body()
        result = body.makeChamfer(d, edges) if kind == "chamfer" else body.makeFillet(d, edges)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        expected = body.cut(self.section(kind, d))
        self.assertLess(result.cut(expected).Volume, 1e-6)
        self.assertLess(expected.cut(result).Volume, 1e-6)
        self.assertAlmostEqual(result.Volume, expected.Volume, delta=1e-6)
        # No sliver: the faces of the block less the prism, built by a plain cut
        self.assertEqual(len(result.Faces), len(expected.Faces))

    def testChamferPastTheSplit(self):
        # 2.0: the leg ends on the split edge
        for d in (1.5, 2.0, 2.5, 4.0):
            with self.subTest(size=d):
                self.check("chamfer", d)

    def testRoundPastTheSplit(self):
        for d in (1.5, 2.0, 2.5, 4.0):
            with self.subTest(size=d):
                self.check("fillet", d)

    def testChamferPastTwoSplits(self):
        """Three stacked boxes (z 0..4, 4..6, 6..8): a chamfer 4.5 runs past both splits"""
        body = (
            Part.makeBox(10, 10, 4)
            .fuse(Part.makeBox(10, 10, 2, V(0, 0, 4)))
            .fuse(Part.makeBox(10, 10, 2, V(0, 0, 6)))
        )
        edges = [
            e
            for e in body.Edges
            if abs(e.BoundBox.ZMin - 8) < 1e-9
            and abs(e.BoundBox.ZMax - 8) < 1e-9
            and abs(e.BoundBox.YMax) < 1e-9
        ]
        # 4.0: the leg ends on the lower split
        for d in (4.0, 4.5):
            with self.subTest(size=d):
                result = body.makeChamfer(d, edges)
                self.assertTrue(result.isValid())
                expected = body.cut(self.section("chamfer", d))
                self.assertLess(result.cut(expected).Volume, 1e-6)
                self.assertLess(expected.cut(result).Volume, 1e-6)
                self.assertEqual(len(result.Faces), len(expected.Faces))

    def testLedgeBeyondTheSplitRefuses(self):
        """A ledge in front of the lower piece (top at z 4): the leg of a chamfer 4.5 runs past the
        split and into the ledge, which on the unsplit block trims it (Onshape's wall). The walls
        beyond the piece past the split are not read: a loud refusal, never a plain cut"""
        body, edges = self.body()
        body = body.fuse(Part.makeBox(10, 5, 4, V(0, -5, 0)))
        edges = [
            e
            for e in body.Edges
            if abs(e.BoundBox.ZMin - 8) < 1e-9
            and abs(e.BoundBox.ZMax - 8) < 1e-9
            and abs(e.BoundBox.YMax) < 1e-9
        ]
        self.assertEqual(len(edges), 1)
        with self.assertRaisesRegex(Part.OCCError, "exact construction refused"):
            body.makeChamfer(4.5, edges)


class ArcEndRingTest(unittest.TestCase):
    """ops#888 A2, where OCCT builds: oracle s8ecd's DU2 (notes/onshape-facts.md), a plate 30 x 30 x 3
    under a boss of radius 10, z 3..9, whose profile is cut by the chord y = 8 (one arc, as a sketch
    gives it). From the size R - c = 2 up the section reaches inside the chord's distance from the
    axis, and Onshape's cone or torus runs on across the chord, which cuts it: the top becomes a disc.
    OCCT builds a valid shape there that is not that (DU2's chamfer 4: 4121.743 against Onshape's
    4103.824, 13 faces against 10), so the exact construction builds it (FilletFallback::endsInRing).
    Below R - c OCCT's result is the ring's already and stays OCCT's."""

    R, top, c = 10.0, 9.0, 8.0

    def body(self, seam=False):
        R, c = self.R, self.c
        if seam:
            # the cylinder's seam splits the top circle into two arcs
            boss = Part.makeCylinder(R, 6, V(0, 0, 3)).common(Part.makeBox(40, 40, 20, V(-20, c - 40, 0)))
        else:
            x = math.sqrt(R * R - c * c)
            profile = Part.Wire(
                [
                    Part.Arc(V(x, c, 3), V(0, -R, 3), V(-x, c, 3)).toShape(),
                    Part.LineSegment(V(-x, c, 3), V(x, c, 3)).toShape(),
                ]
            )
            boss = Part.Face(profile).extrude(V(0, 0, 6))
        body = Part.makeBox(30, 30, 3, V(-15, -15, 0)).fuse(boss).removeSplitter()
        arcs = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and all(abs(v.Point.z - self.top) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(arcs), 2 if seam else 1)
        self.assertAlmostEqual(body.Volume, 4486.85493, delta=1e-4)
        return body, arcs

    def ring(self, kind, d):
        R, H = self.R, self.top
        if kind == "chamfer":
            section = Part.Face(Part.makePolygon([V(R, 0, H), V(R - d, 0, H), V(R, 0, H - d), V(R, 0, H)]))
        else:
            square = Part.makePolygon(
                [V(R, 0, H), V(R - d, 0, H), V(R - d, 0, H - d), V(R, 0, H - d), V(R, 0, H)]
            )
            ball = Part.Face(Part.Wire(Part.makeCircle(d, V(R - d, 0, H - d), V(0, 1, 0))))
            section = Part.Face(square).cut(ball)
        return section.revolve(V(0, 0, 0), V(0, 0, 1), 360)

    def dress(self, kind, d, seam=False):
        body, arcs = self.body(seam)
        result = body.makeChamfer(d, arcs) if kind == "chamfer" else body.makeFillet(d, arcs)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        expected = body.cut(self.ring(kind, d))
        self.assertLess(result.cut(expected).Volume, 1e-6)
        self.assertLess(expected.cut(result).Volume, 1e-6)
        return result

    def testAsOnshape(self):
        # Onshape's values (evVolume HIGH); a trimmed torus's volume integrates to about 1e-7 here
        for kind, volume, area, delta in (
            ("chamfer", 4103.82368, 2376.07238, 1e-4),
            ("fillet", 4320.18881, 2429.58734, 1e-3),
        ):
            with self.subTest(kind=kind):
                result = self.dress(kind, 4.0)
                self.assertAlmostEqual(result.Volume, volume, delta=delta)
                self.assertAlmostEqual(result.Area, area, delta=1e-4)
                self.assertEqual(len(result.Faces), 10)

    def testFromRMinusC(self):
        # Past the threshold: the ring cut by the chord, 10 faces (the top a disc)
        for kind, d in (("chamfer", 2.05), ("chamfer", 3.0), ("fillet", 2.5), ("fillet", 5.0)):
            with self.subTest(kind=kind, size=d):
                self.assertEqual(len(self.dress(kind, d).Faces), 10)

    def testAtRMinusC(self):
        # At d = R - c the section's inner circle touches the chord at one point, where both ends'
        # tangent points coincide: the ring, as on either side of it (review r2 of fork PR 474;
        # OCCT's is 0.566 more). On two walls Onshape is not the ring there (ArcEndTwoWallsTest)
        for kind in ("chamfer", "fillet"):
            with self.subTest(kind=kind):
                self.assertEqual(len(self.dress(kind, 2.0).Faces), 10)

    def testBelowRMinusCStaysOccts(self):
        # Below it each end's tool ends on the chord: OCCT's result, which is the same shape
        for kind in ("chamfer", "fillet"):
            with self.subTest(kind=kind):
                self.dress(kind, 1.5)

    def testSplitBySeamAsOnshape(self):
        # Two arcs of one circle (the cylinder's seam): the one ring across both, Onshape's single
        # arc's values (testAsOnshape), its faces generated by both arcs
        for kind, volume, area, delta in (
            ("chamfer", 4103.82368, 2376.07238, 1e-4),
            ("fillet", 4320.18881, 2429.58734, 1e-3),
        ):
            with self.subTest(kind=kind):
                result = self.dress(kind, 4.0, seam=True)
                self.assertAlmostEqual(result.Volume, volume, delta=delta)
                self.assertAlmostEqual(result.Area, area, delta=1e-4)
                self.assertEqual(len(result.Faces), 10)

    def testSplitBySeamFromRMinusC(self):
        for kind, d in (("chamfer", 2.05), ("chamfer", 3.0), ("fillet", 2.5), ("fillet", 5.0)):
            with self.subTest(kind=kind, size=d):
                self.assertEqual(len(self.dress(kind, d, seam=True).Faces), 10)

    def testSplitBySeamNamesBothArcs(self):
        # The ring's face is generated by both arcs, the single arc's by it alone
        for seam, sources in ((False, 1), (True, 2)):
            body, arcs = self.body(seam)
            body.Tag = 1  # a tagged shape gets an element map
            for kind in ("chamfer", "fillet"):
                with self.subTest(seam=seam, kind=kind):
                    result = body.makeChamfer(4.0, arcs) if kind == "chamfer" else body.makeFillet(4.0, arcs)
                    rings = [
                        name
                        for name, index in result.ElementMap.items()
                        if index.startswith("Face")
                        and result.getElement(index).Surface.TypeId
                        in ("Part::GeomCone", "Part::GeomToroid", "Part::GeomSurfaceOfRevolution")
                    ]
                    self.assertEqual(len(rings), 1)
                    self.assertIn("GEN", rings[0])
                    self.assertEqual(rings[0].count("SRC"), sources)

class ArcEndTwoWallsTest(unittest.TestCase):
    """ops#888 A2b, oracle 888b's DU4-DU5 (notes/onshape-facts.md): DU2's plate and boss of radius
    R = 10, z 3..9, the boss cut by the walls x = c and y = c, which meet at (c, c) inside the
    circle. Its top arc runs the long way round from one wall to the other. Where the section
    reaches inside both walls' distance from the axis (R - d < c), Onshape's surface runs on across
    both: the result is the body less the section revolved a whole turn, 11 faces, the top a full
    disc of radius R - d. OCCT builds a valid shape there that is not that (13 faces, 8 to 30 mm3
    off). At d = R - c the inner circle touches both walls: Onshape leaves the corner zone x > 0,
    y > 0 at full height (chamfer 3845.33352 against the ring's 3839.50260), which the
    construction doesn't build: refused, never OCCT's 3847.19886."""

    R = 10.0

    def body(self, c, seam=False):
        plate = Part.makeBox(30, 30, 3, V(-15, -15, 0))
        keep = Part.makeBox(40, 40, 20, V(c - 40, c - 40, 0))
        cylinder = Part.makeCylinder(self.R, 6, V(0, 0, 3))
        if seam:
            # turned half a turn: its seam splits the top arc in two
            cylinder.rotate(V(0, 0, 0), V(0, 0, 1), 180)
        body = plate.fuse(cylinder.common(keep)).removeSplitter()
        arcs = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - self.R) < 1e-9
            and all(abs(v.Point.z - 9) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(arcs), 2 if seam else 1)
        return body, arcs

    def ring(self, kind, d):
        R, H = self.R, 9.0
        if kind == "chamfer":
            section = Part.Face(Part.makePolygon([V(R, 0, H), V(R - d, 0, H), V(R, 0, H - d), V(R, 0, H)]))
        else:
            square = Part.makePolygon(
                [V(R, 0, H), V(R - d, 0, H), V(R - d, 0, H - d), V(R, 0, H - d), V(R, 0, H)]
            )
            ball = Part.Face(Part.Wire(Part.makeCircle(d, V(R - d, 0, H - d), V(0, 1, 0))))
            section = Part.Face(square).cut(ball)
        return section.revolve(V(0, 0, 0), V(0, 0, 1), 360)

    def dress(self, kind, c, d, seam=False):
        body, arcs = self.body(c, seam)
        return body, (body.makeChamfer(d, arcs) if kind == "chamfer" else body.makeFillet(d, arcs))

    def testTheRingCutByBothWalls(self):
        # Onshape: the full ring within 6e-5 mm3, 11 faces, in every case
        for kind, c, d in (
            ("chamfer", 7.0, 4.0),
            ("chamfer", 6.5, 4.0),
            ("chamfer", 6.0, 5.0),
            ("chamfer", 6.0, 4.05),
            ("chamfer", 6.02, 4.0),
            ("fillet", 7.0, 4.0),
            ("fillet", 6.5, 4.0),
            ("fillet", 6.0, 4.05),
            ("fillet", 6.0, 5.0),
        ):
            with self.subTest(kind=kind, c=c, size=d):
                body, result = self.dress(kind, c, d)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                expected = body.cut(self.ring(kind, d))
                self.assertLess(result.cut(expected).Volume, 1e-6)
                self.assertLess(expected.cut(result).Volume, 1e-6)
                # OCCT integrates a trimmed torus's volume to about 2e-7 of it (the shapes agree)
                delta = 6e-5 if kind == "chamfer" else 1e-3
                self.assertAlmostEqual(result.Volume, expected.Volume, delta=delta)
                self.assertEqual(len(result.Faces), 11)

    def testTheRingCutByBothWallsSplitBySeam(self):
        # The top arc in two at the cylinder's seam: the same ring, one tool for both (ops#888)
        for kind, c, d in (("chamfer", 7.0, 4.0), ("chamfer", 6.0, 5.0), ("fillet", 6.5, 4.0)):
            with self.subTest(kind=kind, c=c, size=d):
                body, result = self.dress(kind, c, d, seam=True)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                expected = body.cut(self.ring(kind, d))
                self.assertLess(result.cut(expected).Volume, 1e-6)
                self.assertLess(expected.cut(result).Volume, 1e-6)
                self.assertEqual(len(result.Faces), 11)

    def testRingVolumeAsOnshape(self):
        # The boundary case's ring, as the oracle measured it: the model is the oracle's
        body, _ = self.body(6.0)
        self.assertAlmostEqual(body.cut(self.ring("chamfer", 4.0)).Volume, 3839.50260, delta=1e-4)
        self.assertAlmostEqual(body.cut(self.ring("fillet", 4.0)).Volume, 3966.13459, delta=1e-3)

    def testTangentToBothWallsIsRefused(self):
        # d = R - c: Onshape 3845.33352 (chamfer), 3967.04183 (round), OCCT's 3847.19886 and
        # 3967.37889 are wrong: the dress-up fails
        for kind in ("chamfer", "fillet"):
            with self.subTest(kind=kind):
                with self.assertRaises(Exception):
                    self.dress(kind, 6.0, 4.0)

    def testWallsBeyondTheSectionStayOccts(self):
        # c 5, d 2: the section stays outside both walls' distance; OCCT's result, the ring's shape
        body, result = self.dress("chamfer", 5.0, 2.0)
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(result.Volume, body.cut(self.ring("chamfer", 2.0)).Volume, delta=1e-6)


class KeyholePocketChamferTest(unittest.TestCase):
    """ops#888 A3, designed (the oracle's DU3, notes/onshape-facts.md): a block x -10..20, y -10..10,
    z 0..10 with a keyhole pocket, the circle r 6 about the origin and the slot x 0..14, |y| < 2,
    sunk to the depth h. The floor's arc and its line y = +2 meet at (sqrt(32), 2), under the convex
    wall edge where the slot leaves the circle: concave edges at a corner convex in the material.
    A chamfer of 1.0 on both fills them. Below h = 1 the walls are lower than the chamfer: OCCT
    fails, and Onshape clips both fills and their sharp miter by the block top, which grows over
    them; the walls the fills run up are gone. Each fill runs past the corner to the other's
    setback (the plane from x sqrt(5^2 - 1^2)), and the cone past its other end to the unpicked
    wall y = -2 (from x sqrt(5^2 - 2^2))."""

    def body(self, depth):
        V = FreeCAD.Vector
        block = Part.makeBox(30, 20, 10, V(-10, -10, 0))
        floor = 10 - depth
        pocket = (
            Part.makeCylinder(6, depth + 1, V(0, 0, floor))
            .fuse(Part.makeBox(14, 4, depth + 1, V(0, -2, floor)))
            .removeSplitter()
        )
        body = block.cut(pocket).removeSplitter()
        on_floor = [e for e in body.Edges if all(abs(v.Point.z - floor) < 1e-9 for v in e.Vertexes)]
        arc = [e for e in on_floor if e.Curve.TypeId == "Part::GeomCircle"]
        line = [
            e
            for e in on_floor
            if e.Curve.TypeId == "Part::GeomLine" and all(abs(v.Point.y - 2) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual((len(arc), len(line)), (1, 1))
        return body, arc + line

    def faces(self, shape, type_id, test=lambda f: True):
        return [f for f in shape.Faces if f.Surface.TypeId == type_id and test(f)]

    def testWallsLowerThanTheChamfer(self):
        body, edges = self.body(0.9662)
        self.assertAlmostEqual(body.Volume, 5859.37007, delta=1e-4)
        result = body.makeChamfer(1.0, edges)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        # Onshape: 5879.57350 mm3, 2227.81949 mm2, 11 faces
        self.assertAlmostEqual(result.Volume, 5879.57350, delta=2e-4)
        self.assertAlmostEqual(result.Area, 2227.81949, delta=2e-4)
        self.assertEqual(len(result.Faces), 11)
        # Nothing above the block top, which grows over the fills
        self.assertLess(result.optimalBoundingBox().ZMax, 10 + 1e-6)
        top = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.z - 10) < 1e-9)
        self.assertEqual(len(top), 1)
        self.assertAlmostEqual(top[0].Area, 455.8663, delta=2e-4)
        # The cone r 5 at the floor to 5.9662 at the top; the walls it runs up are gone
        cones = self.faces(result, "Part::GeomCone")
        self.assertEqual(len(cones), 1)
        self.assertAlmostEqual(cones[0].Area, 42.22315, delta=2e-4)
        self.assertEqual(self.faces(result, "Part::GeomCylinder"), [])
        # The chamfer plane, from the other's setback x = sqrt(24)
        sloped = self.faces(result, "Part::GeomPlane", lambda f: abs(abs(f.normalAt(0, 0).z) - 0.5**0.5) < 1e-6)
        self.assertEqual(len(sloped), 1)
        self.assertAlmostEqual(sloped[0].Area, 11.92269, delta=2e-4)
        self.assertAlmostEqual(sloped[0].BoundBox.XMin, math.sqrt(24), delta=1e-6)
        # The unpicked wall y = -2 starts where the cone reaches it, x = sqrt(21)
        wall = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.y + 2) < 1e-9)
        self.assertEqual(len(wall), 1)
        self.assertAlmostEqual(wall[0].Area, 8.59517, delta=2e-4)
        self.assertAlmostEqual(wall[0].BoundBox.XMin, math.sqrt(21), delta=1e-6)
        floor = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.z - (10 - 0.9662)) < 1e-9)
        self.assertEqual(len(floor), 1)
        self.assertAlmostEqual(floor[0].Area, 105.84682, delta=2e-4)

    def testSteppedTopIsRefused(self):
        # A round pocket r 6, 0.5 deep, in a block whose top steps up by 2 over x < 0, its floor
        # circle chamfered 1.0: only the low wall is lower than the chamfer. The block top's plane
        # would clip the cone all the way round, under the tall wall too (review r1 of A3: 2.29 too
        # little, silently). No Onshape fact: refused, as before A3
        V = FreeCAD.Vector
        block = Part.makeBox(20, 20, 10, V(-10, -10, 0)).fuse(Part.makeBox(10, 20, 2, V(-10, -10, 10)))
        body = block.cut(Part.makeCylinder(6, 3, V(0, 0, 9.5))).removeSplitter()
        floor = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle" and all(abs(v.Point.z - 9.5) < 1e-9 for v in e.Vertexes)
        ]
        self.assertTrue(floor)
        with self.assertRaises(Exception):
            body.makeChamfer(1.0, floor)

    def testSteppedTopOverGroovedFloorIsRefused(self):
        # The same pocket with a groove 1 wide, 0.3 deep, across its floor, the slab over x < -2:
        # the floor circle in three arcs, the wall one face. The left arc's tool runs under the
        # low top only, yet part of it is under the slab (its fix's review: 1.78 too little)
        V = FreeCAD.Vector
        block = Part.makeBox(20, 20, 10, V(-10, -10, 0)).fuse(Part.makeBox(8, 20, 2, V(-10, -10, 10)))
        body = (
            block.cut(Part.makeCylinder(6, 3, V(0, 0, 9.5)))
            .cut(Part.makeBox(1, 12, 0.3, V(-0.5, -6, 9.2)))
            .removeSplitter()
        )
        floor = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - 6) < 1e-9
            and all(abs(v.Point.z - 9.5) < 1e-9 for v in e.Vertexes)
        ]
        self.assertTrue(floor)
        with self.assertRaises(Exception):
            body.makeChamfer(1.0, floor)

    def testRampTopOverRampFloorIsRefused(self):
        # A round pocket r 6 whose floor is z 9.5 over x < 0 and falls 0.5 per mm over x > 0 (one
        # floor arc of 180 deg, one wall face), in a block whose top is z 10 over x > -4 and rises
        # 0.2 per mm towards -x: the wall meets the ramps in ellipses. The z 10 top circles are
        # long enough in all, yet over the arc only near its ends, and the half-space would clip
        # the tool under the ramp too (review r1g of A3: 0.82 too little, silently). Refused
        V = FreeCAD.Vector

        def above(point, normal):
            box = Part.makeBox(200, 200, 100, V(-100, -100, 0))
            box.Placement = FreeCAD.Placement(point, FreeCAD.Rotation(V(0, 0, 1), normal))
            return box

        up = Part.makeBox(6, 20, 8, V(-10, -10, 10)).cut(above(V(-4, 0, 10), V(0.2, 0, 1).normalize()))
        block = Part.makeBox(20, 20, 10, V(-10, -10, 0)).fuse(up).removeSplitter()
        cylinder = Part.makeCylinder(6, 30, V(0, 0, 0))
        left = cylinder.common(Part.makeBox(20, 40, 30, V(-20, -20, 9.5)))
        right = cylinder.common(Part.makeBox(20, 40, 30, V(0, -20, 0))).common(
            above(V(0, 0, 9.5), V(0.5, 0, 1).normalize())
        )
        body = block.cut(left.fuse(right).removeSplitter()).removeSplitter()
        floor = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - 6) < 1e-7
            and all(abs(v.Point.z - 9.5) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(floor), 1)
        with self.assertRaises(Exception):
            body.makeChamfer(1.0, floor)

    def testTallWallsStayOccts(self):
        # Walls 3 high: OCCT builds it, as Onshape's (5583.57887, 13 faces)
        body, edges = self.body(3.0)
        result = body.makeChamfer(1.0, edges)
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(result.Volume, 5583.57887, delta=2e-4)
        self.assertAlmostEqual(result.Area, 2337.43788, delta=2e-4)
        self.assertEqual(len(result.Faces), 13)


class KeyholeBossCornerTest(unittest.TestCase):
    """ops#888 A3b, designed (the oracle's DU6, notes/onshape-facts.md): a plate x -10..20,
    y -10..10, z 0..3, with a keyhole boss on it, the circle r 6 about the origin and the slot
    x 0..14, |y| < 2, of height h. The boss's foot arc and its foot line y = +2 meet at
    (sqrt(32), 2), the outline's concave corner: concave edges at a vertex reflex in the material.
    A chamfer or fillet of 1.0 on both. Below h = 1 the walls are lower than the dress-up: OCCT
    fails, and Onshape's fills, clipped by the boss top, which grows over them, meet along their
    intersection, from (sqrt(40), 3, 3) at the foot to (5.6807, 2.0338, 3 + h) at the top. The
    cone runs on along the unpicked wall y = -2 and ends on it (from x sqrt(45) at the foot), and
    the line's fill ends flush with the slot's end wall x 14."""

    def body(self, height, step=None):
        V = FreeCAD.Vector
        plate = Part.makeBox(30, 20, 3, V(-10, -10, 0))
        boss = Part.makeCylinder(6, height, V(0, 0, 3)).fuse(Part.makeBox(14, 4, height, V(0, -2, 3)))
        if step is not None:
            # The slot taller from x = step on
            boss = boss.fuse(Part.makeBox(14 - step, 4, height + 1, V(step, -2, 3)))
        body = plate.fuse(boss.removeSplitter()).removeSplitter()
        foot = [e for e in body.Edges if all(abs(v.Point.z - 3) < 1e-9 for v in e.Vertexes)]
        arc = [e for e in foot if e.Curve.TypeId == "Part::GeomCircle"]
        line = [
            e
            for e in foot
            if e.Curve.TypeId == "Part::GeomLine" and all(abs(v.Point.y - 2) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual((len(arc), len(line)), (1, 1))
        return body, arc + line

    def faces(self, shape, type_id, test=lambda f: True):
        return [f for f in shape.Faces if f.Surface.TypeId == type_id and test(f)]

    def check(self, result, volume, area, top):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume, volume, delta=2e-4)
        self.assertAlmostEqual(result.Area, area, delta=2e-4)
        self.assertEqual(len(result.Faces), 11)
        # Nothing above the boss top, which grows over the fills; the walls they run up are gone
        self.assertLess(result.optimalBoundingBox().ZMax, 3.9662 + 1e-6)
        tops = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.z - 3.9662) < 1e-9)
        self.assertEqual(len(tops), 1)
        self.assertAlmostEqual(tops[0].Area, top, delta=2e-4)
        self.assertEqual(self.faces(result, "Part::GeomCylinder", lambda f: abs(f.Surface.Radius - 6) < 1e-9), [])
        # The plate top shrinks under both fills, as Onshape's
        plate = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.z - 3) < 1e-9)
        self.assertEqual(len(plate), 1)

    def testChamferOnWallsLowerThanIt(self):
        body, edges = self.body(0.9662)
        self.assertAlmostEqual(body.Volume, 1940.62993, delta=1e-4)
        result = body.makeChamfer(1.0, edges)
        # Onshape: 1962.34713 mm3, 1529.63646 mm2, 11 faces; the top 146.97048
        self.check(result, 1962.34713, 1529.63646, 146.97048)
        cones = self.faces(result, "Part::GeomCone")
        self.assertEqual(len(cones), 1)
        self.assertAlmostEqual(cones[0].Area, 49.64000, delta=2e-4)
        sloped = self.faces(result, "Part::GeomPlane", lambda f: abs(abs(f.normalAt(0, 0).z) - 0.5**0.5) < 1e-6)
        self.assertEqual(len(sloped), 1)
        self.assertAlmostEqual(sloped[0].Area, 10.91985, delta=2e-4)
        # The fills meet along their intersection: the plane from x sqrt(40) at the foot
        self.assertAlmostEqual(sloped[0].BoundBox.XMin, 5.6807, delta=1e-4)
        self.assertAlmostEqual(
            min(v.Point.x for v in sloped[0].Vertexes if abs(v.Point.z - 3) < 1e-9), math.sqrt(40), delta=1e-6
        )
        self.assertAlmostEqual(self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.z - 3) < 1e-9)[0].Area, 410.20723, delta=2e-4)
        # The unpicked wall y = -2 from where the cone ends on it, x sqrt(45) at the foot
        wall = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.y + 2) < 1e-9)
        self.assertEqual(len(wall), 1)
        self.assertAlmostEqual(wall[0].Area, 7.53466, delta=2e-4)
        self.assertAlmostEqual(
            min(v.Point.x for v in wall[0].Vertexes if abs(v.Point.z - 3) < 1e-9), math.sqrt(45), delta=1e-6
        )
        # The slot's end wall over the chamfer's section, y -2..3
        end = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.x - 14) < 1e-9)
        self.assertEqual(len(end), 1)
        self.assertAlmostEqual(end[0].Area, 4.36423, delta=2e-4)

    def testFilletOnWallsLowerThanIt(self):
        body, edges = self.body(0.9662)
        result = body.makeFillet(1.0, edges)
        # Onshape: 1949.85345 mm3, 1534.79436 mm2, 11 faces; the top 145.57348
        self.check(result, 1949.85345, 1534.79436, 145.57348)
        tori = self.faces(result, "Part::GeomToroid")
        self.assertEqual(len(tori), 1)
        self.assertAlmostEqual(tori[0].Area, 54.66558, delta=2e-4)
        rounds = self.faces(result, "Part::GeomCylinder")
        self.assertEqual(len(rounds), 1)
        self.assertAlmostEqual(rounds[0].Area, 12.43418, delta=2e-4)
        wall = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.y + 2) < 1e-9)
        self.assertEqual(len(wall), 1)
        self.assertAlmostEqual(wall[0].Area, 7.83449, delta=2e-4)
        end = self.faces(result, "Part::GeomPlane", lambda f: abs(f.CenterOfMass.x - 14) < 1e-9)
        self.assertEqual(len(end), 1)
        self.assertAlmostEqual(end[0].Area, 4.07940, delta=2e-4)

    def testThirdFillApartAsksNoBooleanWithTheBase(self):
        """ops#1303 (notes/fillet-speed-033-138-1303.md, E): the keyhole's two fills meet at its
        corner; a third fill, on the foot of a rib x 40..44 across the plate (extended to x 60), is
        apart from both. Its common part with each of them is empty, so its part outside the base is
        measured without a Boolean with the base (counter fillet.overlapCommonSkipped, once per
        partner). Expected by geometry: the keyhole's result (Onshape's, above) plus the plate's
        extension 40 x 20 x 3, the rib 4 x 20 x 3, and the rib's fill r 1 along 20, which ends flush
        with the plate's sides: volume + (1 - pi/4) 20, area - 20 - 20 + 10 pi + 2 (1 - pi/4)"""
        V = FreeCAD.Vector
        body, _ = self.body(0.9662)
        body = body.fuse(Part.makeBox(40, 20, 3, V(20, -10, 0))).removeSplitter()
        body = body.fuse(Part.makeBox(4, 20, 3, V(40, -10, 3))).removeSplitter()
        foot = [
            e
            for e in body.Edges
            if all(abs(v.Point.z - 3) < 1e-9 and v.Point.x < 15 for v in e.Vertexes)
        ]
        edges = [e for e in foot if e.Curve.TypeId == "Part::GeomCircle"] + [
            e
            for e in foot
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Point.y - 2) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(edges), 2)
        rib = [
            e
            for e in body.Edges
            if all(abs(v.Point.z - 3) < 1e-9 and abs(v.Point.x - 40) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(rib), 1)
        Part.stepTimes(True)
        result = body.makeFillet(1.0, edges + rib)
        counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        fill = 20 * (1 - math.pi / 4)
        self.assertAlmostEqual(result.Volume, 1949.85345 + 2400 + 240 + fill, delta=2e-4)
        area = 1534.79436 + 1840 + 144 - 40 + 10 * math.pi + 2 * (1 - math.pi / 4)
        self.assertAlmostEqual(result.Area, area, delta=2e-4)
        # The keyhole's 11 faces less its plate top and end, the plate's top (in two), end and
        # sides, the rib's top and two walls, its round
        self.assertEqual(len(result.Faces), 16)
        rounds = self.faces(
            result,
            "Part::GeomCylinder",
            lambda f: abs(f.Surface.Radius - 1) < 1e-9 and abs(f.Surface.Center.x - 39) < 1e-9,
        )
        self.assertEqual(len(rounds), 1)
        self.assertAlmostEqual(rounds[0].Area, 10 * math.pi, delta=2e-4)
        self.assertEqual(counts.get("fillet.overlapCommonSkipped", 0), 2)

    def testTallWallsStayOccts(self):
        # Walls 3 high: OCCT builds it, as Onshape's (2258.38970, 13 faces)
        body, edges = self.body(3.0)
        result = body.makeChamfer(1.0, edges)
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(result.Volume, 2258.38970, delta=2e-4)
        self.assertAlmostEqual(result.Area, 1639.25693, delta=2e-4)
        self.assertEqual(len(result.Faces), 13)

    def testSteppedSlotIsRefused(self):
        # The slot 1 taller from x 10 on: the line's wall steps, and the low top's plane would clip
        # its fill under the taller wall too. No Onshape fact: refused
        body, edges = self.body(0.9662, step=10)
        with self.assertRaises(Exception):
            body.makeChamfer(1.0, edges)

    def testEndLinePickedTooIsRefused(self):
        # The slot's end line x 14 picked too (skeptic A3b-R2-1): the end corner's miter belongs to
        # the end line's tool, clipped only over its own wall, and half of it would stand above the
        # boss top (zmax 4.0 at h 0.5). No Onshape fact: refused
        body, edges = self.body(0.5)
        end = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Point.z - 3) < 1e-9 and abs(v.Point.x - 14) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(end), 1)
        for dress in (body.makeChamfer, body.makeFillet):
            with self.assertRaises(Exception):
                dress(1.0, edges + end)


def d_pocket_fill_volume(R, d, c, kind, top=float("inf"), n=32):
    """The material two floor fills add to a D pocket {rho <= R, y >= d} where they meet along
    their intersection (DU6, ops#1114): the volume under the larger of their heights over the
    floor, cut at the height top. The chord's fill, plus the arc's, less the smaller height where
    both reach (both corners, split along t = s, the area element (R - s) / sqrt((R - s)^2 -
    (d + t)^2) at the offsets t from the chord and s from the arc). A fill's point at distance u
    from its wall, by the parameter p: a fillet u = c (1 - cos p), h = c (1 - sin p); a chamfer
    u = p, h = c - p"""
    if kind == "fillet":
        span = math.pi / 2
        u = lambda p: c * (1 - math.cos(p))
        du = lambda p: c * math.sin(p)
        h = lambda p: min(top, c * (1 - math.sin(p)))
    else:
        span = c
        u = lambda p: p
        du = lambda p: 1.0
        h = lambda p: min(top, c - p)
    # The height's kink where it reaches the cut: each outer integral in two pieces
    kink = 0.0
    if top < c:
        kink = math.asin(1 - top / c) if kind == "fillet" else c - top

    def pieces(f):
        return sum(gauss_legendre(f, a, b, n) for a, b in ((0, kink), (kink, span)) if b > a)

    chord = pieces(lambda p: h(p) * 2 * math.sqrt(R * R - (d + u(p)) ** 2) * du(p))
    arc = pieces(lambda p: h(p) * (R - u(p)) * (math.pi - 2 * math.asin(d / (R - u(p)))) * du(p))

    def jacobian(t, s):
        return (R - s) / math.sqrt((R - s) ** 2 - (d + t) ** 2)

    def outer(a):
        big = u(a)
        inner = gauss_legendre(lambda b: (jacobian(big, u(b)) + jacobian(u(b), big)) * du(b), 0, a, n)
        return h(a) * du(a) * inner

    return chord + arc - 2 * pieces(outer)


def tall_d_pocket(d, posts=(), side=None, turned=True):
    """ops#1114 model T, designed: a slab 120 x 100 x 3 under a block 10 high with a D pocket, the
    disc R 40 about the z axis cut by the chord y = d (the pocket is y >= d), its cylinder's seam
    turned to (0, -40), outside the pocket (unturned, at (40, 0), it lies on the arc). The floor's
    arc and chord meet at two inside corners at the floor angle acos(d / 40). Optional: elliptical
    posts (semi-axes 6 and 3, centres `posts`) standing on the floor; the block's side face `side`
    behind the corner at x > 0 along the chord. Returns the body and the floor's edges"""
    slab = Part.makeBox(120, 100, 3, V(-60, -50, 0))
    block = Part.makeBox(120, 100, 10, V(-60, -50, 3))
    disc = Part.makeCylinder(40, 10, V(0, 0, 3))
    if turned:
        disc.rotate(V(0, 0, 0), V(0, 0, 1), -90)
    walls = block.cut(disc.common(Part.makeBox(200, 100, 10, V(-100, d, 3))))
    if side is not None:
        corner = math.sqrt(40 * 40 - d * d)
        walls = walls.cut(Part.makeBox(100, 200, 10, V(corner + side, -100, 3)))
    body = slab.fuse(walls)
    for cx, cy in posts:
        foot = Part.Face(Part.Wire(Part.Ellipse(V(cx, cy, 3), 6.0, 3.0).toShape()))
        body = body.fuse(foot.extrude(V(0, 0, 10)))
    body = body.removeSplitter()
    floor = [
        e
        for e in body.Edges
        if abs(e.BoundBox.ZMin - 3) < 1e-9
        and abs(e.BoundBox.ZMax - 3) < 1e-9
        and e.BoundBox.XLength < 119
        and e.BoundBox.YLength < 99
    ]
    return body, floor


class DPocketCornerTest(unittest.TestCase):
    """ops#888 A3b, designed (skeptic A3b-R2-2): a block 24 x 24 x 5 with a D-shaped pocket of depth
    h, the disk r 6 about the z axis cut by the chord y = w, its seam turned away from the arc's
    ends. The floor's arc and chord meet at two concave corners reflex in the material, the same
    pair of fills at both. A chamfer or fillet c on both, with walls lower than c: the fills,
    clipped by the block top, meet along their intersection at each corner, and the pair's overlap
    outside the base is counted once. The reference: the base united with the arc's fill (its
    section revolved a whole turn) and the chord's (extruded past both corners), clipped by the top
    z 5."""

    def body(self, w, h):
        V = FreeCAD.Vector
        disk = Part.makeCylinder(6, h, V(0, 0, 5 - h))
        disk.rotate(V(0, 0, 0), V(0, 0, 1), 90)
        air = disk.common(Part.makeBox(40, 20 + w, 10, V(-20, -20, 0)))
        body = Part.makeBox(24, 24, 5, V(-12, -12, 0)).cut(air).removeSplitter()
        floor = [e for e in body.Edges if all(abs(v.Point.z - (5 - h)) < 1e-9 for v in e.Vertexes)]
        self.assertEqual(len(floor), 2)
        return body, floor

    def check(self, result, body, added):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume - body.Volume, added, delta=5e-5)
        self.assertLess(result.optimalBoundingBox().ZMax, 5 + 1e-6)
        self.assertEqual(len(result.Faces), 9)

    def testChamfer(self):
        body, floor = self.body(2, 0.5)
        # The reference adds 11.865546; the two fills overlap by 0.609584 outside the base
        self.check(body.makeChamfer(1.0, floor), body, 11.865546)

    def testFillet(self):
        body, floor = self.body(4, 0.5)
        self.check(body.makeFillet(1.0, floor), body, 6.749786)

    def testReferencesInClosedForm(self):
        # The pocket here is y <= w: the closed form's y >= d mirrored, d = -w (ops#1114)
        self.assertAlmostEqual(d_pocket_fill_volume(6, -2, 1, "chamfer", 0.5), 11.865546, delta=1e-6)
        self.assertAlmostEqual(d_pocket_fill_volume(6, -4, 1, "fillet", 0.5), 6.749786, delta=1e-6)

    def testLowWallsAtRightAndAcuteFloorAngles(self):
        # ops#1114 A: at a floor angle of 90 degrees (w 0) and under it (w -2, 70.53 degrees) both
        # fills' sections lie in the other wall's material at the vertex already; their run on was
        # nil, and the pair check refused it. OCCT fails (walls lower than c)
        for w in (0, -2):
            body, floor = self.body(w, 0.5)
            for kind in ("chamfer", "fillet"):
                with self.subTest(w=w, kind=kind):
                    dress = body.makeChamfer if kind == "chamfer" else body.makeFillet
                    self.check(dress(1.0, floor), body, d_pocket_fill_volume(6, -w, 1, kind, 0.5))

    def checkTall(self, result, body, d):
        """Model T's result: one cylinder and one torus more, nothing removed, the fill by the closed
        form. A solid trimmed by the torus' and the cylinder's intersection measures to about 1e-3
        here, about 5e-6 relative (OCCT's volume of an untrimmed fill is exact to 1e-11; the error
        is the approximated intersection curve's), so (the Boolean reference of the two whole fills measures 3.9e-3 over the closed form at
        d -3, with no symmetric difference from the result): the closed form to 2e-3, and the
        reference by the symmetric difference (ops#1114)"""
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        kinds = [f.Surface.TypeId for f in result.Faces]
        for kind in [f.Surface.TypeId for f in body.Faces]:
            kinds.remove(kind)
        self.assertEqual(sorted(kinds), ["Part::GeomCylinder", "Part::GeomToroid"])
        self.assertLess(body.cut(result).Volume, 1e-9)
        fill = result.cut(body)
        self.assertAlmostEqual(fill.Volume, d_pocket_fill_volume(40, d, 2, "fillet"), delta=2e-3)
        pocket = Part.makeCylinder(40, 10, V(0, 0, 3)).common(Part.makeBox(200, 100, 10, V(-100, d, 3)))
        chord = Part.makeBox(160, 2, 2, V(-80, d, 3)).cut(
            Part.makeCylinder(2, 160, V(-80, d + 2, 5), V(1, 0, 0))
        )
        ring = Part.makeCylinder(40, 2, V(0, 0, 3)).cut(Part.makeCylinder(38, 2, V(0, 0, 3)))
        reference = chord.fuse(ring.cut(Part.makeTorus(38, 2, V(0, 0, 5)))).common(pocket)
        self.assertLess(fill.cut(reference).Volume + reference.cut(fill).Volume, 1e-5)

    def testTallWallsInsideCornerOnAConcaveArc(self):
        # ops#1114 A (NS88 Labyrinth #18's corner): tall_d_pocket() at floor angles 94.30 (d -3,
        # the control: both run ons real), 87.13 (d 2, the studios' form), 90 (d 0) and 91.43
        # degrees (d -1: the chord's run on nil, the arc's real; OCCT's maker fails). Refused
        # before, except at d -3: "a fill at a concave corner reflex in the material does not run on"
        for d in (-3.0, 2.0, 0.0, -1.0):
            with self.subTest(d=d):
                body, floor = tall_d_pocket(d)
                self.assertEqual(len(floor), 2)
                self.checkTall(body.makeFillet(2.0, floor), body, d)

    def testTallWallsArcInTwoEdgesAtTheSeam(self):
        # The cylinder's seam on the arc (unturned): three floor edges, the same fill
        body, floor = tall_d_pocket(-3.0, turned=False)
        self.assertEqual(len(floor), 3)
        result = body.makeFillet(2.0, floor)
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(
            result.cut(body).Volume, d_pocket_fill_volume(40, -3, 2, "fillet"), delta=2e-3
        )

    def testWallBehindTheCornerThinnerThanTheRunOnStaysRefused(self):
        # The block's side face 0.3 behind the corner along the chord: the chord's run on (0.5)
        # reaches past it
        body, floor = tall_d_pocket(2.0, side=0.3)
        with self.assertRaises(Exception):
            body.makeFillet(2.0, floor)


class NotchedDPocketCornerTest(unittest.TestCase):
    """ops#883 C, designed (the form of NS44 Vial Well Atrium #136): DPocketCornerTest's block with
    a tall-walled D pocket, depth 3, and a notch cut into the chord's wall from the top, 2 wide
    about x = 0, its bottom round, r 1 about an axis across the wall, its lowest point sill above
    the floor, nearer than the dress-up c = 1. The floor's arc and chord meet at two corners
    reflex in the material. OCCT's result is valid and refused there; Onshape's (measured on
    #136, 48 faces, area to 1e-10): the fills meet along their intersection, and the chord's is
    kept over its wall, the notch run on through it. The reference: the base united with the
    arc's fill (its section revolved a whole turn) and the chord's (extruded past both corners),
    less the notch run on"""

    W, H, C = 2.0, 3.0, 1.0

    def section(self, kind):
        """The fill's section in the XZ plane, x the distance from the wall, z the height"""
        V, c = FreeCAD.Vector, self.C
        if kind == "chamfer":
            return Part.Face(Part.makePolygon([V(0, 0, 0), V(c, 0, 0), V(0, 0, c), V(0, 0, 0)]))
        square = Part.Face(Part.makePolygon([V(0, 0, 0), V(c, 0, 0), V(c, 0, c), V(0, 0, c), V(0, 0, 0)]))
        return square.cut(Part.Face(Part.Wire(Part.makeCircle(c, V(c, 0, c), V(0, 1, 0)))))

    def pocket(self):
        V = FreeCAD.Vector
        disk = Part.makeCylinder(6, self.H, V(0, 0, 5 - self.H))
        disk.rotate(V(0, 0, 0), V(0, 0, 1), 90)
        air = disk.common(Part.makeBox(40, 20 + self.W, 10, V(-20, -20, 0)))
        return Part.makeBox(24, 24, 5, V(-12, -12, 0)).cut(air).removeSplitter()

    def notch(self, sill):
        V = FreeCAD.Vector
        z = 5 - self.H + sill + 1
        return Part.makeCylinder(1, 4, V(0, self.W - 1, z), V(0, 1, 0)).fuse(
            Part.makeBox(2, 4, 10, V(-1, self.W - 1, z))
        ).removeSplitter()

    def body(self, sill):
        body = self.pocket().cut(self.notch(sill)).removeSplitter()
        floor = [e for e in body.Edges if all(abs(v.Point.z - (5 - self.H)) < 1e-9 for v in e.Vertexes)]
        self.assertEqual(len(floor), 2)
        return body, floor

    def reference(self, kind, sill):
        V, floor = FreeCAD.Vector, 5 - self.H
        arc = self.section(kind).mirror(V(0, 0, 0), V(1, 0, 0))
        arc.translate(V(6, 0, floor))
        arc = arc.revolve(V(0, 0, 0), V(0, 0, 1), 360).Solids[0]
        chord = self.section(kind)
        chord.rotate(V(0, 0, 0), V(0, 0, 1), -90)
        chord.translate(V(-12, self.W, floor))
        chord = chord.extrude(V(24, 0, 0))
        block = Part.makeBox(24, 24, 5, V(-12, -12, 0))
        return self.pocket().fuse([arc, chord]).common(block).cut(self.notch(sill))

    def check(self, kind, sill, delta):
        body, floor = self.body(sill)
        result = getattr(body, "makeFillet" if kind == "fillet" else "makeChamfer")(self.C, floor)
        reference = self.reference(kind, sill)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume, reference.Volume, delta=delta)
        self.assertLess(result.cut(reference).Volume + reference.cut(result).Volume, delta)
        self.assertLess(result.common(self.notch(sill)).Volume, 1e-9)

    def testFillet(self):
        # The revolved round's volume is good to about 5e-6 (DPocketCornerTest's tall form)
        self.check("fillet", 0.5, 1e-5)

    def testChamfer(self):
        self.check("chamfer", 0.5, 1e-6)

    def testFilletNotchNearerTheFloor(self):
        self.check("fillet", 0.3, 1e-5)


class FillOverALedgeTest(unittest.TestCase):
    """ops#898 cause A, designed: a keyhole boss (the circle r 7 about the z axis and the slot |y| < 2
    to x = 12, height 3) on a slab z -2..0 whose top is the ledge round the boss's foot; the slab's
    sides drop square from the ledge. A chamfer of 1.5 at the foot (the slot's two lines and the
    circle's arc, which meet at the outline's concave corners, reflex in the material). Where the
    ledge is narrower than the chamfer under a line (its outer edge parallel or tapering) or under
    the arc, OCCT fails, and Onshape keeps the fills of a wide ledge only over the ledge: its sides
    grow, and the ledge is consumed where it is narrower (the census rows' area and volume to 1e-6,
    ops#898). The reference: OCCT's chamfer on a wide ledge, its added material kept over this
    ledge's footprint."""

    R, S, L, H, T, C = 7.0, 2.0, 12.0, 3.0, 2.0, 1.5

    def body(self, arc, line0, line1, end=2.0):
        """The ledge as wide as arc round the circle, and line0 at x = 0 to line1 at the slab's end
        beside the slot's lines"""
        V = FreeCAD.Vector
        R, S, L, H, T = self.R, self.S, self.L, self.H, self.T
        boss = Part.makeCylinder(R, H).fuse(Part.makeBox(L, 2 * S, H, V(0, -S, 0))).removeSplitter()
        e = L + end
        outline = [V(0, -(S + line0), -T), V(e, -(S + line1), -T), V(e, S + line1, -T), V(0, S + line0, -T)]
        slab = Part.makeCylinder(R + arc, T, V(0, 0, -T)).fuse(
            Part.Face(Part.makePolygon(outline + [outline[0]])).extrude(V(0, 0, T))
        ).removeSplitter()
        return slab.fuse(boss).removeSplitter(), slab

    def picks(self, body, arc=True, lines=True):
        picked = []
        for e in body.Edges:
            if any(abs(v.Point.z) > 1e-9 for v in e.Vertexes):
                continue
            if arc and e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Radius - self.R) < 1e-9:
                picked.append(e)
            if (
                lines
                and e.Curve.TypeId == "Part::GeomLine"
                and all(abs(abs(v.Point.y) - self.S) < 1e-9 and v.Point.x > 1 for v in e.Vertexes)
            ):
                picked.append(e)
        return picked

    def footprint(self, slab, height):
        bottom = [f for f in slab.Faces if abs(f.CenterOfMass.z + self.T) < 1e-9]
        self.assertEqual(len(bottom), 1)
        return bottom[0].extrude(FreeCAD.Vector(0, 0, height))

    def reference(self, body, slab, arc=True, lines=True):
        wide, _ = self.body(4, 4, 4)
        added = wide.makeChamfer(self.C, self.picks(wide, arc, lines)).cut(wide)
        return body.fuse(added.common(self.footprint(slab, 10))).removeSplitter()

    def check(self, widths, faces, arc=True, lines=True):
        body, slab = self.body(*widths)
        result = body.makeChamfer(self.C, self.picks(body, arc, lines))
        reference = self.reference(body, slab, arc, lines)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume, reference.Volume, delta=1e-6)
        self.assertAlmostEqual(result.Area, reference.Area, delta=1e-6)
        self.assertEqual(len(result.Faces), faces)
        self.assertEqual(len(reference.Faces), faces)
        # Nothing past the ledge
        self.assertLess(result.cut(self.footprint(slab, 10)).Volume, 1e-9)
        return result

    def testArcAtTheLimitLinesNarrowParallel(self):
        # The ledge consumed beside the lines, the arc's strip landing on its rim
        self.assertAlmostEqual(self.check((1.5, 1.3, 1.3), 15).Volume, 1117.318612, delta=1e-5)

    def testArcAtTheLimitLinesNarrowTapering(self):
        # The census rows' form: the ledge's outer edge beside each line not parallel to it
        self.assertAlmostEqual(self.check((1.5, 1.3, 1.42), 15).Volume, 1119.787129, delta=1e-5)

    def testArcNarrowLinesWide(self):
        self.assertAlmostEqual(self.check((1.2, 3.0, 3.0), 15).Volume, 1135.537223, delta=1e-5)

    def testArcAndLinesNarrow(self):
        self.assertAlmostEqual(self.check((1.2, 1.3, 1.42), 15).Volume, 1090.429422, delta=1e-5)

    def testArcAloneNarrow(self):
        self.assertAlmostEqual(self.check((1.2, 3.0, 3.0), 12, lines=False).Volume, 1118.869893, delta=1e-5)

    def testWideLedgeStaysOccts(self):
        body, _ = self.body(3, 3, 3)
        result = body.makeChamfer(self.C, self.picks(body))
        self.assertAlmostEqual(result.Volume, 1305.093836, delta=1e-5)
        self.assertEqual(len(result.Faces), 15)


class FillOverARingLedgeTest(unittest.TestCase):
    """ops#898 cause A, designed: a cylinder r 7, height 3, on a disk r 7 + w, 2 thick: a ledge of
    width w round its foot, whose rim drops square from it. A chamfer or fillet c = 1.5 at the foot,
    wider than the ledge (w = 1.2): Onshape's fill is the plain one kept over the ledge, the rim's
    cylinder grows over its cut (one face), and the ledge is consumed. Closed form: the fill's
    section revolved over r 7..7 + w"""

    R, C = 7.0, 1.5

    def body(self, width, lean=0.0):
        V = FreeCAD.Vector
        boss = Part.makeCylinder(self.R, 3)
        if lean:
            disk = Part.makeCone(self.R + width + lean, self.R + width, 2, V(0, 0, -2))
        else:
            disk = Part.makeCylinder(self.R + width, 2, V(0, 0, -2))
        body = disk.fuse(boss).removeSplitter()
        foot = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - self.R) < 1e-9
            and all(abs(v.Point.z) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(foot), 1)
        return body, foot

    def added(self, width, height):
        """The fill's section, height(s) high at s from the boss's wall, revolved over 0..width"""
        return gauss_legendre(lambda s: 2 * math.pi * (self.R + s) * height(s), 0, width)

    def check(self, result, body, added):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume - body.Volume, added, delta=1e-6)
        # Nothing past the rim, and the rim one cylinder, grown over the fill's cut
        self.assertLess(result.optimalBoundingBox().XMax, self.R + 1.2 + 1e-6)
        self.assertEqual(len(result.Faces), 5)
        rims = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - (self.R + 1.2)) < 1e-9
        ]
        self.assertEqual(len(rims), 1)

    def testChamfer(self):
        body, foot = self.body(1.2)
        c = self.C
        # 2 pi (R c w - R w^2/2 + c w^2/2 - w^3/3) = 2 pi 8.064
        self.assertAlmostEqual(self.added(1.2, lambda s: c - s), 2 * math.pi * 8.064, delta=1e-9)
        self.check(body.makeChamfer(c, foot), body, 2 * math.pi * 8.064)

    def testFillet(self):
        body, foot = self.body(1.2)
        R, c, w = self.R, self.C, 1.2

        # The round's section is c - sqrt(c^2 - u^2) high at u = c - s: the square less the disk's
        # part, integrated exactly (its slope is infinite at the wall)
        def disk(u):
            return (R + c) * (u * math.sqrt(c * c - u * u) + c * c * math.asin(u / c)) / 2 + (c * c - u * u) ** 1.5 / 3

        added = 2 * math.pi * (c * (R * w + w * w / 2) - (disk(c) - disk(c - w)))
        self.check(body.makeFillet(c, foot), body, added)

    def testAtTheLimitStaysOccts(self):
        body, foot = self.body(1.5)
        c = self.C
        result = body.makeChamfer(c, foot)
        self.assertAlmostEqual(result.Volume - body.Volume, self.added(1.5, lambda s: c - s), delta=1e-6)

    def testRimLeaningOutIsRefused(self):
        # The rim a cone, leaning out under the ledge: where Onshape trims is not measured. Refused
        body, foot = self.body(1.2, lean=0.8)
        for dress in (body.makeChamfer, body.makeFillet):
            # ops#1040: the face beyond (a cone) is refused by type, as not ruled along the normal
            with self.assertRaisesRegex(Exception, "kept over its face: .*face beyond is not (square|ruled)"):
                dress(self.C, foot)


class FillPastANotchTest(unittest.TestCase):
    """ops#898 cause A, designed (the form of FGC-NS44 #113, where an earlier blend cut the wall
    away beside the picked edge): a floor plate x -2..10, y 0..20, z -2..0, with a wall x -2..0,
    z 0..5 on it, and a notch cut down into the wall from its top, 4 wide (y 8..12), its bottom
    round, r 2 about the line y = 10, z = sill + 2. A chamfer of 1 at the wall's foot, the notch's
    sill at 0.6, below the chamfer's top: the fill keeps only what stands in front of the wall,
    the notch's own cylinder growing over its cut. Closed form: the plain fill (10 mm3) less its
    part in front of the notch. A closed window instead (a hole in the wall's face, ops#883 H): the
    hole runs on through the fill"""

    def body(self, sill, window=False, radius=2.0, nurbs=False):
        V = FreeCAD.Vector
        plate = Part.makeBox(12, 20, 2, V(-2, 0, -2))
        wall = Part.makeBox(2, 20, 5, V(-2, 0, 0))
        hole = Part.makeCylinder(radius, 4, V(-3, 10, sill + radius), V(1, 0, 0))
        if not window:
            hole = hole.fuse(Part.makeBox(4, 4, 5, V(-3, 8, sill + 2))).removeSplitter()
        if nurbs:
            # Every face of the notch a B-spline (a transferred blend's faces come in so): the
            # face beyond is still ruled along the wall's normal, exactly, by its poles
            hole = hole.toNurbs()
        body = plate.fuse(wall).removeSplitter().cut(hole)
        foot = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Point.x) < 1e-9 and abs(v.Point.z) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(foot), 1)
        return body, foot

    def testChamferPastTheSill(self):
        body, foot = self.body(0.6)
        result = body.makeChamfer(1.0, foot)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        # In front of the notch: the fill's depth 1 - z over the window's chord 2 sqrt(4 - t^2) at
        # t = z - 2.6, integrated exactly over t -2..-1.6
        def chord(t):
            return 2 * (-1.6 * (t * math.sqrt(4 - t * t) + 4 * math.asin(t / 2)) / 2 + (4 - t * t) ** 1.5 / 3)

        window = chord(-1.6) - chord(-2)
        self.assertAlmostEqual(result.Volume - body.Volume, 10 - window, delta=1e-6)
        front = Part.makeCylinder(2, 2, FreeCAD.Vector(0, 10, 2.6), FreeCAD.Vector(1, 0, 0))
        self.assertLess(result.common(front).Volume, 1e-9)
        windows = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCylinder"]
        self.assertEqual(len(windows), 1)

    def testBSplineNotchChamferPastTheSill(self):
        """The same notch with B-spline faces (review pri1040 r3: a check of the face beyond by
        type alone refused it; integration built it to the closed form): the same fill"""
        body, foot = self.body(0.6, nurbs=True)
        self.assertTrue(all(f.Surface.TypeId != "Part::GeomCylinder" for f in body.Faces))
        result = body.makeChamfer(1.0, foot)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)

        def chord(t):
            return 2 * (-1.6 * (t * math.sqrt(4 - t * t) + 4 * math.asin(t / 2)) / 2 + (4 - t * t) ** 1.5 / 3)

        window = chord(-1.6) - chord(-2)
        # The volume integral over B-spline faces is good to about 3e-5 here (the body alone)
        self.assertAlmostEqual(result.Volume - body.Volume, 10 - window, delta=1e-5)
        front = Part.makeCylinder(2, 2, FreeCAD.Vector(0, 10, 2.6), FreeCAD.Vector(1, 0, 0))
        self.assertLess(result.common(front).Volume, 1e-9)
        # The same solid as the analytic notch's
        plainBody, plainFoot = self.body(0.6)
        plain = plainBody.makeChamfer(1.0, plainFoot)
        self.assertLess(result.cut(plain).Volume, 1e-6)
        self.assertLess(plain.cut(result).Volume, 1e-6)

    def testRevolvedBSplineLineNotch(self):
        """The notch's round bottom a revolution about its axis of a straight degree-1 B-spline
        curve parallel to it (an imported face's form; review pri1040 r4): exactly the cylinder,
        ruled along the wall's normal, so the same fill as the analytic notch's"""
        V = FreeCAD.Vector
        c = 2.6
        a, b = V(-3, 12, c), V(2, 12, c)
        line = Part.BSplineCurve()
        line.buildFromPolesMultsKnots([a, b], [2, 2], [0, 1], False, 1)
        pa, pb = V(-3, 10, c), V(2, 10, c)
        strip = Part.Face(
            Part.Wire(
                [
                    Part.LineSegment(pa, a).toShape(),
                    line.toShape(),
                    Part.LineSegment(b, pb).toShape(),
                    Part.LineSegment(pb, pa).toShape(),
                ]
            )
        )
        half = strip.revolve(V(0, 10, c), V(1, 0, 0), -180)
        if half.ShapeType != "Solid":
            half = Part.Solid(Part.Shell(half.Faces))
        notch = half.fuse(Part.makeBox(5, 4, 5, V(-3, 8, c))).removeSplitter()
        plate = Part.makeBox(12, 20, 2, V(-2, 0, -2))
        wall = Part.makeBox(2, 20, 5, V(-2, 0, 0))
        body = plate.fuse(wall).removeSplitter().cut(notch)
        self.assertTrue(any(f.Surface.TypeId == "Part::GeomSurfaceOfRevolution" for f in body.Faces))
        foot = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Point.x) < 1e-9 and abs(v.Point.z) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(foot), 1)
        result = body.makeChamfer(1.0, foot)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        plainBody, plainFoot = self.body(0.6)
        plain = plainBody.makeChamfer(1.0, plainFoot)
        self.assertLess(result.cut(plain).Volume, 1e-6)
        self.assertLess(plain.cut(result).Volume, 1e-6)
        self.assertAlmostEqual(result.Volume - body.Volume, plain.Volume - plainBody.Volume, delta=1e-5)

    # A closed window (ops#883 H): a hole r 0.5 through the wall about y = 10, z = 1, its rim 0.5
    # above the floor, inside the fill's strip (OCCT fails on it, fillet and chamfer)
    WINDOW = (0.5, 1.0)

    def window_in_fill(self, depth):
        """What of the fill stands in front of the window, the hole run on through the fill, the
        fill depth(z) deep at height z: with z = zc - r cos(a), the chord 2 r sin(a) and dz =
        r sin(a) da, a smooth integrand over a 0..acos((zc - 1) / r) (z from the rim to 1)"""
        r, zc = self.WINDOW
        return gauss_legendre(
            lambda a: depth(zc - r * math.cos(a)) * 2 * r * r * math.sin(a) ** 2,
            0,
            math.acos((zc - 1) / r),
        )

    def check_window(self, result, body, added):
        r, zc = self.WINDOW
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume - body.Volume, added, delta=1e-6)
        # The hole runs on through the fill: nothing of the result in its cylinder, and its wall
        # grown over the fill's cut. (Onshape's wall is one face; here the cut's piece stays a face
        # of its own, on the coaxial cylinder of the other sense: debt, ops#883)
        hole = Part.makeCylinder(r, 4, FreeCAD.Vector(-3, 10, zc), FreeCAD.Vector(1, 0, 0))
        self.assertLess(result.common(hole).Volume, 1e-9)
        walls = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - r) < 1e-9
        ]
        self.assertAlmostEqual(sum(f.Area for f in walls), self.wall_area(), delta=1e-6)

    def wall_area(self):
        """The hole's wall through the wall (2 pi r 2) and on through the fill: over a 0..pi, the
        fill's depth at height zc - r cos(a), times r da (pi r, from either side)"""
        r, zc = self.WINDOW
        return 2 * math.pi * r * 2 + 2 * gauss_legendre(
            lambda a: self.depth(zc - r * math.cos(a)) * r, 0, math.acos((zc - 1) / r)
        )

    def window_body(self):
        r, zc = self.WINDOW
        return self.body(zc - r, window=True, radius=r)

    def testChamferThroughAClosedWindow(self):
        # ops#883 H (HNY-DSN Case #104, Onshape's capture to 1e-8 in area): the hole runs on
        # through the fill
        body, foot = self.window_body()
        self.depth = lambda z: 1 - z
        window = self.window_in_fill(self.depth)
        self.check_window(body.makeChamfer(1.0, foot), body, 10 - window)

    def testFilletThroughAClosedWindow(self):
        body, foot = self.window_body()
        # The round r 1 about the line x = 1, z = 1: the fill 1 - sqrt(1 - (1 - z)^2) deep at z,
        # (1 - pi / 4) in section, 20 long
        self.depth = lambda z: 1 - math.sqrt(1 - (1 - z) ** 2)
        window = self.window_in_fill(self.depth)
        self.check_window(body.makeFillet(1.0, foot), body, 20 * (1 - math.pi / 4) - window)

    def testSillAboveTheChamferStaysOccts(self):
        body, foot = self.body(1.4)
        result = body.makeChamfer(1.0, foot)
        self.assertAlmostEqual(result.Volume - body.Volume, 10.0, delta=1e-6)


class FillOverALedgeRefusalsTest(unittest.TestCase):
    """ops#898 cause A, what keeps a refusal (review of PR 484, S4): a cylinder r 7, h high, on
    a disk r 8.2 (a ledge 1.2 wide round its foot, narrower than the chamfer or fillet of 1.5), with
    something on the ledge's rim that Onshape's rule (the plain fill kept over the ledge, the rim
    dropping square) does not cover: no Onshape fact, so the dress-up stays an error"""

    R, W, C = 7.0, 1.2, 1.5

    def body(self, extra=None, height=3.0):
        V = FreeCAD.Vector
        body = Part.makeCylinder(self.R + self.W, 2, V(0, 0, -2)).fuse(Part.makeCylinder(self.R, height))
        if extra is not None:
            body = body.fuse(extra)
        body = body.removeSplitter()
        foot = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - self.R) < 1e-9
            and all(abs(v.Point.z) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(foot), 1)
        return body, foot

    def refused(self, body, foot, pattern, dresses=("makeChamfer", "makeFillet")):
        for dress in dresses:
            with self.assertRaisesRegex(Exception, "kept over its face: .*" + pattern):
                getattr(body, dress)(self.C, foot)

    def testPlainLedgeBuilds(self):
        # The control: the same ledge with nothing on it builds (FillOverARingLedgeTest)
        body, foot = self.body()
        self.assertTrue(body.makeChamfer(self.C, foot).isValid())

    def testStudOnTheRim(self):
        # Skeptic r1, find 1: a stud lower than the fill, standing on the rim and over the drop
        V = FreeCAD.Vector
        stud = Part.makeBox(0.8, 0.6, 0.3, V(self.R + self.W - 0.4, -0.3, 0))
        body, foot = self.body(stud)
        # The round on it builds (review of PR 484, S3: one air piece along the drop also stands
        # over the stud; Onshape's result there is not measured): debt on ops#898
        self.refused(body, foot, "a fused tool trimmed over its face stands in the air", ("makeChamfer",))

    def testCurbAlongTheRim(self):
        # A wall rising from the ledge along its whole rim, lower than the fill
        V = FreeCAD.Vector
        curb = Part.makeCylinder(self.R + self.W, 0.3).cut(Part.makeCylinder(self.R + self.W - 0.2, 0.3))
        body, foot = self.body(curb)
        self.refused(body, foot, "runs past its face into the air along no edge of it")

    def testCurbOnPartOfTheRim(self):
        # A curb lower than the fill on part of the rim, beside a square drop on the rest (the form
        # of S3, whose air pieces here stay apart: refused)
        V = FreeCAD.Vector
        ring = Part.makeCylinder(self.R + self.W, 0.3).cut(Part.makeCylinder(self.R + self.W - 0.2, 0.3))
        curb = ring.common(Part.makeBox(20, 20, 1, V(0, 0, -0.5)))
        body, foot = self.body(curb)
        # The round there stops earlier: OCCT's result is not valid
        self.refused(body, foot, "stands in the air", ("makeChamfer",))


class FillToARimCuspTest(unittest.TestCase):
    """ops#898 cause B, designed (the form of FGC-FM44 #152): a disk r 10, z -2..0, and on its rim a
    thin curved wall, 1.6 thick (r 8.4..10 over |angle| < a, 3 high), its ends fully rounded
    (cylinders r 0.8 about r 9.2 at +-a), its outer side flush with the disk's. A fillet at the
    wall's inner foot (the inner arc, in two pieces at its seam, and the end rounds' foot arcs,
    each from its tangent point with the inner arc round to the rim): each end arc meets the
    disk's rim tangentially, so the floor narrows to nothing there (a cusp), and the end face is
    the disk's cylinder. OCCT fails; Onshape's fill is each arc's plain fill kept over the floor
    (FGC-FM44 #152: area to 3e-6 mm2). Closed form: the inner arc's fill by Pappus, and each end
    round's fill integrated over its half turn, within the rim"""

    RO, T, H = 10.0, 1.6, 3.0

    def body(self, angle):
        V = FreeCAD.Vector
        a = math.radians(angle)
        ri = self.RO - self.T
        ring = Part.makeCylinder(self.RO, self.H).cut(Part.makeCylinder(ri, self.H))
        far = 2 * self.RO
        corners = [V(0, 0, 0), V(far * math.cos(a), -far * math.sin(a), 0), V(far, 0, 0)]
        corners += [V(far * math.cos(a), far * math.sin(a), 0), V(0, 0, 0)]
        wall = ring.common(Part.Face(Part.makePolygon(corners)).extrude(V(0, 0, self.H)))
        rc = self.RO - self.T / 2
        for side in (-1, 1):
            centre = V(rc * math.cos(side * a), rc * math.sin(side * a), 0)
            wall = wall.fuse(Part.makeCylinder(self.T / 2, self.H, centre))
        disk = Part.makeCylinder(self.RO, 2, V(0, 0, -2))
        body = disk.fuse(wall).removeSplitter()
        foot = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and all(abs(v.Point.z) < 1e-9 for v in e.Vertexes)
            and (abs(e.Curve.Radius - ri) < 1e-9 or abs(e.Curve.Radius - self.T / 2) < 1e-9)
        ]
        self.assertEqual(len(foot), 4)
        return body, foot

    def added(self, angle, r):
        a = math.radians(angle)
        re = self.T / 2
        rc = self.RO - re
        ri = self.RO - self.T

        def height(d):
            # The fill's height at d from the wall, 0 <= d <= r
            return r - math.sqrt(max(r * r - (r - d) ** 2, 0.0))

        # By d = s^2: the height goes as the root of d at the wall, which Gauss's rule does not
        inner = 2 * a * gauss_legendre(lambda s: height(s * s) * (ri - s * s) * 2 * s, 0, math.sqrt(r))

        # An end round, its centre at rc on the x axis: phi 0 at its tangent point with the inner
        # arc (towards the axis), pi at the cusp on the rim, through the wall's far side
        def reach(phi):
            # How far from the centre the rim is, along phi
            dx = -math.cos(phi)
            b = rc * dx
            return -b + math.sqrt(b * b - (rc * rc - self.RO**2))

        def slice_(phi):
            top = min(re + r, reach(phi))
            if top <= re:
                return 0.0
            return gauss_legendre(lambda s: height(s * s) * (re + s * s) * 2 * s, 0, math.sqrt(top - re))

        lo, hi = 0.0, math.pi
        for _ in range(100):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if reach(mid) > re + r else (lo, mid)
        end = gauss_legendre(slice_, 0, lo) + gauss_legendre(slice_, lo, math.pi)
        return inner + 2 * end

    def check(self, angle, r, faces):
        body, foot = self.body(angle)
        result = body.makeFillet(r, foot)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        # The added material on its own: the bodies' volumes differ in OCCT's precision on the disk
        self.assertAlmostEqual(result.cut(body).Volume, self.added(angle, r), delta=1e-5)
        self.assertLess(body.cut(result).Volume, 1e-9)
        rim = Part.makeCylinder(self.RO, 10, FreeCAD.Vector(0, 0, -5))
        self.assertLess(result.cut(rim).Volume, 1e-9)
        # Debt (ops#898): each end round is a torus and a B-spline piece of it at the cusp, and the
        # inner arc's round stays in its two pieces (Onshape: one face per arc)
        self.assertEqual(len(result.Faces), faces)
        return result

    def testRoundAsWideAsTheWall(self):
        self.check(40.0, 0.8, 13)

    def testSmallerRoundLongerWall(self):
        self.check(70.0, 0.5, 13)

    def testChamferIsRefused(self):
        # A chamfer ending on a face that is not a plane is not known from Onshape
        body, foot = self.body(40.0)
        with self.assertRaises(Exception):
            body.makeChamfer(0.8, foot)


def lobed_plate(noise=True):
    """ops#925: a ring plate (radii 2 and 9, 2 thick, under z 0) carrying four ring-sector lobes
    between radii 4 and 5, 60 degrees wide, 2 high; with `noise` turned half a turn about X and
    back, which leaves sin(pi) = 1.2e-16 in its axes, as a Body's placement does"""
    def polar(r, a):
        return V(r * math.cos(math.radians(a)), r * math.sin(math.radians(a)), 0)

    shape = Part.makeCylinder(9, 2, V(0, 0, -2)).cut(Part.makeCylinder(2, 2, V(0, 0, -2)))
    for a0 in (15.0, 105.0, 195.0, 285.0):
        a1, am = a0 + 60, a0 + 30
        edges = [
            Part.Arc(polar(4, a0), polar(4, am), polar(4, a1)).toShape(),
            Part.makeLine(polar(4, a1), polar(5, a1)),
            Part.Arc(polar(5, a1), polar(5, am), polar(5, a0)).toShape(),
            Part.makeLine(polar(5, a0), polar(4, a0)),
        ]
        shape = shape.fuse(Part.Face(Part.Wire(edges)).extrude(V(0, 0, 2)))
    shape = shape.removeSplitter()
    if noise:
        m = FreeCAD.Rotation(V(1, 0, 0), 180).toMatrix()
        shape = shape.transformed(m, True).transformed(m, True)
    return shape


def lobe_feet(shape):
    """The lobes' 16 foot edges on the plate (z 0, between radii 4 and 5)"""
    return [
        e
        for e in shape.Edges
        if abs(e.BoundBox.ZMin) < 1e-9
        and abs(e.BoundBox.ZMax) < 1e-9
        and all(4 - 1e-6 <= math.hypot(v.X, v.Y) <= 5 + 1e-6 for v in e.Vertexes)
    ]


class RunOnPastEndTest(unittest.TestCase):
    """ops#898 D (notes/overflow-runon-898d.md): a round on a straight convex edge between two
    planes whose end section reaches material past its plane end face, where one of its faces runs
    on past the end beside the round and the other side is air (K3). Onshape runs the round straight
    on through that material to where it ends, with no flat left in the end plane (RB138 L3, L4;
    RB139; the form of FGC - ALL Single FG Heat Wire Clip #12 and HNY-DSN Case #261). Where neither
    face runs on, the round stops with a flat (K2, cause L); where its section stays on the end face,
    it is the plain round (K0). OCCT fails or returns an invalid shape on each K3 form here but one
    edge alone at a bump (T6b), where its valid result is the run-on one"""

    PLAIN = 1 - math.pi / 4  # a round's section over r^2

    def half(self, x0, length, r=9.0):
        # The lower half of a cylinder r about the x axis at y 10, z 10: its flat top flush with
        # the block's top
        cyl = Part.makeCylinder(r, length, FreeCAD.Vector(x0, 10, 10), FreeCAD.Vector(1, 0, 0))
        return cyl.common(Part.makeBox(length, 20, r, FreeCAD.Vector(x0, 0, 10 - r)))

    def tops(self, shape, z, ys, x0=0.0, x1=30.0):
        out = []
        for e in shape.Edges:
            if e.Curve.TypeId != "Part::GeomLine":
                continue
            p, q = e.Vertexes[0].Point, e.Vertexes[-1].Point
            if (
                abs(p.z - z) < 1e-7
                and abs(q.z - z) < 1e-7
                and abs(p.y - q.y) < 1e-7
                and any(abs(p.y - y) < 1e-7 for y in ys)
                and abs(min(p.x, q.x) - x0) < 1e-7
                and abs(max(p.x, q.x) - x1) < 1e-7
            ):
                out.append(e)
        self.assertEqual(len(out), len(ys))
        return out

    def handle(self, length=10.0, refine=True):
        block = Part.makeBox(30, 20, 10).fuse(self.half(30, length))
        return block.removeSplitter() if refine else block

    def check(self, base, result, removed, faces):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), faces)
        # What the rounds removed, and nothing added
        self.assertAlmostEqual(base.cut(result).Volume, removed, delta=2e-5)
        self.assertLess(result.cut(base).Volume, 1e-7)

    def noFace(self, result, axis, at, normal):
        # No face of the result in the end plane facing the way the round ran on (cause L's flat)
        for face in result.Faces:
            if face.Surface.TypeId != "Part::GeomPlane":
                continue
            n = face.normalAt(*face.Surface.parameter(face.CenterOfMass))
            if abs(getattr(face.CenterOfMass, axis) - at) < 1e-7 and getattr(n, axis) * normal > 1 - 1e-9:
                self.fail("a face is left in the end plane")

    def rounds(self, result, r):
        return [f for f in result.Faces if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - r) < 1e-9]

    def roundNames(self, result, r):
        return [
            n
            for n, i in result.ElementMap.items()
            if i.startswith("Face")
            and result.getElement(i).Surface.TypeId == "Part::GeomCylinder"
            and abs(result.getElement(i).Surface.Radius - r) < 1e-9
        ]

    def testRunsOnThroughAFlushHandle(self):
        # T1 (RB138 L3, L4): the round runs on over the handle to its far end, x 0..40
        base = self.handle()
        base.Tag = 1  # an element map: the rounds' names
        for r, removed in ((2, 53.232946), (4, 230.132262)):
            result = base.makeFillet(r, self.tops(base, 10, (0.0, 20.0)))
            self.check(base, result, removed, 10)
            self.noFace(result, "x", 30, -1)
            rounds = self.rounds(result, r)
            self.assertEqual(len(rounds), 2)
            for face in rounds:
                self.assertAlmostEqual(face.BoundBox.XMin, 0, delta=1e-7)
                self.assertAlmostEqual(face.BoundBox.XMax, 40, delta=1e-7)
            names = self.roundNames(result, r)
            self.assertEqual(len(names), 2)
            for name in names:
                self.assertIn("FLT", name)
                self.assertIn("GEN", name)

    def testSectionOnTheEndFace(self):
        # T2 (RB138 L1, L2, K0): the section stays on the end face, beside the handle: plain
        base = self.handle()
        for r in (0.8, 1.0):
            result = base.makeFillet(r, self.tops(base, 10, (0.0, 20.0)))
            self.check(base, result, 2 * self.PLAIN * r * r * 30, 10)
            for face in self.rounds(result, r):
                self.assertAlmostEqual(face.BoundBox.XMax, 30, delta=1e-7)

    def testStandingHandleKeepsTheFlat(self):
        # T3 (RB138 L6, K2: cause L): the whole cylinder stands above the top, so neither face runs
        # on: the plain round, the flat in x = 30 grows
        cyl = Part.makeCylinder(9, 10, FreeCAD.Vector(30, 10, 10), FreeCAD.Vector(1, 0, 0))
        base = Part.makeBox(30, 20, 10).fuse(cyl).removeSplitter()
        result = base.makeFillet(4, self.tops(base, 10, (0.0, 20.0)))
        self.check(base, result, 2 * self.PLAIN * 16 * 30, 11)
        for face in self.rounds(result, 4):
            self.assertAlmostEqual(face.BoundBox.XMax, 30, delta=1e-7)

    def testRunsOnWhereTheOtherFaceEnds(self):
        # T5 (RB139): a cuboid on a lower one; the front face runs on, the top ends: one cylinder
        # x -5..30, the top consumed
        V = FreeCAD.Vector
        base = Part.makeBox(30, 4, 20).fuse(Part.makeBox(5, 4, 17, V(-5, 0, 0))).removeSplitter()
        result = base.makeFillet(4, self.tops(base, 20, (0.0,)))
        self.check(base, result, 103.219213, 8)
        rounds = self.rounds(result, 4)
        self.assertEqual(len(rounds), 1)
        self.assertAlmostEqual(rounds[0].BoundBox.XMin, -5, delta=1e-7)

    def testSeamOnTheRunningFace(self):
        # T8: T1 unrefined, a seam between the block's top and the handle's: the same solid
        base = self.handle(refine=False)
        result = base.makeFillet(4, self.tops(base, 10, (0.0, 20.0)))
        # (the handle's cylinder stays in its two halves, as the seam leaves it)
        self.check(base, result, 230.132262, 12)

    def testEndAgainstAFlushWall(self):
        # T9: a narrow block run into a wider one, tops coplanar: the wall beside the round is
        # material, so the round stops at the wall as before
        V = FreeCAD.Vector
        base = Part.makeBox(30, 10, 10, V(0, 10, 0)).fuse(Part.makeBox(20, 30, 10, V(30, 0, 0)))
        base = base.removeSplitter()
        result = base.makeFillet(4, self.tops(base, 10, (10.0,)))
        self.check(base, result, self.PLAIN * 16 * 30, 11)

    def testRunsOnAtBothEnds(self):
        # T10: a handle on each end face; T11: a handle 60 long. The run-on over a handle is its
        # section's common with the half disc times the handle's length, which T1 r 4 gives
        runOn = (230.132262 - 2 * self.PLAIN * 16 * 30) / 10
        base = Part.makeBox(30, 20, 10).fuse(self.half(30, 10)).fuse(self.half(-10, 10))
        base = base.removeSplitter()
        result = base.makeFillet(4, self.tops(base, 10, (0.0, 20.0)))
        self.check(base, result, 2 * self.PLAIN * 16 * 30 + 20 * runOn, 12)
        self.noFace(result, "x", 0, 1)
        self.noFace(result, "x", 30, -1)
        base = self.handle(60)
        result = base.makeFillet(4, self.tops(base, 10, (0.0, 20.0)))
        self.check(base, result, 2 * self.PLAIN * 16 * 30 + 60 * runOn, 10)

    def testRefusals(self):
        # T7: each refused with its test named
        V = FreeCAD.Vector
        block = Part.makeBox(30, 20, 10)
        # The run-on material reaches a block standing on the handle's far end, its side on the
        # side face's plane
        base = block.fuse(self.half(30, 10)).fuse(Part.makeBox(10, 20, 15, V(40, 0, 0)))
        base = base.removeSplitter()
        with self.assertRaisesRegex(Exception, "run on past its end: the material past its end lies"):
            base.makeFillet(4, self.tops(base, 10, (0.0, 20.0)))
        # A second lump past a gap (a wall on a thin floor past the handle)
        base = block.fuse(self.half(30, 10)).fuse(Part.makeBox(50, 20, 0.5)).fuse(Part.makeBox(3, 20, 10, V(44, 0, 0)))
        base = base.removeSplitter()
        with self.assertRaisesRegex(Exception, "run on past its end: the material past its end is not one piece"):
            base.makeFillet(4, self.tops(base, 10, (0.0, 20.0)))
        # A chamfer keeps today's outcome (RB138 L5 is not built: filed on ops#898)
        base = self.handle()
        with self.assertRaises(Exception):
            base.makeChamfer(2, self.tops(base, 10, (0.0, 20.0)))

    def testPickedEdgeAlongTheRunOnKeepsTheEnd(self):
        # A box handle x 30..40, 0.5 in from the front, flush with the top; the block's front top
        # edge and the handle's picked together. The handle's own round takes the corner the run-on
        # would: each edge's plain round, the same solid, as today (review pr898d-r1)
        V = FreeCAD.Vector
        base = Part.makeBox(30, 20, 10).fuse(Part.makeBox(10, 19, 10, V(30, 0.5, 0))).removeSplitter()
        edges = self.tops(base, 10, (0.0,)) + self.tops(base, 10, (0.5,), 30.0, 40.0)
        for r in (2, 4):
            result = base.makeFillet(r, edges)
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            self.assertAlmostEqual(base.cut(result).Volume, self.PLAIN * r * r * 40, delta=2e-5)
            self.assertLess(result.cut(base).Volume, 1e-7)

    def testExitsThroughARoundedEnd(self):
        # U2 (review pr898d-r2): a box handle flush with the top, its far top edge rounded r 1
        # first; the front round runs on through the handle and out through that round: the base
        # less the round's corner prism run straight on
        V = FreeCAD.Vector
        base = Part.makeBox(30, 20, 10).fuse(Part.makeBox(10, 18, 10, V(30, 1, 0))).removeSplitter()
        far = [e for e in base.Edges if e.Curve.TypeId == "Part::GeomLine"
               and all(abs(v.Point.x - 40) < 1e-7 and abs(v.Point.z - 10) < 1e-7 for v in e.Vertexes)]
        self.assertEqual(len(far), 1)
        base = base.makeFillet(1, far)
        r = 4
        corner = Part.makeBox(60, r, r, V(0, 0, 10 - r)).cut(
            Part.makeCylinder(r, 60, V(0, r, 10 - r), V(1, 0, 0)))
        expected = base.cut(corner)
        result = base.makeFillet(r, self.tops(base, 10, (0.0,)))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(base.cut(result).Volume, base.Volume - expected.Volume, delta=2e-5)
        self.assertLess(result.cut(expected).Volume, 2e-5)
        self.assertLess(expected.cut(result).Volume, 2e-5)

    def lowerForms(self):
        # U3 (oracle orc898d, RB192-RB198; reviews pr898d-r1 to r4): a box handle on the block's end
        # face, x 30..40, y 1..19, flush with the top to x 35 and lower past it, in each form. Onshape
        # runs r 4 on the front top edge straight on to x 40 through the lower material. Each form's
        # oracle dV where it has a row
        V = FreeCAD.Vector

        def xz(points):
            wire = Part.makePolygon([V(x, 1, z) for x, z in points] + [V(points[0][0], 1, points[0][1])])
            return Part.Face(wire).extrude(V(0, 18, 0))

        def stepped(lower=9.9):
            return Part.makeBox(5, 18, 10, V(30, 1, 0)).fuse(Part.makeBox(5, 18, lower, V(35, 1, 0)))

        high = Part.makeBox(5.5, 18, 10, V(30, 1, 0))
        edge = [e for e in high.Edges if abs(e.BoundBox.XMin - 35.5) < 1e-7 and abs(e.BoundBox.XMax - 35.5) < 1e-7
                and abs(e.BoundBox.ZMin - 10) < 1e-7 and abs(e.BoundBox.ZMax - 10) < 1e-7]
        rounded = high.makeFillet(0.5, edge).fuse(Part.makeBox(4.5, 18, 9.5, V(35.5, 1, 0)))
        curved = Part.makeBox(5, 18, 10, V(35, 1, 0)).common(Part.makeCylinder(200, 5, V(35, 10, -190.1), V(1, 0, 0)))
        s = Part.BSplineSurface()
        poles = [[V(35, 1, 9.9), V(35, 19, 9.9)], [V(40, 1, 9.9), V(40, 19, 9.9)]]
        s.buildFromPolesMultsKnots(poles, [2, 2], [2, 2], [0, 1], [0, 1], False, False, 1, 1)
        pocket = Part.makeBox(10, 18, 10, V(30, 1, 0)).cut(Part.makeBox(3, 3, 1, V(34, 2, 9)))
        return [
            ("flush (RB192)", Part.makeBox(10, 18, 10, V(30, 1, 0)), 115.477646),
            ("square step (RB193)", stepped(), 114.274667),
            ("step beside a flush rib (RB194)", stepped().fuse(Part.makeBox(5, 2, 10, V(35, 3, 0))), 114.477646),
            ("tilted floor (RB195)", xz([(30, 0), (40, 0), (40, 9.85), (35, 9.9), (35, 10), (30, 10)]), 114.019391),
            ("curved floor (RB196)", Part.makeBox(5, 18, 10, V(30, 1, 0)).fuse(curved), 112.747286),
            ("pocket in the top (RB197)", pocket, 114.436321),
            ("chamfered step", xz([(30, 0), (40, 0), (40, 9.9), (35.1, 9.9), (35, 10), (30, 10)]), None),
            ("undercut step", xz([(30, 0), (40, 0), (40, 9.9), (35, 9.9), (35.05, 10), (30, 10)]), None),
            ("rounded step", rounded, None),
            ("step under a later rib", stepped().fuse(Part.makeBox(3, 1, 10, V(37, 2, 0))), None),
            ("tiny step", stepped(10 - 5e-4), None),
            ("B-spline floor", Part.makeBox(5, 18, 10, V(30, 1, 0)).fuse(Part.Face(s).extrude(V(0, 0, -9.9))), None),
        ]

    def testRunsOnOverLowerMaterial(self):
        # U3: each lower form builds the run-on: the base less the round's corner prism carried on
        # past x 40, with one round face over x 0..40 (RB192-RB197)
        V = FreeCAD.Vector
        r = 4
        corner = Part.makeBox(41, r, r, V(0, 0, 10 - r)).cut(Part.makeCylinder(r, 41, V(0, r, 10 - r), V(1, 0, 0)))
        for name, handle, oracle in self.lowerForms():
            with self.subTest(name):
                base = Part.makeBox(30, 20, 10).fuse(handle).removeSplitter()
                expected = base.cut(corner)
                result = base.makeFillet(r, self.tops(base, 10, (0.0,)))
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                removed = base.Volume - result.Volume
                self.assertAlmostEqual(removed, base.Volume - expected.Volume, delta=2e-5)
                if oracle is not None:
                    self.assertAlmostEqual(removed, oracle, delta=2e-5)
                self.assertLess(result.cut(expected).Volume, 2e-5)
                self.assertLess(expected.cut(result).Volume, 2e-5)
                rounds = self.rounds(result, r)
                self.assertEqual(len(rounds), 1)
                self.assertAlmostEqual(rounds[0].BoundBox.XMin, 0, delta=1e-7)
                self.assertAlmostEqual(rounds[0].BoundBox.XMax, 40, delta=1e-7)

    def testFootRoundedFirst(self):
        # T4 (RB138 L7): the handle's foot arc on the end face rounded r 1 first. Onshape builds
        # r 4 over it (10 -> 12 faces, dV -230.773239); the fork refuses at the vertex where four
        # edges meet, a second cause (debt on ops#898)
        base = self.handle()
        foot = [
            e
            for e in base.Edges
            if e.Curve.TypeId == "Part::GeomCircle" and all(abs(v.Point.x - 30) < 1e-7 for v in e.Vertexes)
        ]
        base = base.makeFillet(1, foot)
        with self.assertRaisesRegex(Exception, "a vertex where 4 edges meet"):
            base.makeFillet(4, self.tops(base, 10, (0.0, 20.0)))

    # T6: the studio's form on designed sizes. A plate 24 x 8 x 4 with, on its top at the end wall
    # x = 0, the upper half of a ring (axis vertical through x 2.2, y 4; major radius 2.2, tube 0.6)
    # kept for x >= 0: the tube's centre line touches the wall's plane, so the bump's trace is on the
    # wall. r 4 on the plate's vertical edges: the two rounds at an end are one half cylinder

    def ringSliver(self):
        # The bump's part outside one round at the wall's end (x < 4, y < 4, outside the circle about
        # (4, 4) of radius 4), by quadrature: in polar coordinates about the ring's axis, at radius
        # rho the angle runs where cos lies between -2.2 / rho (x >= 0) and the circle's bound
        R, a = 2.2, 0.6

        def angle(rho):
            lo = max(-1.0, -R / rho)
            # |p - (4, 4)|^2 > 16, p = (R + rho cos, 4 + rho sin)
            hi = (rho * rho - 12.76) / (3.6 * rho)
            hi = min(1.0, hi)
            return max(0.0, math.acos(lo) - math.acos(hi))

        def area(h):
            w = math.sqrt(max(a * a - h * h, 0.0))
            # rho from R (below it the angle is empty) to R + w, by rho = R + w s^2
            return gauss_legendre(lambda s: angle(R + w * s * s) * (R + w * s * s) * 2 * w * s, 0, 1, 48)

        # h = a sin(t): the area's root at the tube's top
        return gauss_legendre(lambda t: area(a * math.sin(t)) * a * math.cos(t), 0, math.pi / 2, 48)

    def boxSliver(self):
        # A box bump x 0..2, y 2.5..5.5, z 4..5: below y 4, outside the circle, up to x0 where the
        # circle passes y 2.5; 1 high
        x0 = 4 - math.sqrt(16 - 1.5**2)

        def integral(u):  # of sqrt(16 - u^2)
            return (u * math.sqrt(16 - u * u) + 16 * math.asin(u / 4)) / 2

        return 1.5 * x0 - (integral(x0 - 4) - integral(-4))

    def plate(self, box=False):
        V = FreeCAD.Vector
        plate = Part.makeBox(24, 8, 4)
        if box:
            bump = Part.makeBox(2, 3, 1, V(0, 2.5, 4))
        else:
            ring = Part.makeTorus(2.2, 0.6, V(2.2, 4, 4), V(0, 0, 1))
            bump = ring.common(Part.makeBox(10, 10, 1, V(0, -1, 4)))
        return plate.fuse(bump).removeSplitter()

    def verticals(self, shape, xs):
        return [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.XMax - e.BoundBox.XMin) < 1e-7
            and abs(e.BoundBox.YMax - e.BoundBox.YMin) < 1e-7
            and any(abs(e.BoundBox.XMin - x) < 1e-7 for x in xs)
            and abs(e.BoundBox.ZLength - 4) < 1e-7
        ]

    def testRunsOnThroughARing(self):
        plain = self.PLAIN * 16 * 4
        for box in (False, True):
            base = self.plate(box)
            base.Tag = 1
            faces = len(base.Faces)
            sliver = self.boxSliver() if box else self.ringSliver()
            top = 5 if box else 4.6
            # T6 (T6c with a box bump): both ends, the walls gone, one half cylinder per end, the
            # bumped end's up to the bump's top
            result = base.makeFillet(4, self.verticals(base, (0.0, 24.0)))
            self.check(base, result, 4 * plain + 2 * sliver, faces)
            self.noFace(result, "z", 4, -1)
            ends = self.rounds(result, 4)
            self.assertEqual(sorted(round(f.BoundBox.ZMax, 6) for f in ends), [4, top])
            names = self.roundNames(result, 4)
            self.assertEqual(len(names), 4)
            for name in names:
                self.assertIn("FLT", name)
            # T6a: the bumped end's two edges
            result = base.makeFillet(4, self.verticals(base, (0.0,)))
            self.check(base, result, 2 * plain + 2 * sliver, faces)
            # T6b: one of them alone (OCCT's own valid result: the same reading)
            edge = [e for e in self.verticals(base, (0.0,)) if e.BoundBox.YMin < 1e-7]
            result = base.makeFillet(4, edge)
            self.check(base, result, plain + sliver, faces + 1)


class CornerBandRetryTest(unittest.TestCase):
    """A fillet along the foot of ring-sector lobes: at each plan corner a line's round and an
    arc's round run on past the corner and meet in a mitre. In narrow bands of radius OCCT's
    result is invalid there and the exact construction refuses the corner; the same selection in
    the reverse order builds (ops#925, scripts/repro_925_fillet_corner_band.py). Expected by
    geometry: 16 new faces (8 cylinders, 8 tori), 16 mitre edges, a valid solid."""

    setUp = InvalidDressUpTest.setUp
    tearDown = InvalidDressUpTest.tearDown

    def testInvalidCornerBuildsInTheReverseOrder(self):
        base = lobed_plate()
        self.assertEqual(len(lobe_feet(base)), 16)
        for radius in (0.588, 0.55):  # inside a band; and a control outside
            with self.subTest(radius=radius):
                fillet = filleted_in_a_body(self.doc, base, lobe_feet, radius)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertTrue(fillet.Shape.isValid())
                self.assertEqual(len(fillet.Shape.Faces) - len(base.Faces), 16)
                mitres = [
                    e for e in fillet.Shape.Edges if type(e.Curve).__name__ not in ("Line", "Circle")
                ]
                self.assertEqual(len(mitres), 16)
                # each mitre lies on both its rounds: exactly for the control; inside the band the
                # reverse order gives OCCT's in-band mitre, measured 3.1e-4 mm off (debt, ops#925
                # fixes 2 and 3, the exact mitre: review pri931-r3 T1, coordinator's ruling)
                shape = fillet.Shape
                off = 0.0
                for e in mitres:
                    faces = shape.ancestorsOfType(e, Part.Face)
                    self.assertEqual(len(faces), 2)
                    step = (e.LastParameter - e.FirstParameter) / 20
                    for k in range(21):
                        point = Part.Vertex(e.valueAt(e.FirstParameter + k * step))
                        off = max(off, max(point.distToShape(f)[0] for f in faces))
                self.assertLess(off, 1e-3 if radius > 0.58 else 1e-6, radius)


class SeveralSolidsTest(unittest.TestCase):
    """ops#937: a base of several solids (a Body whose shape holds several parts, as FGC-NS88's
    Labyrinth after an extrude of regions as new parts). Where OCCT fails, the construction runs on
    the solid that owns the picked edges, and the other solids stay as they are: Onshape dresses
    up each part on its own. Designed: testFullRound's wall (a full round, which OCCT refuses) and a
    cube beside it, in one compound"""

    def base(self):
        wall = Part.makeBox(30, 4, 20)
        cube = Part.makeBox(10, 10, 10, V(50, 0, 0))
        base = Part.makeCompound([wall, cube])
        base.Tag = 1
        return base

    def check(self, result, wall_volume, wall_faces):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 2)
        wall, cube = sorted(result.Solids, key=lambda s: s.BoundBox.XMin)
        self.assertAlmostEqual(wall.Volume, wall_volume, delta=1e-6 * wall_volume)
        self.assertEqual(len(wall.Faces), wall_faces)
        self.assertFalse([face for face in wall.Faces if face.Area < 1e-7])
        # The cube is left as it was
        self.assertAlmostEqual(cube.Volume, 1000, delta=1e-9)
        self.assertEqual(len(cube.Faces), 6)
        self.assertTrue(cube.BoundBox.isInside(V(55, 5, 5)))
        self.assertAlmostEqual(cube.BoundBox.XMin, 50, delta=1e-9)
        self.assertAlmostEqual(cube.BoundBox.ZMax, 10, delta=1e-9)

    def testFullRoundOnOneSolid(self):
        base = self.base()
        result = base.makeFillet(2, top_edges(base))
        # The two rounds are one cylinder, as Onshape's (ops#900): 6 faces, not 7
        self.check(result, 2400 - 2 * fillet_section(2) * 30, 6)

    def testPicksOnTwoSolidsAreRefused(self):
        # One construction per solid is not built: OCCT's error stands
        base = self.base()
        edges = top_edges(base) + [edge_between(base, (50, 0, 10), (60, 0, 10))]
        with self.assertRaises(Exception):
            base.makeFillet(2, edges)

    def testOneSolidUnchanged(self):
        # The control: a single solid builds as before
        wall = Part.makeBox(30, 4, 20)
        result = wall.makeFillet(2, top_edges(wall))
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume, 2400 - 2 * fillet_section(2) * 30, delta=1e-3)


class ConeFootTest(unittest.TestCase):
    """ops#935: a round on the whole circle where a cone stands on a plane normal to its axis (HNY
    DSH Nest Insert #30's stalactites). The fill is the section between the plane, the cone's line
    and the arc tangent to both, revolved about the axis; where two such fills overlap, Onshape's
    result is their union (measured on the capture to 1e-4 mm2). Designed: cones of foot radius 4,
    top radius 1 and height 6 on a 40 x 20 x 4 plate, rounded by 2, so each fill reaches
    2 / tan(alpha / 2) beyond its foot; two cones whose feet are 1.8 apart, which their fills'
    reaches overlap and neither fill reaches the other cone"""

    R, TOP, H, T, r = 4.0, 1.0, 6.0, 4.0, 2.0

    def base(self, centres):
        plate = Part.makeBox(40, 20, self.T)
        cones = [Part.makeCone(self.R, self.TOP, self.H, V(x, 10, self.T)) for x in centres]
        body = plate.fuse(cones).removeSplitter()
        body.Tag = 1
        feet = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - self.R) < 1e-9
            and abs(e.BoundBox.ZMax - self.T) < 1e-9
        ]
        self.assertEqual(len(feet), len(centres))
        return body, feet

    def fill(self, x):
        """The fill about the cone at x: its section in the meridian plane y = 10, revolved"""
        up = V(self.TOP - self.R, 0, self.H).normalize()
        out = V(1, 0, 0)
        alpha = math.acos(out.dot(up))
        t = self.r / math.tan(alpha / 2)
        corner = V(x + self.R, 10, self.T)
        a = corner + out * t
        b = corner + up * t
        bisector = (out + up).normalize()
        centre = corner + bisector * (self.r / math.sin(alpha / 2))
        middle = centre - bisector * self.r
        wire = Part.Wire(
            [Part.makeLine(corner, a), Part.Arc(a, middle, b).toShape(), Part.makeLine(b, corner)]
        )
        return Part.Face(wire).revolve(V(x, 10, 0), V(0, 0, 1), 360), alpha, t

    def pappus(self):
        """The fill's volume in closed form: the section, the kite corner-end-centre-end minus the
        sector at the centre, revolved by Pappus about the axis"""
        _, alpha, t = self.fill(0)
        kite = self.r * t
        theta = math.pi - alpha
        sector = self.r * self.r * theta / 2
        up = (self.TOP - self.R) / math.hypot(self.TOP - self.R, self.H)
        dc = self.r / math.sin(alpha / 2)
        bis_x = (1 + up) / math.hypot(1 + up, math.sqrt(1 - up * up))
        # Radial centroids from the corner: the kite's (its four corners: 0, t, centre, t up)
        kite_x = (t + t * up + 2 * dc * bis_x) / 6
        sector_x = dc * bis_x - 4 * self.r * math.sin(theta / 2) / (3 * theta) * bis_x
        area = kite - sector
        centroid = (kite_x * kite - sector_x * sector) / area
        return area * 2 * math.pi * (self.R + centroid)

    def testOneConeIsPappus(self):
        body, feet = self.base([20])
        result = body.makeFillet(self.r, feet)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume - body.Volume, self.pappus(), delta=1e-6 * body.Volume)

    def testOverlappingFillsAreTheirUnion(self):
        centres = [15.0, 15.0 + 2 * self.R + 1.8]
        _, _, t = self.fill(0)
        self.assertTrue(t < 1.8 < 2 * t)
        body, feet = self.base(centres)
        result = body.makeFillet(self.r, feet)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        fills = [self.fill(x)[0] for x in centres]
        union = fills[0].fuse(fills[1])
        self.assertLess(fills[0].common(fills[1]).Volume, union.Volume)
        self.assertGreater(fills[0].common(fills[1]).Volume, 1e-3)
        self.assertAlmostEqual(result.Volume - body.Volume, union.Volume, delta=1e-6 * body.Volume)
        # The fills only: nothing of the body removed, nothing added beyond them
        self.assertLess(body.cut(result).Volume, 1e-7)
        self.assertLess(result.cut(body.fuse(union)).Volume, 1e-6)

    def testFillsReachingTheOtherFootAreRefused(self):
        # Feet 1.0 apart, nearer than a fill's reach (1.236): not known from Onshape (review of
        # fix935 r1, T2b), refused as before
        _, _, t = self.fill(0)
        self.assertTrue(1.0 < t)
        body, feet = self.base([15.0, 15.0 + 2 * self.R + 1.0])
        with self.assertRaises(Exception):
            body.makeFillet(self.r, feet)

    def testOverlappingCylinderFillsAreRefused(self):
        # Two bosses (cylinders) whose foot rounds overlap: not known from Onshape (T2a), refused
        # as before
        plate = Part.makeBox(40, 20, self.T)
        bosses = [Part.makeCylinder(self.R, self.H, V(x, 10, self.T)) for x in (15.0, 26.0)]
        body = plate.fuse(bosses).removeSplitter()
        feet = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomCircle"
            and abs(e.Curve.Radius - self.R) < 1e-9
            and abs(e.BoundBox.ZMax - self.T) < 1e-9
        ]
        self.assertEqual(len(feet), 2)
        with self.assertRaises(Exception):
            body.makeFillet(self.r, feet)


def mitre_fill_volume(r, R1=4.0, R2=5.0, span=60.0, lobes=4, steps=1200):
    """The fill the 16 foot rounds add to lobed_plate(), by geometry (ops#941,
    notes/fillet-corner-mitre-941.md sections 2 and 8): the lines' and arcs' fills in closed form, and
    each corner's piece by the plan integral of its height. Behind an inner arc's wall the piece is
    the line's round alone."""

    def f(e):  # the round's height at the distance e from its wall
        return r - math.sqrt(max(0.0, r * r - (r - e) ** 2))

    section = r * r * (1 - math.pi / 4)
    centroid = r * (10 - 3 * math.pi) / (12 - 3 * math.pi)
    a = math.radians(span)
    line = section * (R2 - R1)
    outer = section * (R2 + centroid) * a
    inner = section * (R1 - centroid) * a

    def corner(R, inside):
        total = 0.0
        hy = r / steps
        for i in range(steps):
            y = (i + 0.5) * hy
            x0, x1 = (math.sqrt(max(0.0, (R - r) ** 2 - y * y)), R) if inside else (R, math.sqrt((R + r) ** 2 - y * y))
            hx = (x1 - x0) / steps
            for j in range(steps):
                rho = math.hypot(x0 + (j + 0.5) * hx, y)
                if inside:
                    h = f(y) if rho > R else (min(f(y), f(R - rho)) if rho >= R - r else 0.0)
                else:
                    h = min(f(y), f(rho - R)) if rho >= R else 0.0
                total += h * hx * hy
        return total

    return lobes * (2 * line + outer + inner + 2 * corner(R2, False) + 2 * corner(R1, True))


class MitreCornerTest(unittest.TestCase):
    """A line's and an arc's concave rounds meeting in a mitre at the lobes' corners (ops#941): the
    exact construction builds the mitre where OCCT's result is invalid or its mitre is off, in its
    narrow bands of radius. Onshape's corner is that mitre, the fill behind an inner arc's wall
    included (oracle941: +16 faces, +32 edges, +16 vertices; dV +3.703358 at r 0.588). Expected by
    geometry: 16 new faces (8 cylinders, 8 tori), 16 mitre edges on both rounds, each foot on the
    plate at radius 5 + r (4 - r) and asin(r / (5 + r)) (asin(r / (4 - r))) past its arc's end."""

    setUp = InvalidDressUpTest.setUp
    tearDown = InvalidDressUpTest.tearDown

    def checkMitre(self, fillet, base, radius, onRounds):
        shape = fillet.Shape
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertTrue(shape.isValid())
        self.assertEqual(
            (len(shape.Faces) - len(base.Faces), len(shape.Edges) - len(base.Edges),
             len(shape.Vertexes) - len(base.Vertexes)),
            (16, 32, 16),
        )
        mitres = [e for e in shape.Edges if type(e.Curve).__name__ not in ("Line", "Circle")]
        self.assertEqual(len(mitres), 16)
        off = 0.0
        feet = []
        for e in mitres:
            faces = shape.ancestorsOfType(e, Part.Face)
            self.assertEqual(sorted(type(f.Surface).__name__ for f in faces), ["Cylinder", "Toroid"])
            step = (e.LastParameter - e.FirstParameter) / 20
            for k in range(21):
                point = e.valueAt(e.FirstParameter + k * step)
                off = max(off, max(off_surface(f.Surface, point) for f in faces))
            feet.append(min(e.Vertexes, key=lambda v: v.Z))
        self.assertLess(off, onRounds, radius)
        # each foot on the plate, at its arc's radius plus or minus r, past the arc's end by the angle
        for foot in feet:
            self.assertAlmostEqual(foot.Z, 0.0, delta=1e-6)
            rho = math.hypot(foot.X, foot.Y)
            outer = rho > 4.5
            self.assertAlmostEqual(rho, 5 + radius if outer else 4 - radius, delta=1e-5)
            angle = math.degrees(math.atan2(foot.Y, foot.X)) % 90.0
            past = min(abs(angle - 15.0), abs(angle - 75.0))
            expected = math.degrees(math.asin(radius / (5 + radius) if outer else radius / (4 - radius)))
            self.assertAlmostEqual(past, expected, delta=1e-4)
        self.assertAlmostEqual(shape.Volume - base.Volume, mitre_fill_volume(radius), delta=1e-4)

    def testBandRadiiBuildTheExactMitre(self):
        # 0.588, 0.586, 0.589, 0.419: inside OCCT's bands (invalid, cut short, or off its rounds);
        # 0.55: a control, OCCT's result. 0.419 on the noisy base: OCCT's result is valid, off its
        # rounds by 5.4e-4 r with its ends on their vertices (one within its edge's tolerance), under
        # the visible floor: it stands on every platform, within that floor (fix941 b: a floor among
        # the tolerance gaps asked on Windows and not on macOS)
        for noise in (True, False):
            base = lobed_plate(noise)
            for radius in (0.588, 0.586, 0.589, 0.419, 0.55):
                with self.subTest(radius=radius, noise=noise):
                    fillet = filleted_in_a_body(self.doc, base, lobe_feet, radius)
                    below = noise and radius == 0.419
                    self.checkMitre(
                        fillet, base, radius, MITRE_VISIBLE_FLOOR * radius if below else MITRE_ON_ROUNDS
                    )

    def testRadiusEditKeepsTheNamesAndPicks(self):
        # names and counts equal OCCT's good result (r 0.55) at a band's radius (the construction),
        # and a later feature's picks of a round face and a mitre edge follow the edits
        base = lobed_plate()
        fillet = filleted_in_a_body(self.doc, base, lobe_feet, 0.55)
        shape = fillet.Shape
        face = next(i for i, f in enumerate(shape.Faces, 1) if type(f.Surface).__name__ == "Toroid")
        edge = next(i for i, e in enumerate(shape.Edges, 1) if type(e.Curve).__name__ not in ("Line", "Circle"))
        body = fillet.getParentGeoFeatureGroup()
        binder = body.newObject("PartDesign::SubShapeBinder", "Picks")
        binder.Support = [(fillet, ("Face%d" % face, "Edge%d" % edge))]
        self.doc.recompute()
        names = set(shape.ElementMap)
        for radius in (0.588, 0.55):
            with self.subTest(radius=radius):
                fillet.Radius = radius
                self.doc.recompute()
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertEqual(set(fillet.Shape.ElementMap), names)
                self.assertTrue(binder.isValid(), binder.getStatusString())
                picked = binder.Shape
                self.assertEqual([type(f.Surface).__name__ for f in picked.Faces], ["Toroid"])
                self.assertEqual(len(picked.Edges) - len(picked.Faces[0].Edges), 1)
                self.assertAlmostEqual(picked.Faces[0].Surface.MinorRadius, radius, delta=1e-9)

    def testBandRadiiAtOtherScales(self):
        # review pr941-r1, T1: at 600 mm and 4 m the construction left corner pieces as faces of
        # their own; whatever builds (OCCT's result or the construction's) has OCCT's and
        # Onshape's counts: one face, two edges and one vertex more per foot edge
        for scale in (33.3, 222.0):
            base = lobed_plate(False)
            base.scale(scale)

            def feet(shape, s=scale):
                return [
                    e
                    for e in shape.Edges
                    if abs(e.BoundBox.ZMin) < 1e-9 * s
                    and abs(e.BoundBox.ZMax) < 1e-9 * s
                    and all(
                        (4 - 1e-6) * s <= math.hypot(v.X, v.Y) <= (5 + 1e-6) * s for v in e.Vertexes
                    )
                ]

            self.assertEqual(len(feet(base)), 16)
            for radius in (0.586, 0.66):
                with self.subTest(scale=scale, radius=radius):
                    fillet = filleted_in_a_body(self.doc, base, feet, radius * scale)
                    self.assertTrue(fillet.isValid(), fillet.getStatusString())
                    shape = fillet.Shape
                    self.assertTrue(shape.isValid())
                    self.assertEqual(
                        (len(shape.Faces) - len(base.Faces), len(shape.Edges) - len(base.Edges),
                         len(shape.Vertexes) - len(base.Vertexes)),
                        (16, 32, 16),
                    )

    def testNoCornerPieceIsAFaceOfItsOwn(self):
        # review pr941-r1 (outer_round at 600 mm, r 0.419): where OCCT's result is invalid and the
        # construction at the limit builds the mitre, its pieces merge into the rounds or it
        # refuses. Each arc's round is one face, holding a point of its torus inside both corners'
        # pieces (half the foot's angle past the arc's end, 20 deg up its section), as OCCT's good
        # result and Onshape's (oracle941). Where nothing builds, the fillet fails, as on integration
        scale = 600.0 / 18.0
        for noise in (True, False):
            base = lobed_plate(noise)
            base.scale(scale)

            def feet(shape, s=scale):
                return [
                    e
                    for e in shape.Edges
                    if abs(e.BoundBox.ZMin) < 1e-9 * s
                    and abs(e.BoundBox.ZMax) < 1e-9 * s
                    and all(
                        (4 - 1e-6) * s <= math.hypot(v.X, v.Y) <= (5 + 1e-6) * s for v in e.Vertexes
                    )
                ]

            for radius in (0.419, 0.586, 0.66):
                with self.subTest(noise=noise, radius=radius):
                    r = radius * scale
                    fillet = filleted_in_a_body(self.doc, base, feet, r)
                    if not fillet.isValid():
                        self.assertIn("invalid", fillet.getStatusString())
                        continue
                    shape = fillet.Shape
                    self.assertTrue(shape.isValid())
                    self.assertEqual(
                        (len(shape.Faces) - len(base.Faces), len(shape.Edges) - len(base.Edges),
                         len(shape.Vertexes) - len(base.Vertexes)),
                        (16, 32, 16),
                    )
                    tol = 1e-5 * scale
                    phi = math.radians(20.0)
                    for a0 in (15.0, 105.0, 195.0, 285.0):
                        for R, inner in ((4.0 * scale, True), (5.0 * scale, False)):
                            foot = math.degrees(math.asin(r / (R - r) if inner else r / (R + r)))
                            rho = R - r + r * math.sin(phi) if inner else R + r - r * math.sin(phi)
                            z = r - r * math.cos(phi)

                            def at(angle):
                                a = math.radians(angle)
                                return V(rho * math.cos(a), rho * math.sin(a), z)

                            rounds = [f for f in shape.Faces if f.isInside(at(a0 + 30.0), tol, True)]
                            self.assertEqual(len(rounds), 1, (a0, R))
                            for angle in (a0 - foot / 2, a0 + 60.0 + foot / 2):
                                self.assertTrue(rounds[0].isInside(at(angle), tol, True), (a0, R, angle))

    def testMixedSelectionKeepsOcctsResult(self):
        # the 16 edges and the plate's outer rim: not whole loops of mitre corners, so OCCT's result
        # (or fix 1's retry) stands, with no error
        def feetAndRim(shape):
            rim = [e for e in shape.Edges if abs(e.BoundBox.ZMax) < 1e-9 and e.BoundBox.XMax > 8.9]
            return lobe_feet(shape) + rim

        base = lobed_plate()
        for radius in (0.588, 0.55):
            with self.subTest(radius=radius):
                fillet = filleted_in_a_body(self.doc, base, feetAndRim, radius)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertTrue(fillet.Shape.isValid())


def off_surface(surface, point):
    """The distance of the point from a cylinder or a torus, in closed form (a trimmed face's
    distance would reach its boundary, the mitre edge itself)"""
    axis = surface.Axis
    rel = point - surface.Center
    h = rel.dot(axis)
    rho = (rel - axis * h).Length
    if type(surface).__name__ == "Cylinder":
        return abs(rho - surface.Radius)
    return abs(math.hypot(rho - surface.MajorRadius, h) - surface.MinorRadius)


class MitreAskTimeTest(unittest.TestCase):
    """ops#941 (skeptic 941b, 1): where OCCT's valid mitre is off, the construction is asked under
    its own time limit (GeometryOptionalLimit, CPU seconds), inside the feature's; past it, or where
    the feature's limit leaves less, OCCT's result stands with a warning, and the feature builds.
    r 0.42 on the exact base: OCCT's result is valid, its mitre off its rounds by about 7e-4."""

    RADIUS = 0.42
    PARAMS = "User parameter:BaseApp/Preferences/Mod/Part/General"

    def setUp(self):
        self.doc = FreeCAD.newDocument("MitreAskTimeTest")
        self.params = FreeCAD.ParamGet(self.PARAMS)
        self.had = {
            name: self.params.GetFloat(name, -12345.0)
            for name in ("GeometryOptionalLimit", "GeometryTimeLimit")
        }
        self.running = Part.kernelBudget()["abandonedRunning"]

    def tearDown(self):
        FreeCAD.closeDocument(self.doc.Name)
        for name, value in self.had.items():
            if value == -12345.0:
                self.params.RemFloat(name)
            else:
                self.params.SetFloat(name, value)
        # A construction stopped at its limit runs on, abandoned, on its own copies
        deadline = time.time() + 400
        while Part.kernelBudget()["abandonedRunning"] > self.running and time.time() < deadline:
            time.sleep(0.1)

    def mitreOff(self):
        fillet = filleted_in_a_body(self.doc, lobed_plate(False), lobe_feet, self.RADIUS)
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        shape = fillet.Shape
        self.assertTrue(shape.isValid())
        off = 0.0
        for e in shape.Edges:
            if type(e.Curve).__name__ in ("Line", "Circle"):
                continue
            faces = shape.ancestorsOfType(e, Part.Face)
            step = (e.LastParameter - e.FirstParameter) / 8
            for k in range(9):
                point = e.valueAt(e.FirstParameter + k * step)
                off = max(off, max(off_surface(f.Surface, point) for f in faces))
        return off

    def testTheConstructionWithinItsLimit(self):
        self.assertLess(self.mitreOff(), 1e-5)

    def testItsOwnLimitKeepsOcctsResult(self):
        # 0.05 s of CPU: the construction (about 2 s) is stopped
        self.params.SetFloat("GeometryOptionalLimit", 0.05)
        self.assertGreater(self.mitreOff(), 1e-4)

    def testTheFeaturesLimitLeftKeepsOcctsResult(self):
        # A feature's limit of 20 s leaves less than the ask's 30: it is not started
        self.params.SetFloat("GeometryTimeLimit", 20.0)
        self.assertGreater(self.mitreOff(), 1e-4)


# How far the construction's mitre edges may lie off their rounds (ops#941): the Boolean's
# intersection curve of the cylinder and the torus is an approximation (measured: work notes)
MITRE_ON_ROUNDS = 1e-4
# The visible floor on OCCT's mitre, per unit of radius (mitreAsks(), ops#941 section 4): below it
# OCCT's result stands
MITRE_VISIBLE_FLOOR = 1e-3


class ChamferRunThroughTest(unittest.TestCase):
    """ops#936: a chamfer of a straight edge between two planes whose both ends lie on cylinders,
    wide enough that its strip covers its end face whole (Test_Tube_Feeder #4, Test Tube Feeder
    #45). Onshape's result is the body less the plain wedge run on along the edge's line through
    the whole part: no face and no edge more; on a half tube the wedge crosses the bore and cuts
    the far leg too. Designed: a half cylinder (R 10, length 30) whose half disc's diameter is
    chamfered by R, and a half tube (r 6, R 10) whose end edge across one leg is chamfered by R.
    Removed (the wedge y >= 0, z >= 0, y + z <= R over the half disc or ring in z = 0):
    pi R^3 / 2 - 2 R^3 / 3 and pi R (R^2 - r^2) / 2 - 2 (R^3 - r^3) / 3"""

    R, r, L = 10.0, 6.0, 30.0

    def half(self, shape):
        """The half y >= 0, the flat one face (a 180 degree cylinder has two, split at its axis)"""
        box = Part.makeBox(2 * self.R + 2, self.R + 1, self.L, V(-self.R - 1, 0, 0))
        return shape.common(box).removeSplitter()

    def half_cylinder(self):
        return self.half(Part.makeCylinder(self.R, self.L))

    def half_tube(self):
        tube = Part.makeCylinder(self.R, self.L).cut(Part.makeCylinder(self.r, self.L + 2, V(0, 0, -1)))
        return self.half(tube)

    def end_edges(self, body):
        return [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and e.BoundBox.ZMax < 1e-9
            and e.BoundBox.YMax < 1e-9
        ]

    def wedge(self, width):
        """The plain wedge along the x axis, run on past the part"""
        section = Part.Face(
            Part.makePolygon([V(-50, 0, 0), V(-50, width, 0), V(-50, 0, width), V(-50, 0, 0)])
        )
        return section.extrude(V(100, 0, 0))

    def check(self, body, edge, removed):
        result = body.makeChamfer(self.R, [edge])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(body.Volume - result.Volume, removed, delta=1e-6 * body.Volume)
        expected = body.cut(self.wedge(self.R))
        self.assertLess(result.cut(expected).Volume + expected.cut(result).Volume, 1e-6)
        # Onshape: no face and no edge more. Here one edge more: the ellipse on the cylinder is split
        # where the chamfer's plane leaves the covered face's rim at a point (debt, ops#936)
        self.assertEqual(len(result.Faces), len(body.Faces))
        self.assertEqual(len(result.Edges), len(body.Edges) + 1)
        return result

    def testHalfCylinderFlatEdge(self):
        body = self.half_cylinder()
        edges = self.end_edges(body)
        self.assertEqual(len(edges), 1)
        R = self.R
        self.check(body, edges[0], math.pi * R**3 / 2 - 2 * R**3 / 3)

    def testHalfTubeWedgeCrossesTheBore(self):
        body = self.half_tube()
        edges = [e for e in self.end_edges(body) if e.BoundBox.XMin > 0]
        self.assertEqual(len(edges), 1)
        R, r = self.R, self.r
        result = self.check(body, edges[0], math.pi * R * (R * R - r * r) / 2 - 2 * (R**3 - r**3) / 3)
        # The far leg is cut too
        far = Part.makeBox(R, R, self.L, V(-R, 0, 0))
        self.assertGreater(body.common(far).Volume - result.common(far).Volume, 1.0)

    def testHalfTubePartChamfer(self):
        # Part::Chamfer builds what makeChamfer does: its lost-material check doesn't refuse the
        # far leg's cut (review r1, T1)
        body = self.half_tube()
        edge = [e for e in self.end_edges(body) if e.BoundBox.XMin > 0][0]
        doc = FreeCAD.newDocument("ChamferRunThrough")
        try:
            base = doc.addObject("Part::Feature", "Base")
            base.Shape = body
            feature = doc.addObject("Part::Chamfer", "Chamfer")
            feature.Base = base
            index = next(i for i, e in enumerate(body.Edges, 1) if e.isSame(edge))
            feature.Edges = [(index, self.R, self.R)]
            doc.recompute()
            self.assertTrue(feature.isValid(), feature.getStatusString())
            expected = body.cut(self.wedge(self.R))
            result = feature.Shape
            self.assertTrue(result.isValid())
            self.assertLess(result.cut(expected).Volume + expected.cut(result).Volume, 1e-6)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testHalfTubeNarrowStripKeepsTheFarLeg(self):
        # Width 5 < r: the strip on the half ring is in two pieces; not measured in Onshape. OCCT
        # builds it or the dress-up refuses; the far leg is never cut
        body = self.half_tube()
        edge = [e for e in self.end_edges(body) if e.BoundBox.XMin > 0][0]
        try:
            result = body.makeChamfer(5.0, [edge])
        except Exception:
            return
        far = Part.makeBox(self.R, self.R, self.L, V(-self.R, 0, 0))
        self.assertAlmostEqual(result.common(far).Volume, body.common(far).Volume, delta=1e-6)

    def testEdgeBetweenTwoHolesKeepsTheRest(self):
        # The top front edge of a 40 x 20 x 10 block crossed by two vertical holes of radius 2 at
        # x 10 and 30; its piece between them chamfered 3: the wedge run on would chamfer the
        # edge's collinear pieces to the block's ends too, which Onshape is not known to do
        # (skeptic of the design, finding 2). Refused, or OCCT's own; the outer pieces stay sharp
        block = Part.makeBox(40, 20, 10)
        for x in (10, 30):
            block = block.cut(Part.makeCylinder(2, 12, V(x, 0, -1)))
        block = block.removeSplitter()
        edges = [
            e
            for e in block.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and e.BoundBox.YMax < 1e-9
            and e.BoundBox.ZMin > 10 - 1e-9
            and 11 < e.BoundBox.XMin < 13
        ]
        self.assertEqual(len(edges), 1)
        try:
            result = block.makeChamfer(3.0, edges)
        except Exception:
            return
        ends = Part.makeBox(7, 20, 10).fuse(Part.makeBox(7, 20, 10, V(33, 0, 0)))
        self.assertAlmostEqual(result.common(ends).Volume, block.common(ends).Volume, delta=1e-6)


class ChamferSurfaceEndTest(unittest.TestCase):
    """ops#1009 (Old Pheidole dugasi #9): a chamfer of straight edges between planes that end on
    faces that are not planes, where the wedge run on through the part (ops#936) refuses: a chain,
    an edge with one plane end. Each such end is bounded by its face's surface, as a round's, and
    kept only where nothing of the result lies in the wedge run on past it, where the run-on reading
    (ops#936) and the picked-wall one (oracle HT2) are the same solid. Designed: a plate 80 x 40 x 2
    (z -2 to 0); a ridge on it to x 50 of trapezoid section (foot y -3 to 3, top y -1 to 1, height
    2); a bar 2 high over the ridge's start (y -3 to 3), cut at its +x end by a vertical cylinder of
    radius sqrt(409) about (-20, 0), which passes through (0, +-3). Each case's expected volume in
    closed form: L(w, b, r, k) is the integral over y in [b - w, b] of (y - b + w) (sqrt(r^2 - y^2) + k),
    the volume of a 45 degree chamfer wedge of width w between a plane x = const and the cylinder's
    surface (the skeptic's cases, ops#1009)"""

    S409 = math.sqrt(409)
    REFUSAL = "a chamfer's end face that is not a plane"

    @staticmethod
    def L(w, b, r, k, sign=1):
        def F(y):
            return y / 2 * math.sqrt(r * r - y * y) + r * r / 2 * math.asin(y / r)

        def G(y):
            return -((r * r - y * y) ** 1.5) / 3

        a = b - w
        return sign * (G(b) - G(a) - a * (F(b) - F(a))) + k * w * w / 2

    @staticmethod
    def plate():
        return Part.makeBox(80, 40, 2, V(-30, -20, -2))

    @staticmethod
    def ridge(top=1.0):
        points = [V(-5, -3, 0), V(-5, 3, 0), V(-5, top, 2), V(-5, -top, 2), V(-5, -3, 0)]
        return Part.Face(Part.makePolygon(points)).extrude(V(55, 0, 0))

    def end(self, cx=-20.0, turn=180):
        """The vertical cylinder of radius sqrt(409) about (cx, 0), its seam turned away"""
        c = Part.makeCylinder(self.S409, 2, V(cx, 0, 0))
        c.rotate(V(cx, 0, 0), V(0, 0, 1), turn)
        return c

    @staticmethod
    def bar(x0=-8.0, x1=6.0):
        return Part.makeBox(x1 - x0, 6, 2, V(x0, -3, 0))

    @staticmethod
    def xline(shape, y, z):
        return [
            e
            for e in shape.Edges
            if isinstance(e.Curve, Part.Line)
            and abs(e.tangentAt(e.FirstParameter).x) > 0.99
            and abs(e.CenterOfMass.y - y) < 1e-7
            and abs(e.CenterOfMass.z - z) < 1e-7
        ]

    def tongue(self):
        """The bar with a half disc of radius 3 at x -8, over the ridge; its top chain (line, half
        circle, line) ends on the cylinder at both free ends (the repro of work/rc1009/repro.py)"""
        bar = self.bar().fuse(Part.makeCylinder(3, 2, V(-8, 0, 0)))
        shape = self.plate().fuse(self.ridge()).fuse(bar.common(self.end())).removeSplitter()
        chain = [
            e
            for e in shape.Edges
            if e.BoundBox.ZMin > 2 - 1e-7
            and (
                (isinstance(e.Curve, Part.Line) and abs(abs(e.CenterOfMass.y) - 3) < 1e-7
                 and e.BoundBox.XMax < 1e-7)
                or (isinstance(e.Curve, Part.Circle) and abs(e.Curve.Radius - 3) < 1e-7)
            )
        ]
        return shape, chain

    def built(self, shape, edges, removed, size=2.0, size2=None):
        result = shape.makeChamfer(size, size if size2 is None else size2, edges)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(shape.Volume - result.Volume, removed, delta=1e-6 * shape.Volume)
        return result

    def refused(self, shape, edges, size=2.0):
        with self.assertRaises(Exception) as caught:
            shape.makeChamfer(size, size, edges)
        self.assertIn(self.REFUSAL, str(caught.exception))

    def testChainEndsOnCylindersAtTheWallsHeight(self):
        # The studio's case: OCCT is not done at the walls' height. Onshape consumes both end
        # patches and the walls, and each chamfer plane is one face with the ridge's side:
        # 6400 + 8 * 58 + 13 pi / 3, 10 faces (a cone, 9 planes)
        shape, chain = self.tongue()
        self.assertEqual(len(chain), 3)
        expected = 6400 + 8 * 58 + 13 * math.pi / 3
        for edges in (chain, chain[::-1]):
            result = self.built(shape, edges, shape.Volume - expected)
            self.assertAlmostEqual(result.Volume, expected, delta=1e-6 * expected)
            self.assertEqual(len(result.removeSplitter().Faces), 10)
        # Below the limit, OCCT's own, as before: the ridge's section and half a frustum less
        for w in (1.0, 1.9):
            removed = 2 * self.L(w, 3, self.S409, -12) + math.pi * (3 - w / 3) * w * w / 2
            self.built(shape, chain, removed, w)

    def testChainPartChamfer(self):
        # Part::Chamfer builds what makeChamfer does (its lost-material check passes)
        shape, chain = self.tongue()
        doc = FreeCAD.newDocument("ChamferSurfaceEnd")
        try:
            base = doc.addObject("Part::Feature", "Base")
            base.Shape = shape
            feature = doc.addObject("Part::Chamfer", "Chamfer")
            feature.Base = base
            feature.Edges = [
                (next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(edge)), 2.0, 2.0)
                for edge in chain
            ]
            doc.recompute()
            self.assertTrue(feature.isValid(), feature.getStatusString())
            expected = 6400 + 8 * 58 + 13 * math.pi / 3
            self.assertAlmostEqual(feature.Shape.Volume, expected, delta=1e-6 * expected)
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testOnePlaneEndOneCurvedEnd(self):
        # The bar's edge y 3, z 2 from its plane end at x -8 to the cylinder: the wedge refuses a
        # plane end; nothing lies in the run-on past the cylinder (the ridge's slope is the chamfer's
        # plane, or below it at a top of 0.95)
        for top in (1.0, 0.95):
            shape = self.plate().fuse(self.ridge(top)).fuse(self.bar().common(self.end()))
            shape = shape.removeSplitter()
            edges = self.xline(shape, 3, 2)
            self.assertEqual(len(edges), 1)
            self.built(shape, edges, self.L(2, 3, self.S409, -12))
        # Two distances, 2 on the wall and 1 on the top: the asymmetric wedge, 2 L(1, 3, ., -12)
        shape = self.plate().fuse(self.ridge()).fuse(self.bar().common(self.end())).removeSplitter()
        self.built(shape, self.xline(shape, 3, 2), 2 * self.L(1, 3, self.S409, -12), 2.0, 1.0)

    def testConcaveEnd(self):
        # The bar cut at +x by the cylinder about (20, 0): its end leans back over the edge
        shape = self.plate().fuse(self.ridge()).fuse(self.bar().cut(self.end(20.0, 0)))
        shape = shape.removeSplitter()
        self.built(shape, self.xline(shape, 3, 2), self.L(2, 3, self.S409, 28, -1))

    def testCollinearEdgesAcrossANotch(self):
        # A bar x -8 to 8 notched by a cylinder of radius 5.5 about (0, 6): both pieces of its edge
        # y 3, z 2 picked, each run-on emptied by the other's tool. One piece alone: the run-on
        # crosses the notch into the other piece, refused
        bar = self.bar(-8, 8).cut(Part.makeCylinder(5.5, 2, V(0, 6, 0)))
        shape = self.plate().fuse(bar).removeSplitter()
        edges = self.xline(shape, 3, 2)
        self.assertEqual(len(edges), 2)
        r = 5.5

        def F(y):
            return y / 2 * math.sqrt(r * r - y * y) + r * r / 2 * math.asin(y / r)

        def G(y):
            return -((r * r - y * y) ** 1.5) / 3

        self.built(shape, edges, 2 * (16 - (5 * (F(5) - F(3)) - (G(5) - G(3)))))
        self.refused(shape, [e for e in edges if e.CenterOfMass.x < 0])

    def testMaterialInTheRunOnIsRefused(self):
        # A block on the edge's line 44 mm on past the cylinder: the run-on reading would cut it
        shape = self.plate().fuse(self.bar().common(self.end()))
        shape = shape.fuse(Part.makeBox(6, 6, 2, V(44, 0, 0))).removeSplitter()
        self.refused(shape, self.xline(shape, 3, 2))
        # The ridge a little wider than the chamfer's plane: a sliver in the run-on
        shape = self.plate().fuse(self.ridge(1.05)).fuse(self.bar().common(self.end()))
        shape = shape.removeSplitter()
        self.refused(shape, self.xline(shape, 3, 2))
        # An end against a post (a curved wall the edge runs into)
        shape = self.plate().fuse(self.bar(-8, 4)).fuse(Part.makeCylinder(4, 5, V(4, 0, 0)))
        shape = shape.removeSplitter()
        self.refused(shape, self.xline(shape, 3, 2))

    def testMaterialInTheRunOnOfALargePartRefused(self):
        # The block on the edge's line on a plate 600 x 400 x 100: the check is against the run-on
        # wedge, not the part, whose 1e-6 would pass the block's 12 mm3 (review r1, R1-A). With
        # nothing in the run-on the large part builds
        big = Part.makeBox(600, 400, 100, V(-300, -200, -100))
        clear = big.fuse(self.bar().common(self.end())).removeSplitter()
        self.built(clear, self.xline(clear, 3, 2), self.L(2, 3, self.S409, -12))
        shape = big.fuse(self.bar().common(self.end()))
        shape = shape.fuse(Part.makeBox(6, 6, 2, V(44, 0, 0))).removeSplitter()
        self.refused(shape, self.xline(shape, 3, 2))

    def testMaterialBetweenARecedingEndSurfaceAndTheVertexRefused(self):
        # The bar x -8 to 1 cut by a hole of radius 3.5 about (sqrt(3.25), 0), through (0, +-3):
        # the end surface recedes behind the vertex's plane over the section, and the tool stops at
        # it. Alone it builds (both readings the same); a post in the hole, inside the plain wedge
        # between the surface and the vertex's plane, is refused (review r1, R1-B)
        cx = math.sqrt(3.25)
        bar = self.bar(-8, 1.0).cut(Part.makeCylinder(3.5, 2, V(cx, 0, 0)))
        shape = self.plate().fuse(bar).removeSplitter()
        edges = self.xline(shape, 3, 2)
        self.assertEqual(len(edges), 1)
        result = shape.makeChamfer(2.0, 2.0, edges)
        self.assertTrue(result.isValid())
        # Removed: the integral over y in [1, 3] of (y - 1) (cx - sqrt(12.25 - y^2) + 8), by the
        # closed forms of L with the circle about x = cx
        r = 3.5

        def F(y):
            return y / 2 * math.sqrt(r * r - y * y) + r * r / 2 * math.asin(y / r)

        def G(y):
            return -((r * r - y * y) ** 1.5) / 3

        removed = -(G(3) - G(1) - (F(3) - F(1))) + (cx + 8) * 2
        self.assertAlmostEqual(shape.Volume - result.Volume, removed, delta=1e-6 * shape.Volume)
        post = Part.makeBox(0.9, 0.8, 2, V(cx - 2.8, 1.2, 0))
        shape = self.plate().fuse(bar).fuse(post).removeSplitter()
        self.refused(shape, self.xline(shape, 3, 2))

    def testConcaveEdgeStaysRefused(self):
        # The bar's foot edge on the plate, filled at the walls' height and ending on the cylinder:
        # a fill ended on an end surface is not known from Onshape (review r1, trace 3)
        shape = self.plate().fuse(self.bar().common(self.end())).removeSplitter()
        self.refused(shape, self.xline(shape, 3, 0))

    def testArcsAndRuledEdgesStayRefused(self):
        # An arc ending on the cylinder, and a straight edge beside a cylinder: not opened
        shape = self.plate().fuse(Part.makeCylinder(3, 2).common(self.end())).removeSplitter()
        arcs = [
            e
            for e in shape.Edges
            if isinstance(e.Curve, Part.Circle)
            and abs(e.Curve.Radius - 3) < 1e-7
            and abs(e.valueAt((e.FirstParameter + e.LastParameter) / 2).z - 2) < 1e-7
        ]
        self.refused(shape, arcs)
        half = Part.makeCylinder(3, 14, V(-8, 0, 0), V(1, 0, 0)).common(self.bar())
        shape = self.plate().fuse(half.common(self.end())).removeSplitter()
        self.refused(shape, self.xline(shape, math.sqrt(5), 2), 2.5)


class WallOnASplitFloorTest(unittest.TestCase):
    """ops#938 (Heat Wire Clip #10, Wall Fillet 1): a wall's two end edges rounded just past half
    its width, so the two rounds overlap and its end face vanishes, where one edge's foot is a
    vertex of 6 edges: the floor is a step's top in three quadrants about it, whose pieces on
    either side of the wall touch only there, and the step's concave corner runs on below it. The
    tool is bounded by the floor's plane as on a floor of one face: the result above it is the
    wall less the union of the two corner tools. Designed: the wall 3.9375 wide and 5 high on a
    step 3 high, r 2"""

    w, r, h, top = 3.9375, 2.0, 5.0, 3.0

    def body(self):
        step = Part.makeBox(20, 20, self.top, V(0, 0, 0)).fuse(
            [Part.makeBox(20, 20, self.top, V(-20, -20, 0)), Part.makeBox(20, 20, self.top, V(0, -20, 0))]
        )
        return step.fuse(Part.makeBox(self.w, 20, self.h, V(0, -20, self.top))).removeSplitter()

    def ends(self, body):
        return [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.YMax) < 1e-9
            and abs(e.BoundBox.YMin) < 1e-9
            and e.BoundBox.ZMin > self.top - 1e-9
            and e.BoundBox.ZLength > 1
        ]

    def removed(self):
        """The two corner tools' union, times the height: each r^2 (1 - pi / 4), less their overlap
        where both reach, x in [w - r, r] between the arcs and the end face"""
        r, w = self.r, self.w
        arc = lambda c: lambda x: -r + math.sqrt(r * r - (x - c) ** 2)
        a, b = arc(r), arc(w - r)
        overlap = gauss_legendre(lambda x: -max(a(x), b(x)), w - r, r)
        return self.h * (2 * r * r * (1 - math.pi / 4) - overlap)

    def testSixEdgeFoot(self):
        body = self.body()
        ends = self.ends(body)
        self.assertEqual(len(ends), 2)
        foot = [v for v in ends[0].Vertexes + ends[1].Vertexes if (v.Point - V(0, 0, self.top)).Length < 1e-9]
        self.assertEqual(len(foot), 1)
        self.assertEqual(sum(1 for e in body.Edges if any(q.isSame(foot[0]) for q in e.Vertexes)), 6)
        result = body.makeFillet(self.r, ends)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(body.Volume - result.Volume, self.removed(), delta=1e-6 * body.Volume)
        # Nothing below the floor changes
        below = Part.makeBox(60, 60, self.top, V(-30, -30, 0))
        self.assertAlmostEqual(result.common(below).Volume, body.common(below).Volume, delta=1e-7)

    def testConcaveFootStaysRefused(self):
        # A wall's concave corner (an L) whose foot is a vertex of 6 edges on a floor notched in a
        # V under it: the fill reaches behind the floor's plane, so the fold does not apply (review
        # of fix935 2 r1, T2). Refused, or OCCT's own; never folded
        floor = Part.makeBox(40, 40, self.top, V(-20, -20, 0))
        notch = Part.Face(Part.makePolygon([V(0, 0, -1), V(-20, 8, -1), V(-20, -8, -1), V(0, 0, -1)]))
        floor = floor.cut(notch.extrude(V(0, 0, self.top + 2)))
        wall = Part.makeBox(10, 2, 5, V(0, 0, self.top)).fuse(Part.makeBox(2, 10, 5, V(0, 0, self.top)))
        body = floor.fuse(wall).removeSplitter()
        corner = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and (e.BoundBox.Center - V(2, 2, self.top + 2.5)).Length < 1e-6
        ]
        self.assertEqual(len(corner), 1)
        try:
            result = body.makeFillet(1.0, corner)
        except Exception:
            return
        self.assertTrue(result.isValid())


class PinchedVertexTest(unittest.TestCase):
    """ops#953: a fillet or chamfer edge ending at a vertex of 5 faces where one other face (a floor
    that touches itself there) holds both edges the round's end lands on: OCCT 8.0.1's builder reads
    an edge it never set and the process ended (notes/fillet-pinched-vertex-953.md). The guard sends
    it to the exact construction alone, or to an error naming the vertex. Designed model: the floor
    (an L prism 40 x 40 x 3 about the origin, the quadrant x < 0, y > 0 empty) and a wall 4 wide, 5
    high and 18 deep standing on it at x 0..4, leaning by `lean` in y over its height. The wall's
    foot touches the floor's reflex corner at (0, 0, 3) only, so the fuse leaves the floor's top as
    one face whose two wires meet there. The floor was three boxes joined by removeSplitter(),
    which since ops#1334 refuses that self-touching merge: the model no longer depends on refine."""

    TOP = 3.0

    def model(self, lean):
        corners = [(-20, -20), (20, -20), (20, 20), (0, 20), (0, 0), (-20, 0), (-20, -20)]
        step = Part.Face(Part.makePolygon([V(x, y, 0) for x, y in corners])).extrude(V(0, 0, self.TOP))
        profile = Part.Face(
            Part.makePolygon(
                [V(0, 0, self.TOP), V(4, 0, self.TOP), V(4, lean, self.TOP + 5), V(0, lean, self.TOP + 5), V(0, 0, self.TOP)]
            )
        )
        body = step.fuse(profile.extrude(V(0, -18, 0)))
        corner = V(0, 0, self.TOP)
        floor = [f for f in body.Faces if abs(f.BoundBox.ZMax - self.TOP) < 1e-9 and f.BoundBox.ZLength < 1e-9]
        self.assertEqual([len(f.Wires) for f in floor], [2])
        self.assertEqual(len([f for f in body.Faces if f.isInside(corner, 1e-9, True)]), 5)
        return body

    def edge(self, body, x):
        # The wall's front edge at x, from its foot (0 or 4, 0, 3) up
        found = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and e.BoundBox.XLength < 1e-9
            and abs(e.BoundBox.XMin - x) < 1e-9
            and abs(e.BoundBox.YMax) < 1e-9
            and abs(e.BoundBox.ZMin - self.TOP) < 1e-9
            and e.BoundBox.ZLength > 4.9
        ]
        self.assertEqual(len(found), 1)
        return found[0]

    def testUprightWallIsTheClosedForm(self):
        # The round along the wall's convex vertical edge, 5 high, where two faces meet square removes
        # (1 - pi / 4) r^2 5
        body = self.model(0.0)
        result = body.makeFillet(1.0, [self.edge(body, 0.0)])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(body.Volume - result.Volume, (1 - math.pi / 4) * 5, delta=1e-6)

    def testLeaningWallIsItsMirrorEdge(self):
        # The wall is its own mirror in x = 2 and the round touches only the wall and the floor's
        # plane: the pinched edge at x 0 removes what the plain edge at x 4 removes (OCCT's, unguarded)
        body = self.model(-2.0)
        pinched = body.makeFillet(1.0, [self.edge(body, 0.0)])
        plain = body.makeFillet(1.0, [self.edge(body, 4.0)])
        self.assertTrue(pinched.isValid())
        self.assertEqual(len(pinched.Faces), len(plain.Faces))
        self.assertAlmostEqual(pinched.Volume - body.Volume, plain.Volume - body.Volume, delta=1e-6)
        self.assertGreater(body.Volume - pinched.Volume, 1.0)

    def testChamferIsRefusedNamingTheVertex(self):
        # The construction refuses a vertex of 6 edges: an error, and the process goes on
        body = self.model(-2.0)
        with self.assertRaises(Exception) as caught:
            body.makeChamfer(1.0, [self.edge(body, 0.0)])
        self.assertIn("touches itself", str(caught.exception))
        self.assertIn("(0, 0, 3)", str(caught.exception))


class MixedCoverageTest(unittest.TestCase):
    """ops#952 (NS88 Labyrinth Fillet 3): one fillet selection mixing a full-round pair, which OCCT
    fails on and the exact construction builds, with a straight edge on an extruded ellipse, which
    the construction doesn't cover and OCCT builds alone. Each group builds alone, and the two one
    after the other build in either order; the selection as one fails both ways. Built as the
    covered group first, then the rest on its result, where the groups meet at no vertex and the
    rest changes the volume as on the base. Designed: a prism of height 10 whose profile is
    (-x0, 0), (30, 0), (30, 4), (x0, 4), an elliptical arc (centre (0, 2), semi-axes 10 and 6)
    back to (-x0, 4); R = 2 on the edges at (30, 0) and (30, 4), 2R apart (a full round), and on the
    concave edge at (x0, 4) between the plane y = 4 and the ellipse"""

    R, H, a, b, cy = 2.0, 10.0, 10.0, 6.0, 2.0

    def base(self, lx=30.0):
        top = 2 * self.R
        x0 = self.a * math.sqrt(1 - ((top - self.cy) / self.b) ** 2)
        t0 = math.atan2((top - self.cy) / self.b, x0 / self.a)
        arc = Part.ArcOfEllipse(Part.Ellipse(V(0, self.cy, 0), self.a, self.b), t0, math.pi - t0)
        points = [V(-x0, top, 0), V(-x0, 0, 0), V(lx, 0, 0), V(lx, top, 0), V(x0, top, 0)]
        lines = [Part.makeLine(points[i], points[i + 1]) for i in range(4)]
        face = Part.Face(Part.Wire(Part.__sortEdges__(lines + [arc.toShape()])))
        return face.extrude(V(0, 0, self.H)), x0

    def edge_at(self, shape, x, y):
        for e in shape.Edges:
            ps = [v.Point for v in e.Vertexes]
            if len(ps) == 2 and all(abs(p.x - x) < 1e-6 and abs(p.y - y) < 1e-6 for p in ps):
                return e
        raise RuntimeError("no vertical edge at (%g, %g)" % (x, y))

    def testMixedSelectionBuildsAsTheGroupsInTurn(self):
        body, x0 = self.base()
        R, top = self.R, 2 * self.R
        keys = [(30, 0), (30, top), (x0, top)]
        pair = body.makeFillet(R, [self.edge_at(body, *k) for k in keys[:2]])
        self.assertAlmostEqual(body.Volume - pair.Volume, 2 * (1 - math.pi / 4) * R * R * self.H, delta=1e-6)
        corner = body.makeFillet(R, [self.edge_at(body, *keys[2])]).Volume - body.Volume
        self.assertGreater(corner, 1.0)
        stepwise = pair.makeFillet(R, [self.edge_at(pair, *keys[2])])
        for order in (keys, keys[::-1]):
            result = body.makeFillet(R, [self.edge_at(body, *k) for k in order])
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            self.assertAlmostEqual(result.Volume - body.Volume, pair.Volume - body.Volume + corner, delta=1e-6)
            self.assertLess(result.cut(stepwise).Volume + stepwise.cut(result).Volume, 1e-6)

    def testOverlappingBandsStayRefused(self):
        # The plane y = 4 shortened until the pair's band (2 from x = lx) and the ellipse edge's
        # (its setback 1.022142 from x0) overlap by 1e-3: the pair then the edge builds, the edge
        # then the pair fails, so the order shows (review r1, T1). The selection fails as before
        body0, x0 = self.base()
        lx = x0 + 2 + 1.022142 - 1e-3
        body, _ = self.base(lx)
        top = 2 * self.R
        edges = [self.edge_at(body, lx, 0), self.edge_at(body, lx, top), self.edge_at(body, x0, top)]
        with self.assertRaises(Exception):
            body.makeFillet(self.R, edges)

    def testGroupsMeetingAtAVertexStayRefused(self):
        # The top edge along y = 4 (between two planes: covered) meets the ellipse's edge at
        # (x0, 4, 10): the groups' rounds meet there, so the order would show. The split doesn't
        # apply; the selection fails as before
        body, x0 = self.base()
        top = 2 * self.R
        along = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.YMin - top) < 1e-9
            and abs(e.BoundBox.YMax - top) < 1e-9
            and abs(e.BoundBox.ZMin - self.H) < 1e-9
        ]
        self.assertEqual(len(along), 1)
        edges = [self.edge_at(body, 30, 0), self.edge_at(body, 30, top), self.edge_at(body, x0, top)]
        with self.assertRaises(Exception):
            body.makeFillet(self.R, edges + along)

    def checkReflexGroups(self, d, posts):
        """ops#1114 B (NS88 Labyrinth #18): tall_d_pocket()'s floor, with a reflex corner with a
        circle in one loop (the D's), and elliptical posts' feet, which the construction doesn't
        cover, in other loops. The construction refused the whole pick for the ellipses; the loops
        are rounded as the corner's loop alone (the construction) and the feet alone (OCCT), one
        after the other. Both pick orders build the stepwise result"""
        body, floor = tall_d_pocket(d, posts)
        rim = [e for e in floor if e.Curve.TypeId != "Part::GeomEllipse"]
        feet = [e for e in floor if e.Curve.TypeId == "Part::GeomEllipse"]
        self.assertEqual((len(rim), len(feet)), (2, len(posts)))
        corner = body.makeFillet(2.0, rim)
        stepwise = corner.makeFillet(
            2.0,
            [
                e
                for e in corner.Edges
                if e.Curve.TypeId == "Part::GeomEllipse" and abs(e.BoundBox.ZMax - 3) < 1e-9
            ],
        )
        added = corner.cut(body).Volume + body.makeFillet(2.0, feet).cut(body).Volume
        for pick in (rim + feet, feet + rim):
            Part.stepTimes(True)
            result = body.makeFillet(2.0, pick)
            # ops#1303 (F): the split found the second group's edges on the first's result by
            # their points (the edges of that result read once)
            counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
            self.assertGreaterEqual(counts.get("fillet.split.edgeByPoints", 0), 1)
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            self.assertAlmostEqual(result.cut(body).Volume, added, delta=1e-3)
            self.assertLess(result.cut(stepwise).Volume + stepwise.cut(result).Volume, 1e-6)

    def testReflexCornerLoopAndAnotherLoop(self):
        # d -3: the corner's loop builds alone; the pick failed for the post's foot alone
        self.checkReflexGroups(-3.0, [(0, 20)])

    def testReflexCornerLoopAndAnotherLoopStudiosForm(self):
        # d 2 (NS88 Labyrinth #18's form): needs the corner's run on (A) and the split (B)
        self.checkReflexGroups(2.0, [(0, 20)])

    def testReflexCornerLoopAndAnotherLoopAtRightAngle(self):
        # d 0: the corner built on the base and on the post's result measures 5e-4 apart (the
        # construction's trimmed faces, about 5e-6 of the change), which the order test allows
        # (review pr1114-r1 T1)
        self.checkReflexGroups(0.0, [(0, 20)])

    def testReflexCornerLoopAndTwoOtherLoops(self):
        # The two feet are rounded together, as the second pick
        self.checkReflexGroups(2.0, [(-15, 20), (15, 20)])

    def testReflexGroupRefusedAloneStaysRefused(self):
        # The corner's loop refuses alone (the wall behind the corner thinner than the run on)
        body, floor = tall_d_pocket(2.0, [(0, 20)], side=0.3)
        with self.assertRaises(Exception):
            body.makeFillet(2.0, floor)

    def testReflexGroupsWhoseBandsMeetStayRefused(self):
        # The post's wall 3 from the chord's: the two bands (2 each) overlap by 1
        body, floor = tall_d_pocket(-3.0, [(0, 3)])
        with self.assertRaises(Exception):
            body.makeFillet(2.0, floor)


class NotchEndFilletTest(unittest.TestCase):
    """ops#962, designed (notes fillet-notch-end-962): a stepped block (floor z 4, wall y 15, a rim
    behind it up to z 10) with a U-shaped channel (a half circle of radius RC under two flat sides)
    through the rim, whose half circle's axis lies h above the floor; in front of the wall the channel
    carries on as a groove in the floor rising at the angle a. The floor/wall edge up to the channel is
    rounded (concave, r 1.5). It ends on a vertex of 4 edges and 4 faces: the floor, the wall, the
    rim's cylinder (a strip h tall on the wall) and the groove's surface. OCCT is not done there for
    h < r. Onshape trims the round by the groove's surface and, above its top line, by the plane of
    the channel's flat side: the same solid as rounding the edge before the channel is cut,
    fillet(step) - tool, whose faces the result must equal. Its added volume, in closed form along
    the edge, is the section's (1 - pi / 4) r^2 times the edge's length up to the channel's flat side,
    plus at each channel the material the groove leaves past that side: in the section (y, z), from
    the flat side to the tube, x = RC - sqrt(RC^2 - (z' - 4 - h)^2), below the tube's top line
    (z' = z - (15 - y) tan a < 4 + h), by quadrature. The round adds one face (the flat side's plane
    and the groove's face grow)."""

    RC = 3.0
    r = 1.5

    def profile(self, cx, y, h, top, vee=False, seamLow=False):
        left, right = V(cx - self.RC, y, 4 + h), V(cx + self.RC, y, 4 + h)
        bottom = V(cx, y, 4 + h - self.RC)
        if vee:
            first = [Part.makeLine(left, bottom), Part.makeLine(bottom, right)]
        elif seamLow:
            # the circle's seam at the bottom: the groove face's u range straddles it
            circle = Part.Circle(V(cx, y, 4 + h), V(0, -1, 0), self.RC)
            circle.XAxis = V(0, 0, -1)
            first = [Part.ArcOfCircle(circle, -math.pi / 2, math.pi / 2).toShape()]
        else:
            first = [Part.Arc(left, bottom, right).toShape()]
        return Part.Face(
            Part.Wire(
                first
                + [
                    Part.makeLine(right, V(right.x, y, top)),
                    Part.makeLine(V(right.x, y, top), V(left.x, y, top)),
                    Part.makeLine(V(left.x, y, top), left),
                ]
            )
        )

    def channel(self, cx, h, a, vee=False, seamLow=False, nurbs=False, trimmed=False):
        rim = self.profile(cx, 15, h, 12, vee).extrude(V(0, 7, 0))
        rad = math.radians(a)
        along = V(0, -14 * math.cos(rad), 14 * math.sin(rad))
        groove = self.profile(cx, 15, h, 40, vee, seamLow).extrude(along)
        if trimmed:
            # ops#1045 (NS88 Labyrinth Mini #26): the groove's round face on an extrusion of its arc
            # trimmed at the floor, which stops short of the strip's far end (no flare); the same
            # solid as the whole arc's (GrooveFlareFilletTest.tools' way)
            xs = math.sqrt(self.RC**2 - h * h)
            circle = Part.Circle(V(cx, 15, 4 + h), V(0, -1, 0), self.RC)
            circle.XAxis = V(0, 0, 1)
            start = math.acos(-h / self.RC)
            arc = Part.ArcOfCircle(circle, start, 2 * math.pi - start)
            left, right = V(cx - xs, 15, 4), V(cx + xs, 15, 4)
            face = Part.Face(
                Part.Wire(
                    [
                        arc.toShape(),
                        Part.makeLine(right, V(right.x, 15, 40)),
                        Part.makeLine(V(right.x, 15, 40), V(left.x, 15, 40)),
                        Part.makeLine(V(left.x, 15, 40), left),
                    ]
                )
            )
            groove = face.extrude(along)
            round_ = [g for g in groove.Faces if g.Surface.TypeId == "Part::GeomSurfaceOfExtrusion"]
            self.assertEqual(len(round_), 1)
            faces = [
                Part.Face(Part.SurfaceOfExtrusion(arc, along), g.OuterWire) if g.isSame(round_[0]) else g
                for g in groove.Faces
            ]
            groove = Part.Solid(Part.Shell(faces))
            groove.fix(1e-7, 1e-7, 1e-7)
            self.assertTrue(groove.isValid())
        if nurbs:
            # the groove a B-spline surface, bounded (as a document's swept channel can be)
            groove = groove.toNurbs()
        return rim.fuse(groove)

    def step(self):
        return Part.makeBox(40, 20, 10).cut(Part.makeBox(40, 15, 6, V(0, 0, 4)))

    def edge(self, shape, x0, x1):
        found = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Y - 15) < 1e-7 and abs(v.Z - 4) < 1e-7 for v in e.Vertexes)
            and abs(min(v.X for v in e.Vertexes) - x0) < 1e-4
            and abs(max(v.X for v in e.Vertexes) - x1) < 1e-4
        ]
        self.assertEqual(len(found), 1)
        return found[0]

    def past(self, h, a):
        """The material a channel's groove leaves past its flat side, inside the round's section"""
        r, rc, ta = self.r, self.RC, math.tan(math.radians(a))

        def width(y, z):
            q = rc * rc - (z - (15 - y) * ta - 4 - h) ** 2
            return rc - math.sqrt(max(q, 0.0))

        def top(y):  # the round, over the section's corner (y 15 - r .. 15, z 4 ..)
            return 4 + r - math.sqrt(max(r * r - (y - 15 + r) ** 2, 0.0))

        def line(y):  # the tube's top line
            return 4 + h + (15 - y) * ta

        def over(y):
            hi = min(top(y), line(y))
            return gauss_legendre(lambda z: width(y, z), 4.0, hi) if hi > 4 else 0.0

        cuts = [15 - r, 15.0]
        lo, hi = cuts
        if (line(lo) - top(lo)) * (line(hi) - top(hi)) < 0:
            for _ in range(100):
                m = (lo + hi) / 2
                if (line(lo) - top(lo)) * (line(m) - top(m)) <= 0:
                    hi = m
                else:
                    lo = m
            cuts = [15 - r, (lo + hi) / 2, 15.0]
        total = 0.0
        for a0, a1 in zip(cuts, cuts[1:]):
            # graded towards y 15, where the round meets the wall (a square root's end point)
            for k in range(30):
                g0, g1 = 1 - 2.0**-k, 1 - 2.0 ** -(k + 1)
                total += gauss_legendre(over, a0 + (a1 - a0) * g0, a0 + (a1 - a0) * g1)
        return total

    def case(self, centres, h, a, vee=False, mirrored=False, trimmed=False):
        """The base, its edge, the expected solid and the box it is compared in, and the volume added"""
        tools = [self.channel(cx, h, a, vee, trimmed=trimmed) for cx in centres]
        tool = tools[0] if len(tools) == 1 else tools[0].fuse(tools[1:])
        step = self.step()
        lo = -1.0 if len(centres) == 1 else centres[0]
        box = Part.makeBox(centres[-1] - lo, 40, 40, V(lo, -10, -10))
        if mirrored:
            # floor and wall swapped: the channel crosses the floor, the groove runs up the wall
            tool, step, box = (s.mirror(V(0, 15, 4), V(0, 1, 1)) for s in (tool, step, box))
        base = step.cut(tool)
        reach = math.sqrt(self.RC * self.RC - h * h)
        x0 = 0.0 if len(centres) == 1 else centres[0] + reach
        x1 = centres[-1] - reach
        if trimmed:
            # The trimmed groove differs from the whole arc's only in the air in front of the wall,
            # which the base has either way: the rule's tool is the groove's circle up to the flat
            # side's plane (notchEnd's sheet), the whole arc's
            untrimmed = [self.channel(cx, h, a, vee) for cx in centres]
            tool = untrimmed[0] if len(untrimmed) == 1 else untrimmed[0].fuse(untrimmed[1:])
        expected = step.makeFillet(self.r, [self.edge(step, 0.0, 40.0)]).cut(tool)
        # only between the channels' middles (from the block's end with one): the expected solid is
        # rounded past them too
        length = centres[-1] - self.RC - (0.0 if len(centres) == 1 else centres[0] + self.RC)
        added = (1 - math.pi / 4) * self.r**2 * length + len(centres) * self.past(h, a)
        return base, self.edge(base, x0, x1), expected.common(box), box, added

    def check(self, centres, h, a, mirrored=False, rc=3.0, roundEdges=None, trimmed=False):
        self.RC = rc
        base, edge, want, box, added = self.case(centres, h, a, mirrored=mirrored, trimmed=trimmed)
        got = base.makeFillet(self.r, [edge])
        self.assertTrue(got.isValid())
        self.assertEqual(len(got.Solids), 1)
        # The material the round adds, in closed form along the edge (measured alone: over the
        # whole solid GProp's volumes read up to 1.3e-4 off here), and nothing of the base removed
        self.assertAlmostEqual(got.cut(base).Volume, added, delta=2e-5)
        self.assertLess(base.cut(got).Volume, 1e-7)
        part = got.common(box)
        self.assertLess(part.cut(want).Volume + want.cut(part).Volume, 1e-5)
        self.assertEqual(len(got.Faces), len(base.Faces) + 1)
        rounds = [
            f
            for f in got.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - self.r) < 1e-9
        ]
        self.assertEqual(len(rounds), 1)
        if roundEdges is not None:
            self.assertEqual(len(rounds[0].Edges), roundEdges)
            # the strip's edge and the kink joined into one edge: no vertex left where the edge ended
            for p in [v.Point for v in edge.Vertexes if 0 < v.X < 40]:
                self.assertFalse(any(v.Point.distanceToPoint(p) < 1e-6 for v in got.Vertexes))

    def testRoundEndsAtAChannelBelowItsRadius(self):
        # The round's face: its two contact lines, the arc at the block's end, two edges at the channel
        for h, a, rc in ((0.25, 30.0, 3.0), (1.0, 30.0, 3.0), (0.25, 60.0, 3.0), (0.25, 30.0, 1.8)):
            with self.subTest(h=h, a=a, rc=rc):
                self.check([20.0], h, a, rc=rc, roundEdges=5)

    def testRoundEndsAtAGrooveTrimmedAtTheFloor(self):
        # ops#1045 (NS88 Labyrinth Mini #26, rd1045's D1): the groove's arc trimmed at the floor, no
        # flare; the strip's far end lies past the trim (by no more than a quarter of the round's
        # extent along the circle). Onshape: fillet(step) - tool (NE1)
        for h, a in ((0.25, 30.0), (0.0625, 30.0), (0.25, 45.0)):
            with self.subTest(h=h, a=a):
                self.check([20.0], h, a, roundEdges=5, trimmed=True)

    def testRoundEndsAtAChannelAcrossTheFloor(self):
        # The strip on the edge's other face
        self.check([20.0], 0.25, 30.0, mirrored=True, roundEdges=5)

    def testRoundBetweenTwoChannels(self):
        # Both ends of the edge at a channel, the second mirrored (its strip on the other flat side);
        # last, an edge about 1 long between two channels 7 apart
        for centres, h, a in (([10.0, 30.0], 0.25, 30.0), ([10.0, 30.0], 1.0, 50.0), ([10.0, 17.0], 0.25, 30.0)):
            with self.subTest(centres=centres, h=h, a=a):
                self.check(centres, h, a, roundEdges=6)

    def testRoundsOnBothSidesOfAChannel(self):
        # The documents' case: the edges on both sides of one channel rounded together; the
        # groove's surface an extrusion of a whole circle, of one with its seam at the bottom, and
        # a bounded B-spline surface
        for kind in ("circle", "seamLow", "nurbs"):
            with self.subTest(kind=kind):
                self.RC = 3.0
                h, a = 0.25, 30.0
                tool = self.channel(20.0, h, a, seamLow=kind == "seamLow", nurbs=kind == "nurbs")
                base = self.step().cut(tool)
                reach = math.sqrt(self.RC * self.RC - h * h)
                got = base.makeFillet(self.r, [self.edge(base, 0.0, 20 - reach), self.edge(base, 20 + reach, 40.0)])
                self.assertTrue(got.isValid())
                self.assertEqual(len(got.Solids), 1)
                added = 2 * ((1 - math.pi / 4) * self.r**2 * (20 - self.RC) + self.past(h, a))
                self.assertAlmostEqual(got.cut(base).Volume, added, delta=4e-5)
                self.assertLess(base.cut(got).Volume, 1e-7)
                self.assertEqual(len(got.Faces), len(base.Faces) + 2)
                # the strip's edge and the kink joined: no vertex left where the edges ended
                for x in (20 - reach, 20 + reach):
                    self.assertFalse(any(v.Point.distanceToPoint(V(x, 15, 4)) < 1e-6 for v in got.Vertexes))

    def testChannelAboveTheRadiusIsOcctsOwn(self):
        # h 2 > r: OCCT builds; the same solid
        self.check([20.0], 2.0, 30.0)

    def refused(self, h, a, vee=False):
        tool = self.channel(20.0, h, a, vee=vee)
        base = self.step().cut(tool)
        edges = [
            e
            for e in base.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Y - 15) < 1e-7 and abs(v.Z - 4) < 1e-7 for v in e.Vertexes)
            and min(v.X for v in e.Vertexes) < 1e-7
        ]
        self.assertEqual(len(edges), 1)
        # ops#1040: whollyBeyond's box in the plane's frame folds the V's planes at the vertex, and the
        # refusal is then the strip's overflow; either way refused
        with self.assertRaisesRegex(Exception, "4 edges meet|would overflow a strip"):
            base.makeFillet(self.r, edges)

    def testVShapedChannelIsRefused(self):
        # The face past the strip is not tangent to the groove's (a V's flat bottom side): not known
        # from Onshape, refused as before
        self.refused(0.25, 30.0, vee=True)

    def testSteepChannelIsRefused(self):
        # At 75 deg the groove leaves the floor 0.74 from the wall, inside the round's 1.5: the
        # round would run on over the floor beside it, not known from Onshape (review of the design)
        self.refused(0.25, 75.0)


class FootEllipseNotchEndTest(unittest.TestCase):
    """ops#1045 B, designed (notes fillet-foot-ellipse-1045-design): NotchEndFilletTest's step whose
    wall (y 15) runs tangentially into a half ellipse in plan (centre (5, 9), semi-axes 6 along y and
    4 along x, through (1, 9)) and back out into a second wall (y 3) to the block's end: a pocket,
    the ball on the ellipse's concave side. The channel crosses the first wall at x 20 (h above the
    floor, the groove rising at a). The chain line + ellipse + line is rounded, r 1.5: OCCT is not
    done at the channel, nor does the construction cover an ellipse without its foot tool. Onshape's
    round is the rolling ball along the chain (RB2), trimmed at the channel as NE1: fillet(step) -
    tool. The material added, in closed form: the section's area S times the lines' lengths, plus
    along the ellipse S (L - c k) (Pappus along a planar path; L its length, k = pi its turn toward
    the ball, c the section's centroid's distance from the edge), plus the groove's part past the
    channel's flat side (NotchEndFilletTest.past). A boss variant (a tongue whose end is the half
    ellipse, the channel through it, both lines ending there) turns away from the ball: S (L + c k)."""

    r = 1.5

    def notch(self):
        return NotchEndFilletTest("testChannelAboveTheRadiusIsOcctsOwn")

    def arc(self):
        ellipse = Part.Ellipse(V(5, 9, 4), 6, 4)
        ellipse.XAxis = V(0, 1, 0)
        return Part.ArcOfEllipse(ellipse, 0, math.pi).toShape()  # (5, 15) over (1, 9) to (5, 3)

    def pocket(self):
        arc = self.arc()
        points = [v.Point for v in arc.Vertexes]
        half = Part.Face(Part.Wire([arc, Part.makeLine(points[-1], points[0])])).extrude(V(0, 0, 6))
        air = Part.makeBox(35, 12, 6, V(5, 3, 4)).fuse(half).removeSplitter()
        return Part.makeBox(40, 20, 10).cut(air)

    def tongue(self):
        # The material between y 3 and 15 ending in the half ellipse, the air all round it (the
        # floor 7 wide beyond its tip, 13 in front of its sides)
        arc = self.arc()
        points = [v.Point for v in arc.Vertexes]
        half = Part.Face(Part.Wire([arc, Part.makeLine(points[-1], points[0])])).extrude(V(0, 0, 6))
        tongue = Part.makeBox(35, 12, 6, V(5, 3, 4)).fuse(half).removeSplitter()
        layer = Part.makeBox(46, 38, 6, V(-6, -10, 4)).cut(tongue)
        return Part.makeBox(46, 38, 10, V(-6, -10, 0)).cut(layer)

    def chain(self, shape):
        def foot(e):
            return all(abs(v.Z - 4) < 1e-7 for v in e.Vertexes)

        lines = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and foot(e)
            and abs(min(v.X for v in e.Vertexes) - 5) < 1e-6
            and any(all(abs(v.Y - y) < 1e-7 for v in e.Vertexes) for y in (3.0, 15.0))
        ]
        arcs = [e for e in shape.Edges if e.Curve.TypeId == "Part::GeomEllipse" and foot(e)]
        self.assertEqual((len(lines), len(arcs)), (2, 1))
        return lines + arcs

    def turned(self, pocket):
        """The ellipse's added volume, S (L -+ c pi): the length by quadrature"""
        r = self.r
        area = (1 - math.pi / 4) * r * r
        centroid = r * (10 - 3 * math.pi) / (3 * (4 - math.pi))
        length = gauss_legendre(lambda u: math.sqrt(36 * math.sin(u) ** 2 + 16 * math.cos(u) ** 2), 0.0, math.pi, 64)
        return area * (length - (1 if pocket else -1) * centroid * math.pi)

    def through(self, notch, h, a):
        """The channel through the tongue at x 20, a groove rising out in front of both its sides"""
        rad = math.radians(a)
        rim = notch.profile(20.0, 3, h, 12).extrude(V(0, 12, 0))
        out = notch.profile(20.0, 3, h, 40).extrude(V(0, -14 * math.cos(rad), 14 * math.sin(rad)))
        return rim.fuse([out, out.mirror(V(0, 9, 0), V(0, 1, 0))])

    def case(self, h, a, boss=False, trimmed=False):
        notch = self.notch()
        tool = notch.channel(20.0, h, a, trimmed=trimmed)
        whole = notch.channel(20.0, h, a)
        step = self.tongue() if boss else self.pocket()
        if boss:
            # both lines end at the channel, each as NotchEndFilletTest's edge at its wall
            tool = whole = self.through(notch, h, a)
        base = step.cut(tool)
        # The rule's tool is the whole arc's (NotchEndFilletTest.case, trimmed)
        want = step.makeFillet(self.r, self.chain(step)).cut(whole)
        area = (1 - math.pi / 4) * self.r**2
        lines = 2 * (20 - notch.RC - 5) if boss else (20 - notch.RC - 5) + 35
        added = area * lines + self.turned(not boss) + (2 if boss else 1) * notch.past(h, a)
        return base, want, added

    def check(self, h, a, boss=False, trimmed=False):
        base, want, added = self.case(h, a, boss, trimmed)
        got = base.makeFillet(self.r, self.chain(base))
        self.assertTrue(got.isValid())
        self.assertEqual(len(got.Solids), 1)
        self.assertAlmostEqual(got.cut(base).Volume, added, delta=2e-5)
        self.assertLess(base.cut(got).Volume, 1e-7)
        box = Part.makeBox(27, 60, 60, V(-7, -20, -20))
        part, expected = got.common(box), want.common(box)
        self.assertLess(part.cut(expected).Volume + expected.cut(part).Volume, 1e-5)
        # the three rounds' faces (two cylinders, the ellipse's blend)
        self.assertEqual(len(got.Faces), len(base.Faces) + 3)

    def testChainWithAnEllipseEndsAtAChannel(self):
        for h, a, trimmed in ((0.25, 30.0, False), (0.0625, 30.0, False), (0.25, 30.0, True), (0.0625, 30.0, True)):
            with self.subTest(h=h, a=a, trimmed=trimmed):
                self.check(h, a, trimmed=trimmed)

    def testChainAroundABossEndsAtAChannel(self):
        self.check(0.25, 30.0, boss=True)

    def testRoundOverTheLeastRadiusOfCurvatureIsRefused(self):
        # b^2 / a = 16 / 6: a ball of r 2.7 can't roll inside the pocket's ends
        tool = self.notch().channel(20.0, 0.25, 30.0)
        base = self.pocket().cut(tool)
        with self.assertRaisesRegex(Exception, "least radius of curvature"):
            base.makeFillet(2.7, self.chain(base))

    def testPappusAgainstOnshapeRB2(self):
        # Onshape's RB2 foot (an ellipse a 10, b 5 extruded 5 on a plate, the whole foot rounded):
        # the added volumes 10.703343, 43.985629 and 101.687800 at r 1, 2 and 3 against S (L + 2 pi c),
        # the ball outside the ellipse, its turn a whole turn away from it
        length = gauss_legendre(lambda u: math.sqrt(100 * math.sin(u) ** 2 + 25 * math.cos(u) ** 2), 0.0, 2 * math.pi, 128)
        for r, onshape in ((1.0, 10.703343), (2.0, 43.985629), (3.0, 101.687800)):
            with self.subTest(r=r):
                area = (1 - math.pi / 4) * r * r
                centroid = r * (10 - 3 * math.pi) / (3 * (4 - math.pi))
                self.assertAlmostEqual(area * (length + 2 * math.pi * centroid) / onshape, 1.0, delta=1e-3)


class OpeningEndFilletTest(unittest.TestCase):
    """ops#1157, designed (notes fillet-opening-end-1157): NotchEndFilletTest's stepped block (floor z 4,
    wall y 15, a rim behind it up to z 10) with an opening through the rim only: nothing is cut in
    front of the wall. Its profile in (x, z): a half circle of radius RC whose axis lies h above the
    floor, flat sides f tall, then a flare of radius rho, a quarter circle up to the rim's top,
    curving away from the opening. The floor/wall edge up to the opening is rounded (concave, r 1.5).
    It ends on a vertex of 4 edges and 4 faces: the floor, the wall, the opening's cylinder (a strip
    h tall on the wall) and the floor's material under it in the wall's plane. OCCT is not done for
    h < r. Onshape ends the round on the opening's outline run on in front of the wall (the round
    bottom, the flat side, the flare, each along the wall's normal), one new face: the round, with
    the rest of the base's faces grown. In closed form the material added is the section's integral
    of the length it runs along the edge: (1 - pi / 4) r^2 cx - int_0^r g(t) w(t) dt, g the
    opening's half width at the height t over the floor, w the section's width there."""

    RC = 3.0
    r = 1.5

    def profile(self, cx, y, h, f, rho, top, corner=False):
        zb, zf = 4 + h, 4 + h + f
        left, right = V(cx - self.RC, y, zb), V(cx + self.RC, y, zb)
        edges = [Part.Arc(left, V(cx, y, zb - self.RC), right).toShape(), Part.makeLine(right, V(right.x, y, zf))]
        s2 = math.sqrt(0.5)
        xr, zt = cx + self.RC + rho, zf + rho
        c = V(xr, y, zf)
        # corner: a straight 45 deg side where the flare would be (a corner at its foot)
        edges.append(
            Part.makeLine(V(right.x, y, zf), V(xr, y, zt))
            if corner
            else Part.Arc(V(right.x, y, zf), c + V(-rho * s2, 0, rho * s2), c + V(0, 0, rho)).toShape()
        )
        xl = 2 * cx - xr
        edges += [
            Part.makeLine(V(xr, y, zt), V(xr, y, top)),
            Part.makeLine(V(xr, y, top), V(xl, y, top)),
            Part.makeLine(V(xl, y, top), V(xl, y, zt)),
        ]
        c = V(xl, y, zf)
        edges.append(
            Part.makeLine(V(xl, y, zt), V(left.x, y, zf))
            if corner
            else Part.Arc(c + V(0, 0, rho), c + V(rho * s2, 0, rho * s2), V(left.x, y, zf)).toShape()
        )
        edges.append(Part.makeLine(V(left.x, y, zf), left))
        return Part.Face(Part.Wire(edges))

    def step(self):
        return Part.makeBox(40, 20, 10).cut(Part.makeBox(40, 15, 6, V(0, 0, 4)))

    def edges(self, shape):
        found = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and all(abs(v.Y - 15) < 1e-7 and abs(v.Z - 4) < 1e-7 for v in e.Vertexes)
        ]
        return sorted(found, key=lambda e: min(v.X for v in e.Vertexes))

    def width(self, h, f, rho, t):
        """The opening's half width at the height t over the floor"""
        if t < h:
            return math.sqrt(self.RC**2 - (h - t) ** 2)
        if t <= h + f:
            return self.RC
        return self.RC + rho - math.sqrt(max(rho**2 - (t - h - f) ** 2, 0.0))

    def added(self, cx, h, f, rho):
        r = self.r

        def w(t):  # the section's width at the height t
            return r - math.sqrt(max(r * r - (r - t) ** 2, 0.0))

        cuts = sorted({0.0, r} | {c for c in (h, h + f) if 0 < c < r})
        total = 0.0
        for a0, a1 in zip(cuts, cuts[1:]):
            for k in range(30):  # graded towards each end (square roots' end points)
                g0, g1 = 1 - 2.0**-k, 1 - 2.0 ** -(k + 1)
                m = (a0 + a1) / 2
                for lo, hi in ((m - (m - a0) * g1, m - (m - a0) * g0), (m + (a1 - m) * g0, m + (a1 - m) * g1)):
                    total += gauss_legendre(lambda t: self.width(h, f, rho, t) * w(t), lo, hi)
        return (1 - math.pi / 4) * r * r * cx - total

    def base(self, h, f, rho, cx=20.0, corner=False, lean=0.0):
        rim = self.profile(cx, 15, h, f, rho, 12, corner).extrude(V(lean, 7, 0))
        return self.step().cut(rim)

    def check(self, h, f, rho, both=False):
        cx = 20.0
        base = self.base(h, f, rho, cx)
        edges = self.edges(base)
        picks = [edges[0], edges[-1]] if both else [edges[0]]
        got = base.makeFillet(self.r, picks)
        self.assertTrue(got.isValid())
        self.assertEqual(len(got.Solids), 1)
        self.assertEqual(len(got.Shells), 1)
        self.assertAlmostEqual(got.cut(base).Volume, (2 if both else 1) * self.added(cx, h, f, rho), delta=2e-5)
        self.assertLess(base.cut(got).Volume, 1e-7)
        self.assertEqual(len(got.Faces), len(base.Faces) + len(picks))
        rounds = [
            f
            for f in got.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and abs(f.Surface.Radius - self.r) < 1e-9
        ]
        self.assertEqual(len(rounds), len(picks))

    def testRoundEndsOnAFlaredOpening(self):
        # The flat side ends below the round's extent on the wall: the flare bounds it above
        for h, f, rho in ((0.25, 0.5, 5.25), (0.0625, 0.5, 5.4375), (1.0, 0.25, 4.75)):
            with self.subTest(h=h, f=f, rho=rho):
                self.check(h, f, rho)

    def testRoundEndsOnAnOpeningsFlatSide(self):
        # The flat side reaches past the round: the flare plays no part
        self.check(0.25, 3.0, 2.75)

    def testRoundsOnBothSidesOfAnOpening(self):
        self.check(0.25, 0.5, 5.25, both=True)

    def testOpeningAboveTheRadiusIsOcctsOwn(self):
        # h 2.5 > r: OCCT builds; the same rule
        self.check(2.5, 0.5, 3.0)

    def testOpeningsOutsideTheClassStayRefused(self):
        # An inclined opening (not along the wall's normal), and a corner where the flare would be
        for kwargs in ({"lean": 0.5}, {"corner": True}):
            with self.subTest(**kwargs):
                base = self.base(0.25, 0.5, 5.25, **kwargs)
                with self.assertRaises(Exception):
                    base.makeFillet(self.r, [self.edges(base)[0]])


class OpeningEndLimitsTest(unittest.TestCase):
    """ops#1157, the skeptic's limits (cases first): near each test's threshold the round either
    builds exactly (valid, one shell, one new face, the closed form's volume) or is refused with an
    error, never a wrong solid. X: OpeningEndFilletTest's opening; Y: GrooveFlareFilletTest's."""

    r = 1.5

    def exactOrRefused(self, base, picks, added):
        try:
            got = base.makeFillet(self.r, picks)
        except Exception:
            return False
        self.assertTrue(got.isValid())
        self.assertEqual(len(got.Shells), 1)
        self.assertEqual(len(got.Faces), len(base.Faces) + len(picks))
        self.assertAlmostEqual(got.cut(base).Volume, added, delta=2e-5)
        self.assertLess(base.cut(got).Volume, 1e-7)
        return True

    def testOpeningLimits(self):
        x = OpeningEndFilletTest()
        r = self.r
        built = {}
        for name, (h, f, rc) in {
            "strip 1e-4": (1e-4, 0.5, 3.0),
            "strip 0.998 r": (0.998 * r, 0.25, 3.0),
            "flat side 1e-4": (0.25, 1e-4, 3.0),
            "top 0.9995 r": (0.25, 0.9995 * r - 0.25, 3.0),
            "top 1.0005 r": (0.25, 1.0005 * r - 0.25, 3.0),
            "narrower than r": (0.25, 0.5, 1.0),
        }.items():
            with self.subTest(name=name):
                x.RC = rc
                rho = 6.0 - h - f
                base = x.base(h, f, rho)
                built[name] = self.exactOrRefused(base, [x.edges(base)[0]], x.added(20.0, h, f, rho))
        # the 0.1 % band about the round's extent is refused (the rest: exact or refused)
        self.assertFalse(built["top 0.9995 r"] or built["top 1.0005 r"])

    def testEdgeBetweenTwoOpenings(self):
        x = OpeningEndFilletTest()
        h, f, rho = 0.25, 0.5, 5.25
        rims = [x.profile(cx, 15, h, f, rho, 12).extrude(V(0, 7, 0)) for cx in (8.0, 32.0)]
        base = x.step().cut(rims[0].fuse(rims[1]))
        xs = math.sqrt(x.RC**2 - h * h)
        edges = [
            e
            for e in x.edges(base)
            if abs(min(v.X for v in e.Vertexes) - 8 - xs) < 1e-6 and abs(max(v.X for v in e.Vertexes) - 32 + xs) < 1e-6
        ]
        self.assertEqual(len(edges), 1)
        # both ends at an opening 24 apart: (1 - pi / 4) r^2 24 minus each end's integral of g w,
        # which added(20) leaves off (1 - pi / 4) r^2 20
        added = 2 * x.added(20.0, h, f, rho) - (1 - math.pi / 4) * self.r**2 * 16.0
        self.assertTrue(self.exactOrRefused(base, edges, added))

    def testChamferAtAnOpeningIsRefusedOrOccts(self):
        x = OpeningEndFilletTest()
        base = x.base(0.25, 0.5, 5.25)
        try:
            got = base.makeChamfer(self.r, [x.edges(base)[0]])
        except Exception:
            return
        self.assertTrue(got.isValid())

    def testGrooveLimits(self):
        y = GrooveFlareFilletTest()
        r, ta = self.r, math.tan(math.radians(30.0))
        built = {}
        for name, f in {"crossing 0.9995 r": 0.9995 * r * ta, "crossing 1.0005 r": 1.0005 * r * ta, "crossing 1.002 r": 1.002 * r * ta}.items():
            with self.subTest(name=name):
                h = 0.25
                rho = 6.0 - h - f
                base = y.base(h, f, rho, 30.0)
                built[name] = self.exactOrRefused(base, [y.edges(base)[0]], y.added(20.0, h, f, rho, 30.0))
        # about the round's extent on the floor the crossing lies outside the round's section, and
        # the sheet ends B and C there (ops#1040 E1): exact on both sides of the band
        self.assertTrue(all(built.values()))


class GrooveFlareFilletTest(unittest.TestCase):
    """ops#1157, the Y kind, designed (notes fillet-opening-end-1157 section 4): OpeningEndFilletTest's
    block and flared opening through the rim (a half circle of radius RC whose axis lies h above the
    floor, flat sides f tall, a flare of radius rho), and in front of the wall NotchEndFilletTest's
    groove: the same profile extruded from the wall rising at the angle a (only its half circle lies
    under the floor). The floor/wall edge up to the opening is rounded (concave, r 1.5); the flat
    side ends below the round's extent on the wall. Onshape's rule (ops#962, ops#1157): the groove's
    surface below its top line in the flat side's plane, that plane between the line and the flare's
    (level, along the wall's normal: taken under P2, the base's own flare surface), the flare above.
    The same solid as fillet(step) minus the rim, the groove and the opening's profile above the flat
    side run on level in front of the wall. In closed form the material added is
    (1 - pi / 4) r^2 cx minus the section's integral of the opening's half width g(y, z): the groove's
    half circle (shifted up by (15 - y) tan a) below its top line, RC up to the flat side's top, the
    flare above, by quadrature. The lines cross (15 - y) = f / tan a in front of the wall: past the
    round's extent r, else refused."""

    RC = 3.0
    r = 1.5
    _nodes = {}

    @classmethod
    def gauss(cls, f, a, b, n=16):
        if n not in cls._nodes:
            # nodes and weights once (gauss_legendre's method, which recomputes them per call)
            nodes = []
            for i in range(1, n + 1):
                x = math.cos(math.pi * (i - 0.25) / (n + 0.5))
                for _ in range(100):
                    p0, p1 = 1.0, x
                    for k in range(2, n + 1):
                        p0, p1 = p1, ((2 * k - 1) * x * p1 - (k - 1) * p0) / k
                    d = n * (x * p1 - p0) / (x * x - 1)
                    step = p1 / d
                    x -= step
                    if abs(step) < 1e-16:
                        break
                p0, p1 = 1.0, x
                for k in range(2, n + 1):
                    p0, p1 = p1, ((2 * k - 1) * x * p1 - (k - 1) * p0) / k
                d = n * (x * p1 - p0) / (x * x - 1)
                nodes.append((x, 2 / ((1 - x * x) * d * d)))
            cls._nodes[n] = nodes
        m, s = (a + b) / 2, (b - a) / 2
        return s * sum(w * f(m + s * x) for x, w in cls._nodes[n])

    def profile(self, cx, y, h, f, rho, top, corner=False):
        return OpeningEndFilletTest.profile(self, cx, y, h, f, rho, top, corner)

    def tools(self, cx, h, f, rho, a, corner=False, trimmed=False, swept=None, cut=None):
        rad = math.radians(a)
        rim = self.profile(cx, 15, h, f, rho, 12, corner).extrude(V(0, 7, 0))
        if trimmed:
            # the groove's arc trimmed at the floor (the studio's): its surface stops short of the
            # flat side's tangent line, which the rule runs on past
            # (the circle's seam at its top, away from the face: a seam at the face's end, where
            # the floor meets it, is refused by the fuse's volume check)
            xs = math.sqrt(self.RC**2 - h * h)
            left, right = V(cx - xs, 15, 4), V(cx + xs, 15, 4)
            circle = Part.Circle(V(cx, 15, 4 + h), V(0, -1, 0), self.RC)
            circle.XAxis = V(0, 0, 1)
            start = math.acos(-h / self.RC)
            face = Part.Face(
                Part.Wire(
                    [
                        Part.ArcOfCircle(circle, start, 2 * math.pi - start).toShape(),
                        Part.makeLine(right, V(right.x, 15, 40)),
                        Part.makeLine(V(right.x, 15, 40), V(left.x, 15, 40)),
                        Part.makeLine(V(left.x, 15, 40), left),
                    ]
                )
            )
        else:
            face = self.profile(cx, 15, h, f, rho, 40, corner)
        along = V(0, -14 * math.cos(rad), 14 * math.sin(rad))
        if swept is not None:
            # a sweep along a straight spine swept long: each face's surface is a rectangle on an
            # extrusion, stored only over the sweep (the studio's, from a subtractive pipe; ops#898 C1)
            spine = Part.Wire(Part.makeLine(V(cx, 15, 4), V(cx, 15, 4) + along * swept))
            groove = spine.makePipe(face)
            if cut is not None:
                # the groove's far end cut away by the plane through the point, past it along the normal
                point, normal = cut
                turn = FreeCAD.Rotation(V(0, 0, 1), normal)
                beyond = Part.makeBox(200, 200, 200)
                beyond.Placement = FreeCAD.Placement(point + turn.multVec(V(-100, -100, 0)), turn)
                groove = groove.cut(beyond)
            return rim, groove
        groove = face.extrude(along)
        if trimmed:
            # extrude() stores the arc's whole circle under the round face; the studio's surface is an
            # extrusion of the trimmed arc itself, which stops short of the strip's far end: put the
            # round face on that surface (review r0, ops#1157)
            arc = Part.ArcOfCircle(circle, start, 2 * math.pi - start)
            round_ = [g for g in groove.Faces if g.Surface.TypeId == "Part::GeomSurfaceOfExtrusion"]
            self.assertEqual(len(round_), 1)
            faces = [
                Part.Face(Part.SurfaceOfExtrusion(arc, along), g.OuterWire) if g.isSame(round_[0]) else g
                for g in groove.Faces
            ]
            groove = Part.Solid(Part.Shell(faces))
            groove.fix(1e-7, 1e-7, 1e-7)
            self.assertTrue(groove.isValid())
        return rim, groove

    def step(self):
        return Part.makeBox(40, 20, 10).cut(Part.makeBox(40, 15, 6, V(0, 0, 4)))

    def base(self, h, f, rho, a, cx=20.0, corner=False, trimmed=False, swept=None, cut=None):
        rim, groove = self.tools(cx, h, f, rho, a, corner, trimmed, swept, cut)
        return self.step().cut(rim.fuse(groove))

    @staticmethod
    def rectangles(shape):
        """The faces whose stored surface is a rectangle on a linear extrusion (Python's Surface sees
        through the rectangle; the BREP text does not: surface kinds 10 and 6)"""
        found = []
        for face in shape.Faces:
            text = face.exportBrepToString().split("Surfaces", 1)[1].split("Triangulations", 1)[0]
            kinds = [line.split()[0] for line in text.splitlines()[1:] if line.split()]
            if kinds[:2] == ["10", "6"]:
                found.append(face)
        return found

    def edges(self, shape):
        return OpeningEndFilletTest.edges(self, shape)

    def halfWidth(self, h, f, rho, a, y, z):
        t = z - 4
        tg = t - (15 - y) * math.tan(math.radians(a))
        if tg < h:
            return math.sqrt(max(self.RC**2 - (h - tg) ** 2, 0.0))
        if t <= h + f:
            return self.RC
        return self.RC + rho - math.sqrt(max(rho**2 - (t - h - f) ** 2, 0.0))

    def added(self, cx, h, f, rho, a):
        r, ta = self.r, math.tan(math.radians(a))

        def top(y):  # the round over the section's corner
            return 4 + r - math.sqrt(max(r * r - (y - 15 + r) ** 2, 0.0))

        def inner(y):
            hi = top(y)
            cuts = sorted({4.0, hi} | {c for c in (4 + h + (15 - y) * ta, 4 + h + f) if 4 < c < hi})
            return sum(
                self.gauss(lambda z: self.halfWidth(h, f, rho, a, y, z), z0, z1) for z0, z1 in zip(cuts, cuts[1:])
            )

        total = 0.0
        a0, a1 = 15 - r, 15.0
        for k in range(24):  # graded towards y 15, where the round meets the wall
            g0, g1 = 1 - 2.0**-k, 1 - 2.0 ** -(k + 1)
            total += self.gauss(inner, a0 + (a1 - a0) * g0, a0 + (a1 - a0) * g1)
        return (1 - math.pi / 4) * r * r * cx - total

    def expected(self, h, f, rho, a, cx=20.0, swept=None):
        """fillet(step) minus the rim, the groove and the opening's profile above the flat side run on
        level in front of the wall"""
        step = self.step()
        rim, groove = self.tools(cx, h, f, rho, a, swept=swept)
        level = self.profile(cx, 15, h, f, rho, 12).extrude(V(0, -10, 0))
        level = level.common(Part.makeBox(60, 40, 40, V(-10, -10, 4 + h + f)))
        edge = [e for e in self.edges(step)]
        self.assertEqual(len(edge), 1)
        return step.makeFillet(self.r, edge).cut(rim.fuse([groove, level]))

    def check(self, h, f, rho, a, both=False, trimmed=False, swept=None):
        cx = 20.0
        base = self.base(h, f, rho, a, cx, trimmed=trimmed, swept=swept)
        if swept is not None:
            # the case the sweep is for: the groove's round face on a rectangle stored from the wall
            # to the sweep's end, which the projections behind the wall and ahead miss
            rounds = [face for face in self.rectangles(base) if face.Surface.BasisCurve.TypeId == "Part::GeomArcOfCircle"]
            self.assertEqual(len(rounds), 1)
        if trimmed:
            # the case the trimmed groove is for: the groove's surface is an extrusion of an arc
            # that stops at the floor, short of the flat sides' tangent lines (h above it), so the
            # first projection of the strip's far end misses it (review r0, ops#1157)
            curves = [
                face.Surface.BasisCurve
                for face in base.Faces
                if face.Surface.TypeId == "Part::GeomSurfaceOfExtrusion"
            ]
            self.assertTrue(curves)
            for curve in curves:
                self.assertEqual(curve.TypeId, "Part::GeomArcOfCircle")
                for t in (curve.FirstParameter, curve.LastParameter):
                    self.assertLess(curve.value(t).z, 4 + h - 1e-3)
        edges = self.edges(base)
        picks = [edges[0], edges[-1]] if both else [edges[0]]
        got = base.makeFillet(self.r, picks)
        self.assertTrue(got.isValid())
        self.assertEqual(len(got.Solids), 1)
        self.assertEqual(len(got.Shells), 1)
        self.assertAlmostEqual(got.cut(base).Volume, (2 if both else 1) * self.added(cx, h, f, rho, a), delta=2e-5)
        self.assertLess(base.cut(got).Volume, 1e-7)
        box = Part.makeBox(cx + 1, 40, 40, V(-1, -10, -10))
        want = self.expected(h, f, rho, a, cx, swept=swept).common(box)
        part = got.common(box)
        self.assertLess(part.cut(want).Volume + want.cut(part).Volume, 1e-5)
        self.assertEqual(len(got.Faces), len(base.Faces) + len(picks))
        rounds = [
            face
            for face in got.Faces
            if face.Surface.TypeId == "Part::GeomCylinder" and abs(face.Surface.Radius - self.r) < 1e-9
        ]
        self.assertEqual(len(rounds), len(picks))
        if trimmed:
            # the groove's face grown past its arc's trim: valid, and a later cut across it exact
            grooves = [face for face in got.Faces if face.Surface.TypeId == "Part::GeomSurfaceOfExtrusion"]
            self.assertTrue(grooves and all(face.isValid() for face in grooves))
            slab = Part.makeBox(4, 40, 40, V(cx - 2.5 - self.RC, -10, -10))
            after = got.cut(slab)
            self.assertTrue(after.isValid())
            # (whole-body volumes: GProp reads them to about 1e-5 here)
            self.assertAlmostEqual(after.Volume, got.Volume - got.common(slab).Volume, delta=5e-5)

    def testRoundEndsOnAGroovesFlaredOpening(self):
        # The flat side ends below the round's extent; the groove's line and the flare's cross past
        # the round's extent on the floor (the last: the studio's margin, about 6 %)
        # (the fourth: a low flat side top under a shallow groove and a small flare, where level and
        # inclined flares differ most, skeptic sk1157y)
        for h, f, rho, a in (
            (0.25, 1.0, 4.75, 30.0),
            (0.5, 0.6, 4.9, 20.0),
            (0.0625, 0.88, 5.0575, 29.0),
            (0.0375, 0.225, 1.245, 8.4),
        ):
            with self.subTest(h=h, f=f, rho=rho, a=a):
                self.check(h, f, rho, a)

    def testLinesCrossingInFrontOfTheRound(self):
        # ops#1040 E1: the lines cross within the round's extent on the floor, but where the round's
        # section lies below them: the same solid. RB162's rf 5 and 5.5 (the flare made by a fillet
        # there; Onshape's dV over x < 20: 8.217505 and 8.216484, crossing 1.30 and 0.43), and a
        # steeper groove (crossing 1.19)
        for h, f, rho, a in (
            (0.25, 0.75, 5.0, 30.0),
            (0.25, 0.25, 5.5, 30.0),
            (0.25, 1.0, 4.75, 40.0),
        ):
            with self.subTest(h=h, f=f, rho=rho, a=a):
                self.check(h, f, rho, a)

    def testRoundsOnBothSidesOfAGroovesOpening(self):
        self.check(0.25, 1.0, 4.75, 30.0, both=True)

    def testGrooveTrimmedAtTheFloor(self):
        # The groove's arc ends at the floor, short of the flat side's tangent line (h above it):
        # its surface runs on past its trim, and the round's cap still merges into it
        for h, both in ((0.25, False), (0.0625, False), (0.25, True)):
            with self.subTest(h=h, both=both):
                self.check(h, 1.0, 5.0 - h, 30.0, both=both, trimmed=True)
        # and where the lines cross in front of the round (ops#1040 E1: G in two pieces, reseated)
        self.check(0.25, 0.25, 5.5, 30.0, trimmed=True)

    def testSweptGroove(self):
        # ops#898 C1 (notes overflow-c-898c, T-C1a and T-C1b): the groove swept along a straight
        # spine, its faces on rectangles that stop at the wall: the same solid as the extruded
        # groove's, the lines crossing in front of the round (RB162's rf 5 and 5.5) and past it; the
        # last swept short of the sheet's reach ahead too (the studio's)
        for h, f, rho, a, swept in (
            (0.25, 0.75, 5.0, 30.0, 1.0),
            (0.25, 0.25, 5.5, 30.0, 1.0),
            (0.25, 1.0, 4.75, 30.0, 1.0),
            (0.0375, 0.225, 1.245, 8.4, 1.0),
            (0.25, 0.75, 5.0, 30.0, 0.4),
        ):
            with self.subTest(h=h, f=f, rho=rho, a=a, swept=swept):
                self.check(h, f, rho, a, swept=swept)

    def testSweptGrooveEndingInTheRoundsReachIsRefused(self):
        # ops#898 C1 (T-C1c): the swept groove's face short of what the round meets in front of the
        # wall. Cut obliquely: on the floor past the round's extent (its foot passes the foot test),
        # along the flat side's line past the crossing, but under the floor short of the crossing:
        # refused where the groove's face is checked against the run-on. Cut square short of the
        # crossing: its foot ends inside the round's extent on the floor, refused by the foot test
        # before the line is run on (the log names it; the message is today's)
        h, f, rho, a = 0.25, 0.75, 5.0, 30.0
        crossing = f / math.tan(math.radians(a))  # in front of the wall, inside the round's extent
        self.assertLess(crossing, self.r)
        # in front of the wall by 1.6 + 0.5 (z - 4): 1.6 on the floor, about 2.42 on the flat side's
        # line, short of the crossing below z 3.4, about 0.32 at the groove's bottom
        tilt = math.atan(0.5)
        oblique = self.base(h, f, rho, a, swept=1.0, cut=(V(0, 15 - 1.6, 4), V(0, -math.cos(tilt), -math.sin(tilt))))
        self.assertTrue(oblique.isValid())
        with self.assertRaises(Exception) as refused:
            oblique.makeFillet(self.r, [self.edges(oblique)[0]])
        self.assertIn("the groove's face ends short of the round's reach", str(refused.exception))
        square = self.base(h, f, rho, a, swept=1.0, cut=(V(0, 15 - 0.6 * crossing, 0), V(0, -1, 0)))
        self.assertTrue(square.isValid())
        with self.assertRaises(Exception) as refused:
            square.makeFillet(self.r, [self.edges(square)[0]])
        self.assertNotIn("the groove's", str(refused.exception))

    def testLinesCrossingOverTheRoundAreRefused(self):
        # f / tan a 0.30 < r, the crossing 0.50 over the floor where the round's section reaches
        # 0.60: the groove's line passes the flare's inside the round (not known);
        # and a corner where the flare would be
        # and a groove descending from the wall (not known)
        for kwargs in (
            {"h": 0.25, "f": 0.25, "rho": 5.5, "a": 40.0},
            {"h": 0.25, "f": 1.0, "rho": 4.75, "a": 30.0, "corner": True},
            {"h": 0.25, "f": 1.0, "rho": 4.75, "a": -20.0},
        ):
            with self.subTest(**kwargs):
                base = self.base(**kwargs)
                with self.assertRaises(Exception):
                    base.makeFillet(self.r, [self.edges(base)[0]])


class FlareRollOnFilletTest(unittest.TestCase):
    """ops#1040 E2, designed (notes fillet-notch-flare-1040e): GrooveFlareFilletTest's step, its opening
    through the rim without a flat side, its flare (radius rho, tangent to the block's top) rolled
    onto the round bottom (radius RC, axis h above the floor), and in front of the wall the plain
    groove (the half circle with flat sides) rising at the angle a. The floor/wall edge up to the
    opening is rounded (concave, r 1.5). Onshape (RB162, rf 5.75 / 6 / 6.5): one new face, the round
    bounded by the rim's profile run on level in front of the wall, not by the groove: dV over x < 20
    8.206364 / 8.202933 / 8.193813; the fork's on that model (its flare made by the fillet) to 1e-5"""

    RC = 3.0
    r = 1.5

    def rim(self, cx, y, h, rho, top, corner=False):
        """The rim's profile at y: the round bottom up to its tangent points with the flares, the flares
        up to the block's top (z 10), then straight up to top; corner: a straight side from the round
        bottom's tangent point instead of the flare (a kink there)"""
        zs = 4 + h
        zc = 10 - rho
        dx = math.sqrt((self.RC + rho) ** 2 - (zc - zs) ** 2)
        k = self.RC / (self.RC + rho)
        tl, tr = V(cx - dx * k, y, zs + (zc - zs) * k), V(cx + dx * k, y, zs + (zc - zs) * k)
        xl, xr = cx - dx, cx + dx
        edges = [Part.Arc(tl, V(cx, y, zs - self.RC), tr).toShape()]

        def flare(p, q, centre):
            # the arc from p to q about centre, through the middle of the two
            m = (p - centre) + (q - centre)
            m.normalize()
            return Part.Arc(p, centre + m * rho, q).toShape()

        if corner:
            edges.append(Part.makeLine(tr, V(xr, y, 10)))
        else:
            edges.append(flare(tr, V(xr, y, 10), V(xr, y, zc)))
        edges += [
            Part.makeLine(V(xr, y, 10), V(xr, y, top)),
            Part.makeLine(V(xr, y, top), V(xl, y, top)),
            Part.makeLine(V(xl, y, top), V(xl, y, 10)),
        ]
        if corner:
            edges.append(Part.makeLine(V(xl, y, 10), tl))
        else:
            edges.append(flare(V(xl, y, 10), tl, V(xl, y, zc)))
        return Part.Face(Part.Wire(edges))

    def groove(self, cx, h, a, skew=0.0):
        zs = 4 + h
        left, right = V(cx - self.RC, 15, zs), V(cx + self.RC, 15, zs)
        face = Part.Face(
            Part.Wire(
                [
                    Part.Arc(left, V(cx, 15, zs - self.RC), right).toShape(),
                    Part.makeLine(right, V(right.x, 15, 40)),
                    Part.makeLine(V(right.x, 15, 40), V(left.x, 15, 40)),
                    Part.makeLine(V(left.x, 15, 40), left),
                ]
            )
        )
        rad = math.radians(a)
        return face.extrude(V(14 * skew, -14 * math.cos(rad), 14 * math.sin(rad)))

    def step(self):
        return Part.makeBox(40, 20, 10).cut(Part.makeBox(40, 15, 6, V(0, 0, 4)))

    def base(self, h, rho, a, cx=20.0, corner=False, skew=0.0):
        rim = self.rim(cx, 15, h, rho, 12, corner).extrude(V(0, 7, 0))
        return self.step().cut(rim.fuse(self.groove(cx, h, a, skew)))

    def edges(self, shape):
        return OpeningEndFilletTest.edges(self, shape)

    def expected(self, h, rho, a, cx=20.0):
        """fillet(step) minus the rim, the groove and the rim's profile run on level in front of the
        wall above the floor"""
        step = self.step()
        rim = self.rim(cx, 15, h, rho, 12).extrude(V(0, 7, 0))
        level = self.rim(cx, 15, h, rho, 12).extrude(V(0, -10, 0)).common(Part.makeBox(60, 40, 40, V(-10, -10, 4)))
        edge = self.edges(step)
        self.assertEqual(len(edge), 1)
        return step.makeFillet(self.r, edge).cut(rim.fuse([self.groove(cx, h, a), level]))

    def check(self, h, rho, a, both=False):
        cx = 20.0
        base = self.base(h, rho, a, cx)
        self.assertTrue(base.isValid())
        # no flat side: the flare meets the round bottom on the wall
        self.assertFalse(
            [
                f
                for f in base.Faces
                if f.Surface.TypeId == "Part::GeomPlane"
                and abs(abs(f.Surface.Axis.x) - 1) < 1e-9
                and f.BoundBox.YMin > 15 - 1e-9
                and 10 < f.BoundBox.XMin < 30
            ]
        )
        edges = self.edges(base)
        picks = [edges[0], edges[-1]] if both else [edges[0]]
        got = base.makeFillet(self.r, picks)
        self.assertTrue(got.isValid())
        self.assertEqual(len(got.Solids), 1)
        self.assertEqual(len(got.Shells), 1)
        self.assertLess(base.cut(got).Volume, 1e-7)
        # (both: the expected solid's round runs along the whole edge, the two picks' ends included)
        box = Part.makeBox(42, 40, 40, V(-1, -10, -10)) if both else Part.makeBox(cx + 1, 40, 40, V(-1, -10, -10))
        want = self.expected(h, rho, a, cx).common(box)
        part = got.common(box)
        self.assertLess(part.cut(want).Volume + want.cut(part).Volume, 1e-5)
        self.assertEqual(len(got.Faces), len(base.Faces) + len(picks))
        rounds = [
            face
            for face in got.Faces
            if face.Surface.TypeId == "Part::GeomCylinder" and abs(face.Surface.Radius - self.r) < 1e-9
        ]
        self.assertEqual(len(rounds), len(picks))

    def testRoundEndsOnAFlareRolledOntoTheRoundBottom(self):
        # RB162's E2: rho 5.75 (the flat side of zero length), 6 and 6.5 (the flare meets the round
        # bottom 0.17 and 0.013 over the floor)
        for rho in (5.75, 6.0, 6.5):
            with self.subTest(rho=rho):
                self.check(0.25, rho, 30.0)
        # the round bottom's axis higher (the flare meets it 0.33 over the floor); a groove rising
        # only 2 degrees. (A level one, a 0, is the round bottom's own cylinder split at the wall:
        # P has a fourth edge, the design's E2 does not hold there and it is refused, loud; debt.)
        for h, rho, a in ((0.5, 6.0, 30.0), (0.25, 6.0, 2.0)):
            with self.subTest(h=h, rho=rho, a=a):
                self.check(h, rho, a)

    def testRoundsOnBothSidesOfARolledOnFlare(self):
        self.check(0.25, 6.0, 30.0, both=True)

    def walled(self, h, rho, a, b, rc=2.0, cx=20.0):
        """ops#898 C2 (notes overflow-c-898c, T-C2a; the oracle's RB183 and RB184): a second wall standing
        forward beside the opening (x 0..b, y 5..15), joined to the wall by a concave corner round rc;
        the opening's outline run on level over it (the flare passes onto the corner round, as
        Onshape's flare made by a fillet does). Returns the base and the chain along the floor: the
        wall's edge, the corner round's foot, the second wall's edge"""
        body = self.step().fuse(Part.makeBox(b, 10, 6, V(0, 5, 4))).removeSplitter()
        corner = [
            e
            for e in body.Edges
            if all(abs(v.X - b) < 1e-7 and abs(v.Y - 15) < 1e-7 for v in e.Vertexes)
        ]
        self.assertEqual(len(corner), 1)
        body = body.makeFillet(rc, corner)
        rim = self.rim(cx, 15, h, rho, 12).extrude(V(0, 7, 0))
        # (over the second wall and its corner round only: elsewhere in front of the wall it is air,
        # and a face in the floor's plane would imprint the floor at the groove's mouth)
        level = self.rim(cx, 15, h, rho, 12).extrude(V(0, -10, 0)).common(Part.makeBox(b + rc + 10.01, 40, 40, V(-10, -10, 4)))
        # (one flare face across the wall's plane, as the studio's: the rim's and the run-on's unified)
        base = body.cut(rim.fuse(level).removeSplitter().fuse(self.groove(cx, h, a)))
        on = lambda e, x=None, y=None: all(
            abs(v.Z - 4) < 1e-7 and (x is None or abs(v.X - x) < 1e-7) and (y is None or abs(v.Y - y) < 1e-7)
            for v in e.Vertexes
        )
        wall = [e for e in self.edges(base) if max(v.X for v in e.Vertexes) < cx]
        foot = [e for e in base.Edges if e.Curve.TypeId == "Part::GeomCircle" and on(e) and abs(e.Curve.Radius - rc) < 1e-9]
        side = [e for e in base.Edges if e.Curve.TypeId == "Part::GeomLine" and on(e, x=b)]
        self.assertEqual((len(wall), len(foot), len(side)), (1, 1, 1))
        return base, wall + foot + side

    def flareForward(self, base, rho):
        """How far the flare (the cylinder of radius rho along the wall's normal) reaches in front of
        the wall's plane y 15: one face, which also lies behind it (the face at the opening's end)"""
        flares = [
            f
            for f in base.Faces
            if f.Surface.TypeId == "Part::GeomCylinder"
            and abs(f.Surface.Radius - rho) < 1e-9
            and abs(abs(f.Surface.Axis.y) - 1) < 1e-9
            and f.BoundBox.XMin < 20
        ]
        self.assertEqual(len(flares), 1)
        self.assertGreater(flares[0].BoundBox.YMax, 16)
        return 15 - flares[0].BoundBox.YMin

    def testFlarePassingOntoACornerRound(self):
        # ops#898 C2 (T-C2a): the flare leaves the wall's plane onto the corner round above the
        # round's extent on the wall (RB183: at z 9.0; RB184: at z 6.26, between the round's top on
        # the wall and the rolling ball's top): the end at the opening is the long wall's (RB162's
        # rf 6, Onshape's in both rows), past the corner round's tangent line; one new face per edge
        # (Onshape's added material over the whole part, the corner included: RB183 6.415716, RB184
        # 5.331461)
        h, rho, a, cx = 0.25, 6.0, 30.0, 20.0
        for b, added in ((12.316625, 6.415716), (14.562139, 5.331461)):
            with self.subTest(b=b):
                base, chain = self.walled(h, rho, a, b)
                self.assertTrue(base.isValid())
                # the case: the flare's face comes in front of the wall's plane
                self.assertGreater(self.flareForward(base, rho), 1.0)
                got = base.makeFillet(self.r, chain)
                self.assertTrue(got.isValid())
                self.assertEqual(len(got.Solids), 1)
                self.assertEqual(len(got.Shells), 1)
                self.assertLess(base.cut(got).Volume, 1e-7)
                self.assertAlmostEqual(got.cut(base).Volume, added, delta=1e-5)
                self.assertEqual(len(got.Faces), len(base.Faces) + len(chain))
                box = Part.makeBox(cx - b - 2.05, 40, 40, V(b + 2.05, -10, -10))
                want = self.expected(h, rho, a, cx).common(box)
                part = got.common(box)
                self.assertLess(part.cut(want).Volume + want.cut(part).Volume, 1e-5)

    def testFlareForwardWithinTheRoundsHeightIsRefused(self):
        # ops#898 C2 (T-C2c): the corner round's tangent line close to the opening, so the flare
        # leaves the wall's plane about z 5.1, under the round's end on the wall (z 5.5): what the
        # tool fills meets the flare in front of the wall. Refused at the flare's test in the round's
        # height
        h, rho, a = 0.25, 6.0, 30.0
        base, chain = self.walled(h, rho, a, 14.9)
        self.assertTrue(base.isValid())
        self.assertGreater(self.flareForward(base, rho), 1.0)
        with self.assertRaises(Exception) as refused:
            base.makeFillet(self.r, chain)
        self.assertIn("the flare comes forward of the wall within the round's height", str(refused.exception))

    def testRolledOnFlareRefusals(self):
        # a groove descending from the wall (not known); a straight side leaving the round bottom at
        # a kink where the flare would be; a groove leaning towards the round, whose mouth in the
        # floor leaves the round bottom's outline (skeptic of the design, item 1); the flare meeting
        # the round bottom above its axis, where the groove's outline passes the level one (item 2)
        for kwargs in (
            {"h": 0.25, "rho": 6.0, "a": -20.0},
            {"h": 0.25, "rho": 6.0, "a": 30.0, "corner": True},
            {"h": 0.25, "rho": 6.0, "a": 30.0, "skew": -0.2},
            {"h": 0.25, "rho": 5.5, "a": 30.0},
        ):
            with self.subTest(**kwargs):
                base = self.base(**kwargs)
                with self.assertRaises(Exception):
                    base.makeFillet(self.r, [self.edges(base)[0]])


class StraightBSplineWallTest(unittest.TestCase):
    """ops#950: a rim loop with one wall edge down from a rim vertex that is a straight
    B-spline (degree 1, two poles), as a Boolean or an import leaves it (OW Screw Lid #50: its R36
    wall's split, one of 400 rim vertices). The direct rim builder refused the whole loop for it
    ("not square to the plane face"), and the general construction rounded it corner by corner:
    14 s for 12 edges, past 28 minutes for 400. Designed: a ring of radius 36 with three ridges
    (per ridge two r 0.4 discs on the ring 0.301 degrees apart and the sector between them out to
    36.4: arcs only, reflex plan corners with a circle at the ridges' feet), its top face's outer
    wire rounded by 0.2. The same solid with that one edge's line written as a B-spline must give
    the line's result"""

    RC, S, T, r = 36.0, 0.4, 4.0, 0.2
    DELTA = math.radians(0.1505)

    def ring(self):
        pieces = []
        for i in range(3):
            a = i * 2 * math.pi / 3
            for b in (a - self.DELTA, a + self.DELTA):
                c = V(self.RC * math.cos(b), self.RC * math.sin(b), 0)
                disc = Part.makeCylinder(self.S, self.T, c)
                disc.rotate(c, V(0, 0, 1), math.degrees(b) + 180.0)  # its seam inside the ring
                pieces.append(disc)
            sector = Part.makeCylinder(
                self.RC + self.S, self.T, V(0, 0, 0), V(0, 0, 1), math.degrees(2 * self.DELTA)
            )
            sector.rotate(V(0, 0, 0), V(0, 0, 1), math.degrees(a - self.DELTA))
            pieces.append(sector)
        body = Part.makeCylinder(self.RC, self.T).fuse(pieces).removeSplitter()
        return body.cut(Part.makeCylinder(30.0, self.T)).removeSplitter()

    def top(self, shape):
        faces = [
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomPlane" and abs(f.CenterOfMass.z - self.T) < 1e-9
        ]
        self.assertEqual(len(faces), 1)
        return faces[0]

    def withBSplineWall(self, shape):
        top = self.top(shape)
        for v in top.OuterWire.Vertexes:
            for e in shape.Edges:
                if (
                    e.Curve.TypeId == "Part::GeomLine"
                    and abs(e.Curve.Direction.z) > 0.99
                    and any(x.isSame(v) for x in e.Vertexes)
                ):
                    bs = Part.BSplineCurve()
                    bs.buildFromPoles([x.Point for x in e.Vertexes], False, 1)
                    straight = Part.Edge(bs, bs.FirstParameter, bs.LastParameter)
                    out = shape.replaceShape([(e, straight)])
                    out.fix(1e-7, 1e-7, 1e-7)
                    return Part.Solid(Part.Shell(out.Shells[0].Faces))
        self.fail("no wall line at a rim vertex")

    def testStraightBSplineWallKeepsTheDirectBuilder(self):
        plain = self.ring()
        bent = self.withBSplineWall(plain)
        self.assertTrue(bent.isValid())
        self.assertEqual(
            [e.Curve.TypeId for e in bent.Edges].count("Part::GeomBSplineCurve"), 1
        )
        expected = plain.makeFillet(self.r, self.top(plain).OuterWire.Edges)
        start = time.perf_counter()
        result = bent.makeFillet(self.r, self.top(bent).OuterWire.Edges)
        elapsed = time.perf_counter() - start
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), len(expected.Faces))
        # The general construction's result is 4e-6 off the direct builder's
        self.assertAlmostEqual(result.Volume, expected.Volume, delta=1e-8)
        self.assertAlmostEqual(result.Area, expected.Area, delta=1e-7)
        self.assertLess(elapsed, 5.0)


class InvalidResultWiderScopeTest(unittest.TestCase):
    """ops#989 (Runner #21): OCCT's fillet returns an invalid shape where the round takes its
    strip's whole width, and the exact construction, asked without its wider scope, refused it
    ("the plane at the end of an arc does not contain its axis"): the feature failed with
    "Resulting shape is invalid". Onshape builds it. After an invalid result's refusal the
    construction is asked once more with the wider scope. Designed: a ring (R 100, inner 75, height
    20) with a step (R 95 up to 28), so the top strip beside the outer arc is 5 wide, kept between
    the chord planes x = -40 and x = 40 (y > 0), which miss the axis; R = 5 on both outer arcs. The
    expected result is the base less the two corner rings (a square of side 5 less its quarter
    disc, revolved), kept between the chord planes"""

    R, rr, H = 100.0, 5.0, 20.0

    def base(self):
        R, rr, H = self.R, self.rr, self.H
        ring = Part.makeCylinder(R, H).cut(Part.makeCylinder(R - 25, H))
        step = Part.makeCylinder(R - rr, H + 8).cut(Part.makeCylinder(R - 25, H + 8))
        box = Part.makeBox(80, 400, 100, V(-40, 0, -10))
        return ring.fuse(step).removeSplitter().common(box).removeSplitter(), box

    def corner_ring(self, z0, up):
        R, rr = self.R, self.rr
        zc = z0 - rr if up else z0 + rr
        centre, corner = V(R - rr, 0, zc), V(R, 0, z0)
        a0, a1 = V(R - rr, 0, z0), V(R, 0, zc)
        middle = centre + (corner - centre).normalize() * rr
        section = Part.Face(
            Part.Wire([Part.makeLine(a0, corner), Part.makeLine(corner, a1), Part.Arc(a1, middle, a0).toShape()])
        )
        return section.revolve(V(0, 0, 0), V(0, 0, 1), 360)

    def testRoundAtTheStripsWidthBuilds(self):
        shape, box = self.base()
        arcs = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomCircle" and abs(e.Curve.Radius - self.R) < 1e-9 and not e.isClosed()
        ]
        self.assertEqual(len(arcs), 2)
        tools = self.corner_ring(self.H, True).fuse(self.corner_ring(0.0, False)).common(box)
        expected = shape.cut(tools).removeSplitter()
        doc = FreeCAD.newDocument("InvalidResultWiderScope")
        try:
            ends = [(tuple(a.Vertexes[0].Point), tuple(a.Vertexes[1].Point)) for a in arcs]
            fillet, _ = dressed_in_a_body(doc, "Fillet", shape, ends[0], self.rr, ends[1])
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
            result = fillet.Shape
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            self.assertAlmostEqual(result.Volume - shape.Volume, expected.Volume - shape.Volume, delta=1e-6)
            self.assertLess(result.cut(expected).Volume + expected.cut(result).Volume, 1e-6)
            self.assertEqual(len(result.Faces), len(expected.Faces))
        finally:
            FreeCAD.closeDocument(doc.Name)


class RuledChamferTest(unittest.TestCase):
    """ops#987 (Runner Clamp #14): a chamfer of a straight edge between a plane strip and a cylinder
    along it, its width the strip's whole width. OCCT fails at that limit, and the exact
    construction had no chamfer of such an edge ("a chamfer of a straight edge on a cylinder").
    Onshape builds it: its line on the plane at the width from the edge, on the cylinder at the
    same straight-line distance from the edge, and the strip vanishes. Designed: a ring segment
    (outer R 100 from -20 to 0 deg, a radial strip 2 wide at 0 deg, a floor arc of radius 98 from 0
    to 20 deg, inner radius 88), extruded 20; the chamfer of the straight edge at (100, 0) between
    the strip and the outer cylinder. The expected result is the base less the corner's region cut
    off by the chord between the two lines"""

    R, w, L = 100.0, 2.0, 20.0

    def base(self):
        R, w = self.R, self.w
        t0, t1, t2 = math.radians(-20), 0.0, math.radians(20)

        def pt(rad, t):
            return V(rad * math.cos(t), rad * math.sin(t), 0)

        profile = [
            Part.Arc(pt(R, t0), pt(R, (t0 + t1) / 2), pt(R, t1)).toShape(),
            Part.makeLine(pt(R, t1), pt(R - w, t1)),
            Part.Arc(pt(R - w, t1), pt(R - w, (t1 + t2) / 2), pt(R - w, t2)).toShape(),
            Part.makeLine(pt(R - w, t2), pt(R - 12, t2)),
            Part.Arc(pt(R - 12, t2), pt(R - 12, (t0 + t2) / 2), pt(R - 12, t0)).toShape(),
            Part.makeLine(pt(R - 12, t0), pt(R, t0)),
        ]
        return Part.Face(Part.Wire(profile)).extrude(V(0, 0, self.L))

    def expected(self, shape, width):
        corner = V(self.R, 0, 0)
        on_plane = V(self.R - width, 0, 0)
        theta = -2 * math.asin(width / (2 * self.R))
        on_cylinder = V(self.R * math.cos(theta), self.R * math.sin(theta), 0)
        chord = on_cylinder - on_plane
        out = corner - (on_plane + on_cylinder) * 0.5
        out = out - chord * (out.dot(chord) / chord.dot(chord))
        out.normalize()
        beyond = Part.Face(
            Part.makePolygon([on_plane, on_cylinder, on_cylinder + out * 5, on_plane + out * 5, on_plane])
        ).extrude(V(0, 0, self.L))
        return shape.cut(beyond).removeSplitter()

    def chamfer(self, width):
        shape = self.base()
        doc = FreeCAD.newDocument("RuledChamfer")
        try:
            chamfer, _ = dressed_in_a_body(doc, "Chamfer", shape, ((self.R, 0, 0), (self.R, 0, self.L)), width)
            self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
            result = chamfer.Shape.copy()
        finally:
            FreeCAD.closeDocument(doc.Name)
        expected = self.expected(shape, width)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(result.Volume - shape.Volume, expected.Volume - shape.Volume, delta=1e-6)
        self.assertLess(result.cut(expected).Volume + expected.cut(result).Volume, 1e-6)
        self.assertEqual(len(result.Faces), len(expected.Faces))
        return result, shape

    def testBelowTheStripsWidthIsOcctsChamfer(self):
        self.chamfer(0.9 * self.w)

    def testAtTheStripsWidthTheStripVanishes(self):
        result, shape = self.chamfer(self.w)
        self.assertEqual(len(result.Faces), len(shape.Faces))


class MitreRunOnTest(unittest.TestCase):
    """ops#918 (NS44 Test Tube Nest #48, FGF-FF1010 Case #25): a round of r along a line L whose
    end runs into the mitre E of two earlier rounds of q < r (tangent propagation picks E with L).
    No round of r exists along E and OCCT fails; Onshape's result is the two features in the other
    order: L's round runs on to the earlier rounds' plane F, with a torus at its foot (minor radius
    q, major r - q, a quarter turn). Designed: a pocket's floor rounds and its inside corner
    (concave), a box's bottom rim rounds and its vertical edge (convex), q 2, r 5. Per corner the
    volume changes by +-[A (|L| + q) + (pi/2 - 2) K], A = r^2 (1 - pi/4), K = (1 - pi/4) q^2 (r - q)
    + q^3/6 (notes/fillet-mitre-runon-918.md, skeptic 5): +-51.972893 for |L| 8"""

    q, r = 2.0, 5.0

    @staticmethod
    def change(r, q, length):
        s = 1 - math.pi / 4
        k = s * q * q * (r - q) + q**3 / 6
        return r * r * s * (length + q) + (math.pi / 2 - 2) * k

    @staticmethod
    def section(rho0, z0, q, axis, toward):
        """The earlier round's section at the new round's foot, in the meridian plane"""

        def p(rho, z):
            return V(axis.x + toward.x * rho, axis.y + toward.y * rho, z)

        c = (rho0 - q, z0 + q)
        m = (c[0] + q / math.sqrt(2), c[1] - q / math.sqrt(2))
        wire = Part.Wire(
            [
                Part.makeLine(p(rho0, z0), p(rho0 - q, z0)),
                Part.Arc(p(rho0 - q, z0), p(*m), p(rho0, z0 + q)).toShape(),
                Part.makeLine(p(rho0, z0 + q), p(rho0, z0)),
            ]
        )
        return Part.Face(wire)

    @staticmethod
    def column(corner, r, z0, z1):
        square = Part.makeBox(r, r, z1 - z0, V(corner.x, corner.y, z0))
        return square.cut(Part.makeCylinder(r, z1 - z0 + 2, V(corner.x + r, corner.y + r, z0 - 1)))

    def pocket(self, q=None, width=20.0, boss=None):
        """A block 40 x 40 x 20 with a pocket width x 20 x 10 deep at (10, 10), its floor edges
        rounded by q"""
        q = self.q if q is None else q
        block = Part.makeBox(40, 40, 20).cut(Part.makeBox(width, 20, 10, V(10, 10, 10)))
        if boss is not None:
            block = block.fuse(boss).removeSplitter()
        floor = [
            e
            for e in block.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMax - 10) < 1e-9
            and abs(e.BoundBox.ZMin - 10) < 1e-9
            and 10 - 1e-9 < e.BoundBox.XMin
            and e.BoundBox.XMax < 10 + width + 1e-9
            and 10 - 1e-9 < e.BoundBox.YMin
            and e.BoundBox.YMax < 30 + 1e-9
        ]
        self.assertEqual(len(floor), 4)
        return block.makeFillet(q, floor)

    def rimmed(self, q=None, top=False):
        """A box 20 x 20 x 10, its bottom edges (and its top ones) rounded by q"""
        q = self.q if q is None else q
        box = Part.makeBox(20, 20, 10)
        rim = [
            e
            for e in box.Edges
            if e.BoundBox.ZMax < 1e-9 or (top and e.BoundBox.ZMin > 10 - 1e-9)
        ]
        return box.makeFillet(q, rim)

    def picks(self, shape, x, y):
        """The vertical line at (x, y) and the mitre at its lower end"""
        lines = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.XMin - x) < 1e-7
            and abs(e.BoundBox.XMax - x) < 1e-7
            and abs(e.BoundBox.YMin - y) < 1e-7
            and abs(e.BoundBox.YMax - y) < 1e-7
        ]
        self.assertEqual(len(lines), 1)
        line = lines[0]
        low = min(line.Vertexes, key=lambda v: v.Point.z)
        mitres = [
            e
            for e in shape.Edges
            if not e.isSame(line)
            and e.Curve.TypeId != "Part::GeomLine"
            and any(v.isSame(low) for v in e.Vertexes)
        ]
        self.assertEqual(len(mitres), 1)
        return [line, mitres[0]]

    def assertBuilt(self, base, result, expected, change, corner):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), len(base.Faces) + 2)
        self.assertAlmostEqual(result.Volume - base.Volume, change, delta=1e-6)
        self.assertLess(result.cut(expected).Volume + expected.cut(result).Volume, 1e-6)
        # No mitre left at the rounded corner (the other corners keep theirs)
        near = [
            e
            for e in result.Edges
            if e.Curve.TypeId == "Part::GeomEllipse"
            and abs(e.BoundBox.Center.x - corner[0]) < self.r
            and abs(e.BoundBox.Center.y - corner[1]) < self.r
        ]
        self.assertEqual(near, [])

    def testConcaveCornerRunsOnToTheFloor(self):
        base = self.pocket()
        axis = V(10 + self.r, 10 + self.r, 0)
        torus = self.section(self.r, 10, self.q, axis, V(-1, 0, 0)).revolve(axis, V(0, 0, 1), 90)
        expected = base.fuse([self.column(V(10, 10, 0), self.r, 10, 20), torus]).removeSplitter()
        for picks in (self.picks(base, 10, 10), list(reversed(self.picks(base, 10, 10)))):
            result = base.makeFillet(self.r, picks)
            self.assertBuilt(base, result, expected, self.change(self.r, self.q, 8.0), (10, 10))
            self.assertAlmostEqual(self.change(self.r, self.q, 8.0), 51.972893, delta=1e-6)

    def testConvexEdgeRunsOnToTheBottom(self):
        base = self.rimmed()
        axis = V(self.r, self.r, 0)
        torus = self.section(self.r, 0, self.q, axis, V(-1, 0, 0)).revolve(axis, V(0, 0, 1), 90)
        expected = base.cut([self.column(V(0, 0, 0), self.r, 0, 10), torus]).removeSplitter()
        result = base.makeFillet(self.r, self.picks(base, 0, 0))
        self.assertBuilt(base, result, expected, -self.change(self.r, self.q, 8.0), (0, 0))

    def testAtOtherSizes(self):
        # Built at size, not scaled after: the tools' common with the base was 0.1-0.5 % off at
        # some sizes and the exact cut lost the solid at others (review fix918-r1, L2); r = 2q,
        # where OCCT's revolution may be a surface of revolution, not a torus (L1)
        s = 1 - math.pi / 4
        for q, r in ((self.q, self.r), (2.0, 4.0), (2.5, 5.0)):
            for k in (1.5, 3.0, 10.0, 50.0, 200.0):
                for convex in (True, False):
                    with self.subTest(q=q, r=r, k=k, convex=convex):
                        if convex:
                            box = Part.makeBox(20 * k, 20 * k, 10 * k)
                            rim = [e for e in box.Edges if e.BoundBox.ZMax < 1e-9 * k]
                            base, x = box.makeFillet(q * k, rim), 0.0
                        else:
                            block = Part.makeBox(40 * k, 40 * k, 20 * k).cut(
                                Part.makeBox(20 * k, 20 * k, 10 * k, V(10 * k, 10 * k, 10 * k))
                            )
                            tol = 1e-7 * k
                            floor = [
                                e
                                for e in block.Edges
                                if e.Curve.TypeId == "Part::GeomLine"
                                and abs(e.BoundBox.ZMax - 10 * k) < tol
                                and abs(e.BoundBox.ZMin - 10 * k) < tol
                                and 10 * k - tol < e.BoundBox.XMin
                                and e.BoundBox.XMax < 30 * k + tol
                                and 10 * k - tol < e.BoundBox.YMin
                                and e.BoundBox.YMax < 30 * k + tol
                            ]
                            self.assertEqual(len(floor), 4)
                            base, x = block.makeFillet(q * k, floor), 10.0 * k
                        tol = 1e-7 * k
                        line = [
                            e
                            for e in base.Edges
                            if e.Curve.TypeId == "Part::GeomLine"
                            and abs(e.BoundBox.XMin - x) < tol
                            and abs(e.BoundBox.XMax - x) < tol
                            and abs(e.BoundBox.YMin - x) < tol
                            and abs(e.BoundBox.YMax - x) < tol
                        ]
                        self.assertEqual(len(line), 1)
                        result = base.makeFillet(r * k, line)
                        self.assertTrue(result.isValid())
                        self.assertEqual(len(result.Faces), len(base.Faces) + 2)
                        K = s * q * q * (r - q) + q**3 / 6
                        change = (r * r * s * 10 + (math.pi / 2 - 2) * K) * k**3
                        self.assertAlmostEqual(
                            result.Volume - base.Volume,
                            -change if convex else change,
                            delta=1e-6 * change,
                        )

    def testTheRestIsRoundedOnTheResult(self):
        # One corner and a plain edge elsewhere: the block's top front edge, a straight round
        # between its end faces
        base = self.pocket()
        plain = [
            e
            for e in base.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and e.BoundBox.YMax < 1e-9
            and e.BoundBox.ZMin > 20 - 1e-9
        ]
        self.assertEqual(len(plain), 1)
        result = base.makeFillet(self.r, self.picks(base, 10, 10) + plain)
        self.assertTrue(result.isValid())
        straight = -(1 - math.pi / 4) * self.r * self.r * 40
        self.assertAlmostEqual(
            result.Volume - base.Volume, self.change(self.r, self.q, 8.0) + straight, delta=1e-5
        )

    def assertRefused(self, base, picks, r=None):
        """Not built by the run-on: an error, or (where OCCT builds it) no torus of the run-on's"""
        r = self.r if r is None else r
        try:
            result = base.makeFillet(r, picks)
        except Exception:
            return
        tori = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomToroid"
            and abs(f.Surface.MinorRadius - self.q) < 1e-6
            and abs(f.Surface.MajorRadius - (r - self.q)) < 1e-6
        ]
        self.assertEqual(tori, [])

    def assertRunOnOf(self, base, result, r, q, kind, change):
        """One corner built: valid, 2 faces more, no B-spline face, the round's cylinder and the
        corner face of the kind given, the volume changed by the closed form"""
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(base.Faces) + 2)
        types = [f.Surface.TypeId for f in result.Faces]
        self.assertNotIn("Part::GeomBSplineSurface", types)
        self.assertNotIn("Part::GeomToroid", types)
        self.assertEqual(types.count(kind), 1)
        if kind == "Part::GeomSphere":
            sphere = [f for f in result.Faces if f.Surface.TypeId == kind][0]
            self.assertAlmostEqual(sphere.Surface.Radius, q, delta=1e-9)
            # A quarter turn of a quarter sphere: (pi / 2) q^2
            self.assertAlmostEqual(sphere.Area, math.pi / 2 * q * q, delta=1e-6)
        self.assertAlmostEqual(result.Volume - base.Volume, change, delta=1e-5)

    def testEqualRadiiBuildASphere(self):
        # ops#1025: at r = q the torus's major radius is 0, and Onshape's corner is a sphere q
        # (oracle RB15, RB27); before, refused and OCCT failed. q = r = 5, |L| 5
        base = self.pocket(q=self.r)
        result = base.makeFillet(self.r, self.picks(base, 10, 10))
        self.assertRunOnOf(
            base, result, self.r, self.r, "Part::GeomSphere", self.change(self.r, self.r, 5.0)
        )

    def testSpindleRangeBuilds(self):
        # ops#1024: r 3, q 2, r in (q, 2q): Onshape's torus of major r - q below its minor (oracle
        # RB10-RB12); OCCT's revolution stores it as a surface of revolution. Before, refused
        base = self.pocket()
        result = base.makeFillet(3.0, self.picks(base, 10, 10))
        self.assertRunOnOf(
            base, result, 3.0, self.q, "Part::GeomSurfaceOfRevolution", self.change(3.0, self.q, 8.0)
        )

    def testBelowTheEarlierRadiusRefused(self):
        # r below q: Onshape's corner is a free-form patch (oracle RB27), not this rule
        base = self.pocket(q=self.r)
        self.assertRefused(base, self.picks(base, 10, 10), r=4.0)
        try:
            result = base.makeFillet(4.0, self.picks(base, 10, 10))
        except Exception:
            return
        types = [f.Surface.TypeId for f in result.Faces]
        self.assertNotIn("Part::GeomSphere", types)
        self.assertNotIn("Part::GeomSurfaceOfRevolution", types)

    @staticmethod
    def wallHole(x, z, radius, y0=0.0, depth=10.0):
        """A hole into the wall y = y0 + depth from y0, about (x, z)"""
        return Part.makeCylinder(radius, depth, V(x, y0, z), V(0, 1, 0))

    @staticmethod
    def planesOn(shape, y):
        return [
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.BoundBox.YMin - y) < 1e-7
            and abs(f.BoundBox.YMax - y) < 1e-7
        ]

    def testHoleTangentToBothLinesPinchesTheWall(self):
        # ops#1038 (NS44 Test Tube Nest #48 "Case Corners"): a hole through the corner's wall
        # y = 10 whose rim touches both the floor round's tangent line z = 12 and the new round's
        # x = 15 (the base by Booleans: the floor's round on the holed block fails at Part level,
        # a separate defect). The wall comes out in two faces at the touch points, which the
        # run-ons' face count refused (and OCCT failed, naming the ellipse). As Onshape's: the two
        # features in the other order, the wall in two faces (fr1040). The hole only touches the
        # tools, so the corner's volume is the closed form
        h = 2.5
        hole = self.wallHole(15 + h, 12 + h, h)
        base = self.pocket().cut(hole)
        result = base.makeFillet(self.r, self.picks(base, 10, 10))
        axis = V(10 + self.r, 10 + self.r, 0)
        torus = self.section(self.r, 10, self.q, axis, V(-1, 0, 0)).revolve(axis, V(0, 0, 1), 90)
        expected = (
            self.pocket()
            .fuse([self.column(V(10, 10, 0), self.r, 10, 20), torus])
            .removeSplitter()
            .cut(hole)
        )
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), len(base.Faces) + 3)
        self.assertAlmostEqual(
            result.Volume - base.Volume, self.change(self.r, self.q, 8.0), delta=1e-6
        )
        self.assertLess(result.cut(expected).Volume + expected.cut(result).Volume, 1e-6)
        self.assertEqual(len(self.planesOn(result, 10)), 2)

    def testHoleTangentToTheNewLineOnlyStillBuilds(self):
        # The same hole 1 higher touches only the new round's tangent line: the wall stays one
        # face (built before ops#1038 too)
        h = 2.5
        base = self.pocket().cut(self.wallHole(15 + h, 13 + h, h))
        result = base.makeFillet(self.r, self.picks(base, 10, 10))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(base.Faces) + 2)
        self.assertAlmostEqual(
            result.Volume - base.Volume, self.change(self.r, self.q, 8.0), delta=1e-6
        )

    def testHoleCoveredByTheColumnRefused(self):
        # A hole through the wall across the new round's tangent line x = 15: the column closes
        # its mouth, the volume is the closed form, and the body is not the other order's (by
        # 0.642; skeptic of the ops#1038 design). The column's face over the mouth faces away
        # from the wall: not a piece of it, refused (as the face count refused it before)
        base = self.pocket().cut(self.wallHole(15, 15, 2.0))
        self.assertRefused(base, self.picks(base, 10, 10))
        # The user is told the run-ons' reason, not only the construction's ellipse (ops#1038)
        with self.assertRaises(Exception) as raised:
            base.makeFillet(self.r, self.picks(base, 10, 10))
        self.assertIn("the mitre run-ons refused: ", str(raised.exception))

    def testConvexHoleTangentToBothLinesPinchesTheWall(self):
        # The convex corner (a box's bottom rim q 2, its edge (0, 0) r 5) with a blind hole 3 deep
        # into the wall y = 0 tangent to the new round's line x = 5 and the rim round's z = 2: the
        # wall in two faces, the corner's volume the closed form (the other order's body V
        # 3823.517508, skeptic of the ops#1038 design)
        h = 2.5
        base = self.rimmed().cut(self.wallHole(5 + h, 2 + h, h, depth=3.0))
        result = base.makeFillet(self.r, self.picks(base, 0, 0))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), len(base.Faces) + 3)
        self.assertAlmostEqual(
            base.Volume - result.Volume, self.change(self.r, self.q, 8.0), delta=1e-6
        )
        self.assertAlmostEqual(result.Volume, 3823.517508, delta=1e-5)
        self.assertEqual(len(self.planesOn(result, 0)), 2)

    def testBumpInTheKiteRefused(self):
        # A bump on wall x = 10 within the new round's reach, above the floor rounds
        bump = Part.makeBox(0.5, 0.5, 1, V(10, 11, 15))
        base = self.pocket(boss=bump)
        self.assertRefused(base, self.picks(base, 10, 10))

    def testTwoCornersOnAShortWallRefused(self):
        # A pocket 8 wide: two corners 8 apart on one floor round, less than 2r
        base = self.pocket(width=8.0)
        self.assertRefused(base, self.picks(base, 10, 10) + self.picks(base, 18, 10))

    def testMitreAtBothEndsRefused(self):
        base = self.rimmed(top=True)
        line = self.picks(base, 0, 0)
        high = max(line[0].Vertexes, key=lambda v: v.Point.z)
        upper = [
            e
            for e in base.Edges
            if not e.isSame(line[0])
            and e.Curve.TypeId != "Part::GeomLine"
            and any(v.isSame(high) for v in e.Vertexes)
        ]
        self.assertEqual(len(upper), 1)
        self.assertRefused(base, line + upper)

    def testConvexEdgeIntoConcaveRoundsRefused(self):
        # A boss's vertical edge whose foot edges on the plate are rounded concave (skeptic 1)
        body = Part.makeBox(40, 40, 10).fuse(Part.makeBox(20, 20, 10, V(10, 10, 10))).removeSplitter()
        foot = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMin - 10) < 1e-9
            and abs(e.BoundBox.ZMax - 10) < 1e-9
            and 10 - 1e-9 < e.BoundBox.XMin
            and e.BoundBox.XMax < 30 + 1e-9
            and 10 - 1e-9 < e.BoundBox.YMin
            and e.BoundBox.YMax < 30 + 1e-9
        ]
        self.assertEqual(len(foot), 4)
        base = body.makeFillet(self.q, foot)
        self.assertRefused(base, self.picks(base, 10, 10))

    def testTheLineAloneTakesTheMitreByTangency(self):
        # Only L picked: the mitre comes in by tangent propagation, as in a rebuilt document
        base = self.pocket()
        axis = V(10 + self.r, 10 + self.r, 0)
        torus = self.section(self.r, 10, self.q, axis, V(-1, 0, 0)).revolve(axis, V(0, 0, 1), 90)
        expected = base.fuse([self.column(V(10, 10, 0), self.r, 10, 20), torus]).removeSplitter()
        result = base.makeFillet(self.r, self.picks(base, 10, 10)[:1])
        self.assertBuilt(base, result, expected, self.change(self.r, self.q, 8.0), (10, 10))
        rimmed = self.rimmed()
        axis = V(self.r, self.r, 0)
        torus = self.section(self.r, 0, self.q, axis, V(-1, 0, 0)).revolve(axis, V(0, 0, 1), 90)
        expected = rimmed.cut([self.column(V(0, 0, 0), self.r, 0, 10), torus]).removeSplitter()
        result = rimmed.makeFillet(self.r, self.picks(rimmed, 0, 0)[:1])
        self.assertBuilt(rimmed, result, expected, -self.change(self.r, self.q, 8.0), (0, 0))


class MitreRunOnAngleTest(unittest.TestCase):
    """ops#1020: the mitre run-on corner of MitreRunOnTest (ops#918) at wall angles other than 90
    degrees. A plate whose rim is rounded first with q leaves a mitre ellipse at each corner; then
    each vertical line is rounded with r, tangent propagation adding its ellipse. Onshape builds, at
    every N 4, 6, 8 and r / q 2 to 15, a cylinder r along the line down to the rim's plane with a
    torus at its foot (major r - q, minor q): the solid of the other order (oracle RB8). Per convex
    corner of angle t the volume falls by A h + (pi - t - 2c) K, c = cot(t / 2), A = r^2 (c -
    (pi - t) / 2), K = (1 - pi/4) q^2 (r - q) + q^3 / 6 (notes/fillet-mitre-angle-1020-design.md).
    Designed: a regular N-gon across flats 60, a vertex on +x, 3 thick, q 1.5, so h 3"""

    q, thick, flats = 1.5, 3.0, 60.0

    @classmethod
    def change(cls, r, t, h=None):
        """The volume a convex corner of angle t takes"""
        h = cls.thick if h is None else h
        q = cls.q
        c = 1 / math.tan(t / 2)
        k = (1 - math.pi / 4) * q * q * (r - q) + q**3 / 6
        return r * r * (c - (math.pi - t) / 2) * h + (math.pi - t - 2 * c) * k

    def prism(self, points):
        return Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, 0, self.thick))

    def polygon(self, n):
        rad = self.flats / 2 / math.cos(math.pi / n)
        return [
            V(rad * math.cos(2 * math.pi * k / n), rad * math.sin(2 * math.pi * k / n), 0)
            for k in range(n)
        ]

    def top(self, shape):
        return [
            e for e in shape.Edges if all(abs(v.Point.z - self.thick) < 1e-9 for v in e.Vertexes)
        ]

    def rimmed(self, prism):
        return prism.makeFillet(self.q, self.top(prism))

    @staticmethod
    def vertical(shape):
        return [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.tangentAt(e.FirstParameter).z) > 0.999
        ]

    @staticmethod
    def at(edges, point, tol=1e-6):
        """The edges whose bound box holds the point in x and y"""
        return [
            e
            for e in edges
            if e.BoundBox.XMin - tol < point.x < e.BoundBox.XMax + tol
            and e.BoundBox.YMin - tol < point.y < e.BoundBox.YMax + tol
        ]

    def chain(self, base, corners=None):
        """The vertical lines (at the corners given, else all) and their mitre ellipses"""
        lines = self.vertical(base)
        if corners is not None:
            lines = [e for c in corners for e in self.at(lines, c)]
        mitres = [
            e
            for e in base.Edges
            if e.Curve.TypeId == "Part::GeomEllipse"
            and any(v.isSame(w) for line in lines for v in e.Vertexes for w in line.Vertexes)
        ]
        self.assertEqual(len(mitres), len(lines))
        return lines + mitres

    def tori(self, result, r):
        """The run-on's tori (for r in (q, 2q], OCCT's revolution may be a surface of revolution;
        at r = q a sphere q, ops#1025)"""
        if abs(r - self.q) < 1e-9:
            return [
                f
                for f in result.Faces
                if f.Surface.TypeId == "Part::GeomSphere" and abs(f.Surface.Radius - self.q) < 1e-9
            ]
        return [
            f
            for f in result.Faces
            if (
                f.Surface.TypeId == "Part::GeomToroid"
                and abs(f.Surface.MinorRadius - self.q) < 1e-6
                and abs(f.Surface.MajorRadius - (r - self.q)) < 1e-6
            )
            or f.Surface.TypeId == "Part::GeomSurfaceOfRevolution"
        ]

    def assertRunOn(self, base, result, corners, r, change):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), len(base.Faces) + 2 * corners)
        types = [f.Surface.TypeId for f in result.Faces]
        self.assertNotIn("Part::GeomBSplineSurface", types)
        cylinders = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomCylinder"
            and abs(f.Surface.Radius - r) < 1e-6
            and abs(f.Surface.Axis.z) > 0.999  # not the rim's, of radius q
        ]
        self.assertEqual(len(cylinders), corners)
        self.assertEqual(len(self.tori(result, r)), corners)
        # OCCT's volume of the rim-first plate is about 2e-9 of it off the closed form (1.5e-5 at
        # N 4, the same at every r)
        self.assertAlmostEqual(
            base.Volume - result.Volume, change, delta=2e-9 * base.Volume + 1e-6
        )

    def otherOrder(self, prism, r, corners=None):
        lines = self.vertical(prism)
        if corners is not None:
            lines = [e for c in corners for e in self.at(lines, c)]
        first = prism.makeFillet(r, lines)
        return first.makeFillet(self.q, self.top(first))

    def assertSame(self, a, b):
        self.assertLess(a.cut(b).Volume + b.cut(a).Volume, 1e-6)

    # Oracle RB8 (notes/onshape-facts.md): N, r, volume, area, faces
    rows = (
        (6, 3.0, 9245.958122, 6713.743352, 26),
        (6, 4.5, 9235.540619, 6704.207219, 26),
        (6, 22.5, 8770.928645, 6363.372330, 26),
        (8, 3.0, 8847.878691, 6426.607625, 34),
        (8, 6.0, 8834.435949, 6414.880139, 34),
        (8, 22.5, 8594.366046, 6239.622419, 34),
        (4, 3.0, 10664.441424, 7736.899038, 18),
        (4, 22.5, 9400.077201, 6804.332520, 18),
    )

    def testOracleRows(self):
        # Before ops#1020: N 6 r 4.5 and 22.5, N 8 r 22.5 raised; N 6 r 3 and N 8 r 3 and 6 had
        # OCCT's B-spline faces at the corners
        for n, r, volume, area, faces in self.rows:
            with self.subTest(n=n, r=r):
                prism = self.prism(self.polygon(n))
                base = self.rimmed(prism)
                t = math.pi - 2 * math.pi / n
                result = base.makeFillet(r, self.chain(base))
                self.assertRunOn(base, result, n, r, n * self.change(r, t))
                self.assertEqual(len(result.Faces), faces)
                self.assertAlmostEqual(result.Volume, volume, delta=1e-5)
                self.assertAlmostEqual(result.Area, area, delta=1e-5)
                self.assertSame(result, self.otherOrder(prism, r))

    def testTenTimesTheSize(self):
        # N 6 r / q 4 at 10x: the run-on's Boolean returned the torus's tangent end arc on a rim
        # round as an approximated B-spline beside a sliver of the round; the solid was right, its
        # volume integral 0.27 low over the six corners, so the volume check refused and OCCT's
        # error stood. The run-on puts the exact arc back (fx1020's at-size sweep)
        k, ratio, n = 10.0, 4.0, 6
        q, thick = self.q * k, self.thick * k
        rad = self.flats * k / 2 / math.cos(math.pi / n)
        points = [
            V(rad * math.cos(2 * math.pi * i / n), rad * math.sin(2 * math.pi * i / n), 0)
            for i in range(n)
        ]
        prism = Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, 0, thick))
        top = [e for e in prism.Edges if all(abs(v.Point.z - thick) < 1e-9 * k for v in e.Vertexes)]
        base = prism.makeFillet(q, top)
        r = ratio * q
        result = base.makeFillet(r, self.vertical(base))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(base.Faces) + 2 * n)
        self.assertNotIn("Part::GeomBSplineSurface", [f.Surface.TypeId for f in result.Faces])
        self.assertNotIn("Part::GeomBSplineCurve", [e.Curve.TypeId for e in result.Edges])
        t = math.pi - 2 * math.pi / n
        c = 1 / math.tan(t / 2)
        kk = (1 - math.pi / 4) * q * q * (r - q) + q**3 / 6
        change = n * (r * r * (c - (math.pi - t) / 2) * thick + (math.pi - t - 2 * c) * kk)
        self.assertAlmostEqual(base.Volume - result.Volume, change, delta=2e-9 * base.Volume)

    def testTheLinesAloneTakeTheMitresByTangency(self):
        for n, r in ((6, 3.0), (8, 22.5)):
            with self.subTest(n=n, r=r):
                base = self.rimmed(self.prism(self.polygon(n)))
                t = math.pi - 2 * math.pi / n
                result = base.makeFillet(r, self.vertical(base))
                self.assertRunOn(base, result, n, r, n * self.change(r, t))

    def testOneCornerAlone(self):
        points = self.polygon(8)
        prism = self.prism(points)
        base = self.rimmed(prism)
        result = base.makeFillet(22.5, self.chain(base, [points[0]]))
        self.assertAlmostEqual(self.change(22.5, 0.75 * math.pi), 32.214603, delta=1e-6)
        self.assertRunOn(base, result, 1, 22.5, self.change(22.5, 0.75 * math.pi))
        self.assertSame(result, self.otherOrder(prism, 22.5, [points[0]]))

    @staticmethod
    def cutCorner(legs):
        """A plate 60 x 60 with the corner at (60, 60) cut off at 45 degrees, its legs given: three
        corners at 90 degrees, two at 135"""
        return [V(0, 0, 0), V(60, 0, 0), V(60, 60 - legs, 0), V(60 - legs, 60, 0), V(0, 60, 0)]

    def testMixedAnglesInOneSelection(self):
        prism = self.prism(self.cutCorner(20))
        base = self.rimmed(prism)
        result = base.makeFillet(6.0, self.chain(base))
        self.assertAlmostEqual(self.change(6.0, math.pi / 2), 22.002979, delta=1e-6)
        change = 3 * self.change(6.0, math.pi / 2) + 2 * self.change(6.0, 0.75 * math.pi)
        self.assertRunOn(base, result, 5, 6.0, change)
        self.assertSame(result, self.otherOrder(prism, 6.0))

    def testShortWallBetweenObtuseCorners(self):
        # Sites 4 and 9: the cut edge 14.142, the setback 6.213 at r 15, 2 d + q / 2 = 13.18: both
        # corners build, where bounds of r would refuse
        points = self.cutCorner(10)
        base = self.rimmed(self.prism(points))
        result = base.makeFillet(15.0, self.chain(base, points[2:4]))
        self.assertRunOn(base, result, 2, 15.0, 2 * self.change(15.0, 0.75 * math.pi))

    def assertNotTaken(self, base, picks, r):
        """Not built by the run-on: an error, or (where OCCT builds it) no torus of the run-on's"""
        try:
            result = base.makeFillet(r, picks)
        except Exception:
            return
        tori = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomToroid"
            and abs(f.Surface.MinorRadius - self.q) < 1e-6
            and abs(f.Surface.MajorRadius - (r - self.q)) < 1e-6
        ]
        self.assertEqual(tori, [])

    def bumped(self, points, distance):
        """The rimmed plate with a 0.6 cube on its wall from points[0] toward points[1], centred
        that far from the corner, 0.3 to 0.9 above the bottom"""
        corner = points[0]
        along = points[1] - points[0]
        along.normalize()
        out = V(along.y, -along.x, 0)
        if out.dot(corner) < 0:
            out = out * -1
        centre = corner + along * distance
        square = [
            centre + along * a + out * b + V(0, 0, 0.3)
            for a, b in ((-0.3, -0.3), (0.3, -0.3), (0.3, 0.3), (-0.3, 0.3))
        ]
        bump = Part.Face(Part.makePolygon(square + [square[0]])).extrude(V(0, 0, 0.6))
        return self.rimmed(self.prism(points).fuse(bump).removeSplitter())

    def testSomethingInTheReach(self):
        # Site 7, on the octagon at r 22.5 (setback 9.320, margin 0.375): a bump on a wall within
        # the setback is refused; one past the reach along the wall, within r of the corner, builds
        points = self.polygon(8)
        base = self.bumped(points, 4.0)
        self.assertNotTaken(base, self.chain(base, [points[0]]), 22.5)
        base = self.bumped(points, 9.32 + 0.375 + 3.0)
        result = base.makeFillet(22.5, self.chain(base, [points[0]]))
        self.assertRunOn(base, result, 1, 22.5, self.change(22.5, 0.75 * math.pi))

    def testReachesThatMeetNotTaken(self):
        # Site 9: N 8 at r 30, 2 d = 24.853, the wall's length
        base = self.rimmed(self.prism(self.polygon(8)))
        self.assertNotTaken(base, self.chain(base), 30.0)

    def testOutsideTheMeasuredRangeNotTaken(self):
        # 60 and 150 degrees
        for n, r in ((3, 6.0), (12, 6.0)):
            with self.subTest(n=n, r=r):
                base = self.rimmed(self.prism(self.polygon(n)))
                self.assertNotTaken(base, self.chain(base), r)

    # Oracle RB27 and ops#1024's RB15-RB19 cross-check (notes/onshape-facts.md): r = q, N, volume,
    # area or None, faces, the sphere's area per corner ((pi - t) q^2)
    sphereRows = (
        (4, 10680.580716, 7754.555261, 18, 3.534292),
        (6, 9252.0217542, 6720.3769043, 26, 2.3561945),
        (8, 8851.1147166, 6430.1478046, 34, 1.7671459),
    )

    def testSphereAtEqualRadii(self):
        # ops#1025: at r = q the torus's major radius is 0: per corner a cylinder q and a sphere q,
        # the other order's solid. Before: N 4 raised, N 6 and 8 had OCCT's B-spline corners
        for n, volume, area, faces, sphere in self.sphereRows:
            with self.subTest(n=n):
                prism = self.prism(self.polygon(n))
                base = self.rimmed(prism)
                t = math.pi - 2 * math.pi / n
                result = base.makeFillet(self.q, self.chain(base))
                self.assertRunOn(base, result, n, self.q, n * self.change(self.q, t))
                self.assertEqual(len(result.Faces), faces)
                self.assertAlmostEqual(result.Volume, volume, delta=1e-5)
                self.assertAlmostEqual(result.Area, area, delta=1e-5)
                for face in self.tori(result, self.q):
                    self.assertAlmostEqual(face.Area, sphere, delta=1e-6)
                    self.assertAlmostEqual(face.Area, (math.pi - t) * self.q**2, delta=1e-6)
                self.assertSame(result, self.otherOrder(prism, self.q))

    def testSphereOneCornerAlone(self):
        points = self.polygon(8)
        prism = self.prism(points)
        base = self.rimmed(prism)
        result = base.makeFillet(self.q, self.chain(base, [points[0]]))
        self.assertRunOn(base, result, 1, self.q, self.change(self.q, 0.75 * math.pi))
        self.assertSame(result, self.otherOrder(prism, self.q, [points[0]]))

    def testSphereInAPocket(self):
        # Concave, RB11's pocket: block 100 x 100 x 10, a square pocket 40 across, 5 deep, its
        # floor edges q first; V 92084.653786 (RB27), material added
        block = Part.makeBox(100, 100, 10, V(-50, -50, 0)).cut(Part.makeBox(40, 40, 6, V(-20, -20, 5)))
        floor = [
            e
            for e in block.Edges
            if abs(e.BoundBox.ZMax - 5) < 1e-9 and abs(e.BoundBox.ZMin - 5) < 1e-9
        ]
        self.assertEqual(len(floor), 4)
        base = block.makeFillet(self.q, floor)
        lines = [e for e in self.vertical(base) if e.BoundBox.ZMin > 5 - 1e-9 and abs(e.BoundBox.XMin) < 21]
        self.assertEqual(len(lines), 4)
        result = base.makeFillet(self.q, lines)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(base.Faces) + 8)
        self.assertEqual(len(self.tori(result, self.q)), 4)
        self.assertNotIn("Part::GeomBSplineSurface", [f.Surface.TypeId for f in result.Faces])
        self.assertAlmostEqual(result.Volume, 92084.653786, delta=1e-5)

    def atSize(self, n, k, q, thick):
        """A regular N-gon across flats 60 k, `thick` high, its rim rounded q"""
        rad = self.flats * k / 2 / math.cos(math.pi / n)
        points = [
            V(rad * math.cos(2 * math.pi * i / n), rad * math.sin(2 * math.pi * i / n), 0)
            for i in range(n)
        ]
        prism = Part.Face(Part.makePolygon(points + [points[0]])).extrude(V(0, 0, thick))
        top = [e for e in prism.Edges if all(abs(v.Point.z - thick) < 1e-9 * k for v in e.Vertexes)]
        return prism.makeFillet(q, top)

    def assertCleanSphereCorners(self, base, result, n, edges):
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), len(base.Faces) + 2 * n)
        self.assertEqual(len([f for f in result.Faces if f.Surface.TypeId == "Part::GeomSphere"]), n)
        self.assertNotIn("Part::GeomBSplineSurface", [f.Surface.TypeId for f in result.Faces])
        self.assertNotIn(
            "Part::GeomBSplineCurve", [e.Curve.TypeId for e in result.Edges if not e.Degenerated]
        )
        self.assertEqual(len(result.Edges), edges)

    def testSphereWithinToleranceOfQ(self):
        # Review fx1025-r1f T2: r a rounding error off q (1e-11 at 10x, 1e-9 at 1x) put the sphere
        # beside the earlier rounds' axes' meeting point, and the Boolean left up to 182 B-spline
        # edges (N 4 at 10x: 317 edges for 40). The corner is built from q itself
        for k, d in ((10.0, 1e-11), (1.0, 1e-9), (1.0, -1e-9)):
            with self.subTest(k=k, d=d):
                q = self.q * k
                base = self.atSize(4, k, q, self.thick * k)
                result = base.makeFillet(q + d, self.vertical(base))
                self.assertCleanSphereCorners(base, result, 4, 40)

    def testSphereAtSizeHasOneArcPerRimRound(self):
        # Review fx1025-r1f T1: at flats 600 the Boolean returned the sphere's tangent arc on a rim
        # round in two or three exact pieces at some corners (82 edges for 80), and a reference to
        # the arc broke. The pieces of one tool circle are joined
        for q, thick in ((15.0, 30.0), (12.0, 30.0), (20.0, 40.0)):
            with self.subTest(q=q, thick=thick):
                base = self.atSize(8, 10.0, q, thick)
                result = base.makeFillet(q, self.vertical(base))
                self.assertCleanSphereCorners(base, result, 8, 80)

    def testSpindleRange(self):
        # ops#1024: r in (q, 2q), the torus of major r - q below its minor (RB10, ops#1024's table;
        # RB27 at 1.55). Before: refused, and OCCT raised (N 4) or left B-spline corners
        for n, r, volume in (
            (4, 1.8, 10678.279938),
            (4, 2.25, 10673.959633),
            (4, 2.7, 10668.596363),
            (6, 1.55, 9251.8897788),
            (8, 1.55, 8851.0442842),
        ):
            with self.subTest(n=n, r=r):
                prism = self.prism(self.polygon(n))
                base = self.rimmed(prism)
                t = math.pi - 2 * math.pi / n
                result = base.makeFillet(r, self.chain(base))
                self.assertRunOn(base, result, n, r, n * self.change(r, t))
                self.assertAlmostEqual(result.Volume, volume, delta=1e-5)

    def testBelowTheEarlierRadiusNotTaken(self):
        # Onshape's corner below q is a free-form patch (RB27: r 1.45 and 1.0): not this rule
        for n, r in ((6, 1.45), (4, 1.0)):
            with self.subTest(n=n, r=r):
                base = self.rimmed(self.prism(self.polygon(n)))
                try:
                    result = base.makeFillet(r, self.chain(base))
                except Exception:
                    continue
                types = [f.Surface.TypeId for f in result.Faces]
                self.assertNotIn("Part::GeomSphere", types)
                self.assertNotIn("Part::GeomSurfaceOfRevolution", types)

    def testConcaveObtuseCornerNotTaken(self):
        # A hexagonal pocket: its floor rounds and its inside vertical corners (concave, 120 deg)
        hexagon = [V(40 + p.x / 3, 40 + p.y / 3, 10) for p in self.polygon(6)]
        pocket = Part.Face(Part.makePolygon(hexagon + [hexagon[0]])).extrude(V(0, 0, 10))
        block = Part.makeBox(80, 80, 20).cut(pocket)
        floor = [
            e
            for e in block.Edges
            if abs(e.BoundBox.ZMax - 10) < 1e-9 and abs(e.BoundBox.ZMin - 10) < 1e-9
        ]
        self.assertEqual(len(floor), 6)
        base = block.makeFillet(self.q, floor)
        lines = [
            e
            for e in self.vertical(base)
            if e.BoundBox.ZMin > 10 - 1e-9 and 20 < e.BoundBox.XMin < 60 and 20 < e.BoundBox.YMin < 60
        ]
        self.assertEqual(len(lines), 6)
        self.assertNotTaken(base, lines, 6.0)

    def testARestEdgeThatFailsOnTheStage(self):
        # Site 10's fallback: the corner passes and the rest (a bottom edge, r over the plate's
        # thickness) fails on the stage: the outcome is OCCT's on the whole selection, as before
        points = self.polygon(8)
        base = self.rimmed(self.prism(points))
        bottom = [e for e in base.Edges if e.BoundBox.ZMax < 1e-9 and e.BoundBox.XMax < -20 and e.BoundBox.YMin > -1e-9]
        self.assertEqual(len(bottom), 1)
        with self.assertRaises(Exception):
            base.makeFillet(6.0, self.chain(base, [points[0]]) + bottom)


class EndOnTangentWallTest(unittest.TestCase):
    """ops#999 (Vial Well Mini Labyrinth #17): a round on a straight edge between two planes that ends
    where the next wall is a cylinder tangent to the round's end plane along the edge's end line,
    with the round's radius. The round's far line on the top face is then tangent to the wall's rim
    arc at the arc's far end, and the round runs on over the piece of top face between the end
    plane and the arc; the arc goes (Onshape: +1 face, +2 edges, +1 vertex). OCCT 8.0.1 returns an
    invalid shape there, or throws Standard_ProgramError, by the wall cylinder's frame. The solid is
    the same in every frame; only where the cylinder's seam lies and its axis' sense differ.
    Designed: a block 60 x 40 x 20, a notch x 20..30, y 0..L, 9 deep through the front rim, a pocket
    5 deep whose outline starts at (20, L), runs as a quarter circle of radius R about (20, L + R) to
    (20 - R, L + R), then along x = 20 - R and closes as a rectangle. The fillet: the notch's top edge
    at x = 20, radius R"""

    R, L, TOP = 3.0, 8.0, 20.0

    def base(self, x_axis, axis):
        R, L, TOP = self.R, self.L, self.TOP
        block = Part.makeBox(60, 40, TOP)
        notch = Part.makeBox(10, L, 9, V(20, 0, TOP - 9))
        z = TOP - 5
        circle = Part.Circle()
        circle.Center = V(20, L + R, z)
        circle.Axis = axis
        circle.XAxis = x_axis
        circle.Radius = R
        a, b = V(20, L, z), V(20 - R, L + R, z)
        ua, ub = circle.parameter(a), circle.parameter(b)
        low, high = min(ua, ub), max(ua, ub)
        if high - low > math.pi:
            low, high = high, low + 2 * math.pi
        arc = Part.ArcOfCircle(circle, low, high).toShape()
        wire = Part.Wire([arc, Part.makePolygon([b, V(20 - R, 30, z), V(50, 30, z), V(50, L, z), a])])
        pocket = Part.Face(wire).extrude(V(0, 0, 5))
        body = block.cut(pocket).cut(notch).removeSplitter()
        found = [
            e
            for e in body.Edges
            if len(e.Vertexes) == 2
            and abs(e.Length - L) < 1e-9
            and all(abs(v.X - 20) < 1e-9 and abs(v.Z - TOP) < 1e-9 for v in e.Vertexes)
        ]
        self.assertEqual(len(found), 1)
        return body, found[0]

    def removed(self):
        # The quarter sliver along the edge, plus its run on up to the wall: the integral over s
        # from 0 to R of (R - sqrt(R^2 - s^2)) (R - sqrt(R^2 - (R - s)^2)), by the midpoint rule
        R, n = self.R, 20000
        run_on = 0.0
        for i in range(n):
            s = (i + 0.5) / n * R
            run_on += (R - math.sqrt(R * R - s * s)) * (R - math.sqrt(R * R - (R - s) ** 2))
        return R * R * (1 - math.pi / 4) * self.L + run_on * R / n

    def assertRunsOn(self, x_axis, axis, edges=2, vertices=1):
        body, edge = self.base(x_axis, axis)
        result = body.makeFillet(self.R, [edge])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces) - len(body.Faces), 1)
        self.assertEqual(len(result.Edges) - len(body.Edges), edges)
        self.assertEqual(len(result.Vertexes) - len(body.Vertexes), vertices)
        self.assertAlmostEqual(body.Volume - result.Volume, self.removed(), delta=1e-5)

    def testSeamOnTheEndLineRunsOn(self):
        # The seam on the line where the wall is tangent to the end plane (the studio's frame): the
        # end face's sheet was split there, and the tool kept ran to the cylinder's far side
        # ("a dress-up runs past both its faces"). The sheet's seam now lies opposite the face
        self.assertRunsOn(V(0, -1, 0), V(0, 0, 1))
        self.assertRunsOn(V(0, -1, 0), V(0, 0, -1))

    def testOcctsProgramErrorAsksTheConstruction(self):
        # OCCT's maker throws Standard_ProgramError (TopOpeBRepDS_DataStructure::Point): the exact
        # construction is asked, as where it throws StdFail_NotDone
        self.assertRunsOn(V(1, 0, 0), V(0, 0, 1))
        self.assertRunsOn(V(0, 1, 0), V(0, 0, 1))

    def testSeamAtTheArcsFarEndRunsOnInTheSecondTry(self):
        # The seam at the arc's far end, axis down: OCCT throws, and the splitter with the natural
        # sheet loses the section where the tool's far side is tangent to the wall at its cusp edge.
        # The construction's second try, with the sheet's seam opposite the face, builds it
        self.assertRunsOn(V(-1, 0, 0), V(0, 0, -1))

    def testRefusalAfterAProgramErrorGivesItsReason(self):
        # The seam away (+x), axis down: OCCT throws and both tries refuse (ops#1000). The error
        # keeps OCCT's class and text and gives the construction's reason
        body, edge = self.base(V(1, 0, 0), V(0, 0, -1))
        with self.assertRaises(Exception) as caught:
            body.makeFillet(self.R, [edge])
        self.assertIn("Standard_ProgramError", str(caught.exception))
        self.assertIn("exact construction refused: ", str(caught.exception))

    def testSeamInsideTheArcRunsOn(self):
        # The seam inside the arc: the round's edge on the wall is split at the seam into two
        # (ops#1001: one edge and one vertex more than Onshape's); the volume is the closed form
        self.assertRunsOn(V(-1, -1, 0), V(0, 0, 1), edges=3, vertices=2)

    def wallBase(self, wall, s, theta, n=24):
        # The same model at scale s with the pocket's curved wall made by `wall` (review pr999-r1):
        # "bsp" a periodic B-spline through n points of the circle, its first point at theta (the
        # arc's ends among them); "rev" a surface of revolution turned by theta
        R, L, TOP = self.R * s, self.L * s, self.TOP * s
        c = V(20 * s, L + R, 0)
        if wall == "bsp":
            points = [
                V(c.x + R * math.cos(theta + 2 * math.pi * k / n), c.y + R * math.sin(theta + 2 * math.pi * k / n), TOP - 5 * s)
                for k in range(n)
            ]
            curve = Part.BSplineCurve()
            curve.interpolate(points, PeriodicFlag=True)
            # The pocket's outline as base()'s, the wall the spline's quarter from b to a through
            # its own points, so no Boolean meets the near-tangent wall (PR 528's macOS run: the
            # boxes' fuse there left an edge of 4 faces at the round's end, by the last digits)
            z = TOP - 5 * s
            a, b = V(c.x, c.y - R, z), V(c.x - R, c.y, z)
            ua, ub = curve.parameter(a), curve.parameter(b)
            if ua < ub:
                ua += curve.getKnots()[-1] - curve.getKnots()[0]
            wire = Part.Wire(
                [
                    curve.toShape(ub, ua),
                    Part.makePolygon([a, V(50 * s, L, z), V(50 * s, 30 * s, z), V(20 * s - R, 30 * s, z), b]),
                ]
            )
            pocket = Part.Face(wire).extrude(V(0, 0, 5 * s))
        else:
            profile = Part.makePolygon(
                [V(c.x, c.y, TOP - 5 * s), V(c.x + R, c.y, TOP - 5 * s), V(c.x + R, c.y, TOP), V(c.x, c.y, TOP), V(c.x, c.y, TOP - 5 * s)]
            )
            tool = Part.Face(profile).revolve(V(c.x, c.y, 0), V(0, 0, 1), 360)
            tool = Part.Solid(Part.Shell(tool.Faces)) if tool.ShapeType != "Solid" else tool
            tool.rotate(V(c.x, c.y, 0), V(0, 0, 1), math.degrees(theta))
            z = TOP - 5 * s
            boxes = Part.makeBox(30 * s + R, 30 * s - L - R, 5 * s, V(20 * s - R, L + R, z)).fuse(
                Part.makeBox(30 * s, R + 1e-3 * s, 5 * s, V(20 * s, L, z))
            )
            pocket = tool.fuse(boxes)
        block = Part.makeBox(60 * s, 40 * s, TOP)
        notch = Part.makeBox(10 * s, L, 9 * s, V(20 * s, 0, TOP - 9 * s))
        body = block.cut(pocket).cut(notch).removeSplitter()
        # The intended model: every edge between two faces (no pinch)
        self.assertEqual({len(body.ancestorsOfType(e, Part.Face)) for e in body.Edges}, {2})
        found = [
            e
            for e in body.Edges
            if len(e.Vertexes) == 2
            and abs(e.Length - L) < 1e-7 * s
            and all(abs(v.X - 20 * s) < 1e-7 * s and abs(v.Z - TOP) < 1e-7 * s for v in e.Vertexes)
        ]
        self.assertEqual(len(found), 1)
        return body, found[0]

    def testSplineWallSeamInsideKeepsItsFaces(self):
        # A periodic B-spline wall whose seam lies inside the arc: OCCT refuses through 48 points with
        # the seam at 240 degrees, and the construction builds it on its natural sheet (review
        # pr528-r6, T3). Round 1's face of zero area came with the fused base's sliver face, which
        # the drawn base no longer has; centring is guarded by testRevolvedWallAt4mBuilds and
        # testSeamAtTheArcsFarEndRunsOnInTheSecondTry, which both fail with every sheet centred
        body, edge = self.wallBase("bsp", 1.0, math.radians(240), 48)
        result = body.makeFillet(self.R, [edge])
        self.assertTrue(result.isValid())
        self.assertFalse([f for f in result.Faces if f.Area < 1e-9])
        self.assertAlmostEqual(body.Volume - result.Volume, self.removed(), delta=1e-3)

    def testRevolvedWallAt4mBuilds(self):
        # A surface of revolution's wall at 4 m: its natural sheet closes the tool (centred it did not)
        s = 66.6667
        body, edge = self.wallBase("rev", s, math.pi)
        result = body.makeFillet(self.R * s, [edge])
        self.assertTrue(result.isValid())
        self.assertAlmostEqual((body.Volume - result.Volume) / s**3, self.removed(), delta=1e-4)


class ShallowRidgeTest(unittest.TestCase):
    """ops#999 (review pr999-r1, T3): OCCT refuses an edge whose faces turn by less than 0.1 rad with
    Standard_Failure "There are no suitable edges for chamfer or fillet". Any OCCT error now asks the
    exact construction, which builds such a ridge at the limit (the round's or chamfer's far line on
    the far edge of the shorter face) and refuses below it. Designed: a prism 30 long whose top is two
    planes meeting at x = 0, z = 10, turning by phi, over x -20..12"""

    def roof(self, phi_deg, left=20.0, right=12.0, length=30.0):
        t = math.tan(math.radians(phi_deg) / 2)
        points = [V(-left, 0, 0), V(right, 0, 0), V(right, 0, 10 - right * t), V(0, 0, 10), V(-left, 0, 10 - left * t), V(-left, 0, 0)]
        body = Part.Face(Part.makePolygon(points)).extrude(V(0, length, 0))
        ridge = [e for e in body.Edges if all(abs(v.X) < 1e-9 and abs(v.Z - 10) < 1e-9 for v in e.Vertexes)]
        self.assertEqual(len(ridge), 1)
        return body, ridge

    def testAtTheLimitBuildsTheClosedForm(self):
        phi = math.radians(4.0)
        w = 12.0 / math.cos(phi / 2)  # the shorter face's width
        body, ridge = self.roof(4.0)
        radius = w / math.tan(phi / 2)
        rounded = body.makeFillet(radius, ridge)
        self.assertTrue(rounded.isValid())
        self.assertAlmostEqual(body.Volume - rounded.Volume, radius**2 * (math.tan(phi / 2) - phi / 2) * 30, delta=1e-5)
        chamfered = body.makeChamfer(w, ridge)
        self.assertTrue(chamfered.isValid())
        self.assertAlmostEqual(body.Volume - chamfered.Volume, 0.5 * w * w * math.sin(phi) * 30, delta=1e-5)

    def testBelowTheLimitStaysRefused(self):
        body, ridge = self.roof(4.0)
        with self.assertRaises(Exception):
            body.makeFillet(5.0, ridge)


class SmoothEdgeTest(unittest.TestCase):
    """ops#999 (review pr999-r2, T-A): a fillet of a smooth edge, the line where a side plane is
    tangent to a corner cylinder of radius 3. No ball of another radius is tangent to both faces
    there, and OCCT refuses it ("There are no suitable edges for chamfer or fillet"); the exact
    construction, asked since any OCCT error asks it, must refuse it too rather than roll on over the
    cylinder's other edge and re-round the corner. Designed: a box 30 x 20 x 10 whose vertical edge
    at the origin is rounded r 3 (a boss corner), and the same box cut into a block 60 x 40 x 20 from
    its top as a pocket 5 deep (a pocket corner)"""

    def smoothEdges(self, body, centre):
        # The two vertical lines where the corner cylinder about `centre` meets its side planes
        found = [
            e
            for e in body.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.Vertexes[0].X - e.Vertexes[1].X) < 1e-9
            and abs(e.Vertexes[0].Y - e.Vertexes[1].Y) < 1e-9
            and abs(math.hypot(e.Vertexes[0].X - centre.x, e.Vertexes[0].Y - centre.y) - 3) < 1e-7
        ]
        self.assertEqual(len(found), 2)
        return found

    def boss(self):
        box = Part.makeBox(30, 20, 10)
        corner = [e for e in box.Edges if all(abs(v.X) < 1e-9 and abs(v.Y) < 1e-9 for v in e.Vertexes)]
        return box.makeFillet(3, corner)

    def assertRefused(self, body, edges):
        for edge in edges:
            for radius in (3.5, 5.0):
                with self.assertRaises(Exception):
                    body.makeFillet(radius, [edge])
            with self.assertRaises(Exception):
                body.makeChamfer(1.0, [edge])

    def testSmoothEdgeOfABossCornerStaysRefused(self):
        body = self.boss()
        self.assertRefused(body, self.smoothEdges(body, V(3, 3, 0)))

    def testSmoothEdgeOfAPocketCornerStaysRefused(self):
        tool = self.boss()
        tool.translate(V(10, 10, 15))
        body = Part.makeBox(60, 40, 20).cut(tool).removeSplitter()
        self.assertRefused(body, self.smoothEdges(body, V(13, 13, 0)))


def lip_corner(blend, corner):
    """RB6's corner (ops#898, ops#1027): a block 40 x 40 x 20; a sphere r 8 scaled 1.5 along z, centred
    (3, 3, 0), cut out above z 1; a cylinder r 7 about the same axis cut through z 0..1: a lip 1 thick
    whose floor at z 1 is 8 sqrt(1 - 1/144) - 7 = 0.972174 wide. Rounded `blend` where the scoop meets
    the outer walls (0: none) and `corner` on the lip's two vertical edges. Returns the body and the
    rim chain at z 1: the r 7 arc, the two lip-corner arcs and the two short lines on the outer walls."""
    block = Part.makeBox(40, 40, 20)
    sphere = Part.makeSphere(8)
    scale = FreeCAD.Matrix()
    scale.A33 = 1.5
    sphere = sphere.transformGeometry(scale)
    sphere.translate(V(3, 3, 0))
    upper = sphere.common(Part.makeBox(60, 60, 60, V(-30, -30, 1)))
    body = block.cut(upper).cut(Part.makeCylinder(7, 1, V(3, 3, 0))).removeSplitter()

    def mid(edge):
        return edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)

    def kind(edge):
        try:
            return edge.Curve.TypeId
        except Exception:
            return ""

    if blend > 0:
        walls = [
            e
            for e in body.Edges
            if kind(e) not in ("Part::GeomLine", "")
            and mid(e).z > 1 + 1e-3
            and (abs(mid(e).x) < 1e-6 or abs(mid(e).y) < 1e-6)
        ]
        body = body.makeFillet(blend, walls)
    verticals = [
        e
        for e in body.Edges
        if kind(e) == "Part::GeomLine"
        and abs(e.Length - 1) < 1e-6
        and abs(mid(e).z - 0.5) < 1e-6
        and abs(math.hypot(mid(e).x - 3, mid(e).y - 3) - 7) < 1e-6
    ]
    body = body.makeFillet(corner, verticals)

    def on_rim(edge):
        p = mid(edge)
        if abs(p.z - 1) > 1e-6 or any(abs(v.Point.z - 1) > 1e-6 for v in edge.Vertexes):
            return False
        if kind(edge) == "Part::GeomCircle":
            return abs(edge.Curve.Radius - 7) < 1e-6 or abs(edge.Curve.Radius - corner) < 1e-6
        return kind(edge) == "Part::GeomLine" and edge.Length < 3 and (abs(p.x) < 1e-6 or abs(p.y) < 1e-6)

    return body, [e for e in body.Edges if on_rim(e)]


class LipCornerOverflowTest(unittest.TestCase):
    """ops#1027 (oracle RB25): where the rim round overflows the 0.972 mm floor while its chain turns round
    a lip corner smaller than the radius, Onshape's fillet fails; OCCT built a valid wrong shape there
    (RB 0 / LR 0.7 at r 0.999 and 1.0: 25 and 22 faces). With the corner at least the radius it builds."""

    def assertRefused(self, body, chain, radius):
        with self.assertRaises(Exception) as raised:
            body.makeFillet(radius, chain)
        self.assertIn("convex arc", str(raised.exception))

    def testOverflowPastASmallerCornerFails(self):
        body, chain = lip_corner(0, 0.7)
        for radius in (0.999, 1.0):
            self.assertRefused(body, chain, radius)

    def testOverflowPastASmallerCornerWithTheBlendFails(self):
        body, chain = lip_corner(0.8, 0.9)
        self.assertRefused(body, chain, 1.0)

    def testWithoutOverflowTheCornerAtLeastTheRadiusBuilds(self):
        # RB6, RB 0.8 / LR 1: r 0.9 18 F dA -7.131906; r 0.97 18 F dA -7.665097 (r 0.98 and 1.0 overflow
        # with r <= LR and build in Onshape; the fork refuses them: ops#898 debt)
        body, chain = lip_corner(0.8, 1.0)
        for radius, area in ((0.9, -7.131906), (0.97, -7.665097)):
            result = body.makeFillet(radius, chain)
            self.assertTrue(result.isValid())
            self.assertAlmostEqual(result.Area - body.Area, area, delta=1e-4)

    def testAnEdgeOnPastTheChainIsNoOverflow(self):
        # RB 0.8 / LR 0.5 at r 0.6 (r > LR, no overflow: the floor is 0.972 wide): the lip corner's line
        # on the outer wall lies 0.3151 on along the chain from its long line's end, not across it
        body, chain = lip_corner(0.8, 0.5)
        try:
            result = body.makeFillet(0.6, chain)
        except Exception as error:
            self.assertNotIn("convex arc", str(error))
        else:
            self.assertTrue(result.isValid())


class LoneRoundCylinderTest(unittest.TestCase):
    """ops#1051, mechanism A (FGC Triptych, Labyrinth, Case Base Vial Well): a round along a straight
    edge whose wall is shorter than the radius rolls past the wall onto the arc below it. OCCT
    extends its cylinder to that arc and hands it back as a rational B-spline that is the cylinder
    exactly; a later concave fill in front of the wall the round cut away was then trimmed by the
    prism over the B-spline edge, a SurfaceOfExtrusion refine never merges (one face too many).
    Onshape: the round is one Cylinder, and it grows over the fill.

    Designed: a tray 60 x 60 x 20 (walls 5), a U slot through its wall x 55..60 (arc centre
    (y 30, z 12), radius 4; slot walls y 26 and 34 down to z 12), the slot's top edge y 34, z 20
    rounded. With r 10 the ball touches the top face and the slot's arc (the wall is 8 tall), so the
    round is the cylinder of radius 10 along x through y = 30 + sqrt(14^2 - 2^2), z 10. The
    pocket's corner x 55, y 45 then filleted r 2.5: one new face (its cylinder); the round's
    cylinder stays one face. Control: r 3 rounds against the wall itself (a Cylinder from OCCT)"""

    RF = 2.5

    def tray(self, yb):
        s = Part.makeBox(60, 60, 20).cut(Part.makeBox(50, yb - 5, 15, V(5, 5, 5)))
        arc = Part.Arc(V(55, 26, 12), V(55, 30, 8), V(55, 34, 12)).toShape()
        w = Part.Wire(
            [
                arc,
                Part.makeLine(V(55, 34, 12), V(55, 34, 30)),
                Part.makeLine(V(55, 34, 30), V(55, 26, 30)),
                Part.makeLine(V(55, 26, 30), V(55, 26, 12)),
            ]
        )
        return s.cut(Part.Face(w).extrude(V(10, 0, 0)).translate(V(-2, 0, 0)))

    @staticmethod
    def mid(e):
        a, b = e.ParameterRange
        return e.valueAt((a + b) / 2)

    def rounded(self, rr, yb):
        s = self.tray(yb)
        top = [
            e
            for e in s.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(self.mid(e).y - 34) < 1e-6
            and abs(self.mid(e).z - 20) < 1e-6
        ]
        self.assertEqual(len(top), 1)
        out = s.makeFillet(rr, top).removeSplitter()
        self.assertTrue(out.isValid())
        return out

    def corner(self, shape, yb):
        found = [
            e
            for e in shape.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(self.mid(e).x - 55) < 1e-6
            and abs(self.mid(e).y - yb) < 1e-6
            and abs(e.Length - 15) < 1e-6
        ]
        self.assertEqual(len(found), 1)
        return found

    def onCylinder(self, face, radius, y, z):
        """Whether the face is a Cylinder of the radius along x through (y, z)"""
        s = face.Surface
        if s.TypeId != "Part::GeomCylinder" or abs(s.Radius - radius) > 1e-7:
            return False
        if abs(abs(s.Axis.normalize().x) - 1) > 1e-9:
            return False
        c = s.Center
        return math.hypot(c.y - y, c.z - z) < 1e-6

    def testRollingRoundIsItsCylinder(self):
        out = self.rounded(10.0, 45.0)
        kinds = [f.Surface.TypeId for f in out.Faces]
        self.assertNotIn("Part::GeomBSplineSurface", kinds)
        y = 30 + math.sqrt(14**2 - 2**2)
        rounds = [f for f in out.Faces if self.onCylinder(f, 10.0, y, 10.0)]
        self.assertEqual(len(rounds), 1)
        # Its edges are lines and circles, on the cylinder
        for e in rounds[0].Edges:
            self.assertIn(e.Curve.TypeId, ("Part::GeomLine", "Part::GeomCircle"))
            for k in range(5):
                a, b = e.ParameterRange
                p = e.valueAt(a + (b - a) * k / 4)
                self.assertAlmostEqual(math.hypot(p.y - y, p.z - 10.0), 10.0, delta=1e-7)

    def testFillOnTheRollingRoundGrowsIt(self):
        rounded = self.rounded(10.0, 45.0)
        got = rounded.makeFillet(self.RF, self.corner(rounded, 45.0))
        self.assertTrue(got.isValid())
        ref = got.removeSplitter()
        self.assertTrue(ref.isValid())
        self.assertEqual(len(ref.Faces), len(rounded.Faces) + 1)
        self.assertNotIn("Part::GeomSurfaceOfExtrusion", [f.Surface.TypeId for f in ref.Faces])
        y = 30 + math.sqrt(14**2 - 2**2)
        self.assertEqual(len([f for f in ref.Faces if self.onCylinder(f, 10.0, y, 10.0)]), 1)

    def testEveryRollingRadius(self):
        """Review pr546-r1f T1: at 60 mm the round stayed a B-spline for r 10.6 to 13 (the end circle
        fitted through samples missed the edge tolerance). Every rolling radius r 8.2 to 14.2, at 60
        and 600 mm, the pocket to y 50 (with it to y 45 the round's top line passes
        the pocket's end past r 11.38 and every build refuses): the round is one Cylinder of radius r along x through
        y = 30 + sqrt((r + 4)^2 - (r - 8)^2), z = 20 - r, and the fill adds one face"""
        for k in (1.0, 10.0):
            for i in range(31):
                rr = 8.2 + 0.2 * i
                with self.subTest(scale=k, radius=rr):
                    s = self.tray(50.0)
                    s.scale(k)
                    top = [
                        e
                        for e in s.Edges
                        if e.Curve.TypeId == "Part::GeomLine"
                        and abs(self.mid(e).y - 34 * k) < 1e-6 * k
                        and abs(self.mid(e).z - 20 * k) < 1e-6 * k
                    ]
                    self.assertEqual(len(top), 1)
                    out = s.makeFillet(rr * k, top).removeSplitter()
                    self.assertTrue(out.isValid())
                    kinds = [f.Surface.TypeId for f in out.Faces]
                    self.assertNotIn("Part::GeomBSplineSurface", kinds)
                    y = 30 + math.sqrt((rr + 4) ** 2 - (rr - 8) ** 2)
                    rounds = [f for f in out.Faces if self.onCylinder(f, rr * k, y * k, (20 - rr) * k)]
                    self.assertEqual(len(rounds), 1)
                    corner = [
                        e
                        for e in out.Edges
                        if e.Curve.TypeId == "Part::GeomLine"
                        and abs(self.mid(e).x - 55 * k) < 1e-6 * k
                        and abs(self.mid(e).y - 50 * k) < 1e-6 * k
                        and abs(e.Length - 15 * k) < 1e-6 * k
                    ]
                    self.assertEqual(len(corner), 1)
                    got = out.makeFillet(self.RF * k, corner).removeSplitter()
                    self.assertTrue(got.isValid())
                    self.assertEqual(len(got.Faces), len(out.Faces) + 1)

    def testRoundAgainstItsWallIsUnchanged(self):
        rounded = self.rounded(3.0, 38.0)
        rounds = [f for f in rounded.Faces if self.onCylinder(f, 3.0, 37.0, 17.0)]
        self.assertEqual(len(rounds), 1)
        got = rounded.makeFillet(self.RF, self.corner(rounded, 38.0)).removeSplitter()
        self.assertTrue(got.isValid())
        self.assertEqual(len(got.Faces), len(rounded.Faces) + 1)


# ops#1085 (RoundBetweenCylindersTest's tip tests)
def tipRemoved(R, r, L):
    """What a round r removes from a tip of two radius-R cylinders over a length L; d and phi"""
    d = math.sqrt(2 * R * r + r * r)
    phi = math.atan(d / R)
    return L * (R * d - R * R * phi - r * r * (math.pi - 2 * phi) / 2), d, phi


def tipPockets(x1=15.0, bottom=-10.0):
    """RB153: a block x 0..20, y -10..10, z bottom..0; two pockets x 5..x1, each a box and a corner
    cylinder R 5 about (y -+5, z 0), touching along y 0, z 0 on the outer plane"""
    block = Part.makeBox(20, 20, -bottom, V(0, -10, bottom))
    tools = []
    for s in (-1, 1):
        box = Part.makeBox(x1 - 5, 7, 6, V(5, -12 if s < 0 else 5, -5))
        tools.append(box.fuse(Part.makeCylinder(5, x1 - 5, V(5, 5 * s, 0), V(1, 0, 0))))
    return block.cut(tools).removeSplitter()


def tipLayout(corners, x0=5.0, x1=15.0, clip=None):
    """RB153's block (x 0..20, y -10..10, z -10..0) less a pocket per corner (yc, zc, R, side[, end]):
    a cylinder R about (yc, zc) along x from x0 to end (default x1), and a box beyond it toward side
    from zc - R up, so the corner is a quarter cylinder; clip: a solid each pocket is cut to"""
    block = Part.makeBox(20, 20, 10, V(0, -10, -10))
    tools = []
    for corner in corners:
        yc, zc, R, side = corner[:4]
        end = corner[4] if len(corner) > 4 else x1
        box = Part.makeBox(end - x0, 12, 20, V(x0, yc - 12 if side < 0 else yc, zc - R))
        tool = box.fuse(Part.makeCylinder(R, end - x0, V(x0, yc, zc), V(1, 0, 0)))
        tools.append(tool.common(clip) if clip is not None else tool)
    return block.cut(tools).removeSplitter()


def tipTool(c1, R1, c2, R2, r, x0, x1, a=None, b=None, upper=False):
    """The prism x0..x1 of the section a round r removes at the origin of the yz plane, between the
    circles (c1, R1) and (c2, R2) through it and the ball tangent to both below it (upper: above it),
    its centre a from c1 and b from c2 (default R1 + r and R2 + r)"""
    (y1, z1), (y2, z2) = c1, c2
    a, b = (R1 + r if a is None else a), (R2 + r if b is None else b)
    D = math.hypot(y2 - y1, z2 - z1)
    ey, ez = (y2 - y1) / D, (z2 - z1) / D
    l = (a * a - b * b + D * D) / (2 * D)
    h = math.sqrt(a * a - l * l)
    ball = sorted(((y1 + l * ey - s * h * ez, z1 + l * ez + s * h * ey) for s in (-1, 1)), key=lambda c: c[1])[1 if upper else 0]

    def touch(c, R):
        n = math.hypot(ball[0] - c[0], ball[1] - c[1])
        return (c[0] + R * (ball[0] - c[0]) / n, c[1] + R * (ball[1] - c[1]) / n)

    def arc(c, R, p, q):
        a0 = math.atan2(p[1] - c[1], p[0] - c[0])
        a1 = math.atan2(q[1] - c[1], q[0] - c[0])
        m = a0 + ((a1 - a0 + math.pi) % (2 * math.pi) - math.pi) / 2
        return Part.Arc(V(x0, *p), V(x0, c[0] + R * math.cos(m), c[1] + R * math.sin(m)), V(x0, *q)).toShape()

    t1, t2, tip = touch(c1, R1), touch(c2, R2), (0.0, 0.0)
    wire = Part.Wire([arc(c1, R1, tip, t1), arc(ball, r, t1, t2), arc(c2, R2, t2, tip)])
    return Part.Face(wire).extrude(V(x1 - x0, 0, 0))

def tipFrame():
    """The issue's model B: R 10, L 40, pockets cut from the block's face y = 0 (one face framing both)"""
    R, L, zc = 10.0, 40.0, 30.0
    block = Part.makeBox(L + 6, 2 * R, 2 * zc + 6, V(-3, 0, -3))
    pocket = Part.makeBox(L, R, zc)
    corner = Part.makeBox(L, R, R, V(0, 0, zc - R)).cut(Part.makeCylinder(R, L, V(0, 0, zc - R), V(1, 0, 0)))
    pocket = pocket.cut(corner).removeSplitter()
    return block.cut(pocket.fuse(pocket.mirror(V(0, 0, zc), V(0, 0, 1)))).removeSplitter()


def tipEdge(shape):
    """The straight edge whose two faces have opposite normals"""
    found = []
    for e in shape.Edges:
        if e.Curve.TypeId != "Part::GeomLine":
            continue
        faces = shape.ancestorsOfType(e, Part.Face)
        if len(faces) != 2:
            continue
        m = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
        n = [f.normalAt(*f.Surface.parameter(m)) for f in faces]
        if n[0].dot(n[1]) < -1 + 1e-9:
            found.append(e)
    assert len(found) == 1, len(found)
    return found[0]


def faceKinds(shape):
    k = {}
    for f in shape.Faces:
        n = f.Surface.__class__.__name__
        k[n] = k.get(n, 0) + 1
    return k


class OverrunOntoTangentRoundTest(unittest.TestCase):
    """ops#1139 (a studio's first stop), designed: a block 80 x 80 x 25 with a cavity x a..30,
    y -30..30, z 5..25, open at the top, its two corners at x = 30 rounded r 8, and a = 14 + d, so
    each wall strip y = +-30 is 8 - d wide. A round r 8 on the cavity's two vertical edges at x = a:
    for an overrun d of a few microns its strip runs past the wall's end onto the corner round, in
    material only t^2 / 2R deep at the distance t, and the run-off check's one point read ON: the
    round was refused "into the air". Onshape builds it: the wall strips are consumed and each round
    ends on the earlier round (the face and edge counts of the part unchanged). Per edge the round
    adds h (R^2 (1 - pi/4) - L), L the part of the plain fill already in the material."""

    R, W, Z0, Z1 = 8.0, 30.0, 5.0, 25.0

    def model(self, d, widen=None, convex=False, split=False):
        R, W, Z0, Z1 = self.R, self.W, self.Z0, self.Z1
        a = W - 2 * R + d
        base = Part.makeBox(80, 80, Z1, V(-40, -40, 0))
        if split:
            # The wall goes on past x = 22 as a second, coplanar face
            cavity = Part.makeBox(W - R - a, 2 * W, Z1 - Z0 + 1, V(a, -W, Z0)).fuse(
                Part.makeBox(R, 2 * W, Z1 - Z0 + 1, V(W - R, -W, Z0))
            )
            return base.cut(cavity), a
        if convex:
            # The wall ends at x = 22 on a convex edge: the cavity widens to |y| 35 beyond it
            cavity = Part.makeBox(W - R - a, 2 * W, Z1 - Z0 + 1, V(a, -W, Z0)).fuse(
                Part.makeBox(R, 2 * W + 10, Z1 - Z0 + 1, V(W - R, -W - 5, Z0))
            )
            return base.cut(cavity).removeSplitter(), a
        cavity = Part.makeBox(W - a, 2 * W, Z1 - Z0 + 1, V(a, -W, Z0))
        cavity = cavity.makeFillet(
            R, [e for e in cavity.Edges if e.BoundBox.ZLength > 1 and abs(e.CenterOfMass.x - W) < 1e-6]
        )
        if widen:
            # Over z widen[0]..widen[1] the cavity widens to |y| 35 beyond x = 22: that band of
            # the overrun lies in the air
            z0, z1 = widen
            cavity = cavity.fuse(Part.makeBox(R, 2 * W + 10, z1 - z0, V(W - R, -W - 5, z0)))
        return base.cut(cavity).removeSplitter(), a

    def picks(self, shape, a):
        return [
            e
            for e in shape.Edges
            if e.BoundBox.ZLength > 1
            and abs(e.CenterOfMass.x - a) < 1e-6
            and abs(abs(e.CenterOfMass.y) - self.W) < 1e-6
        ]

    def added(self, d, edges=2):
        R = self.R
        lens = R * d - (d / 2) * math.sqrt(R * R - d * d / 4) - R * R * math.asin(d / (2 * R))
        return edges * (self.Z1 - self.Z0) * (R * R * (1 - math.pi / 4) - lens)

    def built(self, d, edges=2):
        shape, a = self.model(d)
        picked = self.picks(shape, a)
        self.assertEqual(len(picked), 2)
        result = shape.makeFillet(self.R, picked[:edges])
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertAlmostEqual(
            result.Volume - shape.Volume, self.added(d, edges), delta=1e-7 * self.added(d, edges)
        )
        return shape, result

    def refused(self, shape, a, reason="a concave dress-up runs past its face into the air"):
        # Refused by the run-off check itself (reason), or by any check (reason None)
        picked = self.picks(shape, a)
        self.assertEqual(len(picked), 2)
        with self.assertRaises(Part.OCCError) as raised:
            shape.makeFillet(self.R, picked)
        if reason:
            self.assertIn(reason, str(raised.exception))

    def testStudiosForm(self):
        # 1. The studio's form: built, the counts the base's (Onshape's), no wall strip left
        shape, result = self.built(0.006)
        self.assertEqual(len(result.Faces), len(shape.Faces))
        self.assertEqual(len(result.Edges), len(shape.Edges))
        walls = [
            f
            for f in result.Faces
            if f.Surface.__class__.__name__ == "Plane"
            and abs(abs(f.CenterOfMass.y) - self.W) < 1e-9
            and f.BoundBox.XMax < self.W - self.R + 1e-6
            and f.BoundBox.ZMin > self.Z0 - 1e-9
        ]
        self.assertEqual(walls, [])

    def testOneEdge(self):
        self.built(0.006, edges=1)

    def testAcrossTheOldThreshold(self):
        # 2. Each builds to its closed form; 0.013 and 0.5 built before ops#1139, unchanged
        for d in (0.003, 0.012, 0.013, 0.5):
            with self.subTest(d=d):
                self.built(d)

    def testMixedPieceRefused(self):
        # 3. Part of the overrun lies in the air (the "any outside" clause), and a wall that ends
        # on a convex edge (all of it in the air): refused, as before ops#1139
        self.refused(*self.model(0.006, widen=(15, self.Z1 + 1)))
        self.refused(*self.model(0.006, convex=True))
        # A thin band of air at the top, between the run-off check's sample points: the fuse's
        # check of the result refuses it (a strip's contact left standing over the air)
        self.refused(*self.model(0.006, widen=(24, self.Z1 + 1)), reason=None)

    def testAllOnRefused(self):
        # 4. The overrun lies on a coplanar face of the base (no point inside): refused, as before
        self.refused(*self.model(0.006, split=True))

    def testNeverSilentBelowTheFusesLimit(self):
        # 5. Where the two rounds' cylinders are nearer than OCCT's tolerance: the closed form or
        # an error
        for d in (1e-4, 1e-6):
            with self.subTest(d=d):
                shape, a = self.model(d)
                try:
                    result = shape.makeFillet(self.R, self.picks(shape, a))
                except Part.OCCError:
                    continue
                self.assertTrue(result.isValid())
                self.assertAlmostEqual(
                    result.Volume - shape.Volume, self.added(d), delta=1e-7 * self.added(d)
                )

    def testChamferUnchanged(self):
        # 6. A chamfer of 8 at the same overrun takes OCCT's own route, before and after ops#1139
        # (its volume, more than the plane wedge's, is ops#1139's debt)
        shape, a = self.model(0.006)
        result = shape.makeChamfer(self.R, self.picks(shape, a))
        self.assertTrue(result.isValid())
        self.assertAlmostEqual(result.Volume - shape.Volume, 1280.000359820, delta=1e-6)
        self.assertEqual(len(result.Faces), len(shape.Faces))

    def testFillKeptOverALedgeUnchanged(self):
        # 7. A fill kept over its face (the route before the new one) builds as before
        ledge = FillOverALedgeTest("testArcAndLinesNarrow")
        self.assertAlmostEqual(ledge.check((1.2, 1.3, 1.42), 15).Volume, 1090.429422, delta=1e-5)


class NotchMouthBallTest(unittest.TestCase):
    """ops#1202 B (RB164): a round along a notch's mouth, over the rounds of its floor. Block x, y
    -20..20, z -10..10; a trapezoid notch cut from z 2 up through the face y -20 (mouth 12, back at
    y -16.247, flanks of slope 3.753 / 1.113); q 1 on the two slanted floor lines; then R on the
    mouth chain on y -20 (flank line, ellipse, floor line, ellipse, flank line). OCCT's rounds along
    the ellipses are B-splines whose section is a circle in the plane normal to the edge, up to
    0.032 off the rolling ball at R 2 (too little cut). The correction (RollingBallBlend) declined the
    chain: the flanks' rounds end on the top face, which it took for a third wall.

    Expected, geometrically: each ellipse round is the ball's surface. Its centre runs on the plane
    y = -20 + R (R from the front face) and on the cylinder of radius 1 + R about the floor round's
    axis (the floor round is concave: the ball lies in the material outside it). Every sampled point
    of the two B-spline faces lies at R from that curve (within 1e-6). The other new faces are the
    cylinders of radius R along the three lines."""

    SLOPE = 3.753 / 1.113

    def base(self):
        bx = 6.0 - 3.753 / self.SLOPE
        pts = [V(6.0, -20.0, 2), V(bx, -16.247, 2), V(-bx, -16.247, 2), V(-6.0, -20.0, 2)]
        first, last = pts[0], pts[-1]
        d0 = first - pts[1]
        d0.normalize()
        d1 = last - pts[-2]
        d1.normalize()
        poly = [first + d0 * (1.0 / abs(d0.y))] + pts + [last + d1 * (1.0 / abs(d1.y))]
        notch = Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, 9))
        box = Part.makeBox(40, 40, 20, V(-20, -20, -10)).cut(notch)
        floor = [
            e
            for e in box.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMin - 2) < 1e-9
            and abs(e.BoundBox.ZMax - 2) < 1e-9
            and abs(e.BoundBox.YMin + 20) < 1e-9
            and e.BoundBox.YMax > -20 + 1e-6
        ]
        self.assertEqual(len(floor), 2)
        return box.makeFillet(1.0, floor)

    def mouth(self, shape):
        chain = [
            e
            for e in shape.Edges
            if abs(e.BoundBox.YMin + 20) < 1e-7
            and abs(e.BoundBox.YMax + 20) < 1e-7
            and e.BoundBox.ZMin > 2 - 1e-6
            and e.BoundBox.ZMin < 10 - 1e-7
        ]
        self.assertEqual(len(chain), 5)
        return chain

    def ballMiss(self, base, face, r):
        side = face.BoundBox.Center.x > 0
        floor = [
            f
            for f in base.Faces
            if f.Surface.TypeId == "Part::GeomCylinder"
            and abs(f.Surface.Radius - 1) < 1e-9
            and (f.BoundBox.Center.x > 0) == side
        ]
        self.assertEqual(len(floor), 1)
        offset = Part.Cylinder()
        offset.Center = floor[0].Surface.Center
        offset.Axis = floor[0].Surface.Axis
        offset.Radius = 1.0 + r
        centres = [c.toShape() for c in offset.intersect(Part.Plane(V(0, -20 + r, 0), V(0, 1, 0)))]
        centres = Part.makeCompound(centres)
        u0, u1, v0, v1 = face.ParameterRange
        worst = 0.0
        for i in range(1, 12):
            for j in range(1, 12):
                p = face.Surface.value(u0 + (u1 - u0) * i / 12.0, v0 + (v1 - v0) * j / 12.0)
                worst = max(worst, abs(centres.distToShape(Part.Vertex(p))[0] - r))
        return worst

    def testEllipseRoundsAreTheBall(self):
        base = self.base()
        self.assertEqual(len(base.Faces), 12)
        for r in (1.0, 1.5, 2.0):
            result = base.makeFillet(r, self.mouth(base))
            self.assertTrue(result.isValid(), r)
            self.assertEqual(len(result.Faces), 17, r)
            # (the floor rounds' cylinders lie along the slanted floor lines; the new ones along z
            # (the flanks' lines) and x (the floor line))
            cylinders = [
                f
                for f in result.Faces
                if f.Surface.TypeId == "Part::GeomCylinder"
                and (abs(abs(f.Surface.Axis.z) - 1) < 1e-9 or abs(abs(f.Surface.Axis.x) - 1) < 1e-9)
            ]
            splines = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
            self.assertEqual(len(cylinders), 3, r)
            for f in cylinders:
                self.assertAlmostEqual(f.Surface.Radius, r, delta=1e-9)
            self.assertEqual(len(splines), 2, r)
            for f in splines:
                self.assertLess(self.ballMiss(base, f, r), 1e-6, r)


class NotchMouthMeetTest(unittest.TestCase):
    """ops#1202 A (RB164, RB175): a round along a V notch's mouth, over the rounds of its floor. Block x, y
    -20..20, z -10..10; the triangle (1.113, -20) (0, -16.247) (-1.113, -20) cut from z 2 up through the
    face y -20; q 1 on the two slanted floor lines; then R on the mouth chain on y -20 (flank line,
    ellipse, floor line, ellipse, flank line). The floor between the two q rounds is a strip 0.14 wide
    at the mouth, so the two ellipse rounds meet over it.

    Expected, geometrically (Onshape's option (b), RB175): each ellipse round is the rolling ball's pipe
    on c_i, the plane y = -20 + R cut by the cylinder of radius 1 + R about Q_i's axis. It is tangent to
    the front face and to Q_i until its contact on Q_i reaches the groove G = Q_1 n Q_2 (at x 0), then
    runs on touching the front face only, to M, where c_i crosses x 0. The two pipes meet in a concave
    crease in the plane x 0 from T (on G) to M (on the front face). The floor triangle and the floor
    line's round vanish: F 11 -> 14 (2 swept faces and 2 cylinders). Below R 0.236 c_i's lowest point
    stays on its own side and the floor line gets a ball of its own: OCCT's case, as before."""

    # RB175 (Onshape): V, the vertices on x 0 (M on the front face, T on G), the crease's z on x 0
    ONSHAPE = {
        2.0: (31959.740196, (-20.0, 0.042228), (-18.245526, 2.098018),
              [(-19.99, 0.244776), (-19.75, 1.02876), (-19.5, 1.39492), (-19.0, 1.824726), (-18.5, 2.045),
               (-18.3, 2.089771)]),
        1.0: (31965.914686, (-20.0, 1.011835), (-19.057151, 2.020411),
              [(-19.99, 1.153729), (-19.75, 1.6785), (-19.5, 1.885799), (-19.25, 1.989729)]),
    }

    def base(self):
        pts = [V(1.113, -20.0, 2.0), V(0.0, -16.247, 2.0), V(-1.113, -20.0, 2.0)]
        d0 = pts[0] - pts[1]
        d0.normalize()
        d1 = pts[-1] - pts[-2]
        d1.normalize()
        poly = [pts[0] + d0 * (1.0 / abs(d0.y))] + pts + [pts[-1] + d1 * (1.0 / abs(d1.y))]
        notch = Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, 9))
        box = Part.makeBox(40, 40, 20, V(-20, -20, -10)).cut(notch)
        floor = [
            e
            for e in box.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMin - 2) < 1e-9
            and abs(e.BoundBox.ZMax - 2) < 1e-9
            and abs(e.BoundBox.YMin + 20) < 1e-9
            and e.BoundBox.YMax > -20 + 1e-6
        ]
        self.assertEqual(len(floor), 2)
        q = box.makeFillet(1.0, floor)
        self.assertEqual(len(q.Faces), 11)
        return q

    def testRoundsMeetOverTheStrip(self):
        base = self.base()
        for r in (2.0, 1.0):
            volume, m, t, crease = self.ONSHAPE[r]
            result = base.makeFillet(r, NotchMouthBallTest.mouth(self, base))
            self.assertTrue(result.isValid(), r)
            self.assertEqual((len(result.Faces), len(result.Edges), len(result.Vertexes)), (14, 32, 20), r)
            self.assertAlmostEqual(result.Volume, volume, delta=3e-4)
            # No face is left on the floor's plane, z 2
            for f in result.Faces:
                if f.Surface.TypeId == "Part::GeomPlane":
                    self.assertFalse(abs(f.BoundBox.ZMin - 2) < 1e-9 and abs(f.BoundBox.ZMax - 2) < 1e-9, r)
            splines = [f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]
            cylinders = [
                f
                for f in result.Faces
                if f.Surface.TypeId == "Part::GeomCylinder"
                and abs(f.Surface.Radius - r) < 1e-9
                and abs(abs(f.Surface.Axis.z) - 1) < 1e-9
            ]
            self.assertEqual(len(splines), 2, r)
            self.assertEqual(len(cylinders), 2, r)
            for f in splines:
                self.assertLess(NotchMouthBallTest.ballMiss(self, base, f, r), 1e-6, r)
                # Each lies on its own side of x 0 (its points; a spline face's box is its poles')
                xs = [p.x for p in f.tessellate(0.01)[0]]
                self.assertTrue(min(xs) > -1e-6 or max(xs) < 1e-6, r)
            onPlane = [v.Point for v in result.Vertexes if abs(v.Point.x) < 1e-7 and v.Point.y < -17]
            for y, z in (m, t):
                self.assertTrue(
                    any(abs(p.y - y) < 1e-5 and abs(p.z - z) < 1e-5 for p in onPlane), (r, y, z, onPlane)
                )
            # The crease on x 0: the top of the solid there
            for y, z in crease:
                section = result.section(Part.makeLine(V(0, y, 5), V(0, y, -5)))
                top = max(p.Point.z for p in section.Vertexes)
                self.assertAlmostEqual(top, z, delta=1e-5, msg=(r, y))

    def testTurnedAboutTheFlankLines(self):
        # ops#898 E, change 1: the same mouth turned about z (the flank lines' direction) in steps of
        # 15 degrees, so that +x (OCCT's default seam of a cylinder along z) lies inside a flank
        # round's arc, on one of its contact lines (90: the front face's outward normal along +x), or
        # outside. The round is the same solid in every position: 14 faces, valid, RB175's volume.
        # Before the change 7 of the 24 were refused (2 cylinders split at the seam: 4 faces more)
        base = self.base()
        chain = NotchMouthBallTest.mouth(self, base)
        index = [i for i, e in enumerate(base.Edges) if any(e.isSame(c) for c in chain)]
        volume = self.ONSHAPE[2.0][0]
        for degrees in range(0, 360, 15):
            turn = FreeCAD.Matrix()
            turn.rotateZ(math.radians(degrees))
            turned = base.copy()
            turned.transformShape(turn, True)
            result = turned.makeFillet(2.0, [turned.Edges[i] for i in index])
            self.assertTrue(result.isValid(), degrees)
            self.assertEqual(len(result.Faces), 14, degrees)
            self.assertAlmostEqual(result.Volume, volume, delta=3e-4, msg=degrees)

    def testJustAboveTheLimit(self):
        # c_i's lowest point passes x 0 at R 0.236 and Q_i's contact reaches G before M from there on
        # (skeptic sk1202b, point 2): R 0.3 is the same case
        base = self.base()
        result = base.makeFillet(0.3, NotchMouthBallTest.mouth(self, base))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), 14)
        self.assertEqual(len([f for f in result.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]), 2)

    def testBelowTheLimitIsNotThisCase(self):
        # R 0.15: c_i's lowest point stays on its own side, so the floor line gets a ball of its own
        # between the two ellipse rounds (B's topology). OCCT builds it, and nothing here changes:
        # the floor triangle stays (one face on z 2), F 16 with 5 cylinders
        base = self.base()
        result = base.makeFillet(0.15, NotchMouthBallTest.mouth(self, base))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Faces), 16)
        floor = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomPlane"
            and abs(f.BoundBox.ZMin - 2) < 1e-9
            and abs(f.BoundBox.ZMax - 2) < 1e-9
        ]
        self.assertEqual(len(floor), 1)

    def testOneFloorRoundDroppedParity(self):
        # ops#1471 B4 (RB329): q only on the x > 0 floor line, then R on the mouth chain on y -20 (now
        # flank line, ellipse, floor line, flank line). Onshape fails at R 2 ("Failed to fillet
        # selections", a fresh fillet too) and builds at R 1. The fork: R 2 raises (never a silent
        # result), R 1 builds one valid solid that removes material from the q base
        base = Part.makeBox(40, 40, 20, V(-20, -20, -10))
        pts = [V(1.113, -20.0, 2.0), V(0.0, -16.247, 2.0), V(-1.113, -20.0, 2.0)]
        d0 = pts[0] - pts[1]
        d0.normalize()
        d1 = pts[-1] - pts[-2]
        d1.normalize()
        poly = [pts[0] + d0 * (1.0 / abs(d0.y))] + pts + [pts[-1] + d1 * (1.0 / abs(d1.y))]
        box = base.cut(Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, 9)))
        floor = [
            e
            for e in box.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMin - 2) < 1e-9
            and abs(e.BoundBox.ZMax - 2) < 1e-9
            and abs(e.BoundBox.YMin + 20) < 1e-9
            and e.BoundBox.YMax > -20 + 1e-6
            and e.BoundBox.XMax > 0.5
        ]
        self.assertEqual(len(floor), 1)
        q = box.makeFillet(1.0, floor)
        chain = [
            e
            for e in q.Edges
            if abs(e.BoundBox.YMin + 20) < 1e-9
            and abs(e.BoundBox.YMax + 20) < 1e-9
            and abs(e.BoundBox.XMin) < 2.5
            and abs(e.BoundBox.XMax) < 2.5
        ]
        self.assertEqual(len(chain), 4)
        with self.assertRaises(Part.OCCError):
            q.makeFillet(2.0, chain)
        result = q.makeFillet(1.0, chain)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertLess(result.Volume, q.Volume - 1e-3)


class NotchMouthsInOneSelectionTest(unittest.TestCase):
    """ops#1233 (RB245-246): several of NotchMouthMeetTest's V-notch mouths filleted in one selection.
    Block x, y -20..20, z -10..10; n notches on the face y -20 centred at x = c, each the triangle
    (c+1.113, -20) (c, -16.247) (c-1.113, -20) cut from z 2 up through the top, q 1 on its two slanted
    floor lines; R 2 on every mouth's five-edge chain on y -20, all in one selection. Variant P: a slab
    x -20..20, y -24..-10, z 10..16 over the mouths, so each flank line ends under its plane underside.

    Expected, geometrically: mouths apart give the one-mouth fillets together: one valid solid, +3/+6/+3
    per mouth, the removed volume the sum of the one-mouth removals, and no difference from the mouths
    filleted one at a time. Two mouths 4.5 apart ("meet") overlap on the front face between their inner
    flank lines; the result is the base less both mouths' removals (Onshape builds it, in one feature and
    one mouth at a time alike: +6/+11/+5, removed 16.285559 against FreeCAD's 1.9e-5 relative larger
    fillet surfaces). The inner flank cylinders meet in the line x = 0 and F stays one face."""

    R = 2.0

    def base(self, centres, slab=False, ceiling=()):
        top = 16.0 if ceiling else 10.0
        box = Part.makeBox(40, 40, top + 10.0, V(-20, -20, -10))
        if slab:
            pts = [V(-20, -20, 10), V(-20, -24, 10), V(-20, -24, 16), V(-20, -10, 16), V(-20, -10, 10), V(-20, -20, 10)]
            box = box.fuse(Part.Face(Part.makePolygon(pts)).extrude(V(40, 0, 0))).removeSplitter()
        for c in tuple(centres) + tuple(ceiling):
            pts = [V(c + 1.113, -20.0, 2.0), V(c, -16.247, 2.0), V(c - 1.113, -20.0, 2.0)]
            d0 = pts[0] - pts[1]
            d0.normalize()
            d1 = pts[-1] - pts[-2]
            d1.normalize()
            poly = [pts[0] + d0 * (5.0 / abs(d0.y))] + pts + [pts[-1] + d1 * (5.0 / abs(d1.y))]
            height = 8.0 if c in ceiling else 15.0 + top
            notch = Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, height))
            box = box.cut(notch).removeSplitter()
        floor = [
            e
            for e in box.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMin - 2) < 1e-9
            and abs(e.BoundBox.ZMax - 2) < 1e-9
            and abs(e.BoundBox.YMin + 20) < 1e-9
            and e.BoundBox.YMax > -20 + 1e-6
        ]
        self.assertEqual(len(floor), 2 * (len(centres) + len(ceiling)))
        return box.makeFillet(1.0, floor)

    def mouth(self, shape, c, top=10.0):
        chain = [
            e
            for e in shape.Edges
            if abs(e.BoundBox.YMin + 20) < 1e-7
            and abs(e.BoundBox.YMax + 20) < 1e-7
            and 2 - 1e-6 < e.BoundBox.ZMin < top - 1e-6
            and e.BoundBox.ZMax < top + 1e-7
            and not (e.BoundBox.ZMin > 2 + 1e-6 and e.BoundBox.ZMax - e.BoundBox.ZMin < 1e-7)
            and abs(e.BoundBox.Center.x - c) < 1.5
        ]
        self.assertEqual(len(chain), 5, c)
        return chain

    @staticmethod
    def counts(a, b):
        return (len(a.Faces) - len(b.Faces), len(a.Edges) - len(b.Edges), len(a.Vertexes) - len(b.Vertexes))

    def inTurn(self, base, centres):
        shape = base
        for c in centres:
            shape = shape.makeFillet(self.R, self.mouth(shape, c))
        return shape

    def testMouthsApartBuildAsOneAtATime(self):
        # Each fillet here takes several seconds (OCCT's attempt and the routes before this one): F two and
        # P two only; three mouths are in the designed case (scripts/repro_1233_multi_mouth.py, ops repo)
        for slab, centres in ((False, (-8.0, 8.0)), (True, (-8.0, 8.0))):
            label = (slab, centres)
            base = self.base(centres, slab)
            n = len(centres)
            result = base.makeFillet(self.R, [e for c in centres for e in self.mouth(base, c)])
            self.assertTrue(result.isValid(), label)
            self.assertEqual(len(result.Solids), 1, label)
            self.assertEqual(self.counts(result, base), (3 * n, 6 * n, 3 * n), label)
            # Apart, the mouths in turn remove each one's own volume: the sum of the one-mouth removals
            turn = self.inTurn(base, centres)
            self.assertEqual(self.counts(turn, base), (3 * n, 6 * n, 3 * n), label)
            self.assertAlmostEqual(base.Volume - result.Volume, base.Volume - turn.Volume, delta=1e-5, msg=label)
            self.assertLess(result.cut(turn).Volume + turn.cut(result).Volume, 1e-6, label)

    def testMeetingMouthsBuildAsOnshape(self):
        base = self.base((-2.25, 2.25))
        result = base.makeFillet(self.R, self.mouth(base, -2.25) + self.mouth(base, 2.25))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(self.counts(result, base), (6, 11, 5))
        self.assertAlmostEqual(base.Volume - result.Volume, 16.285559, delta=2.5e-5 * 16.285559)
        # The inner flank cylinders meet in the line x = 0 (Onshape: x -1.561..0 and 0..1.561)
        inner = [
            f
            for f in result.Faces
            if f.Surface.TypeId == "Part::GeomCylinder" and f.BoundBox.ZMax > 9.0 and abs(f.BoundBox.Center.x) < 1.0
        ]
        self.assertEqual(len(inner), 2)
        shared = [e for e in inner[0].Edges if any(e.isSame(x) for x in inner[1].Edges)]
        self.assertEqual(len(shared), 1)
        self.assertAlmostEqual(shared[0].BoundBox.XMin, 0.0, delta=1e-6)
        self.assertAlmostEqual(shared[0].BoundBox.XMax, 0.0, delta=1e-6)
        # One mouth at a time: the second mouth meets the first's rounds (+3/+5/+2, as Onshape's second
        # mouth), and the result is the one-selection result (both orders give it; one is run here)
        for order in ((2.25, -2.25),):
            first = base.makeFillet(self.R, self.mouth(base, order[0]))
            second = first.makeFillet(self.R, self.mouth(first, order[1]))
            self.assertTrue(second.isValid(), order)
            self.assertEqual(self.counts(second, first), (3, 5, 2), order)
            self.assertLess(result.cut(second).Volume + second.cut(result).Volume, 1e-6, order)

    def testOneMouthRefusedRefusesTheSelectionByItsCause(self):
        # A free mouth at x -8 and one at x 8 whose notch stops at z 10 inside the block (a flat ceiling,
        # no Onshape row, refused alone): the selection is refused as a whole, never the free mouth
        # alone, and the message names the refused mouth's own cause, not the strip between its floor
        # rounds (narrowStrip's "would overflow a strip")
        base = self.base((-8.0,), ceiling=(8.0,))
        chain = self.mouth(base, -8.0, top=16.0) + self.mouth(base, 8.0, top=10.0 + 1e-6)
        with self.assertRaises(Part.OCCError) as caught:
            base.makeFillet(self.R, chain)
        message = str(caught.exception)
        self.assertIn("of 2 notch mouths in one selection, the one at (8, -20, 2): ", message)
        self.assertNotIn("overflow", message)

    @staticmethod
    def notch(box, points, outward, height):
        # a V notch: the triangle (a point on the block's face, the apex, a point on the face) carried 5 past the face
        d0 = points[0] - points[1]
        d0.normalize()
        d1 = points[-1] - points[-2]
        d1.normalize()
        poly = [points[0] + d0 * (5.0 / abs(d0.dot(outward)))] + points
        poly += [points[-1] + d1 * (5.0 / abs(d1.dot(outward)))]
        prism = Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, height))
        return box.cut(prism).removeSplitter()

    @staticmethod
    def floorRounds(box, levels):
        floor = []
        for e in box.Edges:
            bb = e.BoundBox
            if e.Curve.TypeId != "Part::GeomLine":
                continue
            if not any(abs(bb.ZMin - z) < 1e-9 and abs(bb.ZMax - z) < 1e-9 for z in levels):
                continue
            mid = e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))
            if abs(mid.x) < 20 - 1e-6 and abs(mid.y) < 20 - 1e-6:
                floor.append(e)
        return box.makeFillet(1.0, floor)

    def testRoundOverflowingOntoAnotherMouthsFaceRefused(self):
        # Mouth A on y -20 with its right flank line at x 19.2: its flank round touches F 1.493 past the
        # flank line (the wall's 106.5 degree corner), at x 20.69, past the block's edge, so it would cut
        # the face x 20 (refused alone: a face beyond its chain's). Mouth B on that face x 20, far from A,
        # must not make that face A's own: the selection is refused, naming A (review of ops#1233, P1)
        c = 19.2 - 1.113
        box = Part.makeBox(40, 40, 20, V(-20, -20, -10))
        box = self.notch(box, [V(c + 1.113, -20, 2), V(c, -16.247, 2), V(c - 1.113, -20, 2)], V(0, -1, 0), 15.0)
        box = self.notch(box, [V(20, 1.113, 2), V(16.247, 0, 2), V(20, -1.113, 2)], V(1, 0, 0), 15.0)
        base = self.floorRounds(box, (2.0,))
        a = self.mouth(base, c)
        b = [
            e
            for e in base.Edges
            if abs(e.BoundBox.XMin - 20) < 1e-7
            and abs(e.BoundBox.XMax - 20) < 1e-7
            and 2 - 1e-6 < e.BoundBox.ZMin < 10 - 1e-6
            and e.BoundBox.ZMax < 10 + 1e-7
            and abs(e.BoundBox.Center.y) < 1.5
        ]
        self.assertEqual(len(b), 5)
        with self.assertRaises(Part.OCCError) as caught:
            base.makeFillet(self.R, a + b)
        message = str(caught.exception)
        self.assertIn("of 2 notch mouths in one selection, the one at (18.087, -20, 2): ", message)
        self.assertIn("a notch mouth's round reaches a face beyond its chain's", message)

    def testMouthsOnOneFlankAxisBuildAsOneAtATime(self):
        # A notch from the top (floor z 2) and one from the bottom (floor z -2) at x -8: their flank rounds
        # share axis lines, and each round goes to its own mouth by where it lies along its flank line
        # (review of ops#1233, P2)
        box = Part.makeBox(40, 40, 20, V(-20, -20, -10))
        box = self.notch(box, [V(-6.887, -20, 2), V(-8, -16.247, 2), V(-9.113, -20, 2)], V(0, -1, 0), 15.0)
        box = self.notch(box, [V(-6.887, -20, -2), V(-8, -16.247, -2), V(-9.113, -20, -2)], V(0, -1, 0), -15.0)
        base = self.floorRounds(box, (2.0, -2.0))

        def down(shape):
            chain = [
                e
                for e in shape.Edges
                if abs(e.BoundBox.YMin + 20) < 1e-7
                and abs(e.BoundBox.YMax + 20) < 1e-7
                and -10 + 1e-6 < e.BoundBox.ZMax < -2 + 1e-6
                and e.BoundBox.ZMin > -10 - 1e-7
                and abs(e.BoundBox.Center.x + 8) < 1.5
            ]
            self.assertEqual(len(chain), 5)
            return chain

        result = base.makeFillet(self.R, self.mouth(base, -8.0) + down(base))
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(self.counts(result, base), (6, 12, 6))
        first = base.makeFillet(self.R, self.mouth(base, -8.0))
        turn = first.makeFillet(self.R, down(first))
        self.assertLess(result.cut(turn).Volume + turn.cut(result).Volume, 1e-6)


class NotchMouthUnderFaceTest(unittest.TestCase):
    """ops#898 E (RB199-RB201): NotchMouthMeetTest's V notch with a slab over its mouth, the notch cut on
    up through the slab (z 2..17), so that each flank line (x +-1.113, y -20, z 2..10) ends under the
    slab's underside E: E square to the line, concave with the front face y -20, convex with the
    flank. The slab: x -20..20, y -24..-10, z up to 16; its underside from (y -20, z 10) to (y -24,
    z 14) is P a plane z 10 (then up), C an arc of radius 4 about (y -20, z 14), level at the wall,
    or S a B-spline curve level at the wall, the face a bounded B-spline surface whose bound is
    the edge with the front face. R 2 on the mouth.

    Expected, geometrically, as Onshape builds the three (RB199-RB201: one new cylinder per flank,
    E still one face, no face for the end): the control is the same mouth with free ends at z 10
    (NotchMouthMeetTest's block, the notch through its top), whose removed volume P and S remove
    too (S's surface runs on first order, in the plane z 10), with the round's upper end vertices
    at z 10. C runs on its own cylinder: its end vertices lie on the cylinder of radius 4 and the
    removed volume is larger than the control's. +3 faces each."""

    R = 2.0

    def slab(self, kind, depth=4.0, x0=-20.0, x1=20.0):
        y0, z0 = -20.0, 10.0
        if kind == "P":
            under = Part.LineSegment(V(x0, y0, z0), V(x0, y0 - depth, z0)).toShape()
            rest = [V(x0, y0 - depth, z0), V(x0, y0 - depth, 16), V(x0, -10, 16), V(x0, -10, z0), V(x0, y0, z0)]
        else:
            if kind == "C":
                a = math.pi / 4
                under = Part.Arc(
                    V(x0, y0, z0),
                    V(x0, y0 - depth * math.sin(a), z0 + depth - depth * math.cos(a)),
                    V(x0, y0 - depth, z0 + depth),
                ).toShape()
            else:
                curve = Part.BSplineCurve()
                curve.interpolate(
                    [V(x0, y0, z0), V(x0, y0 - 2, z0 + 0.6), V(x0, y0 - depth, z0 + depth)],
                    Tangents=[V(0, -1, 0), V(0, -1, 0.3), V(0, -1, 1)],
                    TangentFlags=[True, False, False],
                )
                under = curve.toShape()
            rest = [V(x0, y0 - depth, z0 + depth), V(x0, y0 - depth, 16), V(x0, -10, 16), V(x0, -10, z0), V(x0, y0, z0)]
        solid = Part.Face(Part.Wire([under] + Part.makePolygon(rest).Edges)).extrude(V(x1 - x0, 0, 0))
        if kind == "S":
            faces = [
                f.toNurbs().Faces[0] if f.Surface.TypeId == "Part::GeomSurfaceOfExtrusion" else f
                for f in solid.Faces
            ]
            shell = Part.Shell(faces)
            shell.sewShape()
            solid = Part.Solid(shell)
        return solid

    def base(self, slab=None, top=17.0, centres=(0.0,), slabAfter=False):
        box = Part.makeBox(40, 40, 20, V(-20, -20, -10))
        if slab is not None and not slabAfter:
            box = box.fuse(slab).removeSplitter()
        for cx in centres:
            pts = [V(cx + 1.113, -20.0, 2.0), V(cx, -16.247, 2.0), V(cx - 1.113, -20.0, 2.0)]
            d0 = pts[0] - pts[1]
            d0.normalize()
            d1 = pts[-1] - pts[-2]
            d1.normalize()
            poly = [pts[0] + d0 * (5.0 / abs(d0.y))] + pts + [pts[-1] + d1 * (5.0 / abs(d1.y))]
            box = box.cut(Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, top - 2)))
        if slab is not None and slabAfter:
            box = box.fuse(slab)
        box = box.removeSplitter()
        floor = [
            e
            for e in box.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMin - 2) < 1e-9
            and abs(e.BoundBox.ZMax - 2) < 1e-9
            and abs(e.BoundBox.YMin + 20) < 1e-9
            and e.BoundBox.YMax > -20 + 1e-6
        ]
        self.assertEqual(len(floor), 2 * len(centres))
        return box.makeFillet(1.0, floor)

    def mouth(self, shape, cx=0.0):
        chain = [
            e
            for e in shape.Edges
            if abs(e.BoundBox.YMin + 20) < 1e-7
            and abs(e.BoundBox.YMax + 20) < 1e-7
            and e.BoundBox.ZMin > 2 - 1e-6
            and e.BoundBox.ZMin < 10 - 1e-6
            and e.BoundBox.ZMax < 10 + 1e-7
            and abs(e.BoundBox.Center.x - cx) < 3
        ]
        # (not an edge level at z 10: E's or a ceiling's with the front face)
        self.assertEqual(len(chain), 5)
        return chain

    def control(self):
        base = NotchMouthMeetTest.base(self)
        return base.Volume - base.makeFillet(self.R, NotchMouthBallTest.mouth(self, base)).Volume

    def undersideFaces(self, shape):
        return [f for f in shape.Faces if f.BoundBox.YMin < -23 and abs(f.BoundBox.ZMin - 10) < 1e-6]

    def endVertices(self, shape):
        return [
            v.Point
            for v in shape.Vertexes
            if -20 + 1e-6 < v.Point.y < -18 and v.Point.z > 9 and abs(v.Point.x) < 2
        ]

    def check(self, kind):
        base = self.base(self.slab(kind))
        result = base.makeFillet(self.R, self.mouth(base))
        self.assertTrue(result.isValid(), kind)
        self.assertEqual(len(result.Faces) - len(base.Faces), 3, kind)
        # ops#1234: the old corner vertex goes for every E, the cylinder's (its two arcs of one ellipse) too
        self.assertEqual(len(result.Edges) - len(base.Edges), 6, kind)
        self.assertEqual(len(result.Vertexes) - len(base.Vertexes), 3, kind)
        if kind != "S":
            # Part's BOP check too: the joined edge's tolerance covers its pcurves (review T1). S's corner
            # edges, concatenated B-splines, fail it before ops#1234 as after (debt)
            result.check(True)
        self.assertEqual(len(self.undersideFaces(result)), len(self.undersideFaces(base)), kind)
        ends = self.endVertices(result)
        self.assertEqual(len(ends), 2, kind)
        return base.Volume - result.Volume, ends

    def testUnderAPlane(self):
        removed, ends = self.check("P")
        self.assertAlmostEqual(removed, self.control(), delta=1e-5)
        for p in ends:
            self.assertAlmostEqual(p.z, 10.0, delta=1e-7)

    def testUnderACylinder(self):
        removed, ends = self.check("C")
        self.assertGreater(removed, self.control() + 1e-3)
        for p in ends:
            self.assertAlmostEqual(math.hypot(p.y + 20, p.z - 14), 4.0, delta=1e-6)
            self.assertGreater(p.z, 10 + 1e-3)

    def testUnderABSpline(self):
        removed, ends = self.check("S")
        self.assertAlmostEqual(removed, self.control(), delta=1e-5)
        for p in ends:
            self.assertAlmostEqual(p.z, 10.0, delta=1e-6)

    def testTurnedAndPlaced(self):
        # Change 1 and change 2 together, the B-spline row in a general orientation: once with the
        # geometry turned, once as a placed copy (E with a location). The same solid: +3, the volume
        control = self.control()
        base = self.base(self.slab("S"))
        index = [i for i, e in enumerate(base.Edges) if any(e.isSame(c) for c in self.mouth(base))]
        turn = FreeCAD.Placement(V(3, -2, 5), FreeCAD.Rotation(V(1, 2, 3), 37))
        geometry = base.copy()
        geometry.transformShape(turn.toMatrix(), True)
        placed = base.copy()
        placed.Placement = turn
        for label, shape in (("geometry", geometry), ("placed", placed)):
            result = shape.makeFillet(self.R, [shape.Edges[i] for i in index])
            self.assertTrue(result.isValid(), label)
            self.assertEqual(len(result.Faces) - len(shape.Faces), 3, label)
            self.assertAlmostEqual(shape.Volume - result.Volume, control, delta=1e-5, msg=label)

    def testCylinderTurnedAndPlaced(self):
        # ops#1234: the cylinder row in a general orientation, turned and as a placed copy (edges with a
        # location): the old corner's two ellipse arcs still join, +3 faces, +6 edges, +3 vertices, and
        # the volume the unturned cylinder row removes
        base = self.base(self.slab("C"))
        index = [i for i, e in enumerate(base.Edges) if any(e.isSame(c) for c in self.mouth(base))]
        removed = base.Volume - base.makeFillet(self.R, self.mouth(base)).Volume
        turn = FreeCAD.Placement(V(3, -2, 5), FreeCAD.Rotation(V(1, 2, 3), 37))
        geometry = base.copy()
        geometry.transformShape(turn.toMatrix(), True)
        placed = base.copy()
        placed.Placement = turn
        for label, shape in (("geometry", geometry), ("placed", placed)):
            result = shape.makeFillet(self.R, [shape.Edges[i] for i in index])
            self.assertTrue(result.isValid(), label)
            self.assertEqual(len(result.Faces) - len(shape.Faces), 3, label)
            self.assertEqual(len(result.Edges) - len(shape.Edges), 6, label)
            self.assertEqual(len(result.Vertexes) - len(shape.Vertexes), 3, label)
            result.check(True)
            self.assertAlmostEqual(shape.Volume - result.Volume, removed, delta=1e-5, msg=label)

    def testTwoMouthsUnderOneFaceInSequence(self):
        # sk898e guard 4: two notches at x -5 and 5 under one B-spline underside; the piece of E
        # between them is shared. After the first mouth that piece lies on E's run-on copy, so the
        # second's sliver is on E's own surface. Both orders: +6, twice the control's volume
        control = self.control()
        base = self.base(self.slab("S"), centres=(-5.0, 5.0))
        for order in ((-5.0, 5.0), (5.0, -5.0)):
            shape = base
            for cx in order:
                result = shape.makeFillet(self.R, self.mouth(shape, cx))
                self.assertTrue(result.isValid(), (order, cx))
                self.assertEqual(len(result.Faces) - len(shape.Faces), 3, (order, cx))
                shape = result
            # 1e-4: GProp's default integration reads about 2.5e-5 short per mouth here, over E's
            # boundary with the concatenated corner edges (degree 6); the construction checks the volume
            # adaptively, and the edges lie on both their faces within their 1e-7 tolerance
            self.assertAlmostEqual(base.Volume - shape.Volume, 2 * control, delta=1e-4, msg=order)

    def refuses(self, base, chain, label):
        try:
            result = base.makeFillet(self.R, chain)
        except Part.OCCError:
            return
        # Whatever builds must not be this construction's: no result with E grown over the end
        self.fail("%s built (%d faces more)" % (label, len(result.Faces) - len(base.Faces)))

    def testFormsWithoutAnOnshapeRowRefuse(self):
        # A plate over both (the notch stops under the slab, E concave to both F and the flank), a
        # flat ceiling (the notch stops inside the block, F runs on above: E convex to F, concave
        # to the flank), E oblique to the line, and E's edge with F shorter than the round's
        # footprint on F: refused, as before (skeptic sk898e, guard 3 and Step 0)
        plate = self.base(self.slab("P"), top=10.0, slabAfter=True)
        self.refuses(plate, self.mouth(plate), "plate over both")
        ceiling = Part.makeBox(40, 40, 26, V(-20, -20, -10))
        pts = [V(1.113, -20.0, 2.0), V(0.0, -16.247, 2.0), V(-1.113, -20.0, 2.0)]
        d0 = pts[0] - pts[1]
        d0.normalize()
        d1 = pts[-1] - pts[-2]
        d1.normalize()
        poly = [pts[0] + d0 * (1.0 / abs(d0.y))] + pts + [pts[-1] + d1 * (1.0 / abs(d1.y))]
        ceiling = ceiling.cut(Part.Face(Part.makePolygon(poly + [poly[0]])).extrude(V(0, 0, 8)))
        floor = [
            e
            for e in ceiling.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.BoundBox.ZMin - 2) < 1e-9
            and abs(e.BoundBox.ZMax - 2) < 1e-9
            and abs(e.BoundBox.YMin + 20) < 1e-9
            and e.BoundBox.YMax > -20 + 1e-6
        ]
        ceiling = ceiling.makeFillet(1.0, floor)
        self.refuses(ceiling, self.mouth(ceiling), "flat ceiling")
        # The underside a plane through the edge with F, rising 10 degrees outward: its normal at the
        # flank line's end leans 10 degrees off the line
        rise = 4.0 * math.tan(math.radians(10))
        section = Part.Face(
            Part.makePolygon(
                [V(-20, -20, 10), V(-20, -24, 10 + rise), V(-20, -24, 16), V(-20, -10, 16), V(-20, -10, 10), V(-20, -20, 10)]
            )
        )
        obliqueBase = self.base(section.extrude(V(40, 0, 0)))
        under = [
            f
            for f in obliqueBase.Faces
            if f.Surface.TypeId == "Part::GeomPlane" and abs(abs(f.Surface.Axis.z) - math.cos(math.radians(10))) < 1e-9
        ]
        self.assertTrue(under)
        self.refuses(obliqueBase, self.mouth(obliqueBase), "oblique")
        # E square at the line but falling away from F: an arc of radius 4 about (y -20, z 6) (review
        # pr898e-r1, T1; Onshape's C row rises)
        a = math.pi / 4
        falling = Part.Face(
            Part.Wire(
                [
                    Part.Arc(V(-20, -20, 10), V(-20, -20 - 4 * math.sin(a), 6 + 4 * math.cos(a)), V(-20, -24, 6)).toShape(),
                    *Part.makePolygon([V(-20, -24, 6), V(-20, -24, 16), V(-20, -10, 16), V(-20, -10, 10), V(-20, -20, 10)]).Edges,
                ]
            )
        ).extrude(V(40, 0, 0))
        fallingBase = self.base(falling)
        self.refuses(fallingBase, self.mouth(fallingBase), "E falling away from F")
        short = self.base(self.slab("P", x0=-2.0, x1=2.0))
        self.refuses(short, self.mouth(short), "E's edge shorter than the footprint")


class LipRoundAtItsWallsHeightTest(unittest.TestCase):
    """ops#1215: a round of radius 1 along a slab's lower outline (a line, a corner arc of radius 1,
    the scoop's arc of radius 8, a corner arc of radius 1, a line), the slab as thick as the radius,
    over a pocket whose strip under the slab is 0.98 wide, narrower than the radius. The round takes
    the whole wall: its far side lands on the wall's far edges, over the corner arcs a sphere whose
    centre lies on the arc's axis in the slab's top face, along the scoop a torus.

    Where the slab is thinner than the radius by less than Parasolid's linear resolution (1e-5 mm),
    Onshape is at the limit and builds the same round; the trimmed tools' cuts left a wall of the
    outline in the result, so the construction refused. A last pass redoes such a cut once with a
    fuzzy value of that resolution, every check run again on its result."""

    R = 1.0
    SCOOP = 8.0
    STRIP = 0.98
    C = V(3, 3, 0)

    def turned(self, tool):
        tool.rotate(V(self.C.x, self.C.y, 0), V(0, 0, 1), 225)
        return tool

    def model(self, thick):
        """The block with its scooped corner, the slab thick high; its corner arcs (r 1) are the
        base's. The pocket is about the block's corner, the strip 0.98 wide on the diagonal"""
        R, C = self.R, self.C
        slab = Part.makeBox(30, 30, thick).cut(self.turned(Part.makeCylinder(self.SCOOP, thick, V(C.x, C.y, 0))))
        corners = [
            e
            for e in slab.Edges
            if e.Curve.TypeId == "Part::GeomLine"
            and abs(e.Length - thick) < 1e-9
            and abs(e.Vertexes[0].Point.x - e.Vertexes[1].Point.x) < 1e-9
            and abs(e.Vertexes[0].Point.y - e.Vertexes[1].Point.y) < 1e-9
            and abs(V(e.Vertexes[0].Point.x - C.x, e.Vertexes[0].Point.y - C.y, 0).Length - self.SCOOP) < 1e-6
        ]
        self.assertEqual(len(corners), 2)
        slab = slab.makeFillet(R, corners)
        pocket = Part.makeCylinder(self.SCOOP + self.STRIP + math.hypot(C.x, C.y), 10, V(0, 0, -10))
        pocket.rotate(V(0, 0, 0), V(0, 0, 1), 225)
        base = slab.fuse(Part.makeBox(30, 30, 10, V(0, 0, -10)).cut(pocket)).removeSplitter()
        chain = []
        for e in base.Edges:
            if any(abs(v.Point.z) > 1e-7 for v in e.Vertexes):
                continue
            mid = e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))
            if e.Curve.TypeId == "Part::GeomCircle":
                if abs(e.Curve.Radius - R) < 1e-6 or abs(e.Curve.Radius - self.SCOOP) < 1e-6:
                    chain.append(e)
            elif e.Curve.TypeId == "Part::GeomLine" and e.Length < 2 and (abs(mid.x) < 1e-7 or abs(mid.y) < 1e-7):
                chain.append(e)
        self.assertEqual(len(chain), 5)
        return base, chain

    def walls_left(self, shape, thick):
        """Vertical cylinders of the slab's outline still between z 0 and its top (expected none)"""
        return [
            f
            for f in shape.Faces
            if f.Surface.TypeId == "Part::GeomCylinder"
            and abs(abs(f.Surface.Axis.z) - 1) < 1e-9
            and f.BoundBox.ZMin > -1e-4
            and f.BoundBox.ZMax < thick + 1e-4
        ]

    def round(self, thick):
        base, chain = self.model(thick)
        shape = base.makeFillet(self.R, chain)
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        self.assertEqual(self.walls_left(shape, thick), [])
        kinds = sorted(f.Surface.TypeId for f in shape.Faces if f.Surface.TypeId in ("Part::GeomSphere", "Part::GeomToroid"))
        self.assertEqual(kinds, ["Part::GeomSphere", "Part::GeomSphere", "Part::GeomToroid"])
        return base, shape

    def testAtTheWallsHeight(self):
        base, shape = self.round(self.R)
        self.assertEqual(len(shape.Faces), 14)

    def testThinnerByLessThanTheResolution(self):
        exactBase, exact = self.round(self.R)
        removed = exactBase.Volume - exact.Volume
        # (At 3e-7 the construction refuses by the merged-face check before any contact face is
        # left, at 1e-6 by its walls before any Boolean: not this case, filed under ops#1215)
        for d in (1e-7, 6e-7):
            with self.subTest(d=d):
                base, shape = self.round(self.R - d)
                self.assertEqual(len(shape.Faces), len(exact.Faces))
                # What the round removes moves with the wall's height by about d times the
                # section's width along the chain (about 20 mm): within 1e-4 of the exact
                self.assertAlmostEqual(base.Volume - shape.Volume, removed, delta=1e-4)

    def testThinnerPastTheResolutionIsNotBuilt(self):
        # 2e-5 thinner than the radius, past Parasolid's resolution: no round of radius 1 fits the
        # wall, and nothing is merged to make one
        base, chain = self.model(self.R - 2e-5)
        with self.assertRaises(Part.OCCError):
            base.makeFillet(self.R, chain)


# ---------------------------------------------------------------------------------------------
# ops#1136 change 2: the vertex mitres (notes/ring-fillet-loose-tolerance-gypsum.md 4.6). Designed
# models of RB257-RB262, built by script: each builder returns (base, picked edges) and checks its
# base's volume and face count.


def rm_newell(pts):
    n = V(0, 0, 0)
    for i in range(len(pts)):
        a, b = pts[i], pts[(i + 1) % len(pts)]
        n += V((a.y - b.y) * (a.z + b.z), (a.z - b.z) * (a.x + b.x), (a.x - b.x) * (a.y + b.y))
    return n


def rm_convex_solid(face_pts):
    """A convex polyhedron from lists of face vertices, each face turned away from the centroid"""
    allp = [p for f in face_pts for p in f]
    c = V(0, 0, 0)
    for p in allp:
        c += p
    c = c * (1.0 / len(allp))
    faces = []
    for pts in face_pts:
        fc = V(0, 0, 0)
        for p in pts:
            fc += p
        fc = fc * (1.0 / len(pts))
        if rm_newell(pts).dot(fc - c) < 0:
            pts = pts[::-1]
        faces.append(Part.Face(Part.makePolygon(list(pts) + [pts[0]])))
    s = Part.Solid(Part.Shell(faces))
    if not (s.isValid() and s.Volume > 0):
        sh = Part.Shell(faces)
        sh.sewShape()
        s = Part.Solid(sh)
        if s.Volume < 0:
            s.reverse()
    assert s.isValid() and s.Volume > 0, "bad solid (valid %s, V %g)" % (s.isValid(), s.Volume)
    return s


def rm_ngon(radius, z, n=12, cx=0.0, cy=0.0):
    return [
        V(cx + radius * math.cos(2 * math.pi * k / n), cy + radius * math.sin(2 * math.pi * k / n), z)
        for k in range(n)
    ]


def rm_prism(pts, height):
    return Part.Face(Part.makePolygon(list(pts) + [pts[0]])).extrude(V(0, 0, height))


def rm_check(shape, volume, faces):
    assert shape.isValid(), "invalid base"
    assert len(shape.Solids) == 1, "%d solids" % len(shape.Solids)
    assert abs(shape.Volume - volume) <= 1e-6 * abs(volume), "V %.9f, expected %.9f" % (shape.Volume, volume)
    assert len(shape.Faces) == faces, "F %d, expected %d" % (len(shape.Faces), faces)


def rm_edges_where(shape, pred):
    return [e for e in shape.Edges if pred([v.Point for v in e.Vertexes])]


def rm_ring_picks(shape, cx=0.0, cy=0.0, k=1.0):
    """The peg|slab (peg|roof) edges: both ends within 30 of the peg's axis, z in [0, 39]"""
    return rm_edges_where(
        shape,
        lambda ps: all(
            math.hypot(p.x - cx, p.y - cy) < 30 * k and -1e-6 * k <= p.z < 39 * k for p in ps
        ),
    )


def rm_slab_roof(h, apex_xy=(0.0, 0.0), R=60.0, n=12, zb=-20.0):
    bot, top = rm_ngon(R, zb, n), rm_ngon(R, 0.0, n)
    fs = [bot] + [[bot[k], bot[(k + 1) % n], top[(k + 1) % n], top[k]] for k in range(n)]
    if h == 0:
        fs.append(top)
    else:
        apex = V(apex_xy[0], apex_xy[1], h)
        fs += [[top[k], top[(k + 1) % n], apex] for k in range(n)]
    return rm_convex_solid(fs)


def rm_ring(h, k=1.0):
    """RB257, RB258: h0 (h 0) or h6 (h 6): a 12-gon slab of circumradius 60, z -20..0 (with a
    12-sided pyramid roof to (0, 0, h)), and a 12-gon peg of circumradius 10, z -5..40, united; all
    lengths times k. Picks: the 12 peg|slab edges"""
    slab = rm_slab_roof(h * k, R=60.0 * k, zb=-20.0 * k)
    base = slab.fuse(rm_prism(rm_ngon(10.0 * k, -5.0 * k), 45.0 * k)).removeSplitter()
    rm_check(base, {0: 228000.0, 6: 248000.0}[h] * k**3, {0: 27, 6: 38}[h])
    picks = rm_ring_picks(base, k=k)
    assert len(picks) == 12, "%d picks" % len(picks)
    return base, picks


def rm_ring_h6u():
    """h6 unmirrored: the roof's apex at (8, 5, 6), the peg's outline the slab's scaled by 1/6 about
    (8, 5), so every hip still runs through a peg vertex and the pitches differ (4.6, 7)"""
    c = V(8, 5, 0)
    slab = rm_slab_roof(6.0, apex_xy=(8.0, 5.0))
    peg = [V(c.x + (p.x - c.x) / 6.0, c.y + (p.y - c.y) / 6.0, -5.0) for p in rm_ngon(60.0, 0.0)]
    base = slab.fuse(rm_prism(peg, 45.0)).removeSplitter()
    rm_check(base, 248000.0, 38)
    picks = rm_ring_picks(base, 8.0, 5.0)
    assert len(picks) == 12, "%d picks" % len(picks)
    return base, picks


def rm_ring_h0_lean(lean=10.0):
    """RB263: h0's peg made as the intersection of its 11 other vertical side planes and the plane
    through the base edge of the face between 0 and 30 degrees, leaning lean degrees outward. The
    neighbours' planes meet outward at (10.7735, 2.8868), so the leaning face is a triangle"""
    nrm = [V(math.cos(math.radians(15 + 30 * k)), math.sin(math.radians(15 + 30 * k)), 0) for k in range(12)]
    inr = 10.0 * math.cos(math.pi / 12)
    a, b = nrm[11], nrm[1]
    det = a.x * b.y - a.y * b.x
    apex = V((inr * b.y - inr * a.y) / det, (a.x * inr - b.x * inr) / det, -5.0)
    peg11 = rm_prism([apex] + rm_ngon(10.0, -5.0)[2:], 45.0)
    tilt = math.radians(lean)
    normal = V(
        math.cos(math.radians(15)) * math.cos(tilt), math.sin(math.radians(15)) * math.cos(tilt), -math.sin(tilt)
    )
    half = Part.makeBox(400, 400, 400, V(-200, -200, -400))
    half.Placement = FreeCAD.Placement(V(10.0, 0.0, 0.0), FreeCAD.Rotation(V(0, 0, 1), normal))
    base = rm_slab_roof(0).fuse(peg11.common(half)).removeSplitter()
    rm_check(base, 228143.775388309 if lean == 10.0 else base.Volume, 27)
    picks = rm_edges_where(base, lambda ps: all(math.hypot(q.x, q.y) < 30 and abs(q.z) < 1e-6 for q in ps))
    assert len(picks) == 12, "%d picks" % len(picks)
    return base, picks


def rm_ring_h6x():
    """9.6, 14: h6 with the apex at (8, 0, 6), the peg the slab's outline scaled by 1/6 about (8, 0):
    mirror-symmetric in y = 0, the vertices at 0 and 180 degrees mirrored, the other 10 not"""
    c = V(8, 0, 0)
    slab = rm_slab_roof(6.0, apex_xy=(8.0, 0.0))
    peg = [V(c.x + (p.x - c.x) / 6.0, c.y + (p.y - c.y) / 6.0, -5.0) for p in rm_ngon(60.0, 0.0)]
    base = slab.fuse(rm_prism(peg, 45.0)).removeSplitter()
    rm_check(base, 248000.0, 38)
    picks = rm_ring_picks(base, 8.0, 0.0)
    assert len(picks) == 12, "%d picks" % len(picks)
    return base, picks


RM_H6B_RAISED = (2, 5, 8, 11)
RM_H6B_LOFTS = (1, 2, 4, 5, 7, 8, 10, 11)


def rm_bilinear(p00, p10, p01, p11):
    """The bilinear patch with corners p(u, v): a B-spline surface of degree 1 x 1, 2 x 2 poles"""
    s = Part.BSplineSurface()
    s.buildFromPolesMultsKnots([[p00, p01], [p10, p11]], [2, 2], [2, 2], [0.0, 1.0], [0.0, 1.0], False, False, 1, 1)
    return s


def rm_h6b_points():
    eave = rm_ngon(60.0, 0.0)
    for k in RM_H6B_RAISED:
        eave[k] = V(eave[k].x, eave[k].y, 0.5)
    return eave, rm_ngon(10.0, 5.0)


def rm_ring_h6b():
    """9.6, 15 (RB278): h6 with eave corners 2, 5, 8 and 11 raised to z 0.5, each roof sector next to
    a raised corner the bilinear patch between its ring edge (peg vertices at z 5) and its eave
    edge, as #22's lofts; the hips and peg edges stay straight"""
    eave, ring = rm_h6b_points()
    bot = rm_ngon(60.0, -20.0)
    faces = [Part.Face(Part.makePolygon(bot + [bot[0]])), Part.Face(Part.makePolygon(ring + [ring[0]]))]
    for k in range(12):
        j = (k + 1) % 12
        faces.append(Part.Face(Part.makePolygon([bot[k], bot[j], eave[j], eave[k], bot[k]])))
        if k in RM_H6B_LOFTS:
            faces.append(Part.Face(rm_bilinear(eave[k], eave[j], ring[k], ring[j])))
        else:
            faces.append(Part.Face(Part.makePolygon([eave[k], eave[j], ring[j], ring[k], eave[k]])))
    shell = Part.Shell(faces)
    shell.sewShape()
    slab = Part.Solid(shell)
    if slab.Volume < 0:
        slab.reverse()
    base = slab.fuse(rm_prism(rm_ngon(10.0, -5.0), 45.0)).removeSplitter()
    rm_check(base, 249083.333333333, 38)
    picks = rm_ring_picks(base)
    assert len(picks) == 12, "%d picks" % len(picks)
    return base, picks


# Check 4's bound per mm of radius (FilletFallback.cpp, corner2PartTolerance)
RM_PART_TOLERANCE = 2e-5
# ... and for a ring built in sectors (corner2PartToleranceFloor + corner2PartSectorTolerance x r)
RM_SECTOR_FLOOR = 2e-4
RM_SECTOR_TOLERANCE = 4e-5


def rm_twisted_points(phi, pll=False):
    """The eave and ring corners of rm_ring_twisted()"""
    turn = (lambda k: phi if k % 3 == 2 else 0.0) if pll else (lambda k: phi)
    eave = [
        V(
            40.0 * math.cos(math.radians(30 * k + turn(k))),
            40.0 * math.sin(math.radians(30 * k + turn(k))),
            0.0,
        )
        for k in range(12)
    ]
    return eave, rm_ngon(10.0, 5.0)


def rm_ring_twisted(phi, pll=False):
    """9.28 (ops#1431; fg24's designed model of #22's corner ends): h6's peg, ring vertices at radius
    10 and z 5, the eave a 12-gon of circumradius 40 at z 0 turned phi degrees about z. An eave edge
    is then not parallel to its ring edge, and every roof sector is the bilinear patch between the two:
    a loft that fans out along its ring edge and, extended, lies flat against the peg's wall at a
    station past the edge's end (1.78 r past it at phi 10 and r 4.15 x the edge, 1.12 r at phi 15,
    0.79 r at phi 20). pll: only every third eave corner is turned, so sectors 0, 3, 6 and 9 stay
    planes: plane, loft, loft around the ring, as #22"""
    eave, ring = rm_twisted_points(phi, pll)
    bot = [V(p.x, p.y, -20.0) for p in eave]
    faces = [
        Part.Face(Part.makePolygon(bot + [bot[0]])),
        Part.Face(Part.makePolygon(ring + [ring[0]])),
    ]
    for k in range(12):
        j = (k + 1) % 12
        faces.append(Part.Face(Part.makePolygon([bot[k], bot[j], eave[j], eave[k], bot[k]])))
        if pll and k % 3 == 0:
            faces.append(Part.Face(Part.makePolygon([eave[k], eave[j], ring[j], ring[k], eave[k]])))
        else:
            faces.append(Part.Face(rm_bilinear(eave[k], eave[j], ring[k], ring[j])))
    shell = Part.Shell(faces)
    shell.sewShape()
    slab = Part.Solid(shell)
    if slab.Volume < 0:
        slab.reverse()
    base = slab.fuse(rm_prism(rm_ngon(10.0, -5.0), 45.0)).removeSplitter()
    assert base.isValid() and len(base.Solids) == 1 and len(base.Faces) == 38, "F %d" % len(
        base.Faces
    )
    picks = rm_ring_picks(base)
    assert len(picks) == 12, "%d picks" % len(picks)
    return base, picks


# Test 18's volumes: section 4's construction, which corner2PartRing() leaves these rings to (h6's
# vertices are all Corner2Mitre4's, D's are three-edge); measured on fix/i1136-corner2part, 12-02
# (h6 r 5 is 4.2's closed form 287.554763279 to 4e-10)
NEUTRAL_H6_R5 = 287.55476339758025
NEUTRAL_D_R5 = 321.93259669916006


def rm_notch_D():
    """RB260: a gable slab x, y -50..50, z -20 up to the eaves z 0 at y +-50 and the ridge along x at
    z 2.5; a square peg |x| + |y| <= 10, z -5..40. Picks: the 4 peg|roof edges"""

    def prof(x):
        return [V(x, -50, -20), V(x, 50, -20), V(x, 50, 0), V(x, 0, 2.5), V(x, -50, 0)]

    a, b = prof(-50.0), prof(50.0)
    slab = rm_convex_solid([a, b] + [[a[k], a[(k + 1) % 5], b[(k + 1) % 5], b[k]] for k in range(5)])
    peg = rm_prism([V(10, 0, -5), V(0, 10, -5), V(-10, 0, -5), V(0, -10, -5)], 45.0)
    base = slab.fuse(peg).removeSplitter()
    rm_check(base, 220033.333333333, 12)
    picks = rm_edges_where(base, lambda ps: all(abs(p.x) + abs(p.y) <= 10 + 1e-6 and -1e-6 <= p.z < 39 for p in ps))
    assert len(picks) == 4
    return base, picks


def rm_L6(hr=20.0, er=25.0):
    """RB259 L6: a box 100 x 60, z 0..30, under an unequal-pitch hip roof (ridge along x at y 30,
    z 30 + hr, the ends running er). Picks: the 4 eaves"""
    z, H = 30.0, 30.0 + hr
    b = [V(0, 0, 0), V(100, 0, 0), V(100, 60, 0), V(0, 60, 0)]
    e = [V(0, 0, z), V(100, 0, z), V(100, 60, z), V(0, 60, z)]
    r1, r2 = V(er, 30, H), V(100 - er, 30, H)
    fs = [b] + [[b[k], b[(k + 1) % 4], e[(k + 1) % 4], e[k]] for k in range(4)]
    fs += [[e[0], e[1], r2, r1], [e[1], e[2], r2], [e[2], e[3], r1, r2], [e[3], e[0], r1]]
    base = rm_convex_solid(fs)
    rm_check(base, 180000.0 + hr * 10.0 * (300.0 - 2 * er), 9)
    picks = rm_edges_where(base, lambda ps: all(abs(p.z - z) < 1e-9 for p in ps))
    assert len(picks) == 4
    return base, picks


def rm_prism_pyramid(rim, z, apex):
    n = len(rim)
    b = [V(p.x, p.y, 0) for p in rim]
    e = [V(p.x, p.y, z) for p in rim]
    fs = [b] + [[b[k], b[(k + 1) % n], e[(k + 1) % n], e[k]] for k in range(n)]
    fs += [[e[k], e[(k + 1) % n], apex] for k in range(n)]
    base = rm_convex_solid(fs)
    picks = rm_edges_where(base, lambda ps: all(abs(p.z - z) < 1e-9 for p in ps))
    assert len(picks) == n
    return base, picks


def rm_L7_square():
    """RB259 L7: a prism 60 x 60, z 0..30, its pyramid roof to (45, 40, 50). Picks: the 4 eaves"""
    base, picks = rm_prism_pyramid([V(0, 0, 0), V(60, 0, 0), V(60, 60, 0), V(0, 60, 0)], 30.0, V(45, 40, 50))
    rm_check(base, 132000.0, 9)
    return base, picks


def rm_L7_hexagon():
    """RB259 L7: a hexagonal prism (circumradius 30), z 0..30, its roof to (8, 5, 40). Picks: the 6 eaves"""
    base, picks = rm_prism_pyramid(rm_ngon(30.0, 0.0, 6), 30.0, V(8, 5, 40))
    rm_check(base, 77942.286340599, 13)
    return base, picks


def rm_pocket_A(rise=10.0, run=20.0):
    """RB259 A: a block 100 x 80 x 40, a pocket x 10..90, y 10..70 down to its rim at z 20, its
    floor an inverted hip (the valley along y 40, z 20 - rise, from x 10 + run to 90 - run).
    Picks: the 4 wall-floor edges"""
    zr, zv = 20.0, 20.0 - rise
    rim = [V(10, 10, zr), V(90, 10, zr), V(90, 70, zr), V(10, 70, zr)]
    up = [V(p.x, p.y, 50.0) for p in rim]
    v1, v2 = V(10 + run, 40, zv), V(90 - run, 40, zv)
    fs = [up] + [[rim[k], rim[(k + 1) % 4], up[(k + 1) % 4], up[k]] for k in range(4)]
    if abs(v1.x - v2.x) < 1e-12:
        fs += [[rim[0], rim[1], v1], [rim[1], rim[2], v1], [rim[2], rim[3], v1], [rim[3], rim[0], v1]]
    else:
        fs += [[rim[0], rim[1], v2, v1], [rim[1], rim[2], v2], [rim[2], rim[3], v1, v2], [rim[3], rim[0], v1]]
    base = Part.makeBox(100, 80, 40).cut(rm_convex_solid(fs)).removeSplitter()
    rm_check(base, 224000.0 - rise * 10.0 * (240.0 - 2 * run), 14)
    picks = rm_edges_where(base, lambda ps: all(abs(p.z - zr) < 1e-9 for p in ps))
    assert len(picks) == 4
    return base, picks


def rm_pocket_B(n=5, apex=(15.0, 5.0, -30.0), phase=0.0):
    """RB259 B: a block x, y -60..60, z -40..20, an n-gon pocket (circumradius 30, a vertex at the
    phase in degrees) down to its rim at z 0, its floor a pyramid to the apex. Picks: the n rim
    edges"""
    rim = [
        V(30.0 * math.cos(math.radians(phase) + 2 * math.pi * k / n), 30.0 * math.sin(math.radians(phase) + 2 * math.pi * k / n), 0.0)
        for k in range(n)
    ]
    up = [V(p.x, p.y, 30.0) for p in rim]
    ap = V(*apex)
    fs = [up] + [[rim[k], rim[(k + 1) % n], up[(k + 1) % n], up[k]] for k in range(n)]
    fs += [[rim[k], rim[(k + 1) % n], ap] for k in range(n)]
    base = Part.makeBox(120, 120, 60, V(-60, -60, -40)).cut(rm_convex_solid(fs)).removeSplitter()
    area = 0.5 * n * 900.0 * math.sin(2 * math.pi / n)
    rm_check(base, 864000.0 - area * (20.0 - apex[2] / 3.0), 6 + 2 * n)
    picks = rm_edges_where(base, lambda ps: all(abs(p.z) < 1e-9 for p in ps))
    assert len(picks) == n
    return base, picks


def rm_ring_volume(r, h, chamfer=False, k=1.0, n=12):
    """The mitred ring's dV (4.2): one round (an equal-distance chamfer) per peg edge, each cut by
    the vertical planes through the peg's vertical edges; the section's area times n 2 tan(pi/n)
    times (the peg's inradius + the section centroid's horizontal offset). Lengths times k"""
    inr = 10.0 * k * math.cos(math.pi / n)
    th = math.atan2(h, 60.0 * math.cos(math.pi / n))
    a = math.pi / 2 + th
    r = r * k
    if chamfer:
        A = 0.5 * r * r * math.sin(a)
        off = r * math.cos(th) / 3.0
    else:
        h2, b = a / 2.0, math.pi - a
        Ak = r * r / math.tan(h2)
        ck = (r / math.tan(h2) * math.cos(h2) + r / math.sin(h2)) / 3.0
        As = r * r * b / 2.0
        cs = r / math.sin(h2) - 4.0 * r * math.sin(b / 2.0) / (3.0 * b)
        A = Ak - As
        c = (Ak * ck - As * cs) / A
        bis = (math.cos(th), 1.0 - math.sin(th))
        off = c * bis[0] / math.hypot(*bis)
    return A * n * 2.0 * math.tan(math.pi / n) * (inr + off)


def rm_section_prism(base, edge, r, length=400.0):
    """The round's section at the edge (the region between its two plane faces and the arc of r
    tangent to both: material at a convex edge, air at a concave one), extruded along the edge's
    line, length centred on it. Returns (prism, convex). Part primitives only"""
    p0, p1 = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
    d = (p1 - p0).normalize()
    P = (p0 + p1) * 0.5
    faces = base.ancestorsOfType(edge, Part.Face)
    assert len(faces) == 2
    ns, ts = [], []
    for f in faces:
        u, v = f.Surface.parameter(P)
        n = f.normalAt(u, v)
        t = d.cross(n)
        if (f.CenterOfMass - P).dot(t) < 0:
            t = -t
        # Outward, whatever the face's orientation as returned
        if not base.isInside(P + t * (1e-2 * r) - n * (1e-4 * r), 1e-9, True):
            n = -n
        ns.append(n)
        ts.append(t)
    convex = base.isInside(P + (ts[0] + ts[1]).normalize() * (1e-3 * r), 1e-9, True)
    k = -r if convex else r
    C = P + (ns[0] + ns[1]) * (k / (1 + ns[0].dot(ns[1])))
    T1, T2 = C - ns[0] * k, C - ns[1] * k
    M = C + (P - C).normalize() * r
    s = d * (-length / 2)
    wire = Part.Wire(
        [
            Part.makeLine(P + s, T1 + s),
            Part.Arc(T1 + s, M + s, T2 + s).toShape(),
            Part.makeLine(T2 + s, P + s),
        ]
    )
    return Part.Face(wire).extrude(d * length), convex


def rm_union_expected(base, picks, r):
    """4.2's union for a meeting corner: the base minus the long section prisms (convex), or plus
    them kept within the base's box (concave)"""
    made = [rm_section_prism(base, e, r) for e in picks]
    convex = {c for _, c in made}
    assert len(convex) == 1, "picked edges of both convexities"
    prisms = [p for p, _ in made]
    if convex.pop():
        return base.cut(prisms)
    bb = base.BoundBox
    box = Part.makeBox(bb.XLength, bb.YLength, bb.ZLength, V(bb.XMin, bb.YMin, bb.ZMin))
    # One prism at a time: the fuse of all five at once returns an empty shape on the pentagon
    # with a vertex on +y (OCCT 8.0.1), each in turn builds it
    shape = base
    for prism in prisms:
        shape = shape.fuse(prism.common(box))
    return shape


def rm_line_distance(point, a, d):
    return (point - a).cross(d).Length


class rm_c2p:
    """FREECAD_CH_C2P set to a value (None: unset) inside a with-block, then as it was"""

    def __init__(self, value):
        self.value = value

    def __enter__(self):
        import os

        self.old = os.environ.get("FREECAD_CH_C2P")
        if self.value is None:
            os.environ.pop("FREECAD_CH_C2P", None)
        else:
            os.environ["FREECAD_CH_C2P"] = self.value
        return self

    def __exit__(self, *exc):
        import os

        if self.old is None:
            os.environ.pop("FREECAD_CH_C2P", None)
        else:
            os.environ["FREECAD_CH_C2P"] = self.old
        return False


def rm_tolerances(shape):
    """The tolerances of a shape's vertices and edges, in order"""
    return [v.Tolerance for v in shape.Vertexes] + [e.Tolerance for e in shape.Edges]


def rm_rails_in_pieces(base, result):
    """9.31, 7 and 8: the result's vertices that are not the base's (by position) and have exactly two
    distinct edges, neither degenerate nor a seam, both on the same two distinct faces"""
    corners = [v.Point for v in base.Vertexes]
    count = 0
    for v in result.Vertexes:
        if any((v.Point - p).Length < 1e-7 for p in corners):
            continue
        sides = []
        for e in result.ancestorsOfType(v, Part.Edge):
            if e.Degenerated:
                continue
            faces = []
            for f in result.ancestorsOfType(e, Part.Face):
                if not any(f.isSame(g) for g in faces):
                    faces.append(f)
            if len(faces) == 1:
                continue  # a seam: one face on both sides
            if any(e.isSame(x) for x, _ in sides):
                continue
            sides.append((e, faces))
        if len(sides) != 2 or any(len(faces) != 2 for _, faces in sides):
            continue
        if all(any(f.isSame(g) for g in sides[1][1]) for f in sides[0][1]):
            count += 1
    return count


class RingMitreTest(unittest.TestCase):
    """ops#1136 change 2 (notes/ring-fillet-loose-tolerance-gypsum.md 4.6): at a vertex where two
    picked straight edges of one convexity meet among planes, Onshape builds one round per picked
    edge and no corner face, the two rounds meeting in a crease (RB257-RB262). Designed models;
    volumes by 4.2's closed form or an independent build from Part primitives, Onshape's dV beside
    as the cross-check. Three-edge vertices (h0, its chamfer, D's two, the box corner) are not
    asked: OCCT's result there is already Onshape's, asserted as a control that stays right"""

    @classmethod
    def setUpClass(cls):
        # Corner2Part is on by default (ops#1431, notes 9.30): its construction is asserted here as
        # it ships, FREECAD_CH_C2P unset (on, unbounded: its designed rings take 5 s to minutes).
        # Tests 17c, 17d and 17g set it to assert the bound, off and a typo
        cls.c2p = rm_c2p(None)
        cls.c2p.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.c2p.__exit__(None, None, None)

    def newFaces(self, base, result, scale=1.0):
        """The result's faces that lie in no base face's plane; asserts every base plane kept"""
        planes = [(f.Surface.Axis, f.Surface.Position) for f in base.Faces]
        for f in base.Faces:
            self.assertEqual(f.Surface.TypeId, "Part::GeomPlane")

        def inBase(f):
            if f.Surface.TypeId != "Part::GeomPlane":
                return False
            n = f.Surface.Axis
            return any(
                n.cross(m).Length < 1e-9 and abs(m.dot(f.Surface.Position - p)) < 1e-7 * scale
                for m, p in planes
            )

        kept = [f for f in result.Faces if inBase(f)]
        self.assertEqual(len(kept), len(base.Faces), "a base face lost or split")
        for m, p in planes:
            self.assertTrue(
                any(
                    m.cross(f.Surface.Axis).Length < 1e-9
                    and abs(m.dot(f.Surface.Position - p)) < 1e-7 * scale
                    for f in kept
                )
            )
        return [f for f in result.Faces if not inBase(f)]

    def assertMitred(self, base, result, picks, r, chamfer=False, scale=1.0, touching=None, tolerance=1e-5):
        """4.6's common assertions; returns the new faces and the creases (edges between two).
        The tolerance bound is 1e-5, not 4.6's 1e-6: the Booleans leave 1.3e-6 to 4e-6 on the
        crease edges of correct results (h6 r5 and r20, D r5; mac1136b's diag, 12-02)"""
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertLessEqual(result.getTolerance(1), tolerance)
        self.assertEqual(len(result.Faces), len(base.Faces) + len(picks))
        new = self.newFaces(base, result, scale)
        self.assertEqual(len(new), len(picks))
        unmatched = list(picks)
        for f in new:
            if chamfer:
                self.assertEqual(f.Surface.TypeId, "Part::GeomPlane")
            else:
                self.assertEqual(f.Surface.TypeId, "Part::GeomCylinder")
                self.assertAlmostEqual(f.Surface.Radius, r, delta=1e-7 * max(1.0, r))
            # The nearest picked edge it runs along (opposite ring edges are parallel too)
            match, best = None, None
            for e in unmatched:
                p0, p1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
                d = (p1 - p0).normalize()
                if chamfer:
                    n = f.Surface.Axis
                    ok = abs(n.dot(d)) < 1e-9
                    off = abs(n.dot((p0 + p1) * 0.5 - f.Surface.Position))
                    near = r
                else:
                    ok = abs(abs(f.Surface.Axis.dot(d)) - 1) < 1e-9
                    off = rm_line_distance(f.Surface.Center, p0, d)
                    near = 3 * r
                if ok and off < near and (best is None or off < best):
                    match, best = e, off
            self.assertIsNotNone(match, "a new face along no picked edge")
            unmatched.remove(match)
        isNew = lambda g: any(g.isSame(f) for f in new)
        creases = [
            e for e in result.Edges if sum(1 for g in result.ancestorsOfType(e, Part.Face) if isNew(g)) == 2
        ]
        if touching is not None:
            for f in new:
                around = []
                for e in f.Edges:
                    for g in result.ancestorsOfType(e, Part.Face):
                        if not isNew(g) and not any(g.isSame(h) for h in around):
                            around.append(g)
                self.assertEqual(len(around), touching)
        return new, creases

    def assertVolume(self, dv, closed, onshape=None):
        self.assertLessEqual(abs(dv - closed), max(1e-6 * abs(closed), 1e-7), (dv, closed))
        if onshape is not None:
            self.assertLessEqual(abs(dv - onshape), 2e-5 * abs(onshape), (dv, onshape))

    def assertRadialCreases(self, creases, ellipse):
        """Each crease in the vertical plane through the peg's vertical edge (at 30 k degrees)"""
        self.assertEqual(len(creases), 12)
        for e in creases:
            if ellipse:
                self.assertEqual(e.Curve.TypeId, "Part::GeomEllipse")
            a, b = e.ParameterRange
            for u in (a, (a + b) / 2, b):
                p = e.valueAt(u)
                m = math.degrees(math.atan2(p.y, p.x)) % 30.0
                self.assertLess(min(m, 30.0 - m), 1e-6, p)

    def testFlatRing(self):
        """1. h0 (three edges at each ring vertex: not asked, OCCT's result already Onshape's):
        27 -> 39 faces, creases plane ellipses in the bisector planes, each round's extent along
        its axis side + 2 r tan 15 deg (RB257)"""
        base, picks = rm_ring(0)
        side = 20.0 * math.sin(math.pi / 12)
        for r, onshape in ((20.0, 7798.214794239), (0.5, 3.371106656)):
            with self.subTest(r=r):
                result = base.makeFillet(r, picks)
                new, creases = self.assertMitred(base, result, picks, r, touching=2)
                self.assertEqual(len(result.Faces), 39)
                for f in new:
                    along = [f.Surface.Axis.dot(v.Point) for v in f.Vertexes]
                    self.assertAlmostEqual(
                        max(along) - min(along), side + 2 * r * math.tan(math.pi / 12), delta=1e-6
                    )
                self.assertRadialCreases(creases, ellipse=True)
                self.assertVolume(result.Volume - base.Volume, rm_ring_volume(r, 0.0), onshape)
        # allowEdgeOverflow off: Part's makeFillet has no such switch (RB257: the same shape)

    def testPyramidRing(self):
        """2. h6 (four edges at each ring vertex, mixed convexity, mirrored): 38 -> 50 faces, each
        crease in the vertical plane through its hip, each round touching only its own peg face and
        roof face (RB258). Today's OCCT result has 12 B-spline corner faces"""
        base, picks = rm_ring(6)
        for r, onshape in ((20.0, 5880.879467426), (5.0, 287.554669474), (0.5, 2.635502129)):
            with self.subTest(r=r):
                result = base.makeFillet(r, picks)
                _, creases = self.assertMitred(base, result, picks, r, touching=2)
                self.assertEqual(len(result.Faces), 50)
                self.assertRadialCreases(creases, ellipse=False)
                self.assertVolume(result.Volume - base.Volume, rm_ring_volume(r, 6.0), onshape)

    def testNotchRing(self):
        """3. D: 12 -> 16 faces, 4 cylinders, 4 creases (RB260; no closed form: Onshape's dV)"""
        base, picks = rm_notch_D()
        for r, onshape in ((5.0, 321.932529581), (1.0, 11.521227228)):
            with self.subTest(r=r):
                result = base.makeFillet(r, picks)
                _, creases = self.assertMitred(base, result, picks, r)
                self.assertEqual(len(result.Faces), 16)
                self.assertEqual(len(creases), 4)
                dv = result.Volume - base.Volume
                self.assertLessEqual(abs(dv - onshape), 2e-5 * onshape, dv)

    def testMeetingCorners(self):
        """4. One convexity at the vertex: the union of the two rounds run on (4.2), against
        Onshape's dV within 1e-5 and against the base cut by (fused with) long section prisms"""
        cases = (
            ("L6 20/25", lambda: rm_L6(20.0, 25.0), 5.0, -313.519876352),
            ("L6 10/40", lambda: rm_L6(10.0, 40.0), 5.0, -818.232830908),
            ("L7 square", rm_L7_square, 5.0, -253.118323968),
            ("L7 hexagon", rm_L7_hexagon, 4.0, -232.211015175),
            ("A 10/20", lambda: rm_pocket_A(10.0, 20.0), 5.0, 568.026267103),
            ("A 4/40", lambda: rm_pocket_A(4.0, 40.0), 5.0, 1102.010365296),
            # RB259's pentagon has a vertex on +y: its dV is the union's there (70.943179) and
            # not with a vertex on +x (70.850501, -1.3e-3); the base's volume does not depend
            # on the phase, so the model's check cannot tell (mac1136b, 12-02)
            ("B pentagon", lambda: rm_pocket_B(5, (15.0, 5.0, -30.0), 90.0), 5.0, 70.943544528),
            ("B 12-gon", lambda: rm_pocket_B(12, (0.0, 0.0, -3.0)), 5.0, 756.001422375),
        )
        for name, build, r, onshape in cases:
            with self.subTest(name):
                base, picks = build()
                result = base.makeFillet(r, picks)
                _, creases = self.assertMitred(base, result, picks, r)
                # A closed n-edge loop: n corners, one crease each
                self.assertEqual(len(creases), len(picks))
                dv = result.Volume - base.Volume
                self.assertLessEqual(abs(dv - onshape), 1e-5 * abs(onshape), dv)
                expected = rm_union_expected(base, picks, r)
                self.assertLess(symmetric_difference(result, expected), 1e-6 * abs(dv))

    def testChamferRing(self):
        """5. Chamfer 5 on h6 (an error today) and h0: 12 planes, 12 straight creases (RB261)"""
        for h, onshape in ((6, 904.883154283), (0, 910.431731523)):
            with self.subTest(h=h):
                closed = rm_ring_volume(5.0, float(h), chamfer=True)
                self.assertLessEqual(abs(closed - onshape), 1e-9 * onshape)
                base, picks = rm_ring(h)
                result = base.makeChamfer(5.0, picks)
                # h0 is not asked: OCCT's chamfer, which is Onshape's layout, at its own tolerance
                # (1e-4 on 2026-12-02's probe)
                _, creases = self.assertMitred(
                    base, result, picks, 5.0, chamfer=True, touching=2, tolerance=1e-5 if h else 1.0001e-4
                )
                self.assertEqual(len(creases), 12)
                for e in creases:
                    self.assertEqual(e.Curve.TypeId, "Part::GeomLine")
                self.assertLessEqual(abs(result.Volume - base.Volume - closed), 1e-9 * closed)

    def testUpToNextThroughRounds(self):
        """6. #24's form: an up-to-next Pocket through test 2's rounds"""
        self.skipTest("deferred to the lane's next step (ops#1136 4.6, 6): needs a sketched Pocket and its quadrature")

    def testApexControl(self):
        """8. The square pyramid's apex, its 4 edges picked: OCCT's 4 cylinders and one blend"""
        b = [V(-25, -25, 0), V(25, -25, 0), V(25, 25, 0), V(-25, 25, 0)]
        base = rm_convex_solid([b] + [[b[k], b[(k + 1) % 4], V(0, 0, 60)] for k in range(4)])
        rm_check(base, 50000.0, 5)
        picks = rm_edges_where(base, lambda ps: any(abs(p.z - 60) < 1e-9 for p in ps))
        self.assertEqual(len(picks), 4)
        result = base.makeFillet(3.0, picks)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertEqual(len(result.Faces), 10)
        new = self.newFaces(base, result)
        cylinders = [f for f in new if f.Surface.TypeId == "Part::GeomCylinder"]
        self.assertEqual(len(cylinders), 4)
        self.assertEqual(len(new), 5)
        # OCCT's result as today (2026-12-02 probe on macOS; Onshape's sphere gives -377.668098).
        # OCCT's vertex blend differs by about 1e-5 relative between platforms (Windows -375.344677)
        self.assertAlmostEqual(result.Volume - base.Volume, -375.348564, delta=1e-2)

    def testBoxCornerControl(self):
        """8. A box corner with two picked edges: two rounds mitred, as today"""
        base = Part.makeBox(40, 30, 20)
        picks = [edge_between(base, (0, 30, 20), (40, 30, 20)), edge_between(base, (40, 0, 20), (40, 30, 20))]
        result = base.makeFillet(2.0, picks)
        self.assertMitred(base, result, picks, 2.0)
        # Each round to the 45 degree mitre plane: A (|L| - c) per edge
        change = -fillet_section(2.0) * (70.0 - 2 * fillet_centroid(2.0))
        self.assertAlmostEqual(result.Volume - base.Volume, change, delta=1e-6)

    def testRingWithAnAllPickedCorner(self):
        """9. h6's ring with the three edges of a slab bottom corner, all picked: a corner of three
        picked edges keeps OCCT's corner, so today's path runs whole (OCCT's corner faces on the
        ring), and the feature warns at the ring's vertices"""
        base, ring = rm_ring(6)
        corner = V(60, 0, -20)
        extra = [e for e in base.Edges if any((v.Point - corner).Length < 1e-7 for v in e.Vertexes)]
        self.assertEqual(len(extra), 3)
        picks = ring + extra
        result = base.makeFillet(5.0, picks)
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertGreater(len(result.Faces), len(base.Faces) + len(picks))
        self.assertGreaterEqual(faceKinds(result).get("BSplineSurface", 0), 12)
        doc = FreeCAD.newDocument("RingMitreWarning")
        try:

            ends = [sorted((tuple(v.Point) for v in p.Vertexes)) for p in picks]

            def select(shape):
                return [
                    e
                    for e in shape.Edges
                    if any(
                        all((V(*a) - V(*b)).Length < 1e-9 for a, b in zip(sorted(tuple(v.Point) for v in e.Vertexes), q))
                        for q in ends
                    )
                ]

            fillet = filleted_in_a_body(doc, base, select, 5.0)
            self.assertTrue(fillet.isValid(), fillet.getStatusString())
            self.assertIn(
                "has OCCT's corner blend; Onshape's rounds meet in a crease there",
                fillet.getStatusString(),
            )
        finally:
            FreeCAD.closeDocument(doc.Name)

    def testNothingThatBuildsTodayFails(self):
        """10. A two-picked four-edge vertex where OCCT fails elsewhere and the wider-scope
        construction builds today"""
        self.skipTest("deferred to the lane's next step (ops#1136 4.6, 10): the model (an eave corner added to a MitreRunOnTest or NotchEndFilletTest model) is not chosen yet")

    def testRingsAt4m(self):
        """11. h6 at 4 m (x 66.7, r too): the tolerance bound and the closed form"""
        k = 66.7
        base, picks = rm_ring(6, k)
        result = base.makeFillet(5.0 * k, picks)
        # (the Booleans' tolerance on the creases scales with the model: 1.7e-4 here)
        self.assertMitred(base, result, picks, 5.0 * k, scale=k, tolerance=1e-5 * k)
        self.assertVolume(result.Volume - base.Volume, rm_ring_volume(5.0, 6.0, k=k))

    def testPartialRing(self):
        """11. Six consecutive ring edges of h6 (five mitres, two free ends at 4-edge vertices)"""
        self.skipTest("today's outcome not measured and no Onshape row (O15): asserted once it is")

    # ---- Corner2Part (ops#1136 section 9, 9.6; continuing 4.6's numbering) ----
    def assertPartRing(self, base, result, picks, r, cylinders, splines, split=False, bound=None):
        """9.6's assertions for a ring with lofts: one solid, valid, tolerance under check 4's bound, one new face
        per picked edge, every base face kept; every crease point on both its faces; returns the new
        faces and the creases"""
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        if bound is None:
            bound = RM_PART_TOLERANCE * max(1.0, r)
        self.assertLessEqual(result.getTolerance(1), bound)
        self.assertEqual(len(result.Faces), len(base.Faces) + len(picks))
        count = lambda shape, kind: sum(1 for f in shape.Faces if f.Surface.TypeId == kind)
        self.assertEqual(count(result, "Part::GeomCylinder"), cylinders)
        self.assertEqual(
            count(result, "Part::GeomBSplineSurface") - count(base, "Part::GeomBSplineSurface"), splines
        )
        self.assertEqual(count(result, "Part::GeomPlane"), count(base, "Part::GeomPlane"))
        baseSplines = [f for f in base.Faces if f.Surface.TypeId == "Part::GeomBSplineSurface"]

        def isBase(f):
            if f.Surface.TypeId == "Part::GeomPlane":
                return True
            if f.Surface.TypeId != "Part::GeomBSplineSurface":
                return False
            u0, u1, v0, v1 = f.ParameterRange
            c = Part.Vertex(f.valueAt((u0 + u1) / 2, (v0 + v1) / 2))
            return any(g.distToShape(c)[0] < 1e-7 for g in baseSplines)

        new = [f for f in result.Faces if not isBase(f)]
        self.assertEqual(len(new), len(picks))
        isNew = lambda g: any(g.isSame(f) for f in new)
        creases = [
            e for e in result.Edges if sum(1 for g in result.ancestorsOfType(e, Part.Face) if isNew(g)) == 2
        ]
        if split:
            # Known debt (ops#1136 gap 3): from r 10 on h6b a crease comes in several edges between the
            # same two rounds (Onshape: one); every piece is still checked on both rounds below
            self.assertGreaterEqual(len(creases), len(picks))
        else:
            self.assertEqual(len(creases), len(picks))
        for e in creases:
            a, b = e.ParameterRange
            for u in (a, (2 * a + b) / 3, (a + 2 * b) / 3, b):
                p = Part.Vertex(e.valueAt(u))
                for g in result.ancestorsOfType(e, Part.Face):
                    self.assertLess(g.distToShape(p)[0], bound)
        return new, creases

    def testLeaningPegFaceRound(self):
        """12. h0 leaning (RB263), r 2 and 5: 12 cylinders, F27 -> F39, no base face lost; the crease
        at (10, 0, 0) in y = r (cot 40 - cot 45) / (2 sin 15), the other its mirror image in the
        vertical plane at 15 degrees; the vertical neighbour's face reaches past the leaning edge
        (r 2: to (10.1985, 0.7409, 2)). Three-edge vertices: OCCT's result, which is the law's
        (mac1136c's probe, 12-02: 2.7e-7 from Onshape, as the prototype's)"""
        base, picks = rm_ring_h0_lean()
        cot = lambda deg: 1.0 / math.tan(math.radians(deg))
        n15 = V(-math.sin(math.radians(15)), math.cos(math.radians(15)), 0)
        for r, onshape, end in ((2.0, 57.756693328, V(10.1985, 0.7409, 2.0)), (5.0, 382.278647667, None)):
            with self.subTest(r=r):
                result = base.makeFillet(r, picks)
                new, creases = self.assertMitred(base, result, picks, r)
                self.assertEqual(len(result.Faces), 39)
                self.assertLessEqual(abs(result.Volume - base.Volume - onshape), 1e-6 * onshape)
                y = r * (cot(40) - cot(45)) / (2 * math.sin(math.radians(15)))
                near = lambda q: min(creases, key=lambda e: min(v.Point.distanceToPoint(q) for v in e.Vertexes))
                c0 = [near(V(10, 0, 0))]
                c1 = [near(V(8.660254037844387, 5, 0))]
                for u in (0.0, 0.5, 1.0):
                    p = c0[0].valueAt(c0[0].FirstParameter + u * (c0[0].LastParameter - c0[0].FirstParameter))
                    self.assertAlmostEqual(p.y, y, delta=1e-6)
                    q = c1[0].valueAt(c1[0].FirstParameter + u * (c1[0].LastParameter - c1[0].FirstParameter))
                    q = q - n15 * (2 * q.dot(n15))
                    self.assertAlmostEqual(q.y, y, delta=1e-6)
                if end is not None:
                    self.assertLess(min(v.Point.distanceToPoint(end) for v in c0[0].Vertexes), 1e-3)

    def testUnmirroredFourEdgeRing(self):
        """13. h6u (RB264), r 2 and 20: 12 cylinders, F38 -> F50, each round touching its own two faces
        and two of its neighbours' (Corner2Part, planes); Onshape's dV. (Onshape's rounds have 6
        edges each; here a crease or a contact line can come in several edges between the same two
        faces: ops#1136 hand-off)"""
        base, picks = rm_ring_h6u()
        for r, onshape in ((2.0, 43.320831183), (20.0, 5864.120327448)):
            with self.subTest(r=r):
                result = base.makeFillet(r, picks)
                new, creases = self.assertMitred(base, result, picks, r, touching=4, tolerance=RM_PART_TOLERANCE * r)
                self.assertEqual(len(result.Faces), 50)
                self.assertLessEqual(abs(result.Volume - base.Volume - onshape), 1e-5 * onshape)

    def testRingWithBothClasses(self):
        """14. h6x, r 5: the vertices at 0 and 180 degrees mirrored, the other 10 not: 12 cylinders,
        F38 -> F50, the two mirrored creases in y = 0, the result mirror-symmetric in y = 0"""
        base, picks = rm_ring_h6x()
        result = base.makeFillet(5.0, picks)
        new, creases = self.assertMitred(base, result, picks, 5.0, tolerance=RM_PART_TOLERANCE * 5.0)
        self.assertEqual(len(result.Faces), 50)
        inPlane = [e for e in creases if all(abs(v.Point.y) < 1e-6 for v in e.Vertexes)]
        self.assertEqual(len(inPlane), 2)
        for e in inPlane:
            self.assertLess(abs(e.valueAt((e.FirstParameter + e.LastParameter) / 2).y), 1e-6)
        upper = result.common(Part.makeBox(200, 100, 100, V(-100, 0, -50))).Volume
        lower = result.common(Part.makeBox(200, 100, 100, V(-100, -100, -50))).Volume
        self.assertLessEqual(abs(upper - lower), 1e-7 * result.Volume)

    def testBilinearLoftRing(self):
        """15. h6b (RB278), #22's kind on designed numbers, r 2, 5 and 10: 4 cylinders and 8 B-spline
        rounds, F38 -> F50; each loft round a rolling ball's surface (its centre r from a plane and
        from the loft's patch extended); every crease on both rounds and in the vertical plane
        through its vertex's hip; Onshape's dV (measured as the added solid's volume: Shape.Volume
        does not integrate the lofts adaptively). r 6, 8, 10 and 20 (3.9 x the edge, #22's ratio)
        build: r 6 with its hip needles swapped onto their planes (notes 9.13-9.16); the band radii
        (r 7 an empty fuse, 9 two solids before the fills' vertex tolerances were lowered) are test 15d"""
        base, picks = rm_ring_h6b()
        eave, ring = rm_h6b_points()
        lofts = []
        for k in RM_H6B_LOFTS:
            j = (k + 1) % 12
            p = lambda u, v: (
                eave[k] * ((1 - u) * (1 - v)) + eave[j] * (u * (1 - v)) + ring[k] * ((1 - u) * v) + ring[j] * (u * v)
            )
            lofts.append(Part.Face(rm_bilinear(p(-2, -2), p(3, -2), p(-2, 3), p(3, 3))))
        planes = [g.Surface for g in base.Faces if g.Surface.TypeId == "Part::GeomPlane"]
        # r 10 (1.9 x the edge) has no Onshape row (O16): its rounds, creases and ball are asserted
        # r 20: check 5 cut the block by all airs in one Boolean, which OCCT returned whole (mac1136e)
        # r 6: RB308 (F50 E124 V76, one solid, like r 5), with the hip needles swapped onto their planes
        for r, onshape in (
            (2.0, 43.817802005),
            (5.0, 290.065512308),
            (6.0, 425.472521660),
            (10.0, None),
            (20.0, 5937.363167762),
        ):
            with self.subTest(r=r):
                result = base.makeFillet(r, picks)
                new, creases = self.assertPartRing(base, result, picks, r, cylinders=4, splines=8, split=r > 5)
                self.assertEqual(len(result.Faces), 50)
                # dV by Shape.Volume (9.30): built in sectors at r 6, result.cut(base) is OCCT's
                # hardest Boolean (the two share almost every face) and comes back wrong (9.30's
                # open item), though the result is valid and later features on it work (17h)
                dv = result.Volume - base.Volume
                if onshape is not None:
                    self.assertLessEqual(abs(dv - onshape), 1e-5 * onshape)
                # The 4 loft|loft creases (mirrored vertices at 60, 150, 240, 330 degrees) in their hip's
                # vertical plane. (RB278 has the 8 plane|loft creases in theirs too, to 1e-4; here they are
                # 1.9e-3 (r 2) and 9.5e-3 (r 5) off: ops#1136 hand-off)
                mirrored = 0
                for e in creases:
                    mid = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
                    angle = math.degrees(math.atan2(mid.y, mid.x)) % 360.0
                    k = round(angle / 30.0) % 12
                    if k not in RM_H6B_RAISED:
                        continue
                    mirrored += 1
                    n = V(-math.sin(math.radians(30 * k)), math.cos(math.radians(30 * k)), 0)
                    for u in (0.0, 0.5, 1.0):
                        q = e.valueAt(e.FirstParameter + u * (e.LastParameter - e.FirstParameter))
                        self.assertLess(abs(q.dot(n)), 1e-4, q)
                if r > 5:
                    self.assertGreaterEqual(mirrored, 4)
                else:
                    self.assertEqual(mirrored, 4)
                for f in new:
                    if f.Surface.TypeId != "Part::GeomBSplineSurface":
                        continue
                    u0, u1, v0, v1 = f.ParameterRange
                    # Face.normalAt already follows the face's orientation: out of the material,
                    # towards the ball's centre in the air
                    ball = lambda a, b: f.valueAt(u0 + a * (u1 - u0), v0 + b * (v1 - v0)) + f.normalAt(
                        u0 + a * (u1 - u0), v0 + b * (v1 - v0)
                    ) * r
                    # Its own loft and plane, chosen once from the middle: the extended patches of
                    # the other lofts pass nearer the centre than r
                    mid = ball(0.5, 0.5)
                    own = min(lofts, key=lambda g: abs(g.distToShape(Part.Vertex(mid))[0] - r))
                    wall_plane = min(planes, key=lambda s: abs(abs(s.Axis.dot(mid - s.Position)) - r))
                    for a, b in ((0.25, 0.25), (0.5, 0.5), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
                        centre = ball(a, b)
                        wall = abs(own.distToShape(Part.Vertex(centre))[0] - r)
                        plane = abs(abs(wall_plane.Axis.dot(centre - wall_plane.Position)) - r)
                        self.assertLess(wall, 1e-7 * max(1.0, r))
                        self.assertLess(plane, 1e-7 * max(1.0, r))

    def testHipNeedleKeepsItsNames(self):
        """15b. h6b at r 6, where a hip needle (a sliver of loft past the plane round's reach) is
        swapped onto its plane (notes 9.14, 6): each loft's name resolves to one face, a B-spline,
        never to the plane face the needle went into; each plane's name to one plane"""
        base, picks = rm_ring_h6b()
        base.Tag = 1  # a tagged shape gets an element map
        result = base.makeFillet(6.0, picks)
        self.assertEqual(len(result.Faces), 50)
        for i, face in enumerate(base.Faces):
            own = "Face%d;" % (i + 1)
            images = {index for name, index in result.ElementMap.items() if name.startswith(own)}
            with self.subTest(face=own):
                self.assertEqual(len(images), 1, images)
                self.assertEqual(result.getElement(images.pop()).Surface.TypeId, face.Surface.TypeId)

    def testBandRadiiBuildWithHonestFillTolerances(self):
        """15d. h6b in the band (notes 9.20-9.22): at r 6.5 the one-shot fuse came back empty and at r 9
        split in 2 solids, because a plane round's fill, cut by a loft round's air, kept a vertex
        tolerance of 2e-5 that reached the base's loft face at the hip. With the fills' vertex
        tolerances lowered to what their edges need, both build Onshape's F50 (RB278, RB308: 50 at
        r 6, 7 and 9). Expected dV: an independent build, the Python copy of the construction on the
        same fills with only that vertex lowered (9.20 M2b). r 8 is a control that built before, its
        dV kept. With the lowering switched to restore (test only, as a failed guard would), r 6.5 is
        refused loudly, as before"""
        import os

        base, picks = rm_ring_h6b()
        base.Tag = 1  # a tagged shape gets an element map
        for r, expected, tolerance in ((6.5, 503.903351, 1e-6), (9.0, 1009.815438, 1e-6), (8.0, 784.051056, 1e-7)):
            with self.subTest(r=r):
                result = base.makeFillet(r, picks)
                self.assertPartRing(base, result, picks, r, cylinders=4, splines=8, split=True)
                self.assertEqual(len(result.Faces), 50)
                dv = result.cut(base).Volume - base.cut(result).Volume
                self.assertLessEqual(abs(dv - expected), tolerance * expected, dv)
                for i, face in enumerate(base.Faces):
                    own = "Face%d;" % (i + 1)
                    images = {index for name, index in result.ElementMap.items() if name.startswith(own)}
                    self.assertEqual(len(images), 1, (own, images))
                    self.assertEqual(result.getElement(images.pop()).Surface.TypeId, face.Surface.TypeId)
        old = os.environ.get("FREECAD_CH_FILL_TOLERANCE")
        os.environ["FREECAD_CH_FILL_TOLERANCE"] = "restore"
        try:
            # Without the lowering 9.4's one-shot fuse at r 6.5 is round-off at a threshold: on macOS
            # it came back empty (9.20); on Windows (c648w, 12-08) it built. Since 9.31 the sectors come
            # first and build r 6.5 on both (PR 727's Mac check, 12-15: built on darwin), so a build is
            # no longer Windows' alone. Either is right, as long as it is the refusal or Onshape's F50
            # with the band's dV, never just "no error"
            try:
                result = base.makeFillet(6.5, picks)
            except Exception as refused:  # pylint: disable=broad-exception-caught
                self.assertIn("Corner2Part: the fuse of the rounds returned no solid", str(refused))
            else:
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                self.assertEqual(len(result.Faces), 50)
                dv = result.cut(base).Volume - base.cut(result).Volume
                self.assertLessEqual(abs(dv - 503.903351), 1e-6 * 503.903351, dv)
        finally:
            if old is None:
                del os.environ["FREECAD_CH_FILL_TOLERANCE"]
            else:
                os.environ["FREECAD_CH_FILL_TOLERANCE"] = old

    def testLoftIslandByAHipIsNeverMadePlane(self):
        """15c. 9.14, 3: h6b with a shallow groove (0.05 deep, 1 wide) in the loft beside the hip at 30
        degrees, 5e-3 from it, from 3 out along the hip (under the round) to past the eave: the strip
        of loft between the hip and the groove lies within 3e-4 of the plane. It stays loft, or
        Corner2Part refuses; it is never swapped onto the plane. (Today r 6 is refused before the
        swap: the round would overflow the strip the groove leaves)"""
        base0, picks0 = rm_ring_h6b()
        a = math.radians(30)
        along, across = V(math.cos(a), math.sin(a), 0), V(-math.sin(a), math.cos(a), 0)
        vertex = V(10 * math.cos(a), 10 * math.sin(a), 0)
        w = 5e-3
        pts = [vertex + along * s + across * t for s, t in ((3, w), (70, w), (70, w + 1), (3, w + 1))]
        pts = [V(p.x, p.y, -50) for p in pts]
        strip = Part.Face(Part.makePolygon(pts + [pts[0]])).extrude(V(0, 0, 100))
        low = base0.copy()
        low.translate(V(0, 0, -0.05))
        base = base0.cut(strip.cut(low)).removeSplitter()
        self.assertTrue(base.isValid())
        picks = [
            e for e in base.Edges
            if any(e.distToShape(p)[0] < 1e-9 and abs(e.Length - p.Length) < 1e-9 for p in picks0)
        ]
        self.assertEqual(len(picks), 12)
        probe = vertex + along * 30 + across * (w / 2)
        line = Part.makeLine(V(probe.x, probe.y, -30), V(probe.x, probe.y, 30))
        for r in (2.0, 6.0):
            with self.subTest(r=r):
                try:
                    result = base.makeFillet(r, picks)
                except Exception:
                    continue
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                top = max(
                    ((max(q[0].z for q in g.distToShape(line)[1]), g) for g in result.Faces
                     if g.distToShape(line)[0] < 1e-9),
                    key=lambda t: t[0],
                )[1]
                self.assertEqual(top.Surface.TypeId, "Part::GeomBSplineSurface")

    def testUpToNextThroughLoftRounds(self):
        """16. Up to next through test 15's rounds (the #24 pattern), expected by RB268's rule"""
        self.skipTest("deferred with test 6 (ops#1136 4.6, 6; 9.6, 16): needs a sketched Pocket and its quadrature")

    def assertFanningRing(self, phi, pll, r, cylinders, splines):
        """A ring of rm_ring_twisted() built in sectors (9.28): assertPartRing's assertions under the
        sectors' bound; every loft's round a rolling ball's surface, its centre r from the peg's wall
        and r from the loft's own patch, extended on the side where it does not fold"""
        base, picks = rm_ring_twisted(phi, pll)
        eave, ring = rm_twisted_points(phi, pll)
        result = base.makeFillet(r, picks)
        self.assertEqual(len(result.Faces), 50)
        new, creases = self.assertPartRing(
            base,
            result,
            picks,
            r,
            cylinders,
            splines,
            bound=RM_SECTOR_FLOOR + RM_SECTOR_TOLERANCE * r,
        )
        lofts = []
        for k in range(12):
            if pll and k % 3 == 0:
                continue
            j = (k + 1) % 12
            p = lambda u, v: (
                eave[k] * ((1 - u) * (1 - v))
                + eave[j] * (u * (1 - v))
                + ring[k] * ((1 - u) * v)
                + ring[j] * (u * v)
            )
            # (along the ring edge 4 edges past each end: short of the stations where the patch lies
            # flat against the wall, 5.7 edges past at phi 15)
            lofts.append(Part.Face(rm_bilinear(p(-4, -1), p(5, -1), p(-4, 1.2), p(5, 1.2))))
        # The peg's walls: the vertical planes near the axis (the eave's walls are 38 from it)
        walls = [
            g.Surface
            for g in base.Faces
            if g.Surface.TypeId == "Part::GeomPlane"
            and abs(g.Surface.Axis.z) < 1e-9
            and abs(g.Surface.Axis.dot(g.Surface.Position)) < 12
        ]
        self.assertEqual(len(walls), 12)
        measured = 0
        for f in new:
            if f.Surface.TypeId != "Part::GeomBSplineSurface":
                continue
            u0, u1, v0, v1 = f.ParameterRange
            ball = (
                lambda a, b: f.valueAt(u0 + a * (u1 - u0), v0 + b * (v1 - v0))
                + f.normalAt(u0 + a * (u1 - u0), v0 + b * (v1 - v0)) * r
            )
            mid = ball(0.5, 0.5)
            own = min(lofts, key=lambda g: abs(g.distToShape(Part.Vertex(mid))[0] - r))
            wall_plane = min(walls, key=lambda s: abs(abs(s.Axis.dot(mid - s.Position)) - r))
            for a, b in ((0.25, 0.25), (0.5, 0.5), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)):
                centre = ball(a, b)
                self.assertLess(
                    abs(own.distToShape(Part.Vertex(centre))[0] - r), 1e-7 * max(1.0, r)
                )
                self.assertLess(
                    abs(abs(wall_plane.Axis.dot(centre - wall_plane.Position)) - r),
                    1e-7 * max(1.0, r),
                )
            measured += 1
        self.assertEqual(measured, splines)
        # The lofts' faces are back on patches of their own size: each on the loft's own map over the
        # rectangle that holds the loft's own, [0, 1] x [0, 1], and the face's (a loft gains a strip
        # past its end), not on the construction's grown patch, which covers the whole ring's box
        bilinear = 0
        for f in result.Faces:
            s = f.Surface
            if s.TypeId != "Part::GeomBSplineSurface" or (s.UDegree, s.VDegree) != (1, 1):
                continue
            bilinear += 1
            u0, u1, v0, v1 = f.ParameterRange
            hull = (min(0.0, u0), max(1.0, u1), min(0.0, v0), max(1.0, v1))
            self.assertLess(
                max(abs(a - b) for a, b in zip(s.bounds(), hull)), 1e-6, f"{s.bounds()} for {hull}"
            )
            self.assertLess(hull[1] - hull[0], 1.5)
            self.assertLess(hull[3] - hull[2], 1.5)
        self.assertEqual(bilinear, 8 if pll else 12)
        # (the rounds' surfaces span their slabs: the result's box by its poles is 1.4 to 1.5 times the
        # base's; with a grown patch left under a face it is several times that)
        self.assertLess(result.BoundBox.DiagonalLength, 2.0 * base.BoundBox.DiagonalLength)
        return base, result, new, creases

    def testFanningLoftRingInSectors(self):
        """18. The twisted ring (9.28, ops#1431) at phi 10 and 15, r 4.15 x the ring edge (#22's ratio):
        every loft fans out, and 9.4's rounds cannot run on 1.7 r past their ends (the wedge folds at
        the flat station). Built in sectors: one valid solid, F38 -> F50, 12 B-spline rounds, each a
        rolling ball's surface, 12 creases each on both of its rounds, every loft one face. The ring
        maps onto itself by a turn of 30 degrees, so the 12 rounds have one area and the 12 creases
        one length. dV is this construction's own (no Onshape row); a build of the same sectors from
        Part's Booleans on OCCT's uncorrected blends gave 5805.588 and 5914.563, off by those blends'
        distance from a rolling ball"""
        r = 4.15 * 2 * 10.0 * math.sin(math.pi / 12)
        for phi, volume in ((10.0, 5808.369743), (15.0, 5920.572132)):
            with self.subTest(phi=phi):
                base, result, new, creases = self.assertFanningRing(
                    phi, False, r, cylinders=0, splines=12
                )
                areas = [f.Area for f in new]
                self.assertLess(max(areas) - min(areas), 1e-4 * max(areas))
                lengths = [e.Length for e in creases]
                self.assertEqual(len(lengths), 12)
                self.assertLess(max(lengths) - min(lengths), 1e-3 * max(lengths))
                dv = result.cut(base).Volume - base.cut(result).Volume
                self.assertLessEqual(abs(dv - volume), 1e-5 * volume)

    def testFanningPlaneLoftLoftRing(self):
        """18a. #22's kind on designed numbers: plane, loft, loft around the ring (every third eave
        corner turned 15 degrees), so that a plane's round (a cylinder) meets a fanning loft's round at
        a plane|loft hip. Built in sectors: F38 -> F50, 4 cylinders and 8 rolling-ball rounds. The
        ring maps onto itself by a turn of 90 degrees: the 4 cylinders have one area. dV is this
        construction's own (no Onshape row)"""
        r = 4.15 * 2 * 10.0 * math.sin(math.pi / 12)
        base, result, new, creases = self.assertFanningRing(15.0, True, r, cylinders=4, splines=8)
        areas = [f.Area for f in new if f.Surface.TypeId == "Part::GeomCylinder"]
        self.assertEqual(len(areas), 4)
        self.assertLess(max(areas) - min(areas), 1e-4 * max(areas))
        dv = result.cut(base).Volume - base.cut(result).Volume
        self.assertLessEqual(abs(dv - 5731.229027), 1e-5 * 5731.229027)

    def testFanningLoftRingPastItsFlatStation(self):
        """18b. The twisted ring at phi 20: a round's own sector reaches the station where its loft lies
        flat against the wall (0.79 r past the edge's end; the sector needs 0.78 r and a guard). No
        wedge exists there for OCCT's fillet to round, so Corner2Part refuses and today's outcome
        stands: never the sectors' 50 faces"""
        r = 4.15 * 2 * 10.0 * math.sin(math.pi / 12)
        base, picks = rm_ring_twisted(20.0)
        try:
            result = base.makeFillet(r, picks)
        except Exception:  # pylint: disable=broad-exception-caught
            return
        self.assertNotEqual(len(result.Faces), 50)

    def testCorner2PartRefusalsKeepTodaysResult(self):
        """17. What 9.5 refuses keeps today's result: h0 leaning at r 20 (the leaning round's face is
        swallowed; Onshape drops that round) stays today's error; its chamfer stays today's result,
        whichever it is (no Onshape row). RB265's cone ring is not modelled here"""
        base, picks = rm_ring_h0_lean()
        with self.assertRaises(Exception):
            base.makeFillet(20.0, picks)
        try:
            result = base.makeChamfer(2.0, picks)
        except Exception:
            return
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.newFaces(base, result)

    def testCorner2PartUnmeasuredLoftRoundRefused(self):
        """17b. A loft's round the rolling ball's correction does not measure (here switched off) is
        refused, not built as if exact: h6b at r 2 does not give Corner2Part's 50 faces (review
        mac1136d, 1: OCCT's round is 6.7e-6 off a ball, over the 2e-6 bound). Both constructions refuse
        it (9.30, 3), and the base's vertex and edge tolerances are as before (9.31, 2)"""
        import os

        base, picks = rm_ring_h6b()
        before = rm_tolerances(base)
        old = os.environ.get("FREECAD_CH_ROLLINGBALL")
        os.environ["FREECAD_CH_ROLLINGBALL"] = "off"
        try:
            try:
                result = base.makeFillet(2.0, picks)
            except Exception:
                self.assertEqual(rm_tolerances(base), before)
                return
            self.assertNotEqual(len(result.Faces), 50)
            self.assertEqual(rm_tolerances(base), before)
        finally:
            if old is None:
                del os.environ["FREECAD_CH_ROLLINGBALL"]
            else:
                os.environ["FREECAD_CH_ROLLINGBALL"] = old

    def testCorner2PartCostBound(self):
        """17c. Corner2Part's cost bound (ops#1370): h6b at r 2 costs its construction about 30 s of
        computing time in sectors before they refuse, and 9.4's construction about 110 s more (9.30,
        3), many times the bound of 5 s (the test hook FREECAD_CH_C2P=5). The bound's refusal is final
        (9.31, 3): Corner2Part refuses within it and today's outcome stands, the same as where it
        refuses for another reason (test 17b's unmeasured round), never its 50 faces, and well inside
        the time the construction takes"""
        import os
        import time

        base, picks = rm_ring_h6b()

        def outcome():
            try:
                result = base.makeFillet(2.0, picks)
            except Exception as refused:  # pylint: disable=broad-exception-caught
                return ("error", str(refused))
            return ("built", len(result.Faces), round(result.Volume, 6), result.isValid())

        with rm_c2p("5"):
            start = time.process_time()
            bounded = outcome()
            spent = time.process_time() - start
        old = os.environ.get("FREECAD_CH_ROLLINGBALL")
        os.environ["FREECAD_CH_ROLLINGBALL"] = "off"
        try:
            refused = outcome()
        finally:
            if old is None:
                del os.environ["FREECAD_CH_ROLLINGBALL"]
            else:
                os.environ["FREECAD_CH_ROLLINGBALL"] = old
        if bounded[0] == "built":
            self.assertNotEqual(bounded[1], 50)
            self.assertEqual(bounded, refused)
        else:
            # Today's error, which names the refusal: the bound's here, 17b's there
            mitres = "the vertex mitres refused: "
            self.assertEqual(refused[0], "error")
            self.assertIn(mitres + "Corner2Part: past its cost bound of 5 s", bounded[1])
            # (final: no second attempt, so no second reason)
            self.assertNotIn("the sectors refused before", bounded[1])
            self.assertEqual(bounded[1].split(mitres)[0], refused[1].split(mitres)[0])
        self.assertLess(spent, 25.0)

    def testCorner2PartOnByDefault(self):
        """17d. Corner2Part is on by default (ops#1431; 9.30, 1): with FREECAD_CH_C2P unset, h6b at r 5
        builds as with "on": F38 -> F50, and the same edges, vertices and volume. With "off" it refuses
        at its entry before any Boolean, and today's outcome stands (h6b at r 2: OCCT's corner blend, or
        the error that names the refusal), never Corner2Part's 50 faces, far below its cost"""
        import time

        base, picks = rm_ring_h6b()

        def outcome(r):
            try:
                result = base.makeFillet(r, picks)
            except Exception as refused:  # pylint: disable=broad-exception-caught
                return ("error", str(refused))
            return (
                "built",
                len(result.Faces),
                len(result.Edges),
                len(result.Vertexes),
                round(result.Volume, 6),
                result.isValid(),
            )

        with rm_c2p(None):
            unset = outcome(5.0)
        with rm_c2p("on"):
            on = outcome(5.0)
        self.assertEqual(unset[:2], ("built", 50))
        self.assertEqual(unset, on)
        with rm_c2p("off"):
            start = time.process_time()
            off = outcome(2.0)
            spent = time.process_time() - start
        # OCCT's corner blend on this ring moves with round-off (PLATFORM_LOCAL): it may build on
        # another platform; an error names the refusal
        if off[0] == "error":
            self.assertIn("the vertex mitres refused: Corner2Part: off (FREECAD_CH_C2P=off)", off[1])
        else:
            self.assertNotEqual(off[1], 50)
        self.assertLess(spent, 5.0)

    def testCorner2PartNineFourAfterTheSectors(self):
        """17e. 9.30, 3: h6b at r 2, where the sectors refuse (the fuse adds 43.8 for the fills' 11.05),
        is built by 9.4's construction on the untouched base: one valid solid, F38 -> F50 with 4
        cylinders and 8 rolling-ball rounds, the faces, edges and volume (by Shape.Volume) of 9.4's
        build before the change (FREECAD_CH_C2P=on at 7845ff94d6, which built h6b by 9.4 alone: F50,
        E124 V76: no rail in pieces at r 2), every base face's name
        resolving to one face of its kind (as 15b). No switch builds by 9.4 alone now, so the names
        are not compared with such a build here"""
        base, picks = rm_ring_h6b()
        base.Tag = 1  # a tagged shape gets an element map
        result = base.makeFillet(2.0, picks)
        self.assertPartRing(base, result, picks, 2.0, cylinders=4, splines=8)
        self.assertEqual(len(result.Faces), 50)
        self.assertEqual(len(result.Edges), 124)
        self.assertEqual(len(result.Vertexes), 76)
        self.assertEqual(rm_rails_in_pieces(base, result), 0)
        # 9.4's dV as Windows built it; macOS gives 43.8178467 (6.8e-9 relative, PR 727's Mac check):
        # round-off between the platforms' builds, so 1e-7 as for the band's dV (15d)
        dv = result.Volume - base.Volume
        self.assertLessEqual(abs(dv - 43.817846434), 1e-7 * 43.817846434, dv)
        for i, face in enumerate(base.Faces):
            own = "Face%d;" % (i + 1)
            images = {index for name, index in result.ElementMap.items() if name.startswith(own)}
            with self.subTest(face=own):
                self.assertEqual(len(images), 1, images)
                self.assertEqual(result.getElement(images.pop()).Surface.TypeId, face.Surface.TypeId)

    def testFanningRingRefusalIsFinal(self):
        """17f. 9.31, 3: a ring that fans never goes to 9.4's construction (its ruled solids fold
        there, 9.26). The twisted ring at phi 20, where the sectors refuse (test 18b), keeps today's
        outcome in the time of the sectors' refusal alone (today 0.9 s on Windows, where it gets OCCT's corner blend; 9.4 would take
        minutes), and the base's vertex and edge tolerances are as before the refused attempt (9.31, 2)"""
        import time

        r = 4.15 * 2 * 10.0 * math.sin(math.pi / 12)
        base, picks = rm_ring_twisted(20.0)
        before = rm_tolerances(base)
        start = time.process_time()
        try:
            result = base.makeFillet(r, picks)
        except Exception as refused:  # pylint: disable=broad-exception-caught
            self.assertNotIn("the sectors refused before", str(refused))
        else:
            self.assertNotEqual(len(result.Faces), 50)
        spent = time.process_time() - start
        self.assertEqual(rm_tolerances(base), before)
        self.assertLess(spent, 5.0)

    def testCorner2PartRailsWhole(self):
        """17g. 9.30, 6; 9.31, 7 to 9: the second unify, edges only at 1e-6, every base vertex kept. h6b
        at r 5 and 6 (in sectors): F50 E124 V76 (RB308's count), no vertex of the result outside the
        base's with exactly two edges on the same two faces (a plane round's rail in two pieces: 8
        before the unify, one piece 1.7e-5 long at r 6, inside its vertex's tolerance of 3.5e-5), and
        OCCT's self check passes (at r 6 it failed before); dV (by Shape.Volume) Onshape's to 1e-5. r 6
        under a typo of the switch ("yes"), which builds as unset, with a warning. The two
        constructions' agreement (9.31, 1) needs 9.4 alone, which no switch gives: not asserted here"""
        base, picks = rm_ring_h6b()
        for r, value, onshape in ((5.0, None, 290.065512308), (6.0, "yes", 425.472521660)):
            with self.subTest(r=r), rm_c2p(value):
                result = base.makeFillet(r, picks)
                self.assertPartRing(base, result, picks, r, cylinders=4, splines=8, split=r > 5)
                self.assertEqual(len(result.Faces), 50)
                self.assertEqual(len(result.Edges), 124)
                self.assertEqual(len(result.Vertexes), 76)
                self.assertEqual(rm_rails_in_pieces(base, result), 0)
                result.check(True)
                dv = result.Volume - base.Volume
                self.assertLessEqual(abs(dv - onshape), 1e-5 * onshape, dv)

    def testLaterFeaturesOnASectorRing(self):
        """17h. Ordinary later features on a ring built in sectors (9.30): h6b at r 6 with the
        default. (a) A pocket through the plane roof face of sector 0, well away from the rounds: a
        vertical cylinder of radius 3 at plan radius 40 on the sector's bisector, from z -10 up
        through the roof; it removes pi 3^2 (z_roof(c) + 10), the roof a plane (its mean height over
        the disc is its height at the centre). (b) A pocket that crosses the loft roof face of sector 1
        and its round (radius 3 at plan radius 15 on the bisector at 45 degrees): the Boolean meets a
        loft, its round and the rail; no closed form, so one valid solid, check(True) and a volume
        strictly smaller. (c) A further fillet of radius 1 on a bottom outer edge (z -20, between the
        slab's corners 0 and 1), which the rounds do not touch: it removes what the same fillet
        removes from the base (6.8314: 1.8e-4 more than the prism to its end walls, A L + 2 cot 30 M,
        by OCCT's ends), to 1e-5 (Shape.Volume's own error on the lofts: the dV on 9.4's and on the
        sectors' ring differ from the base's by 1.4e-6). dV by Shape.Volume throughout"""
        base, picks = rm_ring_h6b()
        ring = base.makeFillet(6.0, picks)
        self.assertEqual(len(ring.Faces), 50)
        eave, top = rm_h6b_points()

        def disc(radius, angle):
            a = math.radians(angle)
            return V(radius * math.cos(a), radius * math.sin(a), 0.0)

        def pocket(centre):
            tool = Part.makeCylinder(3.0, 40.0, V(centre.x, centre.y, -10.0), V(0, 0, 1))
            return ring.cut(tool)

        def sound(result):
            self.assertTrue(result.isValid())
            self.assertEqual(len(result.Solids), 1)
            result.check(True)

        with self.subTest("plane roof"):
            c = disc(40.0, 15.0)
            n = (top[1] - top[0]).cross(eave[0] - top[0])
            z = top[0].z - (n.x * (c.x - top[0].x) + n.y * (c.y - top[0].y)) / n.z
            result = pocket(c)
            sound(result)
            expected = -math.pi * 9.0 * (z + 10.0)
            self.assertLessEqual(abs(result.Volume - ring.Volume - expected), 1e-6 * abs(expected))
        with self.subTest("loft and round"):
            result = pocket(disc(15.0, 45.0))
            sound(result)
            self.assertLess(result.Volume, ring.Volume - 1.0)
        with self.subTest("bottom edge"):
            bot = rm_ngon(60.0, -20.0)
            edge = edge_between(ring, tuple(bot[0]), tuple(bot[1]))
            result = ring.makeFillet(1.0, [edge])
            sound(result)
            alone = base.makeFillet(1.0, [edge_between(base, tuple(bot[0]), tuple(bot[1]))])
            expected = alone.Volume - base.Volume
            prism = -(fillet_section(1.0) * (bot[1] - bot[0]).Length + 2.0 * math.sqrt(3.0) * (5.0 / 6.0 - math.pi / 4.0))
            self.assertLess(abs(expected - prism), 1e-4 * abs(prism))
            self.assertLessEqual(abs(result.Volume - ring.Volume - expected), 1e-5 * abs(expected))

    def testCorner2PartNeutral(self):
        """18. Rings Corner2Part does not take keep section 4's construction: h6 at r 5 and notch D
        give its volumes to 1e-12 relative"""
        for build, dv in ((lambda: rm_ring(6), NEUTRAL_H6_R5), (rm_notch_D, NEUTRAL_D_R5)):
            with self.subTest(dv=dv):
                base, picks = build()
                result = base.makeFillet(5.0, picks)
                self.assertLessEqual(abs(result.Volume - base.Volume - dv), 1e-12 * base.Volume)


class LipRoundPastALedgeSeamTest(unittest.TestCase):
    """ops#1471 (F047): a round r 1 on a lip a little lower than its radius (h), round a corner of
    radius R, over a ledge falling outward by 3 degrees. The ledge's straight faces run on under the
    corner by 0.0015, so what the corner's ledge face cuts off the round touches each neighbour's
    foot over that length only. It was refused ("in front of another wall").

    Expected, by the round's section over the ledge's foot, w(u) = 1 - sqrt(1 - u^2) wide at the
    height u above the arc's centre, u from 1 - h to 1: with A its area and M its moment about the
    lip's wall, the two straight sides L - R long lose A each unit and the corner pi/2 (R A - M)"""

    side, drop = 24.0, 4.0

    def outline(self, side, radius, z, seam=0.0):
        a, c = seam / radius, side - radius

        def on(t):
            return V(c + radius * math.cos(t), c + radius * math.sin(t), z)

        first, middle, last = on(a), on(math.pi / 4), on(math.pi / 2 - a)
        corners = [last, V(0, side, z), V(0, 0, z), V(side, 0, z), first]
        lines = [Part.makeLine(p, q) for p, q in zip(corners, corners[1:])]
        return Part.Wire([Part.Arc(first, middle, last).toShape()] + lines)

    def lip(self, h, radius, under=0.0015):
        side, drop = self.side, self.drop
        low = -h - drop * math.tan(math.radians(3))
        wide = side + drop, radius + drop
        seam = under * wide[1] / radius
        lip = Part.Face(self.outline(side, radius, -h)).extrude(V(0, 0, h))
        ledge = Part.makeLoft(
            [self.outline(*wide, low, seam), self.outline(side, radius, -h, under)], True, True
        )
        foot = Part.Face(self.outline(*wide, low - 3, seam)).extrude(V(0, 0, 3))
        body = lip.fuse([ledge, foot]).removeSplitter().Solids[0]
        self.assertTrue(body.isValid())
        return body, self.rimOf(body)

    def rimOf(self, body):
        rim = [
            e
            for e in body.Edges
            if all(abs(v.Point.z) < 1e-7 for v in e.Vertexes)
            and any(min(v.Point.x, v.Point.y) > 1e-3 for v in e.Vertexes)
        ]
        self.assertEqual(len(rim), 3)
        return rim

    def removed(self, h, radius):
        def root(u):  # the integral of sqrt(1 - u^2)
            return (u * math.sqrt(1 - u * u) + math.asin(u)) / 2

        low = 1 - h
        area = h - (root(1) - root(low))
        # M = 1/2 int w^2 = 1/2 int (2 - u^2 - 2 sqrt(1 - u^2))
        moment = (2 * h - (1 - low**3) / 3 - 2 * (root(1) - root(low))) / 2
        return 2 * (self.side - radius) * area + math.pi / 2 * (radius * area - moment)

    def testBuildsPastTheSeam(self):
        for h, radius in ((0.978, 11.88), (0.978, 6.0), (0.99, 11.88), (0.99, 6.0)):
            with self.subTest(h=h, radius=radius):
                body, rim = self.lip(h, radius)
                result = body.makeFillet(1.0, rim)
                self.assertTrue(result.isValid())
                self.assertEqual(len(result.Solids), 1)
                self.assertEqual(len(result.Faces), 13)
                # What the ledge's faces cut off is 7e-6 at h 0.99 and 8e-5 at 0.978
                self.assertAlmostEqual(
                    body.Volume - result.Volume,
                    self.removed(h, radius),
                    delta=2e-6 if h == 0.99 else 2e-5,
                )

    def testAStretchOfTheNeighboursFootStillRefuses(self):
        """The straight faces run on under the corner by 0.0105: over a hundredth of the radius it
        is no touch at a corner, though it is under a thousandth of the piece's own run"""
        body, rim = self.lip(0.978, 11.88, 0.0105)
        with self.assertRaisesRegex(Exception, "in front of another wall"):
            body.makeFillet(1.0, rim)

    def testASmallWallOfItsOwnStillRefuses(self):
        """Beside the straight sides the ledge goes down by a step, up to the tangent points. What
        is left of its straight faces is a wall 0.0015 long at the lip: the piece touches all of its
        foot, so that wall decides there, and it counts as no touch at a corner"""
        h, radius, side = 0.978, 11.88, self.side
        body, _ = self.lip(h, radius)
        straight = side - radius
        step = [
            Part.makeBox(10, straight + 10, 5, V(side, -10, -h - 0.5)),
            Part.makeBox(straight + 10, 10, 5, V(-10, side, -h - 0.5)),
        ]
        body = body.cut(step).removeSplitter().Solids[0]
        self.assertTrue(body.isValid())
        short = [e for e in body.Edges if all(abs(v.Point.z + h) < 1e-6 for v in e.Vertexes)]
        self.assertEqual(sum(e.Length < 0.002 for e in short), 2)
        # Without the note of a touch at a corner
        with self.assertRaisesRegex(Exception, r"in front of another wall\)"):
            body.makeFillet(1.0, self.rimOf(body))
