# Review of fork PR 615 round 4 (ops#1223, class R). Designed models only.
# Aimed at this round's change: the join only inside a PartDesign Fillet's own refine (Scope), the
# pattern reapply path (refiner = the Fillet itself), two joined groups in one compute, the Refine
# toggle composed with a radius edit (no onlyHaveRefined()), and another scale (600 mm).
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


def _curveName(e):
    try:
        return type(e.Curve).__name__
    except Exception:
        return ""


def _loopEdges(side=0):
    """The B-spline loop edges; side +1 / -1: only those with y > 0 / y < 0"""
    return pieces(edge(where=lambda e: _curveName(e) == "BSplineCurve"
                       and (side == 0 or e.CenterOfMass.y * side > 0)))


def _blendFaces(side=0):
    return pieces(face(where=lambda f: type(f.Surface).__name__ == "BSplineSurface"
                       and (side == 0 or f.CenterOfMass.y * side > 0)))


class FilletedValid(Filleted):
    def __init__(self, scenario):
        self.scenario = scenario

    @property
    def radius(self):
        return self.scenario.radius

    def compare(self, scenario, consumer, target, expectation):
        if not consumer.Shape.isValid():
            return False, f"{consumer.Name}'s shape is not a valid solid"
        return super().compare(scenario, consumer, target, expectation)


class _Base(Scenario):
    abstract = True
    area = "dressup"
    CLASSES = ("R",)
    ISSUE = "ops#1223"
    FOUND_BY = "review pr615-r4"
    TIER = "F"
    AXES = ("M3", "E5", "X4:60")
    REFS = ("blend_com",)
    k = 1.0
    offset = 4.0
    radius = 1.0
    newRadius = 1.5
    refine = True
    newRefine = None

    def edit(self, doc):
        if self.newRefine is not None:
            doc.Fillet.Refine = self.newRefine
        doc.Fillet.Radius = self.newRadius
        self.radius = self.newRadius


class _Standing(_Base):
    """The PR's standing cone (r 8 to 3, 25 high) in a cylinder r 30 along Y, cone `offset` off
    the axis, all times k; Fillet at the loop; datum at the centre of mass of every blend face"""

    abstract = True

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
        fillet.Refine = self.refine
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, _blendFaces().select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", _blendFaces, Attached())


class RBlendRefineOffAndRadiusFar(_Standing):
    """Composed edit: Fillet r 1 with Refine on (the PR joins and merges the ring), then Refine off
    and r 1.5 in one recompute. The point should stay at the whole blend's centre."""

    newRefine = False


class RBlendRefineOnAndRadiusFar(_Standing):
    """Composed edit the other way: r 1.5 with Refine off (pieces), datum on the three pieces; then
    Refine on and r 1 in one recompute (the PR joins)."""

    radius = 1.5
    newRadius = 1.0
    refine = False
    newRefine = True


class RBlendStandingSwitch600(_Standing):
    """The walls times 10 (cylinder r 300), cone 40 off: r 10 to r 15."""

    k = 10.0
    radius = 10.0
    newRadius = 15.0


class RBlendStandingSwitch600Back(_Standing):
    """The same, r 15 to r 10."""

    k = 10.0
    radius = 15.0
    newRadius = 10.0


class _TwoCones(_Base):
    """A cylinder r 30 along Y from y -40 to 40 (times k), two cones (r 8 to 3, 25 high) standing on
    it at (offset, +15, -5) and (offset, -15, -5): mirror twins about the XZ plane"""

    abstract = True

    def solid(self):
        k = self.k
        wall = Part.makeCylinder(30 * k, 80 * k, V(0, -40 * k, -30 * k), V(0, 1, 0))
        a = Part.makeCone(8 * k, 3 * k, 25 * k, V(self.offset * k, 15 * k, -5 * k), V(0, 0, 1))
        b = Part.makeCone(8 * k, 3 * k, 25 * k, V(self.offset * k, -15 * k, -5 * k), V(0, 0, 1))
        fused = wall.multiFuse([a, b]).removeSplitter()
        return Part.Solid(fused.Solids[0]) if fused.ShapeType != "Solid" else fused

    def body(self, doc):
        walls = doc.addObject("Part::Feature", "Walls")
        walls.Shape = self.solid()
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = walls
        doc.recompute()
        base = next(o for o in body.Group if o.TypeId == "PartDesign::FeatureBase")
        return body, base


class RBlendTwoLoopsFar(_TwoCones):
    """Both loops in one Fillet (two joined groups in one Scope), r 1 to r 1.5, Refine on; datum at
    the centre of mass of the y < 0 loop's blend faces."""

    def build(self, doc):
        body, base = self.body(doc)
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, _loopEdges().select(base.Shape))
        fillet.Radius = self.radius
        fillet.Refine = True
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, _blendFaces(-1).select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", lambda: _blendFaces(-1), Attached())


class RBlendTwoLoopsFarBack(RBlendTwoLoopsFar):
    radius = 1.5
    newRadius = 1.0


