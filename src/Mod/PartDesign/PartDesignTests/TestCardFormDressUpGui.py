# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The dress-up dialogs in the card (chshell/formspecs/dressup.py): Fillet, Chamfer, Thickness
(Onshape's Shell) and Draft. Each form is whole in every mode, each field still drives its
property, and the form writes nothing by itself.

Designed geometry: one part, a 20 x 10 rectangle (x 0..20, y 0..10) on its XY plane padded 10:
a box of volume 2000. "The edge" is its vertical edge at x = 0, y = 0 (length 10), "the second
edge" the one at x = 20, y = 0; "the front" is the 20 x 10 face at y = 0.

- Fillet of the edge at radius r takes r^2 (1 - pi/4) 10 away: 2.146 at r = 1, 8.584 at r = 2.
- Chamfer of the edge: equal distance d takes d^2 / 2 x 10 (5 at d = 1); two distances 1 and 2
  take 1 x 2 / 2 x 10 = 10, whichever side each is on; distance 1 and angle 60 degrees take
  1 x tan(60) / 2 x 10 = 8.660.
- Thickness t with the top face removed, walls inwards: the cavity is (20 - 2t)(10 - 2t)(10 - t),
  so 2000 - 18 x 8 x 9 = 704 at t = 1 and 2000 - 16 x 6 x 8 = 1232 at t = 2. Walls outwards
  with sharp corners (join "Intersection") at t = 1: 22 x 12 x 11 - 2000 = 904.
- Draft of the front by angle a about the bottom (z = 0) moves its top edge by 10 tan(a): a
  wedge of 10 x 10 tan(a) / 2 x 20 = 1000 tan(a), added or taken away by the direction:
  34.921 at 2 degrees, 87.489 at 5."""

import math
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtWidgets

from chshell import formcheck as fc
from chshell import util
from PartDesignTests.TestStudio import edgeAt, faceAt, pad, sketch, xyPlane

V = App.Vector
BOX = 2000.0


def facing(feature, normal):
    """The planar face of the feature's shape whose outward normal is `normal`."""
    for i, face in enumerate(feature.Shape.Faces, 1):
        if face.Surface.__class__.__name__ == "Plane" and face.normalAt(0, 0).isEqual(V(*normal), 1e-9):
            return "Face%d" % i
    return None


def subs(link):
    """The element names of a link property (no empty one)."""
    return [s for s in link[1] if s] if link else []


class DressUpForm:
    """What the four dialogs' tests share. Not a TestCase: only the classes below run."""

    KEY = ""
    COMMAND = ""
    TYPE = ""
    # the tests of the command start from the bare box
    BARE = (
        "testTheCommandsDialogHasTheForm",
        "testAStudioFilletShowsItsPicks",
        "testAStudioChamferShowsItsPicks",
    )

    def setUp(self):
        self.doc = App.newDocument("CardFormDressUp")
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (0, 0, 20, 10)), 10)
        self.doc.recompute()
        self.edge = edgeAt(self.base, (0, 0, 0), (0, 0, 10))
        self.edge2 = edgeAt(self.base, (20, 0, 0), (20, 0, 10))
        self.top = faceAt(self.base, 10)
        self.bottom = faceAt(self.base, 0, -1)
        self.front = facing(self.base, (0, -1, 0))
        self.back = facing(self.base, (0, 1, 0))
        self.feature = None
        if self._testMethodName not in self.BARE:
            self.feature = self.make()
            self.doc.recompute()
            self.assertTrue(self.feature.isValid(), self.feature.getStatusString())
        fc.pump()

    def tearDown(self):
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        App.closeDocument(self.doc.Name)
        fc.pump()

    def again(self):
        """The model as new."""
        self.tearDown()
        self.setUp()

    def open(self):
        form = fc.edit(self.feature)
        self.assertIsNotNone(form, "the dialog has no form")
        self.assertEqual(form.key, self.KEY)
        return form

    def unfold(self, form):
        """"More" open for this test; folded or not as it was, afterwards (it is a setting)."""
        if not form.more_open():
            prefs, key = util.prefs("CardMore"), form.key
            self.addCleanup(lambda: prefs.SetBool(key, False))
            form.toggle_more()
            fc.pump()

    def volume(self):
        return self.body.Shape.Volume

    def pick(self, obj, sub):
        """A pick in the 3D view, as the existing tests of the reference fields make one."""
        Gui.Selection.addSelection(self.doc.Name, obj.Name, sub)
        fc.pump(0.3)

    def arm(self, name):
        field = fc.widget(name)
        field.setProperty("armed", True)
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed"))), name + " is not armed")
        return field

    def listed(self, name):
        """The entries a reference field shows."""
        entries = fc.widget(name).findChild(QtWidgets.QListWidget, "entries")
        return [entries.item(i).text() for i in range(entries.count())]

    def objects(self):
        return (self.feature, self.base, self.body)

    def change(self):
        """Change every field of the open dialog (for the cancel test)."""
        raise NotImplementedError

    def written(self, fold=False):
        """What open, (unfold and fold "More",) OK writes: the properties that differ."""
        before = fc.snapshot(*self.objects())
        form = fc.edit(self.feature)
        if fold and form is not None and form.more_group is not None:
            form.toggle_more()
            fc.pump()
            form.toggle_more()
            fc.pump()
        self.assertTrue(fc.accept())
        return fc.differences(before, fc.snapshot(*self.objects()))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form, nothing more; unfolding
        and folding "More" on the way adds nothing (these forms have no gate)"""
        with fc.without_forms():
            alone = self.written()
        self.assertEqual(alone, self.OWN, "the dialog's own write on OK changed")
        volume = self.volume()
        self.again()
        self.assertEqual(self.written(), alone)
        self.assertAlmostEqual(self.volume(), volume, places=3)
        self.again()
        self.assertEqual(self.written(fold=True), alone)
        self.assertAlmostEqual(self.volume(), volume, places=3)

    def testCancelRestoresEveryProperty(self):
        """Every field changed, then Cancel: every property is what it was"""
        before = fc.snapshot(*self.objects())
        volume = self.volume()
        self.open()
        self.change()
        self.assertNotEqual(fc.differences(before, fc.snapshot(*self.objects())), [])
        fc.cancel()
        self.doc.recompute()
        self.assertEqual(fc.differences(before, fc.snapshot(*self.objects())), [])
        self.assertAlmostEqual(self.volume(), volume, places=3)

    def testCancelGivesTheDialogItsWidgetsBack(self):
        """Leaving the dialog releases the form: no live form, the card hidden"""
        from chshell import forms

        self.open()
        self.assertEqual(len(forms._live), 1)
        fc.cancel()
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())

    def create(self, sub):
        """The command on a fresh selection of the box's `sub`: the new feature, its form."""
        self.assertAlmostEqual(self.volume(), BOX, places=3)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.base.Name, sub)
        fc.pump()
        before = {o.Name for o in self.doc.Objects}
        Gui.runCommand(self.COMMAND)
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None), "no dialog")
        fc.pump(0.5)
        made = [o for o in self.doc.Objects if o.Name not in before and o.TypeId == self.TYPE]
        self.assertEqual(len(made), 1)
        form = fc.form()
        self.assertIsNotNone(form, "the new feature's dialog has no form")
        self.assertEqual(form.key, self.KEY)
        self.assertEqual(fc.problems(), [])
        return made[0], before

    def cancelCreation(self, before):
        fc.cancel()
        self.doc.recompute()
        self.assertEqual({o.Name for o in self.doc.Objects}, before, "Cancel leaves the new feature")
        self.assertAlmostEqual(self.volume(), BOX, places=3)


    def studioFeature(self):
        """The command on the edge in a listed studio: the studio feature (outside every part),
        its dialog open, the form whole with the list of picks first in place of the field."""
        import PartDesign

        PartDesign.studioList(self.doc, True)
        self.doc.recompute()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.base.Name, self.edge)
        fc.pump()
        Gui.runCommand(self.COMMAND)
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None), "no dialog")
        fc.pump(0.5)
        form = fc.form()
        self.assertIsNotNone(form, "the studio feature's dialog has no form")
        self.assertEqual(form.key, self.KEY)
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.shown("studioPicks"))
        self.assertFalse(fc.shown("fieldBase"))
        self.assertEqual(fc.rows()[0], ("studioPicks",))
        picks = fc.widget("studioPicks")
        self.assertEqual([picks.item(i).text() for i in range(picks.count())], ["Part1: " + self.edge])
        owners = [o for o in self.doc.Objects if o.TypeId == self.TYPE and o.StudioOwner is None]
        self.assertEqual(len(owners), 1)
        return owners[0]


