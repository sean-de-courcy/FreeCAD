# SPDX-License-Identifier: LGPL-2.1-or-later

"""A dimension's value typed in place (ops#145).

After a driving dimension is placed, or on a double-click on its label, a frameless value field
(the popup "SketcherDatumInPlace") opens at the label. Enter applies the value, Tab moves to the
next field of the same placement (a lock's DistanceY), Esc keeps the measured value. A typed
spreadsheet alias becomes the constraint's expression. A placement is one undo step.

The popup runs its own event loop, so each test arms a timer that answers the fields as they
open (answer_fields) before running the command.
"""

import math

import FreeCAD
import Part
import Sketcher
from PySide import QtCore, QtGui
from SketcherTests.GuiTestCase import FreeCADGui, SketcherGuiTestCase

try:
    from PySide6.QtTest import QTest
except ImportError:
    QTest = None

V = FreeCAD.Vector

SKETCHER_PARAMS = "User parameter:BaseApp/Preferences/Mod/Sketcher"
DIMENSIONING_PARAMS = SKETCHER_PARAMS + "/dimensioning"
AUTO_SCALE_NEVER = 1  # SketcherGui::AutoScaleMode::Never

MM = 0  # Base::UnitsApi schema "Standard" (mm, kg, s, degree)
INCH = 3  # "ImperialDecimal": lengths in inches
INCH_MM = 25.4

POPUP_NAME = "SketcherDatumInPlace"
POPUP_VALUE_NAME = "SketcherDatumInPlaceValue"

# A top view centred on (5, 5) of the sketch (XY plane), 30 mm high: everything the tests draw
# is inside it, away from the edges.
TOP_VIEW_CAMERA = """#Inventor V2.1 ascii
OrthographicCamera {
  viewportMapping ADJUST_CAMERA
  position 5 5 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height 30
}
"""


