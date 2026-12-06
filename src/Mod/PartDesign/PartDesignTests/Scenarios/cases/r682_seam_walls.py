# Review pr682-r1w (fork PR 682, the refine lane, ops#1334): seam-split and notched walls as they
# reach naming. Designed models only; expectations are geometric on the edited model.
import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    Attached,
    Filleted,
    Scenario,
    edge,
    face,
    pieces,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


def wallOf(kind, radius=None):
    """Every face of the wall: a cylinder of `radius`, or any cone"""

    def test(f):
        s = f.Surface
        if kind == "cylinder":
            return isinstance(s, Part.Cylinder) and abs(s.Radius - radius) < 1e-6 * max(1, radius)
        return isinstance(s, Part.Cone)

    return pieces(face(where=test))


def comPoint(body, name, feature, names):
    point = body.newObject("PartDesign::Point", name)
    point.AttachmentSupport = [(feature, n) for n in names]
    point.MapMode = "CenterOfMass"
    return point


class _SplitWallHole(Scenario):
    """A pad of a circle drawn as two half arcs (the wall in two faces split at x = +-R), Refine
    on; a refined pocket through all along X of a round hole, crossing both split lines. A datum
    point at the centre of mass of the wall's faces, and a fillet on the wall's top rim. Steps:
    the pad lower, then the hole moved (or redrawn) and bigger."""

    abstract = True
    area = "refine"
    CLASSES = ("R",)
    ISSUE = "ops#1334"
    FOUND_BY = "review pr682-r1w"
    TIER = "F"
    SIZE = 60
    REFS = ("wall", "rim")
    steps = ("lower", "rehole")
    R, H, hz, hr = 25.0, 60.0, 30.0, 5.0
    redraw = False

    def wall(self):
        return wallOf("cylinder", self.s(self.R))

    def rimEdges(self):
        return pieces(edge(curve="circle", center=self.s(0, 0, self.H), radius=self.s(self.R)))

    def build(self, doc):
        body = m.body(doc)
        R = self.s(self.R)
        arcs = [
            Part.ArcOfCircle(Part.Circle(V(), V(0, 0, 1), R), 0, math.pi),
            Part.ArcOfCircle(Part.Circle(V(), V(0, 0, 1), R), math.pi, 2 * math.pi),
        ]
        profile = m.sketch(doc, "Profile", arcs, body)
        self.pad = m.pad(body, profile, self.s(self.H))
        self.pad.Refine = True
        yz = App.Placement(V(), App.Rotation(V(1, 1, 1), 120))
        self.hole = m.sketch(doc, "Hole", [m.circle(0, self.s(self.hz), self.s(self.hr))], body,
                             placement=yz)
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = self.hole
        pocket.Type = "ThroughAll"
        pocket.Midplane = True
        pocket.Refine = True
        doc.recompute()
        point = comPoint(body, "WallCentre", pocket, self.wall().select(pocket.Shape))
        self.ref("wall", point, "AttachmentSupport", self.wall, Attached())
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pocket, self.rimEdges().select(pocket.Shape))
        fillet.Radius = self.s(1.5)
        fillet.Refine = True
        doc.recompute()
        self.ref("rim", fillet, "Base", self.rimEdges, Filleted(self.s(1.5)))

    def lower(self, doc):
        self.pad.Length = self.s(50)
        self.H = 50.0

    def rehole(self, doc):
        self.hz, self.hr = 20.0, 6.5
        circle = m.circle(0, self.s(self.hz), self.s(self.hr))
        if self.redraw:
            self.hole.delGeometry(0)
            self.hole.addGeometry(circle, False)
        else:
            geometry = self.hole.Geometry
            geometry[0].Center = circle.Center
            geometry[0].Radius = circle.Radius
            self.hole.Geometry = geometry


class R682SplitWallHoleMoved(_SplitWallHole):
    """The hole's circle moved down and made bigger (it keeps its geometry ID)."""

    AXES = ("M1", "E5", "X4:60")


