# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review cases for ops#1149 / ops#1165, pr1149-r2: an un-join and a re-join in one edit.

A plate padded 5 whose front side A (0,0) - J (10,0) - Q (20,0) is drawn as two lines (one joined
rim on the PR). A Fillet on the front side's whole top rim. The edits part one piece from the join
while the other piece is joined with something else (its neighbour round the corner, or its own
second half after a Sketcher split): the old join's other piece is then inside another join, which
the un-join piece rule does not count as a piece."""

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import Attached, Filleted, Scenario, Z, edge, face, pieces
from PartDesignTests.Scenarios import models as m

V = App.Vector


class _Plate(Scenario):
    abstract = True
    area = "profile-join"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M1", "E3", "X4:600")
    ISSUE = "ops#1149"
    FOUND_BY = "review pr1149-r2"
    TIER = "F"
    SIZE = 25
    SCALE = 30
    REFS = ("fillet_rim",)
    # the polygon's corners at scale 1, in drawing order; the front side is corner 0 -> 1 -> 2
    CORNERS = ((0, 0), (10, 0), (20, 0), (20, 10), (0, 10))
    radius = 1.0

    def setUpCase(self):
        if not hasattr(self, "corners"):
            self.corners = [tuple(c) for c in self.CORNERS]
            # the points the picked rim must cover: quarter points of the front's two stretches
            self.extra = []

    def pts(self):
        self.setUpCase()
        return [self.s(*c) for c in self.corners]

    def targets(self):
        """Points (at scale 1) on the front side A - J - Q as the edit left it."""
        self.setUpCase()
        a, j, q = self.corners[0], self.corners[1], self.corners[2]
        out = []
        for p0, p1 in ((a, j), (j, q)):
            for t in (0.2, 0.5, 0.8):
                out.append((p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1])))
        return out

    def rim(self):
        """Every top edge that holds a point of the front side A - J - Q."""
        h = self.s(5)
        reach = 1e-6 * self.s(1)
        points = [Part.Vertex(V(*self.s(*p), h)) for p in self.targets()]

        def test(e):
            if abs(e.BoundBox.ZMin - h) > reach or abs(e.BoundBox.ZMax - h) > reach:
                return False
            return any(v.distToShape(e)[0] < reach for v in points)

        return pieces(edge("line", where=test))

    def build(self, doc):
        body = m.body(doc)
        p = self.pts()
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in zip(p, p[1:] + p[:1])]
        profile = m.sketch(doc, "Profile", geometry, body)
        pad = m.pad(body, profile, self.s(5))
        pad.Refine = False
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, self.rim().select(pad.Shape))
        fillet.Radius = self.s(self.radius)
        self.ref("fillet_rim", fillet, "Base", self.rim, Filleted(self.s(self.radius)))

    def moveCorner(self, doc, index, to):
        """Drags corner `index` to `to` (scale 1): every line end at the old place follows, the
        lines keep their geometry ids."""
        self.setUpCase()
        old = V(*self.s(*self.corners[index]), 0)
        new = V(*self.s(*to), 0)
        self.corners[index] = tuple(to)
        sketch = doc.Profile
        geometry = sketch.Geometry
        eps = 1e-6 * self.s(1)
        for line in geometry:
            start, end = line.StartPoint, line.EndPoint
            if (start - old).Length < eps:
                start = new
            if (end - old).Length < eps:
                end = new
            if (start - line.EndPoint).Length < 1e-9:
                line.EndPoint = end
                line.StartPoint = start
            else:
                line.StartPoint = start
                line.EndPoint = end
        sketch.Geometry = geometry

    def splitFirst(self, doc):
        """Sketcher's split tool cuts the first front line (A - J) at its middle."""
        self.setUpCase()
        a, j = self.corners[0], self.corners[1]
        mid = self.s((a[0] + j[0]) / 2, (a[1] + j[1]) / 2)
        doc.Profile.split(0, V(*mid, 0))


class JoinedRimPieceJoinsNeighbour(_Plate):
    """The left side runs from L (-5, 10) to A (0, 0): a corner at A. The joint J is dragged to
    (2, -4), on the left side's line: A - J is now one line with the left side (a new join), and
    J - Q a side of its own. The round was on the whole front rim A - J - Q: it belongs on the edge
    that holds A - J (the PR's L - J, integration's A - J) and on J - Q, or breaks; never on J - Q
    alone."""

    CORNERS = ((0, 0), (10, 0), (20, 0), (20, 10), (-5, 10))

    def edit(self, doc):
        self.moveCorner(doc, 1, (2, -4))


class JoinedRimPieceSplitThenOtherBent(_Plate):
    """Two steps: the left piece is split in the Sketcher at x = 5 (the join grows to three
    pieces; the rim is the same edge); then the right piece's far end Q is dragged to (20, -3), a
    corner at J. The round was on A - J - Q: on A - J and on J - Q, or broken; never on J - Q alone."""

    steps = ("split", "bend")

    def split(self, doc):
        self.splitFirst(doc)

    def bend(self, doc):
        self.moveCorner(doc, 2, (20, -3))


