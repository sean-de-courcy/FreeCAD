# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review cases for ops#1152 (profile edges on one curve joined before a revolution), pr1152-r1
(the pre-push review of fx1122 7, adopted as written).

The plate profile of i1149_join_switch (20 x 10 at scale 1, its front side y = 0 drawn as two
lines meeting at J = (10, jy)), turned about a line parallel to the sketch's y axis through
(-5, 0). The PR's own cases put the dress-up on the start face's rim (the profile edge kept as
is). These put it where the sweep makes the element:
- `End*`: the front side's rim on the END face of a 90 degree turn (the pad's top rim's
  counterpart: a generated edge);
- `Side2*`: the same rim on side 2's end face of a Two sides revolution (90 and 45 degrees:
  side 2 is built apart and carries a copy section);
- `Groove*`: the end-face rim of a 90 degree Groove cut into a block;
- `Wall*`: a sketch on the front side's revolved wall (a planar ring sector);
- `Arc*`: a D whose half circle is two arcs, a Chamfer on the arc's rim on the end face.
Self-contained (no import of the PR's case modules), so the same file runs on a build without
ops#1149."""

import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    BROKEN,
    Attached,
    Chamfered,
    Filleted,
    Scenario,
    edge,
    face,
    pieces,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


class _Turned(Scenario):
    abstract = True
    area = "profile-join"
    MULTI = True
    CLASSES = ("A",)
    AXES = ("M1", "E3", "X4:600")
    ISSUE = "ops#1152"
    FOUND_BY = "review pr1152-r1"
    TIER = "F"
    SIZE = 25
    SCALE = 30
    REFS = ("fillet_rim",)
    refine = False
    jy = 0.0          # the joint's y, at scale 1
    older = "left"    # which piece is drawn first (the lower geometry id)
    pick = "all"      # "all": every rim edge the front side has; "left" / "right": that piece's
    where = "end"     # "end": the 90 degree end face; "side2": side 2's end face (45 degrees)
    kind = "Revolution"
    dress = "fillet"

    # --- the profile -------------------------------------------------------------------------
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

    def moveJoint(self, doc, jy):
        self.jy = jy
        lines = self.lines()
        m.setLines(doc.Profile, {0: lines[0], 1: lines[1]})

    # --- where the rim is ---------------------------------------------------------------------
    def onPlane(self, p):
        """Is the point on the picked end plane (and off the axis)?"""
        eps = 1e-6 * self.s(1)
        u, w = p.x + self.s(5), p.z
        if math.hypot(u, w) < eps:
            return False
        if self.where == "end":
            return abs(u) < eps
        if self.where == "pad2":
            return abs(p.z + self.s(3)) < eps
        if self.where == "symA":
            return abs(abs(u) - abs(w)) < eps and w > eps
        if self.where == "symB":
            return abs(abs(u) - abs(w)) < eps and w < -eps
        return abs(abs(u) - abs(w)) < eps and abs(w) > eps  # the 45 degree plane

    def rimTest(self, side="all"):
        depth, mid = self.s(10), self.s(15)  # mid: the joint's distance from the axis
        eps = 1e-6 * self.s(1)

        def test(e):
            points = e.discretize(5)
            if not all(self.onPlane(p) for p in points):
                return False
            if e.BoundBox.YMax > 0.25 * depth:
                return False
            radii = [math.hypot(p.x + self.s(5), p.z) for p in points]
            if side == "left":
                return max(radii) < mid + eps
            if side == "right":
                return min(radii) > mid - eps
            return True

        return test

    def rim(self):
        return pieces(edge("line", where=self.rimTest()))

    # --- the model ----------------------------------------------------------------------------
    def turned(self, doc, body, profile):
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.MapMode = "Deactivated"
        axis.Placement = App.Placement(V(-self.s(5), 0, 0), App.Rotation(V(1, 0, 0), -90))
        feature = body.newObject("PartDesign::" + self.kind, "Turned")
        feature.Profile = profile
        feature.ReferenceAxis = (axis, [""])
        feature.Angle = 90.0
        if self.where == "side2":
            feature.SideType = "Two sides"
            feature.Angle2 = 45.0
        if self.where in ("symA", "symB"):
            feature.SideType = "Symmetric"
        if self.where == "full":
            feature.Angle = 360.0
        feature.Refine = self.refine
        doc.recompute()
        if not feature.isValid():
            raise RuntimeError(f"{self.kind} failed: {feature.getStatusString()}")
        return feature

    def block(self, doc, body):
        """What a Groove cuts: a block the 90 degree sweep lies in, open at the profile's back."""
        s = self.s
        outline = m.sketch(doc, "Outline", m.rectangle(-s(30), -s(10), s(30), s(8)), body, z=-s(30))
        base = m.pad(body, outline, s(60), name="Block")
        base.Refine = False
        return base

    def build(self, doc):
        body = m.body(doc)
        if self.kind == "Groove":
            self.block(doc, body)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        profile = m.sketch(doc, "Profile", geometry, body)
        feature = self.turned(doc, body, profile)
        picked = pieces(edge("line", where=self.rimTest(self.pick)))
        if self.dress == "chamfer":
            chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
            chamfer.Base = (feature, picked.select(feature.Shape))
            chamfer.Size = self.s(1)
            self.ref("fillet_rim", chamfer, "Base", self.rim, Chamfered(self.s(1)))
            return
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (feature, picked.select(feature.Shape))
        fillet.Radius = self.s(1)
        self.ref("fillet_rim", fillet, "Base", self.rim, Filleted(self.s(1)))


# --- the edits (i1149_join_switch's) ------------------------------------------------------------
class _Bent(_Turned):
    abstract = True

    def edit(self, doc):
        self.moveJoint(doc, -3.0)


class _BentAndBack(_Turned):
    abstract = True
    steps = ("bend", "straighten")

    def bend(self, doc):
        self.moveJoint(doc, -3.0)

    def straighten(self, doc):
        self.moveJoint(doc, 0.0)


class _Straightened(_Turned):
    """A corner at J; the dress-up on one piece's rim; J dragged onto the line: the rim is one
    edge, which the dress-up runs along (there is only that edge)."""

    abstract = True
    jy = -3.0
    pick = "right"
    dress = "chamfer"

    def rim(self):
        if self.jy == 0.0:
            return pieces(edge("line", where=self.rimTest()))
        return pieces(edge("line", where=self.rimTest(self.pick)))

    def edit(self, doc):
        self.moveJoint(doc, 0.0)


class _StraightenedAndBack(_Straightened):
    abstract = True
    steps = ("straighten", "bend")

    def straighten(self, doc):
        self.moveJoint(doc, 0.0)

    def bend(self, doc):
        self.moveJoint(doc, -3.0)


class _LineSplit(_Turned):
    """The front side one line, split in the Sketcher at x = 7: the same rim edge."""

    abstract = True

    def lines(self):
        p = [self.s(*q) for q in ((0, 0), (20, 0), (20, 10), (0, 10))]
        return [(p[0], p[1]), (p[1], p[2]), (p[2], p[3]), (p[3], p[0])]

    def edit(self, doc):
        doc.Profile.split(0, V(*self.s(7, 0), 0))


class _OlderRedrawn(_Turned):
    abstract = True

    def edit(self, doc):
        sketch = doc.Profile
        a, b = self.lines()[0]
        sketch.delGeometry(0)
        sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), False)


