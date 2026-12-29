# SPDX-License-Identifier: LGPL-2.1-or-later

"""The mark of a line that a recompute turned to a guessed side, accepted in the open sketch
(FreeCAD-CH, ops#1455, ops#1486).

The status line names the constraints, "Lines turned, check constraints (2): ", with the link "Accept".
A click on it accepts them all in one undo step, and moves nothing. Only the link does: no command
accepts what the line may not show. It takes a click once it has offered the same constraints for the
double-click time. The mark itself is TestSketchSaddleStart's (T33 to T40).

Designed geometry, TestSketchSaddleStart's: a line 10 long from the far end of a used edge, parallel to
it; the edge's source turns a right angle.
Off screen: QT_QPA_PLATFORM=offscreen and QT_QPA_FONTDIR, a fresh FREECAD_USER_HOME."""

import re
import unittest

import FreeCAD
import Part
import Sketcher

from chshell import formcheck

# The module, not its class: a class named here would run its own tests again
from SketcherTests import TestSketchSaddleStart as saddle
from SketcherTests.GuiTestCase import FreeCADGui, QtCore, QtGui, SketcherGuiTestCase

try:
    from PySide6.QtTest import QTest
except ImportError:
    QTest = None

V = FreeCAD.Vector
C = Sketcher.Constraint
COMMAND = "Sketcher_UseClosestReferenceMatches"
STEP = "Accept turned lines"
MATCH = "Use closest reference matches"
TURNED = re.compile(r"Lines turned, check constraints \(([^)]*)\)")


