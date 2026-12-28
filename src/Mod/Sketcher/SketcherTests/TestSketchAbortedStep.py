# SPDX-License-Identifier: LGPL-2.1-or-later

"""An aborted step leaves a sketch as an undo of the same step does (FreeCAD-CH, ops#1555).

An abort rolled the sketch's properties back, but unlike undo and redo it did not tell the sketch: the
solver kept the step that was given up, so the sketch named conflicts it no longer had. The dialog of
a dimension aborts on Esc, a drawing tool on a cancelled step."""

import unittest

import FreeCAD as App
import Part
import Sketcher
from FreeCAD import Vector as V

C = Sketcher.Constraint


class TestSketchAbortedStep(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("AbortedStep")
        self.doc.UndoMode = 1
        self.sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        # a 40 x 20 rectangle at the origin, with nothing free
        corners = [V(0, 0, 0), V(40, 0, 0), V(40, 20, 0), V(0, 20, 0)]
        self.sk.addGeometry(
            [Part.LineSegment(corners[i], corners[(i + 1) % 4]) for i in range(4)]
        )
        self.sk.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
        self.sk.addConstraint([C("Horizontal", 0), C("Horizontal", 2)])
        self.sk.addConstraint([C("Vertical", 1), C("Vertical", 3), C("Coincident", 0, 1, -1, 1)])
        self.width = self.sk.addConstraint(C("DistanceX", 0, 1, 0, 2, 40.0))
        self.height = self.sk.addConstraint(C("DistanceY", 1, 1, 1, 2, 20.0))
        self.doc.recompute()
        self.drawn = self.state()
        self.assertEqual(self.drawn["conflicts"], [])
        self.assertEqual(self.drawn["freedom"], 0)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def state(self):
        sk = self.sk
        return {
            "conflicts": list(sk.ConflictingConstraints),
            "repeats": list(sk.RedundantConstraints),
            "freedom": sk.DoF,
            "constraints": [(c.Type, c.First, c.Second, round(c.Value, 9)) for c in sk.Constraints],
            "corners": [
                tuple(round(x, 7) for x in (g.StartPoint.x, g.StartPoint.y, g.EndPoint.x, g.EndPoint.y))
                for g in sk.Geometry
            ],
        }

    def conflict(self):
        """a second width that disagrees with the first"""
        self.sk.addConstraint(C("DistanceX", 3, 1, 1, 2, 55.0))
        self.doc.recompute()
        self.assertNotEqual(self.state()["conflicts"], [])

    def value(self):
        self.sk.setDatum(self.width, App.Units.Quantity("60 mm"))
        self.doc.recompute()
        self.assertAlmostEqual(self.sk.Geometry[0].length(), 60, 6)

    def deleted(self):
        self.sk.delGeometry(2)
        self.doc.recompute()
        self.assertGreater(self.state()["freedom"], 0)

    def added(self):
        self.sk.addGeometry(Part.LineSegment(V(50, 0, 0), V(60, 5, 0)))
        self.sk.addConstraint(C("Horizontal", 4))
        self.doc.recompute()
        self.assertEqual(self.state()["freedom"], 3)

    STEPS = ("conflict", "value", "deleted", "added")

    def testAsBeforeTheStep(self):
        """at once, and after the next recompute"""
        for step in self.STEPS:
            with self.subTest(step=step):
                self.doc.openTransaction(step)
                getattr(self, step)()
                self.doc.abortTransaction()
                self.assertEqual(self.state(), self.drawn)
                self.sk.touch()
                self.doc.recompute()
                self.assertEqual(self.state(), self.drawn)

    def testAsAnUndo(self):
        for step in self.STEPS:
            with self.subTest(step=step):
                self.doc.openTransaction(step)
                getattr(self, step)()
                self.doc.commitTransaction()
                self.doc.undo()
                undone = self.state()
                self.doc.openTransaction(step)
                getattr(self, step)()
                self.doc.abortTransaction()
                self.assertEqual(self.state(), undone)

    def testOpensNoStep(self):
        """the solve after the abort is no step of its own, and the steps before it stay"""
        self.doc.openTransaction("Width")
        self.value()
        self.doc.commitTransaction()
        steps = self.doc.UndoNames
        self.doc.openTransaction("Given up")
        self.conflict()
        self.doc.abortTransaction()
        self.assertFalse(self.doc.HasPendingTransaction)
        self.assertEqual(self.doc.UndoNames, steps)
        self.doc.undo()
        self.assertEqual(self.state(), self.drawn)
        # and the steps after it
        again = self.doc.RedoNames
        self.assertEqual(len(again), 1)
        self.doc.openTransaction("Given up too")
        self.conflict()
        self.doc.abortTransaction()
        self.assertEqual(self.doc.RedoNames, again)
        self.doc.redo()
        self.assertAlmostEqual(self.sk.Geometry[0].length(), 60, 6)


if __name__ == "__main__":
    unittest.main()
