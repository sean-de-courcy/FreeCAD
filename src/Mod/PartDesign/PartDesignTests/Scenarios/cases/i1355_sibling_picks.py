"""ops#1355: after a deletion, G2 / structure picks a sibling element of the same source (found by
the ops#1232 reviews mac1232-r1 and mac1232-r3). Three cases, each one referenced element whose
source is deleted while a sibling of the same source (same sketch, same feature) survives nearby:
a chamfer's ruled face, a Revolution's cone, a tapered pocket's cone.

Onshape (oracle RB307, the ops repo's notes/onshape-facts.md; ops#1355 rows 1-3): a face made by
the deleted entity's own feature goes missing (rows 2 and 3, and row 1's hole wall): BROKEN. A face
a later dress-up (the Chamfer) generated from the gone edge moves silently to the sibling's matching
face (row 1's ruled face): the sibling's face is the expectation there. The chamfer's own edge
query keeps B's edge alone, silently. Designed geometry only."""

import math

import FreeCAD as App

from PartDesignTests.Scenarios.harness import BROKEN, Attached, Chamfered, Scenario, edge, face, pieces
from PartDesignTests.Scenarios import models as m

XZ = App.Placement(App.Vector(0, 0, 0), App.Rotation(App.Vector(1, 0, 0), 90))


# 1. A chamfer's ruled face (review mac1232-r3)


class _TwoRimsRuled(Scenario):
    """A plate 400 x 30 padded 6; top edge at y 0 rounded R 3; holes radius 2.5 from one sketch:
    B (geometry 0) at (191, R + 0.5), A (geometry 1) at (200, R + 1.5); one Chamfer 1.5 on both
    rims' edges on the round. A point at the centre of A's ruled face; chamfer_rim the Base."""

    abstract = True
    area = "dress-ups"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1355"
    FOUND_BY = "review mac1232-r3"
    TIER = "F"
    SIZE = 400
    SCALE = 1.5
    REFS = ("chamfer_rim", "ruled_point")
    L, R, H, rh, w = 400.0, 3.0, 6.0, 2.5, 1.5
    xA, dA = 200.0, 1.5
    xB, dB = 191.0, 0.5
    gone = False

    def centre(self, x, d):
        return App.Vector(*self.s(x, self.R + d), 0)

    def centres(self):
        cs = [self.centre(self.xB, self.dB)]
        if not self.gone:
            cs.append(self.centre(self.xA, self.dA))
        return cs

    def rimOnRound(self, *cs):
        R, rh, top = self.s(self.R, self.rh, self.H)

        def test(e):
            a, b = e.ParameterRange
            pts = [e.valueAt(a + (b - a) * k / 8) for k in range(9)]
            if not any(all(abs(math.hypot(p.x - c.x, p.y - c.y) - rh) <= 1e-6 * max(1, R)
                           for p in pts) for c in cs):
                return False
            return all(p.z < top - 1e-6 * R for p in pts[1:-1]) and min(p.z for p in pts) > top - R

        return edge(where=test)

    def ruledA(self):
        """A's ruled face; once A is gone, B's (Onshape follows the chamfer's remaining input)"""
        c = self.centre(self.xB, self.dB) if self.gone else self.centre(self.xA, self.dA)
        lim = self.s(self.rh + self.w + 0.5)

        def test(f):
            if type(f.Surface).__name__ != "BSplineSurface":
                return False
            p = f.CenterOfMass
            return math.hypot(p.x - c.x, p.y - c.y) < lim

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
        point = body.newObject("PartDesign::Point", "RuledPoint")
        point.AttachmentSupport = [(chamfer, self.names(chamfer, self.ruledA()))]
        point.MapMode = "CenterOfMass"
        body.Tip = chamfer
        doc.recompute()
        self.ref("chamfer_rim", chamfer, "Base",
                 lambda: pieces(self.rimOnRound(*self.centres())), Chamfered(self.s(self.w)))
        self.ref("ruled_point", doc.RuledPoint, "AttachmentSupport", self.ruledA, Attached())


class TwoRimsRuledADeleted(_TwoRimsRuled):
    """A's circle deleted: A's ruled face and rim are gone; B's (d 0.5), the sibling of the same
    chamfer and sketch, lie 9 away. Oracle row 1: the point follows B's ruled face, and the
    chamfer keeps B's rim."""

    def edit(self, doc):
        self.gone = True
        doc.HoleSketch.delGeometry(1)