class TestCardFormFilletGui(DressUpForm, unittest.TestCase):
    KEY = "PartDesignGui__TaskFilletParameters"
    COMMAND = "PartDesign_Fillet"
    TYPE = "PartDesign::Fillet"
    OWN = []

    def make(self):
        fillet = self.body.newObject("PartDesign::Fillet", "Round")
        fillet.Base = (self.base, [self.edge])
        fillet.Radius = 1
        return fillet

    def cut(self, r, edges=1):
        return edges * r * r * (1 - math.pi / 4) * 10

    def testTheFormIsWhole(self):
        """No control is lost or unplaced: as it opens, with all edges used, "More" open"""
        form = self.open()
        self.assertEqual(fc.problems(), [])
        fc.unfold()  # "Use all edges" is under "More" (Onshape has none)
        fc.put("checkBoxUseAllEdges", True)
        self.assertEqual(fc.problems(), [], "all edges")
        fc.put("checkBoxUseAllEdges", False)
        fc.put("checkBoxTangentPropagation", False)
        self.assertEqual(fc.problems(), [], "no tangent propagation")
        self.unfold(form)
        self.assertEqual(fc.problems(), [], "More open")
        fc.cancel()

    def testTheRowsAreOnshapes(self):
        """Onshape's order (onshape-facts ora20): the edges, tangent propagation, the radius, the
        preview; "Use all edges", which Onshape has not, under "More": it switches the list off
        and leaves it shown"""
        self.open()
        self.assertEqual(
            fc.rows(),
            [
                ("fieldBase",),
                ("checkBoxTangentPropagation",),
                ("filletRadius",),
                ("opacitySlider",),
            ],
        )
        self.assertFalse(fc.shown("checkBoxUseAllEdges"), '"Use all edges" is not under "More"')
        for name in ("fieldBase", "checkBoxTangentPropagation", "filletRadius"):
            self.assertTrue(fc.shown(name), name)
        self.assertFalse(fc.shown("studioPicks"))
        self.assertEqual(self.listed("fieldBase"), [self.edge])
        self.assertTrue(fc.widget("fieldBase").isEnabled())
        fc.unfold()  # "Use all edges" is under "More" (Onshape has none)
        fc.put("checkBoxUseAllEdges", True)
        self.assertTrue(fc.shown("fieldBase"))
        self.assertFalse(fc.widget("fieldBase").isEnabled())
        fc.put("checkBoxUseAllEdges", False)
        self.assertTrue(fc.widget("fieldBase").isEnabled())
        fc.cancel()

    def testUsingAllEdgesOpensMore(self):
        """A feature that uses all edges opens with "More" open and the box shown, ticked; one
        that does not opens folded (ops#1442), and the user's own setting is not touched"""
        form = self.open()
        self.assertFalse(form.more_open())
        fc.cancel()
        self.feature.UseAllEdges = True
        self.doc.recompute()
        form = self.open()
        self.assertTrue(form.more_open(), '"More" is folded over "Use all edges" in use')
        self.assertTrue(fc.shown("checkBoxUseAllEdges"))
        self.assertTrue(fc.widget("checkBoxUseAllEdges").isChecked())
        self.assertFalse(util.prefs("CardMore").GetBool(form.key, False))
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """Radius, tangent propagation, all edges, a second edge picked: the property follows"""
        self.open()
        fc.put("filletRadius", 2.0)
        self.assertAlmostEqual(self.feature.Radius.Value, 2.0)
        self.assertTrue(self.feature.TangentPropagation)
        fc.put("checkBoxTangentPropagation", False)
        self.assertFalse(self.feature.TangentPropagation)
        fc.put("checkBoxTangentPropagation", True)
        self.assertTrue(self.feature.TangentPropagation)
        self.assertFalse(self.feature.UseAllEdges)
        fc.unfold()  # "Use all edges" is under "More" (Onshape has none)
        fc.put("checkBoxUseAllEdges", True)
        self.assertTrue(self.feature.UseAllEdges)
        fc.put("checkBoxUseAllEdges", False)
        self.assertFalse(self.feature.UseAllEdges)
        self.arm("fieldBase")
        self.pick(self.base, self.edge2)
        self.assertEqual(subs(self.feature.Base), [self.edge, self.edge2])
        self.assertEqual(self.listed("fieldBase"), [self.edge, self.edge2])
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.feature.Radius.Value, 2.0)
        self.assertAlmostEqual(self.volume(), BOX - self.cut(2, edges=2), places=3)

    def change(self):
        fc.put("filletRadius", 2.0)
        fc.put("checkBoxTangentPropagation", False)
        fc.unfold()  # "Use all edges" is under "More" (Onshape has none)
        fc.put("checkBoxUseAllEdges", True)
        fc.put("checkBoxUseAllEdges", False)
        self.arm("fieldBase")
        self.pick(self.base, self.edge2)
        self.assertEqual(subs(self.feature.Base), [self.edge, self.edge2])

    def testTheCommandsDialogHasTheForm(self):
        """Fillet on a picked edge: the new fillet's dialog has the form, with the edge listed;
        its radius field drives the new fillet"""
        fillet, before = self.create(self.edge)
        self.assertEqual(self.listed("fieldBase"), [self.edge])
        fc.put("filletRadius", 2.0)
        self.assertAlmostEqual(fillet.Radius.Value, 2.0)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), BOX - self.cut(2), places=3)
        self.cancelCreation(before)

    def testAStudioFilletShowsItsPicks(self):
        """In a listed studio the fillet is a studio feature: its dialog has the list of picks
        of any part in place of the edges field, at the top; the radius drives the feature"""
        owner = self.studioFeature()
        fc.put("filletRadius", 2.0)
        self.assertAlmostEqual(owner.Radius.Value, 2.0)
        fc.cancel()


