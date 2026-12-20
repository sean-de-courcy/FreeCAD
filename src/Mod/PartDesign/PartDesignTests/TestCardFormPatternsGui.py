# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The pattern dialogs in the card (chshell/formspecs/patterns.py): each form is whole in every
mode, each field still drives its property, and the form writes nothing by itself.

Designed geometry: one part. Base, a 40 x 40 square centred on the origin (x, y -20..20) on the
XY plane, padded 10 (16000). Boss, a 6 x 6 square at x -17..-11, y -3..3 on the same plane,
padded 15: 5 of it stand above the base (6 x 6 x 5 = 180). Every instance of the boss that lands
on the base adds 180, so a pattern's shape is 16000 + 180 n for n instances:

- Linear, along the sketch's horizontal axis (+x), spacing 10: instances at x -17, -7, 3, 13
  (the fourth ends at x 19, still on the base).
- Circular, about the sketch's normal axis (z through the origin), 360 degrees: 4 instances a
  quarter turn apart, each 14 from the axis.
- Mirror, about the sketch's vertical axis (the YZ plane): one more boss at x 11..17 (2 in all).
- Curve, along a line of its own sketch from (-14, 0) to (6, 0), 20 long: Equal spacing puts
  instance i of n at 20 i / (n - 1) along it (2: x +20; 3: +10 and +20).
- Face linear pattern of the boss's five faces above the base, along the base X axis, spacing
  20: 2 instances.

The studio mirror has its own part: a 20 x 20 square at x 5..25, y -10..10 padded 10 (4000) in a
Part Studio; mirrored as a new part about the part's YZ plane it gives a second 4000 at
x -25..-5."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
import shiboken6
from PySide6 import QtCore, QtWidgets

from chshell import formcheck as fc
from chshell import forms
from PartDesignTests.TestStudio import faceAt, pad, sketch, xyPlane

V = App.Vector


def under(holder, name):
    """A widget by name under the dialog's widget `holder` (the two direction groups hold
    widgets of the same names)."""
    box = fc.widget(holder)
    return box.findChild(QtWidgets.QWidget, name) if box is not None else None


def seen(w):
    return bool(w is not None and w.isVisible() and not w.visibleRegion().isEmpty())


def setv(w, value):
    if isinstance(w, QtWidgets.QComboBox) and isinstance(value, str):
        index = w.findText(value)
        assert index >= 0, "no entry '%s'" % value
        value = index
    forms.set_value(w, value)
    fc.pump(0.3)


def count(w, n):
    """Gui::UIntSpinBox keeps its unsigned value shifted into int's range."""
    w.setValue(n - 2**31)
    fc.pump(0.3)


def texts(lw):
    return [lw.item(i).text() for i in range(lw.count())]


class PendingAtRestore:
    """Document observer: whether any of `timers` is still running at each property change of
    `doc` (the abort of a Cancel restoring the properties)"""

    def __init__(self, doc, timers):
        self.doc, self.timers, self.seen = doc, timers, []

    def slotChangedObject(self, obj, prop):
        if obj.Document == self.doc:
            self.seen.append(any(shiboken6.isValid(t) and t.isActive() for t in self.timers))


