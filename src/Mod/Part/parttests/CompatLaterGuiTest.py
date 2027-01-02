# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""The window's side of a large older document that opens as saved (ops#1556 b): the comparison in a
second process, the note in the status bar until it ends, and the dialog on what it found, which
doesn't hold up the window. The model is CompatLaterTest's: a box whose older shape is shorter than
this build's."""

import os
import time
import types
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

import CompatCheck
import CompatCheckGui
import CompatLater
from parttests import CompatLaterTest as laterTests


class CompatLaterGuiTest(unittest.TestCase):
    _patch = laterTests.OpenAsSavedTest._patch
    _limit = staticmethod(laterTests.OpenAsSavedTest._limit)
    _saved = laterTests.OpenAsSavedTest._saved
    _older = staticmethod(laterTests.OpenAsSavedTest._older)
    _open = staticmethod(laterTests.OpenAsSavedTest._open)
    _change = staticmethod(laterTests.OpenAsSavedTest._change)
    _restore = laterTests.OpenAsSavedTest._restore

    def setUp(self):
        laterTests.OpenAsSavedTest.setUp(self)
        self.told = []
        self._patch(CompatCheckGui, "_notify", lambda doc, text: self.told.append(text))
        self._patch(CompatCheckGui, "_modalAllowed", lambda: True)
        self._patch(CompatCheckGui, "_found", None)
        self._patch(CompatCheckGui, "POLL_MS", 50)
        self.addCleanup(CompatCheckGui.stopComparing)
        self._patch(CompatLater, "freeMemoryGB", lambda: 64.0)
        Gui.getMainWindow().show()

    def _note(self):
        """What the status bar says of the comparison, or None"""
        QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        bar = Gui.getMainWindow().statusBar()
        labels = bar.findChildren(QtWidgets.QLabel, CompatCheckGui.NOTE)
        self.assertLessEqual(len(labels), 1)
        if not labels:
            return None
        self.assertTrue(labels[0].isVisible())
        return labels[0].text()

    def _held(self):
        """A comparison that runs until `end` is set, to what the test puts into it"""

        class Held:
            end = None

            def poll(self):
                if isinstance(self.end, Exception):
                    raise self.end
                return self.end

            def stop(self):
                pass

        held = Held()
        start = CompatCheck.compareLater

        def compareLater(asked=False):
            waiting = CompatCheck.waitingToCompare()
            for name in waiting:
                CompatCheck._tried.add(CompatCheck.heldFile(App.getDocument(name)))
            return (held, dict.fromkeys(waiting)) if waiting else (None, {})

        self._patch(CompatCheck, "compareLater", compareLater)
        return held

    def _polled(self):
        end = time.monotonic() + 0.4
        while time.monotonic() < end:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.01)

    def _waited(self):
        """The window goes on meanwhile; until the comparison has ended"""
        end = time.monotonic() + 300  # the second process has a low priority: a busy computer
        while CompatCheckGui._comparison is not None and time.monotonic() < end:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.01)
        self.assertIsNone(CompatCheckGui._comparison, "no end")

    def testTheDialogComesLaterAndHoldsUpNothing(self):
        doc, _report = self._open(self._saved(length=12))
        CompatCheckGui.afterOpen()
        self.assertEqual(self.told, [])  # the note says it: nothing pops up
        self.assertIn(doc.Label, self._note())
        self.assertIsNone(CompatCheckGui._found)
        self._waited()
        self.assertIsNone(self._note())
        self.assertEqual(len(self.told), 1, self.told)
        found = CompatCheckGui._found
        self.addCleanup(found.dialog.close)
        self.assertTrue(found.dialog.isVisible())
        self.assertFalse(found.dialog.isModal())
        self.assertFalse(found.reopenButton.isVisibleTo(found.dialog), "it is shown as saved")
        self.assertEqual(found.table.item(0, 0).text(), "Box")
        self.assertIn(CompatCheck.reports[doc.Name]["copy"], found.text.text())
        CompatCheckGui.afterOpen()  # another open: said once
        self.assertEqual(len(self.told), 1, self.told)
        found.select()
        self.assertEqual([o.Name for o in Gui.Selection.getSelection(doc.Name)], ["Box"])
        App.closeDocument(doc.Name)
        found.select()  # nothing to select any more
        found._show(0)
        self.assertEqual(found.text.text(), "This document was closed.")

    def testAFailureIsSaid(self):
        """The user was told that it is compared: silence would mean the same results"""
        self._patch(CompatCheck, "_settings", lambda: {"User parameter:BaseApp/Preferences/Mod": 5})
        doc, _report = self._open(self._saved())
        CompatCheckGui.afterOpen()
        self.assertIn(doc.Label, self._note())
        self._waited()
        self.assertIsNone(self._note())
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("ended without a report", self.told[0])
        self.assertIsNotNone(App.getOlderResults(doc))

    def testTheNoteStaysUntilTheEnd(self):
        """Whichever document is in front, after an edit, and when the status bar is laid out again"""
        held = self._held()
        doc, _report = self._open(self._saved())
        CompatCheckGui.afterOpen()
        note = self._note()
        self.assertIn("Still comparing", note)
        self.assertIn(doc.Label, note)
        other = App.newDocument("OpenAsSavedOther")
        self._polled()
        self.assertEqual(App.ActiveDocument.Name, other.Name)
        self.assertEqual(self._note(), note)
        doc.getObject("Box").Width = 7
        doc.recompute()
        window = Gui.getMainWindow()
        window.addStatusBarItem(QtWidgets.QLabel("x"), id="CompatLaterProbe")
        window.removeStatusBarItem("CompatLaterProbe")
        self._polled()
        self.assertEqual(self._note(), note)
        held.end = []
        self._waited()
        self.assertIsNone(self._note())
        window.addStatusBarItem(QtWidgets.QLabel("x"), id="CompatLaterProbe")
        window.removeStatusBarItem("CompatLaterProbe")
        self.assertIsNone(self._note(), "it came back")
        self.assertEqual(len(self.told), 1, self.told)  # recomputed meanwhile, and no result
        self.assertIn("not compared with the results it was saved with", self.told[0])

    def testADifferenceAfterARecomputeOfEverything(self):
        """The document shows this build's results by then: the user is told what changed all the same"""
        path = self._saved(length=12)
        with open(path, "rb") as fh:
            old = fh.read()
        doc, _report = self._open(path)
        CompatCheckGui.afterOpen()
        doc.getObject("Box").touch()
        doc.recompute()
        self.assertIsNone(App.getOlderResults(doc))
        self._polled()
        self.assertIn(doc.Label, self._note() or "")
        self._waited()
        self.assertIsNone(self._note())
        self.assertEqual(len(self.told), 1, self.told)
        found = CompatCheckGui._found
        self.addCleanup(found.dialog.close)
        self.assertEqual(found.table.item(0, 0).text(), "Box")
        self.assertIn("was recomputed meanwhile", found.text.text())
        self.assertNotIn("still shows", found.text.text())
        with open(CompatCheck.reports[doc.Name]["copy"], "rb") as fh:
            self.assertEqual(fh.read(), old)

    def testSavedAndClosedAfterARecompute(self):
        """The saved file tells nothing of older results: what is found is said at the end, or never"""
        doc, _report = self._open(self._saved(length=12))
        CompatCheckGui.afterOpen()
        end = time.monotonic() + 60
        while CompatCheckGui._comparison.running is None and time.monotonic() < end:
            time.sleep(0.01)  # it copies the file first
        doc.getObject("Box").touch()
        doc.recompute()
        self.assertIsNone(App.getOlderResults(doc))
        doc.save()
        App.closeDocument(doc.Name)
        self._waited()
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("computes differently", self.told[0])
        self.assertIn("after it was closed", self.told[0])
        self.assertIsNone(CompatCheckGui._found)

    def testAFailedStartIsSaid(self):
        def failing():
            raise RuntimeError("no settings")

        self._patch(CompatCheck, "_settings", failing)
        self._open(self._saved())
        CompatCheckGui.afterOpen()
        self.assertIsNone(CompatCheckGui._comparison)
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("not compared with this build (no settings)", self.told[0])

    def testAFailedStartOfTheNextIsSaid(self):
        """The first has ended; the one that waited in the note can't be started"""
        held = self._held()
        self._open(self._saved("OpenAsSavedFirst"))
        CompatCheckGui.afterOpen()
        self._open(self._saved("OpenAsSavedSecond", length=12))
        CompatCheckGui.afterOpen()
        self.assertIn("Waiting", self._note())

        def failing(asked=False):
            raise RuntimeError("no settings")

        self._patch(CompatCheck, "compareLater", failing)
        held.end = OSError("no")
        CompatCheckGui._look()
        self.assertIsNone(self._note())
        self.assertEqual(len(self.told), 2, self.told)
        self.assertIn("(no settings)", self.told[1])

    def testAClosedOneIsKnownByItsFile(self):
        """Not by its name, which another document can have by then"""
        held = self._held()
        paths = [self._saved("OpenAsSavedFirst", length=12), self._saved("OpenAsSavedSecond", length=13)]
        docs = [self._open(path)[0] for path in paths]
        CompatCheckGui.afterOpen()
        self.assertEqual(len(CompatCheckGui._comparing), 2)
        files = [CompatCheck.heldFile(doc) for doc in docs]
        first = docs[0].Name
        App.closeDocument(first)
        CompatCheckGui._comparing = {first: files[1], docs[1].Name: files[0]}  # the names changed hands
        report = {"verdict": "differ", "headline": "computes differently"}
        held.end = [{"place": p, "sha256": f.split(":")[0], "report": report} for p, f in zip(paths, files)]
        self._patch(CompatCheck, "adopt", lambda documents: ([], {}))
        told = []
        self._patch(CompatCheckGui, "_notify", lambda doc, text: told.append((doc.Label, text)))
        self._waited()
        self.assertEqual([n for n, t in told if "after it was closed" in t], ["OpenAsSavedFirst.FCStd"], told)

    def testALinkToTheFileItself(self):
        """Not compared, as it says; the menu entry is named only where it can help"""
        with open(os.path.join(os.path.dirname(CompatCheck.__file__), "CompatChild.py"), encoding="utf-8") as fh:
            self.assertIn(CompatCheckGui.LINKED, fh.read())  # the reason is known by these words
        doc, _report = self._open(self._saved())
        why = f"a link to 'Part.FCStd' is stored as a path that {CompatCheckGui.LINKED}"
        CompatCheckGui._notifyNotCompared(doc, why)
        self.assertIn("not compared with this build", self.told[0])
        self.assertIn("Tools >", self.told[0])
        part = types.SimpleNamespace(Name="Part", FileName=os.path.join(self.dir, "Part.FCStd"))
        self._patch(CompatLater, "readBy", lambda doc: [doc, part])
        CompatCheckGui._notifyNotCompared(doc, why)
        self.assertIn("not compared with this build", self.told[1])
        self.assertNotIn("Tools >", self.told[1])

    def testRecomputedWhileItWaits(self):
        """It keeps its turn"""
        self._held()
        self._open(self._saved("OpenAsSavedFirst"))
        CompatCheckGui.afterOpen()
        second, _report = self._open(self._saved("OpenAsSavedSecond"))
        CompatCheckGui.afterOpen()
        second.getObject("Box").touch()
        second.recompute()
        self.assertIsNone(App.getOlderResults(second))
        self._polled()
        self.assertRegex(self._note(), f"Waiting.*{second.Label}")

    def testAnotherDocumentUnderTheNameIsNotNamed(self):
        self._held()
        doc, _report = self._open(self._saved())
        CompatCheckGui.afterOpen()
        name = doc.Name
        App.closeDocument(name)
        self.assertEqual(App.newDocument(name).Name, name)
        self._polled()
        self.assertIsNone(self._note())

    def testTheComparisonOutlivesItsNote(self):
        """Whatever fails about the note: the result is told"""

        def failing():
            raise RuntimeError("no label")

        self._patch(CompatCheckGui, "_setNote", failing)
        self._open(self._saved(length=12))
        CompatCheckGui.afterOpen()
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("in the background", self.told[0])
        self._waited()
        self.addCleanup(CompatCheckGui._found.dialog.close)
        self.assertEqual(len(self.told), 2, self.told)

    def testAFailureToTakeTheResultIsSaid(self):
        def failing(documents):
            raise ValueError("odd report")

        self._patch(CompatCheck, "adopt", failing)
        held = self._held()
        self._open(self._saved())
        CompatCheckGui.afterOpen()
        held.end = []
        self._waited()
        self.assertIsNone(self._note())
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("odd report", self.told[0])

    def testOpenedAgainAfterAFailure(self):
        """It is not tried again in this session: each open says that it is not compared"""
        held = self._held()
        path = self._saved()
        doc, _report = self._open(path)
        CompatCheckGui.afterOpen()
        held.end = OSError("no")
        self._waited()
        self.assertEqual(len(self.told), 1, self.told)
        App.closeDocument(doc.Name)
        self._open(path)
        CompatCheckGui.afterOpen()
        CompatCheckGui.afterOpen()
        self.assertIsNone(self._note())
        self.assertEqual(len(self.told), 2, self.told)
        self.assertIn("has not been compared", self.told[1])

    def testAClosedDocumentIsNamedNoMore(self):
        held = self._held()
        doc, _report = self._open(self._saved())
        CompatCheckGui.afterOpen()
        self.assertIsNotNone(self._note())
        App.closeDocument(doc.Name)
        self._polled()
        self.assertIsNone(self._note())
        held.end = OSError("no")
        self._waited()
        self.assertEqual(self.told, [])

    def testOneThatWaitsIsNamed(self):
        """A document opened meanwhile is compared after the first; the note says that it waits"""
        held = self._held()
        first, _report = self._open(self._saved("OpenAsSavedFirst"))
        CompatCheckGui.afterOpen()
        second, _report = self._open(self._saved("OpenAsSavedSecond", length=12))
        CompatCheckGui.afterOpen()
        self.assertRegex(self._note(), f"Still comparing.*{first.Label}; Waiting.*{second.Label}")
        held.end = OSError("no")
        CompatCheckGui._look()
        self.assertRegex(self._note(), f"^Still comparing[^;]*{second.Label}$")
        CompatCheckGui._look()
        self.assertIsNone(self._note())
        self.assertEqual(len(self.told), 2, self.told)

    def testWithoutTheStatusBarItIsNotified(self):
        bar = Gui.getMainWindow().statusBar()
        self._held()
        doc, _report = self._open(self._saved())
        bar.hide()
        self.addCleanup(bar.show)
        CompatCheckGui.afterOpen()
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("in the background", self.told[0])

    def testInPartIsSaid(self):
        """Without sending the user to the menu entry, which would end the same"""
        self._patch(CompatCheck, "adopt", lambda found: ([], {f["name"]: CompatCheck.PARTLY for f in found}))
        doc, _report = self._open(self._saved())

        class Ended:
            def poll(self):
                return [{"name": doc.Name}]

            def stop(self):
                pass

        self._patch(CompatCheckGui, "_comparison", Ended())
        self._patch(CompatCheck, "compareLater", lambda asked=False: (None, {}))
        CompatCheckGui._look()
        self.assertEqual(self.told, [f"shown as saved: {CompatCheck.PARTLY}"])

    def testNotDuringARecompute(self):
        """Its progress bar lets the timer in"""
        doc, _report = self._open(self._saved())
        seen = []

        class During:
            def slotRecomputedObject(self, obj):
                seen.append(CompatCheckGui._busy())

        during = During()
        App.addDocumentObserver(during)
        self.addCleanup(App.removeDocumentObserver, during)
        self.assertFalse(CompatCheckGui._busy())
        doc.getObject("Box").touch()
        doc.recompute()
        self.assertEqual(seen, [True])

    def testNothingIsSaidOfTheSameResults(self):
        doc, _report = self._open(self._saved())
        CompatCheckGui.afterOpen()
        self._waited()
        self.assertEqual(self.told, [])
        self.assertIsNone(self._note())
        self.assertIsNone(CompatCheckGui._found)
        self.assertIsNone(App.getOlderResults(doc))

    def testWithoutTheMemoryTheMenuEntryDoesIt(self):
        self._patch(CompatLater, "freeMemoryGB", lambda: 2.0)
        doc, _report = self._open(self._saved(length=12))
        CompatCheckGui.afterOpen()
        self.assertIsNone(CompatCheckGui._comparison)
        self.assertIsNone(self._note(), "it is not compared")
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("free memory", self.told[0])
        name = "Part_CompareOlderResults"
        self.assertTrue(Gui.Command.get(name).isActive())
        Gui.runCommand(name)
        self._waited()
        self.addCleanup(CompatCheckGui._found.dialog.close)
        self.assertEqual(CompatCheckGui._found.table.item(0, 0).text(), "Box")

    def testTheMenuEntryEndsWithTheMark(self):
        """Nothing else happens in the window then that would update it"""
        doc, _report = self._open(self._saved())
        CompatCheckGui.afterOpen()
        action = Gui.Command.get("Part_CompareOlderResults").getAction()[0]
        Gui.Command.update()
        self._polled()
        self.assertTrue(action.isEnabled())
        self._waited()
        self.assertIsNone(App.getOlderResults(doc))
        self._polled()
        self.assertFalse(action.isEnabled())

    def testInTheToolsMenu(self):
        """In the shell's menu and in the workbenches' own"""
        menus = Gui.getMainWindow().menuBar().actions()
        tools = [a for a in menus if a.text().replace("&", "") == "Tools"][0].menu()
        names = [a.objectName() or a.data() for a in tools.actions()]
        self.assertEqual(names.count("Part_CompareOlderResults"), 1)


if __name__ == "__main__":
    unittest.main()
