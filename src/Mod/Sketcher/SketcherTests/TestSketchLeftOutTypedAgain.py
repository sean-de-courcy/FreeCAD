# SPDX-License-Identifier: LGPL-2.1-or-later

"""FreeCAD-CH ops#1612: a dimension whose edit was left out, in a file or by the edit before, is set again.
The solver starts from the length that the drawing has there (notes/left-out-value-typed-again-1612.md)."""

import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

# the module, not its class: a class named here would run its own tests again
from SketcherTests import TestSketchFollowingConstraint as Following

V = App.Vector
C = Sketcher.Constraint


def gap(sk):
    return (sk.getPoint(6, 1) - sk.getPoint(8, 2)).Length


def save_left_out(doc, sk, folder):
    """The file as fork-2.4.3 and before save it: `gap` is 25.5, left out, and the figure has 42.5. `sk` is the
    notched slot of TestSketchFollowingConstraint. The document it opens again."""
    drawn = sk.Geometry
    sk.setDatum("gap", App.Units.Quantity(25.5, App.Units.Length))
    doc.recompute()
    sk.Geometry = drawn
    for obj in doc.Objects:
        obj.purgeTouched()
    path = os.path.join(folder, "leftout.FCStd")
    doc.saveAs(path)
    App.closeDocument(doc.Name)
    return App.openDocument(path)


