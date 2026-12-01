# Review of fork PR 615 round 2 (ops#1223, class R), T5: walls that are B-spline surfaces with a
# seam (a revolved spline profile, converted to NURBS), pierced by a cylinder; the loop between them
# filleted across both seams. Designed models only.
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

V = App.Vector


def _wall(s, nurbs):
    """A solid of revolution about Z: a spline profile from r 10 at z 0 to r 4 at z 30 (times s)"""
    pts = [V(10 * s, 0, 0), V(8.5 * s, 0, 8 * s), V(6.2 * s, 0, 17 * s), V(4 * s, 0, 30 * s)]
    sp = Part.BSplineCurve()
    sp.interpolate(pts)
    w = Part.Wire([
        Part.LineSegment(V(0, 0, 0), pts[0]).toShape(),
        sp.toShape(),
        Part.LineSegment(pts[-1], V(0, 0, 30 * s)).toShape(),
        Part.LineSegment(V(0, 0, 30 * s), V(0, 0, 0)).toShape(),
    ])
    sol = Part.Face(w).revolve(V(0, 0, 0), V(0, 0, 1), 360)
    if nurbs:
        sol = sol.toNurbs()
    if sol.ShapeType != "Solid":
        sol = Part.Solid(Part.Shell(sol.Faces))
    return sol


class FilletedValid(Filleted):
    """The harness Filleted check, and the fillet's shape a valid solid"""

    def __init__(self, scenario):
        self.scenario = scenario

    @property
    def radius(self):
        return self.scenario.radius

    def compare(self, scenario, consumer, target, expectation):
        if not consumer.Shape.isValid():
            return False, f"{consumer.Name}'s shape is not a valid solid"
        return super().compare(scenario, consumer, target, expectation)


class _SplineWall(Scenario):
    abstract = True
    area = "dressup"
    CLASSES = ("R",)
    ISSUE = "ops#1223"
    FOUND_BY = "review pr615-r2"
    TIER = "F"
    AXES = ("M3", "E5", "X4:60")
    s = 2.0  # about 60 mm high
    offset = 0.0
    nurbs = True
    radius = 1.0
    newRadius = 1.5

    def _onPin(self, e):
        try:
            if type(e.Curve).__name__ != "BSplineCurve":
                return False
            p = e.valueAt((e.FirstParameter + e.LastParameter) / 2)
        except Exception:
            return False
        d = math.hypot(p.y - self.offset * self.s, p.z - 12 * self.s)
        return abs(d - 3 * self.s) < 1e-3 * self.s

    def loopEdges(self):
        return pieces(edge(where=self._onPin))

    def blendFaces(self):
        """The blend: B-spline faces around the pin only (the walls run the whole height)"""
        s = self.s
        return pieces(face(where=lambda f: type(f.Surface).__name__ == "BSplineSurface"
                           and f.BoundBox.ZLength < 20 * s))

    def solid(self):
        s = self.s
        pin = Part.makeCylinder(3 * s, 40 * s, V(-20 * s, self.offset * s, 12 * s), V(1, 0, 0))
        fused = _wall(s, self.nurbs).fuse(pin).removeSplitter()
        return Part.Solid(fused.Solids[0])

    def build(self, doc):
        fuse = doc.addObject("Part::Feature", "Walls")
        fuse.Shape = self.solid()
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = fuse
        doc.recompute()
        base = next(o for o in body.Group if o.TypeId == "PartDesign::FeatureBase")
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, self.loopEdges().select(base.Shape))
        fillet.Radius = self.radius
        fillet.Refine = True
        doc.recompute()
        self.build_refs(doc, body, base, fillet)

    def edit(self, doc):
        doc.Fillet.Radius = self.newRadius
        self.radius = self.newRadius


class _WholeBlend(_SplineWall):
    abstract = True
    REFS = ("blend_com", "loop")

    def build_refs(self, doc, body, base, fillet):
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, self.blendFaces().select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", self.blendFaces, Attached())
        self.ref("loop", fillet, "Base", self.loopEdges, FilletedValid(self))


class RBlendSplineWallSeam(_WholeBlend):
    """B-spline wall (NURBS revolution of a spline) with its seam at +X, pierced by a cylinder r 3
    along X at z 12 through the axis; fillet r 1 then r 1.5 with Refine on. A datum point at the
    centre of mass of every blend face stays at the centre of the whole blend; the fillet stays the
    valid Part fillet of the base."""


