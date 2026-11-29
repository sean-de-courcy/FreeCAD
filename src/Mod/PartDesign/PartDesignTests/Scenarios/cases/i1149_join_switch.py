# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review cases for ops#1149 (profile edges on one curve joined before the prism), pr1149-r1.

A plate 20 x 10 x 5 (at scale 1) whose front side (y = 0) is drawn as two lines, (0,0)-(10,0) and
(10,0)-(20,0); the joint is the point J = (10, jy). jy = 0: the two lines are one line (the join's
case); jy = -3: a corner. A Fillet (radius 1) on the front side's top rim. The switch points:
straight -> corner, corner -> straight, and a piece deleted and drawn again in place."""

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    BROKEN,
    Attached,
    Chamfered,
    Filleted,
    ReachesFace,
    Scenario,
    edge,
    face,
    pieces,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


class _FrontRim(Scenario):
    abstract = True
    area = "profile-join"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M1", "E3", "X4:600")
    ISSUE = "ops#1149"
    FOUND_BY = "review pr1149-r1"
    TIER = "F"
    SIZE = 20
    SCALE = 30
    REFS = ("fillet_rim",)
    refine = False
    jy = 0.0          # the joint's y, at scale 1
    older = "left"    # which piece is drawn first (the lower geometry id)
    pick = "all"      # "all": every rim edge the front side has; "left" / "right": that piece's

    def points(self):
        return [self.s(*p) for p in ((0, 0), (10, self.jy), (20, 0), (20, 10), (0, 10))]

    def lines(self):
        p = self.points()
        front = [(p[0], p[1]), (p[1], p[2])]
        if self.older == "right":
            front.reverse()
        return front + [(p[2], p[3]), (p[3], p[4]), (p[4], p[0])]

    def frontIndex(self, side):
        return {"left": 0, "right": 1}[side] if self.older == "left" else {"left": 1, "right": 0}[side]

    def rimTest(self, side="all"):
        h, depth, mid = self.s(5), self.s(10), self.s(10)

        def test(e):
            c = e.CenterOfMass
            if abs(e.BoundBox.ZMin - h) > 1e-6 or abs(e.BoundBox.ZMax - h) > 1e-6:
                return False
            if e.BoundBox.YMax > 0.25 * depth:
                return False
            if side == "left":
                return e.BoundBox.XMax < mid + 1e-6
            if side == "right":
                return e.BoundBox.XMin > mid - 1e-6
            return True

        return test

    def rim(self):
        """The whole front top rim: one edge, or its pieces."""
        return pieces(edge("line", where=self.rimTest()))

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        profile = m.sketch(doc, "Profile", geometry, body)
        pad = m.pad(body, profile, self.s(5))
        pad.Refine = self.refine
        doc.recompute()
        picked = pieces(edge("line", where=self.rimTest(self.pick)))
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, picked.select(pad.Shape))
        fillet.Radius = self.s(1)
        self.ref("fillet_rim", fillet, "Base", self.rim, Filleted(self.s(1)))

    def moveJoint(self, doc, jy):
        self.jy = jy
        lines = self.lines()
        m.setLines(doc.Profile, {0: lines[0], 1: lines[1]})


class JoinedRimBent(_FrontRim):
    """Straight, then the joint is dragged to (10, -3): the one wall becomes two. The round was
    picked on the whole front rim, so it belongs on both pieces (Onshape keeps both: its edge
    comes from both sketch lines)."""

    def edit(self, doc):
        self.moveJoint(doc, -3.0)


class JoinedRimBentYoungerLeft(JoinedRimBent):
    """The same with the right piece drawn first."""

    older = "right"


class JoinedRimBentRefined(JoinedRimBent):
    refine = True


class JoinedRimBentAndBack(_FrontRim):
    """Straight, bent, straight again: the round is on the whole rim after each step."""

    steps = ("bend", "straighten")

    def bend(self, doc):
        self.moveJoint(doc, -3.0)

    def straighten(self, doc):
        self.moveJoint(doc, 0.0)


class BentRimStraightenedYounger(_FrontRim):
    """A corner at (10, -3); the round is on the younger (right) piece's rim only; the joint is
    dragged onto the line. The rim is one edge now: the round runs along it (Onshape: there is
    only that one edge), or the reference breaks loudly."""

    jy = -3.0
    pick = "right"

    def rim(self):
        if self.jy == 0.0:
            return pieces(edge("line", where=self.rimTest()))
        return pieces(edge("line", where=self.rimTest(self.pick)))

    def edit(self, doc):
        self.moveJoint(doc, 0.0)


class BentRimStraightenedOlder(BentRimStraightenedYounger):
    pick = "left"


class BentRimStraightenedAndBackYounger(BentRimStraightenedYounger):
    """Corner, straight, corner again: the round is back on the right piece's rim only."""

    steps = ("straighten", "bend")

    def straighten(self, doc):
        self.moveJoint(doc, 0.0)

    def bend(self, doc):
        self.moveJoint(doc, -3.0)