class Case(unittest.TestCase):
    """The designed part, and what every dialog's tests share."""

    KEY = ""
    COMMAND = ""

    def setUp(self):
        self.doc = App.newDocument("CardFormPatterns")
        self.build()
        self.doc.recompute()
        fc.pump()

    def build(self):
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (-20, -20, 20, 20)), 10)
        self.bossSk = sketch(self.body, "BossSk", xyPlane(self.body), (-17, -3, -11, 3))
        self.boss = pad(self.body, "Boss", self.bossSk, 15)
        self.doc.recompute()
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", self.body)
        self.feature = self.make()
        if self.feature is not None and self.body.Tip != self.feature:
            self.body.Tip = self.feature  # a feature made by code is not at the part's end by itself

    def make(self):
        return None

    def tearDown(self):
        if fc.panel() is not None:
            fc.cancel()
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        Gui.Selection.clearSelection()
        App.closeDocument(self.doc.Name)
        fc.pump()

    def again(self):
        self.tearDown()
        self.setUp()

    def open(self):
        form = fc.edit(self.feature)
        self.assertIsNotNone(form, "the dialog has no form")
        self.assertEqual(form.key, self.KEY)
        self.assertEqual(fc.problems(), [])
        return form

    def run_command(self, *picks):
        """The feature's command on a selection: the creation dialog. Returns its form."""
        Gui.Selection.clearSelection()
        for obj, sub in picks:
            Gui.Selection.addSelection(self.doc.Name, obj.Name, sub)
        Gui.runCommand(self.COMMAND)
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None), "no dialog")
        fc.pump(0.5)
        return fc.form()

    def until(self, condition, what=""):
        self.assertTrue(fc.wait_for(condition, 3.0), what)

    def watched(self):
        return [self.feature, self.boss, self.base, self.body]

    def written(self, play=None):
        """What open, (play,) OK writes: the properties that differ"""
        before = fc.snapshot(*self.watched())
        fc.edit(self.feature)
        if play is not None:
            play()
        self.assertTrue(fc.accept())
        return fc.differences(before, fc.snapshot(*self.watched()))

    def assertWritesNothingOfItsOwn(self, play=None):
        """Open, OK writes what the dialog writes without its form; `play` (tick and untick the
        gates) adds nothing"""
        with fc.without_forms():
            alone = self.written()
        self.again()
        self.assertEqual(self.written(), alone)
        if play is not None:
            self.again()
            self.assertEqual(self.written(play), alone)
        return alone

    def assertCancelRestores(self, change, leaves=(), cancel=fc.cancel):
        """Open, change fields, Cancel: every property is back, but for what the dialog leaves
        behind without its form too (`leaves`: a defect of the dialog, not the form's)"""

        def left():
            before = fc.snapshot(*self.watched())
            fc.edit(self.feature)
            change()
            changed = fc.differences(before, fc.snapshot(*self.watched()))
            cancel()
            return changed, fc.differences(before, fc.snapshot(*self.watched()))

        with fc.without_forms():
            _changed, alone = left()
        self.again()
        changed, mine = left()
        self.assertNotEqual(changed, [], "nothing was changed")
        self.assertEqual(mine, alone)
        self.assertEqual([name.split(".", 1)[1] for name in mine], list(leaves))

    def pendingUpdates(self):
        """The open dialog's debounced updates still to fire (the panels' single-shot timers)"""
        page = fc.panel()
        if page is None:
            return []
        return [
            t
            for t in page.findChildren(QtCore.QTimer)
            if t.isActive() and t.isSingleShot() and t.parent() is not None
            and t.parent().metaObject().className().endswith("Parameters")
        ]

    def assertAFastCancelRestores(self, change, pending=True):
        """Open, change a field and Cancel at once, inside the dialog's update delay (ops#1477):
        Cancel drops the pending update before it takes the changes back (left pending, it fired
        inside the cancel's own recompute and the nested recompute of the feature hung FreeCAD, as
        the face pattern's did, ops#1473); the dialog closes and every property is back.

        The update's state is read while the abort restores the properties: the click deletes the
        panel, and its timer with it, before any event is pumped, so a timer that fired too late
        could not be seen after the click."""
        before = fc.snapshot(*self.watched())
        fc.edit(self.feature)
        change()  # no events pumped from here to Cancel's click
        timers = self.pendingUpdates()
        if pending:
            self.assertNotEqual(timers, [], "no update is pending at Cancel: the test misses the race")
        watch = PendingAtRestore(self.doc, timers)
        App.addDocumentObserver(watch)
        try:
            self.assertTrue(fc.cancel())
        finally:
            App.removeDocumentObserver(watch)
        self.assertIsNone(fc.panel(), "the dialog is still open")
        self.assertNotEqual(watch.seen, [], "Cancel restored nothing")
        self.assertFalse(any(watch.seen), "the update was still pending while Cancel took the changes back")
        self.assertEqual(fc.differences(before, fc.snapshot(*self.watched())), [])

    def assertAttachesToANewFeature(self, type_id, *picks):
        """The command on a selection: the creation dialog has the same form, whole; Cancel
        leaves no feature behind"""
        names = {o.Name for o in self.doc.Objects}
        form = self.run_command(*(picks or [(self.boss, "")]))
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, self.KEY)
        self.assertEqual(fc.problems(), [])
        made = [o for o in self.doc.Objects if o.Name not in names and o.TypeId == type_id]
        self.assertEqual(len(made), 1)
        fc.cancel()
        self.assertEqual({o.Name for o in self.doc.Objects}, names)

    def tourTheSharedControls(self):
        """The whole body or features, "More" unfolded, Reapply: the form stays whole and the
        properties follow"""
        fc.put("radioTransformBody", True)
        self.assertEqual(self.feature.TransformMode, "Whole shape")
        self.assertEqual(fc.problems(), [])
        self.assertFalse(fc.widget("entries").isEnabled(), "the features list is not greyed")
        self.assertFalse(fc.widget("checkBoxReapply").isEnabled())
        fc.put("radioTransformToolShapes", True)
        self.assertEqual(self.feature.TransformMode, "Features")
        self.assertTrue(fc.widget("entries").isEnabled())
        self.assertEqual(texts(fc.widget("entries")), ["Boss"])
        form = fc.form()
        was = form.more_open()
        if was:
            form.toggle_more()
            fc.pump()
        self.assertFalse(fc.shown("checkBoxUpdateView"))
        form.toggle_more()
        fc.pump()
        try:
            self.assertTrue(fc.shown("checkBoxUpdateView"))
            self.assertEqual(fc.problems(), [])
        finally:
            if not was:
                form.toggle_more()
        fc.put("checkBoxReapply", True)
        self.assertTrue(self.feature.Reapply)
        fc.put("checkBoxReapply", False)
        self.assertFalse(self.feature.Reapply)