class _OlderGoneYoungerExtended(_Turned):
    abstract = True

    def edit(self, doc):
        sketch = doc.Profile
        p = self.points()
        sketch.delGeometry(0)
        m.setLines(sketch, {0: (p[0], p[2])})


class _JointMoved(_Turned):
    abstract = True

    def edit(self, doc):
        p = self.points()
        j = self.s(4, 0)
        new = {self.frontIndex("left"): (p[0], j), self.frontIndex("right"): (j, p[2])}
        m.setLines(doc.Profile, new)


class _PieceSplit(_Turned):
    abstract = True

    def edit(self, doc):
        sketch = doc.Profile
        index = self.frontIndex("right")
        a, b = self.lines()[index]
        mid = self.s(15, 0)
        m.setLines(sketch, {index: (a, mid) if a[0] < b[0] else (mid, b)})
        sketch.addGeometry(Part.LineSegment(V(*mid, 0), V(*(b if a[0] < b[0] else a), 0)), False)


# --- the end face of a 90 degree turn -----------------------------------------------------------
class EndRimBent(_Bent):
    """Straight, then J dragged to (10, -3): the round was on the whole end rim, so both pieces."""


class EndRimBentYoungerLeft(_Bent):
    older = "right"


class EndRimBentRefined(_Bent):
    refine = True