class TestCardFormChamferGui(DressUpForm, unittest.TestCase):
    KEY = "PartDesignGui__TaskChamferParameters"
    COMMAND = "PartDesign_Chamfer"
    TYPE = "PartDesign::Chamfer"
    OWN = []
    TYPES = ("Equal distance", "Two distances", "Distance and Angle")

    def make(self):
        chamfer = self.body.newObject("PartDesign::Chamfer", "Bevel")
        chamfer.Base = (self.base, [self.edge])
        chamfer.Size = 1
        return chamfer

    def testTheFormIsWholeInEveryType(self):
        """No control is lost or unplaced, whatever the chamfer type; with all edges used"""
        form = self.open()
        self.assertEqual(fc.widget("chamferType").count(), 3)
        for index in range(3):
            fc.put("chamferType", index)
            self.assertEqual(fc.problems(), [], "type %d" % index)
        fc.unfold()  # "Use all edges" is under "More" (Onshape has none)
        fc.put("checkBoxUseAllEdges", True)
        self.assertEqual(fc.problems(), [], "all edges")
        fc.put("checkBoxUseAllEdges", False)
        self.unfold(form)
        self.assertEqual(fc.problems(), [], "More open")
        fc.cancel()

    def testRowsFollowTheType(self):
        """Equal distance: one distance, the arrow off. Two distances: the second distance.
        Distance and angle: the angle. Each entry of the type box sets ChamferType"""
        self.open()
        top = [("fieldBase",), ("chamferType",), ("chamferSize", "flipDirection")]
        end = [("checkBoxTangentPropagation",), ("opacitySlider",)]
        fc.put("chamferType", 1)
        fc.put("chamferType", 0)
        self.assertEqual(self.feature.ChamferType, self.TYPES[0])
        self.assertEqual(fc.rows(), top + end)
        self.assertTrue(fc.shown("chamferSize"))
        self.assertFalse(fc.shown("chamferSize2"))
        self.assertFalse(fc.shown("chamferAngle"))
        self.assertTrue(fc.shown("flip_flipDirection"))
        self.assertFalse(fc.widget("flip_flipDirection").isEnabled())
        fc.put("chamferType", 1)
        self.assertEqual(self.feature.ChamferType, self.TYPES[1])
        self.assertEqual(fc.rows(), top + [("chamferSize2",)] + end)
        self.assertTrue(fc.shown("chamferSize2"))
        self.assertFalse(fc.shown("chamferAngle"))
        self.assertTrue(fc.widget("flip_flipDirection").isEnabled())
        fc.put("chamferType", 2)
        self.assertEqual(self.feature.ChamferType, self.TYPES[2])
        self.assertEqual(fc.rows(), top + [("chamferAngle",)] + end)
        self.assertFalse(fc.shown("chamferSize2"))
        self.assertTrue(fc.shown("chamferAngle"))
        self.assertTrue(fc.widget("flip_flipDirection").isEnabled())
        self.assertFalse(fc.shown("flipDirection"), "the dialog's button shows beside its arrow")
        self.assertEqual(self.listed("fieldBase"), [self.edge])
        fc.cancel()
        self.assertEqual(self.feature.ChamferType, self.TYPES[0])

    def testUsingAllEdgesOpensMore(self):
        """A feature that uses all edges opens with "More" open and the box shown, ticked; one
        that does not opens folded (ops#1442), and the user's own setting is not touched"""
        form = self.open()
        self.assertFalse(form.more_open())
        fc.cancel()
        self.feature.UseAllEdges = True
        self.doc.recompute()
        form = self.open()
        self.assertTrue(form.more_open(), '"More" is folded over "Use all edges" in use')
        self.assertTrue(fc.shown("checkBoxUseAllEdges"))
        self.assertTrue(fc.widget("checkBoxUseAllEdges").isChecked())
        self.assertFalse(util.prefs("CardMore").GetBool(form.key, False))
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """Type, the distances, the angle, the arrow, tangent propagation, all edges, a second
        edge: the property follows, and the part's volume with it"""
        self.open()
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), BOX - 5, places=3)
        fc.put("chamferType", "Two distances")
        fc.put("chamferSize", 1.0)
        self.assertAlmostEqual(self.feature.Size.Value, 1.0)
        fc.put("chamferSize2", 2.0)
        self.assertAlmostEqual(self.feature.Size2.Value, 2.0)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), BOX - 10, places=3)
        self.assertFalse(self.feature.FlipDirection)
        fc.widget("flip_flipDirection").click()
        fc.pump()
        self.assertTrue(self.feature.FlipDirection)
        self.assertTrue(fc.widget("flipDirection").isChecked())
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), BOX - 10, places=3)
        fc.widget("flip_flipDirection").click()
        fc.pump()
        self.assertFalse(self.feature.FlipDirection)
        fc.put("chamferType", "Distance and angle")
        self.assertEqual(self.feature.ChamferType, self.TYPES[2])
        fc.put("chamferAngle", 60.0)
        self.assertAlmostEqual(self.feature.Angle.Value, 60.0)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), BOX - 5 * math.tan(math.radians(60)), places=3)
        self.assertTrue(self.feature.TangentPropagation)
        fc.put("checkBoxTangentPropagation", False)
        self.assertFalse(self.feature.TangentPropagation)
        fc.put("checkBoxTangentPropagation", True)
        self.assertTrue(self.feature.TangentPropagation)
        fc.unfold()  # "Use all edges" is under "More" (Onshape has none)
        fc.put("checkBoxUseAllEdges", True)
        self.assertTrue(self.feature.UseAllEdges)
        self.assertFalse(fc.widget("fieldBase").isEnabled())
        fc.put("checkBoxUseAllEdges", False)
        self.assertFalse(self.feature.UseAllEdges)
        fc.put("chamferType", "Equal distance")
        self.assertEqual(self.feature.ChamferType, self.TYPES[0])
        fc.put("chamferSize", 2.0)
        self.assertAlmostEqual(self.feature.Size.Value, 2.0)
        self.arm("fieldBase")
        self.pick(self.base, self.edge2)
        self.assertEqual(subs(self.feature.Base), [self.edge, self.edge2])
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.feature.Size.Value, 2.0)
        self.assertAlmostEqual(self.volume(), BOX - 2 * (2 * 2 / 2 * 10), places=3)

    def change(self):
        fc.put("chamferType", 1)
        fc.put("chamferSize", 1.5)
        fc.put("chamferSize2", 2.0)
        fc.widget("flip_flipDirection").click()
        fc.pump()
        fc.put("chamferType", 2)
        fc.put("chamferAngle", 60.0)
        fc.put("checkBoxTangentPropagation", False)
        fc.unfold()  # "Use all edges" is under "More" (Onshape has none)
        fc.put("checkBoxUseAllEdges", True)
        fc.put("checkBoxUseAllEdges", False)
        self.arm("fieldBase")
        self.pick(self.base, self.edge2)
        self.assertEqual(subs(self.feature.Base), [self.edge, self.edge2])

    def testTheCommandsDialogHasTheForm(self):
        """Chamfer on a picked edge: the new chamfer's dialog has the form, in every type"""
        chamfer, before = self.create(self.edge)
        self.assertEqual(self.listed("fieldBase"), [self.edge])
        for index in range(3):
            fc.put("chamferType", index)
            self.assertEqual(chamfer.ChamferType, self.TYPES[index])
            self.assertEqual(fc.problems(), [], "type %d" % index)
        fc.put("chamferType", 0)
        fc.put("chamferSize", 2.0)
        self.assertAlmostEqual(chamfer.Size.Value, 2.0)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), BOX - 20, places=3)
        self.cancelCreation(before)


    def testAStudioChamferShowsItsPicks(self):
        """In a listed studio the chamfer is a studio feature: the list of picks in place of
        the edges field, and the rows still follow the type"""
        owner = self.studioFeature()
        for index in range(3):
            fc.put("chamferType", index)
            self.assertEqual(owner.ChamferType, self.TYPES[index])
            self.assertEqual(fc.problems(), [], "type %d" % index)
        self.assertTrue(fc.shown("chamferAngle"))
        self.assertFalse(fc.shown("chamferSize2"))
        fc.cancel()


