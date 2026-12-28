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
"""The difference check at the open of an older release's file (FreeCAD-CH ops#323 PR E1,
CompatCheck.py).

The model: a box 10 x 6 x 4 with a blind hole, a cylinder r 1 from z = 2 to z = 4 cut from it, and
the cut's four top edges filleted. Saved by this build, its `ForkRelease` is rewritten one below
this build's, so the open treats it as a file of the previous release. The stand-in for a result
change (probe P3's): the cylinder moved down to z = 1 between the snapshot and the recompute, so the
hole is 3 deep and the cut's volume falls by pi (one more unit of the r 1 hole)."""

import json
import math
import os
import re
import shutil
import tempfile
import types
import unittest
from unittest import mock
import zipfile

import FreeCAD as App
import Part

import CompatCheck
import CompatRecord

FORK_RELEASE = re.compile(r'(<Document\b[^>]*\bForkRelease=")(\d+)(")')


def _savedRelease(path):
    with zipfile.ZipFile(path) as archive:
        return int(FORK_RELEASE.search(archive.read("Document.xml").decode("utf-8")).group(2))


def _editDocumentXml(path, edit):
    """Rewrites the file's Document.xml in place with `edit(text)`, every other entry byte for
    byte."""
    temp = path + ".tmp"
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "Document.xml":
                text = data.decode("utf-8")
                data = edit(text).encode("utf-8")
            zout.writestr(item, data)
    os.replace(temp, path)


def _setRelease(path, release):
    """Rewrites the file's `ForkRelease` in place, every other entry byte for byte."""

    def edit(text):
        text, count = FORK_RELEASE.subn(lambda m: f"{m[1]}{release}{m[3]}", text, count=1)
        assert count == 1, "no ForkRelease in Document.xml"
        return text

    _editDocumentXml(path, edit)


class AbortingCopy:
    """A Part::FeaturePython copy of its Source's shape whose recompute stops while `stop` is set
    (the test treats its message as a stopped recompute's status)."""

    stop = False

    def __init__(self, obj):
        obj.addProperty("App::PropertyLink", "Source")
        obj.Proxy = self

    def execute(self, obj):
        if AbortingCopy.stop:
            raise App.Base.FreeCADAbort("stopped by the test")
        obj.Shape = obj.Source.Shape.copy()

    def dumps(self):
        return None

    def loads(self, state):
        return None


PART_PARAMS = "User parameter:BaseApp/Preferences/Mod/Part/General"


class LateBox:
    """A PartDesign Python feature whose execute computes for 0.6 s of CPU time on the calling
    thread (what the time limit for one feature's geometry counts), then adds a cube of 4
    (KernelBudgetTest's)."""

    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        import time

        import Part

        start = time.thread_time()
        while time.thread_time() - start < 0.6:
            pass
        cube = Part.makeBox(4, 4, 4)
        obj.AddSubShape = cube
        obj.Shape = cube

    def dumps(self):
        return None

    def loads(self, state):
        return None


class XCopy:
    """A Part::FeaturePython copy of its Source's shape, which may be in another document."""

    def __init__(self, obj):
        obj.addProperty("App::PropertyXLink", "Source")
        obj.Proxy = self

    def execute(self, obj):
        obj.Shape = obj.Source.Shape.copy()

    def dumps(self):
        return None

    def loads(self, state):
        return None


def _plate(points, r=1.0):
    """A plate 20 x 20 x 4 with a hole at each of `points`."""
    shape = Part.makeBox(20, 20, 4, App.Vector(-10, -10, 0))
    for x, y in points:
        shape = shape.cut(Part.makeCylinder(r, 4, App.Vector(x, y, 0)))
    return shape.Solids[0]


def _ring(n, radius, at):
    angles = [math.radians(at + 360 * i / n) for i in range(n)]
    return [(radius * math.cos(a), radius * math.sin(a)) for a in angles]


def _divided(shape, y=0.0):
    """The same body made of the halves on both sides of the plane at `y`, their faces not joined."""
    half = Part.makeBox(1000, 1000, 1000, App.Vector(-500, y, -500))
    return shape.common(half).fuse(shape.cut(half)).Solids[0]


class HoledPlate:
    """A Part::FeaturePython plate with four holes on a circle. `how` {object name: "divided",
    "turned", "moved", "noise", "shifted" or "wider"} is the stand-in change: the same body with
    its faces divided; that with the holes turned by 45 degrees, which keeps volume, area, centre
    and box too; the holes turned alone; the holes 0.00002 mm further out; and the divided body
    with the radius `hole` of the holes 0.000002 mm or 0.001 mm larger."""

    how = {}
    hole = 1.0

    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        how = HoledPlate.how.get(obj.Name)
        radius = 6.00002 if how == "noise" else 6
        hole = HoledPlate.hole + {"shifted": 2e-6, "wider": 1e-3}.get(how, 0)
        shape = _plate(_ring(4, radius, 45 if how in ("turned", "moved") else 0), hole)
        divided = ("divided", "turned", "shifted", "wider")
        obj.Shape = _divided(shape) if how in divided else shape

    def dumps(self):
        return None

    def loads(self, state):
        return None