class TestSketchTurnedMarkGui(SketcherGuiTestCase):
    # the marked sketch, and what must hold of it
    _marks = saddle.TestSketchSaddleStart
    assertAt = _marks.assertAt
    _turn = _marks._turn
    _stored = _marks._stored
    _farLine = _marks._farLine
    _guessed = _marks._guessed
    _marked = _marks._marked
    _unmarked = _marks._unmarked
    _again = _marks._again
    _reopened = _marks._reopened
    _along = _marks._along
    _told = _marks._told

    def setUp(self):
        super().setUp()
        self.doc = None
        if QTest is None:
            self.skipTest("PySide6.QtTest isn't available")
        if not QtGui.QFontDatabase.families():
            self.skipTest("Qt has no fonts; off screen, set QT_QPA_FONTDIR")
        FreeCADGui.getMainWindow().show()
        self.doc = FreeCAD.newDocument("SketchTurnedMark")
        self.doc.UndoMode = 1
        FreeCADGui.Selection.clearSelection()

    # -- the editor

    def enter(self, sketch):
        FreeCADGui.getDocument(self.doc.Name).setEdit(sketch.Name)
        self.flush_gui(200)
        self.assertIsNotNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected sketch edit mode")

    def leave(self):
        FreeCADGui.ActiveDocument.resetEdit()
        self.flush_gui(200)
        self.assertIsNone(FreeCADGui.ActiveDocument.getInEdit(), "Expected the edit closed")

    def run_command(self, name):
        FreeCADGui.runCommand(name)
        self.flush_gui(200)

    def link(self):
        found = FreeCADGui.getMainWindow().findChildren(QtGui.QLabel, "labelStatusLink")
        self.assertTrue(found, "no status line")
        return found[-1]

    def status(self):
        """the label that names the turned lines"""
        labels = FreeCADGui.getMainWindow().findChildren(QtGui.QLabel)
        found = [label for label in labels if TURNED.search(label.text())]
        self.assertEqual(len(found), 1, "the text is not there once")
        return found[0]

    def uncut(self, label):
        """All of the label shows in the dialog, and it is as large as its text needs"""
        formcheck.reveal(label)
        self.assertTrue(label.isVisible(), label.text())
        self.assertEqual(label.visibleRegion().boundingRect(), label.rect(), label.text())
        needs = label.sizeHint()
        self.assertGreaterEqual(label.height(), needs.height(), label.text())
        if not label.wordWrap():
            self.assertGreaterEqual(label.width(), needs.width(), label.text())

    def named(self):
        """the constraint numbers the status line names as turned, or none"""
        labels = FreeCADGui.getMainWindow().findChildren(QtGui.QLabel)
        found = [m for m in (TURNED.search(label.text()) for label in labels) if m]
        self.assertLessEqual(len(found), 1, "the text is there more than once")
        return [int(n) for n in re.findall(r"\d+", found[0].group(1))] if found else []

    def offers(self, sketch, *numbers):
        """The status line names these constraints, counted from 1, and offers to accept them"""
        self.assertEqual(list(sketch.getTurnedConstraints()), [n - 1 for n in numbers])
        self.assertEqual(self.named(), list(numbers))
        self.assertIn("Accept", self.link().text())

    def offers_nothing(self, sketch):
        self.assertEqual(list(sketch.getTurnedConstraints()), [])
        self.assertEqual(self.named(), [])
        self.assertNotIn("Accept", self.link().text())

    def same_place(self, sketch, before):
        for geo, ends in enumerate(before):
            for point, now in zip(ends, saddle._ends(sketch, geo)):
                self.assertAt(now, point.x, point.y)

    def click_link(self):
        self.assertTrue(self.link().isVisible(), "the link is hidden")
        QTest.mouseClick(self.link(), QtCore.Qt.LeftButton)

    def wait_for_link(self):
        """until the link takes a click: the double-click time after its text last changed"""
        self.flush_gui(QtGui.QApplication.doubleClickInterval() + 200)

    def accept(self):
        self.wait_for_link()
        self.click_link()
        self.flush_gui(200)

    def slow_double_click(self):
        """a double-click time that a slow machine does not use up between two steps of a test"""
        was = QtGui.QApplication.doubleClickInterval()
        self.addCleanup(QtGui.QApplication.setDoubleClickInterval, was)
        QtGui.QApplication.setDoubleClickInterval(3000)

    # -- accepting

    def testTheLinkAccepts(self):
        """one step; no mark and no warning, also after the edit; the line stays where it is"""
        _, sketch = self._guessed()
        there = [saddle._ends(sketch, 0)]
        self.enter(sketch)
        self.offers(sketch, 2)
        self.accept()
        self.offers_nothing(sketch)
        self.assertEqual(list(self.doc.UndoNames), [STEP])
        self.assertFalse(self.doc.HasPendingTransaction)
        self._unmarked(sketch)
        self.same_place(sketch, there)
        self.leave()
        self._again(sketch)
        self._unmarked(sketch)
        self.same_place(sketch, there)

    def testAnEarlyClickDoesNothing(self):
        """before the double-click time is over: no step, and the mark stays; after it a click accepts"""
        self.slow_double_click()
        _, sketch = self._guessed()
        self.enter(sketch)
        self.offers(sketch, 2)
        self.click_link()
        self.flush_gui(200)
        self.offers(sketch, 2)
        self.assertEqual(list(self.doc.UndoNames), [])
        self.accept()
        self.offers_nothing(sketch)
        self.assertEqual(list(self.doc.UndoNames), [STEP])

    def testTheCommandLeavesTheMark(self):
        """The command takes reference matches only: with a mark alone it does nothing, also once the
        link would take a click"""
        _, sketch = self._guessed()
        self.enter(sketch)
        self.wait_for_link()
        self.run_command(COMMAND)
        self.offers(sketch, 2)
        self.assertEqual(list(self.doc.UndoNames), [])
        self.assertFalse(self.doc.HasPendingTransaction)

    def testTwoLinesInOneStep(self):
        """each named by its constraint's number; both accepted at once, one undo brings both back"""
        second = (
            Part.LineSegment(V(10, 0, 0), V(0, 0, 0)),
            [C("Coincident", 1, 1, -3, 2), C("Parallel", 1, -3), C("Distance", 1, 10)],
        )
        _, sketch = self._guessed(second)
        there = [saddle._ends(sketch, geo) for geo in (0, 1)]
        self.enter(sketch)
        self.offers(sketch, 2, 5)
        self.accept()
        self.offers_nothing(sketch)
        self.assertEqual(list(self.doc.UndoNames), [STEP])
        self.same_place(sketch, there)
        self.run_command("Std_Undo")
        self.offers(sketch, 2, 5)

    def testEightLines(self):
        """The line names all eight, five to a line and uncut; one click accepts them all. All are as
        long as the edge: another length has no turned solution at the drawn end, and is solved around
        with its conflict named"""
        more = [
            (
                Part.LineSegment(V(10, 0, 0), V(0, 0, 0)),
                [C("Coincident", geo, 1, -3, 2), C("Parallel", geo, -3), C("Distance", geo, 10)],
            )
            for geo in range(1, 8)
        ]
        _, sketch = self._guessed(*more)
        there = [saddle._ends(sketch, geo) for geo in range(8)]
        self.enter(sketch)
        self.offers(sketch, *(3 * geo + 2 for geo in range(8)))
        label = self.status()
        self.assertIn("(\n2, 5, 8, 11, 14,\n17, 20, 23):", label.text())
        self.flush_gui(500)  # the card grows to the text after it is set
        for widget in (label, self.link()):
            self.uncut(widget)
        self.accept()
        self.offers_nothing(sketch)
        self.assertEqual(list(self.doc.UndoNames), [STEP])
        self.same_place(sketch, there)

    def testUndoAndRedo(self):
        """in the open sketch: the mark and its text come back, and go again"""
        _, sketch = self._guessed()
        there = [saddle._ends(sketch, 0)]
        self.enter(sketch)
        self.accept()
        for _ in range(2):
            self.run_command("Std_Undo")
            self.offers(sketch, 2)
            self.same_place(sketch, there)
            self.run_command("Std_Redo")
            self.offers_nothing(sketch)
            self.same_place(sketch, there)
        self.run_command("Std_Undo")
        self.leave()
        self._again(sketch)
        self._marked(sketch)

    def testAcceptedIsSaved(self):
        """accepted, saved and opened: no mark, no text, nothing of it in the file"""
        _, sketch = self._guessed()
        there = [saddle._ends(sketch, 0)]
        self.enter(sketch)
        self.accept()
        self.leave()
        self.assertNotIn(b"Turned=", sketch.dumpPropertyContent("Constraints", Compression=0))
        sketch = self._reopened(sketch)
        self.flush_gui(100)
        self._unmarked(sketch)
        self._again(sketch)
        self._unmarked(sketch)
        self.same_place(sketch, there)
        self.enter(sketch)
        self.offers_nothing(sketch)

    def testAMarkFromAFileIsAccepted(self):
        """saved marked: the text is there in the opened file, and a click takes the mark off"""
        _, sketch = self._guessed()
        sketch = self._reopened(sketch)
        self.doc.UndoMode = 1
        self.flush_gui(100)
        self.enter(sketch)
        self.offers(sketch, 2)
        self.accept()
        self.offers_nothing(sketch)
        self.leave()
        self._again(sketch)
        self._unmarked(sketch)

    # -- what else the command and the status line do

    def _besideAMissingReference(self):
        """The marked sketch, open, with a missing reference that has a closest match. The plate is
        TestSketchClosestMatchGui's: a U whose slot is closed to a hole"""

        def wire(*points):
            return Part.makePolygon([V(x, y, 10) for x, y in points + points[:1]])

        _, sketch = self._guessed()
        plate = self.doc.addObject("Part::Feature", "Plate")
        slot = (30, 30), (20, 30), (20, 10), (10, 10), (10, 30), (0, 30)
        plate.Shape = Part.Face(wire((0, 0), (30, 0), *slot))
        self.doc.recompute()
        sketch.addExternal(plate.Name, "Face1")
        self.doc.recompute()
        self._marked(sketch)
        plate.Shape = Part.makeFace(
            [
                wire((0, 0), (30, 0), (30, 30), (0, 30)),
                wire((10, 10), (20, 10), (20, 25), (10, 25)),
            ],
            "Part::FaceMakerBullseye",
        )
        self.doc.recompute()
        self.enter(sketch)
        self.assertIn("Use the closest match", self.link().text())
        self.assertEqual(self.named(), [])
        return sketch

    def testReferencesGoFirst(self):
        """The command takes the match and leaves the mark, run again too; then the link accepts it"""
        sketch = self._besideAMissingReference()
        there = [saddle._ends(sketch, 0)]
        for _ in range(2):
            self.run_command(COMMAND)
            self.assertEqual(list(self.doc.UndoNames), [MATCH])
            self.offers(sketch, 2)
        self.accept()
        self.assertEqual(list(self.doc.UndoNames), [STEP, MATCH])
        self.offers_nothing(sketch)
        self.same_place(sketch, there)

    def testADoubleClickTakesTheMatchOnly(self):
        """The link offers to accept by the second click, which must do nothing: one step, and the mark
        stays. A click after the double-click time accepts. Two clicks, since the link acts on each
        release of the button"""
        self.slow_double_click()
        sketch = self._besideAMissingReference()
        self.click_link()
        self.click_link()
        self.flush_gui(200)
        self.assertEqual(list(self.doc.UndoNames), [MATCH])
        self.offers(sketch, 2)
        self.accept()
        self.assertEqual(list(self.doc.UndoNames), [STEP, MATCH])
        self.offers_nothing(sketch)

    def testNothingIsAcceptedBesideAConflict(self):
        """The line tells of the conflict, so its link and the command leave the mark and make no
        step; with the conflict gone the line offers to accept again"""
        _, sketch = self._guessed()
        other = sketch.addGeometry(Part.LineSegment(V(20, 20, 0), V(30, 20, 0)))
        sketch.addConstraint(C("Distance", other, 10))
        self.doc.recompute()
        self.enter(sketch)
        self.offers(sketch, 2)
        wrong = sketch.addConstraint(C("Distance", other, 12))
        self.doc.recompute()
        self.flush_gui(200)
        self.assertIn(wrong + 1, sketch.ConflictingConstraints)
        steps = list(self.doc.UndoNames)
        for attempt in (self.accept, lambda: self.run_command(COMMAND)):
            attempt()
            self.assertEqual(list(sketch.getTurnedConstraints()), [1])
            self.assertEqual(self.named(), [])
            self.assertNotIn("Accept", self.link().text())
        self.assertEqual(list(self.doc.UndoNames), steps)
        self.assertFalse(self.doc.HasPendingTransaction)
        sketch.delConstraint(wrong)
        self.doc.recompute()
        self.flush_gui(200)
        self.offers(sketch, 2)
        self.accept()
        self.offers_nothing(sketch)

    def testAnotherDocumentIsActive(self):
        """The step is made in the sketch's document, and the active one has none"""
        _, sketch = self._guessed()
        other = FreeCAD.newDocument("SketchTurnedMarkOther")
        self.addCleanup(FreeCAD.closeDocument, other.Name)
        other.UndoMode = 1
        FreeCAD.setActiveDocument(self.doc.Name)
        self.enter(sketch)
        self.offers(sketch, 2)
        FreeCAD.setActiveDocument(other.Name)
        try:
            self.wait_for_link()
            self.assertEqual(FreeCAD.ActiveDocument.Name, other.Name)
            if not self.link().isVisible():
                self.skipTest("the sketch's dialog is hidden while another document is active")
            self.click_link()
            self.flush_gui(200)
            self.assertEqual(FreeCAD.ActiveDocument.Name, other.Name)
            self.assertEqual(list(other.UndoNames), [])
            self.assertEqual(list(self.doc.UndoNames), [STEP])
            self.assertFalse(self.doc.HasPendingTransaction or other.HasPendingTransaction)
            self.offers_nothing(sketch)
        finally:
            FreeCAD.setActiveDocument(self.doc.Name)
        self.doc.undo()
        self.flush_gui(200)
        self.offers(sketch, 2)

    def testNothingTurned(self):
        """no text, and the command does nothing: no step, and what could be redone still can"""
        _, sketch = self._farLine("part", self._along, 10)
        self.doc.openTransaction("Label")
        sketch.Label = "Renamed"
        self.doc.commitTransaction()
        self.doc.undo()
        self.assertEqual(list(self.doc.RedoNames), ["Label"])
        self.enter(sketch)
        self.offers_nothing(sketch)
        self.run_command(COMMAND)
        self.offers_nothing(sketch)
        self.assertEqual(list(self.doc.UndoNames), [])
        self.assertEqual(list(self.doc.RedoNames), ["Label"])

    def testTurnedWhileTheSketchIsOpen(self):
        """the source turns: the text comes without opening the sketch again, and can be accepted"""
        turn, sketch = self._farLine("part", self._along, 10)
        self.enter(sketch)
        self.offers_nothing(sketch)
        turn(90)
        self.flush_gui(200)
        self.offers(sketch, 2)
        self.accept()
        self.offers_nothing(sketch)

    def testOneMarkEndsAsAnotherComes(self):
        """In one recompute, so as many marks as before: the line names the new one. The first edge turns
        50 degrees on, to the side that brings its line within 60 degrees of how it first ran, which ends
        its mark; the second edge turns a right angle"""
        turn, sketch = self._farLine("part", self._along, 10)
        first = self.doc.getObject("Src")
        second = self.doc.addObject("Part::Feature", "Second")
        second.Shape = Part.LineSegment(V(0, -30, 0), V(10, -30, 0)).toShape()
        self.doc.recompute()
        sketch.addExternal(second.Name, "Edge1")
        sketch.addGeometry(Part.LineSegment(V(10, -30, 0), V(0, -30, 0)))
        sketch.addConstraint(
            [C("Coincident", 1, 1, -4, 2), C("Parallel", 1, -4), C("Distance", 1, 10)]
        )
        self.doc.recompute()
        self._unmarked(sketch)
        turn(90)
        self.enter(sketch)
        self.offers(sketch, 2)
        start, stop = saddle._ends(sketch, 0)
        # it ran to -x: from +y it gets there anticlockwise, from -y clockwise
        on = 50 if stop.y > start.y else -50
        z = V(0, 0, 1)
        first.Placement = FreeCAD.Placement(V(0, 0, 0), FreeCAD.Rotation(z, 90 + on))
        second.Placement = FreeCAD.Placement(V(0, 0, 0), FreeCAD.Rotation(z, 90), V(0, -30, 0))
        self.doc.recompute()
        self.flush_gui(200)
        start, stop = saddle._ends(sketch, 0)
        self.assertLess(stop.x, start.x, "the first line did not follow its edge")
        self.offers(sketch, 5)
        self.accept()
        self.offers_nothing(sketch)


if __name__ == "__main__":
    unittest.main()
