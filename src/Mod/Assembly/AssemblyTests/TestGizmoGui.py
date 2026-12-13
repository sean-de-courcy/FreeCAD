# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1404, GUI V1 (d)): the Assembly tab at rest, under the Onshape keymap.
# - The move triad shows on a click (a pick with its point, Onshape GC-T1), never by itself: a
#   selection without a point (Insert's, the tree's, a script's) shows none. A triad already shown
#   takes an instance added without a point. Under FreeCAD's keymap a selection shows it as before.
# - Only the assembly origin's point is drawn during the edit, held in memory: every Visibility
#   stays as saved, and the scene goes back to it when the edit ends.

import unittest

import FreeCAD as App
import FreeCADGui as Gui

from AssemblyTests.TestTriadGui import pump, waitFor

V = App.Vector
KEYMAP = "User parameter:BaseApp/Preferences/General"


class TestGizmoGui(unittest.TestCase):
    def setUp(self):
        if "AssemblyWorkbench" not in Gui.listWorkbenches():
            self.skipTest("no Assembly")
        self.keymap = App.ParamGet(KEYMAP).GetString("Keymap", "")
        App.ParamGet(KEYMAP).RemString("Keymap")  # the default: Onshape
        self.doc = App.newDocument("GizmoGui")
        Gui.activateWorkbench("AssemblyWorkbench")
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.assembly.Type = "Assembly"
        self.assembly.newObject("Assembly::JointGroup", "Joints")
        self.a = self.cube("A", V(0, 0, 0))
        self.b = self.cube("B", V(40, 0, 0))
        self.doc.recompute()
        self.origin = self.assembly.Origin
        # As a new assembly is saved: its Origin hidden, the elements' own flags shown
        self.saved = self.flags()
        Gui.ActiveDocument = Gui.getDocument(self.doc.Name)
        self.edit()
        self.vp = self.assembly.ViewObject

    def tearDown(self):
        Gui.Selection.clearSelection()
        pump()
        if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
            Gui.ActiveDocument.resetEdit()
        pump()
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        if self.keymap:
            App.ParamGet(KEYMAP).SetString("Keymap", self.keymap)
        else:
            App.ParamGet(KEYMAP).RemString("Keymap")
        pump(0.5)

    def edit(self):
        Gui.ActiveDocument.setEdit(self.assembly.Name)
        self.assertTrue(waitFor(lambda: Gui.ActiveDocument.getInEdit() is not None))

    def cube(self, name, at):
        box = self.assembly.newObject("Part::Box", name)
        box.Length = box.Width = box.Height = 10
        box.Placement = App.Placement(at, App.Rotation())
        return box

    def flags(self):
        objs = [self.origin] + list(self.origin.OriginFeatures)
        return {o.Name: (o.Visibility, o.ViewObject.Visibility) for o in objs}

    def drawn(self):
        """The elements drawn, by role, and the Origin's own switch as LCS."""
        out = {"LCS": self.origin.ViewObject.isVisible()}
        for f in self.origin.OriginFeatures:
            out[f.Role] = self.origin.ViewObject.isVisible() and f.ViewObject.isVisible()
        return out

    def select(self, sub, *point):
        Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, sub, *point)
        pump()

    def test_no_triad_for_a_selection_without_a_point(self):
        # Insert's and the tree's selection: the instance, no point
        self.select("A.")
        self.assertFalse(self.vp.DraggerVisibility, "a triad with nothing clicked")
        Gui.Selection.clearSelection()
        pump()
        # A click: the point picked on its face
        self.select("A.Face6", 3, 4, 10)
        self.assertTrue(waitFor(lambda: self.vp.DraggerVisibility), "no triad on a click")
        # Shown already: an instance added from the tree shares it
        self.select("B.")
        self.assertTrue(self.vp.DraggerVisibility)
        Gui.Selection.clearSelection()
        pump()
        self.assertFalse(self.vp.DraggerVisibility)

    def test_freecad_keymap_keeps_the_triad_on_any_selection(self):
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        pump(0.5)
        self.select("A.")
        self.assertTrue(waitFor(lambda: self.vp.DraggerVisibility))

    def test_only_the_origin_point_is_drawn(self):
        drawn = self.drawn()
        point = [f.Role for f in self.origin.OriginFeatures if f.isDerivedFrom("App::Point")][0]
        self.assertTrue(drawn["LCS"], drawn)
        self.assertTrue(drawn[point], drawn)
        for role, shown in drawn.items():
            if role not in ("LCS", point):
                self.assertFalse(shown, (role, drawn))
        # In memory: the saved flags are the ones before the edit
        self.assertEqual(self.flags(), self.saved)
        # A second setEdit (a tab switch) keeps the one raise; the edit's end puts the scene back
        self.edit()
        self.assertEqual(self.drawn(), drawn)
        Gui.ActiveDocument.resetEdit()
        pump()
        self.assertEqual(self.origin.ViewObject.isVisible(), self.origin.ViewObject.Visibility)
        self.assertEqual(self.flags(), self.saved)

    def test_freecad_keymap_draws_the_origin_as_saved(self):
        Gui.ActiveDocument.resetEdit()
        pump()
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        pump(0.5)
        self.edit()
        self.assertEqual(self.origin.ViewObject.isVisible(), self.origin.ViewObject.Visibility)
        self.assertEqual(self.flags(), self.saved)


if __name__ == "__main__":
    unittest.main()
