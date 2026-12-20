"""Review prc2f32o-r1 (ops#1464): a ribbed boss's top rim. Two half-disk Pads make a round boss
(radius 10, 20 high), radial ribs padded the same height cut its top rim, and a Fillet holds one
rim piece of the ribs' result. The edit toggles Pad2's Refine: on, the rim is one closed circle
before the ribs cut it, so the pieces are the closed circle's twins (`<k>of<n>;..,ORD,CLS`); off, the
half arcs' pieces (`0;MOD` with postfix twins, or `<k>of<n>;MOD,ORD`). The piece the fillet holds
is unchanged in place either way. Designed geometry only; the expectation is the edge at the
referenced point on the edited model."""


import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import BROKEN, Filleted, Scenario, edge, expectedNames
from PartDesignTests.Scenarios import models as m

V = App.Vector


def rib(angle, r0, r1, w):
    """A radial rib rectangle at `angle` degrees, from radius r0 to r1, width w."""
    a = math.radians(angle)
    d = V(math.cos(a), math.sin(a), 0)
    n = V(-d.y, d.x, 0)
    pts = [d * r0 + n * (w / 2), d * r1 + n * (w / 2), d * r1 - n * (w / 2), d * r0 - n * (w / 2)]
    return [Part.LineSegment(pts[i], pts[(i + 1) % 4]) for i in range(4)]


def halfDisk(r, sign):
    c = Part.Circle(V(0, 0, 0), V(0, 0, 1), r)
    if sign > 0:
        arc = Part.ArcOfCircle(c, -math.pi / 2, math.pi / 2)
    else:
        arc = Part.ArcOfCircle(c, math.pi / 2, 3 * math.pi / 2)
    return [arc, Part.LineSegment(V(0, -r, 0), V(0, r, 0))]


class LooseFilleted(Filleted):
    """Filleted, its volume and area compared to 1e-5 relative: the fillet's solid differs from
    Part's by ~3e-7 relative on these rims, while another set of rim pieces differs by >1e-4."""

    def compare(self, scenario, consumer, target, expectation):
        base = consumer.BaseFeature.Shape
        edges = [base.getElement(n) for n in expectedNames(expectation, base)]
        a, b = consumer.Shape, self.oracle(base, edges)
        if a.isNull() or b.isNull() or not a.Solids or not b.Solids:
            return False, "no solid"
        for label, x, y in (("volume", a.Volume, b.Volume), ("area", a.Area, b.Area)):
            if abs(x - y) > (1e-5 if label == "volume" else 3e-4) * max(1.0, abs(y)):
                return False, f"{label} {x:.6f} != {y:.6f}"
        return True, ""


class RimRefineBase(Scenario):
    abstract = True
    area = "twins"
    CLASSES = ("A", "D")
    AXES = ("M1", "E6", "X4:60")
    ISSUE = "ops#1464"
    FOUND_BY = "review prc2f32o-r1"
    TIER = "F"
    SIZE = 30
    SCALE = 1
    REFS = ("fillet",)
    radius, height, size = 10, 20, 0.5
    ribs = (30, 60)          # rib angles, degrees
    at = 45                  # the referenced rim piece's point, degrees
    refineBefore, refineAfter = False, True
    expectBroken = False
    edited = False

    def target(self):
        R, H = self.s(self.radius, self.height)
        a = math.radians(self.at)
        return edge("circle", center=(0, 0, H), radius=R,
                    contains=(R * math.cos(a), R * math.sin(a), H))

    def expect(self):
        return BROKEN if (self.expectBroken and self.edited) else self.target()

    def build(self, doc):
        R, H = self.s(self.radius, self.height)
        body = m.body(doc)
        s1 = m.sketch(doc, "Half1", halfDisk(R, 1), body)
        p1 = m.pad(body, s1, H, "Pad1")
        p1.Refine = False
        s2 = m.sketch(doc, "Half2", halfDisk(R, -1), body)
        p2 = m.pad(body, s2, H, "Pad2")
        p2.Refine = self.refineBefore
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        s3 = m.sketch(doc, "Ribs", geometry, body)
        p3 = m.pad(body, s3, H, "Ribs")
        p3.Refine = False
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (p3, self.names(p3, self.target()))
        fillet.Radius = self.s(self.size)
        self.ref("fillet", fillet, "Base", self.expect, LooseFilleted(self.s(self.size)))

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        self.edited = True


class RimPieceBetweenRibsRefined(RimRefineBase):
    """Ribs at 30 and 60 degrees; the fillet on the rim piece between them; Pad2's refine turned
    on fuses the rim into one closed circle before the ribs split it."""


class RimPieceBetweenRibsUnrefined(RimRefineBase):
    """As above, the refine turned off."""

    refineBefore, refineAfter = True, False


class RimPieceSymmetricRibsRefined(RimRefineBase):
    """Four ribs at 45, 135, 225, 315 (pieces congruent); the fillet on the 315..45 piece (across
    angle 0, an order twin of the x > 0 half arc's pieces); refine turned on."""

    ribs = (45, 135, 225, 315)
    at = 0


class RimPieceSymmetricRibsUnrefined(RimPieceSymmetricRibsRefined):
    refineBefore, refineAfter = True, False


class RimLonePieceRefined(RimRefineBase):
    """Ribs at 90 and 270 (on the half disks' junctions): each half arc is trimmed at both ends,
    one lone piece (`FUS;0;MOD`); the fillet on the x > 0 piece. Pad2's refine on fuses the rim
    into one closed circle that the ribs split into two CLS twins, the x > 0 one unchanged."""

    ribs = (90, 270)
    at = 0


class RimLonePieceUnrefined(RimLonePieceRefined):
    """The reverse: the closed rim's CLS twin filleted, the refine turned off."""

    refineBefore, refineAfter = True, False
