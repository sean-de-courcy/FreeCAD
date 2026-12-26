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

"""The naming-revision gate (FreeCAD-CH, ops#103), on designed models.

A V2 element map version ends in the fork's naming revision, `.F<n>` (`.F<n>.N2` with
InternNames on). A file saved under another revision asks for a recompute, and that recompute
re-derives each reference into a rebuilt shape from its geometry: a reference whose saved name now
gives another element (a naming fix moved it) goes back to the element at its old place, solver
off (the geometric search) and on (the saved fingerprint); one whose old geometry is gone is
broken, never moved to the name's element.

A naming fix is emulated in the saved file: two faces of the producer trade names in its saved
element map (`<Object>.Shape.Map.txt`, one line per element), and the reference holds the other
face's name, so that the file is consistent as saved (the name gives the stored index in the
restored map) while the build names the faces as before (the name gives the other face). Aging
the file's stamps (`ElementMap="..."`) to the previous revision makes it a file from before the
fix; with the stamps left current, the same file shows the defect the gate exists for.
"""

import os
import re
import shutil
import tempfile
import unittest
import zipfile

import FreeCAD as App

from PartDesignTests import TestNamingDump as dump
from PartDesignTests.Scenarios import models
from PartDesignTests.Scenarios.harness import face

# (ReferenceSolver, InternNames) per configuration
CONFIGS = {
    "V2": (False, False),
    "V2i": (False, True),
    "V2s": (True, False),
    "V2is": (True, True),
}
# The configurations the generated tests run in: the solver-off ones (files saved before the
# solver) only with FREECAD_OLD_FILE_TESTS set (decision 179)
RUN_CONFIGS = [c for c, (solver, _) in CONFIGS.items() if solver or dump.OLD_FILE_TESTS]

# The face pad model: Pad1 a box 20 x 10 x 10, Pad2 its top face padded by 3, Pad3 Pad2's side
# face at x = 20 (FaceC) padded by 2. FaceD is Pad2's side face at x = 0, the same kind of face.
FACE_C = (20, 5, 11.5)
FACE_D = (0, 5, 11.5)


def currentRevision():
    """The naming revision of this build, from a new V2 document's element map version."""
    doc = App.newDocument("NamingGateRevision")
    try:
        doc.HistoryAlgorithm = "V2"
        box = doc.addObject("Part::Box", "Box")
        match = re.search(r"\.F([0-9]+)", box.getCorrectElementMapVersion())
        return int(match.group(1))
    finally:
        App.closeDocument(doc.Name)


def ageStamps(xml):
    """The document's XML with every shape stamped with the previous naming revision."""
    previous = currentRevision() - 1

    def age(match):
        return re.sub(r"\.F[0-9]+", ".F%d" % previous, match.group(0))

    return re.sub(r'ElementMap="[^"]*"', age, xml)


def swapNames(mapText, kind, a, b):
    """A saved element map with the names of elements `a` and `b` (`Face4`, `Face5`) traded:
    after `NameCount`, the map holds one line per element index, from 0."""
    lines = mapText.split("\n")
    # the type's section (`Face`, a blank line, `ChildCount`), not the header's list of types
    section = next(
        i
        for i in range(len(lines) - 2)
        if lines[i] == kind and lines[i + 2].startswith("ChildCount")
    )
    count = next(i for i in range(section, len(lines)) if lines[i].startswith("NameCount"))
    first = count + 1  # element 0's line
    i = first + int(a[len(kind) :])
    j = first + int(b[len(kind) :])
    lines[i], lines[j] = lines[j], lines[i]
    return "\n".join(lines)


def readFile(path):
    with zipfile.ZipFile(path) as archive:
        return {info.filename: archive.read(info.filename) for info in archive.infolist()}


