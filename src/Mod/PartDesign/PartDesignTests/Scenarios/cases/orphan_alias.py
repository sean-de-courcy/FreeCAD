# SPDX-License-Identifier: LGPL-2.1-or-later
"""A face OCCT's boolean leaves without history (ops#1303, ops#1460, ops#1506): it keeps the
name built from its edges, which changes when a cut trims another of them (ops#1540,
`notes/orphan-edge-1540.md`).

A Part::Compound of three slabs A, B, C (40 x 30 x 5 at x = 0, 60, 120) is cut by a box on A: OCCT leaves
A's trimmed faces without history. Edits take a face from one piece to two and back, and take the
history away and give it back. PdPocket*: a pocket in a body whose base is the tube and slab common of
the HNY Duo's trigger; OCCT leaves base faces and the cap without history."""

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    Attached, Broken, OwnOrBroken, Scenario, Y, Z, edge, face, vertex)
from PartDesignTests.Scenarios import models as m

V = App.Vector


class _Slabs(Scenario):
    abstract = True
    area = "attachment"
    CLASSES = ("C",)
    ISSUE = "ops#1506"
    FOUND_BY = "review pr777-r6"
    TIER = "F"
    AXES = ("M2", "E5", "X4")
    SIZE = 160
    SCALE = 1
    REFS = ("top", "topB", "front", "edge", "vertex")
    kinds = "PPP"
    op = "Cut"
    hA = 5.0
    dx = 0.0  # A's start in x
    # the notch: x, y, z, length, width, height
    notch = (-1, -1, -2, 6, 6, 10)
    split = False  # after the edit A's front edge is in pieces: the piece at the pick, or broken
    loose = False  # after the edit every reference to A is its own or broken (Onshape keeps it)
    refine = False
    then = None  # a second cut's box (x, y, z, length, width, height); the readers sit on it
    pick = (38, 28)  # where A's top is picked

    def own(self, predicate, split=False):
        edited = self.stepName is not None
        return OwnOrBroken(predicate) if edited and (self.loose or split) else predicate

    def topA(self):
        return self.own(face("plane", normal=Z, contains=V(*self.s(*self.pick, self.hA))))

    def topB(self):
        return face("plane", normal=Z, contains=V(*self.s(80, 28, 5)))

    def front(self):
        return self.own(face("plane", normal=-Y, contains=V(*self.s(38, 0, 2))))

    def edgeA(self):
        z = self.s(self.hA)
        return self.own(edge("line", where=lambda e: all(abs(v.Point.z - z) < 1e-4 and abs(v.Point.y) < 1e-4
                                                 for v in e.Vertexes)
                    and max(v.Point.x for v in e.Vertexes) > self.s(39)
                    and max(v.Point.x for v in e.Vertexes) < self.s(41)), self.split)

    def vertexA(self):
        return vertex(V(*self.s(40, 0, self.hA)))

    def slab(self, doc, tag, kind, x):
        if kind == "B":
            return m.box(doc, tag, self.s(40, 30, 5), at=self.s(x, 0, 0))
        body = m.body(doc)
        sk = m.sketch(doc, "Sk" + tag, m.rectangle(*self.s(x, 0, x + 40, 30)), body)
        m.pad(body, sk, self.s(5), "Pad" + tag)
        body.Label = tag
        return body

    def place(self, doc):
        n = self.notch
        doc.Notch.Length, doc.Notch.Width, doc.Notch.Height = self.s(*n[3:])
        doc.Notch.Placement.Base = V(*self.s(*n[:3]))
        if doc.getObject("Result"):
            doc.Result.Refine = self.refine
        if self.kinds[0] == "B":
            doc.A.Height = self.s(self.hA)
        else:
            doc.PadA.Length = self.s(self.hA)

    def build(self, doc):
        members = [self.slab(doc, t, k, x) for t, k, x in zip("ABC", self.kinds, (0, 60, 120))]
        self.members = [o.Name for o in members]
        compound = doc.addObject("Part::Compound", "Plate")
        compound.Links = members
        notch = m.box(doc, "Notch", (6, 6, 10))
        cut = doc.addObject("Part::" + self.op, "Result")
        cut.Base, cut.Tool = compound, notch
        if self.then:
            tool = m.box(doc, "Later", self.s(*self.then[3:]), at=self.s(*self.then[:3]))
            later = doc.addObject("Part::Cut", "Then")
            later.Base, later.Tool, later.Refine = cut, tool, False
            cut = later
        self.place(doc)
        doc.recompute()
        for ref, pred, mode in (("top", self.topA, "FlatFace"), ("topB", self.topB, "FlatFace"),
                                ("front", self.front, "FlatFace"), ("edge", self.edgeA, "NormalToEdge"),
                                ("vertex", self.vertexA, "Translate")):
            if ref not in self.REFS:
                continue
            sk = doc.addObject("Sketcher::SketchObject", "On_" + ref)
            sk.AttachmentSupport = [(cut, self.names(cut, pred())[0])]
            sk.MapMode = mode
            self.ref(ref, sk, "AttachmentSupport", pred, Attached())
        doc.recompute()

    def redo(self, doc):
        self.place(doc)


