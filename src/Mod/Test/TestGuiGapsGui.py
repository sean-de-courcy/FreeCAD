# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1447)

"""Gui core gaps of the one-shot GUI port (ops#1447): a Python group command's Exclusive and
DropDownMenu resources (read under the GIL), and a task box its dialog folds while the card hides
its header with the fold button (opened by Gui::TaskView::TaskBox::showGroupBox). Nothing here is
geometry."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtWidgets

from chshell import formcheck as fc


class _Leaf:
    def __init__(self, text):
        self.text = text

    def GetResources(self):
        return {"MenuText": self.text, "ToolTip": self.text}

    def Activated(self):
        pass

    def IsActive(self):
        return True


class _Group:
    def __init__(self, exclusive):
        self.exclusive = exclusive

    def GetCommands(self):
        return ("Test_GapsLeafA", "Test_GapsLeafB")

    def GetResources(self):
        return {
            "MenuText": "Gaps group",
            "ToolTip": "Gaps group",
            "DropDownMenu": False,
            "Exclusive": self.exclusive,
        }

    def IsActive(self):
        return True


_registered = False


def _register():
    global _registered
    if _registered:
        return
    _registered = True
    Gui.addCommand("Test_GapsLeafA", _Leaf("A"))
    Gui.addCommand("Test_GapsLeafB", _Leaf("B"))
    Gui.addCommand("Test_GapsGroupExclusive", _Group(True))
    Gui.addCommand("Test_GapsGroupFree", _Group(False))


KEY = "GapsFoldProbe"  # no form spec: the card's fallback for dialogs without one


class FoldPanel:
    """A Python task panel of one box, titled "Probe", holding ten labelled rows."""

    def __init__(self):
        self.form = QtWidgets.QWidget()
        self.form.setObjectName(KEY)
        self.form.setWindowTitle("Probe")
        lay = QtWidgets.QVBoxLayout(self.form)
        self.rows = []
        for i in range(10):
            label = QtWidgets.QLabel("Row %d" % i)
            label.setObjectName("row%d" % i)
            lay.addWidget(label)
            self.rows.append(label)

    def getStandardButtons(self):
        return QtWidgets.QDialogButtonBox.Close

    def reject(self):
        Gui.Control.closeDialog()
        return True


def taskBox(widget):
    """The Gui::TaskView::TaskBox holding a dialog's form: the ancestor with groupVisible."""
    w = widget.parentWidget()
    while w is not None and w.property("groupVisible") is None:
        w = w.parentWidget()
    return w


class TestGuiGapsGui(unittest.TestCase):
    def setUp(self):
        _register()
        self.doc = App.newDocument("GuiGaps")
        fc.pump()

    def tearDown(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            fc.pump()
        App.closeDocument(self.doc.Name)
        fc.pump()

    # ------------------------------------------------------- Python group commands (item 3)
    def testAGroupCommandsExclusiveResourceIsRead(self):
        """Exclusive True: the group's two actions are in one exclusive group; Exclusive False:
        in a group that is not exclusive. DropDownMenu False is read on the same path
        (PythonGroupCommand::createAction). A command's action is made only when it is added to
        a toolbar or menu, so a probe workbench's toolbar holds the two groups for the test."""
        import __main__

        class GapsProbeWorkbench(__main__.Workbench):
            MenuText = "Gaps probe"
            ToolTip = "Gaps probe"

            def Initialize(self):
                self.appendToolbar("Gaps probe", ["Test_GapsGroupExclusive", "Test_GapsGroupFree"])

            def GetClassName(self):
                return "Gui::PythonWorkbench"

        before = Gui.activeWorkbench().name()
        Gui.addWorkbench(GapsProbeWorkbench())
        try:
            self.assertTrue(Gui.activateWorkbench("GapsProbeWorkbench"))
            fc.pump()
            self._checkGroups()
        finally:
            Gui.activateWorkbench(before)
            fc.pump()
            Gui.removeWorkbench("GapsProbeWorkbench")

    def _checkGroups(self):
        for name, exclusive in (("Test_GapsGroupExclusive", True), ("Test_GapsGroupFree", False)):
            actions = Gui.Command.get(name).getAction()
            self.assertEqual([a.text() for a in actions], ["A", "B"], name)
            group = actions[0].actionGroup()
            self.assertIsNotNone(group, name)
            self.assertIs(group.isExclusive(), exclusive, name)
            self.assertIs(actions[1].actionGroup(), group, name)

    # ----------------------------------------------- a folded first box in the card (item 7)
    def testAFoldedFirstBoxIsOpenedBeforeItsHeaderGoes(self):
        """The dialog folds its only box as TechDraw's line decoration does with no edges named
        (TaskBox::hideGroupBox): the card, which hides the first header with its fold button,
        opens the box first, so the rows show at their full height (none clipped), and the
        header then goes."""
        panel = FoldPanel()
        Gui.Control.showDialog(panel)
        box = taskBox(panel.form)
        self.assertIsNotNone(box, "no task box around the form")
        QtCore.QMetaObject.invokeMethod(box, "hideGroupBox")
        self.assertIs(box.property("groupVisible"), False)
        self.assertTrue(fc.wait_for(lambda: box.property("groupVisible") is True), "the box stays folded")
        fc.pump(0.6)
        self.assertTrue(panel.form.isVisible(), "the form is hidden")
        for row in panel.rows:
            self.assertTrue(row.isVisible(), row.objectName())
        last = panel.rows[-1]
        bottom = last.mapTo(box, QtCore.QPoint(0, last.height())).y()
        self.assertLessEqual(bottom, box.height(), "the last row is clipped by the box")
        # One pixel of slack: macOS rounds the opened box's height to 255 for a hint of 256, with
        # every row still unclipped (checked above).
        self.assertGreaterEqual(panel.form.height() + 1, panel.form.minimumSizeHint().height())
        headers = [
            f for f in box.findChildren(QtWidgets.QFrame, options=QtCore.Qt.FindDirectChildrenOnly)
            if f.findChildren(QtWidgets.QToolButton, options=QtCore.Qt.FindDirectChildrenOnly)
        ]
        self.assertTrue(headers, "no header frame")
        self.assertTrue(all(f.isHidden() for f in headers), "the header with its fold button still shows")

    def testAnOpenBoxIsLeftAsItIs(self):
        """An open first box: showGroupBox changes nothing (its height stays)."""
        panel = FoldPanel()
        Gui.Control.showDialog(panel)
        box = taskBox(panel.form)
        fc.pump(0.6)
        self.assertIs(box.property("groupVisible"), True)
        height = box.height()
        QtCore.QMetaObject.invokeMethod(box, "showGroupBox")
        fc.pump(0.3)
        self.assertEqual(box.height(), height)
        self.assertTrue(panel.rows[-1].isVisible())
