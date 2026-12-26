# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The Extrude dialog in the card (chshell/formspecs/extrude.py): the form is whole in every
mode, each field still drives its property, and the form writes nothing by itself.

Designed geometry: a Part Studio with one part, a 40 x 20 rectangle on its XY plane padded 10
(volume 8000), and a second sketch, a 10 x 10 square at x 5..15, y 5..15 on the same plane, padded
5 as its own feature "Boss" (inside the first pad's footprint: the part stays 8000 while the boss
is 5 high; at 15 it adds 10 x 10 x 5 = 500)."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui

from chshell import formcheck as fc
from PartDesignTests.TestStudio import pad, sketch, xyPlane


class TestCardFormExtrudeGui(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("CardFormExtrude")
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (0, 0, 40, 20)), 10)
        self.boss = pad(self.body, "Boss", sketch(self.body, "BossSk", xyPlane(self.body), (5, 5, 15, 15)), 5)
        self.doc.recompute()
        fc.pump()

    def tearDown(self):
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        App.closeDocument(self.doc.Name)
        fc.pump()

    def open(self):
        form = fc.edit(self.boss)
        self.assertIsNotNone(form, "the Extrude dialog has no form")
        self.assertEqual(form.key, "PartDesignGui__TaskPadPocketParameters")
        return form

    def testTheFormIsWholeInEveryEndType(self):
        """No control is lost or unplaced, whatever the end type of either end"""
        self.open()
        self.assertEqual(fc.problems(), [])
        for index in range(fc.widget("changeMode").count()):
            fc.put("changeMode", index)
            self.assertEqual(fc.problems(), [], "end type %d" % index)
        fc.put("changeMode", 0)
        fc.put("checkBoxSecondEnd", True)
        for index in range(fc.widget("changeMode2").count()):
            fc.put("changeMode2", index)
            self.assertEqual(fc.problems(), [], "second end type %d" % index)
        fc.cancel()

    def testRowsFollowTheEndType(self):
        """Blind shows the depth; up to face shows the face pick and the offset, no depth"""
        self.open()
        fc.put("changeMode", 0)
        self.assertTrue(fc.shown("lengthEdit"))
        self.assertFalse(fc.shown("offsetEdit"))
        self.assertFalse(fc.shown("fieldUpToFace"))
        fc.put("changeMode", "Up to face")
        self.assertEqual(self.boss.Type, "UpToFace")
        self.assertFalse(fc.shown("lengthEdit"))
        self.assertTrue(fc.shown("offsetEdit"))
        self.assertTrue(fc.shown("fieldUpToFace"))
        fc.cancel()
        self.assertEqual(self.boss.Type, "Length")

    def testEachFieldDrivesItsProperty(self):
        """Depth, flip, symmetric, draft, second end, starting offset: the property follows"""
        self.open()
        fc.put("lengthEdit", 15.0)
        self.assertAlmostEqual(self.boss.Length.Value, 15.0)
        self.assertFalse(self.boss.Reversed)
        fc.widget("flip_checkBoxReversed").click()
        fc.pump()
        self.assertTrue(self.boss.Reversed)
        fc.widget("flip_checkBoxReversed").click()
        fc.pump()
        self.assertFalse(self.boss.Reversed)
        fc.put("checkBoxSymmetric", True)
        self.assertEqual(self.boss.SideType, "Symmetric")
        self.assertFalse(fc.widget("flip_checkBoxReversed").isEnabled())
        fc.put("checkBoxSymmetric", False)
        self.assertEqual(self.boss.SideType, "One side")
        self.assertFalse(fc.shown("taperEdit"))
        fc.put("checkBoxDraft", True)
        self.assertTrue(fc.shown("taperEdit"))
        fc.put("taperEdit", 4.0)
        self.assertAlmostEqual(self.boss.TaperAngle.Value, 4.0)
        fc.put("checkBoxDraft", False)
        self.assertAlmostEqual(self.boss.TaperAngle.Value, 0.0)
        self.assertFalse(fc.shown("taperEdit"))
        self.assertFalse(fc.shown("lengthEdit2"))
        fc.put("checkBoxSecondEnd", True)
        self.assertEqual(self.boss.SideType, "Two sides")
        self.assertTrue(fc.shown("lengthEdit2"))
        fc.put("lengthEdit2", 3.0)
        self.assertAlmostEqual(self.boss.Length2.Value, 3.0)
        fc.put("checkBoxSecondEnd", False)
        self.assertEqual(self.boss.SideType, "One side")
        self.assertFalse(fc.shown("startOffsetEdit"))
        fc.put("checkBoxStartingOffset", True)
        self.assertEqual(self.boss.StartType, "Offset")
        self.assertTrue(fc.shown("startOffsetEdit"))
        fc.put("startOffsetEdit", 2.0)
        self.assertAlmostEqual(self.boss.StartOffset.Value, 2.0)
        fc.put("checkBoxStartingOffset", False)
        self.assertEqual(self.boss.StartType, "Profile plane")
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.boss.Length.Value, 15.0)
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 + 500, places=3)

    def topOfBase(self):
        """The name of the base pad's face at z = 10"""
        for i, face in enumerate(self.base.Shape.Faces):
            if abs(face.CenterOfMass.z - 10) < 1e-6 and abs(face.Area - 800) < 1e-6:
                return "Face%d" % (i + 1)
        self.fail("the base has no top face")

    def testAStartFromAReferenceShowsItsRows(self):
        """A feature saved with a start from a reference (older files) has no check box for it:
        the start rows show on top, not indented, and the feature keeps its start"""
        self.boss.StartType = "Reference"
        self.boss.StartReference = (self.base, [self.topOfBase()])
        self.doc.recompute()
        # the boss now stands on the base's top: 10 x 10 x 5 more
        self.assertAlmostEqual(self.body.Shape.Volume, 8500, places=3)
        self.open()
        self.assertTrue(fc.shown("startMode"))
        self.assertTrue(fc.shown("fieldStartReference"))
        self.assertTrue(fc.shown("startOffsetEdit"))
        self.assertFalse(fc.shown("checkBoxStartingOffset"))
        self.assertEqual(fc.problems(), [])
        left = lambda name: fc.widget(name).mapTo(fc.form().host, fc.widget(name).rect().topLeft()).x()
        self.assertLess(
            left("labelStartOffset"), 6, "the offset's row is indented under a check box that is not there"
        )
        self.assertTrue(fc.accept())
        self.assertEqual(self.boss.StartType, "Reference")
        self.assertAlmostEqual(self.body.Shape.Volume, 8500, places=3)

    LABELS = {"changeMode": "End type", "lengthEdit": "Depth", "opacitySlider": "Preview"}
    ORDER = [
        ("resultCombo",),
        ("fieldProfile",),
        ("changeMode", "checkBoxReversed"),
        ("lengthEdit",),
        ("directionCB",),  # the Direction gate's row: it follows its field
        ("checkBoxStartingOffset",),
        ("checkBoxSymmetric",),
        ("checkBoxDraft",),
        ("checkBoxSecondEnd",),
        ("opacitySlider",),
    ]

    def testTheRowsComeInOnshapesOrder(self):
        """Top to bottom, as Onshape's dialog (onshape-facts ora20): the result, what is extruded,
        the end and its depth, then Direction, Starting offset, Symmetric, Draft, Second end
        position (each a check box that opens its rows), the seldom used under "More", the
        preview last"""
        self.open()
        self.assertEqual(fc.widget("gate_Direction").text(), "Direction")
        rows = [r for r in fc.rows() if "ResultBox" not in r[0] and r[0] != ""]
        self.assertEqual(rows, self.ORDER)
        self.assertEqual(fc.labels(), self.LABELS)  # what each row reads on its left
        self.assertFalse(fc.form().more_open())
        fc.put("checkBoxSecondEnd", True)
        rows = [r for r in fc.rows() if "ResultBox" not in r[0] and r[0] != ""]
        at = rows.index(("checkBoxSecondEnd",))
        self.assertEqual(rows[at + 1 : at + 3], [("changeMode2",), ("lengthEdit2",)])
        fc.cancel()

    def testADirectionInUseOpensItsGate(self):
        """Direction is a check box, as Onshape's: unticked (the profile's normal) its rows are
        hidden; a feature with a custom direction opens it ticked, its vector shown, "More"
        left folded (ops#1442)"""
        self.open()
        self.assertFalse(fc.widget("gate_Direction").isChecked())
        self.assertFalse(fc.shown("directionCB"))
        self.assertRaises(AssertionError, fc.put, "directionCB", 2)  # the helper refuses a field not shown
        fc.cancel()
        self.boss.UseCustomVector = True
        self.boss.Direction = App.Vector(0, 0, 1)
        self.doc.recompute()
        form = self.open()
        self.assertTrue(fc.widget("gate_Direction").isChecked())
        self.assertTrue(fc.shown("directionCB"))
        self.assertTrue(fc.shown("ZDirectionEdit"))
        self.assertFalse(form.more_open())
        fc.cancel()

    def testUntickingDirectionKeepsTheVectorForTheNextTick(self):
        """Ticked writes nothing; a custom direction chosen under it, unticked: the profile's
        normal; ticked again: the same custom vector, not the normal the untick wrote"""
        self.open()
        gate = fc.widget("gate_Direction")
        before = fc.snapshot(self.boss)
        gate.click()
        fc.pump()
        self.assertTrue(fc.shown("directionCB"))
        gate.click()
        fc.pump()
        self.assertEqual(fc.differences(before, fc.snapshot(self.boss)), [], "tick, untick wrote a property")
        gate.click()
        fc.pump()
        fc.put("directionCB", 2)  # Custom direction
        fc.put("XDirectionEdit", 0.3)
        self.assertTrue(self.boss.UseCustomVector)
        self.assertAlmostEqual(self.boss.Direction.x, 0.3)
        gate.click()
        fc.pump()
        self.assertFalse(self.boss.UseCustomVector)
        self.assertAlmostEqual(self.boss.Direction.x, 0.0, msg="the untick left the custom vector")
        gate.click()
        fc.pump()
        self.assertTrue(self.boss.UseCustomVector, "the tick did not put the custom direction back")
        self.assertAlmostEqual(self.boss.Direction.x, 0.3, msg="the tick put back the normal, not the vector")
        self.assertTrue(fc.accept())
        self.assertTrue(self.boss.UseCustomVector)
        self.assertAlmostEqual(self.boss.Direction.x, 0.3)

    def testAPocketHasTheSameForm(self):
        """Extrude's Remove (a Pocket): the same rows; through all cuts the square out"""
        hole = self.body.newObject("PartDesign::Pocket", "Cut")
        hole.Profile = sketch(self.body, "CutSk", xyPlane(self.body), (25, 5, 35, 15))
        hole.Length = 4
        hole.Reversed = True
        self.doc.recompute()
        form = fc.edit(hole)
        self.assertIsNotNone(form)
        self.assertEqual(form.key, "PartDesignGui__TaskPadPocketParameters")
        self.assertEqual(fc.problems(), [])
        fc.put("changeMode", "Through all")
        self.assertFalse(fc.shown("lengthEdit"))
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.accept())
        self.assertEqual(hole.Type, "ThroughAll")
        # a 10 x 10 hole through the 10 high plate
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 1000, places=3)

    def testCancelRestoresEveryProperty(self):
        """Fields changed through the form and then Cancel: every property as before"""
        before = fc.snapshot(self.boss, self.base, self.body)
        self.open()
        fc.put("lengthEdit", 15.0)
        fc.put("checkBoxReversed", True)
        fc.put("checkBoxDraft", True)
        fc.put("taperEdit", 4.0)
        fc.put("checkBoxSecondEnd", True)
        fc.put("lengthEdit2", 3.0)
        fc.put("checkBoxStartingOffset", True)
        fc.put("startOffsetEdit", 2.0)
        fc.cancel()
        self.assertEqual(fc.differences(before, fc.snapshot(self.boss, self.base, self.body)), [])
        self.assertAlmostEqual(self.body.Shape.Volume, 8000, places=3)

    def testTheResultStripIsTheResultBox(self):
        """The strip's buttons are the result box's entries; a click picks the entry"""
        self.open()
        combo, strip = fc.widget("resultCombo"), fc.widget("strip_resultCombo")
        self.assertEqual(
            [b.text() for b in strip.buttons if not b.isHidden()],
            [combo.itemText(i) for i in range(combo.count())],
        )
        self.assertEqual([b.isChecked() for b in strip.buttons].index(True), combo.currentIndex())
        self.assertFalse(fc.shown("resultCombo"), "the combo box shows beside its strip")
        fc.cancel()

    def testAResultPickedOnTheStripGetsANewForm(self):
        """A click on the strip changes the result: the dialog makes itself anew, and its new
        page has a whole form with the picked entry lit. Cancel takes the change back."""
        from chshell import forms

        first = self.open()
        strip = fc.widget("strip_resultCombo")
        texts = [b.text() for b in strip.buttons]
        self.assertIn("Remove", texts)
        target = texts.index("Remove")
        self.assertFalse(strip.buttons[target].isChecked())
        fc.put("resultCombo", "Remove")
        self.assertTrue(fc.wait_for(lambda: fc.form() is not None and fc.form() is not first))
        fc.pump(0.5)
        self.assertEqual(len(forms._live), 1, "the form of the dialog that went is still live")
        self.assertEqual(fc.problems(), [])
        strip = fc.widget("strip_resultCombo")
        self.assertTrue(strip.buttons[target].isChecked())
        fc.cancel()
        self.assertEqual(len(forms._live), 0)
        self.assertEqual(self.doc.getObject("Boss").TypeId, "PartDesign::Pad")
        self.assertAlmostEqual(self.body.Shape.Volume, 8000, places=3)

    def written(self, gates=()):
        """What open, (tick and untick the gates,) OK writes: the properties that differ"""
        before = fc.snapshot(self.boss, self.base, self.body)
        fc.edit(self.boss)
        for gate in gates:
            fc.put(gate, True)
            fc.put(gate, False)
        self.assertTrue(fc.accept())
        return fc.differences(before, fc.snapshot(self.boss, self.base, self.body))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form (the direction it shows),
        nothing more; ticking and unticking every gate on the way adds nothing"""
        with fc.without_forms():
            alone = self.written()
        self.assertEqual(alone, ["Boss.ReferenceAxis"], "the dialog's own write on OK changed")
        self.tearDown()
        self.setUp()
        self.assertEqual(self.written(), alone)
        self.tearDown()
        self.setUp()
        gates = ("checkBoxSecondEnd", "checkBoxStartingOffset", "checkBoxSymmetric")
        self.assertEqual(self.written(gates), alone)
        self.assertAlmostEqual(self.body.Shape.Volume, 8000, places=3)

    def testCancelGivesTheDialogItsWidgetsBack(self):
        """Leaving the dialog releases the form: no live form, the card hidden"""
        from chshell import forms

        self.open()
        self.assertEqual(len(forms._live), 1)
        fc.cancel()
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())


if __name__ == "__main__":
    unittest.main()
