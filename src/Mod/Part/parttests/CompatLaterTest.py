# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""Tests of CompatLater, plain files, of the older release a document's results come from
(App.setOlderResults), and of the open that leaves a large document as saved: ops#1556 b."""

import hashlib
import os
import re
import tempfile
import time
import unittest
import zipfile

import FreeCAD as App
import Part

import CompatCheck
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
        self.assertFalse(CompatLater.takesTooLong([one], limit))
        self.assertTrue(CompatLater.takesTooLong([one, two], limit))

    def testThisComputersSpeed(self):
        """A document checked here takes as long per MB as it did; the others as long as the checks
        made here tell, which a small document hardly moves and a large one does."""
        path = self._archive("a.FCStd", {"Pad.Shape.brp": 2 << 20})
        start = CompatLater.SECONDS_PER_MB
        speed = {}
        CompatLater.noteCheck(speed, 90.0, {path: 1.0, "other": 2.0})
        self.assertEqual(speed, {path: [1.0, 30.0], "other": [2.0, 60.0]})
        self.assertAlmostEqual(CompatLater.estimate([path], speed), 60.0)
        self.assertLess(CompatLater.secondsPerMB(speed), 2 * start)
        CompatLater.noteCheck(speed, start / 10 * 1000, {"large": 1000.0})
        self.assertLess(CompatLater.secondsPerMB(speed), start / 5)

    def testOnlyTheLastChecksCount(self):
        speed = {}
        for i in range(CompatLater.SPEED_LIMIT + 5):
            CompatLater.noteCheck(speed, 1.0, {str(i): 1.0})
        CompatLater.noteCheck(speed, 0.0, {"no time": 1.0})
        CompatLater.noteCheck(speed, 1.0, {"no shapes": 0.0})
        self.assertEqual(len(speed), CompatLater.SPEED_LIMIT)
        self.assertNotIn("4", speed)
        self.assertIn("5", speed)

    def testTheLimitsEnds(self):
        """0 never waits for a file with shapes, a negative limit always waits; nothing to check
        is never too long; a file that can't be read is left to the check."""
        path = self._archive("a.FCStd", {"Pad.Shape.brp": 1 << 20})
        self.assertTrue(CompatLater.takesTooLong([path], 0))
        self.assertFalse(CompatLater.takesTooLong([path], -1, {path: [1.0, 1e9]}))
        self.assertFalse(CompatLater.takesTooLong([], 0))
        broken = self._file("broken.FCStd", data=b"no archive")
        missing = os.path.join(self.dir, "missing.FCStd")
        self.assertEqual(CompatLater.estimate([broken, missing]), 0.0)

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

    def testKeptWithAnotherFile(self):
        """The set kept in the user's folder is in one named by its first file."""
        path = self._file("X.FCStd", data=b"new")
        kept = self._file("home", "0123456789ab", "legacy-before-fork-9.0.0", "X.FCStd")
        home = os.path.join(self.dir, "home")
        self.assertEqual(CompatLater.findOldFile(path, self._sha(), fallback=home), kept)

    def testWhatACrashLeft(self):
        """Only the folders of comparisons, and none that may still be in use"""
        for name in ("FreeCAD-compare-old", "FreeCAD-compare-new", "FreeCAD-compare-busy", "Mine"):
            self._file(name, "log.txt")
        self._file("FreeCAD-compare-file")
        old = time.time() - (CompatLater.LEFTOVER_HOURS + 1) * 3600
        for parts in (("old", "log.txt"), ("old",), ("busy",)):
            os.utime(os.path.join(self.dir, "FreeCAD-compare-" + parts[0], *parts[1:]), (old, old))
        for name in ("Mine/log.txt", "Mine", "FreeCAD-compare-file"):
            os.utime(os.path.join(self.dir, name), (old, old))
        self.assertEqual(
            CompatLater.leftovers(self.dir), [os.path.join(self.dir, "FreeCAD-compare-old")]
        )

    def testNotFound(self):
        """No file at the place at all, and none kept."""
        path = os.path.join(self.dir, "gone", "X.FCStd")
        self.assertIsNone(CompatLater.findOldFile(path, self._sha(), original=path))


