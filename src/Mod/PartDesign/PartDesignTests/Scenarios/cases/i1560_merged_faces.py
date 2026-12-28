# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1560, second step: the pieces of a disc's rim on a face merged from several
(`notes/closed-rim-ends-1560.md`, section Merged faces): such a face has a name after each face it
came from, and the ones that say which edges bound it hold their order. The models and what the
references must do are those of `i1560_closed_rim`."""

import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import OwnOrBroken, Scenario, edge
from PartDesignTests.Scenarios.cases.i1560_closed_rim import RimUnderABar, RimUnderAHalfBar

V = App.Vector



class RimMergedHalfBarGrows5(RimUnderAHalfBar):
    __doc__ = RimUnderABar.__doc__ + (
        " The bar on one side only and as high as the disc, flush with its two faces: the top is one"
        " face made of the disc's and the bar's. The radius grows by 5 %."
    )
    under, tall = 10.0, 10.0
    REFS = ("long",)
    end = {"r": 21.0}


class RimMergedHalfBarGrows1(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__.replace("5 %", "1 %")
    end = {"r": 20.2}


class RimMergedHalfBarBinderGrows5(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__ + " The reference holds a binder with that piece alone."
    THROUGH_BINDER = True


class RimMergedHalfBarSketchGrows5(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__ + " A sketch projects the piece."
    IN_SKETCH = True


class RimMergedHalfBarSeamTurned180(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__.split(" The radius")[0] + (
        " The circle's sketch turned 180 degrees: the seam splits the long piece."
    )
    end = {"disc": 180.0}
    GONE = ("long",)


class RimMergedHalfBarFlippedGrows5(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__ + (
        " The circle's sketch turned over about X in the same edit, the pad reversed."
    )
    end = {"over": "X", "r": 21.0}


class RimMergedHalfBarTurned180(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__.split(" The radius")[0] + (
        " Circle and bar turned 180 degrees together: the piece went with them."
    )
    end = {"disc": 180.0, "bar": 180.0}


class RimMergedHalfBarNoLongerFlush(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__ + (
        " In the same edit the bar goes 1 up: the top is the disc's own face again."
    )
    TRADES = True

    def place(self):
        self.under = 9.0 if self.edited else 10.0
        super().place()


class RimMergedAndSplit(RimMergedHalfBarGrows5):
    __doc__ = RimMergedHalfBarGrows5.__doc__.split(" The radius")[0] + (
        " A slot along Y, 4 wide and 2 deep, splits that top face at X = `slot`. `left` is the rim's"
        " stretch beyond the slot, at -X. The radius grows by 5 %. The two parts of the top come from"
        " one face: the reference holds its own stretch or breaks, never one on the slot's other"
        " side."
    )
    REFS = ("left",)
    TRADES = True
    end = {"r": 21.0}
    slot, slotEnd = -8.0, -8.0

    def middle(self, name):
        return 180.0 if name == "left" else super().middle(name)

    def build(self, doc):
        refs, self.REFS = self.REFS, ()
        super().build(doc)
        self.REFS = refs
        body = self.pad.getParentGeoFeatureGroup()
        s = self.scale
        self.slotSketch = body.newObject("Sketcher::SketchObject", "SlotSketch")
        corners = [V(x * s, y * s, 0) for x, y in ((-2, -40), (2, -40), (2, 40), (-2, 40))]
        for i in range(4):
            self.slotSketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
        cut = body.newObject("PartDesign::Pocket", "Slot")
        cut.Profile = self.slotSketch
        cut.Length = 2.0 * s
        self.place()
        doc.recompute()
        for name in self.REFS:
            expect = self.expectation(name)
            point = body.newObject("PartDesign::Point", name)
            point.AttachmentSupport = [(cut, self.names(cut, expect())[0])]
            point.MapMode = "CenterOfMass"
            self.ref(name, point, "AttachmentSupport", expect)
        doc.recompute()

    def place(self):
        super().place()
        if hasattr(self, "slotSketch"):
            s, x = self.scale, self.slotEnd if self.edited else self.slot
            turn = App.Rotation(V(0, 0, 1), self.value("bar"))
            foot = turn.multVec(V(x * s, 0, 0)) + V(0, 0, self.H * s)
            self.slotSketch.Placement = App.Placement(foot, turn)


class RimMergedAndSplitSlotMoved(RimMergedAndSplit):
    __doc__ = RimMergedAndSplit.__doc__ + " The slot moves by 6 in the same edit."
    slotEnd = -2.0


class RimMergedAndSplitSeamTurned180(RimMergedAndSplit):
    __doc__ = RimMergedAndSplit.__doc__ + " The circle's sketch turns 180 degrees too: `left` is split."
    end = {"disc": 180.0, "r": 21.0}
    GONE = ("left",)


class RimPadFlushRodPasses(Scenario):
    """A disc (radius 20, 10 high) with a round rod along Y, radius 1, half sunk in its top at X =
    `rod`: the top is in two pieces that touch only the rod's one face, so only their order tells
    them apart. Tall blocks stand on y > 0 and on x > 6, y < 0, past the rim, and a pad flush with
    the top stands inside the disc at x -5 to 0, y -10 to -5: the top's piece there has the pad's
    name too. The reference is the top rim's stretch along that piece. The edit takes the rod from
    the pad's +X side to its -X side and turns the circle's seam under the rod's other end: the
    order's names pass to the other pieces, the pad's name stays with the pad. The rim's stretch
    along the pad's piece still holds the point where the reference was; that one or a break. (A
    break when written: the piece loses its other names, so the face isn't the recorded one.)"""

    area = "twins"
    CLASSES = ("A",)
    AXES = ("M1", "E1")
    ISSUE = "ops#1560"
    FOUND_BY = "ops#1560 skeptic, second step"
    TIER = "F"
    SIZE = 40
    SCALE = 1.0
    REFS = ("held",)
    COVERED = False

    def box(self, body, name, x0, x1, y0, y1, z0, z1):
        s = self.scale
        sketch = body.newObject("Sketcher::SketchObject", name + "Sketch")
        sketch.Placement = App.Placement(V(0, 0, z0 * s), App.Rotation())
        corners = [V(x * s, y * s, 0) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
        pad = body.newObject("PartDesign::Pad", name)
        pad.Profile = sketch
        pad.Length = (z1 - z0) * s
        return pad

    def place(self, x, seam):
        s = self.scale
        self.disc.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), seam))
        along = App.Rotation(V(1, 0, 0), 90)
        self.rodSketch.Placement = App.Placement(V(x * s, 0, 10 * s), along)

    def held(self):
        a, s = math.radians(230.0), self.scale
        return edge(curve="circle", contains=V(20 * math.cos(a) * s, 20 * math.sin(a) * s, 10 * s))

    def expectation(self):
        return OwnOrBroken(self.held()) if self.edited else self.held()

    def build(self, doc):
        s = self.scale
        self.edited = False
        body = doc.addObject("PartDesign::Body", "Body")
        self.disc = body.newObject("Sketcher::SketchObject", "Disc")
        self.disc.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 20 * s), False)
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = self.disc
        pad.Length = 10 * s
        self.rodSketch = body.newObject("Sketcher::SketchObject", "RodSketch")
        self.rodSketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 1 * s), False)
        rod = body.newObject("PartDesign::Pad", "Rod")
        rod.Profile = self.rodSketch
        rod.Length = 60 * s
        rod.Midplane = True
        self.place(5.0, 75.0)
        self.box(body, "Back", -30, 30, 0, 30, 5, 20)
        self.box(body, "Side", 6, 30, -30, 0, 5, 20)
        last = self.box(body, "Flush", -5, 0, -10, -5, 5, 10)
        if self.COVERED:
            last = self.box(body, "Cover", -30, -19, -30, 1, 5, 20)
        doc.recompute()
        point = body.newObject("PartDesign::Point", "Held")
        point.AttachmentSupport = [(last, self.names(last, self.held())[0])]
        point.MapMode = "CenterOfMass"
        self.ref("held", point, "AttachmentSupport", self.expectation)
        doc.recompute()

    def edit(self, doc):
        self.edited = True
        self.place(-18.9, 200.0)
        doc.recompute()


class RimPadFlushRodPassesCovered(RimPadFlushRodPasses):
    __doc__ = RimPadFlushRodPasses.__doc__ + (
        " One more tall block covers x < -19: the rim's sliver beyond the rod is gone after the edit."
    )
    COVERED = True
