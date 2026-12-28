"""ops#1472: a twin edge's end faces in the record (`notes/rim-twin-ends-1472.md`). The ribbed boss
of ops#1464 (two half-disk Pads, radial ribs padded the same height cut its top rim, a Fillet or
Chamfer on one rim piece), with the edits the reviews of fork PR 740 built against a bind of a
source twin at its place (reviews pr740-r1, pr740-r1-s and pr740-r2), and the end-face cases of
ops#1472. A rim piece renamed by Pad2's Refine, its bounding ribs kept, should resolve; a motion of
the ribs onto the place, a redrawn rib or a split piece must break or follow the piece between the
same ribs. Designed geometry only; the expectation is the edge at the referenced point on the
edited model."""


import math
import os
import re
import tempfile
import zipfile

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import (BROKEN, Chamfered, Filleted, Reopens, Scenario, edge,
                                               expectedNames)
from PartDesignTests.Scenarios import models as m

V = App.Vector

def rib(angle, r0, r1, w):
    """A radial rib rectangle at `angle` degrees, from radius r0 to r1, width w."""
    a = math.radians(angle)
    d = V(math.cos(a), math.sin(a), 0)
    n = V(-d.y, d.x, 0)
    pts = [d * r0 + n * (w / 2), d * r1 + n * (w / 2), d * r1 - n * (w / 2), d * r0 - n * (w / 2)]
    return [Part.LineSegment(pts[i], pts[(i + 1) % 4]) for i in range(4)]


def halfDisk(r, sign):
    c = Part.Circle(V(0, 0, 0), V(0, 0, 1), r)
    if sign > 0:
        arc = Part.ArcOfCircle(c, -math.pi / 2, math.pi / 2)
    else:
        arc = Part.ArcOfCircle(c, math.pi / 2, 3 * math.pi / 2)
    return [arc, Part.LineSegment(V(0, -r, 0), V(0, r, 0))]


class LooseFilleted(Filleted):
    """Filleted, its volume and area compared to 1e-5 relative: the fillet's solid differs from
    Part's by ~3e-7 relative on these rims, while another set of rim pieces differs by >1e-4."""

    def compare(self, scenario, consumer, target, expectation):
        base = consumer.BaseFeature.Shape
        edges = [base.getElement(n) for n in expectedNames(expectation, base)]
        a, b = consumer.Shape, self.oracle(base, edges)
        if a.isNull() or b.isNull() or not a.Solids or not b.Solids:
            return False, "no solid"
        for label, x, y in (("volume", a.Volume, b.Volume), ("area", a.Area, b.Area)):
            if abs(x - y) > (1e-5 if label == "volume" else 3e-4) * max(1.0, abs(y)):
                return False, f"{label} {x:.6f} != {y:.6f}"
        return True, ""


class RimRefineBase(Scenario):
    abstract = True
    area = "twins"
    CLASSES = ("A", "D")
    AXES = ("M1", "E6", "X4:60")
    ISSUE = "ops#1472"
    FOUND_BY = "review prc2f32o-r1"
    TIER = "F"
    SIZE = 30
    SCALE = 1
    REFS = ("fillet",)
    radius, height, size = 10, 20, 0.5
    ribs = (30, 60)          # rib angles, degrees
    at = 45                  # the referenced rim piece's point, degrees
    refineBefore, refineAfter = False, True
    expectBroken = False
    edited = False

    def target(self):
        R, H = self.s(self.radius, self.height)
        a = math.radians(self.at)
        return edge("circle", center=(0, 0, H), radius=R,
                    contains=(R * math.cos(a), R * math.sin(a), H))

    def expect(self):
        return BROKEN if (self.expectBroken and self.edited) else self.target()

    def build(self, doc):
        R, H = self.s(self.radius, self.height)
        body = m.body(doc)
        s1 = m.sketch(doc, "Half1", halfDisk(R, 1), body)
        p1 = m.pad(body, s1, H, "Pad1")
        p1.Refine = False
        s2 = m.sketch(doc, "Half2", halfDisk(R, -1), body)
        p2 = m.pad(body, s2, H, "Pad2")
        p2.Refine = self.refineBefore
        s3 = m.sketch(doc, "Ribs", self.cutters(R), body)
        p3 = m.pad(body, s3, H, "Ribs")
        p3.Refine = False
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (p3, self.names(p3, self.target()))
        fillet.Radius = self.s(self.size)
        self.ref("fillet", fillet, "Base", self.expect, LooseFilleted(self.s(self.size)))

    def cutters(self, R):
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        return geometry

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        self.edited = True



