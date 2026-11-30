# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

"""Corpus cases (ops#1188, class E): a solver document saved at the rename floor or above, below
the build's naming revision, follows its references by name, as after a fix without a bump.

A naming bump at or above the floor is local: it changes only the names of elements its fix
changed itself (a join's), so every other element keeps the name it was saved with. A case saves
its document, ages its stamps to the build's previous revision (at the floor or above; the case
can't be made on a build whose previous revision is below the floor) without renaming anything,
opens it again and edits the profile before the first recompute. By name, each reference follows
its element through the edit; the place-only migration of a rename (`migration_rename`) would read
the edit as a reason to refuse the place picks.

Model (designed, `migration_rename`'s): a 10 x 6 rectangle padded 4 high; a holder references the
top back edge, the right face and the top back right vertex.

From the review of ops#1188 round 1: `LocalStepRenamed*` (a local bump that renamed unchanged
elements, opened with no edit: kept by place, at three scales and on a cylinder) and
`FloorCrossDoc*` (a consumer document saved below the floor, referencing a producer at a local
step: the consumer's references take the reverse solve).
"""

import importlib.util
import os
import re as _re
import sys

import FreeCAD as App

import PartDesignTests.Scenarios.harness as _harness
from PartDesignTests.Scenarios.harness import X, Y, Z, ScenarioError, edge, face, vertex


def _migrationRename():
    """`migration_rename` of this folder, by path (cases are loaded by path, not as a package)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migration_rename.py")
    spec = importlib.util.spec_from_file_location("local_step_names_mr", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["local_step_names_mr"] = module
    spec.loader.exec_module(module)
    return module


mr = _migrationRename()


def ageStampsLocally(xml):
    """The document's XML with every shape stamped with the build's previous naming revision,
    which must be at the rename floor or above (a local step). A build without the floor (no
    `getNamingRenameFloor`) ages the same way: there the file takes the place-only migration."""
    previous = mr.currentRevision() - 1
    floor = getattr(App, "getNamingRenameFloor", None)
    if floor is not None and previous < floor():
        raise ScenarioError(
            "revision %d is below the rename floor %d: no local step to model" % (previous, floor())
        )

    def age(match):
        return mr.re.sub(r"\.F[0-9]+", ".F%d" % previous, match.group(0))

    return mr.re.sub(r'ElementMap="[^"]*"', age, xml)


class LocalStep(mr.Migrates):
    """`migration_rename.Migrates` with the stamps aged by a local step and no name changed."""

    abstract = True
    area = "local_step_names"
    ISSUE = "ops#1188"
    FOUND_BY = "fx1188"
    REFS = ("back_edge", "right_face", "corner")

    def migrate(self, doc):
        folder = getattr(self, "folder", None) or mr.tempfile.mkdtemp(prefix="NamingScenario")
        self.folder = folder
        path = os.path.join(folder, doc.Name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        files = mr.readFile(path)
        files["Document.xml"] = ageStampsLocally(files["Document.xml"].decode("utf-8")).encode(
            "utf-8"
        )
        mr.writeFile(path, files)
        self.doc = self.openDocument(path)
        self.editAfterOpen(self.doc)

    # the profile's back and right sides after the edit (the saved model: 6 and 10)
    backY = 6
    rightX = 10

    def build(self, doc):
        body = mr.m.body(doc)
        profile = mr.m.sketch(doc, "Profile", mr.m.rectangle(0, 0, 10, 6), body)
        pad = mr.m.pad(body, profile, 4)
        doc.recompute()
        holder = doc.addObject("App::FeaturePython", "Holder")
        for prop in ("Edge", "Face", "Vertex"):
            holder.addProperty("App::PropertyLinkSub", prop)
        holder.Edge = (pad, self.names(pad, self.backEdge()))
        holder.Face = (pad, self.names(pad, self.rightFace()))
        holder.Vertex = (pad, self.names(pad, self.corner()))
        self.ref("back_edge", holder, "Edge", self.backEdge)
        self.ref("right_face", holder, "Face", self.rightFace)
        self.ref("corner", holder, "Vertex", self.corner)

    def backEdge(self):
        return edge("line", direction=X, through=(0, self.backY, 4))

    def rightFace(self):
        return face("plane", normal=X, through=(self.rightX, 1, 1))

    def corner(self):
        return vertex(at=(self.rightX, self.backY, 4))


class LocalStepMovedSides(LocalStep):
    """The profile's back side moved to y = 7 and its right side to x = 11 before the first
    recompute: nothing sits at the saved places, and every reference follows its element by name
    (Onshape keeps all three)."""

    def editAfterOpen(self, doc):
        mr.m.setLines(
            doc.Profile,
            {
                0: ((0, 0), (11, 0)),
                1: ((11, 0), (11, 7)),
                2: ((11, 7), (0, 7)),
                3: ((0, 7), (0, 0)),
            },
        )
        self.backY = 7
        self.rightX = 11


class LocalStepIndexShift(LocalStep):
    """`migration_rename`'s chamfer of the corner (10, 0) before the first recompute: the indexes
    after the front line shift and the referenced elements stay in place. By name each reference
    keeps its element."""

    def editAfterOpen(self, doc):
        mr.m.setLines(doc.Profile, {0: ((0, 0), (8, 0)), 1: ((10, 2), (10, 6))})
        doc.Profile.addGeometry(mr.m.polyline([(8, 0), (10, 2)]), False)


def setRevision(xml, revision):
    """The document's XML with its `NamingRevision` and every shape's stamp at `revision`."""
    xml = mr.re.sub(r'NamingRevision="[0-9]+"', 'NamingRevision="%d"' % revision, xml, count=1)
    return mr.re.sub(
        r'ElementMap="[^"]*"',
        lambda match: mr.re.sub(r"\.F[0-9]+", ".F%d" % revision, match.group(0)),
        xml,
    )


def localRevision():
    """The build's previous revision, which must be at the rename floor or above."""
    previous = mr.currentRevision() - 1
    floor = getattr(App, "getNamingRenameFloor", None)
    if floor is not None and previous < floor():
        raise ScenarioError("no local step to model")
    return previous


