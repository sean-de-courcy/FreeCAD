# SPDX-License-Identifier: LGPL-2.1-or-later
"""Corpus cases (ops#1510, ops#1512): figures that may flip quietly.

A thing mirrored in another (a circle across a line, two pieces of a cut edge, two crossings, two
bosses or holes, two halves of a disc) changes places or is lost in one edit. A reference follows
its own element or breaks loudly; it never ends on the other one without a message."""

import math

import FreeCAD as App
import Part
import Sketcher

from PartDesignTests.Scenarios.harness import (
    BROKEN,
    Broken,
    Chamfered,
    ExternalCoincides,
    Outcome,
    OwnOrBroken,
    Scenario,
    X,
    edge,
    vertex,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


def moveCircles(sketch, centres):
    """Moves circles {geometry index: (x, y)} in one assignment; they keep their geometry IDs."""
    geometry = sketch.Geometry
    for index, (x, y) in centres.items():
        geometry[index].Center = V(x, y, 0)
    sketch.Geometry = geometry


class QuietFlip(Scenario):
    """The tags the cases share."""

    abstract = True
    CLASSES = ("B",)
    AXES = ("M2", "E2")
    ISSUE = "ops#1510"
    FOUND_BY = "port"
    TIER = "F"
    edited = False


class CircleCentre(Outcome):
    """The consumer's first external circle is centred where `centre()` says, in x and y."""

    def __init__(self, centre):
        self.centre = centre

    def compare(self, scenario, consumer, target, expectation):
        found = consumer.getGlobalPlacement().multVec(consumer.ExternalGeo[2].Center)
        x, y = self.centre()
        if math.hypot(found.x - x, found.y - y) > 1e-5:
            return False, f"circle centre ({found.x:.6f}, {found.y:.6f}) != ({x:.6f}, {y:.6f})"
        return True, ""


class CirclePassedByItsOwnSketchLine(QuietFlip):
    """A circle H above a construction line of its sketch; the line goes from y 20 to 30: the circle
    stays above, at 30 + H. Wrong today: it lands at 30 - H silently; the ledger records it."""

    area = "moves"
    AXES = ("M1", "E2")
    ISSUE = "ops#1512"
    REFS = ("rim",)
    height = math.sqrt(20.3**2 - 400)

    def centre(self):
        return 120, (30 if self.edited else 20) + self.height

    def rim(self):
        return edge("circle", radius=1, where=lambda e: abs(e.Curve.Center.z - 5) < 1e-6)

    def build(self, doc):
        self.edited = False
        body = m.body(doc)
        profile = m.sketch(doc, "Profile", [], body)
        line = profile.addGeometry(Part.LineSegment(V(100, 20, 0), V(140, 20, 0)), True)
        circle = profile.addGeometry(m.circle(*self.centre(), 1), False)
        constraint = Sketcher.Constraint
        profile.addConstraint(constraint("DistanceX", -1, 1, line, 1, 100))
        self.lineHeight = profile.addConstraint(constraint("DistanceY", -1, 1, line, 1, 20))
        profile.addConstraint(constraint("DistanceX", -1, 1, line, 2, 140))
        profile.addConstraint(constraint("Horizontal", line))
        profile.addConstraint(constraint("Radius", circle, 1))
        profile.addConstraint(constraint("DistanceX", -1, 1, circle, 3, 120))
        profile.addConstraint(constraint("Distance", circle, 3, line, 1, 20.3))
        pad = m.pad(body, profile, 5)
        doc.recompute()
        use = m.sketch(doc, "Use", [], body, z=5)
        use.addExternal(pad.Name, self.names(pad, self.rim())[0])
        self.ref("rim", use, "ExternalGeometry", self.rim, CircleCentre(self.centre))

    def edit(self, doc):
        doc.Profile.setDatum(self.lineHeight, 30)
        self.edited = True


class SlotPiecesTradeLengths(QuietFlip):
    """Plate 60 x 20 x 10, slot x 36..44, the right piece of the top front edge external; the slot
    goes to x 16..24: the pieces trade lengths, the right one (now x 24..60) stays referenced."""

    area = "splits"
    REFS = ("external",)
    after = (16, 24)
    broken = False

    def piece(self):
        return edge("line", direction=X, through=(0, 0, 10), contains=(52, 0, 10))

    def expected(self):
        return BROKEN if self.edited and self.broken else self.piece()

    def build(self, doc):
        self.edited = False
        body = m.body(doc)
        plate = m.sketch(doc, "Plate", m.rectangle(0, 0, 60, 20), body)
        m.pad(body, plate, 10)
        slot = m.sketch(doc, "SlotSketch", m.rectangle(36, -5, 44, 25), body, z=10)
        pocket = m.pocket(body, slot, 5, "Slot")
        doc.recompute()
        self.consumer(doc, body, pocket)

    def consumer(self, doc, body, pocket):
        use = m.sketch(doc, "Use", [], body, z=10)
        use.addExternal(pocket.Name, self.names(pocket, self.piece())[0])
        self.ref("external", use, "ExternalGeometry", self.expected, ExternalCoincides())

    def edit(self, doc):
        x0, x1 = self.after
        m.moveRectangle(doc.SlotSketch, x0, -5, x1, 25)
        self.edited = True


class SlotPiecesTradeLengthsChamfer(SlotPiecesTradeLengths):
    """The same with a chamfer of 1 on the right piece: it stays on the right piece."""

    REFS = ("chamfer",)

    def consumer(self, doc, body, pocket):
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (pocket, self.names(pocket, self.piece()))
        chamfer.Size = 1
        self.ref("chamfer", chamfer, "Base", self.expected, Chamfered(1))


class SlotRunsOffTheEnd(SlotPiecesTradeLengths):
    """The slot goes to x 54..62, off the end: the right piece is gone (the left was never
    picked)."""

    after = (54, 62)
    broken = True


class SlotRunsOffTheEndChamfer(SlotPiecesTradeLengthsChamfer):
    """The same with the chamfer: the right piece is gone, the chamfer breaks."""

    after = (54, 62)
    broken = True


class CrossingDrawnTheOtherWay(QuietFlip):
    """Disc and bar; crossing (8, -6) external; the bar is redrawn reversed, front to y -5: the +x
    crossing or a loud break. Wrong today: silently (-sqrt(75), -5), 17 mm away. Onshape's
    answer isn't measured."""

    area = "crossings"
    REFS = ("crossing",)

    def crossing(self):
        if self.edited:
            return OwnOrBroken(vertex((math.sqrt(75), -5, 5)))
        return vertex((8, -6, 5))

    def build(self, doc):
        self.edited = False
        body = m.body(doc)
        disc = m.sketch(doc, "Disc", [m.circle(0, 0, 10)], body)
        m.pad(body, disc, 10, "DiscPad")
        bar = m.sketch(doc, "Bar", m.rectangle(-15, -6, 15, -2), body, z=5)
        pad = m.pad(body, bar, 10, "BarPad")
        doc.recompute()
        use = m.sketch(doc, "Use", [], body, z=5)
        use.addExternal(pad.Name, self.names(pad, self.crossing())[0])
        self.ref("crossing", use, "ExternalGeometry", self.crossing)

    def edit(self, doc):
        # The back line only swaps its ends, which would pass through a point: move it in two
        # assignments, by way of y = -1.
        m.moveRectangle(doc.Bar, 15, -5, -15, -1)
        m.moveRectangle(doc.Bar, 15, -5, -15, -2)
        self.edited = True


class MirroredBossCrossesThePlane(QuietFlip):
    """Boss at x 20 mirrored to -20, chamfer on the original's rim; the boss goes to x -25, across
    the plane: the chamfer goes with the original's rim, and the copy at 25 stays sharp."""

    area = "moves"
    REFS = ("rim",)

    def rim(self):
        return edge("circle", center=(-25 if self.edited else 20, 0, 10), radius=5)

    def build(self, doc):
        self.edited = False
        body = m.body(doc)
        plate = m.sketch(doc, "Plate", m.rectangle(-40, -10, 40, 10), body)
        m.pad(body, plate, 5, "PlatePad")
        bossSketch = m.sketch(doc, "BossSketch", [m.circle(20, 0, 5)], body, z=5)
        boss = m.pad(body, bossSketch, 5, "Boss")
        mirrored = doc.addObject("PartDesign::Mirrored", "Mirrored")
        mirrored.Originals = [boss]
        mirrored.MirrorPlane = (m.originFeature(body, "YZ_Plane"), [""])
        body.addObject(mirrored)
        doc.recompute()
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (mirrored, self.names(mirrored, self.rim()))
        chamfer.Size = 1
        self.ref("rim", chamfer, "Base", self.rim, Chamfered(1))

    def edit(self, doc):
        moveCircles(doc.BossSketch, {0: (-25, 0)})
        self.edited = True


class HolesTradePlaces(QuietFlip):
    """Holes at x 20 and 40, chamfer on the first one's rim; they trade places in one edit:
    ambiguous as BossesTradePlaces (moves.py), so it breaks with both rims listed."""

    area = "moves"
    REFS = ("rim",)

    def rimAt(self, x):
        return edge("circle", center=(x, 10, 10), radius=4)

    def rim(self):
        if self.edited:
            return Broken(self.rimAt(40), self.rimAt(20))
        return self.rimAt(20)

    def build(self, doc):
        self.edited = False
        body = m.body(doc)
        plate = m.sketch(doc, "Plate", m.rectangle(0, 0, 60, 20), body)
        m.pad(body, plate, 10)
        circles = [m.circle(20, 10, 4), m.circle(40, 10, 4)]
        holes = m.sketch(doc, "Holes", circles, body, z=10)
        pocket = m.pocket(body, holes, 5)
        doc.recompute()
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (pocket, self.names(pocket, self.rim()))
        chamfer.Size = 1
        self.ref("rim", chamfer, "Base", self.rim, Chamfered(1))

    def edit(self, doc):
        moveCircles(doc.Holes, {0: (40, 10), 1: (20, 10)})
        self.edited = True


class DiscHalfShrinks(QuietFlip):
    """Disc halved by a slot, chamfer on the right rim; slot to x 4..8: the arc right of x = 8 keeps
    it. Seam turned to (-10, 0) so that rim is one edge. Known today: a loud break."""

    area = "splits"
    REFS = ("rim",)
    after = (4, 8)
    broken = False

    def rim(self):
        if self.edited and self.broken:
            return BROKEN
        return edge("circle", center=(0, 0, 10), radius=10, contains=(10, 0, 10))

    def build(self, doc):
        self.edited = False
        body = m.body(doc)
        turned = App.Placement(V(), App.Rotation(V(0, 0, 1), 180))
        disc = m.sketch(doc, "Disc", [m.circle(0, 0, 10)], body, placement=turned)
        m.pad(body, disc, 10)
        slot = m.sketch(doc, "SlotSketch", m.rectangle(-2, -15, 2, 15), body, z=10)
        pocket = m.pocket(body, slot, 5, "Slot")
        doc.recompute()
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (pocket, self.names(pocket, self.rim()))
        chamfer.Size = 1
        self.ref("rim", chamfer, "Base", self.rim, Chamfered(1))

    def edit(self, doc):
        x0, x1 = self.after
        m.moveRectangle(doc.SlotSketch, x0, -15, x1, 15)
        self.edited = True


class DiscHalfGone(DiscHalfShrinks):
    """The slot goes to x 7..11: the right half is gone. A break, not the left half's rim."""

    after = (7, 11)
    broken = True
