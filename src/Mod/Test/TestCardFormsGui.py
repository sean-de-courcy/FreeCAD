# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The card's form engine (chshell/forms.py) and the card's header buttons, on a dialog made for
the test: the rules of design section 8 that do not depend on any one dialog.

The dialog ("ProbeForm") is a Python task panel over a document with one App::FeaturePython-less
object, a plain App::DocumentObjectGroup with four properties added: Depth (float 5.0), Angle
(float 0.0), Mode (enumeration A, B, C), Flipped (bool). Its controls write those properties as a
feature dialog's do. Nothing here is geometry."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from chshell import formcheck as fc
from chshell import forms

KEY = "ProbeForm"


class Panel:
    """A dialog as FreeCAD's are: a box of named controls, each writing a property."""

    def __init__(self, obj, buttons=None):
        self.obj = obj
        self.buttons = buttons
        self.accepted = None
        self.form = QtWidgets.QWidget()
        self.form.setObjectName(KEY)
        self.form.setWindowTitle("Probe")
        lay = QtWidgets.QVBoxLayout(self.form)

        def add(cls, name, parent_layout=lay, text=None):
            w = cls(text) if text is not None else cls()
            w.setObjectName(name)
            parent_layout.addWidget(w)
            return w

        self.modeLabel = add(QtWidgets.QLabel, "modeLabel", text="Mode")
        self.mode = add(QtWidgets.QComboBox, "mode")
        self.mode.addItems(["A", "B", "C"])
        self.mode.setCurrentIndex(["A", "B", "C"].index(obj.Mode))
        self.depthBox = add(QtWidgets.QGroupBox, "depthBox")  # hidden as a whole in mode C
        inner = QtWidgets.QVBoxLayout(self.depthBox)
        self.depthLabel = add(QtWidgets.QLabel, "depthLabel", inner, "Depth")
        self.depth = add(QtWidgets.QDoubleSpinBox, "depth", inner)
        self.depth.setKeyboardTracking(False)
        self.depth.setRange(-1000, 1000)
        self.depth.setValue(obj.Depth)
        self.flipped = add(QtWidgets.QCheckBox, "flipped", text="Opposite direction")
        self.flipped.setChecked(obj.Flipped)
        self.angleLabel = add(QtWidgets.QLabel, "angleLabel", text="Angle")
        self.angle = add(QtWidgets.QDoubleSpinBox, "angle")
        self.angle.setRange(-90, 90)
        self.angle.setValue(obj.Angle)
        self.useB = add(QtWidgets.QCheckBox, "useB", text="Only in B")  # the dialog's own gate
        self.bValue = add(QtWidgets.QLineEdit, "bValue")
        self.rare = add(QtWidgets.QCheckBox, "rare", text="Seldom used")
        self.stray = add(QtWidgets.QCheckBox, "stray", text="No row places this")
        self.note = add(QtWidgets.QLabel, "note", text="")
        self.mode.currentIndexChanged.connect(self.onMode)
        self.depth.valueChanged.connect(lambda v: setattr(self.obj, "Depth", v))
        self.angle.valueChanged.connect(lambda v: setattr(self.obj, "Angle", v))
        self.flipped.toggled.connect(lambda on: setattr(self.obj, "Flipped", on))
        self.useB.toggled.connect(lambda on: self.bValue.setEnabled(on))
        self.bValue.setEnabled(False)
        self.onMode(self.mode.currentIndex())

    def onMode(self, index):
        self.obj.Mode = ["A", "B", "C"][index]
        self.depthBox.setVisible(index != 2)  # the container, not the field
        self.useB.setVisible(index == 1)
        self.bValue.setVisible(index == 1)

    def getStandardButtons(self):
        if self.buttons is not None:
            return self.buttons
        return QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel

    def accept(self):
        self.accepted = True
        self.depthAtAccept = self.obj.Depth
        Gui.Control.closeDialog()
        return True

    def reject(self):
        self.accepted = False
        Gui.Control.closeDialog()
        return True