class RimBase(Scenario):
    abstract = True
    area = "twins"
    CLASSES = ("A", "D")
    AXES = ("M1", "E6", "X4:60")
    ISSUE = "ops#1472"
    FOUND_BY = "review pr740-r1"
    TIER = "F"
    SIZE = 30
    SCALE = 1
    REFS = ("fillet",)
    radius, height, size = 10, 20, 0.5
    ribs = (30, 60)
    at = 45
    turn = 0                 # the rib sketch's rotation by the edit, degrees
    refineBefore, refineAfter = False, True

    def target(self):
        R, H = self.s(self.radius, self.height)
        a = math.radians(self.at)
        return edge("circle", center=(0, 0, H), radius=R,
                    contains=(R * math.cos(a), R * math.sin(a), H))

    def build(self, doc):
        R, H = self.s(self.radius, self.height)
        body = m.body(doc)
        s1 = m.sketch(doc, "Half1", halfDisk(R, 1), body)
        p1 = m.pad(body, s1, H, "Pad1")
        p1.Refine = False
        s2 = m.sketch(doc, "Half2", halfDisk(R, -1), body)
        p2 = m.pad(body, s2, H, "Pad2")
        p2.Refine = self.refineBefore
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        s3 = m.sketch(doc, "Ribs", geometry, body)
        p3 = m.pad(body, s3, H, "Ribs")
        p3.Refine = False
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (p3, self.names(p3, self.target()))
        fillet.Radius = self.s(self.size)
        self.ref("fillet", fillet, "Base", self.target, LooseFilleted(self.s(self.size)))

    def turnRibs(self, doc):
        doc.Ribs.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), self.turn))
        self.at = self.at + self.turn

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        if self.turn:
            self.turnRibs(doc)


class RimTwinOntoPlaceRefined(RimBase):
    """Ribs at -60, -30, 0 and 150 (the pieces -60..-30 and -30..0 congruent); the fillet on the
    -30..0 piece; the edit turns Pad2's Refine on and the rib sketch by +30 degrees: the old piece
    is now 0..30, its twin (the old -60..-30 piece) at its saved place."""

    ribs = (-60, -30, 0, 150)
    at = -15
    turn = 30


class RimTwinOntoPlaceReopenedRefined(Reopens, RimTwinOntoPlaceRefined):
    """As above, saved and reopened first."""

    steps = ("reopen", "edit")


class RimTurnOnly(RimBase):
    """Control: the ribs turned by +30 only, no refine change."""

    ribs = (-60, -30, 0, 150)
    at = -15
    turn = 30

    def edit(self, doc):
        self.turnRibs(doc)


class RimSymmetricTurnRefined(RimBase):
    """Four ribs at 45..315, the fillet on the piece at 0; refine on and the ribs turned by 90 (one
    full spacing: I-T1 reads it as no turn, so the piece at the place is right)."""

    ribs = (45, 135, 225, 315)
    at = 0
    turn = 90

    def turnRibs(self, doc):
        doc.Ribs.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), self.turn))


class LooseChamfered(Chamfered):
    def compare(self, scenario, consumer, target, expectation):
        base = consumer.BaseFeature.Shape
        edges = [base.getElement(n) for n in expectedNames(expectation, base)]
        a, b = consumer.Shape, self.oracle(base, edges)
        if a.isNull() or b.isNull() or not a.Solids or not b.Solids:
            return False, "no solid"
        for label, x, y in (("volume", a.Volume, b.Volume), ("area", a.Area, b.Area)):
            if abs(x - y) > (1e-5 if label == "volume" else 3e-4) * max(1.0, abs(y)):
                return False, f"{label} {x:.6f} != {y:.6f}"
        return True, ""