class LocalStepRenamed(LocalStep):
    """Review r1 T2 (`FOUND_BY` the review): a local bump that changed the names of unchanged
    elements (24's bottom cap, 26's rim edge), modelled by `migration_rename.renameElement`, opened
    with no edit. Only the place speaks, and each element is where it was: kept (as the place
    migration keeps it, and Onshape)."""

    abstract = True
    FOUND_BY = "review pr1188pre-r1"
    size = 600

    def migrate(self, doc):
        self.folder = mr.tempfile.mkdtemp(prefix="NamingScenario")
        path = os.path.join(self.folder, doc.Name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        files = mr.readFile(path)
        xml = setRevision(files["Document.xml"].decode("utf-8"), localRevision())
        for index in self.renamedIndexes:
            xml = mr.renameElement(files, xml, self.padName, index)
        files["Document.xml"] = xml.encode("utf-8")
        mr.writeFile(path, files)
        self.doc = self.openDocument(path)


class LocalStepRenamedSquare(LocalStepRenamed):
    """An s x s square padded s/2: its vertical edges and side faces are twins, told apart only by
    place. The holder references the vertical edge at (s, s), the side face at x = s and the top
    vertex (s, s, s/2), all renamed."""

    abstract = True
    REFS = ("corner_edge", "side_face", "top_vertex")

    def cornerEdge(self):
        s = self.size
        return edge("line", direction=Z, through=(s, s, s / 4))

    def sideFace(self):
        s = self.size
        return face("plane", normal=X, through=(s, s / 3, s / 5))

    def topVertex(self):
        s = self.size
        return vertex(at=(s, s, s / 2))

    def build(self, doc):
        s = self.size
        body = mr.m.body(doc)
        profile = mr.m.sketch(doc, "Profile", mr.m.rectangle(0, 0, s, s), body)
        pad = mr.m.pad(body, profile, s / 2)
        doc.recompute()
        self.padName = pad.Name
        holder = doc.addObject("App::FeaturePython", "Holder")
        for prop in ("Edge", "Face", "Vertex"):
            holder.addProperty("App::PropertyLinkSub", prop)
        e, f, v = (self.names(pad, p()) for p in (self.cornerEdge, self.sideFace, self.topVertex))
        holder.Edge, holder.Face, holder.Vertex = (pad, e), (pad, f), (pad, v)
        self.renamedIndexes = e + f + v
        self.ref("corner_edge", holder, "Edge", self.cornerEdge)
        self.ref("side_face", holder, "Face", self.sideFace)
        self.ref("top_vertex", holder, "Vertex", self.topVertex)


class LocalStepRenamedSquare60(LocalStepRenamedSquare):
    size = 60


class LocalStepRenamedSquare600(LocalStepRenamedSquare):
    size = 600


class LocalStepRenamedSquare4000(LocalStepRenamedSquare):
    size = 4000


class LocalStepRenamedCylinder(LocalStepRenamed):
    """A circle of radius s/4 padded s/2; the holder references the top rim edge and the side
    face, both renamed."""

    REFS = ("top_rim", "side")

    def topRim(self):
        return edge("circle", center=(0, 0, self.size / 2), radius=self.size / 4)

    def side(self):
        return face("cylinder")

    def build(self, doc):
        import Part

        s = self.size
        body = mr.m.body(doc)
        profile = body.newObject("Sketcher::SketchObject", "Profile")
        profile.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), s / 4), False)
        pad = mr.m.pad(body, profile, s / 2)
        doc.recompute()
        self.padName = pad.Name
        holder = doc.addObject("App::FeaturePython", "Holder")
        holder.addProperty("App::PropertyLinkSub", "Rim")
        holder.addProperty("App::PropertyLinkSub", "Side")
        r, f = self.names(pad, self.topRim()), self.names(pad, self.side())
        holder.Rim, holder.Side = (pad, r), (pad, f)
        self.renamedIndexes = r + f
        self.ref("top_rim", holder, "Rim", self.topRim)
        self.ref("side", holder, "Side", self.side)


