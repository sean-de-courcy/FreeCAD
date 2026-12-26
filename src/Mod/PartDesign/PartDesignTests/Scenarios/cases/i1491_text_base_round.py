# SPDX-License-Identifier: LGPL-2.1-or-later
"""ops#1491: a dress-up recomputed on a base whose shape a saved file held as BREP text.

A file of release 16 and earlier stores its shapes as BREP text, reals at 15 significant digits
(a build of this fork stores binary unless `Document/SaveBinaryBrep` is off). Reading such a file
moves the base's vertices by up to about 5e-14. The round below is so sensitive to that that it
comes out in another form: on the base as built, and on its binary round trip, the edge between the
corner's cylinder and the round's own face is two edges (1.11 and 8.60 long); on the text copy it is
one (9.70), and the solid has 52 edges and 35 vertices instead of 53 and 36 (area 3.4e-6 apart).

The model is RoundUnderALipTest.model() of Part's FilletFallbackTest.py (ops#640): a block whose
corner is rounded with radius 11.3125, scooped by an ellipsoid under a 1 mm lip, with a counterbore
and a ramp. It sits in a Body as its BaseFeature (a Part::Feature, whose shape a file stores and
reads back as it was). A PartDesign Fillet of radius 0.79375 rounds the lip's two edges.

The expectation is geometric: the round on the base the file gave back is the round on the exact
base, which the case builds again from its script: the same solid (volume, area, centre of mass,
box) and the same form (numbers of faces, edges and vertices). Steps: the document is saved with
binary shapes, reopened and the Fillet recomputed alone (the control: binary moves nothing); then
saved with text shapes, reopened and recomputed alone (the case of ops#1491).

Which form comes out depends on changes under 1e-13 anywhere in the base, so it changes with the
model's place: at most origins the exact base itself gives the 52-edge form and text agrees with it
(r1491-3: 12 origins, two differ). Each case's ORIGIN is one where the text base gives another
result than the exact one on 2.4.0 (ops#1491, the origins table): another form at (0, 0, 0), a
refusal at (1000/3, 1000/7, 1000/11).

The base is a plain Part::Feature: recomputing it gives back the shape the file held, so a fix that
only recomputes a feature's inputs from a file leaves these red; they turn right only when the
round on a 15-digit base gives the exact base's result."""

import os
import shutil
import tempfile

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.harness import Outcome, Scenario, edge, pieces, sameSolid
from PartDesignTests.Scenarios import models as m

V = App.Vector
PARAM = "User parameter:BaseApp/Preferences/Document"
BINARY = "SaveBinaryBrep"

C, U, R = 11.3125, 21.225, 0.79375  # the corner's radius, the lip's height, the round's radius


def underLip(o):
    """The base of RoundUnderALipTest (ops#640), built with its origin at `o`."""
    top = U + 1
    block = Part.makeBox(40 + C, 40 + C, top, V(-40, -C, 0) + o)
    block = block.cut(Part.makeBox(C, C, top, V(0, -C, 0) + o).cut(Part.makeCylinder(C, top, o)))
    scale = App.Matrix()
    scale.scale(8, 8, 14)
    scale.move(V(6, -6, 21.667) + o)
    scoop = Part.makeSphere(1).transformGeometry(scale)
    shape = block.cut(scoop.common(Part.makeBox(200, 200, U + 50, V(-100, -100, -50) + o)))
    shape = shape.cut(Part.makeCylinder(7.658, 2, V(6, -6, U) + o, V(0, 0, 1)))
    ramp = [V(-10, -C, top), V(-20, -C, top + 10), V(-40, -C, top + 10), V(-40, -C, top)]
    ramp = Part.makePolygon([p + o for p in ramp + ramp[:1]])
    return shape.fuse(Part.Face(ramp).extrude(V(0, 40 + C, 0))).removeSplitter()


def form(shape):
    return len(shape.Faces), len(shape.Edges), len(shape.Vertexes)


