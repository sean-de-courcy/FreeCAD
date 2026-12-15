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

"""Onshape's look and feel, polish 1 (FreeCAD-CH, ops#640; notes/onshape-gui-plan.md "Polish 1").

One class per item of the plan's table (P1, P3, ...). Designed model: a Body with a Pad of a
10 x 10 square on XY, seen from the top, so the middle of the view shows the pad's top face.
The fork's keymap, Onshape, is the default (no General/Keymap value); a test that needs FreeCAD's
behaviour as the control sets General/Keymap = FreeCAD and removes it again."""

import time
import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
import Sketcher

from PySide import QtCore, QtGui, QtWidgets

from PartDesignTests.TestExpressionFieldsGui import unfoldCard

KEYMAP = "User parameter:BaseApp/Preferences/General"  # the preference Keymap (ForkKeymap)


def pump(seconds=0.1):
    end = time.monotonic() + seconds
    while True:
        QtWidgets.QApplication.processEvents()
        if time.monotonic() >= end:
            break
        time.sleep(0.01)


def squareSketch(body, size, name):
    """A sketch of a size x size square on the body's XY plane, its corners coincident."""
    sketch = body.newObject("Sketcher::SketchObject", name)
    sketch.AttachmentSupport = (body.Origin.OriginFeatures[3], [""])  # XY_Plane
    sketch.MapMode = "FlatFace"
    corners = [(0, 0), (size, 0), (size, size), (0, size)]
    for (ax, ay), (bx, by) in zip(corners, corners[1:] + corners[:1]):
        sketch.addGeometry(Part.LineSegment(App.Vector(ax, ay, 0), App.Vector(bx, by, 0)), False)
    for i in range(4):
        sketch.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1))
    return sketch


