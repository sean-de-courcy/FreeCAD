# Review of fork PR 615 round 3 (ops#1223, class R). Designed models only.
# 1. The joined blend merged by a refine other than the Fillet's own (nameJoinedBlends runs only in
#    Fillet::build): the Fillet with Refine off, a later dress-up with Refine on.
# 2. ElementSolver's rejoin change on a derived copy: a profile join (ops#1149/1165) seen through a
#    Mirrored copy.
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


def _curveName(e):
    try:
        return type(e.Curve).__name__
    except Exception:
        return ""


def _loopEdges():
    return pieces(edge(where=lambda e: _curveName(e) == "BSplineCurve"))


def _blendFaces():
    return pieces(face(where=lambda f: type(f.Surface).__name__ == "BSplineSurface"))


class _Downstream(Scenario):
    """A cone (r 8 to 3, 25 high, times k) standing in a cylinder r 30 along Y (times k), the cone's
    axis `offset` (times k) off the cylinder's; Fillet r at the loop with Refine OFF; then a later
    dress-up (Chamfer or Fillet 1 on the cylinder's far end circle) with Refine ON; a datum point
    at the centre of mass of every blend face of the later feature; the first fillet's radius
    edited."""

    abstract = True
    area = "dressup"
    CLASSES = ("R",)
    ISSUE = "ops#1223"
    FOUND_BY = "review pr615-r3"
    TIER = "F"
    AXES = ("M3", "E5", "X4:60")
    REFS = ("blend_com",)
    k = 1.0
    offset = 4.0
    radius = 1.0
    newRadius = 1.5
    later = "PartDesign::Chamfer"

    def solid(self):
        k = self.k
        wall = Part.makeCylinder(30 * k, 60 * k, V(0, -40 * k, -30 * k), V(0, 1, 0))
        cone = Part.makeCone(8 * k, 3 * k, 25 * k, V(self.offset * k, 0, -5 * k), V(0, 0, 1))
        fused = wall.fuse(cone).removeSplitter()
        return Part.Solid(fused.Solids[0]) if fused.ShapeType != "Solid" else fused

    def endCircle(self):
        k = self.k
        return pieces(edge(where=lambda e: _curveName(e) == "Circle"
                           and abs(e.CenterOfMass.y - 20 * k) < 1e-6 * k
                           and abs(e.Curve.Radius - 30 * k) < 1e-6 * k))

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
        fillet.Refine = False
        doc.recompute()
        later = body.newObject(self.later, "Later")
        later.Base = (fillet, self.endCircle().select(fillet.Shape))
        if self.later == "PartDesign::Chamfer":
            later.Size = self.k
        else:
            later.Radius = self.k
        later.Refine = True
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(later, _blendFaces().select(later.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", _blendFaces, Attached())

    def edit(self, doc):
        doc.Fillet.Radius = self.newRadius
        self.radius = self.newRadius


class RBlendLaterChamferRefineFar(_Downstream):
    """60 mm walls, cone 4 off, the fillet r 1 (the PR joins the ring's pieces onto one surface)
    then r 1.5 (pieces); the Chamfer's refine merges the joined pieces."""


class RBlendLaterFilletRefineFar(_Downstream):
    """The same with a second Fillet (r 1 on the end circle) as the later feature."""

    later = "PartDesign::Fillet"


class RBlendLaterChamferRefineFarBack(_Downstream):
    """The other way: r 1.5 (pieces) to r 1."""

    radius = 1.5
    newRadius = 1.0


class RBlendLaterChamferRefine6m(_Downstream):
    """The walls times 100, cone 400 off: r 50 to r 150."""

    k = 100.0
    radius = 50.0
    newRadius = 150.0


class RBlendFilletRefineToggledFar(_Downstream):
    """No later feature's refine: the fillet r 1 with Refine off, then Refine turned on (the
    onlyHaveRefined() path), the datum made on it, then r 1.5."""

    REFS = ("blend_com",)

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
        fillet.Refine = False
        doc.recompute()
        fillet.Refine = True
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(fillet, _blendFaces().select(fillet.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", _blendFaces, Attached())


# --- 2. The rejoin through a Mirrored copy (ElementSolver change (3)) -----------------------------


class _MirroredRim(Scenario):
    """A plate 20 x 10 x 5 whose front side (y = 0) is two lines meeting at J = (10, jy); Mirrored
    about the plane x = -5, so the copy spans x -30..-10 with its joint at x -20. A Fillet r 1 on
    the copy's front top rim (the piece `pick`). jy -3: a corner; 0: one line."""

    abstract = True
    area = "profile-join"
    CLASSES = ("R",)
    AXES = ("M1", "E3", "X4:60")
    ISSUE = "ops#1223"
    FOUND_BY = "review pr615-r3"
    TIER = "F"
    REFS = ("fillet_rim",)
    jy = -3.0
    pick = "right"   # the copy of the original's right piece: x -20..-10
    newJy = 0.0

    def points(self):
        return [(0, 0), (10, self.jy), (20, 0), (20, 10), (0, 10)]

    def lines(self):
        p = self.points()
        return [(p[0], p[1]), (p[1], p[2]), (p[2], p[3]), (p[3], p[4]), (p[4], p[0])]

    def rimTest(self, side):
        def test(e):
            if abs(e.BoundBox.ZMin - 5) > 1e-6 or abs(e.BoundBox.ZMax - 5) > 1e-6:
                return False
            if e.BoundBox.YMax > 2.5 or e.BoundBox.XMax > 1e-6:
                return False
            if side == "right":
                return e.BoundBox.XMax < -10 + 1e-6
            if side == "left":
                return e.BoundBox.XMin > -10 - 1e-6
            return True

        return test

    def rim(self):
        if self.jy == 0.0:
            return pieces(edge("line", where=self.rimTest("all")))
        return pieces(edge("line", where=self.rimTest(self.pick)))

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        profile = m.sketch(doc, "Profile", geometry, body)
        pad = m.pad(body, profile, 5)
        pad.Refine = False
        doc.recompute()
        mir = doc.addObject("PartDesign::Mirrored", "Mirrored")
        mir.Originals = [pad]
        mir.MirrorPlane = (m.originFeature(body, "YZ_Plane"), [""])
        mir.Refine = False
        body.addObject(mir)
        doc.recompute()
        picked = pieces(edge("line", where=self.rimTest(self.pick)))
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (mir, picked.select(mir.Shape))
        fillet.Radius = 1
        doc.recompute()
        self.ref("fillet_rim", fillet, "Base", self.rim, Filleted(1))

    def edit(self, doc):
        self.jy = self.newJy
        lines = self.lines()
        m.setLines(doc.Profile, {0: lines[0], 1: lines[1]})


class RMirroredRimStraightenedRight(_MirroredRim):
    """Corner, the round on the copy of the right piece's rim; the joint dragged onto the line:
    the copy's rim is one edge, the round runs along it, or breaks loudly."""


class RMirroredRimStraightenedLeft(_MirroredRim):
    pick = "left"


class RMirroredRimBent(_MirroredRim):
    """Straight, the round on the copy's whole rim; bent: on both pieces."""

    jy = 0.0
    pick = "all"
    newJy = -3.0


# --- 3. A later feature's reference to the joined face that carries the PJN name ----------------


class _RefinedThenLater(_Downstream):
    """The Fillet with Refine ON (its own nameJoinedBlends gives the joined face the PJN name), then
    a later dress-up on the far end circle (Refine as `laterRefine`); the datum on the later
    feature's blend faces (its name: the PJN section under the later feature's)."""

    abstract = True
    laterRefine = False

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
        later = body.newObject(self.later, "Later")
        later.Base = (fillet, self.endCircle().select(fillet.Shape))
        if self.later == "PartDesign::Chamfer":
            later.Size = self.k
        else:
            later.Radius = self.k
        later.Refine = self.laterRefine
        doc.recompute()
        point = body.newObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(later, _blendFaces().select(later.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", _blendFaces, Attached())


class RBlendRefinedLaterChamferFar(_RefinedThenLater):
    """60 mm, cone 4 off, r 1 (joined, PJN) to r 1.5 (pieces); a Chamfer later, Refine off."""


class RBlendRefinedLaterChamferFarBack(_RefinedThenLater):
    """The other way: r 1.5 (pieces) to r 1 (joined)."""

    radius = 1.5
    newRadius = 1.0


class RBlendRefinedLaterChamferFarStays(_RefinedThenLater):
    """r 1 to r 0.8: joined before and after (the PJN name the same)."""

    newRadius = 0.8


class RBlendRefinedLaterFillet6mBack(_RefinedThenLater):
    """The walls times 100, cone 400 off, r 150 (pieces) to r 50 (joined); a Fillet later with
    Refine on."""

    k = 100.0
    radius = 150.0
    newRadius = 50.0
    later = "PartDesign::Fillet"
    laterRefine = True


# --- 4. Save/reopen, and Refine toggled, around the joined face's PJN name ------------------------

from PartDesignTests.Scenarios.harness import Reopens  # noqa: E402


class _StandingJoined(_Downstream):
    """The PR's standing-cone model: Fillet r with Refine ON, the datum on the Fillet's blend
    faces."""

    abstract = True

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

    def step_radius(self, doc):
        self.edit(doc)

    def step_refine_off(self, doc):
        doc.Fillet.Refine = False
        doc.recompute()

    def step_refine_on(self, doc):
        doc.Fillet.Refine = True
        doc.recompute()


class RBlendJoinedReopenThenStays(Reopens, _StandingJoined):
    """Joined (r 1), saved and reopened, then r 0.8 (still joined): the same face."""

    newRadius = 0.8
    steps = ("reopen", "step_radius")


class RBlendJoinedReopenThenFarBackish(Reopens, _StandingJoined):
    """Pieces (r 1.5) datum made, reopened, then r 1 (joined)."""

    radius = 1.5
    newRadius = 1.0
    steps = ("reopen", "step_radius")


class RBlendJoinedRefineOffOn(_StandingJoined):
    """Joined (r 1, Refine on), Refine off (pieces on one surface), Refine on again: the joined
    face again, the datum on the whole blend each time."""

    steps = ("step_refine_off", "step_refine_on")


class RBlendJoinedRefineOffOnReopen(Reopens, _StandingJoined):
    """The same, reopened between the toggles."""

    steps = ("step_refine_off", "reopen", "step_refine_on")


# --- 5. Part workbench: Part::Fillet then Part::Refine (no nameJoinedBlends) ----------------------


class _PartWorkbench(_Downstream):
    """The standing-cone walls as a Part::Feature; a Part::Fillet r on the loop's edges; a
    Part::Refine of it; a datum point (outside any body) at the centre of mass of the Refine's blend
    faces; the Part::Fillet's radius edited."""

    abstract = True

    def setRadius(self, fillet, r):
        fillet.Edges = [(i, r, r) for i, _ in self.loopIds]

    def build(self, doc):
        walls = doc.addObject("Part::Feature", "Walls")
        walls.Shape = self.solid()
        doc.recompute()
        self.loopIds = []
        names = _loopEdges().select(walls.Shape)
        self.loopIds = [(int(n[4:]), n) for n in names]
        fillet = doc.addObject("Part::Fillet", "Fillet")
        fillet.Base = walls
        self.setRadius(fillet, self.radius)
        refine = doc.addObject("Part::Refine", "Refined")
        refine.Source = fillet
        doc.recompute()
        point = doc.addObject("PartDesign::Point", "BlendCentre")
        point.AttachmentSupport = [(refine, _blendFaces().select(refine.Shape))]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("blend_com", point, "AttachmentSupport", _blendFaces, Attached())

    def edit(self, doc):
        self.setRadius(doc.Fillet, self.newRadius)
        self.radius = self.newRadius


class RBlendPartRefineFar(_PartWorkbench):
    """60 mm, cone 4 off, r 1 (joined, merged by Part::Refine) to r 1.5 (pieces)."""


class RBlendPartRefineFarBack(_PartWorkbench):
    radius = 1.5
    newRadius = 1.0
