# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH ops#1570: after an undo, a redo or an aborted step a sketch still knows how its sources
# stood when it was built, so a source that turns over next takes the figure along.
# Designed geometry: a circle at signed Distance 5 from an external line, beside its middle (DoF 0). The
# expected centre is the move's image of the drawn one.

import itertools
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
Z = V(0, 0, 1)
A, B = V(-5, 12, 0), V(3, 14, 0)  # the source's line
ACROSS = V(-2, 8, 0)


def turn(deg):
    return App.Placement(V(), App.Rotation(Z, deg), V(7, 3, 0))


# turned over about an axis across the line, and on past the circle: the line comes back reversed
OVER = App.Placement(ACROSS, App.Rotation(ACROSS, 180), V(7, 15, 0))
# turned over about X: the line keeps its direction, so nothing in the sketch shows it
MIRROR = App.Placement(V(), App.Rotation(V(1, 0, 0), 180))
# rolled about the line: the projection stays as it was
ROLL = App.Placement(V(), App.Rotation(B - A, 180), A)


class TestSketchFramesAfterUndo(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchFramesAfterUndo")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _new(self, regenerate=False, source=None):
        """A sketch on the line in a new document, with undo on; regenerate as the Gui's documents do"""
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("SketchFramesAfterUndo")
        src = self.doc.addObject("Part::Feature", "Src")
        src.Shape = source or Part.LineSegment(A, B).toShape()
        self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        self._draw("Src")
        self.doc.UndoMode = 1
        self.doc.RegenerateOnCommit = regenerate

    def _draw(self, source):
        sk = self.doc.Sketch
        sk.addExternal(source, "Edge1")
        middle = (A + B) * 0.5
        self.drawn = middle + V(ACROSS).normalize() * 5
        sk.addGeometry(Part.Circle(self.drawn, Z, 2))
        sk.addGeometry(Part.LineSegment(middle, self.drawn), True)
        sk.addConstraint(
            [
                C("Radius", 0, 2.0),
                C("Distance", 0, 3, -3, 5.0),
                C("Coincident", 1, 2, 0, 3),
                C("Symmetric", -3, 1, -3, 2, 1, 1),
                C("Perpendicular", 1, -3),
            ]
        )
        self.doc.recompute()
        self._isAt(App.Placement())

    def _step(self, change, recompute=True, abort=False):
        self.doc.openTransaction("step")
        change()
        if recompute:
            self.doc.recompute()
        self.doc.abortTransaction() if abort else self.doc.commitTransaction()

    def _place(self, move):
        self.doc.Src.Placement = move

    def _moved(self, move, **kw):
        self._step(lambda: self._place(move), **kw)

    def _radius(self, **kw):
        self._step(lambda: self.doc.Sketch.setDatum(0, 3.0), **kw)

    def _recompute(self):
        self.doc.Sketch.touch()
        self.doc.recompute()

    def _center(self):
        return self.doc.Sketch.Geometry[0].Center

    def _isDrawnAt(self, move):
        want = move.multVec(self.drawn)
        want.z = 0
        self.assertLess((self._center() - want).Length, 1e-6, (self._center(), want))

    def _isAt(self, move):
        self._isDrawnAt(move)
        self.assertEqual(self.doc.Sketch.getStatusString(), "Valid")  # right, so nothing to say

    def _takenAlong(self, before, regenerate=(False, True)):
        """After what before() does, the source turns over: the circle goes with it, and back. With each
        step recomputed only by the test, and also after it, as in the app"""
        for (name, move), regenerate in itertools.product(
            (("over", OVER), ("mirror", MIRROR)), regenerate
        ):
            with self.subTest(turned=name, regenerate=regenerate):
                self._new(regenerate)
                before()
                self._isDrawnAt(App.Placement())
                self._place(move)
                self.doc.recompute()
                self._isAt(move)
                self._place(App.Placement())
                self.doc.recompute()
                self._isAt(App.Placement())

    def _undone(self, *moves, **kw):
        for move in moves:
            self._moved(move, **kw)
        for _ in moves:
            self.doc.undo()

    def testNoUndo(self):
        """What the others are measured against"""
        self._takenAlong(lambda: None)

    def testUndoneTurn(self):
        self._takenAlong(lambda: self._undone(turn(135)))

    def testUndoneRadius(self):
        def before():
            self._radius()
            self.doc.undo()

        self._takenAlong(before)

    def testRedoneRadius(self):
        def before():
            self._radius()
            self.doc.undo()
            self.doc.redo()

        self._takenAlong(before)

    def testTwoStepsUndone(self):
        self._takenAlong(lambda: self._undone(turn(135), turn(30)))

    def testAbortedStep(self):
        for name, move in (("turn", turn(135)), ("over", OVER)):
            with self.subTest(aborted=name):
                self._takenAlong(lambda: self._moved(move, abort=True))

    def testUndoneTurnOver(self):
        """Undone and recomputed. The recompute compared with the step undone, took it for a turn-over
        it had not decided, and trusted the source no more until the file was opened again"""
        for name, move in (("over", OVER), ("mirror", MIRROR), ("roll", ROLL)):

            def before():
                self._undone(move)
                self._recompute()

            with self.subTest(undone=name):
                self._takenAlong(before)
                self._takenAlong(lambda: self._undone(move), regenerate=(True,))

    def testUndoneRedoneUndone(self):
        def before():
            self._undone(OVER)
            self.doc.redo()
            self._isDrawnAt(OVER)
            self.doc.undo()

        self._takenAlong(before)

    def testUndoneInASketchInError(self):
        """An edit that breaks the sketch is a common reason to undo"""

        def breakIt():
            self.doc.Sketch.addConstraint(C("Midpoint", 1, 1, 1))  # malformed (ops#640)
            self._place(turn(135))

        def before():
            self._step(breakIt)
            self.assertIn("Invalid", self.doc.Sketch.State)
            self.doc.undo()

        for name, move in (("over", OVER), ("mirror", MIRROR)):
            with self.subTest(turned=name):
                self._new()
                before()
                self._place(move)
                self.doc.recompute()
                self._isAt(move)

    def testUndoneDeletion(self):
        """The external line, or its source, is back with its Ids. Not where the recompute came after the
        step, as in the app: there the record is gone for good (ops#1570, open)"""
        for name, delete in (
            ("line", lambda: self.doc.Sketch.delExternal(0)),
            ("source", lambda: self.doc.removeObject("Src")),
        ):

            def before():
                self._step(delete)
                self.doc.undo()
                self.assertEqual(len(self.doc.Sketch.Constraints), 5)

            with self.subTest(deleted=name):
                self._takenAlong(before, regenerate=(False,))

    def testUndoneOtherShape(self):
        """The step gave the source another line. In the app as above"""

        def other():
            self.doc.Src.Shape = Part.LineSegment(A, B + V(1, 3, 0)).toShape()

        def before():
            self._step(other)
            self.doc.undo()

        self._takenAlong(before, regenerate=(False,))

    def testRedoOfAGuessBringsNoTrust(self):
        """A step with a side read by a guess, since the constraints changed with the source: undone,
        the source is known again; redone, it is not, as before the undo. So what follows is the same
        with and without the two"""

        def guess():
            sk = self.doc.Sketch
            point = sk.addGeometry(Part.Point(self.drawn + V(6, 0, 0)))
            sk.addConstraint(C("Distance", point, 1, -3, 7.0))
            self._place(OVER)

        ends = []
        for undone in (False, True):
            self._new()
            self._step(guess)
            if undone:
                self.doc.undo()
                self.doc.redo()
            self._recompute()
            saved = list(self.doc.Sketch.ExternalLineage)
            self._place(App.Placement())
            self.doc.recompute()
            ends.append((saved, [round(x, 6) for x in self._center()]))
        self.assertEqual(ends[0], ends[1])
        self.assertEqual(ends[0][0], [])

    def testTrustStaysAfterANewStep(self):
        """The undone turn-over can't be redone after a new step, so undoing and redoing that one leaves
        the source known"""

        def before():
            self._undone(OVER)
            self._radius()
            self.doc.undo()
            self.doc.redo()
            self.doc.undo()

        self._takenAlong(before)

    def testSketchTurnedOver(self):
        """The sketch itself, on a box's top, turned over and back, its distance typed, and turned over
        again (ops#1551): the circle stays on its side of the box's edge"""
        for undone in (False, True):
            with self.subTest(undone=undone):
                App.closeDocument(self.doc.Name)
                self.doc = App.newDocument("SketchFramesAfterUndo")
                box = self.doc.addObject("Part::Box", "Box")
                box.Length, box.Width, box.Height = 60, 30, 10
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                self.doc.recompute()
                sk.AttachmentSupport = [(box, "Face6")]
                sk.MapMode = "FlatFace"
                self.doc.recompute()
                edge = next(
                    i + 1
                    for i, e in enumerate(box.Shape.Edges)
                    if all(abs(v.X) < 1e-9 and abs(v.Z - 10) < 1e-9 for v in e.Vertexes)
                )
                sk.addExternal("Box", f"Edge{edge}")
                sk.addGeometry(Part.Circle(V(5, 12, 0), Z, 2))
                sk.addConstraint(
                    [
                        C("Radius", 0, 2.0),
                        C("Distance", 0, 3, -3, 5.0),
                        C("DistanceY", -1, 1, 0, 3, 12.0),
                    ]
                )
                self.doc.recompute()
                self.doc.UndoMode = 1
                if undone:
                    self._step(lambda: setattr(sk, "MapReversed", True))
                    self.doc.undo()
                sk.setDatum(1, 7.0)
                self.doc.recompute()
                sk.MapReversed = True
                self.doc.recompute()
                self.assertAlmostEqual(sk.Placement.multVec(self._center()).x, 7.0, 6)
                self.assertEqual(sk.getStatusString(), "Valid")

    def testUndoWritesNothing(self):
        """The saved record is not written by the undo itself: Redo stays, and no step is added"""
        self._new()
        saved = list(self.doc.Sketch.ExternalLineage)
        self.assertEqual(len(saved), 2)
        self._moved(OVER)
        self.doc.undo()
        self.assertEqual(list(self.doc.Sketch.ExternalLineage), saved)
        self.assertEqual((self.doc.UndoCount, self.doc.RedoCount), (0, 1))
        self.doc.redo()
        self._isDrawnAt(OVER)


if __name__ == "__main__":
    unittest.main()
