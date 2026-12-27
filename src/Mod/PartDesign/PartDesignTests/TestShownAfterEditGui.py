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

"""The part is drawn after an Extrude's OK and after Unsuppress (FreeCAD-CH, ops#1392 B0 bug 1).

Walk-throughs 5 and 10: after OK on a new Extrude the 3D view was empty until the part's eye
was clicked twice; after Unsuppress the part came back to the list but not to the view. The
check is the scene, not the Visibility property: the Extrude's root node is in the active 3D
view's scene graph and every switch on its path selects it. An Extrude is a studio feature:
its solid is a step in its part, a Body, whose Tip is that step.

Designed model: a sketch with a 10 x 10 square on XY in a Body; the Extrude is 10 deep, so the
solid is 1000 mm^3."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui
import PartDesign

from PySide import QtWidgets

from PartDesignTests.Scenarios import models
from PartDesignTests.TestDressUpDeleteKeyGui import pump, taskButton, waitFor
from PartDesignTests.TestStudioFeatureGui import OVER_A, StudioDialog
from PartDesignTests.TestStudioList import newStudio


def drawn(obj):
    """Whether faces of obj are drawn in the active 3D view: a face set under obj's root node
    that a traversal of the scene reaches through the switches as they are set."""
    from pivy import coin

    root = obj.ViewObject.RootNode
    search = coin.SoSearchAction()
    search.setType(coin.SoType.fromName(coin.SbName("SoBrepFaceSet")))
    search.setInterest(coin.SoSearchAction.ALL)
    search.setSearchingAll(False)
    search.apply(Gui.ActiveDocument.ActiveView.getSceneGraph())
    paths = search.getPaths()
    return any(paths[i].containsNode(root) for i in range(paths.getLength()))


class TestShownAfterEditGui(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("ShownAfterEdit")
        App.setActiveDocument(self.doc.Name)
        Gui.setActiveDocument(self.doc.Name)
        Gui.activateWorkbench("PartDesignWorkbench")
        self.body = models.body(self.doc)
        self.sketch = models.sketch(self.doc, "Profile", models.rectangle(0, 0, 10, 10), self.body)
        self.doc.recompute()
        pump(0.3)

    def tearDown(self):
        if Gui.Control.activeDialog():
            taskButton(QtWidgets.QDialogButtonBox.Cancel).click()
            pump()
        App.closeDocument(self.doc.Name)
        pump()

    def newExtrude(self):
        """PartDesign_Pad on the selected sketch, OK on its opening depth. The Extrude is a studio
        feature: its solid is a step in its part (a Body). Returns the Extrude and its part."""
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.sketch.Name)
        Gui.runCommand("PartDesign_Pad")
        self.assertTrue(waitFor(lambda: bool(Gui.Control.activeDialog())), "no Extrude dialog")
        pump(0.5)
        pad = Gui.ActiveDocument.getInEdit().Object
        taskButton(QtWidgets.QDialogButtonBox.Ok).click()
        pump(0.5)
        self.assertFalse(Gui.Control.activeDialog())
        part = self.partOf(pad)
        self.assertAlmostEqual(part.Shape.Volume, 100.0 * pad.Length.Value, places=3)
        return pad, part

    def partOf(self, pad):
        """The Body holding pad's step (pad's own Body when it is no studio feature)."""
        parts = [
            o
            for o in self.doc.Objects
            if o.isDerivedFrom("PartDesign::Body")
            and any(getattr(m, "StudioOwner", None) == pad for m in o.Group)
        ]
        if not parts:
            parts = [pad.getParentGeoFeatureGroup()]
        self.assertEqual(len(parts), 1, [o.Name for o in parts])
        return parts[0]

    def state(self, part):
        """The part's eye, its Tip's Visibility, and whether the part's faces are drawn."""
        return {
            "part": part.ViewObject.Visibility,
            "tip": part.Tip.ViewObject.Visibility,
            "drawn": drawn(part),
        }

    def suppress(self, pad, on):
        """The Features list's Suppress or Unsuppress on the Extrude's row (FeaturesView.cpp
        suppressOwnerRows)."""
        self.doc.openTransaction("Suppress" if on else "Unsuppress")
        Gui.doCommand("import PartDesign")
        Gui.doCommand(
            f"PartDesign.studioSuppress(App.getDocument('{self.doc.Name}').getObject('{pad.Name}'), {on})"
        )
        Gui.doCommand(f"App.getDocument('{self.doc.Name}').recompute()")
        self.doc.commitTransaction()
        pump(0.5)

    def testTheExtrudeIsDrawnAfterOk(self):
        pad, part = self.newExtrude()
        self.assertEqual(self.state(part), {"part": True, "tip": True, "drawn": True})

    def testTheExtrudeIsDrawnAfterOkInANewStudio(self):
        """The walk-throughs' path: Std_New (Part Studio 1 and its empty Body), a sketch in that
        Body, Extrude, OK."""
        if not Gui.DocumentTabs.isOn():
            self.skipTest("Std_New makes a Part Studio under the Onshape keymap only")
        before = set(App.listDocuments())
        Gui.runCommand("Std_New")
        pump(0.3)
        [name] = [n for n in App.listDocuments() if n not in before]
        App.closeDocument(self.doc.Name)
        self.doc = App.getDocument(name)
        [self.body] = [o for o in self.doc.Objects if o.isDerivedFrom("PartDesign::Body")]
        self.sketch = models.sketch(self.doc, "Profile", models.rectangle(0, 0, 10, 10), self.body)
        self.doc.recompute()
        pump(0.3)
        pad, part = self.newExtrude()
        self.assertEqual(self.state(part), {"part": True, "tip": True, "drawn": True})

    def testTheExtrudeIsDrawnAfterUnsuppress(self):
        pad, part = self.newExtrude()
        volume = part.Shape.Volume
        self.suppress(pad, True)
        self.assertTrue(pad.Suppressed)
        self.suppress(pad, False)
        self.assertFalse(pad.Suppressed)
        part = self.partOf(pad)
        self.assertAlmostEqual(part.Shape.Volume, volume, places=3)
        self.assertEqual(self.state(part), {"part": True, "tip": True, "drawn": True})



