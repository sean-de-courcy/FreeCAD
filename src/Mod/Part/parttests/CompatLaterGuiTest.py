# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 Crawlspace Habitats LLC
"""The window's side of a large older document that opens as saved (ops#1556 b): the comparison in a
second process, one notification for it, and the dialog on what it found, which doesn't hold up the
window. The model is CompatLaterTest's: a box whose older shape is shorter than this build's."""

import time
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtWidgets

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

    def _waited(self):
        """The window goes on meanwhile; until the comparison has ended"""
        end = time.monotonic() + 100
        while CompatCheckGui._comparison is not None and time.monotonic() < end:
            QtWidgets.QApplication.processEvents()
            time.sleep(0.01)
        self.assertIsNone(CompatCheckGui._comparison, "no end")

    def testTheDialogComesLaterAndHoldsUpNothing(self):
        doc, _report = self._open(self._saved(length=12))
        CompatCheckGui.afterOpen()
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("in the background", self.told[0])
        self.assertIsNone(CompatCheckGui._found)
        self._waited()
        self.assertEqual(len(self.told), 2, self.told)
        found = CompatCheckGui._found
        self.addCleanup(found.dialog.close)
        self.assertTrue(found.dialog.isVisible())
        self.assertFalse(found.dialog.isModal())
        self.assertFalse(found.reopenButton.isVisibleTo(found.dialog), "it is shown as saved")
        self.assertEqual(found.table.item(0, 0).text(), "Box")
        self.assertIn(CompatCheck.reports[doc.Name]["copy"], found.text.text())
        CompatCheckGui.afterOpen()  # another open: said once
        self.assertEqual(len(self.told), 2, self.told)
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
        self._waited()
        self.assertEqual(len(self.told), 2, self.told)
        self.assertIn("in the background", self.told[0])
        self.assertIn("ended without a report", self.told[1])
        self.assertIsNotNone(App.getOlderResults(doc))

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
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIsNone(CompatCheckGui._found)
        self.assertIsNone(App.getOlderResults(doc))

    def testWithoutTheMemoryTheMenuEntryDoesIt(self):
        self._patch(CompatLater, "freeMemoryGB", lambda: 2.0)
        doc, _report = self._open(self._saved(length=12))
        CompatCheckGui.afterOpen()
        self.assertIsNone(CompatCheckGui._comparison)
        self.assertEqual(len(self.told), 1, self.told)
        self.assertIn("free memory", self.told[0])
        name = "Part_CompareOlderResults"
        self.assertTrue(Gui.Command.get(name).isActive())
        Gui.runCommand(name)
        self._waited()
        self.addCleanup(CompatCheckGui._found.dialog.close)
        self.assertEqual(CompatCheckGui._found.table.item(0, 0).text(), "Box")

    def testInTheToolsMenu(self):
        """In the shell's menu and in the workbenches' own"""
        menus = Gui.getMainWindow().menuBar().actions()
        tools = [a for a in menus if a.text().replace("&", "") == "Tools"][0].menu()
        names = [a.objectName() or a.data() for a in tools.actions()]
        self.assertEqual(names.count("Part_CompareOlderResults"), 1)


if __name__ == "__main__":
    unittest.main()
