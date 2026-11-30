# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review prff1088-r1: an interior partial fillet (ops#1088, two stops on one edge) whose block is
turned half a turn in its sketch (the lines moved, their ids kept). Every element turns with it."""

from PartDesignTests.Scenarios.harness import Attached, Scenario, X, Y, edge, face, vertex
from PartDesignTests.Scenarios import models as m


class PartialInteriorTurned(Scenario):
    """A block L x L/3 x L/6; its top front edge rounded over [0.2 L, 0.3 L] from (0, 0, H) (bound
    1 at 0.3 L, bound 2 at 0.2 L). The rectangle's lines are moved to the same rectangle turned
    180 degrees about its centre."""

    area = "dressup"
    CLASSES = ("D",)
    ISSUE = "ops#1088"
    FOUND_BY = "review prff1088-r1"
    TIER = "F"
    SIZE = 60
    SCALE = 1.0
    AXES = ("M1", "E7", "X4:60")
    REFS = (
        "stop1_face", "stop1_arc", "stop1_top", "stop1_vertex",
        "stop2_face", "stop2_arc", "stop2_top", "stop2_vertex",
        "round_face", "round_top",
    )
    turned = False
    BOUND = {"1": 0.3, "2": 0.2}

    def dims(self):
        return self.s(60, 20, 10, 2)

    def at(self, x, y, z):
        L, W, H, R = self.dims()
        return (3 * L - x, 3 * W - y, z) if self.turned else (x, y, z)

    def expectation(self, kind, bound):
        L, W, H, R = self.dims()
        x = self.BOUND[bound] * L if bound else None
        if kind == "face":
            return lambda: face("plane", contains=self.at(x, 0.1 * R, H - 0.1 * R))
        if kind == "arc":
            return lambda: edge("circle", center=self.at(x, R, H - R))
        if kind == "top":
            return lambda: edge("line", direction=Y, contains=self.at(x, R / 2, H))
        if kind == "vertex":
            return lambda: vertex(self.at(x, R, H))
        if kind == "round_face":
            return lambda: face("cylinder")
        return lambda: edge("line", direction=X, through=self.at(0, R, H))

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
        fillet.PartialFirstFraction = 0.3
        fillet.PartialSecond = True
        fillet.PartialSecondFraction = 0.2
        doc.recompute()
        if not fillet.isValid():
            raise RuntimeError(fillet.getStatusString())
        for name in self.REFS:
            if name.startswith("stop"):
                expect = self.expectation(name.split("_")[1], name[4])
            else:
                expect = self.expectation(name, None)
            point = body.newObject("PartDesign::Point", "On_" + name)
            point.AttachmentSupport = [(fillet, self.names(fillet, expect())[0])]
            point.MapMode = "CenterOfMass"
            self.ref(name, point, "AttachmentSupport", expect, Attached())
        doc.recompute()

    def edit(self, doc):
        L, W, H, R = self.dims()
        self.turned = True
        m.moveRectangle(doc.Profile, 3 * L, 3 * W, 2 * L, 2 * W)