class RimLineSplitInSketch(_FrontRim):
    """The front side one line; the round on its rim; Sketcher's split tool cuts the line at
    x = 7 (the first part keeps its id). The two parts are on one line, so the pad's rim is the
    same edge: the round stays on all of it (Onshape: nothing changed), or breaks (ops#1165)."""

    ISSUE = "ops#1165"
    FOUND_BY = "fx1122 4 (TestDraftSplitNaming)"

    def lines(self):
        p = [self.s(*q) for q in ((0, 0), (20, 0), (20, 10), (0, 10))]
        return [(p[0], p[1]), (p[1], p[2]), (p[2], p[3]), (p[3], p[0])]

    def edit(self, doc):
        doc.Profile.split(0, V(*self.s(7, 0), 0))


class JoinedRimOlderRedrawn(_FrontRim):
    """Straight; the older piece is deleted and drawn again in place (a new geometry id). The rim
    is the same edge: the round stays on it (a warned guess passes), or breaks loudly."""

    def edit(self, doc):
        sketch = doc.Profile
        a, b = self.lines()[0]
        sketch.delGeometry(0)
        sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), False)


class JoinedRimOlderGoneYoungerExtended(_FrontRim):
    """Straight; the older piece is deleted and the younger one pulled over the whole side (a
    user tidying the sketch). The same rim edge."""

    def edit(self, doc):
        sketch = doc.Profile
        p = self.points()
        sketch.delGeometry(0)
        m.setLines(sketch, {0: (p[0], p[2])})


class JoinedRimJointMoved(_FrontRim):
    """Straight; the joint slides along the line to x = 4 (the older piece becomes the shorter:
    the carrier changes). The same rim edge."""

    def edit(self, doc):
        p = self.points()
        lines = self.lines()
        j = self.s(4, 0)
        new = {self.frontIndex("left"): (p[0], j), self.frontIndex("right"): (j, p[2])}
        m.setLines(doc.Profile, new)


class ArcRimBent(Scenario):
    """A D padded 5: a half circle (radius 10, centre the origin) drawn as two arcs, 0..90 and
    90..180 degrees, and the chord. A Chamfer (size 1) on the whole arc's top rim. Then the
    second arc is moved onto another circle through its two end points (centre (7, -7), a 22 degree convex corner): a
    corner at the joint (0, 10), two walls. The chamfer was picked on the whole rim: both pieces."""

    area = "profile-join"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M2", "E3", "X4:600")
    ISSUE = "ops#1149"
    FOUND_BY = "review pr1149-r1"
    TIER = "F"
    SIZE = 20
    SCALE = 30
    REFS = ("chamfer_rim",)
    # Solver off: the legacy geometric search takes the chord's rim (ops#1164, deferred)
    ACCEPTED = {f"chamfer_rim|V2{s}": "ops#1164 (solver-off deferred, c840 D2)" for s in ("", ":s60", ":s4000")}

    def rim(self):
        h = self.s(5)
        return pieces(
            edge("circle", where=lambda e: abs(e.BoundBox.ZMin - h) < 1e-6 and abs(e.BoundBox.ZMax - h) < 1e-6)
        )

    def build(self, doc):
        import math

        body = m.body(doc)
        r = self.s(10)
        circle = Part.Circle(V(0, 0, 0), V(0, 0, 1), r)
        geometry = [
            Part.ArcOfCircle(circle, 0, math.pi / 2),
            Part.ArcOfCircle(circle, math.pi / 2, math.pi),
            Part.LineSegment(V(-r, 0, 0), V(r, 0, 0)),
        ]
        profile = m.sketch(doc, "Profile", geometry, body)
        pad = m.pad(body, profile, self.s(5))
        pad.Refine = False
        doc.recompute()
        fillet = body.newObject("PartDesign::Chamfer", "Chamfer")
        fillet.Base = (pad, self.rim().select(pad.Shape))
        fillet.Size = self.s(1)
        self.ref("chamfer_rim", fillet, "Base", self.rim, Chamfered(self.s(1)))

    def edit(self, doc):
        import math

        sketch = doc.Profile
        geometry = sketch.Geometry
        arc = geometry[1]
        cx, cy = self.s(7, -7)
        r = self.s(10)
        arc.Center = V(cx, cy, 0)
        arc.Radius = math.hypot(0 - cx, r - cy)
        arc.setParameterRange(math.atan2(r - cy, 0 - cx), math.atan2(0 - cy, -r - cx))
        sketch.Geometry = geometry


