"""Review mac1232-r2 (ops#1232): one PartDesign Chamfer on two holes' rims over one round, so
two cones of one chamfer and one hole sketch with different semi-angles (the class C law: the
legs follow the hole's distance from the round). Hole A's rim leaves the chamfer (its circle
deleted, or redrawn so its rim lies wholly on the round); the chamfer stays valid on hole B,
whose cone, of another slope, is within G2's wide reach of A's old cone. A's cone is gone: the
reference to it should break. Designed geometry only."""

import math

import FreeCAD as App

from PartDesignTests.Scenarios.harness import BROKEN, Attached, Scenario, edge, face, pieces
from PartDesignTests.Scenarios import models as m


class _TwoRims(Scenario):
    """A plate L x 30 padded H high; its top edge at y 0 rounded R; two through holes of radius
    2.5 from one sketch on the top: B (geometry 0) at (xB, R + dB), A (geometry 1) at
    (xA, R + dA); one Chamfer 1.5 on both holes' rim edges on the round (class C: a ruled face
    over the round and a cone on the flat for each). A point at the centre of A's cone."""

    abstract = True
    area = "dress-ups"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1232"
    FOUND_BY = "review mac1232-r2"
    TIER = "F"
    SIZE = 400
    SCALE = 1.5
    REFS = ("cone_point",)
    L, R, H, rh, w = 400.0, 3.0, 6.0, 2.5, 1.5
    xA, dA = 200.0, 1.5
    xB, dB = 191.0, 0.5
    gone = False

    def centre(self, x, d):
        return App.Vector(*self.s(x, self.R + d), 0)

    def rimOnRound(self, *cs):
        """The rim edges on the round of the holes at the centres `cs`"""
        R, rh, top = self.s(self.R, self.rh, self.H)

        def test(e):
            a, b = e.ParameterRange
            pts = [e.valueAt(a + (b - a) * k / 8) for k in range(9)]
            if not any(all(abs(math.hypot(p.x - c.x, p.y - c.y) - rh) <= 1e-6 * max(1, R)
                           for p in pts) for c in cs):
                return False
            return all(p.z < top - 1e-6 * R for p in pts[1:-1]) and min(p.z for p in pts) > top - R

        return edge(where=test)

    def coneA(self):
        """A's cone: a conical face whose apex lies on A's axis"""
        if self.gone:
            return BROKEN
        c = self.centre(self.xA, self.dA)

        def test(f):
            if type(f.Surface).__name__ != "Cone":
                return False
            apex = f.Surface.Apex
            return math.hypot(apex.x - c.x, apex.y - c.y) < 1e-6 * max(1, self.s(self.L))

        return face(where=test)

    def build(self, doc):
        body = m.body(doc)
        pad = m.pad(body, m.sketch(doc, "Profile", m.rectangle(0, 0, *self.s(self.L, 30)), body),
                    self.s(self.H))
        doc.recompute()
        top = edge("line", direction=(1, 0, 0), through=(0, 0, self.s(self.H)))
        rnd = body.newObject("PartDesign::Fillet", "Round")
        rnd.Base = (pad, self.names(pad, top))
        rnd.Radius = self.s(self.R)
        doc.recompute()
        b, a = self.centre(self.xB, self.dB), self.centre(self.xA, self.dA)
        hole = m.sketch(doc, "HoleSketch", [m.circle(b.x, b.y, self.s(self.rh)),
                                            m.circle(a.x, a.y, self.s(self.rh))], body,
                        z=self.s(self.H))
        pocket = m.pocketThroughAll(body, hole, "Hole")
        doc.recompute()
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (pocket, pieces(self.rimOnRound(b, a)).select(pocket.Shape))
        chamfer.Size = self.s(self.w)
        doc.recompute()
        point = body.newObject("PartDesign::Point", "ConePoint")
        point.AttachmentSupport = [(chamfer, self.names(chamfer, self.coneA()))]
        point.MapMode = "CenterOfMass"
        body.Tip = chamfer
        doc.recompute()
        self.ref("cone_point", doc.ConePoint, "AttachmentSupport", self.coneA, Attached())


class TwoRimsADeleted(_TwoRims):
    """A's circle deleted: A's cone is gone (BROKEN); the chamfer keeps B's rim. B's cone (d 0.5,
    another slope than A's at d 1.5) lies about 9 from A's old cone, alone in the wide reach."""

    def edit(self, doc):
        self.gone = True
        doc.HoleSketch.delGeometry(1)


class TwoRimsADeletedEqual(TwoRimsADeleted):
    """Control (integration's path): B at A's distance from the round (d 1.5), so B's cone has
    A's slope and tier 2 keeps it."""

    dB = 1.5


class TwoRimsAOntoRound(_TwoRims):
    """R 8 on a plate 12 high, A at d 0.5 and B at d 1.5. A's circle deleted and redrawn at d -3.5
    (y 4.5): its rim lies wholly on the round, A's cone is gone (BROKEN)."""

    R, H = 8.0, 12.0
    xA, dA = 200.0, 0.5
    xB, dB = 191.0, 1.5

    def edit(self, doc):
        self.gone = True
        self.dA = -3.5
        c = self.centre(self.xA, self.dA)
        doc.HoleSketch.delGeometry(1)
        doc.HoleSketch.addGeometry(m.circle(c.x, c.y, self.s(self.rh)), False)
