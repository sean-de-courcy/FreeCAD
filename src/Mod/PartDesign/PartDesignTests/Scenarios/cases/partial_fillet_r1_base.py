# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review prff1088-r1: a partial fillet (ops#1088) whose base sketch is edited. (Its chain cases,
a stop moved across a tangent chain, left with r3: version 1 refuses a bound on a chain.)"""

import Part

from PartDesignTests.Scenarios.harness import Attached, Scenario, X, edge, face, vertex
from PartDesignTests.Scenarios import models as m

V = m.V


class PartialBase(Scenario):
    """A block L x L/3 x L/6, its top front edge rounded over [0, L/2] from (0, 0, H); the block's
    sketch is edited."""

    abstract = True
    area = "dressup"
    CLASSES = ("D",)
    ISSUE = "ops#1088"
    FOUND_BY = "review prff1088-r1"
    TIER = "F"
    SIZE = 60
    SCALE = 1.0
    AXES = ("M1", "E1", "X4:60")
    REFS = ("base_edge", "start_vertex", "stop1_face")
    length = 60

    def dims(self):
        return self.s(self.length, 20, 10, 2)

    def baseEdge(self):
        L, W, H, R = self.dims()
        return edge("line", direction=X, through=(0, 0, H))

    def startVertex(self):
        L, W, H, R = self.dims()
        return vertex((0, 0, H))

    def stopFace(self):
        L, W, H, R = self.dims()
        return face("plane", contains=(L / 2, 0.1 * R, H - 0.1 * R))

    def build(self, doc):
        L, W, H, R = self.dims()
        body = m.body(doc)
        profile = m.sketch(doc, "Profile", m.rectangle(0, 0, L, W), body)
        pad = m.pad(body, profile, H)
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, list(self.names(pad, self.baseEdge())))
        fillet.Radius = R
        fillet.Partial = True
        fillet.PartialStart = (pad, list(self.names(pad, self.startVertex())))
        fillet.PartialFirstFraction = 0.5
        doc.recompute()
        if not fillet.isValid():
            raise RuntimeError(fillet.getStatusString())
        point = body.newObject("PartDesign::Point", "OnStop")
        point.AttachmentSupport = [(fillet, self.names(fillet, self.stopFace())[0])]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.ref("base_edge", fillet, "Base", self.baseEdge)
        self.ref("start_vertex", fillet, "PartialStart", self.startVertex)
        self.ref("stop1_face", point, "AttachmentSupport", self.stopFace, Attached())


class PartialBaseLengthened(PartialBase):
    """The block's lines are moved: 1.5 times as long."""

    def edit(self, doc):
        self.length = 90
        L, W, H, R = self.dims()
        m.moveRectangle(doc.Profile, 0, 0, L, W)


class PartialBaseFrontLineRedrawn(PartialBase):
    """The front line is deleted and drawn again in place, the other way round."""

    def edit(self, doc):
        L, W, H, R = self.dims()
        doc.Profile.delGeometry(0)
        doc.Profile.addGeometry(Part.LineSegment(V(L, 0, 0), V(0, 0, 0)), False)


class PartialBaseStartLineRedrawn(PartialBase):
    """The end line at x 0 (which makes the start vertex with the front line) is deleted and drawn
    again in place."""

    def edit(self, doc):
        L, W, H, R = self.dims()
        doc.Profile.delGeometry(3)
        doc.Profile.addGeometry(Part.LineSegment(V(0, W, 0), V(0, 0, 0)), False)