class _Case:
    """Mixin marking the case as the reviewer's."""

    FOUND_BY = "review pr740-r1-s"
    ISSUE = "ops#1472"
    CLASSES = ("D",)
    AXES = ("M1", "E6", "X4:60")
    TIER = "F"


class ChamferRefined(_Case, RimRefineBase):
    """The rim piece between ribs at 30 and 60 degrees, a chamfer on it, refine turned on."""

    def build(self, doc):
        R, H = self.s(self.radius, self.height)
        body = m.body(doc)
        s1 = m.sketch(doc, "Half1", halfDisk(R, 1), body)
        p1 = m.pad(body, s1, H, "Pad1")
        p1.Refine = False
        s2 = m.sketch(doc, "Half2", halfDisk(R, -1), body)
        p2 = m.pad(body, s2, H, "Pad2")
        p2.Refine = self.refineBefore
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        s3 = m.sketch(doc, "Ribs", geometry, body)
        p3 = m.pad(body, s3, H, "Ribs")
        p3.Refine = False
        doc.recompute()
        ch = body.newObject("PartDesign::Chamfer", "Chamfer")
        ch.Base = (p3, self.names(p3, self.target()))
        ch.Size = self.s(self.size)
        self.ref("chamfer", ch, "Base", self.expect, LooseChamfered(self.s(self.size)))

    REFS = ("chamfer",)


class ChamferLoneRefined(ChamferRefined):
    ribs = (90, 270)
    at = 0


class MirroredRibsRefined(_Case, RimRefineBase):
    """The ribs padded, then mirrored about the XZ plane (ribs at -30 and -60 too); the fillet on the
    original piece at 45 (Fillet's base is the Mirrored)."""

    def build(self, doc):
        R, H = self.s(self.radius, self.height)
        body = m.body(doc)
        s1 = m.sketch(doc, "Half1", halfDisk(R, 1), body)
        p1 = m.pad(body, s1, H, "Pad1")
        p1.Refine = False
        s2 = m.sketch(doc, "Half2", halfDisk(R, -1), body)
        p2 = m.pad(body, s2, H, "Pad2")
        p2.Refine = self.refineBefore
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        s3 = m.sketch(doc, "Ribs", geometry, body)
        p3 = m.pad(body, s3, H, "Ribs")
        p3.Refine = False
        doc.recompute()
        mir = doc.addObject("PartDesign::Mirrored", "Mirrored")
        mir.Originals = [p3]
        mir.MirrorPlane = (m.originFeature(body, "XZ_Plane"), [""])
        mir.Refine = False
        body.addObject(mir)
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (mir, self.names(mir, self.target()))
        fillet.Radius = self.s(self.size)
        self.ref("fillet", fillet, "Base", self.expect, LooseFilleted(self.s(self.size)))


class MirroredRibsUnrefined(MirroredRibsRefined):
    refineBefore, refineAfter = True, False


class RedrawnRibsRefined(_Case, RimRefineBase):
    """Composed: the refine on and the ribs redrawn (deleted and drawn again, the same lines)."""

    def edit(self, doc):
        doc.Pad2.Refine = True
        sk = doc.Ribs
        n = sk.GeometryCount
        sk.deleteAllGeometry()
        R, H = self.s(self.radius, self.height)
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        sk.addGeometry(geometry, False)
        self.edited = True


class RedrawnRibsUnrefined(RedrawnRibsRefined):
    refineBefore = True

    def edit(self, doc):
        doc.Pad2.Refine = False
        super_edit = RedrawnRibsRefined.edit
        # the same redraw, refine off
        sk = doc.Ribs
        sk.deleteAllGeometry()
        R, H = self.s(self.radius, self.height)
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        sk.addGeometry(geometry, False)
        self.edited = True


