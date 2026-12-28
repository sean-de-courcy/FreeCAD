# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH ops#1574: a source with a new shape still tells that it turned over: by its frame, where the
# faces at the edge look the way the frame says.
# Designed geometry: a source 30 x 12 x 10 from the origin, a circle at signed Distance 5 beyond its edge at
# y = 12, z = 0 and at x = 15 from the sketch's origin (DoF 0). Turned over about X it belongs at -y.

import os
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher

V = App.Vector
C = Sketcher.Constraint
OVER = App.Placement(V(), App.Rotation(V(1, 0, 0), 180))
BACK = App.Placement()
AROUND = App.Placement(V(), App.Rotation(V(0, 0, 1), 180))
PLANES = {
    "XY": App.Placement(),
    "XZ": App.Placement(V(), App.Rotation(V(1, 0, 0), 90)),
    "YZ": App.Placement(V(), App.Rotation(V(1, 1, 1), 120)),
    "slanted": App.Placement(V(3, -4, 5), App.Rotation(V(2, -1, 3), 50)),
}
# each source with each of its sizes made 20, and where the circle belongs then
SIZES = [
    (kind, name, 25 if name == "Width" else 17)
    for kind, names in (
        ("box", ("Length", "Width", "Height")),
        ("sketch", ("Length", "Width")),
        ("pad", ("Length", "Width", "Height")),
    )
    for name in names
]


