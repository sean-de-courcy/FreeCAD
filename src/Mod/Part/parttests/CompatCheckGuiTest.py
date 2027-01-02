# SPDX-License-Identifier: LGPL-2.1-or-later

"""The GUI side of the upgrade check at the open (ops#323 PR E2, ops repo
`notes/upgrade-check-e2.md`): the dialog for a file that computes differently, "Reopen as saved",
and the save prompts of a `LegacyCopy` and a `NoLegacyCopy` document. The model and the stand-in
result change are CompatCheckTest's (designed geometry: a box cut by a cylinder, filleted; the
cylinder made higher between the snapshot and the recompute)."""

import contextlib
import os
import re
import shutil
import tempfile
import time
import unittest
import zipfile
from unittest import mock

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtWidgets
from PySide6 import QtTest

import CompatCheck
import CompatCheckGui
import CompatRecord
from parttests import CompatCheckTest as compatTests
from parttests import ForkReleaseGuiTest as forkReleaseGuiTests

_waitWritable = forkReleaseGuiTests._waitWritable


def _readBytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def _blockCopies(test, path):
    """Makes both legacy copies of `path` fail: a file where the folder beside it would go, and one
    where the user-folder fallback would go."""
    with open(compatTests.CompatCheckTest._legacyFolder(path), "w") as fh:
        fh.write("in the way\n")
    userLegacy = os.path.join(App.getUserAppDataDir(), "CompatCheck", "legacy")
    os.makedirs(userLegacy, exist_ok=True)
    blocker = os.path.join(userLegacy, CompatCheck.fileKey(path)["sha256"][:12])
    test.assertFalse(os.path.exists(blocker))
    with open(blocker, "w") as fh:
        fh.write("in the way\n")
    test.addCleanup(os.remove, blocker)


class SlowCopy:
    """A Part::FeaturePython with its Source's shape, 40 ms late"""

    ran = 0

    def __init__(self, obj):
        obj.addProperty("App::PropertyLink", "Source")
        obj.Proxy = self

    def execute(self, obj):
        time.sleep(0.04)
        SlowCopy.ran += 1
        obj.Shape = obj.Source.Shape.copy()

    def dumps(self):
        return None

    def loads(self, state):
        return None


class MadeFace(SlowCopy):
    """A Part::FeaturePython whose face Part makes from a wire, as a Pad's, with its own progress"""

    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        obj.Shape = Part.makeFace(Part.makePlane(2, 1).OuterWire, "Part::FaceMakerSimple")


class EscAndFail(SlowCopy):
    """A Part::FeaturePython that fails, as a geometry call does that Esc stops; the third one run
    gets the Esc"""

    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        SlowCopy.ran += 1
        if SlowCopy.ran == 3:
            window = Gui.getMainWindow().windowHandle()
            QtTest.QTest.keyClick(window, QtCore.Qt.Key_Escape)
        raise RuntimeError("stopped, in the test's words")


