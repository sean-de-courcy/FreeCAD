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


if __name__ == "__main__":
    unittest.main()
