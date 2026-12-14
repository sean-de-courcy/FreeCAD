"""Review prpre-1428-r1 (ops#1428): a whole circle split by a boolean and fused by refine.
A plate 40 x 40 x 20 with a bore r 5 through it (Pocket 1, its circle's seam at 0 degrees), then a
Pocket 2 of the bore's own circle turned A degrees, 5 deep from the top: coincident with the bore
wall, it removes nothing but splits the wall and the top rim at A. With Refine on, refine merges
the wall and (the PR) fuses the top rim into one circle; on integration the rim stays two arcs.
Designed geometry only; every expectation is geometric on the edited model."""

import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    BROKEN,
    Attached,
    Chamfered,
    Scenario,
    edge,
    pieces,
    vertex,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


class _SplitBore(Scenario):
    abstract = True
    area = "refine"
    CLASSES = ("A", "D")
    AXES = ("M1", "E1", "X4:600")
    ISSUE = "ops#1428"
    FOUND_BY = "review prpre-1428-r1"
    TIER = "F"
    SIZE = 40
    SCALE = 15.0
    L, T, r, depth = 40.0, 20.0, 5.0, 5.0
    turn = 77.0
    refine = True

    def at(self, degrees, radius=None):
        a = math.radians(degrees)
        rr = self.s(self.r if radius is None else radius)
        return V(rr * math.cos(a), rr * math.sin(a), self.s(self.T))

    def topRim(self):
        return edge(center=(0, 0, self.s(self.T)), radius=self.s(self.r))

    def holeGeometry(self):
        return [m.circle(0, 0, self.s(self.r))]

    def build2(self, doc):
        body = m.body(doc)
        h = self.s(self.L) / 2
        plate = m.pad(body, m.sketch(doc, "Plate", m.rectangle(-h, -h, h, h), body), self.s(self.T))
        plate.Refine = False
        doc.recompute()
        hole = m.sketch(doc, "Hole", self.holeGeometry(), body, z=self.s(self.T))
        p1 = m.pocketThroughAll(body, hole, "Bore")
        p1.Refine = False
        doc.recompute()
        tool = m.sketch(
            doc,
            "Tool",
            [m.circle(0, 0, self.s(self.r))],
            body,
            placement=App.Placement(V(0, 0, self.s(self.T)), App.Rotation(V(0, 0, 1), self.turn)),
        )
        p2 = m.pocket(body, tool, self.s(self.depth), "Pocket2")
        p2.Refine = self.refine
        doc.recompute()
        if (
            not p2.isValid()
            or abs(
                p2.Shape.Volume
                - plate.Shape.Volume
                + math.pi * self.s(self.r) ** 2 * self.s(self.T)
            )
            > 1e-6 * plate.Shape.Volume
        ):
            raise RuntimeError(f"model: {p2.State} {p2.Shape.Volume} {plate.Shape.Volume}")
        return body, p2

    def turnTool(self, doc, degrees):
        doc.Tool.Placement = App.Placement(
            V(0, 0, self.s(self.T)), App.Rotation(V(0, 0, 1), degrees)
        )


class _BoreChamfer(_SplitBore):
    """A Chamfer 1 of the top rim (one fused circle; on integration its pieces)."""

    abstract = True
    MULTI = True
    REFS = ("chamfer_rim",)
    size = 1.0

    def rim(self):
        return pieces(self.topRim())

    def build(self, doc):
        body, p2 = self.build2(doc)
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (p2, self.rim().select(p2.Shape))
        chamfer.Size = self.s(self.size)
        doc.recompute()
        self.ref("chamfer_rim", chamfer, "Base", self.rim, Chamfered(self.s(self.size)))


class BoreChamferToolTurned120(_BoreChamfer):
    """The tool's sketch turned from 77 to 120 degrees: the chamfer keeps the whole top rim."""

    def edit(self, doc):
        self.turnTool(doc, 120.0)


class BoreChamferToolTurned200(_BoreChamfer):
    """The tool's sketch turned from 77 to 200 degrees."""

    def edit(self, doc):
        self.turnTool(doc, 200.0)


class BoreChamferToolTurned300(_BoreChamfer):
    """The tool's sketch turned from 77 to 300 degrees."""

    def edit(self, doc):
        self.turnTool(doc, 300.0)


class BoreChamferToolTurnedSmall(_BoreChamfer):
    """The tool's sketch turned from 77 to 80 degrees (a small move of the split point)."""

    def edit(self, doc):
        self.turnTool(doc, 80.0)


class BoreChamferDeeper(_BoreChamfer):
    """Pocket 2 10 deep instead of 5: the top rim is unchanged."""

    def edit(self, doc):
        doc.Pocket2.Length = self.s(10.0)


