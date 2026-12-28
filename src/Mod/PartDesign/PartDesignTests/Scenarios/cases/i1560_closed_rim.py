# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1560: the pieces of a disc's rim under a bar, told apart only by their order from the rim's
seam (`<k>of<n>`, MOD,ORD,CLS). At a size edit that leaves the seam between the same pieces a piece
that is the only edge its two faces share must be kept; the pieces under the bar may break. An edit that takes the seam past a piece, or that
reverses the circle's sense, trades the names (ops#554): there a reference must hold its own piece
or break loudly, whatever sits at its old place."""

import math

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (
    BROKEN,
    ExternalCoincides,
    OwnOrBroken,
    Scenario,
    edge,
)
from PartDesignTests.Scenarios.cases.review390r2_groove import GroovedDisk

V = App.Vector


class RimUnderABar(Scenario):
    """A pad of a circle of radius `r` about the origin, 10 high; on its top face stands a bar 6
    wide, 5 high, along X from `x0` to 30 (past the rim). `disc` turns the circle's sketch about Z,
    and with it the rim's seam (at +X unturned), `bar` turns the bar's sketch, `shift` moves the
    bar in its own Y, `over` turns the circle's sketch over about X or Y (the circle's sense; about
    Y its seam goes to -X), the pad going the other way, so that the solid stays; `fromTop` puts
    the circle's sketch at the pad's top, the pad going down; `whole` turns the finished model,
    both sketches with it. The references (datum points at the centre of mass) hold rim pieces,
    named by where they lie from the bar:
    `side_p` and `side_m`, the long pieces at its +Y and -Y side (bar right across); `long`, the
    one long piece (bar on one side); `in_p` and `in_m`, the pieces under the bar's +X end, above
    and below the seam; `back`, the piece under its -X end; `long_p` and `long_m`, the long
    piece's parts above and below a seam at -X."""

    abstract = True
    area = "twins"
    CLASSES = ("A",)
    AXES = ("M1", "E1")
    ISSUE = "ops#1560"
    FOUND_BY = "ops#1560 design"
    TIER = "F"
    SIZE = 40
    SCALE = 1.0
    H, WIDE = 10.0, 6.0
    x0 = -30.0
    under, tall = 0.0, 5.0  # how far the bar goes below the disc's top face, and its height
    REFS = ("side_p", "side_m", "in_p", "in_m", "back")
    start = {}
    end = {}
    THROUGH_BINDER = False  # each reference holds a binder that carries the one edge
    IN_SKETCH = False  # each reference is a sketch's external geometry, not a datum point's
    TRADES = False  # the edit moves the seam past a piece, or reverses the order
    GONE = ()  # references whose piece the edit splits or joins
    # Pieces that may break at any edit: `in_p` and `in_m` share their two faces, `back` is the sole
    # edge of the disc's side and the bar's bottom at -X if that face's name holds no order
    MAY_BREAK = ("in_p", "in_m", "back")

    def value(self, key):
        plain = {"r": 20.0, "disc": 0.0, "bar": 0.0, "shift": 0.0, "over": None, "fromTop": False}
        plain["whole"] = (V(0, 0, 1), 0)
        return {**plain, **self.state}[key]

    def middle(self, name):
        """The angle of the middle of a piece, from the bar's own X."""
        r, shift = self.value("r"), self.value("shift")
        up = math.degrees(math.asin((shift + self.WIDE / 2) / r))
        low = math.degrees(math.asin((shift - self.WIDE / 2) / r))
        seam = self.value("disc") - self.value("bar")
        return {
            "side_p": 90.0,
            "side_m": 270.0,
            "long": 180.0,
            "back": 180.0,
            "in_p": (up + seam) / 2,
            "long_p": (up + 180.0) / 2,
            "long_m": (low - 180.0) / 2,
            "in_m": (low + seam) / 2,
        }[name]

    def piece(self, name):
        s = self.scale
        a = math.radians(self.middle(name) + self.value("bar"))
        r = self.value("r")
        at = V(r * math.cos(a) * s, r * math.sin(a) * s, self.H * s)
        return edge(curve="circle", contains=self.turned().multVec(at))

    def expectation(self, name):
        def expect():
            if self.edited and name in self.GONE:
                return BROKEN
            own = self.piece(name)
            loud = self.TRADES or name in self.MAY_BREAK
            return OwnOrBroken(own) if self.edited and loud else own

        return expect

    def turned(self):
        return App.Rotation(*self.value("whole"))

    def place(self):
        s = self.scale
        z = App.Rotation(V(0, 0, 1), self.value("disc"))
        axis, top = self.value("over"), self.value("fromTop")
        over = App.Rotation(V(0, 1, 0) if axis == "Y" else V(1, 0, 0), 180 if axis else 0)
        at = V(0, 0, self.H * s if top else 0)
        whole = App.Placement(V(0, 0, 0), self.turned())
        self.disc.Placement = whole.multiply(App.Placement(at, z.multiply(over)))
        self.pad.Reversed = bool(axis) != top
        geo = self.disc.Geometry
        geo[0].Radius = self.value("r") * s
        self.disc.Geometry = geo
        turn = App.Rotation(V(0, 0, 1), self.value("bar"))
        foot = V(0, 0, (self.H - self.under) * s)
        foot += turn.multVec(V(0, self.value("shift") * s, 0))
        self.barSketch.Placement = whole.multiply(App.Placement(foot, turn))

    def build(self, doc):
        s = self.scale
        self.edited = False
        self.state = self.start
        body = doc.addObject("PartDesign::Body", "Body")
        self.disc = body.newObject("Sketcher::SketchObject", "Disc")
        self.disc.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 20 * s), False)
        self.pad = body.newObject("PartDesign::Pad", "Pad")
        self.pad.Profile = self.disc
        self.pad.Length = self.H * s
        self.barSketch = body.newObject("Sketcher::SketchObject", "BarSketch")
        w = self.WIDE / 2
        corners = [V(x * s, y * s, 0) for x, y in ((self.x0, -w), (30, -w), (30, w), (self.x0, w))]
        for i in range(4):
            self.barSketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
        bar = body.newObject("PartDesign::Pad", "Bar")
        bar.Profile = self.barSketch
        bar.Length = self.tall * s
        self.place()
        doc.recompute()
        for name in self.REFS:
            expect = self.expectation(name)
            support, sub = bar, self.names(bar, expect())[0]
            if self.THROUGH_BINDER:
                binder = body.newObject("PartDesign::SubShapeBinder", name + "Binder")
                binder.Support = [(bar, (sub,))]
                doc.recompute()
                support, sub = binder, "Edge1"
            if self.IN_SKETCH:
                use = body.newObject("Sketcher::SketchObject", name)
                use.Placement = App.Placement(V(0, 0, self.H * s), App.Rotation())
                use.addExternal(support.Name, sub)
                self.ref(name, use, "ExternalGeometry", expect, ExternalCoincides())
                continue
            point = body.newObject("PartDesign::Point", name)
            point.AttachmentSupport = [(support, sub)]
            point.MapMode = "CenterOfMass"
            self.ref(name, point, "AttachmentSupport", expect)
        doc.recompute()

    def edit(self, doc):
        self.state = self.end
        self.edited = True
        self.place()
        doc.recompute()