class TestNewStepTipGui(StudioDialog, unittest.TestCase):
    """Only a new step is shown at the edit's end (ops#1392 B0, review of the fix above): a Tip the
    user hid (ops#637) stays hidden after an Extrude's Cancel and when the bar moves back onto an
    older step.

    Designed model: newStudio's parts A, B, C (10 x 10 x 10 each); Extrudes on sketches on A's top
    (z = 10), 6 x 6, added to A."""

    def setUp(self):
        self.openStudio(*newStudio("NewStepTipGui"))

    def extrudeInA(self, name, ok=True):
        """An Extrude 6 x 6 on a new sketch on A's top, closed with OK or Cancel."""
        owner = self.runCommand("PartDesign_Pad", self.sketchInA(name, OVER_A), active="A")
        self.close(ok)
        return owner

    def step(self, owner):
        return PartDesign.studioStepOf(owner, self.body("A"))

    def hideA(self):
        """The user hides what part A shows (its Tip's eye, ops#637)."""
        for member in self.body("A").Group:
            if member.isDerivedFrom("PartDesign::Feature"):
                member.ViewObject.Visibility = False
        pump(0.2)

    def shownInA(self):
        return [
            m.Name
            for m in self.body("A").Group
            if m.isDerivedFrom("PartDesign::Feature") and m.ViewObject.Visibility
        ]

    def setBar(self, index):
        self.doc.openTransaction("bar")
        PartDesign.studioSetBar(self.list, index)
        self.doc.commitTransaction()
        self.doc.recompute()
        pump(0.3)

    def testCancelKeepsAHiddenTipHidden(self):
        """Extrude 1 OK (its step A's Tip), the user hides A; Extrude 2 into A, Cancel: A's Tip is
        step 1 again and A still shows nothing."""
        first = self.step(self.extrudeInA("Sk1"))
        self.assertEqual(self.body("A").Tip, first)
        self.hideA()
        self.extrudeInA("Sk2", ok=False)
        self.assertEqual(self.body("A").Tip.Name, first.Name)
        self.assertEqual(self.shownInA(), [])

    def newExtrudeOutOfA(self, name, leave, ok):
        """A new Extrude, opened on Add into A, taken out of A in its dialog, closed."""
        self.runCommand("PartDesign_Pad", self.sketchInA(name, OVER_A), active="A")
        for step in leave:
            if step == "A to B":
                self.tickPart("B", True)
                self.tickPart("A", False)
            else:
                self.choose(step)
        self.close(ok)
        pump(0.3)

    def tickPart(self, part, on):
        label = next(t for t, _ in self.ticks() if t == part or t.endswith(" " + part))
        self.tick(label, on)

    # A to B first: once an OK has made new parts, the next Extrude's dialog may open on New
    LEAVES = (("A to B",), ("New",), ("New", "Add", "New"))

    def testAnExtrudeTakenOutOfAHiddenPartKeepsItHidden(self):
        """Extrude 1 OK, the user hides A; Extrude 2 opens on A, where its step shows, and leaves A
        in its dialog: A shows nothing again, after Cancel and after OK (ops#1457, review)."""
        first = self.step(self.extrudeInA("Sk1"))
        self.hideA()
        # Cancel first: it leaves the model as it was
        for ok in (False, True):
            for i, leave in enumerate(self.LEAVES):
                with self.subTest(leave=leave, ok=ok):
                    self.newExtrudeOutOfA("Sk2%d%d" % (ok, i), leave, ok)
                    self.assertEqual(self.body("A").Tip.Name, first.Name)
                    self.assertEqual(self.shownInA(), [])
                    self.assertEqual(self.drawnSolids(), [])

    def testAnExtrudeTakenOutOfAShownPartLeavesItShown(self):
        """The same with A shown: its Tip is drawn again, alone."""
        first = self.step(self.extrudeInA("Sk1"))
        for ok in (False, True):
            for i, leave in enumerate(self.LEAVES):
                with self.subTest(leave=leave, ok=ok):
                    self.newExtrudeOutOfA("Sk2%d%d" % (ok, i), leave, ok)
                    self.assertEqual(self.body("A").Tip.Name, first.Name)
                    self.assertEqual(self.shownInA(), [first.Name])
                    self.assertEqual(self.drawnSolids(), [(first.Name, 20.0)])

    def drawnSolids(self):
        """A's solid features whose faces are drawn, with their top (z), from the scene."""
        return [
            (m.Name, round(m.Shape.BoundBox.ZMax, 3))
            for m in self.body("A").Group
            if m.isDerivedFrom("PartDesign::Feature") and drawn(m)
        ]

    def testOkIntoAPartWithItsOwnPadDrawsTheNewSolid(self):
        """A has its own Pad (APad, 10 high). Extrude 1 into A, 10 deep on A's top, OK: the view
        draws A's new solid (step 1, its top at z = 20), not APad's old one (z = 10). Extrude 2
        into A, OK: step 2 only (b0chk: APad stayed the drawn solid)."""
        self.assertEqual(self.drawnSolids(), [("APad", 10.0)])
        first = self.step(self.extrudeInA("Sk1"))
        pump(0.3)
        self.assertEqual(self.body("A").Tip, first)
        self.assertAlmostEqual(self.body("A").Shape.BoundBox.ZMax, 20.0, places=3)
        self.assertEqual(self.drawnSolids(), [(first.Name, 20.0)])
        second = self.step(self.extrudeInA("Sk2"))
        pump(0.3)
        self.assertEqual(self.body("A").Tip, second)
        self.assertEqual(self.drawnSolids(), [(second.Name, 20.0)])

    def testBarMovedBackKeepsAHiddenPartHidden(self):
        """Extrudes 1 and 2 OK, the user hides A; the bar before Extrude 2 makes step 1 A's Tip,
        and A still shows nothing; the bar at the end again, nothing either."""
        first = self.step(self.extrudeInA("Sk1"))
        second_owner = self.extrudeInA("Sk2")
        second = self.step(second_owner)
        self.assertEqual(self.body("A").Tip, second)
        self.hideA()
        self.setBar(self.entries().index(second_owner.Name))
        self.assertEqual(self.body("A").Tip.Name, first.Name)
        self.assertEqual(self.shownInA(), [])
        self.setBar(-1)
        self.assertEqual(self.body("A").Tip.Name, second.Name)
        self.assertEqual(self.shownInA(), [])


