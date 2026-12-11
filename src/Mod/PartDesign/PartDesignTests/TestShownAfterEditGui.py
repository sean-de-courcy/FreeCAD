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

from PySide import QtWidgets

from PartDesignTests.Scenarios import models
from PartDesignTests.TestDressUpDeleteKeyGui import pump, taskButton, waitFor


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


if __name__ == "__main__":
    unittest.main()
