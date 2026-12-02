# Class R blends (ops#1223): the round-1 review cases of fork PR 615, designed models only.
import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    Attached,
    Filleted,
    Scenario,
    edge,
    face,
    pieces,
    sameSolid,
)

V = App.Vector


def _curveName(e):
    try:
        return type(e.Curve).__name__
    except Exception:
        return ""


def loopEdges():
    """The intersection loop of the two walls: OCCT's B-spline edges (the other edges are circles
    and seam lines)"""
    return pieces(edge(where=lambda e: _curveName(e) == "BSplineCurve"))


def blendFaces():
    """Every blend face of the loop's fillet (a whole loop is one Onshape face)"""
    return pieces(face(where=lambda f: type(f.Surface).__name__ == "BSplineSurface"))


class FilletedValid(Filleted):
    """The fillet's result is the Part fillet of its base (volume, area, centre, box) and a valid
    solid: an invalid solid is wrong geometry however close its mass properties are"""

    def __init__(self, scenario):
        self.scenario = scenario

    @property
    def radius(self):
        return self.scenario.radius

    def compare(self, scenario, consumer, target, expectation):
        if not consumer.Shape.isValid():
            return False, f"{consumer.Name}'s shape is not a valid solid"
        return super().compare(scenario, consumer, target, expectation)


class _Walls(Scenario):
    """A cone standing in a cylinder (Part primitives fused, the body's base), filleted at the
    loop between them with Refine on"""

    abstract = True
    area = "dressup"
    CLASSES = ("R",)
    ISSUE = "ops#1223"
    FOUND_BY = "review pr615-r1"
    TIER = "F"
    radius = 1.0
    newRadius = 2.0
    offset = 1.0

    def walls(self, doc):
        wall = doc.addObject("Part::Cylinder", "Wall")
        wall.Radius, wall.Height = 30, 60
        # axis +Y, its frame's X toward +Z
        wall.Placement = App.Placement(
            V(0, -40, -30), App.Rotation(App.Matrix(0, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 1))
        )
        cone = doc.addObject("Part::Cone", "Cone")
        cone.Radius1, cone.Radius2, cone.Height = 8, 3, 25
        cone.Placement.Base = V(self.offset, 0, -5)
        return [wall, cone]

    exact = False

    def solid(self):
        """The same walls as one Part shape (Part.makeCylinder's own frame along Y), fused and
        refined"""
        wall = Part.makeCylinder(30, 60, V(0, -40, -30), V(0, 1, 0))
        cone = Part.makeCone(8, 3, 25, V(self.offset, 0, -5), V(0, 0, 1))
        return wall.fuse(cone).removeSplitter()

    def build(self, doc):
        if self.exact:
            fuse = doc.addObject("Part::Feature", "Fuse")
            fuse.Shape = self.solid()
        else:
            fuse = doc.addObject("Part::MultiFuse", "Fuse")
            fuse.Shapes = self.walls(doc)
            fuse.Refine = True
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = fuse
        doc.recompute()
        base = next(o for o in body.Group if o.TypeId == "PartDesign::FeatureBase")
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, loopEdges().select(base.Shape))
        fillet.Radius = self.radius
        fillet.Refine = True
        doc.recompute()
        self.fillet = fillet
        self.build_refs(doc, body, base, fillet)

    def edit(self, doc):
        doc.Fillet.Radius = self.newRadius
        self.radius = self.newRadius


class RBlendRefineStaysValid(_Walls):
    """The cone (r 8 to 3, 25 high) standing in a cylinder r 30 whose axis is 1 off the cone's;
    fillet r 1 at the loop, Refine on, then r 2. The fillet's result must be a valid solid equal
    to the Part fillet of the base (integration: valid; the PR's join made the refine's shell
    unorientable at r 2, same face count, so PartDesign's refine check keeps it silently)."""

    AXES = ("M3", "E5", "X4:60")
    REFS = ("loop",)

    def build_refs(self, doc, body, base, fillet):
        self.ref("loop", fillet, "Base", loopEdges, FilletedValid(self))