class RibsSlidRefined(_Case, RimRefineBase):
    """Composed: the refine on and the ribs rotated 1 degree about the axis (the piece's centre
    moves 0.17 mm of its 10 mm radius at scale 1): still the rim piece between the ribs."""

    slide = 1.0

    def target(self):
        R, H = self.s(self.radius, self.height)
        a = math.radians(self.at + (self.slide if self.edited else 0))
        return edge("circle", center=(0, 0, H), radius=R,
                    contains=(R * math.cos(a), R * math.sin(a), H))

    def edit(self, doc):
        doc.Pad2.Refine = True
        sk = doc.Ribs
        sk.deleteAllGeometry()
        R, H = self.s(self.radius, self.height)
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle + self.slide, R * 0.9, R * 1.5, R * 0.2)
        sk.addGeometry(geometry, False)
        self.edited = True


class RibsSlid5Refined(RibsSlidRefined):
    """As above, 5 degrees: the piece moved past the place tolerance; the piece at 45 now is the
    one between the ribs at 35 and 65, which still holds the point."""

    slide = 5.0


class FourRibsOnePieceMovedRefined(_Case, RimRefineBase):
    """Four ribs at 45/135/225/315 (pieces 90 degrees each), the fillet on the piece at 0. Composed
    edit: the refine on, the ribs at 45 and 315 moved to 15 and 345: the piece at 0 is now 30
    degrees long (centre unchanged), the neighbouring pieces longer. Geometrically the same piece
    shortened."""

    ribs = (45, 135, 225, 315)
    at = 0

    def edit(self, doc):
        doc.Pad2.Refine = True
        sk = doc.Ribs
        sk.deleteAllGeometry()
        R, H = self.s(self.radius, self.height)
        geometry = []
        for angle in (15, 135, 225, 345):
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        sk.addGeometry(geometry, False)
        self.edited = True


class ThreeRibsEdgeGoneRefined(_Case, RimRefineBase):
    """Ribs at 30 and 60 and a third at 45 added with the refine on: the piece between 30 and 60
    is split in two; no piece is left alone at the saved place (its midpoint is a rib's). The
    reference must break, or hold one of the two pieces only loudly."""

    expectBroken = True

    def edit(self, doc):
        doc.Pad2.Refine = True
        sk = doc.Ribs
        R, H = self.s(self.radius, self.height)
        sk.addGeometry(rib(45, R * 0.9, R * 1.5, R * 0.2), False)
        self.edited = True


class PolarRibsRefined(_Case, RimRefineBase):
    """The ribs (30, 60) padded and polar-patterned x4 about Z (copies at 120/150, 210/240,
    300/330); the fillet on the rim piece at `at` (the original's 45, or a copy's 135); the refine
    turned on."""

    at = 45

    def build(self, doc):
        R, H = self.s(self.radius, self.height)
        body = m.body(doc)
        s1 = m.sketch(doc, "Half1", halfDisk(R, 1), body)
        p1 = m.pad(body, s1, H, "Pad1")
        p1.Refine = False
        s2 = m.sketch(doc, "Half2", halfDisk(R, -1), body)
        p2 = m.pad(body, s2, H, "Pad2")
        p2.Refine = self.refineBefore
        geometry = []
        for angle in self.ribs:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        s3 = m.sketch(doc, "Ribs", geometry, body)
        p3 = m.pad(body, s3, H, "Ribs")
        p3.Refine = False
        doc.recompute()
        pat = doc.addObject("PartDesign::PolarPattern", "Polar")
        pat.Originals = [p3]
        pat.Axis = (s3, ["N_Axis"])
        pat.Angle = 360
        pat.Occurrences = 4
        pat.Refine = False
        body.addObject(pat)
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pat, self.names(pat, self.target()))
        fillet.Radius = self.s(self.size)
        self.ref("fillet", fillet, "Base", self.expect, LooseFilleted(self.s(self.size)))


class PolarRibsCopyRefined(PolarRibsRefined):
    at = 135


class PolarRibsUnrefined(PolarRibsRefined):
    refineBefore, refineAfter = True, False