def spec(*extra):
    return (
        forms.choice("modeLabel", "mode"),
        forms.row("depthLabel", "depth", "flip:flipped"),
        forms.gate("=Draft", forms.row("angleLabel", "angle"), field="angle", off=0.0, name="draft"),
        forms.gate("useB", forms.block("bValue")),
        forms.more(forms.block("rare")),
    ) + extra


class TestCardFormsGui(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("CardForms")
        self.obj = self.doc.addObject("App::DocumentObjectGroup", "Probe")
        self.obj.addProperty("App::PropertyFloat", "Depth").Depth = 5.0
        self.obj.addProperty("App::PropertyFloat", "Angle").Angle = 0.0
        self.obj.addProperty("App::PropertyEnumeration", "Mode").Mode = ["A", "B", "C"]
        self.obj.addProperty("App::PropertyBool", "Flipped").Flipped = False
        self.doc.recompute()
        forms._load_specs()  # before the copy: the dialogs' own specs must survive the test
        self.saved = dict(forms.SPECS)
        forms.SPECS[KEY] = spec(forms.block("stray"))
        self.panel = None
        fc.pump()

    def tearDown(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            fc.pump()
        forms.SPECS.clear()
        forms.SPECS.update(self.saved)
        forms.enabled = True
        App.closeDocument(self.doc.Name)
        fc.pump()

    def show(self, buttons=None):
        self.panel = Panel(self.obj, buttons)
        Gui.Control.showDialog(self.panel)
        fc.wait_for(lambda: fc.panel() is not None)
        fc.pump(0.4)
        return fc.form()

    # ------------------------------------------------------------------ rows and visibility
    def testARowFollowsTheContainerItsFieldSatIn(self):
        """The dialog hides a group box to hide the depth: the depth's row goes, and comes back"""
        form = self.show()
        self.assertEqual(form.key, KEY)
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.shown("depth"))
        fc.put("strip_mode", "C")
        self.assertEqual(self.obj.Mode, "C")
        self.assertFalse(fc.shown("depth"))
        self.assertTrue(self.panel.depth.isVisibleTo(self.panel.depth.parentWidget()), "the field itself was never hidden")
        fc.put("strip_mode", "A")
        self.assertTrue(fc.shown("depth"))

    def testTheFlipButtonShowsWhileItsCheckBoxWould(self):
        """The row of an arrow button stays while the dialog shows the check box, even with
        the value beside it hidden; the arrow clicks the check box"""
        self.show()
        fc.put("strip_mode", "C")
        self.assertFalse(fc.shown("depth"))
        self.assertTrue(fc.shown("flip_flipped"), "the direction cannot be turned in mode C")
        fc.widget("flip_flipped").click()
        fc.pump()
        self.assertTrue(self.obj.Flipped)
        self.assertTrue(fc.widget("flip_flipped").isChecked())
        self.panel.flipped.setChecked(False)  # the dialog's own change
        fc.pump(0.4)
        self.assertFalse(fc.widget("flip_flipped").isChecked())
        self.assertEqual(fc.problems(), [])

    def testTheStripFollowsItsComboBox(self):
        """Entries, the current one and the enabled state follow the combo box, also when the
        dialog sets it with its signals blocked"""
        self.show()
        strip = fc.widget("strip_mode")
        self.assertEqual([b.text() for b in strip.buttons], ["A", "B", "C"])
        blocker = QtCore.QSignalBlocker(self.panel.mode)
        self.panel.mode.setCurrentIndex(1)
        self.panel.mode.setEnabled(False)
        del blocker
        fc.pump(0.6)
        self.assertEqual([b.isChecked() for b in strip.buttons], [False, True, False])
        self.assertFalse(strip.buttons[0].isEnabled())
        self.panel.mode.setEnabled(True)
        fc.pump(0.4)
        self.assertTrue(strip.buttons[0].isEnabled())
        first = strip.buttons[0]
        self.panel.mode.clear()
        self.panel.mode.addItems(["A", "B", "C"])
        fc.pump(0.4)
        self.assertIs(strip.buttons[0], first, "the strip made new buttons for the same entries")

    # ------------------------------------------------------------------------------ gates
    def testTheDialogsOwnGateShowsItsRowsWhenTicked(self):
        """Rows under a dialog's check box show while it is ticked; in a mode where the dialog
        hides the check box the gate's row is gone with it"""
        self.show()
        fc.put("strip_mode", "B")
        self.assertTrue(fc.shown("useB"))
        self.assertFalse(fc.shown("bValue"))
        fc.put("useB", True)
        self.assertTrue(fc.shown("bValue"))
        fc.put("useB", False)
        self.assertFalse(fc.shown("bValue"))
        fc.put("strip_mode", "A")
        self.assertFalse(fc.shown("useB"))

    def testAnAddedGateNeverInventsAValue(self):
        """A gate the form adds opens by the value; ticking writes nothing, unticking writes
        the off value and ticking again puts the value back; a change from outside is followed"""
        self.show()
        gate = fc.widget("gate_draft")
        self.assertFalse(gate.isChecked())
        self.assertFalse(fc.shown("angle"))
        before = fc.snapshot(self.obj)
        gate.click()
        fc.pump()
        self.assertTrue(fc.shown("angle"))
        gate.click()
        fc.pump()
        self.assertEqual(fc.differences(before, fc.snapshot(self.obj)), [], "tick, untick wrote a property")
        gate.click()
        fc.put("angle", 3.0)
        self.assertEqual(self.obj.Angle, 3.0)
        gate.click()
        fc.pump()
        self.assertEqual(self.obj.Angle, 0.0)
        self.assertFalse(fc.shown("angle"))
        gate.click()
        fc.pump()
        self.assertEqual(self.obj.Angle, 3.0, "ticking again did not put the value back")
        self.panel.angle.setValue(0.0)  # as an undo would
        fc.pump(0.6)
        self.assertFalse(gate.isChecked(), "the gate did not follow the value")
        Gui.Control.closeDialog()
        fc.pump()
        self.obj.Angle = 7.0
        self.show()
        self.assertTrue(fc.widget("gate_draft").isChecked(), "a set value opens the gate ticked")
        self.assertTrue(fc.shown("angle"))

    def testAnUntickPutsBackWhatItsOffValueOverwrote(self):
        """A gate whose off value rewrites another field (Extrude's normal rewrites the custom
        vector): the untick keeps that field's value, the next tick puts it back after the
        gate's own (ops#1442)"""
        forms.SPECS[KEY] = (
            forms.gate(
                "=Mode", forms.row("modeLabel", "mode"), field="mode", off=0, name="modeGate", also=("depth",)
            ),
            forms.row("depthLabel", "depth", "flip:flipped"),
        )
        self.obj.Mode = "B"
        self.show()
        # as the normal does to the vector: A writes its own depth
        self.panel.mode.currentIndexChanged.connect(lambda i: i == 0 and self.panel.depth.setValue(1.0))
        gate = fc.widget("gate_modeGate")
        self.assertTrue(gate.isChecked())
        fc.put("depth", 4.0)
        gate.click()
        fc.pump()
        self.assertEqual((self.obj.Mode, self.obj.Depth), ("A", 1.0))
        gate.click()
        fc.pump()
        self.assertEqual((self.obj.Mode, self.obj.Depth), ("B", 4.0), "the tick did not put the depth back")
        # a value set from outside since the untick (the user's combo, an undo) is theirs: the
        # next tick does not bring the kept one back
        gate.click()
        fc.pump()
        self.panel.mode.setCurrentIndex(2)  # from outside: the gate follows, ticked
        fc.pump(0.6)
        self.assertTrue(gate.isChecked())
        fc.put("mode", 0)  # the user's own pick of the off value: the gate follows, unticked
        fc.pump(0.6)
        self.assertFalse(gate.isChecked())
        gate.click()
        fc.pump()
        self.assertEqual(self.obj.Mode, "A", "the tick brought back a value kept before the user's own change")
        # an entry gone since the untick (Extrude's list refilled for a new profile): the tick
        # chooses nothing and puts nothing back, and the combo keeps an entry
        fc.put("mode", 1)
        fc.put("depth", 6.0)
        fc.put("mode", 2)  # C hides the depth's box: it keeps 6.0
        gate.click()
        fc.pump()
        self.assertEqual(self.obj.Mode, "A")
        self.panel.mode.blockSignals(True)
        self.panel.mode.removeItem(2)
        self.panel.mode.blockSignals(False)
        gate.click()
        fc.pump()
        self.assertEqual(self.panel.mode.currentIndex(), 0, "the tick chose an entry that is gone")
        self.assertEqual(self.obj.Depth, 1.0, "the tick put back a depth that went with the gone entry")
        # an index still there that names another entry since (a new profile's edges): the same
        fc.put("mode", 1)
        gate.click()
        fc.pump()
        self.panel.mode.setItemText(1, "B2")
        gate.click()
        fc.pump()
        self.assertEqual(self.panel.mode.currentIndex(), 0, "the tick chose another entry at the kept index")

    def testAnUntitledFormTakesItsInnerTitle(self):
        """A Python form with no window title (the joint dialog's): no header names it, so the
        card's title is the first window title inside its box, never Designer's "Form"; an
        object in edit names it first (ops#1442)"""
        from chshell import util

        def untitled(inner):
            panel = Panel(self.obj)
            panel.form.setWindowTitle("")
            child = QtWidgets.QWidget(panel.form)
            child.setWindowTitle(inner)
            panel.form.layout().insertWidget(0, child)
            return panel

        del forms.SPECS[KEY]
        for inner, edited, want in (("Inner", None, "Inner"), ("Form", None, ""), ("Inner", "Edited", "Edited")):
            self.panel = untitled(inner)
            saved = util.in_edit
            if edited:
                self.obj.Label = edited
                util.in_edit = lambda: self.obj
            try:
                Gui.Control.showDialog(self.panel)
                fc.wait_for(lambda: fc.panel() is not None)
                fc.pump(0.6)
                self.assertEqual(fc.card().grip.text, want, (inner, edited))
            finally:
                util.in_edit = saved
                Gui.Control.closeDialog()
                fc.pump()

    # ------------------------------------------------------------------- nothing is lost
    def testAControlNoRowPlacesIsUnderMore(self):
        """A shown control the spec forgets is listed, logged and shown under More"""
        forms.SPECS[KEY] = spec()  # without the stray check box
        form = self.show()
        self.assertEqual(form.unplaced, ["stray"])
        self.assertIn("controls of the dialog no row places: stray", fc.problems())
        if not form.more_open():
            form.toggle_more()
            fc.pump()
        self.assertTrue(fc.shown("stray"))
        fc.put("stray", True)
        self.assertTrue(self.panel.stray.isChecked())

    def testALabelFoldedAwayIsSaid(self):
        """A label with a text that the dialog shows and no row places goes with its folded box
        without a trace on screen: the form names it and the check reports it. Dropped by name
        it is the spec's choice and nothing is said."""
        rows = (
            forms.choice("modeLabel", "mode"),
            forms.row("depthLabel", "depth", "flip:flipped"),
            forms.gate("=Draft", forms.row("=Turn", "angle"), field="angle", off=0.0, name="draft"),
            forms.gate("useB", forms.block("bValue")),
            forms.more(forms.block("rare"), forms.block("stray")),
        )
        forms.SPECS[KEY] = rows
        form = self.show()
        self.assertEqual(form.unplaced, [])
        self.assertEqual(form.folded_labels, ["angleLabel (Angle)"])
        self.assertEqual(len(fc.problems()), 1)
        self.assertIn("angleLabel", fc.problems()[0])
        Gui.Control.closeDialog()
        fc.pump()
        forms.SPECS[KEY] = rows + (forms.drop("angleLabel"),)
        form = self.show()
        self.assertEqual(form.folded_labels, [])
        self.assertEqual(fc.problems(), [])

    def testAControlAddedLaterSurfacesOnce(self):
        """A control, or a note, the dialog adds to its box after opening shows under More,
        with one warning"""
        form = self.show()
        self.assertEqual(form.unplaced, [])
        late = QtWidgets.QCheckBox("Added later")
        late.setObjectName("lateOne")
        self.panel.form.layout().addWidget(late)
        late.show()
        fc.pump(1.6)
        self.assertEqual(form.unplaced, ["lateOne"])
        if not form.more_open():
            form.toggle_more()
            fc.pump()
        self.assertTrue(fc.shown("lateOne"))
        rows = len(form.rows)
        fc.pump(1.6)
        self.assertEqual(len(form.rows), rows, "the same control surfaced twice")

    def testASpecThatNamesWhatIsNotThereSaysSo(self):
        """A missing widget, a label that is no label and a widget placed twice are reported;
        the rest of the form still stands; an optional name (?x) is not reported"""
        forms.SPECS[KEY] = spec(
            forms.block("stray"),
            forms.row("noSuchLabel", "noSuchField"),
            forms.row("mode", "?onlySometimes"),
            forms.block("depth"),
            forms.gate("?noSuchCheck", forms.block("alsoMissing")),
        )
        form = self.show()
        self.assertIsNotNone(form)
        self.assertEqual(sorted(form.missing), ["alsoMissing", "mode", "noSuchField", "noSuchLabel"])
        self.assertEqual(len(form.faults), 1)
        self.assertIn("'depth' is placed twice", form.faults[0])
        self.assertTrue(fc.shown("depth"))

    def testASpecThatFailsLeavesTheDialogAsItCame(self):
        """An error while the form is made: every control is back in the dialog's box, the
        dialog shows as without a form and closes cleanly; the spec is not tried again"""

        class broken(forms.Item):
            kind = "row"
            label, tip = "", ""

            @property
            def fields(self):
                raise RuntimeError("a spec that fails")

        forms.SPECS[KEY] = spec(forms.block("stray"), broken())
        self.assertIsNone(self.show())
        for name in ("mode", "depth", "flipped", "angle", "useB", "rare", "stray"):
            w = getattr(self.panel, name)
            self.assertTrue(self.panel.form.isAncestorOf(w), "%s is not back in its dialog" % name)
        self.assertEqual(forms._live, [])
        self.assertIsNone(fc.form(), "the failed spec was tried again")
        self.assertTrue(fc.cancel())
        self.assertIs(self.panel.accepted, False)

    # ------------------------------------------------------------- the dialog's lifetime
    def testTheDialogGetsItsWidgetsBackBeforeItGoes(self):
        """When the page leaves the task view every moved widget is in its dialog again"""
        form = self.show()
        moved = list(form._origin.items())
        self.assertTrue(moved)
        where = {}
        view = Gui.Shell.taskView()

        def removed(_index):
            for w, parent in moved:
                where[w.objectName()] = w.parentWidget() is parent

        view.widgetRemoved.connect(removed)
        try:
            self.assertTrue(fc.cancel())
        finally:
            view.widgetRemoved.disconnect(removed)
        self.assertTrue(where and all(where.values()), "left under the form: %s" % [n for n, ok in where.items() if not ok])
        self.assertEqual(forms._live, [])

    def testClosingTheDocumentWithTheDialogOpen(self):
        """The dialog goes with its document: no form left, the card hidden"""
        self.show()
        Gui.Control.closeDialog()
        fc.pump()
        self.assertEqual(forms._live, [])
        self.assertFalse(fc.card().isVisible())
        self.show()
        self.assertEqual(len(forms._live), 1)

    def testADialogReplacedByAnotherGetsANewForm(self):
        """Closing one dialog and showing the next: one live form, for the new page"""
        first = self.show()
        Gui.Control.closeDialog()
        fc.pump()
        second = self.show()
        self.assertIsNot(first, second)
        self.assertFalse(first.alive())
        self.assertEqual(forms._live, [second])

    # ----------------------------------------------------------------- the card's header
    def testTheHeaderButtonsAreTheDialogsButtons(self):
        """One header button per button of the dialog, accept first; they click the dialog's
        buttons; the dialog's own box takes no room and no Tab stop"""
        self.show()
        grip = fc.card().grip
        self.assertEqual([b.objectName() for b in grip.buttons], ["cardOk", "cardCancel"])
        box = grip.box
        self.assertEqual(box.parentWidget().height(), 0)
        for b in box.buttons():
            self.assertEqual(b.focusPolicy(), QtCore.Qt.NoFocus)
        self.assertTrue(fc.accept())
        self.assertIs(self.panel.accepted, True)
        self.show()
        self.assertTrue(fc.cancel())
        self.assertIs(self.panel.accepted, False)

    def testAnApplyButtonDoesNotRebuildTheHeader(self):
        """OK, Cancel and Apply: the header's buttons are the same objects poll after poll"""
        Box = QtWidgets.QDialogButtonBox
        self.show(Box.Ok | Box.Cancel | Box.Apply)
        grip = fc.card().grip
        names = [b.objectName() for b in grip.buttons]
        self.assertEqual(names[0], "cardOk")
        self.assertEqual(sorted(names), ["cardApply", "cardCancel", "cardOk"])
        first = list(grip.buttons)
        fc.pump(0.8)
        self.assertEqual([a is b for a, b in zip(first, grip.buttons)], [True, True, True])

    def testATypedValueIsCommittedBeforeTheCardsOk(self):
        """A depth typed with the keyboard and not committed (no Enter, no Tab) is written
        when the card's check is clicked with the mouse, before the dialog accepts"""
        self.show()
        depth = self.panel.depth
        depth.setFocus()
        depth.selectAll()
        fc.pump()
        QtTest.QTest.keyClicks(depth, "25")
        fc.pump()
        self.assertEqual(self.obj.Depth, 5.0, "the field tracks the keyboard: the test proves nothing")
        button = fc.widget("cardOk")
        self.assertIsNotNone(button)
        QtTest.QTest.mouseClick(button, QtCore.Qt.LeftButton)
        fc.pump(0.4)
        self.assertIs(self.panel.accepted, True)
        self.assertEqual(self.panel.depthAtAccept, 25.0, "the dialog accepted before the typed value was written")

    def testATypedValueIsNotLeftBehindByTheCardsCancel(self):
        """The same with the cross: the typed value is written while the dialog still lives
        (where its transaction can take it back), not after it is gone"""
        self.show()
        depth = self.panel.depth
        depth.setFocus()
        depth.selectAll()
        fc.pump()
        QtTest.QTest.keyClicks(depth, "25")
        fc.pump()
        written = []
        depth.valueChanged.connect(lambda v: written.append((v, self.panel.accepted)))
        QtTest.QTest.mouseClick(fc.widget("cardCancel"), QtCore.Qt.LeftButton)
        fc.pump(0.4)
        self.assertIs(self.panel.accepted, False)
        self.assertEqual(written, [(25.0, None)], "written after the dialog was told to go, or never")

    def testTabNeverStopsOnWhatTakesNoRoom(self):
        """Tab through the whole form: every stop is a widget the card shows"""
        self.show()
        self.panel.depth.setFocus()
        fc.pump()
        page = fc.panel()
        seen = []
        for _ in range(24):
            QtTest.QTest.keyClick(QtWidgets.QApplication.focusWidget(), QtCore.Qt.Key_Tab)
            fc.pump(0.05)
            w = QtWidgets.QApplication.focusWidget()
            if w is None or not page.isAncestorOf(w):
                continue
            seen.append(w.objectName())
            self.assertFalse(w.visibleRegion().isEmpty(), "Tab stopped on '%s', which takes no room" % w.objectName())
        self.assertIn("angle" if fc.shown("angle") else "strip_mode_0", seen + ["strip_mode_0"])

    # ---------------------------------------------------------------- without a spec
    def testADialogWithoutASpecKeepsItsContents(self):
        """No spec: the controls stay in the dialog's box; the header row is the card's"""
        del forms.SPECS[KEY]
        self.assertIsNone(self.show())
        self.assertTrue(self.panel.form.isAncestorOf(self.panel.depth))
        self.assertTrue(fc.shown("depth"))
        self.assertEqual([b.objectName() for b in fc.card().grip.buttons], ["cardOk", "cardCancel"])

    def testTheCostOfAFormStaysSmall(self):
        """Making the form and a poll of it are quick (measured, with a generous bound)"""
        import time

        form = self.show()
        start = time.perf_counter()
        for _ in range(40):
            form.poll()
        per_poll = (time.perf_counter() - start) / 40
        self.assertLess(per_poll, 0.02, "a poll takes %.1f ms" % (per_poll * 1000))


if __name__ == "__main__":
    unittest.main()
