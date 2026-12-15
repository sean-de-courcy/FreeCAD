# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

"""The Features and Parts lists of a Part Studio (FreeCAD-CH ops#602, ops#1419;
notes/features-dock-design.md, notes/gui-oneshot-design.md).

The shell's left panel (chshell/panel.py) shows the studio's features in history order with one
roll-back bar, and the studio's parts. The order and the bar are PartDesign.studioSequence and
rollStudioTo, which TestStudioSequence covers; the rows are PartDesignGui.featureRows and
partRows; these tests drive the lists: the rows and the bar row, dragging the bar (one undo
step), the context menu, selection both ways, an edit locking the bar, and the Parts list's rows
and eye.

The module's functions are the other GUI tests' way to the shell's lists (features(), parts(),
rowLabels(), popup()...).

The model is TestStudioSequence's interleaved one (designed: two Bodies, a box on the other's
face, pockets from the other Body's sketch). Off screen: QT_QPA_PLATFORM=offscreen
(notes/build.md)."""

import time
import unittest

import FreeCAD as App
import FreeCADGui as Gui
import PartDesign
import Sketcher
from PySide import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from PartDesignTests.TestStudioSequence import faceAt, sketch

V = App.Vector
# The Features list's item roles (chshell/features.py); every item has type 0
NAME = QtCore.Qt.UserRole  # the object's name; "" for the bar and the group header
KIND = QtCore.Qt.UserRole + 1  # "default", "feature", "bar", "group", "folder"
EYE = QtCore.Qt.UserRole + 2  # 0 none, 1 shown, 2 hidden
HELD = QtCore.Qt.UserRole + 3  # below the bar
STATUS = QtCore.Qt.UserRole + 4  # "", "error", "warning"
SUPPRESSED = QtCore.Qt.UserRole + 5
EDITED = QtCore.Qt.UserRole + 6  # the feature in edit
MARK = QtCore.Qt.UserRole + 7  # "parent" / "child" while dependencies are shown
# The Parts list's item roles (chshell/parts.py), on column 0
PART_NAME = QtCore.Qt.UserRole
PART_PIECE = QtCore.Qt.UserRole + 1
FEATURES_LIST = "User parameter:BaseApp/Preferences/Shell/FeatureList"


def shell():
    """The window's shell (chshell.shell.Shell), or None."""
    import chshell

    return chshell.get()


def features():
    """The shell's Features view (chshell.features.FeaturesView): .list, .title, .filter,
    .errors; None without a shell."""
    found = shell()
    return found.left.features if found is not None else None


def parts():
    """The shell's Parts view (chshell.parts.PartsView): .tree, .title; None without a shell."""
    found = shell()
    return found.left.parts if found is not None else None


def featureList():
    """The Features list (a QListWidget, "featureList")."""
    return features().list


def partsList():
    """The Parts list (a QTreeWidget, "partList": the name in column 0, the eye in column 1)."""
    return parts().tree


def isBar(item):
    return item.data(KIND) == "bar"


def isDefault(item):
    """A default geometry row, or their group's header."""
    return item.data(KIND) in ("default", "group")


def listsShow(doc):
    """Whether the lists are shown and are doc's (the shell follows the active document)."""
    view = features()
    return view is not None and view.isVisible() and view.doc_name == doc.Name


def showLists(doc, timeout=5.0):
    """Makes doc the active document and waits for the shell's lists to show it."""
    if App.ActiveDocument is not doc:
        App.setActiveDocument(doc.Name)
    return waitFor(lambda: listsShow(doc), timeout)


def rowLabels(widget=None):
    """The Features rows' labels, the bar as "|", without the default geometry at the top."""
    widget = widget or featureList()
    out = []
    for i in range(widget.count()):
        item = widget.item(i)
        if isDefault(item):
            continue
        out.append("|" if isBar(item) else item.text())
    return out


def rowItem(label, widget=None):
    """The Features row (not the bar) with this label, or None."""
    widget = widget or featureList()
    for i in range(widget.count()):
        item = widget.item(i)
        if not isBar(item) and item.data(KIND) != "group" and item.text() == label:
            return item
    return None


def barItem(widget=None):
    """The bar's row, or None."""
    widget = widget or featureList()
    for i in range(widget.count()):
        if isBar(widget.item(i)):
            return widget.item(i)
    return None


def partLabels(widget=None):
    """The Parts rows' labels."""
    widget = widget or partsList()
    return [widget.topLevelItem(i).text(0) for i in range(widget.topLevelItemCount())]


def partItem(label, widget=None):
    """The Parts row with this label, or None."""
    widget = widget or partsList()
    for i in range(widget.topLevelItemCount()):
        if widget.topLevelItem(i).text(0) == label:
            return widget.topLevelItem(i)
    return None


def popup(widget, pos, text=None, enabled=None, after=None):
    """Sends a context-menu request at pos to widget (a list of the shell) and chooses the entry
    with this text, as a click on it does (a disabled entry is not chosen); returns the menu's
    entries' texts, separators left out. enabled, a dict, gets each entry's enabled state by its
    text. after() is called once the entry has run, before any further event. The shell's menu
    entries have no object name: they are known by their text."""
    texts = []
    tries = [0]

    def answer():
        menu = QtWidgets.QApplication.activePopupWidget()
        if not isinstance(menu, QtWidgets.QMenu):
            tries[0] += 1
            if tries[0] < 40:
                QtCore.QTimer.singleShot(50, answer)
            return
        chosen = None
        for action in menu.actions():
            if action.isSeparator():
                continue
            texts.append(action.text())
            if enabled is not None:
                enabled[action.text()] = action.isEnabled()
            if text is not None and action.text() == text and action.isEnabled():
                chosen = action
        if chosen is not None:
            menu.setActiveAction(chosen)
            QTest.keyClick(menu, QtCore.Qt.Key_Return)
        if menu.isVisible():
            menu.close()

    QtCore.QTimer.singleShot(50, answer)
    widget.customContextMenuRequested.emit(pos)
    tries[0] = 1000  # no menu opened: don't answer a later one
    if after is not None:
        after()
    pump(0.2)
    return texts


def pump(seconds=0.1):
    end = time.monotonic() + seconds
    while True:
        QtWidgets.QApplication.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.01)