class EndRimBentAndBack(_BentAndBack):
    """Straight, bent, straight again: the whole rim after each step."""


class EndRimStraightenedYounger(_Straightened):
    """A corner; a Chamfer on the younger piece's end rim; straightened."""


class EndRimStraightenedOlder(_Straightened):
    pick = "left"


class EndRimStraightenedAndBackYounger(_StraightenedAndBack):
    """Corner, straight, corner: the chamfer back on the younger piece's rim only."""


class EndRimLineSplit(_LineSplit):
    """One line split in the Sketcher: the same end rim edge."""


class EndRimOlderRedrawn(_OlderRedrawn):
    """The older piece deleted and drawn again in place: the same end rim edge."""


class EndRimOlderGoneYoungerExtended(_OlderGoneYoungerExtended):
    """The older piece deleted, the younger pulled over the whole side."""


class EndRimJointMoved(_JointMoved):
    """The joint slides to x = 4: the same end rim edge."""


class EndRimPieceSplit(_PieceSplit):
    """The right piece split at x = 15: one end rim edge still."""


# --- side 2 of a Two sides revolution (built apart: a copy section) -----------------------------
class Side2RimBent(_Bent):
    where = "side2"


class Side2RimBentAndBack(_BentAndBack):
    where = "side2"


class Side2RimStraightenedYounger(_Straightened):
    where = "side2"


class Side2RimLineSplit(_LineSplit):
    where = "side2"


class Side2RimJointMoved(_JointMoved):
    where = "side2"


class Side2RimPieceSplit(_PieceSplit):
    where = "side2"


class Side2RimOlderRedrawn(_OlderRedrawn):
    where = "side2"


# --- a Groove's end face ------------------------------------------------------------------------
class GrooveRimBent(_Bent):
    kind = "Groove"


class GrooveRimBentAndBack(_BentAndBack):
    kind = "Groove"


class GrooveRimStraightenedYounger(_Straightened):
    kind = "Groove"


class GrooveRimLineSplit(_LineSplit):
    kind = "Groove"


class GrooveRimJointMoved(_JointMoved):
    kind = "Groove"


class GrooveRimOlderRedrawn(_OlderRedrawn):
    kind = "Groove"


# --- a sketch on the revolved wall --------------------------------------------------------------
class _Wall(_Turned):
    """A sketch (FlatFace) on the front side's revolved wall, the ring sector in the plane y = 0,
    picked at the left piece's middle, half way round."""

    abstract = True
    REFS = ("wall_sketch",)
    left = (0.0, 10.0)  # the left piece's x range at scale 1, as the edit leaves it

    def wall(self):
        r = self.s(5) + self.s(0.5 * (self.left[0] + self.left[1]))
        c = math.sqrt(0.5)
        doc = self.doc
        shape = doc.Turned.Shape
        # the turn's sense is the feature's: take the half-way point that lies on the solid
        for sign in (1, -1):
            p = V(-self.s(5) + r * c, 0, sign * r * c)
            if shape.isInside(p, 1e-6 * self.s(1), True):
                return face("plane", contains=p)
        raise RuntimeError("no wall point on the solid")

    def build(self, doc):
        self.doc = doc
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        profile = m.sketch(doc, "Profile", geometry, body)
        feature = self.turned(doc, body, profile)
        sketch = body.newObject("Sketcher::SketchObject", "OnWall")
        sketch.AttachmentSupport = [(feature, self.names(feature, self.wall())[0])]
        sketch.MapMode = "FlatFace"
        self.ref("wall_sketch", sketch, "AttachmentSupport", self.wall, Attached())


class WallSketchJointMoved(_Wall, _JointMoved):
    """The joint slides to x = 4: the wall the left piece makes (the whole wall when joined)."""

    def edit(self, doc):
        _JointMoved.edit(self, doc)
        self.left = (0.0, 4.0)


