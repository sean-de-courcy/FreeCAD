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

"""The PartDesign toolbar in Onshape's order, and Onshape's words (FreeCAD-CH, ops#605 brief C).

PartDesign has one "Features" toolbar in Onshape's order (notes/onshape-gui-plan.md 2.0, as
corrected by section 7). Groove and the subtractive Pipe and Loft are off it (ops#796): Remove is in
the dialogs of Revolve, Pipe and Loft.
Pocket is off it (ops#640, rank 22: Onshape's one Extrude removes too), and Onshape's Variable tool
(Std_AddVariable, rank 15) is on it. The four stock toolbars are still there, hidden until
the user shows them from the toolbar menu. Pad, Pocket, Thickness, Mirrored, LinearPattern and
PolarPattern read "Extrude", "Extrude (remove)", "Shell", "Mirror", "Linear pattern" and "Circular
pattern" in menus and tooltips; the command names, the object types and the saved files keep
FreeCAD's names.

The oracles are written out here, independently of the C++ lists, and read from the toolbars the
ToolBarManager built in the main window after the toolbar settings were cleared, as on a fresh
settings folder."""

import unittest

import FreeCAD as App
import FreeCADGui as Gui

from PySide import QtGui, QtWidgets

TOOLBARS = "User parameter:BaseApp/MainWindow/Toolbars"

SEP = "|"

# Onshape's order, section 2.0 as corrected by section 7
FEATURES = [
    "PartDesign_NewSketch",
    "PartDesign_Pad",
    "PartDesign_Revolution",
    "PartDesign_AdditivePipe",
    "PartDesign_AdditiveLoft",
    SEP,
    "PartDesign_Fillet",
    "PartDesign_Chamfer",
    "PartDesign_Draft",
    "PartDesign_Thicken",  # lane solid-ops: Thicken, Scale, Offset surface before Shell
    "PartDesign_ScalePart",
    "PartDesign_OffsetSurface",
    "PartDesign_Thickness",
    "PartDesign_Hole",
    SEP,
    "PartDesign_Mirrored",
    "PartDesign_LinearPattern",
    "PartDesign_PolarPattern",
    "PartDesign_CurvePattern",
    "PartDesign_MultiTransform",
    SEP,
    "PartDesign_Boolean",
    "PartDesign_Split",
    "PartDesign_MergeParts",
    "PartDesign_Derived",  # Onshape's Derived (ops#640 round 6)
    SEP,
    "PartDesign_CompDatums",
    "PartDesign_AdditiveHelix",
    "PartDesign_SubShapeBinder",
    "PartDesign_Body",
    "PartDesign_CompPrimitiveAdditive",
    "Std_AddVariable",  # Onshape's Variable tool (ops#640, rank 15)
    "Sketcher_ValidateSketch",
    "PartDesign_ToggleModelTree",  # brings the model tree back (ops#602, decision 279)
]

# The four stock toolbars, kept but hidden by default
STOCK = {
    "Part Design Helper Features": [
        "PartDesign_Body",
        "PartDesign_ToggleModelTree",
        "PartDesign_CompSketches",
        "Sketcher_ValidateSketch",
        "Part_CheckGeometry",
        "PartDesign_SubShapeBinder",
        "PartDesign_Clone",
    ],
    "Part Design Modeling Features": [
        "PartDesign_Pad",
        "PartDesign_Revolution",
        "PartDesign_AdditiveLoft",
        "PartDesign_AdditivePipe",
        "PartDesign_AdditiveHelix",
        "PartDesign_CompPrimitiveAdditive",
        SEP,
        "PartDesign_Pocket",
        "PartDesign_Hole",
        "PartDesign_Groove",
        "PartDesign_SubtractiveLoft",
        "PartDesign_SubtractivePipe",
        "PartDesign_SubtractiveHelix",
        "PartDesign_CompPrimitiveSubtractive",
        SEP,
        "PartDesign_Boolean",
    ],
    "Part Design Dress-Up Features": [
        "PartDesign_Fillet",
        "PartDesign_Chamfer",
        "PartDesign_Draft",
        "PartDesign_Thickness",
        "PartDesign_Defeaturing",
    ],
    "Part Design Transformation Features": [
        "PartDesign_Mirrored",
        "PartDesign_LinearPattern",
        "PartDesign_PolarPattern",
        "PartDesign_CurvePattern",
        "PartDesign_MultiTransform",
    ],
}