class RoundOnExactBase(Outcome):
    """The consumer's solid and form equal the round on the exact base (built again here) with
    the expected edges."""

    def compare(self, scenario, consumer, target, expectation):
        exact = underLip(scenario.origin())
        names = expectation.select(exact)
        oracle = exact.makeFillet(R, [exact.getElement(n) for n in names])
        got = consumer.Shape
        ok, detail = sameSolid(got, oracle)
        if not ok:
            return False, detail
        if form(got) != form(oracle):
            return False, (
                f"faces, edges, vertices {form(got)} != {form(oracle)} on the exact base "
                f"(area {got.Area:.9f} != {oracle.Area:.9f})"
            )
        return True, ""


class _RoundOnTextBase(Scenario):
    abstract = True
    area = "dressup"
    CLASSES = ("none",)
    AXES = ("E9",)
    ISSUE = "ops#1491"
    FOUND_BY = "port"
    TIER = "F"
    REFS = ("lip_round",)
    steps = ("binary", "text")
    ORIGIN = (0, 0, 0)

    def origin(self):
        return V(*self.ORIGIN)

    def lip(self):
        """The lip's two edges: on the corner's cylinder (radius C about the origin's Z axis), not a
        line or a circle, and rising."""
        o = self.origin()

        def onCorner(e):
            try:
                curve = e.Curve
            except Exception:  # "undefined curve type"
                return False
            if isinstance(curve, (Part.Line, Part.Circle)):
                return False
            if e.BoundBox.ZLength < 1e-3:
                return False
            for t in (0.0, 0.25, 0.5, 0.75, 1.0):
                p = e.valueAt(e.FirstParameter + t * (e.LastParameter - e.FirstParameter)) - o
                if abs(V(p.x, p.y, 0).Length - C) > 1e-6:
                    return False
            return True

        return pieces(edge(where=onCorner))

    def build(self, doc):
        body = m.body(doc)
        base = doc.addObject("Part::Feature", "UnderALip")
        base.Shape = underLip(self.origin())
        body.BaseFeature = base
        doc.recompute()
        picks = self.lip().select(base.Shape)
        if len(picks) != 2:
            raise ValueError(f"the lip has {picks}, not two edges")
        fillet = body.newObject("PartDesign::Fillet", "LipRound")
        fillet.Base = (base, picks)
        fillet.Radius = R
        self.ref("lip_round", fillet, "Base", self.lip, RoundOnExactBase())

    def _saveAndReopen(self, doc, binary):
        """Saves with binary or text shapes, reopens, and touches only the Fillet: it recomputes
        alone on the base as the file gave it back."""
        group = App.ParamGet(PARAM)
        if not hasattr(self, "hadBinary"):
            self.hadBinary = (BINARY in group.GetBools(), group.GetBool(BINARY, True))
        group.SetBool(BINARY, binary)
        try:
            self.folder = getattr(self, "folder", None) or tempfile.mkdtemp(prefix="Case1491")
            path = os.path.join(self.folder, f"{doc.Name}_{'bin' if binary else 'txt'}.FCStd")
            doc.saveAs(path)
        finally:
            had, value = self.hadBinary
            if had:
                group.SetBool(BINARY, value)
            else:
                group.RemBool(BINARY)
        App.closeDocument(doc.Name)
        reopened = App.openDocument(path)
        self.documents.append(reopened.Name)
        if hasattr(reopened, "ReferenceSolver"):
            reopened.ReferenceSolver = self.solver
        reopened.getObject("LipRound").touch()
        self.doc = reopened

    def binary(self, doc):
        self._saveAndReopen(doc, True)

    def text(self, doc):
        self._saveAndReopen(doc, False)

    def cleanup(self):
        super().cleanup()
        shutil.rmtree(getattr(self, "folder", "") or "", ignore_errors=True)


class RoundOnTextBase1491(_RoundOnTextBase):
    """The round on the lip, at the origin where r1491-3 found the text base red."""

    ORIGIN = (0, 0, 0)


class RefusalOnTextBase1491(_RoundOnTextBase):
    """The same round with the model at (1000/3, 1000/7, 1000/11): on the exact base and on its
    binary copy the Fillet builds; on the text copy it refuses (the Fillet is invalid), the form of
    ops#1491 that a saved file of release 16 shows."""

    ORIGIN = (1e3 / 3, 1e3 / 7, 1e3 / 11)