class WallSketchPieceSplit(_Wall, _PieceSplit):
    """The right piece split at x = 15: the left piece's wall is unchanged."""


class WallSketchOtherRedrawn(_Wall):
    """The right (younger) piece deleted and drawn again in place: the left piece's wall is
    unchanged (the whole wall when joined)."""

    def edit(self, doc):
        sketch = doc.Profile
        a, b = self.lines()[1]
        sketch.delGeometry(1)
        sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), False)


class WallSketchBentBack(_Wall):
    """Two steps: the far corner Q is dragged to (20, -3) (the right piece tilts: its wall is a
    cone, the left piece's wall stays in the plane y = 0), then back. The sketch is on the left
    piece's wall after each step."""

    steps = ("tilt", "back")
    qy = 0.0

    def points(self):
        return [self.s(*p) for p in ((0, 0), (10, 0), (20, self.qy), (20, 10), (0, 10))]

    def tilt(self, doc):
        self.qy = -3.0
        lines = self.lines()
        m.setLines(doc.Profile, {1: lines[1], 2: lines[2]})

    def back(self, doc):
        self.qy = 0.0
        lines = self.lines()
        m.setLines(doc.Profile, {1: lines[1], 2: lines[2]})


# --- arcs ---------------------------------------------------------------------------------------
class _ArcEnd(Scenario):
    """A D off the axis: a half circle (centre (10, 0), radius 8, bulging to +x) and its chord
    x = 10, turned 90 degrees about the line x = -5. A Chamfer (size 1) on the arc's rim on the
    end face."""

    abstract = True
    area = "profile-join"
    MULTI = True
    CLASSES = ("A",)
    AXES = ("M2", "E3", "X4:600")
    ISSUE = "ops#1152"
    FOUND_BY = "review pr1152-r1"
    TIER = "F"
    SIZE = 25
    SCALE = 30
    REFS = ("chamfer_rim",)
    joint = 0.0  # the joint's angle on the half circle (it runs -90..90 degrees); None: one arc

    def rim(self):
        eps = 1e-6 * self.s(1)

        def test(e):
            return all(abs(p.x + self.s(5)) < eps for p in e.discretize(5))

        return pieces(edge("circle", where=test))

    def arcs(self):
        r = self.s(8)
        circle = Part.Circle(V(self.s(10), 0, 0), V(0, 0, 1), r)
        if self.joint is None:
            return [Part.ArcOfCircle(circle, -math.pi / 2, math.pi / 2)]
        j = math.radians(self.joint)
        return [Part.ArcOfCircle(circle, -math.pi / 2, j), Part.ArcOfCircle(circle, j, math.pi / 2)]

    def build(self, doc):
        body = m.body(doc)
        x, r = self.s(10), self.s(8)
        geometry = self.arcs() + [Part.LineSegment(V(x, r, 0), V(x, -r, 0))]
        profile = m.sketch(doc, "Profile", geometry, body)
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.MapMode = "Deactivated"
        axis.Placement = App.Placement(V(-self.s(5), 0, 0), App.Rotation(V(1, 0, 0), -90))
        feature = body.newObject("PartDesign::Revolution", "Turned")
        feature.Profile = profile
        feature.ReferenceAxis = (axis, [""])
        feature.Angle = 90.0
        feature.Refine = False
        doc.recompute()
        if not feature.isValid():
            raise RuntimeError(f"Revolution failed: {feature.getStatusString()}")
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (feature, self.rim().select(feature.Shape))
        chamfer.Size = self.s(1)
        self.ref("chamfer_rim", chamfer, "Base", self.rim, Chamfered(self.s(1)))


class ArcEndRimJointSlid(_ArcEnd):
    """Two arcs meeting at 0 degrees; the joint slides to 30 degrees: the same rim."""

    def edit(self, doc):
        self.joint = 30.0
        sketch = doc.Profile
        geometry = sketch.Geometry
        for arc, new in zip(geometry, self.arcs()):
            arc.setParameterRange(new.FirstParameter, new.LastParameter)
        sketch.Geometry = geometry


