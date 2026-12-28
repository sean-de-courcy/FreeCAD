# SPDX-License-Identifier: LGPL-2.1-or-later

"""A sketch saved with constraints left out, in the sketch editor (FreeCAD-CH, ops#1557).

The rule and the figure are TestSketchHeldAsSaved's: a slot 20 wide whose used geometry went to 21 wide
and up by 0.5, saved as drawn with the edit left out. Here what the user does with it:

- the sketch opened and closed: as saved, with no undo step and no change mark
- a value typed and given up with Esc: as saved
- a line dragged: as saved
- the dimension changed, or a constraint switched off and on as the warning says: everything is solved;
  one undo brings the saved state back
- the warning: once in the report view, with what helps. It interrupts nobody, since nothing got worse
  (ops#1455: one message for a recompute, only for what got worse; those tests are skipped in a build
  without it)

The file is as an older release saved it: warned, without the sentence this release adds.
Off screen: QT_QPA_PLATFORM=offscreen and QT_QPA_FONTDIR, a fresh FREECAD_USER_HOME."""

import os
import re
import tempfile
import unittest
import zipfile

import FreeCAD
import Part

# The modules, not their classes: a class named here would run its own tests again
from SketcherTests import TestDimensionInPlaceGui as inplace
from SketcherTests import TestSketchHeldAsSaved as held
from SketcherTests.GuiTestCase import FreeCADGui, QtCore, QtGui, SketcherGuiTestCase

try:
    from PySide6.QtTest import QTest
except ImportError:
    QTest = None

V = FreeCAD.Vector
UNSOLVED = "Sketch could not be solved"
SENTENCE = re.compile(r"This was so before, and nothing.*?to apply them", re.DOTALL)
CAMERA = """#Inventor V2.1 ascii
OrthographicCamera {
  viewportMapping ADJUST_CAMERA
  position 25 15 100
  orientation 0 0 1 0
  nearDistance 1
  farDistance 200
  aspectRatio 1
  focalDistance 100
  height 80
}
"""