class ArcRimBentRefined(ArcRimBent):
    """The same with Refine on (integration's refine joins the two cylinder walls)."""

    def build(self, doc):
        super().build(doc)
        doc.Pad.Refine = True
        doc.recompute()
        doc.Chamfer.Base = (doc.Pad, self.rim().select(doc.Pad.Shape))


class EllipseSeamJump(Scenario):
    """A whole ellipse (radii 10 and 6) drawn as two arcs whose major axes point opposite ways
    (design row 2a's form), joints at (10, 0) and near (-10, 0); padded 5. A sketch attached
    (Translate) to the top vertex the wall has at the +x end: integration's joint there, the
    PR's closed-edge vertex (the oldest arc's start, c840). Then the joint near -x slides 0.02 rad
    along the ellipse (0.12 at scale 1), so the other arc becomes the longer. The picked vertex is
    the one near (10, 0, 5) while there is one; with none there the reference can only break."""

    area = "profile-join"
    CLASSES = ("none",)
    AXES = ("M2", "E3", "X4:600")
    ISSUE = "ops#1149"
    FOUND_BY = "review pr1149-r1"
    TIER = "F"
    SIZE = 20
    SCALE = 30
    REFS = ("sketch_vertex",)
    d = -0.01

    def arcs(self):
        import math

        a, b = self.s(10), self.s(6)
        e1 = Part.Ellipse(V(a, 0, 0), V(0, b, 0), V(0, 0, 0))
        e2 = Part.Ellipse(V(-a, 0, 0), V(0, b, 0), V(0, 0, 0))  # its parameter runs the other way
        return (e1, 0, math.pi + self.d), (e2, -math.pi, -self.d)

    def near(self):
        p, reach = V(*self.s(10, 0, 5)), self.s(0.5)
        return vertex_near(p, reach)

    def picked(self):
        shape = self.doc.Pad.Shape
        return self.near() if self.near().select(shape) else BROKEN

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.ArcOfEllipse(e, u, v) for e, u, v in self.arcs()]
        pad = m.pad(body, m.sketch(doc, "Profile", geometry, body), self.s(5))
        doc.recompute()
        sketch = body.newObject("Sketcher::SketchObject", "OnVertex")
        sketch.AttachmentSupport = [(pad, self.names(pad, self.near())[0])]
        sketch.MapMode = "Translate"
        self.ref("sketch_vertex", sketch, "AttachmentSupport", self.picked, Attached())

    def edit(self, doc):
        self.d = 0.01
        sketch = doc.Profile
        geometry = sketch.Geometry
        for arc, (e, u, v) in zip(geometry, self.arcs()):
            arc.setParameterRange(u, v)
        sketch.Geometry = geometry


class JoinedRimPieceSplit(_FrontRim):
    """Straight; the right piece is then split in the Sketcher at x = 15 (the first part keeps
    its id, the second is a new line). The front side is still one line, so the round stays on
    the whole rim (one edge), or breaks."""

    FOUND_BY = "skeptic pr1149-addendum"

    def edit(self, doc):
        sketch = doc.Profile
        index = self.frontIndex("right")
        a, b = self.lines()[index]
        mid = self.s(15, 0)
        m.setLines(sketch, {index: (a, mid) if a[0] < b[0] else (mid, b)})
        sketch.addGeometry(Part.LineSegment(V(*mid, 0), V(*(b if a[0] < b[0] else a), 0)), False)


class _FrontRim3(_FrontRim):
    """The front side in three lines a (0..7), b (7..14), c (14..20); c's far end is (20, ey).
    (The skeptic of the addendum, 11-28.)"""

    abstract = True
    FOUND_BY = "skeptic pr1149-addendum"
    ey = 0.0

    def points(self):
        return [self.s(*p) for p in ((0, 0), (7, 0), (14, 0), (20, self.ey), (20, 10), (0, 10))]

    def lines(self):
        p = self.points()
        return [(p[0], p[1]), (p[1], p[2]), (p[2], p[3]), (p[3], p[4]), (p[4], p[5]), (p[5], p[0])]

    def bendLast(self, doc, ey):
        self.ey = ey
        lines = self.lines()
        m.setLines(doc.Profile, {2: lines[2], 3: lines[3]})


