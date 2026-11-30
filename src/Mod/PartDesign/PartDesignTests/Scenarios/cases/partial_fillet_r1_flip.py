# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review prff1088-r1: a centred interior partial fillet (ops#1088) whose start is moved to the
chain's other end. The solid is the same before and after; bound 1's stop and bound 2's trade
places. A stop face is named by its bound (notes/partial-fillet-1088.md section 4), so a reference
to bound 1's stop face goes to the other stop; the references to that stop's own edges and vertex
must go with it (or break), never stay behind silently."""

from PartDesignTests.Scenarios.harness import Attached, Scenario, X, Y, edge, face, vertex
from PartDesignTests.Scenarios import models as m


class PartialCentredStartFlipped(Scenario):
    """A block L x L/3 x L/6; its top front edge rounded over [0.3 L, 0.7 L]: first bound 0.7,
    second 0.3, from (0, 0, H). PartialStart becomes (L, 0, H): bound 1 is now at x 0.3 L, bound 2
    at 0.7 L, the solid unchanged."""

    area = "dressup"
    CLASSES = ("D",)
    ISSUE = "ops#1088"
    FOUND_BY = "review prff1088-r1"
    TIER = "F"
    SIZE = 60
    SCALE = 1.0
    AXES = ("M1", "E5", "X4:60")
    REFS = (
        "stop1_face", "stop1_arc", "stop1_top", "stop1_vertex",
        "stop2_face", "stop2_arc", "stop2_top", "stop2_vertex",
    )
    flipped = False
    BOUND = {"1": 0.7, "2": 0.3}

    def dims(self):
        return self.s(60, 20, 10, 2)

    def x(self, bound):
        L = self.dims()[0]
        fraction = self.BOUND[bound]
        return (1 - fraction) * L if self.flipped else fraction * L

    def expectation(self, kind, bound):
        L, W, H, R = self.dims()
        if kind == "face":
            return lambda: face("plane", contains=(self.x(bound), 0.1 * R, H - 0.1 * R))
        if kind == "arc":
            return lambda: edge("circle", center=(self.x(bound), R, H - R))
        if kind == "top":
            return lambda: edge("line", direction=Y, contains=(self.x(bound), R / 2, H))
        return lambda: vertex((self.x(bound), R, H))

    def build(self, doc):
        L, W, H, R = self.dims()
        body = m.body(doc)
        profile = m.sketch(doc, "Profile", m.rectangle(0, 0, L, W), body)
        pad = m.pad(body, profile, H)
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, list(self.names(pad, edge("line", direction=X, through=(0, 0, H)))))
        fillet.Radius = R
        fillet.Partial = True
        fillet.PartialStart = (pad, list(self.names(pad, vertex((0, 0, H)))))
        fillet.PartialFirstFraction = 0.7
        fillet.PartialSecond = True
        fillet.PartialSecondFraction = 0.3
        doc.recompute()
        if not fillet.isValid():
            raise RuntimeError(fillet.getStatusString())
        for name in self.REFS:
            expect = self.expectation(name.split("_")[1], name[4])
            point = body.newObject("PartDesign::Point", "On_" + name)
            point.AttachmentSupport = [(fillet, self.names(fillet, expect())[0])]
            point.MapMode = "CenterOfMass"
            self.ref(name, point, "AttachmentSupport", expect, Attached())
        doc.recompute()

    def edit(self, doc):
        L, W, H, R = self.dims()
        self.flipped = True
        doc.Fillet.PartialStart = (doc.Pad, list(self.names(doc.Pad, vertex((L, 0, H)))))