# What a user reads in the menus: the menu text, as Onshape words it
TEXTS = {
    "PartDesign_Pad": "Extrude",
    "PartDesign_Pocket": "Extrude (remove)",
    "PartDesign_Thickness": "Shell",
    "PartDesign_Mirrored": "Mirror",
    "PartDesign_LinearPattern": "Linear pattern",
    "PartDesign_PolarPattern": "Circular pattern",
    "PartDesign_CurvePattern": "Curve pattern",
    # ops#796, the terminology pass
    "PartDesign_NewSketch": "Sketch",
    "PartDesign_Groove": "Revolve (remove)",
    "PartDesign_AdditivePipe": "Sweep",
    "PartDesign_SubtractivePipe": "Sweep (remove)",
    "PartDesign_AdditiveLoft": "Loft",
    "PartDesign_SubtractiveLoft": "Loft (remove)",
    "PartDesign_Boolean": "Boolean",
    "PartDesign_Split": "Split",
    "PartDesign_Body": "New part",
}

# ops#796: commands that need not have an action in the main window: read from the command itself
COMMAND_TEXTS = {
    "PartDesign_Plane": "Plane",
    "PartDesign_Defeaturing": "Delete face",
    "Sketcher_NewSketch": "Sketch",
    "Sketcher_ToggleConstruction": "Construction",
    "Sketcher_ConstrainCoincidentUnified": "Coincident",
    "Sketcher_ConstrainHorizontal": "Horizontal",
    "Sketcher_ConstrainVertical": "Vertical",
    "Sketcher_ConstrainParallel": "Parallel",
    "Sketcher_ConstrainPerpendicular": "Perpendicular",
    "Sketcher_ConstrainEqual": "Equal",
    "Sketcher_ConstrainSymmetric": "Symmetric",
    "Sketcher_ConstrainBlock": "Fix",
    "Sketcher_CreateArc": "Center point arc",
    "Sketcher_Create3PointArc": "3 point arc",
    "Sketcher_CreateCircle": "Center point circle",
    "Sketcher_Create3PointCircle": "3 point circle",
    "Sketcher_CreateRectangle": "Corner rectangle",
    "Sketcher_CreateRectangle_Center": "Center point rectangle",
    "Sketcher_Trimming": "Trim",
    "Sketcher_Extend": "Extend",
    "Sketcher_Split": "Split",
    "Sketcher_Projection": "Use",
    "Sketcher_Intersection": "Intersect",
}


def toolbar(name):
    found = [
        t for t in Gui.getMainWindow().findChildren(QtWidgets.QToolBar) if t.objectName() == name
    ]
    return found[0] if found else None


def commands(tb):
    """The command names of a toolbar's actions in order, SEP for a separator."""
    return [SEP if a.isSeparator() else a.objectName() for a in tb.actions()]


def clear_toolbar_settings():
    """Forget the saved visibility of every toolbar this test reads, as on a fresh settings folder;
    returns what to put back."""
    group = App.ParamGet(TOOLBARS)
    saved = {name: group.GetBool(name) for name in group.GetBools()}
    for name in saved:
        group.RemBool(name)
    return saved


def restore_toolbar_settings(saved):
    group = App.ParamGet(TOOLBARS)
    for name in group.GetBools():
        group.RemBool(name)
    for name, value in saved.items():
        group.SetBool(name, value)


SHELL = "User parameter:BaseApp/Preferences/Shell"


def set_context_bar(case, on):
    """Shell/ContextBar for one test (default on since ops#1405), put back by a cleanup."""
    group = App.ParamGet(SHELL)
    had = group.GetBool("ContextBar") if "ContextBar" in group.GetBools() else None
    group.SetBool("ContextBar", on)

    def restore():
        if had is None:
            group.RemBool("ContextBar")
        else:
            group.SetBool("ContextBar", had)

    case.addCleanup(restore)


