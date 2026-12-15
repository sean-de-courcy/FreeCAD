"""Review prpre-1428-r1 (ops#1428): refine fuses a whole circle left in pieces on a face it merged.
A Pad of a circle drawn as two arcs (Refine on) has a wall of two cylinder faces, which refine
merges; its top and bottom rims were two arcs each and are now one circle each. These cases aim at
references to such a rim, or to a vertex between its pieces, across edits that split the rim again
(a notch), make it whole again, turn where its pieces meet, or delete a twin. Designed geometry
only; every expectation is geometric on the edited model."""

import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    Attached,
    Filleted,
    Scenario,
    edge,
    pieces,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


def arc(cx, cy, r, a0, a1):
    return Part.ArcOfCircle(
        Part.Circle(V(cx, cy, 0), V(0, 0, 1), r), math.radians(a0), math.radians(a1)
    )


def twoArcs(cx, cy, r, a0=0.0):
    """A whole circle drawn as two arcs: geometry 0 on a0..a0+180, geometry 1 on a0+180..a0+360"""
    return [arc(cx, cy, r, a0, a0 + 180), arc(cx, cy, r, a0 + 180 - 360, a0)]


class _TwoArcPad(Scenario):
    """The circle r 5 about the origin drawn as two arcs (0..180, 180..360 degrees), padded 10
    high with Refine on (or `refine`)."""

    abstract = True
    area = "refine"
    CLASSES = ("A", "D")
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1428"
    FOUND_BY = "review prpre-1428-r1"
    TIER = "F"
    SIZE = 10
    SCALE = 60.0
    r, h = 5.0, 10.0
    refine = True

    def at(self, degrees, z=None):
        a = math.radians(degrees)
        r = self.s(self.r)
        return V(r * math.cos(a), r * math.sin(a), self.s(self.h) if z is None else z)

    def topRim(self):
        return edge(center=(0, 0, self.s(self.h)), radius=self.s(self.r))

    def pad(self, doc):
        body = m.body(doc)
        profile = m.sketch(doc, "Profile", twoArcs(0, 0, self.s(self.r)), body)
        pad = m.pad(body, profile, self.s(self.h))
        pad.Refine = self.refine
        doc.recompute()
        return body, pad


class FusedRimFilletNotchThenFill(_TwoArcPad):
    """A Fillet r 0.5 on the top rim (one fused circle; on integration its two arcs). `notch`:
    arc 0 ends at 80 degrees (its geometry ID kept), lines go in to r 3 and out at 100 with a
    floor arc r 3 between them, and a new arc runs 100..180: the rim is three arcs of r 5 (open,
    so not fused), and the fillet should take all three (the split rim, as SplitCircleNotch
    expects of a whole circle), never the floor. `fill`: the notch's geometries deleted and arc 0
    on 0..180 again: the rim is whole again and the fillet takes it."""

    MULTI = True
    REFS = ("fillet_rim",)
    radius = 0.5

    def rim(self):
        return pieces(self.topRim())

    def build(self, doc):
        body, pad = self.pad(doc)
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, self.rim().select(pad.Shape))
        fillet.Radius = self.s(self.radius)
        doc.recompute()
        self.ref("fillet_rim", fillet, "Base", self.rim, Filleted(self.s(self.radius)))

    steps = ("notch", "fill")

    def notch(self, doc):
        s = doc.Profile
        r, f = self.s(self.r), self.s(3.0)
        geometry = s.Geometry
        geometry[0].setParameterRange(0, math.radians(80))
        s.Geometry = geometry
        p = lambda rad, deg: V(
            rad * math.cos(math.radians(deg)), rad * math.sin(math.radians(deg)), 0
        )
        s.addGeometry(
            [
                Part.LineSegment(p(r, 80), p(f, 80)),
                arc(0, 0, f, 80, 100),
                Part.LineSegment(p(f, 100), p(r, 100)),
                arc(0, 0, r, 100, 180),
            ],
            False,
        )

    def fill(self, doc):
        s = doc.Profile
        for geoId in reversed(range(2, s.GeometryCount)):
            s.delGeometry(geoId)
        geometry = s.Geometry
        geometry[0].setParameterRange(0, math.pi)
        s.Geometry = geometry


class FusedRimSketchTurned(_TwoArcPad):
    """A sketch attached Concentric to the top rim at 270 degrees (the fused circle; on
    integration arc 1's piece). `turn`: the arcs meet at 40 and 220 degrees (both keep their
    geometry IDs; 270 stays on arc 1). `longer`: the pad 15 high. The sketch follows the rim."""

    REFS = ("concentric",)

    def rim(self):
        return edge(center=(0, 0, self.s(self.h)), radius=self.s(self.r), contains=self.at(270))

    def build(self, doc):
        body, pad = self.pad(doc)
        sketch = body.newObject("Sketcher::SketchObject", "OnRim")
        sketch.AttachmentSupport = [(pad, self.names(pad, self.rim()))]
        sketch.MapMode = "Concentric"
        doc.recompute()
        self.ref("concentric", sketch, "AttachmentSupport", self.rim, Attached())

    steps = ("turn", "longer")

    def turn(self, doc):
        s = doc.Profile
        geometry = s.Geometry
        geometry[0].setParameterRange(math.radians(40), math.radians(220))
        geometry[1].setParameterRange(math.radians(-140), math.radians(40))
        s.Geometry = geometry

    def longer(self, doc):
        self.h = 15.0
        doc.Pad.Length = self.s(self.h)


class FusedRimTwinDeleted(Scenario):
    """Two bosses r 5 at x -15 and +15, each a circle drawn as two arcs in one sketch (A:
    geometries 0, 1; B: 2, 3), padded 10 high, Refine on: each top rim is one fused circle (on
    integration two arcs). A fillet r 0.5 on B's top rim. The edit deletes A's arcs: B's arcs are
    renumbered 0, 1 and keep their geometry IDs; the fillet stays on B's rim."""

    area = "refine"
    MULTI = True
    CLASSES = ("A", "D")
    AXES = ("M1", "E3", "X4:600")
    ISSUE = "ops#1428"
    FOUND_BY = "review prpre-1428-r1"
    TIER = "F"
    SIZE = 40
    SCALE = 15.0
    REFS = ("fillet_b",)
    r, h, radius = 5.0, 10.0, 0.5

    def rimB(self):
        return pieces(edge(center=(self.s(15.0), 0, self.s(self.h)), radius=self.s(self.r)))

    def build(self, doc):
        body = m.body(doc)
        profile = m.sketch(
            doc,
            "Profile",
            twoArcs(-self.s(15.0), 0, self.s(self.r)) + twoArcs(self.s(15.0), 0, self.s(self.r)),
            body,
        )
        pad = m.pad(body, profile, self.s(self.h))
        pad.Refine = True
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, self.rimB().select(pad.Shape))
        fillet.Radius = self.s(self.radius)
        doc.recompute()
        self.ref("fillet_b", fillet, "Base", self.rimB, Filleted(self.s(self.radius)))

    def edit(self, doc):
        doc.Profile.delGeometry(1)
        doc.Profile.delGeometry(0)