class RimUnderAHalfBar(RimUnderABar):
    __doc__ = RimUnderABar.__doc__
    abstract = True
    x0 = 5.0
    REFS = ("long", "in_p", "in_m")


# A size edit: the seam stays between the same two pieces, nothing trades.


class RimBarAcrossGrows1(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + " The radius grows by 1 %."
    end = {"r": 20.2}


class RimBarAcrossGrows5(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + " The radius grows by 5 %."
    end = {"r": 21.0}


class RimHalfBarGrows1(RimUnderAHalfBar):
    __doc__ = RimUnderABar.__doc__ + " The bar on one side only; the radius grows by 1 %."
    end = {"r": 20.2}


class RimHalfBarGrows5(RimUnderAHalfBar):
    __doc__ = RimUnderABar.__doc__ + " The bar on one side only; the radius grows by 5 %."
    end = {"r": 21.0}


class RimHalfBarBinderGrows5(RimUnderAHalfBar):
    __doc__ = RimHalfBarGrows5.__doc__ + " The reference holds a binder with that piece alone."
    REFS = ("long",)
    THROUGH_BINDER = True
    end = {"r": 21.0}


class RimHalfBarSketchGrows5(RimUnderAHalfBar):
    __doc__ = RimHalfBarGrows5.__doc__ + " A sketch projects the piece."
    REFS = ("long",)
    IN_SKETCH = True
    end = {"r": 21.0}


class RimHalfBarBinderSketchGrows5(RimHalfBarSketchGrows5):
    __doc__ = RimHalfBarSketchGrows5.__doc__ + " It takes it from a binder with that piece alone."
    THROUGH_BINDER = True


# The seam passes pieces, or the order is reversed. The count is the same in each.


class RimBarAcrossSeamTurned180(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + (
        " The circle's sketch alone turned 180 degrees: the solid doesn't change, the seam goes to"
        " the bar's other end. Each long piece's old name is now on its twin, and each stands"
        " exactly where its twin's name was."
    )
    REFS = ("side_p", "side_m")
    end = {"disc": 180.0}
    TRADES = True


class RimBarAcrossSeamTurned180Grows1(RimUnderABar):
    __doc__ = RimBarAcrossSeamTurned180.__doc__ + " The radius grows by 1 % in the same edit."
    REFS = ("side_p", "side_m")
    end = {"disc": 180.0, "r": 20.2}
    TRADES = True


class RimBarAcrossAllTurned180(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + (
        " Circle and bar turned 180 degrees together: the solid is the one of"
        " RimBarAcrossSeamTurned180, but each piece went with the bar to its twin's old place."
    )
    REFS = ("side_p", "side_m")
    end = {"disc": 180.0, "bar": 180.0}
    TRADES = True


class RimBarAcrossBarTurned20(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + (
        " The bar alone turned 20 degrees: the seam didn't move, but the bar's end left it. The"
        " count stays five, and the numbers go to other pieces."
    )
    REFS = ("side_p", "back")
    end = {"bar": 20.0}
    TRADES = True


class RimBarAcrossFlipped(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + (
        " The circle's sketch turned over about X, the pad reversed: the seam and the solid stay,"
        " the circle's sense may turn, and with it the order."
    )
    end = {"over": "X"}
    TRADES = True


class RimBarAcrossFlippedGrows1(RimUnderABar):
    __doc__ = RimBarAcrossFlipped.__doc__ + " The radius grows by 1 % in the same edit."
    end = {"over": "X", "r": 20.2}
    TRADES = True


class RimHalfBarSeamTurned180(RimUnderAHalfBar):
    __doc__ = RimUnderABar.__doc__ + (
        " The bar on one side only; the circle's sketch turned 180 degrees: the seam leaves the bar"
        " and splits the long piece, the two pieces under the bar join. The count stays three."
    )
    end = {"disc": 180.0}
    GONE = ("long", "in_p", "in_m")


class RimHalfBarShiftedOffTheSeam(RimUnderAHalfBar):
    __doc__ = RimUnderABar.__doc__ + (
        " The bar on one side only, moved 5 in Y off the seam, which didn't move: the seam now"
        " splits the long piece and the pieces under the bar join. The count stays three."
    )
    end = {"shift": 5.0}
    GONE = ("long", "in_p", "in_m")


# The seam goes to the bar's other end, or to the other stretch: the piece found there lies between
# the same faces (the design's first version passed these).


class RimBarAcrossSeamTurned175(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + (
        " The circle's sketch turned 175 degrees: the seam goes under the bar's -X end and splits"
        " `back`; the pieces under the +X end join into one between the same two sides."
    )
    REFS = ("back", "in_p", "in_m")
    end = {"disc": 175.0}
    GONE = ("back", "in_p", "in_m")


class RimBarAcrossTurnedOverY(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + (
        " The circle's sketch turned over about Y, the pad reversed: the seam goes to -X and the"
        " circle's sense turns, so the numbers run from the other end the other way round."
    )
    end = {"over": "Y"}
    GONE = ("back", "in_p", "in_m")
    TRADES = True


class RimBarAcrossTurnedOverYGrows5(RimUnderABar):
    __doc__ = RimBarAcrossTurnedOverY.__doc__ + " The radius grows by 5 % in the same edit."
    end = {"over": "Y", "r": 21.0}
    GONE = ("back", "in_p", "in_m")
    TRADES = True


class RimThroughRibPadFromTheTop(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + (
        " The bar is a rib on one side, past both rims, the seam at -X. The circle's sketch goes to"
        " the pad's top, the pad down: the solid stays, the top rim is now the sketch's own. The"
        " reference holds its piece of the top rim or breaks, never the bottom rim's."
    )
    x0, under, tall = 15.0, 15.0, 20.0
    REFS = ("long_p", "long_m")
    start = {"disc": 180.0}
    end = {"disc": 180.0, "fromTop": True}
    TRADES = True


# The whole model turned (the design's second version read the direction in space).


class RimBarAcrossAllTurnedOver(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + " The whole model turned over about Y, each piece with it."
    end = {"whole": (V(0, 1, 0), 180)}
    TRADES = True


class RimBarAcrossAllTurnedOverSeamTurned175(RimUnderABar):
    __doc__ = RimBarAcrossAllTurnedOver.__doc__ + (
        " In the same edit the circle's sketch turns 175 degrees in its plane: `back` is split, and"
        " the joined piece at the bar's other end stands where a turn-over would show it."
    )
    REFS = ("back", "in_p", "in_m")
    end = {"whole": (V(0, 1, 0), 180), "disc": 175.0}
    GONE = ("back", "in_p", "in_m")


class RimBarAcrossAllTurned90(RimUnderABar):
    __doc__ = RimUnderABar.__doc__ + " The whole model turned 90 degrees about X."
    end = {"whole": (V(1, 0, 0), 90)}
    TRADES = True


class RimThroughRibAllTurnedOver(RimUnderABar):
    __doc__ = RimThroughRibPadFromTheTop.__doc__.split(" The bar is a rib")[0] + (
        " The bar is a rib on one side, past both rims, the seam at -X: one stretch in two parts."
        " The whole model turned over about X, the rib's axis: the parts change places."
    )
    x0, under, tall = 15.0, 15.0, 20.0
    REFS = ("long_p", "long_m")
    start = {"disc": 180.0}
    end = {"disc": 180.0, "whole": (V(1, 0, 0), 180)}
    TRADES = True


# A face merged from several (`notes/closed-rim-ends-1560.md`, section Merged faces): it has a name
# after each face it came from, and the ones that say which edges bound it hold their order.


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


class GrooveSeamToTheOtherArc(GroovedDisk):
    __doc__ = GroovedDisk.__doc__ + (
        " ops#1560: the disk's sketch turned from 90 to 270 degrees: the seam goes from the y > 0"
        " arc to the y < 0 one. The y < 0 arc is split; the y > 0 arc is whole, between the same"
        " single face at both ends."
    )
    ISSUE = "ops#1560"
    FOUND_BY = "ops#1560 design"
    REFS = ("rim_m",)
    start = (0.0, 3.0, 90.0)
    end = (0.0, 3.0, 270.0)

    def rim(self, sign):
        return BROKEN if self.state == self.end else super().rim(sign)
