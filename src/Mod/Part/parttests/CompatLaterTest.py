# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""Tests of CompatLater, plain files, and of the older release a document's results come from
(App.setOlderResults), both ops#1556 b."""

import hashlib
import os
import re
import tempfile
import unittest
import zipfile

import FreeCAD as App

import CompatLater


class CompatLaterTest(unittest.TestCase):
    def setUp(self):
        # (brackets in the name: a folder's name is no pattern)
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="compatlater-[x]-"))

    def _file(self, *parts, data=b"old"):
        path = os.path.join(self.dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def _archive(self, name, entries):
        path = os.path.join(self.dir, name)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for entry, size in entries.items():
                archive.writestr(entry, b"\0" * size)
        return path

    @staticmethod
    def _sha(data=b"old"):
        return hashlib.sha256(data).hexdigest()

    def testShapesAreCountedUnpacked(self):
        """Saved shapes only, at their unpacked size: not the maps, not the document's text."""
        path = self._archive(
            "a.FCStd",
            {
                "Pad.Shape.brp": 1 << 20,
                "Box.Shape1.bin": 1 << 20,
                "Pad.Shape.Map.txt": 1 << 20,
                "Document.xml": 1 << 20,
            },
        )
        self.assertEqual(CompatLater.shapesMB(path), 2.0)

    def testTheOpenIsDecidedAsOne(self):
        """Two documents that each stay below the limit are above it together."""
        one = self._archive("a.FCStd", {"Pad.Shape.brp": 1 << 20})
        two = self._archive("b.FCStd", {"Pad.Shape.brp": 1 << 20})
        limit = 1.5 * CompatLater.SECONDS_PER_MB
        self.assertFalse(CompatLater.takesTooLong({one: None}, limit))
        self.assertTrue(CompatLater.takesTooLong({one: None, two: None}, limit))

    def testAKnownTimeCounts(self):
        """The time the last check took replaces the estimate, both ways."""
        path = self._archive("a.FCStd", {"Pad.Shape.brp": 1 << 20})
        self.assertTrue(CompatLater.takesTooLong({path: 1000.0}, 300))
        self.assertFalse(CompatLater.takesTooLong({path: 0.5}, 1))

    def testTheLimitsEnds(self):
        """0 never waits for a file with shapes, a negative limit always waits; nothing to check
        is never too long; a file that can't be read is left to the check."""
        path = self._archive("a.FCStd", {"Pad.Shape.brp": 1 << 20})
        self.assertTrue(CompatLater.takesTooLong({path: None}, 0))
        self.assertFalse(CompatLater.takesTooLong({path: 1e9}, -1))
        self.assertFalse(CompatLater.takesTooLong({}, 0))
        broken = self._file("broken.FCStd", data=b"no archive")
        missing = os.path.join(self.dir, "missing.FCStd")
        self.assertEqual(CompatLater.estimate({broken: None, missing: None}), 0.0)

    def testTheFileOnDiskIsTheOldOneUntilASave(self):
        path = self._file("X.FCStd")
        self._file("legacy-before-fork-9.0.0", "X.FCStd")
        self.assertEqual(CompatLater.findOldFile(path, self._sha()), path)

    def testAKeptFileIsFoundByItsBytes(self):
        """After a save: the second copy X.2.FCStd in another release's folder, not the first,
        which holds another version."""
        path = self._file("X.FCStd", data=b"new")
        self._file("legacy-before-fork-9.0.0", "X.FCStd", data=b"older")
        self._file("legacy-before-fork-9.0.0", "LEGACY.txt")
        kept = self._file("legacy-before-release-99", "X.2.FCStd")
        self.assertEqual(CompatLater.findOldFile(path, self._sha()), kept)
        self.assertEqual(CompatLater.findOldFile(path, self._sha(), size=3), kept)
        self.assertIsNone(CompatLater.findOldFile(path, self._sha(), size=4))

    def testAfterASaveAsAndInTheUsersFolder(self):
        """Saved elsewhere: found at the place it was opened, or beside that, or in the fallback."""
        path = self._file("elsewhere", "Y.FCStd", data=b"new")
        original = self._file("X.FCStd")
        self.assertIsNone(CompatLater.findOldFile(path, self._sha()))
        self.assertEqual(CompatLater.findOldFile(path, self._sha(), original=original), original)
        home = os.path.join(self.dir, "home")
        kept = self._file("home", self._sha()[:12], "legacy-before-fork-9.0.0", "X.FCStd")
        self.assertEqual(CompatLater.findOldFile(path, self._sha(), fallback=home), kept)

    def testNotFound(self):
        """No file at the place at all, and none kept."""
        path = os.path.join(self.dir, "gone", "X.FCStd")
        self.assertIsNone(CompatLater.findOldFile(path, self._sha(), original=path))


class OlderResultsTest(unittest.TestCase):
    """The mark lives as long as the results do: in every file written, and not one save less."""

    MARK = (3, "0123abcd:42")

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="olderresults-"))
        self.addCleanup(self._close)

    @staticmethod
    def _close():
        for name in list(App.listDocuments()):
            if name.startswith("OlderResults"):
                App.closeDocument(name)

    def _path(self, name):
        return os.path.join(self.dir, name + ".FCStd")

    def _saved(self, name="OlderResultsModel", mark=MARK):
        doc = App.newDocument(name)
        doc.addObject("Part::Box", "Box")
        doc.recompute()
        if mark:
            App.setOlderResults(doc, *mark)
        doc.saveAs(self._path(name))
        return doc

    @staticmethod
    def _head(path):
        """The attributes of the file's Document element"""
        with zipfile.ZipFile(path) as archive:
            text = archive.read("Document.xml").decode("utf-8")
        return dict(re.findall(r'(\w+)="([^"]*)"', re.search(r"<Document\b[^>]*>", text)[0]))

    def _reopened(self, doc):
        path = doc.FileName
        App.closeDocument(doc.Name)
        return App.openDocument(path)

    def testNoneByDefault(self):
        doc = self._saved(mark=None)
        self.assertIsNone(App.getOlderResults(doc))
        self.assertNotIn("ResultsRelease", self._head(doc.FileName))
        self.assertIsNone(App.getOlderResults(self._reopened(doc)))

    def testKeptByEverySave(self):
        """Saved, opened, saved again, saved elsewhere and copied; ForkRelease stays this
        build's, so that an older release still sees a newer file."""
        doc = self._saved()
        head = self._head(doc.FileName)
        self.assertEqual((int(head["ResultsRelease"]), head["ResultsFile"]), self.MARK)
        self.assertEqual(int(head["ForkRelease"]), App.getForkRelease())
        doc = self._reopened(doc)
        self.assertEqual(App.getOlderResults(doc), self.MARK)
        doc.getObject("Box").Length = 20
        doc.recompute()
        doc.save()
        doc.saveCopy(self._path("OlderResultsCopy"))
        self.assertEqual(self._head(self._path("OlderResultsCopy"))["ResultsRelease"], "3")
        doc.saveAs(self._path("OlderResultsElsewhere"))
        self.assertEqual(App.getOlderResults(self._reopened(doc)), self.MARK)

    def testCleared(self):
        doc = self._saved()
        App.setOlderResults(doc, 0)
        self.assertIsNone(App.getOlderResults(doc))
        doc.save()
        self.assertIsNone(App.getOlderResults(self._reopened(doc)))

    def testPastedObjectsBringTheRelease(self):
        """Without the file, which the target can't be compared with; a target's own mark stays."""
        source = self._saved("OlderResultsSource")
        plain = App.newDocument("OlderResultsPlain")
        plain.copyObject(source.getObject("Box"))
        self.assertEqual(App.getOlderResults(plain), (3, ""))
        marked = App.newDocument("OlderResultsMarked")
        App.setOlderResults(marked, 5, "ffff:1")
        marked.copyObject(source.getObject("Box"))
        self.assertEqual(App.getOlderResults(marked), (5, "ffff:1"))
        self.assertEqual(App.getOlderResults(source), self.MARK)


if __name__ == "__main__":
    unittest.main()
