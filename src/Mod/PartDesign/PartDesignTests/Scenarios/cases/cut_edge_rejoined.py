# SPDX-License-Identifier: LGPL-2.1-or-later
"""Corpus cases (ops#1455, L3): an edge a cut had left in pieces is in one piece again.

A box 40 x 20 x 10; slots across it, 6 deep; then a D pocket 5 deep, its arc r 5 about (15, 10)
over y = 5..15. The slots cut the pocket's floor arc (z = 5) in pieces. A sketch takes one piece as
external geometry and a fillet stands on another copy of the model's edge; the slots then move
clear of the arc. A reference to a piece stands for the whole arc then (Onshape, ora28 E, Eend, C);
where the piece's own stretch is gone, the edge where it was, it breaks."""

import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    BROKEN,
    ExternalCoincides,
    Filleted,
    Scenario,
    Warned,
    edge,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


class CutEdgeRejoined(Scenario):
    """Two slots: the reference on the long middle piece."""

    area = "splits"
    CLASSES = ("B",)
    AXES = ("M2", "E2")
    ISSUE = "ops#1455"
    FOUND_BY = "port"
    TIER = "F"
    REFS = ("external",)
    slots = ((6.5, 7), (13, 13.5))
    after = ((16.5, 17), (18, 18.5))
    y = 10  # the referenced piece holds the arc's point at this y
    broken = False

    def arcPoint(self, y):
        return V(15 - math.sqrt(25 - (y - 10) ** 2), y, 5)

    def piece(self):
        return edge(center=(15, 10, 5), radius=5, contains=self.arcPoint(self.y))

    def expected(self):
        if self.edited:
            return BROKEN if self.broken else Warned(self.piece())
        return self.piece()

    def build(self, doc):
        self.edited = False
        body = m.body(doc)
        base = m.sketch(doc, "Base", m.rectangle(0, 0, 40, 20), body)
        m.pad(body, base, 10)
        lines = [g for y0, y1 in self.slots for g in m.rectangle(-1, y0, 41, y1)]
        m.pocket(body, m.sketch(doc, "Slots", lines, body, z=10), 6, "Step")
        circle = Part.Circle(V(15, 10, 0), V(0, 0, 1), 5)
        d = [
            Part.ArcOfCircle(circle, math.pi / 2, 3 * math.pi / 2),
            Part.LineSegment(V(15, 5, 0), V(15, 15, 0)),
        ]
        pocket = m.pocket(body, m.sketch(doc, "D", d, body, z=10), 5, "DPocket")
        doc.recompute()
        self.consumer(doc, body, pocket)

    def consumer(self, doc, body, pocket):
        use = m.sketch(doc, "Use", [], body, z=5)
        use.addExternal(pocket.Name, self.names(pocket, self.piece())[0])
        self.ref("external", use, "ExternalGeometry", self.expected, ExternalCoincides())

    def edit(self, doc):
        for i, (y0, y1) in enumerate(self.after):
            m.moveRectangle(doc.Slots, -1, y0, 41, y1, first=4 * i)
        self.edited = True


class CutEdgeRejoinedEndPiece(CutEdgeRejoined):
    """The reference on a short end piece."""

    y = 6


class CutEdgeRejoinedHalf(CutEdgeRejoined):
    """One slot: the reference on one of two halves."""

    slots = ((9, 11),)
    after = ((17, 18),)
    y = 7


class CutEdgeRejoinedFillet(CutEdgeRejoined):
    """A fillet on the middle piece becomes the fillet of the whole arc."""

    REFS = ("fillet",)

    def consumer(self, doc, body, pocket):
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pocket, self.names(pocket, self.piece()))
        fillet.Radius = 0.5
        self.ref("fillet", fillet, "Base", self.expected, Filleted(0.5))


class CutEdgePieceEndGone(CutEdgeRejoinedHalf):
    """The slot slides over the upper half's end; the rest holds its middle, not all of it."""

    y = 12
    after = ((13.5, 16),)
    broken = True


class CutEdgePieceStretchGone(CutEdgeRejoined):
    """The end piece's stretch goes under a slot; the rest of the arc, in one piece, is not it."""

    y = 6
    after = ((4, 7), (17, 18))
    broken = True