class TwoRimsRuledADeletedNear(TwoRimsRuledADeleted):
    """As TwoRimsRuledADeleted on a plate 1500 long: B's ruled face, 9 away, lies within tier 3's
    reach (1% of the model's diagonal), not only G2's."""

    SIZE = 1500
    SCALE = 0.4
    L = 1500.0


class TwoRimsWallADeleted(_TwoRimsRuled):
    """A point at the centre of A's hole wall (the pocket's cylinder, in the Chamfer's shape); A's
    circle deleted: the wall is gone with its own feature's entity (BROKEN), B's 9 away. Oracle
    row 1's control (an offset surface on A's hole wall: ERROR)."""

    REFS = ("chamfer_rim", "ruled_point", "wall_point")

    def wallA(self):
        if self.gone:
            return BROKEN
        c = self.centre(self.xA, self.dA)

        def test(f):
            if type(f.Surface).__name__ != "Cylinder":
                return False
            p = f.CenterOfMass
            return math.hypot(p.x - c.x, p.y - c.y) < self.s(0.5)

        return face(where=test)

    def build(self, doc):
        super().build(doc)
        point = doc.getObject("Body").newObject("PartDesign::Point", "WallPoint")
        point.AttachmentSupport = [(doc.Chamfer, self.names(doc.Chamfer, self.wallA()))]
        point.MapMode = "CenterOfMass"
        doc.Body.Tip = doc.Chamfer
        doc.recompute()
        self.ref("wall_point", point, "AttachmentSupport", self.wallA, Attached())

    def edit(self, doc):
        self.gone = True
        doc.HoleSketch.delGeometry(1)


class TwoRimsRuledARedrawn(_TwoRimsRuled):
    """Control: A's circle deleted and redrawn 1 nearer the round (d 1.5 -> 0.5), B's twin
    distance: A's ruled face and rim are A's own (a new sketch entity), B's shape 9 away."""

    def edit(self, doc):
        self.dA = 0.5
        c = self.centre(self.xA, self.dA)
        doc.HoleSketch.delGeometry(1)
        doc.HoleSketch.addGeometry(m.circle(c.x, c.y, self.s(self.rh)), False)


# 2. A Revolution's cone (review mac1232-r1)


class _RevCones(Scenario):
    """A profile in XZ revolved 360 degrees about the sketch's V axis (global z): (0,0) (40,0)
    (40,2), line A to (38,4), (38,5), line B to (40 - bx, 6), (0,6), closed. Cone A has semi-angle
    45 degrees. A point at the centre of cone A."""

    abstract = True
    area = "sketch-based"
    CLASSES = ("none",)
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1355"
    FOUND_BY = "review mac1232-r1"
    TIER = "F"
    SIZE = 80
    SCALE = 7.5
    REFS = ("cone_point",)
    bx = 3.0
    aTop = (38.0, 4.0)
    gone = False

    def points(self):
        return [(0, 0), (40, 0), (40, 2), (38, 4), (38, 5), (38 - self.bx, 6), (0, 6)]

    def coneBetween(self, z0, z1):
        lo, hi = self.s(z0, z1)

        def test(f):
            if type(f.Surface).__name__ != "Cone":
                return False
            b = f.BoundBox
            return abs(b.ZMin - lo) < 1e-6 * max(1, hi) and abs(b.ZMax - hi) < 1e-6 * max(1, hi)

        return face(where=test)

    def expectA(self):
        return BROKEN if self.gone else self.coneBetween(2, self.aTop[1])

    def build(self, doc):
        body = m.body(doc)
        pts = [self.s(*p) for p in self.points()]
        profile = m.sketch(doc, "Prof", m.polygon(pts), body, placement=XZ)
        rev = body.newObject("PartDesign::Revolution", "Rev")
        rev.Profile = profile
        rev.ReferenceAxis = (profile, ["V_Axis"])
        rev.Angle = 360
        doc.recompute()
        point = body.newObject("PartDesign::Point", "ConePoint")
        point.AttachmentSupport = [(rev, self.names(rev, self.expectA()))]
        point.MapMode = "CenterOfMass"
        body.Tip = rev
        doc.recompute()
        self.ref("cone_point", doc.ConePoint, "AttachmentSupport", self.expectA, Attached())

    def replaceLineA(self, doc, new):
        """Line A (geometry 2, (40,2)-(38,4)) deleted and the lines `new` (unscaled) added."""
        sk = doc.Prof
        sk.delGeometry(2)
        sk.addGeometry(m.polyline([self.s(*p) for p in new]), False)

    def edit(self, doc):
        """Line A replaced by a step (40,2) (40,4) (38,4): cone A is gone (BROKEN)."""
        self.gone = True
        self.replaceLineA(doc, [(40, 2), (40, 4), (38, 4)])


