"""ops#1232 (found by the review of the ops#1051 class C branch): references on a chamfer along a
hole's rim over a round, after the hole's circle is deleted and redrawn nearer the round. Under the
class C law (Onshape's two constant ranges) the chamfer's cone keeps its place but its legs change
with the hole's distance from the round. Designed geometry only."""

import math

import FreeCAD as App

from PartDesignTests.Scenarios.harness import Attached, Chamfered, Scenario, edge, face, pieces
from PartDesignTests.Scenarios import models as m


class _RimOverRound(Scenario):
    """A plate 40 x 30 padded 6 high; its top edge at y 0 rounded R 3 (a PartDesign Fillet); a
    through hole (a pocket through all from a sketch on z 6) of radius 2.5 at x 20, its axis d 1.5
    past the round (y 4.5); a PartDesign Chamfer 1.5 on the hole's rim edges on the round (class
    C: a ruled face over the round and a cone on the flat); PartDesign points at the centres of
    the cone and of the ruled face."""

    abstract = True
    area = "dress-ups"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1232"
    FOUND_BY = "review pr603-r1"
    TIER = "F"
    SIZE = 40
    SCALE = 15
    REFS = ("chamfer_rim", "cone_point", "ruled_point")
    R, rh, d, w = 3.0, 2.5, 1.5, 1.5

    def axis(self):
        return App.Vector(*self.s(20, self.R + self.d), 0)

    def rimOnRound(self):
        """The hole's rim edges on the round: every point rh from the hole's axis, on the round's
        surface (below the plate's top)"""
        R, rh, top = self.s(self.R, self.rh, 6)
        c = self.axis()

        def test(e):
            a, b = e.ParameterRange
            pts = [e.valueAt(a + (b - a) * k / 8) for k in range(9)]
            if any(abs(math.hypot(p.x - c.x, p.y - c.y) - rh) > 1e-6 * max(1, R) for p in pts):
                return False
            return all(p.z < top - 1e-6 * R for p in pts[1:-1]) and min(p.z for p in pts) > top - R

        return edge(where=test)

    def cone(self):
        return face("cone")

    def ruled(self):
        return face("bsplinesurface")

    def build(self, doc):
        body = m.body(doc)
        pad = m.pad(body, m.sketch(doc, "Profile", m.rectangle(0, 0, *self.s(40, 30)), body),
                    self.s(6))
        doc.recompute()
        top = edge("line", direction=(1, 0, 0), through=(0, 0, self.s(6)))
        rnd = body.newObject("PartDesign::Fillet", "Round")
        rnd.Base = (pad, self.names(pad, top))
        rnd.Radius = self.s(self.R)
        doc.recompute()
        c = self.axis()
        hole = m.sketch(doc, "HoleSketch", [m.circle(c.x, c.y, self.s(self.rh))], body,
                        z=self.s(6))
        pocket = m.pocketThroughAll(body, hole, "Hole")
        doc.recompute()
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (pocket, pieces(self.rimOnRound()).select(pocket.Shape))
        chamfer.Size = self.s(self.w)
        doc.recompute()
        for name, predicate in (("ConePoint", self.cone), ("RuledPoint", self.ruled)):
            point = body.newObject("PartDesign::Point", name)
            point.AttachmentSupport = [(chamfer, self.names(chamfer, predicate()))]
            point.MapMode = "CenterOfMass"
        body.Tip = chamfer
        doc.recompute()
        self.ref("chamfer_rim", chamfer, "Base", lambda: pieces(self.rimOnRound()),
                 Chamfered(self.s(self.w)))
        self.ref("cone_point", doc.ConePoint, "AttachmentSupport", self.cone, Attached())
        self.ref("ruled_point", doc.RuledPoint, "AttachmentSupport", self.ruled, Attached())


class RimOverRoundHoleRedrawn(_RimOverRound):
    """The hole's circle deleted and redrawn 1 nearer the round (d 1.5 -> 0.5): the cone's legs
    go from (0.998, 0.498) to (0.766, 0.110)."""

    def edit(self, doc):
        self.d = 0.5
        c = self.axis()
        sketch = doc.HoleSketch
        sketch.delGeometry(0)
        sketch.addGeometry(m.circle(c.x, c.y, self.s(self.rh)), False)


class RimOverRoundHoleMoved(_RimOverRound):
    """The hole's circle moved (not redrawn) 1 nearer the round (d 1.5 -> 0.5): the same edit
    of geometry as RimOverRoundHoleRedrawn, the circle keeping its sketch identity. Onshape
    (RB302, ops#1232) keeps every reference and follows the cone (26.5 -> 8.1 deg)."""

    def edit(self, doc):
        self.d = 0.5
        doc.HoleSketch.moveGeometry(0, 3, self.axis())