def writeFile(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def subShadow(xml, index):
    """The shadow of the one saved reference to `index`."""
    found = re.findall(r'<Sub value="%s" shadow="([^"]*)"' % index, xml)
    if len(found) != 1:
        raise AssertionError("%d saved references to %s, not one" % (len(found), index))
    return found[0]


def savedProfile(path):
    """Pad3's saved profile: its `<Sub .../>` elements."""
    xml = readFile(path)["Document.xml"].decode("utf-8")
    pad3 = xml.index('<Object name="Pad3"')  # in ObjectData
    at = xml.index('<Property name="Profile"', pad3)
    return re.findall(r"<Sub [^>]*/>", xml[at : xml.index("</Property>", at)])


def stamps(path, geometryOnly=False):
    """The element map versions the file's shapes are stamped with: every shape property's, or
    only the objects' geometry (`Shape`)."""
    xml = readFile(path)["Document.xml"].decode("utf-8")
    pattern = r'ElementMap="([^"]*)"'
    if geometryOnly:
        pattern += r' file="[^"]*\.Shape\.'
    return set(re.findall(pattern, xml))


class NamingGateTestBase(unittest.TestCase):
    def setUp(self):
        self.documents = []
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="NamingGate"))
        self.addCleanup(shutil.rmtree, self.folder, True)

    def tearDown(self):
        for name in self.documents:
            if name in App.listDocuments():
                App.closeDocument(name)

    def newDocument(self, config):
        solver, intern = CONFIGS[config]
        doc = models.newDocument("NamingGate")
        doc.HistoryAlgorithm = "V2"
        doc.InternNames = intern
        doc.ReferenceSolver = solver
        self.documents.append(doc.Name)
        return doc

    def open(self, path):
        doc = App.openDocument(path)
        self.documents.append(doc.Name)
        return doc

    def save(self, doc, name):
        path = os.path.join(self.folder, name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        return path

    def facePads(self, config, extra=None):
        """Saves the face pad model with Pad3 on FaceC. Returns (path, FaceC, FaceD, the shadow
        text of a reference to FaceD), the last from a first save with Pad3 on FaceD. `extra`
        adds objects to the document."""
        doc = self.newDocument(config)
        body = models.body(doc)
        profile = models.sketch(doc, "Profile", models.rectangle(0, 0, 20, 10), body)
        pad1 = models.pad(body, profile, 10, name="Pad1")
        doc.recompute()
        pad2 = body.newObject("PartDesign::Pad", "Pad2")
        pad2.Profile = (pad1, face(contains=(10, 5, 10)).one(pad1.Shape))
        pad2.Length = 3
        doc.recompute()
        faceC = face(contains=FACE_C).one(pad2.Shape)[0]
        faceD = face(contains=FACE_D).one(pad2.Shape)[0]
        pad3 = body.newObject("PartDesign::Pad", "Pad3")
        pad3.Profile = (pad2, [faceD])
        pad3.Length = 2
        if extra:
            extra(doc)
        doc.recompute()
        self.assertTrue(pad3.isValid())
        path = os.path.join(self.folder, "FacePads.FCStd")
        doc.saveAs(path)
        shadowD = subShadow(readFile(path)["Document.xml"].decode("utf-8"), faceD)
        pad3.Profile = (pad2, [faceC])
        doc.recompute()
        self.assertTrue(pad3.isValid())
        self.assertAlmostEqual(pad3.Shape.BoundBox.XMax, 22, places=6)
        doc.save()
        App.closeDocument(doc.Name)
        return path, faceC, faceD, shadowD

    def edit(self, path, age=True, move=None, length=None):
        """Rewrites the saved file: stamps of the previous revision (`age`); a naming fix that
        traded the names of faces `move = (FaceC, FaceD, shadow of FaceD)` of Pad2, the
        reference to FaceC holding FaceD's name; Pad2's Length (`length`)."""
        files = readFile(path)
        xml = files["Document.xml"].decode("utf-8")
        if age:
            xml = ageStamps(xml)
        if move:
            faceC, faceD, shadowD = move
            shadowC = subShadow(xml, faceC)
            nameD = shadowD[: -len(faceD)]  # the name with its dot
            xml = xml.replace('shadow="%s"' % shadowC, 'shadow="%s%s"' % (nameD, faceC))
            mapFile = "Pad2.Shape.Map.txt"
            mapText = files[mapFile].decode("utf-8")
            files[mapFile] = swapNames(mapText, "Face", faceC, faceD).encode("utf-8")
        if length is not None:
            pad2 = xml.index('<Object name="Pad2"')  # in ObjectData
            at = xml.index('<Property name="Length"', pad2)
            value = re.compile(r'<Float value="[^"]*"/>').search(xml, at)
            xml = xml[: value.start()] + '<Float value="%s"/>' % length + xml[value.end() :]
        files["Document.xml"] = xml.encode("utf-8")
        writeFile(path, files)


class TestNamingGate(NamingGateTestBase):
    """A naming migration on the face pad model, in each configuration (`test<Name><Config>`)."""

    def movedNameGoesBackToItsGeometry(self, config):
        """The reproducer: Pad3's saved name now gives FaceD; after the migration recompute Pad3
        stands on FaceC, the face at the stored place, solver off and on."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads(config)
        self.edit(path, move=(faceC, faceD, shadowD))

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        pad3 = doc.getObject("Pad3")
        self.assertTrue(pad3.isValid(), pad3.getStatusString())
        self.assertEqual(pad3.Profile[1], [faceC])
        self.assertAlmostEqual(pad3.Shape.BoundBox.XMax, 22, places=6)
        self.assertAlmostEqual(pad3.Shape.BoundBox.XMin, 0, places=6)
        if doc.ReferenceSolver:
            report = App.getReferenceReport(pad3)
            self.assertEqual(
                [(e["status"], e["new"], e["evidence"]) for e in report],
                [("index", faceC, "migration: the name moved; %s sits where it was" % faceC)],
            )
        self.assertEqual(stamps(path) - {""}, {self.agedVersion(doc)}, "the setup")

    def agedVersion(self, doc):
        version = doc.getObject("Pad1").getCorrectElementMapVersion()
        return re.sub(r"\.F[0-9]+", ".F%d" % (currentRevision() - 1), version)

    def movedNameWithoutMigration(self, config):
        """Control: the same file with its stamps current. Solver off, the reference follows the
        name to FaceD (the defect, silently); solver on, it breaks with FaceC (where it was) and
        FaceD (its name) as the candidates (ops#105)."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads(config)
        self.edit(path, age=False, move=(faceC, faceD, shadowD))

        # Act
        doc = self.open(path)
        pad2 = doc.getObject("Pad2")
        pad2.touch()
        doc.recompute()

        # Assert
        pad3 = doc.getObject("Pad3")
        if not doc.ReferenceSolver:
            self.assertTrue(pad3.isValid())
            self.assertEqual(pad3.Profile[1], [faceD])
            self.assertAlmostEqual(pad3.Shape.BoundBox.XMin, -2, places=6)
        else:
            self.assertFalse(pad3.isValid())
            report = App.getReferenceReport(pad3)
            self.assertEqual(len(report), 1)
            self.assertEqual(report[0]["status"], "broken")
            self.assertEqual(report[0]["candidates"], [faceC, faceD])
            self.assertEqual(report[0]["candidate_roles"], ["place", "name"])

    def geometricMissBreaks(self, config):
        """As the reproducer, with Pad2 3 mm higher in the file: FaceC's old geometry is gone, so
        the reference breaks at its stored index; it never goes to FaceD, its name's element."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads(config)
        self.edit(path, move=(faceC, faceD, shadowD), length=6)

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        pad3 = doc.getObject("Pad3")
        self.assertFalse(pad3.isValid())
        self.assertEqual(pad3.Profile[1], ["?" + faceC])
        if doc.ReferenceSolver:
            report = App.getReferenceReport(pad3)
            self.assertEqual(len(report), 1)
            self.assertEqual(report[0]["status"], "broken")
            self.assertEqual(report[0]["candidates"], [faceD])
            self.assertEqual(report[0]["candidate_roles"], ["name"])
            self.assertEqual(
                report[0]["evidence"], "migration: the name moved; nothing sits where it was"
            )

        #   the break holds at the next recompute: the name isn't followed later either
        doc.getObject("Pad2").touch()
        doc.recompute()
        self.assertEqual(pad3.Profile[1], ["?" + faceC])

    def movedAndRenumberedBinds(self, config):
        """Gate S (ops#1385): a box's +x face that grew and that the build renumbered (the
        compound's links reordered) keeps its name's binding, where a cylinder's face of another
        kind now sits at its stored index: the name's element is the one of its kind nearest
        where the saved one was."""
        # Arrange
        doc = self.newDocument(config)
        boxA = models.box(doc, "BoxA", (10, 10, 10))
        cylinder = doc.addObject("Part::Cylinder", "Cylinder")
        cylinder.Radius = 2
        cylinder.Height = 4
        cylinder.Placement.Base = App.Vector(20, 5, 0)
        compound = doc.addObject("Part::Compound", "Compound")
        compound.Links = [boxA, cylinder]
        doc.recompute()
        right = face(contains=(10, 5, 5)).one(compound.Shape)[0]
        refs = doc.addObject("App::FeaturePython", "Refs")
        refs.addProperty("App::PropertyLinkSub", "Ref")
        refs.Ref = (compound, [right])
        doc.recompute()
        path = os.path.join(self.folder, "Renumbered.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        files = readFile(path)
        xml = ageStamps(files["Document.xml"].decode("utf-8"))
        links = re.compile(r'(<Property name="Links" type="App::PropertyLinkList"[^>]*>\s*<LinkList count="2">\s*)'
                           r'(<Link value="BoxA"/>)(\s*)(<Link value="Cylinder"/>)')
        xml, swapped = links.subn(r"\1\4\3\2", xml)
        self.assertEqual(swapped, 1, "the setup: the compound's links")
        boxAt = xml.index('<Object name="BoxA"', xml.index("<ObjectData"))
        at = xml.index('<Property name="Height"', boxAt)
        value = re.compile(r'<Float value="[^"]*"/>').search(xml, at)
        xml = xml[: value.start()] + '<Float value="11"/>' + xml[value.end() :]
        files["Document.xml"] = xml.encode("utf-8")
        writeFile(path, files)

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        compound = doc.getObject("Compound")
        moved = face(contains=(10, 5, 5.5)).one(compound.Shape)[0]
        self.assertNotEqual(moved, right, "the setup: the face was renumbered")
        refs = doc.getObject("Refs")
        self.assertEqual(refs.Ref[1], [moved])
        if doc.ReferenceSolver:
            report = App.getReferenceReport(refs)
            self.assertEqual(
                [(e["status"], e["new"], e["tier"]) for e in report],
                [("guessed", moved, 3)],
            )

        #   it holds at the next recompute, and after a save and reopen
        doc.getObject("BoxA").touch()
        doc.recompute()
        self.assertEqual(refs.Ref[1], [moved])
        doc.save()
        App.closeDocument(doc.Name)
        doc = self.open(path)
        doc.recompute()
        self.assertEqual(doc.getObject("Refs").Ref[1], [moved])

    def handedOnNameBreaks(self, config):
        """Gate S's negative case (skeptic F2, ops#1385): two coplanar top faces 0.5 apart trade
        their names, and the true face then moves 2. The name's element is the nearest of the
        kind and its box overlaps, but the stored index still holds the true face (S4): the
        reference must not follow the handed-on name."""
        # Arrange
        doc = self.newDocument(config)
        boxA = models.box(doc, "BoxA", (10, 10, 10))
        models.box(doc, "BoxB", (10, 10, 10), at=(0.5, 0, 0))
        compound = doc.addObject("Part::Compound", "Compound")
        compound.Links = [boxA, doc.getObject("BoxB")]
        doc.recompute()
        topA = face(contains=(0.2, 5, 10)).one(compound.Shape)[0]
        topB = face(contains=(10.3, 5, 10)).one(compound.Shape)[0]
        refs = doc.addObject("App::FeaturePython", "Refs")
        refs.addProperty("App::PropertyLinkSub", "Ref")
        refs.Ref = (compound, [topB])
        doc.recompute()
        path = os.path.join(self.folder, "HandedOn.FCStd")
        doc.saveAs(path)
        shadowB = subShadow(readFile(path)["Document.xml"].decode("utf-8"), topB)
        refs.Ref = (compound, [topA])
        doc.recompute()
        doc.save()
        App.closeDocument(doc.Name)
        files = readFile(path)
        xml = ageStamps(files["Document.xml"].decode("utf-8"))
        shadowA = subShadow(xml, topA)
        nameB = shadowB[: -len(topB)]  # the name with its dot
        xml = xml.replace('shadow="%s"' % shadowA, 'shadow="%s%s"' % (nameB, topA))
        mapFile = "Compound.Shape.Map.txt"
        self.assertIn(mapFile, files, "the setup: the compound's saved map")
        mapText = files[mapFile].decode("utf-8")
        files[mapFile] = swapNames(mapText, "Face", topA, topB).encode("utf-8")
        boxAt = xml.index('<Object name="BoxA"', xml.index("<ObjectData"))
        at = xml.index('<Property name="Length"', boxAt)
        value = re.compile(r'<Float value="[^"]*"/>').search(xml, at)
        xml = xml[: value.start()] + '<Float value="14"/>' + xml[value.end() :]
        files["Document.xml"] = xml.encode("utf-8")
        writeFile(path, files)

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        compound = doc.getObject("Compound")
        self.assertEqual(
            face(contains=(13.8, 5, 10)).one(compound.Shape)[0], topA, "the setup: A moved"
        )
        refs = doc.getObject("Refs")
        self.assertNotEqual(refs.Ref[1], [topB])
        self.assertEqual(refs.Ref[1], ["?" + topA])
        if doc.ReferenceSolver:
            report = App.getReferenceReport(refs)
            self.assertEqual([e["status"] for e in report], ["broken"])

    def brokenByTheGate(self, config):
        """The geometric miss's file after its migration: Pad3's profile broken at FaceC, index
        only. Returns (the open document, FaceC, the file's path)."""
        path, faceC, faceD, shadowD = self.facePads(config)
        self.edit(path, move=(faceC, faceD, shadowD), length=6)
        doc = self.open(path)
        doc.recompute()
        self.assertEqual(doc.getObject("Pad3").Profile[1], ["?" + faceC], "the setup")
        return doc, faceC, path

    def assertBrokenInFile(self, path, faceC):
        """The file holds Pad3's profile broken at FaceC, index only: no shadow."""
        subs = savedProfile(path)
        self.assertEqual(len(subs), 1, subs)
        self.assertIn('value="?%s"' % faceC, subs[0])
        self.assertNotIn("shadow", subs[0])

    def brokenStaysThroughReverseUpdates(self, config):
        """A reference the migration broke stays broken at its index through later reverse
        updates in the session (two InternNames switches) and recomputes (ops#123: the first
        reverse update emptied the sub)."""
        # Arrange
        doc, faceC, path = self.brokenByTheGate(config)
        pad3 = doc.getObject("Pad3")
        intern = doc.InternNames

        # Act and assert
        for step in ("forward", "switch", "switch back"):
            if step == "forward":
                doc.getObject("Pad2").touch()
            else:
                doc.InternNames = not doc.InternNames
            doc.recompute()
            self.assertEqual(pad3.Profile[1], ["?" + faceC], step)
        self.assertEqual(doc.InternNames, intern)
        doc.save()
        self.assertBrokenInFile(path, faceC)

    def brokenStaysAtTheNextMigration(self, config):
        """A file that holds a reference broken by one migration, met by the next: the reference
        stays broken at its index, in the session and in the file saved after it (ops#123: the
        sub was emptied, and saved empty)."""
        # Arrange
        doc, faceC, path = self.brokenByTheGate(config)
        doc.getObject("Pad2").touch()
        doc.recompute()
        doc.save()
        App.closeDocument(doc.Name)
        files = readFile(path)
        files["Document.xml"] = ageStamps(files["Document.xml"].decode("utf-8")).encode("utf-8")
        writeFile(path, files)

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        pad3 = doc.getObject("Pad3")
        self.assertEqual(pad3.Profile[1], ["?" + faceC])
        self.assertFalse(pad3.isValid())
        doc.save()
        self.assertBrokenInFile(path, faceC)

    def unmovedNamesStay(self, config):
        """A migration without a naming change: every reference stays, the model is the same,
        and the file saved after it carries the current stamps."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads(config)
        self.edit(path)

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        pad3 = doc.getObject("Pad3")
        self.assertTrue(pad3.isValid())
        self.assertEqual(pad3.Profile[1], [faceC])
        self.assertAlmostEqual(pad3.Shape.BoundBox.XMax, 22, places=6)
        if doc.ReferenceSolver:
            self.assertEqual(App.getReferenceReport(pad3), [])
        current = pad3.getCorrectElementMapVersion()
        doc.save()
        self.assertEqual(stamps(path) - {""}, {current})


def _addConfigTests():
    for method in (
        "movedNameGoesBackToItsGeometry",
        "movedNameWithoutMigration",
        "geometricMissBreaks",
        "movedAndRenumberedBinds",
        "handedOnNameBreaks",
        "brokenStaysThroughReverseUpdates",
        "brokenStaysAtTheNextMigration",
        "unmovedNamesStay",
    ):
        for config in RUN_CONFIGS:

            def test(self, method=method, config=config):
                getattr(self, method)(config)

            test.__name__ = "test%s%s%s" % (method[0].upper(), method[1:], config)
            summary = getattr(TestNamingGate, method).__doc__.split(".")[0]
            test.__doc__ = "%s (%s)" % (summary, config)
            setattr(TestNamingGate, test.__name__, test)


_addConfigTests()


class TestNamingGateFile(NamingGateTestBase):
    """The stamps, the token, merged objects and coincident elements (ops#103)."""

    def testStampFollowsTheNames(self):
        """A file opened and saved without its migration recompute keeps its old stamps, so it
        asks again at the next open (Q2); after the recompute every shape is stamped current,
        a plain Part::Feature (which the recompute doesn't rebuild) included."""
        # the path without the naming migration at the open (B4, ops#417: MigrateNamingOnOpen
        # off, as before B4; B4's own tests cover the migration at the open)
        group = App.ParamGet("User parameter:BaseApp/Preferences/Document")
        group.SetBool("MigrateNamingOnOpen", False)
        self.addCleanup(group.RemBool, "MigrateNamingOnOpen")
        # Arrange
        path, faceC, faceD, shadowD = self.facePads(
            "V2",
            extra=lambda doc: models.feature(
                doc, "Plain", models.closedWire([(0, 0, 0), (1, 0, 0), (0, 1, 0)])
            ),
        )
        self.edit(path)
        aged = stamps(path) - {""}
        self.assertEqual(len(aged), 1)

        # Act: open and save without recomputing
        doc = self.open(path)
        self.assertIn("Touched", doc.getObject("Plain").State)
        doc.save()
        App.closeDocument(doc.Name)

        # Assert: the geometry keeps the old stamps (other shape properties are stamped current
        # as they are read, review F5)
        self.assertEqual(stamps(path, geometryOnly=True), aged)

        # Act: open, recompute, save
        doc = self.open(path)
        self.assertIn("Touched", doc.getObject("Pad2").State)
        doc.recompute()
        current = doc.getObject("Pad2").getCorrectElementMapVersion()
        doc.save()
        App.closeDocument(doc.Name)

        # Assert
        self.assertEqual(stamps(path) - {""}, {current})
        doc = self.open(path)
        self.assertNotIn("Touched", doc.getObject("Plain").State)
        self.assertNotIn("Touched", doc.getObject("Pad2").State)

    def testRevisionToken(self):
        """A V2 document's version ends in `.F<n>` (`.F<n>.N2` interned), with no `.X1`; a V1
        document's has no naming revision."""
        plain = self.newDocument("V2")
        interned = self.newDocument("V2i")
        v1 = self.newDocument("V2")
        v1.HistoryAlgorithm = "V1"
        versions = [
            doc.addObject("Part::Box", "Box").getCorrectElementMapVersion()
            for doc in (plain, interned, v1)
        ]
        self.assertRegex(versions[0], r"^15\.70200\.1\.5\.F[1-9][0-9]*$")
        self.assertEqual(versions[1], versions[0] + ".N2")
        self.assertNotIn(".F", versions[2])
        for version in versions:
            self.assertNotIn(".X1", version)

    def testMergedObjectsAreNotMigrated(self):
        """Objects merged in from a file of the previous revision aren't migrated (Q7): they are
        marked current as they are read, so they resolve by name (merging gives them new IDs, so
        a name with tags in it is found again by geometry, as before the gate)."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads("V2")
        self.edit(path)
        doc = self.newDocument("V2")
        current = doc.addObject("Part::Box", "Box").getCorrectElementMapVersion()

        # Act
        doc.mergeProject(path)

        # Assert
        for name in ("Pad1", "Pad2", "Pad3"):
            self.assertIn(doc.getObject(name)._ElementMapVersion, ("", current), name)
        merged = os.path.join(self.folder, "Merged.FCStd")
        doc.saveAs(merged)
        self.assertEqual(stamps(merged) - {""}, {current})

    def testOtherVersionChangeResolvesByName(self):
        """Only a change of the naming revision migrates: a file whose version differs in another
        field (here the element map version, `.5` -> `.4`, as FreeCAD's own version changes do)
        is recomputed by name and stamped current at once, as before the gate."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads("V2")
        self.edit(path, age=False, move=(faceC, faceD, shadowD))
        files = readFile(path)
        xml = files["Document.xml"].decode("utf-8")
        files["Document.xml"] = re.sub(
            r'ElementMap="15\.70200\.1\.5\.', 'ElementMap="15.70200.1.4.', xml
        ).encode("utf-8")
        writeFile(path, files)

        # Act
        doc = self.open(path)
        current = doc.getObject("Pad2").getCorrectElementMapVersion()
        copy = os.path.join(self.folder, "Copy.FCStd")
        doc.saveCopy(copy)
        doc.recompute()

        # Assert
        self.assertEqual(stamps(copy) - {""}, {current})
        pad3 = doc.getObject("Pad3")
        self.assertEqual(pad3.Profile[1], [faceD])
        self.assertAlmostEqual(pad3.Shape.BoundBox.XMin, -2, places=6)

    def testShapeOfAnotherOwnerIsStampedCurrent(self):
        """A shape property no migration rebuilds (on an App::FeaturePython, as add-ons add
        them) keeps upstream's behaviour (review F5): stamped current as it is read, so the file
        doesn't ask at every open."""
        # Arrange
        doc = self.newDocument("V2")
        holder = doc.addObject("App::FeaturePython", "Holder")
        holder.addProperty("Part::PropertyPartShape", "Extra")
        holder.Extra = models.closedWire([(0, 0, 0), (1, 0, 0), (0, 1, 0)])
        doc.recompute()
        current = models.box(doc, "Box", (1, 1, 1)).getCorrectElementMapVersion()
        doc.removeObject("Box")
        path = self.save(doc, "Holder")
        files = readFile(path)
        files["Document.xml"] = ageStamps(files["Document.xml"].decode("utf-8")).encode("utf-8")
        writeFile(path, files)
        self.assertNotIn(current, stamps(path), "the setup")

        # Act
        doc = self.open(path)
        copy = os.path.join(self.folder, "HolderCopy.FCStd")
        doc.saveCopy(copy)

        # Assert
        self.assertEqual(stamps(copy) - {""}, {current})

    def testRepresentationTokenDifferingTooMigrates(self):
        """The fork's tokens are compared together (review F1): an interned file whose stamps
        differ in the representation token as well as the revision (`.F<n-1>` against
        `.F<n>.N2`) still migrates, since its maps are readable: Pad3 goes back to FaceC."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads("V2i")
        self.edit(path, move=(faceC, faceD, shadowD))
        files = readFile(path)
        xml = files["Document.xml"].decode("utf-8")
        files["Document.xml"] = re.sub(
            r'(ElementMap="[^"]*)\.N2"', r'\1"', xml
        ).encode("utf-8")
        writeFile(path, files)
        self.assertNotIn(".N2", "".join(stamps(path)), "the setup")

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        pad3 = doc.getObject("Pad3")
        self.assertTrue(pad3.isValid(), pad3.getStatusString())
        self.assertEqual(pad3.Profile[1], [faceC])
        self.assertAlmostEqual(pad3.Shape.BoundBox.XMax, 22, places=6)

    def movedAloneIsKept(self, config):
        """A file of the previous revision edited before its migration recompute (review F4):
        the profile moves 5 mm along x, so FaceC moves alone (nothing sits where it was) and its
        name didn't move. Kept, as ops#105 keeps an element that moved alone: Pad3 follows it."""
        # Arrange
        path, faceC, faceD, shadowD = self.facePads(config)
        self.edit(path)
        doc = self.open(path)

        # Act
        models.moveRectangle(doc.getObject("Profile"), 5, 0, 25, 10)
        doc.recompute()

        # Assert
        pad3 = doc.getObject("Pad3")
        self.assertTrue(pad3.isValid(), pad3.getStatusString())
        self.assertEqual(pad3.Profile[1], [faceC])
        self.assertAlmostEqual(pad3.Shape.BoundBox.XMax, 27, places=6)

    @unittest.skipUnless(dump.OLD_FILE_TESTS, dump.OLD_FILE_SKIP)
    def testMovedAloneIsKept(self):
        """Review F4, solver off (V2)"""
        self.movedAloneIsKept("V2")

    def testMovedAloneIsKeptSolver(self):
        """Review F4, solver on (V2s)"""
        self.movedAloneIsKept("V2s")

    def coincidentCompound(self, config):
        """A compound of two equal boxes in one place (12 faces, each in a coincident pair) and a
        reference to the second box's face at x = 10 that a naming fix moved to the next face:
        the migration takes the stored index from the two faces at the old place (rule 2)."""
        # Arrange
        doc = self.newDocument(config)
        boxA = models.box(doc, "BoxA", (10, 10, 10))
        boxB = models.box(doc, "BoxB", (10, 10, 10))
        compound = doc.addObject("Part::Compound", "Compound")
        compound.Links = [boxA, boxB]
        doc.recompute()
        right = face(contains=(10, 5, 5)).select(compound.Shape)
        self.assertEqual(len(right), 2, "the setup: two coincident faces")
        stored = right[1]
        other = "Face%d" % (int(stored[4:]) + 1)
        refs = doc.addObject("App::FeaturePython", "Refs")
        refs.addProperty("App::PropertyLinkSub", "Ref")
        refs.Ref = (compound, [other])
        doc.recompute()
        path = os.path.join(self.folder, "Compound.FCStd")
        doc.saveAs(path)
        shadowOther = subShadow(readFile(path)["Document.xml"].decode("utf-8"), other)
        refs.Ref = (compound, [stored])
        doc.recompute()
        doc.save()
        App.closeDocument(doc.Name)
        files = readFile(path)
        xml = ageStamps(files["Document.xml"].decode("utf-8"))
        shadowStored = subShadow(xml, stored)
        name = shadowOther[: -len(other)]
        xml = xml.replace('shadow="%s"' % shadowStored, 'shadow="%s%s"' % (name, stored))
        files["Document.xml"] = xml.encode("utf-8")
        mapText = files["Compound.Shape.Map.txt"].decode("utf-8")
        files["Compound.Shape.Map.txt"] = swapNames(mapText, "Face", stored, other).encode("utf-8")
        writeFile(path, files)

        # Act
        doc = self.open(path)
        doc.recompute()

        # Assert
        self.assertEqual(doc.getObject("Refs").Ref[1], [stored])

    @unittest.skipUnless(dump.OLD_FILE_TESTS, dump.OLD_FILE_SKIP)
    def testCoincidentFacesTakeTheStoredIndex(self):
        """Rule 2, solver off (V2)"""
        self.coincidentCompound("V2")

    def testCoincidentFacesTakeTheStoredIndexSolver(self):
        """Rule 2, solver on (V2is)"""
        self.coincidentCompound("V2is")

    def agedPad(self):
        """A 10 x 6 rectangle padded 4, saved, its stamps aged to the previous naming revision.
        Returns the file's path."""
        doc = self.newDocument("V2s")
        body = models.body(doc)
        profile = models.sketch(doc, "Profile", models.rectangle(0, 0, 10, 6), body)
        models.pad(body, profile, 4)
        doc.recompute()
        path = os.path.join(self.folder, "Aged.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        files = readFile(path)
        files["Document.xml"] = ageStamps(files["Document.xml"].decode("utf-8")).encode("utf-8")
        writeFile(path, files)
        return path

    def testMigrationRunsAtOpen(self):
        """B4 (ops#417): the open of a file of an older naming revision runs its migration
        recompute, so an edit made before the first recompute is an ordinary edit: the pad's
        element map version is this build's, and nothing is touched, before any recompute."""
        # Arrange
        path = self.agedPad()

        # Act
        doc = self.open(path)

        # Assert
        pad = doc.getObject("Pad")
        self.assertEqual(pad._ElementMapVersion, pad.getCorrectElementMapVersion())
        self.assertNotIn("Touched", pad.State)

    def testMigrationAtOpenOff(self):
        """B4's switch: with MigrateNamingOnOpen off, the open leaves the file's element map version
        on the pad, for its first rebuild to migrate (decision 217's path)."""
        # Arrange
        path = self.agedPad()
        group = App.ParamGet("User parameter:BaseApp/Preferences/Document")
        group.SetBool("MigrateNamingOnOpen", False)
        self.addCleanup(group.RemBool, "MigrateNamingOnOpen")

        # Act
        doc = self.open(path)

        # Assert
        pad = doc.getObject("Pad")
        self.assertNotEqual(pad._ElementMapVersion, pad.getCorrectElementMapVersion())