class TestCardFormLinearPatternGui(Case):
    KEY = "parametersWidgetPlaceholder"
    COMMAND = "PartDesign_LinearPattern"
    ONE, TWO = "parametersWidgetPlaceholder", "parametersWidgetPlaceholder2"

    def make(self):
        p = self.body.newObject("PartDesign::LinearPattern", "Row")
        p.Originals = [self.boss]
        p.Direction = (self.bossSk, ["H_Axis"])
        p.Mode = "Spacing"
        p.Offset = 10
        p.Occurrences = 2
        return p

    def tickSecond(self, on=True):
        """Second direction: a check box, and once ticked a checkable group"""
        if on:
            setv(under(self.TWO, "enableCheckbox"), True)
        else:
            under(self.TWO, "groupBox").setChecked(False)
            fc.pump(0.3)

    def testTheFormIsWholeInEveryMode(self):
        """No control is lost or unplaced: both modes of both directions, Skip, the whole body"""
        self.open()
        for index in (0, 1):
            setv(under(self.ONE, "comboMode"), index)
            self.assertEqual(fc.problems(), [], "mode %d" % index)
        self.tickSecond()
        for index in (0, 1):
            setv(under(self.TWO, "comboMode"), index)
            self.assertEqual(fc.problems(), [], "second mode %d" % index)
        fc.put("checkSkip", True)
        self.assertEqual(fc.problems(), [])
        self.tourTheSharedControls()
        fc.cancel()

    def testRowsFollowTheMode(self):
        """Extent shows the length, Spacing the spacing; the second direction's fields and the
        skip list show while their boxes are ticked"""
        self.open()
        self.assertEqual(
            [r[0] for r in fc.rows()],
            ["widget", "groupFeatureList", self.ONE, "checkCentered", self.TWO, "checkBoxReapply", "checkSkip",
             "opacitySlider"],
        )
        setv(under(self.ONE, "comboMode"), "Extent")
        self.assertEqual(self.feature.Mode, "Extent")
        self.assertTrue(seen(under(self.ONE, "spinExtent")))
        self.assertFalse(seen(under(self.ONE, "spinSpacing")))
        setv(under(self.ONE, "comboMode"), "Spacing")
        self.assertEqual(self.feature.Mode, "Spacing")
        self.assertFalse(seen(under(self.ONE, "spinExtent")))
        self.assertTrue(seen(under(self.ONE, "spinSpacing")))
        self.assertTrue(seen(under(self.TWO, "enableCheckbox")))
        self.assertFalse(seen(under(self.TWO, "spinOccurrences")))
        self.tickSecond()
        self.assertFalse(seen(under(self.TWO, "enableCheckbox")))
        self.assertTrue(seen(under(self.TWO, "spinOccurrences")))
        self.assertTrue(seen(fc.widget("checkCentered2")))
        self.tickSecond(False)
        self.assertTrue(seen(under(self.TWO, "enableCheckbox")))
        self.assertFalse(seen(under(self.TWO, "spinOccurrences")))
        self.assertFalse(fc.shown("editSkipped"))
        fc.put("checkSkip", True)
        self.assertTrue(fc.shown("editSkipped"))
        fc.put("checkSkip", False)
        self.assertFalse(fc.shown("editSkipped"))
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """Direction, flip, mode, length, spacing, count, Centered, the second direction's own,
        Reapply, Skip: the property follows; OK keeps 3 instances (16000 + 3 x 180)"""
        p = self.feature
        self.open()
        setv(under(self.ONE, "comboDirection"), "Vertical sketch axis")
        self.assertEqual(p.Direction, (self.bossSk, ["V_Axis"]))
        setv(under(self.ONE, "comboDirection"), "Horizontal sketch axis")
        self.assertEqual(p.Direction, (self.bossSk, ["H_Axis"]))
        under(self.ONE, "PushButtonReverse").click()
        self.until(lambda: p.Reversed, "the arrow does not flip the direction")
        under(self.ONE, "PushButtonReverse").click()
        self.until(lambda: not p.Reversed)
        setv(under(self.ONE, "comboMode"), "Extent")
        setv(under(self.ONE, "spinExtent"), 24.0)
        self.assertAlmostEqual(p.Length.Value, 24.0)
        setv(under(self.ONE, "comboMode"), "Spacing")
        setv(under(self.ONE, "spinSpacing"), 12.0)
        self.assertAlmostEqual(p.Offset.Value, 12.0)
        setv(under(self.ONE, "spinSpacing"), 10.0)
        count(under(self.ONE, "spinOccurrences"), 3)
        self.assertEqual(p.Occurrences, 3)
        fc.put("checkCentered", True)
        self.assertTrue(p.Centered)
        fc.put("checkCentered", False)
        self.assertFalse(p.Centered)
        self.tickSecond()
        setv(under(self.TWO, "comboDirection"), "Vertical sketch axis")
        self.assertEqual(p.Direction2, (self.bossSk, ["V_Axis"]))
        count(under(self.TWO, "spinOccurrences"), 2)
        self.assertEqual(p.Occurrences2, 2)
        setv(under(self.TWO, "comboMode"), "Spacing")
        self.assertEqual(p.Mode2, "Spacing")
        setv(under(self.TWO, "spinSpacing"), 7.0)
        self.assertAlmostEqual(p.Offset2.Value, 7.0)
        setv(under(self.TWO, "comboMode"), "Extent")
        self.assertEqual(p.Mode2, "Extent")
        setv(under(self.TWO, "spinExtent"), 9.0)
        self.assertAlmostEqual(p.Length2.Value, 9.0)
        under(self.TWO, "PushButtonReverse").click()
        self.until(lambda: p.Reversed2)
        fc.put("checkCentered2", True)
        self.assertTrue(p.Centered2)
        fc.put("checkCentered2", False)
        self.tickSecond(False)
        self.assertEqual(p.Occurrences2, 1, "unticked, the second direction is count 1")
        fc.put("checkSkip", True)
        fc.put("editSkipped", "(1, 0)")
        self.assertEqual(list(p.SkippedInstances), [1, 0])
        fc.put("checkSkip", False)
        self.assertEqual(list(p.SkippedInstances), [])
        self.tourTheSharedControls()
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertEqual(p.Occurrences, 3)
        self.assertAlmostEqual(p.Shape.Volume, 16000 + 3 * 180, places=3)

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form, also after ticking and
        unticking Skip and the second direction"""

        def play():
            fc.put("checkSkip", True)
            fc.put("checkSkip", False)
            self.tickSecond()
            self.tickSecond(False)

        self.assertWritesNothingOfItsOwn(play)
        self.doc.recompute()
        self.assertAlmostEqual(self.feature.Shape.Volume, 16000 + 2 * 180, places=3)

    def testCancelRestoresEveryProperty(self):
        def change():
            count(under(self.ONE, "spinOccurrences"), 4)
            setv(under(self.ONE, "spinSpacing"), 8.0)
            fc.put("checkCentered", True)
            self.tickSecond()
            count(under(self.TWO, "spinOccurrences"), 2)
            fc.put("checkSkip", True)
            fc.put("editSkipped", "(1, 0)")
            fc.put("checkBoxReapply", True)

        self.assertCancelRestores(change)

    def testCancelRestoresWhatTheAbortRewrites(self):
        """The second direction restored last by the abort writes its offset again (the order of
        the restore differs by platform: on macOS it stayed): Cancel still leaves every property
        as before the dialog"""

        def cancel():
            with fc.written_after_restore(self.feature, Offset2=17.0):
                fc.cancel()

        self.assertCancelRestores(self.tickSecond, cancel=cancel)

    def testAFastCancelRestoresEveryProperty(self):
        def change():
            under(self.ONE, "spinOccurrences").setValue(4 - 2**31)
            forms.set_value(under(self.ONE, "spinSpacing"), 8.0)

        self.assertAFastCancelRestores(change)

    def testTheFormAttachesToANewPattern(self):
        self.assertAttachesToANewFeature("PartDesign::LinearPattern")


class TestCardFormPolarPatternGui(Case):
    KEY = "parametersWidgetPlaceholder"
    COMMAND = "PartDesign_PolarPattern"
    ONE = "parametersWidgetPlaceholder"

    def make(self):
        p = self.body.newObject("PartDesign::PolarPattern", "Ring")
        p.Originals = [self.boss]
        p.Axis = (self.bossSk, ["N_Axis"])
        p.Mode = "Extent"
        p.Angle = 360
        p.Occurrences = 4
        return p

    def testTheFormIsWholeInEveryMode(self):
        """Total angle and angular spacing, Skip, the whole body: nothing lost or unplaced"""
        self.open()
        for index in (0, 1):
            setv(under(self.ONE, "comboMode"), index)
            self.assertEqual(fc.problems(), [], "mode %d" % index)
        fc.put("checkSkip", True)
        self.assertEqual(fc.problems(), [])
        self.tourTheSharedControls()
        fc.cancel()

    def testRowsFollowTheMode(self):
        """Total angle shows the angle, angular spacing the spacing; no second direction"""
        self.open()
        setv(under(self.ONE, "comboMode"), 1)
        self.assertEqual(self.feature.Mode, "Spacing")
        self.assertFalse(seen(under(self.ONE, "spinExtent")))
        self.assertTrue(seen(under(self.ONE, "spinSpacing")))
        setv(under(self.ONE, "comboMode"), 0)
        self.assertEqual(self.feature.Mode, "Extent")
        self.assertTrue(seen(under(self.ONE, "spinExtent")))
        self.assertFalse(seen(under(self.ONE, "spinSpacing")))
        self.assertIsNone(under("parametersWidgetPlaceholder2", "enableCheckbox"))
        self.assertIsNone(fc.widget("parallelBanner"))
        self.assertFalse(fc.shown("editSkipped"))
        fc.put("checkSkip", True)
        self.assertTrue(fc.shown("editSkipped"))
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """Axis, flip, mode, angle, spacing, count, Centered, Reapply, Skip; OK keeps 2 instances
        half a turn apart (16000 + 2 x 180)"""
        p = self.feature
        self.open()
        setv(under(self.ONE, "comboDirection"), "Base Z-axis")
        self.assertEqual(p.Axis[0].Role, "Z_Axis")
        setv(under(self.ONE, "comboDirection"), "Normal sketch axis")
        self.assertEqual(p.Axis, (self.bossSk, ["N_Axis"]))
        under(self.ONE, "PushButtonReverse").click()
        self.until(lambda: p.Reversed, "the arrow does not flip the turn")
        setv(under(self.ONE, "comboMode"), 1)
        setv(under(self.ONE, "spinSpacing"), 45.0)
        self.assertAlmostEqual(p.Offset.Value, 45.0)
        setv(under(self.ONE, "comboMode"), 0)
        setv(under(self.ONE, "spinExtent"), 180.0)
        self.assertAlmostEqual(p.Angle.Value, 180.0)
        setv(under(self.ONE, "spinExtent"), 360.0)
        count(under(self.ONE, "spinOccurrences"), 2)
        self.assertEqual(p.Occurrences, 2)
        fc.put("checkCentered", True)
        self.assertTrue(p.Centered)
        fc.put("checkCentered", False)
        fc.put("checkSkip", True)
        fc.put("editSkipped", "1")
        self.assertEqual(list(p.SkippedInstances), [1])
        fc.put("checkSkip", False)
        self.assertEqual(list(p.SkippedInstances), [])
        self.tourTheSharedControls()
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertAlmostEqual(p.Shape.Volume, 16000 + 2 * 180, places=3)

    def testTheFormWritesNothingOfItsOwn(self):
        def play():
            fc.put("checkSkip", True)
            fc.put("checkSkip", False)

        self.assertWritesNothingOfItsOwn(play)
        self.doc.recompute()
        self.assertAlmostEqual(self.feature.Shape.Volume, 16000 + 4 * 180, places=3)

    def testCancelRestoresEveryProperty(self):
        def change():
            count(under(self.ONE, "spinOccurrences"), 3)
            setv(under(self.ONE, "spinExtent"), 90.0)
            fc.put("checkCentered", True)
            fc.put("checkSkip", True)
            fc.put("editSkipped", "1")

        self.assertCancelRestores(change)

    def testAFastCancelRestoresEveryProperty(self):
        def change():
            under(self.ONE, "spinOccurrences").setValue(3 - 2**31)

        self.assertAFastCancelRestores(change)

    def testTheFormAttachesToANewPattern(self):
        self.assertAttachesToANewFeature("PartDesign::PolarPattern")


class TestCardFormMirrorGui(Case):
    KEY = "comboPlane"
    COMMAND = "PartDesign_Mirrored"

    def make(self):
        m = self.body.newObject("PartDesign::Mirrored", "Twin")
        m.Originals = [self.boss]
        m.MirrorPlane = (self.bossSk, ["V_Axis"])
        return m

    def testTheFormIsWholeWhateverThePlane(self):
        """Every plane of the list, the whole body, "More": nothing lost or unplaced"""
        self.open()
        self.assertEqual(
            [r[0] for r in fc.rows()], ["widget", "groupFeatureList", "comboPlane", "checkBoxReapply", "opacitySlider"]
        )
        combo = fc.widget("comboPlane")
        for index in range(combo.count() - 1):  # the last entry asks for a pick in the view
            fc.put("comboPlane", index)
            self.assertEqual(fc.problems(), [], combo.itemText(index))
        self.assertTrue(fc.shown("comboPlane"))
        self.assertTrue(fc.shown("labelPlane"))
        self.tourTheSharedControls()
        fc.cancel()

    def testThePlaneDrivesItsProperty(self):
        """Each entry of the plane list writes MirrorPlane; about the YZ plane the boss has its
        twin (16000 + 2 x 180)"""
        m = self.feature
        self.open()
        fc.put("comboPlane", "Horizontal sketch axis")
        self.assertEqual(m.MirrorPlane, (self.bossSk, ["H_Axis"]))
        fc.put("comboPlane", "Base XZ-plane")
        self.assertEqual(m.MirrorPlane[0].Role, "XZ_Plane")
        fc.put("comboPlane", "Base YZ-plane")
        self.assertEqual(m.MirrorPlane[0].Role, "YZ_Plane")
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertEqual(m.MirrorPlane[0].Role, "YZ_Plane")
        self.assertAlmostEqual(m.Shape.Volume, 16000 + 2 * 180, places=3)

    def testTheFormWritesNothingOfItsOwn(self):
        self.assertWritesNothingOfItsOwn()
        self.doc.recompute()
        self.assertAlmostEqual(self.feature.Shape.Volume, 16000 + 2 * 180, places=3)

    def testCancelRestoresEveryProperty(self):
        def change():
            fc.put("comboPlane", "Base XZ-plane")
            fc.put("checkBoxReapply", True)

        self.assertCancelRestores(change)

    def testAFastCancelRestoresEveryProperty(self):
        """The mirror recomputes at once: nothing is pending, Cancel still restores"""

        def change():
            forms.set_value(fc.widget("comboPlane"), fc.widget("comboPlane").findText("Base XZ-plane"))

        self.assertAFastCancelRestores(change, pending=False)

    def testTheFormAttachesToANewMirror(self):
        self.assertAttachesToANewFeature("PartDesign::Mirrored")


class TestCardFormCurvePatternGui(Case):
    KEY = "fieldPath"
    COMMAND = "PartDesign_CurvePattern"

    def make(self):
        self.pathSk = sketch(self.body, "PathSk", xyPlane(self.body))
        self.pathSk.addGeometry(Part.LineSegment(V(-14, 0, 0), V(6, 0, 0)))
        self.doc.recompute()
        p = self.body.newObject("PartDesign::CurvePattern", "Along")
        p.Originals = [self.boss]
        p.Path = (self.pathSk, ["Edge1"])
        p.Occurrences = 2
        return p

    def testTheFormIsWholeInEveryMode(self):
        """Equal and Distance, both orientations, Skip, the whole body: nothing lost or unplaced"""
        self.open()
        for spacing in (1, 0):
            fc.put("strip_comboSpacing", spacing)
            for orientation in range(fc.widget("comboOrientation").count()):
                fc.put("comboOrientation", orientation)
                self.assertEqual(fc.problems(), [], "spacing %d, orientation %d" % (spacing, orientation))
        fc.put("checkSkip", True)
        self.assertEqual(fc.problems(), [])
        self.tourTheSharedControls()
        fc.cancel()

    def testRowsFollowTheSpacingType(self):
        """Distance shows its field, Equal does not; the strip is the spacing box; the path
        field lists the path"""
        self.open()
        combo, strip = fc.widget("comboSpacing"), fc.widget("strip_comboSpacing")
        self.assertEqual([b.text() for b in strip.buttons if not b.isHidden()], ["Equal", "Distance"])
        self.assertFalse(fc.shown("comboSpacing"), "the combo box shows beside its strip")
        self.assertEqual(combo.currentIndex(), 0)
        self.assertFalse(fc.shown("spinDistance"))
        fc.put("strip_comboSpacing", "Distance")
        self.assertEqual(self.feature.SpacingType, "Distance")
        self.assertTrue(fc.shown("spinDistance"))
        self.assertTrue(fc.shown("labelDistance"))
        fc.put("strip_comboSpacing", "Equal")
        self.assertEqual(self.feature.SpacingType, "Equal")
        self.assertFalse(fc.shown("spinDistance"))
        self.assertEqual(len(texts(under("fieldPath", "entries"))), 1)
        self.assertFalse(fc.shown("editSkipped"))
        fc.put("checkSkip", True)
        self.assertTrue(fc.shown("editSkipped"))
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """Count, spacing type, distance, orientation, Skip; OK keeps 3 instances spread over
        the 20 mm path (16000 + 3 x 180)"""
        p = self.feature
        self.open()
        fc.put("spinOccurrences", 3)
        self.assertEqual(p.Occurrences, 3)
        fc.put("strip_comboSpacing", "Distance")
        fc.put("spinDistance", 7.5)
        self.assertAlmostEqual(p.Distance.Value, 7.5)
        fc.put("strip_comboSpacing", "Equal")
        fc.put("comboOrientation", 1)
        self.assertEqual(p.Orientation, p.getEnumerationsOfProperty("Orientation")[1])
        fc.put("comboOrientation", 0)
        self.assertEqual(p.Orientation, p.getEnumerationsOfProperty("Orientation")[0])
        fc.put("checkSkip", True)
        fc.put("editSkipped", "1")
        self.assertEqual(list(p.SkippedInstances), [1])
        fc.put("checkSkip", False)
        self.assertEqual(list(p.SkippedInstances), [])
        self.tourTheSharedControls()
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertAlmostEqual(p.Shape.Volume, 16000 + 3 * 180, places=3)

    def testTheFormWritesNothingOfItsOwn(self):
        def play():
            fc.put("checkSkip", True)
            fc.put("checkSkip", False)

        self.assertWritesNothingOfItsOwn(play)
        self.doc.recompute()
        self.assertAlmostEqual(self.feature.Shape.Volume, 16000 + 2 * 180, places=3)

    def testCancelRestoresEveryProperty(self):
        def change():
            fc.put("spinOccurrences", 3)
            fc.put("comboSpacing", "Distance")  # the box itself: the strip is the form's
            fc.put("spinDistance", 7.5)
            fc.put("comboOrientation", 1)

        self.assertCancelRestores(change)

    def testAFastCancelRestoresEveryProperty(self):
        def change():
            forms.set_value(fc.widget("spinOccurrences"), 3)

        self.assertAFastCancelRestores(change)

    def testTheFormAttachesToANewPattern(self):
        self.assertAttachesToANewFeature("PartDesign::CurvePattern")


class TestCardFormMultiTransformGui(Case):
    KEY = "subFeatureWidget"
    COMMAND = "PartDesign_MultiTransform"
    MIRROR, LINEAR, POLAR, SCALE = 2, 3, 4, 5  # the list's own actions, after Edit and Delete

    def make(self):
        """Made as the user makes it: the command on the boss, then "Add Linear Pattern" with
        spacing 10 and count 2, the step's own OK, the dialog's OK"""
        names = {o.Name for o in self.doc.Objects}
        self.run_command((self.boss, ""))
        self.add(self.LINEAR)
        setv(under("subFeatureWidget", "comboMode"), "Spacing")
        setv(under("subFeatureWidget", "spinSpacing"), 10.0)
        count(under("subFeatureWidget", "spinOccurrences"), 2)
        self.stepOk()
        self.assertTrue(fc.accept())
        [multi] = [o for o in self.doc.Objects if o.Name not in names and o.TypeId == "PartDesign::MultiTransform"]
        self.step = multi.Transformations[0]
        return multi

    def add(self, action):
        fc.widget("listTransformFeatures").actions()[action].trigger()
        fc.pump(0.4)

    def editStep(self, index):
        lw = fc.widget("listTransformFeatures")
        lw.setCurrentRow(index)
        lw.actions()[0].trigger()
        fc.pump(0.4)

    def stepOk(self):
        fc.widget("buttonOK").click()
        fc.pump(0.4)

    def watched(self):
        return [self.feature, self.step, self.boss, self.base, self.body]

    def testTheFormIsWholeWithEveryKindOfStep(self):
        """The list alone, then a pattern's, a mirror's and a scale's panel under it: nothing
        lost or unplaced; the step's OK shows only while a step is edited"""
        self.open()
        self.assertEqual(texts(fc.widget("listTransformFeatures")), [self.step.Label])
        self.assertEqual(
            [r[0] for r in fc.rows()],
            # "Final" is offered here (the dialog's own: the step counts as a later feature)
            ["widget", "groupFeatureList", "listTransformFeatures", "subFeatureWidget", "checkBoxReapply",
             "showFinalCheckBox", "opacitySlider"],
        )
        self.assertFalse(fc.shown("buttonOK"))
        self.editStep(0)
        self.assertTrue(fc.shown("buttonOK"))
        names = [r[0] for r in fc.rows()]
        self.assertEqual(
            names[names.index("subFeatureWidget") + 1], "buttonOK", "the step's OK is not under the step's panel"
        )
        self.assertTrue(seen(under("subFeatureWidget", "spinOccurrences")))
        self.assertEqual(fc.problems(), [])
        self.stepOk()
        self.assertFalse(fc.shown("buttonOK"))
        for action, field in ((self.MIRROR, "comboPlane"), (self.POLAR, "comboDirection"), (self.SCALE, "spinFactor")):
            self.add(action)
            self.assertTrue(seen(under("subFeatureWidget", field)), field)
            self.assertTrue(fc.shown("buttonOK"))
            self.assertEqual(fc.problems(), [], field)
            self.stepOk()
        self.assertEqual(len(self.feature.Transformations), 4)
        self.tourTheSharedControls()
        fc.cancel()
        self.assertEqual(self.feature.Transformations, [self.step])

    def testAStepsFieldsDriveItsProperties(self):
        """The edited step's count and spacing, a mirror step's plane, a scale step's factor;
        OK keeps the pattern step's 3 instances (16000 + 3 x 180)"""
        self.open()
        self.editStep(0)
        count(under("subFeatureWidget", "spinOccurrences"), 3)
        self.assertEqual(self.step.Occurrences, 3)
        setv(under("subFeatureWidget", "spinSpacing"), 9.0)
        self.assertAlmostEqual(self.step.Offset.Value, 9.0)
        setv(under("subFeatureWidget", "spinSpacing"), 10.0)
        self.stepOk()
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertEqual(self.feature.Transformations, [self.step])
        self.assertAlmostEqual(self.feature.Shape.Volume, 16000 + 3 * 180, places=3)
        self.open()
        self.add(self.MIRROR)
        mirror = [t for t in self.feature.Transformations if t.TypeId == "PartDesign::Mirrored"][0]
        setv(under("subFeatureWidget", "comboPlane"), "Base XZ-plane")
        self.assertEqual(mirror.MirrorPlane[0].Role, "XZ_Plane")
        self.stepOk()
        self.add(self.SCALE)
        scale = [t for t in self.feature.Transformations if t.TypeId == "PartDesign::Scaled"][0]
        setv(under("subFeatureWidget", "spinFactor"), 1.5)
        self.until(lambda: abs(scale.Factor - 1.5) < 1e-9, "the factor does not follow")
        count(under("subFeatureWidget", "spinOccurrences"), 3)
        self.until(lambda: scale.Occurrences == 3)
        self.stepOk()
        fc.cancel()

    def testTheFormWritesNothingOfItsOwn(self):
        def play():
            self.editStep(0)
            self.stepOk()

        self.assertWritesNothingOfItsOwn(play)
        self.doc.recompute()
        self.assertAlmostEqual(self.feature.Shape.Volume, 16000 + 2 * 180, places=3)

    def testCancelRestoresEveryProperty(self):
        def change():
            self.editStep(0)
            count(under("subFeatureWidget", "spinOccurrences"), 3)
            self.stepOk()
            fc.put("checkBoxReapply", True)

        self.assertCancelRestores(change)

    def testAFastCancelRestoresEveryProperty(self):
        """The step's panel holds the pending update; Cancel while the step is edited"""

        def change():
            self.editStep(0)
            under("subFeatureWidget", "spinOccurrences").setValue(3 - 2**31)

        self.assertAFastCancelRestores(change)

    def testTheFormAttachesToANewMultiTransform(self):
        self.assertAttachesToANewFeature("PartDesign::MultiTransform")


