# Review pr682-r1w (fork PR 682, the refine lane, ops#1334): surfaces of revolution and sphere
# lunes that refine now merges, as they reach naming. Designed models only.
import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import Attached, Scenario, face, pieces
from PartDesignTests.Scenarios import models as m

V = App.Vector
XZ = App.Placement(V(), App.Rotation(V(1, 0, 0), 90))


def comPoint(body, name, feature, names):
    point = body.newObject("PartDesign::Point", name)
    point.AttachmentSupport = [(feature, n) for n in names]
    point.MapMode = "CenterOfMass"
    return point


def revolve(body, name, profile, angle, reversed_=False):
    rev = body.newObject("PartDesign::Revolution", name)
    rev.Profile = profile
    rev.ReferenceAxis = (profile, ["V_Axis"])
    rev.Angle = angle
    rev.Reversed = reversed_
    rev.Refine = True
    return rev


class _RevolvedHalves(Scenario):
    """A profile bounded by half an ellipse (semi-axes 30 along the axis and b across it, centre
    10 off the axis), revolved 180 degrees one way and, from a second sketch of the same profile,
    180 degrees the other way, Refine on: the bulge is two pieces of one surface of revolution
    (not a torus), which PR 682 merges. A datum point at the centre of mass of the bulge's faces."""

    abstract = True
    area = "refine"
    CLASSES = ("R",)
    ISSUE = "ops#1334"
    FOUND_BY = "review pr682-r1w"
    TIER = "F"
    SIZE = 60
    REFS = ("bulge",)
    H, b1, b2 = 60.0, 12.0, 12.0
    a1 = 180.0

    def bulge(self):
        return pieces(face(where=lambda f: type(f.Surface).__name__ == "SurfaceOfRevolution"))

    def profile(self, b):
        H, c = self.s(self.H), self.s(10.0)
        top, bottom = V(c, H, 0), V(c, 0, 0)
        ellipse = Part.Ellipse(top, V(c - self.s(b), H / 2, 0), V(c, H / 2, 0))
        return [
            Part.LineSegment(V(0, 0, 0), V(0, H, 0)),
            Part.LineSegment(V(0, H, 0), top),
            Part.ArcOfEllipse(ellipse, math.pi, 2 * math.pi),
            Part.LineSegment(bottom, V(0, 0, 0)),
        ]

    def build(self, doc):
        body = m.body(doc)
        p1 = m.sketch(doc, "Profile", self.profile(self.b1), body, placement=XZ)
        self.rev1 = revolve(body, "Revolution", p1, self.a1)
        self.p2 = m.sketch(doc, "Profile2", self.profile(self.b2), body, placement=XZ)
        self.rev2 = revolve(body, "Revolution2", self.p2, 180, True)
        doc.recompute()
        point = comPoint(body, "BulgeCentre", self.rev2, self.bulge().select(self.rev2.Shape))
        self.ref("bulge", point, "AttachmentSupport", self.bulge, Attached())


class R682RevolvedHalvesTurned(_RevolvedHalves):
    """The first revolution 180 -> 150 degrees, then back to 180."""

    AXES = ("M3", "E5", "X4:60")
    steps = ("turn", "back")

    def turn(self, doc):
        self.rev1.Angle = 150

    def back(self, doc):
        self.rev1.Angle = 180


class R682RevolvedHalvesApart(_RevolvedHalves):
    """The second profile's ellipse redrawn wider (b 12 -> 15): the halves are two surfaces and
    stay two faces (a merge flipped off), then narrower again (merged)."""

    AXES = ("M3", "E2", "X4:60")
    steps = ("apart", "together")

    def redraw(self, b):
        self.b2 = b
        self.p2.Geometry = self.profile(b)

    def apart(self, doc):
        self.redraw(15.0)

    def together(self, doc):
        self.redraw(12.0)


class R682SphereLune(Scenario):
    """A quarter disc r 30 revolved 90 degrees one way and, from a second sketch, 90 degrees the
    other way, Refine on: the sphere is a lune of two octants across the profile's plane (its
    seam), which PR 682's reframed sphere face merges. A datum point at the centre of mass of the
    sphere faces. Steps: the first revolution 90 -> 60, then a 45-degree second revolution."""

    area = "refine"
    CLASSES = ("R",)
    ISSUE = "ops#1344"
    FOUND_BY = "review pr682-r1w"
    TIER = "F"
    SIZE = 60
    AXES = ("M3", "E5", "X4:60")
    REFS = ("lune",)
    steps = ("narrow", "short")
    R = 30.0

    def lune(self):
        return pieces(face(where=lambda f: isinstance(f.Surface, Part.Sphere)))

    def profile(self):
        R = self.s(self.R)
        return [
            Part.LineSegment(V(0, 0, 0), V(R, 0, 0)),
            Part.ArcOfCircle(Part.Circle(V(), V(0, 0, 1), R), 0, math.pi / 2),
            Part.LineSegment(V(0, R, 0), V(0, 0, 0)),
        ]

    def build(self, doc):
        body = m.body(doc)
        p1 = m.sketch(doc, "Profile", self.profile(), body, placement=XZ)
        self.rev1 = revolve(body, "Revolution", p1, 90)
        p2 = m.sketch(doc, "Profile2", self.profile(), body, placement=XZ)
        self.rev2 = revolve(body, "Revolution2", p2, 90, True)
        doc.recompute()
        point = comPoint(body, "LuneCentre", self.rev2, self.lune().select(self.rev2.Shape))
        self.ref("lune", point, "AttachmentSupport", self.lune, Attached())

    def narrow(self, doc):
        self.rev1.Angle = 60

    def short(self, doc):
        self.rev2.Angle = 45
