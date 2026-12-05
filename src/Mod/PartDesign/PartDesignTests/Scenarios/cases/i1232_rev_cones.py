"""Review mac1232-r1 (ops#1232): a Revolution of one profile with two slanted lines, so two
cones of one sketch and one maker with different semi-angles on one axis. The edit replaces the
referenced cone's line (a step: the cone is gone) or redraws it with another slope. Designed
geometry only."""

import FreeCAD as App

from PartDesignTests.Scenarios.harness import BROKEN, Attached, Scenario, face
from PartDesignTests.Scenarios import models as m

XZ = App.Placement(App.Vector(0, 0, 0), App.Rotation(App.Vector(1, 0, 0), 90))


class _RevCones(Scenario):
    """A profile in XZ revolved 360 degrees about the sketch's V axis (global z): (0,0) (40,0)
    (40,2), line A to (38,4), (38,5), line B to (40 - bx, 6), (0,6), closed. Cone A has semi-angle
    45 degrees; cone B atan(bx) (71.6 degrees at bx 3, 45 at bx 1). A point at the centre of
    cone A."""

    abstract = True
    area = "sketch-based"
    CLASSES = ("none",)
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1232"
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
        """Line A (geometry 2, (40,2)-(38,4)) deleted and the lines `new` (scaled points) added."""
        sk = doc.Prof
        sk.delGeometry(2)
        sk.addGeometry(m.polyline([self.s(*p) for p in new]), False)


class RevConeStepped(_RevCones):
    """Line A replaced by a step (40,2) (40,4) (38,4): cone A is gone (BROKEN); cone B, another
    semi-angle, about 2.5 from the saved centre."""

    def edit(self, doc):
        self.gone = True
        self.replaceLineA(doc, [(40, 2), (40, 4), (38, 4)])


class RevConeSteppedEqual(RevConeStepped):
    """Control (integration's path): cone B at A's semi-angle (bx 1)."""

    bx = 1.0


class RevConeResloped(_RevCones):
    """Line A redrawn (40,2) to (38,3.2) then up to (38,4): cone A's semi-angle changes, its
    centre moves little; the new cone would be the pick, but cone B lies within G2's reach,
    so the reference breaks (loud; the semi-angle is left out only for a chamfer's cone)."""

    def edit(self, doc):
        self.aTop = (38.0, 3.2)
        self.replaceLineA(doc, [(40, 2), (38, 3.2), (38, 4)])