def _make(base, name, doc, **attrs):
    globals()[name] = type(name, (base,), dict(attrs, abstract=False, __doc__=doc, __module__=__name__))


def _edit(**changes):
    def edit(self, doc):
        links = changes.get("links")
        for key, value in changes.items():
            if key != "links":
                setattr(self, key, value)
        self.place(doc)
        if links:
            doc.Plate.Links = [doc.getObject(self.members[i]) for i in links]

    return edit


CORNER = _Slabs.notch
SPLIT = (15, -1, -2, 6, 40, 10)  # a slot across A: its top and front in two pieces
MID = (15, -1, -2, 6, 6, 10)  # a notch in the front wall
INSIDE = (15, 12, -2, 6, 6, 10)  # a hole
TO_B = (60, -1, -2, 6, 6, 10)  # on B's corner instead: A keeps its history
OFF = (-100, -1, -2, 6, 6, 10)  # cuts nothing

EDITS = {
    "NotchSplits": (CORNER, dict(notch=SPLIT, split=True)),
    "SplitToCorner": (SPLIT, dict(notch=CORNER)),
    "MidToCorner": (MID, dict(notch=CORNER)),
    "NotchInside": (CORNER, dict(notch=INSIDE)),
    "InsideToCorner": (INSIDE, dict(notch=CORNER)),
    "NotchToB": (CORNER, dict(notch=TO_B)),
    "NotchOff": (CORNER, dict(notch=OFF)),
    "NotchOn": (OFF, dict(notch=CORNER)),
    "RelistedThicker": (CORNER, dict(links=(2, 1, 0), hA=8.0)),
    # History, then two pieces without it; and back (Onshape keeps that one: correct or broken)
    "OffToSplit": (OFF, dict(notch=SPLIT, split=True)),
    "SplitToOff": (SPLIT, dict(notch=OFF, loose=True)),
}
SOME = ("NotchSplits", "SplitToCorner", "MidToCorner", "NotchOn", "NotchOff")
for _name, (_start, _change) in EDITS.items():
    _make(_Slabs, "Orphan" + _name, "Pads: " + _name, notch=_start, edit=_edit(**_change))
    if _name in SOME:
        _make(_Slabs, "Orphan%sBoxes" % _name, "Pad A, boxes B and C: " + _name, kinds="PBB",
              notch=_start, edit=_edit(**_change))
        _make(_Slabs, "Orphan%sRefined" % _name, "Refine on: " + _name, refine=True,
              notch=_start, edit=_edit(**_change))

# The readers on a second cut, which trims A's top at its far corner
for _name in ("NotchSplits", "NotchOff", "NotchOn"):
    _start, _change = EDITS[_name]
    _make(_Slabs, "OrphanThen" + _name, "Then a second cut: " + _name, REFS=("top", "front"),
          then=(34, 24, -2, 7, 7, 12), pick=(30, 15), notch=_start, edit=_edit(**_change))

# The picked end of A cut away: what is left of its top, or broken; never B's or C's top
AWAY = (15, -1, -2, 30, 40, 10)
for _name, _start in (("CornerToAway", CORNER), ("OffToAway", OFF), ("SplitToAway", SPLIT)):
    _make(_Slabs, "Orphan" + _name, "The end of A at the pick is cut away: " + _name, REFS=("top", "topB"),
          notch=_start, edit=_edit(notch=AWAY, pick=(5, 28), loose=True))

# A box fused in flush with A's top, over its back wall: the pieces of A's top merge back in the refine
FLUSH = (10, 20, 0, 12, 20, 5)
for _name, _start, _change in (("RefinedMerge", OFF, dict(notch=FLUSH)),
                               ("RefinedMergeOff", FLUSH, dict(notch=OFF)),
                               ("RefinedMergeMoved", FLUSH, dict(notch=(18, 20, 0, 6, 20, 5)))):
    _make(_Slabs, "Orphan" + _name, "Fuse, refine on: " + _name, op="Fuse", refine=True,
          notch=_start, edit=_edit(**_change))