class FloorCrossDoc(mr.Scenario):
    """Review r1 T1: a consumer document saved below the rename floor (21) holds a cross-document
    reference into a producer document saved at a local step. The consumer's names are of its own
    older revision, so its references take the reverse solve, as before ops#1188, not the forward
    one the producer's stamp allows. Model: B, a 10 x 6 rectangle padded 4; A, a holder with an
    App::PropertyXLinkSub to B's right face (x = 10), its saved shadow changed by a rename between
    21 and the floor. Nothing is edited: the right face."""

    abstract = True
    area = "local_step_names"
    CLASSES = ("E",)
    AXES = ("gen", "E9", "X4:10")
    ISSUE = "ops#1188"
    FOUND_BY = "review pr1188pre-r1"
    TIER = "F"
    REFS = ("right_face",)
    steps = ("migrate",)
    consumerRevision = 21

    def rightFace(self):
        return face("plane", normal=X, through=(10, 1, 1))

    def backFace(self):
        return face("plane", normal=Y, through=(1, 6, 1))

    def path(self, doc):
        return os.path.join(self.folder, doc.Name + ".FCStd")

    def newDocument(self, suffix="", interned=None):
        # The shadow is edited as text, as migration_rename's renames are: InternNames stays off
        # in every configuration, so the V2si oracle reruns the V2s case
        return super().newDocument(suffix, False if interned is None else interned)

    def build(self, doc):
        self.folder = os.path.realpath(mr.tempfile.mkdtemp(prefix="NamingScenario"))
        target = self.newDocument("B")
        target.saveAs(self.path(target))
        body = mr.m.body(target)
        profile = mr.m.sketch(target, "Profile", mr.m.rectangle(0, 0, 10, 6), body)
        pad = mr.m.pad(body, profile, 4)
        target.recompute()
        target.save()
        self.targetName = target.Name
        self.rightIndex = self.names(pad, self.rightFace())[0]
        self.rightName = pad.Shape.getElementMappedName(self.rightIndex)
        self.backName = pad.Shape.getElementMappedName(self.names(pad, self.backFace())[0])
        doc.saveAs(self.path(doc))
        holder = doc.addObject("App::FeaturePython", "Holder")
        holder.addProperty("App::PropertyXLinkSub", "Ref")
        holder.Ref = (pad, [self.rightIndex])
        self.ref("right_face", holder, "Ref", self.rightFace)
        doc.recompute()
        doc.save()

    def migrate(self, doc):
        target = App.getDocument(self.targetName)
        doc.save()
        target.save()
        pathA, pathB = self.path(doc), self.path(target)
        App.closeDocument(doc.Name)
        App.closeDocument(target.Name)
        files = mr.readFile(pathB)
        files["Document.xml"] = setRevision(
            files["Document.xml"].decode("utf-8"), localRevision()
        ).encode("utf-8")
        mr.writeFile(pathB, files)
        files = mr.readFile(pathA)
        xml = setRevision(files["Document.xml"].decode("utf-8"), self.consumerRevision)
        old = 'shadow=";%s.%s"' % (self.rightName, self.rightIndex)
        if xml.count(old) != 1:
            raise ScenarioError("%d shadows %r" % (xml.count(old), old))
        xml = xml.replace(old, 'shadow=";%s.%s"' % (self.newShadowName(), self.rightIndex))
        files["Document.xml"] = xml.encode("utf-8")
        mr.writeFile(pathA, files)
        self.doc = self.openDocument(pathA)  # opens B too
        target = App.getDocument(self.targetName)
        for obj in target.Objects:
            obj.touch()
        target.recompute()

    def cleanup(self):
        super().cleanup()
        mr.shutil.rmtree(getattr(self, "folder", ""), ignore_errors=True)