class TestCardFormThicknessGui(DressUpForm, unittest.TestCase):
    KEY = "PartDesignGui__TaskThicknessParameters"
    COMMAND = "PartDesign_Thickness"
    TYPE = "PartDesign::Thickness"
    OWN = []
    MODES = ("Skin", "Pipe", "RectoVerso")
    JOINS = ("Arc", "Intersection")

    def make(self):
        shell = self.body.newObject("PartDesign::Thickness", "Hollow")
        shell.Base = (self.base, [self.top])
        shell.Value = 1
        shell.Reversed = True  # the walls inwards, as the command makes a shell
        return shell

    def testTheFormIsWhole(self):
        """No control is lost or unplaced, "More" folded or open, in every mode and join"""
        form = self.open()
        self.assertEqual(fc.problems(), [])
        self.unfold(form)
        self.assertEqual(fc.problems(), [], "More open")
        for index in range(fc.widget("modeComboBox").count()):
            fc.put("modeComboBox", index)
            self.assertEqual(fc.problems(), [], "mode %d" % index)
        for index in range(fc.widget("joinComboBox").count()):
            fc.put("joinComboBox", index)
            self.assertEqual(fc.problems(), [], "join %d" % index)
        form.toggle_more()
        fc.pump()
        self.assertEqual(fc.problems(), [], "More folded again")
        fc.cancel()

    def testTheRowsAreOnshapes(self):
        """The faces to remove, the thickness with its arrow; OCCT's options under "More\""""
        form = self.open()
        if form.more_open():
            form.toggle_more()
            fc.pump()
            self.addCleanup(lambda: util.prefs("CardMore").SetBool(self.KEY, True))
        self.assertEqual(fc.rows(), [("fieldBase",), ("Value", "checkReverse"), ("opacitySlider",)])
        self.assertTrue(fc.shown("fieldBase"))
        self.assertTrue(fc.shown("Value"))
        self.assertTrue(fc.shown("flip_checkReverse"))
        self.assertFalse(fc.shown("checkReverse"), "the check box shows beside its arrow")
        for name in ("modeComboBox", "joinComboBox", "checkIntersection"):
            self.assertFalse(fc.shown(name), name)
        self.assertTrue(fc.shown("CardFormMore"))
        self.assertEqual(self.listed("fieldBase"), [self.top])
        self.unfold(form)
        self.assertEqual(
            fc.rows(),
            [
                ("fieldBase",),
                ("Value", "checkReverse"),
                ("modeComboBox",),
                ("joinComboBox",),
                ("checkIntersection",),
                ("opacitySlider",),
            ],
        )
        for name in ("modeComboBox", "joinComboBox", "checkIntersection"):
            self.assertTrue(fc.shown(name), name)
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """Thickness, the arrow, mode, join, intersection, a second face: the property follows"""
        form = self.open()
        self.unfold(form)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), 704, places=3)
        fc.put("Value", 2.0)
        self.assertAlmostEqual(self.feature.Value.Value, 2.0)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), 1232, places=3)
        fc.put("Value", 1.0)
        for index, mode in enumerate(self.MODES):
            fc.put("modeComboBox", index)
            self.assertEqual(self.feature.Mode, mode)
        fc.put("modeComboBox", 0)
        self.assertEqual(self.feature.Mode, "Skin")
        for index, join in enumerate(self.JOINS):
            fc.put("joinComboBox", index)
            self.assertEqual(self.feature.Join, join)
        self.assertFalse(self.feature.Intersection)
        fc.put("checkIntersection", True)
        self.assertTrue(self.feature.Intersection)
        fc.put("checkIntersection", False)
        self.assertFalse(self.feature.Intersection)
        # the arrow is the dialog's "Opposite direction": the walls grow outwards (join
        # Intersection: sharp corners)
        arrow = fc.widget("flip_checkReverse")
        self.assertFalse(arrow.isChecked())
        self.assertTrue(self.feature.Reversed)
        arrow.click()
        fc.pump()
        self.assertFalse(self.feature.Reversed)
        self.assertTrue(arrow.isChecked())
        self.assertTrue(fc.widget("checkReverse").isChecked())
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), 904, places=3)
        arrow.click()
        fc.pump()
        self.assertTrue(self.feature.Reversed)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), 704, places=3)
        self.arm("fieldBase")
        self.pick(self.base, self.front)
        self.assertEqual(subs(self.feature.Base), [self.top, self.front])
        self.assertEqual(self.listed("fieldBase"), [self.top, self.front])
        self.assertTrue(fc.accept())
        # the front wall gone too: the cavity runs to y = 0, 18 x 9 x 9
        self.assertAlmostEqual(self.volume(), BOX - 18 * 9 * 9, places=3)

    def change(self):
        fc.put("Value", 2.0)
        fc.unfold()
        fc.put("modeComboBox", 1)
        fc.put("joinComboBox", 1)
        fc.put("checkIntersection", True)
        fc.widget("flip_checkReverse").click()
        fc.pump()
        self.arm("fieldBase")
        self.pick(self.base, self.front)
        self.assertEqual(subs(self.feature.Base), [self.top, self.front])

    def testTheCommandsDialogHasTheForm(self):
        """Thickness on a picked face: the new shell's dialog has the form, the face listed,
        the walls inwards"""
        shell, before = self.create(self.top)
        self.assertEqual(self.listed("fieldBase"), [self.top])
        self.assertFalse(fc.widget("flip_checkReverse").isChecked())
        fc.put("Value", 2.0)
        self.assertAlmostEqual(shell.Value.Value, 2.0)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume(), 1232, places=3)
        self.cancelCreation(before)