class ArcEndRimBent(_ArcEnd):
    """The second arc (0..90 degrees) is moved onto another circle through its two end points
    (centre (9, -1): a corner at the joint). The chamfer was on the whole rim: both pieces."""

    # Solver off: the legacy geometric search takes the chord's rim (ops#1164, deferred)
    ACCEPTED = {f"chamfer_rim|V2{s}": "ops#1164 (solver-off deferred, c840 D2)" for s in ("", ":s60", ":s4000")}

    def edit(self, doc):
        sketch = doc.Profile
        geometry = sketch.Geometry
        arc = geometry[1]
        cx, cy = self.s(9, -1)
        ax, ay = self.s(18, 0)   # the joint
        bx, by = self.s(10, 8)   # the arc's far end
        arc.Center = V(cx, cy, 0)
        arc.Radius = math.hypot(ax - cx, ay - cy)
        arc.setParameterRange(math.atan2(ay - cy, ax - cx), math.atan2(by - cy, bx - cx))
        sketch.Geometry = geometry


class ArcEndRimSplit(_ArcEnd):
    """One arc, split in the Sketcher at 20 degrees: the same rim edge."""

    joint = None

    def edit(self, doc):
        a = math.radians(20.0)
        r = self.s(8)
        doc.Profile.split(0, V(self.s(10) + r * math.cos(a), r * math.sin(a), 0))


# --- a whole circle in two arcs (a closed joined edge) ------------------------------------------
class _RingEnd(_ArcEnd):
    """A circle (centre (10, 0), radius 6) drawn as two arcs, 0..j and j..360 degrees, turned 90
    degrees about the line x = -5: a quarter torus. A Chamfer (size 1) on the circle's rim on the
    end face (integration: two arcs; the PR: one closed edge)."""

    abstract = True
    joint = 180.0

    def arcs(self):
        circle = Part.Circle(V(self.s(10), 0, 0), V(0, 0, 1), self.s(6))
        j = math.radians(self.joint)
        return [Part.ArcOfCircle(circle, 0, j), Part.ArcOfCircle(circle, j, 2 * math.pi)]

    def build(self, doc):
        body = m.body(doc)
        profile = m.sketch(doc, "Profile", self.arcs(), body)
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.MapMode = "Deactivated"
        axis.Placement = App.Placement(V(-self.s(5), 0, 0), App.Rotation(V(1, 0, 0), -90))
        feature = body.newObject("PartDesign::Revolution", "Turned")
        feature.Profile = profile
        feature.ReferenceAxis = (axis, [""])
        feature.Angle = 90.0
        feature.Refine = False
        doc.recompute()
        if not feature.isValid():
            raise RuntimeError(f"Revolution failed: {feature.getStatusString()}")
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (feature, self.rim().select(feature.Shape))
        chamfer.Size = self.s(1)
        self.ref("chamfer_rim", chamfer, "Base", self.rim, Chamfered(self.s(1)))


class RingEndRimJointSlid(_RingEnd):
    """The joint at 180 degrees slides to 150: the same rim."""

    def edit(self, doc):
        self.joint = 150.0
        sketch = doc.Profile
        geometry = sketch.Geometry
        for arc, new in zip(geometry, self.arcs()):
            arc.setParameterRange(new.FirstParameter, new.LastParameter)
        sketch.Geometry = geometry


class RingEndRimBent(_RingEnd):
    """The second arc (the lower half) is moved onto another circle through its two end points
    (centre (10, 2)): corners at both joints. The chamfer was on the whole rim: both pieces."""

    def edit(self, doc):
        sketch = doc.Profile
        geometry = sketch.Geometry
        arc = geometry[1]
        cx, cy = self.s(10, 2)
        ax, ay = self.s(4, 0)
        bx, by = self.s(16, 0)
        arc.Center = V(cx, cy, 0)
        arc.Radius = math.hypot(ax - cx, ay - cy)
        a0 = math.atan2(ay - cy, ax - cx) % (2 * math.pi)
        a1 = math.atan2(by - cy, bx - cx) % (2 * math.pi)
        arc.setParameterRange(a0, a1 if a1 > a0 else a1 + 2 * math.pi)
        sketch.Geometry = geometry


