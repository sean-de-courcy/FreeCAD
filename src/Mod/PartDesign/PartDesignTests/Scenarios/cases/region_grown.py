# SPDX-License-Identifier: LGPL-2.1-or-later
"""Corpus cases (ops#1455, design N): the sketch region of a pad gains an edge.

A block x -20..20, y 0..30, z 0..10. A rectangle x -8..8, z 4..16 in the plane y = 5, padded 15 to
y = 20: above the block it is a boss whose start cap (y = 5) and far cap (y = 20) each meet the
block's top in an edge. The rectangle's top line is then split in two: the region has another name
but is the same region (a hole drawn in it changes no name), so the edge on its cap is the same
edge, without a warning, also when the plane moves 3 along y in the same edit."""

import FreeCAD as App

from PartDesignTests.Scenarios.harness import (
    Chamfered,
    ExternalCoincides,
    Scenario,
    edge,
)
from PartDesignTests.Scenarios import models as m

V = App.Vector


class RegionGrownStartCap(Scenario):
    """A chamfer on the start cap's edge; the top line is split and the plane moves."""

    area = "splits"
    CLASSES = ("B",)
    AXES = ("M2", "E2")
    ISSUE = "ops#1455"
    FOUND_BY = "port"
    TIER = "F"
    REFS = ("chamfer",)
    far = False
    moves = True

    def capEdge(self):
        y = self.y + (15 if self.far else 0)
        return edge(curve="line", direction=(1, 0, 0), contains=V(0, y, 10))

    def placement(self):
        return App.Placement(V(0, self.y, 0), m.rotationFromAxes((1, 0, 0), (0, 0, 1)))

    def build(self, doc):
        self.y = 5
        body = m.body(doc)
        m.pad(body, m.sketch(doc, "Base", m.rectangle(-20, 0, 20, 30), body), 10, "Block")
        region = m.sketch(
            doc, "Region", m.rectangle(-8, 4, 8, 16), body, placement=self.placement()
        )
        boss = m.pad(body, region, 15, "Boss")
        boss.Reversed = True
        doc.recompute()
        self.consumer(doc, body, boss)

    def consumer(self, doc, body, boss):
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (boss, self.names(boss, self.capEdge()))
        chamfer.Size = 1
        self.ref("chamfer", chamfer, "Base", self.capEdge, Chamfered(1))

    def grow(self, sketch):
        sketch.split(2, V(1, 16, 0))

    def edit(self, doc):
        self.grow(doc.Region)
        if self.moves:
            self.y = 8
            doc.Region.Placement = self.placement()


class RegionGrownInPlace(RegionGrownStartCap):
    """The split alone: the edge stays where it was."""

    moves = False


class RegionGrownFarCap(RegionGrownStartCap):
    """The chamfer on the far cap's edge."""

    far = True


class RegionGrownHole(RegionGrownStartCap):
    """A control: the region gains a hole, which is not in its name."""

    def grow(self, sketch):
        sketch.addGeometry(m.rectangle(-3, 11, 3, 14), False)


class RegionGrownExternal(RegionGrownStartCap):
    """A later sketch projects the start cap's edge."""

    REFS = ("external",)

    def consumer(self, doc, body, boss):
        use = m.sketch(doc, "Use", [], body, z=10)
        use.addExternal(boss.Name, self.names(boss, self.capEdge())[0])
        self.ref("external", use, "ExternalGeometry", self.capEdge, ExternalCoincides())