class ProbeBase(Scenario):
    abstract = True
    area = "twins"
    CLASSES = ("A", "D")
    AXES = ("M1", "E6", "X4:60")
    ISSUE = "ops#1472"
    FOUND_BY = "review pr740-r2"
    TIER = "F"
    SIZE = 30
    SCALE = 1
    REFS = ("fillet",)
    radius, height, size = 10, 20, 0.5
    ribs = (30, 60)
    at = 45
    turn = 0
    redraw = False
    refineBefore, refineAfter = False, True

    def target(self):
        R, H = self.s(self.radius, self.height)
        a = math.radians(self.at)
        return edge("circle", center=(0, 0, H), radius=R,
                    contains=(R * math.cos(a), R * math.sin(a), H))

    def ribGeometry(self, angles):
        R = self.s(self.radius)
        geometry = []
        for angle in angles:
            geometry += rib(angle, R * 0.9, R * 1.5, R * 0.2)
        return geometry

    def build(self, doc):
        R, H = self.s(self.radius, self.height)
        body = m.body(doc)
        s1 = m.sketch(doc, "Half1", halfDisk(R, 1), body)
        p1 = m.pad(body, s1, H, "Pad1")
        p1.Refine = False
        s2 = m.sketch(doc, "Half2", halfDisk(R, -1), body)
        p2 = m.pad(body, s2, H, "Pad2")
        p2.Refine = self.refineBefore
        s3 = m.sketch(doc, "Ribs", self.ribGeometry(self.ribs), body)
        p3 = m.pad(body, s3, H, "Ribs")
        p3.Refine = False
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (p3, self.names(p3, self.target()))
        fillet.Radius = self.s(self.size)
        self.ref("fillet", fillet, "Base", self.target, LooseFilleted(self.s(self.size)))

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        if self.redraw:
            sk = doc.Ribs
            angles = [a + self.turn for a in self.ribs]
            sk.deleteAllGeometry()
            sk.addGeometry(self.ribGeometry(angles), False)
            self.at = self.at + self.turn
        elif self.turn:
            doc.Ribs.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), self.turn))
            self.at = self.at + self.turn


class P2TwinOntoPlaceUnrefined(ProbeBase):
    """r1's twin-onto-place (ribs -60, -30, 0, 150; the fillet on -30..0; ribs turned +30), with
    Pad2's Refine turned off instead of on."""

    ribs = (-60, -30, 0, 150)
    at = -15
    turn = 30
    refineBefore, refineAfter = True, False


class P2TwinOntoPlaceRedrawnRefined(ProbeBase):
    """As r1's twin-onto-place, the ribs redrawn (all geometry deleted, re-added turned +30)
    instead of the sketch moved."""

    ribs = (-60, -30, 0, 150)
    at = -15
    turn = 30
    redraw = True


class P2TwinOntoPlaceRefinedReopened(Reopens, P2TwinOntoPlaceRedrawnRefined):
    steps = ("reopen", "edit")


class P2LoneHalfTurnRefined(ProbeBase):
    """Ribs at 90 and 270 (two congruent CLS pieces after refine), the fillet on the x > 0 piece;
    refine on and the ribs turned by 10 degrees (the piece moves off its place; its twin is
    nowhere near the saved place)."""

    ribs = (90, 270)
    at = 0
    turn = 10


class P2BetweenRibsNudgedRefined(ProbeBase):
    """Ribs 30 and 60, the piece between them; refine on and the ribs turned by 2 degrees (a
    small motion: the piece moves off its saved place by 2 degrees)."""

    turn = 2


# ops#1472's own cases: the end faces kept, lost at one end, and over a save and reopen


class EndsBase(RimRefineBase):
    abstract = True
    ISSUE = "ops#1472"
    FOUND_BY = "c2f 34"


class EndsBetweenRibsReopenedRefined(Reopens, EndsBase):
    """The piece between ribs at 30 and 60, saved and reopened, then Pad2's Refine turned on: the
    record's end faces (the ribs' side faces) are read back from the file."""

    steps = ("reopen", "edit")