class RingEndRimOlderRedrawn(_RingEnd):
    """The older arc deleted and drawn again in place: the same rim."""

    def edit(self, doc):
        sketch = doc.Profile
        old = self.arcs()[0]
        sketch.delGeometry(0)
        sketch.addGeometry(old, False)


# --- a half circle touching the axis ------------------------------------------------------------
class _Touch(_ArcEnd):
    """A half circle (centre (3, 0), radius 8, bulging to -x) that touches the axis x = -5 at
    (-5, 0), drawn as two arcs meeting at `joint` degrees (180: at the touch), closed by its chord
    x = 3; a full turn. A Chamfer (size 1) on the circle the chord's upper end sweeps (radius 8,
    y = 8), between the cylinder and the arc's face."""

    abstract = True
    joint = 180.0

    def rim(self):
        eps = 1e-6 * self.s(1)
        return pieces(
            edge(
                "circle",
                where=lambda e: abs(e.BoundBox.YMin - self.s(8)) < eps and abs(e.BoundBox.YMax - self.s(8)) < eps,
            )
        )

    def arcs(self):
        circle = Part.Circle(V(self.s(3), 0, 0), V(0, 0, 1), self.s(8))
        j = math.radians(self.joint)
        return [Part.ArcOfCircle(circle, math.pi / 2, j), Part.ArcOfCircle(circle, j, 1.5 * math.pi)]

    def build(self, doc):
        body = m.body(doc)
        x, r = self.s(3), self.s(8)
        geometry = self.arcs() + [Part.LineSegment(V(x, -r, 0), V(x, r, 0))]
        profile = m.sketch(doc, "Profile", geometry, body)
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.MapMode = "Deactivated"
        axis.Placement = App.Placement(V(-self.s(5), 0, 0), App.Rotation(V(1, 0, 0), -90))
        feature = body.newObject("PartDesign::Revolution", "Turned")
        feature.Profile = profile
        feature.ReferenceAxis = (axis, [""])
        feature.Angle = 360.0
        feature.Refine = False
        doc.recompute()
        if not feature.isValid():
            raise RuntimeError(f"Revolution failed: {feature.getStatusString()}")
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (feature, self.rim().select(feature.Shape))
        chamfer.Size = self.s(1)
        self.ref("chamfer_rim", chamfer, "Base", self.rim, Chamfered(self.s(1)))

    def slide(self, doc, joint):
        self.joint = joint
        sketch = doc.Profile
        geometry = sketch.Geometry
        for arc, new in zip(geometry, self.arcs()):
            arc.setParameterRange(new.FirstParameter, new.LastParameter)
        sketch.Geometry = geometry


class TouchJointSlidOff(_Touch):
    """The joint at the touch slides to 200 degrees (the touch is now inside the first arc)."""

    def edit(self, doc):
        self.slide(doc, 200.0)


class TouchJointSlidOn(_Touch):
    """The joint at 200 degrees slides onto the touch."""

    joint = 200.0

    def edit(self, doc):
        self.slide(doc, 180.0)


class TouchArcBent(_Touch):
    """The second arc (180..270 degrees, below the touch) is moved onto another circle through its
    end points (centre (4, 1)): it leaves the axis only at the joint, a corner there. The upper
    rim circle is the same edge."""

    def edit(self, doc):
        sketch = doc.Profile
        geometry = sketch.Geometry
        arc = geometry[1]
        cx, cy = self.s(4, 1)
        ax, ay = self.s(-5, 0)
        bx, by = self.s(3, -8)
        arc.Center = V(cx, cy, 0)
        arc.Radius = math.hypot(ax - cx, ay - cy)
        a0 = math.atan2(ay - cy, ax - cx) % (2 * math.pi)
        a1 = math.atan2(by - cy, bx - cx) % (2 * math.pi)
        arc.setParameterRange(a0, a1 if a1 > a0 else a1 + 2 * math.pi)
        sketch.Geometry = geometry


# --- the Pad's wall, for comparison with WallSketchBentBack (ops#1149's own behaviour) ----------
class PadWallSketchBentBack(WallSketchBentBack):
    """WallSketchBentBack's profile and edit, padded 5 instead of turned."""

    def wall(self):
        x = self.s(0.5 * (self.left[0] + self.left[1]))
        return face("plane", contains=V(x, 0, self.s(2.5)))

    def turned(self, doc, body, profile):
        pad = m.pad(body, profile, self.s(5), name="Turned")
        pad.Refine = False
        doc.recompute()
        return pad