class TestDimensionInPlaceGui(SketcherGuiTestCase):
    def setUp(self):
        super().setUp()
        if QTest is None:
            self.skipTest("PySide6.QtTest isn't available")
        if not QtGui.QFontDatabase.families():
            # Off screen without QT_QPA_FONTDIR: drawing the constraint icons throws, and the
            # run deadlocks instead of failing (notes/build.md).
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")

        self.saved_params = []
        self.set_param(SKETCHER_PARAMS, "Bool", "ShowDialogOnDistanceConstraint", True)
        self.set_param(SKETCHER_PARAMS, "Bool", "DimensionValueInPlace", True)
        self.set_param(SKETCHER_PARAMS, "Bool", "ContinuousCreationMode", False)
        self.set_param(DIMENSIONING_PARAMS, "Int", "AutoScaleMode", AUTO_SCALE_NEVER)
        self.set_param(DIMENSIONING_PARAMS, "Bool", "DimensioningDiameter", False)
        self.set_param(DIMENSIONING_PARAMS, "Bool", "DimensioningRadius", True)

        self.answerers = []
        FreeCADGui.activateWorkbench("SketcherWorkbench")
        self.doc = FreeCAD.newDocument("TestDimensionInPlaceGui")
        self.sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()

    def tearDown(self):
        try:
            for state in getattr(self, "answerers", []):
                state["stop"] = True
            super().tearDown()
        finally:
            if getattr(self, "saved_schema", None) is not None:
                FreeCAD.Units.setSchema(self.saved_schema)
            for path, kind, name, had, value in reversed(getattr(self, "saved_params", [])):
                group = FreeCAD.ParamGet(path)
                if had:
                    getattr(group, "Set" + kind)(name, value)
                else:
                    getattr(group, "Rem" + kind)(name)

    # Preferences ---------------------------------------------------------------------------

    def use_units(self, schema):
        """The document's unit system and the active schema: INCH (Imperial decimal, lengths
        in inches) or MM (Standard). Put back by tearDown."""
        if getattr(self, "saved_schema", None) is None:
            self.saved_schema = FreeCAD.Units.getSchema()
        self.doc.UnitSystem = schema
        FreeCAD.Units.setSchema(schema)

    def set_param(self, path, kind, name, value):
        group = FreeCAD.ParamGet(path)
        names = getattr(group, "Get" + kind + "s")()
        had = name in names
        old = getattr(group, "Get" + kind)(name) if had else None
        self.saved_params.append((path, kind, name, had, old))
        getattr(group, "Set" + kind)(name, value)

    # Models ----------------------------------------------------------------------------------

    def add_line(self, start=V(0, 0, 0), end=V(10, 0, 0), *, anchored=True, blocked=False):
        """Line 0. Anchored: its start on the origin and horizontal, so only its end moves.
        Blocked: both ends fixed by a Block constraint."""
        sketch = self.sketch
        sketch.addGeometry(Part.LineSegment(start, end), False)
        if blocked:
            sketch.addConstraint(Sketcher.Constraint("Block", 0))
        elif anchored:
            sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
            sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        self.doc.recompute()

    def add_sheet(self, cell_value, alias="width", name="Sheet"):
        sheet = self.doc.addObject("Spreadsheet::Sheet", name)
        sheet.set("B1", cell_value)
        sheet.setAlias("B1", alias)
        self.doc.recompute()
        return sheet

    # The sketch editor -----------------------------------------------------------------------

    def start_edit(self):
        FreeCADGui.getMainWindow().show()
        FreeCADGui.ActiveDocument.setEdit(self.sketch.Name)
        self.pump(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")
        self.view = FreeCADGui.ActiveDocument.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, TOP_VIEW_CAMERA)
        self.viewport = self.view.graphicsView().viewport()
        # The task dialog's open transaction counts in UndoCount: read it after setEdit.
        self.undo_start = self.doc.UndoCount

    def screen_point(self, x, y):
        """The viewport point (widget coordinates) of sketch point (x, y)."""
        return self.viewport_to_qpoint(
            self.view, self.viewport, self.view.getPointOnScreen(V(x, y, 0))
        )

    def run_with_selection(self, subelements, command):
        FreeCADGui.Selection.clearSelection()
        for sub in subelements:
            FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, sub)
        FreeCADGui.runCommand(command)
        self.flush_gui(100)

    def answer_fields(self, steps, timeout_ms=6000, allowed_modal=None):
        """Answers the value fields as they open, one step each: a dict with "text" to type
        (replacing the selection; None types nothing), "act" (a function of the popup and its
        line edit, for keys sent by hand), "key" to send, and "window" to type
        through the popup's window (shortcut map first, as a user's key). Any other modal
        window is rejected, so a failure doesn't hang the run. Returns the state, whose "seen"
        list records, per step, the popup's id, its global centre, the field's text and tooltip
        and whether the popup was still open after the key. (Python may reuse a closed popup's
        id for the next one: compare ids only while the first is still open.) A modal window
        whose object name is allowed_modal is left to the test."""
        state = {
            "stop": False,
            "seen": [],
            "rejected": [],
            "steps": list(steps),
            "done": not steps,
            "waited": 0,
        }
        self.answerers.append(state)

        def poll():
            if state["stop"] or state["done"]:
                return
            popup = QtGui.QApplication.activePopupWidget()
            if popup is not None and popup.objectName() == POPUP_NAME:
                step = state["steps"].pop(0)
                self.answer(popup, step, state)
                if not state["steps"]:
                    state["done"] = True
                    return
            else:
                modal = QtGui.QApplication.activeModalWidget()
                if modal is not None and modal.objectName() != allowed_modal:
                    state["rejected"].append(modal.metaObject().className())
                    modal.reject()
                state["waited"] += 50
                if state["waited"] > timeout_ms:
                    state["stop"] = True
                    return
            QtCore.QTimer.singleShot(50, poll)

        QtCore.QTimer.singleShot(50, poll)
        return state

    def answer(self, popup, step, state):
        box = popup.findChild(QtGui.QAbstractSpinBox, POPUP_VALUE_NAME)
        edit = box.findChild(QtGui.QLineEdit)
        record = {
            "popup": id(popup),
            "centre": popup.geometry().center(),
            "text_before": edit.text(),
        }
        if "before" in step:
            step["before"](popup, record)

        text = step.get("text")
        if text is not None:
            edit.selectAll()
            if step.get("window"):
                window = popup.windowHandle()
                for char in text:
                    QTest.keyClick(window, char)
            else:
                QTest.keyClicks(edit, text)
        act = step.get("act")
        if act is not None:
            act(popup, edit)
        key = step.get("key")
        if key is not None:
            modifier = step.get("modifier", QtCore.Qt.NoModifier)
            if step.get("window"):
                QTest.keyClick(popup.windowHandle(), key, modifier)
            else:
                QTest.keyClick(edit, key, modifier)

        record["open_after"] = QtGui.QApplication.activePopupWidget() is popup
        record["tooltip"] = box.toolTip()
        state["seen"].append(record)

    def wait_answered(self, state, count):
        self.assertTrue(
            self.wait_until(lambda: len(state["seen"]) >= count or state["stop"], 6000),
            f"Expected {count} value field(s) to open",
        )
        self.assertEqual(state["rejected"], [], "Expected no other modal window")
        self.assertEqual(len(state["seen"]), count, "Expected the value fields to open")

    def assert_no_field(self, state):
        self.flush_gui(400)
        state["stop"] = True
        self.assertEqual(state["seen"], [], "Expected no value field")
        self.assertEqual(state["rejected"], [], "Expected no modal window")
        self.assertIsNone(QtGui.QApplication.activePopupWidget())

    # Reading the result ----------------------------------------------------------------------

    def constraints_of(self, kind):
        return [c for c in self.sketch.Constraints if c.Type == kind]

    def assert_point(self, actual, x, y, tolerance=1e-7):
        self.assertLess(
            (actual - V(x, y, 0)).Length,
            tolerance,
            f"Expected ({x}, {y}), got {actual}",
        )

    def line_end(self):
        self.doc.recompute()
        return self.sketch.Geometry[0].EndPoint

    def expressions(self):
        return dict(self.sketch.ExpressionEngine)

    def assert_one_undo_step(self):
        self.assertFalse(self.doc.HasPendingTransaction, "Expected no transaction left open")
        self.assertEqual(self.doc.UndoCount, self.undo_start + 1, "Expected one undo step")

    def place_distance(self, steps, allowed_modal=None):
        """Line 0 anchored at the origin, then Distance on it with the given answers."""
        self.add_line()
        self.start_edit()
        state = self.answer_fields(steps, allowed_modal=allowed_modal)
        self.run_with_selection(["Edge1"], "Sketcher_ConstrainDistance")
        return state

    # D1-D8: the individual tools ---------------------------------------------------------------

    def test_d1_enter_applies_the_typed_value(self):
        """D1: typing 25 and Enter sets the new Distance to 25 and moves the free end to
        (25, 0). The placement is one undo step; undo removes the constraint and the end goes
        back to (10, 0)."""
        state = self.place_distance([{"text": "25", "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)

        distances = self.constraints_of("Distance")
        self.assertEqual(len(distances), 1)
        self.assertTrue(distances[0].Driving)
        self.assertAlmostEqual(distances[0].Value, 25.0, places=9)
        self.assert_point(self.line_end(), 25, 0)
        self.assert_one_undo_step()

        self.doc.undo()
        self.assertEqual(self.constraints_of("Distance"), [])
        self.assert_point(self.line_end(), 10, 0)

    def test_d2_escape_keeps_the_measured_value(self):
        """D2: Esc keeps the new Distance at its measured 10 (the dialog deleted it)."""
        state = self.place_distance([{"text": "25", "key": QtCore.Qt.Key_Escape}])
        self.wait_answered(state, 1)

        distances = self.constraints_of("Distance")
        self.assertEqual(len(distances), 1)
        self.assertAlmostEqual(distances[0].Value, 10.0, places=9)
        self.assert_point(self.line_end(), 10, 0)
        self.assert_one_undo_step()

    def test_d3_field_opens_at_the_label(self):
        """D3: the field is centred on the label's text. For the horizontal Distance from
        (0, 0) to (10, 0), with label distance d and label position p, the text centre is at
        (5 + p, d) in the sketch, which is inside the view."""
        expected = {}

        def measure(popup, record):
            distance = self.constraints_of("Distance")[0]
            point = self.screen_point(5 + distance.LabelPosition, distance.LabelDistance)
            expected["inside"] = self.viewport.rect().contains(point)
            expected["centre"] = self.viewport.mapToGlobal(point)

        state = self.place_distance([{"before": measure, "key": QtCore.Qt.Key_Escape}])
        self.wait_answered(state, 1)

        self.assertTrue(expected["inside"], "Expected the label inside the view")
        centre = state["seen"][0]["centre"]
        offset = centre - expected["centre"]
        self.assertLessEqual(
            math.hypot(offset.x(), offset.y()),
            20,
            f"Expected the field at the label's text {expected['centre']}, got {centre}",
        )

    def test_d4_alias_stays_linked(self):
        """D4: typing a spreadsheet alias links the Distance to the cell: the end goes to the
        cell's 40 mm, the expression engine holds the alias, and a new cell value of 55 mm moves
        the end to (55, 0) at the next recompute."""
        sheet = self.add_sheet("40 mm")
        state = self.place_distance([{"text": "Sheet.width", "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)

        self.assert_point(self.line_end(), 40, 0)
        self.assertIn("width", " ".join(self.expressions().values()))
        self.assert_one_undo_step()

        sheet.set("B1", "55 mm")
        self.doc.recompute()
        self.assert_point(self.line_end(), 55, 0)

    def test_d4_unitless_alias_stays_linked(self):
        """D4 with a unitless cell: 40 is read as 40 mm."""
        sheet = self.add_sheet("40")
        state = self.place_distance([{"text": "Sheet.width", "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)

        self.assert_point(self.line_end(), 40, 0)
        self.assertIn("width", " ".join(self.expressions().values()))

        sheet.set("B1", "55")
        self.doc.recompute()
        self.assert_point(self.line_end(), 55, 0)

    def test_d5_arithmetic_is_a_value(self):
        """D5: 10+5 sets 15, with no expression."""
        state = self.place_distance([{"text": "10+5", "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)

        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 15.0, places=9)
        self.assertEqual(self.expressions(), {})
        self.assert_point(self.line_end(), 15, 0)

    def test_d6_alias_letters_are_not_shortcuts(self):
        """D6: an alias spelled with letters that start Sketcher shortcuts (g, l, ...), typed
        through the window as a user's keys go, stays in the field: the Distance is linked as
        in D4, and nothing else ran (same geometry, still in edit)."""
        self.add_sheet("40 mm", alias="glen", name="sh")
        state = self.place_distance(
            [{"text": "sh.glen", "key": QtCore.Qt.Key_Return, "window": True}]
        )
        self.wait_answered(state, 1)

        self.assertEqual(state["seen"][0]["open_after"], False)
        self.assertEqual(self.sketch.GeometryCount, 1)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit())
        self.assert_point(self.line_end(), 40, 0)
        self.assertIn("glen", " ".join(self.expressions().values()))

    def test_d7_invalid_value_keeps_the_field_open(self):
        """D7: 0 is no distance: Enter keeps the field open with the reason in its tooltip,
        and the Distance stays 10. Then 5 and Enter sets 5."""
        state = self.place_distance(
            [
                {"text": "0", "key": QtCore.Qt.Key_Return},
                {"text": "5", "key": QtCore.Qt.Key_Return},
            ]
        )
        self.wait_answered(state, 2)

        first, second = state["seen"]
        self.assertTrue(first["open_after"], "Expected the field to stay open after 0")
        self.assertIn("zero", first["tooltip"].lower())
        self.assertEqual(first["popup"], second["popup"], "Expected the same field")
        self.assertFalse(second["open_after"])
        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 5.0, places=9)
        self.assert_point(self.line_end(), 5, 0)
        self.assert_one_undo_step()

    def test_d8_reference_dimension_gets_no_field(self):
        """D8: a Distance on a blocked line is a Reference: no field, value 10, one step."""
        self.add_line(blocked=True)
        self.start_edit()
        state = self.answer_fields([{"key": QtCore.Qt.Key_Escape}], timeout_ms=1000)
        self.run_with_selection(["Edge1"], "Sketcher_ConstrainDistance")
        self.assert_no_field(state)

        distances = self.constraints_of("Distance")
        self.assertEqual(len(distances), 1)
        self.assertFalse(distances[0].Driving)
        self.assertAlmostEqual(distances[0].Value, 10.0, places=9)
        self.assert_one_undo_step()

    # D9-D11: the Dimension tool -----------------------------------------------------------------

    def place_lock(self, steps, arm=None):
        """Point (2, 1); the Dimension tool on it in lock mode (M; Ctrl+M under the fork's keymap,
        where M is the trim tool), finished by a click in empty space. The fields are answered
        with steps, or by arm() if given. Returns the answering state."""
        self.sketch.addGeometry(Part.Point(V(2, 1, 0)), False)
        self.doc.recompute()
        self.start_edit()

        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Vertex1")
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(150)

        empty = self.screen_point(8, 9)
        self.move(self.viewport, empty)
        onshape = (
            FreeCAD.ParamGet("User parameter:BaseApp/Preferences/General").GetString(
                "Keymap", "Onshape"
            )
            != "FreeCAD"
        )
        if onshape:
            self.key_click(self.viewport, QtCore.Qt.Key_M, "\r", QtCore.Qt.ControlModifier)
        else:
            self.key_click(self.viewport, QtCore.Qt.Key_M, "m")
        self.assertTrue(
            self.wait_until(
                lambda: len(self.constraints_of("DistanceX")) == 1
                and len(self.constraints_of("DistanceY")) == 1,
                2000,
            ),
            f"Expected (Ctrl+)M to switch the tool to a lock, got "
            f"{[c.Type for c in self.sketch.Constraints]}",
        )

        state = arm() if arm else self.answer_fields(steps)
        self.move(self.viewport, empty)
        self.click(self.viewport, empty)
        return state

    def point(self):
        self.doc.recompute()
        return self.sketch.getPoint(0, 1)

    def test_d9_lock_tab_moves_to_the_second_field(self):
        """D9: 3, Tab, 4, Enter: DistanceX = 3 and DistanceY = 4, the point at (3, 4), in one
        undo step; undo restores (2, 1) with no constraints."""
        state = self.place_lock(
            [
                {"text": "3", "key": QtCore.Qt.Key_Tab},
                {"text": "4", "key": QtCore.Qt.Key_Return},
            ]
        )
        self.wait_answered(state, 2)

        self.assertAlmostEqual(self.constraints_of("DistanceX")[0].Value, 3.0, places=9)
        self.assertAlmostEqual(self.constraints_of("DistanceY")[0].Value, 4.0, places=9)
        self.assert_point(self.point(), 3, 4)
        self.assert_one_undo_step()

        self.doc.undo()
        self.assertEqual(len(self.sketch.Constraints), 0)
        self.assert_point(self.point(), 2, 1)

    def test_d10_lock_escape_keeps_the_rest_measured(self):
        """D10: 3, Tab, Esc: DistanceX = 3 and DistanceY keeps its measured 1."""
        state = self.place_lock(
            [
                {"text": "3", "key": QtCore.Qt.Key_Tab},
                {"key": QtCore.Qt.Key_Escape},
            ]
        )
        self.wait_answered(state, 2)

        self.assertAlmostEqual(self.constraints_of("DistanceX")[0].Value, 3.0, places=9)
        self.assertAlmostEqual(self.constraints_of("DistanceY")[0].Value, 1.0, places=9)
        self.assert_point(self.point(), 3, 1)
        self.assert_one_undo_step()

    def test_d9_plain_m_is_not_the_tools_under_the_fork_keymap(self):
        """D9, Onshape's keymap: the plain M reaching the Dimension tool leaves it alone. Its lock
        is Ctrl+M (place_lock); M is the trim tool's key, whose shortcut also takes this M."""
        self.set_param("User parameter:BaseApp/Preferences/General", "String", "Keymap", "Onshape")
        self.flush_gui(100)
        self.sketch.addGeometry(Part.Point(V(2, 1, 0)), False)
        self.doc.recompute()
        self.start_edit()

        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Vertex1")
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(150)
        self.move(self.viewport, self.screen_point(8, 9))

        def locked():
            return (
                len(self.constraints_of("DistanceX")) == 1
                and len(self.constraints_of("DistanceY")) == 1
            )

        # where the M went: to the trim tool's shortcut (a key sent to the viewport still fires
        # it), and not to the Dimension tool, which saw it first (with the gate open it locked)
        trims = []
        # the trim command's action, and the Curve Edition group button, which carries M too
        # when Trim is its default tool
        actions = [
            FreeCADGui.Command.get(name).getAction()[0]
            for name in ("Sketcher_Trimming", "Sketcher_CompCurveEdition")
        ]

        def onTrim(*args):
            trims.append(locked())

        for action in actions:
            action.triggered.connect(onTrim)
        try:
            self.key_click(self.viewport, QtCore.Qt.Key_M, "m")
            self.assertTrue(self.wait_until(lambda: trims, 2000), "M didn't start the trim tool")
        finally:
            for action in actions:
                action.triggered.disconnect(onTrim)
        # the tool's action and, when Trim is the default, the group button's both fire
        self.assertTrue(trims and not any(trims), "the plain M locked the dimension before the trim")
        self.assertFalse(self.wait_until(locked, 500), "the plain M switched the tool to a lock")

    def answer_dialogs(self, texts):
        """Fills in and accepts the modal datum dialog once per text, in order."""
        state = {"stop": False, "answered": [], "waited": 0}
        self.answerers.append(state)
        texts = list(texts)

        def fill():
            if state["stop"] or not texts:
                return
            dialog = QtGui.QApplication.activeModalWidget()
            spinbox = dialog.findChild(QtGui.QAbstractSpinBox, "labelEdit") if dialog else None
            if spinbox is not None and id(dialog) not in [a[0] for a in state["answered"]]:
                text = texts.pop(0)
                line_edit = spinbox.findChild(QtGui.QLineEdit)
                line_edit.selectAll()
                line_edit.insert(text)
                state["answered"].append((id(dialog), text))
                dialog.accept()
            else:
                state["waited"] += 50
                if state["waited"] > 6000:
                    return
            QtCore.QTimer.singleShot(50, fill)

        QtCore.QTimer.singleShot(50, fill)
        return state

    def test_d9_dialog_lock_is_one_step(self):
        """D9 with the dialog (DimensionValueInPlace off): both of the lock's values (3 and 3,
        so their order doesn't matter here; D9 checks it) land in the placement's one undo
        step: undo goes back to (2, 1), redo to (3, 3). The report that redo lost the second
        value didn't reproduce on the base (the order was reversed, which D9 checks); this
        stays as a regression test."""
        self.set_param(SKETCHER_PARAMS, "Bool", "DimensionValueInPlace", False)
        state = self.place_lock(None, arm=lambda: self.answer_dialogs(["3 mm", "3 mm"]))
        self.assertTrue(
            self.wait_until(lambda: len(state["answered"]) == 2, 6000),
            "Expected two dialogs",
        )
        self.flush_gui(100)

        self.assert_point(self.point(), 3, 3)
        self.assert_one_undo_step()

        self.doc.undo()
        self.assertEqual(len(self.sketch.Constraints), 0)
        self.assert_point(self.point(), 2, 1)

        self.doc.redo()
        values = sorted(c.Value for c in self.sketch.Constraints if c.Type.startswith("Distance"))
        self.assertEqual(len(values), 2)
        self.assertAlmostEqual(values[0], 3.0, places=9)
        self.assertAlmostEqual(values[1], 3.0, places=9)
        self.assert_point(self.point(), 3, 3)

    def test_d11_dimension_tool_radius(self):
        """D11: the Dimension tool on a circle of radius 5 (radius mode), 7 and Enter: r = 7."""
        self.sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 5), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 3, -1, 1))
        self.doc.recompute()
        self.start_edit()

        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Edge1")
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(150)
        self.assertEqual(len(self.constraints_of("Radius")), 1)

        state = self.answer_fields([{"text": "7", "key": QtCore.Qt.Key_Return}])
        empty = self.screen_point(12, 12)
        self.move(self.viewport, empty)
        self.click(self.viewport, empty)
        self.wait_answered(state, 1)

        self.doc.recompute()
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 7.0, places=7)
        self.assert_one_undo_step()

    def test_d65_typed_digits_are_all_kept(self):
        """12345.6789 has nine digits; the value was written with eight, 12345.679"""
        state = self.place_distance([{"text": "12345.6789", "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)
        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 12345.6789, places=9)

    def test_d66_the_dimension_tool_keeps_the_drawn_length(self):
        """The Dimension tool on a line 12.3456789 long, Enter on the shown value: neither the new
        dimension nor the Enter rounds the length to eight digits (12.345679)"""
        length = 12.3456789
        self.add_line(end=V(length, 0, 0))
        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Edge1")
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(150)
        state = self.answer_fields([{"key": QtCore.Qt.Key_Return}])
        empty = self.screen_point(5, 12)
        self.move(self.viewport, empty)
        self.click(self.viewport, empty)
        self.wait_answered(state, 1)
        values = [c.Value for c in self.sketch.Constraints if c.Type in ("Distance", "DistanceX")]
        self.assertEqual(len(values), 1)
        self.assertAlmostEqual(values[0], length, places=10)
        self.assertAlmostEqual(self.line_end().x, length, places=10)

    def place_gap(self, steps, *setup, first="Edge1"):
        """Line 0 from (0, 0) to (10, 0), line 1 from (1, 5) to (9, 5), the constraints of setup,
        then the Dimension tool on first and line 1, in that order, placed and answered"""
        self.add_line(anchored=False)
        self.sketch.addGeometry(Part.LineSegment(V(1, 5, 0), V(9, 5, 0)), False)
        for constraint in setup:
            self.sketch.addConstraint(constraint)
        self.doc.recompute()
        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        for sub in (first, "Edge2"):
            FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, sub)
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(150)
        state = self.answer_fields(steps)
        empty = self.screen_point(5, 12)
        self.move(self.viewport, empty)
        self.click(self.viewport, empty)
        return state

    def assert_lines(self, *ends):
        for line, (start, end) in zip(self.sketch.Geometry, ends, strict=True):
            self.assert_point(line.StartPoint, *start)
            self.assert_point(line.EndPoint, *end)

    def test_d67_a_gap_between_two_lines_keeps_them_parallel(self):
        """8 typed for the 5 between two free level lines: the line picked first stays, the other
        moves up as a whole. The tool stores a Parallel with the distance, in the same undo step.
        Deleting the dimension leaves the Parallel"""
        state = self.place_gap([{"text": "8", "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)
        self.assertEqual([c.Type for c in self.sketch.Constraints], ["Parallel", "Distance"])
        self.assertTrue(self.sketch.Constraints[1].Driving)
        self.assert_lines(((0, 0), (10, 0)), ((1, 8), (9, 8)))
        self.assert_one_undo_step()

        self.doc.undo()
        self.assertEqual(self.sketch.ConstraintCount, 0)
        self.assert_lines(((0, 0), (10, 0)), ((1, 5), (9, 5)))
        self.doc.redo()
        self.sketch.delConstraint(1)
        self.assertEqual([c.Type for c in self.sketch.Constraints], ["Parallel"])

    def test_d68_no_second_parallel_where_one_is_implied(self):
        """Two Horizontal lines, two lines with a Parallel, and a line whose other end has the same
        distance already: the tool adds the distance alone"""
        C = Sketcher.Constraint
        for name, setup in (
            ("horizontal", (C("Horizontal", 0), C("Horizontal", 1))),
            ("parallel", (C("Parallel", 1, 0),)),
            ("far end", (C("Distance", 1, 2, 0, 5.0),)),
        ):
            with self.subTest(name):
                self.sketch.deleteAllGeometry()
                try:
                    state = self.place_gap([{"key": QtCore.Qt.Key_Return}], *setup)
                    self.wait_answered(state, 1)
                    self.assertEqual(
                        [c.Type for c in self.sketch.Constraints],
                        [c.Type for c in setup] + ["Distance"],
                    )
                    self.assertEqual(list(self.sketch.RedundantConstraints), [])
                finally:
                    FreeCADGui.ActiveDocument.resetEdit()
                    self.flush_gui(100)

    def test_d69_a_gap_that_is_known_already_stores_no_parallel(self):
        """Line 0 fully defined and line 1's start fixed, line 1 free to turn: the gap is given, so the
        dimension is a driven one and must not take the turn away"""
        C = Sketcher.Constraint
        state = self.place_gap(
            [{"key": QtCore.Qt.Key_Return}],
            C("Coincident", 0, 1, -1, 1),
            C("Horizontal", 0),
            C("Distance", 0, 10.0),
            C("DistanceX", -1, 1, 1, 1, 1.0),
            C("DistanceY", -1, 1, 1, 1, 5.0),
        )
        self.assert_no_field(state)
        self.assertEqual(self.constraints_of("Parallel"), [])
        self.assertEqual([c.Driving for c in self.constraints_of("Distance")], [True, False])
        self.sketch.solve()
        self.assertEqual(self.sketch.DoF, 2)

    def test_d70_a_gap_to_a_line_that_cannot_move(self):
        """The first line blocked, or the horizontal axis picked in its place: the other line moves
        up as a whole for the 8 typed, and is level still"""
        for name, first, setup in (
            ("blocked", "Edge1", (Sketcher.Constraint("Block", 0),)),
            ("axis", "H_Axis", ()),
        ):
            with self.subTest(name):
                self.sketch.deleteAllGeometry()
                try:
                    state = self.place_gap(
                        [{"text": "8", "key": QtCore.Qt.Key_Return}], *setup, first=first
                    )
                    self.wait_answered(state, 1)
                    self.assertEqual(len(self.constraints_of("Parallel")), 1)
                    self.assert_lines(((0, 0), (10, 0)), ((1, 8), (9, 8)))
                finally:
                    FreeCADGui.ActiveDocument.resetEdit()
                    self.flush_gui(100)

    # D12: angle --------------------------------------------------------------------------------

    def test_d12_angle(self):
        """D12: lines from (0, 0) along 0 deg (blocked) and 30 deg; Angle, 45 and Enter: the
        second line's direction is at 45 deg."""
        sketch = self.sketch
        cos30, sin30 = math.cos(math.radians(30)), math.sin(math.radians(30))
        sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10 * cos30, 10 * sin30, 0)), False)
        sketch.addConstraint(Sketcher.Constraint("Block", 0))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, 1, 1))
        self.doc.recompute()
        self.start_edit()

        state = self.answer_fields([{"text": "45", "key": QtCore.Qt.Key_Return}])
        self.run_with_selection(["Edge1", "Edge2"], "Sketcher_ConstrainAngle")
        self.wait_answered(state, 1)

        self.doc.recompute()
        line = self.sketch.Geometry[1]
        direction = line.EndPoint - line.StartPoint
        self.assertAlmostEqual(math.atan2(direction.y, direction.x), math.radians(45), places=9)
        self.assert_one_undo_step()

    def place_crossing_angle(self, value, *, in_place=True):
        """Line 0 along x, line 1 at 3-4-5 with its start 5 and its end 10 from their crossing,
        the origin; the Angle tool on both, answered with this value."""
        self.set_param(SKETCHER_PARAMS, "Bool", "DimensionValueInPlace", in_place)
        self.sketch.addGeometry(Part.LineSegment(V(2, 0, 0), V(12, 0, 0)), False)
        self.sketch.addGeometry(Part.LineSegment(V(3, 4, 0), V(6, 8, 0)), False)
        self.doc.recompute()
        self.start_edit()
        if in_place:
            state = self.answer_fields([{"text": value, "key": QtCore.Qt.Key_Return}])
        else:
            state = self.answer_dialogs([value])
        self.run_with_selection(["Edge1", "Edge2"], "Sketcher_ConstrainAngle")
        if in_place:
            self.wait_answered(state, 1)
        else:
            self.assertTrue(self.wait_until(lambda: state["answered"], 6000), "Expected the dialog")

    def assert_turned_about_the_origin(self, degrees):
        cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
        older, later = self.sketch.Geometry[:2]
        self.assert_point(older.StartPoint, 2, 0)
        self.assert_point(older.EndPoint, 12, 0)
        self.assert_point(later.StartPoint, 5 * cos, 5 * sin, 1e-6)
        self.assert_point(later.EndPoint, 10 * cos, 10 * sin, 1e-6)

    def test_d61_first_angle_turns_the_later_line_about_the_crossing(self):
        """D61 (ops#1455, Onshape fact SF-B9): the first value typed for a new Angle turns the
        later line about the crossing, its length kept; the value typed when it is edited is solved
        as a script's setDatum is."""
        self.place_crossing_angle("30")
        self.assert_turned_about_the_origin(30)
        self.assert_one_undo_step()

        script = self.doc.addObject("Sketcher::SketchObject", "Script")
        for line in self.sketch.Geometry:
            script.addGeometry(line, False)
        script.addConstraint(self.sketch.Constraints[0])
        script.setDatum(0, math.radians(70))
        self.edit_from_list(0, "70 deg", accept=True)
        self.assertAlmostEqual(self.sketch.Constraints[0].Value, math.radians(70), places=9)
        for edited, expected in zip(self.sketch.Geometry, script.Geometry):
            for end in ("StartPoint", "EndPoint"):
                point = getattr(expected, end)
                self.assert_point(getattr(edited, end), point.x, point.y, 1e-6)

    def test_d62_first_angle_typed_as_an_alias_turns_the_later_line(self):
        """D62: as D61, with a spreadsheet alias typed as the first value; it stays linked."""
        self.add_sheet("30 deg", alias="turn")
        self.place_crossing_angle("Sheet.turn")
        self.assert_turned_about_the_origin(30)
        self.assertIn("turn", " ".join(self.expressions().values()))
        self.doc.recompute()
        self.assert_turned_about_the_origin(30)

    def test_d63_first_angle_in_the_dialog_turns_the_later_line(self):
        """D63: as D61, with the value typed in the dialog."""
        self.place_crossing_angle("30 deg", in_place=False)
        self.assert_turned_about_the_origin(30)
        self.assert_one_undo_step()

    def test_d64_failed_link_then_escape_leaves_the_later_line_as_drawn(self):
        """D64: as D18, with an Angle: its first value, 30 degrees from a cell that reads this
        sketch, has turned the line when the link fails. Esc keeps the line as it was drawn."""
        sketch = self.sketch
        sketch.addGeometry(Part.LineSegment(V(2, 0, 0), V(12, 0, 0)), False)
        sketch.addGeometry(Part.LineSegment(V(3, 4, 0), V(6, 8, 0)), False)
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        sketch.renameConstraint(0, "a")
        self.doc.recompute()
        sheet = self.add_sheet("=Sketch.Constraints.a / 1 mm * 3 deg", alias="turn")
        self.assertAlmostEqual(sheet.turn.Value, 30.0)
        self.start_edit()
        state = self.answer_fields(
            [
                {"text": "Sheet.turn", "key": QtCore.Qt.Key_Return},
                {"key": QtCore.Qt.Key_Escape},
            ]
        )
        self.run_with_selection(["Edge1", "Edge2"], "Sketcher_ConstrainAngle")
        self.wait_answered(state, 2)
        self.assertTrue(state["seen"][0]["open_after"], "Expected the link to fail")
        self.assertAlmostEqual(self.sketch.Constraints[-1].Value, math.atan2(4, 3), places=7)
        self.assert_turned_about_the_origin(math.degrees(math.atan2(4, 3)))

    # D13-D16 -----------------------------------------------------------------------------------

    def test_d13_double_click_edits_in_place(self):
        """D13: a double-click on the label of a Distance of 25 opens the field there; 30 and
        Enter set 30 in one "Modify sketch constraints" step."""
        self.add_line(end=V(25, 0, 0))
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 25.0))
        self.doc.recompute()
        self.start_edit()

        # Double-click edits the preselected constraint: look around the label's text centre
        # for a point that preselects the Distance, as TestConstraintPreselectionGui does.
        import SketcherGui

        distance = self.sketch.Constraints[2]
        centre = self.view.getPointOnViewport(
            V(12.5 + distance.LabelPosition, distance.LabelDistance, 0)
        )
        label = None
        for radius in range(0, 41, 2):
            for dy in range(-radius, radius + 1, 2):
                for dx in range(-radius, radius + 1, 2):
                    if max(abs(dx), abs(dy)) != radius:
                        continue
                    coin = (int(centre[0]) + dx, int(centre[1]) + dy)
                    info = SketcherGui.getActiveSketchPreselection(coin)
                    if info and "Constraint3" in (info.get("SubElementNames") or []):
                        label = self.viewport_to_qpoint(self.view, self.viewport, coin)
                        break
                if label is not None:
                    break
            if label is not None:
                break
        if label is None:
            # Off screen the label has no pick area: SoDatumLabel sizes it when it is first
            # rendered (drawImage), and the off-screen view never renders.
            self.skipTest("The datum label isn't pickable here (off screen, never rendered)")
        self.move(self.viewport, label)
        presel = FreeCADGui.Selection.getPreselection()
        self.assertEqual(list(presel.SubElementNames), ["Constraint3"])

        state = self.answer_fields([{"text": "30", "key": QtCore.Qt.Key_Return}])
        self.click(self.viewport, label)
        self.click(self.viewport, label)
        self.wait_answered(state, 1)

        self.assertAlmostEqual(self.sketch.Constraints[2].Value, 30.0, places=9)
        self.assert_point(self.line_end(), 30, 0)
        self.assert_one_undo_step()
        self.assertEqual(self.doc.UndoNames[0], "Modify sketch constraints")

    def test_d14_dialog_when_in_place_is_off(self):
        """D14: with DimensionValueInPlace off, the modal dialog opens, not the field."""
        self.set_param(SKETCHER_PARAMS, "Bool", "DimensionValueInPlace", False)
        self.add_line()
        self.start_edit()

        seen = {"dialog": False}

        def fill():
            dialog = QtGui.QApplication.activeModalWidget()
            spinbox = dialog.findChild(QtGui.QAbstractSpinBox, "labelEdit") if dialog else None
            if spinbox is None:
                QtCore.QTimer.singleShot(50, fill)
                return
            seen["dialog"] = True
            seen["popup"] = QtGui.QApplication.activePopupWidget()
            line_edit = spinbox.findChild(QtGui.QLineEdit)
            line_edit.selectAll()
            line_edit.insert("20 mm")
            dialog.accept()

        QtCore.QTimer.singleShot(50, fill)
        self.run_with_selection(["Edge1"], "Sketcher_ConstrainDistance")
        self.assertTrue(self.wait_until(lambda: seen["dialog"], 3000), "Expected the dialog")
        self.assertIsNone(seen["popup"])
        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 20.0, places=9)
        self.assert_one_undo_step()

    def test_d15_no_editor_when_asking_is_off(self):
        """D15: with ShowDialogOnDistanceConstraint off, no editor: the measured 10 stays."""
        self.set_param(SKETCHER_PARAMS, "Bool", "ShowDialogOnDistanceConstraint", False)
        state = self.place_distance([{"key": QtCore.Qt.Key_Escape}])
        self.assert_no_field(state)

        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 10.0, places=9)
        self.assert_one_undo_step()

    def test_d16_conflicting_sketch_commits(self):
        """D16: in a sketch with a conflict (two DistanceX on one line, 10 and 12), a new
        Distance gets no field and its transaction is closed: one undo step."""
        sketch = self.sketch
        sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(10, 0, 0)), False)
        sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 10.0))
        sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 12.0))
        self.doc.recompute()
        self.start_edit()

        state = self.answer_fields([{"key": QtCore.Qt.Key_Escape}], timeout_ms=1000)
        self.run_with_selection(["Edge1"], "Sketcher_ConstrainDistance")
        self.assert_no_field(state)

        self.assertEqual(len(self.constraints_of("Distance")), 1)
        self.assert_one_undo_step()

    # D17-D19: the review of fork PR 139 --------------------------------------------------------

    def add_triangle(self):
        """Right triangle (0, 0), (4, 0), (0, 3): line 0 (4 long, horizontal from the origin),
        line 1 (from (4, 0) to (0, 3), the hypotenuse, 5 long), line 2 (3 long, back down to
        the origin), closed by coincidences; the legs fixed at 4 and 3. The hypotenuse can take
        any length from 1 to 7 by turning the right angle, never 100."""
        sketch = self.sketch
        sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(4, 0, 0)), False)
        sketch.addGeometry(Part.LineSegment(V(4, 0, 0), V(0, 3, 0)), False)
        sketch.addGeometry(Part.LineSegment(V(0, 3, 0), V(0, 0, 0)), False)
        sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
        sketch.addConstraint(Sketcher.Constraint("Horizontal", 0))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        sketch.addConstraint(Sketcher.Constraint("Coincident", 2, 2, 0, 1))
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 4.0))
        sketch.addConstraint(Sketcher.Constraint("Distance", 2, 3.0))
        self.doc.recompute()

    def test_d17_an_impossible_value_is_kept_and_named(self):
        """D17: on the triangle's hypotenuse, 100 can't be solved (the legs allow 1 to 7). As in
        Onshape (SK8b, PL1d) the value is kept: the field closes, the Distance holds 100, the
        triangle stays as drawn (the hypotenuse 5 long), the new Distance is named in the
        conflict and the sketch warns. One undo step. (Before the conflict was solved around,
        the field stayed open for a retry.)"""
        self.add_triangle()
        self.start_edit()
        state = self.answer_fields([{"text": "100", "key": QtCore.Qt.Key_Return}])
        self.run_with_selection(["Edge2"], "Sketcher_ConstrainDistance")
        self.wait_answered(state, 1)

        self.assertFalse(state["seen"][0]["open_after"], "Expected the field to close on 100")
        new = self.sketch.Constraints[-1]
        self.assertEqual(new.Type, "Distance")
        self.assertAlmostEqual(new.Value, 100.0, places=9)
        self.doc.recompute()
        self.assertIn(len(self.sketch.Constraints), self.sketch.ConflictingConstraints)
        self.assertAlmostEqual(self.sketch.Geometry[1].length(), 5.0, places=7)
        self.assertAlmostEqual(self.sketch.Geometry[0].length(), 4.0, places=7)
        self.assertAlmostEqual(self.sketch.Geometry[2].length(), 3.0, places=7)
        self.assert_one_undo_step()

    def test_d18_failed_link_then_escape_keeps_the_measured_value(self):
        """D18: the cell Sheet.width reads the sketch's Distance "a" (10); linking a new
        Distance to it would make the sketch depend on itself, so the link fails and the field
        stays open. Esc then keeps the new Distance at its measured 7, with no expression
        (the cell's 10 was applied before the link failed)."""
        sketch = self.sketch
        self.add_line()  # line 0, (0, 0) to (10, 0)
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        sketch.renameConstraint(len(sketch.Constraints) - 1, "a")
        sketch.addGeometry(Part.LineSegment(V(0, 0, 0), V(0, 7, 0)), False)
        sketch.addConstraint(Sketcher.Constraint("Coincident", 1, 1, -1, 1))
        sketch.addConstraint(Sketcher.Constraint("Vertical", 1))
        self.doc.recompute()
        sheet = self.add_sheet("=Sketch.Constraints.a")
        self.assertAlmostEqual(sheet.width.Value, 10.0)

        self.start_edit()
        state = self.answer_fields(
            [
                {"text": "Sheet.width", "key": QtCore.Qt.Key_Return},
                {"key": QtCore.Qt.Key_Escape},
            ]
        )
        self.run_with_selection(["Edge2"], "Sketcher_ConstrainDistance")
        self.wait_answered(state, 2)

        first, second = state["seen"]
        self.assertTrue(first["open_after"], "Expected the cyclic link to keep the field open")
        self.assertFalse(second["open_after"])
        new = self.sketch.Constraints[-1]
        self.assertEqual(new.Type, "Distance")
        self.assertAlmostEqual(new.Value, 7.0, places=9)
        self.doc.recompute()
        self.assertAlmostEqual(self.sketch.Geometry[1].length(), 7.0, places=7)
        self.assertNotIn("width", " ".join(self.expressions().values()))
        self.assert_one_undo_step()

    def origin_marker_is_hollow(self):
        """The origin marker is hollow while a drawing tool is active (TestOnViewParameterGui)."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setName("OriginPointSet")
        search.setSearchingAll(True)
        search.apply(self.view.getViewer().getSoRenderManager().getSceneGraph())
        path = search.getPath()
        self.assertIsNotNone(path, "Expected the origin marker in the scene graph")
        index = path.getTail().markerIndex.getValues()[0]
        sizes = (5, 7, 9, 11, 13, 15, 20, 25, 30)
        return index in {FreeCADGui.getMarkerIndex("CIRCLE_LINE", size) for size in sizes}

    def test_d19_escape_keeps_the_dimension_tool_in_continuous_mode(self):
        """D19: with ContinuousCreationMode on, Esc in the field keeps the measured value and
        the Dimension tool stays active (the next Esc leaves it). The key's press and release
        go where Qt sends them: to the field while it's open, else to the 3D view, where the
        tools quit on Esc's release. The release comes a moment later, as a user's does: after
        the field's own event loop has ended."""
        self.set_param(SKETCHER_PARAMS, "Bool", "ContinuousCreationMode", True)
        self.add_line()
        self.start_edit()

        def escape(popup, edit):
            def key_event(kind):
                return QtGui.QKeyEvent(kind, QtCore.Qt.Key_Escape, QtCore.Qt.NoModifier)

            def release():
                open_now = QtGui.QApplication.activePopupWidget() is popup
                target = edit if open_now else self.viewport
                QtGui.QApplication.sendEvent(target, key_event(QtCore.QEvent.KeyRelease))

            QtGui.QApplication.sendEvent(edit, key_event(QtCore.QEvent.KeyPress))
            QtCore.QTimer.singleShot(100, release)

        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "Edge1")
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(150)
        self.assertTrue(self.origin_marker_is_hollow(), "Expected the Dimension tool active")

        state = self.answer_fields([{"text": "25", "act": escape}])
        empty = self.screen_point(8, 9)
        self.move(self.viewport, empty)
        self.click(self.viewport, empty)
        self.wait_answered(state, 1)
        self.assertTrue(
            self.wait_until(lambda: QtGui.QApplication.activePopupWidget() is None, 2000),
            "Expected Esc to close the field",
        )
        self.flush_gui(300)

        new = self.sketch.Constraints[-1]
        self.assertIn(new.Type, ("Distance", "DistanceX"))
        self.assertAlmostEqual(new.Value, 10.0, places=9)
        self.assertTrue(
            self.origin_marker_is_hollow(), "Expected the Dimension tool to stay active after Esc"
        )

    # D20: the dialog's OK after a Reference toggle (ops#172) -----------------------------------

    def test_d20_dialog_reference_toggled_then_diameter(self):
        """D20 (ops#172): in the dialog for a new Radius of 5, Reference on and off again,
        Diameter chosen and 14 typed: OK gives one driving Diameter of 14, the circle's radius
        is 7, in one undo step. Each Reference toggle replaces the constraint objects
        (setDriving); OK used to change the type through the old, deleted object, so the
        sketch kept a Radius and set it to 14."""
        self.set_param(SKETCHER_PARAMS, "Bool", "DimensionValueInPlace", False)
        self.sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 5), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 3, -1, 1))
        self.doc.recompute()
        self.start_edit()

        seen = {"dialog": False, "tries": 0, "error": None}

        def fill():
            # ops#204: bounded (5 s), and the dialog is closed whatever happens here: it is
            # modal, so an exception left open would hang the run until its time limit
            seen["tries"] += 1
            dialog = QtGui.QApplication.activeModalWidget()
            spinbox = dialog.findChild(QtGui.QAbstractSpinBox, "labelEdit") if dialog else None
            if spinbox is None:
                if seen["tries"] < 100:
                    QtCore.QTimer.singleShot(50, fill)
                elif dialog:
                    # ops#223: another modal (an error box) would stay open: close it
                    seen["error"] = f"a modal without the value field: {dialog.objectName()}"
                    dialog.reject()
                return
            seen["dialog"] = True
            try:
                reference = dialog.findChild(QtGui.QCheckBox, "cbDriving")
                reference.setChecked(True)
                seen["reference"] = not self.sketch.Constraints[-1].Driving
                reference.setChecked(False)
                dialog.findChild(QtGui.QRadioButton, "rbDiameter").setChecked(True)
                line_edit = spinbox.findChild(QtGui.QLineEdit)
                line_edit.selectAll()
                line_edit.insert("14 mm")
                dialog.accept()
            except Exception as error:
                seen["error"] = repr(error)
            finally:
                if dialog.isVisible():
                    dialog.reject()

        QtCore.QTimer.singleShot(50, fill)
        self.run_with_selection(["Edge1"], "Sketcher_ConstrainRadius")
        self.assertTrue(self.wait_until(lambda: seen["dialog"], 3000), "Expected the dialog")
        self.assertIsNone(seen["error"], "Filling the dialog failed")
        self.assertTrue(seen["reference"], "Expected the toggle to make the Radius a reference")

        self.assertEqual(self.constraints_of("Radius"), [])
        diameters = self.constraints_of("Diameter")
        self.assertEqual(len(diameters), 1)
        self.assertTrue(diameters[0].Driving)
        self.assertAlmostEqual(diameters[0].Value, 14.0, places=9)
        self.doc.recompute()
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 7.0, places=7)
        self.assert_one_undo_step()

    # D21-D23: the review of fork PR 139, the gaps (ops#175) ------------------------------------

    def click_outside(self, popup, edit):
        """A click outside the field, as a user's: the open popup gets the mouse press."""
        QTest.mouseClick(
            popup, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, QtCore.QPoint(-20, -20)
        )

    def test_d21_click_outside_applies(self):
        """D21: 25 typed, then a click outside the field: the Distance is 25 and the free end
        at (25, 0), in one undo step."""
        state = self.place_distance([{"text": "25", "act": self.click_outside}])
        self.wait_answered(state, 1)

        self.assertFalse(state["seen"][0]["open_after"], "Expected the click to close the field")
        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 25.0, places=9)
        self.assert_point(self.line_end(), 25, 0)
        self.assert_one_undo_step()

    def test_d22_click_outside_keeps_the_measured_value_on_invalid_input(self):
        """D22: 0 (no distance) typed, then a click outside: the field closes and the Distance
        keeps its measured 10, in one undo step."""
        state = self.place_distance([{"text": "0", "act": self.click_outside}])
        self.wait_answered(state, 1)

        self.assertFalse(state["seen"][0]["open_after"], "Expected the click to close the field")
        distances = self.constraints_of("Distance")
        self.assertEqual(len(distances), 1)
        self.assertAlmostEqual(distances[0].Value, 10.0, places=9)
        self.assert_point(self.line_end(), 10, 0)
        self.assert_one_undo_step()

    def test_d23_lock_shift_tab_goes_back(self):
        """D23: the lock's fields: 3, Tab; 4, Shift+Tab back to the first field, which shows
        the applied 3; 5, Tab; the second field shows the applied 4; Enter. DistanceX = 5 and
        DistanceY = 4, the point at (5, 4), in one undo step."""
        state = self.place_lock(
            [
                {"text": "3", "key": QtCore.Qt.Key_Tab},
                {
                    "text": "4",
                    "key": QtCore.Qt.Key_Backtab,
                    "modifier": QtCore.Qt.ShiftModifier,
                },
                {"text": "5", "key": QtCore.Qt.Key_Tab},
                {"key": QtCore.Qt.Key_Return},
            ]
        )
        self.wait_answered(state, 4)

        self.assertTrue(state["seen"][2]["text_before"].startswith("3"), state["seen"][2])
        self.assertTrue(state["seen"][3]["text_before"].startswith("4"), state["seen"][3])
        self.assertAlmostEqual(self.constraints_of("DistanceX")[0].Value, 5.0, places=9)
        self.assertAlmostEqual(self.constraints_of("DistanceY")[0].Value, 4.0, places=9)
        self.assert_point(self.point(), 5, 4)
        self.assert_one_undo_step()

    def formula_editor(self):
        """The formula editor (DlgExpressionInput) on screen, or None."""
        for widget in QtGui.QApplication.topLevelWidgets():
            if widget.objectName() == "DlgExpressionInput" and widget.isVisible():
                return widget
        return None

    def answer_formula_editor(self, formula, text="Sheet.width", button="accept"):
        """Answers the formula editor when it opens: types `text` (None types nothing), then
        presses `button` ("accept" for OK, "reject" for Cancel and Esc, "reset" for Reset).
        `formula` records "opened" and "field_open". An editor that is on screen but never
        becomes modal is rejected after a while, so a failure can't leave it blocking the run."""
        formula["waited"] = formula.get("waited", 0)

        def poll():
            dialog = self.formula_editor()
            if dialog is None or QtGui.QApplication.activeModalWidget() is not dialog:
                formula["waited"] += 20
                if formula["waited"] < 6000:
                    QtCore.QTimer.singleShot(20, poll)
                elif dialog is not None:
                    dialog.reject()
                return
            formula["opened"] = True
            formula["field_open"] = QtGui.QApplication.activePopupWidget() is not None
            if text is not None:
                dialog.findChild(QtGui.QPlainTextEdit, "expression").setPlainText(text)
                self.pump(100)
            if button == "accept":
                dialog.accept()
            elif button == "reject":
                dialog.reject()
            else:
                box = dialog.findChild(QtGui.QDialogButtonBox, "buttonBox")
                box.button(QtGui.QDialogButtonBox.Reset).click()

        QtCore.QTimer.singleShot(20, poll)

    def type_equals(self, formula, **options):
        """A step's "act": = typed through the window, as a user's key, with the formula editor
        answered as `options` say."""

        def act(popup, edit):
            self.answer_formula_editor(formula, **options)
            QTest.keyClick(popup.windowHandle(), "=")

        return act

    def test_d24_equals_opens_the_formula_editor(self):
        """D24 (ops#203): = typed in the field (through the window, as a user's key) opens the
        formula editor, and the field waits behind it; Sheet.width there and OK brings the
        field back showing 40, then Enter: the Distance is linked to the cell, the free end at
        (40, 0), in one undo step; the cell set to 55 mm moves it to (55, 0)."""
        sheet = self.add_sheet("40 mm")
        formula = {}
        state = self.place_distance(
            [{"act": self.type_equals(formula)}, {"key": QtCore.Qt.Key_Return}],
            allowed_modal="DlgExpressionInput",
        )
        self.wait_answered(state, 2)

        self.assertTrue(formula.get("opened"), "Expected = to open the formula editor, modal")
        self.assertFalse(formula.get("field_open"), "Expected the field hidden under the editor")
        self.assertIsNone(self.formula_editor(), "Expected OK to close the formula editor")
        self.assertTrue(state["seen"][1]["text_before"].startswith("40"), state["seen"][1])
        self.assertFalse(state["seen"][1]["open_after"], "Expected Enter to close the field")
        self.assert_point(self.line_end(), 40, 0)
        self.assertIn("Sheet.width", " ".join(self.expressions().values()))
        self.assert_one_undo_step()

        sheet.set("B1", "55 mm")
        self.doc.recompute()
        self.assert_point(self.line_end(), 55, 0)

    def test_d25_escape_after_a_formula_keeps_the_measured_value(self):
        """D25 (ops#203 review M1): = and Sheet.width, OK; the field comes back showing 40, and
        Esc: nothing of the formula is kept. The new Distance stays at its measured 10, with no
        expression, the free end at (10, 0), in one undo step."""
        self.add_sheet("40 mm")
        formula = {}
        state = self.place_distance(
            [{"act": self.type_equals(formula)}, {"key": QtCore.Qt.Key_Escape}],
            allowed_modal="DlgExpressionInput",
        )
        self.wait_answered(state, 2)

        self.assertTrue(formula.get("opened"), "Expected = to open the formula editor")
        self.assertTrue(state["seen"][1]["text_before"].startswith("40"), state["seen"][1])
        self.assertFalse(state["seen"][1]["open_after"], "Expected Esc to close the field")
        distances = self.constraints_of("Distance")
        self.assertEqual(len(distances), 1)
        self.assertAlmostEqual(distances[0].Value, 10.0, places=9)
        self.assertEqual(self.expressions(), {})
        self.assert_point(self.line_end(), 10, 0)
        self.assert_one_undo_step()

    def test_d26_cancel_in_the_editor_keeps_the_typed_text(self):
        """D26 (ops#203 review): 12 typed, = and Cancel in the formula editor: the field comes
        back showing 12, and Enter applies 12, with no expression."""
        self.add_sheet("40 mm")
        formula = {}
        state = self.place_distance(
            [
                {"text": "12", "act": self.type_equals(formula, button="reject")},
                {"key": QtCore.Qt.Key_Return},
            ],
            allowed_modal="DlgExpressionInput",
        )
        self.wait_answered(state, 2)

        self.assertTrue(formula.get("opened"), "Expected = to open the formula editor")
        self.assertTrue(state["seen"][1]["text_before"].startswith("12"), state["seen"][1])
        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 12.0, places=9)
        self.assertEqual(self.expressions(), {})
        self.assert_point(self.line_end(), 12, 0)
        self.assert_one_undo_step()

    def test_d27_reset_in_the_editor_gives_a_plain_value(self):
        """D27 (ops#203 review): Reset in the formula editor takes the formula away: the field
        comes back with a plain number, which typing replaces (it is selected, not appended
        to)."""
        self.add_sheet("40 mm")
        formula = {}
        state = self.place_distance(
            [
                {"act": self.type_equals(formula, text=None, button="reset")},
                {"text": "7", "key": QtCore.Qt.Key_Return},
            ],
            allowed_modal="DlgExpressionInput",
        )
        self.wait_answered(state, 2)

        self.assertTrue(formula.get("opened"), "Expected = to open the formula editor")
        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 7.0, places=9)
        self.assertEqual(self.expressions(), {})
        self.assert_point(self.line_end(), 7, 0)

    def test_d28_a_formula_giving_no_distance_is_refused(self):
        """D28 (ops#203 review M2): the cell holds 0 mm: = and Sheet.width, OK, Enter: the
        field stays open with the reason in its tooltip, and nothing is applied. Esc then keeps
        the measured 10 and no expression."""
        self.add_sheet("0 mm")
        formula = {}
        state = self.place_distance(
            [
                {"act": self.type_equals(formula)},
                {"key": QtCore.Qt.Key_Return},
                {"key": QtCore.Qt.Key_Escape},
            ],
            allowed_modal="DlgExpressionInput",
        )
        self.wait_answered(state, 3)

        second = state["seen"][1]
        self.assertTrue(second["open_after"], "Expected the field to stay open on a zero")
        self.assertIn("zero", second["tooltip"].lower())
        distances = self.constraints_of("Distance")
        self.assertEqual(len(distances), 1)
        self.assertAlmostEqual(distances[0].Value, 10.0, places=9)
        self.assertEqual(self.expressions(), {})
        self.assert_point(self.line_end(), 10, 0)
        self.assert_one_undo_step()

    # D29-D34: changing an existing Radius or Diameter's type in the dialog (ops#205) ---------

    def edit_radius_in_dialog(
        self, reference, text=None, driving=True, kind="Radius", choose="rbDiameter", ok=True
    ):
        """A circle of radius 5 on the origin with a Radius of 5 (or a Diameter of 10;
        constraint 2; a reference one if not `driving`), edited with "Edit Value" (the dialog):
        `choose` picked, Reference checked or not, `text` typed, then OK (or Cancel). A message
        box the dialog shows for a refused value is closed."""
        self.sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 5), False)
        self.sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 3, -1, 1))
        self.sketch.addConstraint(Sketcher.Constraint(kind, 0, 5 if kind == "Radius" else 10))
        if not driving:
            self.sketch.setDriving(1, False)
        self.doc.recompute()
        self.start_edit()

        seen = {"dialog": False, "stop": False}

        def close_boxes():
            if seen["stop"]:
                return
            for widget in QtGui.QApplication.topLevelWidgets():
                if isinstance(widget, QtGui.QMessageBox) and widget.isVisible():
                    widget.reject()
            QtCore.QTimer.singleShot(50, close_boxes)

        def fill():
            dialog = QtGui.QApplication.activeModalWidget()
            spinbox = dialog.findChild(QtGui.QAbstractSpinBox, "labelEdit") if dialog else None
            if spinbox is None:
                QtCore.QTimer.singleShot(50, fill)
                return
            seen["dialog"] = True
            if reference:
                dialog.findChild(QtGui.QCheckBox, "cbDriving").setChecked(True)
            dialog.findChild(QtGui.QRadioButton, choose).setChecked(True)
            if text is not None:
                line_edit = spinbox.findChild(QtGui.QLineEdit)
                line_edit.selectAll()
                line_edit.insert(text)
            QtCore.QTimer.singleShot(50, close_boxes)
            if ok:
                dialog.accept()
            else:
                dialog.reject()

        QtCore.QTimer.singleShot(50, fill)
        self.run_with_selection(["Constraint2"], "Sketcher_ChangeDimensionConstraint")
        self.assertTrue(self.wait_until(lambda: seen["dialog"], 3000), "Expected the dialog")
        seen["stop"] = True

    def assert_circle(self, kind, value, radius, driving=True):
        self.doc.recompute()
        other = "Diameter" if kind == "Radius" else "Radius"
        self.assertEqual(self.constraints_of(other), [])
        found = self.constraints_of(kind)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].Driving, driving)
        self.assertAlmostEqual(found[0].Value, value, places=7)
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, radius, places=7)

    def assert_unchanged(self):
        """No undo step and nothing open: the Radius of 5 and the circle as they were."""
        self.assertFalse(self.doc.HasPendingTransaction, "Expected no transaction left open")
        self.assertEqual(self.doc.UndoCount, self.undo_start, "Expected no undo step")
        self.assert_circle("Radius", 5.0, 5.0)

    def assert_radius_restored_by_undo(self, driving=True):
        self.assert_one_undo_step()
        self.doc.undo()
        self.assert_circle("Radius", 5.0, 5.0, driving)

    def test_d29_dialog_radius_to_diameter_undoes(self):
        """D29 (ops#205): an existing Radius of 5 changed to a Diameter of 14 in the dialog gives
        a circle of radius 7; undo gives the Radius of 5 and the circle back. The type used to be
        changed on the constraint in place, before setDatum recorded the list for undo, so undo
        restored a Diameter of 5 (the circle halved)."""
        self.edit_radius_in_dialog(reference=False, text="14 mm")
        self.assertEqual(self.constraints_of("Radius"), [])
        diameters = self.constraints_of("Diameter")
        self.assertEqual(len(diameters), 1)
        self.assertTrue(diameters[0].Driving)
        self.assertAlmostEqual(diameters[0].Value, 14.0, places=9)
        self.doc.recompute()
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 7.0, places=7)
        self.assert_radius_restored_by_undo()

    def test_d30_dialog_radius_to_reference_diameter(self):
        """D30 (ops#205): the same with Reference checked: a reference Diameter measuring 10,
        the circle unchanged; undo gives the driving Radius of 5. A guard: it passes on the old
        code too, as checking Reference runs setDriving, which records the list before the type
        changes."""
        self.edit_radius_in_dialog(reference=True)
        self.assertEqual(self.constraints_of("Radius"), [])
        diameters = self.constraints_of("Diameter")
        self.assertEqual(len(diameters), 1)
        self.assertFalse(diameters[0].Driving)
        self.doc.recompute()
        self.assertAlmostEqual(diameters[0].Value, 10.0, places=7)
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 5.0, places=7)
        self.assert_radius_restored_by_undo()

    def test_d31_dialog_reference_radius_to_diameter(self):
        """D31 (ops#205): a reference Radius, Reference left checked, changed to a Diameter: a
        reference Diameter measuring 10; undo gives the reference Radius of 5. Neither setDatum
        nor setDriving runs here, so the type changed in place was neither recorded nor
        notified."""
        self.edit_radius_in_dialog(reference=False, driving=False)
        self.assertEqual(self.constraints_of("Radius"), [])
        diameters = self.constraints_of("Diameter")
        self.assertEqual(len(diameters), 1)
        self.assertFalse(diameters[0].Driving)
        self.doc.recompute()
        self.assertAlmostEqual(diameters[0].Value, 10.0, places=7)
        self.assertAlmostEqual(self.sketch.Geometry[0].Radius, 5.0, places=7)
        self.assert_radius_restored_by_undo(driving=False)

    def test_d32_dialog_refused_value_changes_nothing(self):
        """D32 (ops#205): Radius changed to a Diameter of 0, which setDatum refuses: the Radius
        of 5 stays and nothing is left open. The old code had changed the type in place, out of
        the transaction the refusal aborts, and left a Diameter of 5."""
        self.edit_radius_in_dialog(reference=False, text="0 mm")
        self.assert_unchanged()

    def test_d33_dialog_diameter_to_radius_undoes(self):
        """D33 (ops#205): a Diameter of 10 changed to a Radius of 7: a circle of radius 7; undo
        gives the Diameter of 10 back."""
        self.edit_radius_in_dialog(
            reference=False, text="7 mm", kind="Diameter", choose="rbRadius"
        )
        self.assert_circle("Radius", 7.0, 7.0)
        self.assert_one_undo_step()
        self.doc.undo()
        self.assert_circle("Diameter", 10.0, 5.0)

    def test_d34_dialog_cancel_after_choosing_diameter(self):
        """D34 (ops#205): Diameter chosen and 14 typed, then Cancel: nothing changes."""
        self.edit_radius_in_dialog(reference=False, text="14 mm", ok=False)
        self.assert_unchanged()

    # D35-D36: a pick on a 3D edge (ops#246) ---------------------------------------------------

    def add_boxes(self, link_edge=False):
        """Box A (6 x 6 x 2) at the origin and box B beside it (x 10 to 16); the sketch links
        A's top face first, which gives four external geometries. Returns the name of B's top
        edge along y = 0, from (10, 0, 2) to (16, 0, 2). link_edge: the sketch links that edge
        too."""
        a = self.doc.addObject("Part::Box", "BoxA")
        b = self.doc.addObject("Part::Box", "BoxB")
        for box in (a, b):
            box.Length = 6
            box.Width = 6
            box.Height = 2
        b.Placement.Base = V(10, 0, 0)
        self.doc.recompute()
        top = next(
            i + 1 for i, f in enumerate(a.Shape.Faces) if abs(f.CenterOfMass.z - 2) < 1e-9
        )
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(b.Shape.Edges)
            if all(abs(v.Z - 2) < 1e-9 and abs(v.Y) < 1e-9 for v in e.Vertexes)
        )
        self.sketch.addExternal(a.Name, "Face%d" % top)
        if link_edge:
            self.sketch.addExternal(b.Name, edge)
        self.doc.recompute()
        self.assertEqual(len(self.sketch.ExternalGeo), 2 + 4 + (1 if link_edge else 0))
        return edge

    def assert_dimension_on_the_edge(self, edge):
        """The Dimension tool, then B's edge picked in the 3D view: the new constraint is on the
        external geometry that projects that edge, (10, 0) to (16, 0)."""
        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(100)
        count = len(self.sketch.Constraints)
        FreeCADGui.Selection.addSelection(self.doc.Name, "BoxB", edge)
        self.flush_gui(150)
        self.assertEqual(len(self.sketch.Constraints), count + 1)
        new = self.sketch.Constraints[-1]
        self.assertLess(new.First, -2, "Expected an external geometry")
        geometry = self.sketch.ExternalGeo[-new.First - 1]
        ends = sorted((p.x, p.y) for p in (geometry.StartPoint, geometry.EndPoint))
        self.assertEqual(len(ends), 2)
        self.assert_point(V(*ends[0], 0), 10, 0)
        self.assert_point(V(*ends[1], 0), 16, 0)

    def test_d35_dimension_on_a_3d_edge_after_a_face_link(self):
        """D35 (ops#246): A's face link gives four geometries; the Dimension tool picks B's edge,
        which adds a link. The constraint goes on that edge's projection: the link's index (1)
        taken as a GeoId named A's second edge."""
        self.assert_dimension_on_the_edge(self.add_boxes())

    def test_d36_dimension_on_a_linked_3d_edge_after_a_face_link(self):
        """D36 (ops#246): as D35, with B's edge linked already: the existing link's geometry."""
        self.assert_dimension_on_the_edge(self.add_boxes(link_edge=True))

    def test_d37_dimension_on_a_3d_edge_whose_link_gives_two_geometries(self):
        """D37 (ops#246): box C crosses the sketch plane (z -1 to 1); the sketch links A's top
        face, then C's vertical edge at (20, 0) as projection and intersection (two geometries,
        both points). Picking that edge has no one geometry: no constraint and no new link (the
        old code took the link's index 1 as a GeoId: one of A's edges)."""
        self.add_boxes()
        c = self.doc.addObject("Part::Box", "BoxC")
        c.Length = 6
        c.Width = 6
        c.Height = 2
        c.Placement.Base = V(20, 0, -1)
        self.doc.recompute()
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(c.Shape.Edges)
            if all(abs(v.X - 20) < 1e-9 and abs(v.Y) < 1e-9 for v in e.Vertexes)
        )
        self.sketch.addExternal(c.Name, edge, False, True)
        self.sketch.addExternal(c.Name, edge, False, False)
        self.doc.recompute()
        geometries = len(self.sketch.ExternalGeo)
        self.assertEqual(geometries, 2 + 4 + 2)
        links = len(self.sketch.ExternalGeometry)

        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(100)
        count = len(self.sketch.Constraints)
        FreeCADGui.Selection.addSelection(self.doc.Name, c.Name, edge)
        self.flush_gui(150)
        self.assert_refused(count, links, geometries)

    def assert_refused(self, count, links, geometries, types=None):
        """The pick was refused: no constraint, no link or geometry added, the link types as
        before, and the 3D pick no longer selected (an exception out of the selection observer
        left it selected, PR 228 review M1)."""
        self.assertEqual(len(self.sketch.Constraints), count)
        self.assertEqual(len(self.sketch.ExternalGeometry), links)
        self.assertEqual(len(self.sketch.ExternalGeo), geometries)
        if types is not None:
            self.assertEqual(list(self.sketch.ExternalTypes), types)
        self.assertEqual(FreeCADGui.Selection.getSelectionEx(), [])

    def test_d38_dimension_on_an_intersection_link_that_crosses_twice(self):
        """D38 (PR 228 review M1): a circle crossing the sketch plane twice, linked as an
        intersection only (two points). Picking it is refused and the link stays as it was (it
        was added again as a projection: its type became Both, with a projection more)."""
        cylinder = self.doc.addObject("Part::Cylinder", "Cylinder")
        cylinder.Radius = 2
        cylinder.Height = 4
        # axis along y, so its end circles lie in the planes y = 0 and y = 4, centred on z = 0
        cylinder.Placement = FreeCAD.Placement(V(20, 0, 0), FreeCAD.Rotation(V(1, 0, 0), -90))
        self.doc.recompute()
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(cylinder.Shape.Edges)
            if isinstance(e.Curve, Part.Circle) and abs(e.CenterOfMass.y) < 1e-6
        )
        self.sketch.addExternal(cylinder.Name, edge, False, True)
        self.doc.recompute()
        geometries = len(self.sketch.ExternalGeo)
        self.assertEqual(geometries, 2 + 2)
        links = len(self.sketch.ExternalGeometry)
        types = list(self.sketch.ExternalTypes)

        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.runCommand("Sketcher_Dimension")
        self.flush_gui(100)
        count = len(self.sketch.Constraints)
        FreeCADGui.Selection.addSelection(self.doc.Name, cylinder.Name, edge)
        self.flush_gui(150)
        self.assert_refused(count, links, geometries, types)

    def test_d40_distance_tool_on_an_intersection_link_that_crosses_twice(self):
        """D40 (PR 228 verification, follow-up 3; ops#252): D38 with the Distance tool (the
        generic constraint tool's path): the pick is refused and the link stays as it was."""
        cylinder = self.doc.addObject("Part::Cylinder", "Cylinder")
        cylinder.Radius = 2
        cylinder.Height = 4
        cylinder.Placement = FreeCAD.Placement(V(20, 0, 0), FreeCAD.Rotation(V(1, 0, 0), -90))
        self.doc.recompute()
        edge = next(
            "Edge%d" % (i + 1)
            for i, e in enumerate(cylinder.Shape.Edges)
            if isinstance(e.Curve, Part.Circle) and abs(e.CenterOfMass.y) < 1e-6
        )
        self.sketch.addExternal(cylinder.Name, edge, False, True)
        self.doc.recompute()
        geometries = len(self.sketch.ExternalGeo)
        links = len(self.sketch.ExternalGeometry)
        types = list(self.sketch.ExternalTypes)

        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        self.answer_fields([])
        FreeCADGui.runCommand("Sketcher_ConstrainDistance")
        self.flush_gui(100)
        count = len(self.sketch.Constraints)
        FreeCADGui.Selection.addSelection(self.doc.Name, cylinder.Name, edge)
        self.flush_gui(150)
        self.assert_refused(count, links, geometries, types)

    def test_d39_distance_tool_on_a_3d_edge_after_a_face_link(self):
        """D39 (PR 228 review): as D35 with the Distance tool (the generic constraint tool's
        path): the new Distance is on B's edge's projection."""
        edge = self.add_boxes()
        self.start_edit()
        FreeCADGui.Selection.clearSelection()
        self.answer_fields([{"key": QtCore.Qt.Key_Return}])
        FreeCADGui.runCommand("Sketcher_ConstrainDistance")
        self.flush_gui(100)
        count = len(self.sketch.Constraints)
        FreeCADGui.Selection.addSelection(self.doc.Name, "BoxB", edge)
        self.flush_gui(300)
        self.assertEqual(len(self.sketch.Constraints), count + 1)
        new = self.sketch.Constraints[-1]
        self.assertLess(new.First, -2, "Expected an external geometry")
        geometry = self.sketch.ExternalGeo[-new.First - 1]
        ends = sorted((p.x, p.y) for p in (geometry.StartPoint, geometry.EndPoint))
        self.assert_point(V(*ends[0], 0), 10, 0)
        self.assert_point(V(*ends[1], 0), 16, 0)

    # D41-D49: a typed length keeps its text, as Onshape does (ops#684, oracle fact GS1) ------

    def place_typed(self, text, schema):
        """Line 0 (10 mm, anchored) in a document of the given units, then Distance on it with
        `text` and Enter. Returns the Distance."""
        self.use_units(schema)
        state = self.place_distance([{"text": text, "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)
        self.assertFalse(state["seen"][0]["open_after"], state["seen"][0]["tooltip"])
        return self.constraints_of("Distance")[0]

    def assert_kept(self, text, schema, stored, length):
        """Typing `text` gives a Distance of `length` mm with an expression, the line's free end
        at (length, 0), in one undo step; on edit the field shows `stored` (then Cancel), and
        the expression is still there."""
        distance = self.place_typed(text, schema)
        self.assertAlmostEqual(distance.Value, length, places=9)
        self.assertEqual(len(self.expressions()), 1, self.expressions())
        self.assert_point(self.line_end(), length, 0)
        self.assert_one_undo_step()
        index = [c.Type for c in self.sketch.Constraints].index("Distance")
        self.assertEqual(self.edit_from_list(index, None, accept=False), stored)
        self.assertEqual(len(self.expressions()), 1, self.expressions())
        self.assertAlmostEqual(self.sketch.Constraints[index].Value, length, places=9)

    def test_d41_inch_document_bare_fraction_gets_the_unit(self):
        """D41 (GS1): in an inch document, 1/8 is stored as (1/8) in: 3.175 mm."""
        self.assert_kept("1/8", INCH, "(1/8) in", INCH_MM / 8)

    def test_d42_inch_document_bare_expression_is_wrapped(self):
        """D42 (GS1): the whole bare expression is wrapped: 3+1/2 -> (3+1/2) in, 3.5 in."""
        self.assert_kept("3+1/2", INCH, "(3+1/2) in", 3.5 * INCH_MM)

    def test_d43_inch_document_bare_number_keeps_its_digits(self):
        """D43 (GS1): 1.23456789 -> 1.23456789 in, at full precision."""
        self.assert_kept("1.23456789", INCH, "1.23456789 in", 1.23456789 * INCH_MM)

    def test_d44_typed_units_are_kept_as_typed(self):
        """D44 (GS1): 1 ft + 2 in is 14 in, stored as typed."""
        self.assert_kept("1 ft + 2 in", INCH, "1 ft + 2 in", 14 * INCH_MM)

    def test_d45_inch_document_millimetres_are_kept(self):
        """D45 (GS1): 25 mm in an inch document is stored as 25 mm."""
        self.assert_kept("25 mm", INCH, "25 mm", 25.0)

    def test_d46_mm_document_inch_fraction_is_kept(self):
        """D46: in a mm document, (1/32) in keeps its text (it was 0.79375 mm as a plain
        value): 25.4 / 32 mm."""
        self.assert_kept("(1/32) in", MM, "(1/32) in", INCH_MM / 32)

    def test_d47_mm_document_own_unit_is_a_value(self):
        """D47 (control): 25 mm in a mm document is a plain 25, with no expression, as are a
        bare 25 and 10+5 (D5)."""
        distance = self.place_typed("25 mm", MM)
        self.assertAlmostEqual(distance.Value, 25.0, places=9)
        self.assertEqual(self.expressions(), {})

    def test_d48_inch_document_unchanged_value_is_a_value(self):
        """D48: Enter on the proposed value, typing nothing, stores no expression and keeps the
        measured 10 mm (the field shows it rounded, 0.39 in: 9.906 mm was stored)."""
        self.use_units(INCH)
        state = self.place_distance([{"key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)
        self.assertEqual(self.expressions(), {})
        self.assertAlmostEqual(self.constraints_of("Distance")[0].Value, 10.0, places=9)

    def constraint_list_item(self, index):
        """The constraint list's row for constraint `index` (0-based; its row reads
        "<index + 1>-<type> (<value>)", or "<name> (<value>)" for a named one)."""
        from PySide import QtWidgets

        lists = [
            widget
            for widget in FreeCADGui.getMainWindow().findChildren(QtWidgets.QListWidget)
            if widget.objectName() == "listWidgetConstraints"
        ]
        self.assertEqual(len(lists), 1, "Expected the sketch's constraint list")
        view = lists[0]
        given = self.sketch.Constraints[index].Name
        name = f"{given} (" if given else f"{index + 1}-"
        for row in range(view.count()):
            item = view.item(row)
            if item.text().startswith(name):
                return view, item
        texts = [view.item(row).text() for row in range(view.count())]
        self.fail(f"Expected {name} in the constraint list, got {texts}")

    def edit_from_list(self, index, text=None, accept=True, keys=(), shown=None):
        """Opens the datum dialog on constraint `index` from the constraint list (as a
        double-click there does), records the field's text, types `text` (None: nothing), sends
        `keys` to the field and presses OK or Cancel. Returns the text the field opened with;
        `shown` (a dict) gets the field's text just before OK or Cancel as "text"."""
        view, item = self.constraint_list_item(index)
        seen = {}

        def fill():
            dialog = QtGui.QApplication.activeModalWidget()
            spinbox = dialog.findChild(QtGui.QAbstractSpinBox, "labelEdit") if dialog else None
            if spinbox is None:
                if seen.setdefault("waited", 0) < 6000:
                    seen["waited"] += 50
                    QtCore.QTimer.singleShot(50, fill)
                return
            line_edit = spinbox.findChild(QtGui.QLineEdit)
            seen["text"] = line_edit.text()
            if text is not None:
                line_edit.selectAll()
                line_edit.insert(text)
            for key in keys:
                QTest.keyClick(line_edit, key)
            if shown is not None:
                shown["text"] = line_edit.text()
            if accept:
                dialog.accept()
            else:
                dialog.reject()

        QtCore.QTimer.singleShot(50, fill)
        view.itemActivated.emit(item)
        self.assertTrue(self.wait_until(lambda: "text" in seen, 6000), "Expected the dialog")
        self.flush_gui(100)
        return seen["text"]

    def reopen(self):
        """Saves the document, closes it and opens it again, in sketch edit."""
        import os
        import tempfile

        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(100)
        folder = tempfile.mkdtemp(prefix="d49-")
        path = os.path.join(folder, "kept.FCStd")
        self.doc.saveAs(path)
        FreeCAD.closeDocument(self.doc.Name)
        self.flush_gui(100)
        self.doc = FreeCAD.openDocument(path)
        self.sketch = self.doc.getObject("Sketch")
        self.start_edit()

    def test_d49_kept_text_survives_a_change_of_units_and_shows_on_edit(self):
        """D49 (GS1): 3+1/2 typed in an inch document is kept as (3+1/2) in, 88.9 mm. The
        document goes to millimetres and through a save and reopen: the value stays 88.9 mm and
        the field shows (3+1/2) in again on edit. Cancel keeps it; a plain 50 typed over it gives
        a value of 50 with no expression."""
        self.place_typed("3+1/2", INCH)
        index = [c.Type for c in self.sketch.Constraints].index("Distance")
        self.use_units(MM)
        self.reopen()
        self.doc.recompute()
        self.assertAlmostEqual(self.sketch.Constraints[index].Value, 3.5 * INCH_MM, places=9)
        self.assertEqual(len(self.expressions()), 1)

        self.assertEqual(self.edit_from_list(index, "40", accept=False), "(3+1/2) in")
        self.doc.recompute()
        self.assertEqual(len(self.expressions()), 1)
        self.assertAlmostEqual(self.sketch.Constraints[index].Value, 3.5 * INCH_MM, places=9)
        self.assertEqual(self.edit_from_list(index, None, accept=False), "(3+1/2) in")

        self.assertEqual(self.edit_from_list(index, "50"), "(3+1/2) in")
        self.doc.recompute()
        self.assertEqual(self.expressions(), {})
        self.assertAlmostEqual(self.sketch.Constraints[index].Value, 50.0, places=9)
        self.assert_point(self.line_end(), 50, 0)

    # D50-D53: the review's rounds on the kept text (ops#684 F1-F3, the dropped-text note) ------

    def label_point(self, index):
        """A viewport point that preselects constraint `index`'s label, or None: off screen the
        label has no pick area (SoDatumLabel sizes it in GLRender, and the off-screen view never
        renders; an off-screen image of the view, view.saveImage, hung there)."""
        import SketcherGui

        name = f"Constraint{index + 1}"

        def find():
            constraint = self.sketch.Constraints[index]
            line = self.sketch.Geometry[constraint.First]
            middle = (line.StartPoint + line.EndPoint) * 0.5
            centre = self.view.getPointOnViewport(
                V(middle.x + constraint.LabelPosition, middle.y + constraint.LabelDistance, 0)
            )
            for radius in range(0, 41, 2):
                for dy in range(-radius, radius + 1, 2):
                    for dx in range(-radius, radius + 1, 2):
                        if max(abs(dx), abs(dy)) != radius:
                            continue
                        coin = (int(centre[0]) + dx, int(centre[1]) + dy)
                        info = SketcherGui.getActiveSketchPreselection(coin)
                        if info and name in (info.get("SubElementNames") or []):
                            return self.viewport_to_qpoint(self.view, self.viewport, coin)
            return None

        return find()

    def edit_in_place(self, index, steps, allowed_modal=None):
        """A double-click on constraint `index`'s label, answering its field with `steps`.
        Skips when the label can't be picked here."""
        label = self.label_point(index)
        if label is None:
            self.skipTest("The datum label isn't pickable here (off screen, never rendered)")
        self.move(self.viewport, label)
        state = self.answer_fields(steps, allowed_modal=allowed_modal)
        self.click(self.viewport, label)
        self.click(self.viewport, label)
        self.wait_answered(state, len(steps))
        return state

    def add_kept_distance(self, schema, expression, comment=None):
        """Line 0 anchored, with a Distance (constraint 2) bound to `expression` (and its
        `comment`, the typed text), in a document of the given units; then sketch edit. The path
        is the GUI's (`Constraints[2]`, as the formula editor and the field write it): the field
        doesn't see an expression set at `.Constraints[2]`."""
        self.use_units(schema)
        self.add_line()
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        if comment is None:
            self.sketch.setExpression("Constraints[2]", expression)
        else:
            self.sketch.setExpression("Constraints[2]", expression, comment)
        self.doc.recompute()
        self.start_edit()

    def test_d50_formula_cancel_keeps_the_kept_text(self):
        """D50 (review F1): a Distance kept as (1/8) in, edited in place; = and Cancel in the
        formula editor bring the field back showing (1/8) in again, not the rounded 0.13 in, and
        Enter keeps the expression and its 3.175 mm."""
        self.add_kept_distance(INCH, "(1/8) in", "(1/8) in")
        formula = {}
        state = self.edit_in_place(
            2,
            [
                {"act": self.type_equals(formula, text=None, button="reject")},
                {"key": QtCore.Qt.Key_Return},
            ],
            allowed_modal="DlgExpressionInput",
        )

        self.assertTrue(formula.get("opened"), "Expected = to open the formula editor")
        self.assertEqual(state["seen"][0]["text_before"], "(1/8) in")
        self.assertEqual(state["seen"][1]["text_before"], "(1/8) in")
        self.assertFalse(state["seen"][1]["open_after"], state["seen"][1]["tooltip"])
        self.doc.recompute()
        self.assertEqual(len(self.expressions()), 1, self.expressions())
        self.assertAlmostEqual(self.sketch.Constraints[2].Value, INCH_MM / 8, places=9)
        self.assertEqual(self.edit_from_list(2, None, accept=False), "(1/8) in")

    def test_d51_unchanged_constant_formula_keeps_its_value(self):
        """D51 (review F2): a dimensionless constant formula, 1/8 (0.125 mm), in an inch
        document. OK on it unchanged, in the dialog and in place, keeps the expression as it was
        and 0.125 mm; it isn't read as typed text, (1 / 8) in, 3.175 mm."""
        self.add_kept_distance(INCH, "1/8")
        before = self.expressions()
        self.assertAlmostEqual(self.sketch.Constraints[2].Value, 0.125, places=9)

        self.edit_from_list(2, None, accept=True)
        self.doc.recompute()
        self.assertEqual(self.expressions(), before)
        self.assertAlmostEqual(self.sketch.Constraints[2].Value, 0.125, places=9)

        label = self.label_point(2)
        if label is None:
            return  # the in-place half needs a pickable label (D50)
        self.edit_in_place(2, [{"key": QtCore.Qt.Key_Return}])
        self.doc.recompute()
        self.assertEqual(self.expressions(), before)
        self.assertAlmostEqual(self.sketch.Constraints[2].Value, 0.125, places=9)

    def test_d52_configured_dimension_opens_bound(self):
        """D52 (review F3): a configured dimension (ops#671) can't have its expression taken out
        for the edit (the configuration's write hook refuses it). The dialog opens on it anyway,
        bound, as before ops#684; Cancel leaves the expression, the value and no open
        transaction."""
        import PartDesign

        studio = self.doc.addObject("App::Part", "S")
        body = self.doc.addObject("PartDesign::Body", "A")
        studio.addObject(body)
        self.doc.removeObject(self.sketch.Name)
        self.sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        self.add_line()
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        self.sketch.renameConstraint(2, "w")
        self.doc.recompute()
        size = PartDesign.configAddList(studio, "Size", ["Small", "Large"])
        PartDesign.configConfigure(self.sketch, "Constraints.w", size)
        self.doc.recompute()
        self.assertTrue(PartDesign.configIsConfigured(self.sketch, "Constraints.w"))
        before = self.expressions()
        self.assertEqual(len(before), 1, before)
        self.start_edit()

        self.edit_from_list(2, None, accept=False)
        self.doc.recompute()
        self.assertEqual(self.expressions(), before)
        self.assertAlmostEqual(self.sketch.Constraints[2].Value, 10.0, places=9)
        self.assertEqual(self.doc.UndoCount, self.undo_start, "Expected nothing recorded")

    def test_d53_unchanged_angle_formula_is_kept(self):
        """D53 (the review's dropped-text note): an Angle bound to the constant 30 + 5 (35 deg).
        OK on it unchanged keeps the expression; it was dropped before (the field's value
        applied, the expression taken out for the edit never put back)."""
        self.add_line(end=V(10, 10, 0), anchored=False)
        self.sketch.addConstraint(Sketcher.Constraint("Angle", 0, math.radians(45)))
        self.sketch.setExpression("Constraints[0]", "30 + 5")
        self.doc.recompute()
        before = self.expressions()
        self.assertAlmostEqual(self.sketch.Constraints[0].Value, math.radians(35), places=9)
        self.start_edit()

        self.edit_from_list(0, None, accept=True)
        self.doc.recompute()
        self.assertEqual(self.expressions(), before)
        self.assertAlmostEqual(self.sketch.Constraints[0].Value, math.radians(35), places=9)

    def test_d54_inch_fraction_inside_an_expression_is_kept(self):
        """D54 (ops#684, both halves): 10 mm + (1/32) in typed in a mm document is 10 mm and a
        thirty-second of an inch, kept as typed."""
        self.assert_kept("10 mm + (1/32) in", MM, "10 mm + (1/32) in", 10 + INCH_MM / 32)

    def test_d55_dialog_typed_fraction_keeps_its_text(self):
        """D55 (ops#684): 1/8 typed in the dialog (not in place) on a Distance of 10 in an inch
        document keeps its text, (1/8) in, 3.175 mm. The dialog hides before its OK is handled,
        and the hidden field writes its rounded value over the text (0.12 in, 3.048 mm)."""
        self.use_units(INCH)
        self.add_line()
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        self.doc.recompute()
        self.start_edit()

        self.edit_from_list(2, "1/8")
        self.doc.recompute()
        self.assertEqual(len(self.expressions()), 1, self.expressions())
        self.assertAlmostEqual(self.sketch.Constraints[2].Value, INCH_MM / 8, places=9)
        self.assertEqual(self.edit_from_list(2, None, accept=False), "(1/8) in")

    # D56-D58: a step by the arrows is the field's value (ops#684 review R1) ------------------

    def assert_shown_value(self, index, shown_text, unit_mm):
        """Constraint `index` has no expression and the value the field showed (a number in a
        unit of `unit_mm` mm), to the field's display precision."""
        import re

        number = re.search(r"[+-]?\d+(?:\.(\d*))?", shown_text)
        self.assertIsNotNone(number, shown_text)
        decimals = len(number.group(1) or "")
        self.assertEqual(self.expressions(), {})
        self.assertLessEqual(
            abs(self.sketch.Constraints[index].Value - float(number.group(0)) * unit_mm),
            0.5 * 10**-decimals * unit_mm + 1e-9,
            shown_text,
        )

    def test_d56_in_place_arrow_step_is_applied(self):
        """D56 (review R1): the new Distance's field (10 mm), Up, Enter: the stepped value the
        field shows is applied, not the 10 mm it opened with."""
        record = {}

        def step(popup, edit):
            QTest.keyClick(edit, QtCore.Qt.Key_Up)
            record["text"] = edit.text()

        state = self.place_distance([{"act": step, "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)
        self.assertNotEqual(record["text"].split()[0], "10", record)
        self.assert_shown_value(2, record["text"], 1.0)
        self.assertNotAlmostEqual(self.sketch.Constraints[2].Value, 10.0, places=6)

    def test_d57_dialog_step_over_kept_text_is_applied(self):
        """D57 (review R1): the dialog on a Distance kept as (1/8) in, Up, OK: the stepped value
        is applied as a plain value; the kept (1/8) in isn't put back."""
        self.add_kept_distance(INCH, "(1/8) in", "(1/8) in")
        shown = {}
        self.assertEqual(
            self.edit_from_list(2, None, keys=[QtCore.Qt.Key_Up], shown=shown), "(1/8) in"
        )
        self.doc.recompute()
        self.assertNotAlmostEqual(self.sketch.Constraints[2].Value, INCH_MM / 8, places=6)
        self.assert_shown_value(2, shown["text"], INCH_MM)

    def test_d58_dialog_typed_then_stepped_is_applied(self):
        """D58 (review R1): 1/8 typed in the dialog of an inch document, then Up, OK: the stepped
        value the field shows, not (1/8) in."""
        self.use_units(INCH)
        self.add_line()
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10.0))
        self.doc.recompute()
        self.start_edit()
        shown = {}
        self.edit_from_list(2, "1/8", keys=[QtCore.Qt.Key_Up], shown=shown)
        self.doc.recompute()
        self.assertNotAlmostEqual(self.sketch.Constraints[2].Value, INCH_MM / 8, places=6)
        self.assert_shown_value(2, shown["text"], INCH_MM)

    # D59-D60: the guard is exact in any display (ops#684 review N1 N2) -----------------------

    BUILDING_US = 5  # "ImperialBuilding": feet and inches, fractions (1' 2 1/8")

    def test_d59_building_us_in_place_step_is_applied(self):
        """D59 (review N1): Building US, the new Distance's field on a line of 14 in (1' 2"), Up,
        Enter: the stepped value is applied, not the 14 in it opened with."""
        self.use_units(self.BUILDING_US)
        self.add_line(end=V(14 * INCH_MM, 0, 0))
        self.start_edit()
        record = {}

        def step(popup, edit):
            record["before"] = edit.text()
            QTest.keyClick(edit, QtCore.Qt.Key_Up)
            record["after"] = edit.text()

        state = self.answer_fields([{"act": step, "key": QtCore.Qt.Key_Return}])
        self.run_with_selection(["Edge1"], "Sketcher_ConstrainDistance")
        self.wait_answered(state, 1)
        self.assertNotEqual(record["before"], record["after"], record)
        self.assertEqual(self.expressions(), {})
        self.assertGreater(
            abs(self.constraints_of("Distance")[0].Value - 14 * INCH_MM), 1.0, record
        )

    def test_d60_building_us_dialog_keeps_the_kept_text(self):
        """D60 (review N2): Building US, the dialog on a Distance kept as (1/8) in, OK unchanged:
        the field shows 1/8" once the dialog hides, and the kept expression stays (3.175 mm)."""
        self.add_kept_distance(self.BUILDING_US, "(1/8) in", "(1/8) in")
        before = self.expressions()
        self.assertEqual(self.edit_from_list(2, None, accept=True), "(1/8) in")
        self.doc.recompute()
        self.assertEqual(self.expressions(), before)
        self.assertAlmostEqual(self.sketch.Constraints[2].Value, INCH_MM / 8, places=9)

    # ops#1392 B0 bug 2: the drawn geometry follows a typed value at once ------------------------

    def drawn_points(self):
        """The points of the edit mode's curves as drawn (sketch x, y), read from the
        CurvesCoordinate nodes of the active view's scene."""
        from pivy import coin

        points = []
        search = coin.SoSearchAction()
        search.setType(coin.SoCoordinate3.getClassTypeId())
        search.setInterest(coin.SoSearchAction.ALL)
        search.setSearchingAll(True)
        search.apply(FreeCADGui.ActiveDocument.ActiveView.getSceneGraph())
        paths = search.getPaths()
        for i in range(paths.getLength()):
            node = coin.cast(paths[i].getTail(), "SoCoordinate3")
            if not node.getName().getString().startswith("CurvesCoordinate"):
                continue
            field = node.point
            for k in range(field.getNum()):
                x, y, _z = field[k].getValue()
                points.append((x, y))
        return points

    def assert_drawn_end(self, x, y, old_x, old_y):
        """The line's end is drawn at (x, y), its solved place, and no longer at (old_x, old_y),
        without leaving the sketch or recomputing."""
        self.flush_gui(200)
        end = self.sketch.Geometry[0].EndPoint
        self.assert_point(end, x, y)
        points = self.drawn_points()
        self.assertTrue(points, "Expected the line drawn in the edit mode's curves")
        near = lambda p, q: math.hypot(p[0] - q[0], p[1] - q[1]) < 1e-4  # noqa: E731
        self.assertTrue(any(near(p, (x, y)) for p in points), f"({x}, {y}) not drawn: {points}")
        self.assertFalse(
            any(near(p, (old_x, old_y)) for p in points), f"still drawn at ({old_x}, {old_y})"
        )

    def test_b0_typed_new_dimension_redraws_the_line(self):
        """ops#1392 B0 (walk-through 10): a new Distance typed 25 and Enter moves the line's
        drawn end from (10, 0) to (25, 0) while the sketch is open."""
        state = self.place_distance([{"text": "25", "key": QtCore.Qt.Key_Return}])
        self.wait_answered(state, 1)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit())
        self.assert_drawn_end(25, 0, 10, 0)

    def test_b0_typed_value_in_the_dialog_redraws_the_line(self):
        """ops#1392 B0: a Distance of 25 edited to 30 from the constraint list's dialog moves the
        line's drawn end from (25, 0) to (30, 0) while the sketch is open."""
        self.add_line(end=V(25, 0, 0))
        self.sketch.addConstraint(Sketcher.Constraint("Distance", 0, 25.0))
        self.doc.recompute()
        self.start_edit()
        self.assert_drawn_end(25, 0, 10, 0)
        self.edit_from_list(2, "30", accept=True)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit())
        self.assert_drawn_end(30, 0, 25, 0)

    def add_square(self):
        """A closed 10 x 10 square from the origin (one region), its left side 10 long (constraint
        9) and its bottom 10 long (constraint 10): only the bottom's length moves the right side."""
        sketch = self.sketch
        corners = [V(0, 0, 0), V(10, 0, 0), V(10, 10, 0), V(0, 10, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(corners[i], corners[(i + 1) % 4]), False)
        constraints = [Sketcher.Constraint("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)]
        constraints += [
            Sketcher.Constraint("Horizontal", 0),
            Sketcher.Constraint("Horizontal", 2),
            Sketcher.Constraint("Vertical", 1),
            Sketcher.Constraint("Vertical", 3),
            Sketcher.Constraint("Coincident", 0, 1, -1, 1),
            Sketcher.Constraint("Distance", 3, 10.0),
            Sketcher.Constraint("Distance", 0, 10.0),
        ]
        sketch.addConstraint(constraints)
        self.doc.recompute()
        self.assertEqual(len(self.sketch.InternalShape.Faces), 1)

    def drawn_region_box(self):
        """The bounding box of the closed regions' shading as drawn (SoSketchFaces), or None."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(coin.SoType.fromName(coin.SbName("SoSketchFaces")))
        search.setInterest(coin.SoSearchAction.FIRST)
        search.setSearchingAll(True)
        search.apply(FreeCADGui.ActiveDocument.ActiveView.getSceneGraph())
        path = search.getPath()
        if path is None:
            return None
        action = coin.SoGetBoundingBoxAction(coin.SbViewportRegion())
        action.apply(path.getTail())
        box = action.getBoundingBox()
        if box.isEmpty():
            return None
        low, high = box.getMin().getValue(), box.getMax().getValue()
        return (low[0], low[1], high[0], high[1])

    def test_b0_typed_value_redraws_the_region(self):
        """ops#1392 B0 (walk-through 10, "the picture lies while editing"): a closed 10 x 10
        square's bottom typed 25 in the dialog: the region is drawn 25 wide while the sketch is
        open, as its lines are."""
        self.add_square()
        self.start_edit()
        box = self.drawn_region_box()
        self.assertIsNotNone(box, "Expected the square's region drawn in sketch edit")
        self.assertAlmostEqual(box[2], 10.0, places=4)
        self.edit_from_list(10, "25", accept=True)
        self.flush_gui(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit())
        self.assert_point(self.sketch.Geometry[0].EndPoint, 25, 0)
        self.assertTrue(any(abs(p[0] - 25) < 1e-4 for p in self.drawn_points()))
        # The regions are drawn in the pause after the edit (ops#1455)
        self.wait_until(lambda: abs((self.drawn_region_box() or (0, 0, 0))[2] - 25) < 1e-4, 3000)
        box = self.drawn_region_box()
        self.assertIsNotNone(box, "Expected the region still drawn")
        self.assertAlmostEqual(box[2], 25.0, places=4, msg=f"region drawn as {box}")
        self.assertAlmostEqual(box[3], 10.0, places=4, msg=f"region drawn as {box}")

    def drawn_region_boxes(self):
        """The bounding boxes (x0, y0, x1, y1) of every non-empty region shading in the scene: the
        regions' and the selected regions' (both SoSketchFaces)."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(coin.SoType.fromName(coin.SbName("SoSketchFaces")))
        search.setInterest(coin.SoSearchAction.ALL)
        search.setSearchingAll(True)
        search.apply(FreeCADGui.ActiveDocument.ActiveView.getSceneGraph())
        boxes = []
        paths = search.getPaths()
        for i in range(paths.getLength()):
            action = coin.SoGetBoundingBoxAction(coin.SbViewportRegion())
            action.apply(paths[i].getTail())
            box = action.getBoundingBox()
            if not box.isEmpty():
                low, high = box.getMin().getValue(), box.getMax().getValue()
                boxes.append((low[0], low[1], high[0], high[1]))
        return boxes

    def test_b0_selected_region_follows_the_typed_value(self):
        """ops#1392 B0 (review finding 4): after the square's bottom is typed 25 in edit, selecting
        its region shades the region drawn, 25 wide, not the 10 x 10 one of the last recompute."""
        self.add_square()
        self.start_edit()
        self.edit_from_list(10, "25", accept=True)
        self.flush_gui(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit())
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, "InternalFace1")
        self.flush_gui(200)
        boxes = self.drawn_region_boxes()
        self.assertGreaterEqual(len(boxes), 2, f"Expected the region and its selection: {boxes}")
        for box in boxes:
            self.assertAlmostEqual(box[2], 25.0, places=4, msg=f"shading drawn as {boxes}")