class RBlendRefineStaysValidFar(RBlendRefineStaysValid):
    """The same with the cone's axis 4 off the cylinder's, fillet r 0.5 then r 1."""

    offset = 4.0
    radius = 0.5
    newRadius = 1.0


class RBlendRefineStaysValidOwnFrame(RBlendRefineStaysValid):
    """The walls as one Part shape, the cylinder in Part.makeCylinder's frame along Y (a Part
    feature as the body's base); cone axis 1 off; fillet r 1 then r 2 with Refine on. The
    fillet's result must stay a valid solid equal to the Part fillet of the base."""

    exact = True


class RBlendRefineStaysValidOwnFrameFar(RBlendRefineStaysValid):
    """The same, cone axis 4 off, fillet r 0.5 then r 1."""

    exact = True
    offset = 4.0
    radius = 0.5
    newRadius = 1.0


class RBlendWholeFaceOwnFrame(_Walls):
    """The walls as one Part shape (above), cone axis 1 off; a datum point at the centre of mass
    of every blend face of the loop; fillet r 1 (the PR: one face) then r 2 (three pieces). The
    point stays at the centre of all the blend."""

    exact = True
    AXES = ("M3", "E5", "X4:60")
    REFS = ("blend_com",)

    def build_refs(self, doc, body, base, fillet):
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, blendFaces().select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", blendFaces, Attached())


class RBlendWholeFaceAcrossJoin(_Walls):
    """A datum point at the centre of mass of the whole blend (every blend face of the loop):
    built with fillet r 1 (the PR joins the loop into one face), edited to r 1.5 (the PR's join
    declines: three pieces). The point must stay at the centre of all the pieces: one piece kept
    is partial."""

    newRadius = 1.5
    AXES = ("M3", "E5", "X4:60")
    REFS = ("blend_com",)

    def build_refs(self, doc, body, base, fillet):
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, blendFaces().select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", blendFaces, Attached())


class RBlendWholeFaceBack(RBlendWholeFaceAcrossJoin):
    """The other way: built at r 2 (three pieces on the PR too), edited to r 1 (one face on the
    PR)."""

    radius = 2.0
    newRadius = 1.0


class _Pierced(Scenario):
    """A cone (r 10 to 4, 30 high) pierced by a cylinder r 3 along X at z 12, its axis `offset`
    off the cone's in Y; fillet at the loop, Refine on"""

    abstract = True
    area = "dressup"
    CLASSES = ("R",)
    ISSUE = "ops#1223"
    FOUND_BY = "review pr615-r1"
    TIER = "F"
    AXES = ("M3", "E5", "X4:60")
    REFS = ("blend_com",)
    offset = 0.0
    radius = 1.0
    newRadius = 1.5

    def build(self, doc):
        cone = doc.addObject("Part::Cone", "Cone")
        cone.Radius1, cone.Radius2, cone.Height = 10, 4, 30
        pin = doc.addObject("Part::Cylinder", "Pin")
        pin.Radius, pin.Height = 3, 20
        # axis +X, its frame's X toward +Z
        pin.Placement = App.Placement(
            V(0, self.offset, 12),
            App.Rotation(App.Matrix(0, 0, 1, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1)),
        )
        fuse = doc.addObject("Part::MultiFuse", "Fuse")
        fuse.Shapes = [cone, pin]
        fuse.Refine = True
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = fuse
        doc.recompute()
        base = next(o for o in body.Group if o.TypeId == "PartDesign::FeatureBase")
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (base, loopEdges().select(base.Shape))
        fillet.Radius = self.radius
        fillet.Refine = True
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, blendFaces().select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", blendFaces, Attached())

    def edit(self, doc):
        doc.Fillet.Radius = self.newRadius
        self.radius = self.newRadius


class RBlendPiercedWholeFace(_Pierced):
    """Axes crossing (offset 0): the PR joins the loop at r 1 and leaves two pieces at r 1.5."""


class RBlendPiercedWholeFaceBack(_Pierced):
    """The other way: r 1.5 (two pieces) to r 1 (one face on the PR)."""

    radius = 1.5
    newRadius = 1.0
