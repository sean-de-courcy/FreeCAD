# SPDX-License-Identifier: LGPL-2.1-or-later
"""Cases for ops#1152 (profile edges on one curve joined before a revolution): the ops#1149 review's
front-rim cases (i1149_join_switch), revolved.

The same plate profile 20 x 10 (at scale 1), its front side (y = 0) drawn as two lines meeting at
J = (10, jy), and the same edits. It is turned 90 degrees about a line parallel to the sketch's y
axis through (-5, 0), in place of the pad. The Fillet (radius 1) is on the front side's edge on the
start face (the sketch plane): the profile's edge kept as is, the pad's bottom rim's
counterpart (the generated end-face rim is i1152_revolve_ends' `EndRim*`); the three cases that start at a
corner (BentRimStraightened*) take a Chamfer (size 1) there instead.

Self-contained (a case imports only the harness and the models): the profile, the edits and the
steps are i1149_join_switch's, copied."""

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import Chamfered, Filleted, Scenario, edge, pieces
from PartDesignTests.Scenarios import models as m

V = App.Vector


class _Revolved(Scenario):
    """The front-rim profile, revolved in place of the pad, the rim on the start face."""

    abstract = True
    area = "profile-join"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M1", "E3", "X4:600")
    ISSUE = "ops#1152"
    FOUND_BY = "design ops#1152 (fx1122 6)"
    TIER = "F"
    SIZE = 20
    SCALE = 30
    REFS = ("fillet_rim",)
    refine = False
    jy = 0.0          # the joint's y, at scale 1
    older = "left"    # which piece is drawn first (the lower geometry id)
    pick = "all"      # "all": every rim edge the front side has; "left" / "right": that piece's
    dress = "fillet"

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
        depth, mid = self.s(10), self.s(10)

        def test(e):
            if abs(e.BoundBox.ZMin) > 1e-6 or abs(e.BoundBox.ZMax) > 1e-6:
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
        """The whole front rim: one edge, or its pieces."""
        return pieces(edge("line", where=self.rimTest()))

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        profile = m.sketch(doc, "Profile", geometry, body)
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.MapMode = "Deactivated"
        axis.Placement = App.Placement(V(-self.s(5), 0, 0), App.Rotation(V(1, 0, 0), -90))
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = profile
        revolution.ReferenceAxis = (axis, [""])
        revolution.Angle = 90.0
        revolution.Refine = self.refine
        doc.recompute()
        picked = pieces(edge("line", where=self.rimTest(self.pick)))
        if self.dress == "chamfer":
            chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
            chamfer.Base = (revolution, picked.select(revolution.Shape))
            chamfer.Size = self.s(1)
            self.ref("chamfer_rim", chamfer, "Base", self.rim, Chamfered(self.s(1)))
            return
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (revolution, picked.select(revolution.Shape))
        fillet.Radius = self.s(1)
        self.ref("fillet_rim", fillet, "Base", self.rim, Filleted(self.s(1)))

    def moveJoint(self, doc, jy):
        self.jy = jy
        lines = self.lines()
        m.setLines(doc.Profile, {0: lines[0], 1: lines[1]})


class _Bent(_Revolved):
    """Straight, then the joint is dragged to (10, -3)."""

    abstract = True

    def edit(self, doc):
        self.moveJoint(doc, -3.0)


class _Straightened(_Revolved):
    """A corner at (10, -3), the chamfer on one piece's rim; the joint dragged onto the line."""

    abstract = True
    jy = -3.0
    pick = "right"
    dress = "chamfer"
    REFS = ("chamfer_rim",)

    def rim(self):
        if self.jy == 0.0:
            return pieces(edge("line", where=self.rimTest()))
        return pieces(edge("line", where=self.rimTest(self.pick)))

    def edit(self, doc):
        self.moveJoint(doc, 0.0)


class RevJoinedRimBent(_Bent):
    """Straight, then the joint is dragged to (10, -3): the round belongs on both pieces."""


class RevJoinedRimBentYoungerLeft(_Bent):
    """The same with the right piece drawn first."""

    older = "right"


class RevJoinedRimBentRefined(_Bent):
    """The same with Refine on."""

    refine = True


class RevJoinedRimBentAndBack(_Revolved):
    """Straight, bent, straight again: the round is on the whole rim after each step."""

    steps = ("bend", "straighten")

    def bend(self, doc):
        self.moveJoint(doc, -3.0)

    def straighten(self, doc):
        self.moveJoint(doc, 0.0)


class RevBentRimStraightenedYounger(_Straightened):
    """A corner; a Chamfer (size 1) on the younger piece's rim; the joint dragged onto the line:
    the chamfer runs along the one edge, or breaks loudly. A Chamfer, not the round: a round
    ending at the corner on the revolved walls fails the rolling-ball check at build."""


class RevBentRimStraightenedOlder(_Straightened):
    """The same with the chamfer on the older piece's rim."""

    pick = "left"


class RevBentRimStraightenedAndBackYounger(_Straightened):
    """Corner, straight, corner again: the chamfer is back on the younger piece's rim only."""

    steps = ("straighten", "bend")

    def straighten(self, doc):
        self.moveJoint(doc, 0.0)

    def bend(self, doc):
        self.moveJoint(doc, -3.0)


class RevRimLineSplitInSketch(_Revolved):
    """The front side one line, split in the Sketcher at x = 7: the rim is the same edge."""

    def lines(self):
        p = [self.s(*q) for q in ((0, 0), (20, 0), (20, 10), (0, 10))]
        return [(p[0], p[1]), (p[1], p[2]), (p[2], p[3]), (p[3], p[0])]

    def edit(self, doc):
        doc.Profile.split(0, V(*self.s(7, 0), 0))


class RevJoinedRimOlderRedrawn(_Revolved):
    """Straight; the older piece deleted and drawn again in place: the same rim edge."""

    def edit(self, doc):
        sketch = doc.Profile
        a, b = self.lines()[0]
        sketch.delGeometry(0)
        sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), False)


class RevJoinedRimOlderGoneYoungerExtended(_Revolved):
    """Straight; the older piece deleted, the younger pulled over the whole side."""

    def edit(self, doc):
        sketch = doc.Profile
        p = self.points()
        sketch.delGeometry(0)
        m.setLines(sketch, {0: (p[0], p[2])})


class RevJoinedRimJointMoved(_Revolved):
    """Straight; the joint slides along the line to x = 4: the same rim edge."""

    def edit(self, doc):
        p = self.points()
        j = self.s(4, 0)
        new = {self.frontIndex("left"): (p[0], j), self.frontIndex("right"): (j, p[2])}
        m.setLines(doc.Profile, new)


class RevJoinedRimPieceSplit(_Revolved):
    """Straight; the right piece split in the Sketcher at x = 15: one rim edge still."""

    def edit(self, doc):
        sketch = doc.Profile
        index = self.frontIndex("right")
        a, b = self.lines()[index]
        mid = self.s(15, 0)
        m.setLines(sketch, {index: (a, mid) if a[0] < b[0] else (mid, b)})
        sketch.addGeometry(Part.LineSegment(V(*mid, 0), V(*(b if a[0] < b[0] else a), 0)), False)