class TestSketchHeldAsSavedGui(SketcherGuiTestCase):
    # the figure, and what must hold of it
    _figure = held.TestSketchHeldAsSaved
    close = _figure.close
    used = _figure.used
    move_used = _figure.move
    draw = _figure.draw
    reopen = _figure.reopen
    recompute = _figure.recompute
    across = _figure.across
    isAsSaved = _figure.isAsSaved
    isApplied = _figure.isApplied

    # the constraint list, and the value field at a dimension's label
    _fields = inplace.TestDimensionInPlaceGui
    constraint_list_item = _fields.constraint_list_item
    label_point = _fields.label_point
    edit_in_place = _fields.edit_in_place
    answer_fields = _fields.answer_fields
    answer = _fields.answer
    wait_answered = _fields.wait_answered

    def setUp(self):
        super().setUp()
        self.doc = None
        self.answerers = []
        if QTest is None:
            self.skipTest("PySide6.QtTest isn't available")
        if not QtGui.QFontDatabase.families():
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")
        self.dir = tempfile.mkdtemp(prefix="heldgui")
        self.files = 0
        self.addCleanup(self.remove_files)
        FreeCADGui.getMainWindow().show()
        FreeCADGui.activateWorkbench("SketcherWorkbench")
        FreeCADGui.Selection.clearSelection()

    def tearDown(self):
        for state in self.answerers:
            state["stop"] = True
        super().tearDown()

    def remove_files(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def end(self):
        """the document closed, for the next one of the same test"""
        self.cleanup_gui_document(self.doc)
        self.doc = None

    @property
    def sketch(self):
        return self.doc.Slot

    @property
    def gdoc(self):
        return FreeCADGui.getDocument(self.doc.Name)

    # -- the file

    def saved(self, line=False):
        """The file of an older release, opened: the slot as drawn, warned. With `line`, a line from
        (50, 0) to (60, 0) beside it that nothing holds."""
        self.draw()
        drawn = self.sketch.Geometry
        self.move_used(held.UP, held.WIDER)
        self.doc.recompute()
        self.sketch.Geometry = drawn
        if line:
            free = Part.LineSegment(V(50, 0, 0), V(60, 0, 0))
            self.line = self.sketch.addGeometry(free, True)
        self.reopen()
        self.recompute()
        self.isAsSaved()
        self.reopen()
        path = self.doc.FileName
        self.close()
        self.flush_gui(50)
        self.without_the_sentence(path)
        self.open(path)
        self.assertIn("Warning", self.sketch.State)
        self.assertIn(UNSOLVED, self.sketch.getStatusString())
        self.assertNotIn(held.KEPT, self.sketch.getStatusString())
        self.is_untouched("on opening the file")

    def solved(self):
        """An ordinary file: the slot as drawn, with nothing left out"""
        self.draw()
        self.reopen()
        self.flush_gui(100)
        self.assertNotIn("Warning", self.sketch.State)
        self.is_untouched("on opening the file")

    def open(self, path):
        self.doc = FreeCAD.openDocument(path)
        self.doc.UndoMode = 1
        self.flush_gui(100)

    def without_the_sentence(self, path):
        with zipfile.ZipFile(path) as z:
            entries = [(name, z.read(name)) for name in z.namelist()]
        count = 0
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in entries:
                if name == "Document.xml":
                    text, count = SENTENCE.subn("", data.decode("utf-8"))
                    data = text.encode("utf-8")
                z.writestr(name, data)
        self.assertEqual(count, 1, "Expected the sentence once in the saved file")

    # -- the editor

    def enter(self):
        self.gdoc.setEdit(self.sketch.Name)
        self.pump(200)
        self.assertIsNotNone(self.gdoc.getInEdit(), "Expected sketch edit mode")
        self.view = self.gdoc.ActiveView
        self.fix_view_height(self.view)
        self.set_camera(self.view, CAMERA)
        self.viewport = self.view.graphicsView().viewport()

    def leave(self, accept=True):
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog, "Expected the sketch's dialog")
        dialog.accept() if accept else dialog.reject()
        self.flush_gui(300)
        self.assertIsNone(self.gdoc.getInEdit(), "Expected the edit closed")

    def look(self):
        self.enter()
        self.leave()

    def type_width(self, text, escape=False):
        """The slot's width opened from the constraint list, `text` typed, then Esc or OK"""
        view, item = self.constraint_list_item(self.across())
        seen = {"waited": 0, "others": []}

        def answer():
            dialog = QtGui.QApplication.activeModalWidget()
            box = dialog.findChild(QtGui.QAbstractSpinBox, "labelEdit") if dialog else None
            if box is None:
                if dialog is not None:  # a message instead of the field: it would block the run
                    seen["others"].append(dialog.metaObject().className())
                    dialog.reject()
                seen["waited"] += 50
                if seen["waited"] < 6000:
                    QtCore.QTimer.singleShot(50, answer)
                return
            line = box.findChild(QtGui.QLineEdit)
            line.selectAll()
            QTest.keyClicks(line, text)
            seen["text"] = line.text()
            if not escape:
                dialog.accept()
                return
            QTest.keyClick(line, QtCore.Qt.Key_Escape)
            seen["open"] = dialog.isVisible()
            if seen["open"]:
                dialog.reject()

        QtCore.QTimer.singleShot(50, answer)
        view.itemActivated.emit(item)
        self.assertTrue(self.wait_until(lambda: "text" in seen, 7000), f"Expected the field: {seen}")
        self.assertEqual(seen["others"], [])
        self.assertTrue(seen["text"].startswith(text), seen["text"])
        self.assertFalse(seen.get("open", False), "Esc left the field open")
        self.flush_gui(100)
        self.assertFalse(self.doc.HasPendingTransaction, "Expected no step left open")

    def screen(self, x, y):
        """The viewport point where the mouse is at (x, y) of the sketch. In a view taller than wide
        getPointOnScreen is off by the ratio of its sides: corrected until a click there would land on
        the point (as TestAutoConstraintsGui.screen_point)."""
        target = V(x, y, 0)
        guess = V(target)
        for _ in range(20):
            hit = self.view.getPointOnFocalPlane(self.view.getPointOnScreen(guess))
            error = V(target.x - hit.x, target.y - hit.y, 0)
            if error.Length < 1e-6:
                break
            guess += error
        return self.viewport_to_qpoint(self.view, self.viewport, self.view.getPointOnScreen(guess))

    def drag(self, start, end):
        left, none = QtCore.Qt.LeftButton, QtCore.Qt.NoButton
        points = [
            self.screen(*(a + (b - a) * k / 5 for a, b in zip(start, end))) for k in range(6)
        ]
        self.move(self.viewport, points[0])
        self.send_mouse(self.viewport, QtCore.QEvent.MouseButtonPress, points[0], left, left)
        for point in points[1:]:
            self.send_mouse(self.viewport, QtCore.QEvent.MouseMove, point, none, left)
            self.pump(40)
        self.send_mouse(self.viewport, QtCore.QEvent.MouseButtonRelease, points[-1], left, none)
        self.pump(150)

    def run_command(self, name):
        FreeCADGui.runCommand(name)
        self.flush_gui(200)

    # -- what must hold

    def is_as_drawn(self):
        """the slot where the file has it, asked without a recompute, and its solid"""
        left, right, arc, top = self.sketch.Geometry[:4]
        for point, x, y in (
            (left.StartPoint, -held.R, 0),
            (left.EndPoint, -held.R, held.TOP),
            (right.StartPoint, held.R, 0),
            (right.EndPoint, held.R, held.TOP),
            (top.StartPoint, -held.R, held.TOP),
            (top.EndPoint, held.R, held.TOP),
            (arc.Center, 0, 0),
        ):
            self.assertLess((point - V(x, y, 0)).Length, 1e-9)
        self.assertAlmostEqual(arc.Radius, held.R, 9)
        self.assertAlmostEqual(self.sketch.Constraints[self.across()].Value, 2 * held.R, 9)
        self.assertTrue(self.doc.Solid.isValid(), self.doc.Solid.getStatusString())
        self.assertAlmostEqual(self.doc.Solid.Shape.Volume, held.VOLUME, 6)

    def traces(self):
        """what an edit leaves behind: undo, redo, the change mark, the objects to recompute"""
        touched = [o.Name for o in self.doc.Objects if "Touched" in o.State]
        return list(self.doc.UndoNames), list(self.doc.RedoNames), self.gdoc.Modified, touched

    def is_untouched(self, when):
        self.assertEqual(self.traces(), ([], [], False, []), when)

    # -- it stays

    def testOpenedAndClosed(self):
        """with the panel's Close, and with its Cancel"""
        for accept in (True, False):
            with self.subTest(accept=accept):
                self.saved()
                self.enter()
                self.is_as_drawn()
                self.leave(accept)
                self.is_as_drawn()
                self.is_untouched("after the sketch was opened and closed")
                self.recompute()
                self.isAsSaved()
            self.end()

    def testTypedThenEscape(self):
        """another value, and the same one: at once, once closed, and after a full recompute"""
        for text in ("18", "20"):
            with self.subTest(text=text):
                self.saved()
                self.enter()
                self.type_width(text, escape=True)
                self.is_as_drawn()
                self.leave()
                self.is_as_drawn()
                self.recompute()
                self.isAsSaved()
            self.end()

    def testEscapeLeavesNoMoreThanInAnOrdinarySketch(self):
        """The steps and marks after Esc and Close are those of a sketch with nothing left out. (The
        dialog of the constraint list recomputes the sketch on Esc, in every sketch.)"""
        left = []
        for file in (self.solved, self.saved):
            file()
            self.enter()
            self.type_width("18", escape=True)
            self.leave()
            left.append(self.traces())
            self.end()
        self.assertEqual(left[1], left[0])

    def testTypedAtTheLabelThenEscape(self):
        """The value field at the dimension's label: no step, no mark. Off screen the label can't be
        picked: skipped there"""
        self.saved()
        self.enter()
        self.edit_in_place(self.across(), [{"text": "18", "key": QtCore.Qt.Key_Escape}])
        self.is_as_drawn()
        self.leave()
        self.is_as_drawn()
        self.is_untouched("after a value typed at the label and Esc")
        self.recompute()
        self.isAsSaved()

    def testADrag(self):
        """a line beside the slot dragged by its end: the line follows, the slot stays. It is one
        undo step; the undo brings the line's end and every value back, the redo the drag"""
        self.saved(line=True)
        rules = len(self.sketch.Constraints)
        values = [c.Value for c in self.sketch.Constraints]
        end = self.sketch.Geometry[self.line].EndPoint
        self.enter()
        self.drag((60, 0), (60, 9))
        self.assertLess((self.sketch.Geometry[self.line].EndPoint - V(60, 9, 0)).Length, 0.5)
        self.assertEqual(len(self.sketch.Constraints), rules, "the drag added a constraint")
        self.is_as_drawn()
        self.leave()
        self.assertEqual(self.doc.UndoNames, ["Drag Point"])
        dragged = self.sketch.Geometry[self.line].EndPoint
        for action, there, undos, redos in (
            (self.doc.undo, end, [], ["Drag Point"]),
            (self.doc.redo, dragged, ["Drag Point"], []),
        ):
            action()
            self.flush_gui(100)
            self.assertEqual((self.doc.UndoNames, self.doc.RedoNames), (undos, redos))
            self.assertLess((self.sketch.Geometry[self.line].EndPoint - there).Length, 1e-9)
            self.assertEqual([c.Value for c in self.sketch.Constraints], values)
            self.is_as_drawn()
        self.recompute()
        self.isAsSaved()

    # -- a change applies all of it

    def testAnotherValue(self):
        """18 typed and OK: solved as without the hold, in one step. Undo: as saved. Redo: solved."""
        self.saved()
        self.enter()
        self.type_width("18")
        self.assertEqual(list(self.doc.UndoNames), ["Modify sketch constraints"])
        self.leave()
        self.isApplied(across=18.0)
        self.assertEqual(len(self.doc.UndoNames), 1)
        self.run_command("Std_Undo")
        self.assertEqual(list(self.doc.UndoNames), [])
        self.recompute()
        self.isAsSaved()
        self.run_command("Std_Redo")
        self.recompute()
        self.isApplied(across=18.0)

    def testUndoneInTheEditor(self):
        """18 typed and OK, then Undo with the sketch still open"""
        self.saved()
        self.enter()
        self.type_width("18")
        self.run_command("Std_Undo")
        self.assertIsNotNone(self.gdoc.getInEdit(), "the undo closed the sketch")
        self.is_as_drawn()
        self.leave()
        self.recompute()
        self.isAsSaved()

    def testWhatTheWarningSaysHelps(self):
        """a constraint switched off and on with the editor's command"""
        self.saved()
        self.recompute()
        self.assertIn("switch a constraint off and on", self.sketch.getStatusString())
        self.enter()
        for active in (False, True):
            FreeCADGui.Selection.clearSelection()
            name = f"Constraint{self.across() + 1}"
            FreeCADGui.Selection.addSelection(self.doc.Name, self.sketch.Name, name)
            self.run_command("Sketcher_ToggleActiveConstraint")
            self.assertEqual(self.sketch.Constraints[self.across()].IsActive, active)
        self.leave()
        self.isApplied()

    # -- what the user is told

    def report(self):
        self.flush_gui(100)
        for view in FreeCADGui.getMainWindow().findChildren(QtGui.QTextEdit):
            if view.metaObject().className() == "Gui::DockWnd::ReportOutput":
                return view.toPlainText()
        self.fail("no Report view")

    def said(self, action):
        """how often `action` writes the new words to the report view"""
        before = self.report()
        action()
        return self.report()[len(before) :].count(held.KEPT)

    def pop_ups(self, edit):
        """the messages `edit` and the recompute after it raise"""
        try:
            from PartDesignTests import TestProblemMessagesGui as messages
        except ImportError:
            self.skipTest("this build has no single message for a recompute (ops#1455)")
        return messages.TestProblemMessagesGui.popUps(self, edit)

    def testTheWarningIsSaidOnce(self):
        """At the first recompute, where the text is new. Not again: not at the next recompute, nor
        when the sketch is opened and closed. The mark keeps it, one sentence, once."""
        self.saved()
        self.assertEqual(self.said(self.recompute), 1)
        self.assertEqual(self.said(self.recompute), 0)
        self.assertEqual(self.said(self.look), 0)
        self.recompute()
        self.isAsSaved()
        text = self.sketch.getStatusString()
        self.assertEqual(text.count(UNSOLVED), 1, text)
        self.assertEqual(text.count(held.KEPT), 1, text)

    def testTheWarningInterruptsNobody(self):
        """nothing got worse: no message at the open, at a recompute, or after the editor"""
        self.saved()
        path = self.doc.FileName
        self.close()
        self.flush_gui(50)
        self.assertEqual(self.pop_ups(lambda: self.open(path)), [])
        self.assertEqual(self.pop_ups(self.recompute), [])
        self.assertEqual(self.pop_ups(self.look), [])
        self.isAsSaved()

    def testOneMessageForWhatTheEditBreaks(self):
        """18 typed: the sketch is solved, its outline is open, the solid fails. One message, of the
        solid; the sketch's warning is gone."""
        self.saved()

        def edit():
            self.enter()
            self.type_width("18")
            self.leave()

        raised = self.pop_ups(edit)
        self.isApplied(across=18.0)
        self.assertFalse(self.doc.Solid.isValid(), "the fixture's solid no longer fails")
        self.assertEqual(len(raised), 1, raised)
        self.assertIn("Solid", raised[0])
        self.assertNotIn(held.KEPT, raised[0])


if __name__ == "__main__":
    unittest.main()
