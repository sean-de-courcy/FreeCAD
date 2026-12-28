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

"""Task panel previews that went stale (FreeCAD-CH, ops#148).

- A dress-up's preview takes the error colour while the feature fails, and loses it with the
  next good recompute, whatever made it: "Use all edges" on a Chamfer or Fillet made with
  nothing selected left the preview red until a value was edited, though OK made a good feature.
- A Pad or Pocket switched to a type that can't compute yet (To last with nothing below it, Up to
  face before a face is picked) showed the last good preview; it shows nothing until the feature
  computes again.

Designed models, each built by the test:
- Box: a 10 x 10 x 10 additive box. A Chamfer or Fillet made with nothing selected has no edges
  and fails. The chamfer of all 12 edges, size 1: each edge loses a prism of 1/2 mm^2 section
  over its middle 8 mm (4 mm^3), and OCCT cuts each corner's 1 mm cube by one plane through the
  three edge chamfers' ends, keeping a tetrahedron of 1/6 mm^3 (5/6 mm^3 off): 1000 - (12 * 4 +
  8 * 5/6) = 945.33 mm^3 left. (Twelve planes |x| + |y| = 9 alone would leave 946.)
- Plate: a 10 x 10 rectangle padded 10 as the Body's first feature: To last and To first have
  no solid to reach, Up to face and Up to shape nothing picked; all four fail.
- Pocket: a 2 x 2 square on the box's top, pocketed 3 (988 mm^3 left); Up to face and Up to
  shape fail with nothing picked.

Off screen: QT_QPA_PLATFORM=offscreen, a fresh FREECAD_USER_HOME (notes/build.md)."""

import math
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtWidgets

from PartDesignTests.Scenarios import models
from PartDesignTests.TestExpressionFieldsGui import pump, taskButton, waitFor
from PartDesignTests.TestStudio import edgeAt
from PartDesignTests.TestStudioFeatureGui import StudioDialog
from PartDesignTests.TestStudioList import newStudio

CHAMFERED_BOX = 1000 - (12 * 4 + 8 * 5 / 6)


def previewNodes(feature):
    """The feature's preview shapes in scene order: its preview shape, then (a pocket) the tool
    shape, then (a sketch-based feature) the profile."""
    from pivy import coin

    search = coin.SoSearchAction()
    search.setType(coin.SoType.fromName("SoPreviewShape"))
    search.setInterest(coin.SoSearchAction.ALL)
    search.setSearchingAll(True)
    search.apply(feature.ViewObject.PreviewRootNode)
    return [path.getTail() for path in search.getPaths()]


def drawn(node):
    """How much of a preview shape is drawn: the face and line indices under it (a stale preview
    keeps its last shape's)."""
    from pivy import coin

    count = 0
    for type_ in (coin.SoIndexedFaceSet.getClassTypeId(), coin.SoIndexedLineSet.getClassTypeId()):
        search = coin.SoSearchAction()
        search.setType(type_, True)
        search.setInterest(coin.SoSearchAction.ALL)
        search.setSearchingAll(True)
        search.apply(node)
        count += sum(path.getTail().coordIndex.getNum() for path in search.getPaths())
    return count


def color(node):
    return tuple(round(c, 3) for c in node.getField("color").getValue().getValue())