class RBlendMirroredFilletFar(_TwoCones):
    """The Fillet (Refine on) on the y > 0 loop only; a Mirrored of the Fillet about the XZ plane
    reapplies it at the y < 0 cone (the pattern path: the Scope by the Fillet's own Refine); datum
    at the centre of mass of the Mirrored's y < 0 blend faces; r 1 to r 1.5."""

    mirroredRefine = True

    def build(self, doc):
        body, base = self.body(doc)
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, _loopEdges(+1).select(base.Shape))
        fillet.Radius = self.radius
        fillet.Refine = True
        doc.recompute()
        mirrored = doc.addObject("PartDesign::Mirrored", "Mirrored")
        mirrored.Originals = [fillet]
        xz = next(f for f in body.Origin.OriginFeatures if getattr(f, "Role", "") == "XZ_Plane")
        mirrored.MirrorPlane = (xz, [""])
        mirrored.Refine = self.mirroredRefine
        body.addObject(mirrored)
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(mirrored, _blendFaces(-1).select(mirrored.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", lambda: _blendFaces(-1), Attached())


class RBlendMirroredFilletFarBack(RBlendMirroredFilletFar):
    radius = 1.5
    newRadius = 1.0


class RBlendMirroredFilletFarPlain(RBlendMirroredFilletFar):
    """The same, the Mirrored with Refine off."""

    mirroredRefine = False


class RBlendMirroredFilletFarPlainBack(RBlendMirroredFilletFarPlain):
    radius = 1.5
    newRadius = 1.0


class _StudioStanding(_Base):
    """The studio path (ops#654 P8a, ops#796): the standing cone body "A" in a studio (App::Part
    "S"), its base the cone-in-cylinder walls; a studio Fillet owner outside the body picks the loop
    edges; its step in A rounds them (the owner's try, kept or not, then the step). Datum in A at
    the centre of mass of the step's blend faces; the owner's radius edited."""

    abstract = True
    ownerRefine = True

    def solid(self):
        k = self.k
        wall = Part.makeCylinder(30 * k, 60 * k, V(0, -40 * k, -30 * k), V(0, 1, 0))
        cone = Part.makeCone(8 * k, 3 * k, 25 * k, V(self.offset * k, 0, -5 * k), V(0, 0, 1))
        fused = wall.fuse(cone).removeSplitter()
        return Part.Solid(fused.Solids[0]) if fused.ShapeType != "Solid" else fused

    def build(self, doc):
        import PartDesign

        studio = doc.addObject("App::Part", "S")
        walls = doc.addObject("Part::Feature", "Walls")
        walls.Shape = self.solid()
        body = doc.addObject("PartDesign::Body", "A")
        studio.addObject(body)
        body.BaseFeature = walls
        doc.recompute()
        PartDesign.studioList(studio, True)
        doc.recompute()
        shape = body.Shape
        names = ["Edge%d" % i for i, e in enumerate(shape.Edges, 1) if _curveName(e) == "BSplineCurve"]
        owner = doc.addObject("PartDesign::Fillet", "Fillet")
        studio.addObject(owner)
        owner.Radius = self.radius
        owner.Refine = self.ownerRefine
        owner.StudioPickIds = [PartDesign.studioPickId(body, n) for n in names]
        PartDesign.studioInsert(owner, -1)
        doc.recompute()
        step = PartDesign.studioStepOf(owner, body)
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(step, _blendFaces().select(step.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", _blendFaces, Attached())


class RBlendStudioSwitchFar(_StudioStanding):
    """Studio owner Refine on, r 1 (joined) to r 1.5 (pieces)."""


class RBlendStudioSwitchFarBack(_StudioStanding):
    radius = 1.5
    newRadius = 1.0


class RBlendStudioStaysFar(_StudioStanding):
    """r 1 to r 0.8: joined both times (the kept-raw rule: a try with a join isn't kept)."""

    newRadius = 0.8


class RBlendStandingSwitchSmall(_Standing):
    """The walls times 0.1 (cylinder r 3, a 6 mm part; thin blend), cone 0.4 off: r 0.1 to r 0.15."""

    k = 0.1
    radius = 0.1
    newRadius = 0.15


class _MovedCone(_Base):
    """The walls as Part primitives (Part::Cylinder r 30 along Y, Part::Cone r 8 to 3, 25 high, at
    x `offset`) in a Part::MultiFuse with Refine on, the body's base; Fillet r 1 at the loop with
    Refine on; datum at the centre of mass of every blend face; the edit moves the cone in x."""

    abstract = True
    newOffset = 2.0

    def build(self, doc):
        wall = doc.addObject("Part::Cylinder", "Wall")
        wall.Radius, wall.Height = 30, 60
        # axis +Y, its frame's X toward +Z (Part.makeCylinder's frame along Y: its seam where the PR's
        # standing cone meets it)
        wall.Placement = App.Placement(
            V(0, -40, -30), App.Rotation(App.Matrix(0, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 1))
        )
        cone = doc.addObject("Part::Cone", "Cone")
        cone.Radius1, cone.Radius2, cone.Height = 8, 3, 25
        cone.Placement = App.Placement(V(self.offset, 0, -5), App.Rotation())
        fuse = doc.addObject("Part::MultiFuse", "Fuse")
        fuse.Shapes = [wall, cone]
        fuse.Refine = True
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = fuse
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

    def edit(self, doc):
        doc.Cone.Placement = App.Placement(V(self.newOffset, 0, -5), App.Rotation())
        self.offset = self.newOffset


class RBlendConeMovedNear(_MovedCone):
    """r 1.5; the cone moved from 4 off (three pieces on the PR) to 2 off (joined)."""

    radius = 1.5
    newRadius = 1.5
    offset = 4.0
    newOffset = 2.0


class RBlendConeMovedFar(_MovedCone):
    """r 1.5; the cone moved from 2 off (joined on the PR) to 3 off (three pieces)."""

    radius = 1.5
    newRadius = 1.5
    offset = 2.0
    newOffset = 3.0


class RBlendConeMovedFarther(_MovedCone):
    """r 1.5; the cone moved from 5 off (joined on the PR) to 4 off (three pieces)."""

    radius = 1.5
    newRadius = 1.5
    offset = 5.0
    newOffset = 4.0