class CompatCheckTest(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="compatcheck-"))
        self.cache = os.path.join(self.dir, "cache", "cache.json")
        self._cachePath = CompatCheck.cachePath
        CompatCheck.cachePath = lambda: self.cache
        self._env = os.environ.pop("FREECAD_COMPAT_CHECK", None)
        self.addCleanup(self._restore)

    def _restore(self):
        CompatCheck.cachePath = self._cachePath
        CompatCheck.beforeRecompute = None
        if self._env is not None:
            os.environ["FREECAD_COMPAT_CHECK"] = self._env
        else:
            os.environ.pop("FREECAD_COMPAT_CHECK", None)
        for name in list(App.listDocuments()):
            if name.startswith("CompatCheck"):
                App.closeDocument(name)
        shutil.rmtree(self.dir, ignore_errors=True)

    # -- the model ---------------------------------------------------------------------------

    def _saved(self, name="CompatCheckModel", folder=None, release=None):
        """The model saved in `folder`, its ForkRelease set to `release` (default: this build's
        minus 1). Returns the path."""
        doc = App.newDocument(name)
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        tool = doc.addObject("Part::Cylinder", "Tool")
        tool.Radius, tool.Height = 1, 2
        tool.Placement.Base = App.Vector(5, 3, 2)
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = box, tool
        doc.recompute()
        fillet = doc.addObject("Part::Fillet", "Fillet")
        fillet.Base = cut
        top = [
            i + 1
            for i, e in enumerate(cut.Shape.Edges)
            if abs(e.BoundBox.ZMin - 4) < 1e-9 and abs(e.BoundBox.ZMax - 4) < 1e-9
            and e.Curve.TypeId == "Part::GeomLine"
        ]
        self.assertEqual(len(top), 4)
        fillet.Edges = [(i, 0.5, 0.5) for i in top]
        doc.recompute()
        self.assertTrue(fillet.Shape.isValid())
        folder = folder or self.dir
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1 if release is None else release)
        return path

    def _open(self, path):
        """The opened document and the check's report lines for it (CompatCheck.reports)."""
        CompatCheck.reports.clear()
        doc = App.openDocument(path)
        entry = CompatCheck.reports.get(doc.Name, {})
        return doc, "".join(line + chr(10) for line in entry.get("lines", []))

    @staticmethod
    def _legacyFolder(path):
        return os.path.join(os.path.dirname(path), f"legacy-before-{CompatCheck._folderTag()}")

    # -- the tests ---------------------------------------------------------------------------

    def testUnchangedIsSameAndCached(self):
        """A file whose recompute gives its saved results: "same", no copy, a cache entry, and the
        next open of the unchanged file skips the check."""
        # Arrange
        path = self._saved()

        # Act
        doc, log = self._open(path)
        App.closeDocument(doc.Name)
        again, log2 = self._open(path)

        # Assert
        self.assertIn("against", log)
        self.assertRegex(log, r"Checked 'CompatCheckModel' \(saved by .*\) against .*: same")
        self.assertFalse(os.path.exists(self._legacyFolder(path)))
        self.assertTrue(os.path.isfile(self.cache))
        self.assertNotIn("Checked 'CompatCheckModel'", log2, "the cache skips the second check")
        self.assertNotIn("ForkCH.Upgrade", "".join(again.Meta.keys()))

    def _savedLine(self, moved=None):
        """A datum line as a release before fork-1.0.5 saved it: the ends of its endless edge as
        numbers of 101 digits, which can't be read back (ops#956). `moved`: attributes of its
        placement in the file that are not what its attachment gives."""
        doc = App.newDocument("CompatCheckLine")
        body = doc.addObject("PartDesign::Body", "Body")
        line = body.newObject("PartDesign::Line", "Line")
        axis = [o for o in body.Origin.OutList if o.Role == "X_Axis"][0]
        line.AttachmentSupport, line.MapMode = [(axis, "")], "ObjectZ"
        line.AttachmentOffset.Base = App.Vector(3, 0, 0)
        doc.recompute()
        brep = line.Shape.exportBrepToString()
        path = os.path.join(self.dir, "CompatCheckLine.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        brep, count = re.subn(r"\b2e\+100\b", "2" + 100 * "0" + ".000000000000000", brep)
        self.assertEqual(count, 2)

        def edit(text):
            text, count = re.subn(r'file="Line\.Shape\.\w+"', 'file="Line.Shape.brp"', text)
            self.assertEqual(count, 1)
            if moved:
                start = text.index('<Object name="Line"')
                place = text.index("<PropertyPlacement ", text.index('name="Placement"', start))
                self.assertLess(place, text.index("</Object>", start))
                end = text.index("/>", place)
                text = text[:place] + f"<PropertyPlacement {moved}" + text[end:]
            return text

        _editDocumentXml(path, edit)
        temp = path + ".tmp"
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(temp, "w") as zout:
            for item in zin.infolist():
                if re.fullmatch(r"Line\.Shape\.(bin|brp)", item.filename):
                    zout.writestr("Line.Shape.brp", brep)
                else:
                    zout.writestr(item, zin.read(item.filename))
        os.replace(temp, path)
        _setRelease(path, 13)
        return path

    def _openLine(self, moved=None):
        """Opens it; returns the document, the report and the saved shape the check took"""
        taken = []
        real = CompatCheck.snapshot

        def seen(doc):
            line = doc.getObject("Line")
            self.assertTrue(line.Shape.isNull(), "read after all: this tests nothing")
            answer = real(doc)
            taken.append((CompatCheck._state[doc.Name]["beforeShapes"]["Line"], line.Placement))
            return answer

        with mock.patch.object(CompatCheck, "snapshot", seen):
            doc, _log = self._open(self._savedLine(moved))
        return doc, CompatCheck.reports[doc.Name], *taken[0]

    def testADatumLineThatCannotBeRead(self):
        """It is the same line once opened, so nothing is reported (ops#1530)"""
        doc, report, shape, placement = self._openLine()
        self.assertEqual(report["verdict"], "same", report)
        # the saved shape can be shown again: the line then stays where it is
        line = doc.getObject("Line")
        self.assertGreater(line.Placement.Base.Length, 1)
        self.assertTrue(line.Placement.isSame(placement, 1e-9))
        line.Shape = shape
        self.assertTrue(line.Placement.isSame(placement, 1e-9), line.Placement)

    def testADatumLineThatCannotBeReadAndMoved(self):
        """Its place and its direction are compared all the same"""
        for moved in (
            'Px="0" Py="7" Pz="0" Q0="0" Q1="0" Q2="0" Q3="1"',
            'Px="3" Py="0" Pz="0" Q0="0.6" Q1="0" Q2="0" Q3="0.8"',
        ):
            with self.subTest(moved=moved):
                doc, report, _shape, _placement = self._openLine(moved)
                self.assertEqual(report["verdict"], "differ")
                self.assertRegex(report["objects"]["Line"], "(?i)placement")
                App.closeDocument(doc.Name)

    def testResultChangeIsReportedAndCopied(self):
        """The stand-in change: "differ" with the cut, the fillet and the tool listed, the cut's
        volume down by pi; the copy is the file's bytes; LEGACY.txt and Meta are written; the next
        open reports one line and is not recomputed (ops#1449), its results as saved. With no
        listed change: the real ones for a Part::Fillet would explain it."""
        # Arrange
        listed = mock.patch.object(CompatCheck, "RESULT_CHANGES", [])
        listed.start()
        self.addCleanup(listed.stop)
        path = self._saved()
        with open(path, "rb") as fh:
            original = fh.read()
        volumes = {}

        def moveTool(doc):
            volumes["before"] = doc.getObject("Cut").Shape.Volume
            doc.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
            doc.getObject("Tool").Height = 3

        CompatCheck.beforeRecompute = moveTool

        # Act
        doc, log = self._open(path)

        # Assert
        self.assertIn("computes differently", log)
        for label in ("Cut", "Fillet", "Tool"):
            self.assertRegex(log, rf"\n?.*  {label}: ", label)
        self.assertNotRegex(log, r"  Box: ")
        cut = doc.getObject("Cut").Shape.Volume
        self.assertAlmostEqual(volumes["before"] - cut, math.pi, places=6)
        self.assertAlmostEqual(cut, 240 - 3 * math.pi, places=6)
        self.assertIn("not explained by a listed change", log)
        folder = self._legacyFolder(path)
        copy = os.path.join(folder, os.path.basename(path))
        with open(copy, "rb") as fh:
            self.assertEqual(fh.read(), original)
        record = open(os.path.join(folder, CompatCheck.LEGACY_RECORD), encoding="utf-8").read()
        self.assertIn(os.path.basename(path), record)
        meta = [v for k, v in doc.Meta.items() if k.startswith("ForkCH.Upgrade.")]
        self.assertEqual(len(meta), 1)
        self.assertIn("Cut", meta[0])
        App.closeDocument(doc.Name)

        calls = []
        CompatCheck.beforeRecompute = lambda d: calls.append(d.Name)
        doc, log2 = self._open(path)
        self.assertIn("warned before", log2)
        self.assertIn("recompute and save it once", log2)
        self.assertEqual(len(log2.strip().splitlines()), 1, log2)
        self.assertEqual(calls, [], "not recomputed")
        self.assertAlmostEqual(doc.getObject("Cut").Shape.Volume, volumes["before"], places=6)
        self.assertEqual(CompatCheck.reports[doc.Name]["objects"].keys(), {"Cut", "Fillet", "Tool"})
        self.assertEqual(
            [o.Name for o in doc.Objects if "Touched" not in o.State], [], "left touched"
        )
        self.assertFalse(os.path.exists(os.path.join(folder, "CompatCheckModel.2.FCStd")))

    def testRegistryEntriesAreWellFormed(self):
        """Each RESULT_CHANGES entry names a release this build knows (RELEASE_TAGS, at most this
        build's), an ops issue, object types as TypeIds and a text: a misspelt type or a release
        typed as its tag would never match. "records" is optional (which records need an entry:
        TestCompatCorpus.testDesignedChangesAreRegistered)."""
        build = App.getForkRelease()
        for change in CompatCheck.RESULT_CHANGES:
            with self.subTest(issue=change.get("issue")):
                self.assertEqual(set(change) - {"records"}, {"release", "issue", "types", "text"})
                self.assertIsInstance(change.get("records", ()), tuple)
                self.assertIsInstance(change["release"], int)
                self.assertIn(change["release"], CompatCheck.RELEASE_TAGS)
                self.assertLessEqual(change["release"], build)
                self.assertRegex(change["issue"], r"^ops#[0-9]+$")
                self.assertTrue(change["types"])
                for t in change["types"]:
                    self.assertRegex(t, r"^[A-Za-z]+::[A-Za-z0-9]+$")
                self.assertTrue(change["text"].strip())

    def testRefineChangesNameEveryRefiningType(self):
        """Every type this build can refine is among the types of the changes of refine itself: a
        Pad whose circle refine now joins was listed with five changes, none of them that one, as
        its entry named only the four types of the corpus models (ops#1428, ops#1543)."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not built")

        doc = App.newDocument("CompatCheckRefining")
        refining = {"Part::Refine"}
        for name in doc.supportedTypes():
            if name.startswith(("Part::", "PartDesign::")):
                try:
                    obj = doc.addObject(name, "Object")
                except Exception:
                    continue  # an abstract type
                if obj is not None and "Refine" in obj.PropertiesList:
                    refining.add(name)
        changes = [c for c in CompatCheck.RESULT_CHANGES if c["text"].startswith("refine ")]

        # Assert
        self.assertGreater(len(refining), 50)
        self.assertEqual(len(changes), 2)
        for change in changes:
            with self.subTest(change["issue"]):
                self.assertEqual(refining - set(change["types"]), set())

    def testOlderFilletDifferenceIsExplained(self):
        """A file saved by fork-2.2.0 (release 16) whose Part::Fillet computes differently: the
        report gives the fillet entry's text (fork PR 727, release 17) instead of "not explained";
        the same file saved by release 17 gets no release-17 text (the change was already in it;
        the later releases' texts are testOlderFilletDifferenceIsExplainedAfter2_3)."""
        # Arrange
        def moveTool(doc):
            doc.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
            doc.getObject("Tool").Height = 3

        old = self._saved(name="CompatCheckOld", release=16)
        new = self._saved(name="CompatCheckNew", release=17)
        CompatCheck.beforeRecompute = moveTool

        # Act
        doc, log = self._open(old)
        explained = CompatCheck.reports[doc.Name].get("explained")
        App.closeDocument(doc.Name)
        doc2, log2 = self._open(new)
        explained2 = CompatCheck.reports[doc2.Name].get("explained")

        # Assert
        self.assertIn("computes differently", log)
        self.assertRegex(log, r"  Fillet: ")
        self.assertNotIn("not explained by a listed change", log)
        own = sorted(t for t in explained if t.startswith("fork-2.3.0: "))
        self.assertEqual(len(own), 2, explained)  # the cut's refine has a change of its own
        self.assertRegex(own[0], r"^fork-2\.3\.0: a fillet around a ring .*\(ops#1431\)$")
        self.assertRegex(own[1], r"^fork-2\.3\.0: refine joins a whole circle .*\(ops#1428\)$")
        self.assertIn("computes differently", log2)
        self.assertEqual([t for t in explained2 if t.startswith("fork-2.3.0: ")], [], explained2)

    def testOlderFilletDifferenceIsExplainedAfter2_3(self):
        """A file saved by fork-2.3.0 (release 17) whose Part::Fillet computes differently: the
        report gives fork-2.4.0's (release 18) texts for the fillet and its cut, the band touch's
        among them (fork PR 769), and no fork-2.3.0 text; the same file saved by release 18 gets
        no fork-2.4.0 text (those changes were already in it; the later releases' texts are
        testOlderFilletDifferenceIsExplainedAfter2_4)."""
        # Arrange
        def moveTool(doc):
            doc.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
            doc.getObject("Tool").Height = 3

        old = self._saved(name="CompatCheckOld", release=17)
        new = self._saved(name="CompatCheckNew", release=18)
        CompatCheck.beforeRecompute = moveTool
        types = {"Part::Cut", "Part::Fillet"}
        expected = [
            c["issue"]
            for c in CompatCheck.RESULT_CHANGES
            if c["release"] == 18 and set(c["types"]) & types
        ]

        # Act
        doc, log = self._open(old)
        explained = CompatCheck.reports[doc.Name].get("explained")
        App.closeDocument(doc.Name)
        doc2, log2 = self._open(new)
        explained2 = CompatCheck.reports[doc2.Name].get("explained")

        # Assert
        self.assertIn("computes differently", log)
        self.assertRegex(log, r"  Fillet: ")
        self.assertNotIn("not explained by a listed change", log)
        self.assertTrue(expected)
        self.assertEqual([t for t in explained if t.startswith("fork-2.3.0: ")], [], explained)
        own = [t for t in explained if t.startswith("fork-2.4.0: ")]
        self.assertEqual(len(own), len(expected), explained)
        for text in own:
            self.assertRegex(text, r"^fork-2\.4\.0: .*\(ops#[0-9]+\)$")
        self.assertEqual(sorted(t.rsplit("(", 1)[1][:-1] for t in own), sorted(expected))
        band = [t for t in explained if "(fork PR 769) (ops#1471)" in t]
        self.assertEqual(len(band), 1, explained)
        self.assertRegex(band[0], r"^fork-2\.4\.0: a fillet or chamfer whose band edge touches ")
        self.assertIn("computes differently", log2)
        self.assertEqual([t for t in explained2 if t.startswith("fork-2.4.0: ")], [], explained2)

    def testOlderFilletDifferenceIsExplainedAfter2_4(self):
        """A file saved by fork-2.4.0 (release 18) whose Part::Fillet computes differently: the
        report gives fork-2.4.1's (release 19) texts for a Part::Fillet, the round over an earlier
        round's among them (fork PR 781), and no older text; the same file saved by release 19
        gets none and says so."""
        # Arrange
        def moveTool(doc):
            doc.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
            doc.getObject("Tool").Height = 3

        old = self._saved(name="CompatCheckOld", release=18)
        new = self._saved(name="CompatCheckNew", release=19)
        CompatCheck.beforeRecompute = moveTool

        # Act
        doc, log = self._open(old)
        explained = CompatCheck.reports[doc.Name].get("explained")
        App.closeDocument(doc.Name)
        doc2, log2 = self._open(new)
        explained2 = CompatCheck.reports[doc2.Name].get("explained")

        # Assert
        self.assertIn("computes differently", log)
        self.assertRegex(log, r"  Fillet: ")
        self.assertNotIn("not explained by a listed change", log)
        own = [t for t in explained if t.startswith("fork-2.4.1: ")]
        self.assertEqual(
            [re.search(r"fork PR ([0-9]+)\)", t)[1] for t in own], ["672", "774", "781"], explained
        )
        older = [t for t in explained if t.startswith(("fork-2.3.0: ", "fork-2.4.0: "))]
        self.assertEqual(older, [], explained)
        self.assertIn("computes differently", log2)
        self.assertEqual([t for t in explained2 if t.startswith("fork-2.4.1: ")], [], explained2)

    def testAnEarlierBuildOfTheSameReleaseIsNamed(self):
        """A release number that was never tagged has its successor's name (21 and 22 are
        fork-2.4.5, as 23 is). A file saved by such a build, whose fillet computes differently, is
        "saved by an earlier build of" that release, at the first open, at the next one and in the
        copy's record; an older release's file, and this build's own number, keep their names."""
        # Arrange
        def moveTool(doc):
            doc.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
            doc.getObject("Tool").Height = 3

        build = App.getForkRelease()
        tags = {**CompatCheck.RELEASE_TAGS, build - 2: "fork-9.8", build - 1: "fork-9.9"}
        tags[build] = "fork-9.9"
        path = self._saved(name="CompatCheckSameName", release=build - 1)
        older = self._saved(name="CompatCheckOlderName", release=build - 2)
        CompatCheck.beforeRecompute = moveTool

        with mock.patch.object(CompatCheck, "RELEASE_TAGS", tags):
            # Act
            names = [CompatCheck.savedBy(r) for r in (build - 2, build - 1, build)]
            doc, log = self._open(path)
            App.closeDocument(doc.Name)
            again, log2 = self._open(path)
            other, log3 = self._open(older)
            with open(
                os.path.join(self._legacyFolder(path), CompatCheck.LEGACY_RECORD), encoding="utf-8"
            ) as fh:
                record = fh.read()

        # Assert
        self.assertEqual(names, ["fork-9.8", "an earlier build of fork-9.9", "fork-9.9"])
        for text in (log, log2):
            self.assertRegex(
                text,
                r"'CompatCheckSameName' \(saved by an earlier build of fork-9\.9\) computes "
                r"differently in fork-9\.9",
            )
        self.assertIn("warned before", log2)
        self.assertIn("\tsaved by an earlier build of fork-9.9\t", record)
        self.assertRegex(
            log3, r"\(saved by fork-9\.8\) computes differently in fork-9\.9", "an older release"
        )

    def testSavedTouchedIsNotCompared(self):
        """A tool made wider and saved without a recompute gives no difference. Its own shape follows
        its radius at once, so it counts as compared; the cut's does not, and one line of the log
        names it as left out (ops#1528)."""
        # Arrange
        doc = App.newDocument("CompatCheckTouched")
        box = doc.addObject("Part::Box", "Box")
        tool = doc.addObject("Part::Cylinder", "Tool")
        tool.Radius, tool.Height = 1, 20
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = box, tool
        doc.recompute()
        tool.Radius = 2  # an edit saved without a recompute
        path = os.path.join(self.dir, "CompatCheckTouched.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)

        # Act
        doc, log = self._open(path)

        # Assert
        self.assertRegex(log, r"Checked 'CompatCheckTouched' .*: same")
        self.assertRegex(
            log,
            r"'CompatCheckTouched': 1 objects not compared .*; 1 of them came out differently, "
            r"by those inputs or by .*: Cut\n",
        )
        self.assertEqual(
            sorted(CompatCheck.notComparedOf(doc)), ["Cut", "Tool"], "the tool and what uses it"
        )

    def testNotChecked(self):
        """No check: a release-0 file, a pre-beta file, the switch off, a legacy copy."""
        cases = {
            "CompatCheckZero": dict(release=0),
            "CompatCheckPreBeta": dict(release=CompatCheck.BETA_RELEASE - 1),
        }
        for name, kwargs in cases.items():
            with self.subTest(name):
                path = self._saved(name, **kwargs)
                doc, log = self._open(path)
                self.assertNotIn("Checked '", log)
                App.closeDocument(doc.Name)
        with self.subTest("switch off"):
            path = self._saved("CompatCheckOff")
            os.environ["FREECAD_COMPAT_CHECK"] = "0"
            doc, log = self._open(path)
            os.environ.pop("FREECAD_COMPAT_CHECK")
            self.assertNotIn("Checked '", log)
            App.closeDocument(doc.Name)
        with self.subTest("legacy copy"):
            folder = os.path.join(self.dir, f"legacy-before-{CompatCheck._folderTag()}")
            path = self._saved("CompatCheckLegacy", folder=folder)
            with open(os.path.join(folder, CompatCheck.LEGACY_RECORD), "w") as fh:
                fh.write("x\n")
            doc, log = self._open(path)
            self.assertNotIn("Checked '", log)
            self.assertIn("is a legacy copy", log)

    def testCopyFallsBackToTheUserFolder(self):
        """When the copy beside the file can't be made (a file stands where the legacy folder
        would go), the copy goes to the FreeCAD folder and the report names it."""
        # Arrange
        path = self._saved()
        with open(self._legacyFolder(path), "w") as fh:
            fh.write("in the way\n")
        CompatCheck.beforeRecompute = lambda doc: setattr(doc.getObject("Tool"), "Height", 1.5)

        # Act
        doc, log = self._open(path)

        # Assert
        self.assertIn("computes differently", log)
        self.assertIn(os.path.join("CompatCheck", "legacy"), log)
        self.assertNotIn("no copy of the file as it was could be made", log)

    # -- E2: the flags and "Reopen as saved" (notes/upgrade-check-e2.md) ------------------------

    def _differ(self, path):
        """Opens `path` with the stand-in change (the tool 1.5 high): "differ"."""
        CompatCheck.beforeRecompute = lambda doc: setattr(doc.getObject("Tool"), "Height", 1.5)
        doc, log = self._open(path)
        CompatCheck.beforeRecompute = None
        self.assertIn("computes differently", log)
        return doc

    def testLegacyCopyIsNotSavedInPlace(self):
        """The legacy copy opens flagged LegacyCopy: doc.save() refuses with the message, and so
        does a Save As onto the same file spelled another way; the file is unchanged. A Save As
        to another folder works and the new file has no flag, but it keeps the old release's
        stamp at every save, so its next open checks it: a legacy copy's shapes saved elsewhere
        never pass as this build's."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        copy = CompatCheck.reports[doc.Name]["copy"]
        App.closeDocument(doc.Name)
        with open(copy, "rb") as fh:
            original = fh.read()

        # Act
        legacy, log = self._open(copy)

        # Assert
        self.assertEqual(CompatCheck.reports[legacy.Name]["verdict"], "legacy")
        self.assertIn("legacy copy", App.getCompatFlag(legacy, "LegacyCopy"))
        with self.assertRaises(Exception) as refused:
            legacy.save()
        self.assertIn("not saved in place", str(refused.exception))
        folder = os.path.dirname(copy)
        respelled = os.path.join(folder, "..", os.path.basename(folder), os.path.basename(copy))
        self.assertNotEqual(respelled, copy)
        with self.assertRaises(Exception):
            legacy.saveAs(respelled)
        self.assertIn("legacy copy", App.getCompatFlag(legacy, "LegacyCopy"))
        with open(copy, "rb") as fh:
            self.assertEqual(fh.read(), original, "the legacy copy is unchanged")
        old = App.getForkRelease() - 1
        elsewhere = os.path.join(self.dir, "elsewhere")
        os.makedirs(elsewhere)
        kept = os.path.join(elsewhere, "Kept.FCStd")
        legacy.saveAs(kept)
        self.assertEqual(App.getCompatFlag(legacy, "LegacyCopy"), "")
        self.assertEqual(_savedRelease(kept), old)
        legacy.save()  # its own file now
        self.assertEqual(_savedRelease(kept), old, "still the old release's shapes")
        App.closeDocument(legacy.Name)
        reopened = self._differ(kept)
        self.assertEqual(CompatCheck.reports[reopened.Name]["verdict"], "differ")

    def testNoCopyFlagsTheDocumentAndASaveClearsIt(self):
        """When neither copy can be made, the document is flagged NoLegacyCopy with the reason; a
        script's save saves (the GUI asks first) and clears the flag."""
        # Arrange
        path = self._saved()
        with open(self._legacyFolder(path), "w") as fh:
            fh.write("in the way\n")
        userLegacy = os.path.join(App.getUserAppDataDir(), "CompatCheck", "legacy")
        os.makedirs(userLegacy, exist_ok=True)
        blocker = os.path.join(userLegacy, CompatCheck.fileKey(path)["sha256"][:12])
        self.assertFalse(os.path.exists(blocker))
        with open(blocker, "w") as fh:
            fh.write("in the way\n")
        self.addCleanup(os.remove, blocker)

        # Act
        doc = self._differ(path)

        # Assert
        self.assertIsNone(CompatCheck.reports[doc.Name]["copy"])
        self.assertIn("no copy of the file as it was could be made", App.getCompatFlag(doc, "NoLegacyCopy"))
        doc.save()
        self.assertEqual(App.getCompatFlag(doc, "NoLegacyCopy"), "")

    def testLegacyCopyIsNotSavedOverByAnotherDocument(self):
        """Another open document's Save As onto the legacy copy's file is refused (review r1 p1),
        and a Revert of the legacy copy keeps it a legacy copy (p2)."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        copy = CompatCheck.reports[doc.Name]["copy"]
        App.closeDocument(doc.Name)
        legacy, _ = self._open(copy)
        with open(copy, "rb") as fh:
            original = fh.read()
        other = App.newDocument("CompatCheckOther")
        other.addObject("Part::Box", "Box")

        # Act
        with self.assertRaises(Exception) as refused:
            other.saveAs(copy)
        legacy.restore()  # Std_Revert

        # Assert
        self.assertIn("open legacy copy", str(refused.exception))
        with open(copy, "rb") as fh:
            self.assertEqual(fh.read(), original)
        self.assertIn("legacy copy", App.getCompatFlag(legacy, "LegacyCopy"))
        with self.assertRaises(Exception):
            legacy.save()

    def testLegacyCopyIsNotOverwrittenBySaveCopy(self):
        """Another document's Save a Copy onto the legacy copy's file is refused too (review r2
        Q1)."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        copy = CompatCheck.reports[doc.Name]["copy"]
        App.closeDocument(doc.Name)
        self._open(copy)
        with open(copy, "rb") as fh:
            original = fh.read()
        other = App.newDocument("CompatCheckOther")
        other.addObject("Part::Box", "Box")

        # Act
        with self.assertRaises(Exception) as refused:
            other.saveCopy(copy)

        # Assert
        self.assertIn("open legacy copy", str(refused.exception))
        with open(copy, "rb") as fh:
            self.assertEqual(fh.read(), original)

    def testStaleAsSavedFlagDoesNotBlockTheFile(self):
        """A document reopened as saved and then saved elsewhere no longer holds the user's file:
        the file opened again saves normally (review r2 Q2)."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        shown = CompatCheck.reopenAsSaved(doc.Name)
        shown.saveAs(os.path.join(self.dir, "CompatCheckB.FCStd"))
        CompatCheck.beforeRecompute = None
        again, _ = self._open(path)

        # Act
        again.getObject("Box").Length = 11
        again.recompute()
        again.save()

        # Assert
        self.assertEqual(App.getCompatFlag(again, "LegacyCopy"), "")

    def testReloadOfAnotherVersionDropsTheFlags(self):
        """A restore that reads another version under the same path (Reload, Take Theirs) drops
        the shown-as-saved flag; a Revert of the unchanged file keeps NoLegacyCopy (review r2
        Q3, Q4)."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        shown = CompatCheck.reopenAsSaved(doc.Name)
        self.assertTrue(App.getCompatFlag(shown, "LegacyCopy"))
        writer = App.newDocument("CompatCheckWriter")
        writer.addObject("Part::Box", "Box")
        version = os.path.join(self.dir, "version.FCStd")
        writer.saveCopy(version)
        shutil.copyfile(version, path)  # another version under the same path (the sync)

        # Act
        shown.restore()

        # Assert
        self.assertEqual(App.getCompatFlag(shown, "LegacyCopy"), "")

    def testReloadOfALegacyFolderFileKeepsTheFlag(self):
        """A file in a legacy folder stays a legacy copy whatever version is there (review r3
        R3-1): after a restore that reads its file touched, or replaced by another old-release
        version, a save in place is still refused, and a Save As elsewhere carries the release of
        the version read."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        copy = CompatCheck.reports[doc.Name]["copy"]
        App.closeDocument(doc.Name)
        legacy, _ = self._open(copy)
        stat = os.stat(copy)
        os.utime(copy, (stat.st_atime, stat.st_mtime + 10))  # a sync touching it

        # Act
        legacy.restore()

        # Assert
        self.assertIn("legacy copy", App.getCompatFlag(legacy, "LegacyCopy"))
        with self.assertRaises(Exception):
            legacy.save()
        other = self._saved("CompatCheckOther", release=App.getForkRelease() - 2)
        shutil.copyfile(other, copy)  # another old-release version arrives
        legacy.restore()
        self.assertIn("legacy copy", App.getCompatFlag(legacy, "LegacyCopy"))
        with self.assertRaises(Exception):
            legacy.save()
        elsewhere = os.path.join(self.dir, "elsewhere")
        os.makedirs(elsewhere)
        kept = os.path.join(elsewhere, "Kept.FCStd")
        legacy.saveAs(kept)
        self.assertEqual(_savedRelease(kept), App.getForkRelease() - 2)

    def testNewerMergeAfterSaveAsKeepsLegacyRelease(self):
        """A legacy copy saved elsewhere keeps the old release at its next save even after objects
        of a newer build's file are merged in (review r4 R4-1): only a file read sets it."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        copy = CompatCheck.reports[doc.Name]["copy"]
        App.closeDocument(doc.Name)
        legacy, _ = self._open(copy)
        elsewhere = os.path.join(self.dir, "elsewhere")
        os.makedirs(elsewhere)
        kept = os.path.join(elsewhere, "Kept.FCStd")
        legacy.saveAs(kept)
        newer = self._saved("CompatCheckNewer", release=App.getForkRelease() + 1)

        # Act
        legacy.mergeProject(newer)
        legacy.save()

        # Assert
        self.assertEqual(_savedRelease(kept), App.getForkRelease() - 1)

    def testRevertKeepsNoLegacyCopy(self):
        """With no copy of the file as it was, a Revert of the unchanged file keeps the flag, so
        the GUI still asks before a save in place (review r2 Q4)."""
        # Arrange
        path = self._saved()
        with open(self._legacyFolder(path), "w") as fh:
            fh.write("in the way\n")
        userLegacy = os.path.join(App.getUserAppDataDir(), "CompatCheck", "legacy")
        os.makedirs(userLegacy, exist_ok=True)
        blocker = os.path.join(userLegacy, CompatCheck.fileKey(path)["sha256"][:12])
        with open(blocker, "w") as fh:
            fh.write("in the way\n")
        self.addCleanup(os.remove, blocker)
        doc = self._differ(path)
        self.assertTrue(App.getCompatFlag(doc, "NoLegacyCopy"))

        # Act
        doc.restore()

        # Assert
        self.assertTrue(App.getCompatFlag(doc, "NoLegacyCopy"))

    def testReopenAsSavedKeepsLinksToIt(self):
        """A document of this release linking to the model: after the model is reopened as saved,
        the link finds the reopened model's box (App relinks by path)."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        user = App.newDocument("CompatCheckUser")
        user.saveAs(os.path.join(self.dir, "CompatCheckUser.FCStd"))  # a link needs its file
        link = user.addObject("App::Link", "Link")
        link.LinkedObject = doc.getObject("Box")
        user.recompute()
        user.save()

        # Act
        reopened = CompatCheck.reopenAsSaved(doc.Name)

        # Assert
        target = link.LinkedObject
        self.assertIsNotNone(target)
        self.assertIs(target.Document, reopened)
        self.assertEqual(target.Name, "Box")

    def testWarnedBeforeCopiesAgainWhenTheCopyIsGone(self):
        """A file warned about before whose legacy copy was deleted: the next open copies the
        file, still as it was, again; no NoLegacyCopy flag."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        copy = CompatCheck.reports[doc.Name]["copy"]
        App.closeDocument(doc.Name)
        shutil.rmtree(os.path.dirname(copy))

        # Act
        CompatCheck.beforeRecompute = lambda d: setattr(d.getObject("Tool"), "Height", 1.5)
        again, log = self._open(path)

        # Assert
        report = CompatCheck.reports[again.Name]
        self.assertEqual(report["verdict"], "differ, warned before")
        self.assertTrue(report["copy"] and os.path.isfile(report["copy"]), log)
        with open(report["copy"], "rb") as fh, open(path, "rb") as orig:
            self.assertEqual(fh.read(), orig.read())
        self.assertEqual(App.getCompatFlag(again, "NoLegacyCopy"), "")

    def testWarnedBeforeKeepsTheNamesUntilASave(self):
        """Opened, closed without saving, opened again: the one line names what computes
        differently, and the record in the document is there again, so that an edit and a save keep
        it. It was only written at the first open (ops#1550)."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        first = self._upgradeRecord(doc)
        named = [doc.getObject(n).Label for n in CompatCheck.reports[doc.Name]["objects"]]
        App.closeDocument(doc.Name)

        # Act
        again, log = self._open(path)
        report = dict(CompatCheck.reports[again.Name])
        again.getObject("Box").Length = 12
        again.recompute()
        again.save()
        App.closeDocument(again.Name)
        saved, _log = self._open(path)

        # Assert
        self.assertTrue(named)
        self.assertEqual(report["verdict"], "differ, warned before")
        self.assertEqual(len(report["lines"]), 1, log)
        for label in named:
            self.assertIn(label, report["lines"][0])
        self.assertEqual(len(first), 1)
        self.assertEqual(self._upgradeRecord(saved), first)

    def testReopenAsSaved(self):
        """Reopen as saved closes the document and opens its file again without the check: the
        stand-in change isn't made, the saved shapes are shown, the document is flagged
        LegacyCopy and refuses a save in place; the next plain open checks again."""
        # Arrange
        path = self._saved()
        doc = self._differ(path)
        name = doc.Name
        calls = []
        CompatCheck.beforeRecompute = lambda d: calls.append(d.Name)

        # Act
        reopened = CompatCheck.reopenAsSaved(name)

        # Assert
        self.assertEqual(calls, [], "not checked")
        self.assertEqual(CompatCheck.reports[reopened.Name]["verdict"], "legacy")
        self.assertTrue(CompatCheck.reports[reopened.Name]["asSaved"])
        self.assertIn("reopened without the check", App.getCompatFlag(reopened, "LegacyCopy"))
        self.assertAlmostEqual(reopened.getObject("Tool").Height, 2.0, places=9)
        with self.assertRaises(Exception):
            reopened.save()
        App.closeDocument(reopened.Name)
        CompatCheck.beforeRecompute = None
        again, log = self._open(path)
        self.assertNotEqual(CompatCheck.reports[again.Name]["verdict"], "legacy")

    def _rolledBack(self):
        """A Body with a box 10 x 6 x 4 and a cylinder r 1 h 2 cut at (5, 3, 2), saved with its
        Tip on the box, an older release. Returns the path."""
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        doc = App.newDocument("CompatCheckRolledBack")
        body = doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        hole = body.newObject("PartDesign::SubtractiveCylinder", "Hole")
        hole.Radius, hole.Height = 1, 2
        hole.Placement.Base = App.Vector(5, 3, 2)
        doc.recompute()
        self.assertAlmostEqual(body.Shape.Volume, 240 - 2 * math.pi, places=6)
        body.Tip = box
        doc.recompute()
        self.assertFalse([o.Name for o in doc.Objects if "Touched" in o.State])
        path = os.path.join(self.dir, "CompatCheckRolledBack.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)
        return path

    def testRolledBackBodyIsNotSame(self):
        """Features after a Body's roll-back bar aren't recomputed at the open, so their saved
        results can't be compared: they are listed as not compared and the file isn't cached
        "same", whatever a later release would compute for them (review pr323e-r1 R1-1), but
        "same in part", with them (ops#1449). The stand-in change widens the cut to r 1.5."""
        # Arrange
        path = self._rolledBack()
        CompatCheck.beforeRecompute = lambda d: setattr(d.getObject("Hole"), "Radius", 1.5)

        # Act
        doc, log = self._open(path)

        # Assert
        report = CompatCheck.reports[doc.Name]
        self.assertIn("Hole", report.get("notCompared", {}))
        self.assertIn("objects not compared", log)
        entry = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
        self.assertIsNotNone(entry)
        self.assertEqual(entry["verdict"], CompatCheck.SAME_IN_PART, "not cached same")
        self.assertIn("Hole", entry["partial"])
        self.assertNotIn("Box", entry["partial"])
        self.assertIn("Touched", doc.getObject("Hole").State, "the stand-in edit is kept")

    def testRolledBackBodyIsCheckedOnce(self):
        """A rolled-back Body's file is checked at its first open only: the bar holds the same
        features at the next open, so there is nothing to compare and no recompute (ops#1449).
        The held features are not left touched by the check, as a plain open leaves them."""
        # Arrange
        path = self._rolledBack()
        calls = []
        CompatCheck.beforeRecompute = lambda d: calls.append(d.Name)

        # Act
        doc, log = self._open(path)
        held = {o.Name for o in doc.Objects if "Touched" in o.State}
        App.closeDocument(doc.Name)
        again, log2 = self._open(path)

        # Assert
        self.assertRegex(log, r"Checked 'CompatCheckRolledBack' .*: same")
        self.assertEqual(held, set(), "nothing left touched")
        self.assertEqual(len(calls), 1, "checked at the first open only")
        self.assertNotIn("Checked", log2)
        self.assertFalse([o.Name for o in again.Objects if "Touched" in o.State])

    def testFrozenInARolledBackBodyLeavesNothingTouched(self):
        """A frozen feature keeps its saved result, so what a roll-back bar holds after it isn't
        stale: the check leaves neither touched, as a plain open does (ops#1528)."""
        for name in ("Box", "Hole"):  # what the held feature reads; the held feature itself
            with self.subTest(frozen=name):
                # Arrange
                path = self._rolledBack()
                self._freeze(path, name)

                # Act
                doc, log = self._open(path)

                # Assert
                self.assertRegex(log, r"Checked 'CompatCheckRolledBack' .*: same")
                self.assertEqual(
                    CompatCheck.reports[doc.Name]["notCompared"].get(name), CompatCheck.FROZEN
                )
                self.assertEqual([o.Name for o in doc.Objects if "Touched" in o.State], [])
                App.closeDocument(doc.Name)

    def testHeldAfterSavedTouchedInputStaysTouched(self):
        """A feature after the roll-back bar whose input was saved touched (an edit saved before
        its recompute): the check's recompute runs the input, so the held feature's saved result
        is stale and must stay touched; rolling the bar forward then gives the edited solid
        (review prucf-r1 R1-2). The model: a Body with a box 20 x 20 x 10, a blind hole r 2 from
        the bottom at (10, 10), h 5 then 8 saved unrecomputed, and a lug box 5 x 5 x 5 at
        (20, 0, 0) after the bar. Expected: 4000 - 32 pi + 125."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        doc = App.newDocument("CompatCheckHeldStale")
        body = doc.addObject("PartDesign::Body", "Body")
        base = body.newObject("PartDesign::AdditiveBox", "Base")
        base.Length, base.Width, base.Height = 20, 20, 10
        hole = body.newObject("PartDesign::SubtractiveCylinder", "Hole")
        hole.Radius, hole.Height = 2, 5
        hole.Placement.Base = App.Vector(10, 10, 0)
        lug = body.newObject("PartDesign::AdditiveBox", "Lug")
        lug.Length, lug.Width, lug.Height = 5, 5, 5
        lug.Placement.Base = App.Vector(20, 0, 0)
        doc.recompute()
        body.Tip = hole
        doc.recompute()
        hole.Height = 8  # saved without a recompute
        path = os.path.join(self.dir, "CompatCheckHeldStale.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)

        # Act
        doc, log = self._open(path)
        body = doc.getObject("Body")
        lugTouched = "Touched" in doc.getObject("Lug").State
        body.Tip = doc.getObject("Lug")
        doc.recompute()

        # Assert
        self.assertRegex(log, r"Checked 'CompatCheckHeldStale' .*: same")
        self.assertTrue(lugTouched, "the held lug stays touched: what it reads was recomputed")
        self.assertAlmostEqual(body.Shape.Volume, 4000 - 32 * math.pi + 125, places=6)

    def testWarnedBeforeDependantIsNotCachedSame(self):
        """A file cached "differ" shows its saved results at later opens (ops#1449). Another file
        that depends on it is not compared against those results: its binder is not compared
        and it is not cached "same" (review prucf-r1 R1-1). Once the first file is saved with
        this build's results, the dependant's next open finds the binder different. The model:
        a box 10 x 6 x 4 less a cylinder r 1 h 2 at (5, 3, 2), and a file with a SubShapeBinder
        of the cut; the stand-in change moves the cylinder to z 1, h 3 (the cut loses pi)."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")

        def model(name, z, height):
            d = App.newDocument(name)
            box = d.addObject("Part::Box", "Box")
            box.Length, box.Width, box.Height = 10, 6, 4
            tool = d.addObject("Part::Cylinder", "Tool")
            tool.Radius, tool.Height = 1, height
            tool.Placement.Base = App.Vector(5, 3, z)
            cut = d.addObject("Part::Cut", "Cut")
            cut.Base, cut.Tool = box, tool
            d.recompute()
            return d

        a = model("CompatCheckSource", 2, 2)
        pathA = os.path.join(self.dir, "CompatCheckSource.FCStd")
        a.saveAs(pathA)
        b = App.newDocument("CompatCheckDependant")
        pathB = os.path.join(self.dir, "CompatCheckDependant.FCStd")
        b.saveAs(pathB)
        binder = b.addObject("PartDesign::SubShapeBinder", "Binder")
        binder.Support = [(a.getObject("Cut"), ("",))]
        b.addObject("Part::Box", "Own")
        b.recompute()
        b.save()
        App.closeDocument(b.Name)
        App.closeDocument(a.Name)
        _setRelease(pathA, App.getForkRelease() - 1)
        _setRelease(pathB, App.getForkRelease() - 1)

        def moveTool(d):
            if d.Name.startswith("CompatCheckSource"):
                d.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
                d.getObject("Tool").Height = 3

        def closeAll():
            for name in list(App.listDocuments()):
                if name.startswith("CompatCheck"):
                    App.closeDocument(name)

        # Act
        CompatCheck.beforeRecompute = moveTool
        first, _log = self._open(pathA)
        firstVerdict = CompatCheck.reports[first.Name]["verdict"]
        closeAll()
        source, _log2 = self._open(pathA)
        sourceVerdict = CompatCheck.reports[source.Name]["verdict"]
        stat = os.stat(pathA)
        os.utime(pathA, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))  # a sync client
        dependant = App.openDocument(pathB)
        dependantReport = dict(CompatCheck.reports[dependant.Name])
        entry = CompatCheck._cacheEntry(CompatCheck.fileKey(pathB))
        closeAll()
        CompatCheck.beforeRecompute = None
        saved = model("CompatCheckSource", 1, 3)  # the source as this build saves it
        saved.saveAs(pathA)
        closeAll()
        App.openDocument(pathA)
        CompatCheck.reports.clear()
        third = App.openDocument(pathB)
        thirdReport = CompatCheck.reports.get(third.Name, {})

        # Assert
        self.assertEqual(firstVerdict, "differ")
        self.assertEqual(sourceVerdict, "differ, warned before")
        self.assertEqual(dependantReport["verdict"], "same")
        self.assertIn("Binder", dependantReport.get("notCompared", {}))
        self.assertNotIn("Own", dependantReport.get("notCompared", {}))
        self.assertEqual(entry["verdict"], CompatCheck.SAME_IN_PART, "not cached same")
        self.assertEqual(entry["partial"], ["Binder"])
        self.assertEqual(thirdReport.get("verdict"), "differ")
        self.assertIn("Binder", thirdReport.get("objects", {}))

    def testWarnedBeforeSavedInPlaceStaysExcluded(self):
        """A file warned before is shown as saved and left touched, so a save in place keeps its
        objects touched: the dependant's binder is not compared against the old results, at
        that open or at an open of both later, and the dependant is never cached "same"; a
        recompute of the source and a save give the binder's difference (review prucf-r1
        R2-1). The model is testWarnedBeforeDependantIsNotCachedSame's."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        a = App.newDocument("CompatCheckSource")
        box = a.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        tool = a.addObject("Part::Cylinder", "Tool")
        tool.Radius, tool.Height = 1, 2
        tool.Placement.Base = App.Vector(5, 3, 2)
        cut = a.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = box, tool
        a.recompute()
        pathA = os.path.join(self.dir, "CompatCheckSource.FCStd")
        a.saveAs(pathA)
        b = App.newDocument("CompatCheckDependant")
        pathB = os.path.join(self.dir, "CompatCheckDependant.FCStd")
        b.saveAs(pathB)
        binder = b.addObject("PartDesign::SubShapeBinder", "Binder")
        binder.Support = [(cut, ("",))]
        b.recompute()
        b.save()
        App.closeDocument(b.Name)
        App.closeDocument(a.Name)
        _setRelease(pathA, App.getForkRelease() - 1)
        _setRelease(pathB, App.getForkRelease() - 1)

        def moveTool(d):
            if d.Name.startswith("CompatCheckSource"):
                d.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
                d.getObject("Tool").Height = 3

        def closeAll():
            for name in list(App.listDocuments()):
                if name.startswith("CompatCheck"):
                    App.closeDocument(name)

        # Act
        CompatCheck.beforeRecompute = moveTool
        first, _log = self._open(pathA)
        closeAll()
        source, _log2 = self._open(pathA)
        source.save()  # in place, as shown
        dependant = App.openDocument(pathB)
        second = dict(CompatCheck.reports[dependant.Name])
        closeAll()
        CompatCheck.reports.clear()
        sourceAgain = App.openDocument(pathA)
        touched = sorted(o.Name for o in sourceAgain.Objects if "Touched" in o.State)
        dependant = App.openDocument(pathB)
        third = dict(CompatCheck.reports.get(dependant.Name, {}))
        entry = CompatCheck._cacheEntry(CompatCheck.fileKey(pathB))
        moveTool(sourceAgain)  # the stand-in for what this build computes, then the recompute
        sourceAgain.recompute()
        newCut = sourceAgain.getObject("Cut").Shape.Volume
        sourceAgain.save()
        closeAll()
        CompatCheck.reports.clear()
        App.openDocument(pathA)
        dependant = App.openDocument(pathB)
        fourth = dict(CompatCheck.reports.get(dependant.Name, {}))

        # Assert
        self.assertEqual(touched, ["Box", "Cut", "Tool"], "saved touched")
        self.assertEqual(second.get("verdict"), "same")
        self.assertIn("Binder", second.get("notCompared", {}))
        # The binder left out again: nothing to compare, the file not recomputed ("same in part")
        self.assertEqual(third.get("verdict"), "not checked")
        self.assertEqual(entry["verdict"], CompatCheck.SAME_IN_PART, "never cached same")
        self.assertAlmostEqual(newCut, 240 - 3 * math.pi, places=6)
        self.assertEqual(fourth.get("verdict"), "differ")
        self.assertIn("Binder", fourth.get("objects", {}))

    def testMissingLinkTargetIsComparedWhenBack(self):
        """A link whose target file is missing is not compared, for a reason that comes from
        another file: the file is "same in part" with it. The next open, the target still
        missing, checks nothing and recomputes nothing; the open after it, the target back,
        checks only the link, and the file is then cached "same" (ops#1449). The model: a file
        holding a box 10 x 6 x 4, and a file with an App::Link to it beside a box of its own."""
        # Arrange
        target = App.newDocument("CompatCheckTarget")
        tbox = target.addObject("Part::Box", "Box")
        tbox.Length, tbox.Width, tbox.Height = 10, 6, 4
        target.recompute()
        targetPath = os.path.join(self.dir, "CompatCheckTarget.FCStd")
        target.saveAs(targetPath)
        doc = App.newDocument("CompatCheckLinker")
        doc.addObject("Part::Box", "Own")
        path = os.path.join(self.dir, "CompatCheckLinker.FCStd")
        doc.saveAs(path)
        link = doc.addObject("App::Link", "Link")
        link.LinkedObject = tbox
        doc.recompute()
        doc.save()
        App.closeDocument(doc.Name)
        App.closeDocument(target.Name)
        _setRelease(path, App.getForkRelease() - 1)
        away = targetPath + ".away"
        os.replace(targetPath, away)
        calls = []
        CompatCheck.beforeRecompute = lambda d: calls.append(d.Name)

        def closeAll():
            for name in list(App.listDocuments()):
                if name.startswith("CompatCheck"):
                    App.closeDocument(name)

        # Act
        first, _log = self._open(path)
        firstReport = dict(CompatCheck.reports[first.Name])
        entry = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
        closeAll()
        _second, log2 = self._open(path)
        closeAll()
        os.replace(away, targetPath)
        third, log3 = self._open(path)

        # Assert
        self.assertIn("Link", firstReport.get("notCompared", {}))
        self.assertEqual(entry["verdict"], CompatCheck.SAME_IN_PART)
        self.assertIn("Link", entry["partial"])
        self.assertNotIn("Own", entry["partial"])
        self.assertNotIn("Checked", log2)
        self.assertEqual(calls, ["CompatCheckLinker", "CompatCheckLinker"], "not at the second open")
        self.assertRegex(log3, r"Checked 'CompatCheckLinker' .*: same")
        self.assertEqual(CompatCheck.reports[third.Name].get("notCompared", {}), {})
        self.assertEqual(
            CompatCheck._cacheEntry(CompatCheck.fileKey(path))["verdict"], "same", "cached same now"
        )

    def testFailingFeatureIsDiffer(self):
        """A feature that fails at the recompute stays touched; it ran, so it is compared: valid
        -> invalid is a difference, and the copy is kept (review pr323e-r2 R2-1). The model's
        fillet radius set to 5, more than the box's 4 mm height allows."""
        # Arrange
        path = self._saved()
        CompatCheck.beforeRecompute = lambda doc: setattr(
            doc.getObject("Fillet"), "Edges", [(e, 5.0, 5.0) for e, _, _ in doc.getObject("Fillet").Edges]
        )

        # Act
        doc, log = self._open(path)

        # Assert
        self.assertIn("Invalid", doc.getObject("Fillet").State)
        self.assertIn("computes differently", log)
        self.assertIn("valid -> invalid", log)
        self.assertNotIn("Fillet", CompatCheck.reports[doc.Name].get("notCompared", {}))
        self.assertTrue(os.path.isfile(os.path.join(self._legacyFolder(path), os.path.basename(path))))

    def testStoppedRecomputeIsNotChecked(self):
        """A recompute stopped at the open checks nothing: no difference, no copy, nothing cached,
        so the next open checks again (review pr323e-r3 R3-1). The model: a box 10 x 6 x 4, a
        Python copy of it whose recompute is stopped, and a mirror of the copy."""
        # Arrange
        doc = App.newDocument("CompatCheckStopped")
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        copy = doc.addObject("Part::FeaturePython", "Copy")
        AbortingCopy(copy)
        copy.Source = box
        mirror = doc.addObject("Part::Mirroring", "Mirror")
        mirror.Source = copy
        doc.recompute()
        self.assertAlmostEqual(mirror.Shape.Volume, 240, places=6)
        path = os.path.join(self.dir, "CompatCheckStopped.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)
        self.addCleanup(setattr, AbortingCopy, "stop", False)
        CompatCheck.beforeRecompute = lambda d: setattr(AbortingCopy, "stop", True)
        # A Python feature's abort reaches the recompute as an ordinary error with its message;
        # an Esc on the progress bar leaves "User abort" (Document::_recomputeFeature): the test
        # gives its message that meaning
        self.addCleanup(setattr, CompatCheck, "ABORT_STATUSES", CompatCheck.ABORT_STATUSES)
        CompatCheck.ABORT_STATUSES = CompatCheck.ABORT_STATUSES + ("stopped by the test",)
        # Nothing is solved or measured for a check that says nothing (ops#1556)
        worked = []
        for name in ("_solveAssemblies", "_measure"):
            self.addCleanup(setattr, CompatCheck, name, getattr(CompatCheck, name))

            def spy(*args, _name=name, _inner=getattr(CompatCheck, name)):
                worked.append(_name)
                return _inner(*args)

            setattr(CompatCheck, name, spy)

        # Act
        doc, log = self._open(path)

        # Assert
        self.assertEqual(worked, [])
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "not checked")
        self.assertIn("its recompute was stopped", log)
        self.assertNotIn("computes differently", log)
        self.assertFalse(os.path.exists(self._legacyFolder(path)))
        self.assertIsNone(CompatCheck._cacheEntry(CompatCheck.fileKey(path)))
        self.assertFalse(any(k.startswith("ForkCH.Upgrade.") for k in doc.Meta))
        self._assertSaveKeepsTheFile(doc, path)

    def _assertSaveKeepsTheFile(self, doc, path):
        """A save after a check that wasn't carried through (ops#1517) first keeps the file as it
        was, byte for byte; the next save keeps nothing more."""
        with open(path, "rb") as fh:
            before = fh.read()
        folder = self._legacyFolder(path)
        name = os.path.basename(path)
        for save in ("first", "second"):
            doc.save()
            self.assertEqual(_savedRelease(path), App.getForkRelease())
            self.assertTrue(os.path.isdir(folder), f"{save} save: no legacy copy")
            self.assertEqual(sorted(os.listdir(folder)), sorted([name, CompatCheck.LEGACY_RECORD]))
            with open(os.path.join(folder, name), "rb") as fh:
                self.assertEqual(fh.read(), before, f"{save} save")

    def testAFailedCheckKeepsTheFileAtAnyDocumentsSave(self):
        """The check fails before it compares anything (its record of the file raises): not checked.
        The document is closed unsaved, which copies nothing; another document's Save As onto the
        file then keeps it first (ops#1517)."""
        # Arrange
        path = self._saved()
        with open(path, "rb") as fh:
            before = fh.read()
        self.addCleanup(setattr, CompatCheck, "_recordHeld", CompatCheck._recordHeld)

        def fail(*args, **kwargs):
            raise RuntimeError("by the test")

        CompatCheck._recordHeld = fail

        # Act
        doc, _ = self._open(path)
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "not checked")
        App.closeDocument(doc.Name)
        self.assertFalse(os.path.exists(self._legacyFolder(path)))
        other = App.newDocument("CompatCheckOther")
        other.saveCopy(os.path.join(self.dir, "elsewhere.FCStd"))
        self.assertFalse(os.path.exists(self._legacyFolder(path)))
        other.saveAs(path)

        # Assert
        with open(os.path.join(self._legacyFolder(path), os.path.basename(path)), "rb") as fh:
            self.assertEqual(fh.read(), before)

    def _uncheckedPair(self):
        """The paths of two older files of one folder, opened by one call, whose checks failed"""
        paths = [self._saved("CompatCheckPairA"), self._saved("CompatCheckPairB")]
        self.addCleanup(setattr, CompatCheck, "_recordHeld", CompatCheck._recordHeld)
        CompatCheck._recordHeld = None  # not callable: the check fails
        return paths

    def testFilesCopiedTogetherAreCopiedOnce(self):
        """The copy of a file brings the open's other files of its folder: their own saves copy
        nothing more (ops#1517)"""
        # Arrange: one open of both, a link document would do the same
        paths = self._uncheckedPair()
        finish = CompatCheck.finish
        CompatCheck.finish = lambda *args: None  # the two opens count as one
        try:
            docs = [App.openDocument(path) for path in paths]
        finally:
            CompatCheck.finish = finish
        finish([], [])

        # Act
        for doc in docs:
            doc.save()

        # Assert
        names = sorted([os.path.basename(p) for p in paths] + [CompatCheck.LEGACY_RECORD])
        self.assertEqual(sorted(os.listdir(self._legacyFolder(paths[0]))), names)

    # -- shapes only divided into other faces, edges or vertices (ops#1530) ----------------------

    def _savedPlates(self, name="CompatCheckPlates", folder=None):
        """An older file of two HoledPlates, "PlateA" and "PlateB", and a box. Returns its path."""
        HoledPlate.how = {}
        doc = App.newDocument(name)
        for label in ("PlateA", "PlateB"):
            HoledPlate(doc.addObject("Part::FeaturePython", label))
        doc.addObject("Part::Box", "Box").Length = 7
        doc.recompute()
        path = os.path.join(folder or self.dir, name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)
        return path

    def _change(self, **how):
        """The stand-in change of the plates at every recompute until the test ends."""
        HoledPlate.how = how
        self.addCleanup(setattr, HoledPlate, "how", {})

    def _upgradeRecord(self, doc):
        return [v for k, v in doc.Meta.items() if k.startswith("ForkCH.Upgrade.")]

    def _cacheEntry(self, path):
        with open(self.cache, encoding="utf-8") as fh:
            return json.load(fh)["entries"].get(CompatCheck._canonical(path))

    def testSameBodiesTellsADivisionFromAChange(self):
        """Part.sameBodies on designed pairs. Each changed one keeps volume, area, centre and box."""
        # Arrange
        V = App.Vector

        def posts(cells):
            shape = Part.makeBox(20, 20, 2, V(-10, -10, 0))
            for x, y in cells:
                shape = shape.fuse(Part.makeBox(1, 1, 3, V(2 * x - 0.5, 2 * y - 0.5, 2)))
            return shape.removeSplitter()

        def cavities(places):
            shape = Part.makeBox(20, 20, 20, V(-10, -10, -10))
            for x, y in places:
                shape = shape.cut(Part.makeBox(1, 1, 1, V(x - 0.5, y - 0.5, -0.5)))
            return shape

        def slot(sign, waves):
            """A plate with a slot whose two walls wave alike."""

            def wall(y):
                points = []
                for i in range(20 * waves + 1):
                    x = i / (20 * waves)
                    wave = math.cos(2 * math.pi * waves * x) - math.cos(4 * math.pi * waves * x)
                    points.append(V(10 * x - 5, y + sign * 0.3 * wave, 0))
                curve = Part.BSplineCurve()
                curve.interpolate(points)
                return curve.toShape()

            ends = [Part.makeLine(V(x, -1, 0), V(x, 1, 0)) for x in (5, -5)]
            wire = Part.Wire(Part.__sortEdges__([wall(-1), ends[0], wall(1), ends[1]]))
            box = Part.makeBox(20, 20, 3, V(-10, -10, 0))
            return box.cut(Part.Face(wire).extrude(V(0, 0, 3)))

        def sheet(points, y=None, turned=False):
            face = Part.makePlane(20, 20, V(-10, -10, 0))
            for px, py in points:
                hole = Part.Face(Part.Wire([Part.makeCircle(0.4, V(px, py, 0))]))
                face = face.cut(hole)
            if y is not None:
                half = Part.makePlane(20, 10 - y, V(-10, y, 0))
                face = face.common(half).fuse(face.cut(half))
            faces = [f.reversed() if turned else f for f in face.Faces]
            return Part.Compound(faces)

        def ledge(width, seam=0.0, turned=False, halves=1):
            """A flat ring sheet, 10 in radius and `width` wide."""
            faces = []
            for i in range(halves):
                at, span = seam + 360 / halves * i, 360 / halves
                rims = [Part.makeCircle(r, V(), V(0, 0, 1), at, at + span) for r in (10, 10 - width)]
                if halves == 1:
                    face = Part.Face([Part.Wire([rim]) for rim in rims])
                    face.validate()
                else:
                    ends = [
                        Part.makeLine(rims[0].valueAt(p), rims[1].valueAt(q))
                        for p, q in zip(rims[0].ParameterRange, rims[1].ParameterRange)
                    ]
                    face = Part.Face(Part.Wire([rims[0], ends[1], rims[1], ends[0]]))
                up = face.normalAt(*face.Surface.parameter(rims[0].valueAt(rims[0].FirstParameter))).z > 0
                faces.append(face if up else face.reversed())
            shape = faces[0].fuse(faces[1:]) if halves > 1 else faces[0]
            return Part.Compound([f.reversed() if turned else f for f in shape.Faces])

        def bumps(high, low):
            """One free-form face with a bump up and a bump down."""
            poles = [[V(x, y, 0) for y in range(9)] for x in range(9)]
            for (x, y), z in ((high, 1), (low, -1)):
                poles[x][y].z = z
            surface = Part.BSplineSurface()
            surface.buildFromPolesMultsKnots(
                poles, [4, 1, 1, 1, 1, 1, 4], [4, 1, 1, 1, 1, 1, 4], range(7), range(7), False, False, 3, 3
            )
            return surface.toShape()

        near45 = [(1, 2), (2, 1)]
        ringA = [(a * x, b * y) for x, y in near45 for a in (1, -1) for b in (1, -1)]
        ringB = [(a * x, b * x) for x in (1, 2) for a in (1, -1) for b in (1, -1)]
        four, turned = _plate(_ring(4, 6, 0)), _plate(_ring(4, 6, 45))
        two, across = _plate([(6, 0), (-6, 0)]), _plate([(0, 6), (0, -6)])
        skew, mirrored = _plate([(6, 3), (-6, -3)]), _plate([(-6, 3), (6, -3)])
        further = _plate([(6.0001, 0), (-6.0001, 0)])
        cylinder = Part.makeCylinder(5, 10)
        seam = cylinder.copy()
        seam.rotate(V(), V(0, 0, 1), 37)
        ball = Part.makeSphere(5)
        arc = [Part.makeCircle(5, V(), V(0, 0, 1), a, a + 120) for a in (0, 120, 240)]
        box = Part.makeBox(20, 20, 4, V(-10, -10, 0))
        lineX, lineY = Part.makeLine(V(-5, 0, 2), V(5, 0, 2)), Part.makeLine(V(0, -5, 2), V(0, 5, 2))
        dots = [Part.Vertex(x, y, 0) for x, y in ((1, 1), (-1, -1), (1, -1), (-1, 1))]
        moved = [Part.Vertex(x, y, 0) for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1), (0, 0))]
        profile = [Part.Wire([Part.makeCircle(5)]), Part.Wire([Part.Ellipse(V(0, 0, 10), 8, 3).toShape()])]
        loft = Part.makeLoft(profile, True)
        big = Part.makeBox(200, 200, 5, V(-100, -100, -20))
        ring = Part.makeTorus(10, 2)
        circle = Part.Wire([Part.Circle(V(10, 0, 0), V(0, 1, 0), 2).toShape()])
        revolved = Part.Face(circle).revolve(V(), V(0, 0, 1), 360)
        cases = [
            ("a plate divided", four, _divided(four), True),
            ("four holes turned 45", four, turned, False),
            ("the same, divided", four, _divided(turned), False),
            ("two holes turned 90", two, across, False),
            ("the same, divided", two, _divided(across), False),
            ("skew holes mirrored", skew, mirrored, False),
            ("holes 0.0001 further out, divided", two, _divided(further), False),
            ("eight posts, each wall's plane keeps area and centre", posts(ringA), posts(ringB), False),
            ("eight posts divided", posts(ringA), _divided(posts(ringA)), True),
            ("two cavities turned", cavities([(4, 0), (-4, 0)]), cavities([(0, 4), (0, -4)]), False),
            ("a cylinder's seam elsewhere", cylinder, seam, True),
            ("a cylinder divided", cylinder, _divided(cylinder), True),
            ("a sphere divided off its poles", ball, _divided(ball, 1.3), True),
            ("a revolved face against a torus", ring, revolved, True),
            ("waving walls divided", slot(1, 5), _divided(slot(1, 5), 0.0), True),
            ("waving walls turned over", slot(1, 5), slot(-1, 5), False),
            ("the same, divided", slot(1, 5), _divided(slot(-1, 5)), False),
            ("fifty waves turned over", slot(1, 50), slot(-1, 50), False),
            ("bumps in one face swapped", bumps((2, 4), (6, 4)), bumps((6, 4), (2, 4)), False),
            ("a loft on a large plate, divided", Part.Compound([big, loft]),
             Part.Compound([big, _divided(loft, 0.7)]), True),
            ("a circle in three pieces", Part.Wire([Part.makeCircle(5)]), Part.Wire(arc), True),
            ("a wire beside a solid turned", Part.Compound([box, lineX]),
             Part.Compound([_divided(box), lineY]), False),
            ("a solid divided beside a wire", Part.Compound([box, lineX]),
             Part.Compound([_divided(box), lineX]), True),
            ("loose points moved", Part.Compound(dots), Part.Compound(moved), False),
            ("a sheet divided", sheet([(7, 6), (-7, -6)]), sheet([(7, 6), (-7, -6)], 1.0), True),
            ("a sheet's holes mirrored, divided", sheet([(7, 6), (-7, -6)]),
             sheet([(-7, 6), (7, -6)], 1.0), False),
            ("a sheet turned over, divided", sheet([(7, 6), (-7, -6)]),
             sheet([(7, 6), (-7, -6)], 1.0, turned=True), False),
        ] + [
            # narrower than the grid of points and than the first mesh
            (f"a ledge {width} wide, {name}", ledge(width), ledge(width, **how), expected)
            for width in (1, 0.1, 0.01)
            for name, how, expected in (
                ("divided", {"halves": 2}, True),
                ("its seam elsewhere", {"seam": 35}, True),
                ("turned over", {"turned": True}, False),
                ("turned over, divided", {"halves": 2, "turned": True}, False),
            )
        ] + [
            ("faces on one side only", four, Part.Wire(arc), False),
            ("no shape on one side", four, Part.Shape(), False),
            ("no shape against an empty compound", Part.Shape(), Part.Compound([]), True),
        ]

        # Act
        forth = Part.sameBodies([(a, b) for _n, a, b, _e in cases], 60.0)
        back = Part.sameBodies([(b, a) for _n, a, b, _e in cases], 60.0)

        # Assert
        for (name, _a, _b, expected), one, other in zip(cases, forth, back):
            with self.subTest(name):
                self.assertIs(one[0], expected, one)
                self.assertIs(other[0], expected, other)
        self.assertEqual(
            [r[0] for r in Part.sameBodies([(four, _divided(four))], 0.0)], [None], "no time: not known"
        )
        self.assertEqual(Part.sameBodies([], 1.0), [])
        with self.assertRaises(TypeError):
            Part.sameBodies([four], 1.0)

    def testOnlyDividedIsQuiet(self):
        """Every object that differs is only divided differently: "differ", quiet; nothing is copied
        at the open. The record is in the document, at the second open too, which the cache answers,
        and the first save there keeps the old file byte for byte."""
        # Arrange
        path = self._savedPlates()
        with open(path, "rb") as fh:
            original = fh.read()
        self._change(PlateA="divided", PlateB="divided")

        # Act
        doc, _ = self._open(path)
        report = CompatCheck.reports[doc.Name]
        faces = len(doc.getObject("PlateA").Shape.Faces)
        record = self._upgradeRecord(doc)
        entry = self._cacheEntry(path)
        App.closeDocument(doc.Name)
        copiedAtOpen = os.path.exists(self._legacyFolder(path))
        again, _ = self._open(path)
        second = CompatCheck.reports[again.Name]

        # Assert
        self.assertGreater(faces, 10, "this build's result is shown")
        self.assertEqual((report["verdict"], report["quiet"]), ("differ", True))
        self.assertEqual((report["objects"], report["folded"]), ({}, ["PlateA", "PlateB"]))
        self.assertEqual(len(record), 1)
        self.assertIn("only divided or stored differently", record[0])
        self.assertIn("PlateA", record[0])
        self.assertFalse(copiedAtOpen)
        self.assertEqual((entry["verdict"], entry["quiet"]), ("differ", True))
        self.assertNotIn("copy", entry)
        self.assertEqual((second["verdict"], second["quiet"]), ("differ, warned before", True))
        self.assertEqual(self._upgradeRecord(again), record)
        self.assertEqual([o.Name for o in again.Objects if "Touched" not in o.State], [])
        self.assertFalse(CompatCheck.notCarriedThrough(path))
        self.assertFalse(os.path.exists(self._legacyFolder(path)))
        self._assertSaveKeepsTheFile(again, path)
        with open(os.path.join(self._legacyFolder(path), os.path.basename(path)), "rb") as fh:
            self.assertEqual(fh.read(), original)

    def testTheFirstSaveOfAQuietFileKeepsIt(self):
        """The same at the first open; and a recovered document at the path keeps the file too,
        without a word that it was not checked."""
        for name in ("CompatCheckPlatesSaved", "CompatCheckPlatesCrashed"):
            with self.subTest(name):
                folder = os.path.join(self.dir, name)
                os.makedirs(folder)
                path = self._savedPlates(name, folder)
                self._change(PlateA="divided")
                doc, _ = self._open(path)
                if name.endswith("Crashed"):
                    App.closeDocument(doc.Name)
                    CompatCheck.noteRecovered(path)
                    self.assertFalse(CompatCheck.notCarriedThrough(path))
                    App.newDocument(name + "Recovered").saveAs(path)
                    self.assertTrue(os.path.isdir(self._legacyFolder(path)))
                else:
                    self._assertSaveKeepsTheFile(doc, path)

    def testARealChangeBesideADivisionIsListed(self):
        """Four holes turned with the faces divided differ in counts alone, like a plate that is only
        divided: the first is listed with how far it is off, the second folded away."""
        # Arrange
        path = self._savedPlates()
        self._change(PlateA="turned", PlateB="divided")

        # Act
        doc, log = self._open(path)
        report = CompatCheck.reports[doc.Name]
        entry = self._cacheEntry(path)

        # Assert
        self.assertFalse(report.get("quiet"))
        self.assertEqual(list(report["objects"]), ["PlateA"])
        self.assertRegex(report["objects"]["PlateA"], r"^shape changed, at least [\d.]+ mm off")
        self.assertEqual(report["folded"], ["PlateB"])
        self.assertIn("1 objects", report["headline"])
        self.assertIn("1 more are the same shape", log)
        self.assertTrue(os.path.isfile(report["copy"]))
        self.assertIn("PlateB", self._upgradeRecord(doc)[0], "the record names every object")
        self.assertEqual((entry["objects"], entry["folded"]), (["PlateA"], ["PlateB"]))
        self.assertNotIn("quiet", entry)

    def testAVolumeShiftOfADivisionIsFolded(self):
        """Dividing or joining edges moves the computed volume a little on the same body: such an
        object is folded away, though the shift is beyond the check's tolerance for a volume. The
        divided plate with holes 0.001 mm wider is a real change: listed with its volume. Holes of a
        radius of half the plate's thickness keep its area while they grow (ops#1575)."""
        # Arrange
        HoledPlate.hole = 2.0
        self.addCleanup(setattr, HoledPlate, "hole", 1.0)
        path = self._savedPlates()
        self._change(PlateA="wider", PlateB="shifted")

        # Act
        doc, _ = self._open(path)
        report = CompatCheck.reports[doc.Name]
        now = doc.getObject("PlateB").Shape.Volume
        saved = _plate(_ring(4, 6, 0), 2.0).Volume

        # Assert
        self.assertGreater(abs(now - saved) / saved, 1e-8, "beyond the tolerance")
        self.assertEqual(list(report["objects"]), ["PlateA"])
        self.assertRegex(report["objects"]["PlateA"], r"volume -[\d.e-]+ %")
        self.assertEqual(report["folded"], ["PlateB"])

    def testARealChangeUnderTheVolumeBoundIsListed(self):
        """A real change whose volume moves less than a surface within the tolerance could move it is
        told by the shapes: holes 0.00005 mm wider on a divided plate, and a hole in a large thin
        plate that keeps area, centre and box. Without time to compare them nothing is folded."""
        # Arrange
        doc = App.newDocument("CompatCheckUnderTheBound")
        name = doc.addObject("Part::Feature", "Plate").Name
        large = Part.makeBox(1000, 1000, 1, App.Vector(-500, -500, 0))
        bored = large.cut(Part.makeCylinder(1, 1)).Solids[0]
        cases = [
            ("wider holes", _plate(_ring(4, 6, 0), 2.0), _plate(_ring(4, 6, 0), 2.00005), False),
            ("a new hole in a large plate", large, bored, False),
            ("holes wider by less than the tolerance", _plate(_ring(4, 6, 0), 2.0),
             _plate(_ring(4, 6, 0), 2.000002), True),
        ]
        for what, before, after, expected in cases:
            after = _divided(after)
            records = [{"objects": {name: {"shape": CompatRecord.shapeEntry(s, False)}}} for s in (before, after)]
            with self.subTest(what):
                # Act
                found = CompatCheck.compareRecords(*records)
                folded, _known = CompatCheck._onlyDivided(doc, found, {name: before}, {name: after})
                hurried, _known = CompatCheck._onlyDivided(
                    doc, found, {name: before}, {name: after}, 0.0
                )

                # Assert
                left = CompatCheck._withoutVolumeShift(found[name], before)
                self.assertTrue(any(".shape.volume" in line for line in found[name]), found)
                self.assertTrue(all(".shape.counts[" in line for line in left), "under the bound")
                self.assertEqual(folded, {name} if expected else set())
                self.assertEqual(hurried, set(), "no time: listed")

    def testAMovedShapeWithEqualValuesIsReported(self):
        """Four holes turned by 45 degrees keep the counts, volume, area, centre and box: reported,
        with the old file kept, not called "same" (ops#1543). Holes 0.00002 mm further out, as a
        recompute alone moves real models, stay "same"."""
        for how, verdict in (("moved", "differ"), ("noise", "same")):
            with self.subTest(how):
                # Arrange
                folder = os.path.join(self.dir, how)
                os.makedirs(folder)
                path = self._savedPlates("CompatCheckPlates" + how, folder)
                self._change(PlateA=how)

                # Act
                doc, _ = self._open(path)
                report = CompatCheck.reports[doc.Name]

                # Assert
                self.assertEqual(report["verdict"], verdict)
                self.assertGreater(report["measured"], 0, "the shape did change")
                self.assertEqual(os.path.isdir(self._legacyFolder(path)), verdict == "differ")
                if verdict == "differ":
                    self.assertEqual(list(report["objects"]), ["PlateA"])
                    self.assertRegex(report["objects"]["PlateA"], r"^shape changed, at least 0\.\d+ mm")

    def testOutOfTimeIsListedAsNotExamined(self):
        """An object the time limit leaves unsettled is listed, never called changed."""
        path = self._savedPlates()
        self._change(PlateA="divided")
        with mock.patch.object(CompatCheck, "SAME_BODY_SECONDS", 0.0):
            doc, _ = self._open(path)
        self.assertEqual(
            CompatCheck.reports[doc.Name]["objects"],
            {"PlateA": "counts differ, not examined further"},
        )

    def testAMovedShapeOutOfTimeKeepsTheFile(self):
        """A changed shape whose values agree, which the time limit leaves unexamined: no window, but
        the save keeps the old file, at the next open too, and beside a plate only divided."""
        for name, how in (("Alone", {}), ("Beside", {"PlateB": "divided"})):
            with self.subTest(name):
                # Arrange
                folder = os.path.join(self.dir, name)
                os.makedirs(folder)
                path = self._savedPlates("CompatCheckPlates" + name, folder)
                self._change(PlateA="moved", **how)
                compare = Part.sameBodies

                def late(pairs, seconds, absolute, relative):
                    late = absolute > CompatRecord.CROSS_PLATFORM_TOLERANCE[1]
                    return compare(pairs, 0.0 if late else seconds, absolute, relative)

                # Act
                with mock.patch.object(Part, "sameBodies", late):
                    doc, _ = self._open(path)
                report = CompatCheck.reports[doc.Name]
                App.closeDocument(doc.Name)
                again, _ = self._open(path)

                # Assert
                self.assertFalse(report.get("objects"))
                self.assertIn("PlateA", report["notCompared"])
                self.assertFalse(self._cacheEntry(path).get("complete"))
                self.assertFalse(os.path.exists(self._legacyFolder(path)))
                self._assertSaveKeepsTheFile(again, path)

    def testACopyOfAnotherVersionIsNotNoted(self):
        """The copy made of the file's second version is not taken for a copy of the first, which the
        cache holds as quiet: put back, the first is kept at its save (ops#1530)."""
        # Arrange
        path = self._savedPlates()
        self._change(PlateA="divided")
        doc, _ = self._open(path)
        App.closeDocument(doc.Name)
        other = os.path.join(self.dir, "other.FCStd")
        with open(path, "rb") as fh, open(other, "wb") as out:
            out.write(fh.read())

        # Act, Assert
        CompatCheck._noteCopies({path: self.cache})
        self.assertNotIn("copy", self._cacheEntry(path))
        CompatCheck._noteCopies({path: other})
        self.assertEqual(self._cacheEntry(path)["copy"], other)

    def testWhatIsNeverFolded(self):
        """A sketch, a changed solid count, a moved reference, an unbounded face, and an object with
        any difference beside its counts are never "only divided"."""
        # Arrange
        doc = App.newDocument("CompatCheckNever")
        whole, divided = _plate(_ring(4, 6, 0)), _divided(_plate(_ring(4, 6, 0)))
        endless = Part.Plane().toShape()
        sketch = doc.addObject("Sketcher::SketchObject", "Sketch").Name
        solid = doc.addObject("Part::Feature", "Solid").Name
        faces = "{0}.shape.counts[1]: 10 -> 14"
        # the surface may move by 0.00001 mm, so the volume by that times the area; alone, without
        # a changed count, the smallest shift is listed too
        volume = "{0}.shape.volume: expected %r, got %r"
        most = 1e-5 * whole.Area
        others = (
            "{0}.shape.counts[0]: expected 1, got 2",
            "{0}.refs[0].key: expected a, got b",
            volume % (1000.0, 1000.0 + 1.1 * most),
            volume % (1000.0, 1000.0 - 1.1 * most),
            volume % (1000.0, float("nan")),
        )
        small = volume % (1000.0, 1000.0 + 0.9 * most)
        cases = [
            ("a sketch", sketch, [faces], whole, divided, False),
            ("counts alone", solid, [faces], whole, divided, True),
            ("a small shift of the volume", solid, [faces, small], whole, divided, True),
            ("that shift alone", solid, [small], whole, divided, False),
            ("a shift beside an endless face", solid, [faces, volume % (1000.0, 1001.0)],
             Part.Compound([whole, endless]), Part.Compound([divided, endless]), False),
            ("that shift on another body", solid, [faces, small], whole,
             _divided(_plate(_ring(4, 6, 45))), False),
            ("an unbounded face", solid, [faces], endless, endless, False),
        ] + [(line, solid, [faces, line], whole, divided, False) for line in others]

        for name, objName, lines, before, after, expected in cases:
            with self.subTest(name):
                # Act
                folded, _known = CompatCheck._onlyDivided(
                    doc,
                    {objName: [line.format(objName) for line in lines]},
                    {objName: before},
                    {objName: after},
                )

                # Assert
                self.assertEqual(bool(folded), expected)

    def testAFeatureStoredAtAnotherPlacementIsTheSameShape(self):
        """A PartDesign feature takes its Placement from its sketch or base: when that alone changes
        and the shape stays where it is, it is folded (a real part's 22 features were listed after
        their sketch planes got another origin). Not when the shape moved, nor for an object whose
        Placement is the user's."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        doc = App.newDocument("CompatCheckStored")
        body = doc.addObject("PartDesign::Body", "Body")
        pad = body.newObject("PartDesign::Pad", "Pad").Name
        shown = body.newObject("PartDesign::Pad", "Shown")
        doc.addObject("App::Link", "Link").LinkedObject = shown
        box = body.newObject("PartDesign::AdditiveBox", "Box").Name
        solid = doc.addObject("Part::Feature", "Solid").Name
        group = doc.addObject("App::Part", "Group").Name
        here = _plate(_ring(4, 6, 0))
        up = App.Placement(App.Vector(0, 0, 40), App.Rotation())
        above = here.copy()
        above.Placement = up
        # the same place, reached through another Placement
        stored = here.transformGeometry(up.inverse().toMatrix())
        stored.Placement = up
        row = "{0}.Placement.base[2]: expected 40.0, got 0.0"
        cases = [
            ("a pad", pad, [row], stored, True),
            ("a pad, divided", pad, [row, "{0}.shape.counts[1]: 10 -> 14"], _divided(here), True),
            ("a pad that moved", pad, [row], above, False),
            ("a pad with another property", pad, [row, "{0}.Length: 1 -> 2"], stored, False),
            ("a pad a Link shows", shown.Name, [row], stored, False),
            ("a primitive", box, [row], stored, False),
            ("a Part object", solid, [row], stored, False),
            ("a Body", body.Name, [row], stored, False),
            ("a Link", "Link", [row], stored, False),
            ("an App::Part", group, [row], stored, False),
        ]

        for name, objName, lines, after, expected in cases:
            with self.subTest(name):
                # Act
                folded, _known = CompatCheck._onlyDivided(
                    doc,
                    {objName: [line.format(objName) for line in lines]},
                    {objName: here},
                    {objName: after},
                )

                # Assert
                self.assertEqual(bool(folded), expected)

    def testWhoeverReadsAFeaturesPlacementIsListed(self):
        """A pad saved at another Placement with its shape in the same place, as the frozen sketches'
        repair leaves them: silent alone. With something outside that reads that Placement, the
        reader or the pad is listed, since the reader's result changes."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
            import Sketcher  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign or Sketcher is not available")
        V = App.Vector

        def nobody(doc, pad):
            pass

        def expression(doc, pad):
            doc.addObject("Part::Box", "Reader").setExpression("Height", "Pad.Placement.Base.z + 1 mm")

        def cell(doc, pad):
            doc.addObject("Spreadsheet::Sheet", "Reader").set("A1", "=Pad.Placement.Base.z")

        def origin(doc, pad):
            sketch = doc.addObject("Sketcher::SketchObject", "Reader")
            sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(5, 0, 0)))
            sketch.AttachmentSupport = [(pad, "")]
            sketch.MapMode = "ObjectXY"

        def link(doc, pad):
            doc.addObject("App::Link", "Reader").LinkedObject = pad

        for read in (nobody, expression, cell, origin, link):
            with self.subTest(read.__name__):
                doc = App.newDocument("CompatCheckReads" + read.__name__)
                body = doc.addObject("PartDesign::Body", "Body")
                sketch = body.newObject("Sketcher::SketchObject", "Sketch")
                corners = [V(0, 0, 0), V(10, 0, 0), V(10, 6, 0), V(0, 6, 0)]
                for i, corner in enumerate(corners):
                    sketch.addGeometry(Part.LineSegment(corner, corners[(i + 1) % 4]))
                pad = body.newObject("PartDesign::Pad", "Pad")
                pad.Profile, pad.Length = sketch, 4
                doc.recompute()
                self.assertAlmostEqual(pad.Shape.Volume, 240, places=6)
                up = App.Placement(V(0, 0, 40), App.Rotation())
                stored = pad.Shape.transformGeometry(up.inverse().toMatrix())
                stored.Placement = up
                pad.Shape = stored
                pad.purgeTouched()
                read(doc, pad)
                doc.recompute()
                self.assertEqual(pad.Placement.Base.z, 40)
                self.assertAlmostEqual(pad.Shape.BoundBox.ZMin, 0, places=6)
                self.assertFalse([o.Name for o in doc.Objects if "Touched" in o.State])
                path = os.path.join(self.dir, doc.Name + ".FCStd")
                doc.saveAs(path)
                App.closeDocument(doc.Name)
                _setRelease(path, App.getForkRelease() - 1)

                # Act
                doc, log = self._open(path)
                report = CompatCheck.reports[doc.Name]

                # Assert
                self.assertEqual(report["verdict"], "differ", log)
                self.assertAlmostEqual(doc.Pad.Placement.Base.z, 0, places=6)
                if read is nobody:
                    self.assertEqual((report["quiet"], report["folded"]), (True, ["Pad"]))
                else:
                    self.assertTrue({"Pad", "Reader"} & set(report["objects"]), log)

    def testTheSummaryLeavesOutRounding(self):
        """Volume, area and references within the check's tolerance are not why an object is listed:
        its line names what is."""

        # Arrange
        def record(volume, x, height):
            return {
                "objects": {
                    "Pad": {
                        "shape": {"volume": volume, "area": 100.0},
                        "refs": {"Profile[0]": {"sub": "Face1", "key": {"center": [x, 0.0, 0.0]}}},
                        "props": {"Length": ["App::PropertyLength", height]},
                    }
                }
            }

        old = record(1000.0, 5.0, 10.0)
        cases = (
            ("rounding", record(1000.0 + 1e-10, 5.0 + 1e-13, 12.0), "properties changed: Length"),
            ("a change", record(1010.0, 6.0, 12.0), "volume +1 %; references moved: Profile[0] (Face1)"),
        )
        for name, new, expected in cases:
            with self.subTest(name):
                # Act, Assert
                self.assertEqual(CompatCheck.summary("Pad", old, new), expected)

    def testQuietNeedsEveryObjectRead(self):
        """The plates are only divided, but the box could not be read: not quiet, no window (no
        object is listed), no cache entry; a save keeps the file."""
        # Arrange
        path = self._savedPlates()
        self._change(PlateA="divided")
        record = CompatRecord._object

        def read(obj, *args, **kwargs):
            if obj.Name == "Box":
                raise ValueError("by the test")
            return record(obj, *args, **kwargs)

        # Act
        with mock.patch.object(CompatRecord, "_object", read):
            doc, log = self._open(path)
        report = CompatCheck.reports[doc.Name]

        # Assert
        self.assertEqual((report["verdict"], report["quiet"]), ("differ", False))
        self.assertEqual((report["objects"], report["folded"]), ({}, ["PlateA"]))
        self.assertIn("1 objects not checked", report["lines"][-1])
        self.assertFalse(os.path.exists(self.cache))
        self._assertSaveKeepsTheFile(doc, path)

    def testAQuietFileThatCantBeKeptIsRefusedOnce(self):
        """No copy can be made at the first save: refused once, with its own words."""
        # Arrange
        path = self._savedPlates()
        self._change(PlateA="divided")
        doc, _ = self._open(path)
        with open(path, "rb") as fh:
            before = fh.read()

        # Act
        with mock.patch.object(CompatCheck, "_copySet", side_effect=OSError("by the test")):
            with self.assertRaisesRegex(Exception, "divides or stores its shapes differently"):
                doc.save()
            with open(path, "rb") as fh:
                refused = fh.read()
            doc.save()

        # Assert
        self.assertEqual(refused, before)
        with open(path, "rb") as fh:
            self.assertNotEqual(fh.read(), before)

    def testAQuietFileCopiedWithAnotherIsCopiedOnce(self):
        """A quiet file opened together with one that matters is copied at the open with it, whichever
        is judged first: its cache entry names the copy, and its save makes no second one."""
        for order in (("Quiet", "Matters"), ("Matters", "Quiet")):
            with self.subTest(order=order):
                # Arrange
                folder = os.path.join(self.dir, "".join(order))
                os.makedirs(folder)
                paths = {
                    "Quiet": self._savedPlates("CompatCheckQuiet" + order[0], folder),
                    "Matters": self._saved("CompatCheckMatters" + order[0], folder),
                }
                self._change(PlateA="divided")

                def moveTool(doc):
                    if doc.getObject("Tool"):
                        doc.getObject("Tool").Height = 1.5

                CompatCheck.beforeRecompute = moveTool

                # Act
                finish = CompatCheck.finish
                names = []
                CompatCheck.finish = lambda checked, *args: names.extend(checked)
                try:  # the two opens count as one
                    docs = [App.openDocument(paths[o]) for o in order]
                finally:
                    CompatCheck.finish = finish
                finish(names, [])
                quiet = docs[order.index("Quiet")]
                report = CompatCheck.reports[quiet.Name]
                entry = self._cacheEntry(paths["Quiet"])
                quiet.save()

                # Assert
                self.assertTrue(report["quiet"])
                self.assertTrue(os.path.isfile(report["copy"]))
                self.assertEqual(entry["copy"], report["copy"])
                kept = sorted([os.path.basename(p) for p in paths.values()] + [CompatCheck.LEGACY_RECORD])
                self.assertEqual(sorted(os.listdir(self._legacyFolder(paths["Quiet"]))), kept)

    def testARecoveredDocumentKeepsTheOlderFile(self):
        """After a crash the recovered document stands at the path of a file no check vouches for:
        a save keeps the file. One that was found the same is replaced without a copy."""
        for name, checked in (("CompatCheckCrashed", False), ("CompatCheckCrashedSame", True)):
            with self.subTest(name):
                path = self._saved(name, folder=os.path.join(self.dir, name))
                if checked:
                    doc, _ = self._open(path)
                    self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "same")
                    App.closeDocument(doc.Name)
                CompatCheck.noteRecovered(path)
                App.newDocument(name + "Recovered").saveAs(path)
                self.assertEqual(os.path.exists(self._legacyFolder(path)), not checked)

    def _savedJoint(self):
        """A Body with a box of 10 x 6 x 4, a link to it, and an object that refers to the link's
        "PartOrigin", as a joint fixed to a part's origin does: that name leads to a null shape.
        Beside them Block, a cube of 3. Saved by the release before."""
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        doc = App.newDocument("CompatCheckJoint")
        body = doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        link = doc.addObject("App::Link", "Link")
        link.LinkedObject = body
        joint = doc.addObject("App::FeaturePython", "Joint")
        joint.addProperty("App::PropertyXLinkSub", "Reference1")
        joint.Reference1 = (link, ["", "PartOrigin"])
        block = doc.addObject("Part::Box", "Block")
        block.Length, block.Width, block.Height = 3, 3, 3
        doc.recompute()
        self.assertTrue(link.getSubObject("PartOrigin").isNull())
        path = os.path.join(self.dir, "CompatCheckJoint.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)
        return path

    def testAReferenceWithoutGeometryIsCompared(self):
        """A joint fixed to a part's origin does not end the check of its document (ops#1520): the
        reference is recorded as one without geometry, as a face that is gone is, apart from one
        marked broken, and the document is the same."""
        # Arrange
        path = self._savedJoint()

        # Act
        doc, log = self._open(path)
        verdict = CompatCheck.reports[doc.Name]["verdict"]
        refs = CompatRecord.record(doc)["objects"]["Joint"]["refs"]
        gone = CompatRecord._reference(doc.Link, "Face99", doc)
        broken = CompatRecord._reference(doc.Link, "?Face1", doc)

        # Assert
        self.assertEqual(verdict, "same", log)
        self.assertEqual([r["key"] for r in refs.values()], [{"null": True}])
        self.assertEqual(gone["key"], {"null": True})
        self.assertEqual(broken["key"], {"broken": True})

    def testAnObjectThatCannotBeReadCostsItsOwnComparison(self):
        """One object whose reading raises is named as not checked; the others are compared: the
        same but for it, checked again at the next open; or a difference, when another object's
        result changed (ops#1520)."""
        # Arrange: reading Joint raises, at the open's record, at the recompute's, or at both
        path = self._savedJoint()
        record = CompatRecord._object
        passes = {"n": 0}

        def reading(which):
            def read(obj, *args, **kwargs):
                if obj.Name == "Joint":
                    passes["n"] += 1
                    if passes["n"] in which:
                        raise ValueError("by the test")
                return record(obj, *args, **kwargs)

            passes["n"] = 0
            return mock.patch.object(CompatRecord, "_object", read)

        for which in ((1,), (2,), (1, 2)):
            with self.subTest(which), reading(which):
                # Act
                doc, log = self._open(path)

                # Assert
                self.assertEqual(passes["n"], 2)
                report = CompatCheck.reports[doc.Name]
                self.assertEqual(report["verdict"], CompatCheck.SAME_IN_PART, log)
                self.assertEqual(report["unread"], {"Joint": "ValueError: by the test"})
                self.assertEqual(list(report["notCompared"]), ["Joint"])
                self.assertIn("Joint not checked: it could not be read (ValueError", log)
                self.assertIn("same, but for 1 objects not checked (could not be read)", log)
                self.assertNotIn("GeometryTimeLimit", log)
                entry = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
                self.assertEqual(entry["partial"], ["Joint"])
                App.closeDocument(doc.Name)
                os.remove(self.cache)  # each a full check
        with reading((1, 2)):
            CompatCheck.beforeRecompute = lambda d: setattr(d.Block, "Height", 4)
            doc, log = self._open(path)
            report = CompatCheck.reports[doc.Name]
            self.assertEqual(report["verdict"], "differ", log)
            self.assertIn("Block", report["objects"])
            self.assertIn("Joint not checked", log)
            self.assertIn("computes differently", report["headline"])

    def _jointUnread(self):
        """Reading Joint raises while this patch is on."""
        record = CompatRecord._object

        def read(obj, *args, **kwargs):
            if obj.Name == "Joint":
                raise ValueError("by the test")
            return record(obj, *args, **kwargs)

        return mock.patch.object(CompatRecord, "_object", read)

    def testAnObjectStillUnreadCostsNoRecompute(self):
        """The next open of a file the same but for an object that still can't be read says so,
        recomputes nothing for the check, and leaves the file to be kept at a save (ops#1520)."""
        # Arrange
        path = self._savedJoint()
        recomputed = []
        with self._jointUnread():
            doc, _ = self._open(path)
            App.closeDocument(doc.Name)
            CompatCheck.beforeRecompute = recomputed.append

            # Act
            doc, log = self._open(path)

        # Assert
        self.assertEqual(recomputed, [])
        self.assertIn("Joint not checked: it could not be read (ValueError", log)
        self.assertIn("1 objects not checked (could not be read); a save", log.splitlines()[-1])
        self.assertTrue(CompatCheck.notCarriedThrough(path))
        self._assertSaveKeepsTheFile(doc, path)

    def testTwoBuildsDoNotVouchForAFileTogether(self):
        """A file whose objects two builds of this release compared, each a part of them, is the
        same, but this build vouches for its own part only (ops#1491, ops#1520)."""
        path = self._savedJoint()
        for first, vouches in (("other", False), ("this", True)):
            with self.subTest(first):
                with mock.patch.object(CompatCheck, "_build", lambda b=first: b):
                    with self._jointUnread():
                        doc, _ = self._open(path)
                        App.closeDocument(doc.Name)
                with mock.patch.object(CompatCheck, "_build", lambda: "this"):
                    doc, log = self._open(path)
                    self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "same", log)
                    App.closeDocument(doc.Name)
                entry = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
                self.assertIs(entry["complete"], vouches)
                os.remove(self.cache)

    def testAnUnreadObjectKeepsTheFileAtASave(self):
        """A save of a document found the same but for an object that couldn't be read keeps the
        older file first (ops#1517, ops#1520)."""
        path = self._savedJoint()
        with self._jointUnread():
            doc, log = self._open(path)
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], CompatCheck.SAME_IN_PART, log)
        self._assertSaveKeepsTheFile(doc, path)

    def testAShapeThatCannotBeMeasuredCostsItsOwnComparison(self):
        """A shape whose measuring raises is its own object's loss (ops#1520): Block's result
        changes and can't be measured, or its exact box can't, and the rest is the same."""
        # Arrange
        path = self._savedJoint()
        entries = CompatRecord.shapeEntries

        def measure(shapes):
            if any(abs(s.Volume - 36) < 1e-6 for s in shapes if not s.isNull()):
                raise ValueError("by the test")
            return entries(shapes)

        CompatCheck.beforeRecompute = lambda d: setattr(d.Block, "Height", 4)

        fails = mock.Mock(side_effect=ValueError("by the test"))
        for name, stand in (("shapeEntries", measure), ("boxExactOf", fails)):
            with self.subTest(name):
                # Act
                with mock.patch.object(CompatRecord, name, stand):
                    doc, log = self._open(path)

                # Assert
                report = CompatCheck.reports[doc.Name]
                self.assertEqual(report["verdict"], CompatCheck.SAME_IN_PART, log)
                self.assertEqual(list(report["unread"]), ["Block"])
                App.closeDocument(doc.Name)
                os.remove(self.cache)

    def testARecordRaisesUnlessToldOtherwise(self):
        """The corpus's records leave no object out quietly: without `failed`, reading raises
        (ops#1520)."""
        doc = App.newDocument("CompatCheckRaises")
        doc.addObject("Part::Box", "Box")
        failed = {}
        with mock.patch.object(CompatRecord, "_object", side_effect=ValueError("by the test")):
            with self.assertRaises(ValueError):
                CompatRecord.record(doc)
            self.assertEqual(CompatRecord.record(doc, failed=failed)["objects"], {})
        self.assertEqual(failed, {"Box": "ValueError: by the test"})

    def testTimeLimitStopIsNotChecked(self):
        """A feature the time limit for one feature's geometry stops at the check (a limit that
        depends on the machine: ops#1493, option b) is not a result change: it is reported "not
        checked", its saved result and its dependants' stay shown, no legacy copy is written, and
        the next open checks it again. The model: a Body holding a Python feature that computes
        for 0.6 s of CPU time and adds a cube of 4 (64 mm3), a mirror of the Body, and a box of its
        own. Saved under the default limit (300 s), opened under 0.3 s."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        params = App.ParamGet(PART_PARAMS)
        had = params.GetFloat("GeometryTimeLimit", -12345.0)

        def restoreLimit():
            if had == -12345.0:
                params.RemFloat("GeometryTimeLimit")
            else:
                params.SetFloat("GeometryTimeLimit", had)

        self.addCleanup(restoreLimit)
        params.RemFloat("GeometryTimeLimit")
        doc = App.newDocument("CompatCheckLimit")
        body = doc.addObject("PartDesign::Body", "Body")
        late = doc.addObject("PartDesign::FeatureAdditivePython", "Late")
        LateBox(late)
        body.addObject(late)
        mirror = doc.addObject("Part::Mirroring", "Mirror")
        mirror.Source = body
        box = doc.addObject("Part::Box", "Box")
        doc.recompute()
        self.assertTrue(late.isValid(), late.getStatusString())
        self.assertAlmostEqual(late.Shape.Volume, 64, places=6)
        self.assertAlmostEqual(mirror.Shape.Volume, 64, places=6)
        path = os.path.join(self.dir, "CompatCheckLimit.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)
        CompatCheck.beforeRecompute = lambda d: params.SetFloat("GeometryTimeLimit", 0.3)

        # Act
        doc, log = self._open(path)

        # Assert
        report = CompatCheck.reports[doc.Name]
        late, mirror = doc.getObject("Late"), doc.getObject("Mirror")
        self.assertIn("GeometryTimeLimit", late.getStatusString(), "the limit stopped the feature")
        self.assertNotEqual(report["verdict"], "differ", log)
        self.assertNotIn("computes differently", log)
        self.assertNotIn("valid -> invalid", log)
        self.assertIn("Late", report.get("timeLimited", {}), report)
        self.assertRegex(log, r"Late.* not checked: .*time limit")
        self.assertIn("Late", report["notCompared"])
        self.assertIn("Mirror", report["notCompared"])
        self.assertNotIn("Box", report["notCompared"], "the rest of the file is still checked")
        self.assertFalse(os.path.exists(self._legacyFolder(path)))
        self.assertFalse(any(k.startswith("ForkCH.Upgrade.") for k in doc.Meta))
        # The saved results stay shown, and a recompute runs them again
        self.assertAlmostEqual(late.Shape.Volume, 64, places=6)
        self.assertAlmostEqual(mirror.Shape.Volume, 64, places=6)
        self.assertIn("Touched", late.State)
        self.assertIn("Touched", mirror.State)
        # Not "same" for the stopped feature: the next open checks it again
        cached = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
        if cached is not None:
            self.assertEqual(cached["verdict"], CompatCheck.SAME_IN_PART, cached)
            self.assertIn("Late", cached["partial"])
        # And it says so, and a save keeps the file (ops#1517)
        self.assertEqual(report["verdict"], CompatCheck.SAME_IN_PART)
        self.assertNotRegex(log, r"(?m): same(, but for the objects not compared)?$")
        self._assertSaveKeepsTheFile(doc, path)

    def testTimeLimitStopInALinkedFileIsNotChecked(self):
        """The dependant of a time-limit stop in another file (review nc1493 1): a file whose
        Python copy reads the Body of a file whose feature the limit stops at the open is not
        reported different either, and no copy of the set is written. The model: the Body and
        Python feature of testTimeLimitStopIsNotChecked in one file, a copy of the Body and a box
        in another."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        params = App.ParamGet(PART_PARAMS)
        had = params.GetFloat("GeometryTimeLimit", -12345.0)

        def restoreLimit():
            if had == -12345.0:
                params.RemFloat("GeometryTimeLimit")
            else:
                params.SetFloat("GeometryTimeLimit", had)

        self.addCleanup(restoreLimit)
        params.RemFloat("GeometryTimeLimit")
        part = App.newDocument("CompatCheckLimitPart")
        body = part.addObject("PartDesign::Body", "Body")
        late = part.addObject("PartDesign::FeatureAdditivePython", "Late")
        LateBox(late)
        body.addObject(late)
        part.recompute()
        self.assertTrue(late.isValid(), late.getStatusString())
        partPath = os.path.join(self.dir, "CompatCheckLimitPart.FCStd")
        part.saveAs(partPath)
        user = App.newDocument("CompatCheckLimitUser")
        userPath = os.path.join(self.dir, "CompatCheckLimitUser.FCStd")
        user.saveAs(userPath)  # an XLink's owner is saved first
        copy = user.addObject("Part::FeaturePython", "Copy")
        XCopy(copy)
        copy.Source = body
        user.addObject("Part::Box", "Box")
        user.recompute()
        self.assertAlmostEqual(copy.Shape.Volume, 64, places=6)
        user.save()
        App.closeDocument(user.Name)
        App.closeDocument(part.Name)
        for path in (partPath, userPath):
            _setRelease(path, App.getForkRelease() - 1)
        CompatCheck.beforeRecompute = lambda d: params.SetFloat("GeometryTimeLimit", 0.3)

        # Act
        CompatCheck.reports.clear()
        user = App.openDocument(userPath)
        part = App.getDocument("CompatCheckLimitPart")

        # Assert
        self.assertIn("GeometryTimeLimit", part.getObject("Late").getStatusString())
        self.assertIn("Late", CompatCheck.reports[part.Name]["timeLimited"])
        for doc in (part, user):
            report = CompatCheck.reports[doc.Name]
            self.assertNotEqual(report["verdict"], "differ", report)
        self.assertIn("Copy", CompatCheck.reports[user.Name]["notCompared"])
        self.assertNotIn("Box", CompatCheck.reports[user.Name]["notCompared"])
        self.assertFalse(os.path.exists(self._legacyFolder(userPath)))
        self.assertAlmostEqual(user.getObject("Copy").Shape.Volume, 64, places=6)
        self.assertIn("Touched", user.getObject("Copy").State, CompatCheck.reports[user.Name])

    def testInvalidBeforeDependantIsCompared(self):
        """An object saved invalid that fails again at the open is not compared, but a dependant
        saved valid that now fails is: valid -> invalid is a difference (review pr323e-r4 R4-1;
        a file of a release before ops#579 kept the dependants of a failed feature valid). The
        model: a box 10 x 6 x 4, a fillet r 0.5 of its four top edges, a mirror of the fillet;
        the file says the fillet failed, and the open sets its radius to 5 (too large)."""
        # Arrange
        doc = App.newDocument("CompatCheckInvalidBefore")
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        doc.recompute()
        fillet = doc.addObject("Part::Fillet", "Fillet")
        fillet.Base = box
        top = [
            i + 1
            for i, e in enumerate(box.Shape.Edges)
            if abs(e.BoundBox.ZMin - 4) < 1e-9 and abs(e.BoundBox.ZMax - 4) < 1e-9
        ]
        self.assertEqual(len(top), 4)
        fillet.Edges = [(i, 0.5, 0.5) for i in top]
        mirror = doc.addObject("Part::Mirroring", "Mirror")
        mirror.Source = fillet
        mirror.Normal, mirror.Base = App.Vector(1, 0, 0), App.Vector(20, 0, 0)
        doc.recompute()
        self.assertTrue(mirror.Shape.isValid())
        path = os.path.join(self.dir, "CompatCheckInvalidBefore.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)

        def savedFailed(text):
            # as a release before ops#579 saved it: the fillet failed, the mirror valid
            text, count = re.subn(
                r'(<Object [^>]*name="Fillet"[^>]*?)(/?>)',
                lambda m: m[1] + ' Invalid="1" Error="old failure" ' + m[2],
                text,
                count=1,
            )
            assert count == 1, "no Fillet object in Document.xml"
            return text

        _editDocumentXml(path, savedFailed)
        CompatCheck.beforeRecompute = lambda d: setattr(
            d.getObject("Fillet"), "Edges", [(e, 5.0, 5.0) for e, _, _ in d.getObject("Fillet").Edges]
        )

        # Act
        doc, log = self._open(path)

        # Assert
        report = CompatCheck.reports[doc.Name]
        self.assertIn("Invalid", doc.getObject("Mirror").State)
        self.assertIn("Fillet", report.get("notCompared", {}))
        self.assertNotIn("Mirror", report.get("notCompared", {}))
        self.assertEqual(report["verdict"], "differ")
        self.assertIn("valid -> invalid", log)
        self.assertTrue(os.path.isfile(os.path.join(self._legacyFolder(path), os.path.basename(path))))

    def testInvalidAfterBarIsNotCompared(self):
        """A feature saved invalid after a Body's roll-back bar is not recomputed at the open:
        it is not compared (review pr323e-r3 R3-2). The model: a Body with a box 10 x 6 x 4 and
        a fillet r 5 of its four top edges (too large: it fails), the Tip on the box."""
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        # Arrange
        doc = App.newDocument("CompatCheckInvalidHeld")
        body = doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        doc.recompute()
        top = [
            f"Edge{i + 1}"
            for i, e in enumerate(box.Shape.Edges)
            if abs(e.BoundBox.ZMin - 4) < 1e-9 and abs(e.BoundBox.ZMax - 4) < 1e-9
        ]
        self.assertEqual(len(top), 4)
        fillet = body.newObject("PartDesign::Fillet", "Fil")
        fillet.Base = (box, top)
        fillet.Radius = 5
        doc.recompute()
        self.assertIn("Invalid", fillet.State)
        body.Tip = box
        doc.recompute()
        path = os.path.join(self.dir, "CompatCheckInvalidHeld.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)

        # Act
        doc, log = self._open(path)

        # Assert
        self.assertIn("Fil", CompatCheck.reports[doc.Name].get("notCompared", {}))

    def testOnlyChangedShapesAreMeasured(self):
        """The check measures only the shapes whose BRep digest the recompute changed (ops#1449):
        none for the unchanged model; for the stand-in change (the tool moved), the tool, the cut
        and the fillet, and the box not."""
        # Arrange
        path = self._saved()
        pathChanged = self._saved("CompatCheckChanged")
        measured = {}
        original = CompatCheck._measure

        def spy(*args):
            names, changed = original(*args)
            measured.setdefault("names", []).append(set(names))
            return names, changed

        self.addCleanup(setattr, CompatCheck, "_measure", original)
        CompatCheck._measure = spy

        # Act
        doc, _ = self._open(path)
        same = CompatCheck.reports[doc.Name]
        def moveTool(d):
            d.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
            d.getObject("Tool").Height = 3

        CompatCheck.beforeRecompute = moveTool
        changed, _ = self._open(pathChanged)

        # Assert
        self.assertEqual(same["verdict"], "same")
        # a Part::Fillet's text may differ after a recompute: it is measured, and still the same
        self.assertTrue(measured["names"][0] <= {"Fillet"}, measured["names"][0])
        self.assertEqual(CompatCheck.reports[changed.Name]["verdict"], "differ")
        self.assertTrue({"Tool", "Cut", "Fillet"} <= measured["names"][1], measured["names"][1])
        self.assertNotIn("Box", measured["names"][1])

    def testDigestIsTheShapesText(self):
        """Part.shapeDigests is CompatRecord.shapeDigest: the same for a shape and its copy, and
        a '-0' read as '0'; another for a moved shape; None for a null shape."""
        # Arrange
        import Part

        box = Part.makeBox(10, 6, 4)
        moved = box.copy()
        moved.translate(App.Vector(0, 0, 1e-6))
        text = box.exportBrepToString()

        # Act
        digests = Part.shapeDigests([box, box.copy(), moved, Part.Shape()])

        # Assert
        self.assertEqual(digests[0], CompatRecord.shapeDigest(box))
        self.assertEqual(digests[0], digests[1])
        self.assertNotEqual(digests[0], digests[2])
        self.assertIsNone(digests[3])
        self.assertEqual(CompatRecord._SIGNED_ZERO.sub("0", "1 -0 -0.5 1e-05 -0\n-0 2"), "1 0 -0.5 1e-05 0\n0 2")
        self.assertTrue(text)

    def testDigestLeavesOutWhatDrawingChanges(self):
        """Meshing a shape read from a file, as drawing it does, clears the Checked flag its text
        holds of each face; the digest stays the same, in C++ and in Python (ops#1527). So for
        curved, free-form and moved faces. A line of seven digits that are not all flags is left
        alone."""
        # Arrange
        import Part

        box = Part.makeBox(10, 6, 4)
        cut = box.cut(Part.makeCylinder(1, 4, App.Vector(5, 3, 0)))
        moved = cut.copy()
        moved.Placement = App.Placement(App.Vector(1, 2, 3), App.Rotation(App.Vector(1, 1, 0), 30))
        solids = {
            "cut": cut,
            "sphere": Part.makeSphere(3),
            "fillet": box.makeFillet(1, box.Edges),
            "free-form": box.toNurbs(),
            "moved": Part.makeCompound([moved, box]),
        }
        for name, solid in solids.items():
            with self.subTest(name):
                read = Part.Shape()
                read.importBrepFromString(solid.exportBrepToString())
                text = read.exportBrepToString()
                before = (Part.shapeDigests([read])[0], CompatRecord.shapeDigest(read))

                # Act
                read.tessellate(0.1)

                # Assert
                self.assertNotEqual(read.exportBrepToString(), text, "no flag changed")
                self.assertEqual(before[0], before[1])
                after = (Part.shapeDigests([read])[0], CompatRecord.shapeDigest(read))
                self.assertEqual(after, before)
        lines = "0111000\n1010100\n0121000\n01110001"
        self.assertEqual(
            CompatRecord._STATE_FLAGS.sub("000", lines), "0001000\n0000100\n0121000\n01110001"
        )

    def testAShapeChangedDuringTheOpenIsNotSame(self):
        """An object whose saved shape changed after it was read can't be compared: it is named as
        not checked, the verdict is not "same", the next open checks it again, and the first save
        keeps the file as it was (ops#1527)."""
        # Arrange
        path = self._saved()
        measure = CompatCheck._measure

        def changed(*args):
            return measure(*args)[0], ["Fillet"]

        # Act
        with mock.patch.object(CompatCheck, "_measure", changed):
            doc, log = self._open(path)

        # Assert
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(report["verdict"], CompatCheck.SAME_IN_PART, log)
        self.assertEqual(list(report["notCompared"]), ["Fillet"])
        self.assertIn("Fillet not checked: it could not be read (its saved shape changed", log)
        self.assertNotRegex(log, r"(?m): same(, but for the objects not compared)?$")
        entry = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
        self.assertEqual(entry["partial"], ["Fillet"])
        self.assertTrue(CompatCheck.notCarriedThrough(path))
        App.closeDocument(doc.Name)
        with mock.patch.object(CompatCheck, "_measure", changed):
            doc, log = self._open(path)
        self.assertIn("Fillet not checked", log)
        self._assertSaveKeepsTheFile(doc, path)

    def testAShapeChangedDuringTheOpenAndNotRecomputedIsNotSame(self):
        """An object whose saved shape changed after it was read is named also when the recompute
        left it touched: what holds it says nothing of the lost result (ops#1527)."""
        # Arrange
        path = self._saved()
        measure = CompatCheck._measure

        def changed(*args):
            App.ActiveDocument.Fillet.touch()
            return measure(*args)[0], ["Fillet"]

        # Act
        with mock.patch.object(CompatCheck, "_measure", changed):
            doc, log = self._open(path)

        # Assert
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], CompatCheck.SAME_IN_PART, log)
        self.assertIn("Fillet not checked", log)

    def testAShapeThatFailedToRestoreIsNotSame(self):
        """A shape this build couldn't read from the file is named as not checked, the verdict is
        not "same", and the first save keeps the file as it was (ops#1527)."""
        # Arrange: the box's reason as PropertyComplexGeoData::afterRestore records it
        path = self._saved()
        touches = App.getRestoreTouches

        def failed(doc):
            return {**touches(doc), "Box": "its shape failed to restore"}

        # Act
        with mock.patch.object(App, "getRestoreTouches", failed):
            doc, log = self._open(path)

        # Assert
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(report["verdict"], CompatCheck.SAME_IN_PART, log)
        self.assertIn("Box not checked: it could not be read (its shape failed", log)
        self.assertIn("Cut", report["notCompared"])
        self.assertTrue(CompatCheck.notCarriedThrough(path))
        App.closeDocument(doc.Name)
        with mock.patch.object(App, "getRestoreTouches", failed):
            doc, log = self._open(path)
        self.assertIn("Box not checked", log, "named at the next open too")
        self.assertTrue(CompatCheck.notCarriedThrough(path))
        self._assertSaveKeepsTheFile(doc, path)

    def _assertLeftOutKeepsTheFile(self, path, leftOut):
        """The check says "same, but for" the objects `leftOut`; a save after its first open and
        a save after the next, which the cache lets go unchecked, each keep the file as it was."""
        with open(path, "rb") as fh:
            before = fh.read()
        doc, log = self._open(path)
        self.assertRegex(
            log, r"(?m): same, but for the objects not compared; a save keeps the file as it was first$"
        )
        self.assertEqual(sorted(CompatCheck.reports[doc.Name]["notCompared"]), leftOut)
        self.assertFalse(CompatCheck.notCarriedThrough(path), "the check itself came to its end")
        self._assertSaveKeepsTheFile(doc, path)
        App.closeDocument(doc.Name)
        # the same file elsewhere: opened twice, saved after the second open; and left by a crash
        for case in ("reopened", "recovered"):
            with self.subTest(case):
                again = os.path.join(self.dir, case, os.path.basename(path))
                os.makedirs(os.path.dirname(again))
                with open(again, "wb") as fh:
                    fh.write(before)
                doc, _ = self._open(again)
                App.closeDocument(doc.Name)
                CompatCheck._pending.clear()
                if case == "reopened":
                    doc, log = self._open(again)
                    self.assertNotIn("Checked", log, "not checked again")
                else:
                    CompatCheck.noteRecovered(again)
                    doc = App.newDocument("CompatCheckLeftOutRecovered")
                    doc.saveAs(again)
                    self.assertTrue(os.path.isdir(self._legacyFolder(again)))
                    continue
                self._assertSaveKeepsTheFile(doc, again)
                App.closeDocument(doc.Name)

    def testAnExpressionRunAtTheOpenKeepsTheFileAtASave(self):
        """An expression that gives another value at the open changes the results of its object
        and its dependants, which are not compared: the first save keeps the file (ops#1527)."""
        # Arrange: the tool of radius 1 is computed at each open, by now as 2
        doc = App.newDocument("CompatCheckExpression")
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 6, 4
        tool = doc.addObject("Part::Cylinder", "Tool")
        tool.Radius, tool.Height = 1, 4
        tool.Placement.Base = App.Vector(5, 3, 0)
        tool.setExpression("Radius", "0.5 mm + 0.5 mm")
        tool.setPropertyStatus("Radius", 14)  # Property::EvalOnRestore, which has no name here
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = box, tool
        doc.recompute()
        self.assertAlmostEqual(cut.Shape.Volume, 240 - 4 * math.pi, places=6)
        path = os.path.join(self.dir, "CompatCheckExpression.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)

        def older(text):
            self.assertEqual(text.count('expression="0.5 mm + 0.5 mm"'), 1)
            return text.replace('expression="0.5 mm + 0.5 mm"', 'expression="1.5 mm + 0.5 mm"')

        _editDocumentXml(path, older)
        _setRelease(path, App.getForkRelease() - 1)
        doc, _ = self._open(path)
        self.assertAlmostEqual(doc.Cut.Shape.Volume, 240 - 16 * math.pi, places=6)
        App.closeDocument(doc.Name)
        os.remove(CompatCheck.cachePath())

        # Act, Assert
        self._assertLeftOutKeepsTheFile(path, ["Cut", "Tool"])

    def testAnObjectSavedTouchedKeepsTheFileAtASave(self):
        """A cut whose tool was changed and saved touched gets another result, so it is not compared:
        the first save keeps the file, also after an open the cache answers with "same" (ops#1527).
        The tool's own shape follows its radius at once, and counts as compared (ops#1528)."""
        # Arrange
        doc = App.newDocument("CompatCheckLeftTouched")
        box = doc.addObject("Part::Box", "Box")
        tool = doc.addObject("Part::Cylinder", "Tool")
        tool.Radius, tool.Height = 1, 20
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = box, tool
        doc.recompute()
        tool.Radius = 2  # an edit saved without a recompute
        path = os.path.join(self.dir, "CompatCheckLeftTouched.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)

        # Act, Assert
        self._assertLeftOutKeepsTheFile(path, ["Cut"])

    def _touch(self, path, *names):
        """Marks objects of the file as saved touched."""

        def touch(text):
            for name in names:
                text, count = re.subn(
                    rf'(<Object type=[^>]*name="{name}" )', r'\1Touched="1" ', text
                )
                self.assertEqual(count, 1)
            return text

        _editDocumentXml(path, touch)

    def testSavedTouchedWithTheSameResultIsCompared(self):
        """An object saved touched whose recompute gives its saved result again counts as compared,
        and so do its dependants: "same" with nothing left out, no copy at the save, and the next
        open of the file takes the cache's word (ops#1528)."""
        # Arrange
        path = self._saved()
        self._touch(path, "Tool")
        again = shutil.copy(path, os.path.join(self.dir, "again.FCStd"))

        # Act
        doc, log = self._open(path)
        report = CompatCheck.reports[doc.Name]
        entry = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
        doc.save()
        self._open(again)
        doc2, log2 = self._open(again)

        # Assert
        self.assertRegex(log, r"(?m): same$")
        self.assertNotIn("not compared", log)
        self.assertEqual((report["notCompared"], report["changedLeftOut"]), ({}, []))
        self.assertEqual((entry["verdict"], entry["complete"], entry["left"]), ("same", True, False))
        self.assertFalse(os.path.exists(self._legacyFolder(path)))
        self.assertNotIn("Checked", log2)

    def testLeftOutThatTellsNothingStaysLeftOut(self):
        """Behind an object saved touched with the same result: a frozen one, which nothing ran. And
        what has no shape to show a change: a spreadsheet and a Link that read a changed object. They
        stay left out, unnamed, and the save keeps the file (ops#1528)."""

        def frozen(doc):
            return ["Cut"], ["Cut"]

        def reading(doc):
            doc.addObject("Spreadsheet::Sheet", "Sheet").set("A1", "=Cut.Shape.Volume")
            doc.addObject("App::Link", "Link").LinkedObject = doc.Cut
            doc.recompute()
            doc.Tool.Radius = 2
            return [], ["Cut", "Link", "Sheet"]

        for build in (frozen, reading):
            with self.subTest(build.__name__):
                # Arrange
                doc = App.newDocument("CompatCheckTells" + build.__name__)
                box, tool = doc.addObject("Part::Box", "Box"), doc.addObject("Part::Cylinder", "Tool")
                tool.Radius, tool.Height = 1, 20
                cut = doc.addObject("Part::Cut", "Cut")
                cut.Base, cut.Tool = box, tool
                doc.recompute()
                freeze, leftOut = build(doc)
                path = os.path.join(self.dir, build.__name__, doc.Name + ".FCStd")
                os.makedirs(os.path.dirname(path))
                doc.saveAs(path)
                App.closeDocument(doc.Name)
                _setRelease(path, App.getForkRelease() - 1)
                if freeze:
                    self._touch(path, "Tool")
                for name in freeze:
                    self._freeze(path, name)

                # Act
                doc, log = self._open(path)

                # Assert
                report = CompatCheck.reports[doc.Name]
                self.assertEqual(sorted(report["notCompared"]), leftOut, log)
                self.assertEqual(report["changedLeftOut"], [] if freeze else ["Cut"])
                self._assertSaveKeepsTheFile(doc, path)

    def testLeftOutAndOutOfTimeIsNotNamed(self):
        """A plate saved touched whose faces are divided otherwise, with no time to compare it: not
        known to have changed, so it is left out without its name (ops#1528)."""
        # Arrange
        path = self._savedPlates()
        self._touch(path, "PlateA")
        self._change(PlateA="divided")

        # Act
        with mock.patch.object(CompatCheck, "SAME_BODY_SECONDS", 0.0):
            doc, log = self._open(path)

        # Assert
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(list(report["notCompared"]), ["PlateA"], log)
        self.assertEqual(report["changedLeftOut"], [])
        self._assertSaveKeepsTheFile(doc, path)

    def testAtMostEightChangedLeftOutObjectsAreNamed(self):
        """Ten cuts whose tool was made wider and saved without a recompute: one line with eight
        names and "2 more"."""
        # Arrange
        doc = App.newDocument("CompatCheckTen")
        box, tool = doc.addObject("Part::Box", "Box"), doc.addObject("Part::Cylinder", "Tool")
        tool.Radius, tool.Height = 1, 20
        for i in range(10):
            cut = doc.addObject("Part::Cut", f"Cut{i}")
            cut.Base, cut.Tool = box, tool
        doc.recompute()
        tool.Radius = 2
        path = os.path.join(self.dir, "CompatCheckTen.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)

        # Act
        _doc, log = self._open(path)

        # Assert
        self.assertRegex(log, r"10 of them came out differently, .*: Cut0, .*, Cut7 and 2 more\n")

    def testLeftOutAndNotCarriedThroughStaysLeftOut(self):
        """An object saved touched that the time limit or an Esc stopped, or that was left touched,
        did not get its result from the recompute: its saved result still shown says nothing, so it
        and its dependants stay left out, unnamed, and the save keeps the file (ops#1528)."""

        def only(name, value):
            inner = getattr(CompatCheck, name)

            def patched(doc, already=(), *args):
                found = inner(doc, already, *args)
                if "Tool" not in already:
                    found = value(found)
                return found

            return mock.patch.object(CompatCheck, name, patched)

        cases = {
            "timeLimited": lambda found: {**found, "Tool": CompatCheck.TIME_LIMIT_MARK},
            "stillTouched": lambda found: {**found, "Tool": "by the test", "Cut": "", "Fillet": ""},
            "stopped": lambda found: found + ["Tool"],
        }
        for name, value in cases.items():
            with self.subTest(name):
                # Arrange
                path = self._saved("CompatCheckStop" + name, folder=os.path.join(self.dir, name))
                self._touch(path, "Tool")

                # Act
                with only(name, value):
                    doc, log = self._open(path)

                # Assert
                report = CompatCheck.reports[doc.Name]
                self.assertEqual(sorted(report["notCompared"]), ["Cut", "Fillet", "Tool"], log)
                self.assertEqual(report["changedLeftOut"], [])
                self.assertNotIn("came out differently", log)
                self._assertSaveKeepsTheFile(doc, path)

    def testALinkedFileSavedAgain(self):
        """A file with a binder onto a plate of another file, which was saved since. The plate
        unchanged: the binder counts as compared, and no old file is kept. Made larger, or its holes
        turned by 45 degrees, which keeps every value: one line names the binder and the save keeps
        the file. The target gone: left out as before. None of them opens a window, at the next open
        neither (ops#1528)."""
        # Arrange
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        plate = _plate(_ring(4, 6, 0))
        cases = {
            "Unchanged": (plate, [], {}),
            "Larger": (plate.scaled(1.1), ["Binder"], ["Binder"]),
            "Turned": (_plate(_ring(4, 6, 45)), ["Binder"], ["Binder"]),
            "Gone": (None, [], ["Binder"]),
        }

        def savedLater(text):
            # the date a link compares counts whole seconds, and both saves are within one here
            text, count = re.subn(
                r'(<Property name="LastModifiedDate"[^>]*>\s*<String value=")[^"]*', r"\g<1>2099-01-01T00:00:00Z", text
            )
            self.assertEqual(count, 1)
            return text

        def closeAll():
            for name in list(App.listDocuments()):
                if name.startswith("CompatCheck"):
                    App.closeDocument(name)

        for name, (shape, changed, leftOut) in cases.items():
            with self.subTest(name):
                part = App.newDocument("CompatCheckPart" + name)
                part.addObject("Part::Feature", "Plate").Shape = plate
                folder = os.path.join(self.dir, name)
                os.makedirs(folder)
                partPath = os.path.join(folder, part.Name + ".FCStd")
                part.saveAs(partPath)
                doc = App.newDocument("CompatCheckUser" + name)
                path = os.path.join(folder, doc.Name + ".FCStd")
                doc.saveAs(path)
                doc.addObject("Part::Box", "Own")
                doc.addObject("PartDesign::SubShapeBinder", "Binder").Support = [(part.Plate, ("",))]
                doc.recompute()
                doc.save()
                if shape is not None:
                    part.Plate.Shape = shape
                    part.recompute()
                    part.save()
                closeAll()
                if shape is None:
                    os.remove(partPath)
                else:
                    _editDocumentXml(partPath, savedLater)
                _setRelease(path, App.getForkRelease() - 1)

                # Act
                doc, log = self._open(path)
                report = dict(CompatCheck.reports[doc.Name])
                closeAll()
                doc, _log2 = self._open(path)
                second = CompatCheck.reports.get(doc.Name, {}).get("verdict")

                # Assert
                self.assertEqual(sorted(report["notCompared"]), sorted(leftOut), log)
                self.assertEqual(report["changedLeftOut"], changed)
                self.assertEqual(report["verdict"], "same")
                self.assertEqual("came out differently" in log, bool(changed))
                self.assertNotIn(second, ("differ", "differ, warned before"))
                closeAll()
                CompatCheck._pending.clear()
                os.remove(CompatCheck.cachePath())
                doc, _ = self._open(path)
                if leftOut:
                    self._assertSaveKeepsTheFile(doc, path)
                else:
                    doc.save()
                    self.assertFalse(os.path.exists(self._legacyFolder(path)))
                closeAll()

    def testAnEntryFromBeforeTheFieldKeepsTheFileAtASave(self):
        """A cached "same" that does not vouch for every object and has no "left", as a build
        before that field wrote it, keeps the file at the first save; one that compared every
        object, by a build with no revision, does not (ops#1527)."""
        for left in (True, False):
            with self.subTest(left=left):
                # Arrange
                path = self._saved("CompatCheckEntry", folder=os.path.join(self.dir, str(left)))
                if left:
                    self._freeze(path, "Tool")
                with mock.patch.object(CompatCheck, "_build", lambda: ""):
                    doc, log = self._open(path)
                    App.closeDocument(doc.Name)
                entry = CompatCheck._cacheEntry(CompatCheck.fileKey(path))
                self.assertEqual(
                    (entry["verdict"], entry["complete"], entry["left"]), ("same", False, left), log
                )
                if left:
                    data = CompatCheck._loadCache()
                    del data["entries"][entry["path"]]["left"]
                    with open(CompatCheck.cachePath(), "w", encoding="utf-8") as fh:
                        json.dump(data, fh)

                # Act
                doc, _ = self._open(path)

                # Assert
                if left:
                    self._assertSaveKeepsTheFile(doc, path)
                else:
                    doc.save()
                    self.assertFalse(os.path.exists(self._legacyFolder(path)))
                App.closeDocument(doc.Name)

    def _freeze(self, path, name):
        """Marks the object `name` of the file as frozen."""

        def freeze(text):
            text, count = re.subn(rf'(<Object type=[^>]*name="{name}" )', r'\1Freeze="1" ', text)
            self.assertEqual(count, 1)
            return text

        _editDocumentXml(path, freeze)

    def _savedFrozen(self, name):
        """The document of _saved() as an older release's file, with its Tool frozen."""
        path = self._saved(name)
        self._freeze(path, "Tool")
        return path

    def testAFrozenObjectIsNamedAndTheFileKept(self):
        """A frozen object is not recomputed, so "same" doesn't vouch for it: it alone is listed as
        not compared, and a save keeps the file as it was first, also after an open the cache
        answers (ops#1528)."""
        # Arrange
        path = self._savedFrozen("CompatCheckFrozenSame")

        for again in (False, True):
            with self.subTest(again=again):
                # Act
                doc, log = self._open(path)

                # Assert
                if not again:
                    report = CompatCheck.reports[doc.Name]
                    self.assertEqual(report["verdict"], "same", log)
                    self.assertEqual(report["notCompared"], {"Tool": CompatCheck.FROZEN})
                    self.assertIn("same, but for the objects not compared", log)
                self.assertEqual(doc.Tool.getStatusString(), "Freezed")
                if again:
                    self._assertSaveKeepsTheFile(doc, path)
                App.closeDocument(doc.Name)

    def testAFrozenAssemblyIsNotSolved(self):
        """The check solves the assemblies after its recompute, but not a frozen one (ops#1528)."""
        # Arrange
        solved = []

        def assembly(name, status):
            return types.SimpleNamespace(
                TypeId="Assembly::AssemblyObject",
                Label=name,
                getStatusString=lambda: status,
                solve=lambda: solved.append(name),
            )

        doc = types.SimpleNamespace(
            Label="Doc", Objects=[assembly("Free", "Valid"), assembly("Frozen", "Freezed")]
        )

        # Act
        CompatCheck._solveAssemblies(doc)

        # Assert
        self.assertEqual(solved, ["Free"])

    def testAFrozenObjectsDependantIsCompared(self):
        """A frozen object keeps its saved result, and what depends on it is compared: a changed
        result there is reported, and the file as it was is kept (ops#1527)."""
        # Arrange
        path = self._savedFrozen("CompatCheckFrozen")

        def widen(d):  # the stand-in for a result change
            d.Fillet.Edges = [(i, 0.7, 0.7) for i, _r1, _r2 in d.Fillet.Edges]

        CompatCheck.beforeRecompute = widen

        # Act
        doc, log = self._open(path)

        # Assert
        self.assertEqual(doc.Tool.getStatusString(), "Freezed")
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(report["verdict"], "differ", log)
        self.assertEqual(list(report["objects"]), ["Fillet"])
        self.assertEqual(report["notCompared"], {"Tool": CompatCheck.FROZEN})
        self.assertTrue(os.path.isfile(report["copy"]))
        self.assertAlmostEqual(doc.Tool.Shape.Volume, 2 * math.pi, places=6)

    def testDigestsOfADeeplyNestedCompound(self):
        """Part.shapeDigests and Part.shapeMeasures on 8 copies of a compound nested 10000 deep
        (4000 on Windows), the same 1 mm box beside each level (ops#1526): the writer calls itself
        once per level, and on macOS a thread with the default stack, 512 KB, crashed. Every copy
        has one digest, the same, and the volume of its boxes. The compound is read from BREP
        text: makeCompound() level by level takes minutes at this depth."""
        # Arrange
        import re
        import Part

        # Freeing the compound calls itself once per level too, here on the main thread. Its 1 MB
        # stack on Windows is too small for that at 6500 levels (5000 pass), whatever the digests
        # do. At 4000 levels the digests passed on Windows before ops#1526 as well, so there this
        # test checks their values only; the crash it guards against shows on macOS.
        depth = 4000 if os.name == "nt" else 10000
        box = Part.makeCompound([Part.makeBox(1, 1, 1)]).exportBrepToString()
        head, rest = box.split("\nTShapes ", 1)
        count, rest = rest.split("\n", 1)
        body = rest.rsplit("\nCo\n", 1)[0]  # the box's shapes, without its compound
        # The shapes are numbered from the end: the box's come after the depth compounds

        def shift(match):
            return match.group(1) + str(int(match.group(2)) + depth - 1)

        shifted = [
            re.sub(r"([+-])(\d+)", shift, line)
            if re.match(r"^(?:[+-]\d+ \d+ )+\*$", line)
            else line
            for line in body.split("\n")
        ]
        levels = ["Co\n\n0100000\n+%d 0 *" % (depth + 1)]
        levels += ["Co\n\n0100000\n+%d 0 +%d 0 *" % (k, depth + 1) for k in range(depth, 1, -1)]
        nested = Part.Shape()
        nested.importBrepFromString(
            "%s\nTShapes %d\n%s\n%s\n\n+1 0\n"
            % (head, int(count) + depth - 1, "\n".join(shifted), "\n".join(levels))
        )
        inner, levelCount = nested, 0
        while inner.ShapeType == "Compound":
            inner, levelCount = inner.SubShapes[0], levelCount + 1
        self.assertEqual(levelCount, depth)

        # Act
        digests = Part.shapeDigests([nested] * 8)
        measures = Part.shapeMeasures([(nested, 0)] * 8)

        # Assert
        self.assertIsNotNone(digests[0])
        self.assertEqual(digests, [digests[0]] * 8)
        for measure in measures:
            self.assertIsNotNone(measure)
            self.assertAlmostEqual(measure[0], float(depth), places=6)

    def testShapeEntriesAreThePropertiesValues(self):
        """CompatRecord.shapeEntries (Part.shapeMeasures, in parallel) gives exactly the entries
        the shapes' Python properties give (_shapeEntry), for each kind of centre: a filleted
        box (adaptive volume), a sphere and a B-spline face (free-form), a shell, an edge, a
        wire, a degenerate edge, a vertex, a compound of a solid and a datum plane's face
        (unbounded beside bounded), the plane alone (unbounded), and the same box twice."""
        # Arrange
        import Part

        box = Part.makeBox(10, 6, 4)
        filleted = box.makeFillet(1.0, box.Edges[:4])
        sphere = Part.makeSphere(3, App.Vector(1, 2, 3))
        spline = Part.BSplineSurface()
        spline.interpolate([[App.Vector(i, j, (i * j) % 3) for j in range(4)] for i in range(4)])
        face = spline.toShape()
        shell = Part.Shell(box.Faces[:3])
        edge = Part.makeCircle(2, App.Vector(0, 0, 1))
        wire = Part.Wire(box.Faces[0].Edges)
        point = Part.Vertex(App.Vector(1, 2, 3))
        degenerate = Part.Edge(Part.LineSegment(App.Vector(1, 1, 1), App.Vector(1, 1, 1 + 1e-12)))
        plane = Part.Plane().toShape()
        mixed = Part.Compound([box, plane])
        shapes = [filleted, sphere, face, shell, edge, wire, point, degenerate, mixed, plane, box, box]
        self.assertTrue(hasattr(Part, "shapeMeasures"), "this build measures in C++")

        # Act
        entries = CompatRecord.shapeEntries(shapes)

        # Assert
        for shape, entry in zip(shapes, entries):
            self.assertEqual(entry, CompatRecord._shapeEntry(shape, False), shape.ShapeType)
        self.assertEqual(entries[-1], entries[-2])

    def testCheckTimeIsBounded(self):
        """The check's own time at the open (its hooks) stays well under the recompute it adds
        (ops#1449: it was about 2.5 times it). The model: a Body of a 100 x 100 x 5 plate and 40
        pads r 2 h 3 on it, so that every feature's shape is the whole solid so far."""
        try:
            import PartDesign  # noqa: F401
        except ImportError:
            self.skipTest("PartDesign is not available")
        import time

        import Part
        import Sketcher  # noqa: F401

        # Arrange
        doc = App.newDocument("CompatCheckTimed")
        body = doc.addObject("PartDesign::Body", "Body")
        plane = [f for f in body.Origin.OriginFeatures if f.Role == "XY_Plane"][0]

        def sketch(z):
            sk = body.newObject("Sketcher::SketchObject", "Sketch")
            sk.AttachmentSupport = [(plane, "")]
            sk.MapMode = "FlatFace"
            sk.AttachmentOffset = App.Placement(App.Vector(0, 0, z), App.Rotation())
            return sk

        plate = sketch(0)
        corners = [App.Vector(0, 0, 0), App.Vector(100, 0, 0), App.Vector(100, 100, 0), App.Vector(0, 100, 0)]
        for i in range(4):
            plate.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]))
        pad = body.newObject("PartDesign::Pad", "Plate")
        pad.Profile, pad.Length = plate, 5
        for k in range(40):
            sk = sketch(5)
            sk.addGeometry(Part.Circle(App.Vector(6 + 12 * (k % 8), 6 + 12 * (k // 8), 0), App.Vector(0, 0, 1), 2))
            p = body.newObject("PartDesign::Pad", "Pad")
            p.Profile, p.Length = sk, 3
        doc.recompute()
        self.assertAlmostEqual(body.Shape.Volume, 50000 + 40 * 12 * math.pi, places=4)
        path = os.path.join(self.dir, "CompatCheckTimed.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        _setRelease(path, App.getForkRelease() - 1)
        spent = []
        originals = {n: getattr(CompatCheck, n) for n in ("snapshot", "restored", "finish")}

        def timed(f):
            def g(*args):
                t = time.perf_counter()
                try:
                    return f(*args)
                finally:
                    spent.append(time.perf_counter() - t)

            return g

        for name, f in originals.items():
            self.addCleanup(setattr, CompatCheck, name, f)
            setattr(CompatCheck, name, timed(f))

        # Act
        doc, log = self._open(path)
        hooks = sum(spent)
        for name, f in originals.items():
            setattr(CompatCheck, name, f)
        for obj in doc.Objects:
            obj.touch()
        t = time.perf_counter()
        doc.recompute()
        recompute = time.perf_counter() - t

        # Assert
        self.assertRegex(log, r"Checked 'CompatCheckTimed' .*: same")
        self.assertLess(hooks, 0.75 * recompute + 0.5, f"hooks {hooks:.2f} s, recompute {recompute:.2f} s")

    def testCheckDocument(self):
        """checkDocument on a document opened with the check off: the snapshot equals the
        recompute for the unchanged model, and a changed tool shows."""
        # Arrange
        path = self._saved()
        os.environ["FREECAD_COMPAT_CHECK"] = "0"
        doc, _ = self._open(path)
        os.environ.pop("FREECAD_COMPAT_CHECK")

        # Act
        same = CompatCheck.checkDocument(doc)
        doc.getObject("Tool").Height = 3
        doc.getObject("Tool").Placement.Base = App.Vector(5, 3, 1)
        changed = CompatCheck.checkDocument(doc)

        # Assert
        self.assertEqual(same["differences"], {})
        self.assertIn("Cut", changed["differences"])
        self.assertNotIn("Box", changed["differences"])


if __name__ == "__main__":
    unittest.main()
