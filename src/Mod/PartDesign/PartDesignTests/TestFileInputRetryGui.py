# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1491)

"""A feature that refuses on shapes read from the file, in the GUI (S13, Sean 2026-12-26: ask with a
button): the error stays, nothing is retried by itself, and "Recompute Object", in the tree and in the
feature's dialog, recomputes what it reads and tries again.

Designed geometry: a box of 1 mm with a Fillet of 0.2 mm on one edge, recomputed; then the box's
parameters set to 10 mm and the radius to 2 mm, saved without a recompute and untouched. So the file
holds the 1 mm box, on which a radius of 2 can't be made, and the parameters' box is 10 mm, on which
it can: 1000 - 2^2 (1 - pi/4) 10 = 991.416."""

import math
import os
import tempfile
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets
from PySide6 import QtTest

from PartDesignTests.TestExpressionFieldsGui import pump, taskButton, waitFor

PARAMS = "User parameter:BaseApp/Preferences/Document"
POLICY = "RetryOnFileInputs"
ASK_TEXT = "hold the shapes read from the file"
BUTTON = "recomputeObjectButton"
ROUNDED = 1000 - 4 * (1 - math.pi / 4) * 10


class TestFileInputRetryGui(unittest.TestCase):
    def setUp(self):
        self.params = App.ParamGet(PARAMS)
        self.policy = self.params.GetInt(POLICY, -1)
        self.params.RemInt(POLICY)  # the default is what is tested
        self.env = os.environ.get("FREECAD_COMPAT_CHECK")
        os.environ["FREECAD_COMPAT_CHECK"] = "0"
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="fileinputretrygui-"))
        self.path = os.path.join(self.dir, "FileInputRetryGui.FCStd")
        self.doc = None
        self.addCleanup(self.restore)
        Gui.activateWorkbench("PartDesignWorkbench")
        self.save()
        self.doc = App.openDocument(self.path)
        self.box, self.fillet = self.doc.getObject("Box"), self.doc.getObject("Fillet")
        pump()

    def restore(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            pump()
        Gui.Selection.clearSelection()
        if self.doc is not None:
            App.closeDocument(self.doc.Name)
        pump()
        if self.policy >= 0:
            self.params.SetInt(POLICY, self.policy)
        if self.env is None:
            os.environ.pop("FREECAD_COMPAT_CHECK", None)
        else:
            os.environ["FREECAD_COMPAT_CHECK"] = self.env
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rmdir(self.dir)

    def save(self):
        doc = App.newDocument("FileInputRetryGui")
        body = doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 1
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (box, ["Edge1"])
        fillet.Radius = 0.2
        doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        box.Length = box.Width = box.Height = 10
        fillet.Radius = 2
        for obj in doc.Objects:
            obj.purgeTouched()
        doc.saveAs(self.path)
        App.closeDocument(doc.Name)

    def assertAsks(self):
        """The fillet is in error with Ask's sentence, and the box still holds the file's shape."""
        self.assertFalse(self.fillet.isValid())
        self.assertIn(ASK_TEXT, self.fillet.getStatusString())
        self.assertTrue(self.box.ResultFromFile)
        self.assertAlmostEqual(self.box.Shape.Volume, 1, places=6)

    def assertRetried(self):
        self.assertTrue(self.fillet.isValid(), self.fillet.getStatusString())
        self.assertFalse(self.box.ResultFromFile)
        self.assertAlmostEqual(self.box.Shape.Volume, 1000, places=6)
        self.assertAlmostEqual(self.fillet.Shape.Volume, ROUNDED, places=6)

    def button(self):
        """The dialog's button, or None while the user doesn't see it."""
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
        found = [
            b
            for b in Gui.getMainWindow().findChildren(QtWidgets.QPushButton, BUTTON)
            if b.isVisible() and not b.visibleRegion().isEmpty()
        ]
        self.assertLessEqual(len(found), 1)
        return found[0] if found else None

    def openDialog(self):
        Gui.getDocument(self.doc.Name).setEdit(self.fillet)
        self.assertTrue(waitFor(lambda: Gui.Control.activeDialog()), "no task dialog")
        Gui.Control.showTaskView()
        ok = QtWidgets.QDialogButtonBox.Ok
        self.assertTrue(waitFor(lambda: taskButton(ok) is not None), "the Tasks panel stays hidden")

    def testNothingStartsByItself(self):
        """The refusal alone, a recompute of the document after a touch, and opening the dialog:
        each leaves the error and the file's box."""
        self.fillet.recompute()
        self.assertAsks()
        self.fillet.touch()
        self.doc.recompute()
        self.assertAsks()
        self.openDialog()
        pump(1.5)  # past the card's look for controls added later
        self.assertAsks()

    def testRecomputeObjectInTheTree(self):
        """The tree's "Recompute Object" (Std_Recompute) on the refused fillet retries it."""
        self.fillet.recompute()
        self.assertAsks()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.fillet.Name)
        Gui.runCommand("Std_Recompute")
        pump()
        self.assertRetried()

    def testRecomputeObjectByItsKey(self):
        """Ctrl+Shift+R, which the error's text names, sent as a key to the window (ops#1518): the
        command's action must sit on a widget that is shown, not only on the tree the shell hides"""
        self.fillet.recompute()
        self.assertAsks()
        window = Gui.getMainWindow()
        window.show()
        window.activateWindow()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.fillet.Name)
        Gui.ActiveDocument.ActiveView.graphicsView().setFocus()
        pump()
        modifiers = QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier
        QtTest.QTest.keyClick(window.windowHandle(), QtCore.Qt.Key_R, modifiers)
        QtTest.QTest.keyRelease(window.windowHandle(), QtCore.Qt.Key_Shift)  # clears the modifiers
        # Not at once: the tree's "Recompute Object" has the same key, so the shortcut manager waits
        waitFor(self.fillet.isValid)
        self.assertRetried()

    def testRecomputeObjectOnAValidFeature(self):
        """The same command on the fillet as the file holds it, not in error, runs it alone: it
        refuses on the file's box and asks, and only the next one recomputes the box."""
        self.assertTrue(self.fillet.isValid())
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.fillet.Name)
        Gui.runCommand("Std_Recompute")
        pump()
        self.assertAsks()
        Gui.runCommand("Std_Recompute")
        pump()
        self.assertRetried()

    def testRecomputeObjectInTheDialog(self):
        """The dialog of the refused fillet shows "Recompute Object" in view, not under "More";
        clicked, it retries, and goes."""
        self.fillet.recompute()
        self.openDialog()
        self.assertTrue(waitFor(lambda: self.button() is not None), "no button in view")
        pump(1.5)
        button = self.button()
        self.assertIsNotNone(button, "the button went again")
        self.assertEqual(button.text(), "Recompute Object")
        self.assertAsks()
        button.click()
        pump()
        self.assertRetried()
        self.assertTrue(waitFor(lambda: self.button() is None), "the button stays after the retry")
        from chshell import formcheck

        if formcheck.form() is not None:
            self.assertEqual(formcheck.problems(), [])

    def testNoButtonOnAValidFeature(self):
        """The fillet as the file holds it, not in error: its dialog has no button in view."""
        self.assertTrue(self.fillet.isValid())
        self.openDialog()
        pump(1.5)
        self.assertTrue(self.fillet.isValid(), "opening the dialog recomputed the fillet")
        self.assertIsNone(self.button())


if __name__ == "__main__":
    unittest.main()