class TestToolbarsGui(unittest.TestCase):
    """The workbench toolbars, with the context bar switched off (Shell/ContextBar)."""

    def setUp(self):
        set_context_bar(self, False)
        Gui.getMainWindow().show()
        # Workbench toolbars are built on activation: leave (which saves the toolbars' visibility),
        # forget what was saved, and come back to build them anew
        Gui.activateWorkbench("PartWorkbench")
        self.saved = clear_toolbar_settings()
        Gui.activateWorkbench("PartDesignWorkbench")
        QtGui.QApplication.processEvents()

    def tearDown(self):
        restore_toolbar_settings(self.saved)

    def test_features_toolbar_is_onshapes_order(self):
        tb = toolbar("Features")
        self.assertIsNotNone(tb, "Expected a PartDesign toolbar named Features")
        self.assertEqual(commands(tb), FEATURES)

    def test_features_toolbar_is_shown_on_a_fresh_settings_folder(self):
        tb = toolbar("Features")
        self.assertIsNotNone(tb)
        self.assertFalse(tb.isHidden(), "Expected the Features toolbar to be shown")

    def test_stock_toolbars_are_hidden_but_can_be_shown(self):
        for name, expected in STOCK.items():
            with self.subTest(name):
                tb = toolbar(name)
                self.assertIsNotNone(tb, f"Expected the stock toolbar {name}")
                self.assertEqual(commands(tb), expected)
                self.assertTrue(tb.isHidden(), f"Expected {name} hidden by default")
                self.assertTrue(
                    tb.toggleViewAction().isVisible(),
                    f"Expected {name} to be listed in the toolbar menu",
                )

    def test_a_stock_toolbar_the_user_showed_stays_shown(self):
        # leaving a workbench saves the toolbars' visibility: set the user's choice after that
        Gui.activateWorkbench("PartWorkbench")
        App.ParamGet(TOOLBARS).SetBool("Part Design Dress-Up Features", True)
        Gui.activateWorkbench("PartDesignWorkbench")
        QtGui.QApplication.processEvents()
        self.assertFalse(toolbar("Part Design Dress-Up Features").isHidden())

    def test_menu_texts_are_onshapes_words(self):
        actions = {}
        for action in Gui.getMainWindow().findChildren(QtGui.QAction):
            actions.setdefault(action.objectName(), action)
        for name, text in TEXTS.items():
            with self.subTest(name):
                self.assertIn(name, actions)
                self.assertEqual(actions[name].text().replace("&", ""), text)

    def test_tooltips_use_onshapes_words(self):
        actions = {a.objectName(): a for a in Gui.getMainWindow().findChildren(QtGui.QAction)}
        self.assertIn("Shell", actions["PartDesign_Thickness"].toolTip())
        self.assertIn("circular pattern", actions["PartDesign_PolarPattern"].toolTip().lower())

    def test_command_menu_texts_are_onshapes_words(self):
        """ops#796: the commands' own menu texts, for tools not on a main-window toolbar."""
        import SketcherGui  # noqa: F401  (registers the Sketcher commands)

        for name, text in COMMAND_TEXTS.items():
            with self.subTest(name):
                command = Gui.Command.get(name)
                self.assertIsNotNone(command, name)
                self.assertEqual(command.getInfo()["menuText"].replace("&", ""), text)

    def test_command_names_are_unchanged(self):
        """The words change in menus only: the commands keep their names."""
        for name in TEXTS:
            self.assertIsNotNone(Gui.Command.get(name), name)


if __name__ == "__main__":
    unittest.main()


# -- the context bar (ops#1401, design row S2): its table, with Shell/ContextBar on -----------------

PART_STUDIO_CAPTIONS = ["", "Sketch", "Create", "Modify", "Pattern", "Parts", "Construct", ""]
PART_STUDIO_FRONT = [
    "Std_Undo", "Std_Redo",
    "PartDesign_NewSketch",
    "PartDesign_Pad", "PartDesign_Revolution", "PartDesign_AdditivePipe", "PartDesign_AdditiveLoft",
    "PartDesign_Fillet", "PartDesign_Chamfer", "PartDesign_Hole",
    "PartDesign_PolarPattern", "PartDesign_Mirrored",
    "PartDesign_Boolean",
    "PartDesign_Plane", "Std_AddVariable",
    "Std_ViewFitAll", "Std_ViewGroup", "Std_DrawStyle",
]  # fmt: skip
OFF_THE_BAR = [
    "PartDesign_Body", "PartDesign_SubShapeBinder", "Sketcher_ValidateSketch",
    "PartDesign_ToggleModelTree",
]  # fmt: skip


def pump(seconds=0.3):
    import time

    app = QtWidgets.QApplication.instance()
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def visible_toolbars():
    return {
        tb.objectName()
        for tb in Gui.getMainWindow().findChildren(QtWidgets.QToolBar)
        if tb.isVisible() and tb.objectName()
    }