class FloorCrossDocMovedName(FloorCrossDoc):
    """A's shadow of the right face holds the name the build gives the back face (a moved name)."""

    def newShadowName(self):
        return self.backName


class FloorCrossDocRenamed(FloorCrossDoc):
    """A's shadow of the right face holds a name no rebuild makes."""

    def newShadowName(self):
        renamed = mr.re.sub(r";[A-Z,]+;_$", ";RNM;_", self.rightName)
        if renamed == self.rightName:
            raise ScenarioError("can't rename %r" % self.rightName)
        return renamed


# The fix review of round 1's fixes (pr1188pre-r2): a producer document partly migrated.
#
# A consumer document saved below the rename floor (21) holds one App::PropertyXLinkSub into a
# producer document B, through B's App::Part, with one sub into a current feature (a Part::Box,
# stamped with the build's revision) and one into a feature not yet migrated (a Pad, stamped with
# the build's previous revision, at the floor or above: a local step). The one property is
# registered with both leaf features (_registerElementReference). The open's consumer pass
# re-derives its sub into the Box and marks the property passed for B's document (markPassed()
# keys on the document name); namingRevisionToSave() at da8f2be3ec then found it passed into the
# Pad too, and the consumer's revision rose to the Pad's, at the floor or above: B's recompute
# followed the consumer's rev-21 name into the Pad forward (round 1's T1 again).


def _r2CurrentRevision():
    doc = App.newDocument("ReviewRevision1188r2")
    try:
        doc.HistoryAlgorithm = "V2"
        box = doc.addObject("Part::Box", "Box")
        return int(_re.search(r"\.F([0-9]+)", box.getCorrectElementMapVersion()).group(1))
    finally:
        App.closeDocument(doc.Name)


def _r2AgeStamps(xml, revision, keep=()):
    """Every shape stamp aged to `revision`, except in the ObjectData sections of `keep`."""
    head, sep, data = xml.partition("<ObjectData")
    if not sep:
        raise ScenarioError("no ObjectData")
    out = []
    for part in _re.split(r'(?=<Object name=")', data):
        found = _re.match(r'<Object name="([^"]+)"', part)
        if not (found and found.group(1) in keep):
            part = _re.sub(
                r'ElementMap="[^"]*"',
                lambda e: _re.sub(r"\.F[0-9]+", ".F%d" % revision, e.group(0)),
                part,
            )
        out.append(part)
    return head + sep + "".join(out)


