# SPDX-License-Identifier: LGPL-2.1-or-later
"""A face OCCT's boolean leaves without history (ops#1303, ops#1460, ops#1506): it keeps its edge-built
name, and its source face's name is a second name that only the solver's lookup by source reads
(ops `notes/orphan-alias-1506.md`).

A Part::Compound of three slabs A, B, C (40 x 30 x 5 at x = 0, 60, 120) is cut by a box on A: OCCT leaves
A's trimmed faces without history. Edits take a face from one piece to two and back, and take the
history away and give it back. PdPocket*: a pocket in a body whose base is the tube and slab common of
the HNY Duo's trigger; OCCT leaves base faces and the cap without history."""

import FreeCAD as App

from PartDesignTests.Scenarios.harness import (
    Attached, OwnOrBroken, Scenario, Y, Z, edge, face, vertex)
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