class R682SplitWallHoleRedrawn(_SplitWallHole):
    """The hole's circle deleted and drawn again lower and bigger."""

    AXES = ("M1", "E2", "X4:60")
    redraw = True


class _NotchedBand(Scenario):
    """A wall (a padded circle, or a revolved frustum) with a V groove through all whose apex
    line touches the top circle at one point, turned 135 degrees off the wall's seam, all refined:
    the wall is a band notched up to its circle (PR 682 keeps it in two faces, integration merged
    it). A datum point at the centre of mass of the wall's faces; a fillet on the bottom rim.
    Steps: the apex lowered (the notch no longer touches the top circle: one face on both), then
    back up."""

    abstract = True
    area = "refine"
    CLASSES = ("R", "T")
    ISSUE = "ops#1334"
    FOUND_BY = "review pr682-r1w"
    TIER = "F"
    SIZE = 60
    REFS = ("wall", "foot")
    steps = ("lower", "back")
    R, Rtop, H, k = 20.0, 20.0, 30.0, 0.25
    angle = 135.0
    apex = 30.0
    kind = "cylinder"

    def wall(self):
        return wallOf(self.kind, self.s(self.R))

    def footEdges(self):
        return pieces(edge(curve="circle", center=self.s(0, 0, 0), radius=self.s(self.R)))

    def triangle(self):
        a = self.apex
        depth = a + 10.0
        return [
            self.s(self.Rtop, a),
            self.s(self.Rtop - self.k * depth, -10.0),
            self.s(self.Rtop + self.k * depth, -10.0),
        ]

    def build(self, doc):
        body = m.body(doc)
        if self.kind == "cylinder":
            profile = m.sketch(doc, "Profile", [m.circle(0, 0, self.s(self.R))], body)
            base = m.pad(body, profile, self.s(self.H))
        else:
            xz = App.Placement(V(), App.Rotation(V(1, 0, 0), 90))
            profile = m.sketch(
                doc, "Profile",
                m.polygon([self.s(0, 0), self.s(self.R, 0), self.s(self.Rtop, self.H), self.s(0, self.H)]),
                body, placement=xz)
            base = body.newObject("PartDesign::Revolution", "Revolution")
            base.Profile = profile
            base.ReferenceAxis = (profile, ["V_Axis"])
            base.Angle = 360
        base.Refine = True
        turned = App.Rotation(V(0, 0, 1), self.angle).multiply(App.Rotation(V(1, 0, 0), 90))
        self.notch = m.sketch(doc, "Notch", m.polygon(self.triangle()), body,
                              placement=App.Placement(V(), turned))
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = self.notch
        pocket.Type = "ThroughAll"
        pocket.Midplane = True
        pocket.Refine = True
        doc.recompute()
        point = comPoint(body, "WallCentre", pocket, self.wall().select(pocket.Shape))
        self.ref("wall", point, "AttachmentSupport", self.wall, Attached())
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pocket, self.footEdges().select(pocket.Shape))
        fillet.Radius = self.s(1.0)
        fillet.Refine = True
        doc.recompute()
        self.ref("foot", fillet, "Base", self.footEdges)

    def moveApex(self, a):
        self.apex = a
        p, q, r = self.triangle()
        m.setLines(self.notch, {0: (p, q), 1: (q, r), 2: (r, p)})

    def lower(self, doc):
        self.moveApex(26.0)

    def back(self, doc):
        self.moveApex(30.0)


class R682NotchedBandCylinder(_NotchedBand):
    """The padded cylinder r 20, 30 high, its groove at 135 degrees."""

    AXES = ("M2", "E5", "X4:60")


class R682NotchedBandCone(_NotchedBand):
    """A revolved frustum r 20 at the foot to r 16 at the top, 30 high, its groove at 135
    degrees."""

    AXES = ("M2", "E5", "X4:60")
    kind = "cone"
    Rtop = 16.0