class WatchTest(unittest.TestCase):
    """The end of the mark, counted on stand-ins for the document"""

    class Object:
        def __init__(self, doc, name):
            self.Document, self.Name = doc, name

        def isValid(self):
            return True

    class Document:
        Name = "Doc"
        UndoCount = 5
        RedoCount = 0
        Restoring = False
        Importing = False
        reads = ()

        def getDependentDocuments(self, _sort):
            return [self, *self.reads]

    def setUp(self):
        self.doc = self.Document()
        self.doc.Objects = [self.Object(self.doc, name) for name in ("A", "B")]
        self.mark = (3, "ab:1")
        self.watch = CompatLater.Watch(lambda doc: self.mark, self._put, None)
        self.watch.begin(self.doc)

    def _put(self, doc, release, file=""):
        self.mark = (release, file) if release else None

    def _paste(self, name):
        obj = self.Object(self.doc, name)
        self.doc.Objects.append(obj)
        self.doc.Restoring = self.doc.Importing = True  # both, as Document::importObjects() does
        self.watch.slotCreatedObject(obj)
        self.doc.Restoring = self.doc.Importing = False

    def _recompute(self, *names):
        for obj in self.doc.Objects:
            if obj.Name in names:
                self.watch.slotRecomputedObject(obj)
        self.watch.slotRecomputedDocument(self.doc)

    def testAPastedObjectCounts(self):
        """Pasted with the shape it had: the mark waits for it too"""
        self._paste("C")
        self._recompute("A", "B")
        self.assertEqual(self.mark, (3, "ab:1"))
        self._recompute("C")
        self.assertIsNone(self.mark)

    def testPastedAfterTheEnd(self):
        """The paste brings a mark of its own, which only a recompute of the pasted object ends"""
        self._recompute("A", "B")
        self.assertIsNone(self.mark)
        self._paste("C")
        self.mark = (3, "")
        self._recompute("A")
        self.assertEqual(self.mark, (3, ""))
        self._recompute("A", "B", "C")
        self.assertIsNone(self.mark)

    def testAPasteAfterTheEndKeepsTheFile(self):
        """The file the document came from is still known, also once the pasted one is recomputed"""
        self._recompute("A", "B")
        ended = self.watch.ended[self.doc.Name]
        self.assertTrue(ended[1])
        self._paste("C")
        self.mark = (3, "")
        self._recompute("A")
        self.assertEqual(self.watch.ended[self.doc.Name], ended)
        self._recompute("A", "B", "C")
        self.assertIsNone(self.mark)
        self.assertEqual(self.watch.ended[self.doc.Name], ended)

    def testAnUndoKeepsThePastedOnesMark(self):
        """The older file's results are this build's; the pasted object still has older ones"""
        self._recompute("A", "B")
        self._paste("C")
        self.mark = (3, "")
        self._recompute("A")
        self.watch.slotUndoDocument(self.doc)
        self.assertEqual(self.mark, (3, "ab:1"))
        self.watch.endAsCompared(self.doc)
        self.assertEqual(self.mark, (3, ""))
        self._recompute("C")
        self.assertIsNone(self.mark)

    def testAnUndoneDeletionIsNoPaste(self):
        """The object comes back as a new one, before the undo is told"""
        self._recompute("A", "B")
        self.watch.slotCreatedObject(self.doc.Objects[1])
        self._undo()
        self.assertEqual(self.mark, (3, "ab:1"))
        self.watch.endAsCompared(self.doc)
        self.assertIsNone(self.mark)

    def _undo(self, *names):
        """As App::Document::undo(): one more step to redo, the objects it changed are recomputed,
        and only then it is told"""
        self.doc.UndoCount -= 1
        self.doc.RedoCount += 1
        if names:
            self._recompute(*names)
        self.watch.slotUndoDocument(self.doc)

    def testAnUndoThatRecomputesEverything(self):
        """It shows this build's results, as before it: no mark, also after a second one"""
        self._recompute("A", "B")
        self._undo("A", "B")
        self.assertIsNone(self.mark)
        self._undo("A", "B")
        self.assertIsNone(self.mark)
        self._undo()  # brings the shapes back as they were
        self.assertEqual(self.mark, (3, "ab:1"))

    def testAnUndoThatRecomputesAPart(self):
        """The rest can show older results again: only that is waited for"""
        self._recompute("A", "B")
        self._undo("A")
        self.assertEqual(self.mark, (3, "ab:1"))
        self._recompute("B")
        self.assertIsNone(self.mark)

    def testARecomputeBeforeTheUndoIsNotIts(self):
        """Nor one before a redo, when there were as many steps to redo"""
        self._undo("A", "B")
        self.doc.RedoCount = 0
        self.watch.slotRedoDocument(self.doc)
        self._recompute("A", "B")
        self._undo()
        self.assertEqual(self.mark, (3, "ab:1"))

    def testAStepMadeBetweenTwoUndos(self):
        """B recomputed in a step that is open while there is still one to redo: the undo of that
        step, which doesn't recompute it (held back during a sketch's edit), shows the older B"""
        self._undo()
        self._recompute("B")
        self.watch.slotCommitTransaction(self.doc)
        self.doc.RedoCount = 0
        self._undo()
        self._recompute("A")
        self.assertEqual(self.mark, (3, "ab:1"))
        self._recompute("B")
        self.assertIsNone(self.mark)

    def testAnUndoAfterTheRedosWereDropped(self):
        """A recompute of everything drops them without a word, and the next undo makes as many
        again: it was not in that one that the objects were recomputed"""
        self._undo()
        self._recompute("A", "B")
        self.assertIsNone(self.mark)
        self.doc.RedoCount = 0
        self._undo()
        self.assertEqual(self.mark, (3, "ab:1"))

    def testAnUndoThatFailsToRecompute(self):
        """B fails at its second run in the undo: nobody knows what it shows"""
        self._recompute("A", "B")
        self.doc.RedoCount += 1
        self._recompute("A", "B")
        self._patchInvalid(self.doc.Objects[1])
        self._recompute("B")
        self.watch.slotUndoDocument(self.doc)
        self.assertEqual(self.mark, (3, "ab:1"))

    @staticmethod
    def _patchInvalid(obj):
        obj.isValid = lambda: False

    def testAnUndoOfSeveralSteps(self):
        """Each is told, and the model is computed once, before the last is told"""
        self._recompute("A", "B")
        self._undo()
        self.assertEqual(self.mark, (3, "ab:1"))
        self._undo("A", "B")
        self.assertIsNone(self.mark)

    def testAnUndoReadingAnOlderDocument(self):
        """Computed anew, but from a document that shows older results again"""
        self._recompute("A", "B")
        other = self.Document()
        other.Name = "Other"
        self.doc.reads = (other,)
        mine, self.watch.get = self.watch.get, lambda doc: (3, "cd:1") if doc is other else mine(doc)
        self._undo("A", "B")
        self.assertEqual(self.mark, (3, "ab:1"))

    def testReadAgainIsNoPaste(self):
        """A Revert after every object was deleted, with and without a recompute of nothing"""
        for recomputed in (False, True):
            with self.subTest(recomputed=recomputed):
                self.setUp()
                objects, self.doc.Objects = self.doc.Objects, []
                if recomputed:
                    self._recompute()
                    self.assertIsNone(self.mark)
                self.doc.Restoring = True
                self.doc.Objects = objects
                for obj in objects:
                    self.watch.slotCreatedObject(obj)
                self.doc.Restoring = False
                self.mark = (3, "ab:1")
                self._recompute("A")
                self.assertEqual(self.mark, (3, "ab:1"))
                self.watch.endAsCompared(self.doc)
                self.assertIsNone(self.mark)

    def testAnUndoBeyondThePaste(self):
        """The paste undone, then the recompute: the older file is known again, and nothing else is left"""
        self._recompute("A", "B")
        self._paste("C")
        self.mark = (3, "")
        self.doc.Objects.pop()
        self.watch.slotUndoDocument(self.doc)
        self.watch.slotUndoDocument(self.doc)
        self.assertEqual(self.mark, (3, "ab:1"))
        self.watch.endAsCompared(self.doc)
        self.assertIsNone(self.mark)

    def testComparedWithoutThePastedOne(self):
        """The older file has the same results; what was pasted since is not in it"""
        self._paste("C")
        self.watch.endAsCompared(self.doc)
        self.assertEqual(self.mark, (3, ""))
        self._recompute("C")
        self.assertIsNone(self.mark)

    def testCompared(self):
        self._paste("C")
        self._recompute("C")
        self.watch.endAsCompared(self.doc)
        self.assertIsNone(self.mark)