def _chain(name, start, *changes):
    steps = {"step%d" % i: _edit(**change) for i, change in enumerate(changes)}
    _make(_Slabs, name, "Several edits in a row", notch=start, steps=tuple(steps), **steps)


_chain("OrphanChainThickOffOn", CORNER, dict(hA=8.0), dict(notch=OFF), dict(notch=CORNER, hA=4.0))
_chain("OrphanChainInOut", INSIDE, dict(notch=CORNER), dict(notch=TO_B), dict(notch=INSIDE, hA=7.0))


class _Ruled(_Slabs):
    """Slab A is a bar along x with a round face; the sketch sits on the straight edge beside it, at `at`
    (y, z) (ops#1540: a renamed face's edge is kept beside another flat face or a tangent one). The notch cuts one of the
    edge's two faces across, so its name stays, and leaves the other whole beside it: its name loses the
    bar's end at x = 0 when the notch moves there."""

    abstract = True
    ISSUE = "ops#1540"
    FOUND_BY = "ls2, the record's review"
    REFS = ("edge",)
    kinds = "RBB"
    profile = ()  # (y, z) of the corners; one of four numbers has a point on the arc that ends there first
    at = (0, 0)
    dy = 0.0  # the whole bar moved in y, by its sketch
    lost = False  # after the edit: the picked edge itself, or broken; never the other one

    def slab(self, doc, tag, kind, x):
        if kind != "R":
            return super().slab(doc, tag, kind, x)
        points = [V(*self.s(*corner[-2:], 0)) for corner in self.profile]
        geometry = []
        for i, corner in enumerate(self.profile):
            if len(corner) == 4:
                through = V(*self.s(*corner[:2], 0))
                geometry.append(Part.Arc(points[i - 1], through, points[i]))
            else:
                geometry.append(Part.LineSegment(points[i - 1], points[i]))
        body = m.body(doc)
        yz = App.Placement(V(), App.Rotation(V(1, 1, 1), 120))
        sk = m.sketch(doc, "Sk" + tag, geometry, body, placement=yz)
        m.pad(body, sk, self.s(40), "Pad" + tag)
        body.Label = tag
        return body

    def place(self, doc):
        n = self.notch
        doc.Notch.Length, doc.Notch.Width, doc.Notch.Height = self.s(*n[3:])
        doc.Notch.Placement.Base = V(*self.s(n[0], n[1] + self.dy, n[2]))
        doc.SkA.Placement.Base = V(*self.s(0, self.dy, 0))
        if doc.getObject("Result"):
            doc.Result.Refine = self.refine

    def edgeA(self):
        y, z = self.s(self.at[0] + self.dy, self.at[1])
        return self.own(edge("line", where=lambda e: all(abs(v.Point.y - y) < 1e-4 and abs(v.Point.z - z) < 1e-4
                                                 for v in e.Vertexes)
                    and max(v.Point.x for v in e.Vertexes) > self.s(39)
                    and max(v.Point.x for v in e.Vertexes) < self.s(41)), self.lost)


_R = 0.5**0.5
BARS = {
    # a round nose, tangent to the top: the cylinder is cut across, the flat top gets another name
    "RoundNose": dict(profile=((30, 0), (30, 5), (5, 5), (5 - 5 * _R, 5 * _R, 0, 0)),
                      at=(5, 5), notch=(15, -1, -1, 6, 9, 7)),
    # a half-round slot, tangent to its two walls: the same, with a second straight edge at y = 19
    "RoundSlot": dict(profile=((0, 0), (30, 0), (30, 12), (19, 12), (19, 6), (15, 2, 11, 6), (11, 12), (0, 12)),
                      at=(11, 6), notch=(15, 10, 1, 6, 10, 7)),
    # a quarter of a cylinder, between two planes through its axis: the flat bottom is cut across, the cylinder
    # gets another name; its other straight edge is at (0, 15)
    "Quarter": dict(profile=((0, 0), (15, 0), (15 * _R, 15 * _R, 0, 15)),
                    at=(15, 0), notch=(15, -1, -1, 6, 17, 2)),
    # half a cylinder: both its straight edges lie between the same two faces
    "Half": dict(profile=((15, 0), (0, 15, -15, 0)),
                 at=(-15, 0), notch=(15, -16, -1, 6, 32, 2)),
}
for _name, _bar in BARS.items():
    _corner = (-1,) + _bar["notch"][1:]
    _make(_Ruled, "Orphan%sMidToCorner" % _name, "A straight edge beside a round face: " + _name,
          edit=_edit(notch=_corner), lost=_name == "Half", **_bar)