class TestStalePreviewGui(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("StalePreview")
        Gui.Selection.clearSelection()

    def tearDown(self):
        if Gui.Control.activeDialog():
            cancel = taskButton(QtWidgets.QDialogButtonBox.Cancel)
            if cancel is not None:
                cancel.click()
                pump()
        guiDoc = Gui.getDocument(self.doc.Name)
        if guiDoc.getInEdit():
            guiDoc.resetEdit()
            pump()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            pump()
        Gui.Selection.clearSelection()
        App.closeDocument(self.doc.Name)
        pump()

    # -- models ----------------------------------------------------------------------------------

    def box(self):
        self.body = models.body(self.doc)
        box = self.body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        self.doc.recompute()
        return box

    def edit(self, feature):
        Gui.getDocument(self.doc.Name).setEdit(feature.Name)
        self.assertTrue(waitFor(lambda: Gui.Control.activeDialog()), "the dialog didn't open")
        pump()

    def newDressUp(self, command, name):
        """The box, and a new dress-up made as the command makes one with nothing selected: no
        edges, so it fails, its dialog open."""
        self.box()
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", self.body)
        Gui.runCommand(command)
        self.assertTrue(waitFor(lambda: Gui.Control.activeDialog()), "the dialog didn't open")
        pump()
        feature = self.doc.getObject(name)
        self.assertIsNotNone(feature)
        self.assertEqual(feature.Base[1], [])
        self.assertIn("Invalid", feature.State)
        return feature

    def setMode(self, label):
        combo = Gui.getMainWindow().findChild(QtWidgets.QComboBox, "changeMode")
        index = combo.findText(label)
        self.assertGreaterEqual(index, 0, f"no mode {label!r}")
        combo.setCurrentIndex(index)
        pump()

    # -- a dress-up's error colour ---------------------------------------------------------------

    def checkUseAllEdges(self, feature):
        """Red while the dress-up fails; "Use all edges" makes it good and the preview takes the
        dress-up colour; unticked it fails again and is red again."""
        errorColor = color(previewNodes(feature)[0])
        goodColor = tuple(round(c, 3) for c in feature.ViewObject.PreviewColor[:3])
        self.assertNotEqual(errorColor, goodColor, "the failing dress-up isn't shown as failing")

        useAll = Gui.getMainWindow().findChild(QtWidgets.QCheckBox, "checkBoxUseAllEdges")
        useAll.setChecked(True)
        self.assertTrue(waitFor(lambda: "Invalid" not in feature.State), feature.State)
        pump()
        self.assertEqual(color(previewNodes(feature)[0]), goodColor)
        self.assertGreater(drawn(previewNodes(feature)[0]), 0)

        useAll.setChecked(False)
        self.assertTrue(waitFor(lambda: "Invalid" in feature.State), feature.State)
        pump()
        self.assertEqual(color(previewNodes(feature)[0]), errorColor)

    def testChamferUseAllEdges(self):
        chamfer = self.newDressUp("PartDesign_Chamfer", "Chamfer")
        self.checkUseAllEdges(chamfer)
        useAll = Gui.getMainWindow().findChild(QtWidgets.QCheckBox, "checkBoxUseAllEdges")
        useAll.setChecked(True)
        pump()
        taskButton(QtWidgets.QDialogButtonBox.Ok).click()
        self.assertTrue(waitFor(lambda: not Gui.Control.activeDialog()), "the dialog didn't close")
        self.assertAlmostEqual(chamfer.Shape.Volume, CHAMFERED_BOX, places=3)

    def testFilletUseAllEdges(self):
        fillet = self.newDressUp("PartDesign_Fillet", "Fillet")
        self.checkUseAllEdges(fillet)

    # -- a Pad or Pocket that can't compute ------------------------------------------------------

    def testPadTypesWithoutResult(self):
        """The Plate: each type that fails shows no preview; Dimension shows it again."""
        self.body = models.body(self.doc)
        profile = models.sketch(self.doc, "Profile", models.rectangle(0, 0, 10, 10), self.body)
        pad = models.pad(self.body, profile, 10)
        self.doc.recompute()
        self.assertAlmostEqual(pad.Shape.Volume, 1000, places=6)
        self.edit(pad)
        self.assertGreater(drawn(previewNodes(pad)[0]), 0)

        for label in ("Up to last", "Up to next", "Up to face", "Up to part"):
            with self.subTest(label):
                self.setMode(label)
                self.assertIn("Invalid", pad.State)
                self.assertEqual(drawn(previewNodes(pad)[0]), 0, "the last good preview stays")
                self.setMode("Blind")
                self.assertNotIn("Invalid", pad.State)
                self.assertGreater(drawn(previewNodes(pad)[0]), 0)

    def testPocketUpToFaceWithoutFace(self):
        """The Pocket: Up to face and Up to shape show neither the removed volume nor the tool
        until they compute; Dimension shows both again."""
        self.box()
        square = models.sketch(self.doc, "Square", models.rectangle(2, 2, 4, 4), self.body, z=10)
        pocket = models.pocket(self.body, square, 3)
        self.doc.recompute()
        self.assertAlmostEqual(pocket.Shape.Volume, 988, places=3)
        self.edit(pocket)
        shape, tool = previewNodes(pocket)[:2]
        self.assertGreater(drawn(shape), 0)
        self.assertGreater(drawn(tool), 0)

        for label in ("Up to face", "Up to part"):
            with self.subTest(label):
                self.setMode(label)
                self.assertIn("Invalid", pocket.State)
                self.assertEqual((drawn(shape), drawn(tool)), (0, 0), "the last good preview stays")
                self.setMode("Blind")
                self.assertNotIn("Invalid", pocket.State)
                self.assertGreater(drawn(shape), 0)
                self.assertGreater(drawn(tool), 0)


def inTheScene(feature):
    """Whether the feature's preview shapes are reached in the active 3D view, through every switch
    as it is set."""
    from pivy import coin

    search = coin.SoSearchAction()
    search.setType(coin.SoType.fromName("SoPreviewShape"))
    search.setInterest(coin.SoSearchAction.ALL)
    search.setSearchingAll(False)
    search.apply(Gui.ActiveDocument.ActiveView.getSceneGraph())
    root = feature.ViewObject.RootNode
    paths = search.getPaths()
    return any(paths[i].containsNode(root) for i in range(paths.getLength()))


class TestStudioDressUpPreviewGui(StudioDialog, unittest.TestCase):
    """The preview of a Fillet or Chamfer of a part studio (ops#1456): a studio feature, outside
    every part, with no shape of its own; its preview was that empty shape.

    Designed model: newStudio's boxes A (x 0..10), B (x 20..30) and C (x 40..50), 10 mm each way.
    A fillet r of one 10 mm edge makes one face, a quarter cylinder: pi / 2 * r * 10 mm^2; a chamfer
    d one flat face: sqrt(2) * d * 10 mm^2. The faces lie at the picked edge, y and z at the box's
    front top (y from 0, z up to 10)."""

    def setUp(self):
        self.openStudio(*newStudio("StudioDressUpPreview"))

    def frontTop(self, part):
        x = {"A": 0, "B": 20, "C": 40}[part]
        pad = self.body(part + "Pad")
        return pad, edgeAt(pad, (x, 0, 10), (x + 10, 0, 10))

    def new(self, command, part="A"):
        """The command on part's front top edge; the studio feature, its dialog open."""
        Gui.Selection.clearSelection()
        pad, edge = self.frontTop(part)
        self.assertIsNotNone(edge)
        Gui.Selection.addSelection(self.doc.Name, pad.Name, edge)
        Gui.runCommand(command)
        self.waitForPanel()
        owner = Gui.getDocument(self.doc.Name).getInEdit().Object
        self.assertTrue(owner.Shape.isNull(), "a studio feature has no shape of its own")
        return owner

    def pick(self, part):
        """A pick of part's front top edge while the dialog is open."""
        pad, edge = self.frontTop(part)
        Gui.Selection.addSelection(self.doc.Name, pad.Name, edge)
        pump(0.5)

    def put(self, field, value):
        widget = self.visible(QtWidgets.QWidget, field)
        self.assertIsNotNone(widget, field)
        widget.setProperty("rawValue", float(value))
        pump(0.3)

    def assertPreview(self, owner, areas):
        """The preview is a face of each area, drawn in the 3D view."""
        found = [] if owner.PreviewShape.isNull() else owner.PreviewShape.Faces
        self.assertEqual(
            sorted(round(f.Area, 3) for f in found), sorted(round(a, 3) for a in areas)
        )
        self.assertGreater(drawn(previewNodes(owner)[0]), 0, "the preview isn't drawn")
        self.assertTrue(inTheScene(owner), "the preview isn't in the view")
        good = tuple(round(c, 3) for c in owner.ViewObject.PreviewColor[:3])
        self.assertEqual(color(previewNodes(owner)[0]), good)

    def testFillet(self):
        """Shown when the dialog opens, and with each radius, at the edge; the radius that fits no
        box (30 mm) shows none, the next good one does again; OK leaves the part rounded."""
        owner = self.new("PartDesign_Fillet")
        band = lambda r: math.pi / 2 * r * 10
        self.assertPreview(owner, [band(owner.Radius.Value)])
        for radius in (2, 3):
            self.put("filletRadius", radius)
            self.assertPreview(owner, [band(radius)])
            box = owner.PreviewShape.BoundBox
            for value, expected in (
                (box.XMin, 0), (box.XMax, 10), (box.YMin, 0), (box.YMax, radius),
                (box.ZMin, 10 - radius), (box.ZMax, 10),
            ):
                self.assertAlmostEqual(value, expected, delta=0.01)
        self.put("filletRadius", 30)
        self.assertEqual(drawn(previewNodes(owner)[0]), 0, "a failed fillet shows a preview")
        self.put("filletRadius", 2)
        self.assertPreview(owner, [band(2)])
        self.close(ok=True)
        self.assertVolumes(A=1000 - 4 * (1 - math.pi / 4) * 10, B=1000)

    def testChamfer(self):
        owner = self.new("PartDesign_Chamfer")
        flat = lambda d: math.sqrt(2) * d * 10
        self.assertPreview(owner, [flat(owner.Size.Value)])
        self.put("chamferSize", 2)
        self.assertPreview(owner, [flat(2)])
        self.close(ok=True)
        self.assertVolumes(A=1000 - 2 * 10)

    def testEachPickShowsAndCancelLeavesNothing(self):
        """An edge of part B picked too: a face on each part; picked again: A's only. Cancel: no
        feature, the parts as they were."""
        before = self.objects()
        owner = self.new("PartDesign_Fillet")
        self.put("filletRadius", 2)
        band = math.pi * 10
        self.pick("B")
        self.assertPreview(owner, [band, band])
        self.assertAlmostEqual(owner.PreviewShape.BoundBox.XMax, 30, delta=0.01)
        self.pick("B")
        self.assertPreview(owner, [band])
        self.close(ok=False)
        self.assertEqual(self.objects(), before)
        self.assertVolumes(A=1000, B=1000, C=1000)

    def testAMovedPart(self):
        """The preview lies on the part where it stands: A moved 5 up and turned 90 about z."""
        self.body("A").Placement = App.Placement(
            App.Vector(0, 0, 5), App.Rotation(App.Vector(0, 0, 1), 90)
        )
        self.doc.recompute()
        owner = self.new("PartDesign_Fillet")
        self.put("filletRadius", 2)
        self.assertPreview(owner, [math.pi * 10])
        box = owner.PreviewShape.BoundBox
        for value, expected in ((box.XMin, -2), (box.XMax, 0), (box.YMin, 0), (box.YMax, 10), (box.ZMax, 15)):
            self.assertAlmostEqual(value, expected, delta=0.01)

    def testEditedAgain(self):
        """A finished fillet's dialog shows its preview at once, and follows the radius."""
        owner = self.new("PartDesign_Fillet")
        self.close(ok=True)
        self.doc.openTransaction("Edit")
        Gui.getDocument(self.doc.Name).setEdit(owner.Name)
        self.waitForPanel()
        self.assertPreview(owner, [math.pi / 2 * owner.Radius.Value * 10])
        self.put("filletRadius", 3)
        self.assertPreview(owner, [math.pi / 2 * 30])

    def edit(self, owner):
        self.doc.openTransaction("Edit")
        Gui.getDocument(self.doc.Name).setEdit(owner.Name)
        self.waitForPanel()

    def testEditedAfterItsPartMoved(self):
        """OK at 2 mm, or an edit to 3 mm cancelled; A moved 5 up; edited again: the preview is the
        2 mm face, on A where it stands now (the closed dialog's was kept, and drawn there)."""
        owner = self.new("PartDesign_Fillet")
        self.put("filletRadius", 2)
        self.close(ok=True)
        pump(0.5)
        height = 10
        for cancelled in (False, True):
            with self.subTest(cancelled=cancelled):
                if cancelled:
                    self.edit(owner)
                    self.put("filletRadius", 3)
                    self.close(ok=False)
                    pump(0.5)
                height += 5
                self.body("A").Placement = App.Placement(App.Vector(0, 0, height - 10), App.Rotation())
                self.doc.recompute()
                pump(0.5)
                self.edit(owner)
                self.assertPreview(owner, [math.pi * 10])
                self.assertAlmostEqual(owner.PreviewShape.BoundBox.ZMax, height, delta=0.01)
                self.assertAlmostEqual(owner.PreviewShape.BoundBox.ZMin, height - 2, delta=0.01)
                self.close(ok=False)
                pump(0.5)

    def testNoPreviewKeptAfterTheDialog(self):
        """With the dialog closed, a new radius computes the fillet and no preview."""
        owner = self.new("PartDesign_Fillet")
        self.put("filletRadius", 2)
        self.close(ok=True)
        pump(0.5)
        owner.Radius = 4
        self.doc.recompute()
        pump(0.5)
        self.assertVolumes(A=1000 - 16 * (1 - math.pi / 4) * 10)
        areas = [] if owner.PreviewShape.isNull() else [f.Area for f in owner.PreviewShape.Faces]
        self.assertNotIn(round(math.pi / 2 * 40, 3), [round(a, 3) for a in areas])

    def testUndoInTheDialog(self):
        """Undo in the open dialog takes the radius back, and the preview with it."""
        owner = self.new("PartDesign_Fillet")
        self.put("filletRadius", 2)
        self.put("filletRadius", 3)
        self.assertPreview(owner, [math.pi / 2 * 30])
        Gui.runCommand("Std_Undo")
        self.assertTrue(waitFor(lambda: abs(owner.Radius.Value - 2) < 1e-6), owner.Radius)
        pump(0.5)
        self.waitForPanel()
        self.assertPreview(owner, [math.pi * 10])

    # ops#1519: a pick on another part makes that part's step. Undone, the pick and the step go
    def undone(self, command="Std_Undo"):
        Gui.runCommand(command)
        pump(0.7)
        self.waitForPanel()

    def filletOfA(self):
        """A finished 2 mm fillet of A's edge, and the document's objects."""
        owner = self.new("PartDesign_Fillet")
        self.put("filletRadius", 2)
        self.close(ok=True)
        pump(0.5)
        return owner, self.objects()

    @staticmethod
    def cut(radius):
        return radius * radius * (1 - math.pi / 4) * 10

    def checkUndoOfAPick(self, ok):
        owner, before = self.filletOfA()
        self.edit(owner)
        picks = list(owner.StudioPickIds)
        self.pick("B")
        self.assertIsNotNone(self.body(owner.Name + "_at_B"))
        self.undone()
        self.assertEqual(list(owner.StudioPickIds), picks)
        self.assertEqual(self.objects(), before)
        self.close(ok=ok)
        self.assertEqual(self.objects(), before)
        self.assertVolumes(A=1000 - self.cut(2), B=1000)

    def testUndoOfAPickOnAnotherPartThenOk(self):
        self.checkUndoOfAPick(ok=True)

    def testUndoOfAPickOnAnotherPartThenCancel(self):
        self.checkUndoOfAPick(ok=False)

    def testUndoAndRedoOfARadiusAndAPick(self):
        owner, before = self.filletOfA()
        self.edit(owner)
        picks = list(owner.StudioPickIds)
        self.put("filletRadius", 3)
        self.pick("B")
        both = list(owner.StudioPickIds)
        self.assertEqual(len(both), len(picks) + 1)
        self.undone()
        self.assertEqual((owner.Radius.Value, list(owner.StudioPickIds)), (3, picks))
        self.assertEqual(self.objects(), before)
        self.undone()
        self.assertEqual((owner.Radius.Value, list(owner.StudioPickIds)), (2, picks))
        self.undone("Std_Redo")
        self.assertEqual((owner.Radius.Value, list(owner.StudioPickIds)), (3, picks))
        self.undone("Std_Redo")
        self.assertEqual((owner.Radius.Value, list(owner.StudioPickIds)), (3, both))
        self.close(ok=True)
        pump(0.5)
        self.assertVolumes(A=1000 - self.cut(3), B=1000 - self.cut(3))
        # and the document's own undo and redo have the dialog as one step
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(self.objects(), before)
        self.assertVolumes(A=1000 - self.cut(2), B=1000)
        self.doc.redo()
        self.doc.recompute()
        self.assertVolumes(A=1000 - self.cut(3), B=1000 - self.cut(3))

    def testUndoOfAnUnpick(self):
        """B's edge clicked again leaves the fillet, and B its step; Ctrl+Z brings both back."""
        owner = self.new("PartDesign_Fillet")
        self.put("filletRadius", 2)
        self.pick("B")
        self.close(ok=True)
        pump(0.5)
        before = self.objects()
        self.edit(owner)
        picks = list(owner.StudioPickIds)
        self.pick("B")
        self.assertIsNone(self.body(owner.Name + "_at_B"))
        self.undone()
        self.assertEqual(list(owner.StudioPickIds), picks)
        self.assertEqual(self.objects(), before)
        self.assertEqual(self.body(owner.Name + "_at_B").StudioOwner, owner)
        self.close(ok=True)
        pump(0.5)
        self.assertVolumes(A=1000 - self.cut(2), B=1000 - self.cut(2))
        # B's step is a new object: the document's undo and redo of the dialog have it too
        for command in (self.doc.undo, self.doc.redo):
            command()
            self.doc.recompute()
            self.assertEqual(self.objects(), before)
            self.assertEqual(self.body(owner.Name + "_at_B").StudioOwner, owner)
            self.assertVolumes(A=1000 - self.cut(2), B=1000 - self.cut(2))

    def testPreviewSwitchedOnAfterAChange(self):
        """The preview off when the dialog opens (the preference; the FreeCAD layout has its box):
        ticked after a new radius, it shows that radius, not the finished feature's."""
        general = App.ParamGet("User parameter:BaseApp/Preferences/General")
        preview = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign/Preview")
        keymap = general.GetString("Keymap", "")
        general.SetString("Keymap", "FreeCAD")
        preview.SetBool("ShowTransparentPreview", False)
        try:
            pump(0.3)
            owner = self.new("PartDesign_Fillet")
            # In a group of the panel that may be folded
            boxes = Gui.getMainWindow().findChildren(
                QtWidgets.QCheckBox, "showTransparentPreviewCheckBox"
            )
            self.assertEqual(len(boxes), 1)
            box = boxes[0]
            self.assertFalse(box.isHidden())
            self.assertFalse(box.isChecked())
            self.put("filletRadius", 3)
            box.setChecked(True)
            pump(0.3)
            self.assertPreview(owner, [math.pi / 2 * 30])
            box.setChecked(False)
            self.put("filletRadius", 2)
            box.setChecked(True)
            pump(0.3)
            self.assertPreview(owner, [math.pi * 10])
            self.close(ok=False)
        finally:
            preview.RemBool("ShowTransparentPreview")
            if keymap:
                general.SetString("Keymap", keymap)
            else:
                general.RemString("Keymap")
            pump(0.3)

    def testOneComputePerChange(self):
        """A new radius computes the feature once, preview and all (P3)."""
        owner = self.new("PartDesign_Fillet")
        computed = []

        class Observer:
            def slotRecomputedObject(self, obj):
                computed.append(obj.Name)

        observer = Observer()
        App.addDocumentObserver(observer)
        try:
            self.put("filletRadius", 2)
        finally:
            App.removeDocumentObserver(observer)
        self.assertEqual(computed.count(owner.Name), 1, computed)
        self.assertPreview(owner, [math.pi * 10])