class PolishCase(unittest.TestCase):
    """The pad model in a shown main window, the keymap's saved value restored afterwards."""

    @classmethod
    def setUpClass(cls):
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        group = App.ParamGet(KEYMAP)
        cls.savedKeymap = group.GetString("Keymap") if "Keymap" in group.GetStrings() else None
        pump()

    @classmethod
    def tearDownClass(cls):
        group = App.ParamGet(KEYMAP)
        if cls.savedKeymap is None:
            group.RemString("Keymap")
        else:
            group.SetString("Keymap", cls.savedKeymap)
        pump()

    def setUp(self):
        App.ParamGet(KEYMAP).RemString("Keymap")
        self.doc = App.newDocument(type(self).__name__)
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        self.sketch = squareSketch(self.body, 10, "Sketch")
        self.pad = self.body.newObject("PartDesign::Pad", "Pad")
        self.pad.Profile = self.sketch
        self.pad.Length = 5
        self.doc.recompute()
        Gui.ActiveDocument = Gui.getDocument(self.doc.Name)
        self.view = Gui.ActiveDocument.ActiveView
        self.view.setAnimationEnabled(False)
        self.view.viewTop()
        self.view.fitAll()
        Gui.Selection.clearSelection()
        Gui.Selection.clearPreselection()
        pump(0.2)

    def tearDown(self):
        App.ParamGet(KEYMAP).RemString("Keymap")
        Gui.Selection.clearSelection()
        Gui.Selection.clearPreselection()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        App.closeDocument(self.doc.Name)
        pump()

    def middle(self):
        width, height = self.view.getSize()
        return QtCore.QPoint(width // 2, height // 2)

    def hover(self, point):
        """Moves the pointer over the view to the widget point, as the motion event a real
        pointer sends: the view's hover pick sets the preselection (SoFCUnifiedSelection)."""
        viewport = self.view.graphicsView().viewport()
        event = QtGui.QMouseEvent(
            QtCore.QEvent.MouseMove,
            QtCore.QPointF(point),
            QtCore.QPointF(viewport.mapToGlobal(point)),
            QtCore.Qt.NoButton,
            QtCore.Qt.NoButton,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)
        pump(0.1)

    def preselectedElement(self):
        sel = Gui.Selection.getPreselection()
        if not sel.ObjectName:
            return None
        return sel.SubElementNames[0].split(".")[-1]


class TestHoverStatusGui(PolishCase):
    """P3: Onshape shows nothing technical at the bottom of the window on hover; FreeCAD prints
    "Preselected: <doc>.<object>.<element> (x, y, z)" for every element under the pointer. Under
    the Onshape keymap the hover still preselects (the tint) but writes no such message."""

    def statusAfterHover(self):
        # MainWindow::showMessage writes to a label in the status bar, not its own message
        labels = Gui.getMainWindow().statusBar().findChildren(QtWidgets.QLabel)
        for label in labels:
            label.setText("")
        Gui.Selection.clearPreselection()
        pump()
        self.hover(QtCore.QPoint(5, 5))  # off the pad first, so the next move is a new hover
        self.hover(self.middle())
        self.assertEqual(self.preselectedElement(), "Face6", "the hover pick must find the top face")
        return " | ".join(label.text() for label in labels)

    def testOnshapeHoverWritesNoPreselectedMessage(self):
        self.assertNotIn("Preselected", self.statusAfterHover())

    def testFreeCADKeymapKeepsTheMessage(self):
        """The control: the same hover under FreeCAD's keymap prints FreeCAD's message."""
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        self.assertIn("Preselected", self.statusAfterHover())


SKETCHER_GENERAL = "User parameter:BaseApp/Preferences/Mod/Sketcher/General"


def visibleBox(name):
    """The shown check box of that name: a closed dialog's widgets may linger until deleted."""
    boxes = [
        b for b in Gui.getMainWindow().findChildren(QtWidgets.QCheckBox, name) if b.isVisible()
    ]
    if not boxes:
        raise AssertionError(f"Expected the {name} box in the Sketch Edit panel")
    return boxes[-1]


class SketchCase(PolishCase):
    """The pad's sketch with a Distance (10) and a Horizontal on line 0 after its four corner
    coincidents (0 to 3), opened by openSketch(); the sketch preferences tests set are removed."""

    def setUp(self):
        super().setUp()
        App.ParamGet(SKETCHER_GENERAL).RemBool("ShowConstraints")
        App.ParamGet(SKETCHER_GENERAL).RemBool("ShowErrors")
        self.distance = self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        self.horizontal = self.sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.doc.recompute()

    def tearDown(self):
        if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
            Gui.ActiveDocument.resetEdit()
            pump(0.2)
        App.ParamGet(SKETCHER_GENERAL).RemBool("ShowConstraints")
        App.ParamGet(SKETCHER_GENERAL).RemBool("ShowErrors")
        super().tearDown()

    def openSketch(self):
        Gui.ActiveDocument.setEdit(self.sketch.Name)
        pump(0.3)
        self.assertIsNotNone(Gui.ActiveDocument.getInEdit(), "the sketch must be in edit")


class TestShowConstraintsGui(SketchCase):
    """P1, P1b: inside a sketch Onshape draws no constraint glyph until the sketch dialog's "Show
    constraints" is on; the dimensions are always drawn, and so are a hovered entity's own
    constraints (not a selected one's: notes/onshape-facts.md PL1b), kept a moment after the hover
    leaves; the conflicting ones only with "Show errors" on (PL1d). What is drawn is read from the sketch's constraint switchboard (the node
    "ConstraintGroup", one switch per constraint), the one the change drives. The pad's sketch
    gets a Distance and a Horizontal on line 0 after its four corner coincidents (0 to 3):
    coincidents 0 (line 0's end) and 3 (line 0's start) are line 0's, 1 and 2 are not."""

    def drawn(self):
        """Whether each constraint is drawn: its switch in the switchboard."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName("ConstraintGroup")
        search.setSearchingAll(True)
        search.apply(self.view.getSceneGraph())  # the edit nodes are in the viewer's EditingRoot
        path = search.getPath()
        self.assertIsNotNone(path, "Expected the sketch's constraint switchboard in edit")
        enable = [bool(v) for v in path.getTail().getField("enable").getValues()]
        self.assertEqual(len(enable), len(self.sketch.Constraints))
        return enable

    def testOnshapeDrawsOnlyTheDimensions(self):
        self.openSketch()
        drawn = self.drawn()
        self.assertTrue(drawn[self.distance], "a dimension is always drawn")
        self.assertFalse(drawn[self.horizontal], "Onshape draws no horizontal glyph by default")
        self.assertEqual(drawn[:4], [False] * 4, "nor the coincidents")

    def screenPoint(self, sketchPoint):
        """The view's widget point over a point of the sketch's plane."""
        global_point = self.sketch.getGlobalPlacement().multVec(sketchPoint)
        x, y = self.view.getPointOnViewport(global_point)
        viewport = self.view.graphicsView().viewport()
        ratio = viewport.devicePixelRatioF()
        return QtCore.QPoint(round(x / ratio), round(viewport.height() - y / ratio))

    def hoverLine0(self):
        """Hovers line 0 a quarter along it (its dimension's label sits at its middle)."""
        line = self.sketch.Geometry[0]
        self.hover(QtCore.QPoint(5, 5))
        self.hover(self.screenPoint(line.StartPoint + (line.EndPoint - line.StartPoint) * 0.25))

    def testHoveredLineDrawsItsOwnConstraints(self):
        self.openSketch()
        self.hoverLine0()
        drawn = self.drawn()
        self.assertTrue(drawn[self.horizontal], "the hovered line's horizontal is drawn")
        self.assertTrue(drawn[self.distance])
        self.assertEqual(drawn[:4], [True, False, False, True], "the line's own coincidents only")
        self.hover(QtCore.QPoint(5, 5))
        self.assertTrue(self.drawn()[self.horizontal], "kept a moment after the hover leaves")
        pump(1.2)
        drawn = self.drawn()
        self.assertFalse(drawn[self.horizontal], "hidden again once the hover is gone")
        self.assertEqual(drawn[:4], [False] * 4)

    def testSelectedLineDrawsNoGlyph(self):
        """Onshape: selecting a line shows none of its constraints (only hovering does)."""
        self.openSketch()
        Gui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Edge1")
        pump()
        drawn = self.drawn()
        self.assertFalse(drawn[self.horizontal])
        self.assertEqual(drawn[:4], [False] * 4)

    def testShowErrorsDrawsTheConflictingConstraints(self):
        """A Vertical on the horizontal line 0 conflicts: its glyphs only with Show errors on."""
        vertical = self.sketch.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        conflicting = [n - 1 for n in self.sketch.ConflictingConstraints]
        self.assertTrue(conflicting, "Expected the solver to report the conflict")
        self.assertTrue({self.horizontal, vertical} & set(conflicting))
        dimensions = [i == self.distance for i in range(len(self.sketch.Constraints))]
        self.openSketch()
        self.assertEqual(self.drawn(), dimensions, "Show errors is off: the dimension only")
        App.ParamGet(SKETCHER_GENERAL).SetBool("ShowErrors", True)
        pump()
        expected = [d or i in conflicting for i, d in enumerate(dimensions)]
        self.assertEqual(self.drawn(), expected, "the dimension and the solver's conflicting ones")

    def iconPixels(self):
        """Every constraint glyph's pixels (r, g, b, a), from the constraints' SoImage nodes: pivy
        can't return an image's bytes, so each node is written as Inventor text (hex pixels)."""
        import os
        import re
        import tempfile

        from pivy import coin

        search = coin.SoSearchAction()
        search.setName("ConstraintGroup")
        search.setSearchingAll(True)
        search.apply(self.view.getSceneGraph())
        board = search.getPath().getTail()
        images = coin.SoSearchAction()
        images.setType(coin.SoImage.getClassTypeId())
        images.setInterest(coin.SoSearchAction.ALL)
        images.setSearchingAll(True)
        images.apply(board)
        pixels = []
        handle, path = tempfile.mkstemp(suffix=".iv")
        os.close(handle)
        try:
            for i in range(images.getPaths().getLength()):
                out = coin.SoOutput()
                self.assertTrue(out.openFile(path))
                coin.SoWriteAction(out).apply(images.getPaths()[i].getTail())
                out.closeFile()
                with open(path, encoding="latin-1") as text:
                    found = re.search(r"image\s+(\d+)\s+(\d+)\s+(\d+)([^}]*)", text.read())
                if not found or int(found.group(3)) != 4:
                    continue
                for value in re.findall(r"0x[0-9a-fA-F]+", found.group(4)):
                    v = int(value, 16)
                    pixels.append((v >> 24 & 255, v >> 16 & 255, v >> 8 & 255, v & 255))
        finally:
            os.remove(path)
        return pixels

    @staticmethod
    def badgeRed(pixels):
        """The pixels of Onshape's badge red (PL1d, about #D66E74), opaque."""
        return [p for p in pixels if p[3] > 200 and abs(p[0] - 0xD6) < 12 and abs(p[1] - 0x6E) < 12 and abs(p[2] - 0x74) < 12]

    def testShowErrorsDrawsTheConflictOnARedBadge(self):
        """Show errors draws a conflicting constraint's glyph white on a red-filled badge (PL1d);
        with Show errors off the glyphs (all drawn: Show constraints on) have no badge (ops#640)."""
        App.ParamGet(SKETCHER_GENERAL).SetBool("ShowConstraints", True)
        self.sketch.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        self.assertTrue(self.sketch.ConflictingConstraints, "Expected the solver to report the conflict")
        self.openSketch()
        pixels = self.iconPixels()
        self.assertTrue(pixels, "Expected the glyphs' images")
        self.assertEqual(self.badgeRed(pixels), [], "Show errors off: no badge")
        App.ParamGet(SKETCHER_GENERAL).SetBool("ShowErrors", True)
        pump()
        pixels = self.iconPixels()
        self.assertGreater(len(self.badgeRed(pixels)), 20, "the conflicting glyph's red badge")
        self.assertTrue(
            [p for p in pixels if p[3] > 200 and min(p[:3]) > 240], "its icon is drawn white"
        )

    def testSelectedConstraintIsDrawn(self):
        self.openSketch()
        constraint = f"Constraint{self.horizontal + 1}"
        Gui.Selection.addSelection(self.doc.Name, self.sketch.Name, constraint)
        pump()
        drawn = self.drawn()
        self.assertTrue(drawn[self.horizontal])
        self.assertEqual(drawn[:4], [False] * 4)

    def testShowConstraintsDrawsAll(self):
        App.ParamGet(SKETCHER_GENERAL).SetBool("ShowConstraints", True)
        self.openSketch()
        self.assertTrue(all(self.drawn()))

    def testPreferenceChangeRedrawsTheOpenSketch(self):
        self.openSketch()
        self.assertFalse(self.drawn()[self.horizontal])
        App.ParamGet(SKETCHER_GENERAL).SetBool("ShowConstraints", True)
        pump()
        self.assertTrue(all(self.drawn()))
        App.ParamGet(SKETCHER_GENERAL).SetBool("ShowConstraints", False)
        pump()
        self.assertFalse(self.drawn()[self.horizontal])

    def testCheckboxInTheSketchDialog(self):
        """The "Show constraints" box under the solver's message, bound to the preference."""
        self.openSketch()
        box = visibleBox("showConstraints")
        self.assertFalse(box.isChecked())
        box.setChecked(True)
        pump()
        self.assertTrue(App.ParamGet(SKETCHER_GENERAL).GetBool("ShowConstraints", False))
        self.assertTrue(all(self.drawn()))

    def testFreeCADKeymapDrawsAll(self):
        """The control: FreeCAD's keymap keeps FreeCAD's every glyph drawn."""
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        self.openSketch()
        self.assertTrue(all(self.drawn()))


class TestSketchDialogTitleGui(SketchCase):
    """PL1d: the sketch dialog's title reads red while the sketch could not be solved (a Vertical
    on the Horizontal line 0); removing the conflict brings the scheme's colour back (ops#640).
    The title is the shell card's (ops#1419): the sketch's name on the card's top edge, painted
    in the style's error colour while the grip's `error` is set, whatever the keymap."""

    def title(self):
        import chshell

        card = chshell.get().card
        pump(0.3)  # the card follows the dialog and the sketch's state on a timer
        self.assertTrue(card.isVisible(), "Expected the sketch dialog's card")
        self.assertEqual(card.grip.text, self.sketch.Label, "the title is the sketch's name")
        return card.grip

    def addConflict(self):
        vertical = self.sketch.addConstraint(Sketcher.Constraint("Vertical", 0))
        self.doc.recompute()
        self.assertIn(vertical + 1, self.sketch.ConflictingConstraints)
        return vertical

    def testConflictTurnsTheTitleRed(self):
        vertical = self.addConflict()
        self.openSketch()
        self.assertTrue(self.title().error, "the title of a sketch with a conflict isn't red")
        self.sketch.delConstraint(vertical)
        self.sketch.solve()
        self.doc.recompute()
        pump(0.3)
        self.assertFalse(self.title().error, "the title stays red without the conflict")

    def testSolvedSketchKeepsTheTitle(self):
        self.openSketch()
        self.assertFalse(self.title().error)


class TestSketchDialogCheckboxesGui(SketchCase):
    """P4, P1b: Onshape's sketch dialog holds, in this order, Disable imprinting, Show
    constraints, Show expressions and Show errors. Disable imprinting is the sketch's own (its
    property DisableImprinting, one undo step; what it does to the regions is in
    TestProfileRegions); Show expressions is the user's (Mod/Sketcher/General/ShowExpressions,
    off by default): a dimension set by an expression then reads the expression, not its value.
    The pad's sketch gets the Distance of line 0 bound to "4 mm * 2.5"."""

    def setUp(self):
        super().setUp()
        App.ParamGet(SKETCHER_GENERAL).RemBool("ShowExpressions")
        self.sketch.setExpression(f"Constraints[{self.distance}]", "4 mm * 2.5")
        self.doc.recompute()

    def tearDown(self):
        App.ParamGet(SKETCHER_GENERAL).RemBool("ShowExpressions")
        super().tearDown()

    def box(self, name):
        return visibleBox(name)

    def labels(self):
        """The texts of the sketch's datum labels (one per dimension), as one string."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(coin.SoType.fromName("SoDatumLabel"))
        search.setSearchingAll(True)
        search.setInterest(coin.SoSearchAction.ALL)
        search.apply(self.view.getSceneGraph())  # the edit nodes are in the viewer's EditingRoot
        paths = search.getPaths()
        texts = []
        for i in range(paths.getLength()):
            text = paths[i].getTail().getField("string").get()  # an SbString: its text form
            texts.append(text.getString() if hasattr(text, "getString") else str(text))
        self.assertTrue(texts, "Expected the Distance's datum label in edit")
        return " | ".join(texts)

    def testBoxesInOnshapesOrder(self):
        self.openSketch()
        names = ["disableImprinting", "showConstraints", "showExpressions", "showErrors"]
        boxes = [self.box(name) for name in names]
        window = Gui.getMainWindow()
        tops = [b.mapTo(window, QtCore.QPoint(0, 0)).y() for b in boxes]
        self.assertEqual(tops, sorted(tops), "top to bottom in Onshape's order")
        self.assertEqual([b.isChecked() for b in boxes], [False] * 4, "Onshape's defaults: all off")

    def testDisableImprintingSetsTheSketchsProperty(self):
        self.openSketch()
        box = self.box("disableImprinting")
        box.setChecked(True)
        pump()
        self.assertTrue(self.sketch.DisableImprinting)
        self.assertEqual(self.doc.UndoNames[0], "Disable imprinting", "one undo step")
        box.setChecked(False)
        pump()
        self.assertFalse(self.sketch.DisableImprinting)

    def testValueShownByDefault(self):
        self.openSketch()
        labels = self.labels()
        self.assertIn("10", labels)
        self.assertNotIn("*", labels)

    def testShowExpressionsShowsTheExpression(self):
        self.openSketch()
        self.box("showExpressions").setChecked(True)
        pump()
        self.assertTrue(App.ParamGet(SKETCHER_GENERAL).GetBool("ShowExpressions", False))
        labels = self.labels()
        self.assertIn("* 2.5", labels, "the open sketch redraws its label with the expression tag")
        tag, _, value = labels.partition("\n")
        self.assertIn("* 2.5", tag, "the expression is the tag, the first line")
        self.assertIn("10", value, "Onshape keeps the value under the tag (PL5a)")
        self.box("showExpressions").setChecked(False)
        pump()
        self.assertNotIn("*", self.labels())


class TestShellWordsGui(PolishCase):
    """P10: Onshape's Shell dialog reads "Faces to remove", Thickness, then "Opposite direction",
    unticked for the default inward wall (FreeCAD's "Make thickness inwards" was ticked for it).
    The shell removes the pad's top face (Face6), 1 mm inwards (Reversed)."""

    def setUp(self):
        super().setUp()
        self.shell = self.body.newObject("PartDesign::Thickness", "Shell")
        self.shell.Base = (self.pad, ["Face6"])
        self.shell.Value = 1
        self.shell.Reversed = True
        self.doc.recompute()
        Gui.ActiveDocument.setEdit(self.shell.Name)
        pump(0.3)

    def widget(self, cls, name):
        dialog = Gui.Control.activeDialog()
        self.assertTrue(dialog, "Expected the Shell dialog open")
        found = Gui.getMainWindow().findChild(cls, name)
        self.assertIsNotNone(found, f"Expected {name} in the Shell dialog")
        return found

    def testOnshapesWords(self):
        field = self.widget(QtWidgets.QWidget, "fieldBase")
        self.assertEqual(field.findChild(QtWidgets.QLabel, "label").text(), "Faces to remove")
        box = self.widget(QtWidgets.QCheckBox, "checkReverse")
        self.assertEqual(box.text(), "Opposite direction")
        self.assertFalse(box.isChecked(), "the default inward wall: Opposite direction unticked")
        value = self.widget(QtWidgets.QWidget, "Value")
        mode = self.widget(QtWidgets.QComboBox, "modeComboBox")
        # in the card the check box is an arrow beside the thickness (chshell/formspecs/dressup.py),
        # and FreeCAD's own Mode is under "More"
        arrow = self.widget(QtWidgets.QAbstractButton, "flip_checkReverse")
        self.assertTrue(arrow.isVisible())
        self.assertEqual(arrow.toolTip().split("\n")[0], "Opposite direction")
        top = lambda w: w.mapTo(Gui.getMainWindow(), QtCore.QPoint(0, 0)).y()
        left = lambda w: w.mapTo(Gui.getMainWindow(), QtCore.QPoint(0, 0)).x()
        self.assertLess(abs(top(value) - top(arrow)), value.height(), "the arrow is on the thickness's row")
        self.assertLess(left(value), left(arrow), "Thickness, then Opposite direction")
        self.assertFalse(mode.isVisible(), "FreeCAD's own Mode is folded")
        unfoldCard(self)
        self.assertTrue(mode.isVisible())
        self.assertLess(top(arrow), top(mode), "before FreeCAD's own Mode")

    def testOppositeDirectionGrowsOutwards(self):
        inward = self.shell.Shape.Volume
        self.widget(QtWidgets.QCheckBox, "checkReverse").setChecked(True)
        pump(0.2)
        self.assertFalse(self.shell.Reversed)
        self.assertGreater(self.shell.Shape.Volume, inward)


class TestWindowLeftoversGui(PolishCase):
    """P9: Onshape's window has a short Help menu and no command boxes in the panel when no
    dialog is open (FreeCAD's PartDesign task watchers, e.g. the face tools for a selected face).
    The menu is the shell's (ops#1419) and the workbenches make no watchers any more, whatever
    the keymap; a workbench used to build both when activated, so it is activated again first."""

    def reactivate(self):
        Gui.activateWorkbench("NoneWorkbench")
        pump()
        Gui.activateWorkbench("PartDesignWorkbench")
        pump(0.2)

    def tearDown(self):
        super().tearDown()
        self.reactivate()

    def helpCommands(self):
        for action in Gui.getMainWindow().menuBar().actions():
            menu = action.menu()
            if menu and action.text().replace("&", "") == "Help":
                return [a.objectName() for a in menu.actions() if not a.isSeparator()]
        self.fail("Expected a Help menu")

    def watcherBoxes(self):
        """The task panel's visible boxes while no dialog is open."""
        self.assertFalse(Gui.Control.activeDialog())
        boxes = []
        for widget in QtWidgets.QApplication.allWidgets():
            name = widget.metaObject().className()
            if name.endswith("TaskBox") and widget.isVisible():
                boxes.append(widget)
        return boxes

    def selectTopFace(self):
        Gui.Selection.addSelection(self.doc.Name, self.pad.Name, "Face6")
        pump(0.3)

    def testOnshapeHelpMenuIsShort(self):
        self.reactivate()
        commands = self.helpCommands()
        self.assertIn("Std_About", commands)
        for command in ("Std_WhatsThis", "Std_FreeCADDonation", "Std_DevHandbook"):
            self.assertNotIn(command, commands)

    def testOnshapeShowsNoWatcherBoxes(self):
        self.reactivate()
        self.selectTopFace()
        self.assertEqual(self.watcherBoxes(), [], "no command boxes with no dialog open")


class TestFlatFeatureDialogGui(PolishCase):
    """P5: a feature dialog is one flat form under its title: the shell's card (ops#1419) reads
    the feature's name on its top edge and no box of the dialog shows a header of its own, the
    overlay switch is gone (its opacity is the Preview row), and Final is offered only while a
    later feature exists. The Preview rows are among those the card folds under "More"."""

    def openEdit(self, feature):
        Gui.ActiveDocument.setEdit(feature.Name)
        pump(0.3)
        self.assertTrue(Gui.Control.activeDialog(), f"Expected {feature.Name}'s dialog open")

    def visible(self, cls, name=None):
        found = Gui.getMainWindow().findChildren(cls, name) if name else Gui.getMainWindow().findChildren(cls)
        return [w for w in found if w.isVisible()]

    def headers(self):
        return [
            w for w in self.visible(QtWidgets.QFrame) if w.metaObject().className() == "QSint::TaskHeader"
        ]

    def testOnshapeShowsOneHeader(self):
        import chshell

        self.openEdit(self.pad)
        card = chshell.get().card
        self.assertTrue(card.isVisible(), "the dialog's card")
        self.assertEqual(card.grip.text, self.pad.Label, "the card's title is the feature's name")
        self.assertEqual(self.headers(), [], "only the card's title: no box has a header")
        unfoldCard(self)
        self.assertEqual(self.visible(QtWidgets.QCheckBox, "showTransparentPreviewCheckBox"), [])
        label = Gui.getMainWindow().findChild(QtWidgets.QLabel, "opacityLabel")
        self.assertTrue(label.isVisible())
        self.assertEqual(label.text(), "Preview")

    def testOnshapeOffersNoFinalOnTheLastFeature(self):
        self.openEdit(self.pad)
        self.assertEqual(self.visible(QtWidgets.QCheckBox, "showFinalCheckBox"), [], "the last feature: no Final")

    def testOnshapeOffersFinalMidList(self):
        later = self.body.newObject("PartDesign::Pocket", "Pocket")
        later.Profile = squareSketch(self.body, 4, "Sketch001")
        self.doc.recompute()
        self.openEdit(self.pad)
        final = self.visible(QtWidgets.QCheckBox, "showFinalCheckBox")
        self.assertEqual(len(final), 1, "a later feature: Final offered")
        self.assertEqual(final[0].text(), "Final")


class TestTitleRenameGui(PolishCase):
    """P13 (notes/onshape-facts.md PL3a): a feature in error has its dialog's title in the error
    colour. The title is the shell card's (ops#1419), which reads the feature's name on its top
    edge; the dialog's own title row is hidden under it, and with it Onshape's rename in the
    dialog (the pencil that turns the title into a text box) and the title's tooltip "<name> did
    not regenerate properly: <why>": the card has neither. FreeCAD's keymap has no pencil."""

    def openEdit(self, feature):
        Gui.ActiveDocument.setEdit(feature.Name)
        pump(0.3)
        self.assertTrue(Gui.Control.activeDialog(), f"Expected {feature.Name}'s dialog open")

    def testFeatureInErrorHasOnshapesRedAndTooltip(self):
        import chshell

        self.openEdit(self.pad)
        grip = chshell.get().card.grip
        self.assertEqual((grip.text, grip.error), ("Pad", False), "a valid feature's title")
        Gui.ActiveDocument.resetEdit()
        pump(0.3)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            pump(0.3)
        self.assertFalse(Gui.Control.activeDialog(), "the dialog stays")
        self.pad.Length = 0
        self.doc.recompute()
        self.assertFalse(self.pad.isValid(), "a zero-length pad is in error")
        self.openEdit(self.pad)
        grip = chshell.get().card.grip  # paints the title in the style's error colour when set
        self.assertEqual(grip.text, "Pad")
        self.assertTrue(grip.error, "the title of a feature in error isn't red")

    def testFreeCADKeymapHasNoPencil(self):
        """The control: FreeCAD's keymap renames in the lists only."""
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        self.openEdit(self.pad)
        self.assertIsNone(
            Gui.getMainWindow().findChild(QtWidgets.QToolButton, "FreeCAD-CH rename title")
        )


class TestDoubleClickCreatorGui(PolishCase):
    """P8: under the Onshape keymap a double click on a face selects nothing (its two clicks
    select the face and take it out again) and goes to the feature that made it: that feature's
    row and its sketch's are marked in the Features list (and the feature's faces tinted in the
    view) until the selection changes. FreeCAD's keymap marks nothing.

    A 4 x 4 boss stands on the 10 x 10 pad, up to z = 10: seen from the top its face lies at
    (2, 2, 10) and the pad's own top face at (7, 7, 5)."""

    MARK = QtCore.Qt.UserRole + 7  # chshell.features.MARK

    def setUp(self):
        super().setUp()
        self.boss = self.body.newObject("PartDesign::Pad", "Pad001")
        self.boss.Profile = squareSketch(self.body, 4, "Sketch001")
        self.boss.Length = 10
        self.doc.recompute()
        self.view.viewTop()
        self.view.fitAll()
        pump(0.4)
        import chshell

        self.features = chshell.get().left.features
        self.list = self.features.list
        self.assertTrue(self.features.isVisible(), "the Features list is not shown")

    def marked(self):
        """The Features list's rows marked as the double click's feature, by object name."""
        names = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(self.MARK) == "creator":
                names.append(item.data(QtCore.Qt.UserRole))
        return sorted(names)

    def point(self, x, y, z):
        viewport = self.view.graphicsView().viewport()
        sx, sy = self.view.getPointOnScreen(App.Vector(x, y, z))
        _, height = self.view.getSize()
        scale = viewport.devicePixelRatioF()
        return QtCore.QPoint(int(round(sx / scale)), int(round((height - sy - 1) / scale)))

    def send(self, kind, at, buttons):
        viewport = self.view.graphicsView().viewport()
        event = QtGui.QMouseEvent(
            kind,
            QtCore.QPointF(at),
            QtCore.QPointF(viewport.mapToGlobal(at)),
            QtCore.Qt.LeftButton,
            buttons,
            QtCore.Qt.NoModifier,
        )
        QtWidgets.QApplication.sendEvent(viewport, event)

    def doubleClick(self, at):
        """Press, release, press, release inside the double-click interval, as a user's."""
        self.hover(at)
        self.assertTrue(
            (self.preselectedElement() or "").startswith("Face"), "the clicks must land on a face"
        )
        for _ in range(2):
            self.send(QtCore.QEvent.MouseButtonPress, at, QtCore.Qt.LeftButton)
            self.send(QtCore.QEvent.MouseButtonRelease, at, QtCore.Qt.NoButton)
        pump(0.3)

    def testOnshapeDoubleClickSelectsNothing(self):
        self.doubleClick(self.point(7, 7, 5))
        self.assertEqual(Gui.Selection.getSelectionEx(), [])

    def testOnshapeDoubleClickMarksTheBossAndItsSketch(self):
        self.doubleClick(self.point(2, 2, 10))
        self.assertEqual(self.marked(), ["Pad001", "Sketch001"])
        self.assertEqual(Gui.Selection.getSelectionEx(), [])
        pump(0.5)  # the marks stay while nothing is selected
        self.assertEqual(self.marked(), ["Pad001", "Sketch001"])

    def testOnshapeDoubleClickMarksThePadUnderTheBoss(self):
        self.doubleClick(self.point(7, 7, 5))
        self.assertEqual(self.marked(), ["Pad", "Sketch"])
        # a second double click moves the marks
        self.doubleClick(self.point(2, 2, 10))
        self.assertEqual(self.marked(), ["Pad001", "Sketch001"])

    def testASecondDoubleClickSoonAfterMovesTheMarks(self):
        """A second double click elsewhere inside the double-click interval of the first moves
        the marks: its first press starts a new click (the Mac's final pass on fork PR 725, where
        the interval is longer than the gap between the two)"""
        app = QtWidgets.QApplication.instance()
        interval = app.doubleClickInterval()
        app.setDoubleClickInterval(5000)
        try:
            self.doubleClick(self.point(7, 7, 5))
            self.assertEqual(self.marked(), ["Pad", "Sketch"])
            self.doubleClick(self.point(2, 2, 10))
            self.assertEqual(self.marked(), ["Pad001", "Sketch001"])
            self.doubleClick(self.point(7, 7, 5))
            self.assertEqual(self.marked(), ["Pad", "Sketch"])
        finally:
            app.setDoubleClickInterval(interval)

    def testTheTintLeavesTheSavedAppearanceAlone(self):
        """The feature's faces are tinted in the view only: the appearance a save writes
        (ShapeAppearance of the shown feature) is what it was, with the tint on and after it.
        PartDesignGui.showCreator, which the list calls, names the feature and its sketch."""
        vp = self.boss.ViewObject

        def colours():
            return [tuple(round(c, 3) for c in m.DiffuseColor[:3]) for m in vp.ShapeAppearance]

        before = colours()
        self.doubleClick(self.point(2, 2, 10))
        self.assertEqual(self.marked(), ["Pad001", "Sketch001"])
        self.assertEqual(colours(), before, "the tint is the view's, not the saved appearance")
        import PartDesignGui

        top = self.preselectedElementAt(self.point(7, 7, 5))
        found = PartDesignGui.showCreator(self.doc.Name, self.body.Name, "Pad001." + top)
        self.assertEqual([o.Name for o in found], ["Pad", "Sketch"])
        self.assertIsNone(PartDesignGui.showCreator(self.doc.Name, "NoSuchObject", "Face1"))
        PartDesignGui.clearCreator()
        self.assertEqual(colours(), before)

    def testTheTintLeavesTheDocumentUnmodified(self):
        """The tint going on and coming off is the view's business: a document with nothing to
        save stays so, and closing it asks nothing (ops#1419, gcb N1)."""
        gui = Gui.getDocument(self.doc.Name)
        gui.Modified = False
        self.doubleClick(self.point(2, 2, 10))
        self.assertTrue(self.marked())
        self.assertFalse(gui.Modified, "the tint marks the document modified")
        Gui.Selection.addSelection(self.doc.Name, self.body.Name, "Pad001.Face1")
        pump(0.4)
        self.assertEqual(self.marked(), [])
        self.assertFalse(gui.Modified, "taking the tint off marks the document modified")

    def preselectedElementAt(self, at):
        self.hover(at)
        return self.preselectedElement()

    def testSelectionChangeClearsTheMarks(self):
        self.doubleClick(self.point(2, 2, 10))
        self.assertTrue(self.marked())
        Gui.Selection.addSelection(self.doc.Name, self.body.Name, "Pad001.Face1")
        pump(0.4)
        self.assertEqual(self.marked(), [])

    def testARowClickClearsTheMarks(self):
        self.doubleClick(self.point(2, 2, 10))
        self.assertTrue(self.marked())
        for i in range(self.list.count()):
            if self.list.item(i).data(QtCore.Qt.UserRole) == "Pad":
                self.list.clearSelection()
                self.list.item(i).setSelected(True)
        pump(0.4)
        self.assertEqual(self.marked(), [])

    def testFreeCADKeymapMarksNothing(self):
        """The control: FreeCAD's double click keeps its behaviour, no marks."""
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        pump()
        self.doubleClick(self.point(2, 2, 10))
        self.assertEqual(self.marked(), [])


class TestCompactDialogGui(PolishCase):
    """P6: the panel that holds the dialog ends under the dialog's last box instead of running
    the view's full height; a dialog taller than the view stays inside the view and scrolls. The
    panel is the shell's card (ops#1419), which floats over the view and takes the height of what
    the dialog shows, plus its own "More" button where it folds rows of the dialog."""

    MARGIN = 40  # px below the last box: the card's frame and spacing

    def setUp(self):
        # room for the tallest dialog here (the Sketch one): the offscreen window is short
        mainWindow = Gui.getMainWindow()
        self.savedMaximized = mainWindow.isMaximized()
        self.savedSize = mainWindow.size()
        mainWindow.showNormal()
        mainWindow.resize(1600, 1500)
        pump(0.3)
        super().setUp()

    def tearDown(self):
        super().tearDown()
        mainWindow = Gui.getMainWindow()
        mainWindow.resize(self.savedSize)
        if self.savedMaximized:
            mainWindow.showMaximized()
        pump(0.5)

    def mdiBottom(self):
        return self.bottom(Gui.getMainWindow().findChild(QtWidgets.QMdiArea))

    def openDialog(self, opener):
        import chshell

        opener()
        pump(0.6)
        self.assertTrue(Gui.Control.activeDialog())
        card = chshell.get().card
        self.assertTrue(card.isVisible(), "the dialog's card isn't shown")
        return card

    def bottom(self, widget):
        return widget.mapToGlobal(QtCore.QPoint(0, widget.height())).y()

    def actionPanel(self):
        tasks = Gui.Shell.taskView()
        panels = [
            w
            for w in tasks.findChildren(QtWidgets.QWidget)
            if w.metaObject().className() == "QSint::ActionPanel" and w.isVisible()
        ]
        self.assertTrue(panels, "a shown task panel")
        return panels[0]

    def contentBottom(self):
        boxes = [w for w in self.actionPanel().children() if isinstance(w, QtWidgets.QWidget) and w.isVisible()]
        return max(self.bottom(w) for w in boxes)

    def scrollRange(self):
        area = self.actionPanel().parentWidget().parentWidget()  # viewport, then the scroll area
        return area.verticalScrollBar().maximum()

    def moreButton(self, panel):
        """The height of the card's own "More" button under the dialog, where it shows one."""
        buttons = panel.findChildren(QtWidgets.QAbstractButton, "ShellCardMore")
        return sum(b.height() for b in buttons if b.isVisible())

    def assertFitsContent(self, panel):
        content = self.contentBottom() + self.moreButton(panel)
        if content + self.MARGIN > self.mdiBottom():
            self.skipTest("the dialog is taller than the view here")
        self.assertLessEqual(self.bottom(panel), content + self.MARGIN, "the panel ends under its last box")
        self.assertEqual(self.scrollRange(), 0, "the boxes fit without scrolling")

    def testOnshapePadDialogEndsUnderItsLastBox(self):
        panel = self.openDialog(lambda: Gui.ActiveDocument.setEdit(self.pad.Name))
        self.assertFitsContent(panel)

    def testOnshapeSketchDialogEndsUnderItsLastBox(self):
        panel = self.openDialog(lambda: Gui.ActiveDocument.setEdit(self.sketch.Name))
        self.assertFitsContent(panel)

    def testOnshapeTallDialogScrolls(self):
        class Panel:
            def __init__(self):
                self.form = QtWidgets.QWidget()
                self.form.setMinimumHeight(4000)

        panel = self.openDialog(lambda: Gui.Control.showDialog(Panel()))
        self.assertLessEqual(self.bottom(panel), self.mdiBottom(), "capped at the view")
        self.assertGreater(self.scrollRange(), 0, "the boxes scroll")


class TestCameraCommandsGui(PolishCase):
    """ops#695: the camera commands' isActive() reads the view's camera, and View3DInventor's
    getCamera() throws while the view has none (being built or torn down). An exception from
    isActive() leaves the main window's update timer, which aborts FreeCAD on macOS. Designed
    state: the pad model's 3D view with its render manager's camera taken away for the check."""

    COMMANDS = ("Std_OrthographicCamera", "Std_PerspectiveCamera")

    def testCameraCommandsReadInactiveWithoutACamera(self):
        manager = self.view.getViewer().getSoRenderManager()
        camera = manager.getCamera()
        self.assertIsNotNone(camera)
        camera.ref()
        try:
            manager.setCamera(None)
            for name in self.COMMANDS:
                # Before ops#695 this raised "Could not find reference to 3D View camera"
                self.assertFalse(Gui.Command.get(name).isActive(), name)
        finally:
            manager.setCamera(camera)
            camera.unref()
        pump(0.1)
        self.assertEqual(
            [Gui.Command.get(name).isActive() for name in self.COMMANDS], [True, True]
        )