class RBlendSplineWallSeamBack(_WholeBlend):
    """The same, r 1.5 then r 1."""

    radius = 1.5
    newRadius = 1.0


class RBlendSplineWallSeamOff(_WholeBlend):
    """The same with the pin's axis 1 off the wall's (in Y)."""

    offset = 1.0


class RBlendSplineWallSeamBig(_WholeBlend):
    """The same at about 4 m (s 130), fillet r 65 then r 97.5 (r 0.5 then 0.75 per unit)."""

    s = 130.0
    radius = 65.0
    newRadius = 97.5


class RBlendRevolvedWallSeam(_WholeBlend):
    """The same wall left a surface of revolution (not NURBS): control."""

    nurbs = False


# --- The join's switch points on the PR's own standing-cone model (T1 again) ---------------------


def _curveName(e):
    try:
        return type(e.Curve).__name__
    except Exception:
        return ""


def _loopEdges():
    """The intersection loop of the two walls: OCCT's B-spline edges"""
    return pieces(edge(where=lambda e: _curveName(e) == "BSplineCurve"))


def _blendFaces():
    """Every blend face of the loop's fillet (a whole loop is one Onshape face)"""
    return pieces(face(where=lambda f: type(f.Surface).__name__ == "BSplineSurface"))


class _Standing(Scenario):
    """A cone (r 8 to 3, 25 high, times k) standing in a cylinder r 30 along Y (times k), the
    cone's axis `offset` (times k) off the cylinder's, as one Part shape (the PR's test model
    scaled); fillet at the loop with Refine on; a datum point at the centre of mass of every blend
    face; the radius edited"""

    abstract = True
    area = "dressup"
    CLASSES = ("R",)
    ISSUE = "ops#1223"
    FOUND_BY = "review pr615-r2"
    TIER = "F"
    AXES = ("M3", "E5", "X4:60")
    REFS = ("blend_com", "loop")
    k = 1.0
    offset = 4.0
    radius = 1.0
    newRadius = 1.5

    def solid(self):
        k = self.k
        wall = Part.makeCylinder(30 * k, 60 * k, V(0, -40 * k, -30 * k), V(0, 1, 0))
        cone = Part.makeCone(8 * k, 3 * k, 25 * k, V(self.offset * k, 0, -5 * k), V(0, 0, 1))
        fused = wall.fuse(cone).removeSplitter()
        return Part.Solid(fused.Solids[0]) if fused.ShapeType != "Solid" else fused

    def build(self, doc):
        walls = doc.addObject("Part::Feature", "Walls")
        walls.Shape = self.solid()
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = walls
        doc.recompute()
        base = next(o for o in body.Group if o.TypeId == "PartDesign::FeatureBase")
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, _loopEdges().select(base.Shape))
        fillet.Radius = self.radius
        fillet.Refine = True
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, _blendFaces().select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", _blendFaces, Attached())
        self.ref("loop", fillet, "Base", _loopEdges, FilletedValid(self))

    def edit(self, doc):
        doc.Fillet.Radius = self.newRadius
        self.radius = self.newRadius


class RBlendStandingSwitchFar(_Standing):
    """60 mm walls, cone 4 off: r 1 (the PR joins the ring into one face) to r 1.5 (the PR leaves
    three pieces). The point stays at the centre of the whole blend."""


class RBlendStandingSwitch180(_Standing):
    """The walls times 3 (cylinder r 90), cone 3 off: r 1.5 (one face on the PR) to r 3 (three
    pieces)."""

    k = 3.0
    offset = 1.0
    radius = 1.5
    newRadius = 3.0


class RBlendStandingSwitch6m(_Standing):
    """The walls times 100 (cylinder r 3 m), cone 400 off: r 50 (one face on the PR) to r 150
    (three pieces)."""

    k = 100.0
    offset = 4.0
    radius = 50.0
    newRadius = 150.0


class RBlendStandingPartial6m(_Standing):
    """The walls times 100, cone 100 off: r 150 (three pieces on the PR) to r 200 (the PR joins two
    of the three: one piece and one joined face)."""

    k = 100.0
    offset = 1.0
    radius = 150.0
    newRadius = 200.0


class RBlendStandingSwitchFarBack(_Standing):
    """The other way: r 1.5 (pieces) to r 1 (one face on the PR)."""

    radius = 1.5
    newRadius = 1.0