class TestContextBarGui(unittest.TestCase):
    """Shell/ContextBar on, in a Part Studio tab: the fork's bar holds 1.13's Part Studio row and
    no workbench toolbar is shown. Off, TestToolbarsGui above holds."""

    def setUp(self):
        if not Gui.DocumentTabs.isOn():
            self.skipTest("the context bar follows the typed tabs, on under the Onshape keymap")
        Gui.getMainWindow().show()
        self.group = App.ParamGet(SHELL)
        set_context_bar(self, True)
        self.doc = App.newDocument("TestContextBarGui")
        self.body = self.doc.addObject("PartDesign::Body", "Body")
        self.doc.recompute()
        Gui.DocumentTabs.reconcile(self.doc)
        done, refusal = Gui.DocumentTabs.switchTo(self.doc, "*")
        self.assertTrue(done, refusal)
        Gui.activateWorkbench("PartDesignWorkbench")
        pump(0.5)
        self.assertEqual(Gui.DocumentTabs.context(), "PartStudio")

    def tearDown(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        App.closeDocument(self.doc.Name)
        Gui.activateWorkbench("PartWorkbench")
        Gui.activateWorkbench("PartDesignWorkbench")
        pump(0.3)

    def test_the_bar_is_the_part_studio_row(self):
        bar = Gui.DocumentTabs.contextBar()
        self.assertEqual([g[0] for g in bar], PART_STUDIO_CAPTIONS)
        self.assertEqual([c for g in bar for c in g[1]], PART_STUDIO_FRONT)
        everything = [c for g in bar for c in g[1] + g[2]]
        for name in ("PartDesign_Thicken", "PartDesign_ScalePart", "PartDesign_OffsetSurface",
                     "PartDesign_TransformParts", "PartDesign_Thickness", "PartDesign_Draft",
                     "PartDesign_AdditiveHelix", "PartDesign_MultiTransform"):  # fmt: skip
            self.assertEqual(everything.count(name), 1, name)
        for name in OFF_THE_BAR:
            self.assertNotIn(name, everything)

    def test_no_workbench_toolbar_is_shown(self):
        shown = visible_toolbars()
        self.assertIn("ContextBar", shown)
        for name in ("Features", "File", "View", "Part Design Modeling Features"):
            self.assertNotIn(name, shown)

    def test_an_overflow_entry_runs_its_command(self):
        Gui.activeView().setActiveObject("pdbody", self.body)
        more = [
            b for b in Gui.getMainWindow().findChildren(QtWidgets.QToolButton, "ContextBarMore")
            if b.property("caption") == "Construct"
        ]  # fmt: skip
        self.assertEqual(len(more), 1)
        actions = [a for a in more[0].menu().actions() if a.objectName() == "PartDesign_CoordinateSystem"]
        self.assertEqual(len(actions), 1)
        before = len(self.body.Group)
        actions[0].trigger()
        pump(0.5)
        self.assertTrue(
            any(o.isDerivedFrom("PartDesign::CoordinateSystem") for o in self.body.Group[before:]),
            [o.TypeId for o in self.body.Group],
        )

    def test_switched_off_the_workbench_toolbars_come_back(self):
        self.group.SetBool("ContextBar", False)
        Gui.activateWorkbench("PartWorkbench")
        Gui.activateWorkbench("PartDesignWorkbench")
        pump(0.5)
        self.assertEqual(Gui.DocumentTabs.contextBar(), [])
        shown = visible_toolbars()
        self.assertNotIn("ContextBar", shown)
        self.assertIn("Features", shown)

    def test_a_keymap_switch_brings_the_workbench_toolbars_back_at_once(self):
        """S2 review (s4r): the keymap switched at run time (Preferences > General) turns the bar
        off; the workbench's toolbars come back without a workbench change, and go again when the
        keymap comes back. Before the fix nothing rebuilt them: no toolbar at all."""
        general = App.ParamGet("User parameter:BaseApp/Preferences/General")
        saved = general.GetString("Keymap") if "Keymap" in general.GetStrings() else None
        try:
            general.SetString("Keymap", "FreeCAD")
            # The workbench is re-activated on a queued call: waited for, not a fixed time (in
            # suite order 0.5 s was too short once)
            for _ in range(30):
                pump(0.1)
                if "Features" in visible_toolbars():
                    break
            self.assertEqual(Gui.DocumentTabs.contextBar(), [])
            shown = visible_toolbars()
            self.assertNotIn("ContextBar", shown)
            self.assertIn("Features", shown)
        finally:
            if saved is None:
                general.RemString("Keymap")
            else:
                general.SetString("Keymap", saved)
            for _ in range(30):
                pump(0.1)
                if "ContextBar" in visible_toolbars():
                    break
        self.assertNotEqual(Gui.DocumentTabs.contextBar(), [])
        shown = visible_toolbars()
        self.assertIn("ContextBar", shown)
        self.assertNotIn("Features", shown)
