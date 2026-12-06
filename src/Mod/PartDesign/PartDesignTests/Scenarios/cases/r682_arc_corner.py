# Review pr682-r1w (fork PR 682, the refine lane, ops#1343): fillet arc corners (a boss arc's
# round meeting a hole arc's round at a sharp corner, Refine on) as they reach naming.
# Designed models only.
import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import Attached, Scenario, edge, face, pieces
from PartDesignTests.Scenarios import models as m

V = App.Vector


def comPoint(body, name, feature, names):
    point = body.newObject("PartDesign::Point", name)
    point.AttachmentSupport = [(feature, n) for n in names]
    point.MapMode = "CenterOfMass"
    return point


class _Bite(Scenario):
    """A bite: the disc r R1 minus a disc r R2 whose circle crosses it at `cross` degrees, padded
    h. Its two top arcs (the boss arc of R1, the hole arc of R2) meet at two sharp corners. A
    fillet r on both top arcs with Refine on (the PR's corner patch), then a datum point at the
    centre of mass of the boss arc's round (the torus of major radius R1 - r) and one at the
    centre of mass of the fillet's top face. Edit: the fillet's radius."""

    abstract = True
    area = "refine"
    CLASSES = ("R",)
    ISSUE = "ops#1343"
    FOUND_BY = "review pr682-r1w"
    TIER = "F"
    SIZE = 60
    REFS = ("arcs", "round", "top")
    R1, R2, h, cross = 30.0, 68.0, 20.0, 30.0
    r, newR = 2.0, 3.0

    def geometry(self):
        R1, R2 = self.R1, self.R2
        D = math.sqrt(R1 * R1 + R2 * R2 + 2 * R1 * R2 * math.cos(math.radians(self.cross)))
        along = (R1 * R1 - R2 * R2 + D * D) / (2 * D)
        across = math.sqrt(R1 * R1 - along * along)
        return D, along, across

    def arcs(self):
        H = self.s(self.h)
        return pieces(edge(where=lambda e: isinstance(e.Curve, Part.Circle)
                           and abs(e.BoundBox.ZMin - H) < 1e-6 * max(1, H)
                           and abs(e.BoundBox.ZMax - H) < 1e-6 * max(1, H)))

    def round_(self):
        major = self.s(self.R1 - self.r)
        return pieces(face(where=lambda f: isinstance(f.Surface, Part.Toroid)
                           and abs(f.Surface.MajorRadius - major) < 1e-6 * max(1, major)))

    def top(self):
        return face("plane", normal=(0, 0, 1), through=self.s(0, 0, self.h))

    def build(self, doc):
        body = m.body(doc)
        D, along, across = self.geometry()
        s = self.s
        p1, p2 = V(*s(along, across), 0), V(*s(along, -across), 0)
        boss = Part.Arc(p1, V(-s(self.R1), 0, 0), p2)
        hole = Part.Arc(p2, V(s(D - self.R2), 0, 0), p1)
        profile = m.sketch(doc, "Profile", [boss, hole], body)
        pad = m.pad(body, profile, s(self.h))
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, self.arcs().select(pad.Shape))
        fillet.Radius = s(self.r)
        fillet.Refine = True
        fillet.TangentPropagation = False
        doc.recompute()
        self.fillet = fillet
        self.ref("arcs", fillet, "Base", self.arcs)
        rp = comPoint(body, "RoundCentre", fillet, self.round_().select(fillet.Shape))
        self.ref("round", rp, "AttachmentSupport", self.round_, Attached())
        tp = comPoint(body, "TopCentre", fillet, self.names(fillet, self.top()))
        self.ref("top", tp, "AttachmentSupport", self.top, Attached())

    def edit(self, doc):
        self.fillet.Radius = self.s(self.newR)
        self.r = self.newR


class R682BiteFilletGrows(_Bite):
    """The fillet r 2 -> 3."""

    AXES = ("M2", "E5", "X4:60")


class R682BiteFilletShrinks(_Bite):
    """The fillet r 3 -> 1.5, on a bite whose circles cross at 20 degrees."""

    AXES = ("M2", "E5", "X4:60")
    cross = 20.0
    r, newR = 3.0, 1.5
