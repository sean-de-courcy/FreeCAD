# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review prff1088-r1: references to a partial fillet's own elements (ops#1088) while its bounds are
edited. Designed geometry: a block L x L/3 x L/6 (60 x 20 x 10 at scale 1), its top front edge
(y 0, z H) rounded with R over a stretch; a datum point (CenterOfMass) on each referenced element."""

import math

import Part

from PartDesignTests.Scenarios.harness import BROKEN, Attached, Scenario, X, Y, edge, face, vertex
from PartDesignTests.Scenarios import models as m

V = m.V


class PartialBlock(Scenario):
    abstract = True
    area = "dressup"
    CLASSES = ("D",)
    ISSUE = "ops#1088"
    FOUND_BY = "review prff1088-r1"
    TIER = "F"
    SIZE = 60
    SCALE = 1.0
    AXES = ("M1", "E5", "X4:60")
    # the state before the edit
    partial = True
    first = 0.5
    second = None
    opposite = False

    # geometry
    def dims(self):
        return self.s(60, 20, 10, 2)

    def stretch(self):
        """(from, to, x of bound 1's stop or None, x of bound 2's stop or None)"""
        L = self.dims()[0]
        if not self.partial:
            return 0.0, L, None, None
        s1 = self.first * L
        if self.second is None:
            return (s1, L, s1, None) if self.opposite else (0.0, s1, s1, None)
        s2 = self.second * L
        if not self.opposite:
            assert s2 < s1
            return s2, s1, s1, s2
        assert s2 > s1
        return s1, s2, s1, s2

    # predicates, on the state as the edit leaves it
    def _stopFace(self, x):
        L, W, H, R = self.dims()
        return face("plane", contains=(x, 0.1 * R, H - 0.1 * R))

    def _arc(self, x):
        L, W, H, R = self.dims()
        return edge("circle", center=(x, R, H - R))

    def stop1Face(self):
        x = self.stretch()[2]
        return BROKEN if x is None else self._stopFace(x)

    def stop1Arc(self):
        x = self.stretch()[2]
        return BROKEN if x is None else self._arc(x)

    def stop1Top(self):
        L, W, H, R = self.dims()
        x = self.stretch()[2]
        return BROKEN if x is None else edge("line", direction=Y, contains=(x, R / 2, H))

    def stop1Vertex(self):
        L, W, H, R = self.dims()
        x = self.stretch()[2]
        return BROKEN if x is None else vertex((x, R, H))

    def roundFace(self):
        return face("cylinder")

    def roundTop(self):
        L, W, H, R = self.dims()
        return edge("line", direction=X, through=(0, R, H))

    def startArc(self):
        """The round's end on the end face x 0"""
        return self._arc(0.0) if self.stretch()[0] < 1e-9 else BROKEN

    def farArc(self):
        """The round's end on the end face x L"""
        L = self.dims()[0]
        return self._arc(L) if abs(self.stretch()[1] - L) < 1e-9 else BROKEN

    ELEMENTS = {
        "stop1_face": "stop1Face",
        "stop1_arc": "stop1Arc",
        "stop1_top": "stop1Top",
        "stop1_vertex": "stop1Vertex",
        "round_face": "roundFace",
        "round_top": "roundTop",
        "start_arc": "startArc",
        "far_arc": "farArc",
    }

    def apply(self, doc):
        fillet = doc.Fillet
        fillet.Partial = self.partial
        fillet.PartialFirstFraction = self.first
        fillet.PartialSecond = self.second is not None
        if self.second is not None:
            fillet.PartialSecondFraction = self.second
        fillet.PartialOpposite = self.opposite

    def build(self, doc):
        L, W, H, R = self.dims()
        body = m.body(doc)
        profile = m.sketch(doc, "Profile", m.rectangle(0, 0, L, W), body)
        pad = m.pad(body, profile, H)
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        top = edge("line", direction=X, through=(0, 0, H))
        fillet.Base = (pad, list(self.names(pad, top)))
        fillet.Radius = R
        fillet.PartialStart = (pad, list(self.names(pad, vertex((0, 0, H)))))
        self.apply(doc)
        doc.recompute()
        if not fillet.isValid():
            raise RuntimeError(fillet.getStatusString())
        for name in self.REFS:
            expect = getattr(self, self.ELEMENTS[name])
            point = body.newObject("PartDesign::Point", "On_" + name)
            point.AttachmentSupport = [(fillet, self.names(fillet, expect())[0])]
            point.MapMode = "CenterOfMass"
            self.ref(name, point, "AttachmentSupport", expect, Attached())
        doc.recompute()


class PartialOffsetMoved(PartialBlock):
    """Control: one stop at 0.25 L moved to 0.5 L."""

    REFS = ("stop1_face", "stop1_arc", "stop1_top", "stop1_vertex", "round_face", "round_top", "start_arc")
    first = 0.25

    def edit(self, doc):
        self.first = 0.5
        self.apply(doc)


class PartialSecondAdded(PartialBlock):
    """[0, L/2]; a second bound at L/4 is added: [L/4, L/2]. Bound 1's stop does not move."""

    REFS = ("stop1_face", "stop1_arc", "stop1_top", "stop1_vertex", "round_face", "round_top", "start_arc")

    def edit(self, doc):
        self.second = 0.25
        self.apply(doc)


class PartialSecondAddedFirstMoved(PartialBlock):
    """[0, L/2]; bound 1 goes to 3L/4 and a second bound comes at L/2: [L/2, 3L/4]. Bound 2's stop
    lands where bound 1's was."""

    REFS = ("stop1_face", "stop1_arc", "stop1_top", "stop1_vertex", "round_face", "round_top", "start_arc")

    def edit(self, doc):
        self.first = 0.75
        self.second = 0.5
        self.apply(doc)


class PartialSecondRemoved(PartialBlock):
    """[L/4, L/2] loses its second bound: [0, L/2]."""

    REFS = ("stop1_face", "stop1_arc", "stop1_top", "stop1_vertex", "round_face", "round_top")
    second = 0.25

    def edit(self, doc):
        self.second = None
        self.apply(doc)


class PartialSwitchedOn(PartialBlock):
    """A full round becomes partial, [0, L/2]."""

    REFS = ("round_face", "round_top", "start_arc", "far_arc")
    partial = False

    def edit(self, doc):
        self.partial = True
        self.apply(doc)


class PartialSwitchedOff(PartialBlock):
    """[0, L/2] becomes the full round: the stop is gone."""

    REFS = ("stop1_face", "stop1_arc", "stop1_top", "stop1_vertex", "round_face", "round_top", "start_arc")

    def edit(self, doc):
        self.partial = False
        self.apply(doc)


class PartialOppositeToggled(PartialBlock):
    """[0, L/2] becomes [L/2, L]: the stop stays, the round changes sides."""

    REFS = ("stop1_face", "stop1_arc", "stop1_top", "stop1_vertex", "round_face", "round_top", "start_arc")

    def edit(self, doc):
        self.opposite = True
        self.apply(doc)


class PartialInteriorSlid(PartialBlock):
    """[0.2 L, 0.3 L] slides by its own length to [0.3 L, 0.4 L]: bound 2's stop lands where bound
    1's was."""

    REFS = ("stop1_face", "stop1_arc", "stop1_top", "stop1_vertex", "round_face", "round_top")
    first = 0.3
    second = 0.2

    def edit(self, doc):
        self.first = 0.4
        self.second = 0.3
        self.apply(doc)