class TestCardFormFacePatternGui(Case):
    KEY = "PartDesignGui__TaskFacePatternParameters"
    COMMAND = "PartDesign_FaceLinearPattern"

    def picks(self):
        """The boss's five faces above the base"""
        self.doc.recompute()
        faces = self.boss.Shape.Faces
        return [
            (self.body, "Boss.Face%d" % (i + 1))
            for i, f in enumerate(faces)
            if f.BoundBox.ZMin > 10 - 1e-6 and f.BoundBox.ZMax > 15 - 1e-6
        ]

    def make(self):
        """Made as the user makes it: the command on the picked faces, OK"""
        names = {o.Name for o in self.doc.Objects}
        picks = self.picks()
        self.assertEqual(len(picks), 5)
        self.run_command(*picks)
        self.assertTrue(fc.accept())
        [made] = [o for o in self.doc.Objects if o.Name not in names and o.TypeId == "PartDesign::FaceLinearPattern"]
        return made

    def box(self, text):
        """A check box of the dialog by its text (they have no object names)"""
        for b in fc.panel().findChildren(QtWidgets.QCheckBox):
            if b.text() == text and not b.objectName():
                return b
        return None

    def testTheFormIsWholeInEveryMode(self):
        """The dialog's box comes whole: both modes, the second direction, the preview row"""
        self.doc.recompute()
        self.assertAlmostEqual(self.feature.Shape.Volume, 16000 + 2 * 180, places=3)
        self.open()
        self.assertEqual(fc.rows()[-1], ("opacitySlider",))
        self.assertTrue(seen(under("fieldBase", "entries")))
        self.assertEqual(len(texts(under("fieldBase", "entries"))), 5)
        for index in (0, 1):
            fc.put("comboMode", index)
            self.assertEqual(fc.problems(), [], "mode %d" % index)
        self.assertTrue(seen(self.box("Centered")))
        self.assertTrue(seen(self.box("Centered (direction 2)")))
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """Mode, spacing, count, Centered; OK keeps 2 instances 10 apart (16000 + 2 x 180)"""
        p = self.feature
        self.open()
        fc.put("comboMode", 0)
        self.assertEqual(p.Mode, "Extent")
        self.assertTrue(fc.shown("spinExtent"))
        fc.put("comboMode", 1)
        self.assertEqual(p.Mode, "Spacing")
        self.assertFalse(fc.shown("spinExtent"))
        fc.put("spinSpacing", 10.0)
        self.until(lambda: abs(p.Offset.Value - 10.0) < 1e-9, "the spacing does not follow")
        count(fc.widget("spinOccurrences"), 3)
        self.until(lambda: p.Occurrences == 3, "the count does not follow")
        count(fc.widget("spinOccurrences"), 2)
        self.until(lambda: p.Occurrences == 2)
        setv(self.box("Centered"), True)
        self.until(lambda: p.Centered)
        setv(self.box("Centered"), False)
        self.until(lambda: not p.Centered)
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertAlmostEqual(p.Shape.Volume, 16000 + 2 * 180, places=3)

    def testTheFormWritesNothingOfItsOwn(self):
        self.assertWritesNothingOfItsOwn()

    def testCancelRestoresEveryProperty(self):
        def change():
            fc.put("spinSpacing", 10.0)
            setv(self.box("Centered"), True)
            fc.pump(0.6)

        self.assertCancelRestores(change)

    def testTheFormAttachesToTheOtherFacePatterns(self):
        """The circular face pattern and the face mirror have the same form, whole"""
        for command in ("PartDesign_FacePolarPattern", "PartDesign_FaceMirrored"):
            self.COMMAND = command
            names = {o.Name for o in self.doc.Objects}
            form = self.run_command(*self.picks())
            self.assertIsNotNone(form, command)
            self.assertEqual(form.key, self.KEY)
            self.assertEqual(fc.problems(), [], command)
            self.assertTrue(seen(under("fieldBase", "entries")), command)
            fc.cancel()
            self.assertEqual({o.Name for o in self.doc.Objects}, names, command)