# The bar moves in the same edit so that the cylinder's other straight edge comes to lie where the picked one was
for _name, _dy in (("RoundSlot", -8), ("Half", -30)):
    _bar = BARS[_name]
    _make(_Ruled, "Orphan%sOtherEdgeInPlace" % _name, "The round face's other edge takes the old place: " + _name,
          edit=_edit(notch=(-1,) + _bar["notch"][1:], dy=_dy), lost=True, **_bar)


class _OneEdgeLeft(_Ruled):
    """Half a cylinder of which a second box cuts one side away, so that one straight edge is left between its two
    faces and no twin is on record. The edit cuts the other side away instead and moves the bar, so that the
    cylinder's other straight edge lies exactly where the picked one was. A cutout through the bar's end keeps the
    flat's name. A second one, in the cylinder alone, is trimmed by the box before or after, so that the cylinder
    gets another name."""

    abstract = True
    profile = BARS["Half"]["profile"]
    at = BARS["Half"]["at"]
    notch = BARS["Half"]["notch"]
    turned = None  # "body" or "sketches": what the edit turns by 180 degrees

    def slab(self, doc, tag, kind, x):
        body = super().slab(doc, tag, kind, x)
        if kind == "R":
            through = m.sketch(doc, "SkThrough", m.rectangle(*self.s(35, -3, 41, 3)), body, z=self.s(20))
            m.pocket(body, through, self.s(25), "Through")
            blind = m.sketch(doc, "SkBlind", m.rectangle(*self.s(-1, -8, 5, -4)), body, z=self.s(20))
            m.pocket(body, blind, self.s(10), "Blind")
        return body

    def place(self, doc):
        if not doc.getObject("Side"):
            m.box(doc, "Side", (1, 1, 1))
            # both ends of the bar are trimmed before and after, so that none of their edges names a face
            ends = [m.box(doc, name, self.s(length, 120, 22), at=self.s(x, -60, -1))
                    for name, x, length in (("EndA", -1, 2), ("EndB", 38, 3))]
            tool = doc.addObject("Part::MultiFuse", "Tool")
            tool.Shapes, tool.Refine = [doc.Notch, doc.Side] + ends, False
            doc.Result.Tool = tool
        super().place(doc)
        n = self.side
        doc.Side.Length, doc.Side.Width, doc.Side.Height = self.s(*n[3:])
        doc.Side.Placement.Base = V(*self.s(n[0], n[1] + self.dy, n[2]))
        doc.SkThrough.Placement.Base = doc.SkBlind.Placement.Base = V(*self.s(0, self.dy, 20))
        # half a turn about the flat's normal, through the bar's middle: the other edge takes the picked one's place
        turn = App.Placement(V(*self.s(40, 0, 0)), App.Rotation(Z, 180))
        if self.turned == "body":
            doc.getObject(self.members[0]).Placement = turn
        elif self.turned == "sketches":
            for sk in (doc.SkA, doc.SkThrough, doc.SkBlind):
                sk.Placement = turn.multiply(sk.Placement)

    def edgeA(self):
        if self.stepName is not None:
            return Broken()  # the picked edge is cut away
        y, z = self.s(*self.at)
        return edge("line", where=lambda e: all(abs(v.Point.y - y) < 1e-4 and abs(v.Point.z - z) < 1e-4
                                                for v in e.Vertexes)
                    and max(v.Point.x for v in e.Vertexes) > self.s(30))


_LOW, _HIGH = (-1, -17, -1, 42, 12, 17), (-1, 5, -1, 42, 12, 17)  # what cuts the edge at y = -15, or 15, away
for _name, _at, _dy in (
    ("HalfOneEdgeOtherInPlace", (-15, 0), -30),  # the cylinder's name loses an edge
    ("HalfOneEdgeOtherInPlaceBack", (15, 0), 30),  # and gains one
    ("HalfOneEdgeOtherElsewhereBack", (15, 0), 0),
):
    _start, _end = (_HIGH, _LOW) if _at[0] < 0 else (_LOW, _HIGH)
    _make(_OneEdgeLeft, "Orphan" + _name, "One straight edge of a half cylinder for the other: " + _name,
          edit=_edit(side=_end, dy=_dy), at=_at, side=_start)
# The bar turned under the boxes, which stay: the other edge lies in the old place, and its two faces on the same
# sides as the picked edge's did. Only the turn itself tells
for _what in ("body", "sketches"):
    _make(_OneEdgeLeft, "OrphanHalfOneEdgeOtherTurnedBack" + _what.capitalize(),
          "One straight edge of a half cylinder for the other, turned by 180 degrees: the " + _what,
          edit=_edit(turned=_what), at=(15, 0), side=_LOW)