class TestShownAfterDeleteGui(StudioDialog, unittest.TestCase):
    """The part is drawn as its remaining features make it after a studio feature's delete, and its
    eye says so (ops#1457): the step that left was the part's shown feature, and none took its
    place.

    Designed model: newStudio's boxes A, B, C (10 mm each way), a Fillet or Chamfer of 1 mm on A's
    front top edge; Extrudes on 6 x 6 sketches on A's top."""

    def setUp(self):
        self.openStudio(*newStudio("ShownAfterDeleteGui"))

    def dressUp(self, kind, point=(5, 0, 10), name="F"):
        from PartDesignTests.TestStudioDressUp import makeDressUp, pickAt

        a = self.body("A")
        self.doc.openTransaction("New " + kind)
        owner = makeDressUp(self.doc, self.studio, name, [pickAt(a, App.Vector(*point))], 1, kind)
        self.doc.commitTransaction()
        pump(0.3)
        self.assertTrue(owner.isValid(), owner.getStatusString())
        return owner

    def extrude(self, command, name):
        owner = self.runCommand(command, self.sketchInA(name, OVER_A), active="A")
        self.close(ok=True)
        return owner

    def delete(self, *owners):
        """Delete on the rows of the feature list (chshell's list calls this)."""
        import PartDesignGui

        self.assertTrue(PartDesignGui.deleteRows(self.doc, list(owners)))
        pump(0.3)

    def shown(self):
        return [
            m.Name
            for m in self.body("A").Group
            if m.isDerivedFrom("PartDesign::Feature") and m.ViewObject.Visibility
        ]

    def eye(self):
        """A's eye in the Parts list: 1 shown, 2 hidden."""
        import PartDesignGui

        [row] = [r for r in PartDesignGui.partRows(self.doc, self.studio) if r["name"] == "A"]
        return row["eye"]

    def assertShowsItsTip(self):
        a = self.body("A")
        self.assertEqual(self.eye(), 1)
        self.assertEqual(self.shown(), [a.Tip.Name])
        self.assertTrue(drawn(a.Tip), "the eye says shown and nothing is drawn")

    def checkDelete(self, owner, volume):
        """Delete, undo, redo: the part is drawn after each, one feature of it, its Tip."""
        self.assertShowsItsTip()
        before = self.volume("A")
        self.delete(owner)
        self.assertVolumes(A=volume)
        self.assertShowsItsTip()
        self.doc.undo()
        pump(0.3)
        self.assertVolumes(A=before)
        self.assertShowsItsTip()
        self.doc.redo()
        pump(0.3)
        self.assertVolumes(A=volume)
        self.assertShowsItsTip()

    def testFillet(self):
        self.checkDelete(self.dressUp("Fillet"), 1000)

    def testChamfer(self):
        self.checkDelete(self.dressUp("Chamfer"), 1000)

    def testExtrudeAndItsRemove(self):
        """A second Extrude, and an Extrude that removes, deleted from the end of the list."""
        self.checkDelete(self.extrude("PartDesign_Pad", "Sk1"), 1000)
        self.checkDelete(self.extrude("PartDesign_Pocket", "Sk2"), 1000)

    def testMiddleOfTheList(self):
        """The first of two dress-ups deleted: the second stays the drawn one."""
        first = self.dressUp("Fillet")
        self.dressUp("Chamfer", (5, 10, 10), "G")
        self.checkDelete(first, 1000 - 5)

    def testAFilletMadeInItsDialog(self):
        """As the user does it (the report): the command, OK, then Delete."""
        from PartDesignTests.TestStudio import edgeAt

        pad = self.body("APad")
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, pad.Name, edgeAt(pad, (0, 0, 10), (10, 0, 10)))
        Gui.runCommand("PartDesign_Fillet")
        self.waitForPanel()
        owner = Gui.getDocument(self.doc.Name).getInEdit().Object
        self.close(ok=True)
        self.checkDelete(owner, 1000)

    def testAHiddenPartStaysHidden(self):
        """The part's eye off, or its shown feature hidden (ops#637): the delete shows nothing."""
        owner = self.dressUp("Fillet")
        self.body("A").ViewObject.Visibility = False
        pump(0.2)
        self.delete(owner)
        self.assertEqual(self.eye(), 2)
        self.assertFalse(drawn(self.body("A").Tip))
        self.body("A").ViewObject.Visibility = True
        pump(0.2)
        owner = self.dressUp("Fillet", name="F2")
        for member in self.body("A").Group:
            if member.isDerivedFrom("PartDesign::Feature"):
                member.ViewObject.Visibility = False
        pump(0.2)
        self.delete(owner)
        self.assertEqual(self.shown(), [])


if __name__ == "__main__":
    unittest.main()