def waitFor(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        pump(0.05)
    return bool(condition())


def mouse(widget, kind, pos, buttons, modifiers=QtCore.Qt.NoModifier):
    button = QtCore.Qt.LeftButton if kind != QtCore.QEvent.MouseMove else QtCore.Qt.NoButton
    event = QtGui.QMouseEvent(
        kind,
        QtCore.QPointF(pos),
        QtCore.QPointF(widget.mapToGlobal(pos)),
        button,
        buttons,
        modifiers,
    )
    QtWidgets.QApplication.sendEvent(widget, event)


class TestFeaturesViewGui(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("FeaturesView")
        self.doc.UndoMode = 1
        Gui.Selection.clearSelection()
        Gui.activateWorkbench("PartDesignWorkbench")
        # The shell's lists follow the active document
        self.assertTrue(showLists(self.doc), "the shell's lists don't show the document")
        self.list = featureList()
        self.parts = partsList()
        self.build()
        self.assertTrue(waitFor(lambda: self.rows() == self.expected), self.rows())

    def tearDown(self):
        guiDoc = Gui.getDocument(self.doc.Name)
        if guiDoc.getInEdit():
            guiDoc.resetEdit()
            pump()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            pump()
        Gui.Selection.clearSelection()
        App.closeDocument(self.doc.Name)
        Gui.activateWorkbench("PartDesignWorkbench")
        pump()

    def view(self):
        """The shell's Features view (its .title, .filter, .errors and .list)."""
        return features()

    def build(self):
        doc = self.doc
        self.body1 = doc.addObject("PartDesign::Body", "Body1")
        self.body2 = doc.addObject("PartDesign::Body", "Body2")
        self.skA = sketch(self.body1, "SkA", (0, 0, 20, 10))
        self.padA = self.body1.newObject("PartDesign::Pad", "PadA")
        self.padA.Profile = self.skA
        self.padA.Length = 5
        doc.recompute()
        self.box = self.body2.newObject("PartDesign::AdditiveBox", "Box")
        self.box.Length = self.box.Width = 6
        self.box.Height = 3
        self.box.AttachmentSupport = [(self.padA, faceAt(self.padA, 5))]
        self.box.MapMode = "FlatFace"
        self.box.AttachmentOffset = App.Placement(V(2, 2, 0), App.Rotation())
        doc.recompute()
        self.skB = sketch(self.body2, "SkB", (6, 2, 12, 6), z=8)
        self.pocket1 = self.body1.newObject("PartDesign::Pocket", "Pocket1")
        self.pocket1.Profile = self.skB
        self.pocket1.Type = "ThroughAll"
        self.pocket1.SideType = "Symmetric"
        self.pocketB = self.body2.newObject("PartDesign::Pocket", "PocketB")
        self.pocketB.Profile = self.skB
        self.pocketB.Type = "ThroughAll"
        self.pocketB.SideType = "Symmetric"
        doc.recompute()
        self.expected = ["SkA", "PadA", "Box", "SkB", "Pocket1", "PocketB", "|"]

    def rows(self):
        """The rows' labels, the bar as "|", without the default geometry rows at the top."""
        return rowLabels(self.list)

    def defaultRows(self):
        """The default geometry rows' labels (ops#640 rank 33)."""
        return [
            self.list.item(i).text()
            for i in range(self.list.count())
            if self.list.item(i).data(KIND) == "default"
        ]

    def barItem(self):
        item = barItem(self.list)
        if item is None:
            raise AssertionError("no bar row")
        return item

    def held(self, label):
        """Whether the row is below the bar (drawn grey and italic: chshell/features.py)."""
        return bool(self.item(label).data(HELD))

    def status(self, label):
        """The row's status: "", "error" (drawn red) or "warning"."""
        return self.item(label).data(STATUS) or ""

    def tips(self):
        return [b.Tip.Name if b.Tip else None for b in (self.body1, self.body2)]

    def rowRect(self, label):
        item = rowItem(label, self.list)
        if item is None:
            raise AssertionError(f"no row {label}")
        return self.list.visualItemRect(item)

    def barRect(self):
        return self.list.visualItemRect(TestFeaturesViewGui.barItem(self))

    def dragBarAfter(self, label):
        viewport = self.list.viewport()
        start = self.barRect().center()
        target = self.rowRect(label)
        end = QtCore.QPoint(target.center().x(), target.bottom() - 1)
        mouse(viewport, QtCore.QEvent.MouseButtonPress, start, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseMove, end, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, end, QtCore.Qt.NoButton)
        pump(0.2)

    def menuAction(self, label, text):
        """Opens the row's context menu and chooses its entry text; the entry's enabled state,
        in a list (empty: no such entry)."""
        enabled = {}
        popup(self.list, TestFeaturesViewGui.rowRect(self, label).center(), text, enabled)
        return [enabled[text]] if text in enabled else []

    # ------------------------------------------------------------------------- rows and bar

    def testRowsInHistoryOrder(self):
        self.assertEqual(self.rows(), self.expected)
        # The tooltip names the row's Body
        self.assertIn("Body2", self.item("Box").toolTip())

    def testDragTheBar(self):
        undo = self.doc.UndoCount
        self.dragBarAfter("Box")
        self.assertEqual(self.tips(), ["PadA", "Box"])
        self.assertEqual(self.doc.UndoCount, undo + 1)
        self.assertTrue(
            waitFor(lambda: self.rows() == ["SkA", "PadA", "Box", "|", "SkB", "Pocket1", "PocketB"])
        )
        # Held rows (drawn grey and italic)
        self.assertFalse(self.held("Box"))
        self.assertTrue(self.held("Pocket1"))
        self.assertTrue(self.held("PocketB"))
        # One undo step takes both Bodies back
        self.doc.undo()
        self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
        self.assertTrue(waitFor(lambda: self.rows() == self.expected))

    def testDragTheBarToTheTop(self):
        viewport = self.list.viewport()
        start = self.barRect().center()
        end = QtCore.QPoint(self.rowRect("SkA").center().x(), self.rowRect("SkA").top() + 1)
        mouse(viewport, QtCore.QEvent.MouseButtonPress, start, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseMove, end, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, end, QtCore.Qt.NoButton)
        pump(0.2)
        self.assertEqual(self.tips(), [None, None])
        self.assertTrue(waitFor(lambda: self.rows()[0] == "|"))

    def testMenuRolls(self):
        self.assertEqual(self.menuAction("Pocket1", "Roll to here"), [True])
        self.assertEqual(self.tips(), ["Pocket1", "Box"])
        self.assertTrue(waitFor(lambda: self.rows().index("|") == 5))
        self.assertEqual(self.menuAction("SkA", "Roll to end"), [True])
        self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
        self.assertTrue(waitFor(lambda: self.rows() == self.expected))

    def testEditLocksTheBar(self):
        guiDoc = Gui.getDocument(self.doc.Name)
        guiDoc.setEdit(self.padA, 0)
        pump(0.3)
        undo = self.doc.UndoCount
        self.dragBarAfter("PadA")
        self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
        self.assertEqual(self.doc.UndoCount, undo)
        # The menu's Roll to here is refused the same way (the entry stays lit; the status bar
        # says why)
        self.menuAction("PadA", "Roll to here")
        self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
        self.assertEqual(self.doc.UndoCount, undo)
        self.assertIn("while a dialog or an edit is open", self.message())

    # ---------------------------------------------------------------------------- selection

    def testSelectionBothWays(self):
        rect = self.rowRect("Box")
        viewport = self.list.viewport()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, rect.center(), QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, rect.center(), QtCore.Qt.NoButton)
        pump(0.1)
        self.assertEqual([o.Name for o in Gui.Selection.getSelection()], ["Box"])
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, "Body1", "Pocket1.")
        self.assertTrue(
            waitFor(lambda: [i.text() for i in self.list.selectedItems()] == ["Pocket1"])
        )

    def testSelectionAcrossLists(self):
        """Review props602s-r1, finding 1: a click in one list deselects the other's rows."""
        self.assertTrue(waitFor(lambda: self.parts.topLevelItemCount() == 2))
        rect = self.parts.visualItemRect(self.parts.topLevelItem(0))
        viewport = self.parts.viewport()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, rect.center(), QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, rect.center(), QtCore.Qt.NoButton)
        pump(0.1)
        self.assertEqual([o.Name for o in Gui.Selection.getSelection()], ["Body1"])
        rect = self.rowRect("Box")
        viewport = self.list.viewport()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, rect.center(), QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, rect.center(), QtCore.Qt.NoButton)
        self.assertTrue(
            waitFor(lambda: not self.parts.selectedItems()),
            "Parts rows still selected: %s" % [i.text(0) for i in self.parts.selectedItems()],
        )
        self.assertEqual([o.Name for o in Gui.Selection.getSelection()], ["Box"])

    def testFacePickHighlightsItsPart(self):
        """Selection parity SQ6: a face or edge picked highlights its feature's row and its part's
        row; the selection stays the element; a whole feature picked highlights no part."""
        self.assertTrue(waitFor(lambda: self.parts.topLevelItemCount() == 2))
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, "Body1", "Pocket1.Face1")
        self.assertTrue(waitFor(lambda: [i.text(0) for i in self.parts.selectedItems()] == ["Body1"]))
        self.assertEqual([i.text() for i in self.list.selectedItems()], ["Pocket1"])
        sel = Gui.Selection.getSelectionEx()
        self.assertEqual([(s.ObjectName, tuple(s.SubElementNames)) for s in sel], [("Pocket1", ("Face1",))])
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, "Box", "Edge1")
        self.assertTrue(waitFor(lambda: [i.text(0) for i in self.parts.selectedItems()] == ["Body2"]))
        Gui.Selection.clearSelection()
        self.assertTrue(waitFor(lambda: not self.parts.selectedItems()))
        Gui.Selection.addSelection(self.doc.Name, "Body1", "Pocket1.")
        self.assertTrue(waitFor(lambda: [i.text() for i in self.list.selectedItems()] == ["Pocket1"]))
        pump(0.3)
        self.assertEqual([i.text(0) for i in self.parts.selectedItems()], [])

    def testShiftSelectionShrinks(self):
        """Review props602-r1fix R2: the rows follow the app's selection without committing a
        Shift range, so a second Shift+click shrinks it."""
        viewport = self.list.viewport()

        def click(label, modifiers=QtCore.Qt.NoModifier):
            # QTest sets the application's modifiers, which a Shift range reads
            QTest.mouseClick(viewport, QtCore.Qt.LeftButton, modifiers, self.rowRect(label).center())
            pump(0.1)

        click("SkA")
        click("Pocket1", QtCore.Qt.ShiftModifier)
        click("Box", QtCore.Qt.ShiftModifier)
        self.assertEqual([i.text() for i in self.list.selectedItems()], ["SkA", "PadA", "Box"])
        self.assertEqual(
            sorted(o.Name for o in Gui.Selection.getSelection()), ["Box", "PadA", "SkA"]
        )

    def testEmptyStudioHasNoBar(self):
        """Review props602s-r1, finding 2: a document with no Body shows no bar row."""
        other = App.newDocument("FeaturesViewEmpty")
        try:
            Gui.getDocument(other.Name)
            App.setActiveDocument(other.Name)
            Gui.ActiveDocument = Gui.getDocument(other.Name)
            self.assertTrue(waitFor(lambda: listsShow(other) and self.list.count() == 0))
        finally:
            App.closeDocument(other.Name)

    # ---------------------------------------------------------------------------- the parts

    def testPartsList(self):
        def partRows():
            return [self.parts.topLevelItem(i).text(0) for i in range(self.parts.topLevelItemCount())]

        self.assertTrue(waitFor(lambda: partRows() == ["Body1", "Body2"]))
        loose = self.doc.addObject("Part::Box", "Loose")
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: partRows() == ["Body1", "Body2", "Loose"]))
        # A Cut's tools are part of the Cut
        tool = self.doc.addObject("Part::Box", "Tool")
        cut = self.doc.addObject("Part::Cut", "Cut")
        cut.Base = loose
        cut.Tool = tool
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: partRows() == ["Body1", "Body2", "Cut"]))
        # The eye shows and hides
        item = self.parts.topLevelItem(0)
        self.assertTrue(self.body1.Visibility)
        rect = self.parts.visualItemRect(item)
        eye = QtCore.QPoint(self.parts.header().sectionPosition(1) + 4, rect.center().y())
        viewport = self.parts.viewport()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, eye, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, eye, QtCore.Qt.NoButton)
        self.assertTrue(waitFor(lambda: not self.body1.Visibility))

    # ------------------------------------------------------------------- dragging rows (ops#632)

    def dragRowTo(self, label, target, below):
        """Drags the row label onto target's lower (below) or upper half."""
        viewport = self.list.viewport()
        start = self.rowRect(label).center()
        rect = self.rowRect(target)
        end = QtCore.QPoint(rect.center().x(), rect.bottom() - 1 if below else rect.top() + 1)
        far = QtCore.QPoint(start.x(), start.y() + QtWidgets.QApplication.startDragDistance() + 2)
        mouse(viewport, QtCore.QEvent.MouseButtonPress, start, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseMove, far, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseMove, end, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, end, QtCore.Qt.NoButton)
        pump(0.3)

    def message(self):
        """The status bar's text: MainWindow::showMessage writes to a label in it."""
        bar = Gui.getMainWindow().statusBar()
        return " ".join([bar.currentMessage()] + [l.text() for l in bar.findChildren(QtWidgets.QLabel)])

    def testDragARow(self):
        """Body2's Pocket dragged above Body1's: the list is the dropped order, in one undo step,
        and the shapes are unchanged."""
        undo = self.doc.UndoCount
        self.dragRowTo("PocketB", "Pocket1", below=False)
        moved = ["SkA", "PadA", "Box", "SkB", "PocketB", "Pocket1", "|"]
        self.assertTrue(waitFor(lambda: self.rows() == moved))
        self.assertEqual(self.doc.UndoCount, undo + 1)
        self.assertEqual([o.Name for o in self.doc.Objects if not o.isValid()], [])
        self.assertAlmostEqual(self.body1.Shape.Volume, (200 - 24) * 5, places=3)
        self.assertAlmostEqual(self.body2.Shape.Volume, 108 - 24, places=3)
        self.doc.undo()
        self.assertTrue(waitFor(lambda: self.rows() == self.expected))

    def testDragARowBelowTheBar(self):
        """Rolled back after Box: Body2's sketch dragged above the bar is listed there, and its
        Pocket dragged below the bar is held there."""
        self.dragBarAfter("Box")
        self.assertEqual(self.tips(), ["PadA", "Box"])
        self.dragRowTo("SkB", "Box", below=True)
        self.assertTrue(
            waitFor(lambda: self.rows() == ["SkA", "PadA", "Box", "SkB", "|", "Pocket1", "PocketB"])
        )
        # Dropped below the bar: held, where it was dropped
        self.dragRowTo("PocketB", "Pocket1", below=False)
        self.assertTrue(
            waitFor(lambda: self.rows() == ["SkA", "PadA", "Box", "SkB", "|", "PocketB", "Pocket1"])
        )
        self.assertEqual(self.tips(), ["PadA", "Box"])

    def testBrokenReadDropParksAndComesBack(self):
        """Body1's Pocket reads Body2's sketch: dragged to the top it is not refused (RO1, ops#647:
        Onshape never refuses a drag); it moves in one undo step, its read parked, and fails
        alone. Dragged back below the sketch, it recovers by itself."""
        undo = self.doc.UndoCount
        self.dragRowTo("Pocket1", "SkA", below=False)
        moved = ["Pocket1", "SkA", "PadA", "Box", "SkB", "PocketB", "|"]
        self.assertTrue(waitFor(lambda: self.rows() == moved), self.rows())
        self.assertEqual(self.doc.UndoCount, undo + 1)
        pocket = self.doc.getObject("Pocket1")
        self.assertFalse(pocket.isValid())
        self.assertEqual([o.Name for o in self.doc.Objects if not o.isValid() and o is not pocket
                          and o.isDerivedFrom("PartDesign::Feature")], [])
        self.dragRowTo("Pocket1", "PocketB", below=False)
        self.assertTrue(waitFor(lambda: self.rows() == self.expected), self.rows())
        self.assertTrue(waitFor(lambda: pocket.isValid()))

    def testDragSeveralRows(self):
        """Two selected rows dragged together: a click on one of them keeps the selection for the
        drag; rows of two Bodies are refused."""
        self.item("PadA").setSelected(True)
        self.item("Box").setSelected(True)
        pump()
        undo = self.doc.UndoCount
        self.dragRowTo("Box", "SkA", below=False)
        self.assertTrue(waitFor(lambda: "one part at a time" in self.message()))
        self.assertEqual(self.rows(), self.expected)
        self.assertEqual(self.doc.UndoCount, undo)
        # A click without a drag on a row of the selection selects it alone
        viewport = self.list.viewport()
        point = self.rowRect("Box").center()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton)
        pump()
        self.assertEqual([item.text() for item in self.list.selectedItems()], ["Box"])

    def partRows(self):
        return [self.parts.topLevelItem(i).text(0) for i in range(self.parts.topLevelItemCount())]

    def acceptDeletePart(self):
        """OK in the Delete part dialog a Delete on a part opens (ops#640 rank 30)."""
        from PartDesignTests.TestExpressionFieldsGui import taskButton

        self.assertTrue(waitFor(lambda: Gui.Control.activeDialog()), "no Delete part dialog")
        Gui.Control.showTaskView()
        self.assertTrue(waitFor(lambda: taskButton(QtWidgets.QDialogButtonBox.Ok) is not None))
        taskButton(QtWidgets.QDialogButtonBox.Ok).click()
        self.assertTrue(waitFor(lambda: not Gui.Control.activeDialog()), "the dialog stays")
        pump(0.2)

    def testPartFollowsTheHistory(self):
        """ops#635 (report 10): a Body is a part only while a solid feature above its bar makes it.
        Its new-part Pad deleted from the list, it leaves the Parts list, and its Body goes, the
        sketch staying in Body1 (ops#640 rank 30, F50); undo brings it back; the bar at the top
        leaves no part, as in Onshape."""
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]))
        self.doc.openTransaction("New part")
        skC = sketch(self.body1, "SkC", (40, 0, 50, 10))
        padC = self.body1.newObject("PartDesign::Pad", "PadC")
        padC.Profile = skC
        padC.Length = 4
        body3 = PartDesign.newPartFrom(padC)
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertEqual([o.Name for o in body3.Group], ["SkC", "PadC"])
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2", body3.Label]))
        name, label = body3.Name, body3.Label

        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, padC.Name)
        self.assertEqual(self.menuAction("PadC", "Delete"), [True])
        self.doc.recompute()
        self.assertIsNone(self.doc.getObject("PadC"))
        self.assertIsNone(self.doc.getObject(name))
        self.assertIs(skC.getParentGeoFeatureGroup(), self.body1)
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]), self.partRows())
        self.assertIn("SkC", self.rows())

        self.doc.undo()
        self.doc.recompute()
        body3 = self.doc.getObject(name)
        self.assertEqual([o.Name for o in body3.Group], ["SkC", "PadC"])
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2", label]))

        # The bar at the top: no part exists yet; at the end, all three again
        self.dragBarAfter("SkA")
        self.assertTrue(waitFor(lambda: self.partRows() == []), self.partRows())
        self.assertEqual(self.menuAction("SkA", "Roll to end"), [True])
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2", body3.Label]))

    def testDeletePart(self):
        """ops#635 (report 11): Delete on a part makes a Delete part feature at the bar; the Body and
        its features stay; undo brings the part back."""
        skC = sketch(self.body1, "SkC", (40, 0, 50, 10))
        padC = self.body1.newObject("PartDesign::Pad", "PadC")
        padC.Profile = skC
        padC.Length = 4
        body3 = PartDesign.newPartFrom(padC)
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2", body3.Label]))

        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, body3.Name)
        Gui.runCommand("Std_Delete")
        self.acceptDeletePart()
        # The command recomputes (review prs464e2-r1, Sonnet T4, Opus T3)
        self.assertTrue(waitFor(lambda: body3.Shape.isNull() and "Touched" not in body3.State))
        self.assertIsNotNone(self.doc.getObject(body3.Name))
        self.assertEqual(body3.Tip.TypeId, "PartDesign::DeletePart")
        self.assertEqual([o.Name for o in body3.Group][:2], ["SkC", "PadC"])
        self.assertTrue(body3.Shape.isNull())
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]), self.partRows())
        self.assertIn(body3.Tip.Label, self.rows())

        self.doc.undo()
        self.doc.recompute()
        self.assertIs(body3.Tip, padC)
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2", body3.Label]))

    def testDeletePartForcedWithAnother(self, readFirst=False):
        """Reviews prs464e2-r2 R2-1, r3 R3-1: Std_Delete of two parts, one read whole by a binder;
        its "might break" dialog answered Yes removes that one with its features (as before), the
        other gets a Delete part, in either selection order, and no feature is left outside a
        Body."""
        skC = sketch(self.body1, "SkC", (40, 0, 50, 10))
        padC = self.body1.newObject("PartDesign::Pad", "PadC")
        padC.Profile = skC
        padC.Length = 4
        body3 = PartDesign.newPartFrom(padC)
        binder = self.doc.addObject("PartDesign::SubShapeBinder", "Binder")
        binder.Support = [(self.body2, "")]
        self.doc.recompute()
        names = (body3.Name, self.body2.Name)

        def answer():
            box = QtWidgets.QApplication.activeModalWidget()
            if not isinstance(box, QtWidgets.QMessageBox):
                QtCore.QTimer.singleShot(50, answer)
                return
            box.button(QtWidgets.QMessageBox.Yes).click()

        QtCore.QTimer.singleShot(50, answer)
        Gui.Selection.clearSelection()
        order = (self.body2.Name, body3.Name) if readFirst else names
        for name in order:
            Gui.Selection.addSelection(self.doc.Name, name)
        Gui.runCommand("Std_Delete")
        pump(0.3)
        self.acceptDeletePart()
        self.doc.recompute()
        self.assertIsNone(self.doc.getObject(names[1]))
        self.assertIs(self.doc.getObject(names[0]), body3)
        self.assertEqual(body3.Tip.TypeId, "PartDesign::DeletePart")
        stray = [
            o.Name
            for o in self.doc.Objects
            if o.isDerivedFrom("PartDesign::Feature")
            and not (o.getParentGeoFeatureGroup() or o).isDerivedFrom("PartDesign::Body")
        ]
        self.assertEqual(stray, [])

    def newPart(self):
        skC = sketch(self.body1, "SkC", (40, 0, 50, 10))
        padC = self.body1.newObject("PartDesign::Pad", "PadC")
        padC.Profile = skC
        padC.Length = 4
        body3 = PartDesign.newPartFrom(padC)
        self.doc.recompute()
        return body3

    def testDeletePartWithAllItsFeatures(self, bodyFirst=True):
        """Review s33e2 F1: a Body selected with every one of its features (a range in the tree)
        is deleted outright, in either selection order: no Body or Delete part is left."""
        body3 = self.newPart()
        name = body3.Name
        members = [o.Name for o in body3.Group]
        Gui.Selection.clearSelection()
        order = [name] + members if bodyFirst else members + [name]
        for obj in order:
            Gui.Selection.addSelection(self.doc.Name, obj)
        Gui.runCommand("Std_Delete")
        pump(0.2)
        self.doc.recompute()
        self.assertIsNone(self.doc.getObject(name))
        for obj in members:
            self.assertIsNone(self.doc.getObject(obj))
        self.assertEqual(self.doc.findObjects("PartDesign::DeletePart"), [])

    def testDeletePartWithAllItsFeaturesBodyLast(self):
        self.testDeletePartWithAllItsFeatures(bodyFirst=False)

    def testDeleteADeletedPartAgain(self):
        """Review s33e2 F2: Delete on a part deleted already removes the Body with its features."""
        body3 = self.newPart()
        name = body3.Name
        for again in (False, True):
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(self.doc.Name, name)
            Gui.runCommand("Std_Delete")
            pump(0.2)
            if not again:
                self.acceptDeletePart()
        self.doc.recompute()
        self.assertIsNone(self.doc.getObject(name))
        self.assertIsNone(self.doc.getObject("PadC"))
        self.assertEqual(self.doc.findObjects("PartDesign::DeletePart"), [])

    def testDeletePartForcedWithAnotherFirst(self):
        """The same, the binder's Body selected first (review prs464e2-r3, R3-1)."""
        self.testDeletePartForcedWithAnother(readFirst=True)

    # ------------------------------------------------- the Onshape experiment (ops#640, sff13)

    def watchModals(self):
        """Closes (No) every modal box that opens from now on, and returns their texts."""
        seen = []

        def close():
            box = QtWidgets.QApplication.activeModalWidget()
            if isinstance(box, QtWidgets.QMessageBox):
                seen.append(box.text())
                box.button(QtWidgets.QMessageBox.No).click()
            if self._watching:
                QtCore.QTimer.singleShot(50, close)

        self._watching = True
        self.addCleanup(setattr, self, "_watching", False)
        QtCore.QTimer.singleShot(50, close)
        return seen

    def popupAction(self, widget, pos, text):
        """Sends a context-menu request at pos to widget (a list) and chooses the entry text;
        returns the menu's entries' texts (popup())."""
        return popup(widget, pos, text)

    def partRect(self, label):
        item = partItem(label, self.parts)
        if item is None:
            raise AssertionError(f"no part {label}")
        return self.parts.visualItemRect(item)

    def item(self, label):
        item = rowItem(label, self.list)
        if item is None:
            raise AssertionError(f"no row {label}")
        return item

    def testListsStayWhileASketchIsEdited(self):
        """Onshape keeps its Feature list while a sketch is edited: opening a Body's sketch (the
        Sketcher workbench) keeps the lists, and so does closing it (survey 35)."""
        guiDoc = Gui.getDocument(self.doc.Name)
        guiDoc.setEdit(self.skA)
        self.assertTrue(waitFor(lambda: Gui.activeWorkbench().name() == "SketcherWorkbench"))
        pump(0.2)
        self.assertTrue(listsShow(self.doc))
        # The edit rolls the studio back to the sketch, as Onshape's does: what comes after it is
        # held, and the bar stands right below the edited row
        rolled = ["SkA", "|", "PadA", "Box", "SkB", "Pocket1", "PocketB"]
        self.assertTrue(waitFor(lambda: self.rows() == rolled), self.rows())
        guiDoc.resetEdit()
        self.assertTrue(waitFor(lambda: Gui.activeWorkbench().name() == "PartDesignWorkbench"))
        self.assertTrue(waitFor(lambda: listsShow(self.doc)))
        self.assertTrue(waitFor(lambda: self.rows() == self.expected), self.rows())

    def testHeaderCounts(self):
        """Onshape's 'Features (n)' and the Parts section's count (ref-D #14, #30)."""
        title = self.view().title
        self.assertTrue(waitFor(lambda: title.text() == "Features (6)"), title.text())
        partsTitle = parts().title
        self.assertTrue(waitFor(lambda: partsTitle.text() == "Parts (2)"), partsTitle.text())
        self.doc.removeObject(self.pocketB.Name)
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: title.text() == "Features (5)"))

    def testErrorRows(self):
        """A failed row's name is red (its status is "error") and its hover gives the message,
        with the failure it comes from; the header's error icon counts the failed rows and,
        pressed, shows only them (blind test F38, F45; ref-D #24)."""
        errors = self.view().errors
        self.assertFalse(errors.isVisible())
        self.assertEqual(self.status("PadA"), "")
        # The base pad fails on its own (no length); the box on its face fails through it
        self.padA.Length = 0
        self.doc.recompute()
        self.assertIn("Invalid", self.padA.State)
        self.assertIn("Invalid", self.box.State)
        failed = [o.Label for o in self.doc.Objects if "Invalid" in o.State and o.Label in self.expected]
        self.assertTrue(waitFor(lambda: errors.isVisible()))
        self.assertIn(str(len(failed)), errors.toolTip())
        self.assertTrue(waitFor(lambda: self.status("PadA") == "error"), self.status("PadA"))
        self.assertEqual(self.status("SkA"), "")
        pad = self.item("PadA")
        self.assertIn(self.padA.getStatusString(), pad.toolTip())
        self.assertIn("Caused by 'PadA'", self.item("Box").toolTip())
        self.assertNotIn("Caused by", self.item("SkA").toolTip())
        # Pressed: only the failed rows (and the bar)
        errors.click()
        pump()
        shown = [
            self.list.item(i).text()
            for i in range(self.list.count())
            if not self.list.item(i).isHidden() and not isBar(self.list.item(i))
        ]
        self.assertEqual(sorted(shown), sorted(failed))
        errors.click()
        pump()
        self.assertTrue(all(not self.list.item(i).isHidden() for i in range(self.list.count())))
        # Repaired: the icon goes, the row's status too
        self.padA.Length = 5
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: not errors.isVisible()))
        self.assertEqual(self.status("PadA"), "")

    def rename(self, view, oldLabel, newLabel, key=QtCore.Qt.Key_F2, modifiers=QtCore.Qt.NoModifier):
        """Renames the current row of view by the key (F2; Shift+N too in the Features list);
        newLabel None: Escape, nothing renamed."""
        view.setFocus()
        QTest.keyClick(view, key, modifiers)
        pump()
        # the shown one: an earlier rename's editor may wait for its deletion still
        editors = [e for e in view.viewport().findChildren(QtWidgets.QLineEdit) if e.isVisible()]
        editor = editors[0] if editors else None
        self.assertIsNotNone(editor, "no editor on the row")
        self.assertEqual(editor.text(), oldLabel)
        if newLabel is None:
            QTest.keyClick(editor, QtCore.Qt.Key_Escape)
        else:
            editor.setText(newLabel)
            QTest.keyClick(editor, QtCore.Qt.Key_Return)
        pump(0.2)

    def testRenameInTheLists(self):
        """Onshape's Rename (Shift+N, or F2 as in the tree) in both lists, one undo step each
        (survey 36, ref-D #17)."""
        self.list.setCurrentItem(self.item("PadA"))
        self.item("PadA").setSelected(True)
        undo = self.doc.UndoCount
        self.rename(self.list, "PadA", "Base pad")
        self.assertTrue(waitFor(lambda: self.padA.Label == "Base pad"))
        self.assertEqual(self.doc.UndoCount, undo + 1)
        self.assertEqual(self.doc.UndoNames[0], "Rename")
        self.assertTrue(waitFor(lambda: "Base pad" in self.rows()))
        # Shift+N opens the row's editor too (Escape: nothing renamed)
        self.list.setCurrentItem(self.item("Base pad"))
        self.rename(self.list, "Base pad", None, QtCore.Qt.Key_N, QtCore.Qt.ShiftModifier)
        self.assertEqual(self.padA.Label, "Base pad")
        self.assertEqual(self.doc.UndoCount, undo + 1)
        # A double-click still edits the feature, it doesn't rename
        self.assertFalse(self.list.editTriggers() & QtWidgets.QAbstractItemView.DoubleClicked)
        # The Parts list
        self.assertIsNotNone(partItem("Body2", self.parts))
        self.parts.setCurrentItem(partItem("Body2", self.parts), 0)
        self.rename(self.parts, "Body2", "Bracket")
        self.assertTrue(waitFor(lambda: self.body2.Label == "Bracket"))
        self.assertTrue(waitFor(lambda: "Bracket" in self.partRows()))
        self.doc.undo()
        self.doc.undo()
        self.assertEqual((self.padA.Label, self.body2.Label), ("PadA", "Body2"))
        self.assertTrue(waitFor(lambda: self.rows() == self.expected))

    def testRenameOnTheMacsKey(self):
        """With the Mac's keys (General/KeymapMacKeys) Return renames in both lists, as in the
        Mac's Finder, and F2 still does. The lists start the edit themselves: Qt's own rename key
        is Return on macOS, where F2 started nothing (the Mac's final pass on fork PR 725)."""
        general = App.ParamGet("User parameter:BaseApp/Preferences/General")
        had = general.GetBool("KeymapMacKeys", False)
        general.SetBool("KeymapMacKeys", True)
        try:
            self.list.setCurrentItem(self.item("PadA"))
            self.item("PadA").setSelected(True)
            self.rename(self.list, "PadA", "Base pad", QtCore.Qt.Key_Return)
            self.assertTrue(waitFor(lambda: self.padA.Label == "Base pad"))
            self.parts.setCurrentItem(partItem("Body2", self.parts), 0)
            self.rename(self.parts, "Body2", "Bracket", QtCore.Qt.Key_Return)
            self.assertTrue(waitFor(lambda: self.body2.Label == "Bracket"))
            self.assertTrue(waitFor(lambda: partItem("Bracket", self.parts) is not None))
            self.parts.setCurrentItem(partItem("Bracket", self.parts), 0)
            self.rename(self.parts, "Bracket", None)
        finally:
            general.SetBool("KeymapMacKeys", had)
        self.assertEqual((self.padA.Label, self.body2.Label), ("Base pad", "Bracket"))
        self.doc.undo()
        self.doc.undo()
        self.assertEqual((self.padA.Label, self.body2.Label), ("PadA", "Body2"))

    def testDeleteAsksNothing(self):
        """Onshape deletes a feature others use without a question: they stay and fail on the
        missing reference (ref-D #29; blind test F27, F28). A reader outside the Bodies (a
        spreadsheet) is still asked about."""
        seen = self.watchModals()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.body1.Name, "SkA.")
        Gui.runCommand("Std_Delete")
        pump(0.3)
        self.assertEqual(seen, [])
        self.assertIsNone(self.doc.getObject("SkA"))
        self.assertIn("Invalid", self.padA.State)
        self.doc.undo()
        self.doc.recompute()
        self.assertIsNotNone(self.doc.getObject("SkA"))
        # Deleting the box under Body2's pocket: nothing breaks, nothing asked (F28)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.body2.Name, "Box.")
        Gui.runCommand("Std_Delete")
        pump(0.3)
        self.assertEqual(seen, [])
        self.assertIsNone(self.doc.getObject("Box"))
        self.doc.undo()
        self.doc.recompute()
        # A spreadsheet reading the pad: asked (answered No), nothing deleted
        sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=PadA.Length")
        self.doc.recompute()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.body1.Name, "PadA.")
        Gui.runCommand("Std_Delete")
        pump(0.3)
        self.assertEqual(len(seen), 1)
        self.assertIsNotNone(self.doc.getObject("PadA"))

    def testFeatureMenu(self):
        """The row menu has Onshape's Rename, Show dependencies and Zoom to; Show dependencies
        marks the parents and children (not the base it merges with); the bar row and the empty
        space below the rows offer Roll to end (survey 37, ref-D #16 and 3.11)."""
        def marks():
            # MARK: "parent" (a row the feature reads), "child" (a row that reads it), or none
            return {
                self.list.item(i).text(): self.list.item(i).data(MARK)
                for i in range(self.list.count())
                if self.list.item(i).data(KIND) == "feature"
            }

        texts = self.popupAction(self.list, self.rowRect("Box").center(), "Show dependencies")
        wanted = ("Edit...", "Rename", "Roll to here", "Show dependencies", "Zoom to selection", "Delete")
        for text in wanted:
            self.assertIn(text, texts)
        # the box sits on the pad's face
        self.assertTrue(waitFor(lambda: marks()["PadA"] == "parent"), marks())
        self.assertFalse(marks()["SkA"])
        pump(0.5)  # the marks stay: nothing the menu or the rebuild leaves behind clears them
        self.assertEqual(marks()["PadA"], "parent")
        # Pocket1: its profile is a parent, the pad it is merged with isn't
        self.popupAction(self.list, self.rowRect("Pocket1").center(), "Show dependencies")
        self.assertTrue(waitFor(lambda: marks()["SkB"] == "parent"), marks())
        self.assertFalse(marks()["PadA"])
        # SkB: two children
        self.popupAction(self.list, self.rowRect("SkB").center(), "Show dependencies")
        self.assertTrue(
            waitFor(lambda: (marks()["Pocket1"], marks()["PocketB"]) == ("child", "child")), marks()
        )
        # A selection change clears the marks (checked last: the bar's menu first)
        self.list.clearSelection()
        self.item("SkA").setSelected(True)
        cleared = waitFor(lambda: not any(marks().values()), 2.0)
        left = marks()
        # The bar row: Roll to end
        self.dragBarAfter("PadA")
        self.assertNotEqual(self.tips(), ["Pocket1", "PocketB"])
        texts = self.popupAction(self.list, self.barRect().center(), "Roll to end")
        self.assertEqual(texts, ["Roll to end"])
        self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
        self.assertTrue(cleared, "a selection change leaves the dependency marks: %s" % left)

    def testSketchRowExportDxf(self):
        """Onshape's sketch row offers Export as DXF/DWG (onshape-facts DX8, gaps3 row 22): here
        Export DXF..., on a sketch row only; it runs Sketcher_ExportDxf on that sketch"""
        texts = self.popupAction(self.list, self.rowRect("PadA").center(), None)
        self.assertNotIn("Export DXF...", texts)
        self.assertIn("Delete", texts)
        # Triggered: the export's dialog opens for the row's sketch (it is closed unanswered)
        seen = []

        def close():
            box = QtWidgets.QApplication.activeModalWidget()
            if box is None:
                if len(seen) == 0:
                    QtCore.QTimer.singleShot(50, close)
                return
            import SketcherDxfGui

            target = SketcherDxfGui.export_target()
            seen.append((box.windowTitle(), target[0].Label if target else None))
            box.reject()

        QtCore.QTimer.singleShot(50, close)
        texts = self.popupAction(self.list, self.rowRect("SkB").center(), "Export DXF...")
        pump(0.3)
        self.assertIn("Export DXF...", texts)
        self.assertEqual(seen, [("Export DXF", "SkB")])

    def testSketchRowViewSketch(self):
        """ops#1397 V4 (Ward, 12-11, question 5): the camera stays put on sketch entry, as
        Onshape's, and a sketch's row offers View normal to sketch: the view turns normal to the
        sketch (the camera's orientation is the sketch's global rotation, its body's turn included);
        the sketch is not opened. A feature's row has no such entry."""
        texts = self.popupAction(self.list, self.rowRect("PadA").center(), None)
        self.assertIn("Show dependencies", texts)
        self.assertNotIn("View normal to sketch", texts)
        self.body2.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 30))
        self.doc.recompute()
        guiDoc = Gui.getDocument(self.doc.Name)
        view = guiDoc.ActiveView
        view.setAnimationEnabled(False)
        view.viewIsometric()
        pump(0.1)
        expected = self.skB.getGlobalPlacement().Rotation
        self.assertFalse(self.sameRotation(view.getCameraOrientation(), expected))
        texts = self.popupAction(self.list, self.rowRect("SkB").center(), "View normal to sketch")
        pump(0.2)
        self.assertIn("View normal to sketch", texts)
        self.assertTrue(
            self.sameRotation(view.getCameraOrientation(), expected),
            "%s, expected %s" % (view.getCameraOrientation().Q, expected.Q),
        )
        self.assertIsNone(guiDoc.getInEdit())

    @staticmethod
    def sameRotation(actual, expected, tolerance=1e-5):
        """Quaternions up to sign."""
        a, b = actual.Q, expected.Q
        return all(abs(x - y) < tolerance for x, y in zip(a, b)) or all(
            abs(x + y) < tolerance for x, y in zip(a, b)
        )

    def testSketchThatCouldNotSolveIsRed(self):
        """Onshape's list reads a sketch with conflicting constraints red (PL1d), though the sketch
        solves the rest and its pad builds (a warning, not an error, to the document): SkA's bottom
        line held Horizontal and then Vertical. Removing the Vertical brings the palette's colour
        back (ops#640). Red is the row's status "error" (chshell/features.py draws it)."""
        self.assertEqual(self.status("SkA"), "")
        self.skA.addConstraint(Sketcher.Constraint("Horizontal", 0))
        vertical = self.skA.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        self.assertIn(vertical + 1, self.skA.ConflictingConstraints)
        self.assertNotIn("Invalid", self.skA.State)
        self.assertTrue(self.padA.isValid(), "the pad builds on the rest of the sketch")
        self.assertTrue(waitFor(lambda: self.status("SkA") == "error"), self.status("SkA"))
        self.skA.delConstraint(vertical)
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.status("SkA") == ""), self.status("SkA"))

    def testSuppressedRowIsGreyAndNothingIsPending(self):
        """Round 8 (J13): PadA suppressed: its row's text is grey, as Onshape greys a suppressed
        row, and still struck through; the features that fail through it (the box on its face)
        are red, none is touched, and Refresh is grey, as Onshape has no needs-recompute state.
        Unsuppressed: the row has the palette's colour again and everything computes."""
        # A suppressed row is drawn grey and struck through (chshell/features.py, SUPPRESSED)
        self.assertFalse(self.item("PadA").data(SUPPRESSED))
        self.padA.Suppressed = True
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: bool(self.item("PadA").data(SUPPRESSED))))
        self.assertFalse(self.box.isValid())
        self.assertTrue(waitFor(lambda: self.status("Box") == "error"), self.status("Box"))
        self.assertEqual([o.Name for o in self.doc.Objects if "Touched" in o.State], [])
        pump()
        self.assertFalse(Gui.Command.get("Std_Refresh").isActive(), "Refresh is lit")
        self.padA.Suppressed = False
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: not self.item("PadA").data(SUPPRESSED)))
        self.assertEqual([o.Name for o in self.doc.Objects if not o.isValid()], [])

    def testPartsListShowsOnlyExistingParts(self):
        """Onshape lists a part only while its features make it: Body2 with its box suppressed
        makes nothing and isn't listed (blind test F37, report 10); merged into Body1 it isn't
        either, until the merge is undone (F26)."""
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]))
        self.box.Suppressed = True
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1"]), self.partRows())
        self.box.Suppressed = False
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]))
        self.doc.openTransaction("Merge")
        PartDesign.makeMerge(self.pocket1, [self.body2])
        self.doc.commitTransaction()
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1"]), self.partRows())
        self.doc.undo()
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]))

    def testBarByKeyboard(self):
        """Onshape: a click selects the bar, and Up and Down step it one row, one undo step each
        (ref-D 3.11; survey 42)."""
        viewport = self.list.viewport()
        point = self.barRect().center()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton)
        pump()
        # The bar picked (drawn in the accent colour): the list's bar_active
        self.assertTrue(self.list.bar_active)
        self.assertEqual(self.list.selectedItems(), [])
        self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
        undo = self.doc.UndoCount
        QTest.keyClick(self.list, QtCore.Qt.Key_Up)
        pump(0.2)
        self.assertTrue(waitFor(lambda: self.rows().index("|") == 5))
        self.assertEqual(self.tips(), ["Pocket1", "Box"])
        self.assertEqual(self.doc.UndoCount, undo + 1)
        QTest.keyClick(self.list, QtCore.Qt.Key_Up)
        pump(0.2)
        self.assertTrue(waitFor(lambda: self.rows().index("|") == 4))
        self.assertEqual(self.tips(), ["PadA", "Box"])
        QTest.keyClick(self.list, QtCore.Qt.Key_Down)
        self.assertTrue(waitFor(lambda: self.rows().index("|") == 5), self.rows())
        QTest.keyClick(self.list, QtCore.Qt.Key_Down)
        pump(0.2)
        self.assertTrue(waitFor(lambda: self.rows() == self.expected))
        self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
        # A row clicked: the bar isn't selected, the arrows move the selection again
        point = self.rowRect("PadA").center()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton)
        pump()
        self.assertFalse(self.list.bar_active)
        self.assertEqual([i.text() for i in self.list.selectedItems()], ["PadA"])

    def testPartsMenu(self):
        """A right-click on a part opens Onshape's part menu; Hide other parts hides every other
        part and nothing else (survey 38, blind test F47)."""
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]))
        texts = self.popupAction(self.parts, self.partRect("Body2").center(), "Hide other parts")
        wanted = ("Rename", "Hide", "Isolate", "Hide other parts", "Edit appearance...")
        for text in wanted + ("Zoom to selection", "Delete part"):
            self.assertIn(text, texts)
        self.assertTrue(waitFor(lambda: not self.body1.Visibility))
        self.assertTrue(self.body2.Visibility)
        # The right-clicked row became the selection
        self.assertEqual([i.text(0) for i in self.parts.selectedItems()], ["Body2"])

    def testRowProperties(self):
        """A row's Properties... opens the property editor on the row's object (S5: the property
        view is a developer panel, hidden by default; a row must reach it): the view shows,
        floating beside the list, and the row's feature is what it edits. The same on a part's
        row."""
        from chshell import util

        dock, _shown = util.developer_panel("Property view", show=False)
        self.assertIsNotNone(dock, "no property view")
        wasVisible, wasFloating = dock.isVisible(), dock.isFloating()
        dock.hide()
        pump(0.1)

        def restore():
            dock.setFloating(wasFloating)
            dock.setVisible(wasVisible)
            pump(0.1)

        self.addCleanup(restore)
        texts = self.popupAction(self.list, self.rowRect("PadA").center(), "Properties...")
        self.assertIn("Properties...", texts)
        self.assertLess(texts.index("Zoom to selection"), texts.index("Properties..."))
        self.assertLess(texts.index("Properties..."), texts.index("Delete"))
        self.assertTrue(waitFor(lambda: dock.isVisible()), "Properties... showed no property view")
        self.assertTrue(dock.isFloating(), "a property view shown for a row floats")
        # the row's selection goes through its Body (PadA under Body1); resolved, it is the pad
        selected = [s.Object.Name for s in Gui.Selection.getSelectionEx(self.doc.Name, 1)]
        self.assertEqual(selected, [self.padA.Name])
        # the editor holds the feature's properties: its Length row is there
        editors = dock.findChildren(QtWidgets.QTreeView)
        found = False
        for tree in editors:
            model = tree.model()
            if model is None:
                continue
            for top in range(model.rowCount()):
                group = model.index(top, 0)
                for row in range(model.rowCount(group)):
                    if model.index(row, 0, group).data() == "Length":
                        found = True
        self.assertTrue(found, "the property view does not show the pad's Length")
        # a part's row
        dock.hide()
        pump(0.1)
        texts = self.popupAction(self.parts, self.partRect("Body2").center(), "Properties...")
        self.assertIn("Properties...", texts)
        self.assertTrue(waitFor(lambda: dock.isVisible()))
        selected = [s.Object.Name for s in Gui.Selection.getSelectionEx(self.doc.Name, 1)]
        self.assertEqual(selected, [self.body2.Name])

    def testPartsMenuOnshapeItems(self):
        """The part menu has Onshape's Assign material, Export and Hide all parts (GB16, gaps3 rows
        11 and 17); Hide all parts hides every part and nothing else."""
        self.assertTrue(waitFor(lambda: self.partRows() == ["Body1", "Body2"]))
        sketches = (self.skA.Visibility, self.skB.Visibility)
        order = self.popupAction(self.parts, self.partRect("Body2").center(), "Hide all parts")
        for text in ("Assign material...", "Export...", "Hide all parts"):
            self.assertIn(text, order)
        # The shell's order (chshell/parts.py): material and appearance, the hides, then drawing
        # and export
        self.assertLess(order.index("Assign material..."), order.index("Edit appearance..."))
        self.assertLess(order.index("Edit appearance..."), order.index("Hide"))
        self.assertLess(order.index("Hide other parts"), order.index("Hide all parts"))
        self.assertLess(order.index("Hide all parts"), order.index("Isolate"))
        self.assertLess(order.index("Isolate"), order.index("Export..."))
        self.assertTrue(waitFor(lambda: not self.body1.Visibility and not self.body2.Visibility))
        self.assertEqual((self.skA.Visibility, self.skB.Visibility), sketches)

    def testEditSketchFromRow(self):
        """A feature made from a sketch has Edit <sketch>... in its row menu, which opens the
        sketch (GB16, gaps3 row 12); a feature without a sketch has none."""
        texts = self.popupAction(self.list, self.rowRect("Box").center(), None)
        self.assertIn("Edit...", texts)
        self.assertEqual([t for t in texts if t.startswith("Edit ")], [])
        texts = self.popupAction(self.list, self.rowRect("PadA").center(), "Edit SkA...")
        self.assertIn("Edit SkA...", texts)
        guiDoc = Gui.getDocument(self.doc.Name)
        self.assertTrue(waitFor(lambda: guiDoc.getInEdit() is not None))
        self.assertEqual(guiDoc.getInEdit().Object, self.skA)

    def testEditFromFace(self):
        """Edit <feature>... and Edit <sketch>... on a face: the feature that made the face, and its
        sketch (GB16, gaps3 row 12). A face PadA made, under Pocket1, edits PadA and SkA; a face
        of the Box has no sketch."""
        guiDoc = Gui.getDocument(self.doc.Name)
        face = faceAt(self.pocket1, 5)
        self.assertIsNotNone(face)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.pocket1.Name, face)
        feature = Gui.Command.get("PartDesign_EditPickFeature")
        sketchCommand = Gui.Command.get("PartDesign_EditPickSketch")
        self.assertTrue(feature.isActive())
        self.assertTrue(sketchCommand.isActive())
        sketchCommand.run()
        self.assertTrue(waitFor(lambda: guiDoc.getInEdit() is not None))
        self.assertEqual(guiDoc.getInEdit().Object, self.skA)
        guiDoc.resetEdit()
        pump()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.pocket1.Name, face)
        feature.run()
        self.assertTrue(waitFor(lambda: guiDoc.getInEdit() is not None))
        self.assertEqual(guiDoc.getInEdit().Object, self.padA)
        Gui.Control.closeDialog()
        pump()
        if guiDoc.getInEdit():
            guiDoc.resetEdit()
            pump()
        boxFace = faceAt(self.pocketB, 8)
        self.assertIsNotNone(boxFace)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.pocketB.Name, boxFace)
        # the menu leaves Edit <sketch> out there; run anyway, it edits nothing
        sketchCommand.run()
        pump()
        self.assertIsNone(guiDoc.getInEdit())
        Gui.Selection.clearSelection()

    # --------------------------------------------- ops#640 round 3 (ranks 32, 33, 34, 35, 40)

    def eyePoint(self, label):
        """The centre of a row's eye (chshell/features.py: the last EYE_WIDTH pixels of the row;
        ops#1348)."""
        from chshell.features import EYE_WIDTH

        rect = self.rowRect(label)
        return QtCore.QPoint(rect.right() - EYE_WIDTH // 2, rect.center().y())

    def clickEye(self, label):
        viewport = self.list.viewport()
        point = self.eyePoint(label)
        mouse(viewport, QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton)
        pump(0.2)

    def closeEdit(self):
        guiDoc = Gui.getDocument(self.doc.Name)
        if guiDoc.getInEdit():
            guiDoc.resetEdit()
            pump(0.3)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            pump(0.3)

    def testEditRollsEveryPart(self):
        """Rank 32 (lists plan 8): editing Pocket1 (Body1) rolls Body2 back to it too, as Onshape
        rolls every part back to the feature edited: PocketB, after Pocket1 in the history, is
        held and leaves the view, and Box, Body2's solid before it, is shown. Nothing saved
        changes (the Tips, the Visibility properties). Final shows every part's end result;
        closing the edit puts everything back."""
        preview = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign/Preview")
        savedFinal = preview.GetBool("ShowFinal", False)
        preview.SetBool("ShowFinal", False)
        try:
            pocketB = self.pocketB.ViewObject
            box = self.box.ViewObject
            self.assertTrue(pocketB.isVisible())
            self.assertFalse(box.isVisible())
            Gui.getDocument(self.doc.Name).setEdit(self.pocket1, 0)
            pump(0.3)
            self.assertTrue(waitFor(lambda: self.body2.holds(self.pocketB)))
            self.assertFalse(self.body2.holds(self.box))
            self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
            self.assertFalse(pocketB.isVisible())
            self.assertTrue(box.isVisible())
            self.assertTrue(self.pocketB.Visibility)
            self.assertFalse(self.box.Visibility)
            # The list: the bar right after the feature in edit, Body2's later row below it
            expected = ["SkA", "PadA", "Box", "SkB", "Pocket1", "|", "PocketB"]
            self.assertTrue(waitFor(lambda: self.rows() == expected), self.rows())
            # Final: every part's end result, and back
            final = Gui.getMainWindow().findChild(QtWidgets.QCheckBox, "showFinalCheckBox")
            self.assertIsNotNone(final)
            final.setChecked(True)
            pump(0.3)
            self.assertFalse(self.body2.holds(self.pocketB))
            self.assertTrue(pocketB.isVisible())
            self.assertFalse(box.isVisible())
            final.setChecked(False)
            pump(0.3)
            self.assertTrue(self.body2.holds(self.pocketB))
            self.assertFalse(pocketB.isVisible())
            # Closed: as before the edit
            self.closeEdit()
            self.assertFalse(self.body2.holds(self.pocketB))
            self.assertTrue(pocketB.isVisible())
            self.assertFalse(box.isVisible())
            self.assertEqual(self.tips(), ["Pocket1", "PocketB"])
            self.assertTrue(waitFor(lambda: self.rows() == self.expected), self.rows())
        finally:
            preview.SetBool("ShowFinal", savedFinal)

    def testEditedRowHighlighted(self):
        """Rank 40: the feature in edit is highlighted in the list (bold, a tinted background)
        until its edit closes."""
        # EDITED: chshell/features.py draws the row bold on a tinted background
        self.assertFalse(self.item("PadA").data(EDITED))
        Gui.getDocument(self.doc.Name).setEdit(self.padA, 0)
        pump(0.3)
        self.assertTrue(waitFor(lambda: bool(self.item("PadA").data(EDITED))))
        self.assertFalse(self.item("Box").data(EDITED))
        self.closeEdit()
        self.assertTrue(waitFor(lambda: not self.item("PadA").data(EDITED)))

    def testRowsBelowTheBarGreyed(self):
        """Rank 34 (blind test F43): every row below the bar is greyed and italic, the sketch
        waiting there with the held pockets too; rolled back without a drag, the bar takes the
        place a drag gives it (one place for one state), above that sketch. A sketch made while
        rolled back is listed at the bar, live (F42)."""
        PartDesign.rollStudioTo(self.doc, self.box)
        self.doc.recompute()
        self.assertTrue(
            waitFor(lambda: self.rows() == ["SkA", "PadA", "Box", "|", "SkB", "Pocket1", "PocketB"]),
            self.rows(),
        )
        # Held rows are drawn grey and italic (chshell/features.py, HELD)
        for label in ("SkB", "Pocket1", "PocketB"):
            self.assertTrue(self.held(label), label)
        for label in ("SkA", "PadA", "Box"):
            self.assertFalse(self.held(label), label)
        # A new sketch of Body1 goes in at the bar, above the waiting sketch, and stays live
        sketch(self.body1, "SkN", (30, 0, 34, 4))
        self.doc.recompute()
        self.assertTrue(
            waitFor(lambda: self.rows() == ["SkA", "PadA", "Box", "SkN", "|", "SkB", "Pocket1", "PocketB"]),
            self.rows(),
        )
        self.assertFalse(self.held("SkN"))

    def testAFailedRowBelowTheBarIsGreyAndThePartsNotItalic(self):
        """Round 6 (journeys J2, J22): Pocket1 failing (no length) is red; rolled back above it,
        its row is grey like the other rows below the bar, not red (nothing below the bar is
        evaluated [guess]: a held row is drawn grey whatever its status), and the Parts rows
        aren't italic."""
        self.pocket1.Type = "Length"
        self.pocket1.Length = 0
        self.doc.recompute()
        self.assertIn("Invalid", self.pocket1.State)
        self.assertTrue(waitFor(lambda: self.status("Pocket1") == "error"))
        self.assertFalse(self.held("Pocket1"))
        PartDesign.rollStudioTo(self.doc, self.box)
        self.doc.recompute()
        self.assertTrue(
            waitFor(lambda: self.rows() == ["SkA", "PadA", "Box", "|", "SkB", "Pocket1", "PocketB"]),
            self.rows(),
        )
        self.assertIn("Invalid", self.pocket1.State)
        self.assertTrue(self.held("Pocket1"))
        self.assertTrue(waitFor(lambda: self.parts.topLevelItemCount() > 0))
        for i in range(self.parts.topLevelItemCount()):
            item = self.parts.topLevelItem(i)
            self.assertFalse(item.font(0).italic(), item.text(0))

    def testErrorButtonIgnoresRowsBelowTheBar(self):
        """Review R6-5: Pocket1 failing (no length) shows the header's error icon; rolled back
        above it, its row is grey and the icon goes (it counts the rows above the bar only);
        rolled to the end again, the icon is back."""
        errors = self.view().errors
        self.pocket1.Type = "Length"
        self.pocket1.Length = 0
        self.doc.recompute()
        self.assertIn("Invalid", self.pocket1.State)
        self.assertTrue(waitFor(lambda: errors.isVisible()))
        PartDesign.rollStudioTo(self.doc, self.box)
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.held("Pocket1")))
        self.assertIn("Invalid", self.pocket1.State)
        self.assertTrue(waitFor(lambda: not errors.isVisible()), errors.toolTip())
        PartDesign.rollStudioToEnd(self.doc)
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: errors.isVisible()))
        self.assertIn("1 feature", errors.toolTip())

    def testErrorButtonGoesWithItsDocument(self):
        """The header's error icon of a document with a failed feature goes when the document
        closes: it stayed, with the closed document's count, until the next document's list was
        built (the Mac's rerun of fork PR 725: the next test saw it)."""
        errors = self.view().errors
        self.padA.Length = 0
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: errors.isVisible()))
        App.closeDocument(self.doc.Name)
        pump(0.3)
        hidden, checked, tip = errors.isHidden(), errors.isChecked(), errors.toolTip()
        self.doc = App.newDocument("FeaturesView")  # for tearDown
        # its own state: the view itself may hide with no document, and shows it again with the next
        self.assertTrue(hidden, tip)
        self.assertFalse(checked)

    def testDefaultGeometryRows(self):
        """Rank 33: Onshape's default geometry at the top (Origin, Top, Front, Right): not in the
        history (a bar dropped among them is at the top), not renamed; the eye of the Top plane
        shows it alone with its Origin, and hides both again."""
        self.assertTrue(waitFor(lambda: self.defaultRows() == ["Origin", "Top", "Front", "Right"]))
        origin = self.body1.Origin
        plane = next(o for o in origin.OriginFeatures if o.Role == "XY_Plane")
        self.assertFalse(self.item("Top").flags() & QtCore.Qt.ItemIsEditable)
        self.assertFalse(origin.ViewObject.isVisible())
        self.assertEqual(self.item("Top").data(EYE), 2)
        self.clickEye("Top")
        self.assertTrue(waitFor(lambda: origin.ViewObject.isVisible() and plane.ViewObject.isVisible()))
        others = [o for o in origin.OriginFeatures if o != plane]
        self.assertTrue(all(not o.ViewObject.isVisible() for o in others))
        self.assertTrue(waitFor(lambda: self.item("Top").data(EYE) == 1))
        self.clickEye("Top")
        self.assertTrue(waitFor(lambda: not origin.ViewObject.isVisible()))
        # The bar dragged among them is at the top
        self.dragBarAfter("Front")
        self.assertEqual(self.tips(), [None, None])

    def groupItem(self):
        for i in range(self.list.count()):
            if self.list.item(i).data(KIND) == "group":
                return self.list.item(i)
        return None

    def clickGroup(self):
        viewport = self.list.viewport()
        point = self.list.visualItemRect(self.groupItem()).center()
        mouse(viewport, QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton)
        mouse(viewport, QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.NoButton)
        pump(0.2)

    def testDefaultGeometryGroupFolds(self):
        """ops#1398 (GUI V2): the four default rows sit under one "Default geometry" header at
        the top; a click on it folds them (not shown) and unfolds them, the state kept in user.cfg
        across a rebuild of the list; the filter box still finds a folded row; no row of the
        history is hidden by the fold."""
        group = App.ParamGet(FEATURES_LIST)
        saved = group.GetBool("DefaultGeometryFolded", False)
        group.SetBool("DefaultGeometryFolded", False)
        box = self.view().filter

        def shownDefaults():
            return [
                self.list.item(i).text()
                for i in range(self.list.count())
                if self.list.item(i).data(KIND) == "default" and not self.list.item(i).isHidden()
            ]

        try:
            self.skA.Label = "SkA2"  # a rebuild, with the fold open
            self.assertTrue(waitFor(lambda: "SkA2" in self.rows()))
            self.assertTrue(waitFor(lambda: self.groupItem() is not None))
            self.assertEqual(self.list.row(self.groupItem()), 0)
            header = self.groupItem().text()
            self.assertTrue(header.endswith("Default geometry"), header)
            self.assertEqual(shownDefaults(), ["Origin", "Top", "Front", "Right"])
            self.clickGroup()
            self.assertTrue(group.GetBool("DefaultGeometryFolded", False))
            self.assertTrue(waitFor(lambda: shownDefaults() == []), shownDefaults())
            self.assertIsNotNone(self.groupItem())
            self.assertFalse(self.item("SkA2").isHidden())
            self.assertEqual(self.list.selectedItems(), [])
            # A rebuild (a rename) keeps it folded
            self.padA.Label = "PadA2"
            self.assertTrue(waitFor(lambda: "PadA2" in self.rows()))
            self.assertEqual(shownDefaults(), [])
            # The filter box finds a folded row, by its shown name too
            box.setText("Top")
            pump()
            found = shownDefaults()
            box.setText("")
            pump()
            self.assertEqual(shownDefaults(), [])
            self.clickGroup()
            self.assertFalse(group.GetBool("DefaultGeometryFolded", True))
            four = ["Origin", "Top", "Front", "Right"]
            self.assertTrue(waitFor(lambda: shownDefaults() == four), shownDefaults())
            self.assertEqual(found, ["Top"], "the filter box doesn't find a folded default row")
        finally:
            box.setText("")
            group.SetBool("DefaultGeometryFolded", saved)
            pump()

    def testDatumEyesBesideTheGroup(self):
        """ops#1348 under the grouped list (ops#1398): a datum line's and a datum point's rows have
        an eye; a click writes the datum's Visibility; folding the default rows leaves them."""
        line = self.body1.newObject("PartDesign::Line", "DLine2")
        point = self.body1.newObject("PartDesign::Point", "DPoint2")
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: self.groupItem() is not None))
        for obj in (line, point):
            self.assertTrue(waitFor(lambda: self.eyeOf(obj.Label) in (1, 2)), obj.Label)
            before = obj.Visibility
            self.clickEye(obj.Label)
            self.assertTrue(waitFor(lambda: obj.Visibility != before), obj.Label)
            self.assertTrue(waitFor(lambda: self.eyeOf(obj.Label) == (1 if obj.Visibility else 2)))
        group = App.ParamGet(FEATURES_LIST)
        saved = group.GetBool("DefaultGeometryFolded", False)
        try:
            group.SetBool("DefaultGeometryFolded", False)
            self.clickGroup()
            self.assertTrue(group.GetBool("DefaultGeometryFolded", False))
            self.assertTrue(waitFor(lambda: self.defaultRows() == []), self.defaultRows())
            self.assertFalse(self.item(line.Label).isHidden())
            self.assertFalse(self.item(point.Label).isHidden())
        finally:
            group.SetBool("DefaultGeometryFolded", saved)

    def testEyeOnSketchRows(self):
        """Rank 33: a sketch row has an eye (a solid's has none); a click on it shows or hides the
        sketch and leaves the selection."""
        self.assertTrue(waitFor(lambda: self.item("SkA").data(EYE) in (1, 2)))
        self.assertFalse(self.item("PadA").data(EYE))
        before = self.skA.Visibility
        self.clickEye("SkA")
        self.assertTrue(waitFor(lambda: self.skA.Visibility != before))
        self.assertEqual(self.list.selectedItems(), [])
        self.clickEye("SkA")
        self.assertTrue(waitFor(lambda: self.skA.Visibility == before))

    def eyeOf(self, label):
        """A row's EyeRole value, None while the row is not listed yet."""
        item = rowItem(label, self.list)
        return item.data(EYE) if item is not None else None

    def testEyeInViewAtNarrowWidth(self):
        """ops#1348: in a narrow panel a long-named sketch row's eye is inside the viewport
        (nothing scrolls sideways), and a click on it shows or hides the sketch."""
        self.skA.Label = "SkA" + " very long sketch name" * 6
        self.assertTrue(waitFor(lambda: self.eyeOf(self.skA.Label) in (1, 2)))
        saved = (self.list.minimumWidth(), self.list.maximumWidth())
        try:
            for width in (140, 220):
                self.list.setFixedWidth(width)
                pump(0.2)
                viewport = self.list.viewport().rect()
                point = self.eyePoint(self.skA.Label)
                self.assertTrue(viewport.contains(point), (width, point, viewport))
                self.assertGreater(point.x(), viewport.right() - 30)
                before = self.skA.Visibility
                self.clickEye(self.skA.Label)
                self.assertTrue(waitFor(lambda: self.skA.Visibility != before))
                self.assertEqual(self.list.selectedItems(), [])
                self.list.horizontalScrollBar().setValue(50)
                self.assertEqual(self.list.horizontalScrollBar().value(), 0)
        finally:
            self.list.setMinimumWidth(saved[0])
            self.list.setMaximumWidth(saved[1])
            pump()

    def testEyeOnDatumLineAndPointRows(self):
        """ops#1348: datum line and datum point rows have an eye, as datum planes and sketches;
        a click on it hides and shows the datum."""
        line = self.body1.newObject("PartDesign::Line", "DLine")
        point = self.body1.newObject("PartDesign::Point", "DPoint")
        plane = self.body1.newObject("PartDesign::Plane", "DPlane")
        self.doc.recompute()
        for obj in (line, point, plane):
            self.assertTrue(waitFor(lambda: self.eyeOf(obj.Label) in (1, 2)), obj.Label)
            before = obj.Visibility
            self.clickEye(obj.Label)
            self.assertTrue(waitFor(lambda: obj.Visibility != before), obj.Label)
            self.assertTrue(waitFor(lambda: self.eyeOf(obj.Label) == (1 if obj.Visibility else 2)))

    def testFilterBox(self):
        """Rank 33: Onshape's filter box: rows by name or type; ':errors' only the failed ones."""
        box = self.view().filter
        self.assertIsNotNone(box)

        def shown():
            return [
                self.list.item(i).text()
                for i in range(self.list.count())
                if not self.list.item(i).isHidden() and not isBar(self.list.item(i))
            ]

        box.setText("pocket")
        pump()
        self.assertEqual(shown(), ["Pocket1", "PocketB"])
        box.setText("SketchObject")  # the type: Sketcher::SketchObject
        pump()
        self.assertEqual(shown(), ["SkA", "SkB"])
        box.setText(":errors")
        pump()
        self.assertEqual(shown(), [])
        self.padA.Length = 0
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: "PadA" in shown()))
        self.assertNotIn("SkA", shown())
        self.padA.Length = 5
        self.doc.recompute()
        box.clear()
        pump()
        self.assertTrue(waitFor(lambda: self.rows() == self.expected))
        self.assertTrue(all(not self.list.item(i).isHidden() for i in range(self.list.count())))

    def testMessagesNameTheCause(self):
        """Rank 35 (blind test F45): a failure passed on names the failed input in plain words, not
        the link property ("AttachmentSupport links to ..."), and the cause's own message."""
        self.padA.Length = 0
        self.doc.recompute()
        self.assertTrue(waitFor(lambda: "Caused by 'PadA'" in self.item("Box").toolTip()))
        tip = self.item("Box").toolTip()
        self.assertNotIn("links to", tip)
        self.assertNotIn("which has an error", tip)
        self.padA.Length = 5
        self.doc.recompute()
