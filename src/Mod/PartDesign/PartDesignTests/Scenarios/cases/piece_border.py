# SPDX-License-Identifier: LGPL-2.1-or-later
"""Corpus cases (ops#1455, design C): the border between two pieces of a cut edge moves.

A plate 60 x 20 x 10 with two slots 3 deep across its top front edge, at x 15..17 and 43..45, or
with a boss x 15..43 on top, flush with its front, so that the pieces share their end points. A
sketch projects the edge's first piece, x 0..15. The border then moves: that piece gets shorter and
the next one reaches into its old place and runs on past it. While the first piece still holds the
old centre (x = 7.5) it is the guess; when the next piece holds it, the reference breaks."""

import FreeCAD as App

from PartDesignTests.Scenarios.harness import (
    Broken,
    ExternalCoincides,
    Guessed,
    Scenario,
    edge,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


class PieceBorderMovedIn(Scenario):
    """The slot moves to x 12..14: pieces 0..12 and 14..43."""

    area = "external geometry"
    CLASSES = ("B",)
    AXES = ("M2", "E2")
    ISSUE = "ops#1455"
    FOUND_BY = "port"
    TIER = "F"
    REFS = ("piece",)
    boss = False
    border = 15
    to = 12
    gone = False

    def piece(self, at=None):
        return edge(curve="line", direction=(1, 0, 0), contains=V(at or 1, 0, 10))

    def reference(self):
        if self.border == 15:
            return self.piece()
        if self.gone:
            return Broken(self.piece(), self.piece(30))
        return Guessed(self.piece())

    def build(self, doc):
        body = m.body(doc)
        plate = m.pad(body, m.sketch(doc, "Base", m.rectangle(0, 0, 60, 20), body), 10, "Plate")
        plate.Refine = False
        if self.boss:
            tool = m.pad(
                body, m.sketch(doc, "Cut", m.rectangle(15, 0, 43, 20), body, z=10), 5, "Tool"
            )
        else:
            lines = m.rectangle(15, -1, 17, 3) + m.rectangle(43, -1, 45, 3)
            tool = m.pocket(body, m.sketch(doc, "Cut", lines, body, z=10), 3, "Tool")
        tool.Refine = False
        doc.recompute()
        use = m.sketch(doc, "Use", [], body, z=10)
        use.addExternal(tool.Name, self.names(tool, self.piece())[0])
        self.ref("piece", use, "ExternalGeometry", self.reference, ExternalCoincides())

    def move(self, doc, x):
        self.border = x
        if self.boss:
            m.moveRectangle(doc.Cut, x, 0, 43, 20)
        else:
            m.moveRectangle(doc.Cut, x, -1, x + 2, 3)

    def edit(self, doc):
        self.move(doc, self.to)


class PieceBorderMovedInNoGap(PieceBorderMovedIn):
    """The pieces share their end points."""

    boss = True


class PieceBorderMovedBack(PieceBorderMovedIn):
    """The border moves in and back: the whole piece, still a guess until the user picks again."""

    steps = ("edit", "back")

    def reference(self):
        return Guessed(self.piece()) if self.stepName == "back" else super().reference()

    def back(self, doc):
        self.move(doc, 15)


class PieceBorderPastTheCentre(PieceBorderMovedIn):
    """The slot moves to x 5..7: the next piece now holds the old centre."""

    to = 5
    gone = True