class TestCardFormStudioMirrorGui(Case):
    KEY = "studioPartMirror"
    COMMAND = "PartDesign_Mirrored"

    def build(self):
        self.studio = self.doc.addObject("App::Part", "S")
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.studio.addObject(self.body)
        self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (5, -10, 25, 10)), 10)
        self.doc.recompute()
        fc.pump()
        self.feature = None

    def watched(self):
        return [self.feature, self.base, self.body]

    def plane(self):
        return [o for o in self.body.Origin.OriginFeatures if o.Role == "YZ_Plane"][0]

    def start(self):
        """The command on the part's top face, then its YZ plane picked. Returns the mirror."""
        names = {o.Name for o in self.doc.Objects}
        form = self.run_command((self.base, faceAt(self.base, 10)))
        self.assertIsNotNone(form, "the part mirror's dialog has no form")
        self.assertEqual(form.key, self.KEY)
        [owner] = [o for o in self.doc.Objects if o.Name not in names and o.TypeId == "PartDesign::Mirrored"]
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.plane().Name, "")
        self.until(lambda: owner.MirrorPlane and owner.MirrorPlane[0] == self.plane(), "the plane pick is not taken")
        fc.pump(0.3)
        return owner

    def parts(self):
        return sorted(round(b.Shape.Volume, 3) for b in self.doc.Objects if b.TypeId == "PartDesign::Body")

    def testTheFormIsWholeForEveryResult(self):
        """New, Add, Remove, Intersect: the strip is the Result box, the part list and the
        plane button show, nothing is lost or unplaced; Cancel leaves no mirror behind"""
        names = {o.Name for o in self.doc.Objects}
        owner = self.start()
        self.assertEqual(fc.problems(), [])
        combo, strip = fc.widget("resultCombo"), fc.widget("strip_resultCombo")
        self.assertEqual(
            [b.text() for b in strip.buttons if not b.isHidden()], [combo.itemText(i) for i in range(combo.count())]
        )
        self.assertFalse(fc.shown("resultCombo"), "the combo box shows beside its strip")
        self.assertEqual(owner.PatternType, "Part")
        self.assertEqual(list(owner.StudioEntities), ["Part1"])
        self.assertIn("Part1", texts(fc.widget("studioMirrorSourceList")))
        operations = []
        for index in range(combo.count()):
            fc.put("strip_resultCombo", index)
            self.assertEqual(combo.currentIndex(), index)
            operations.append(owner.Operation)
            self.assertTrue(fc.shown("studioMirrorSourceList"))
            self.assertTrue(fc.shown("studioMirrorPlaneButton"))
            self.assertTrue(fc.shown("studioMirrorSourceButton"))
            self.assertEqual(fc.problems(), [], combo.itemText(index))
        # top to bottom: the result, the part to mirror with its button, the plane's button
        top = lambda name: fc.widget(name).mapToGlobal(QtCore.QPoint(0, 0)).y()
        order = ["strip_resultCombo", "studioMirrorSourceList", "studioMirrorPlaneButton"]
        self.assertEqual(sorted(order, key=top), order)
        # New and Add both unite (New with a part of its own)
        self.assertEqual(operations[0], "Union")
        self.assertEqual(operations[2], "Subtraction")
        self.assertEqual(len(set(operations[1:])), 3, "a result entry does not write Operation")
        fc.put("strip_resultCombo", 0)
        self.assertFalse(fc.shown("studioScopeList"), "New has no scope")
        fc.cancel()
        self.assertEqual({o.Name for o in self.doc.Objects}, names)

    def testOkMakesTheMirroredPartAndEditKeepsIt(self):
        """New about the YZ plane: a second part of 4000. Edit, OK writes what the dialog
        writes without its form; edit, change the result, Cancel restores every property"""
        owner = self.start()
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertTrue(owner.isValid(), owner.getStatusString())
        self.assertEqual(self.parts(), [4000.0, 4000.0])
        self.feature = owner
        with fc.without_forms():
            alone = self.written()
        self.assertEqual(self.written(), alone)
        before = fc.snapshot(*self.watched())
        self.open()
        self.assertEqual(fc.widget("resultCombo").currentIndex(), 0)
        fc.put("strip_resultCombo", 2)
        self.assertNotEqual(fc.differences(before, fc.snapshot(*self.watched())), [])
        fc.cancel()
        self.doc.recompute()
        self.assertEqual(fc.differences(before, fc.snapshot(*self.watched())), [])
        self.assertEqual(self.parts(), [4000.0, 4000.0])


if __name__ == "__main__":
    unittest.main()
