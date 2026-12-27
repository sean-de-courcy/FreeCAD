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

"""The naming gate across documents: the consumer-side pass at open (FreeCAD-CH, ops#116).

A producer file A and a consumer file B that references two faces of A. A naming fix is emulated
as TestNamingGate does it, across the two files: the two faces trade names in A's saved map, A is
stamped with the previous revision, and B's references hold each other's names, so that both
files are consistent as saved (each name gives its stored index in A's restored map) while the
build names the faces as before. B is a file saved before ops#116: no `NamingRevision`.

When A is migrated on its own and B opened later, B's references must stay on the same geometric
faces (solver on: from their saved fingerprints) or be reported broken (solver off: there is no
snapshot to search), never follow their names to the other face.
"""

import os
import re
import shutil

import FreeCAD as App
import Sketcher

from PartDesignTests.Scenarios import models
from PartDesignTests.TestNamingGate import (
    RUN_CONFIGS,
    NamingGateTestBase,
    ageStamps,
    currentRevision,
    readFile,
    stamps,
    swapNames,
    writeFile,
)
from PartDesignTests.Scenarios.harness import face

# Pad1 a box 20 x 10 x 10; Pad2 two bosses 6 x 6 x 3 on its top, at x 2..8 and 12..18. FaceC is
# the right boss's side at x = 18, FaceD the left boss's at x = 8: the same kind, size and normal.
FACE_C = (18, 5, 11.5)
FACE_D = (8, 5, 11.5)
LEFT = (2, 2, 8, 8)
RIGHT = (12, 2, 18, 8)


def xmlOf(path):
    return readFile(path)["Document.xml"].decode("utf-8")


def namingRevision(path):
    """The file's `NamingRevision`, None without one."""
    found = re.findall(r'<Document [^>]*NamingRevision="([0-9]+)"', xmlOf(path))
    return int(found[0]) if found else None


def shadowOf(xml, index):
    """The one shadow the file's references to `index` hold (an XLink's `sub` attribute)."""
    found = set(re.findall(r'sub="%s" shadow="([^"]*)"' % index, xml))
    if len(found) != 1:
        raise AssertionError("%d shadows for %s, not one" % (len(found), index))
    return found.pop()


def withShadows(xml, shadows):
    """The XML with every reference to an index of `shadows` holding its shadow there."""
    return re.sub(
        r'(sub="([^"]*)" shadow=")([^"]*)(")',
        lambda m: m.group(1) + shadows.get(m.group(2), m.group(3)) + m.group(4),
        xml,
    )


def withoutRevision(xml):
    """The XML of a file saved before ops#116: no `NamingRevision`."""
    return re.sub(r' NamingRevision="[0-9]+"', "", xml)


def faceCentre(shape):
    return shape.Faces[0].CenterOfMass


