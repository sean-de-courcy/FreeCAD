# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The Revolve dialog in the card (chshell/formspecs/revolve.py; Revolution and Groove share it):
the form is whole in every mode, each field still drives its property, and the form writes
nothing by itself.

Designed geometry: one part. "Base" is a 20 x 20 square centred on the origin, sketched 5 under
the XY plane and padded 10: a box from z -5 to z 5, volume 4000. "TubeSk" lies on the XZ plane, a
rectangle from 2 to 5 across and 0 to 10 up; turned about its vertical axis (the part's Z) it
sweeps a tube of inner radius 2, outer radius 5, height 10: (25 - 4) / 2 x 10 = 105 per radian,
210 pi = 659.734 for the full turn. Half of the tube's height (z 0..5) lies inside the box and
half (z 5..10) above it: 52.5 per radian each. So a Revolution of 90 degrees gives the part
4000 + 52.5 x pi / 2 = 4082.467, and a Groove of 90 degrees 4000 - 52.5 x pi / 2 = 3917.533.
The box's corner (10, 10, 5) is 45 degrees round the axis from the profile's plane."""

import math
import re
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtWidgets

from chshell import formcheck as fc
from chshell import util
from PartDesignTests.TestStudio import pad, sketch, xyPlane

KEY = "PartDesignGui__TaskRevolutionParameters"
PER_RADIAN = 105.0
# the end types in the order of the dialog's list, as the property names them
TYPES = {
    "Revolution": ["Angle", "UpToLast", "UpToFirst", "UpToFace", "UpToShape", "UpToVertex"],
    "Groove": ["Angle", "ThroughAll", "UpToFirst", "UpToFace", "UpToShape", "UpToVertex"],
}
# what each end type shows of its own (the angle, or the holder of the three pick fields)
SHOWS = ["revolveAngle", None, None, "fieldUpToFace", "fieldUpToPart", "fieldUpToVertex"]


def shown(name):
    """`fc.shown`, after scrolling the card to the widget: in a short window the card scrolls,
    and a row scrolled out of sight is still a row the form shows."""
    if fc.shown(name):
        return True
    w = fc.widget(name)
    if w is None or not w.isVisible():
        return False
    for area in fc.panel().findChildren(QtWidgets.QScrollArea):
        if area.widget() is not None and area.widget().isAncestorOf(w):
            area.ensureWidgetVisible(w, 0, 20)
    fc.pump(0.1)
    return fc.shown(name)


def problems():
    """`fc.problems`, less the controls a short window has only scrolled out of sight (each is
    scrolled to and must then be seen)."""
    out = []
    for problem in fc.problems():
        found = re.match(r"'(.+)' is shown by the form but cannot be seen$", problem)
        if not (found and shown(found.group(1))):
            out.append(problem)
    return out


class TestCardFormRevolveGui(unittest.TestCase):
    def setUp(self):
        self.doc = None
        self.more = None
        Gui.Selection.clearSelection()

    def build(self, kind="Revolution"):
        self.doc = App.newDocument("CardFormRevolve")
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        under = sketch(self.body, "BaseSk", xyPlane(self.body), (-10, -10, 10, 10), z=-5)
        self.base = pad(self.body, "Base", under, 10)
        xz = [(self.body.Origin.OriginFeatures[4], "")]
        self.tube = sketch(self.body, "TubeSk", xz, (2, 0, 5, 10))
        self.feature = self.body.newObject("PartDesign::" + kind, kind)
        self.feature.Profile = self.tube
        self.feature.ReferenceAxis = (self.tube, ["V_Axis"])
        self.feature.Angle = 90
        self.doc.recompute()
        fc.pump()
        return self.feature

    def tearDown(self):
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        Gui.Selection.clearSelection()
        if self.more is not None:
            util.prefs("CardMore").SetBool(KEY, self.more)
        if self.doc is not None:
            App.closeDocument(self.doc.Name)
        fc.pump()

    def again(self, kind):
        """A fresh model of the same design."""
        self.tearDown()
        self.setUp()
        return self.build(kind)

    def open(self):
        form = fc.edit(self.feature)
        self.assertIsNotNone(form, "the Revolve dialog has no form")
        self.assertEqual(form.key, KEY)
        return form

    def unfold(self, form):
        """Show the rows under More (the fold is a preference: tearDown puts it back)."""
        if self.more is None:
            self.more = form.more_open()
        if not form.more_open():
            form.toggle_more()
            fc.pump()

    # -- (a) whole in every mode -----------------------------------------------------------------
    def whole(self, kind):
        self.build(kind)
        form = self.open()
        self.assertEqual(problems(), [])
        types = fc.widget("changeMode").count()
        self.assertEqual(types, len(TYPES[kind]))
        for index in range(types):
            fc.put("changeMode", index)
            self.assertEqual(problems(), [], "end type %d" % index)
        fc.put("changeMode", 0)
        fc.put("checkBoxSymmetric", True)
        self.assertEqual(problems(), [], "symmetric")
        fc.put("checkBoxSymmetric", False)
        fc.put("checkBoxSecondEnd", True)
        for index in range(fc.widget("changeMode2").count()):
            fc.put("changeMode2", index)
            self.assertEqual(problems(), [], "second end type %d" % index)
        fc.put("changeMode2", 0)
        fc.put("checkBoxSecondEnd", False)
        fc.put("checkBoxFullRevolve", True)
        self.assertEqual(problems(), [], "full revolve")
        fc.put("checkBoxFullRevolve", False)
        self.unfold(form)
        for index in range(fc.widget("startMode").count()):
            fc.put("startMode", index)
            self.assertEqual(problems(), [], "start %d" % index)
        fc.put("startMode", 0)
        fc.put("axis", fc.widget("axis").count() - 1)  # "Select reference": the picked axis' field
        self.assertTrue(shown("fieldReferenceAxis"))
        self.assertEqual(problems(), [], "an axis to pick")
        fc.cancel()

    def testTheRevolveFormIsWholeInEveryMode(self):
        """No control is lost or unplaced: every end type of both ends, symmetric, full revolve,
        every start, an axis to pick"""
        self.whole("Revolution")

    def testTheGrooveFormIsWholeInEveryMode(self):
        """The same for a Groove (its second end type is Through all)"""
        self.whole("Groove")

    # -- (b) rows follow the mode ----------------------------------------------------------------
    def testRowsFollowTheEndType(self):
        """Blind shows the angle; Up to face, part and vertex each show their own pick field and
        no angle; To last shows neither. The property follows every entry, for both ends."""
        for kind in ("Revolution", "Groove"):
            feature = self.build(kind) if self.doc is None else self.again(kind)
            self.open()
            for mode, end, prop in (("changeMode", "", "Type"), ("changeMode2", "2", "Type2")):
                if end:
                    fc.put("changeMode", 0)
                    fc.put("checkBoxSecondEnd", True)
                for index, name in enumerate(TYPES[kind]):
                    fc.put(mode, index)
                    self.assertEqual(getattr(feature, prop), name, "%s %s %d" % (kind, mode, index))
                    for own in ("revolveAngle", "fieldUpToFace", "fieldUpToPart", "fieldUpToVertex"):
                        self.assertEqual(
                            shown(own + end), SHOWS[index] == own, "%s %s: %s" % (kind, name, own + end)
                        )
            fc.cancel()
            self.assertEqual(feature.Type, "Angle")
            self.assertEqual(feature.Type2, "Angle")
            self.assertEqual(feature.SideType, "One side")

    def testFullRevolveHidesTheEnd(self):
        """Full revolve: a full turn, and no end type, angle, arrow, Symmetric or Second end;
        unticked, the dialog's Blind default (30 degrees) and the rows are back"""
        rev = self.build()
        self.open()
        for name in ("changeMode", "flip_checkBoxReversed", "revolveAngle", "checkBoxSymmetric", "checkBoxSecondEnd"):
            self.assertTrue(shown(name), name)
        fc.put("checkBoxFullRevolve", True)
        self.assertAlmostEqual(rev.Angle.Value, 360.0)
        self.assertAlmostEqual(rev.AddSubShape.Volume, 2 * math.pi * PER_RADIAN, places=3)
        for name in ("changeMode", "flip_checkBoxReversed", "revolveAngle", "checkBoxSymmetric", "checkBoxSecondEnd"):
            self.assertFalse(shown(name), name)
        self.assertTrue(shown("checkBoxFullRevolve"))
        fc.put("checkBoxFullRevolve", False)
        self.assertAlmostEqual(rev.Angle.Value, 30.0)
        self.assertTrue(shown("revolveAngle"))
        self.assertTrue(shown("flip_checkBoxReversed"))
        fc.cancel()
        self.assertAlmostEqual(rev.Angle.Value, 90.0)

    def testSymmetricAndSecondEndExcludeEachOther(self):
        """Symmetric hides Second end position and greys the arrow; Second end position hides
        Symmetric and shows its own end type and angle"""
        rev = self.build()
        self.open()
        self.assertFalse(shown("changeMode2"))
        self.assertFalse(shown("revolveAngle2"))
        fc.put("checkBoxSymmetric", True)
        self.assertEqual(rev.SideType, "Symmetric")
        self.assertFalse(shown("checkBoxSecondEnd"))
        self.assertFalse(fc.widget("flip_checkBoxReversed").isEnabled())
        fc.put("checkBoxSymmetric", False)
        self.assertEqual(rev.SideType, "One side")
        self.assertTrue(fc.widget("flip_checkBoxReversed").isEnabled())
        fc.put("checkBoxSecondEnd", True)
        self.assertEqual(rev.SideType, "Two sides")
        self.assertFalse(shown("checkBoxSymmetric"))
        self.assertTrue(shown("changeMode2"))
        self.assertTrue(shown("revolveAngle2"))
        fc.put("checkBoxSecondEnd", False)
        self.assertEqual(rev.SideType, "One side")
        self.assertFalse(shown("revolveAngle2"))
        self.assertTrue(shown("checkBoxSymmetric"))
        fc.cancel()

    def testTheStartRowsAreUnderMore(self):
        """Folded, More hides the start; unfolded, the start type shows, the offset with Offset
        and Reference, the reference's field with Reference only"""
        rev = self.build()
        form = self.open()
        self.unfold(form)
        form.toggle_more()
        fc.pump()
        self.assertFalse(shown("startMode"))
        self.assertFalse(shown("checkBoxUpdateView"))
        form.toggle_more()
        fc.pump()
        self.assertTrue(shown("startMode"))
        self.assertTrue(shown("checkBoxUpdateView"))
        self.assertFalse(shown("startOffsetEdit"))
        self.assertFalse(shown("fieldStartReference"))
        fc.put("startMode", "Offset")
        self.assertEqual(rev.StartType, "Offset")
        self.assertTrue(shown("startOffsetEdit"))
        self.assertFalse(shown("fieldStartReference"))
        fc.put("startOffsetEdit", 15.0)
        self.assertAlmostEqual(rev.StartOffset.Value, 15.0)
        fc.put("startMode", "Reference")
        self.assertEqual(rev.StartType, "Reference")
        self.assertTrue(shown("startOffsetEdit"))
        self.assertTrue(shown("fieldStartReference"))
        fc.put("startMode", "Profile plane")
        self.assertEqual(rev.StartType, "Profile plane")
        self.assertFalse(shown("startOffsetEdit"))
        # the two controls the dialog never shows stay hidden
        self.assertFalse(shown("sidesMode"))
        self.assertFalse(shown("checkBoxMidplane"))
        fc.cancel()
        self.assertEqual(rev.StartType, "Profile plane")
        self.assertAlmostEqual(rev.StartOffset.Value, 0.0)

    # -- (c) every field drives its property -----------------------------------------------------
    def testEachFieldDrivesItsProperty(self):
        """Angle, arrow, second end's angle, axis: the property follows, and OK keeps them.
        60 degrees is 105 x pi / 3 = 109.956 of tube, half of it above the box: the part is
        4000 + 52.5 x pi / 3 = 4054.978."""
        rev = self.build()
        self.open()
        fc.put("revolveAngle", 60.0)
        self.assertAlmostEqual(rev.Angle.Value, 60.0)
        self.assertAlmostEqual(rev.AddSubShape.Volume, PER_RADIAN * math.pi / 3, places=3)
        was = rev.Reversed
        fc.widget("flip_checkBoxReversed").click()
        fc.pump()
        self.assertEqual(rev.Reversed, not was)
        self.assertAlmostEqual(rev.AddSubShape.Volume, PER_RADIAN * math.pi / 3, places=3)
        fc.widget("flip_checkBoxReversed").click()
        fc.pump()
        self.assertEqual(rev.Reversed, was)
        fc.put("checkBoxSecondEnd", True)
        fc.put("revolveAngle2", 20.0)
        self.assertAlmostEqual(rev.Angle2.Value, 20.0)
        self.assertAlmostEqual(rev.AddSubShape.Volume, PER_RADIAN * math.radians(80), places=3)
        fc.put("checkBoxSecondEnd", False)
        self.assertAlmostEqual(rev.AddSubShape.Volume, PER_RADIAN * math.pi / 3, places=3)
        # the axis: the part's Z axis is the sketch's vertical axis, the same tube
        fc.put("axis", "Base Z-axis")
        self.assertIs(rev.ReferenceAxis[0], self.body.Origin.OriginFeatures[2])
        self.assertAlmostEqual(rev.AddSubShape.Volume, PER_RADIAN * math.pi / 3, places=3)
        fc.put("axis", "Horizontal sketch axis")
        self.assertIs(rev.ReferenceAxis[0], self.tube)
        self.assertEqual(list(rev.ReferenceAxis[1]), ["H_Axis"])
        fc.put("axis", "Vertical sketch axis")
        self.assertEqual(list(rev.ReferenceAxis[1]), ["V_Axis"])
        self.assertFalse(shown("fieldReferenceAxis"))
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(rev.Angle.Value, 60.0)
        self.assertEqual(rev.SideType, "One side")
        self.assertAlmostEqual(self.body.Shape.Volume, 4000 + 52.5 * math.pi / 3, places=3)

    def testAGrooveFollowsItsAngle(self):
        """A Groove of 60 degrees takes 52.5 x pi / 3 out of the box: 3945.022"""
        groove = self.build("Groove")
        self.open()
        fc.put("revolveAngle", 60.0)
        self.assertAlmostEqual(groove.Angle.Value, 60.0)
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.body.Shape.Volume, 4000 - 52.5 * math.pi / 3, places=3)

    def testThePickListsShowTheModel(self):
        """The profile's list names the sketch and the axis box its axis; Up to vertex takes a
        pick of the box's corner (10, 10, 5), 45 degrees round from the profile (315 the other
        way round)"""
        rev = self.build()
        self.open()
        entries = fc.widget("fieldProfile").findChild(QtWidgets.QListWidget, "entries")
        self.assertEqual([entries.item(i).text() for i in range(entries.count())], ["TubeSk (whole)"])
        self.assertEqual(fc.widget("axis").currentText(), "Vertical sketch axis")
        fc.put("changeMode", "Up to vertex")
        field = fc.widget("fieldUpToVertex")
        self.assertTrue(shown("fieldUpToVertex"))
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed"))), "the vertex field is not armed")
        [corner] = [
            "Vertex%d" % (i + 1)
            for i, v in enumerate(self.base.Shape.Vertexes)
            if v.Point.distanceToPoint(App.Vector(10, 10, 5)) < 1e-7
        ]
        Gui.Selection.addSelection(self.doc.Name, self.base.Name, corner)
        fc.pump(0.4)
        self.assertEqual(rev.UpToFace[0].Name, self.base.Name)
        self.assertEqual([s for s in rev.UpToFace[1] if s], [corner])
        degrees = 315 if rev.Reversed else 45
        self.assertAlmostEqual(rev.AddSubShape.Volume, math.radians(degrees) * PER_RADIAN, places=3)
        picked = field.findChild(QtWidgets.QListWidget, "entries")
        self.assertEqual(picked.count(), 1)
        self.assertEqual(problems(), [])
        fc.cancel()
        self.assertEqual(rev.Type, "Angle")
        self.assertIsNone(rev.UpToFace)

    def testTheResultStripIsTheResultBox(self):
        """The strip's buttons are the result box's entries (a Revolution on a part adds, a
        Groove removes); the combo box does not show beside its strip"""
        for kind, entry in (("Revolution", "Add"), ("Groove", "Remove")):
            self.build(kind) if self.doc is None else self.again(kind)
            self.open()
            combo, strip = fc.widget("resultCombo"), fc.widget("strip_resultCombo")
            buttons = [b for b in strip.buttons if not b.isHidden()]
            self.assertEqual([b.text() for b in buttons], [combo.itemText(i) for i in range(combo.count())])
            self.assertEqual([b.text() for b in buttons if b.isChecked()], [entry])
            self.assertEqual(combo.currentText(), entry)
            self.assertFalse(shown("resultCombo"), "the combo box shows beside its strip")
            fc.cancel()

    # -- (d) the form writes nothing of its own --------------------------------------------------
    def written(self, kind, boxes=()):
        """What open, (tick and untick the check boxes,) OK writes: the properties that differ"""
        feature = self.again(kind) if self.doc is not None else self.build(kind)
        before = fc.snapshot(feature, self.tube, self.base, self.body)
        fc.edit(feature)
        for box in boxes:
            fc.put(box, True)
            fc.put(box, False)
        self.assertTrue(fc.accept())
        return fc.differences(before, fc.snapshot(feature, self.tube, self.base, self.body))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; so does ticking and
        unticking Symmetric, Second end position and Full revolve on the way (the dialog's own
        defaults for a second end and for leaving a full turn are the same with the form)"""
        boxes = ("checkBoxSymmetric", "checkBoxSecondEnd", "checkBoxFullRevolve")
        for kind in ("Revolution", "Groove"):
            with fc.without_forms():
                alone = self.written(kind)
                toggled = self.written(kind, boxes)
            self.assertEqual(self.written(kind), alone, kind)
            self.assertEqual(self.written(kind, boxes), toggled, kind)
            # leaving the full turn is the one change the three leave: the Blind default
            self.assertAlmostEqual(self.feature.Angle.Value, 30.0)
            self.assertEqual(self.feature.SideType, "One side")

    def testOkWithoutAChangeKeepsThePart(self):
        """Open, OK: the Revolution is still 90 degrees, the part 4000 + 52.5 x pi / 2"""
        rev = self.build()
        self.open()
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(rev.Angle.Value, 90.0)
        self.assertAlmostEqual(self.body.Shape.Volume, 4000 + 52.5 * math.pi / 2, places=3)

    # -- (e) cancel restores ---------------------------------------------------------------------
    def testCancelRestoresEveryProperty(self):
        """Every field changed, then Cancel: no property of the feature, its sketch, the base or
        the part differs, and the form is released"""
        from chshell import forms

        for kind in ("Revolution", "Groove"):
            feature = self.build(kind) if self.doc is None else self.again(kind)
            before = fc.snapshot(feature, self.tube, self.base, self.body)
            form = self.open()
            self.assertEqual(len(forms._live), 1)
            self.unfold(form)
            fc.put("revolveAngle", 45.0)
            fc.widget("flip_checkBoxReversed").click()
            fc.put("checkBoxSecondEnd", True)
            fc.put("revolveAngle2", 25.0)
            fc.put("changeMode2", 1)
            fc.put("changeMode", "Up to face")
            fc.put("axis", "Base Z-axis")
            fc.put("startMode", "Offset")
            fc.put("startOffsetEdit", 10.0)
            self.assertNotEqual(fc.differences(before, fc.snapshot(feature, self.tube, self.base, self.body)), [])
            fc.cancel()
            self.assertEqual(fc.differences(before, fc.snapshot(feature, self.tube, self.base, self.body)), [], kind)
            self.assertEqual(len(forms._live), 0)
            self.assertFalse(fc.card().isVisible())

    # -- the creation dialog ---------------------------------------------------------------------
    def create(self, command, type_id):
        Gui.activateWorkbench("PartDesignWorkbench")
        fc.pump(0.3)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", self.body)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.tube.Name)
        Gui.runCommand(command)
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None), "no dialog")
        fc.pump(0.5)
        [made] = [o for o in self.doc.Objects if o.TypeId == type_id and o is not self.feature]
        return made

    def testTheFormAttachesToANewRevolve(self):
        """The sketch selected, then Revolve: the creation dialog has the form, whole; it waits
        for its axis with Full revolve ticked. The sketch's vertical axis chosen and OK: the
        whole tube, 210 pi, half of it above the box: the part is 4000 + 105 pi = 4329.867."""
        self.build()
        self.body.removeObject(self.feature)
        self.doc.removeObject(self.feature.Name)
        self.feature = None
        self.doc.recompute()
        rev = self.create("PartDesign_Revolution", "PartDesign::Revolution")
        form = fc.form()
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, KEY)
        self.assertEqual(problems(), [])
        self.assertIs(rev.Profile[0], self.tube)
        self.assertIsNone(rev.ReferenceAxis)
        self.assertTrue(shown("fieldReferenceAxis"), "the axis to pick does not show")
        self.assertTrue(fc.get("checkBoxFullRevolve"))
        self.assertFalse(shown("revolveAngle"))
        fc.put("axis", "Vertical sketch axis")
        self.assertEqual(list(rev.ReferenceAxis[1]), ["V_Axis"])
        self.assertFalse(shown("fieldReferenceAxis"))
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.assertTrue(rev.isValid(), rev.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 4000 + PER_RADIAN * math.pi, places=3)

    def testTheFormAttachesToANewGroove(self):
        """The same for Revolve's cutting twin: the form, whole, on the creation dialog; the
        full turn takes 105 pi out of the box: 3670.133"""
        self.build()
        self.body.removeObject(self.feature)
        self.doc.removeObject(self.feature.Name)
        self.feature = None
        self.doc.recompute()
        groove = self.create("PartDesign_Groove", "PartDesign::Groove")
        form = fc.form()
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, KEY)
        self.assertEqual(problems(), [])
        fc.put("axis", "Vertical sketch axis")
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.assertTrue(groove.isValid(), groove.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 4000 - PER_RADIAN * math.pi, places=3)


if __name__ == "__main__":
    unittest.main()