class ThreeJoinedOneBent(_FrontRim3):
    """Three pieces joined; c alone leaves the line (a and b stay one line, joined again under a
    join of their own). The round was on the whole rim: all of it (two edges), or broken; never c's
    rim alone, nor a and b's alone."""

    def edit(self, doc):
        self.bendLast(doc, -3.0)


class ThreeJoinedWallUpTo(_FrontRim3):
    """A boss in front of piece a, padded up to the joined front wall. c leaves the line: the boss
    still ends on the plane y = 0 (a and b's wall), or breaks; never on c's tilted plane."""

    REFS = ("up_to",)

    def wall(self):
        return face("plane", contains=V(*self.s(3.5, 0, 2.5)))

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        pad = m.pad(body, m.sketch(doc, "Profile", geometry, body), self.s(5))
        pad.Refine = False
        doc.recompute()
        at = App.Placement(V(0, -self.s(8), 0), App.Rotation(V(1, 0, 0), 90))
        x0, z0, x1, z1 = self.s(2, 1, 5, 4)
        boss = m.sketch(doc, "Boss", m.rectangle(x0, z0, x1, z1), body, placement=at)
        up = m.pad(body, boss, self.s(1), "Up")
        up.Type = "UpToFace"
        up.UpToFace = (pad, self.names(pad, self.wall()))
        self.ref("up_to", up, "UpToFace", self.wall, ReachesFace())

    def edit(self, doc):
        self.bendLast(doc, -3.0)


class JoinedRimNotchedLongPicked(_FrontRim):
    """A notch (x 3..6) through the front cuts the joined rim into 0..3 and 6..20; the round is on
    the long stretch. The joint (x = 10) is then bent: the round belongs on 6..10 and 10..20, or
    breaks; never on 6..10 alone."""

    FOUND_BY = "skeptic pr1149-addendum"
    NOTCH = (3, 6)

    def stretch(self):
        h, x = self.s(5), self.s(self.NOTCH[1])
        return pieces(
            edge(
                "line",
                where=lambda e: abs(e.BoundBox.ZMin - h) < 1e-6
                and abs(e.BoundBox.ZMax - h) < 1e-6
                and e.BoundBox.YMax < self.s(1)
                and e.BoundBox.XMin > x - 1e-6,
            )
        )

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        pad = m.pad(body, m.sketch(doc, "Profile", geometry, body), self.s(5))
        pad.Refine = False
        x0, x1 = self.s(*self.NOTCH)
        cut = m.sketch(doc, "Notch", m.rectangle(x0, -self.s(5), x1, self.s(2)), body, z=self.s(5))
        pocket = m.pocketThroughAll(body, cut)
        pocket.Refine = False
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pocket, self.stretch().select(pocket.Shape))
        fillet.Radius = self.s(0.5)
        self.ref("fillet_rim", fillet, "Base", self.stretch, Filleted(self.s(0.5)))

    def edit(self, doc):
        self.moveJoint(doc, -3.0)


class JoinedRimNotchedOverJoint(JoinedRimNotchedLongPicked):
    """The notch over the joint (x 8..12); the round on the left stretch, 0..8. The joint is bent:
    the round stays on 0..8, or breaks; it never spreads to 12..20."""

    NOTCH = (8, 12)

    def stretch(self):
        h, x = self.s(5), self.s(self.NOTCH[0])
        return pieces(
            edge(
                "line",
                where=lambda e: abs(e.BoundBox.ZMin - h) < 1e-6
                and abs(e.BoundBox.ZMax - h) < 1e-6
                and e.BoundBox.YMax < self.s(1)
                and e.BoundBox.XMax < x + 1e-6,
            )
        )


class EllipseSeamHole(EllipseSeamJump):
    """EllipseSeamJump's sketch, then a rectangle round the ellipse is added, so the ellipse is a
    hole (its wire turns the other way). The picked vertex, the oldest arc's start, stays."""

    FOUND_BY = "skeptic pr1149-addendum"

    def edit(self, doc):
        doc.Profile.addGeometry(m.rectangle(*self.s(-15, -10, 15, 10)), False)


def vertex_near(p, reach):
    from PartDesignTests.Scenarios.harness import Predicate

    return Predicate("Vertex", f"within {reach} of {tuple(p)}", [lambda v, tol: (v.Point - p).Length < reach])