# --- a Symmetric revolution (90 degrees: end faces at 45 degrees either way) -------------------
class SymARimBent(_Bent):
    where = "symA"


class SymBRimBent(_Bent):
    where = "symB"


class SymARimLineSplit(_LineSplit):
    where = "symA"


class SymBRimLineSplit(_LineSplit):
    where = "symB"


class SymARimJointMoved(_JointMoved):
    where = "symA"


class SymBRimStraightenedYounger(_Straightened):
    where = "symB"


# --- a full turn: the circles the front side's ends sweep ---------------------------------------
class _Circle(_Turned):
    """A full turn. A Chamfer (size 1) on the circle the front side's far end Q = (20, 0) sweeps
    (radius 25 about the axis, y = 0): the edge between the front wall and the outer cylinder."""

    abstract = True
    where = "full"
    REFS = ("chamfer_circle",)
    at = (20.0, 0.0)  # the swept point, at scale 1

    def circle(self):
        eps = 1e-6 * self.s(1)
        y, r = self.s(self.at[1]), self.s(self.at[0] + 5)

        def test(e):
            return (
                abs(e.BoundBox.YMin - y) < eps
                and abs(e.BoundBox.YMax - y) < eps
                and abs(e.Curve.Radius - r) < eps
            )

        return edge("circle", where=test)

    def expected(self):
        return pieces(self.circle())

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        profile = m.sketch(doc, "Profile", geometry, body)
        feature = self.turned(doc, body, profile)
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (feature, pieces(self.circle()).select(feature.Shape))
        chamfer.Size = self.s(1)
        self.ref("chamfer_circle", chamfer, "Base", self.expected, Chamfered(self.s(1)))


class CornerCircleBent(_Circle, _Bent):
    """J dragged to (10, -3): Q's circle is the same edge."""


class CornerCircleJointMoved(_Circle, _JointMoved):
    """The joint slides to x = 4: Q's circle is the same edge."""


class CornerCircleLineSplit(_Circle, _LineSplit):
    """One line split in the Sketcher: Q's circle is the same edge."""


class CornerCirclePieceSplit(_Circle, _PieceSplit):
    """The right piece split at x = 15: Q's circle is the same edge."""


class CornerCircleStraightened(_Circle):
    """A corner at J = (10, -3), dragged onto the line: Q's circle is the same edge."""

    jy = -3.0

    def edit(self, doc):
        self.moveJoint(doc, 0.0)


class CornerCircleOtherRedrawn(_Circle):
    """The left (older) piece deleted and drawn again in place: Q's circle is the same edge."""

    def edit(self, doc):
        sketch = doc.Profile
        a, b = self.lines()[0]
        sketch.delGeometry(0)
        sketch.addGeometry(Part.LineSegment(V(*a, 0), V(*b, 0)), False)


class JointCircleStraightened(_Circle):
    """Refine on. A corner at J = (10, -3); the Chamfer on the circle J sweeps (radius 15,
    y = -3). J is dragged onto the line: the two walls are one plane and the circle is gone. The
    reference can only break (never another circle)."""

    refine = True
    jy = -3.0
    at = (10.0, -3.0)

    def expected(self):
        return BROKEN if self.jy == 0.0 else pieces(self.circle())

    def edit(self, doc):
        self.moveJoint(doc, 0.0)


# --- the Pad's side 2, for comparison with Side2Rim* (ops#1149's own behaviour) -----------------
class _Pad2(_Turned):
    abstract = True
    where = "pad2"

    def turned(self, doc, body, profile):
        pad = m.pad(body, profile, self.s(5), name="Turned")
        pad.SideType = "Two sides"
        pad.Length2 = self.s(3)
        pad.Refine = False
        doc.recompute()
        return pad


class PadSide2RimBent(_Pad2, _Bent):
    """Side2RimBent's profile and edit, padded two sides (5 and 3): the rim on side 2's end."""


class PadSide2RimLineSplit(_Pad2, _LineSplit):
    """Side2RimLineSplit's, padded two sides."""