class ConsumerPassTestBase(NamingGateTestBase):
    """Two files, A and B, and the cases on them."""

    def twoFiles(self, config, throughLink=False):
        """Saves A (Pad1, Pad2) and B: `Refs.Ref` (an XLinkSub) and a binder on FaceC, and
        `Other.Ref` on FaceD; with `throughLink`, the references go through a Link to Pad2 and B
        holds no shape. Returns (path of A, path of B, FaceC, FaceD)."""
        a = self.newDocument(config)
        body = models.body(a)
        profile = models.sketch(a, "Profile", models.rectangle(0, 0, 20, 10), body)
        models.pad(body, profile, 10, name="Pad1")
        bosses = models.sketch(
            a, "Bosses", models.rectangle(*LEFT) + models.rectangle(*RIGHT), body, z=10
        )
        pad2 = models.pad(body, bosses, 3, name="Pad2")
        a.recompute()
        self.assertTrue(pad2.isValid(), "the setup")
        faceC = face(contains=FACE_C).one(pad2.Shape)[0]
        faceD = face(contains=FACE_D).one(pad2.Shape)[0]
        pathA = os.path.join(self.folder, "A.FCStd")
        a.saveAs(pathA)

        b = self.newDocument(config)
        pathB = os.path.join(self.folder, "B.FCStd")
        b.saveAs(pathB)  # an external link needs its owner saved
        target = pad2
        if throughLink:
            target = b.addObject("App::Link", "Link")
            target.LinkedObject = pad2
        for name, element in (("Refs", faceC), ("Other", faceD)):
            refs = b.addObject("App::FeaturePython", name)
            refs.addProperty("App::PropertyXLinkSub", "Ref")
            refs.Ref = (target, [element])
        if not throughLink:
            binder = b.addObject("PartDesign::SubShapeBinder", "Binder")
            binder.Support = [(pad2, (faceC,))]
        b.recompute()
        b.save()
        App.closeDocument(b.Name)
        App.closeDocument(a.Name)
        return pathA, pathB, faceC, faceD

    def editFiles(self, pathA, pathB, faceC, faceD, move=True):
        """A of the previous revision, with FaceC's and FaceD's names traded by a naming fix
        (`move`); B saved before ops#116, its references holding each other's names."""
        files = readFile(pathA)
        xml = withoutRevision(ageStamps(files["Document.xml"].decode("utf-8")))
        files["Document.xml"] = xml.encode("utf-8")
        if move:
            mapText = files["Pad2.Shape.Map.txt"].decode("utf-8")
            files["Pad2.Shape.Map.txt"] = swapNames(mapText, "Face", faceC, faceD).encode("utf-8")
        writeFile(pathA, files)

        files = readFile(pathB)
        xml = withoutRevision(files["Document.xml"].decode("utf-8"))
        if move:
            nameC = shadowOf(xml, faceC)[: -len(faceC)]  # the name with its dot
            nameD = shadowOf(xml, faceD)[: -len(faceD)]
            xml = withShadows(xml, {faceC: nameD + faceC, faceD: nameC + faceD})
        files["Document.xml"] = xml.encode("utf-8")
        writeFile(pathB, files)

    def openAlone(self, path, edit=None):
        """Opens the file alone, applies `edit(doc)`, recomputes (a migration when its stamps are
        old), saves and closes it."""
        doc = self.open(path)
        if edit:
            edit(doc)
        doc.recompute()
        doc.save()
        App.closeDocument(doc.Name)

    def documentOf(self, path):
        for doc in App.listDocuments().values():
            if os.path.normcase(os.path.realpath(doc.FileName)) == os.path.normcase(
                os.path.realpath(path)
            ):
                self.documents.append(doc.Name)
                return doc
        raise AssertionError("%s isn't open" % path)

    def assertOnFaces(self, b, faceC, faceD, centre=FACE_C):
        """B's references are on FaceC and FaceD, and its binder, once recomputed, at `centre`."""
        self.assertEqual(b.getObject("Refs").Ref[1], [faceC])
        self.assertEqual(b.getObject("Other").Ref[1], [faceD])
        b.recompute()
        binder = b.getObject("Binder")
        if binder:
            self.assertTrue(binder.isValid(), binder.getStatusString())
            self.assertTrue(faceCentre(binder.Shape).isEqual(App.Vector(*centre), 1e-6))

    def assertBroken(self, b, faceC, faceD):
        """B's references are broken at their stored indices, not moved (solver off: no
        snapshot)."""
        self.assertEqual(b.getObject("Refs").Ref[1], ["?" + faceC])
        self.assertEqual(b.getObject("Other").Ref[1], ["?" + faceD])
        binder = b.getObject("Binder")
        if binder:
            self.assertEqual(binder.Support[0][1], ("?" + faceC,))
        self.assertIn("Touched", b.getObject("Refs").State)

    def assertRepaired(self, b, faceC, faceD):
        """Solver on: each reference re-derived from its saved fingerprint, with the migration's
        evidence, its owner touched."""
        for name, element in (("Refs", faceC), ("Other", faceD)):
            refs = b.getObject(name)
            report = App.getReferenceReport(refs)
            self.assertEqual(
                [(e["status"], e["new"], e["evidence"]) for e in report],
                [("index", element, "migration: the name moved; %s sits where it was" % element)],
            )
            self.assertIn("Touched", refs.State)
        self.assertOnFaces(b, faceC, faceD)

    def assertReport(self, refs, candidates, roles, evidence=None):
        report = App.getReferenceReport(refs)
        self.assertEqual(len(report), 1, report)
        self.assertEqual(report[0]["status"], "broken")
        self.assertEqual(report[0]["candidates"], candidates)
        self.assertEqual(report[0]["candidate_roles"], roles)
        if evidence:
            self.assertEqual(report[0]["evidence"], evidence)

    def producerFirst(self, config):
        """The issue's case: A migrated and saved on its own, B opened later. B's references stay
        on their faces (solver on) or break (solver off); before ops#116 they followed their names
        to each other's face in every configuration."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)
        aged = ".F%d" % (currentRevision() - 1)
        self.assertNotIn(aged, "".join(stamps(pathA)), "the setup: A migrated")

        # Act
        b = self.open(pathB)

        # Assert
        if b.ReferenceSolver:
            self.assertRepaired(b, faceC, faceD)
        else:
            self.assertBroken(b, faceC, faceD)

    def assertPassed(self, b, faceC, faceD):
        """The pass's outcome: repaired with the solver on, broken with it off."""
        if b.ReferenceSolver:
            self.assertRepaired(b, faceC, faceD)
        else:
            self.assertBroken(b, faceC, faceD)

    def targetOpenedLater(self, config):
        """B opened while A's file was missing, A opened later in the session: B's links attach
        in A's open, and the pass at its end takes them (B was opened before it)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)
        away = os.path.join(self.folder, "away.FCStd")
        os.rename(pathA, away)
        b = self.open(pathB)
        self.assertIsNone(b.getObject("Refs").Ref, "the setup: A missing")
        os.rename(away, pathA)

        # Act
        self.open(pathA)

        # Assert
        self.assertPassed(b, faceC, faceD)

    def targetSavedAtItsPath(self, config):
        """B opened while A's file was missing, then a copy of A saved at A's path: B's links
        attach outside an open (restoreLink) and take the pass there."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)
        other = os.path.join(self.folder, "Other.FCStd")
        os.rename(pathA, other)
        b = self.open(pathB)
        a = self.open(other)

        # Act
        a.saveAs(pathA)

        # Assert
        self.assertPassed(b, faceC, faceD)

    def throughLinkOpenedLater(self, config):
        """B holds references through a Link and was opened while A's file was missing, A opened
        later in the session: they register at A's open and take the pass at its end, not the
        update by name (ops#120)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config, throughLink=True)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)
        away = os.path.join(self.folder, "away.FCStd")
        os.rename(pathA, away)
        b = self.open(pathB)
        os.rename(away, pathA)

        # Act
        self.open(pathA)

        # Assert
        self.assertPassed(b, faceC, faceD)

    def throughLinkSavedAtItsPath(self, config):
        """B holds references through a Link and was opened while A's file was missing, then a
        copy of A saved at A's path: they register outside an open and take the pass there, and
        again, kept, when A is reverted (ops#120)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config, throughLink=True)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)
        other = os.path.join(self.folder, "Other.FCStd")
        os.rename(pathA, other)
        b = self.open(pathB)
        a = self.open(other)

        # Act
        a.saveAs(pathA)

        # Assert
        self.assertPassed(b, faceC, faceD)
        a.restore()
        if b.ReferenceSolver:
            self.assertOnFaces(b, faceC, faceD)
        else:
            self.assertBroken(b, faceC, faceD)

    def consumerReverted(self, config):
        """B holds references through a Link, A migrated: B opened (the pass takes them), then
        File > Revert of B itself, its file still older. The references take the pass again,
        not left to follow their names at A's next edit (ops#124, L3)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config, throughLink=True)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)
        a = self.open(pathA)
        b = self.open(pathB)
        self.assertPassed(b, faceC, faceD)

        # Act
        b.restore()
        a.getObject("Pad2").touch()
        a.recompute()

        # Assert
        if b.ReferenceSolver:
            self.assertOnFaces(b, faceC, faceD)
        else:
            self.assertBroken(b, faceC, faceD)

    def twoProducers(self, config):
        """A property of B with references into two producers, A and its copy A2, both migrated;
        B opened while A2's file is missing: its references into A take the pass at the open.
        A2 opened later: the references into A2 take it too, not the update by name (ops#124,
        L4: the pass was kept per property, so the second producer's were skipped)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        pathA2 = os.path.join(self.folder, "A2.FCStd")
        shutil.copy(pathA, pathA2)
        a, a2, b = self.open(pathA), self.open(pathA2), self.open(pathB)
        both = b.addObject("App::FeaturePython", "Both")
        both.addProperty("App::PropertyXLinkSubList", "Ref")
        both.Ref = [(a.getObject("Pad2"), [faceC]), (a2.getObject("Pad2"), [faceC])]
        b.recompute()
        b.save()
        for doc in (b, a2, a):
            App.closeDocument(doc.Name)
        self.editFiles(pathA, pathB, faceC, faceD)
        files = readFile(pathA2)
        xml = withoutRevision(ageStamps(files["Document.xml"].decode("utf-8")))
        files["Document.xml"] = xml.encode("utf-8")
        mapText = files["Pad2.Shape.Map.txt"].decode("utf-8")
        files["Pad2.Shape.Map.txt"] = swapNames(mapText, "Face", faceC, faceD).encode("utf-8")
        writeFile(pathA2, files)
        self.openAlone(pathA)
        self.openAlone(pathA2)
        away = os.path.join(self.folder, "away.FCStd")
        os.rename(pathA2, away)
        b = self.open(pathB)
        self.assertPassed(b, faceC, faceD)
        os.rename(away, pathA2)

        # Act
        a2 = self.open(pathA2)

        # Assert
        [subs] = [s for obj, s in b.getObject("Both").Ref if obj.Document == a2]
        self.assertEqual(list(subs), [faceC] if b.ReferenceSolver else ["?" + faceC])

    def twoLinks(self, config):
        """twoProducers through two App::Links in B: a plain LinkSubList, [(LinkA, FaceC),
        (LinkA2, FaceC)]. B opened while A2's file is missing: the references through LinkA take
        the pass at the open. A2 opened later: LinkA2's references register again and take it
        too, not the update by name (ops#124 L4, the Opus review of fork PR 249, M3: the pass
        was kept per property)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        pathA2 = os.path.join(self.folder, "A2.FCStd")
        shutil.copy(pathA, pathA2)
        a, a2, b = self.open(pathA), self.open(pathA2), self.open(pathB)
        links = []
        for name, producer in (("LinkA", a), ("LinkA2", a2)):
            link = b.addObject("App::Link", name)
            link.LinkedObject = producer.getObject("Pad2")
            links.append(link)
        both = b.addObject("App::FeaturePython", "Both")
        both.addProperty("App::PropertyLinkSubList", "Ref")
        both.Ref = [(links[0], [faceC]), (links[1], [faceC])]
        b.recompute()
        b.save()
        for doc in (b, a2, a):
            App.closeDocument(doc.Name)
        self.editFiles(pathA, pathB, faceC, faceD)
        files = readFile(pathA2)
        xml = withoutRevision(ageStamps(files["Document.xml"].decode("utf-8")))
        files["Document.xml"] = xml.encode("utf-8")
        mapText = files["Pad2.Shape.Map.txt"].decode("utf-8")
        files["Pad2.Shape.Map.txt"] = swapNames(mapText, "Face", faceC, faceD).encode("utf-8")
        writeFile(pathA2, files)
        self.openAlone(pathA)
        self.openAlone(pathA2)
        away = os.path.join(self.folder, "away.FCStd")
        os.rename(pathA2, away)
        b = self.open(pathB)
        self.assertPassed(b, faceC, faceD)
        os.rename(away, pathA2)

        # Act
        self.open(pathA2)

        # Assert
        subs = [s for obj, s in b.getObject("Both").Ref if obj.Name == "LinkA2"]
        subs = [s for group in subs for s in ((group,) if isinstance(group, str) else group)]
        self.assertEqual(subs, [faceC] if b.ReferenceSolver else ["?" + faceC])

    def chain(self, config):
        """C references B's binder, B references A: opening C loads B and A; B's references into
        A (migrated alone) take the pass, and C's into B, whose names didn't move, are kept."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        b = self.open(pathB)
        c = self.newDocument(config)
        pathC = os.path.join(self.folder, "C.FCStd")
        c.saveAs(pathC)
        refs = c.addObject("App::FeaturePython", "Refs")
        refs.addProperty("App::PropertyXLinkSub", "Ref")
        refs.Ref = (b.getObject("Binder"), ["Face1"])
        # B loads partially with C, its objects that C needs: Refs and Other too
        refs.addProperty("App::PropertyXLinkList", "Keep")
        refs.Keep = [b.getObject("Refs"), b.getObject("Other")]
        c.recompute()
        c.save()
        for doc in list(App.listDocuments().values()):
            App.closeDocument(doc.Name)
        self.editFiles(pathA, pathB, faceC, faceD)
        files = readFile(pathC)
        files["Document.xml"] = withoutRevision(xmlOf(pathC)).encode("utf-8")
        writeFile(pathC, files)
        self.openAlone(pathA)

        # Act
        c = self.open(pathC)

        # Assert
        b = self.documentOf(pathB)
        self.assertEqual(c.getObject("Refs").Ref[1], ["Face1"])
        self.assertNotIn("Touched", c.getObject("Refs").State)
        self.assertPassed(b, faceC, faceD)  # recomputes B (solver on)

    def consumerFirst(self, config):
        """B opened first, A loading with it, both old: the pass leaves the references alone (A's
        names aren't current yet), and A's migration recompute re-derives them."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD)

        # Act
        b = self.open(pathB)
        a = self.documentOf(pathA)
        self.assertEqual(b.getObject("Refs").Ref[1], [faceC], "the names agree with A's maps")
        a.recompute()

        # Assert
        self.assertOnFaces(b, faceC, faceD)

    def shapeLessConsumer(self, config):
        """B holds no shape (a Link to Pad2 and references through it), so only its
        `NamingRevision` tells that it is old: the pass runs on it alone."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config, throughLink=True)
        self.assertEqual(stamps(pathB) - {""}, set(), "the setup: B holds no shape")
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)

        # Act
        b = self.open(pathB)

        # Assert
        if b.ReferenceSolver:
            self.assertRepaired(b, faceC, faceD)
        else:
            self.assertBroken(b, faceC, faceD)

    def savedBeforeTheMigration(self, config):
        """A and B opened together and B saved without the migration recompute (the dialog
        answered No): B's revision is lowered to A's, so the pass still runs once A is migrated."""
        # the path without the naming migration at the open (B4, ops#417: MigrateNamingOnOpen
        # off, as before B4; B4's own tests cover the migration at the open)
        group = App.ParamGet("User parameter:BaseApp/Preferences/Document")
        group.SetBool("MigrateNamingOnOpen", False)
        self.addCleanup(group.RemBool, "MigrateNamingOnOpen")
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD)
        b = self.open(pathB)
        a = self.documentOf(pathA)
        b.save()
        App.closeDocument(b.Name)
        App.closeDocument(a.Name)
        self.assertEqual(namingRevision(pathB), currentRevision() - 1)
        self.openAlone(pathA)

        # Act
        b = self.open(pathB)

        # Assert
        if b.ReferenceSolver:
            self.assertRepaired(b, faceC, faceD)
        else:
            self.assertBroken(b, faceC, faceD)

    def editedWhileClosed(self, config):
        """No naming change: current files, A edited while B was closed so that the two bosses
        trade places. Solver on, B's saved fingerprints are kept at the open, so ops#105's check
        breaks each reference with both faces as candidates (Q2); solver off, they follow their
        names, as within a session."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)

        def tradePlaces(a):
            bosses = a.getObject("Bosses")
            models.moveRectangle(bosses, *RIGHT, first=0)
            models.moveRectangle(bosses, *LEFT, first=4)

        self.openAlone(pathA, tradePlaces)

        # Act
        b = self.open(pathB)

        # Assert: the edit renumbered the faces; the right boss's side (FaceC's name) is now at
        # x = 8, the left boss's (FaceD's name) at x = 18
        pad2 = self.documentOf(pathA).getObject("Pad2")
        atC = face(contains=FACE_C).one(pad2.Shape)[0]
        atD = face(contains=FACE_D).one(pad2.Shape)[0]
        if b.ReferenceSolver:
            self.assertReport(b.getObject("Refs"), [atC, atD], ["place", "name"])
            self.assertReport(b.getObject("Other"), [atD, atC], ["place", "name"])
        else:
            self.assertOnFaces(b, atD, atC, centre=FACE_D)

    def movedAloneAfterMigration(self, config):
        """No name moved, but A was edited after its migration (the bosses 3 mm higher), so each
        face moved alone: kept, as ops#105 keeps it (review F4)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD, move=False)
        self.openAlone(pathA, lambda a: setattr(a.getObject("Pad2"), "Length", 6))

        # Act
        b = self.open(pathB)

        # Assert
        self.assertOnFaces(b, faceC, faceD, centre=(18, 5, 13))

    def movedNameAndEditBreak(self, config):
        """A's names moved and A was edited after its migration, so nothing sits where the faces
        were: broken, with the name's element as the candidate (Q4), never moved to it."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA, lambda a: setattr(a.getObject("Pad2"), "Length", 6))

        # Act
        b = self.open(pathB)

        # Assert
        if b.ReferenceSolver:
            evidence = "migration: the name moved; nothing sits where it was"
            self.assertReport(b.getObject("Refs"), [faceD], ["name"], evidence)
            self.assertReport(b.getObject("Other"), [faceC], ["name"], evidence)
            self.assertEqual(b.getObject("Refs").Ref[1], ["?" + faceC])
        else:
            self.assertBroken(b, faceC, faceD)

    def alreadyBroken(self, config):
        """An old B whose reference to FaceC was already broken (index only) when it was saved:
        the pass keeps it broken at its index (ops#123: the reverse update emptied the sub), and
        takes B's other reference as usual."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        b = self.open(pathB)
        refs = b.getObject("Refs")
        refs.Ref = (self.documentOf(pathA).getObject("Pad2"), ["?" + faceC])
        b.recompute()
        b.save()
        for doc in list(App.listDocuments().values()):
            App.closeDocument(doc.Name)
        self.editFiles(pathA, pathB, faceC, faceD)
        self.openAlone(pathA)

        # Act
        b = self.open(pathB)

        # Assert
        self.assertEqual(b.getObject("Refs").Ref[1], ["?" + faceC])
        other = "%s" if b.ReferenceSolver else "?%s"
        self.assertEqual(b.getObject("Other").Ref[1], [other % faceD])
        b.save()
        self.assertIn('sub="?%s"' % faceC, xmlOf(pathB))
        self.assertNotIn('sub=""', xmlOf(pathB))

    def currentFiles(self, config):
        """Files saved by this build carry the current revision, and opening them changes and
        touches nothing."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        current = namingRevision(pathA)

        # Act
        b = self.open(pathB)

        # Assert
        self.assertIsNotNone(current)
        self.assertEqual(namingRevision(pathB), current)
        for name in ("Refs", "Other"):
            refs = b.getObject(name)
            self.assertNotIn("Touched", refs.State)
            self.assertEqual(App.getReferenceReport(refs), [])
        self.assertOnFaces(b, faceC, faceD)


class TestNamingConsumerPass(ConsumerPassTestBase):
    """Each case in each configuration (`test<Name><Config>`)."""


class TestNamingConsumerPassSolver(ConsumerPassTestBase):
    """Cases of the solver alone (`test<Name><Config>`, V2s and V2is)."""

    def withoutFingerprints(self, config):
        """B saved without fingerprints (Q4, review F1): the open doesn't fill them from the
        names' elements before the pass, so each reference whose name now gives another element
        is broken, with that element as the `name` candidate, never followed."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD)
        files = readFile(pathB)
        files["Document.xml"] = re.sub(r' fp="[^"]*"', "", xmlOf(pathB)).encode("utf-8")
        writeFile(pathB, files)
        self.openAlone(pathA)

        # Act
        b = self.open(pathB)

        # Assert
        evidence = "migration: the name moved; no fingerprint to find its place"
        self.assertReport(b.getObject("Refs"), [faceD], ["name"], evidence)
        self.assertReport(b.getObject("Other"), [faceC], ["name"], evidence)
        self.assertEqual(b.getObject("Refs").Ref[1], ["?" + faceC])
        self.assertEqual(b.getObject("Other").Ref[1], ["?" + faceD])

    def missingAtOpen(self, config):
        """A reference of an old B whose name A no longer has at all (missing at the open) is
        carried by its stored index, verified by its saved fingerprint, in reverse across the
        documents."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(config)
        self.editFiles(pathA, pathB, faceC, faceD, move=False)
        files = readFile(pathB)
        xml = xmlOf(pathB)
        shadowC = shadowOf(xml, faceC)
        name = shadowC[: -len(faceC) - 1]
        gone = name.replace(";F;", ";E;", 1)  # a name of no element of A
        self.assertNotEqual(gone, name, "the setup")
        files["Document.xml"] = withShadows(xml, {faceC: gone + "." + faceC}).encode("utf-8")
        writeFile(pathB, files)
        self.openAlone(pathA)

        # Act
        b = self.open(pathB)

        # Assert
        refs = b.getObject("Refs")
        self.assertEqual(refs.Ref[1], [faceC])
        report = App.getReferenceReport(refs)
        self.assertEqual(
            [(e["status"], e["new"], e["evidence"]) for e in report],
            [("index", faceC, "index carry, fingerprint equal")],
        )

class TestOpenReferenceScope(ConsumerPassTestBase):
    """The end of an open updates the references it can have made stale, not the whole session's
    (ops#1463, notes/scoped-open-reference-update.md). Current files, solver on (V2s)."""

    CONFIG = "V2s"

    def producer(self, name, bodies=1):
        """A document of `bodies` boxes (Pad1, Pad2 as in twoFiles()), each with a reference of
        its own document to its FaceC (`Refs<i>.Ref`). Returns (path, FaceC's index)."""
        doc = self.newDocument(self.CONFIG)
        faceC = None
        for i in range(bodies):
            body = models.body(doc)
            profile = models.sketch(doc, "Profile", models.rectangle(0, 0, 20, 10), body)
            models.pad(body, profile, 10, name="Pad1")
            bosses = models.sketch(
                doc, "Bosses", models.rectangle(*LEFT) + models.rectangle(*RIGHT), body, z=10
            )
            pad2 = models.pad(body, bosses, 3, name="Pad2")
            doc.recompute()
            self.assertTrue(pad2.isValid(), "the setup")
            faceC = face(contains=FACE_C).one(pad2.Shape)[0]
            refs = doc.addObject("App::FeaturePython", "Refs%d" % i)
            refs.addProperty("App::PropertyLinkSub", "Ref")
            refs.Ref = (pad2, [faceC])
        doc.recompute()
        path = os.path.join(self.folder, name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        return path, faceC

    def testOtherDocumentsSkipped(self):
        """With a document of 20 bodies open, opening a document of one body takes only the
        references of the opened one: the open's cost doesn't grow with the session."""
        # Arrange
        pathBig, _ = self.producer("Big", bodies=20)
        pathSmall, _ = self.producer("Small")
        big = self.open(pathBig)
        alone = App.getOpenReferenceUpdate()
        self.assertEqual(alone["documents"], [big.Name], "the setup")
        self.assertGreaterEqual(alone["taken"], 20, "the setup")

        # Act
        small = self.open(pathSmall)

        # Assert
        update = App.getOpenReferenceUpdate()
        self.assertEqual(update["documents"], [small.Name])
        self.assertGreaterEqual(update["skipped"], alone["taken"])
        self.assertLess(update["taken"], alone["taken"])

    def misplacedFile(self, path, right, wrong):
        """The file with its reference's index `right` saved as `wrong`, the name kept: the
        update at the end of the open that resolves it puts it back on `right`."""
        files = readFile(path)
        xml = xmlOf(path)
        edited = re.sub(
            r'(sub|value)="%s" shadow="' % right, r'\1="%s" shadow="' % wrong, xml, count=1
        )
        self.assertNotEqual(edited, xml, "the setup")
        files["Document.xml"] = edited.encode("utf-8")
        writeFile(path, files)

    def testReferenceIntoDocumentOpenedLater(self):
        """An open document's reference into a document opened later in the session is
        updated at that open's end (its producer is in the opened document)."""
        # Arrange
        pathA, pathB, faceC, faceD = self.twoFiles(self.CONFIG)
        self.misplacedFile(pathB, faceC, faceD)
        away = os.path.join(self.folder, "away.FCStd")
        os.rename(pathA, away)
        b = self.open(pathB)
        os.rename(away, pathA)

        # Act
        self.open(pathA)

        # Assert
        self.assertEqual(b.getObject("Refs").Ref[1], [faceC])
        self.assertIn(b.Name, App.getOpenReferenceUpdate()["documents"])

    def testReferenceRegisteredThroughOpenedDocument(self):
        """B's reference goes through B's Link to C's Link to A's Pad2. A and B are open, C was
        missing at B's open; opening C registers it again under A's Pad2, in neither document
        opened, and the end of C's open updates it."""
        # Arrange
        pathA, faceC = self.producer("A")
        a = self.open(pathA)
        pad2 = a.getObject("Pad2")
        faceD = face(contains=FACE_D).one(pad2.Shape)[0]
        c = self.newDocument(self.CONFIG)
        pathC = os.path.join(self.folder, "C.FCStd")
        c.saveAs(pathC)
        linkC = c.addObject("App::Link", "LinkC")
        linkC.LinkedObject = pad2
        c.recompute()
        c.save()
        b = self.newDocument(self.CONFIG)
        pathB = os.path.join(self.folder, "B.FCStd")
        b.saveAs(pathB)
        link = b.addObject("App::Link", "Link")
        link.LinkedObject = linkC
        refs = b.addObject("App::FeaturePython", "Refs")
        refs.addProperty("App::PropertyXLinkSub", "Ref")
        refs.Ref = (link, [faceC])
        b.recompute()
        b.save()
        App.closeDocument(b.Name)
        App.closeDocument(c.Name)
        self.misplacedFile(pathB, faceC, faceD)
        away = os.path.join(self.folder, "away.FCStd")
        os.rename(pathC, away)
        b = self.open(pathB)
        os.rename(away, pathC)
        self.assertEqual(b.getObject("Refs").Ref[1], [faceD], "the setup: not resolved yet")

        # Act
        c = self.open(pathC)

        # Assert
        self.assertEqual(b.getObject("Refs").Ref[1], [faceC])
        update = App.getOpenReferenceUpdate()
        self.assertIn(b.Name, update["documents"])
        self.assertNotIn(a.Name, update["documents"])

    def testRevertUpdatesItsOwnReferences(self):
        """File > Revert updates the reverted document's own references as its open does: no
        later open walks them any more (the skeptic's finding 2)."""
        # Arrange
        path, faceC = self.producer("A")
        a = self.open(path)
        faceD = face(contains=FACE_D).one(a.getObject("Pad2").Shape)[0]
        self.misplacedFile(path, faceC, faceD)

        # Act
        a.restore()

        # Assert
        self.assertEqual(a.getObject("Refs0").Ref[1], [faceC])
        self.assertEqual(App.getOpenReferenceUpdate()["documents"], [a.Name])

    def testReferenceIntoRevertedDocument(self):
        """Another open document's reference into a reverted document follows the revert: the
        reverted producer's faces are back where they were saved, and so is the reference."""
        # Arrange
        path, faceC = self.producer("A")
        a = self.open(path)
        pad2 = a.getObject("Pad2")
        b = self.newDocument(self.CONFIG)
        b.saveAs(os.path.join(self.folder, "B.FCStd"))  # an external link needs its owner saved
        refs = b.addObject("App::FeaturePython", "Refs")
        refs.addProperty("App::PropertyXLinkSub", "Ref")
        refs.Ref = (pad2, [faceC])
        b.recompute()
        bosses = a.getObject("Bosses")
        models.moveRectangle(bosses, *RIGHT, first=0)
        models.moveRectangle(bosses, *LEFT, first=4)
        a.recompute()
        self.assertNotEqual(refs.Ref[1], [faceC], "the setup: the edit renumbered FaceC")

        # Act
        a.restore()

        # Assert
        atC = face(contains=FACE_C).one(a.getObject("Pad2").Shape)[0]
        self.assertEqual(atC, faceC, "the setup: the revert restored the saved faces")
        self.assertEqual(b.getObject("Refs").Ref[1], [faceC])

    def chainEditedWhileMiddleClosed(self, config, kind, closeC, between=None):
        """B's `kind` reference through B's Link to C's Link to A's Pad2, all open; with C closed
        if `closeC`, A is edited so that Pad2's faces renumber, then C opened again (after the
        file `between`, an unrelated document, if given). Returns (B's reference, its index
        before the edit, the last open's update or None)."""
        a = self.newDocument(config)
        body = models.body(a)
        profile = models.sketch(a, "Profile", models.rectangle(0, 0, 20, 10), body)
        models.pad(body, profile, 10, name="Pad1")
        bosses = models.sketch(
            a, "Bosses", models.rectangle(*LEFT) + models.rectangle(*RIGHT), body, z=10
        )
        pad2 = models.pad(body, bosses, 3, name="Pad2")
        a.recompute()
        faceC = face(contains=FACE_C).one(pad2.Shape)[0]
        a.saveAs(os.path.join(self.folder, "A%s.FCStd" % closeC))
        c = self.newDocument(config)
        pathC = os.path.join(self.folder, "C%s.FCStd" % closeC)
        c.saveAs(pathC)
        linkC = c.addObject("App::Link", "LinkC")
        linkC.LinkedObject = pad2
        c.recompute()
        c.save()
        b = self.newDocument(config)
        b.saveAs(os.path.join(self.folder, "B%s.FCStd" % closeC))
        link = b.addObject("App::Link", "Link")
        link.LinkedObject = linkC
        refs = b.addObject("App::FeaturePython", "Refs")
        refs.addProperty(kind, "Ref")
        refs.Ref = (link, [faceC])
        b.recompute()
        b.save()
        if closeC:
            App.closeDocument(c.Name)
        models.moveRectangle(bosses, *RIGHT, first=0)
        models.moveRectangle(bosses, *LEFT, first=4)
        a.recompute()
        update = None
        if between:
            App.closeDocument(self.open(between).Name)
        if closeC:
            c = self.open(pathC)
            update = (App.getOpenReferenceUpdate(), b.Name)
        result = list(refs.Ref[1])
        for doc in (b, c, a):
            App.closeDocument(doc.Name)
        return result, faceC, update

    def chainMiddleClosed(self, config, kind):
        """A reference through a Link chain whose middle document was closed while the producer
        was edited is updated when the middle document opens again, as if it had stayed open
        (review r2 F1)."""
        # Arrange
        open_, faceC, _ = self.chainEditedWhileMiddleClosed(config, kind, False)
        self.assertNotEqual(open_, [faceC], "the setup: with C open the reference follows")

        # Act
        closed, _, (update, owner) = self.chainEditedWhileMiddleClosed(config, kind, True)

        # Assert
        self.assertEqual(closed, open_)
        self.assertIn(owner, update["documents"])

    def testChainMiddleClosedOtherOpenFirst(self):
        """As F1, with an unrelated document opened before the middle one: the reference waits
        for the open that brings its path back (the skeptic's finding 4)."""
        # Arrange
        open_, faceC, _ = self.chainEditedWhileMiddleClosed(self.CONFIG, "App::PropertyXLinkSub", False)
        other, _ = self.producer("Other")

        # Act
        closed, _, _ = self.chainEditedWhileMiddleClosed(
            self.CONFIG, "App::PropertyXLinkSub", True, between=other
        )

        # Assert
        self.assertEqual(closed, open_)



class TestOpenReferenceCost(ConsumerPassTestBase):
    """The end of an open reads the names of a target once per element type, not once per
    property into it, and writes no record of an unchanged file (ops#1303,
    notes/open-reference-update-1303.md). Current files, solver on (V2s)."""

    CONFIG = "V2s"
    HOLES = 4  # by HOLES: a plate's grid of round holes, no two of one radius
    SKETCHES = 6  # on the plate's top, each with one hole's rim: 2 properties into the Pad each

    def centre(self, k):
        return 10.0 * (k // self.HOLES + 1), 10.0 * (k % self.HOLES + 1)

    def plate(self):
        doc = self.newDocument(self.CONFIG)
        body = models.body(doc)
        side = 10.0 * (self.HOLES + 1)
        holes = [
            models.circle(*self.centre(k), 2 + 0.05 * k) for k in range(self.HOLES * self.HOLES)
        ]
        profile = models.sketch(doc, "Plate", models.rectangle(0, 0, side, side) + holes, body)
        profile.addConstraint(Sketcher.Constraint("Radius", 4, 2.0))  # the first hole's
        pad = models.pad(body, profile, 5, name="Plated")
        doc.recompute()
        top = next(
            i
            for i, f in enumerate(pad.Shape.Faces, 1)
            if len(f.Wires) > 1 and abs(f.CenterOfMass.z - 5) < 1e-7
        )
        for k in range(self.SKETCHES):
            sketch = body.newObject("Sketcher::SketchObject", "S%d" % k)
            sketch.AttachmentSupport = (pad, ["Face%d" % top])
            sketch.MapMode = "FlatFace"
            sketch.addExternal(pad.Name, "Edge%d" % self.rim(pad, k))
        doc.recompute()
        self.assertTrue(all(o.isValid() for o in doc.Objects), "the setup")
        return doc

    def rim(self, pad, k):
        """The index of the top rim of hole `k`, by its place."""
        x, y = self.centre(k)
        return next(
            i
            for i, e in enumerate(pad.Shape.Edges, 1)
            if len(e.Vertexes) == 1
            and (e.Curve.Center - App.Vector(x, y, 5)).Length < 1e-7
        )

    def assertOnRims(self, doc):
        pad = doc.getObject("Plated")
        for k in range(self.SKETCHES):
            (target, subs), *others = doc.getObject("S%d" % k).ExternalGeometry
            self.assertEqual((target.Name, others), (pad.Name, []))
            self.assertEqual(tuple(subs), ("Edge%d" % self.rim(pad, k),))

    def testNamesReadOncePerType(self):
        # Arrange
        path = self.save(self.plate(), "Plate")

        # Act
        doc = self.open(path)

        # Assert
        update = App.getOpenReferenceUpdate()
        self.assertGreaterEqual(update["taken"], 2 * self.SKETCHES, "the setup")
        self.assertEqual(update["twinBuilds"], 2, "Edge and Face")
        self.assertEqual(update["written"], 0)
        self.assertOnRims(doc)

    def testEditKeepsTheRims(self):
        """An edit of a hole: the solve of the plate made again reads its names once per type,
        and every sketch keeps the rim it was given."""
        # Arrange
        doc = self.open(self.save(self.plate(), "Plate"))
        before = App.getOpenReferenceUpdate()["twinBuildsInAll"]

        # Act
        doc.getObject("Plate").setDatum(0, App.Units.Quantity("3.5 mm"))
        doc.recompute()

        # Assert
        x, y = self.centre(0)
        rim = doc.getObject("Plated").Shape.Edges[self.rim(doc.getObject("Plated"), 0) - 1]
        self.assertAlmostEqual(rim.Curve.Radius, 3.5, msg="the setup")
        self.assertOnRims(doc)
        # the solve's two, and at most one per sketch, whose own refresh runs outside a solve
        builds = App.getOpenReferenceUpdate()["twinBuildsInAll"] - before
        self.assertLessEqual(builds, 2 + self.SKETCHES)


def _addConfigTests():
    for method in (
        "producerFirst",
        "targetOpenedLater",
        "targetSavedAtItsPath",
        "throughLinkOpenedLater",
        "throughLinkSavedAtItsPath",
        "consumerReverted",
        "twoProducers",
        "twoLinks",
        "chain",
        "consumerFirst",
        "shapeLessConsumer",
        "savedBeforeTheMigration",
        "editedWhileClosed",
        "movedAloneAfterMigration",
        "movedNameAndEditBreak",
        "alreadyBroken",
        "currentFiles",
    ):
        for config in RUN_CONFIGS:

            def test(self, method=method, config=config):
                getattr(self, method)(config)

            test.__name__ = "test%s%s%s" % (method[0].upper(), method[1:], config)
            summary = getattr(TestNamingConsumerPass, method).__doc__.split(".")[0]
            test.__doc__ = "%s (%s)" % (summary, config)
            setattr(TestNamingConsumerPass, test.__name__, test)
    for method in ("withoutFingerprints", "missingAtOpen"):
        for config in ("V2s", "V2is"):

            def test(self, method=method, config=config):
                getattr(self, method)(config)

            test.__name__ = "test%s%s%s" % (method[0].upper(), method[1:], config)
            summary = getattr(TestNamingConsumerPassSolver, method).__doc__.split(".")[0]
            test.__doc__ = "%s (%s)" % (summary, config)
            setattr(TestNamingConsumerPassSolver, test.__name__, test)
    for config in ("V2", "V2s"):
        for kind in ("XLinkSub", "LinkSub"):

            def test(self, config=config, kind=kind):
                self.chainMiddleClosed(config, "App::Property" + kind)

            test.__name__ = "testChainMiddleClosed%s%s" % (kind, config)
            summary = TestOpenReferenceScope.chainMiddleClosed.__doc__.split(".")[0]
            test.__doc__ = "%s (%s, %s)" % (summary, kind, config)
            setattr(TestOpenReferenceScope, test.__name__, test)


_addConfigTests()