class RevConeSteppedTwin(_RevCones):
    """Line B (38,5) to (36,7), the profile's top at 7: cone B, the sibling of the same sketch and
    Revolution, has A's semi-angle (45 degrees) and about A's area. Oracle row 2."""

    def points(self):
        return [(0, 0), (40, 0), (40, 2), (38, 4), (38, 5), (36, 7), (0, 7)]


class RevConeTwinResloped(RevConeSteppedTwin):
    """Control: as RevConeSteppedTwin, line A redrawn (40,2) to (38,3.2) then up to (38,4): the
    new cone (a new sketch entity, another semi-angle) is A's own, the pick (guessed)."""

    def edit(self, doc):
        self.aTop = (38.0, 3.2)
        self.replaceLineA(doc, [(40, 2), (38, 3.2), (38, 4)])


# 3. A tapered pocket's cone (review mac1232-r1)


class _TaperPair(Scenario):
    """A plate 100 x 30 padded 10 high; one sketch on z 10 with circles of radius 2 at A (20, 15)
    and B (24.5, 15); one Pocket 6 deep with TaperAngle 10; a PartDesign point at the centre of
    A's cone."""

    abstract = True
    area = "sketch-based"
    MULTI = True
    CLASSES = ("none",)
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1355"
    FOUND_BY = "review mac1232-r1"
    TIER = "F"
    SIZE = 100
    SCALE = 6
    REFS = ("cone_point",)
    r = 2.0
    xA, xB, y = 20.0, 24.5, 15.0
    taper = 10.0
    gone = False

    def coneAt(self, x):
        cx, cy, lim = *self.s(x, self.y), self.s(self.r * 0.9)

        def test(f):
            if type(f.Surface).__name__ != "Cone":
                return False
            p = f.CenterOfMass
            return math.hypot(p.x - cx, p.y - cy) < lim

        return face(where=test)

    def expectA(self):
        return BROKEN if self.gone else self.coneAt(self.xA)

    L = 100.0

    def build(self, doc):
        body = m.body(doc)
        m.pad(body, m.sketch(doc, "Profile", m.rectangle(0, 0, *self.s(self.L, 30)), body),
              self.s(10))
        doc.recompute()
        sk = m.sketch(doc, "HoleSketch",
                      [m.circle(*self.s(self.xA, self.y, self.r)),
                       m.circle(*self.s(self.xB, self.y, self.r))], body, z=self.s(10))
        pocket = m.pocket(body, sk, self.s(6), "Hole")
        pocket.TaperAngle = self.taper
        doc.recompute()
        point = body.newObject("PartDesign::Point", "ConePoint")
        point.AttachmentSupport = [(pocket, self.names(pocket, self.coneAt(self.xA)))]
        point.MapMode = "CenterOfMass"
        body.Tip = pocket
        doc.recompute()
        self.ref("cone_point", doc.ConePoint, "AttachmentSupport", self.expectA, Attached())


class TaperDeleteAKeep(_TaperPair):
    """A's circle deleted, the taper kept: A's cone is gone (BROKEN); B's cone, the sibling of the
    same sketch and pocket with the saved semi-angle, sits 4.5 from the saved place. Oracle row 3."""

    def edit(self, doc):
        self.gone = True
        doc.HoleSketch.delGeometry(0)


class TaperDeleteAKeepNear(TaperDeleteAKeep):
    """As TaperDeleteAKeep on a plate 1000 long: B's cone, 4.5 away, lies within tier 3's reach
    (1% of the model's diagonal)."""

    SIZE = 1000
    SCALE = 0.6
    L = 1000.0


class TaperRedrawAFarKeep(_TaperPair):
    """Control: A's circle deleted and redrawn at x 10 (10 from its old place, B's cone 4.5 from
    it), the taper kept: the redrawn hole's cone (a new sketch entity) is the user's pick, or a
    break; never B's."""

    def edit(self, doc):
        sk = doc.HoleSketch
        sk.delGeometry(0)
        self.xA = 10.0
        sk.addGeometry(m.circle(*self.s(self.xA, self.y, self.r)), False)