class OlderResultsTest(unittest.TestCase):
    """The mark lives as long as the results do: in every file written, and not one save less."""

    MARK = (3, "0123abcd:42")

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="olderresults-"))
        self.addCleanup(self._close)
        # Without the check, which ends the mark of a model recomputed as a whole
        before = os.environ.get("FREECAD_COMPAT_CHECK")
        os.environ["FREECAD_COMPAT_CHECK"] = "0"
        self.addCleanup(
            lambda: os.environ.pop("FREECAD_COMPAT_CHECK")
            if before is None
            else os.environ.update(FREECAD_COMPAT_CHECK=before)
        )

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


PART_PARAMS = "User parameter:BaseApp/Preferences/Mod/Part/General"
RELEASE = re.compile(r'(<Document\b[^>]*\bForkRelease=")(\d+)(")')


class OpenAsSavedTest(unittest.TestCase):
    """The limit for the check at the open at 0 stands for a large document. The stand-in for a
    change of results: the box is 1 longer when the check recomputes it, which must not happen."""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="openassaved-"))
        cache = os.path.join(self.dir, "cache", "cache.json")
        self._patch(CompatCheck, "cachePath", lambda: cache)
        self._patch(CompatCheck, "beforeRecompute", self._change)
        self._patch(CompatCheck, "_tried", set())
        self._env = os.environ.pop("FREECAD_COMPAT_CHECK", None)
        self.addCleanup(self._restore)
        self._limit(0)

    def _patch(self, owner, name, value):
        self.addCleanup(setattr, owner, name, getattr(owner, name))
        setattr(owner, name, value)

    @staticmethod
    def _change(doc):
        doc.getObject("Box").Length = 11

    def _restore(self):
        if self._env is not None:
            os.environ["FREECAD_COMPAT_CHECK"] = self._env
        App.ParamGet(PART_PARAMS).RemInt("CheckAtOpenSeconds")
        for name in list(App.listDocuments()):
            if name.startswith("OpenAsSaved"):
                App.closeDocument(name)

    @staticmethod
    def _limit(seconds):
        App.ParamGet(PART_PARAMS).SetInt("CheckAtOpenSeconds", seconds)

    def _saved(self, name="OpenAsSavedModel", length=10, change=None):
        """A box of 10 saved by the release before this one. `length`: what this release computes
        instead of the shape the file holds"""
        doc = App.newDocument(name)
        box = doc.addObject("Part::Box", "Box")
        if change:
            change(doc)
        doc.recompute()
        if length != 10:
            box.Length = length
            box.Shape = Part.makeBox(10, 10, 10)
        for obj in doc.Objects:
            obj.purgeTouched()
        path = os.path.join(self.dir, name + ".FCStd")
        doc.saveAs(path)
        App.closeDocument(name)
        self._older(path)
        return path

    @staticmethod
    def _older(path):
        """The file says that the release before this one saved it"""
        release = App.getForkRelease() - 1
        temp = path + ".tmp"
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(temp, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "Document.xml":
                    text = RELEASE.sub(rf"\g<1>{release}\g<3>", data.decode("utf-8"), count=1)
                    data = text.encode("utf-8")
                target.writestr(item, data)
        os.replace(temp, path)

    @staticmethod
    def _open(path):
        CompatCheck.reports.clear()
        doc = App.openDocument(path)
        return doc, CompatCheck.reports.get(doc.Name, {})

    @staticmethod
    def _bytes(path):
        with open(path, "rb") as fh:
            return fh.read()

    def _kept(self):
        folder = os.path.join(self.dir, f"legacy-before-{CompatCheck._folderTag()}")
        if not os.path.isdir(folder):
            return []
        return [os.path.join(folder, n) for n in sorted(os.listdir(folder)) if n != "LEGACY.txt"]

    def testShownAsSavedWithOneLine(self):
        """Nothing is recomputed or touched, one line says so, and the document tells whose
        results it holds: the file on disk."""
        path = self._saved()
        doc, report = self._open(path)
        self.assertEqual(doc.getObject("Box").Length.Value, 10)
        self.assertNotIn("Touched", doc.getObject("Box").State)
        self.assertEqual(report["verdict"], "not compared")
        self.assertEqual(len(report["lines"]), 1)
        release, file = App.getOlderResults(doc)
        self.assertEqual(release, App.getForkRelease() - 1)
        sha256, size = file.split(":")
        self.assertEqual(CompatLater.findOldFile(path, sha256, int(size)), path)
        self.assertEqual(self._kept(), [])

    def testCheckedBelowTheLimit(self):
        """A limit the small model stays below, and one that always waits: today's check"""
        for limit in (300, -1):
            with self.subTest(limit=limit):
                self._limit(limit)
                doc, report = self._open(self._saved(f"OpenAsSavedSmall{abs(limit)}"))
                self.assertEqual(report["verdict"], "differ")
                self.assertIsNone(App.getOlderResults(doc))

    def testTheFirstSaveKeepsTheOldFile(self):
        """Edited and saved twice: one kept copy, the old file byte for byte, found again by what
        the saved file says."""
        path = self._saved(change=lambda doc: doc.addObject("Part::Box", "Second"))
        old = self._bytes(path)
        doc, _report = self._open(path)
        mark = App.getOlderResults(doc)
        doc.getObject("Box").Width = 7
        doc.recompute()
        doc.save()
        doc.save()
        kept = self._kept()
        self.assertEqual(len(kept), 1)
        self.assertEqual(self._bytes(kept[0]), old)
        self.assertEqual(App.getOlderResults(doc), mark)
        sha256, size = mark[1].split(":")
        self.assertEqual(CompatLater.findOldFile(path, sha256, int(size)), kept[0])

    def testALaterReleaseTakesItForAnOlderFile(self):
        """Saved by this build without a comparison, opened by the next one: this build's edits are
        in that file, so it is the one to compare, not the first release's. Checked in full where
        the limit allows it, else shown as saved with a mark that names it."""
        path = self._saved()
        doc, _report = self._open(path)
        mark = App.getOlderResults(doc)
        doc.save()
        App.closeDocument(doc.Name)
        data = self._bytes(path)
        real = App.getForkRelease
        self._patch(App, "getForkRelease", lambda *d: real(*d) if d else real() + 1)
        for limit in (-1, 0):
            with self.subTest(limit=limit):
                self._limit(limit)
                cache = os.path.join(self.dir, f"cache{limit}", "cache.json")
                self._patch(CompatCheck, "cachePath", lambda cache=cache: cache)
                doc, report = self._open(path)
                if limit:
                    self.assertEqual(report["verdict"], "differ")
                    self.assertIsNone(App.getOlderResults(doc))
                else:
                    self.assertEqual(report["verdict"], "not compared")
                    now = (real(), f"{hashlib.sha256(data).hexdigest()}:{len(data)}")
                    self.assertEqual(App.getOlderResults(doc), now)
                    self.assertNotEqual(now, mark)
                App.closeDocument(doc.Name)

    def testARevertBringsTheMarkBack(self):
        """Also after a recompute of everything had ended it"""
        doc, _report = self._open(self._saved())
        mark = App.getOlderResults(doc)
        doc.getObject("Box").Length = 15
        doc.recompute()
        self.assertIsNone(App.getOlderResults(doc))
        doc.restore()
        self.assertEqual(doc.getObject("Box").Length.Value, 10)
        self.assertEqual(App.getOlderResults(doc), mark)
        doc.getObject("Box").Length = 15
        doc.save()
        doc.restore()  # this build's file by now, with the mark in it
        self.assertEqual(App.getOlderResults(doc), mark)

    def testAnUndoThatComputesEverythingAnew(self):
        """As in the window, where an undo regenerates the model (ops#640) before it is told: the
        document shows this build's results, so nothing says that they are older ones"""
        for regenerated in (True, False):
            with self.subTest(regenerated=regenerated):
                doc, _report = self._open(self._saved(f"OpenAsSavedUndo{regenerated:d}", length=12))
                mark = App.getOlderResults(doc)
                box = doc.getObject("Box")
                doc.UndoMode = 1
                doc.RegenerateOnCommit = regenerated
                doc.openTransaction("Width")
                box.Width = 7
                doc.recompute()
                doc.commitTransaction()
                self.assertIsNone(App.getOlderResults(doc))
                doc.undo()
                self.assertEqual(box.Width.Value, 10)
                shown = box.Shape.BoundBox.XLength
                self.assertAlmostEqual(shown, 12 if regenerated else 10)
                self.assertEqual(App.getOlderResults(doc), None if regenerated else mark)

    def testAPastedObjectOfAnOlderReleaseKeepsAMark(self):
        """The file is found the same, which says nothing of what was pasted"""
        source, _report = self._open(self._saved("OpenAsSavedSource"))
        doc, _report = self._open(self._saved())
        release, _file = App.getOlderResults(doc)
        doc.copyObject(source.getObject("Box"))
        App.closeDocument(source.Name)
        App.setActiveDocument(doc.Name)
        self.assertEqual(self._compare(), [])
        self.assertEqual(App.getOlderResults(doc), (release, ""))

    def testARevertAfterEverythingWasDeleted(self):
        """The objects read again are the file's: found the same, they end the mark"""
        for recomputed in (False, True):
            with self.subTest(recomputed=recomputed):
                doc, _report = self._open(self._saved(f"OpenAsSavedGone{recomputed:d}"))
                mark = App.getOlderResults(doc)
                doc.removeObject("Box")
                if recomputed:
                    doc.recompute()
                doc.restore()
                self.assertEqual(App.getOlderResults(doc), mark)
                self.assertEqual(self._compare(), [])
                self.assertIsNone(App.getOlderResults(doc))

    def testNamesThatNeedTheUpdateGetTheCheck(self):
        """Such a document is recomputed at the open anyway"""
        self._patch(CompatCheck, "_staleNames", lambda doc: True)
        doc, report = self._open(self._saved())
        self.assertEqual(report["verdict"], "differ")
        self.assertIsNone(App.getOlderResults(doc))

    def testAKnownVerdictIsUsed(self):
        """A file this release has checked is not marked, however large it is"""
        self._limit(-1)
        self._patch(CompatCheck, "beforeRecompute", None)
        path = self._saved()
        doc, report = self._open(path)
        self.assertEqual(report["verdict"], "same")
        App.closeDocument(doc.Name)
        self._limit(0)
        doc, report = self._open(path)
        self.assertIsNone(App.getOlderResults(doc))
        self.assertNotEqual(report.get("verdict"), "not compared")

    # -- the comparison in a second process (a real FreeCADCmd: seconds each)

    def _compare(self, asked=True, meanwhile=None):
        """Runs it to its end; the names of the documents that differ"""
        comparison, answers = CompatCheck.compareLater(asked)
        self.assertIsNotNone(comparison, answers)
        self.addCleanup(comparison.stop)
        if meanwhile:
            meanwhile()
        end = time.monotonic() + 300  # the second process has a low priority: a busy computer
        documents = comparison.poll()
        while documents is None and time.monotonic() < end:
            time.sleep(0.1)
            documents = comparison.poll()
        self.assertIsNotNone(documents, "no end")
        differ, missed = CompatCheck.adopt(documents)
        self.assertEqual(missed, {})
        return differ

    def testADifferenceIsFound(self):
        """The document stays as it is; the report names the box, the old file is kept, and the
        next open tells it in one line, without another comparison."""
        path = self._saved(length=12)
        old = self._bytes(path)
        doc, _report = self._open(path)
        self.assertEqual(self._compare(), [doc.Name])
        report = CompatCheck.reports[doc.Name]
        self.assertEqual((report["verdict"], list(report["objects"])), ("differ", ["Box"]))
        self.assertTrue(report["later"])
        self.assertEqual(doc.getObject("Box").Shape.BoundBox.XLength, 10)
        self.assertEqual(self._kept(), [report["copy"]])
        self.assertEqual(self._bytes(report["copy"]), old)
        self.assertIsNotNone(App.getOlderResults(doc))
        self.assertEqual(CompatCheck.compareLater(), (None, {}))
        App.closeDocument(doc.Name)
        doc, report = self._open(path)
        self.assertEqual((report["verdict"], len(report["lines"])), ("differ, warned before", 1))
        self.assertEqual(doc.getObject("Box").Shape.BoundBox.XLength, 10)

    def testTheSameResultsEndTheMark(self):
        """Nothing is said, no copy is made, and the file opens unmarked"""
        path = self._saved()
        doc, _report = self._open(path)
        self.assertEqual(self._compare(), [])
        self.assertIsNone(App.getOlderResults(doc))
        doc.save()
        self.assertEqual(self._kept(), [])
        App.closeDocument(doc.Name)
        doc, _report = self._open(path)
        self.assertIsNone(App.getOlderResults(doc))

    def testTheOldFileIsComparedNotTheDocument(self):
        """Edited, recomputed and saved before: the document holds the new result by now, and
        comparing it would say "same"."""
        path = self._saved(length=12)
        doc, _report = self._open(path)
        doc.getObject("Box").Width = 7
        doc.getObject("Box").recompute()
        doc.addObject("Part::Box", "Other")
        doc.save()
        self.assertIsNotNone(App.getOlderResults(doc))
        App.closeDocument(doc.Name)
        doc, report = self._open(path)
        self.assertEqual(report["verdict"], "not compared")
        self.assertEqual(self._compare(), [doc.Name])
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(list(report["objects"]), ["Box"])
        self.assertEqual(self._kept(), [report["copy"]])
        App.closeDocument(doc.Name)
        doc, report = self._open(path)  # the saved file: known by the older one's bytes
        self.assertEqual(report["verdict"], "differ, warned before")

    def testRecomputedMeanwhile(self):
        """The mark is gone by the end: a difference is reported, the old file kept"""
        path = self._saved(length=12)
        old = self._bytes(path)
        doc, _report = self._open(path)

        def recompute():
            doc.getObject("Box").touch()
            doc.recompute()
            self.assertIsNone(App.getOlderResults(doc))

        self.assertEqual(self._compare(meanwhile=recompute), [doc.Name])
        report = CompatCheck.reports[doc.Name]
        self.assertTrue(report["recomputed"])
        self.assertEqual(list(report["objects"]), ["Box"])
        self.assertEqual(self._bytes(report["copy"]), old)
        self.assertIsNone(App.getOlderResults(doc), "it shows this build's results")

    def testTheSameResultsAfterARecompute(self):
        """An undo doesn't bring the mark back: these were this build's results all along"""
        doc, _report = self._open(self._saved())
        doc.UndoMode = 1

        def recompute():
            doc.openTransaction("All")
            doc.getObject("Box").Length = 15
            doc.recompute()
            doc.commitTransaction()

        self.assertEqual(self._compare(meanwhile=recompute), [])
        self.assertIsNone(App.getOlderResults(doc))
        doc.undo()
        self.assertEqual(doc.getObject("Box").Length.Value, 10)
        self.assertIsNone(App.getOlderResults(doc))

    def testADifferenceNobodySawIsComparedAgain(self):
        """Its document was closed: the next open may not say that the user was warned"""
        path = self._saved(length=12)
        doc, _report = self._open(path)
        self.assertEqual(self._compare(meanwhile=lambda: App.closeDocument(doc.Name)), [])
        doc, report = self._open(path)
        self.assertEqual(report["verdict"], "not compared")
        self.assertEqual(CompatCheck.waitingToCompare(), [doc.Name])

    def testComparedOnceWithAPastedObject(self):
        """The paste after a recompute of everything brings a mark without a file: the older file is
        the one that waits, and it is compared once"""
        self._patch(CompatLater, "freeMemoryGB", lambda: 64.0)
        doc, _report = self._open(self._saved(length=12))
        doc.getObject("Box").touch()
        doc.recompute()
        App.setOlderResults(doc, 3, "")
        self.assertEqual(CompatCheck.waitingToCompare(), [doc.Name])
        self.assertEqual(self._compare(asked=False), [doc.Name])
        self.assertIsNotNone(CompatCheck.heldFile(doc))
        self.assertEqual(CompatCheck.waitingToCompare(), [])
        self.assertEqual(CompatCheck.compareLater(), (None, {}))

    def testAnOddMarkIsNoFailure(self):
        """The attribute is text in a file: anything can be in it"""
        doc, _report = self._open(self._saved())
        App.setOlderResults(doc, 3, "without a size")
        comparison, answers = CompatCheck.compareLater()
        self.assertIsNone(comparison)
        self.assertIsNotNone(answers[doc.Name])

    def testALinkThatLeavesTheCopies(self):
        """An absolute path leads the second process to the file itself, which can have been saved
        since: no comparison then"""
        path = self._pair()
        temp = path + ".tmp"
        found = []

        def absolute(match):
            found.append(match[0])
            return f'file="{self.dir.replace(os.sep, "/")}/OpenAsSavedPart.FCStd"'

        with zipfile.ZipFile(path) as source, zipfile.ZipFile(temp, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if item.filename == "Document.xml":
                    text = data.decode("utf-8")
                    data = re.sub(r'file="[^"]*OpenAsSavedPart.FCStd"', absolute, text).encode("utf-8")
                target.writestr(item, data)
        os.replace(temp, path)
        self.assertTrue(found)
        App.openDocument(path)
        with self.assertRaisesRegex(OSError, "OpenAsSavedPart.FCStd.*the file itself"):
            self._compare()

    def _pair(self):
        """A part and the document that links to it, in folders of their own; the latter's path"""
        part = self._saved("OpenAsSavedPart", length=12)
        doc = App.openDocument(part)
        top = App.newDocument("OpenAsSavedTop")
        path = os.path.join(self.dir, "top", "OpenAsSavedTop.FCStd")
        os.makedirs(os.path.dirname(path))
        top.saveAs(path)
        link = top.addObject("App::Link", "Link")
        link.LinkedObject = doc.getObject("Box")
        cut = top.addObject("Part::Offset", "Offset")
        cut.Source = link
        cut.Value = 1
        top.recompute()
        for obj in top.Objects:
            obj.purgeTouched()
        top.save()
        for name in (top.Name, doc.Name):
            App.closeDocument(name)
        self._older(path)
        CompatCheck.reports.clear()
        CompatCheck._tried.clear()
        return path

    def testADocumentAndTheOneItReads(self):
        """Opened together: compared together, the link holds among the copies"""
        top = App.openDocument(self._pair())
        self.assertEqual(len([d for d in App.listDocuments().values() if App.getOlderResults(d)]), 2)
        self.assertEqual(sorted(self._compare()), ["OpenAsSavedPart", "OpenAsSavedTop"])
        self.assertIn("Offset", CompatCheck.reports[top.Name]["objects"])

    def testComparedInPartOrNotAtAll(self):
        """Said with the reason: no word would mean the same results"""
        path = self._saved()
        doc, _report = self._open(path)
        mark = App.getOlderResults(doc)
        found = {"place": doc.FileName, "sha256": mark[1].split(":")[0]}
        self.assertEqual(CompatCheck.adopt([found])[0], [])
        self.assertIn("could not check it", CompatCheck.adopt([found])[1][doc.Name])
        found["entry"] = {"release": App.getForkRelease(), "verdict": CompatCheck.SAME_IN_PART}
        differ, missed = CompatCheck.adopt([found])
        self.assertEqual(differ, [])
        self.assertIn("only a part", missed[doc.Name])
        self.assertEqual(App.getOlderResults(doc), mark)
        App.closeDocument(doc.Name)
        _doc, report = self._open(path)
        self.assertEqual(report["verdict"], "not compared")
        self.assertIn("only a part", report["lines"][0])

    def _started(self, asked):
        """The files a comparison would be started for, and its environment; none is started"""
        started = []

        class Recorded(CompatLater.Comparison):
            def start(self):
                started.extend(os.path.basename(entry["place"]) for entry in self.files)

        self._patch(CompatLater, "Comparison", Recorded)
        CompatCheck.compareLater(asked)
        return sorted(started)

    def testAskedForTheActiveDocument(self):
        """The other one can be too large for this computer"""
        self._patch(CompatLater, "freeMemoryGB", lambda: 64.0)
        paths = [self._saved(f"OpenAsSaved{n}") for n in ("One", "Two")]
        docs = [App.openDocument(path) for path in paths]
        App.setActiveDocument(docs[0].Name)
        self.assertEqual(self._started(asked=True), ["OpenAsSavedOne.FCStd"])
        self.assertEqual(self._started(asked=False), ["OpenAsSavedTwo.FCStd"])

    def testTheUsersOwnSettingsAreNotTheChilds(self):
        """These two name folders that come before the home the second process is given"""
        seen = []

        class Seen:
            def __init__(self, command, env, log):
                seen.append(env)

            def stop(self):
                pass

        self._patch(CompatLater, "_EndsWithUs", Seen)
        self._patch(CompatLater, "discard", lambda folder: None)
        for name in ("FREECAD_USER_DATA", "FREECAD_USER_TEMP"):
            self._patch_env(name, self.dir)
        self._open(self._saved())
        comparison, _answers = CompatCheck.compareLater(asked=True)
        comparison._thread.join(60)
        self.assertIsNone(comparison.error)
        self.assertNotIn("FREECAD_USER_DATA", seen[0])
        self.assertNotIn("FREECAD_USER_TEMP", seen[0])
        self.assertTrue(seen[0]["FREECAD_USER_HOME"].startswith(comparison.folder))
        comparison.stop()

    def _patch_env(self, name, value):
        before = os.environ.get(name)
        os.environ[name] = value
        self.addCleanup(
            lambda: os.environ.pop(name) if before is None else os.environ.update({name: before})
        )

    def testNoSpaceForTheCopies(self):
        doc, _report = self._open(self._saved())
        self._patch(
            CompatLater.shutil, "disk_usage", lambda path: type("Usage", (), {"free": 1 << 20})
        )
        comparison, answers = CompatCheck.compareLater(asked=True)
        self.assertIsNone(comparison)
        self.assertIn("too little space", answers[doc.Name])

    def testTheOldFileIsGone(self):
        path = self._saved()
        doc, _report = self._open(path)
        self._patch(CompatCheck, "_oldFile", lambda doc, file=None: None)
        comparison, answers = CompatCheck.compareLater(asked=True)
        self.assertIsNone(comparison)
        self.assertIn("was not found", answers[doc.Name])

    def testOnlyWithEnoughMemoryByItself(self):
        path = self._saved()
        doc, _report = self._open(path)
        self._patch(CompatLater, "freeMemoryGB", lambda: 5.0)
        comparison, answers = CompatCheck.compareLater()
        self.assertIsNone(comparison)
        self.assertIn("6 GB", answers[doc.Name])
        self.assertEqual(CompatCheck.compareLater(), (None, {}))  # once a session
        self.assertEqual(self._compare(asked=True), [])

    def testStopped(self):
        """The process ends, and its folder goes with it"""
        path = self._saved()
        self._open(path)
        removed = []
        self._patch(CompatLater, "discard", removed.append)
        comparison, _answers = CompatCheck.compareLater(asked=True)
        folder = comparison.folder
        while comparison.running is None and comparison.error is None:
            time.sleep(0.05)
        process = comparison.running.process
        self.assertIsNone(process.poll())
        comparison.stop()
        self.assertIsNotNone(process.poll())
        self.assertEqual(removed, [folder])

    def testMemoryIsKnown(self):
        self.assertGreater(CompatLater.freeMemoryGB(), 0.1)

    # -- how long the mark lives

    def testAFullRecomputeEndsTheMark(self):
        """Not a part of it, and an undo brings the older results and the mark back"""
        path = self._saved(change=lambda doc: doc.addObject("Part::Box", "Second"))
        doc, _report = self._open(path)
        doc.UndoMode = 1
        mark = App.getOlderResults(doc)
        doc.openTransaction("All")
        doc.getObject("Box").Length = 15
        doc.recompute()
        self.assertEqual(App.getOlderResults(doc), mark)
        doc.getObject("Second").touch()
        doc.recompute()
        self.assertIsNone(App.getOlderResults(doc))
        doc.commitTransaction()
        doc.undo()
        self.assertEqual(App.getOlderResults(doc), mark)

    def testSavedElsewhereTheOldFileGoesAlong(self):
        """Found there even when the first folder is gone; a copy written elsewhere brings none"""
        path = self._saved()
        old = self._bytes(path)
        doc, _report = self._open(path)
        elsewhere = os.path.join(self.dir, "elsewhere")
        copies = os.path.join(self.dir, "copies")
        for folder in (elsewhere, copies):
            os.makedirs(folder)
        doc.saveCopy(os.path.join(copies, "Copy.FCStd"))
        self.assertEqual(os.listdir(copies), ["Copy.FCStd"])
        target = os.path.join(elsewhere, "New.FCStd")
        doc.saveAs(target)
        doc.save()
        sha256, size = App.getOlderResults(doc)[1].split(":")
        found = CompatLater.findOldFile(target, sha256, int(size))
        self.assertEqual(self._bytes(found), old)
        self.assertEqual(sorted(os.listdir(os.path.dirname(found))), ["LEGACY.txt", "OpenAsSavedModel.FCStd"])


if __name__ == "__main__":
    unittest.main()