class TestCardFormDraftGui(DressUpForm, unittest.TestCase):
    KEY = "PartDesignGui__TaskDraftParameters"
    COMMAND = "PartDesign_Draft"
    TYPE = "PartDesign::Draft"
    OWN = []

    def make(self):
        draft = self.body.newObject("PartDesign::Draft", "Taper")
        draft.Base = (self.base, [self.front])
        draft.NeutralPlane = (self.base, [self.bottom])
        draft.Angle = 2
        return draft

    def wedge(self, degrees):
        return 1000 * math.tan(math.radians(degrees))

    def testTheFormIsWhole(self):
        """No control is lost or unplaced, "More" folded or open, with and without a pull
        direction"""
        form = self.open()
        self.assertEqual(fc.problems(), [])
        self.unfold(form)
        self.assertEqual(fc.problems(), [], "More open")
        self.arm("fieldPullDirection")
        self.pick(self.base, self.edge)
        self.assertEqual(subs(self.feature.PullDirection), [self.edge])
        self.assertEqual(fc.problems(), [], "a pull direction")
        form.toggle_more()
        fc.pump()
        self.assertEqual(fc.problems(), [], "a pull direction, More folded")
        fc.cancel()

    def testTheRowsAreOnshapes(self):
        """The neutral plane, the faces, the angle with its arrow; the pull direction, which
        Onshape's Draft does not have, under "More\""""
        form = self.open()
        if form.more_open():
            form.toggle_more()
            fc.pump()
            self.addCleanup(lambda: util.prefs("CardMore").SetBool(self.KEY, True))
        self.assertEqual(
            fc.rows(),
            [("fieldBase",), ("fieldNeutralPlane",), ("draftAngle", "checkReverse"), ("opacitySlider",)],
        )
        for name in ("fieldNeutralPlane", "fieldBase", "draftAngle", "flip_checkReverse", "CardFormMore"):
            self.assertTrue(fc.shown(name), name)
        self.assertFalse(fc.shown("checkReverse"), "the check box shows beside its arrow")
        self.assertFalse(fc.shown("fieldPullDirection"))
        self.assertEqual(self.listed("fieldBase"), [self.front])
        self.assertEqual(self.listed("fieldNeutralPlane"), ["Base:" + self.bottom])
        self.unfold(form)
        self.assertTrue(fc.shown("fieldPullDirection"))
        self.assertEqual(fc.rows()[3], ("fieldPullDirection",))
        self.assertEqual(self.listed("fieldPullDirection"), [])
        fc.cancel()

    def testEachFieldDrivesItsProperty(self):
        """The angle, the arrow, a second face, another neutral plane, a pull direction: the
        property follows"""
        form = self.open()
        self.unfold(form)
        self.doc.recompute()
        first = self.volume() - BOX
        self.assertAlmostEqual(abs(first), self.wedge(2), places=3)
        fc.put("draftAngle", 5.0)
        self.assertAlmostEqual(self.feature.Angle.Value, 5.0)
        self.doc.recompute()
        self.assertAlmostEqual(self.volume() - BOX, math.copysign(self.wedge(5), first), places=3)
        arrow = fc.widget("flip_checkReverse")
        self.assertFalse(self.feature.Reversed)
        self.assertFalse(arrow.isChecked())
        arrow.click()
        fc.pump()
        self.assertTrue(self.feature.Reversed)
        self.assertTrue(arrow.isChecked())
        self.doc.recompute()
        self.assertAlmostEqual(self.volume() - BOX, -math.copysign(self.wedge(5), first), places=3)
        arrow.click()
        fc.pump()
        self.assertFalse(self.feature.Reversed)
        # the pull direction along the edge (Z): the same draft as along the plane's normal
        self.arm("fieldPullDirection")
        self.pick(self.base, self.edge)
        self.assertEqual(subs(self.feature.PullDirection), [self.edge])
        self.assertEqual(subs(self.feature.Base), [self.front])
        self.assertEqual(subs(self.feature.NeutralPlane), [self.bottom])
        self.assertEqual(self.listed("fieldPullDirection"), ["Base:" + self.edge])
        # the neutral plane to the top: the wedge is as big, on the other side of the front
        self.arm("fieldNeutralPlane")
        self.pick(self.base, self.top)
        self.assertEqual(subs(self.feature.NeutralPlane), [self.top])
        self.assertEqual(subs(self.feature.Base), [self.front])
        self.assertEqual(self.listed("fieldNeutralPlane"), ["Base:" + self.top])
        self.arm("fieldBase")
        self.pick(self.base, self.back)
        self.assertEqual(subs(self.feature.Base), [self.front, self.back])
        self.assertEqual(self.listed("fieldBase"), [self.front, self.back])
        self.assertEqual(subs(self.feature.NeutralPlane), [self.top])
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.feature.Angle.Value, 5.0)
        self.assertAlmostEqual(abs(self.volume() - BOX), 2 * self.wedge(5), places=3)

    def change(self):
        fc.put("draftAngle", 5.0)
        fc.widget("flip_checkReverse").click()
        fc.pump()
        self.arm("fieldPullDirection")
        self.pick(self.base, self.edge)
        self.arm("fieldNeutralPlane")
        self.pick(self.base, self.top)
        self.arm("fieldBase")
        self.pick(self.base, self.back)
        self.assertEqual(subs(self.feature.Base), [self.front, self.back])
        self.assertEqual(subs(self.feature.NeutralPlane), [self.top])
        self.assertEqual(subs(self.feature.PullDirection), [self.edge])

    def testTheCommandsDialogHasTheForm(self):
        """Draft on a picked face: the new draft's dialog has the form and waits for its
        neutral plane, which a pick gives it"""
        draft, before = self.create(self.front)
        self.assertEqual(self.listed("fieldBase"), [self.front])
        self.assertEqual(fc.rows()[:2], [("fieldBase",), ("fieldNeutralPlane",)])
        self.assertEqual(self.listed("fieldNeutralPlane"), [])
        self.arm("fieldNeutralPlane")
        self.pick(self.base, self.bottom)
        self.assertEqual(subs(draft.NeutralPlane), [self.bottom])
        self.assertEqual(subs(draft.Base), [self.front])
        self.assertEqual(fc.problems(), [])
        fc.put("draftAngle", 5.0)
        self.assertAlmostEqual(draft.Angle.Value, 5.0)
        self.doc.recompute()
        self.assertAlmostEqual(abs(self.volume() - BOX), self.wedge(5), places=3)
        self.cancelCreation(before)


if __name__ == "__main__":
    unittest.main()