class TestSketchLeftOutTypedAgain(unittest.TestCase):
    _slot = Following.TestSketchFollowingConstraint
    _sketch = _slot._sketch
    _set = _slot._set
    _solved = _slot._solved
    _direction = _slot._direction
    _holds = _slot._holds
    _figure = _slot._figure
    _same = _slot._same
    _notched_slot = _slot._notched_slot

    def setUp(self):
        self.doc = App.newDocument("SketchLeftOutTypedAgain")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _saved(self):
        folder = tempfile.mkdtemp(prefix="leftout")
        self.addCleanup(os.rmdir, folder)
        path = os.path.join(folder, "leftout.FCStd")
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        App.closeDocument(self.doc.Name)  # a subtest before has its slot in it
        self.doc = App.newDocument("SketchLeftOutTypedAgain")
        self.doc = save_left_out(self.doc, self._notched_slot(), folder)
        self.doc.UndoMode = 1
        sk = self.doc.getObject("Sketch")
        self.doc.recompute()
        self._is_left_out(sk, 42.5)
        return sk

    def _triangle(self):
        """4, 3 and 5 long: `upright` is the 3 and `side` the 5"""
        sk = self._sketch(
            [
                Part.LineSegment(V(0, 0, 0), V(4, 0, 0)),
                Part.LineSegment(V(4, 0, 0), V(4, 3, 0)),
                Part.LineSegment(V(4, 3, 0), V(0, 0, 0)),
            ],
            [
                C("Coincident", 0, 2, 1, 1),
                C("Coincident", 1, 2, 2, 1),
                C("Coincident", 2, 2, 0, 1),
                C("Coincident", 0, 1, -1, 1),
                C("Horizontal", 0),
                C("Distance", 0, 4.0),
                C("Distance", 1, 3.0),
            ],
        )
        sk.renameConstraint(6, "upright")
        sk.renameConstraint(sk.addConstraint(C("Distance", 2, 5.0)), "side")
        self.doc.recompute()
        return sk

    def _is_left_out(self, sk, length):
        self.assertAlmostEqual(gap(sk), length, 6)
        self.assertNotEqual(list(sk.ConflictingConstraints), [])

    def _is_applied(self, sk, value, before):
        """only line 6 has moved, by as much as the gap changed"""
        self._solved(sk)
        self._holds(sk)
        self.assertAlmostEqual(gap(sk), value, 6)
        after = self._figure(sk)
        rest = [i for i in range(len(before)) if i not in (12, 13)]  # both ends of line 6
        self._same([after[i] for i in rest], [before[i] for i in rest])

    def testStaysAsSaved(self):
        sk = self._saved()
        before = self._figure(sk)
        for _ in range(2):
            sk.touch()
            self.doc.recompute()
            self._is_left_out(sk, 42.5)
            self._same(self._figure(sk), before)

    def testTheSavedValueTypedAgain(self):
        """as the first edit after opening, where nothing was solved yet, and after a recompute that solved"""
        for solved in (False, True):
            with self.subTest(solved=solved):
                sk = self._saved()
                before = self._figure(sk)
                if solved:
                    sk.touch()
                    self.doc.recompute()
                    self._is_left_out(sk, 42.5)
                self._set(sk, "gap", 25.5)
                self._is_applied(sk, 25.5, before)

    def testUndone(self):
        """the saved figure comes back and stays, and the redo applies the value again"""
        sk = self._saved()
        before = self._figure(sk)
        self.doc.openTransaction("again")
        self._set(sk, "gap", 25.5)
        self.doc.commitTransaction()
        self._is_applied(sk, 25.5, before)
        self.doc.undo()
        for _ in range(2):
            sk.touch()
            self.doc.recompute()
            self._is_left_out(sk, 42.5)
            self._same(self._figure(sk), before)
        self.doc.redo()
        self.doc.recompute()
        self._is_applied(sk, 25.5, before)

    def testAnotherValueThenTheSavedOneTwice(self):
        """the first time the saved figure comes back (ops#1551); once more is an edit (ops#1557)"""
        for value in (42.5, 34.0, 20.0):
            with self.subTest(first=value):
                sk = self._saved()
                before = self._figure(sk)
                self._set(sk, "gap", value)
                self._is_applied(sk, value, before)
                self._set(sk, "gap", 25.5)
                self._is_left_out(sk, 42.5)
                self._set(sk, "gap", 25.5)
                self._is_applied(sk, 25.5, before)

    def testRightAfterARefusedValue(self):
        """in a session: a gap of 200 is not reached and left out, 25.5 then is reached"""
        sk = self._notched_slot()
        before = self._figure(sk)
        self._set(sk, "gap", 200.0)
        self._is_left_out(sk, 42.5)
        self._set(sk, "gap", 25.5)
        self._is_applied(sk, 25.5, before)

    def testAValueWithoutAFigure(self):
        """a triangle of 4, 3 and 9: set twice, it is left out twice and the triangle stays; 6 is taken"""
        sk = self._triangle()
        before = self._figure(sk)
        for _ in range(3):
            self._set(sk, "side", 9.0)
            self.assertEqual(len(sk.ConflictingConstraints), 1)
            self._same(self._figure(sk), before)
            sk.touch()  # nor does a recompute take the length read for an edit
            self.doc.recompute()
            self._same(self._figure(sk), before)
            self.assertAlmostEqual(sk.getDatum("side").Value, 9.0, 9)
        self._set(sk, "side", 6.0)
        self._solved(sk)
        self.assertAlmostEqual(sk.Geometry[2].length(), 6.0, 6)
        self.assertGreater(sk.getPoint(1, 2).y, 0)

    def testTwoLeftOut(self):
        """With the 9 left out, 3.5 for the upright is left out too: no length is read, and the triangle stays.
        A side of 6 then fits both"""
        sk = self._triangle()
        before = self._figure(sk)
        self._set(sk, "side", 9.0)
        for _ in range(2):
            self._set(sk, "upright", 3.5)
            self.assertEqual(len(sk.ConflictingConstraints), 2)
            self._same(self._figure(sk), before)
        self._set(sk, "side", 6.0)
        self._solved(sk)
        for geo, length in ((0, 4.0), (1, 3.5), (2, 6.0)):
            self.assertAlmostEqual(sk.Geometry[geo].length(), length, 6)

    def testAPointAcrossItsLine(self):
        """10 beside a line, a 12 left out, then drawn on the line's other side: the 10 read there is no figure of
        this dimension, and the 12 is left out again"""
        sk = self._sketch(
            [Part.LineSegment(V(0, 0, 0), V(20, 0, 0)), Part.LineSegment(V(20, 0, 0), V(5, 10, 0))],
            [
                C("Coincident", 0, 1, -1, 1),
                C("Horizontal", 0),
                C("DistanceX", 0, 1, 0, 2, 20.0),
                C("Coincident", 0, 2, 1, 1),
                C("DistanceX", 1, 2, 1, 1, 15.0),
                C("Distance", 1, 325**0.5),
            ],
        )
        sk.renameConstraint(sk.addConstraint(C("Distance", 1, 2, 0, 10.0)), "side")
        self._set(sk, "side", 12.0)
        drawn = sk.Geometry
        drawn[1] = Part.LineSegment(V(20, 0, 0), V(5, -10, 0))
        sk.Geometry = drawn
        self._set(sk, "side", 12.0)
        self.assertNotEqual(list(sk.ConflictingConstraints), [])
        self._same([sk.getPoint(1, 2)], [V(5, -10, 0)])

    def testTheOtherSign(self):
        """the gap as a DistanceX of -42.5, -200 left out: 25.5 turns it round, as after any other edit"""
        sk = self._notched_slot()
        sk.delConstraint(sk.getIndexByName("gap"))
        sk.renameConstraint(sk.addConstraint(C("DistanceX", 6, 1, 8, 2, -42.5)), "gap")
        self.doc.recompute()
        self._set(sk, "gap", -200.0)
        self._is_left_out(sk, 42.5)
        self._set(sk, "gap", 25.5)
        self._solved(sk)
        self.assertAlmostEqual(sk.getPoint(8, 2).x - sk.getPoint(6, 1).x, 25.5, 6)