class MixedProducer(mr.Scenario):
    """Model: B, an App::Part holding a Part::Box 2 x 2 x 2 at (20, 0, 0) and a Body with a
    10 x 6 rectangle padded 4; A, a holder with Ref = (Part, [Box.Face1, Body.Pad.<right face>]).
    The Pad sub's saved shadow is changed by a rename. Nothing is edited: the right face (x = 10).
    Only the Pad's sub is scored."""

    abstract = True
    area = "local_step_names"
    CLASSES = ("E",)
    AXES = ("gen", "E9", "X4:10")
    ISSUE = "ops#1188"
    FOUND_BY = "review pr1188pre-r2"
    TIER = "F"
    REFS = ("right_face",)
    steps = ("migrate",)
    consumerRevision = 21
    withBox = True
    prefix = "Body.Pad."

    def rightFace(self):
        return face("plane", normal=X, through=(10, 1, 1))

    def backFace(self):
        return face("plane", normal=Y, through=(1, 6, 1))

    def path(self, doc):
        return os.path.join(self.folder, doc.Name + ".FCStd")

    def newDocument(self, suffix="", interned=None):
        # The shadow is edited as text: InternNames stays off (as FloorCrossDoc)
        return super().newDocument(suffix, False if interned is None else interned)

    def newShadowName(self):
        return self.backName

    def judge(self, ref, step):
        # Score the Pad's sub of the container link, on the Pad
        original = _harness.storedLinks
        scenario = self

        def padLinks(obj, prop):
            container, subs = getattr(obj, prop) or (None, [])
            subs = [subs] if isinstance(subs, str) else list(subs)
            target = App.getDocument(scenario.targetName).getObject(scenario.padName)
            return target, [
                s[len(scenario.prefix) :] for s in subs if s.startswith(scenario.prefix)
            ]

        _harness.storedLinks = padLinks
        try:
            return super().judge(ref, step)
        finally:
            _harness.storedLinks = original

    def build(self, doc):
        self.folder = os.path.realpath(mr.tempfile.mkdtemp(prefix="NamingScenario"))
        target = self.newDocument("B")
        target.saveAs(self.path(target))
        part = target.addObject("App::Part", "Part")
        box = target.addObject("Part::Box", "Box")
        box.Length = box.Width = box.Height = 2
        box.Placement.Base = App.Vector(20, 0, 0)
        part.addObject(box)
        body = mr.m.body(target)
        part.addObject(body)
        profile = mr.m.sketch(target, "Profile", mr.m.rectangle(0, 0, 10, 6), body)
        pad = mr.m.pad(body, profile, 4)
        target.recompute()
        target.save()
        if body.Name != "Body" or pad.Name != "Pad":
            raise ScenarioError("names %s %s" % (body.Name, pad.Name))
        self.targetName = target.Name
        self.padName = pad.Name
        self.boxName = box.Name
        self.rightIndex = self.names(pad, self.rightFace())[0]
        self.rightName = pad.Shape.getElementMappedName(self.rightIndex)
        self.backName = pad.Shape.getElementMappedName(self.names(pad, self.backFace())[0])
        doc.saveAs(self.path(doc))
        holder = doc.addObject("App::FeaturePython", "Holder")
        holder.addProperty("App::PropertyXLinkSub", "Ref")
        subs = [self.prefix + self.rightIndex]
        if self.withBox:
            subs.insert(0, "Box.Face1")
        holder.Ref = (part, subs)
        self.ref("right_face", holder, "Ref", self.rightFace)
        doc.recompute()
        doc.save()

    def migrate(self, doc):
        target = App.getDocument(self.targetName)
        doc.save()
        target.save()
        pathA, pathB = self.path(doc), self.path(target)
        App.closeDocument(doc.Name)
        App.closeDocument(target.Name)
        previous = _r2CurrentRevision() - 1
        if previous < App.getNamingRenameFloor():
            raise ScenarioError("no local step to model")
        files = mr.readFile(pathB)
        xml = _r2AgeStamps(files["Document.xml"].decode("utf-8"), previous, keep=(self.boxName,))
        files["Document.xml"] = xml.encode("utf-8")
        mr.writeFile(pathB, files)
        files = mr.readFile(pathA)
        xml = files["Document.xml"].decode("utf-8")
        xml = _re.sub(
            r'NamingRevision="[0-9]+"', 'NamingRevision="%d"' % self.consumerRevision, xml, count=1
        )
        xml = _r2AgeStamps(xml, self.consumerRevision)
        shadows = [s for s in _re.findall(r'shadow="[^"]*"', xml) if self.rightName in s]
        if len(shadows) != 1:
            raise ScenarioError("%d shadows of %r: %r" % (len(shadows), self.rightName, shadows))
        xml = xml.replace(shadows[0], shadows[0].replace(self.rightName, self.newShadowName()))
        files["Document.xml"] = xml.encode("utf-8")
        mr.writeFile(pathA, files)
        self.doc = self.openDocument(pathA)  # opens B too
        target = App.getDocument(self.targetName)
        for obj in target.Objects:
            obj.touch()
        target.recompute()

    def cleanup(self):
        super().cleanup()
        mr.shutil.rmtree(getattr(self, "folder", ""), ignore_errors=True)


class MixedProducerMovedName(MixedProducer):
    """The Pad sub's shadow holds the name the build gives the back face; the link also holds the
    current Box, whose pass marks B passed for the whole property."""


class MixedProducerControl(MixedProducer):
    """The same without the Box sub: nothing marks B passed."""

    withBox = False


class MixedProducerRenamed(MixedProducer):
    """The Pad sub's shadow holds a name no rebuild makes, with the Box sub."""

    def newShadowName(self):
        renamed = _re.sub(r";[A-Z,]+;_$", ";RNM;_", self.rightName)
        if renamed == self.rightName:
            raise ScenarioError("can't rename %r" % self.rightName)
        return renamed
