# SPDX-License-Identifier: LGPL-2.1-or-later

"""A left-out dimension set again in the sketch editor (FreeCAD-CH, ops#1612).

The file is TestSketchLeftOutTypedAgain's: the dimension `gap` is 25.5, left out, and the figure has 42.5.
- Enter or OK on the value as it stands applies it, also where the field shows a text as typed
- a click outside the field with the text unchanged changes nothing: the user only looked
- a click outside with another value typed applies that one, as in any sketch

The field at the label can't be opened off screen: those tests are skipped there."""

import os
import tempfile

import FreeCAD

# The modules, not their classes: a class named here would run its own tests again
from SketcherTests import TestDimensionInPlaceGui as inplace
from SketcherTests import TestSketchFollowingConstraint as Following
from SketcherTests import TestSketchLeftOutTypedAgain as again
from SketcherTests.GuiTestCase import FreeCADGui, QtCore, QtGui, SketcherGuiTestCase

V = FreeCAD.Vector
AUTO_SCALE_ALWAYS = 0  # SketcherGui::AutoScaleMode::Always
CAMERA = """#Inventor V2.1 ascii
OrthographicCamera {
  viewportMapping ADJUST_CAMERA
  position 27 0 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height 100
}
"""


class TestSketchLeftOutTypedAgainGui(SketcherGuiTestCase):
    _slot = Following.TestSketchFollowingConstraint
    _sketch = _slot._sketch
    _notched_slot = _slot._notched_slot

    _fields = inplace.TestDimensionInPlaceGui
    set_param = _fields.set_param
    use_units = _fields.use_units
    constraint_list_item = _fields.constraint_list_item
    edit_from_list = _fields.edit_from_list
    edit_in_place = _fields.edit_in_place
    answer_fields = _fields.answer_fields
    answer = _fields.answer
    wait_answered = _fields.wait_answered
    click_outside = _fields.click_outside

    def setUp(self):
        super().setUp()
        self.doc = None
        self.answerers = []
        self.saved_params = []
        self.saved_schema = None
        if inplace.QTest is None:
            self.skipTest("PySide6.QtTest isn't available")
        if not QtGui.QFontDatabase.families():
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")
        self.set_param(inplace.SKETCHER_PARAMS, "Bool", "DimensionValueInPlace", True)
        self.set_param(
            inplace.DIMENSIONING_PARAMS, "Int", "AutoScaleMode", inplace.AUTO_SCALE_NEVER
        )
        FreeCADGui.getMainWindow().show()
        FreeCADGui.activateWorkbench("SketcherWorkbench")
        FreeCADGui.Selection.clearSelection()

    def tearDown(self):
        try:
            for state in self.answerers:
                state["stop"] = True
            super().tearDown()
        finally:
            if self.saved_schema is not None:
                FreeCAD.Units.setSchema(self.saved_schema)
            for path, kind, name, had, value in reversed(self.saved_params):
                group = FreeCAD.ParamGet(path)
                if had:
                    getattr(group, "Set" + kind)(name, value)
                else:
                    getattr(group, "Rem" + kind)(name)

    def open_left_out(self, kept=None, formula=False):
        """The file, opened, with the sketch in edit. `kept`: the text that `gap` keeps, in an inch document;
        `formula`: it is linked to a cell that says 25.5"""
        folder = tempfile.mkdtemp(prefix="leftoutgui")
        self.addCleanup(self.remove, folder)
        self.doc = FreeCAD.newDocument("LeftOutTypedAgainGui")
        if kept:
            self.use_units(inplace.INCH)
        slot = self._notched_slot()
        self.gap = [i for i, c in enumerate(slot.Constraints) if c.Name == "gap"][0]
        self.doc = again.save_left_out(self.doc, slot, folder)
        self.doc.UndoMode = 1
        self.sketch = self.doc.getObject("Sketch")
        if kept:
            self.sketch.setExpression(f"Constraints[{self.gap}]", kept, kept)
        if formula:
            sheet = self.doc.addObject("Spreadsheet::Sheet", "Sheet")
            sheet.set("B1", "25.5 mm")
            sheet.setAlias("B1", "width")
            self.doc.recompute()
            self.sketch.setExpression(f"Constraints[{self.gap}]", "Sheet.width")
        self.doc.recompute()
        self.has_gap(42.5)
        self.assertNotEqual(list(self.sketch.ConflictingConstraints), [])
        self.doc.clearUndos()
        gdoc = FreeCADGui.getDocument(self.doc.Name)
        gdoc.setEdit(self.sketch.Name)
        self.pump(200)
        self.assertIsNotNone(gdoc.getInEdit(), "Expected sketch edit mode")
        self.view = gdoc.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, CAMERA)
        self.viewport = self.view.graphicsView().viewport()
        self.steps = self.doc.UndoCount

    @staticmethod
    def remove(folder):
        for name in os.listdir(folder):
            os.remove(os.path.join(folder, name))
        os.rmdir(folder)

    def label_point(self, index):
        """TestDimensionInPlaceGui.label_point, for a distance between two points"""
        import SketcherGui

        gap = self.sketch.Constraints[index]
        first = self.sketch.getPoint(gap.First, gap.FirstPos)
        second = self.sketch.getPoint(gap.Second, gap.SecondPos)
        along = (second - first).normalize()
        label = (first + second) * 0.5 + along * gap.LabelPosition
        for side in (1, -1):  # which side LabelDistance counts to
            place = label + V(-along.y, along.x, 0) * (side * gap.LabelDistance)
            centre = self.view.getPointOnViewport(place)
            for radius in range(0, 41, 2):
                for dy in range(-radius, radius + 1, 2):
                    for dx in range(-radius, radius + 1, 2):
                        if max(abs(dx), abs(dy)) != radius:
                            continue
                        coin = (int(centre[0]) + dx, int(centre[1]) + dy)
                        info = SketcherGui.getActiveSketchPreselection(coin)
                        if info and f"Constraint{index + 1}" in (info.get("SubElementNames") or []):
                            return self.viewport_to_qpoint(self.view, self.viewport, coin)
        return None

    # -- what must hold

    def has_gap(self, length):
        self.assertAlmostEqual(again.gap(self.sketch), length, 6)

    def is_applied(self, value):
        self.flush_gui(100)
        self.assertFalse(self.doc.HasPendingTransaction, "Expected no step left open")
        self.assertAlmostEqual(self.sketch.Constraints[self.gap].Value, value, 9)
        self.assertEqual(list(self.sketch.ConflictingConstraints), [])
        self.has_gap(value)
        self.assertEqual(self.doc.UndoCount, self.steps + 1, "Expected one undo step")

    def is_as_opened(self):
        self.flush_gui(100)
        self.assertFalse(self.doc.HasPendingTransaction, "Expected no step left open")
        self.assertAlmostEqual(self.sketch.Constraints[self.gap].Value, 25.5, 9)
        self.assertNotEqual(list(self.sketch.ConflictingConstraints), [])
        self.has_gap(42.5)
        self.assertEqual(self.doc.UndoCount, self.steps, "Expected no undo step")

    # -- the dialog, opened from the constraint list

    def testOKOnTheValue(self):
        self.open_left_out()
        self.edit_from_list(self.gap)
        self.is_applied(25.5)

    def testOKOnAKeptText(self):
        self.open_left_out(kept="25.5 mm")
        self.assertEqual(self.edit_from_list(self.gap), "25.5 mm")
        self.is_applied(25.5)
        self.assertEqual(len(self.sketch.ExpressionEngine), 1, "the text is no longer kept")

    def testOKOnAFormula(self):
        self.open_left_out(formula=True)
        self.edit_from_list(self.gap)
        self.is_applied(25.5)
        self.assertEqual([formula for _, formula in self.sketch.ExpressionEngine], ["Sheet.width"])

    def testNoAutoscale(self):
        """26 typed over the 25.5 that the drawing doesn't have: the slot stays 16 high"""
        self.set_param(inplace.DIMENSIONING_PARAMS, "Int", "AutoScaleMode", AUTO_SCALE_ALWAYS)
        self.open_left_out()
        self.edit_from_list(self.gap, "26 mm")
        self.is_applied(26.0)
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 8.0, 6)

    def testCancel(self):
        self.open_left_out()
        self.edit_from_list(self.gap, accept=False)
        self.is_as_opened()

    # -- the field at the label

    def testEnterOnTheValue(self):
        self.open_left_out()
        self.edit_in_place(self.gap, [{"key": QtCore.Qt.Key_Return}])
        self.is_applied(25.5)

    def testEnterOnAKeptText(self):
        self.open_left_out(kept="25.5 mm")
        state = self.edit_in_place(self.gap, [{"key": QtCore.Qt.Key_Return}])
        self.assertEqual(state["seen"][0]["text_before"], "25.5 mm")
        self.is_applied(25.5)
        self.assertEqual(len(self.sketch.ExpressionEngine), 1, "the text is no longer kept")

    def look_and_click_outside(self, **how):
        self.open_left_out(**how)
        engine = list(self.sketch.ExpressionEngine)
        self.edit_in_place(self.gap, [{"act": self.click_outside}])
        self.is_as_opened()
        self.assertEqual(list(self.sketch.ExpressionEngine), engine)
        self.sketch.touch()
        self.doc.recompute()
        self.has_gap(42.5)

    def testAClickOutsideAfterLooking(self):
        self.look_and_click_outside()

    def testAClickOutsideAKeptText(self):
        self.look_and_click_outside(kept="25.5 mm")

    def testAClickOutsideAFormula(self):
        self.look_and_click_outside(formula=True)

    def testAClickOutsideAfterTyping(self):
        self.open_left_out()
        self.edit_in_place(self.gap, [{"text": "26", "act": self.click_outside}])
        self.is_applied(26.0)