class JoinedRimPieceSplitAndOtherBent(_Plate):
    """The same two changes in one sketch edit (one recompute)."""

    def edit(self, doc):
        self.splitFirst(doc)
        self.moveCorner(doc, 2, (20, -3))


class JoinedRimYoungerRedrawnBent(_Plate):
    """The right piece is deleted and drawn again from J to (20, -3) (a new geometry id), the
    right side following: a corner at J. The round was on A - J - Q: on both stretches (a warned
    re-binding of the redrawn line passes), or broken; never silently or half."""

    def edit(self, doc):
        self.setUpCase()
        sketch = doc.Profile
        j = self.s(*self.corners[1])
        sketch.delGeometry(1)
        self.moveCorner(doc, 2, (20, -3))
        q = self.s(*self.corners[2])
        sketch.addGeometry(Part.LineSegment(V(*j, 0), V(*q, 0)), False)


class _Consumers(_Plate):
    """The plate's everyday consumers beside the join: a sketch on the top face and a round on the
    vertical edge at Q, the join's far end."""

    abstract = True
    REFS = ("cap_sketch", "corner_fillet")

    def top(self):
        return face("plane", normal=Z, through=(0, 0, self.s(5)))

    def corner(self):
        self.setUpCase()
        x, y = self.s(*self.corners[2])
        reach = 1e-6 * self.s(1)

        def test(e):
            b = e.BoundBox
            return (
                abs(b.XMin - x) < reach
                and abs(b.XMax - x) < reach
                and abs(b.YMin - y) < reach
                and abs(b.YMax - y) < reach
                and b.ZLength > self.s(4)
            )

        return edge("line", where=test)

    def build(self, doc):
        body = m.body(doc)
        p = self.pts()
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in zip(p, p[1:] + p[:1])]
        profile = m.sketch(doc, "Profile", geometry, body)
        pad = m.pad(body, profile, self.s(5))
        pad.Refine = False
        doc.recompute()
        sketch = body.newObject("Sketcher::SketchObject", "OnTop")
        sketch.AttachmentSupport = [(pad, self.names(pad, self.top())[0])]
        sketch.MapMode = "FlatFace"
        self.ref("cap_sketch", sketch, "AttachmentSupport", self.top, Attached())
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, self.corner().select(pad.Shape))
        fillet.Radius = self.s(1)
        self.ref("corner_fillet", fillet, "Base", self.corner, Filleted(self.s(1)))


class ConsumersJointBent(_Consumers):
    """Joined front; the joint J is dragged to (10, -3). The top face and the corner edge at Q are
    the same elements."""

    def edit(self, doc):
        self.moveCorner(doc, 1, (10, -3))


class ConsumersLineSplit(_Consumers):
    """Joined front; the left piece is split in the Sketcher. Nothing of the solid changes."""

    def edit(self, doc):
        self.splitFirst(doc)


class ConsumersCornerStraightened(_Consumers):
    """A corner at J (10, -3), dragged onto the line: the front becomes one wall. The top face
    and the corner edge at Q are the same elements."""

    CORNERS = ((0, 0), (10, -3), (20, 0), (20, 10), (0, 10))

    def edit(self, doc):
        self.moveCorner(doc, 1, (10, 0))


class JoinedRimYoungerJoinsNeighbour(_Plate):
    """The mirror: the right side runs from Q (20, 0) to R (25, 10), and J is dragged to (18, -4),
    on its line. J - Q joins the right side; A - J (the older piece) is a side of its own. The
    round belongs on A - J and on the edge that holds J - Q, or breaks; never on A - J alone."""

    CORNERS = ((0, 0), (10, 0), (20, 0), (25, 10), (0, 10))

    def edit(self, doc):
        self.moveCorner(doc, 1, (18, -4))


class JoinedWallSketchPieceJoinsNeighbour(_Plate):
    """JoinedRimPieceJoinsNeighbour's plate and edit, with a sketch on the joined front wall
    (FlatFace) instead of the round. After the edit the wall's two stretches lie on two planes, one
    inside the left side's wall: which the sketch means is open, so it breaks, or stays on the wall
    that holds the stretch A - J (the older piece's, where integration's pick was; the reading of
    the PR's own ThreeJoinedWallUpTo); never silently on J - Q's tilted wall."""

    CORNERS = ((0, 0), (10, 0), (20, 0), (20, 10), (-5, 10))
    REFS = ("wall_sketch",)

    def wall(self):
        self.setUpCase()
        a, j = self.corners[0], self.corners[1]
        x, y = self.s((a[0] + j[0]) / 2, (a[1] + j[1]) / 2)
        return face("plane", contains=V(x, y, self.s(2.5)))

    def build(self, doc):
        body = m.body(doc)
        p = self.pts()
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in zip(p, p[1:] + p[:1])]
        pad = m.pad(body, m.sketch(doc, "Profile", geometry, body), self.s(5))
        pad.Refine = False
        doc.recompute()
        sketch = body.newObject("Sketcher::SketchObject", "OnWall")
        sketch.AttachmentSupport = [(pad, self.names(pad, self.wall())[0])]
        sketch.MapMode = "FlatFace"
        self.ref("wall_sketch", sketch, "AttachmentSupport", self.wall, Attached())

    def edit(self, doc):
        self.moveCorner(doc, 1, (2, -4))