class OrphanPocket(Scenario):
    abstract = True
    area = "attachment"
    CLASSES = ("C",)
    ISSUE = "ops#1506"
    FOUND_BY = "review prorph-r1"
    TIER = "F"
    SIZE = 80
    SCALE = 7.5
    REFS = ("side_pos", "side_pos_twin", "bottom_pos", "floor")
    hw = 20.0
    depth = 5.0
    x0 = -5.0
    redrawnSketch = False

    def sidePos(self):
        return face("plane", normal=Y, through=self.s(0, self.hw, 0),
                    where=lambda f: f.CenterOfMass.x > 0)

    def sidePosTwin(self):
        return face("plane", normal=Y, through=self.s(0, self.hw, 0),
                    where=lambda f: f.CenterOfMass.x < 0)

    def bottomPos(self):
        return face("plane", normal=-Z, through=self.s(0, 0, 20),
                    where=lambda f: f.CenterOfMass.x > 0)

    def floor(self):
        expected = face("plane", normal=Z, through=self.s(0, 0, 50 - self.depth),
                        where=lambda f: f.CenterOfMass.x > 0)
        # Onshape loses the floor when the rectangle is redrawn (ops#1460, O4b)
        return OwnOrBroken(expected) if self.redrawnSketch else expected

    def box(self, doc, name, size, at):
        b = doc.addObject("Part::Box", name)
        b.Length, b.Width, b.Height = self.s(*size)
        b.Placement.Base = V(*self.s(*at))
        return b

    def rect(self):
        s = self.scale
        return (self.x0 * s, -45 * s, 45 * s, 45 * s)

    def build(self, doc):
        outer = doc.addObject("Part::Cylinder", "Outer")
        outer.Radius, outer.Height = self.s(30, 50)
        bore = doc.addObject("Part::Cylinder", "Bore")
        bore.Radius, bore.Height = self.s(20, 50)
        flange = self.box(doc, "Flange", (80, 80, 5), (-40, -40, 0))
        fu = doc.addObject("Part::Fuse", "Fu")
        fu.Base, fu.Tool = outer, flange
        tube = doc.addObject("Part::Cut", "Tube")
        tube.Base, tube.Tool = fu, bore
        self.box(doc, "Slab", (80, 2 * self.hw, 30), (-40, -self.hw, 20))
        cm = doc.addObject("Part::Common", "Cm")
        cm.Base, cm.Tool = tube, doc.Slab
        body = m.body(doc)
        body.BaseFeature = cm
        sk = m.sketch(doc, "PocketSketch", m.rectangle(*self.rect()), body, z=self.s(50))
        pk = m.pocket(body, sk, self.s(self.depth))
        doc.recompute()
        for ref, pred in (("side_pos", self.sidePos), ("side_pos_twin", self.sidePosTwin),
                          ("bottom_pos", self.bottomPos), ("floor", self.floor)):
            on = doc.addObject("Sketcher::SketchObject", "On_" + ref)
            body.addObject(on)
            on.AttachmentSupport = [(pk, self.names(pk, pred())[0])]
            on.MapMode = "FlatFace"
            self.ref(ref, on, "AttachmentSupport", pred, Attached())
        doc.recompute()

    def narrow(self, doc):
        self.hw = 19.5
        doc.Slab.Width = self.s(2 * self.hw)
        doc.Slab.Placement.Base = V(*self.s(-40, -self.hw, 20))

    def deeper(self, doc):
        self.depth = 10.0
        doc.Pocket.Length = self.s(self.depth)

    def moved(self, doc):
        self.x0 = 2.0
        m.moveRectangle(doc.PocketSketch, *self.rect())

    def redrawn(self, doc):
        self.redrawnSketch = True
        self.x0 = 2.0
        sk = doc.PocketSketch
        sk.deleteAllGeometry()
        sk.addGeometry(m.rectangle(*self.rect()), False)


class OrphanPocketMoved(OrphanPocket):
    """The pocket's rectangle starts at x = 2 (moved lines)."""

    AXES = ("M1", "E1", "X4:600")

    def edit(self, doc):
        self.moved(doc)


class OrphanPocketRedrawn(OrphanPocket):
    """The pocket's rectangle redrawn at x = 2 (new lines)."""

    AXES = ("M1", "E2", "X4:600")

    def edit(self, doc):
        self.redrawn(doc)


class OrphanPocketComposed(OrphanPocket):
    """Deeper, then moved, then narrowed."""

    AXES = ("M1", "E5", "E1", "E9", "X4:600")
    steps = ("deeper", "moved", "narrow")