class TestSketchResizedSource(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("SketchResizedSource")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _new(self, kind):
        App.closeDocument(self.doc.Name)
        self.doc = App.newDocument("SketchResizedSource")
        if kind == "box":
            source = self.doc.addObject("Part::Box", "Src")
            source.Length, source.Width, source.Height = 30, 12, 10
        elif kind == "sketch":
            source = self._rectangle(self.doc.addObject("Sketcher::SketchObject", "Src"))
        else:
            body = self.doc.addObject("PartDesign::Body", "Body")
            profile = self._rectangle(body.newObject("Sketcher::SketchObject", "Profile"))
            source = body.newObject("PartDesign::Pad", "Src")
            source.Profile = profile
            source.Length = 10
        self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        self._holdTo(source)

    def _holdTo(self, source):
        """the circle, at 5 from the source's edge"""
        sk = self.doc.Sketch
        inside = sk.Placement.inverse()
        edge = next(
            i + 1
            for i, e in enumerate(source.Shape.Edges)
            if all(abs(p.y - 12) < 1e-9 and abs(p.z) < 1e-9 for p in (inside * v.Point for v in e.Vertexes))
        )
        sk.addExternal(source.Name, f"Edge{edge}")
        sk.addGeometry(Part.Circle(V(15, 17, 0), V(0, 0, 1), 2))
        sk.addConstraint(
            [C("Radius", 0, 2.0), C("DistanceX", -1, 1, 0, 3, 15.0), C("Distance", 0, 3, -3, 5.0)]
        )
        self.doc.recompute()
        self._isAt(17)

    @staticmethod
    def _rectangle(sk):
        p = [V(0, 0, 0), V(30, 0, 0), V(30, 12, 0), V(0, 12, 0)]
        sk.addGeometry([Part.LineSegment(p[i], p[(i + 1) % 4]) for i in range(4)])
        sk.addConstraint([C("Coincident", i, 2, (i + 1) % 4, 1) for i in range(4)])
        sk.addConstraint(
            [C("Horizontal", 0), C("Vertical", 1), C("Horizontal", 2), C("Vertical", 3)]
            + [C("Coincident", 0, 1, -1, 1)]
        )
        sk.Label2 = str(sk.addConstraint(C("DistanceX", 0, 1, 0, 2, 30.0)))
        sk.addConstraint(C("DistanceY", 1, 1, 1, 2, 12.0))
        return sk

    def _size(self, kind, name, value):
        if kind == "box" or name == "Height":
            setattr(self.doc.Src, "Length" if kind == "pad" else name, value)
            return
        profile = self.doc.Src if kind == "sketch" else self.doc.Profile
        profile.setDatum(int(profile.Label2) + (name == "Width"), float(value))

    def _place(self, kind, placement):
        (self.doc.Body if kind == "pad" else self.doc.Src).Placement = placement

    def _isAt(self, y, marked=0, status=("Valid",)):
        self.doc.recompute()
        sk = self.doc.Sketch
        center = sk.Geometry[0].Center
        self.assertLess((center - V(15, y, 0)).Length, 1e-6, center)
        self.assertEqual(len(sk.getTurnedConstraints()), marked, sk.getStatusString())
        if not marked:
            self.assertIn(sk.getStatusString(), status)

    def testResizedThenTurnedOver(self):
        for kind, name, y in SIZES:
            with self.subTest(source=kind, size=name):
                self._new(kind)
                self._size(kind, name, 20)
                self._isAt(y)
                self._place(kind, OVER)
                self._isAt(-y)
                self._place(kind, BACK)
                self._isAt(y)

    def testResizedAndTurnedOverInOneStep(self):
        for kind, name, y in SIZES:
            with self.subTest(source=kind, size=name):
                self._new(kind)
                self._size(kind, name, 20)
                self._place(kind, OVER)
                self._isAt(-y)
                self._size(kind, name, {"Length": 30, "Width": 12, "Height": 10}[name])
                self._place(kind, BACK)
                self._isAt(17)

    def testAcrossAReopen(self):
        """Resized before the file is saved, or only after it is opened"""
        for before in (True, False):
            for kind in ("box", "sketch", "pad"):
                with self.subTest(source=kind, before=before), tempfile.TemporaryDirectory() as folder:
                    self._new(kind)
                    if before:
                        self._size(kind, "Length", 20)
                        self._isAt(17)
                    path = os.path.join(folder, "resized.FCStd")
                    self.doc.saveAs(path)
                    App.closeDocument(self.doc.Name)
                    self.doc = App.openDocument(path)
                    if not before:
                        self._size(kind, "Length", 20)
                        self._isAt(17)
                    self._place(kind, OVER)
                    self._isAt(-17)

    def testAPadReversedStays(self):
        """One face at the edge looks the other way and the rest stays: no motion, so as before ops#1574"""
        self._new("pad")
        self.doc.Src.Reversed = True
        self._isAt(17)

    def _lineSource(self):
        """The source is one line of a sketch, from (0, 12) to (30, 12)"""
        self._new("sketch")
        src = self.doc.addObject("Sketcher::SketchObject", "Line")
        src.addGeometry(Part.LineSegment(V(0, 12, 0), V(30, 12, 0)))
        sk = self.doc.Sketch
        sk.deleteAllGeometry()
        sk.delExternal(0)
        self.doc.recompute()
        sk.addExternal("Line", "Edge1")
        sk.addGeometry(Part.Circle(V(15, 17, 0), V(0, 0, 1), 2))
        sk.addConstraint(
            [C("Radius", 0, 2.0), C("DistanceX", -1, 1, 0, 3, 15.0), C("Distance", 0, 3, -3, 5.0)]
        )
        self._isAt(17)
        return src

    def testALineDrawnFromItsOtherEndStays(self):
        src = self._lineSource()
        src.Geometry = [Part.LineSegment(V(30, 12, 0), V(0, 12, 0))]
        # the new line has a new name, and is found by its place
        again = "Warning: Edge reference found again in the same place (ExternalGeometry[0])"
        self._isAt(17, status=("Valid", again))

    def testALineWhoseEndsChangePlacesStays(self):
        """The same line with the same ends' names, each end where the other was"""
        src = self._lineSource()
        src.moveGeometry(0, 2, V(-5, 12, 0))
        src.moveGeometry(0, 1, V(30, 12, 0))
        src.moveGeometry(0, 2, V(0, 12, 0))
        self._isAt(17)

    def testALineSwungAboutItsEndTakesItsSide(self):
        """Half a turn about its start, inside its sketch: the sides turn with it (ops#1531)"""
        src = self._lineSource()
        src.moveGeometry(0, 2, V(-30, 12, 0))
        self._isAt(7)

    def testResizedAndTurnedInItsPlaneInOneStep(self):
        """Half a turn in the sketch's plane carries the sides along, and says nothing"""
        for kind, name, y in SIZES:
            with self.subTest(source=kind, size=name):
                self._new(kind)
                self._size(kind, name, 20)
                self._place(kind, AROUND)
                self._isAt(-y)

    def testAcrossAnUndo(self):
        """The turn-over undone and made again, then the size undone too"""
        for kind in ("box", "sketch", "pad"):
            with self.subTest(source=kind):
                self._new(kind)
                self.doc.UndoMode = 1
                self.doc.openTransaction("size")
                self._size(kind, "Width", 20)
                self._isAt(25)
                self.doc.commitTransaction()
                for _ in range(2):
                    self.doc.openTransaction("over")
                    self._place(kind, OVER)
                    self._isAt(-25)
                    self.doc.commitTransaction()
                    self.doc.undo()
                    self._isAt(25)
                self.doc.undo()
                self._place(kind, OVER)
                self._isAt(-17)

    def _remade(self):
        """A pad drawn as its mirror image and padded the other way: turned over about X in its geometry"""
        self._new("pad")
        self._size("pad", "Width", -12)
        self.doc.Src.Reversed = True

    def _looks(self, *box):
        bound = self.doc.Src.Shape.BoundBox.transformed(self.doc.Body.Placement.toMatrix())
        found = (bound.YMin, bound.YMax, bound.ZMin, bound.ZMax)
        self.assertLess(max(abs(x - y) for x, y in zip(found, box)), 1e-6, found)

    def testATurnOverInsideTheShapeIsNotSeen(self):
        """No frame moved: the older rule, which keeps the side the line's direction gives"""
        self._remade()
        self._isAt(-7)
        self._looks(-12, 0, -10, 0)

    def _leftBehind(self):
        """A pad reversed and turned over in one step: the frame says over, a face disagrees"""
        self._new("pad")
        self.doc.Src.Reversed = True
        self._place("pad", OVER)
        self._isAt(-7, marked=1)
        return self.doc.Sketch

    def testASideThatCannotBeToldIsMarked(self):
        sk = self._leftBehind()
        self.assertIn("may have turned over with its source", sk.getStatusString())
        self.assertNotIn("turned past 90 degrees", sk.getStatusString())
        sk.touch()
        self._isAt(-7, marked=1)
        sk.acceptTurnedConstraints(sk.getTurnedConstraints())
        sk.touch()
        self._isAt(-7)

    def testTheMarkGoesWhenTheSourceIsBack(self):
        self._leftBehind()
        self._place("pad", BACK)
        self._isAt(17)

    def testAnUndoneTurnOverIsNoTurnOver(self):
        """Without trust, and the turn-over undone: the next recompute compares with nothing"""
        self._new("pad")
        self.doc.UndoMode = 1
        self.doc.Src.Reversed = True
        self._isAt(17)
        self.doc.openTransaction("over")
        self._place("pad", OVER)
        self._isAt(-7, marked=1)
        self.doc.commitTransaction()
        self.doc.undo()
        self.doc.Sketch.touch()
        self._isAt(17)

    def testNothingHeldToItIsNotMarked(self):
        self._new("pad")
        self.doc.Sketch.delConstraint(2)
        self.doc.Src.Reversed = True
        self._place("pad", OVER)
        self.doc.recompute()
        self.assertEqual(self.doc.Sketch.getStatusString(), "Valid")

    def testASolidRemadeTheOtherWayRoundIsMarked(self):
        """Its placement turned over and its shape back: it looks unmoved, and so the side stays"""
        self._remade()
        self._place("pad", OVER)
        self._isAt(17, marked=1)
        self._looks(0, 12, 0, 10)

    def _extruded(self, plane, whole=False):
        """the rectangle on this plane, extruded along its normal by a direction of the solid's own; the
        circle's sketch lies on the same plane"""
        self._new("sketch")
        self.doc.Sketch.deleteAllGeometry()
        self.doc.Sketch.delExternal(0)
        self.doc.Src.Placement = self.doc.Sketch.Placement = plane
        solid = self.doc.addObject("Part::Extrusion", "Solid")
        solid.Base = self.doc.Src
        solid.DirMode = "Custom"
        solid.Dir = plane.Rotation.multVec(V(0, 0, 1))
        solid.LengthFwd = 10
        solid.Solid = True
        used = solid
        if whole:
            used = self.doc.addObject("Part::Compound", "Whole")
            used.Links = [solid]
        self.doc.recompute()
        self._holdTo(used)
        return solid

    def testASolidExtrudedTheSameWayFromATurnedSketchIsNotMarked(self):
        """Only its sketch turns over; the solid still rises, so its sides are the line's, with nothing to
        check. Turned over by its own placement and extruded the other way, it is marked"""
        for name, plane in PLANES.items():
            for whole in (False, True):
                with self.subTest(plane=name, compound=whole):
                    solid = self._extruded(plane, whole)
                    for turn, length, y in ((OVER, 10, -7), (BACK, 10, 17), (OVER, 8, -7), (BACK, 6, 17)):
                        self.doc.Src.Placement = plane * turn
                        solid.LengthFwd = length
                        self._isAt(y)
                    solid.Dir = -solid.Dir
                    solid.Placement = plane * OVER * plane.inverse()
                    self._isAt(-7, marked=1)

    def testASolidThatTurnedWithItsSketchIsMarked(self):
        """Extruded along the sketch's normal the solid turns over with it, though its faces are placed as
        before; the turns before it left the older rule to tell. So does a surface, whose one face at the
        line looks the same way either way"""
        for name, plane, whole in ((n, p, w) for n, p in PLANES.items() for w in (True, False)):
            with self.subTest(plane=name, solid=whole):
                solid = self._extruded(plane)
                for turn, y in ((OVER, -7), (BACK, 17)):
                    self.doc.Src.Placement = plane * turn
                    self._isAt(y)
                solid.DirMode = "Normal"
                solid.Solid = whole
                self._isAt(17)
                self.doc.Src.Placement = plane * OVER
                self.doc.recompute()
                inside = plane.inverse()
                self.assertLess(min((inside * v.Point).z for v in solid.Shape.Vertexes), -9.9)
                self._isAt(-7, marked=1)

    def testAValueTypedBackKeepsTheMark(self):
        """ops#1551: a mirrored box, the mirror's plane changed and the Body turned over in one step so that
        it looks unmoved. Its vertices have no names of their own that tell, and the figure the first value
        had is from before, without the mark"""
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 30, 12, 10
        mirror = self.doc.addObject("Part::Mirroring", "Mirror")
        mirror.Source = box
        mirror.Normal = V(0, 0, 1)
        body = self.doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = mirror
        sk = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        self.doc.recompute()
        self._holdTo(body.Group[0])
        sk.setDatum(2, 8)
        self._isAt(20)
        mirror.Normal = V(0, 1, 0)
        self._place("pad", OVER)
        self._isAt(20, marked=1)
        sk.setDatum(2, 5)
        self._isAt(17, marked=1)

    def testTheMarkOutlivesAReopen(self):
        """It says the same after the file is opened, and still goes when the source is turned back"""
        self._leftBehind()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "marked.FCStd")
            self.doc.saveAs(path)
            App.closeDocument(self.doc.Name)
            self.doc = App.openDocument(path)
            sk = self.doc.Sketch
            sk.touch()
            self._isAt(-7, marked=1)
            self.assertIn("may have turned over with its source", sk.getStatusString())
            self.assertNotIn("turned past 90 degrees", sk.getStatusString())
            self._place("pad", BACK)
            self._isAt(17)

    def testAcceptedThenTurnedOverAgainIsMarkedAgain(self):
        sk = self._leftBehind()
        sk.acceptTurnedConstraints(sk.getTurnedConstraints())
        self._isAt(-7)
        self._place("pad", BACK)
        self._isAt(17, marked=1)

    def testTheSketchTurnedOverIsNotItsSource(self):
        self._new("pad")
        self.doc.Src.Reversed = True
        self._isAt(17)
        self.doc.Sketch.Placement = OVER
        self._isAt(-7)

    def testALineRolledAboutItselfIsNotMarked(self):
        src = self._lineSource()
        src.moveGeometry(0, 2, V(20, 12, 0))
        src.Placement = App.Placement(V(), App.Rotation(V(1, 0, 0), 180), V(0, 12, 0))
        self._isAt(17)