def withoutEnds(path):
    """Rewrites a saved file's records as an earlier release wrote them: a version 10 record
    (`10|E|...|e<ends>`) loses its last field and becomes version 9, and so does a version 13 record
    (`13|E|...|e<ends>|<second name>|_|s<faces>`, ops#1560), which loses its last four, or a version 11
    record (`11|E|...|e<ends>|s<name>`, ops#1545), which loses two."""
    with zipfile.ZipFile(path) as z:
        items = [(info, z.read(info.filename)) for info in z.infolist()]
    stripped = 0

    def strip(match):
        nonlocal stripped
        fields = match.group(2).split("|")
        after = {"10": 1, "11": 2, "13": 4}.get(fields[0])  # the fields from the end faces on
        if after is None or not fields[-after].startswith("e"):
            return match.group(0)
        stripped += 1
        return match.group(1) + "|".join(["9"] + fields[1:-after]) + '"'

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in items:
            if info.filename == "Document.xml":
                data = re.sub(r'( fp=")([^"]*)"', strip, data.decode("utf-8")).encode("utf-8")
            z.writestr(info, data)
    return stripped


class EndsBetweenRibsOlderFileRefined(Reopens, EndsBase):
    """Review pr745-r1, finding 6: the piece between ribs at 30 and 60, saved, its records rewritten
    without the end faces (as a file from an earlier release), reopened, then refine on. The open
    takes the end faces from the opened, unchanged model (onContainerRestored()), so the reference
    resolves at the first edit."""

    steps = ("reopen", "edit")

    def reopen(self, doc):
        self.folder = tempfile.mkdtemp(prefix="NamingScenario")
        path = os.path.join(self.folder, doc.Name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        if withoutEnds(path) < 1:
            raise AssertionError("no record with end faces in the saved file")
        self.doc = self.openDocument(path)


class EndsSymmetricRibsReopenedRefined(Reopens, EndsBase):
    """Four ribs at 45..315, the piece across 0, saved and reopened, then refine on."""

    ribs = (45, 135, 225, 315)
    at = 0
    steps = ("reopen", "edit")


class EndRibRedrawnRefined(EndsBase):
    """Refine on and the rib at 60 deleted and drawn again (the same lines, new geometry IDs): the
    piece's end at 60 keeps no face of the record, so it must break or still be the piece between
    the ribs (it is, in place)."""

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        R = self.s(self.radius)
        sk = doc.Ribs
        for k in sorted(range(4, 8), reverse=True):
            sk.delGeometry(k)
        sk.addGeometry(rib(60, R * 0.9, R * 1.5, R * 0.2), False)
        self.edited = True


class EndRibAddedBesideRefined(EndsBase):
    """Refine on and a rib added at 90: the piece between 30 and 60 keeps its place and its end
    faces; another piece appears beyond 60."""

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        R = self.s(self.radius)
        doc.Ribs.addGeometry(rib(90, R * 0.9, R * 1.5, R * 0.2), False)
        self.edited = True


class EndPostsSwappedRefined(EndsBase):
    """Review c2f 34 skeptic, F1: refine on and the two ribs swapped in the sketch, each rib's lines
    moved onto the other's with their geometry IDs, mirrored, so each rib's face toward the piece
    is now at the piece's other end (two posts turned a half turn). The end faces pair by the
    edge's outline, so the swapped faces must not bind: broken. (Round posts would be closer to the
    review's words, but the fillet can't end on them before any edit.)"""

    expectBroken = True

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        R = self.s(self.radius)
        first, second = (rib(angle, R * 0.9, R * 1.5, R * 0.2) for angle in self.ribs)
        sk = doc.Ribs
        for k in range(4):
            for index, line in ((k, second[(k + 2) % 4]), (4 + k, first[(k + 2) % 4])):
                sk.moveGeometry(index, 1, line.StartPoint)
                sk.moveGeometry(index, 2, line.EndPoint)
        self.edited = True


class EndBossTurnedRefined(EndsBase):
    """Review c2f 34 skeptic's judgment call: both boss sketches turned 180 degrees under the fixed
    ribs, then refine on. The piece between the same ribs is now the other half's arc; it is the
    reference's place and its end faces are the record's, so it resolves (warned)."""

    def edit(self, doc):
        doc.Pad2.Refine = self.refineAfter
        for sk in (doc.Half1, doc.Half2):
            sk.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), 180))
        self.edited = True