class BoreChamferKeyway(_BoreChamfer):
    """A keyway cut into the bore's circle at 0 degrees: the circle becomes the arc 10..350
    (geometry ID kept), lines out to r 7 around a floor arc r 7 on -10..10. The top rim at r 5 is
    an open arc (in two pieces, split at the tool's 77), and the chamfer should take its r 5
    pieces (SplitCircleNotch's rule for a whole circle notched), never the keyway's floor.
    The reference held the fused circle, whose name is one piece's: V2s breaks loudly with both
    arcs as candidates (ops#1428 fix B), as integration does with a reference per piece; taking
    both is a later rule."""

    def edit(self, doc):
        s = doc.Hole
        gid = s.getGeometryId(0)
        r, f = self.s(self.r), self.s(7.0)
        geometry = s.Geometry
        geometry[0] = Part.ArcOfCircle(
            Part.Circle(V(0, 0, 0), V(0, 0, 1), r), math.radians(10), math.radians(350)
        )
        s.Geometry = geometry
        s.setGeometryId(0, gid)
        p = lambda rad, deg: V(
            rad * math.cos(math.radians(deg)), rad * math.sin(math.radians(deg)), 0
        )
        s.addGeometry(
            [
                Part.LineSegment(p(r, -10), p(f, -10)),
                Part.ArcOfCircle(
                    Part.Circle(V(0, 0, 0), V(0, 0, 1), f), math.radians(-10), math.radians(10)
                ),
                Part.LineSegment(p(f, 10), p(r, 10)),
            ],
            False,
        )


class BoreChamferRefineOff(_BoreChamfer):
    """Pocket 2's Refine turned off: the rim comes apart into its pieces (two arcs). The chamfer
    should take both (the whole rim), or break loudly; never one piece."""

    def edit(self, doc):
        doc.Pocket2.Refine = False


class _BoreVertex(_SplitBore):
    """Refine off on Pocket 2: the top rim is two arcs, split at 0 (the bore's seam) and at the
    tool's 77 degrees. A datum point on the rim vertex at `deg`. The edit turns Refine on. Where
    the edited model still has a vertex at that point the point stays on it; where none is left,
    the vertex is gone and the reference must break, never move to another vertex (a warned guess
    of another vertex is guessed-wrong)."""

    abstract = True
    REFS = ("rim_vertex",)
    refine = False
    deg = 77.0

    def corner(self):
        p = self.at(self.deg)
        if any(
            (v.Point - p).Length < 1e-6 * self.scale for v in self.document.Pocket2.Shape.Vertexes
        ):
            return vertex(at=p)
        return BROKEN

    def build(self, doc):
        self.document = doc
        body, p2 = self.build2(doc)
        point = body.newObject("PartDesign::Point", "RimPoint")
        point.AttachmentSupport = [(p2, self.names(p2, vertex(at=self.at(self.deg))))]
        point.MapMode = "Vertex"
        doc.recompute()
        self.ref("rim_vertex", point, "AttachmentSupport", self.corner, Attached())

    def edit(self, doc):
        doc.Pocket2.Refine = True


class BoreVertexToolSeamRefineOn(_BoreVertex):
    deg = 77.0


class BoreVertexBoreSeamRefineOn(_BoreVertex):
    deg = 0.0


class BoreRimRefineOn(_SplitBore):
    """Refine off on Pocket 2: a sketch attached Concentric to the top rim piece holding 200
    degrees (the arc 77..360). The edit turns Refine on: the piece is fused into the whole rim, and
    the sketch follows it (the same centre and axis)."""

    REFS = ("concentric",)
    refine = False

    def rim(self):
        return edge(center=(0, 0, self.s(self.T)), radius=self.s(self.r), contains=self.at(200))

    def build(self, doc):
        body, p2 = self.build2(doc)
        sketch = body.newObject("Sketcher::SketchObject", "OnRim")
        sketch.AttachmentSupport = [(p2, self.names(p2, self.rim()))]
        sketch.MapMode = "Concentric"
        doc.recompute()
        self.ref("concentric", sketch, "AttachmentSupport", self.rim, Attached())

    def edit(self, doc):
        doc.Pocket2.Refine = True


class BoreChamferKeywayAt200(BoreChamferKeyway):
    """BoreChamferKeyway with the keyway at 200 degrees, in the other piece of the rim (77..360):
    the bore's circle becomes the arc 210..550 (geometry ID kept)."""

    def edit(self, doc):
        s = doc.Hole
        gid = s.getGeometryId(0)
        r, f = self.s(self.r), self.s(7.0)
        geometry = s.Geometry
        geometry[0] = Part.ArcOfCircle(
            Part.Circle(V(0, 0, 0), V(0, 0, 1), r), math.radians(210), math.radians(550)
        )
        s.Geometry = geometry
        s.setGeometryId(0, gid)
        p = lambda rad, deg: V(
            rad * math.cos(math.radians(deg)), rad * math.sin(math.radians(deg)), 0
        )
        s.addGeometry(
            [
                Part.LineSegment(p(r, 190), p(f, 190)),
                Part.ArcOfCircle(
                    Part.Circle(V(0, 0, 0), V(0, 0, 1), f), math.radians(190), math.radians(210)
                ),
                Part.LineSegment(p(f, 210), p(r, 210)),
            ],
            False,
        )


class BoreChamferKeywayNoTool(BoreChamferKeyway):
    """Control: BoreChamferKeyway without Pocket 2's split (its tool circle r 5 turned 77 lies
    above the plate, 5 high from the top, so it cuts nothing): the top rim is the bore's own one
    closed edge on both builds, and the keyway splits it the same way."""

    def build2(self, doc):
        body = m.body(doc)
        h = self.s(self.L) / 2
        plate = m.pad(body, m.sketch(doc, "Plate", m.rectangle(-h, -h, h, h), body), self.s(self.T))
        plate.Refine = False
        doc.recompute()
        hole = m.sketch(doc, "Hole", self.holeGeometry(), body, z=self.s(self.T))
        p1 = m.pocketThroughAll(body, hole, "Bore")
        p1.Refine = True
        doc.recompute()
        return body, p1
