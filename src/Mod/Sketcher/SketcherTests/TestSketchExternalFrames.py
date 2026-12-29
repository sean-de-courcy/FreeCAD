# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH ops#1455 1b revision 3: the side of a signed constraint on an external, after its
# source or the sketch moved. A source that kept its shape and only moved decides the side from
# the move (kept for a motion, inverted for a turn-over); a re-made source keeps today's rule.
# Only a link added in this session whose every side since was decided or left alone is
# predicted (its lineage); a link present at open, or one today's rule wrote a side on or
# changed, keeps today's rule for the rest of the session.
# Designed geometry: a circle at signed Distance 5 from an external line, on the perpendicular
# through the line's middle (DoF 0); the expected centre is the move's image of the old one.

import io
import itertools
import math
import os
import re
import shutil
import tempfile
import unittest
import zipfile

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
Z = V(0, 0, 1)


def flat(v):
    return V(v.x, v.y, 0)


class TestSketchExternalFrames(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchExternalFrames")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _source(self, name, a, b):
        f = self.doc.addObject("Part::Feature", name)
        f.Shape = Part.LineSegment(a, b).toShape()
        return f

    def _lineSource(self, a, b):
        """A line whose edge keeps its id when its ends move"""
        f = self.doc.addObject("Part::Line", "L1")
        self._draw(f, a, b)
        return f

    @staticmethod
    def _draw(f, a, b):
        f.X1, f.Y1, f.Z1 = a
        f.X2, f.Y2, f.Z2 = b

    def _circle(self, sk, geoId):
        """The circle at signed Distance 5 from the external geoId, DoF 0"""
        line = sk.ExternalGeo[-geoId - 1]
        d = line.EndPoint - line.StartPoint
        d.normalize()
        n = V(-d.y, d.x, 0)
        foot = (line.StartPoint + line.EndPoint) * 0.5
        i = sk.addGeometry(Part.Circle(foot + n * 5, Z, 2), False)
        j = sk.addGeometry(Part.LineSegment(foot, foot + n * 5), True)
        sk.addConstraint(
            [
                C("Radius", i, 2.0),
                C("Distance", i, 3, geoId, 5.0),
                C("Coincident", j, 2, i, 3),
                C("Symmetric", geoId, 1, geoId, 2, j, 1),
                C("Perpendicular", j, geoId),
            ]
        )
        return i

    def _model(self, a, b, source=None):
        f = source or self._source("L1", a, b)
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(f.Name, "Edge1")
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        return f, sk, i

    def _assertAt(self, sk, i, want, label):
        self.assertEqual(sk.solve(), 0, label)
        got = sk.Geometry[i].Center
        self.assertLess((got - want).Length, 1e-6, f"{label}: centre {got}, want {want}")

    def testSourceTurnedOverAboutX(self):
        """A source turned over in 3D: its projection is mirrored, and so is the circle (D4a-c); a line
        on the turn's axis is rolled about itself and keeps its side (case 32)"""
        flip = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        for label, a, b in (
            ("on its carrier", V(0, 0, 0), V(10, 0, 0)),
            ("steep", V(3, 1, 0), V(4, 11, 0)),
            ("shallow", V(1, 3, 0), V(11, 4, 0)),
        ):
            with self.subTest(line=label):
                f, sk, i = self._model(a, b)
                c0 = V(sk.Geometry[i].Center)
                f.Placement = flip
                self.doc.recompute()
                # a line on its carrier is rolled about itself: every vertex stays, the sides are
                # kept (case 32)
                want = c0 if label == "on its carrier" else flat(flip.multVec(c0))
                self._assertAt(sk, i, want, label)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(f.Name)

    def testAnUndecidedTurnIsMarked(self):
        """A source drawn again, reversed and off its old line: the sides are read again by the
        earlier rule, which may be wrong, so the sketch has a warning (ops#1455: it had only a
        line in the report view). Drawn again the same way round: none. The mark stays through
        recomputes, a save and a reopen until it is accepted."""
        f, sk, i = self._model(None, None, self._lineSource(V(0, 0, 0), V(10, 0, 0)))
        self._draw(f, V(0, 2, 0), V(10, 2, 0))
        self.doc.recompute()
        self.assertNotIn("Warning", sk.State)
        self._draw(f, V(10, 5, 0), V(0, 5, 0))
        self.doc.recompute()
        self.assertIn("Warning", sk.State)
        self.assertNotIn("Invalid", sk.State)
        told = "ExternalEdge1 turned past 90 degrees"
        self.assertEqual(sk.getStatusString().count(told), 1)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "turned.FCStd")
            name = sk.Name
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)  # tearDown closes it
        sk = self.doc.getObject(name)
        for _ in range(2):
            sk.touch()
            self.doc.recompute()
            self.assertIn("Warning", sk.State)
            self.assertEqual(sk.getStatusString().count(told), 1)
        marked = sk.getTurnedConstraints()
        self.assertEqual([sk.Constraints[i].Type for i in marked], ["Distance"])
        sk.acceptTurnedConstraints(marked)
        for _ in range(2):
            self.doc.recompute()
            self.assertNotIn("Warning", sk.State)
            sk.touch()

    def testATurnUndoneIsNotMarked(self):
        """The same turn, and the source drawn again as it was: the circle is on its old side of the
        line, so the mark is gone; where it is not, the mark stays. A line that nothing is read against
        has no mark"""
        f, sk, i = self._model(None, None, self._lineSource(V(0, 0, 0), V(10, 0, 0)))
        bare = self.doc.addObject("Sketcher::SketchObject", "Bare")
        self.doc.recompute()
        bare.addExternal(f.Name, "Edge1")
        self.doc.recompute()
        self._draw(f, V(10, 5, 0), V(0, 5, 0))
        self.doc.recompute()
        self.assertIn("Warning", sk.State)
        self.assertNotIn("Warning", bare.State)
        self._draw(f, V(0, 0, 0), V(10, 0, 0))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        if sk.Geometry[i].Center.y > 0:
            self.assertNotIn("Warning", sk.State)
            self.assertEqual(sk.getTurnedConstraints(), [])
        else:
            self.assertIn("Warning", sk.State)

    def testATurnMadeAgainIsMarkedAgain(self):
        """turned, back and turned again: the circle where it was the first time (ops#1551), marked as then"""
        f, sk, i = self._model(None, None, self._lineSource(V(0, 0, 0), V(10, 0, 0)))
        self._draw(f, V(10, 5, 0), V(0, 5, 0))
        self.doc.recompute()
        there = V(sk.Geometry[i].Center)
        marked = sk.getTurnedConstraints()
        self.assertEqual([sk.Constraints[k].Type for k in marked], ["Distance"])
        self._draw(f, V(0, 0, 0), V(10, 0, 0))
        self.doc.recompute()
        self._draw(f, V(10, 5, 0), V(0, 5, 0))
        self.doc.recompute()
        self.assertLess((sk.Geometry[i].Center - there).Length, 1e-6)
        self.assertEqual(sk.getTurnedConstraints(), marked)
        self.assertEqual(sk.getStatusString().count("ExternalEdge1 turned past 90 degrees"), 1)

    def _beside(self, remade, *edges):
        """The circle of _circle() on the first of these edges, each its own source and all of them used:
        the others hold a line of the sketch by their ends. A remade source is drawn anew at each move.
        Returns the sketch and a function that moves the sources of the given indexes"""
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("SketchExternalFrames")  # tearDown closes it
        sources = [
            self.doc.addObject("Part::Line" if remade else "Part::Feature", "Src") for _ in edges
        ]

        def move(placement, which=range(len(edges))):
            for index in which:
                a, b = edges[index]
                if remade:
                    self._draw(sources[index], placement.multVec(a), placement.multVec(b))
                elif sources[index].Shape.isNull():
                    sources[index].Shape = Part.LineSegment(a, b).toShape()
                else:
                    sources[index].Placement = placement

        move(App.Placement())
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        for source in sources:
            sk.addExternal(source.Name, "Edge1")
        self._circle(sk, -3)
        for index in range(1, len(edges)):
            geoId = sk.addGeometry(Part.LineSegment(*edges[index]))
            sk.addConstraint(
                [C("Coincident", geoId, end, -3 - index, end) for end in (1, 2)]
            )
        self.doc.recompute()
        self.assertEqual((sk.getStatusString(), sk.DoF), ("Valid", 0))
        return sk, move

    LONE = ((V(0, 0, 0), V(10, 0, 0)),)
    PAIR = (*LONE, (V(-5, 12, 0), V(3, 14, 0)))
    ABOUT = V(7, 3, 0)

    def _turnBy(self, deg):
        return App.Placement(V(), App.Rotation(Z, deg), self.ABOUT)

    def testATurnTheSketchFollowsIsNotMarked(self):
        """Two references re-made in one turned place, and back: the sketch turned with them, which is
        right, so nothing asks to check it (ops#1455). Where it did not end there, it is marked."""
        for deg in (100, 120, 150, 180, -135):
            with self.subTest(turn=deg):
                sk, move = self._beside(True, *self.PAIR)
                drawn = V(sk.Geometry[0].Center)
                for placement in (self._turnBy(deg), App.Placement()):
                    move(placement)
                    self.doc.recompute()
                    at = sk.Geometry[0].Center
                    if (at - placement.multVec(drawn)).Length < 1e-6:
                        self.assertEqual(sk.getStatusString(), "Valid")
                        self.assertEqual(sk.getTurnedConstraints(), [])
                    else:
                        self.assertEqual(len(sk.getTurnedConstraints()), 1)

    def testAnUndoThenAnotherTurnIsNotMarked(self):
        """With no recompute between: the source's last seen place is the undone one. A source that only
        moves is known to have turned, a lone one too."""
        for name, edges in (("lone", self.LONE), ("pair", self.PAIR)):
            with self.subTest(edges=name):
                sk, move = self._beside(False, *edges)
                drawn = V(sk.Geometry[0].Center)
                self.doc.UndoMode = 1
                self.doc.openTransaction("turn")
                move(self._turnBy(135))
                self.doc.recompute()
                self.doc.commitTransaction()
                self.assertEqual(sk.getStatusString(), "Valid")
                self.doc.undo()
                move(self._turnBy(120))
                self.doc.recompute()
                # (the status first: _assertAt solves, and that touches the sketch)
                self.assertEqual(sk.getStatusString(), "Valid")
                self._assertAt(sk, 0, self._turnBy(120).multVec(drawn), name)
                self.assertEqual(sk.getTurnedConstraints(), [])

    def testASourceTurnedOverAfterAnUndoIsFollowed(self):
        """The line the circle is at a distance from turns over across itself, and another one goes half
        round in the plane: by their ends both went round. Its place before the undone turns tells that the
        line turned over (ops#1570), so the circle goes with it, and there is nothing to check"""
        half = App.Placement(V(), App.Rotation(Z, 180), V(6, 19, 0))
        # about an axis across the line, and on along that axis
        over = App.Placement(V(-2, 8, 0), App.Rotation(V(-2, 8, 0), 180), V(7, 15, 0))
        cases = (("lone", self.PAIR[1:]), ("pair", self.PAIR[::-1]))
        for (name, edges), undone in itertools.product(cases, ((135,), (135, 30))):
            with self.subTest(edges=name, undone=undone):
                sk, move = self._beside(False, *edges)
                drawn = V(sk.Geometry[0].Center)
                self.doc.UndoMode = 1
                for deg in undone:
                    self.doc.openTransaction("turn")
                    move(self._turnBy(deg))
                    self.doc.recompute()
                    self.doc.commitTransaction()
                for _ in undone:
                    self.doc.undo()
                move(half)
                move(over, (0,))
                self.doc.recompute()
                # (the status first: _assertAt solves, and that touches the sketch)
                self.assertEqual(sk.getStatusString(), "Valid")
                self._assertAt(sk, 0, flat(over.multVec(drawn)), name)
                self.assertEqual(sk.getTurnedConstraints(), [])

    def testATurnThatCanBeNoneIsMarked(self):
        """What reads as a turn but need not be one stays marked: a lone line re-made, two on one
        carrier (turned over they look the same), and one of two that turned alone."""
        inline = (*self.LONE, (V(14, 0, 0), V(20, 0, 0)))
        for name, edges, which in (
            ("lone", self.LONE, (0,)),
            ("one carrier", inline, (0, 1)),
            ("alone", self.PAIR, (0,)),
        ):
            with self.subTest(edges=name):
                sk, move = self._beside(True, *edges)
                move(self._turnBy(150), which)
                self.doc.recompute()
                self.assertEqual(len(sk.getTurnedConstraints()), 1)
                self.assertIn("turned past 90 degrees", sk.getStatusString())

    def _rePicked(self, kind):
        """A sketch on Edge1 of two lines, which then turns: the circle at a signed Distance of _circle(),
        or a line held along the edge from its far end. Marked. Returns the other line, the sketch and
        a function that picks it, drawn at an angle, for Edge1. In a new document each time"""
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("SketchExternalFrames")  # tearDown closes it
        turned, other = (self.doc.addObject("Part::Line", name) for name in ("Turned", "Other"))
        self._draw(turned, V(0, 0, 0), V(10, 0, 0))
        self._draw(other, V(0, -20, 0), V(10, -20, 0))
        both = self.doc.addObject("Part::Compound", "Both")
        both.Links = [turned, other]
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(both.Name, "Edge1")
        if kind == "side":
            self._circle(sk, -3)
        else:
            sk.addGeometry(Part.LineSegment(V(10, 0, 0), V(0, 0, 0)))
            for constraint in (
                C("Coincident", 0, 1, -3, 2),
                C("Parallel", 0, -3),
                C("Distance", 0, 10),
            ):
                sk.addConstraint(constraint)
        self.doc.recompute()
        self.assertNotIn("Warning", sk.State)
        self._draw(turned, *((V(10, 2, 0), V(0, 2, 0)) if kind == "side" else (V(0, 0, 0), V(0, 10, 0))))
        self.doc.recompute()
        self.assertEqual(len(sk.getTurnedConstraints()), 1)

        def pick(sk, deg):
            end = App.Rotation(Z, deg).multVec(V(10, 0, 0))
            self._draw(self.doc.getObject("Other"), V(0, -20, 0), V(0, -20, 0) + end)
            self.doc.recompute()
            self.assertEqual(len(sk.getTurnedConstraints()), 1)
            App.repairReference(sk, "ExternalGeometry", 0, "Edge2", True)
            self.doc.recompute()
            self.assertTrue(sk.isValid())

        return sk, pick

    @staticmethod
    def _stays(sk, kind, deg):
        """Whether the mark stays after a pick at this angle. The circle's side follows the edge. The line
        could turn either way, so its own direction decides: it ran at 180 degrees"""
        if kind == "side":
            return abs(deg) > 60
        line = sk.Geometry[0]
        run = line.EndPoint - line.StartPoint
        return math.degrees(run.getAngle(V(-1, 0, 0))) > 60

    def testAnotherEdgePickedEndsTheMark(self):
        """Another edge picked for the one that turned, in about its old direction: the line and the
        circle are as they would be without the turn, so the mark goes. One that runs the other way
        leaves the sketch turned: the mark stays."""
        for kind in ("side", "line"):
            for deg in (0, 20, -20, 160, 180):
                with self.subTest(kind=kind, picked=deg):
                    sk, pick = self._rePicked(kind)
                    pick(sk, deg)
                    stays = self._stays(sk, kind, deg)
                    self.assertEqual(len(sk.getTurnedConstraints()), int(stays))
                    (self.assertIn if stays else self.assertNotIn)("Warning", sk.State)

    def testAnotherEdgePickedAfterAReopenKeepsTheMark(self):
        """How the line ran before is known only while the file is open."""
        for kind in ("side", "line"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder:
                sk, pick = self._rePicked(kind)
                path, name = os.path.join(folder, "turned.FCStd"), sk.Name
                self.doc.saveAs(path)
                App.closeDocument(self.doc.Name)
                self.doc = App.openDocument(path)
                sk = self.doc.getObject(name)
                pick(sk, 20)
                self.assertEqual(len(sk.getTurnedConstraints()), 1)

    def testUndoOfThePickBringsTheMarkBack(self):
        for kind in ("side", "line"):
            with self.subTest(kind=kind):
                sk, pick = self._rePicked(kind)
                self.doc.UndoMode = 1
                self.doc.openTransaction("Pick")
                pick(sk, 20)
                self.doc.commitTransaction()
                if self._stays(sk, kind, 20):
                    self.skipTest("the line landed the other way round: nothing to bring back")
                self.assertEqual(sk.getTurnedConstraints(), [])
                self.doc.undo()
                self.assertEqual(len(sk.getTurnedConstraints()), 1)
                self.doc.recompute()
                self.assertEqual(len(sk.getTurnedConstraints()), 1)
                self.assertIn("Warning", sk.State)
                self.doc.redo()
                self.doc.recompute()
                self.assertEqual(sk.getTurnedConstraints(), [])

    def testAFailedSketchTellsOfTheTurn(self):
        """The same turn in a sketch that then fails: a sketch in error shows its error only, so
        the error names the turn, once (ops#1455)."""
        f, sk, i = self._model(None, None, self._lineSource(V(0, 0, 0), V(10, 0, 0)))
        line = sk.addGeometry(Part.LineSegment(V(0, 20, 0), V(5, 20, 0)))
        sk.addConstraint(Sketcher.Constraint("Midpoint", line, 1, line))  # malformed (ops#640)
        self._draw(f, V(10, 5, 0), V(0, 5, 0))
        self.doc.recompute()
        self.assertIn("Invalid", sk.State)
        self.assertIn("malformed", sk.getStatusString())
        self.assertEqual(sk.getStatusString().count("turned past 90 degrees"), 1)

    def testLineRolledAboutItself(self):
        """A single line rolled 180 degrees about itself (a datum line whose attachment flips):
        the move fixes every vertex of the source, nothing lies off the line to say the plane
        turned over, so the side is kept (case 32, option B design section 8 (i))"""
        a, b = V(2, 1, 0), V(12, 3, 0)
        f, sk, i = self._model(a, b)
        c0 = V(sk.Geometry[i].Center)
        f.Placement = App.Placement(V(0, 0, 0), App.Rotation(b - a, 180), a)
        self.doc.recompute()
        self._assertAt(sk, i, c0, "rolled")

    def testSourceTurnedInPlane(self):
        """Wide turns of the source by its Placement: the circle follows the turn"""
        for a, b in ((V(0, 0, 0), V(10, 0, 0)), (V(2, 1, 0), V(12, 3, 0))):
            for deg in (95, 120, 180, -90, -135):
                with self.subTest(line=(a, b), deg=deg):
                    f, sk, i = self._model(a, b)
                    c0 = V(sk.Geometry[i].Center)
                    at = App.Placement(V(1, 2, 0), App.Rotation(Z, deg), V(5, 0, 0))
                    f.Placement = at
                    self.doc.recompute()
                    self._assertAt(sk, i, flat(at.multVec(c0)), f"{deg}")
                    self.doc.removeObject(sk.Name)
                    self.doc.removeObject(f.Name)

    def testSketchTurnedOver(self):
        """MapReversed or AttachmentOffset turn the sketch over before the recompute: the circles
        keep their place on the model (s6 R; today's turn-over test does not see these)"""
        for how in ("MapReversed", "AttachmentOffset"):
            with self.subTest(how=how):
                doc = self.doc
                box = doc.addObject("Part::Box", "Box")
                box.Length, box.Width, box.Height = 20, 20, 5
                doc.recompute()
                sk = doc.addObject("Sketcher::SketchObject", "Sketch")
                sk.AttachmentSupport = [(box, "Face6")]
                sk.MapMode = "FlatFace"
                doc.recompute()
                sources = [
                    self._source("S", V(1, 3, 5), V(11, 4, 5)),
                    self._source("T", V(3, 1, 5), V(4, 11, 5)),
                ]
                doc.recompute()
                for f in sources:
                    sk.addExternal(f.Name, "Edge1")
                doc.recompute()
                circles = [self._circle(sk, -3 - k) for k in (0, 1)]
                doc.recompute()
                self.assertEqual(sk.solve(), 0)
                before = [sk.Placement.multVec(sk.Geometry[i].Center) for i in circles]
                if how == "MapReversed":
                    sk.MapReversed = True
                else:
                    sk.AttachmentOffset = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
                doc.recompute()
                self.assertEqual(sk.solve(), 0)
                for i, want in zip(circles, before):
                    got = sk.Placement.multVec(sk.Geometry[i].Center)
                    self.assertLess((got - want).Length, 1e-6, f"{how}: {got}, want {want}")
                for name in (sk.Name, box.Name) + tuple(f.Name for f in sources):
                    doc.removeObject(name)

    def testReversalWithMoveByPlacement(self):
        """The source re-made reversed and moved by its Placement in one recompute (s7 T): a
        re-made source keeps today's rule, which places these right"""
        for at in (
            App.Placement(V(0, 2, 0), App.Rotation()),
            App.Placement(V(0, 0.01, 0), App.Rotation()),
            App.Placement(V(0, 0, 0), App.Rotation(Z, 10), V(5, 0, 0)),
        ):
            with self.subTest(at=at):
                f, sk, i = self._model(V(0, 0, 0), V(10, 0, 0))
                c0 = V(sk.Geometry[i].Center)
                f.Shape = Part.LineSegment(V(10, 0, 0), V(0, 0, 0)).toShape()
                f.Placement = at
                self.doc.recompute()
                self._assertAt(sk, i, flat(at.multVec(c0)), str(at))
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(f.Name)

    def testUndoRedoAfterTurnOverWithLineOnItsAxis(self):
        """Undo and redo of a MapReversed flip, the external on the flip's axis (its projection
        comes back bit-identical): the sides are not inverted again (skeptic case C)"""
        doc = self.doc
        doc.UndoMode = 1
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 20, 20, 5
        doc.recompute()
        sk = doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.AttachmentSupport = [(box, "Face6")]
        sk.MapMode = "FlatFace"
        doc.recompute()
        pa = sk.Placement
        sk.MapReversed = True
        pb = sk.Placement
        sk.MapReversed = False
        doc.recompute()
        move = pb.inverse().multiply(pa)
        axis = move.Rotation.Axis
        f = self._source(
            "L1", pa.multVec(move.Base * 0.5), pa.multVec(move.Base * 0.5 + axis * 10)
        )
        doc.recompute()
        sk.addExternal(f.Name, "Edge1")
        doc.recompute()
        i = self._circle(sk, -3)
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        place = lambda: sk.Placement.multVec(sk.Geometry[i].Center)
        before = place()
        doc.openTransaction("flip")
        sk.MapReversed = True
        doc.recompute()
        doc.commitTransaction()
        self.assertLess((place() - before).Length, 1e-6, "flipped")
        doc.undo()
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertLess((place() - before).Length, 1e-6, "undone")
        doc.redo()
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertLess((place() - before).Length, 1e-6, "redone")

    def testPartDesignPlacementWithoutMotion(self):
        """A PartDesign feature's Placement follows the first sketch while its edges stay put:
        the circles stay (skeptic case A; the whole source's digest in its root frame differs,
        so today's rule)"""
        doc = self.doc
        body = doc.addObject("PartDesign::Body", "Body")
        xy = [o for o in body.Origin.OriginFeatures if o.Role == "XY_Plane"][0]

        def rect(s, x0, y0, x1, y1):
            pts = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
            for k in range(4):
                s.addGeometry(Part.LineSegment(pts[k], pts[(k + 1) % 4]))

        s1 = body.newObject("Sketcher::SketchObject", "S1")
        rect(s1, -10, -10, 10, 10)
        p1 = body.newObject("PartDesign::Pad", "Pad1")
        p1.Profile = s1
        p1.Length = 10
        p1.SideType = "Symmetric"
        doc.recompute()
        s2 = body.newObject("Sketcher::SketchObject", "S2")
        s2.AttachmentSupport = [(xy, "")]
        s2.MapMode = "FlatFace"
        rect(s2, 5, 0, 30, 5)
        p2 = body.newObject("PartDesign::Pad", "Pad2")
        p2.Profile = s2
        p2.Length = 20
        p2.SideType = "Symmetric"
        doc.recompute()
        s3 = body.newObject("Sketcher::SketchObject", "S3")
        s3.AttachmentSupport = [(xy, "")]
        s3.MapMode = "FlatFace"
        doc.recompute()
        names = []
        for y in (0, 5):
            for k, e in enumerate(p2.Shape.Edges):
                ends = {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
                if ends == {(5.0, float(y), 10.0), (30.0, float(y), 10.0)}:
                    names.append(f"Edge{k + 1}")
        self.assertEqual(len(names), 2)
        for n in names:
            s3.addExternal(p2.Name, n)
        doc.recompute()
        circles = [self._circle(s3, -3 - k) for k in (0, 1)]
        doc.recompute()
        self.assertEqual(s3.solve(), 0)
        before = [V(s3.Geometry[i].Center) for i in circles]
        s1.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        doc.recompute()
        self.assertEqual(s3.solve(), 0)
        for i, want in zip(circles, before):
            self.assertLess((s3.Geometry[i].Center - want).Length, 1e-6)

    # --- the sources the frames don't decide, and the edges of the rule ---

    def _sides(self, sk):
        """The saved Orientation flag of every constraint, in order"""
        data = bytes(sk.dumpPropertyContent("Constraints"))
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                data = b"".join(z.read(n) for n in z.namelist())
        except zipfile.BadZipFile:
            pass
        return [int(m) for m in re.findall(rb'Orientation="(\d+)"', data)]

    def _support(self, name="Support"):
        """A raw face in z = 0, 0..20 x 0..20, the sketch attached to it"""
        face = self.doc.addObject("Part::Feature", name)
        face.Shape = Part.Face(
            Part.makePolygon([V(0, 0, 0), V(20, 0, 0), V(20, 20, 0), V(0, 20, 0), V(0, 0, 0)])
        )
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.AttachmentSupport = [(face, "Face1")]
        sk.MapMode = "FlatFace"
        self.doc.recompute()
        return face, sk

    def _world(self, sk, i):
        return sk.Placement.multVec(sk.Geometry[i].Center)

    def testSupportTurnedOverWithItsOwnEdge(self):
        """D8: a Part::Box turned over by its Placement, the sketch on its top face, one of that
        face's edges as the external. The Box re-executes (a new TShape) with the same geometry,
        so its digests are the ones recorded (ops#1455 option B, question 1): the step is
        decided, the move in the sketch's frame is the identity, and the circle stays on the
        part (today's rule inverts it to the other side of the edge)"""
        doc = self.doc
        box = doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 20, 20, 5
        doc.recompute()
        sk = doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.AttachmentSupport = [(box, "Face6")]
        sk.MapMode = "FlatFace"
        doc.recompute()
        edge = [
            k
            for k, e in enumerate(box.Shape.Edges)
            if abs(e.Vertexes[0].Z - 5) < 1e-9
            and abs(e.Vertexes[1].Z - 5) < 1e-9
            and abs(e.Vertexes[0].Y - e.Vertexes[1].Y) < 1e-9
            and abs(e.Vertexes[0].Y) < 1e-9
        ][0]
        sk.addExternal(box.Name, f"Edge{edge + 1}")
        doc.recompute()
        i = self._circle(sk, -3)
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        before = self._world(sk, i)
        flip = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        box.Placement = flip
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        on_part = flip.multVec(before)
        self.assertLess((self._world(sk, i) - on_part).Length, 1e-6, f"{self._world(sk, i)}")
        # the link keeps its trust: a turn of the sketch in its plane is decided too and stays on
        # the part
        sk.AttachmentOffset = App.Placement(V(0, 0, 0), App.Rotation(Z, 120))
        doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertLess((self._world(sk, i) - on_part).Length, 1e-6, f"{self._world(sk, i)}")

    def _turnOverWith(self, make_source):
        """The sketch on a raw support, an external from make_source(); the support turned over
        about X: the circle keeps its place on the model"""
        face, sk = self._support()
        src, sub = make_source()
        self.doc.recompute()
        sk.addExternal(src.Name, sub)
        self.doc.recompute()
        self.assertEqual(len(sk.ExternalGeo), 3)
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        before = self._world(sk, i)
        sides = self._sides(sk)
        face.Placement = App.Placement(V(0, 20, 0), App.Rotation(V(1, 0, 0), 180))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertLess((self._world(sk, i) - before).Length, 1e-6, f"{self._world(sk, i)}")
        return sk, sides

    def testSupportTurnedOverDatumLine(self):
        """D9d: a PartDesign datum line (a Part::Datum, its shape read) as the external, the
        support turned over: rho = 1, the circle stays on the model"""

        def make():
            body = self.doc.addObject("PartDesign::Body", "Body")
            line = body.newObject("PartDesign::Line", "DatumLine")
            line.MapMode = "Deactivated"
            line.Placement = App.Placement(V(3, 4, 0), App.Rotation(V(0, 1, 0), 90))
            return line, ""

        self._turnOverWith(make)

    def testSupportTurnedOverAppLine(self):
        """An App::Line source (read through getBasePoint/getDirection, no record): today's rule,
        the turn-over inversion, keeps the circle on the model"""

        def make():
            line = self.doc.addObject("Part::DatumLine", "AppLine")
            line.Placement = App.Placement(V(3, 4, 0), App.Rotation(V(0, 1, 0), 90))
            return line, ""

        self._turnOverWith(make)

    def testMixedReflectionsFallBack(self):
        """A reference Distance between externals of two links, one turned over with the sketch
        (rho = 0) and one left (rho = 1): no common reflection, so today's turn-over inversion,
        once; the circles on each link alone are decided and stay on the model"""
        face, sk = self._support()
        fixed = self._source("A", V(2, 3, 0), V(12, 3, 0))
        moving = self._source("B", V(2, 8, 0), V(12, 8, 0))
        self.doc.recompute()
        sk.addExternal(fixed.Name, "Edge1")
        sk.addExternal(moving.Name, "Edge1")
        self.doc.recompute()
        circles = [self._circle(sk, -3), self._circle(sk, -4)]
        mixed = sk.addConstraint(C("Distance", -4, 1, -3, 5.0))
        sk.setDriving(mixed, False)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        sides = self._sides(sk)
        self.assertIn(sides[mixed], (1, 2), "the reference Distance has a side")
        before = self._world(sk, circles[0])
        flip = App.Placement(V(0, 20, 0), App.Rotation(V(1, 0, 0), 180))
        face.Placement = flip
        moving.Placement = flip
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertEqual(self._sides(sk)[mixed], 3 - sides[mixed], "inverted once (today's)")
        self.assertLess((self._world(sk, circles[0]) - before).Length, 1e-6, "A's circle")
        sk2 = sk.Geometry[circles[1]].Center
        line = sk.ExternalGeo[3]
        self.assertAlmostEqual(
            (sk2 - line.StartPoint).cross(line.EndPoint - line.StartPoint).Length / line.length(),
            5.0,
            6,
        )

    def testMissingReferenceDuringTurnOver(self):
        """One external's edge gone while the support turns over: the rebuild reports the missing
        reference after orienting, so the circle on the other external is turned once, not twice"""
        face, sk = self._support()
        src = self._source("L1", V(2, 3, 0), V(12, 4, 0))
        gone = self._source("Gone", V(15, 2, 0), V(18, 12, 0))
        self.doc.recompute()
        sk.addExternal(src.Name, "Edge1")
        sk.addExternal(gone.Name, "Edge1")
        self.doc.recompute()
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        before = self._world(sk, i)
        gone.Shape = Part.Vertex(V(15, 2, 0))
        face.Placement = App.Placement(V(0, 20, 0), App.Rotation(V(1, 0, 0), 180))
        self.doc.recompute()
        sk.solve()
        self.assertLess((self._world(sk, i) - before).Length, 1e-6, f"{self._world(sk, i)}")

    def testBoxMovedByPlacement(self):
        """A Part::Box re-executes when its Placement changes (a new TShape with the same
        geometry): its digests decide the step (option B), the circle follows the move, and no
        side is inverted"""
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 4, 2
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.Placement = App.Placement(V(0, 0, 2), App.Rotation())
        self.doc.recompute()
        edge = [
            k
            for k, e in enumerate(box.Shape.Edges)
            if {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
            == {(0.0, 0.0, 2.0), (10.0, 0.0, 2.0)}
        ][0]
        sk.addExternal(box.Name, f"Edge{edge + 1}")
        self.doc.recompute()
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        sides = self._sides(sk)
        at = App.Placement(V(3, -2, 0), App.Rotation(Z, 30), V(5, 0, 0))
        box.Placement = at
        self.doc.recompute()
        self._assertAt(sk, i, flat(at.multVec(c0)), "box")
        self.assertEqual(self._sides(sk), sides)

    def testPadRecomputedUnchanged(self):
        """A Pad touched and recomputed with nothing changed (a new TShape, the same edges):
        nothing moves and no side is inverted"""
        body = self.doc.addObject("PartDesign::Body", "Body")
        s1 = body.newObject("Sketcher::SketchObject", "S1")
        pts = [V(0, 0, 0), V(10, 0, 0), V(10, 4, 0), V(0, 4, 0)]
        for k in range(4):
            s1.addGeometry(Part.LineSegment(pts[k], pts[(k + 1) % 4]))
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile = s1
        pad.Length = 3
        self.doc.recompute()
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.Placement = App.Placement(V(0, 0, 3), App.Rotation())
        self.doc.recompute()
        edge = [
            k
            for k, e in enumerate(pad.Shape.Edges)
            if {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
            == {(0.0, 0.0, 3.0), (10.0, 0.0, 3.0)}
        ][0]
        sk.addExternal(pad.Name, f"Edge{edge + 1}")
        self.doc.recompute()
        self.assertEqual(len(sk.ExternalGeo), 3)
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        sides = self._sides(sk)
        for _ in range(2):
            pad.touch()
            self.doc.recompute()
            self._assertAt(sk, i, c0, "pad")
            self.assertEqual(self._sides(sk), sides)

    def testCompoundChildTurned(self):
        """A child of a Part::Compound turned 120 degrees by its Placement: the compound is
        rebuilt around the child's edge, whose own location carries the turn; the circle
        follows the turn"""
        f = self._source("L1", V(2, 1, 0), V(12, 3, 0))
        comp = self.doc.addObject("Part::Compound", "Compound")
        comp.Links = [f]
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(comp.Name, "Edge1")
        self.doc.recompute()
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        at = App.Placement(V(1, 2, 0), App.Rotation(Z, 120), V(5, 0, 0))
        f.Placement = at
        self.doc.recompute()
        self._assertAt(sk, i, flat(at.multVec(c0)), "compound child")

    def _reopen(self, name):
        """Saves the document to a scratch folder and opens it again; returns the folder"""
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, name + ".FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        return folder

    def _addedThenMoved(self):
        """A link added, its circle drawn, and the source turned 135 before any recompute: one
        recompute gives today's rule with the line changed (the circle mirrored; the link is
        not trusted from then on)"""
        f = self._source("L1", V(2, 1, 0), V(12, 3, 0))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(f.Name, "Edge1")
        i = self._circle(sk, -3)
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
        f.Placement = at
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual((sk.Geometry[i].Center - flat(at.multVec(c0))).Length, 10.0, 6)
        return f, sk, i, c0, at

    def _secondTurn(self, f, sk, i, c0, at, label):
        """Another 120 degrees: lands on the turn's image (today's re-read; a kept wrong side
        would stay mirrored)"""
        at = App.Placement(V(0, 0, 0), App.Rotation(Z, 120)).multiply(at)
        f.Placement = at
        self.doc.recompute()
        self._assertAt(sk, i, flat(at.multVec(c0)), label)

    def testReopenThenTwoWideTurns(self):
        """Saved, reopened, then the source turned 135 and another 120 degrees, one recompute
        each. The link's lineage is saved with it (ops#1455 option B, case 1): the open arms it,
        and both turns land on the turn's image (on integration the first mirrors)"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        c0 = V(sk.Geometry[i].Center)
        folder = self._reopen("frames")
        try:
            f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
            at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
            f.Placement = at
            self.doc.recompute()
            self._assertAt(sk, i, flat(at.multVec(c0)), "first turn")
            self._secondTurn(f, sk, i, c0, at, "second turn")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testReopenWithoutLineageThenTwoWideTurns(self):
        """The same file without its saved lineage (as a build before option B writes it, case
        17): a link present at open is not trusted (its saved side may be a wrong fallback of
        an earlier session), so both turns are today's: the first mirrors, as on integration,
        the second reads the side again and lands on the turn's image (review prsk5-r1 C2)"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        c0 = V(sk.Geometry[i].Center)
        folder = self._reopenEdited("stripped", self._stripLineage)
        try:
            f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
            self.assertEqual(self._lineage(sk), [])
            at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
            f.Placement = at
            self.doc.recompute()
            self.assertEqual(sk.solve(), 0)
            self.assertAlmostEqual((sk.Geometry[i].Center - flat(at.multVec(c0))).Length, 10.0, 6)
            self._secondTurn(f, sk, i, c0, at, "second turn")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testFallbackThenUnchangedRecomputeThenTurn(self):
        """R3-T: after a fallback that ends mirrored, a recompute that leaves the line unchanged
        (touch, an unrelated edit, a second recompute) must not make the next turn a decided
        one: the turn reads the side again, as today (review prsk5-r3)"""
        for how in ("touch", "edit", "twice"):
            with self.subTest(how=how):
                App.closeDocument(self.doc.Name)
                self.doc = App.newDocument("SketchExternalFrames")
                f, sk, i, c0, at = self._addedThenMoved()
                if how == "touch":
                    sk.touch()
                elif how == "edit":
                    sk.addGeometry(Part.Point(V(30, 30, 0)), False)
                self.doc.recompute()
                self._secondTurn(f, sk, i, c0, at, how)

    def testUnseenTurnOverAboutTheLineThenTurn(self):
        """The source turned over about the external line itself in a recompute that does not
        decide the link (its record is stale: the circle was drawn after the last recompute):
        the line comes back as it was and no side is written, both builds leave the circle
        where it was. The link must still lose its trust (its frame turned over unseen), so the
        next half turn reads the side again, as today, and lands on the motion's image (sk6
        review finding 1: kept, the decided half turn put it 10 off)"""
        f = self._source("L1", V(0, 0, 0), V(10, 0, 0))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(f.Name, "Edge1")
        i = self._circle(sk, -3)
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        flip = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        f.Placement = flip
        self.doc.recompute()
        # today's on both: unchanged (the mirror would be right)
        self._assertAt(sk, i, c0, "turned over about the line")
        at = App.Placement(V(0, 0, 0), App.Rotation(Z, 180), V(5, 0, 0)).multiply(flip)
        f.Placement = at
        self.doc.recompute()
        self._assertAt(sk, i, flat(at.multVec(c0)), "half turn")

    def testTurnUndoneThenTurnedAgain(self):
        """A 135-degree turn (decided), undone, then the same turn again: the undo restores the
        source and the sides together, so the link keeps its trust and the second turn is right
        too (review prsk5-r3 caseUndo; with the frames seen dropped at undo it fell back from
        the right place and mirrored, where integration lands right by luck)"""
        self.doc.UndoMode = 1
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        c0 = V(sk.Geometry[i].Center)
        at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
        self.doc.openTransaction("turn")
        f.Placement = at
        self.doc.recompute()
        self.doc.commitTransaction()
        self._assertAt(sk, i, flat(at.multVec(c0)), "turn")
        self.doc.undo()
        self.doc.recompute()
        self._assertAt(sk, i, c0, "undone")
        self.doc.openTransaction("turn again")
        f.Placement = at
        self.doc.recompute()
        self.doc.commitTransaction()
        self._assertAt(sk, i, flat(at.multVec(c0)), "turned again")

    def testFallbackThenDrivingToggledThenTurn(self):
        """The mirrored Distance set to reference and back (its side read again from where the
        geometry stands, the wrong place): the link stays untrusted (skeptic sk6 finding 2)"""
        f, sk, i, c0, at = self._addedThenMoved()
        k = [n for n, c in enumerate(sk.Constraints) if c.Type == "Distance"][0]
        sk.setDriving(k, False)
        self.doc.recompute()
        sk.setDriving(k, True)
        self.doc.recompute()
        sk.touch()
        self.doc.recompute()
        self._secondTurn(f, sk, i, c0, at, "toggled")

    def testFallbackThenReaddedAndUndone(self):
        """The untrusted link deleted and the same edge added again (a fresh, trusted link), then
        both undone: the old link and its mirrored side come back untrusted, since trust goes by
        geometry Id (skeptic sk6 finding 3)"""
        self.doc.UndoMode = 1
        f, sk, i, c0, at = self._addedThenMoved()
        self.doc.openTransaction("del")
        sk.delExternal(0)
        self.doc.recompute()
        self.doc.commitTransaction()
        self.doc.openTransaction("add")
        sk.addExternal(f.Name, "Edge1")
        self.doc.recompute()
        self.doc.commitTransaction()
        self.doc.undo()
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(len(sk.Constraints), 5)
        sk.touch()
        self.doc.recompute()
        self._secondTurn(f, sk, i, c0, at, "undone")

    def testFallbackSavedThenReopened(self):
        """Mirrored by a fallback, saved recomputed, reopened and recomputed unchanged: the link
        present at open is not trusted, so the next turn is today's (skeptic sk6 finding 4)"""
        f, sk, i, c0, at = self._addedThenMoved()
        folder = self._reopen("mirrored")
        try:
            f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
            sk.touch()
            self.doc.recompute()
            self._secondTurn(f, sk, i, c0, at, "reopened")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testSavedUnrecomputedTouchedThenTurned(self):
        """R3-O: the source turned 135 or 180 and the file saved unrecomputed, reopened,
        recomputed (today's), touched, then turned another 120: today's re-read (review
        prsk5-r3 E135t, E180)"""
        turns = {
            "135": App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0)),
            "180": App.Placement(V(0, 0, 0), App.Rotation(Z, 180), V(7, 2, 0)),
        }
        for name, at in turns.items():
            with self.subTest(turn=name):
                App.closeDocument(self.doc.Name)
                self.doc = App.newDocument("SketchExternalFrames")
                f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
                c0 = V(sk.Geometry[i].Center)
                f.Placement = at
                folder = self._reopen("unrecomputed" + name)
                try:
                    f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
                    self.doc.recompute()
                    self.assertEqual(sk.solve(), 0)
                    sk.touch()
                    self.doc.recompute()
                    self._secondTurn(f, sk, i, c0, at, "unrecomputed " + name)
                finally:
                    shutil.rmtree(folder, ignore_errors=True)

    def testSavedUnrecomputedThenTurned(self):
        """The source turned 135 degrees and the file saved before a recompute, reopened and
        recomputed (today's rule, the design's row: not asserted), then turned another 120: a
        link present at open is not trusted, so the second one reads the side again as today
        and lands on the turn's image (review prsk5-r2 R2-E)"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        c0 = V(sk.Geometry[i].Center)
        at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
        f.Placement = at
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "unrecomputed.FCStd")
        try:
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
            self.doc.recompute()
            self.assertEqual(sk.solve(), 0)
            at = App.Placement(V(0, 0, 0), App.Rotation(Z, 120)).multiply(at)
            f.Placement = at
            self.doc.recompute()
            self._assertAt(sk, i, flat(at.multVec(c0)), "second turn")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testReflectedVertexSideOnOwnLine(self):
        """A vertex link turned over about X, its side on the sketch's own line: the line did not
        move with the link, so the side is not inverted with the reflection (review 2)"""
        f = self.doc.addObject("Part::Feature", "P1")
        f.Shape = Part.Vertex(V(8, 2, 0))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(f.Name, "Vertex1")
        line = sk.addGeometry(Part.LineSegment(V(5, -10, 0), V(5, 10, 0)), False)
        sk.addConstraint(
            [
                C("Vertical", line),
                C("DistanceY", -1, 1, line, 1, -10.0),
                C("DistanceY", line, 1, line, 2, 20.0),
                C("Distance", -3, 1, line, 3.0),
            ]
        )
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual(sk.Geometry[line].StartPoint.x, 5.0, 6)
        f.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        self.assertAlmostEqual(sk.Geometry[line].StartPoint.x, 5.0, 6)

    def testConstraintDeletedThenTurned(self):
        """A constraint deleted ahead of the signed one shifts its index: the link keeps its
        trust, and the next wide turn is decided (review 3)"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        c0 = V(sk.Geometry[i].Center)
        sk.delConstraint(0)
        self.doc.recompute()
        at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
        f.Placement = at
        self.doc.recompute()
        sk.solve()
        got = sk.Geometry[i].Center
        self.assertLess((got - flat(at.multVec(c0))).Length, 1e-6, f"centre {got}")

    def testFaceTurnedOntoItself(self):
        """A square face turned onto itself: each predicted line must be the old one or it
        reversed, end points too, so the circle keeps its distance from the face's middle"""
        for deg in (90, 180):
            with self.subTest(deg=deg):
                f = self.doc.addObject("Part::Feature", "F")
                f.Shape = Part.makePlane(10, 10)
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                self.doc.recompute()
                sk.addExternal(f.Name, "Face1")
                i = self._circle(sk, -3)
                self.doc.recompute()
                self.assertEqual(sk.solve(), 0)
                mid = V(5, 5, 0)
                r0 = (sk.Geometry[i].Center - mid).Length
                f.Placement = App.Placement(V(0, 0, 0), App.Rotation(Z, deg), mid)
                self.doc.recompute()
                self.assertEqual(sk.solve(), 0)
                self.assertAlmostEqual((sk.Geometry[i].Center - mid).Length, r0, 6)
                self.doc.removeObject(sk.Name)
                self.doc.removeObject(f.Name)

    def testHalfDiscTurnedOverAboutItsChord(self):
        """A source with material off the line (a chord and its arc) turned over about the
        chord: both vertices stay, yet the source turned over, so the side inverts (review 4)"""
        f = self.doc.addObject("Part::Feature", "D")
        chord = Part.LineSegment(V(0, 0, 0), V(10, 0, 0)).toShape()
        arc = Part.Arc(V(10, 0, 0), V(5, 5, 0), V(0, 0, 0)).toShape()
        f.Shape = Part.Wire([chord, arc])
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        edge = [n for n, e in enumerate(f.Shape.Edges) if e.Curve.TypeId == "Part::GeomLine"][0]
        sk.addExternal(f.Name, "Edge%d" % (edge + 1))
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        flip = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
        f.Placement = flip
        self.doc.recompute()
        self._assertAt(sk, i, flat(flip.multVec(c0)), "turned over")

    def testDatumLineRolledAboutItself(self):
        """A PartDesign datum line (an infinite edge, no vertex) rolled about itself: case 32
        keeps the side (review 4)"""
        body = self.doc.addObject("PartDesign::Body", "Body")
        line = body.newObject("PartDesign::Line", "DatumLine")
        line.MapMode = "Deactivated"
        line.Placement = App.Placement(V(3, 4, 0), App.Rotation(V(0, 1, 0), 90))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(line.Name, "")
        self.doc.recompute()
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        roll = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180), V(3, 4, 0))
        line.Placement = roll.multiply(line.Placement)
        self.doc.recompute()
        self._assertAt(sk, i, c0, "rolled")

    def testSourceAndSketchTurnedTogetherAboutTheLine(self):
        """The source line and the sketch turned 120 degrees together about the line (a hinged
        plane): nothing moved in the sketch, the side is kept (review 4)"""
        a, b = V(2, 1, 0), V(12, 3, 0)
        f, sk, i = self._model(a, b)
        c0 = V(sk.Geometry[i].Center)
        hinge = App.Placement(V(0, 0, 0), App.Rotation(b - a, 120), a)
        f.Placement = hinge
        sk.Placement = hinge.multiply(sk.Placement)
        self.doc.recompute()
        self._assertAt(sk, i, c0, "hinged")

    def testSketchTurnedOverWhileItsLineRolls(self):
        """The sketch turned over about its external line while the line rolls 180 degrees about
        itself (nothing moved in the sketch): a rolled lone line has no turn-over of its own, only
        the sketch's counts, so the side inverts and the circle stays put in the world (case 32,
        coordinator's ruling at phi = 180)"""
        a, b = V(2, 1, 0), V(12, 3, 0)
        f, sk, i = self._model(a, b)
        before = sk.Placement.multVec(sk.Geometry[i].Center)
        hinge = App.Placement(V(0, 0, 0), App.Rotation(b - a, 180), a)
        f.Placement = hinge
        sk.Placement = hinge.multiply(sk.Placement)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        world = sk.Placement.multVec(sk.Geometry[i].Center)
        self.assertLess((world - before).Length, 1e-6, f"{world}")

    def testContainerTurnedOverAboutOneLine(self):
        """Two datum lines in another Body, that Body turned over about the first line: the
        turn-over comes through the container (the first line itself only rolls), so both
        links invert alike, as when the sources themselves turn (review 5)"""
        own = self.doc.addObject("PartDesign::Body", "Own")
        other = self.doc.addObject("PartDesign::Body", "Other")
        lines = []
        for name, y in (("L1", 4), ("L2", 12)):
            line = other.newObject("PartDesign::Line", name)
            line.MapMode = "Deactivated"
            line.Placement = App.Placement(V(3, y, 0), App.Rotation(V(0, 1, 0), 90))
            lines.append(line)
        sk = own.newObject("Sketcher::SketchObject", "Sketch")
        sk.MapMode = "Deactivated"
        self.doc.recompute()
        sk.addExternal(lines[0].Name, "")
        sk.addExternal(lines[1].Name, "")
        self.doc.recompute()
        i = self._circle(sk, -3)
        k = self._circle(sk, -4)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        ci, ck = V(sk.Geometry[i].Center), V(sk.Geometry[k].Center)
        turn = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180), V(3, 4, 0))
        other.Placement = turn
        self.doc.recompute()
        self._assertAt(sk, i, flat(turn.multVec(ci)), "first line")
        self._assertAt(sk, k, flat(turn.multVec(ck)), "second line")

    def testGeometryDeletedThenTurned(self):
        """The sketch's own geometry ahead of the circle deleted (GeoIds shift): the link keeps
        its trust, and the next wide turn is decided (review 4)"""
        f = self._source("L1", V(2, 1, 0), V(12, 3, 0))
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        sk.addExternal(f.Name, "Edge1")
        dummy = sk.addGeometry(Part.LineSegment(V(20, 20, 0), V(25, 20, 0)), False)
        sk.addConstraint(C("Horizontal", dummy))  # deleted with it: the indices shift too
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        sk.delGeometry(dummy)
        i -= 1
        self.doc.recompute()
        at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
        f.Placement = at
        self.doc.recompute()
        self._assertAt(sk, i, flat(at.multVec(c0)), "turned")

    def testSourceTilted(self):
        """A source tilted 30 degrees about an axis in the sketch's plane (its move does not map
        the plane onto itself): today's rule; the circle stays at 5 from the new projection,
        on the same side"""
        f, sk, i = self._model(V(0, 0, 0), V(0, 10, 0))
        side0 = (sk.Geometry[i].Center.x > 0)
        f.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 30))
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        line = sk.ExternalGeo[2]
        self.assertAlmostEqual(line.EndPoint.y, 10 * math.cos(math.radians(30)), 9)
        c = sk.Geometry[i].Center
        self.assertAlmostEqual(abs(c.x), 5.0, 6)
        self.assertEqual(c.x > 0, side0)
        self.assertAlmostEqual(c.y, line.EndPoint.y / 2, 6)

    # FreeCAD-CH ops#1455 option B: each trusted link's lineage saved in the file
    # (notes/sketcher-lineage-in-file-1455.md; the case numbers are its section 7's)

    def _lineage(self, sk):
        return list(sk.ExternalLineage)

    def _digests(self, sk):
        """Per entry: its ref and its source's two digests (the entry's last two tokens)"""
        return [(e.split(" ")[0], e.split(" ")[-2:]) for e in self._lineage(sk)[1:]]

    def _reopenEdited(self, name, edit):
        """As _reopen, with the file's Document.xml passed through edit before the open"""
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, name + ".FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        with zipfile.ZipFile(path) as z:
            items = [(n, z.read(n)) for n in z.namelist()]
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for n, data in items:
                z.writestr(n, edit(data) if n == "Document.xml" else data)
        self.doc = App.openDocument(path)
        return folder

    @staticmethod
    def _stripLineage(xml):
        """A build without the property: an unknown property is skipped on open"""
        out = xml.replace(b'name="ExternalLineage"', b'name="ExternalLineageGone"')
        assert out != xml
        return out

    @staticmethod
    def _lineageVersion(xml):
        out = re.sub(
            rb'(<Property name="ExternalLineage".*?<String value=")v1(")',
            rb"\1v0\2",
            xml,
            count=1,
            flags=re.S,
        )
        assert out != xml
        return out

    @staticmethod
    def _lineageTruncated(xml):
        out = re.sub(
            rb'(<Property name="ExternalLineage".*?<String value="v1"/>\s*<String value="[^"]*?)'
            rb'[^"]{20}(")',
            rb"\1\2",
            xml,
            count=1,
            flags=re.S,
        )
        assert out != xml
        return out

    def testLineageWrittenForTrustedLinksOnly(self):
        """A link added and recomputed is trusted: one entry after the version; one whose side
        today's rule wrote (a fallback) has none (case 11)"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        lineage = self._lineage(sk)
        self.assertEqual(len(lineage), 2, lineage)
        self.assertEqual(lineage[0], "v1")
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("SketchExternalFrames")
        self._addedThenMoved()
        self.assertEqual(self._lineage(self.doc.getObject("Sketch")), [])

    def testLineageArmedAndDigestsKeptAcrossSave(self):
        """The digests of a raw feature, a Part::Box and a Pad in a Body are the same after a
        save and an open (probe P3): the open keeps every entry, and a recompute that changes
        nothing writes the same digests"""

        def raw():
            return self._source("L1", V(2, 1, 0), V(12, 3, 0)), "Edge1"

        def box():
            b = self.doc.addObject("Part::Box", "Box")
            b.Length, b.Width, b.Height = 10, 4, 2
            self.doc.recompute()
            edge = [
                k
                for k, e in enumerate(b.Shape.Edges)
                if {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
                == {(0.0, 0.0, 0.0), (10.0, 0.0, 0.0)}
            ][0]
            return b, f"Edge{edge + 1}"

        def pad():
            body = self.doc.addObject("PartDesign::Body", "Body")
            s1 = body.newObject("Sketcher::SketchObject", "S1")
            pts = [V(0, 0, 0), V(10, 0, 0), V(10, 4, 0), V(0, 4, 0)]
            for k in range(4):
                s1.addGeometry(Part.LineSegment(pts[k], pts[(k + 1) % 4]))
            p = body.newObject("PartDesign::Pad", "Pad")
            p.Profile = s1
            p.Length = 3
            self.doc.recompute()
            edge = [
                k
                for k, e in enumerate(p.Shape.Edges)
                if {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
                == {(0.0, 0.0, 3.0), (10.0, 0.0, 3.0)}
            ][0]
            return p, f"Edge{edge + 1}"

        for name, make in (("raw", raw), ("box", box), ("pad", pad)):
            with self.subTest(source=name):
                App.closeDocument(self.doc.Name)
                self.doc = App.newDocument("SketchExternalFrames")
                src, sub = make()
                sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
                self.doc.recompute()
                sk.addExternal(src.Name, sub)
                self.doc.recompute()
                self._circle(sk, -3)
                self.doc.recompute()
                saved = self._lineage(sk)
                self.assertEqual(len(saved), 2, f"{name}: {saved}")
                digests = self._digests(sk)
                srcName = src.Name
                folder = self._reopen("digests" + name)
                try:
                    sk = self.doc.getObject("Sketch")
                    self.assertEqual(self._lineage(sk), saved, f"{name}: not armed")
                    src = self.doc.getObject(srcName)
                    src.touch()
                    sk.touch()
                    self.doc.recompute()
                    self.assertEqual(self._digests(sk), digests, name)
                finally:
                    shutil.rmtree(folder, ignore_errors=True)

    def testReopenThenTurnedOverAboutX(self):
        """Saved, reopened, the source turned over about the X axis (case 2): the circle follows
        the reflection (on integration and with the lineage only in session: 10 off)"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        c0 = V(sk.Geometry[i].Center)
        folder = self._reopen("turnedover")
        try:
            f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
            at = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
            f.Placement = at
            self.doc.recompute()
            self._assertAt(sk, i, flat(at.multVec(c0)), "turned over")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testSavedUnrecomputedThenReopenedDecides(self):
        """The source turned 135 degrees and the file saved before a recompute (cases 7, 9):
        the saved record is the last rebuild's, so the recompute after the open is a decided
        step from it and lands on the turn's image, and so does another 120"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        c0 = V(sk.Geometry[i].Center)
        at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
        f.Placement = at
        folder = self._reopen("unrecomputed")
        try:
            f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
            self.doc.recompute()
            self._assertAt(sk, i, flat(at.multVec(c0)), "after the open")
            self._secondTurn(f, sk, i, c0, at, "second turn")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testReopenThenBoxTurnedOver(self):
        """A Part::Box source (re-made on every recompute, a new TShape), reopened, then turned
        over about X (case 5): its digests are the saved ones, so the turn-over is decided and
        the circle mirrors with the edge's side (today's leaves it, the line being unchanged)"""
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 4, 2
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        sk.Placement = App.Placement(V(0, 0, 2), App.Rotation())
        self.doc.recompute()
        edge = [
            k
            for k, e in enumerate(box.Shape.Edges)
            if {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
            == {(0.0, 0.0, 2.0), (10.0, 0.0, 2.0)}
        ][0]
        sk.addExternal(box.Name, f"Edge{edge + 1}")
        self.doc.recompute()
        i = self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(sk.solve(), 0)
        c0 = V(sk.Geometry[i].Center)
        folder = self._reopen("box")
        try:
            box, sk = self.doc.getObject("Box"), self.doc.getObject("Sketch")
            box.Placement = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 180))
            self.doc.recompute()
            self._assertAt(sk, i, V(c0.x, -c0.y, 0), "box turned over")
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testSourceResizedBeforeSaveKeepsLineage(self):
        """A Part::Box whose Width changed and saved unrecomputed (case 25): the linked edge is
        the same but the whole source is not. The faces at the edge look as they did, so after the
        open the recompute decides by the source's frame and the link keeps its trust (ops#1574)"""
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 10, 4, 2
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        edge = [
            k
            for k, e in enumerate(box.Shape.Edges)
            if {(round(v.X, 6), round(v.Y, 6), round(v.Z, 6)) for v in e.Vertexes}
            == {(0.0, 0.0, 0.0), (10.0, 0.0, 0.0)}
        ][0]
        sk.addExternal(box.Name, f"Edge{edge + 1}")
        self.doc.recompute()
        self._circle(sk, -3)
        self.doc.recompute()
        self.assertEqual(len(self._lineage(sk)), 2)
        box.Width = 6
        folder = self._reopen("remade")
        try:
            sk = self.doc.getObject("Sketch")
            self.assertEqual(len(self._lineage(sk)), 2, "armed at open")
            self.doc.recompute()
            self.assertEqual(len(self._lineage(sk)), 2)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testLineageOfAnotherVersionOrTruncatedArmsNothing(self):
        """An entry 0 of another version, or an entry that does not parse whole (cases 27, 35):
        the open drops the property and the first turn is today's (it mirrors)"""
        for name, edit in (("version", self._lineageVersion), ("truncated", self._lineageTruncated)):
            with self.subTest(edit=name):
                App.closeDocument(self.doc.Name)
                self.doc = App.newDocument("SketchExternalFrames")
                f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
                c0 = V(sk.Geometry[i].Center)
                folder = self._reopenEdited(name, edit)
                try:
                    f, sk = self.doc.getObject("L1"), self.doc.getObject("Sketch")
                    self.assertEqual(self._lineage(sk), [], name)
                    at = App.Placement(V(1, 2, 0), App.Rotation(Z, 135), V(5, 0, 0))
                    f.Placement = at
                    self.doc.recompute()
                    self.assertEqual(sk.solve(), 0)
                    got = (sk.Geometry[i].Center - flat(at.multVec(c0))).Length
                    self.assertAlmostEqual(got, 10.0, 6, name)
                finally:
                    shutil.rmtree(folder, ignore_errors=True)

    def testCopiedSketchArmsNothing(self):
        """A sketch copied with its source, and alone, into another document (case 22): the copy
        is restored while the target imports, so its property is emptied and nothing is armed"""
        f, sk, i = self._model(V(2, 1, 0), V(12, 3, 0))
        self.assertEqual(len(self._lineage(sk)), 2)
        for name, objs in (("with source", [f, sk]), ("alone", [sk])):
            with self.subTest(copy=name):
                other = App.newDocument("SketchExternalFramesCopy")
                try:
                    copies = other.copyObject(objs, False)
                    copies = copies if isinstance(copies, (list, tuple)) else [copies]
                    sketches = [o for o in copies if o.isDerivedFrom("Sketcher::SketchObject")]
                    self.assertEqual(len(sketches), 1)
                    self.assertEqual(self._lineage(sketches[0]), [], name)
                finally:
                    App.closeDocument(other.Name)


if __name__ == "__main__":
    unittest.main()