class CompatCheckGuiTest(unittest.TestCase):
    # The model and the modal-box answerer of the App and newer-file tests
    _saved = compatTests.CompatCheckTest._saved
    _savedPlates = compatTests.CompatCheckTest._savedPlates
    _change = compatTests.CompatCheckTest._change
    answering = forkReleaseGuiTests.ForkReleaseGuiTest.answering

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="compatcheckgui-"))
        self.cache = os.path.join(self.dir, "cache", "cache.json")
        self._cachePath = CompatCheck.cachePath
        CompatCheck.cachePath = lambda: self.cache
        self._env = os.environ.pop("FREECAD_COMPAT_CHECK", None)
        self._suppress = App.ConfigGet("SuppressRecomputeRequiredDialog")
        App.ConfigSet("SuppressRecomputeRequiredDialog", "")
        CompatCheck.reports.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        CompatCheck.cachePath = self._cachePath
        CompatCheck.beforeRecompute = None
        App.ConfigSet("SuppressRecomputeRequiredDialog", self._suppress)
        if self._env is not None:
            os.environ["FREECAD_COMPAT_CHECK"] = self._env
        for name in list(App.listDocuments()):
            if name.startswith("CompatCheck"):
                App.closeDocument(name)
        CompatCheck.reports.clear()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _standIn(self):
        """The stand-in result change at every check until the test ends: the tool 1.5 high."""
        CompatCheck.beforeRecompute = lambda doc: setattr(doc.getObject("Tool"), "Height", 1.5)

    def _loaded(self, path, *answers):
        """Opens `path` as the GUI does (File > Open), answering its modal boxes with `answers`.
        Returns the document and the boxes seen."""
        with self.answering(*answers) as seen:
            Gui.loadFile(path)
        for doc in App.listDocuments().values():
            if doc.FileName and os.path.realpath(doc.FileName) == os.path.realpath(path):
                return doc, seen
        self.fail("not open: " + path)

    # -- a check stopped with Esc (ops#1517) ---------------------------------------------------

    def _slowDocument(self, name, count=50):
        """A chain of `count` slow copies of a box"""
        doc = App.newDocument(name)
        last = doc.addObject("Part::Box", "Box")
        for i in range(count):
            copy = doc.addObject("Part::FeaturePython", f"Copy{i}")
            SlowCopy(copy)
            copy.Source = last
            last = copy
        doc.recompute()
        return doc

    @contextlib.contextmanager
    def _escAt(self, count):
        """Esc, a key sent to the window, once `count` slow copies ran"""
        window = Gui.getMainWindow()
        timer = QtCore.QTimer()
        sent = []
        SlowCopy.ran = 0

        def press():
            if not sent and SlowCopy.ran >= count:
                sent.append(SlowCopy.ran)
                QtTest.QTest.keyClick(window.windowHandle(), QtCore.Qt.Key_Escape)

        timer.timeout.connect(press)
        timer.start(10)
        try:
            yield sent
        finally:
            timer.stop()

    def testEscAtTheCheckThenASaveKeepsTheFile(self):
        """Esc and Yes during the recompute of the check: not checked, a notification, no copy; a
        save first keeps the file as it was."""
        # Arrange
        doc = self._slowDocument("CompatCheckEsc")
        path = os.path.join(self.dir, "CompatCheckEsc.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        compatTests._setRelease(path, App.getForkRelease() - 1)
        before = _readBytes(path)
        told = []
        self.addCleanup(setattr, CompatCheckGui, "_notify", CompatCheckGui._notify)
        CompatCheckGui._notify = lambda d, text: told.append(text)

        # Act
        with self._escAt(3) as sent:
            doc, seen = self._loaded(path, "Yes")

        # Assert
        self.assertEqual(len(sent), 1, "no Esc sent")
        self.assertEqual([text for _, text, _, _ in seen], ["Abort the operation?"])
        self.assertIn("Touched", doc.getObject("Copy49").State, "the recompute was not stopped")
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "not checked")
        self.assertEqual(len(told), 1, told)
        self.assertIn("stopped", told[0])
        legacy = compatTests.CompatCheckTest._legacyFolder(path)
        self.assertFalse(os.path.exists(legacy))
        _waitWritable(path)
        doc.save()
        self.assertEqual(_readBytes(os.path.join(legacy, "CompatCheckEsc.FCStd")), before)

    def testEscStopsARecomputeAfterAFaceWasMade(self):
        """The face maker's own progress ends inside the recompute's: Esc works after it all the same"""
        doc = self._slowDocument("CompatCheckEscCut")
        face = doc.addObject("Part::FeaturePython", "MadeFace")
        MadeFace(face)
        doc.getObject("Copy0").Source = face
        doc.recompute()
        for obj in doc.Objects:
            obj.touch()
        with self._escAt(5) as sent, self.answering("Yes") as seen:
            doc.recompute()
        self.assertEqual(len(sent), 1, "no Esc sent")
        self.assertEqual([text for _, text, _, _ in seen], ["Abort the operation?"])
        self.assertIn("Touched", doc.getObject("Copy49").State, "the recompute went on")

    def testEscIsAskedAboutWhenTheFeatureItStoppedFails(self):
        """Ten features that fail, an Esc in the third: the question comes before the fourth runs"""
        doc = App.newDocument("CompatCheckEscFail")
        for i in range(10):
            EscAndFail(doc.addObject("Part::FeaturePython", f"Fail{i}"))
        SlowCopy.ran = 0
        with self.answering("Yes") as seen:
            doc.recompute()
        self.assertEqual([text for _, text, _, _ in seen], ["Abort the operation?"])
        self.assertEqual(SlowCopy.ran, 3)

    def testAStoppedCheckIsMadeAtTheNextOpen(self):
        doc = self._slowDocument("CompatCheckEscAgain")
        path = os.path.join(self.dir, "CompatCheckEscAgain.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        compatTests._setRelease(path, App.getForkRelease() - 1)
        with self._escAt(3):
            doc, _ = self._loaded(path, "Yes")
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "not checked")
        App.closeDocument(doc.Name)
        doc, _ = self._loaded(path)
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "same")
        _waitWritable(path)
        doc.save()
        self.assertFalse(os.path.exists(compatTests.CompatCheckTest._legacyFolder(path)))

    def testAnUncheckedFileThatCantBeKeptIsRefusedOnce(self):
        """No copy can be made: the first save writes nothing and says why; at the next one the GUI
        asks (NoLegacyCopy)"""
        path = self._saved()
        _blockCopies(self, path)
        before = _readBytes(path)
        self.addCleanup(setattr, CompatCheck, "_recordHeld", CompatCheck._recordHeld)
        CompatCheck._recordHeld = None  # not callable: the check fails
        doc = App.openDocument(path)
        _waitWritable(path)
        with self.assertRaisesRegex(Exception, "not carried through"):
            doc.save()
        self.assertEqual(_readBytes(path), before)
        self.assertIn("no copy", App.getCompatFlag(doc, "NoLegacyCopy"))
        doc.save()
        self.assertNotEqual(_readBytes(path), before)

    def testTheCopyIsTriedAgainAfterARefusal(self):
        path = self._saved()
        folder = compatTests.CompatCheckTest._legacyFolder(path)
        _blockCopies(self, path)
        before = _readBytes(path)
        self.addCleanup(setattr, CompatCheck, "_recordHeld", CompatCheck._recordHeld)
        CompatCheck._recordHeld = None
        doc = App.openDocument(path)
        _waitWritable(path)
        with self.assertRaisesRegex(Exception, "not carried through"):
            doc.save()
        os.remove(folder)  # the test's own file, in the folder's way
        doc.save()
        self.assertEqual(_readBytes(os.path.join(folder, os.path.basename(path))), before)

    # -- the dialog ---------------------------------------------------------------------------

    def testDialogShowsWhatChangedAndSelects(self):
        """Built from a "differ" report without showing it: one row per changed feature, the
        explanation line, where the copy went; Select selects the changed features and keeps the
        dialog open."""
        # Arrange
        path = self._saved()
        self._standIn()
        listed = mock.patch.object(CompatCheck, "RESULT_CHANGES", [])  # a listed fillet change explains it
        listed.start()
        self.addCleanup(listed.stop)
        doc = App.openDocument(path)  # App's open: the check runs, no GUI hook
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(report["verdict"], "differ")

        # Act
        dialog = CompatCheckGui.UpgradeDialog([(doc, report)])

        # Assert
        labels = [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())]
        self.assertEqual(labels, sorted(doc.getObject(n).Label for n in report["objects"]))
        self.assertIn("Tool", labels)
        self.assertIn("Fillet", labels)
        for r in range(dialog.table.rowCount()):
            self.assertTrue(dialog.table.item(r, 1).text(), "each row says what changed")
        text = dialog.text.text()
        self.assertIn("Not explained by a listed change", text)
        self.assertIn(report["copy"], text)
        dialog.selectButton.click()
        selected = sorted(o.Name for o in Gui.Selection.getSelection(doc.Name))
        self.assertEqual(selected, sorted(report["objects"]))
        self.assertFalse(dialog.documents.isVisibleTo(dialog.dialog), "one document: no list")
        self.assertIsNone(dialog.reopen)
        dialog.reopenButton.click()
        self.assertEqual(dialog.reopen, doc.Name)
        Gui.Selection.clearSelection()

    def testTheDifferenceIsToldBeforeWhatCouldNotBeRead(self):
        """An object that can't be read is reported before the difference in another one; the
        notification and the dialog still start with the difference (ops#1520)."""
        # Arrange
        path = self._saved()
        self._standIn()
        record = CompatRecord._object

        def read(obj, *args, **kwargs):
            if obj.Name == "Tool":
                raise ValueError("by the test")
            return record(obj, *args, **kwargs)

        # Act: tellSoon() may tell it before afterOpen() does, whenever the window handles events
        with mock.patch.object(CompatCheckGui, "_notify") as notify:
            with mock.patch.object(CompatRecord, "_object", read):
                doc = App.openDocument(path)
            report = CompatCheck.reports[doc.Name]
            dialog = CompatCheckGui.UpgradeDialog([(doc, report)])
            with mock.patch.object(CompatCheckGui, "_modalAllowed", return_value=False):
                CompatCheckGui.afterOpen()

        # Assert
        self.assertEqual(report["verdict"], "differ")
        self.assertIn("could not be read", report["lines"][0])
        self.assertTrue(dialog.text.text().startswith(report["headline"]), dialog.text.text())
        notify.assert_called_once()
        self.assertIs(notify.call_args.args[0], doc)
        self.assertTrue(notify.call_args.args[1].startswith(report["headline"]), notify.call_args.args)

    def _messages(self):
        """Every message in the notification area, once per time it was raised"""
        self._pump()
        for button in Gui.getMainWindow().statusBar().findChildren(QtWidgets.QPushButton):
            menu = button.menu()
            tree = menu.findChild(QtWidgets.QTreeWidget) if menu else None
            if tree is None:
                continue
            menu.aboutToShow.emit()  # moves the pushed notifications into the list
            texts = []
            for i in range(tree.topLevelItemCount()):
                text = tree.topLevelItem(i).text(2)
                times = re.search(r" \((\d+) times\)$", text)
                texts += [text[: times.start()]] * int(times.group(1)) if times else [text]
            return texts
        self.fail("no notification area")

    def _newMessages(self, before):
        after = self._messages()
        for text in before:
            if text in after:
                after.remove(text)
        return [  # not Qt's own, off screen
            text
            for text in after
            if not text.startswith(("This plugin does not support ", "No valid GL context"))
            and not text.endswith(" is not supported on this platform.")
        ]

    @staticmethod
    def _pump():
        for _ in range(4):
            QtWidgets.QApplication.processEvents()
            time.sleep(0.05)

    def testAnOpenGivesOneMessage(self):
        """ops#1599: one message for a file that computes differently: the headline with its count,
        what failed, and where the lines are. Every line is in the report view. A failure after the
        open is told as always."""
        # Arrange
        path = self._saved()

        def change(doc):
            doc.getObject("Tool").Height = 1.5
            doc.getObject("Fillet").Edges = [(1, 500.0, 500.0)]  # wider than the box: it fails

        CompatCheck.beforeRecompute = change
        before = self._messages()

        # Act
        doc, _seen = self._loaded(path, "OK")

        # Assert
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(report["verdict"], "differ")
        self.assertFalse(doc.getObject("Fillet").isValid())
        messages = self._newMessages(before)
        self.assertEqual(len(messages), 1, messages)
        self.assertTrue(messages[0].startswith(report["headline"]), messages)
        self.assertIn("objects", report["headline"])
        self.assertIn("Fillet", messages[0], "what failed")
        self.assertIn("report view", messages[0])
        view = Gui.getMainWindow().findChild(QtWidgets.QTextEdit, "Report view").toPlainText()
        self.assertGreater(len(report["lines"]), 3)
        for line in report["lines"]:
            self.assertIn(line.strip(), view)

        # the open is over: a new failure interrupts as before
        doc.getObject("Fillet").Edges = [(1, 0.1, 0.1)]
        doc.recompute()
        self.assertTrue(doc.getObject("Fillet").isValid())
        before = self._messages()
        doc.getObject("Fillet").Edges = [(1, 500.0, 500.0)]
        doc.recompute()
        messages = self._newMessages(before)
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("Fillet", messages[0])

    def testAMacrosOpenIsToldAtOnce(self):
        """ops#1599: a file opened by a script, not by File > Open, has its one message too, once the
        program is idle; the next open in the window shows the dialog without a second message."""
        # Arrange
        path = self._saved()
        plain = self._saved("CompatCheckPlain", release=App.getForkRelease())

        def change(doc):
            doc.getObject("Tool").Height = 1.5
            doc.getObject("Fillet").Edges = [(1, 500.0, 500.0)]  # wider than the box: it fails

        CompatCheck.beforeRecompute = change
        before = self._messages()

        # Act
        doc = App.openDocument(path)
        CompatCheck.beforeRecompute = None
        QtWidgets.QApplication.processEvents()

        # Assert
        messages = self._newMessages(before)
        self.assertEqual(len(messages), 1, messages)
        self.assertTrue(messages[0].startswith(CompatCheck.reports[doc.Name]["headline"]), messages)
        self.assertIn("Fillet", messages[0], "what failed")
        before = self._messages()
        _, seen = self._loaded(plain, "OK")
        self.assertEqual([title for title, *_ in seen], ["Computes Differently: " + doc.Label])
        self.assertEqual(self._newMessages(before), [])

    def testAnEarlierOpensTimerTellsNothingOfACheckUnderWay(self):
        """ops#1599: the timer of an earlier open fires while the next file is being checked: that
        file isn't called unchecked, and its result is told once."""
        # Arrange
        path = self._saved()

        def change(doc):
            doc.getObject("Tool").Height = 1.5
            doc.getObject("Fillet").Edges = [(1, 500.0, 500.0)]  # wider than the box: it fails
            CompatCheckGui._tellReports(entriesOnly=True)  # what the timer calls
            told.append(notify.call_count)

        CompatCheck.beforeRecompute = change
        told = []

        # Act
        with mock.patch.object(CompatCheckGui, "_notify") as notify:
            doc, _seen = self._loaded(path, "OK")

        # Assert
        self.assertEqual(told, [0], "told before the check's end")
        notify.assert_called_once()
        text = notify.call_args.args[1]
        self.assertTrue(text.startswith(CompatCheck.reports[doc.Name]["headline"]), text)
        self.assertIn("Fillet", text, "what failed")

    def testAFailureIsToldThoughAReportCannotBeShown(self):
        """A report that can't be shown keeps no failure from the user."""
        # Arrange
        doc = App.newDocument("CompatCheckTold")
        App.setCompatFlag(doc, "CheckErrors", "Box: failed")
        CompatCheck.reports[doc.Name] = {"verdict": "legacy", "lines": []}
        before = self._messages()

        # Act
        with mock.patch.object(CompatCheckGui, "_current", side_effect=RuntimeError("no")):
            self.assertRaises(RuntimeError, CompatCheckGui.afterOpen)

        # Assert
        messages = self._newMessages(before)
        self.assertEqual(len(messages), 1, messages)
        self.assertIn("Box: failed", messages[0])

    def testOnlyDividedShowsNothing(self):
        """A file whose shapes are only divided differently (ops#1530): no window, no notification
        and nothing to save, at its first open and at the second, which the cache answers."""
        # Arrange
        path = self._savedPlates()
        self._change(PlateA="divided", PlateB="divided")

        for verdict in ("differ", "differ, warned before"):
            with self.subTest(verdict):
                # Act
                with mock.patch.object(CompatCheckGui, "_notify") as notify:
                    doc, seen = self._loaded(path)
                report = CompatCheck.reports[doc.Name]

                # Assert
                self.assertEqual((report["verdict"], report["quiet"]), (verdict, True))
                self.assertTrue(report["shown"])
                self.assertEqual(seen, [])
                notify.assert_not_called()
                self.assertFalse(Gui.getDocument(doc.Name).Modified)
                App.closeDocument(doc.Name)

    def testTheDialogFoldsWhatIsOnlyDivided(self):
        """One plate changed, one only divided: the window lists and selects the first; the second is
        in the folded line, which a click opens."""
        # Arrange
        path = self._savedPlates()
        self._change(PlateA="turned", PlateB="divided")
        doc = App.openDocument(path)

        # Act
        dialog = CompatCheckGui.UpgradeDialog([(doc, CompatCheck.reports[doc.Name])])
        hidden = not dialog.foldedNames.isVisibleTo(dialog.dialog)
        dialog.folded.click()
        dialog.selectButton.click()

        # Assert
        self.assertIn("1 objects", dialog.text.text())
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 0).text(), "PlateA")
        self.assertTrue(dialog.folded.isVisibleTo(dialog.dialog))
        self.assertTrue(dialog.folded.text().startswith("1 more"), dialog.folded.text())
        self.assertTrue(hidden)
        self.assertTrue(dialog.foldedNames.isVisibleTo(dialog.dialog))
        self.assertEqual(dialog.foldedNames.toPlainText(), "PlateB")
        self.assertEqual([o.Name for o in Gui.Selection.getSelection(doc.Name)], ["PlateA"])
        Gui.Selection.clearSelection()

    def testOnlyDividedButNotAllReadIsNotified(self):
        """The shapes are only divided, but an object could not be read: a notification, no window."""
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
            with mock.patch.object(CompatCheckGui, "_notify") as notify:
                doc, seen = self._loaded(path)

        # Assert
        self.assertEqual(seen, [])
        notify.assert_called_once_with(doc, CompatCheck.reports[doc.Name]["lines"][-1])

    def testOneDialogForTheDocumentsOfAnOpen(self):
        """Two documents that compute differently: one dialog with a list of both; picking the
        second shows its features, and Select and Reopen as saved act on it."""
        # Arrange
        first = self._saved("CompatCheckFirst")
        second = self._saved("CompatCheckSecond")
        self._standIn()
        docs = [App.openDocument(first), App.openDocument(second)]
        items = [(d, CompatCheck.reports[d.Name]) for d in docs]

        # Act
        dialog = CompatCheckGui.UpgradeDialog(items)
        dialog.documents.setCurrentIndex(1)

        # Assert
        self.assertTrue(dialog.documents.isVisibleTo(dialog.dialog))
        self.assertEqual(dialog.documents.count(), 2)
        self.assertIs(dialog.doc, docs[1])
        self.assertIn(docs[1].Label, dialog.dialog.windowTitle())
        dialog.selectButton.click()
        self.assertEqual(
            sorted(o.Name for o in Gui.Selection.getSelection(docs[1].Name)),
            sorted(items[1][1]["objects"]),
        )
        self.assertEqual(Gui.Selection.getSelection(docs[0].Name), [])
        dialog.reopenButton.click()
        self.assertEqual(dialog.reopen, docs[1].Name)
        Gui.Selection.clearSelection()

    def testStaleAndLateReportsShowNoDialog(self):
        """A report of a document closed before the GUI saw it is dropped; a document edited
        since its check (a macro's open) gets only its notification, no dialog."""
        # Arrange
        closed = self._saved("CompatCheckClosed")
        edited = self._saved("CompatCheckEdited")
        plain = self._saved("CompatCheckPlain", release=App.getForkRelease())
        self._standIn()
        gone = App.openDocument(closed)
        goneName = gone.Name
        App.closeDocument(goneName)
        doc = App.openDocument(edited)
        doc.getObject("Box").Length = 11  # the user's edit after the check
        CompatCheck.beforeRecompute = None

        # Act
        _, seen = self._loaded(plain)

        # Assert
        self.assertEqual(seen, [], "no dialog")
        self.assertNotIn(goneName, CompatCheck.reports)
        self.assertTrue(CompatCheck.reports[doc.Name]["shown"])

    def testLateAfterDeletionOrAddedObjectShowsNoDialog(self):
        """Changes the edit record doesn't hold (review r1 R1): a feature deleted, an object added
        with its defaults. Either makes the report late: no dialog, so no Reopen as saved that
        would drop the change."""
        # Arrange
        deleted = self._saved("CompatCheckDeleted")
        added = self._saved("CompatCheckAdded")
        plain = self._saved("CompatCheckPlain", release=App.getForkRelease())
        self._standIn()
        one = App.openDocument(deleted)
        one.removeObject("Fillet")
        two = App.openDocument(added)
        two.addObject("Part::Box", "Extra")
        CompatCheck.beforeRecompute = None
        self.assertEqual(CompatCheck.reports[one.Name]["verdict"], "differ")
        self.assertEqual(CompatCheck.reports[two.Name]["verdict"], "differ")

        # Act
        _, seen = self._loaded(plain)

        # Assert
        self.assertEqual(seen, [], "no dialog")
        self.assertTrue(CompatCheck.reports[one.Name]["shown"])
        self.assertTrue(CompatCheck.reports[two.Name]["shown"])
        self.assertIsNone(one.getObject("Fillet"), "the deletion kept")

    def testOpenShowsTheDialogOnce(self):
        """The first GUI open of a file that computes differently shows the dialog; the next open
        of the same file (warned before) shows none."""
        # Arrange
        path = self._saved()
        self._standIn()

        # Act
        doc, seen = self._loaded(path, "OK")

        # Assert
        self.assertEqual(len(seen), 1, seen)
        self.assertEqual(seen[0][0], "Computes Differently: " + doc.Label)
        self.assertTrue(CompatCheck.reports[doc.Name]["shown"])
        App.closeDocument(doc.Name)
        again, seen = self._loaded(path)
        self.assertEqual(seen, [])
        self.assertEqual(CompatCheck.reports[again.Name]["verdict"], "differ, warned before")

    def testAChangedSolidFirstDrawnAtTheOpenIsReported(self):
        """A solid drawn for the first time while its file opens is compared: the mesh written into
        its faces is not a change of the saved shape (ops#1527). The file is as FreeCADCmd writes
        it: its shapes never drawn, and no GuiDocument.xml. The cylinder is saved as made 15 high,
        its Height already 20, so that its recompute gives another result, as a later build's
        does."""
        # Arrange
        path = os.path.join(self.dir, "CompatCheckDrawn.FCStd")
        doc = App.newDocument("CompatCheckDrawn")
        body = doc.addObject("PartDesign::Body", "Body")
        body.ViewObject.Visibility = False
        for name, typeId in (("Box", "AdditiveBox"), ("Cylinder", "AdditiveCylinder")):
            body.newObject("PartDesign::" + typeId, name).ViewObject.Visibility = False
        doc.Box.Length, doc.Box.Width, doc.Box.Height = 10, 10, 10
        doc.Cylinder.Radius, doc.Cylinder.Height = 3, 15
        doc.recompute()
        saved = doc.Cylinder.Shape.Volume
        doc.Cylinder.Height = 20
        for obj in doc.Objects:
            obj.purgeTouched()
        doc.saveAs(path)
        App.closeDocument(doc.Name)
        written = path + ".new"
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(written, "w") as target:
            for entry in source.infolist():
                if entry.filename != "GuiDocument.xml":
                    target.writestr(entry, source.read(entry.filename))
        os.replace(written, path)
        hidden = re.compile(r'(name="Visibility"[^>]*>\s*<Bool value=")false"')
        compatTests._editDocumentXml(path, lambda text: hidden.sub(r'\1true"', text))
        compatTests._setRelease(path, App.getForkRelease() - 1)
        before = _readBytes(path)
        texts = []
        held = CompatCheck._recordHeld
        measure = CompatCheck._measure

        def recordHeld(*args, **kwargs):
            record, shapes = held(*args, **kwargs)
            if not texts:
                texts.append(shapes["Cylinder"].exportBrepToString())
            return record, shapes

        def measured(before, beforeShapes, *args):
            texts.append(beforeShapes["Cylinder"].exportBrepToString())
            return measure(before, beforeShapes, *args)

        # Act
        with mock.patch.object(CompatCheck, "_recordHeld", recordHeld):
            with mock.patch.object(CompatCheck, "_measure", measured):
                doc, seen = self._loaded(path, "OK")

        # Assert
        self.assertEqual(len(texts), 2)
        self.assertNotEqual(texts[0], texts[1], "not drawn during the open: this test shows nothing")
        self.assertGreater(doc.Cylinder.Shape.Volume, saved + 100)
        report = CompatCheck.reports[doc.Name]
        self.assertEqual(report["verdict"], "differ", report["lines"])
        self.assertEqual(sorted(report["objects"]), ["Body", "Cylinder"])
        self.assertEqual([title for title, *_ in seen], ["Computes Differently: " + doc.Label])
        legacy = compatTests.CompatCheckTest._legacyFolder(path)
        self.assertEqual(_readBytes(os.path.join(legacy, "CompatCheckDrawn.FCStd")), before)
        _waitWritable(path)
        doc.save()
        App.closeDocument(doc.Name)
        CompatCheck.reports.clear()
        again, seen = self._loaded(path)
        self.assertEqual(seen, [])
        self.assertNotIn(again.Name, CompatCheck.reports)

    # -- Reopen as saved and the LegacyCopy save ----------------------------------------------

    def testReopenAsSavedRefusesASaveInPlace(self):
        """Reopen as saved from the dialog: the file opens again unchecked, with its saved values;
        Save asks with Save As / Cancel only, and Cancel leaves the file as it was; Save All
        leaves it too."""
        # Arrange
        path = self._saved()
        self._standIn()

        def reopen(dialog):
            for button in dialog.findChildren(QtWidgets.QPushButton):
                if button.text().replace("&", "") == "Reopen as Saved":
                    button.click()
                    return
            dialog.reject()

        # Act
        doc, seen = self._loaded(path, reopen)

        # Assert
        self.assertEqual(len(seen), 1, seen)
        self.assertEqual(CompatCheck.reports[doc.Name]["verdict"], "legacy")
        self.assertTrue(CompatCheck.reports[doc.Name]["asSaved"])
        self.assertAlmostEqual(doc.getObject("Tool").Height, 2.0, places=9)
        self.assertIn("reopened without the check", App.getCompatFlag(doc, "LegacyCopy"))
        original = _readBytes(path)
        gdoc = Gui.getDocument(doc.Name)
        _waitWritable(path)
        with self.answering("Cancel") as seen:
            self.assertFalse(gdoc.save())
        self.assertEqual(len(seen), 1, seen)
        title, text, buttons, _ = seen[0]
        self.assertEqual(title, "Legacy Copy")
        self.assertIn("not saved in place", text)
        self.assertEqual(buttons, ["Cancel", "Save As…"])
        Gui.runCommand("Std_SaveAll")
        self.assertEqual(_readBytes(path), original, "the file as it was")

    def testLegacyCopySaveAsElsewhereIsItsOwnFile(self):
        """A legacy copy opened in the GUI: Save As to another folder saves it there and clears the
        flag; Save then saves without asking."""
        # Arrange
        path = self._saved()
        self._standIn()
        doc, _ = self._loaded(path, "OK")
        copy = CompatCheck.reports[doc.Name]["copy"]
        App.closeDocument(doc.Name)
        legacy, seen = self._loaded(copy)
        self.assertEqual(seen, [])
        self.assertIn("legacy copy", App.getCompatFlag(legacy, "LegacyCopy"))
        elsewhere = os.path.join(self.dir, "elsewhere")
        os.makedirs(elsewhere)

        # Act
        legacy.saveAs(os.path.join(elsewhere, "Kept.FCStd"))

        # Assert
        self.assertEqual(App.getCompatFlag(legacy, "LegacyCopy"), "")
        _waitWritable(legacy.FileName)
        with self.answering() as seen:
            self.assertTrue(Gui.getDocument(legacy.Name).save())
        self.assertEqual(seen, [])

    # -- NoLegacyCopy -------------------------------------------------------------------------

    def testNoCopyAsksBeforeASaveInPlace(self):
        """No copy of the file as it was could be made: the dialog says so; Save asks with Save As
        / Save Anyway / Cancel; Cancel keeps the file, Save Anyway saves it and clears the flag."""
        # Arrange
        path = self._saved()
        _blockCopies(self, path)
        self._standIn()
        doc, seen = self._loaded(path, "OK")
        self.assertEqual(len(seen), 1, seen)
        self.assertIsNone(CompatCheck.reports[doc.Name]["copy"])
        original = _readBytes(path)
        gdoc = Gui.getDocument(doc.Name)

        # Act
        _waitWritable(path)
        with self.answering("Cancel") as cancelled:
            self.assertFalse(gdoc.save())
        kept = _readBytes(path)
        _waitWritable(path)
        with self.answering("Save Anyway") as saved:
            self.assertTrue(gdoc.save())

        # Assert
        self.assertEqual(len(cancelled), 1, cancelled)
        title, text, buttons, _ = cancelled[0]
        self.assertIn("no copy of the file as it was could be made", text)
        self.assertEqual(buttons, ["Cancel", "Save Anyway", "Save As…"])
        self.assertEqual(kept, original, "Cancel keeps the file as it was")
        self.assertEqual(len(saved), 1, saved)
        self.assertNotEqual(_readBytes(path), original)
        self.assertEqual(App.getCompatFlag(doc, "NoLegacyCopy"), "")
