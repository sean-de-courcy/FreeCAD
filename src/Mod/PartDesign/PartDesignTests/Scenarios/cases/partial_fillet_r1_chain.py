# SPDX-License-Identifier: LGPL-2.1-or-later
"""Review prff1088-r1: a partial fillet (ops#1088) on a tangent chain (line, R 8 arc, line) whose
stop moves from one line to the other, and a partial fillet whose base sketch is edited."""

import math

import Part

from PartDesignTests.Scenarios.harness import BROKEN, Attached, Scenario, X, Y, edge, face, vertex
from PartDesignTests.Scenarios import models as m

V = m.V


class PartialChain(Scenario):
    """The top outline along y 0 is a line x 0..52, an R 8 arc, and a line at x 60, y 8..20
    (L = 64 + 4 pi); R 2, positions from (0, 0, H)."""

    abstract = True
    area = "dressup"
    CLASSES = ("D",)
    ISSUE = "ops#1088"
    FOUND_BY = "review prff1088-r1"
    TIER = "F"
    SIZE = 60
    SCALE = 1.0
    AXES = ("M1", "E5", "X4:60")
    first = 0.95

    def k(self):
        return self.scale

    def stop(self):
        """The stop: ('x', x) on the first line or ('y', y) on the second"""
        k = self.k()
        at = self.first * (64 + 4 * math.pi) * k
        if at < 52 * k:
            return "x", at
        assert at > (52 + 4 * math.pi) * k
        return "y", 8 * k + at - (52 + 4 * math.pi) * k

    def stopFace(self):
        k = self.k()
        R, H = 2 * k, 10 * k
        which, at = self.stop()
        if which == "x":
            return face("plane", contains=(at, 0.1 * R, H - 0.1 * R))
        return face("plane", contains=(60 * k - 0.1 * R, at, H - 0.1 * R))

    def round1Top(self):
        k = self.k()
        return edge("line", direction=X, through=(0, 2 * k, 10 * k))

    def round1Face(self):
        k = self.k()
        d = 2 * k / math.sqrt(2)
        return face("cylinder", contains=(k, 2 * k - d, 8 * k + d))

    def round2Top(self):
        k = self.k()
        if self.stop()[0] == "x":
            return BROKEN
        return edge("line", direction=Y, through=(58 * k, 0, 10 * k))

    def round2Face(self):
        k = self.k()
        d = 2 * k / math.sqrt(2)
        if self.stop()[0] == "x":
            return BROKEN
        return face("cylinder", contains=(58 * k + d, 10 * k, 8 * k + d))

    def torus(self):
        return BROKEN if self.stop()[0] == "x" else face("toroid")

    def startArc(self):
        k = self.k()
        return edge("circle", center=(0, 2 * k, 8 * k))

    ELEMENTS = {
        "stop1_face": "stopFace",
        "round1_top": "round1Top",
        "round1_face": "round1Face",
        "round2_top": "round2Top",
        "round2_face": "round2Face",
        "torus": "torus",
        "start_arc": "startArc",
    }

    def build(self, doc):
        k = self.k()
        body = m.body(doc)
        points = [(60, 8), (60, 20), (0, 20), (0, 0), (52, 0)]
        geometry = m.polyline([(x * k, y * k) for x, y in points])
        geometry.append(
            Part.ArcOfCircle(Part.Circle(V(52 * k, 8 * k, 0), V(0, 0, 1), 8 * k), -math.pi / 2, 0)
        )
        profile = m.sketch(doc, "Profile", geometry, body)
        pad = m.pad(body, profile, 10 * k)
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        top = edge("line", direction=X, through=(0, 0, 10 * k))
        fillet.Base = (pad, list(self.names(pad, top)))
        fillet.Radius = 2 * k
        fillet.Partial = True
        fillet.PartialStart = (pad, list(self.names(pad, vertex((0, 0, 10 * k)))))
        fillet.PartialFirstFraction = self.first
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


class ChainStopBackOverTheArc(PartialChain):
    """The stop at 0.95 L (on the second line) goes back to 0.25 L (on the first): the arc's and
    the second line's rounds are gone."""

    REFS = ("stop1_face", "round1_top", "round1_face", "round2_top", "round2_face", "torus", "start_arc")

    def edit(self, doc):
        self.first = 0.25
        doc.Fillet.PartialFirstFraction = 0.25


class ChainStopOnOverTheArc(PartialChain):
    """The stop at 0.25 L (on the first line) goes on to 0.95 L (on the second)."""

    REFS = ("stop1_face", "round1_top", "round1_face", "start_arc")
    first = 0.25

    def edit(self, doc):
        self.first = 0.95
        doc.Fillet.PartialFirstFraction = 0.95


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
