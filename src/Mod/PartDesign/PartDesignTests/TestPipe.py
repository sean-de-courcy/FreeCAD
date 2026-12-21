# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

import itertools
import math
import os
import re
import tempfile
import time
import unittest

import FreeCAD
import Part
import Sketcher
import TestSketcherApp

from PartDesignTests.Scenarios import models

App = FreeCAD


class TestPipe(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestPipe")

    def testSimpleAdditivePipeCase(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.ProfileSketch = self.Doc.addObject("Sketcher::SketchObject", "ProfileSketch")
        self.Body.addObject(self.ProfileSketch)
        TestSketcherApp.CreateCircleSketch(self.ProfileSketch, (0, 0), 1)
        self.Doc.recompute()
        self.SpineSketch = self.Doc.addObject("Sketcher::SketchObject", "SpineSketch")
        self.Body.addObject(self.SpineSketch)
        self.SpineSketch.MapMode = "FlatFace"
        self.SpineSketch.AttachmentSupport = (self.Doc.XZ_Plane, [""])
        self.Doc.recompute()
        self.SpineSketch.addGeometry(
            Part.LineSegment(App.Vector(0.0, 0.0, 0), App.Vector(0, 1, 0)), False
        )
        self.SpineSketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
        self.SpineSketch.addConstraint(Sketcher.Constraint("PointOnObject", 0, 2, -2))
        self.SpineSketch.addConstraint(Sketcher.Constraint("DistanceY", 0, 1, 0, 2, 1))
        self.Doc.recompute()
        self.AdditivePipe = self.Doc.addObject("PartDesign::AdditivePipe", "AdditivePipe")
        self.Body.addObject(self.AdditivePipe)
        self.AdditivePipe.Profile = self.ProfileSketch
        self.AdditivePipe.Spine = self.SpineSketch
        self.Doc.recompute()
        self.assertAlmostEqual(self.AdditivePipe.Shape.Volume, 3.14159265)

    def testRecomputeWithNothingTouchedRunsNothing(self):
        """A recompute with nothing touched runs no object of a Body with a pipe (ops#640). Pipe
        declared a Midplane of its own beside ProfileBased's: the inherited one then was in no
        property list, so no recompute cleared the touched state it was constructed with, and
        the pipe, with every feature after it, ran in every recompute."""
        self.testSimpleAdditivePipeCase()
        pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(pad)
        pad.Profile = self.ProfileSketch
        pad.Length = 3
        self.Doc.recompute()
        self.assertTrue(pad.isValid() and self.AdditivePipe.isValid())
        volume = self.Body.Shape.Volume
        for obj in self.Doc.Objects:
            self.assertFalse(obj.MustExecute, obj.Name)
            self.assertNotIn("Touched", obj.State, obj.Name)
        self.assertEqual(self.Doc.recompute(), 0)
        self.assertEqual(self.Doc.recompute(), 0)
        # A change of the pipe still runs it and what follows: the wall option that shares the
        # name (the registered Midplane) is the pipe's one input here
        self.AdditivePipe.Midplane = True
        self.assertTrue(self.AdditivePipe.MustExecute)
        self.assertEqual(self.Doc.recompute(), 3)  # the pipe, the pad, the Body
        self.assertAlmostEqual(self.Body.Shape.Volume, volume)
        self.assertEqual(self.Doc.recompute(), 0)

    def testNewPurgedObjectAsksNothing(self):
        """No PartDesign object asks to run once it is purged with nothing set since (ops#640):
        one that does reads a property no purge reaches, as the three pipe types did."""
        made = 0
        for name in sorted(t for t in self.Doc.supportedTypes() if t.startswith("PartDesign::")):
            try:
                obj = self.Doc.addObject(name, "Probe")
            except Exception:
                continue  # an abstract type
            made += 1
            obj.purgeTouched()
            self.assertFalse(obj.MustExecute, name)
            self.Doc.removeObject(obj.Name)
        self.assertGreater(made, 50)

    def testSimpleSubtractivePipeCase(self):
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.ProfileSketch = self.Doc.addObject("Sketcher::SketchObject", "ProfileSketch")
        self.Body.addObject(self.ProfileSketch)
        TestSketcherApp.CreateCircleSketch(self.ProfileSketch, (0, 0), 1)
        self.Doc.recompute()
        self.SpineSketch = self.Doc.addObject("Sketcher::SketchObject", "SpineSketch")
        self.Body.addObject(self.SpineSketch)
        self.SpineSketch.MapMode = "FlatFace"
        self.SpineSketch.AttachmentSupport = (self.Doc.XZ_Plane, [""])
        self.Doc.recompute()
        self.SpineSketch.addGeometry(
            Part.LineSegment(App.Vector(0.0, 0.0, 0), App.Vector(0, 1, 0)), False
        )
        self.SpineSketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -1, 1))
        self.SpineSketch.addConstraint(Sketcher.Constraint("PointOnObject", 0, 2, -2))
        self.SpineSketch.addConstraint(Sketcher.Constraint("DistanceY", 0, 1, 0, 2, 1))
        self.Doc.recompute()
        self.PadSketch = self.Doc.addObject("Sketcher::SketchObject", "PadSketch")
        self.Body.addObject(self.PadSketch)
        TestSketcherApp.CreateRectangleSketch(self.PadSketch, (-5, -5), (10, 10))
        self.Doc.recompute()
        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Body.addObject(self.Pad)
        self.Pad.Profile = self.PadSketch
        self.Pad.Length = 1.0
        self.Doc.recompute()
        self.SubtractivePipe = self.Doc.addObject("PartDesign::SubtractivePipe", "SubtractivePipe")
        self.Body.addObject(self.SubtractivePipe)
        self.SubtractivePipe.Profile = self.ProfileSketch
        self.SubtractivePipe.Spine = self.SpineSketch
        self.Doc.recompute()
        self.assertAlmostEqual(self.SubtractivePipe.Shape.Volume, 100 - 3.14159265)

    def tearDown(self):
        # closing doc
        FreeCAD.closeDocument("PartDesignTestPipe")
        # print ("omit closing document for debugging")


V = App.Vector
XZ = App.Placement(V(0, 0, 0), App.Rotation(V(1, 0, 0), 90))


def turned(z, degrees, length):
    """In an XZ sketch: the end of a leg of `length` from (0, z), turned `degrees` from +Z
    towards +X."""
    return (length * math.sin(math.radians(degrees)), z + length * math.cos(math.radians(degrees)))


def onPlane(axis, value):
    """Whether a point lies on the plane where the coordinate `axis` (0, 1, 2) is `value`."""
    return lambda point: abs(point[axis] - value) < 1e-6


def elementsOf(shape, kind):
    return {"Face": shape.Faces, "Edge": shape.Edges, "Vertex": shape.Vertexes}[kind]


def firstName(shape, element):
    names = shape.ElementReverseMap[element]
    return names if isinstance(names, str) else names[0]


def lastSection(shape, element):
    return App.getDecodedMappedName(firstName(shape, element))[-1]


def place(element):
    return element.Point if element.ShapeType == "Vertex" else element.CenterOfMass


def elementsWhere(shape, kind, test):
    """The names (`Edge3`) of the shape's edges or vertices that lie wholly where `test` holds."""
    found = []
    for index, element in enumerate(elementsOf(shape, kind), 1):
        points = [element.Point] if kind == "Vertex" else element.discretize(9)
        if all(test(point) for point in points):
            found.append(f"{kind}{index}")
    return found


class TestPipeEndNames(unittest.TestCase):
    """A Pipe's start edges and vertices keep the profile's names, its end ones are the last
    section's projections (PRJ), and the edges at a bend keep their names from the side faces
    (ops#351). Before, both ends were named `UPP` from the side faces: a start edge's name then
    had the shape of the bend edge's beside it, and the solver took the one for the other."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestPipeEndNames")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.InternNames = False  # plain names as text (ops#6 Q6)
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def sketch(self, name, geometry, **placement):
        return models.sketch(self.doc, name, geometry, self.body, **placement)

    def lPath(self):
        """Up 30 along Z, then 20 along X."""
        return self.sketch("Path", models.polyline([(0, 0), (0, 30), (20, 30)]), placement=XZ)

    def line(self, start=0, end=30):
        """Along Z from z = start to z = end."""
        return self.sketch("Path", models.polyline([(0, start), (0, end)]), placement=XZ)

    def square(self, name="Profile", half=2, z=0):
        return self.sketch(name, models.rectangle(-half, -half, half, half), z=z)

    def pipe(self, profile, spine, kind="AdditivePipe", **properties):
        pipe = self.body.newObject("PartDesign::" + kind, "Pipe")
        pipe.Profile = profile
        pipe.Spine = (spine, [])
        # These pipes sweep both ways from a profile in the middle (ops#351's ends), as before
        # Onshape's one-way default (ops#640, SW0)
        properties.setdefault("ExtendToFullPath", True)
        for name, value in properties.items():
            setattr(pipe, name, value)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        return pipe

    def assertStartKeepsNames(self, shape, sketch, atStart, kinds=("Edge", "Vertex"), shift=V()):
        """Each edge and vertex at the start has the name of the sketch's element at its place
        (the pipe starts where the profile lies), or `shift` away from it (the start nearest the
        profile, when the profile lies inside the spine)."""
        for kind in kinds:
            own = [
                (place(element), firstName(sketch.Shape, f"{kind}{index}"))
                for index, element in enumerate(elementsOf(sketch.Shape, kind), 1)
            ]
            starts = elementsWhere(shape, kind, atStart)
            self.assertEqual(len(starts), len(own), (kind, starts))
            for element in starts:
                where = place(shape.getElement(element)) - shift
                expected = [name for at, name in own if at.isEqual(where, 1e-6)]
                self.assertEqual(len(expected), 1, (element, where))
                self.assertEqual(firstName(shape, element), expected[0], element)

    def assertEndProjects(self, shape, sketch, atEnd, kinds=("Edge", "Vertex")):
        """Each edge and vertex at the end is named as a projection (PRJ) by the pipe of one
        element of the sketch (its last section), each element once. With `atEnd` None, the end
        is whatever is named so."""
        for kind in kinds:
            own = sorted(
                firstName(sketch.Shape, f"{kind}{index}")
                for index in range(1, len(elementsOf(sketch.Shape, kind)) + 1)
            )
            if atEnd is None:
                ends = [
                    f"{kind}{index}"
                    for index in range(1, len(elementsOf(shape, kind)) + 1)
                    if "PRJ" in lastSection(shape, f"{kind}{index}")["mapperFlags"]
                ]
            else:
                ends = elementsWhere(shape, kind, atEnd)
            self.assertEqual(len(ends), len(own), (kind, ends))
            linked = []
            for element in ends:
                last = lastSection(shape, element)
                self.assertIn("PRJ", last["mapperFlags"], (element, firstName(shape, element)))
                self.assertEqual(last["opCode"], "PSH", (element, firstName(shape, element)))
                linked += last["linkedNames"]
            self.assertEqual(sorted(linked), own, kind)

    def assertNamesDistinct(self, shape):
        names = {}
        for kind in ("Face", "Edge", "Vertex"):
            for index in range(1, len(elementsOf(shape, kind)) + 1):
                names.setdefault(firstName(shape, f"{kind}{index}"), []).append(f"{kind}{index}")
        self.assertEqual([elements for elements in names.values() if len(elements) > 1], [])

    def testLPathEnds(self):
        """A square with a round hole (two wires) along an L path: both wires' start elements
        keep the sketch's names, the end ones (at x = 20) are their projections, and the edges at
        the bend (on the plane x + z = 30) are generated from the bend's corner (a `PCV` source,
        not the path's vertex, `g1v2,g2v1`) and their profile edge (ops#415; they were `UPP`,
        named from the side faces they bound)."""
        path = self.lPath()
        profile = self.sketch("Profile", models.rectangle(-2, -2, 2, 2) + [models.circle(0, 0, 1)])
        pipe = self.pipe(profile, path, Transition="Right corner")
        shape = pipe.Shape
        self.assertAlmostEqual(shape.Volume, 800 - 50 * math.pi, 2)
        self.assertStartKeepsNames(shape, profile, onPlane(2, 0))
        self.assertEndProjects(shape, profile, onPlane(0, 20))
        bend = elementsWhere(shape, "Edge", lambda p: abs(p.x + p.z - 30) < 1e-6)
        self.assertTrue(bend)
        for element in bend:
            last = lastSection(shape, element)
            self.assertIn("GEN", last["mapperFlags"], element)
            corners = [
                name for name in last["linkedNames"]
                if App.getDecodedMappedName(name)[-1]["opCode"] == "PCV"
            ]
            self.assertEqual(len(corners), 1, (element, firstName(shape, element)))
            self.assertNotIn("g1v2", firstName(shape, element), element)
        self.assertNamesDistinct(shape)

    def testLegNamesCarryTheSpineEdge(self):
        """The square along an L path: each side face and lateral edge is named from its spine
        edge too, so the two legs' faces of one profile edge differ only in the spine's line
        (ops#415). Named from the profile alone, they were told apart by the legs' order, and a
        segment added at the spine's start moved every reference to another leg silently
        (TestNamingScenarios' PipeLegs area)."""
        path = self.lPath()
        profile = self.square()
        # Refine off: it merges the legs' coplanar faces y = +-2
        shape = self.pipe(profile, path, Transition="Right corner", Refine=False).Shape
        # the spine's lines' names, as a source's appear inside a name (`;` escaped)
        spine = [firstName(path.Shape, f"Edge{index}").replace(";", "^;") for index in (1, 2)]
        # a source's name holds its owner's tag (the sketch's ID)
        tag = "^;_^;%d^;" % path.ID

        def leg(element):
            # the first leg runs along Z, x -2..2 and z below 28; the second along X, x past 2
            at = place(element)
            return 0 if at.x < 2 + 1e-6 and at.z < 28 - 1e-6 else 1 if at.x > 2 + 1e-6 else None

        for kind, count in (("Face", 8), ("Edge", 8)):
            sides = {}
            for index, element in enumerate(elementsOf(shape, kind), 1):
                if kind == "Edge" and not element.Curve.Direction.cross(
                    V(0, 0, 1) if leg(element) == 0 else V(1, 0, 0)
                ).Length < 1e-9:
                    continue  # not a lateral edge
                at = place(element)
                if leg(element) is None or (
                    kind == "Face" and (abs(at.z) < 1e-6 or abs(at.x - 20) < 1e-6)
                ):
                    continue  # a cap, or at the corner
                sides.setdefault(leg(element), []).append(f"{kind}{index}")
            self.assertEqual(sorted(len(v) for v in sides.values()), [count // 2] * 2, sides)
            for legIndex, elements in sides.items():
                for element in elements:
                    name = firstName(shape, element)
                    self.assertIn(tag, name, (element, name))
                    self.assertIn(spine[legIndex], name, (element, name))
            # leg B's names are leg A's with the spine's line changed (the sources sorted as
            # text, so their order may differ)
            def legless(element, line):
                name = firstName(shape, element).replace(line, "<leg>")
                found = re.match(r"(_;)(.*?)(;\d+;PSH;.*)", name)
                self.assertTrue(found, name)
                return found[1] + ",".join(sorted(found[2].split(","))) + found[3]

            self.assertEqual(
                {legless(e, spine[0]) for e in sides[0]},
                {legless(e, spine[1]) for e in sides[1]},
                kind,
            )
        self.assertNamesDistinct(shape)

    def testTransitionsAndModes(self):
        """The same names under each transition and in Frenet mode, on the pipe's own solid
        (AddSubShape). "Transformed" fails at this right angle (ops#370, TestPipeCorners); at 60
        degrees it shears the second leg, whose end isn't where the profile's would be: its end
        is found by name."""
        cases = [
            {"Transition": "Right corner"},
            {"Transition": "Round corner"},
            {"Transition": "Right corner", "Mode": "Frenet"},
        ]
        for properties in cases:
            with self.subTest(**properties):
                pipe = self.pipe(self.square(), self.lPath(), **properties)
                profile = pipe.Profile[0]
                self.assertStartKeepsNames(pipe.AddSubShape, profile, onPlane(2, 0))
                self.assertEndProjects(pipe.AddSubShape, profile, onPlane(0, 20))
        self.tearDown()
        self.setUp()
        path = self.sketch("Path", models.polyline([(0, 0), (0, 30), turned(30, 60, 20)]), placement=XZ)
        pipe = self.pipe(self.square(), path, Transition="Transformed", Refine=False)
        self.assertStartKeepsNames(pipe.AddSubShape, pipe.Profile[0], onPlane(2, 0))
        self.assertEndProjects(pipe.AddSubShape, pipe.Profile[0], None)

    def testSpineTowardsTheProfile(self):
        """A spine drawn towards the profile (from z = 30 down to it at z = 0): the shell starts
        at z = 30, but the names stay with the elements at the profile's place, and the far end
        (z = 30) is the projection."""
        profile = self.square()
        pipe = self.pipe(profile, self.line(30, 0))
        self.assertAlmostEqual(pipe.Shape.Volume, 480)
        self.assertStartKeepsNames(pipe.Shape, profile, onPlane(2, 0))
        self.assertEndProjects(pipe.Shape, profile, onPlane(2, 30))

    def testSpineExtendedPastTheProfile(self):
        """A spine drawn towards the profile (z = 30 down to z = 0), a fillet on the start edge
        at the profile's place, then the spine extended past the profile to z = -10: the end
        nearer the profile (z = -10) keeps its names, the far end (z = 30) is the projection, and
        the fillet follows to z = -10. Before (fork PR 337 round 1), only a profile lying exactly
        on the far end swapped the ends, so the names, and the fillet, went to z = 30."""
        profile = self.square()
        path = self.line(30, 0)
        pipe = self.pipe(profile, path)
        startEdge = lambda z: lambda point: abs(point.z - z) < 1e-6 and abs(point.y + 2) < 1e-6
        edges = elementsWhere(pipe.Shape, "Edge", startEdge(0))
        self.assertEqual(len(edges), 1, edges)
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pipe, edges)
        fillet.Radius = 0.5
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())

        path.deleteAllGeometry()
        path.addGeometry(Part.LineSegment(V(0, 30, 0), V(0, -10, 0)))
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertAlmostEqual(pipe.Shape.Volume, 640)
        self.assertStartKeepsNames(pipe.Shape, profile, onPlane(2, -10), shift=V(0, 0, -10))
        self.assertEndProjects(pipe.Shape, profile, onPlane(2, 30))
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertEqual(fillet.Base[1], elementsWhere(pipe.Shape, "Edge", startEdge(-10)))

    def testAuxiliarySpine(self):
        """Auxiliary mode: a straight spine with a slanted auxiliary one."""
        path = self.line()
        aux = self.sketch("Aux", models.polyline([(10, 0), (10, 30)]), placement=XZ)
        profile = self.square()
        pipe = self.pipe(profile, path, Mode="Auxiliary", AuxiliarySpine=(aux, []))
        self.assertStartKeepsNames(pipe.Shape, profile, onPlane(2, 0))
        self.assertEndProjects(pipe.Shape, profile, onPlane(2, 30))

    def testMultisectionEndProjectsTheLastSection(self):
        """Multisection: the end is the last section's projection, not the profile's."""
        profile = self.square()
        section = self.square("Section", 3, z=30)
        pipe = self.pipe(profile, self.line(), Transformation="Multisection", Sections=[section])
        self.assertStartKeepsNames(pipe.Shape, profile, onPlane(2, 0))
        self.assertEndProjects(pipe.Shape, section, onPlane(2, 30))
        self.assertNamesDistinct(pipe.Shape)

    def testMultisectionProfilePastTheMiddle(self):
        """Multisection along z = 0 -> 30, the profile (4x4) at z = 14 and a section (6x6) at
        z = 30, a fillet on the start edge the profile's g1 names; then the profile moves to
        z = 16, past the spine's middle: the start (z = 0) keeps the profile's names, the end
        (z = 30) the section's projections, and the fillet stays at z = 0. Both sections decide
        which end is which (fork PR 337 round 2): with the profile's distance alone, the ends
        swapped, and the fillet went to the section's cap, 30 mm away. The same with the end
        stored at creation (ops#379), and with nothing stored before the edit (a file saved
        before ops#379), where the sections decide."""
        for stored in (True, False):
            if not stored:
                self.tearDown()
                self.setUp()
            with self.subTest(stored=stored):
                profile = self.square(z=14)
                section = self.square("Section", 3, z=30)
                pipe = self.pipe(
                    profile, self.line(), Transformation="Multisection", Sections=[section]
                )
                g1 = firstName(profile.Shape, "Edge1")
                edges = [
                    f"Edge{index}"
                    for index in range(1, len(pipe.Shape.Edges) + 1)
                    if firstName(pipe.Shape, f"Edge{index}") == g1
                ]
                self.assertEqual(len(edges), 1, edges)
                self.assertIn(edges[0], elementsWhere(pipe.Shape, "Edge", onPlane(2, 0)))
                fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
                fillet.Base = (pipe, edges)
                fillet.Radius = 0.3
                self.doc.recompute()
                self.assertTrue(fillet.isValid(), fillet.getStatusString())

                if not stored:
                    pipe.SpineEnds = []
                profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                starts = elementsWhere(pipe.Shape, "Edge", onPlane(2, 0))
                own = sorted(firstName(profile.Shape, f"Edge{index}") for index in range(1, 5))
                self.assertEqual(sorted(firstName(pipe.Shape, edge) for edge in starts), own)
                self.assertEndProjects(pipe.Shape, section, onPlane(2, 30))
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertIn(fillet.Base[1][0], starts)

    def testMultisectionLastSectionWithMoreVertices(self):
        """Multisection along z = 0 -> 30, the profile at z = 0 and a 6x6 square section at
        z = 12, with more vertices than the profile (a circle; a square with a round hole), a
        fillet on an edge of the far cap; then the spine's end is extended to z = 60: the start
        (z = 0) keeps the profile's names, the far cap (z = 60) the section's projections, and
        the fillet follows to z = 60. Each section weighs the same
        (fork PR 337 round 3): with distances summed over a section's vertices, the square
        outweighed the profile, the ends swapped, and the fillet went to the profile's cap.
        The same with the end stored at creation (ops#379), and with nothing stored before the
        edit (a file saved before ops#379), where the sections decide."""
        cases = {
            "circle": ([models.circle(0, 0, 2)], models.rectangle(-3, -3, 3, 3)),
            "holed": (
                models.rectangle(-2, -2, 2, 2) + [models.circle(0, 0, 1)],
                models.rectangle(-3, -3, 3, 3) + models.rectangle(-1, -1, 1, 1),
            ),
        }
        runs = [(case, stored) for case in cases for stored in (True, False)]
        for number, (case, stored) in enumerate(runs):
            profileGeometry, sectionGeometry = cases[case]
            if number:
                self.tearDown()
                self.setUp()
            with self.subTest(case, stored=stored):
                profile = self.sketch("Profile", profileGeometry)
                section = self.sketch("Section", sectionGeometry, z=12)
                path = self.line()
                pipe = self.pipe(profile, path, Transformation="Multisection", Sections=[section])
                # The section's side at y = -3, widened past it (the sweep grows beyond z = 12)
                farEdge = lambda z: lambda p: abs(p.z - z) < 1e-6 and p.y < -4
                edges = elementsWhere(pipe.Shape, "Edge", farEdge(30))[:1]
                self.assertEqual(len(edges), 1)
                fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
                fillet.Base = (pipe, edges)
                fillet.Radius = 0.3
                self.doc.recompute()
                self.assertTrue(fillet.isValid(), fillet.getStatusString())

                if not stored:
                    pipe.SpineEnds = []
                path.deleteAllGeometry()
                path.addGeometry(Part.LineSegment(V(0, 0, 0), V(0, 60, 0)))
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                shape = pipe.Shape
                own = {
                    firstName(profile.Shape, f"Edge{i}")
                    for i in range(1, len(profile.Shape.Edges) + 1)
                }
                starts = elementsWhere(shape, "Edge", onPlane(2, 0))
                self.assertTrue(starts)
                for element in starts:
                    name = firstName(shape, element)
                    self.assertNotIn("PRJ", name, element)
                    self.assertIn(name.split("|")[0], own, (element, name))
                sectionNames = {
                    firstName(section.Shape, f"Edge{i}")
                    for i in range(1, len(section.Shape.Edges) + 1)
                }
                ends = elementsWhere(shape, "Edge", onPlane(2, 60))
                self.assertTrue(ends)
                for element in ends:
                    last = lastSection(shape, element)
                    self.assertIn("PRJ", last["mapperFlags"], (element, firstName(shape, element)))
                    self.assertLessEqual(set(last["linkedNames"]), sectionNames, element)
                self.assertTrue(fillet.isValid(), fillet.getStatusString())
                self.assertIn(fillet.Base[1][0], elementsWhere(shape, "Edge", farEdge(60)))

    def testPointLastSection(self):
        """A point as the last section: the apex is its projection; no edge at the end."""
        profile = self.square()
        point = self.sketch("Point", Part.Point(V(0, 0, 0)), z=30)
        pipe = self.pipe(
            profile, self.line(), Transformation="Multisection", Sections=[(point, ["Vertex1"])]
        )
        self.assertStartKeepsNames(pipe.Shape, profile, onPlane(2, 0))
        self.assertEndProjects(pipe.Shape, point, onPlane(2, 30), kinds=("Vertex",))
        self.assertEqual(elementsWhere(pipe.Shape, "Edge", onPlane(2, 30)), [])

    def testPointProfile(self):
        """A point as the profile: the apex keeps the point's name; the end projects the last
        section."""
        point = self.sketch("Point", Part.Point(V(0, 0, 0)))
        section = self.square("Section", z=30)
        pipe = self.pipe(
            (point, ["Vertex1"]), self.line(), Transformation="Multisection", Sections=[section]
        )
        self.assertStartKeepsNames(pipe.Shape, point, onPlane(2, 0), kinds=("Vertex",))
        self.assertEqual(elementsWhere(pipe.Shape, "Edge", onPlane(2, 0)), [])
        self.assertEndProjects(pipe.Shape, section, onPlane(2, 30))

    def testClosedSpine(self):
        """A circle swept around a closed spine: the shell ends where it starts, and that edge
        keeps the profile's name (no projection)."""
        spine = self.sketch("Path", models.circle(0, 0, 20), placement=XZ)
        profile = self.sketch("Profile", models.circle(20, 0, 2))
        pipe = self.pipe(profile, spine)
        shape = pipe.Shape
        self.assertAlmostEqual(shape.Volume, 2 * math.pi * 20 * math.pi * 4, 2)
        self.assertStartKeepsNames(shape, profile, onPlane(2, 0), kinds=("Edge",))
        for index in range(1, len(shape.Edges) + 1):
            self.assertNotIn("PRJ", firstName(shape, f"Edge{index}"))

    def testSubtractivePipeEnd(self):
        """A blind SubtractivePipe 5 deep into a pad: the pocket's floor edges are the profile's
        projections, through the cut."""
        models.pad(self.body, self.square("Block", 10), 10)
        profile = self.square(z=10)
        pipe = self.pipe(profile, self.line(10, 5), kind="SubtractivePipe")
        self.assertAlmostEqual(pipe.Shape.Volume, 4000 - 80)
        floor = elementsWhere(pipe.Shape, "Edge", onPlane(2, 5))
        self.assertEqual(len(floor), 4)
        for element in floor:
            name = firstName(pipe.Shape, element)
            self.assertIn("PRJ", name, element)
            self.assertIn(f"{profile.ID}", name, element)

    # ops#379: which end carries the profile's names is remembered. The model: a 4x4 square at
    # height z (a 2x2 hole with `hole`), swept along a line on the Z axis, a fillet on the cap
    # edge the profile's first edge names and a sketch attached to the cap face that holds it.
    # Before, every recompute chose the end nearest the profile, so an edit that crossed the
    # spine's middle, or brought the profile or the far end to the other end, moved the names
    # and the fillet and the sketch with them, valid and silent.

    def endModel(self, start, end, z=0, hole=False, points=None, **properties):
        """The model, its spine a line from `start` to `end`, or a polyline through `points` in
        the XZ plane."""
        geometry = models.rectangle(-2, -2, 2, 2)
        if hole:
            geometry += models.rectangle(-1, -1, 1, 1)
        profile = self.sketch("Profile", geometry, z=z)
        if points:
            path = self.sketch("Path", models.polyline(points), placement=XZ)
        else:
            path = self.line(start, end)
        pipe = self.pipe(profile, path, **properties)
        g1 = firstName(profile.Shape, "Edge1")
        edges = [
            f"Edge{index}"
            for index in range(1, len(pipe.Shape.Edges) + 1)
            if firstName(pipe.Shape, f"Edge{index}") == g1
        ]
        self.assertEqual(len(edges), 1, edges)
        capZ = pipe.Shape.getElement(edges[0]).CenterOfMass.z
        caps = [
            f"Face{index}"
            for index, face in enumerate(pipe.Shape.Faces, 1)
            if abs(face.CenterOfMass.z - capZ) < 1e-6 and abs(abs(face.normalAt(0, 0).z) - 1) < 1e-9
        ]
        self.assertEqual(len(caps), 1, caps)
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pipe, edges)
        fillet.Radius = 0.3
        onCap = self.body.newObject("Sketcher::SketchObject", "OnCap")
        onCap.AttachmentSupport = [(pipe, caps[0])]
        onCap.MapMode = "FlatFace"
        onCap.addGeometry(models.circle(0, 0, 0.5), False)
        self.body.Tip = fillet
        self.doc.recompute()
        return profile, path, pipe, fillet, onCap

    def setLine(self, path, start, end):
        path.deleteAllGeometry()
        path.addGeometry(Part.LineSegment(V(0, start, 0), V(0, end, 0)))
        self.doc.recompute()

    def setPolyline(self, path, points):
        path.deleteAllGeometry()
        path.addGeometry(models.polyline(points))
        self.doc.recompute()

    def movePolyline(self, path, points):
        """Moves the ends of `path`'s lines to `points`, as dragging them does: each line keeps
        its geometry id, which a Pipe's legs are named from (ops#415)."""
        for geo, (start, end) in enumerate(zip(points, points[1:])):
            path.moveGeometry(geo, 1, V(*start, 0))
            path.moveGeometry(geo, 2, V(*end, 0))
        self.doc.recompute()

    def moveProfile(self, profile, z):
        profile.Placement = App.Placement(V(0, 0, z), App.Rotation())
        self.doc.recompute()

    def assertNamesAt(self, model, z, other, loudReferences=False):
        """Each edge of the profile names a cap edge at height `z` (the sketch's own name) and
        one at `other` (its projection, PRJ); the fillet's edge and the attached sketch lie at
        `z`. With `loudReferences`, the fillet and the sketch may also stop with an error
        instead (never lie elsewhere)."""
        profile, _, pipe, fillet, onCap = model
        self.assertTrue(pipe.isValid(), (pipe.Name, pipe.getStatusString()))
        if loudReferences:
            for obj in (fillet, onCap):
                if obj.isValid():
                    at = (
                        pipe.Shape.getElement(fillet.Base[1][0]).CenterOfMass.z
                        if obj is fillet
                        else obj.Placement.Base.z
                    )
                    self.assertAlmostEqual(at, z, 6, obj.Name)
            fillet = onCap = None
        for obj in (fillet, onCap):
            if obj is not None:
                self.assertTrue(obj.isValid(), (obj.Name, obj.getStatusString()))
        shape = pipe.Shape
        edges = [f"Edge{index}" for index in range(1, len(shape.Edges) + 1)]
        for index in range(1, len(profile.Shape.Edges) + 1):
            name = firstName(profile.Shape, f"Edge{index}")
            own = [edge for edge in edges if firstName(shape, edge) == name]
            projected = [
                edge
                for edge in edges
                if "PRJ" in lastSection(shape, edge)["mapperFlags"]
                and name in lastSection(shape, edge)["linkedNames"]
            ]
            self.assertEqual(len(own), 1, (name, own))
            self.assertEqual(len(projected), 1, (name, projected))
            self.assertAlmostEqual(shape.getElement(own[0]).CenterOfMass.z, z, 6, name)
            self.assertAlmostEqual(shape.getElement(projected[0]).CenterOfMass.z, other, 6, name)
        if fillet is not None:
            self.assertEqual(len(fillet.Base[1]), 1, fillet.Base[1])
            self.assertAlmostEqual(shape.getElement(fillet.Base[1][0]).CenterOfMass.z, z, 6)
            self.assertAlmostEqual(onCap.Placement.Base.z, z, 6)

    def assertPointsAt(self, points, expected):
        self.assertEqual(len(points), len(expected), points)
        for point, at in zip(points, expected):
            self.assertTrue(point.isEqual(V(*at), 1e-9), (point, at))

    def reopen(self, *names):
        path = os.path.join(tempfile.mkdtemp(), "PipeEnds.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        self.body = self.doc.getObject("Body")
        return tuple(self.doc.getObject(name) for name in names)

    def testEndStaysWhenTheProfileCrossesTheMiddle(self):
        """The profile at z = 0, the spine 15 -> -15 (a tie: the start), then 16 -> -15: the
        names stay at the start (z = 16). Before, they went to z = -15."""
        model = self.endModel(15, -15)
        self.assertNamesAt(model, 15, -15)
        self.setLine(model[1], 16, -15)
        self.assertNamesAt(model, 16, -15)

    def testEndStaysWhenTheProfileSketchMoves(self):
        """The spine 0 -> 30, the profile at z = 14, moved to z = 16 (past the middle), then to
        z = 30 (the far end; the solid is the same): the names stay at z = 0, and the z = 30 cap
        keeps the projections. Before, they went to z = 30."""
        model = self.endModel(0, 30, z=14)
        self.assertNamesAt(model, 0, 30)
        self.moveProfile(model[0], 16)
        self.assertNamesAt(model, 0, 30)
        self.moveProfile(model[0], 30)
        self.assertNamesAt(model, 0, 30)

    def testEndStaysWhenTheFarEndIsShortenedToTheProfile(self):
        """The profile at z = 0, the spine 30 -> -40, then shortened to 30 -> 0: the names stay
        on the unchanged cap at z = 30, and the cap at the profile (z = 0) has the projections.
        Before, they went to z = 0."""
        model = self.endModel(30, -40)
        self.assertNamesAt(model, 30, -40)
        self.setLine(model[1], 30, 0)
        self.assertNamesAt(model, 30, 0)

    def testEndStaysWhenTheSpineIsExtendedFarPastTheProfile(self):
        """The profile at z = 0, the spine drawn towards it (30 -> 0), then extended past it to
        -10 and on to -40: the names follow the extended end, to z = -10 and z = -40. Before, the
        second extension took them to z = 30."""
        model = self.endModel(30, 0)
        self.assertNamesAt(model, 0, 30)
        self.setLine(model[1], 30, -10)
        self.assertNamesAt(model, -10, 30)
        self.setLine(model[1], 30, -40)
        self.assertNamesAt(model, -40, 30)

    def testEndFollowsAReversedSpine(self):
        """A spine redrawn the other way keeps the names where they were: 0 -> 30 redrawn
        30 -> 0 (the profile at z = 0, an end), and 10 -> -30 redrawn -30 -> 10 (the profile
        inside the spine)."""
        model = self.endModel(0, 30)
        self.setLine(model[1], 30, 0)
        self.assertNamesAt(model, 0, 30)
        self.tearDown()
        self.setUp()
        model = self.endModel(10, -30)
        self.assertNamesAt(model, 10, -30)
        self.setLine(model[1], -30, 10)
        self.assertNamesAt(model, 10, -30)

    def testHoledProfileDecidesOnce(self):
        """testEndStaysWhenTheProfileCrossesTheMiddle with a 2x2 hole: the hole's names stay with
        the outer wire's, at z = 16."""
        model = self.endModel(15, -15, hole=True)
        self.assertNamesAt(model, 15, -15)
        self.setLine(model[1], 16, -15)
        self.assertNamesAt(model, 16, -15)

    def testStoredEndSurvivesSaveAndReopen(self):
        """testEndStaysWhenTheFarEndIsShortenedToTheProfile's model saved after the edit and
        reopened, then the spine redrawn and recomputed: the names stay at z = 30. The profile
        lies on the spine's end (z = 0), so without the stored end they would go there."""
        model = self.endModel(30, -40)
        self.setLine(model[1], 30, 0)
        model = self.reopen(*(obj.Name for obj in model))
        self.assertEqual(len(model[2].SpineEnds), 2)
        self.assertNamesAt(model, 30, 0)
        self.setLine(model[1], 30, 0)
        self.assertNamesAt(model, 30, 0)

    def testNothingStoredDecidesAsBefore(self):
        """testEndStaysWhenTheFarEndIsShortenedToTheProfile with nothing stored before the
        edit, as in a file saved before ops#379: the end nearest the profile takes the names
        (z = 0), and that end is stored from then on."""
        model = self.endModel(30, -40)
        pipe = model[2]
        self.assertPointsAt(pipe.SpineEnds, [(0, 0, 30), (0, 0, -40)])
        pipe.SpineEnds = []
        self.setLine(model[1], 30, 0)
        self.assertNamesAt(model, 0, 30)
        self.assertPointsAt(pipe.SpineEnds, [(0, 0, 0), (0, 0, 30)])

    def testFileWithoutStoredEndsReopensWithItsNames(self):
        """A pipe saved with nothing stored reopens with the names it was saved with, and a
        recompute without an edit keeps them."""
        model = self.endModel(30, -40)
        model[2].SpineEnds = []
        names = dict(model[2].Shape.ElementReverseMap)
        model = self.reopen(*(obj.Name for obj in model))
        self.assertEqual(len(model[2].SpineEnds), 0)
        self.assertEqual(dict(model[2].Shape.ElementReverseMap), names)
        model[2].touch()
        self.doc.recompute()
        self.assertEqual(dict(model[2].Shape.ElementReverseMap), names)
        self.assertNamesAt(model, 30, -40)

    def testEndStaysWhenTheProfileSketchIsTurnedOver(self):
        """The spine 0 -> 30, the profile at z = 10, then its sketch turned over in place (180
        degrees about X; the solid is the same): the names stay at z = 0. The pipe's own frame
        is the profile sketch's; with the ends stored in it (fork PR 356 round 1), the turn read
        as a reversed spine and the names went to z = 30. The profile turns alone, so the
        references into the pipe may break by the frame rule (ops#557, decisions 211 and 222)."""
        model = self.endModel(0, 30, z=10)
        self.assertNamesAt(model, 0, 30)
        model[0].Placement = App.Placement(V(0, 0, 10), App.Rotation(V(1, 0, 0), 180))
        self.doc.recompute()
        self.assertNamesAt(model, 0, 30, loudReferences=True)

    def testEndStaysWhenABaseFeatureIsInserted(self):
        """The spine drawn towards the profile (30 -> 0, the profile at z = 5), then a box 100 mm
        up made the body's base feature: the names stay at z = 0. The pipe's own frame is then
        the base feature's; with the ends stored in it (fork PR 356 round 1), the shift along the
        spine read as a reversed spine and the names went to z = 30."""
        model = self.endModel(30, 0, z=5)
        self.assertNamesAt(model, 0, 30)
        box = self.doc.addObject("Part::Box", "Box")
        box.Placement = App.Placement(V(0, 0, 100), App.Rotation())
        self.doc.recompute()
        self.body.BaseFeature = box
        self.doc.recompute()
        self.assertEqual(model[2].Placement.Base, V(0, 0, 100))
        self.assertNamesAt(model, 0, 30)

    def testEndStaysWhenATransformedPipeTurnsPastNinetyDegrees(self):
        """"Transformed" along an L drawn towards the profile (from the second leg's end down
        to the profile at z = 0), the corner turned from 80 to 120 degrees, where the pipe is
        the union of its pieces (ops#370), and back: the names stay at z = 0, and the far cap
        (z = 30 + 20 cos a) keeps the projections. Before (fork PR 356 round 1), the union named
        the spine's start, the names went to z = 20, and stayed on that end back at 80
        degrees."""

        def points(degrees):
            return [turned(30, degrees, 20), (0, 30), (0, 0)]

        def far(degrees):
            return 30 + 20 * math.cos(math.radians(degrees))

        model = self.endModel(
            None, None, points=points(80), Transition="Transformed", Refine=False
        )
        self.assertNamesAt(model, 0, far(80))
        self.setPolyline(model[1], points(120))
        self.assertNamesAt(model, 0, far(120))
        self.setPolyline(model[1], points(80))
        self.assertNamesAt(model, 0, far(80))

    def testNewTransformedPipePastNinetyDegreesNamesTheProfileEnd(self):
        """testEndStaysWhenATransformedPipeTurnsPastNinetyDegrees's L made at 120 degrees, a
        union from the start, then edited to 80 degrees: the names are at the profile's end
        (z = 0) both times, as for the one sweep. Before (fork PR 356 round 2), with nothing
        stored the union named the spine's start (z = 20) and stored that."""

        def points(degrees):
            return [turned(30, degrees, 20), (0, 30), (0, 0)]

        def far(degrees):
            return 30 + 20 * math.cos(math.radians(degrees))

        model = self.endModel(
            None, None, points=points(120), Transition="Transformed", Refine=False
        )
        self.assertNamesAt(model, 0, far(120))
        self.setPolyline(model[1], points(80))
        self.assertNamesAt(model, 0, far(80))

    # A sketch attached to each side face of the L of
    # testEndStaysWhenATransformedPipeTurnsPastNinetyDegrees (spine from the profile or towards
    # it), the corner turned across 90 degrees and back: each
    # stays on a face of its own leg. Before (fork PR 344), the union's first piece took the names
    # the one sweep gives the far leg's side faces: with the spine from the profile, the sketches
    # on the second leg went to the first leg's faces, valid and silent; drawn towards it, those
    # on the profile's leg went missing.

    def sideFaceModel(self, points):
        """"Transformed" along the polyline `points` (an XZ sketch), Refine off, the square at
        z = 0, a sketch attached to each side face (every face but the caps, which face +-Z)."""
        profile = self.square()
        path = self.sketch("Path", models.polyline(points), placement=XZ)
        pipe = self.pipe(profile, path, Transition="Transformed", Refine=False)
        sketches = []
        for index, face in enumerate(pipe.Shape.Faces, 1):
            if abs(abs(face.normalAt(0, 0).z) - 1) < 1e-9:
                continue
            sketch = self.body.newObject("Sketcher::SketchObject", f"Side{index}")
            sketch.AttachmentSupport = [(pipe, f"Face{index}")]
            sketch.MapMode = "FlatFace"
            sketches.append(sketch)
        self.doc.recompute()
        return path, pipe, sketches

    def facesOf(self, pipe, sketches, points):
        """For each sketch, the side face its face is, as (leg, edge): the leg of `points`
        (0, 1, ...) nearest the face's centre, and the square's edge it was swept from, by the
        side of the leg the centre lies on ("Transformed" keeps the square's orientation): "y"
        +-1 for the edges at y = +-2, "x" +-1 for those at x = +-2. None for an invalid sketch."""
        ends = [V(x, 0, z) for x, z in points]

        def nearest(point, i):
            along = ends[i + 1] - ends[i]
            t = max(0.0, min(1.0, (point - ends[i]).dot(along) / along.dot(along)))
            return ends[i] + along * t

        def face(point):
            leg = min(range(len(ends) - 1), key=lambda i: (point - nearest(point, i)).Length)
            offset = point - nearest(point, leg)
            if abs(offset.y) > 1:
                return leg, ("y", 1 if offset.y > 0 else -1)
            self.assertGreater(abs(offset.x), 1e-3, (point, leg))
            return leg, ("x", 1 if offset.x > 0 else -1)

        faces = []
        for sketch in sketches:
            if not sketch.isValid():
                faces.append(None)
                continue
            (support,) = sketch.AttachmentSupport[0][1]
            faces.append(face(pipe.Shape.getElement(support).CenterOfMass))
        return faces

    def alone(self, pipe, sketches):
        """For each sketch, whether its face shares its plane with no other face of the pipe"""

        def plane(face):
            normal = face.normalAt(0, 0)
            return normal, face.CenterOfMass.dot(normal)

        planes = [plane(face) for face in pipe.Shape.Faces]
        result = []
        for sketch in sketches:
            (support,) = sketch.AttachmentSupport[0][1]
            normal, offset = plane(pipe.Shape.getElement(support))
            shared = [
                (n, d)
                for n, d in planes
                if abs(abs(n.dot(normal)) - 1) < 1e-9 and abs(abs(d) - abs(offset)) < 1e-7
            ]
            result.append(len(shared) == 1)
        return result

    def assertSidesStayOnTheirLegs(self, points):
        """The L through points(degrees), made at 80 degrees and at 120 (the union), the corner
        turned to the other angle and back by moving the spine's lines (their geometry ids
        kept).
        - From 80 degrees to 120 (the one sweep to the union), each side face's sketch stays
          valid, on the face of the same leg and profile edge it was attached on.
        - From the union, the fuse has renamed (MOD) the faces it cut, those in the planes that
          the two legs share (y = +-2) past 90 degrees, and a reference to one goes missing, as
          before. A sketch on a face that shares its plane with no other face stays valid on
          its face; any sketch that stays valid is on the same leg and profile edge.
        Then the same with the spine deleted and drawn again at each angle (new geometry ids):
        the legs' names are new, so a reference may go missing (the leg that stays in place is
        found by its place), but none moves to another face (ops#415)."""
        for redraw, start, other in (
            (False, 80, 120),
            (False, 120, 80),
            (True, 80, 120),
            (True, 120, 80),
        ):
            self.tearDown()
            self.setUp()
            with self.subTest(start=start, redraw=redraw):
                path, pipe, sketches = self.sideFaceModel(points(start))
                faces = self.facesOf(pipe, sketches, points(start))
                self.assertNotIn(None, faces)
                self.assertEqual({leg for leg, side in faces}, {0, 1})
                before = start
                for degrees in (other, start):
                    kept = [sketch for sketch in sketches if sketch.isValid()]
                    alone = self.alone(pipe, kept)
                    if redraw:
                        self.setPolyline(path, points(degrees))
                    else:
                        self.movePolyline(path, points(degrees))
                    now = dict(zip(sketches, self.facesOf(pipe, sketches, points(degrees))))
                    for sketch, face in zip(sketches, faces):
                        if now[sketch] is not None:
                            self.assertEqual(now[sketch], face, (before, degrees, sketch.Name))
                    for sketch, single in zip(kept, alone):
                        if not redraw and (before < 90 or single):
                            self.assertIsNotNone(
                                now[sketch],
                                (before, degrees, sketch.Name, sketch.getStatusString()),
                            )
                    before = degrees

    def testSideFacesStayOnTheirLegsPastNinetyDegrees(self):
        """The spine from the profile: up 30, then 20 turned 80 or 120 degrees."""
        self.assertSidesStayOnTheirLegs(lambda degrees: [(0, 0), (0, 30), turned(30, degrees, 20)])

    def testSideFacesStayOnTheirLegsPastNinetyDegreesTowardsTheProfile(self):
        """The same L drawn towards the profile."""
        self.assertSidesStayOnTheirLegs(lambda degrees: [turned(30, degrees, 20), (0, 30), (0, 0)])

    def assertCapBetweenPiecesDoesNotMoveSilently(
        self, towards, refine=False, downstream=False, redraw=True
    ):
        """"Transformed" along a U, legs 30, 20 and 20 from the square at z = 0, turning 80 and
        then 20 degrees more: past 90 degrees only after the second corner, so the union's two
        pieces meet there, and the cap between them shows at that corner. A sketch on that cap
        and a datum point on each of its edges; then the first turn made 100 degrees: the pieces
        meet at the first corner. Each reference goes missing, is reported with a warning, or
        stays at the second corner (an edge of the cap, now inside a piece, where the one sweep
        has its name); none goes to the first corner's cap silently. Before (fork PR 344), the
        cap and its edges were named after their piece (PCE<n>) and the side faces, so the same
        names came out at the first corner, valid and with no warning (ops#379, round 4).
        The same for what the fuse made at the break (round 5): a datum point and a fillet on
        the crease where the pieces cut each other, points on the crease's vertices and on the
        pieces of the y = +-2 faces there. They were named from the side faces around them, the
        same at either corner, and went to the first corner's crease.
        With `refine` the pipe is refined; with `downstream` it isn't, and the references are on
        a refined Fillet after it (of a profile cap edge, away from the break). Refine merges the
        legs' faces in the planes y = +-2 into one face each, so the cap's edges there are named
        from that face and the cap, and the joint names around the break share a source at either
        corner: the solver took the first corner's at tier 1, valid and silent (fork PR 356
        round 5, finding 1), until a merged face voids such a match (ops#446, fork PR 361). The
        spine's lines are drawn again (`redraw`, new geometry ids) or moved (their ids kept,
        which the legs are named from, ops#415)."""

        def points(first):
            result = [(0, 0), (0, 30), turned(30, first, 20)]
            x, z = result[-1]
            dx, dz = turned(0, first + 20, 20)
            result.append((x + dx, z + dz))
            return result[::-1] if towards else result

        profile = self.square()
        path = self.sketch("Path", models.polyline(points(80)), placement=XZ)
        pipe = self.pipe(
            profile, path, Transition="Transformed", Refine=refine and not downstream
        )
        target = pipe
        if downstream:
            (edge,) = [
                index
                for index, edge in enumerate(pipe.Shape.Edges, 1)
                if abs(edge.CenterOfMass.z) < 1e-6 and abs(edge.CenterOfMass.x - 2) < 1e-6
            ]
            target = self.body.newObject("PartDesign::Fillet", "Downstream")
            target.Base = (pipe, [f"Edge{edge}"])
            target.Radius = 0.3
            target.Refine = True
            self.doc.recompute()
            self.assertTrue(target.isValid(), target.getStatusString())
        corners = [V(x, 0, z) for x, z in points(80)][1:-1]
        caps = [
            index
            for index, face in enumerate(target.Shape.Faces, 1)
            if abs(abs(face.normalAt(0, 0).z) - 1) < 1e-9 and face.CenterOfMass.z > 1
        ]
        self.assertEqual(len(caps), 2, caps)  # the far end's and the one between the pieces
        (between,) = [
            index
            for index in caps
            if min((target.Shape.Faces[index - 1].CenterOfMass - c).Length for c in corners) < 4
        ]
        cap = target.Shape.Faces[between - 1]
        x, z = turned(30, 80, 20)  # the second corner
        second = V(x, 0, z)
        self.assertLess((cap.CenterOfMass - second).Length, 4)

        def point(name, element, mode="CenterOfMass"):
            point = self.body.newObject("PartDesign::Point", name)
            point.AttachmentSupport = [(target, element)]
            point.MapMode = mode
            return point

        sketch = self.body.newObject("Sketcher::SketchObject", "OnCap")
        sketch.AttachmentSupport = [(target, f"Face{between}")]
        sketch.MapMode = "FlatFace"
        # What each reference is on, where: the element's centre, a point's place, a fillet's
        # round faces
        places = {
            sketch.Name: lambda: [
                target.Shape.getElement(sketch.AttachmentSupport[0][1][0]).CenterOfMass
            ]
        }
        references = [sketch]
        shape = target.Shape
        for index, edge in enumerate(shape.Edges, 1):
            if any(edge.isSame(own) for own in cap.Edges):
                references.append(point(f"OnEdge{index}", f"Edge{index}"))
        self.assertEqual(len(references), 5)
        # What the fuse made at the break (round 5): the crease where the pieces cut each other
        # and its vertices (off the cap's plane, near the corner), and the pieces of the faces
        # in the planes both legs share (y = +-2): refined, those are one face each, whose
        # centre moves with any edit
        creases = [
            index
            for index, edge in enumerate(shape.Edges, 1)
            if (edge.CenterOfMass - second).Length < 4 and abs(edge.CenterOfMass.z - z) > 1e-6
        ]
        self.assertTrue(creases)
        for index in creases:
            references.append(point(f"OnCrease{index}", f"Edge{index}"))
        # The crease proper runs across the square (along y), between the pieces' faces
        (crease,) = [
            index
            for index in creases
            if abs(shape.Edges[index - 1].tangentAt(shape.Edges[index - 1].FirstParameter).y)
            > 1 - 1e-9
        ]
        for index, vertex in enumerate(shape.Vertexes, 1):
            if (vertex.Point - second).Length < 4 and abs(vertex.Point.z - z) > 1e-6:
                references.append(point(f"OnCreaseVertex{index}", f"Vertex{index}", "Vertex"))
        planes = [
            index
            for index, face in enumerate(shape.Faces, 1)
            if abs(abs(face.normalAt(0, 0).y) - 1) < 1e-9
            and (face.CenterOfMass - second).Length < 4
        ]
        if not (refine or downstream):
            self.assertEqual(len(planes), 2, planes)
            for index in planes:
                references.append(point(f"OnPlane{index}", f"Face{index}"))
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (target, [f"Edge{crease}"])
        fillet.Radius = 0.5
        references.append(fillet)
        self.doc.recompute()
        self.assertEqual([(r.Name, r.getStatusString()) for r in references if not r.isValid()], [])

        def at(reference):
            if reference.TypeId == "PartDesign::Fillet":
                return [
                    face.CenterOfMass
                    for face in reference.Shape.Faces
                    if face.Surface.__class__.__name__ != "Plane"
                ]
            if reference.TypeId == "PartDesign::Point":
                return [reference.Placement.Base]
            return places[reference.Name]()

        if redraw:
            self.setPolyline(path, points(100))
        else:
            self.movePolyline(path, points(100))
        for feature in (pipe, target):
            self.assertTrue(feature.isValid(), feature.getStatusString())
        x, z = turned(30, 100, 20)
        second = V(x, 0, z)
        for reference in references:
            if not reference.isValid():
                continue
            levels = [entry["warning_level"] for entry in App.getReferenceReport(reference)]
            if "normal" in levels:
                continue
            # Silent ("resolved" without a warning is too): only where it was, at the second
            # corner (the cap's edges, now inside a piece)
            for place in at(reference):
                self.assertLess((place - second).Length, 4, (reference.Name, place, levels))

    def testCapBetweenPiecesDoesNotMoveSilently(self):
        """The spine from the profile."""
        self.assertCapBetweenPiecesDoesNotMoveSilently(towards=False)

    def testCapBetweenPiecesDoesNotMoveSilentlyTowardsTheProfile(self):
        """The same U drawn towards the profile."""
        self.assertCapBetweenPiecesDoesNotMoveSilently(towards=True)

    def assertCapBetweenRefinedPiecesDoesNotMoveSilently(self, **options):
        """assertCapBetweenPiecesDoesNotMoveSilently with `options`, the spine from the profile
        and towards it, its lines moved and drawn again. With the lines moved, every subtest
        fails on ops#415 round 2 (`work\\415\\r3\\probe_c.out`): a cap edge between the pieces is
        named from the one side face it bounds, so the cap at that leg's other end takes its name,
        and a crease the fuse makes resolves at tier 1 to the other corner's crease."""
        for towards in (False, True):
            for redraw in (False, True):
                self.tearDown()
                self.setUp()
                with self.subTest(towards=towards, redraw=redraw):
                    self.assertCapBetweenPiecesDoesNotMoveSilently(
                        towards, redraw=redraw, **options
                    )

    def testCapBetweenPiecesDoesNotMoveSilentlyWhenTheSpineLinesMove(self):
        """The pipe unrefined, the corner turned by moving the spine's lines (as a drag does)."""
        self.assertCapBetweenRefinedPiecesDoesNotMoveSilently()

    def testCapBetweenPiecesOfARefinedPipeDoesNotMoveSilently(self):
        """The pipe refined (refine is a new Pipe's default)."""
        self.assertCapBetweenRefinedPiecesDoesNotMoveSilently(refine=True)

    def testCapBetweenPiecesDoesNotMoveSilentlyOnARefinedFilletAfterThePipe(self):
        """The pipe unrefined, the references on a refined Fillet after it."""
        self.assertCapBetweenRefinedPiecesDoesNotMoveSilently(downstream=True)

    def testJointThatBecomesABreakStaysAtItsCorner(self):
        """"Transformed" along the U of assertCapBetweenPiecesDoesNotMoveSilently, turning 80 and
        then 20 degrees more: the first corner is a joint inside the union's first piece. Datum
        points on the joint's edges and vertices; then the first turn made 100 degrees by moving
        the spine's lines (their ids kept): the pieces meet at the first corner now, and the
        joint is the caps' edges and vertices there. Each point goes missing, warns, or stays at
        the first corner; none goes to the second, 20 mm away. Back at 80 degrees, each is valid
        and where it was, or warned. The joint and the cap at a corner are both named from the
        corner's spine vertex and the profile's element; named from the side faces they bound
        (`UPP`), the joint's names resolved at tier 1, silently, to the second corner's joint,
        which shares the second leg's side face (ops#415, round 4). Refined and not, the spine
        from the profile and towards it."""

        def points(first, towards):
            result = [(0, 0), (0, 30), turned(30, first, 20)]
            x, z = result[-1]
            dx, dz = turned(0, first + 20, 20)
            result.append((x + dx, z + dz))
            return result[::-1] if towards else result

        corner = V(0, 0, 30)
        for towards in (False, True):
            for refine in (False, True):
                self.tearDown()
                self.setUp()
                with self.subTest(towards=towards, refine=refine):
                    path = self.sketch("Path", models.polyline(points(80, towards)), placement=XZ)
                    pipe = self.pipe(
                        self.square(), path, Transition="Transformed", Refine=refine
                    )
                    joint = []
                    for kind in ("Edge", "Vertex"):
                        for element in elementsWhere(pipe.Shape, kind, inSquareAt(corner)):
                            point = self.body.newObject("PartDesign::Point", "On" + element)
                            point.AttachmentSupport = [(pipe, element)]
                            point.MapMode = "Vertex" if kind == "Vertex" else "CenterOfMass"
                            joint.append(point)
                    self.doc.recompute()
                    # the four vertices, and the edges refine doesn't merge away
                    self.assertGreaterEqual(len(joint), 6, [p.Name for p in joint])
                    self.assertEqual([p.Name for p in joint if not p.isValid()], [])
                    before = {p.Name: V(p.Placement.Base) for p in joint}
                    for first, near in ((100, 4), (80, 1e-6)):
                        self.movePolyline(path, points(first, towards))
                        self.assertTrue(pipe.isValid(), pipe.getStatusString())
                        for point in joint:
                            if not point.isValid():
                                continue
                            levels = [e["warning_level"] for e in App.getReferenceReport(point)]
                            if "normal" in levels:
                                continue
                            place = point.Placement.Base
                            target = corner if first == 100 else before[point.Name]
                            self.assertLess(
                                (place - target).Length, near, (point.Name, first, place, levels)
                            )

    def testJointOfAClosedSpineOfTwoEdgesWhenALineIsDrawnTheOtherWay(self):
        """"Transformed" along a closed spine of two edges, a line up 10 along Z and an arc back
        to its start: both corners lie between the same two edges. Datum points on the joint's
        edges and vertices at the line's top; then the line drawn the other way (its id kept, the
        solid the same). Each point goes missing, warns, or stays where it was. Before, one of the
        two corners kept the bare key of the edge pair and the joint carried both corners' keys,
        so it shared a source with the joint at the other corner: the eight points moved 10 mm
        there at tier 1, silently (ops#415 round 6; `work\\pr369-r1v\\closedD_Tr2.out`). Where a
        closed spine starts follows the line's direction (the start moves to the top), which is
        not checked here. Refined and not."""
        top = V(0, 0, 10)
        for refine in (False, True):
            self.tearDown()
            self.setUp()
            with self.subTest(refine=refine):
                path = self.sketch(
                    "Path",
                    [
                        Part.LineSegment(V(0, 0, 0), V(0, 10, 0)),
                        Part.ArcOfCircle(V(0, 10, 0), V(-18.66025, 5, 0), V(0, 0, 0)),
                    ],
                    placement=XZ,
                )
                pipe = self.pipe(
                    self.square(half=1), path, Transition="Transformed", Refine=refine
                )
                joint = []
                for kind in ("Edge", "Vertex"):
                    for element in elementsWhere(pipe.Shape, kind, inSquareAt(top)):
                        point = self.body.newObject("PartDesign::Point", "On" + element)
                        point.AttachmentSupport = [(pipe, element)]
                        point.MapMode = "Vertex" if kind == "Vertex" else "CenterOfMass"
                        joint.append(point)
                self.doc.recompute()
                self.assertGreaterEqual(len(joint), 6, [p.Name for p in joint])
                self.assertEqual([p.Name for p in joint if not p.isValid()], [])
                before = {p.Name: V(p.Placement.Base) for p in joint}
                geometry = path.Geometry
                line = geometry[0]
                line.StartPoint, line.EndPoint = V(100, 100, 0), V(200, 200, 0)
                line.StartPoint, line.EndPoint = V(0, 10, 0), V(0, 0, 0)
                path.Geometry = geometry
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                for point in joint:
                    if not point.isValid():
                        continue
                    levels = [e["warning_level"] for e in App.getReferenceReport(point)]
                    if "normal" in levels:
                        continue
                    place = point.Placement.Base
                    self.assertLess(
                        (place - before[point.Name]).Length, 1e-6, (point.Name, place, levels)
                    )

    def testBendArcsOfARoundHoleFollowTheirPlaces(self):
        """A square with a round hole along the L path, "Right corner": the hole's sides along
        the two legs meet at the corner in four arcs, all named from the hole's circle and the
        corner, told apart by an index, and so are the vertices between them. Datum points on
        the four arcs and their four vertices; then the first leg made longer, the hole moved,
        both sketches moved and turned together, or the path's first line, or both, drawn the
        other way (their ids kept, the solid the same). Each point goes missing, warns, or lies
        where its arc or vertex went: the corner's shift, the hole's shift along the miter, the
        motion, or nowhere; all eight keep their places, without a warning, except where the hole
        moves. The index followed the order in which OCCT stores the arcs, which
        these edits change (and which differs between Windows and macOS): the points went to the
        mirror arcs, about 1.35 mm away, silently (ops#415 round 7, `work\\pr369-r2v\\arc_leg1.out`,
        `arc_centre.out`, `arc_rotate.out`). Then the order of the arcs' places on the hole's
        sides, which run the way the path is swept: drawing its first line the other way sweeps
        it from the other end, and the points went to the mirror arcs again; the vertices, named
        from the two sides in the order OCCT stores them, went to their mirrors too (round 8,
        `work\\pr369-r3v\\flipone.out`, `v2rev1_h1_R.out`). The same with the profile drawn
        along the first leg, at z = 15, away from the path's ends: the way the sides run was read
        only at the ends, and the arcs went to their mirrors, silently (round 9,
        `work\\pr369-r4v\\a_off_0_0_15_flip0.out`; 1.346 mm here, `work\\415\\r9\\fb_arcs.log`)."""
        corner = V(0, 0, 30)
        motion = App.Placement(V(5, 2, 1), App.Rotation(V(0, 0, 1), 30))

        def lengthen(path, profile):
            self.movePolyline(path, [(0, 0), (0, 34), (20, 34)])

        def moveHole(path, profile):
            geometry = profile.Geometry
            geometry[4].Center = V(0.4, 0.3, 0)
            profile.Geometry = geometry

        def move(path, profile):
            path.Placement = motion.multiply(XZ)
            profile.Placement = motion

        def drawnTheOtherWay(*lines):
            def edit(path, profile):
                geometry = path.Geometry
                for index in lines:
                    line = geometry[index]
                    start, end = V(line.StartPoint), V(line.EndPoint)
                    line.StartPoint, line.EndPoint = V(100, 100, 0), V(200, 200, 0)
                    line.StartPoint, line.EndPoint = end, start
                path.Geometry = geometry

            return edit

        # Each edit, where it takes a point, whether all eight points keep their places without a
        # warning, and the profile's height along the first leg
        edits = {
            "leg": (lengthen, lambda at: at + V(0, 0, 4), True, 0),
            "hole": (moveHole, lambda at: at + V(0.4, 0.3, -0.4), False, 0),
            "motion": (move, motion.multVec, True, 0),
            "first line drawn the other way": (drawnTheOtherWay(0), lambda at: at, True, 0),
            "both lines drawn the other way": (drawnTheOtherWay(0, 1), lambda at: at, True, 0),
            "the profile at z = 15, the first line drawn the other way": (
                drawnTheOtherWay(0),
                lambda at: at,
                True,
                15,
            ),
            "the profile at z = 15, both lines drawn the other way": (
                drawnTheOtherWay(0, 1),
                lambda at: at,
                True,
                15,
            ),
        }
        for edit, (change, moved, kept, height) in edits.items():
            self.tearDown()
            self.setUp()
            with self.subTest(edit=edit):
                path = self.lPath()
                profile = self.sketch(
                    "Profile", models.rectangle(-3, -3, 3, 3) + [models.circle(0, 0, 1)]
                )
                profile.Placement = App.Placement(V(0, 0, height), App.Rotation())
                pipe = self.pipe(profile, path, Transition="Right corner")
                arcs = []
                for kind in ("Edge", "Vertex"):
                    for element in elementsWhere(
                        pipe.Shape, kind, lambda point: (point - corner).Length < 2
                    ):
                        point = self.body.newObject("PartDesign::Point", "On" + element)
                        point.AttachmentSupport = [(pipe, element)]
                        point.MapMode = "Vertex" if kind == "Vertex" else "CenterOfMass"
                        arcs.append(point)
                self.doc.recompute()
                self.assertEqual(len(arcs), 8, [p.Name for p in arcs])
                self.assertEqual([p.Name for p in arcs if not p.isValid()], [])
                expected = {p.Name: moved(V(p.Placement.Base)) for p in arcs}
                change(path, profile)
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                compared = []
                for point in arcs:
                    if not point.isValid():
                        continue
                    levels = [e["warning_level"] for e in App.getReferenceReport(point)]
                    if "normal" in levels:
                        continue
                    place = point.Placement.Base
                    self.assertLess(
                        (place - expected[point.Name]).Length, 1e-6, (point.Name, place, levels)
                    )
                    compared.append(point.Name)
                if kept:
                    self.assertEqual(len(compared), 8, compared)

    def testRoundCornersStayAtTheirBendsWhenTheLinesAreDrawnTheOtherWay(self):
        """A square along a U (up 30, along X 20, down 20), "Round corner": datum points on the
        faces, edges and vertices at both bends; then every line, or the first two, drawn the
        other way (their ids kept, the solid the same). Each point stays where it was, without a
        warning. The round faces, their sectors and the lateral arcs were generated from the
        spine's vertex, which a sketch names from its lines' ends (`g1v2,g2v1`): drawn the other
        way, the other bend's vertex shared a part of that name, and the points on the bend's
        edges went to the other bend, 21.3 mm away, at the solver's tier 1 with an empty warning
        (ops#478, `work\\pr369-r3v\\v2rev_h0_Round.out`). Then the same with a round hole in the
        square, along an L or a U turning left (to -X): the hole's two round faces at a bend,
        told apart by an index in the order OCCT stores them, which follows the way the path is
        swept, went to their mirrors across the bend when the first line was drawn the other way,
        and the edges and vertices named from them with them, 0.4 to 0.8 mm, silently (round 9,
        `work\\pr369-r4v\\b_LleftRound_hole_f0.out`, `b_UleftRound_hole_fall.out`)."""
        holed = models.rectangle(-1, -1, 1, 1) + [models.circle(0, 0, 0.4)]
        cases = (
            ("U", [(0, 0), (0, 30), (20, 30), (20, 10)], None, (0, 1, 2)),
            ("U", [(0, 0), (0, 30), (20, 30), (20, 10)], None, (0, 1)),
            ("L to the left, a round hole", [(0, 0), (0, 30), (-20, 30)], holed, (0,)),
            ("L to the left, a round hole", [(0, 0), (0, 30), (-20, 30)], holed, (0, 1)),
            (
                "U to the left, a round hole",
                [(0, 0), (0, 30), (-20, 30), (-20, 10)],
                holed,
                (0, 1, 2),
            ),
        )
        for shape, polyline, geometry, lines in cases:
            corners = [V(x, 0, z) for x, z in polyline[1:-1]]

            def atABend(point):
                return min((point - corner).Length for corner in corners) < 2.5

            self.tearDown()
            self.setUp()
            with self.subTest(path=shape, lines=lines):
                path = self.sketch("Path", models.polyline(polyline), placement=XZ)
                profile = (
                    self.square(half=1) if geometry is None else self.sketch("Profile", geometry)
                )
                pipe = self.pipe(profile, path, Transition="Round corner")
                # By their vertices: at a bend that turns left the hole's inner side closes up
                # in a degenerate edge, which has no points of its own
                names = [
                    f"{kind}{index}"
                    for kind, elements in (("Face", pipe.Shape.Faces), ("Edge", pipe.Shape.Edges))
                    for index, element in enumerate(elements, 1)
                    if all(atABend(V(vertex.Point)) for vertex in element.Vertexes)
                ]
                names += elementsWhere(pipe.Shape, "Vertex", atABend)
                points = []
                for name in names:
                    point = self.body.newObject("PartDesign::Point", "On" + name)
                    point.AttachmentSupport = [(pipe, name)]
                    point.MapMode = "Vertex" if name.startswith("Vertex") else "CenterOfMass"
                    points.append(point)
                self.doc.recompute()
                self.assertTrue(any(name.startswith("Face") for name in names), names)
                self.assertEqual([p.Name for p in points if not p.isValid()], [])
                before = {p.Name: V(p.Placement.Base) for p in points}
                geometry = path.Geometry
                for index in lines:
                    line = geometry[index]
                    start, end = V(line.StartPoint), V(line.EndPoint)
                    line.StartPoint, line.EndPoint = V(100, 100, 0), V(200, 200, 0)
                    line.StartPoint, line.EndPoint = end, start
                path.Geometry = geometry
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                for point in points:
                    levels = [e["warning_level"] for e in App.getReferenceReport(point)]
                    self.assertTrue(point.isValid(), (point.Name, levels))
                    self.assertEqual([level for level in levels if level], [], point.Name)
                    self.assertLess(
                        (point.Placement.Base - before[point.Name]).Length,
                        1e-6,
                        (point.Name, point.Placement.Base, levels),
                    )

    def testUndoAndRedoOfAnEditKeepTheirNames(self):
        """testEndStaysWhenTheProfileCrossesTheMiddle's edit in a transaction, undone and redone,
        the recompute inside the transaction or after it: the names are at the spine's start
        each time (z = 15, then z = 16)."""
        for inside in (True, False):
            if not inside:
                self.tearDown()
                self.setUp()
            with self.subTest(inside=inside):
                self.doc.UndoMode = 1
                model = self.endModel(15, -15)
                path = model[1]
                self.doc.openTransaction("Spine")
                path.deleteAllGeometry()
                path.addGeometry(Part.LineSegment(V(0, 16, 0), V(0, -15, 0)))
                if inside:
                    self.doc.recompute()
                self.doc.commitTransaction()
                self.doc.recompute()
                self.assertNamesAt(model, 16, -15)
                self.doc.undo()
                self.doc.recompute()
                self.assertNamesAt(model, 15, -15)
                self.doc.redo()
                self.doc.recompute()
                self.assertNamesAt(model, 16, -15)

    def testRecomputeKeepsStoredEndsWithinConfusion(self):
        """Stored ends within Precision::Confusion() (1e-7 mm) of the spine's, as rounding leaves
        them, aren't rewritten: a recompute that changes nothing leaves the saved file as it
        was."""
        model = self.endModel(0, 30)
        pipe = model[2]
        nudged = [point + V(0, 0, 1e-9) for point in pipe.SpineEnds]
        pipe.SpineEnds = nudged
        pipe.touch()
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(
            [(p.x, p.y, p.z) for p in pipe.SpineEnds], [(p.x, p.y, p.z) for p in nudged]
        )


SQUARE = [V(-2, -2, 0), V(2, -2, 0), V(2, 2, 0), V(-2, 2, 0)]


# The multisection pipe along the L (TestPipeCorners.multisection: up 30, then 20 at 90 degrees,
# from the square -2..2 to a 6 x 6 section normal to the last leg, joined "Transformed"): the
# square grows linearly (half-width 2 + t, t = s / 50 along the spine) and turns with the spine in
# a frame that doesn't turn at the corner, so its area's component along the first leg is
# 8(1 - t)(2 + t), and along the second 12t(2 + t): the volume is 50 times their integrals over
# each leg's stretch of t (920)
def _alongFirst(t):
    return 8 * (2 * t - t**2 / 2 - t**3 / 3)


def _alongSecond(t):
    return 12 * (t**2 + t**3 / 3)


MULTISECTION_VOLUME = 50 * (_alongFirst(0.6) - _alongFirst(0) + _alongSecond(1) - _alongSecond(0.6))


def extrusions(points, face=None):
    """What "Transformed" means along a polyline: the profile isn't turned at the corners, only
    moved along each segment, so the pipe is the union of its extrusions along the segments.
    `face` (default the square -2..2) lies at points[0]."""
    face = face or Part.Face(Part.makePolygon(SQUARE + SQUARE[:1]))
    parts = []
    for start, end in zip(points, points[1:]):
        part = face.copy()
        part.translate(start - points[0])
        parts.append(part.extrude(end - start))
    return parts[0].multiFuse(parts[1:]).removeSplitter() if len(parts) > 1 else parts[0]


class TestPipeCorners(unittest.TestCase):
    """ops#370 and ops#381: a Pipe at sharp spine corners. New pipes join them as "Right
    corner". "Transformed" keeps the profile's orientation across a corner, so the stretch after
    it is sheared: it fails where that stretch has no thickness (thinner than 1e-5 mm, at a
    right angle), warns within 1 degree of that, and past 90 degrees, where the profile would
    pass back through itself, the pipe is the union of the pieces between those corners. Every
    pipe's result must be a valid solid, whatever its transition. The profile is the square
    -2..2 at z = 0 in a Body, the spines sketches on XZ (a point (x, z)), unless stated."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestPipeCorners")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.InternNames = False  # plain names as text (ops#6 Q6)
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def renew(self):
        self.tearDown()
        self.setUp()

    def spine(self, points, closed=False):
        geometry = models.polygon(points) if closed else models.polyline(points)
        return models.sketch(self.doc, "Path", geometry, self.body, placement=XZ)

    def profile(self, geometry=None):
        return models.sketch(
            self.doc, "Profile", geometry or models.rectangle(-2, -2, 2, 2), self.body
        )

    def pipe(self, spine, profile=None, **properties):
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile or self.profile()
        pipe.Spine = (spine, [])
        for name, value in properties.items():
            setattr(pipe, name, value)
        self.doc.recompute()
        return pipe

    def transformed(self, points, closed=False, profile=None, **properties):
        return self.pipe(self.spine(points, closed), profile, Transition="Transformed", **properties)

    def assertValidSolid(self, pipe):
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(len(pipe.Shape.Solids), 1)
        self.assertTrue(pipe.Shape.isValid())

    def assertFails(self, pipe, *phrases):
        self.assertFalse(pipe.isValid())
        for phrase in phrases:
            self.assertIn(phrase, pipe.getStatusString())

    def assertWarns(self, pipe, warns=True):
        if warns:
            self.assertIn("Warning", pipe.State)
            self.assertIn("nearly edge-on", pipe.getStatusString())
        else:
            self.assertNotIn("Warning", pipe.State)

    def assertSameShape(self, shape, reference):
        """The same solid: equal volumes, and the common part is all of it (to 1e-5 of it: the
        sweep approximates its surfaces as B-splines, 1.1e-6 off for a circle at 150 degrees)."""
        delta = 1e-5 * reference.Volume
        self.assertAlmostEqual(shape.Volume, reference.Volume, delta=delta)
        self.assertAlmostEqual(shape.common(reference).Volume, reference.Volume, delta=delta)

    def assertUnionOf(self, pipe, points, face=None, warns=False):
        """A valid solid, with no self-intersection the boolean check finds, equal to the
        profile's extrusions along the spine's segments, with no warning unless `warns` (None:
        either)."""
        self.assertValidSolid(pipe)
        pipe.Shape.check(True)
        self.assertSameShape(pipe.Shape, extrusions(points, face))
        if warns is not None:
            self.assertWarns(pipe, warns)

    @staticmethod
    def lPoints(degrees, first=30, second=20):
        """Up `first` along Z, then `second` turned `degrees` from +Z towards +X."""
        return [(0, 0), (0, first), turned(first, degrees, second)]

    @staticmethod
    def inSpace(points):
        return [V(x, 0, z) for x, z in points]

    # The default ----------------------------------------------------------------------------

    def testNewPipeJoinsCornersAsRightCorner(self):
        """A new pipe, nothing set, along an L: "Right corner", the full 4 x 4 section all
        along, 4 * 4 * (30 + 20)."""
        pipe = self.pipe(self.spine(self.lPoints(90)))
        self.assertEqual(pipe.Transition, "Right corner")
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, 800, 6)

    # The right-angle case -------------------------------------------------------------------

    def testRightAngleFails(self):
        """Exactly 90 degrees: the second leg would have no thickness. The pipe fails, naming
        the corner. Before, the solid was invalid, and nothing said so."""
        pipe = self.transformed([(0, 0), (0, 30), (20, 30)])
        self.assertFails(pipe, "(0, 0, 30)", "no thickness", "Right corner")

    def testInsideTheBandFails(self):
        """89.9999 and 90.0001 degrees: the leg is 4 * cos = 7e-6 mm thick, under 1e-5 mm."""
        for degrees in (89.9999, 90.0001):
            with self.subTest(degrees=degrees):
                self.renew()
                self.assertFails(self.transformed(self.lPoints(degrees)), "no thickness")

    def testNearTheBandWarns(self):
        """89.999 degrees: 7e-5 mm, outside the band: the sheared pipe, 4 * 4 * 30 + 4 * 4 * 20
        * cos 89.999, with a warning (within 1 degree of the collapse)."""
        pipe = self.transformed(self.lPoints(89.999))
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(
            pipe.Shape.Volume, 480 + 320 * math.cos(math.radians(89.999)), 6
        )
        self.assertWarns(pipe)

    def testTwoZsAndAClosedSquareFail(self):
        """A Z (+90, -90), a U (+90, +90) and a closed square: each fails at its first corner,
        (0, 0, 30). Before, they were invalid or had no volume."""
        cases = {
            "Z": ([(0, 0), (0, 30), (20, 30), (20, 60)], False),
            "U": ([(0, 0), (0, 30), (20, 30), (20, 0)], False),
            "square": ([(0, 0), (0, 30), (30, 30), (30, 0)], True),
        }
        for case, (points, closed) in cases.items():
            with self.subTest(case):
                self.renew()
                self.assertFails(self.transformed(points, closed), "(0, 0, 30)", "no thickness")

    # Unchanged: under 90 degrees -------------------------------------------------------------

    def testShearedUnder90DegreesUnchanged(self):
        """45 degrees, with and without Refine: the sheared pipe as before, 480 + 320 * cos 45,
        the extrusions' union, with no warning."""
        for refine in (False, True):
            with self.subTest(refine=refine):
                self.renew()
                points = self.lPoints(45)
                pipe = self.transformed(points, Refine=refine)
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, 480 + 320 * math.cos(math.pi / 4), 6)
                self.assertSameShape(pipe.Shape, extrusions(self.inSpace(points)))
                self.assertWarns(pipe, False)

    def testSmoothSpineSameUnderEveryTransition(self):
        """A quarter circle of radius 20 and a circle of radius 2: no corner, so every
        transition gives the same pipe, pi * 2^2 * (pi / 2 * 20) (Pappus), with no warning."""
        for transition in ("Transformed", "Right corner", "Round corner"):
            with self.subTest(transition):
                self.renew()
                arc = Part.ArcOfCircle(Part.Circle(V(20, 0, 0), V(0, 0, 1), 20), math.pi / 2, math.pi)
                spine = models.sketch(self.doc, "Path", arc, self.body, placement=XZ)
                pipe = self.pipe(spine, self.profile(models.circle(0, 0, 2)), Transition=transition)
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, 4 * math.pi * 10 * math.pi, 3)
                self.assertWarns(pipe, False)

    # The union past 90 degrees --------------------------------------------------------------

    def testPast90DegreesIsTheUnion(self):
        """120 degrees: the second leg runs back under the corner. One valid solid, the
        extrusions' union. Before, a self-intersecting solid (320) that isValid() passed."""
        points = self.lPoints(120)
        self.assertUnionOf(self.transformed(points), self.inSpace(points))

    def testJustPast90Degrees(self):
        """91 degrees: the union. 91 is the warning's edge (1 degree from the collapse), so the
        warning is tested off it: 90.5 degrees warns, 92 doesn't."""
        points = self.lPoints(91)
        self.assertUnionOf(self.transformed(points), self.inSpace(points), warns=None)
        for degrees, warns in ((90.5, True), (92, False)):
            with self.subTest(degrees=degrees):
                self.renew()
                pipe = self.transformed(self.lPoints(degrees))
                self.assertValidSolid(pipe)
                self.assertWarns(pipe, warns)

    def testCircleAt150Degrees(self):
        """A circle of radius 2 at 150 degrees: the union of its extrusions."""
        points = self.lPoints(150)
        pipe = self.transformed(points, profile=self.profile(models.circle(0, 0, 2)))
        self.assertUnionOf(pipe, self.inSpace(points), Part.Face(Part.Wire(Part.makeCircle(2))))

    def testTwoCornersPassing90Together(self):
        """Two 60 degree corners turning the same way (legs of 20): the tilt is 60, then 120,
        so only the second corner passes 90. The union."""
        points = [(0, 0), (0, 20), turned(20, 60, 20)]
        x, z = points[-1]
        points.append((x + 20 * math.sin(math.radians(120)), z + 20 * math.cos(math.radians(120))))
        self.assertUnionOf(self.transformed(points), self.inSpace(points))

    def testClosedTriangle(self):
        """An equilateral triangle, closed: tilts 0, 120 and 240 degrees. The union; before, no
        volume."""
        points = [(0, 0), (0, 30), (15 * math.sqrt(3), 15)]
        pipe = self.transformed(points, closed=True)
        self.assertUnionOf(pipe, self.inSpace(points + points[:1]))

    def testSpaceSpine(self):
        """A spine in space: up 30, then 120 degrees towards +X for 20, then that direction
        turned 90 degrees about Z for 20 more. The union."""
        leg = App.Vector(math.sin(math.radians(120)), 0, math.cos(math.radians(120))) * 20
        points = [V(0, 0, 0), V(0, 0, 30)]
        points.append(points[-1] + leg)
        points.append(points[-1] + App.Rotation(V(0, 0, 1), 90).multVec(leg))
        spine = models.feature(self.doc, "Path", Part.makePolygon(points))
        pipe = self.pipe(spine, Transition="Transformed")
        self.assertUnionOf(pipe, points)

    # Curved stretches ------------------------------------------------------------------------

    def curvedSpine(self, degrees, arc):
        """Up 30, a corner of `degrees`, then an arc of radius 10 turning `arc` degrees further
        the same way; and the arc's centre (x, z)."""
        start = math.radians(degrees)
        centre = (10 * math.cos(start), 30 - 10 * math.sin(start))  # right of the turned leg
        towards = math.radians(180 - degrees)  # from the centre to the corner, from +X
        circle = Part.Circle(V(*centre, 0), V(0, 0, 1), 10)
        geometry = models.polyline([(0, 0), (0, 30)])
        geometry.append(Part.ArcOfCircle(circle, towards - math.radians(arc), towards))
        return models.sketch(self.doc, "Path", geometry, self.body, placement=XZ), centre

    def testCurveAfterACornerPast90(self):
        """A 120 degree corner, then an arc turning 30 more: the union. Along the arc the
        profile turns with the spine, so the second piece is the square, as it lies at the
        corner, revolved 30 degrees about the arc's axis."""
        spine, (x, z) = self.curvedSpine(120, 30)
        pipe = self.pipe(spine, Transition="Transformed")
        self.assertValidSolid(pipe)
        face = Part.Face(Part.makePolygon(SQUARE + SQUARE[:1]))
        corner = face.copy()
        corner.translate(V(0, 0, 30))
        reference = face.extrude(V(0, 0, 30)).fuse(corner.revolve(V(x, 0, z), V(0, 1, 0), 30))
        self.assertSameShape(pipe.Shape, reference.removeSplitter())

    def testFoldAlongACurveFails(self):
        """A 100 degree corner, then an arc turning 40 more: the profile, nearly edge-on to the
        curve, folds over itself within the arc: the arc's axis passes through the section. No
        union fixes that: the pipe fails, naming where the arc starts. Before, an invalid
        solid."""
        pipe = self.pipe(self.curvedSpine(100, 40)[0], Transition="Transformed")
        self.assertFails(pipe, "folds", "(0, 0, 30)")

    # The result gate (ops#381) ---------------------------------------------------------------

    def multisection(self, transition, turn=0):
        """Along the L (90 degrees), to a 6 x 6 section normal to the last leg, at its end; its
        sketch turned `turn` degrees about the leg (the same square, its wire starting elsewhere)."""
        turned = App.Rotation(V(1, 0, 0), turn).multiply(App.Rotation(V(0, 1, 0), 90))
        section = models.sketch(
            self.doc,
            "Section",
            models.rectangle(-3, -3, 3, 3),
            self.body,
            placement=App.Placement(V(20, 0, 30), turned),
        )
        return self.pipe(
            self.spine(self.lPoints(90)),
            Transformation="Multisection",
            Sections=[section],
            Transition=transition,
        )

    def testMultisectionCornersNeedTransformed(self):
        """Several sections at a corner: "Right corner" gave no solid and "Round corner" an
        invalid one, silently (ops#381). Both fail now."""
        for transition in ("Right corner", "Round corner"):
            with self.subTest(transition):
                self.renew()
                self.assertFails(self.multisection(transition), "isn't a valid solid")

    def testMultisectionTransformedUnchanged(self):
        """With "Transformed" the sections join at the corner: valid, the volume of the square
        growing from 4 to 6 along the 50 mm spine (half-width 2 + t, t from 0 to 1) and turning
        with it, in a frame that doesn't turn at the corner: its area's components along the
        legs, 8(1 - t)(2 + t) and 12t(2 + t), over each leg (MULTISECTION_VOLUME, 920)."""
        pipe = self.multisection("Transformed")
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, MULTISECTION_VOLUME, 2)
        self.assertWarns(pipe, False)

    def multisectionTowards(self, direction, turn=0, holes=False):
        """Up 30, then 20 along `direction` (a unit vector), to the 6 x 6 section normal to it at
        the end, its sketch turned `turn` degrees about that leg; with `holes`, the profile and
        the section each with a centred square hole of half their width."""
        end = V(0, 0, 30) + direction * 20
        spine = models.feature(self.doc, "Path", Part.makePolygon([V(0, 0, 0), V(0, 0, 30), end]))
        rotation = App.Rotation(direction, turn).multiply(App.Rotation(V(0, 0, 1), direction))
        geometry = models.rectangle(-3, -3, 3, 3)
        profile = models.rectangle(-2, -2, 2, 2)
        if holes:
            geometry += models.rectangle(-1.5, -1.5, 1.5, 1.5)
            profile += models.rectangle(-1, -1, 1, 1)
        section = models.sketch(
            self.doc, "Section", geometry, self.body, placement=App.Placement(end, rotation)
        )
        return self.pipe(
            spine,
            self.profile(profile),
            Transformation="Multisection",
            Sections=[section],
            Transition="Transformed",
        )

    def testMultisectionAtARightAngleTurnsWithTheSpine(self):
        """ops#396: OCCT pairs each section's vertices with the previous one's by the least sum of
        their distances, in a frame that doesn't turn at the corner. For squares in perpendicular
        planes that ties between the far section turned with the spine and against it (an
        inside-out solid, volume -161.6), and rounding chose: macOS gave the inside-out one, and
        Windows too with the section's sketch turned 90, 180 or 270 degrees. The pipe takes the
        pairing turned with the spine, as at a corner slightly under 90 degrees, whichever corner
        the section's wire starts at, with the L turning towards +X, -X or +Y: the volume
        MULTISECTION_VOLUME; with holes of half the width, 3/4 of it."""
        for direction in (V(1, 0, 0), V(-1, 0, 0), V(0, 1, 0)):
            for turn in (0, 90, 180, 270):
                with self.subTest(direction=direction, turn=turn):
                    self.renew()
                    pipe = self.multisectionTowards(direction, turn)
                    self.assertValidSolid(pipe)
                    self.assertAlmostEqual(pipe.Shape.Volume, MULTISECTION_VOLUME, 2)
        for turn in (0, 90):
            with self.subTest(holes=True, turn=turn):
                self.renew()
                pipe = self.multisectionTowards(V(1, 0, 0), turn, holes=True)
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, MULTISECTION_VOLUME * 3 / 4, 2)

    def multisectionU(self, middle, turn=0, under=0, lastUnder=None, lastFirst=False):
        """Up 30, then 20 along +X, then 30 down, each corner `under` radians under 90 degrees
        (the second `lastUnder`, if given): a section of half-width `middle` normal to the second
        leg at its middle, and a 6 x 6 one normal to the last leg at its end, its sketch turned
        `turn` degrees about that leg; with `lastFirst`, the Sections list holds the last one
        first"""

        def frame(normal, degrees=0):
            return App.Rotation(normal, degrees).multiply(App.Rotation(V(0, 0, 1), normal))

        lastUnder = under if lastUnder is None else lastUnder
        second = V(math.cos(under), 0, math.sin(under))
        last = V(math.sin(under + lastUnder), 0, -math.cos(under + lastUnder))
        corner = V(0, 0, 30) + second * 20
        end = corner + last * 30
        spine = models.feature(
            self.doc, "Path", Part.makePolygon([V(0, 0, 0), V(0, 0, 30), corner, end])
        )
        h = middle
        sections = [
            models.sketch(
                self.doc,
                "Middle",
                models.rectangle(-h, -h, h, h),
                self.body,
                placement=App.Placement(V(0, 0, 30) + second * 10, frame(second)),
            ),
            models.sketch(
                self.doc,
                "Section",
                models.rectangle(-3, -3, 3, 3),
                self.body,
                placement=App.Placement(end, frame(last, turn)),
            ),
        ]
        if lastFirst:
            sections.reverse()
        return self.pipe(
            spine,
            self.profile(),
            Transformation="Multisection",
            Sections=sections,
            Transition="Transformed",
        )

    def testMultisectionTwoRightAnglesInOnePlaneTurnWithTheSpine(self):
        """ops#396, review pr404-r1: a U with a middle section, both corners right angles. Each
        section is turned towards the one before as that one was turned, so every pair keeps its
        margin: turned against the middle section's plane before its own turn, a last section
        larger than the middle one was past 90 degrees to it (the pipe failed), and one as large
        tied again. Whether two sections are perpendicular is read as they are placed (review
        pr404-r2: against the middle section as turned, a last one more than 10 times larger
        started past the reach and stayed unturned). The last section is the same square whichever
        way its sketch is turned, so every turn gives the same solid, the limit of corners
        slightly under 90 degrees."""
        for middle in (0.1, 0.2, 0.25, 0.3, 2.5, 3, 3.5):
            with self.subTest(middle=middle, under=1e-4):
                self.renew()
                pipe = self.multisectionU(middle, under=1e-4)
                self.assertValidSolid(pipe)
                limit = pipe.Shape.Volume
            for turn in (0, 90, 180, 270):
                with self.subTest(middle=middle, turn=turn):
                    self.renew()
                    pipe = self.multisectionU(middle, turn)
                    self.assertValidSolid(pipe)
                    self.assertAlmostEqual(pipe.Shape.Volume, limit, delta=0.2)

    def testMultisectionRightThenNearlyRightAngleTurnsWithTheSpine(self):
        """ops#396, review pr404-r3s T1: the U's first corner a right angle, its second a hair
        under one, as a sketch's solver leaves it. The middle section turned towards the first
        brings the last one, placed under perpendicular by less than its margin, past
        perpendicular to it as turned: the last one is turned too, however far under it was
        placed (it was left as placed, and the pipe failed). The solid is the limit of corners
        slightly under 90 degrees."""
        for middle in (0.1, 0.25, 0.5):
            with self.subTest(middle=middle, under=1e-4):
                self.renew()
                pipe = self.multisectionU(middle, under=1e-4)
                self.assertValidSolid(pipe)
                limit = pipe.Shape.Volume
            for lastUnder in (3e-10, 1e-9, 5e-9):
                for turn in (0, 90, 180, 270):
                    with self.subTest(middle=middle, lastUnder=lastUnder, turn=turn):
                        self.renew()
                        pipe = self.multisectionU(middle, turn, lastUnder=lastUnder)
                        self.assertValidSolid(pipe)
                        self.assertAlmostEqual(pipe.Shape.Volume, limit, delta=0.2)

    def testMultisectionAtRightAnglesListedOutOfOrder(self):
        """ops#396, review pr404-r3s T2: OCCT sweeps the sections in their order along the
        spine, whatever their order in the Sections list, so each is turned against the one
        before it along the spine: the U with its last section listed first gives the solid of
        the U listed in order (the pipe failed, its sections paired as listed)."""
        for middle in (0.5, 2.5, 3):
            with self.subTest(middle=middle, under=1e-4):
                self.renew()
                pipe = self.multisectionU(middle, under=1e-4)
                self.assertValidSolid(pipe)
                limit = pipe.Shape.Volume
            for turn in (0, 90, 180, 270):
                with self.subTest(middle=middle, turn=turn):
                    self.renew()
                    pipe = self.multisectionU(middle, turn, lastFirst=True)
                    self.assertValidSolid(pipe)
                    self.assertAlmostEqual(pipe.Shape.Volume, limit, delta=0.2)

    def multisectionChain(
        self, axes, lengths, sizes, under=0, turn=0, sides=4, transition="Transformed"
    ):
        """From the origin up along +Z, then each leg turning towards the next of `axes` by 90
        degrees less `under` radians, the legs `lengths` long: a regular polygon of `sides` sides
        and circumradius 2 for the profile, one of circumradius `sizes[i]` at the middle of each
        leg after the first and at the spine's end (the last of `sizes`), each normal to its leg,
        the last one's sketch turned `turn` degrees about its leg, the corners joined by
        `transition`"""

        def polygon(radius):
            return models.polygon(
                [
                    (
                        radius * math.cos(math.radians(45 * (sides == 4) + 360 * k / sides)),
                        radius * math.sin(math.radians(45 * (sides == 4) + 360 * k / sides)),
                    )
                    for k in range(sides)
                ]
            )

        def frame(normal, degrees=0):
            return App.Rotation(normal, degrees).multiply(App.Rotation(V(0, 0, 1), normal))

        directions = [V(0, 0, 1)]
        for axis in axes:
            d = directions[-1]
            e = (axis - d * axis.dot(d)).normalize()
            a = math.pi / 2 - under
            directions.append(d * math.cos(a) + e * math.sin(a) if under else axis)
        points = [V(0, 0, 0)]
        for d, length in zip(directions, lengths):
            points.append(points[-1] + d * length)
        spine = models.feature(self.doc, "Path", Part.makePolygon(points))
        placements = [
            App.Placement(points[i] + directions[i] * lengths[i] / 2, frame(directions[i]))
            for i in range(1, len(directions) - 1)
        ]
        placements.append(App.Placement(points[-1], frame(directions[-1], turn)))
        sections = [
            models.sketch(self.doc, f"Section{i}", polygon(size), self.body, placement=placement)
            for i, (placement, size) in enumerate(zip(placements, sizes))
        ]
        return self.pipe(
            spine,
            self.profile(polygon(2)),
            Transformation="Multisection",
            Sections=sections,
            Transition=transition,
        )

    def testMultisectionRightAnglesOutOfOnePlaneFail(self):
        """ops#396, review pr404-r3, decision 228: along a spine whose right angles aren't in one
        plane, OCCT's pairing of the sections changes by itself within about 1e-7 rad under 90
        degrees, so no turn of the sections decides it: turned 1e-9 mm, hexagons along the helix
        +Z, +X, +Y, -Z gave a valid solid 9 % short. Such a pipe stops, the same on every system,
        also along +Z, +X, +Y with squares, and with the corners joined "Round corner" (review
        pr404-r4s: turned 1e-9 mm, the helix's last sketch turned 30 degrees gave a wrong solid
        too). Right angles in one plane turning both ways (+Z, +X, +Z) still give the solid of
        corners slightly under 90 degrees."""
        helix = dict(axes=(V(1, 0, 0), V(0, 1, 0), V(0, 0, -1)), lengths=(30, 20, 20, 40))
        for turn in (0, 30, 90):
            with self.subTest(helix=True, turn=turn):
                self.renew()
                pipe = self.multisectionChain(sizes=(3, 3, 3), turn=turn, sides=6, **helix)
                self.assertFails(pipe, "right angle", "about different axes aren't supported")
        with self.subTest(helix=True, transition="Round corner"):
            self.renew()
            pipe = self.multisectionChain(
                sizes=(3, 3, 3), turn=30, sides=6, transition="Round corner", **helix
            )
            self.assertFails(pipe, "right angle", "about different axes aren't supported")
        with self.subTest("Z-X-Y"):
            self.renew()
            pipe = self.multisectionChain((V(1, 0, 0), V(0, 1, 0)), (30, 20, 30), (2.5, 3))
            self.assertFails(pipe, "right angle", "about different axes aren't supported")
        zigzag = dict(axes=(V(1, 0, 0), V(0, 0, 1)), lengths=(30, 20, 30), sizes=(2.5, 3))
        with self.subTest("Z-X-Z", under=1e-4):
            self.renew()
            pipe = self.multisectionChain(under=1e-4, **zigzag)
            self.assertValidSolid(pipe)
            limit = pipe.Shape.Volume
        for turn in (0, 90, 180, 270):
            with self.subTest("Z-X-Z", turn=turn):
                self.renew()
                pipe = self.multisectionChain(turn=turn, **zigzag)
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, limit, delta=0.2)

    def multisectionSmooth(self, tilt=0, mode="Standard"):
        """ops#396, review pr404-r4 L1: a spine with no corner out of one plane: a quarter circle
        of radius 20 from +X to +Y about (0, 20, 0), 20 along +Y, and a quarter circle from +Y to
        +Z about (20, 40, 20); a square of half width 2 at the origin, one of 2.5 at the line's
        middle and one of 3 at the end, each normal to the spine (the middle one turned `tilt`
        radians about X off it), so each section is at a right angle to the one before; the
        spine's `mode`"""

        def square(name, h, placement):
            return models.sketch(
                self.doc, name, models.rectangle(-h, -h, h, h), self.body, placement=placement
            )

        r = 20 / math.sqrt(2)
        edges = [
            Part.Arc(V(0, 0, 0), V(r, 20 - r, 0), V(20, 20, 0)).toShape(),
            Part.LineSegment(V(20, 20, 0), V(20, 40, 0)).toShape(),
            Part.Arc(V(20, 40, 0), V(20, 40 + r, 20 - r), V(20, 60, 20)).toShape(),
        ]
        spine = models.feature(self.doc, "Path", Part.Wire(edges))
        middle = App.Rotation(V(1, 0, 0), math.degrees(tilt)).multiply(
            App.Rotation(V(0, 0, 1), V(0, 1, 0))
        )
        sections = [
            square("Middle", 2.5, App.Placement(V(20, 30, 0), middle)),
            square("Section", 3, App.Placement(V(20, 60, 20), App.Rotation())),
        ]
        return self.pipe(
            spine,
            square("Start", 2, App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), V(1, 0, 0)))),
            Transformation="Multisection",
            Sections=sections,
            Transition="Transformed",
            Mode=mode,
        )

    def testMultisectionRightAnglesAlongASmoothSpineFail(self):
        """ops#396, review pr404-r5s: with no corner between them, sections at right angles to
        each other in different planes leave OCCT's pairing to rounding too (hexagons, the last
        turned 30 degrees, gave a valid solid 2.5 % to 2.8 % off at some scales and right at
        others, in every mode), so the pipe stops as at corners (decision 228): along the smooth
        spine in each mode, and along a corner then a quarter circle joined "Round corner"
        (squares 0.3 % off). The middle section 1e-4 rad off normal still builds."""
        for mode in ("Standard", "Frenet", "Fixed"):
            with self.subTest(mode=mode):
                self.renew()
                pipe = self.multisectionSmooth(tilt=1e-4, mode=mode)
                self.assertValidSolid(pipe)
                self.renew()
                pipe = self.multisectionSmooth(mode=mode)
                self.assertFails(pipe, "right angle", "about different axes aren't supported")
        with self.subTest("corner then arc"):
            self.renew()
            r = 15 / math.sqrt(2)
            corner = Part.makePolygon([V(0, 0, 0), V(0, 0, 30), V(20, 0, 30)])
            arc = Part.Arc(V(20, 0, 30), V(20 + r, 15 - r, 30), V(35, 15, 30)).toShape()
            spine = models.feature(self.doc, "Path", Part.Wire([*corner.Edges, arc]))

            def square(name, h, placement):
                return models.sketch(
                    self.doc, name, models.rectangle(-h, -h, h, h), self.body, placement=placement
                )

            middle = App.Placement(V(10, 0, 30), App.Rotation(V(0, 0, 1), V(1, 0, 0)))
            end = App.Placement(V(35, 15, 30), App.Rotation(V(0, 0, 1), V(0, 1, 0)))
            pipe = self.pipe(
                spine,
                square("Start", 2, App.Placement()),
                Transformation="Multisection",
                Sections=[square("Middle", 3, middle), square("Section", 3, end)],
                Transition="Round corner",
            )
            self.assertFails(pipe, "right angle", "about different axes aren't supported")

    def testMultisectionPast90DegreesFails(self):
        """Just under 90 degrees (1e-4 degrees) the pipe nears the right angle's; just past it,
        the only pairing OCCT finds is the section turned against the spine, an inside-out solid:
        the pipe fails, never another solid."""
        under = math.radians(90 - 1e-4)
        pipe = self.multisectionTowards(V(math.sin(under), 0, math.cos(under)))
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, MULTISECTION_VOLUME, 2)
        self.renew()
        past = math.radians(90 + 1e-4)
        pipe = self.multisectionTowards(V(math.sin(past), 0, math.cos(past)))
        self.assertFails(pipe, "isn't a valid solid", "sections may twist or cross")

    def testHairpinFails(self):
        """A 170 degree hairpin: "Right corner" and "Round corner" gave invalid solids
        (ops#381). Both fail now, naming the corner."""
        for transition in ("Right corner", "Round corner"):
            with self.subTest(transition):
                self.renew()
                pipe = self.pipe(self.spine(self.lPoints(170)), Transition=transition)
                self.assertFails(pipe, "isn't a valid solid", "(0, 0, 30)")

    # Names ----------------------------------------------------------------------------------

    def testUnionNames(self):
        """The union at 120 degrees: the start cap keeps the sketch's names; the far end (on
        z = 20, the square only moved there) projects them, as the one sweep's far end does; the
        caps between the pieces (z = 30) carry neither, but are told apart as the first piece's
        back (PCB) and the second's front (PCF), named from their edges, which hold their legs'
        spine edges (ops#415; keyed by the spine vertex's index in fork PR 356 rounds 4-5, by
        the piece's before); every name is distinct, so the second leg's side
        faces aren't named as the first's. Before (fork PR 344 round 2), the first piece's end
        cap at the corner carried the one sweep's far-end name, and the far end projections of
        projections."""
        profile = self.profile()
        pipe = self.transformed(self.lPoints(120), profile=profile)
        shape = pipe.Shape
        TestPipeEndNames.assertStartKeepsNames(self, shape, profile, onPlane(2, 0))
        TestPipeEndNames.assertEndProjects(self, shape, profile, onPlane(2, 20))
        TestPipeEndNames.assertNamesDistinct(self, shape)
        farEnd = self.horizontalFaces(shape, 20)
        self.assertEqual(len(farEnd), 1, farEnd)
        corner = self.horizontalFaces(shape, 30)
        self.assertTrue(corner)
        for face in corner:
            name = firstName(shape, face)
            self.assertNotEqual(name, firstName(shape, farEnd[0]))
            self.assertIn(App.getDecodedMappedName(name)[-1]["opCode"], ("PCB", "PCF"), name)

    def horizontalFaces(self, shape, z):
        """The faces on the plane at height z."""
        return [
            f"Face{index}"
            for index, face in enumerate(shape.Faces, 1)
            if face.BoundBox.ZLength < 1e-6 and abs(face.BoundBox.ZMin - z) < 1e-6
        ]

    def testFarEndReferencesFollowAcross90Degrees(self):
        """A sketch attached to the far end of an L at 80 degrees, and a chamfer on one of its
        edges; the corner then edited to 120 degrees, which makes the pipe the union: both
        follow the far end (z = 20, x = 17.32), as they do in a one sweep. Before, they moved
        to the first piece's end cap at the corner (z = 30), valid and silent."""
        spine = self.spine(self.lPoints(80))
        pipe = self.pipe(spine, Transition="Transformed", Refine=False)
        farZ = turned(30, 80, 20)[1]
        faces = self.horizontalFaces(pipe.Shape, farZ)
        self.assertEqual(len(faces), 1, faces)
        edges = elementsWhere(
            pipe.Shape, "Edge", lambda p: abs(p.z - farZ) < 1e-6 and abs(p.y + 2) < 1e-6
        )
        self.assertEqual(len(edges), 1, edges)
        chamfer = self.body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (pipe, edges)
        chamfer.Size = 0.3
        onEnd = self.body.newObject("Sketcher::SketchObject", "OnEnd")
        onEnd.AttachmentSupport = [(pipe, faces[0])]
        onEnd.MapMode = "FlatFace"
        onEnd.addGeometry(models.circle(0, 0, 0.5), False)
        self.body.Tip = chamfer
        self.doc.recompute()
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(onEnd.Placement.Base.z, farZ, 6)

        models.setLines(spine, {1: ((0, 30), turned(30, 120, 20))})
        self.doc.recompute()
        self.assertValidSolid(pipe)
        x, z = turned(30, 120, 20)
        for obj in (chamfer, onEnd):
            self.assertTrue(obj.isValid(), (obj.Name, obj.getStatusString()))
            self.assertNotIn("Warning", obj.State, obj.Name)
        self.assertAlmostEqual(onEnd.Placement.Base.z, z, 6)
        support = pipe.Shape.getElement(onEnd.AttachmentSupport[0][1][0])
        self.assertAlmostEqual(support.CenterOfMass.x, x, 6)
        self.assertAlmostEqual(support.CenterOfMass.z, z, 6)
        self.assertEqual(len(chamfer.Base[1]), 1, chamfer.Base[1])
        edge = pipe.Shape.getElement(chamfer.Base[1][0])
        self.assertTrue(all(abs(p.z - z) < 1e-6 for p in edge.discretize(5)), chamfer.Base[1])

    def testProfileBehindTheStartPast90Degrees(self):
        """The profile 10 below the spine's start (z = -10), along an L at 120 degrees: the
        union of its extrusions from where it lies, 621.52. Before, the second piece's section
        was placed where it lies nearest that piece, and the pipe was 640, valid and wrong."""
        points = self.lPoints(120)
        profile = models.sketch(
            self.doc, "Profile", models.rectangle(-2, -2, 2, 2), self.body, z=-10
        )
        face = Part.Face(Part.makePolygon([p + V(0, 0, -10) for p in SQUARE + SQUARE[:1]]))
        self.assertUnionOf(self.transformed(points, profile=profile), self.inSpace(points), face)

    # Closed spines with holed profiles ------------------------------------------------------

    def testClosedSpineKeepsTheHole(self):
        """An annulus (radius 3, hole 1.5) swept around closed spines: the hole stays a hole.
        Around a circle of radius 20 ("Right corner" and "Transformed"), 2 pi 20 pi 6.75
        (Pappus); around a closed 30 x 30 square ("Right corner"; "Transformed" fails there,
        at its right angles), the annulus times the 120 mm path. Before, each closed shell was
        made a solid and fused, so the hole was filled."""
        area = math.pi * (9 - 2.25)
        for transition in ("Right corner", "Transformed"):
            with self.subTest(spine="circle", transition=transition):
                self.renew()
                spine = models.sketch(
                    self.doc, "Path", [models.circle(0, 0, 20)], self.body, placement=XZ
                )
                profile = self.profile([models.circle(20, 0, 3), models.circle(20, 0, 1.5)])
                pipe = self.pipe(spine, profile, Transition=transition)
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, 2 * math.pi * 20 * area, 2)
        with self.subTest(spine="square"):
            self.renew()
            spine = self.spine([(0, 0), (0, 30), (30, 30), (30, 0)], closed=True)
            profile = self.profile([models.circle(0, 0, 3), models.circle(0, 0, 1.5)])
            pipe = self.pipe(spine, profile, Transition="Right corner")
            self.assertValidSolid(pipe)
            self.assertAlmostEqual(pipe.Shape.Volume, 120 * area, 2)

    def testClosedTriangleKeepsTheHole(self):
        """testClosedTriangle with a 2 x 2 hole in the square: the union of the holed square's
        extrusions. Before, the hole was filled."""
        points = [(0, 0), (0, 30), (15 * math.sqrt(3), 15)]
        profile = self.profile(models.rectangle(-2, -2, 2, 2) + models.rectangle(-1, -1, 1, 1))
        hole = [V(-1, -1, 0), V(1, -1, 0), V(1, 1, 0), V(-1, 1, 0)]
        face = Part.Face(
            [Part.makePolygon(SQUARE + SQUARE[:1]), Part.makePolygon(hole + hole[:1])]
        )
        pipe = self.transformed(points, closed=True, profile=profile)
        self.assertUnionOf(pipe, self.inSpace(points + points[:1]), face)

    # Folds along arcs, Fixed mode, the union's fuse ------------------------------------------

    def testFoldAlongAnArcFails(self):
        """A circle of radius 2, a 45 degree corner, then an arc of radius 2.5 turning 30 more:
        the arc's axis passes through the tilted section, so the sweep folds back over itself.
        BRepCheck passes that solid for a round profile: the pipe fails, naming the corner.
        Before, a self-intersecting solid (388.62), valid and silent."""
        start = math.radians(45)
        centre = (2.5 * math.cos(start), 30 - 2.5 * math.sin(start))
        towards = math.radians(180 - 45)
        circle = Part.Circle(V(*centre, 0), V(0, 0, 1), 2.5)
        geometry = models.polyline([(0, 0), (0, 30)])
        geometry.append(Part.ArcOfCircle(circle, towards - math.radians(30), towards))
        spine = models.sketch(self.doc, "Path", geometry, self.body, placement=XZ)
        pipe = self.pipe(spine, self.profile([models.circle(0, 0, 2)]), Transition="Transformed")
        self.assertFails(pipe, "folds", "(0, 0, 30)", "Right corner")

    def testFoldAlongACurve(self):
        """A circle of radius 2, an 85 degree corner, then a B-spline bending 40 degrees more
        over 10 mm: the tilted section folds along the curve, which BRepCheck passes. The
        section's motion sampled along the curve shows it: the pipe fails, naming where the
        curve starts. The same with a 60 degree corner and a gentle bend (30 degrees over 20 mm)
        stays valid, with no self-intersection the boolean check finds."""
        for theta, bend, length, folds in ((85, 40, 10, True), (60, 30, 20, False)):
            with self.subTest(theta=theta):
                self.renew()
                corner = V(0, 0, 30)
                points = [corner]
                for i in range(1, 9):
                    angle = math.radians(theta + bend * i / 8)
                    points.append(points[-1] + V(math.sin(angle), 0, math.cos(angle)) * length / 8)
                curve = Part.BSplineCurve()
                start = math.radians(theta)
                curve.interpolate(points, InitialTangent=V(math.sin(start), 0, math.cos(start)))
                wire = Part.Wire([Part.makeLine(V(0, 0, 0), corner), curve.toShape()])
                spine = models.feature(self.doc, "Path", wire)
                profile = self.profile([models.circle(0, 0, 2)])
                pipe = self.pipe(spine, profile, Transition="Transformed", Refine=False)
                if folds:
                    self.assertFails(pipe, "along the curve from (0, 0, 30)", "Right corner")
                else:
                    self.assertValidSolid(pipe)
                    pipe.Shape.check(True)

    def timedPipe(self, spine, profile=None, **properties):
        """The pipe, and how long its recompute took (s)."""
        start = time.perf_counter()
        pipe = self.pipe(spine, profile, **properties)
        return pipe, time.perf_counter() - start

    def testLongCurvesAreQuick(self):
        """Along a long B-spline after a corner, and along a smooth chain of B-splines, a square's
        pipe recomputes in well under 10 s (integration's build: 0.1 s), and doesn't fold. Fork
        PR 344 round 3 ran the boolean check there: 44 s and 23 s.
        - A 30 degree corner, then a B-spline through 121 points (60 mm, waving 2 mm sideways):
          the section is tilted to the curve, so its folds are looked for.
        - Four B-splines joined smoothly in space, the profile flat at the start, which the
          spine leaves at about 55 degrees (`interpolate` ignores an InitialTangent given without
          a FinalTangent): the profile's slant tilts the section, so the folds are looked for
          along all four. The volume integration gives."""
        corner = V(0, 0, 30)
        leg = V(math.sin(math.radians(30)), 0, math.cos(math.radians(30)))
        points = [
            corner + leg * (0.5 * i) + V(0, 2 * math.sin(i / 6), 0) * (i / 120) for i in range(121)
        ]
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=leg)
        spine = models.feature(
            self.doc, "Path", Part.Wire([Part.makeLine(V(0, 0, 0), corner), curve.toShape()])
        )
        pipe, seconds = self.timedPipe(spine, Transition="Transformed", Refine=False)
        self.assertValidSolid(pipe)
        self.assertLess(seconds, 10)

        self.renew()
        points = [
            V(8 * math.sin(4 * math.pi * t), 4 * math.sin(2.6 * math.pi * t), 60 * t)
            for t in (i / 24 for i in range(25))
        ]
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=V(0, 0, 1))
        first, last = curve.FirstParameter, curve.LastParameter
        cuts = [first + (last - first) * k / 4 for k in range(5)]
        spine = models.feature(
            self.doc, "Path", Part.Wire([curve.toShape(a, b) for a, b in zip(cuts, cuts[1:])])
        )
        profile = self.profile(models.rectangle(-1, -1, 1, 1))
        pipe, seconds = self.timedPipe(spine, profile, Transition="Transformed", Refine=False)
        self.assertValidSolid(pipe)
        # SC7's readout (ops#640): C++ meshes at deflection 0.01 and 0.005 read 217.185 and 217.181;
        # OCCT's default integration read 218.489 (0.6 % over)
        self.assertAlmostEqual(pipe.Shape.Volume, 217.213, 3)
        self.assertLess(seconds, 10)

    def arcAfterACorner(self, degrees, tilt, radius, arc):
        """Up 30 along Z, a corner of `degrees` towards +X, then an arc of `radius` turning `arc`
        degrees further, in a plane tilted `tilt` degrees about the second leg (0: the corner's
        plane)."""
        corner = V(0, 0, 30)
        leg = V(math.sin(math.radians(degrees)), 0, math.cos(math.radians(degrees)))
        towards = App.Rotation(leg, tilt).multVec(V(0, 1, 0)).cross(leg).normalize()
        centre = corner + towards * radius

        def at(angle):
            angle = math.radians(angle)
            return centre + (towards * -math.cos(angle) + leg * math.sin(angle)) * radius

        edges = [Part.makeLine(V(0, 0, 0), corner), Part.Arc(at(0), at(arc / 2), at(arc)).toShape()]
        return models.feature(self.doc, "Path", Part.Wire(edges))

    def testBinormalModeFoldsAlongArcs(self):
        """In Binormal mode the profile turns about an arc's axis only when that is the binormal,
        so the arc's exact test doesn't hold; the sampled motion decides. A square, a 60 degree
        corner, then an arc of radius 10 turning 60 degrees in a plane tilted 45 degrees,
        binormal (0.6, 1, 0): the section folds within the arc, and the pipe fails. A 30 degree
        corner and an arc of radius 3 turning 20 degrees in that plane, binormal +Y: no fold,
        valid, as integration gives it (494.365). Round 3 accepted the first (539.40,
        self-intersecting, silently) and refused the second."""
        binormal = V(0.6, 1, 0).normalize()
        spine = self.arcAfterACorner(60, 45, 10, 60)
        pipe = self.pipe(
            spine, Transition="Transformed", Mode="Binormal", Binormal=binormal, Refine=False
        )
        self.assertFails(pipe, "folds", "arc from (0, 0, 30)", "Right corner")

        self.renew()
        spine = self.arcAfterACorner(30, 45, 3, 20)
        pipe = self.pipe(
            spine, Transition="Transformed", Mode="Binormal", Binormal=V(0, 1, 0), Refine=False
        )
        self.assertValidSolid(pipe)
        pipe.Shape.check(True)
        self.assertAlmostEqual(pipe.Shape.Volume, 494.365, 2)

    def assertFoldWarns(self, pipe, *phrases):
        """Valid, with the warning of a small fold."""
        self.assertValidSolid(pipe)
        self.assertIn("Warning", pipe.State)
        for phrase in ("folds the profile slightly", "may cross itself") + phrases:
            self.assertIn(phrase, pipe.getStatusString())

    def testSmallFoldPasses(self):
        """A circle of radius 2, a 60 degree corner, then an arc of radius 3 turning 20 degrees in
        a plane tilted 45 degrees: the section reaches 0.08 mm past the line where it turns back,
        a sliver (about 1e-3 mm^3). Valid, as integration gives it (383.571), with a warning
        naming the fold. The same with a 70 degree corner and radius 4 (0.17 mm of the circle's
        4 mm). The fold's measure alone decides, the same on every platform: round 4 left such
        folds to the boolean check, which passed the first on Windows and refused it on macOS,
        and refused the second on Windows; round 3 refused the first."""
        for degrees, radius, volume in ((60, 3, 383.571), (70, 4, None)):
            with self.subTest(degrees=degrees):
                self.renew()
                spine = self.arcAfterACorner(degrees, 45, radius, 20)
                profile = self.profile([models.circle(0, 0, 2)])
                pipe = self.pipe(spine, profile, Transition="Transformed", Refine=False)
                self.assertFoldWarns(pipe, "arc from (0, 0, 30)", "Right corner")
                if volume:
                    self.assertAlmostEqual(pipe.Shape.Volume, volume, 2)

    def kinkedSpine(self, degrees, radius, bend):
        """Up 30 along Z, a corner of `degrees` towards +X, then one B-spline through nine points:
        20 mm on, a bend of `bend` degrees further (towards +X) over the length of an arc of
        `radius`, and 20 mm on. The bend is short beside the B-spline's few pieces."""
        corner = V(0, 0, 30)
        start = math.radians(degrees)
        leg = V(math.sin(start), 0, math.cos(start))
        towards = V(math.cos(start), 0, -math.sin(start))
        points = [corner, corner + leg * 10, corner + leg * 20]
        length = radius * math.radians(bend) / 4
        for i in range(1, 5):
            angle = math.radians(bend * (i - 0.5) / 4)
            points.append(points[-1] + (leg * math.cos(angle) + towards * math.sin(angle)) * length)
        end = leg * math.cos(math.radians(bend)) + towards * math.sin(math.radians(bend))
        points += [points[-1] + end * 10, points[-1] + end * 20]
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=leg, FinalTangent=end)
        return models.feature(
            self.doc, "Path", Part.Wire([Part.makeLine(V(0, 0, 0), corner), curve.toShape()])
        )

    def testShortBendInACurveFolds(self):
        """A circle of radius 2, a 60 degree corner, then a B-spline with a bend of 10 degrees over
        0.52 mm (radius 3) inside it: the tilted section folds there, by 0.8 mm (as the same bend
        as an arc of radius 3 does). Round 4 sampled the B-spline 32 times, 1.4 mm apart, missed
        the bend and accepted the pipe (629.588). The samples are now subdivided where the section
        turns fast enough to fold. Without the corner the section stays square to the bend, which
        is wider than the profile: valid, without a warning."""
        profile = self.profile([models.circle(0, 0, 2)])
        pipe = self.pipe(self.kinkedSpine(60, 3, 10), profile, Transition="Transformed")
        self.assertFails(pipe, "folds", "along the curve from (0, 0, 30)", "Right corner")

        self.renew()
        profile = self.profile([models.circle(0, 0, 2)])
        pipe = self.pipe(self.kinkedSpine(0, 3, 10), profile, Transition="Transformed")
        self.assertValidSolid(pipe)
        self.assertNotIn("Warning", pipe.State)

    def wavySpine(self, waves, bend=True):
        """Up 30 along Z, a 60 degree corner towards +X, then one B-spline: `waves` waves of
        amplitude 1.5 and length 20 towards +X (a point every 1 mm), 20 mm straight on, a bend of
        10 degrees over the length of an arc of radius 3 (unless not `bend`), and 20 mm on. The
        waves bend the curve everywhere, but no tighter than radius 6.1; the bend, interpolated,
        to radius 2.4."""
        corner = V(0, 0, 30)
        leg = V(math.sin(math.radians(60)), 0, math.cos(math.radians(60)))
        towards = V(math.cos(math.radians(60)), 0, -math.sin(math.radians(60)))
        k = 2 * math.pi / 20
        points = [
            corner + leg * x + towards * (1.5 * (1 - math.cos(k * x)))
            for x in range(20 * waves + 1)
        ]
        on = leg + towards * (1.5 * k * math.sin(k * 20 * waves))
        on.normalize()
        side = towards - on * towards.dot(on)
        side.normalize()
        last = points[-1]
        points += [last + on * x for x in range(2, 21, 2)]
        turn = 10 if bend else 0
        length = 3 * math.radians(10) / 4
        for i in range(1, 5 if bend else 1):
            angle = math.radians(turn * (i - 0.5) / 4)
            points.append(points[-1] + (on * math.cos(angle) + side * math.sin(angle)) * length)
        end = on * math.cos(math.radians(turn)) + side * math.sin(math.radians(turn))
        last = points[-1]
        points += [last + end * x for x in range(2, 21, 2)]
        curve = Part.BSplineCurve()
        curve.interpolate(points)  # given end tangents, it overshoots into a cusp at the end
        return models.feature(
            self.doc, "Path", Part.Wire([Part.makeLine(V(0, 0, 0), corner), curve.toShape()])
        )

    def testShortBendAfterALongCurveFolds(self):
        """A circle of radius 2, a 60 degree corner, then a B-spline of 25 waves (567 mm), and at
        its end a bend of 10 degrees over 0.52 mm: the tilted section folds at the bend by about
        0.74 mm (19 % of it, by an independent check). Round 5 subdivided the samples
        in their order along the curve, up to 2048 places: the waves used them all, the bend was
        never looked at closely, and the pipe was accepted silently (4604.24). The most
        fold-prone stretches are now looked at first, and a curve the budget can't cover warns."""
        profile = self.profile([models.circle(0, 0, 2)])
        pipe = self.pipe(self.wavySpine(25), profile, Transition="Transformed", Refine=False)
        self.assertFails(pipe, "folds", "along the curve from (0, 0, 30)", "Right corner")

    def testLongCurveWithANegativeVolumeAccepted(self):
        """A circle of radius 2, a 60 degree corner, then a B-spline of 50 waves (about 1020 spans,
        1093 mm), bending no tighter than radius 6.1: no fold, a correct solid. OCCT's default
        volume integration (BRepGProp::VolumeProperties, Shape.Volume) gets faces with that many
        curved spans badly wrong, here negative (ops#414): round 6 first refused the pipe as an
        invalid solid, since the result gate took a negative volume for an inside-out solid. The
        gate now tells inside-out solids by classifying a point at infinity."""
        profile = self.profile([models.circle(0, 0, 2)])
        spine = self.wavySpine(50, bend=False)
        pipe = self.pipe(spine, profile, Transition="Transformed", Refine=False)
        self.assertValidSolid(pipe)
        curve = spine.Shape.Edges[1].Curve
        middle = curve.value((curve.FirstParameter + curve.LastParameter) / 2)
        self.assertTrue(pipe.Shape.isInside(middle, 1e-6, True))
        self.assertFalse(pipe.Shape.isInside(middle + V(0, 3, 0), 1e-6, True))

    def sBendSpine(self, degrees, bend, length):
        """Up 30 along Z, a corner of `degrees` towards +X, then one B-spline through 15 points:
        20 mm on, an S-bend over `length` (through 8 points, turning up to `bend` degrees towards
        +X and back), and 20 mm on, in the direction it had. Its net turn is nothing."""
        corner = V(0, 0, 30)
        start = math.radians(degrees)
        leg = V(math.sin(start), 0, math.cos(start))
        towards = V(math.cos(start), 0, -math.sin(start))
        points = [corner, corner + leg * 10, corner + leg * 20]
        for i in range(1, 9):
            step = i - 0.5 if i <= 4 else 8.5 - i
            angle = math.radians(bend * step / 4)
            along = leg * math.cos(angle) + towards * math.sin(angle)
            points.append(points[-1] + along * (length / 8))
        last = points[-1]
        points += [last + leg * 10, last + leg * 20]
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=leg, FinalTangent=leg)
        return models.feature(
            self.doc, "Path", Part.Wire([Part.makeLine(V(0, 0, 0), corner), curve.toShape()])
        )

    def testShortSBendFolds(self):
        """A circle of radius 2, a 75 degree corner, then a B-spline with a short S-bend inside it
        (up to 0.5 degrees over 0.05 mm, tightest radius 2.3; 1 degree over 0.07 mm, 1.6; 5 degrees
        over 0.05 mm, 0.23): the section, tilted 75 degrees, folds there wherever the curve bends
        tighter than about 7.7 (a fold of a third to a half of the section by an independent
        check). Round 5 looked at the curvature 16 times between two samples and at the turn
        between them, which is nothing: the S-bend fell between, and the pipes were accepted
        silently. A circle of radius 0.5 along the gentlest S-bend would need a bend tighter than
        1.9 to fold: valid and exact, without a warning of its own. Where OCCT's sweep would crash
        along an S-bend (testCurveWhereOCCTWouldCrashFails: macOS's numbers at 1 degree over 0.07
        mm), the pipe fails saying so before any sweep, and the fold isn't looked for."""
        for bend, length in ((0.5, 0.05), (1, 0.07), (5, 0.05)):
            with self.subTest(bend=bend, length=length):
                self.renew()
                profile = self.profile([models.circle(0, 0, 2)])
                spine = self.sBendSpine(75, bend, length)
                pipe = self.pipe(spine, profile, Transition="Transformed", Refine=False)
                if not self.wouldCrash(pipe):
                    phrases = ("folds", "along the curve from (0, 0, 30)", "Right corner")
                    self.assertFails(pipe, *phrases)

        self.renew()
        profile = self.profile([models.circle(0, 0, 0.5)])
        spine = self.sBendSpine(75, 0.5, 0.05)
        pipe = self.pipe(spine, profile, Transition="Transformed", Refine=False)
        if not self.wouldCrash(pipe):
            self.assertValidSolid(pipe)
            # The section keeps its 75-degree tilt along the B-spline: there its area normal to the
            # spine is cos(75) of the circle's. At OCCT's default caps the pipe was 20 % larger,
            # silently; at fork PR 373's (ops#448) it is exact, but OCCT still puts 2 mm on the end
            # cap's vertex, so the pipe may warn that it is loose, and of nothing else (ops#415)
            area = math.pi * 0.5**2
            expected = sum(
                edge.Length * area * (1 if i == 0 else math.cos(math.radians(75)))
                for i, edge in enumerate(spine.Shape.Edges)
            )
            self.assertAlmostEqual(pipe.Shape.Volume, expected, delta=0.01)
            if "Warning" in pipe.State:
                loose = r"Warning: The pipe's result has a tolerance of \S+ mm: its surface may be "
                loose += r"off the swept profile by up to that much"
                self.assertRegex(pipe.getStatusString(), f"^{loose}$")

    def wouldCrash(self, pipe):
        """Whether the pipe failed as OCCT's sweep would crash along its spine (ops#413), which
        depends on the platform's numbers: then the message names the place and the mode."""
        text = pipe.getStatusString()
        if "would crash" not in text:
            return False
        advice = "Smooth the curve there, split it into shorter edges, "
        self.assertFails(pipe, "OCCT's sweep would crash at (", advice, "('Fixed' isn't affected)")
        self.assertIn(f"'{pipe.Mode}' mode", text)
        return True

    def sBendAlongZ(self, bend, length):
        """A B-spline up the Z axis through 15 points: 20 mm, an S-bend over `length` (through 8
        points, turning up to `bend` degrees towards +X and back), and 20 mm more."""
        points = [V(0, 0, 0), V(0, 0, 10), V(0, 0, 20)]
        for i in range(1, 9):
            step = i - 0.5 if i <= 4 else 8.5 - i
            angle = math.radians(bend * step / 4)
            points.append(points[-1] + V(math.sin(angle), 0, math.cos(angle)) * (length / 8))
        points += [points[-1] + V(0, 0, 10), points[-1] + V(0, 0, 20)]
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=V(0, 0, 1), FinalTangent=V(0, 0, 1))
        return models.feature(self.doc, "Path", Part.Wire([curve.toShape()]))

    def testCurveWhereOCCTWouldCrashFails(self):
        """A circle of radius 2 along a B-spline with a short S-bend (sBendAlongZ), in Standard,
        Frenet and Binormal mode. Each mode's law uses OCCT's Frenet law, which, evaluated at a
        point where the curve doesn't bend, evaluates itself a little further on: at the middle of
        such an S-bend by a step too small to change the parameter, so it calls itself until the
        stack overflows (ops#413). OCCT finds that point on some of these curves and not on others,
        by the last bits of the numbers (on Windows: 13 of the 16 S-bends below in Standard mode,
        and 1 degree over 0.07 mm and 5 degrees over 0.05 mm in every mode; on macOS, 1 degree
        over 0.07 mm after testShortSBendFolds' corner too). Where it does, the pipe fails before
        any sweep, naming the place and the mode, instead of crashing FreeCAD (round 6 crashed on
        these on Windows, and on macOS in testShortSBendFolds); where it doesn't, OCCT sweeps it
        without crashing. Auxiliary mode without curvilinear equivalence (an auxiliary spine 5 mm
        to the side) holds the same law of the spine: on Windows it crashed FreeCAD on those two
        S-bends (round 7's verification), and fails the same way now, advising curvilinear
        equivalence."""
        refused = []
        everyMode = ((1, 0.07), (5, 0.05))
        for bend in (0.5, 1, 2, 5):
            for length in (0.05, 0.07, 0.105, 0.2):
                modes = ("Standard", "Frenet", "Binormal", "Auxiliary")
                for mode in modes if (bend, length) in everyMode else ("Standard",):
                    with self.subTest(bend=bend, length=length, mode=mode):
                        self.renew()
                        profile = self.profile([models.circle(0, 0, 2)])
                        spine = self.sBendAlongZ(bend, length)
                        auxiliary = {}
                        if mode == "Auxiliary":
                            aside = spine.Shape.copy()
                            aside.translate(V(5, 0, 0))
                            auxiliary = {
                                "AuxiliarySpine": (models.feature(self.doc, "Aside", aside), []),
                                "AuxiliaryCurvilinear": False,
                            }
                        pipe = self.pipe(
                            spine,
                            profile,
                            Mode=mode,
                            Binormal=V(0, 1, 0),
                            Refine=False,
                            **auxiliary,
                        )
                        if self.wouldCrash(pipe):
                            text = pipe.getStatusString()
                            if mode == "Auxiliary":
                                self.assertIn("without curvilinear equivalence", text)
                                self.assertIn("turn on 'Curvilinear equivalence'", text)
                            # At the S-bend's middle, where it turns back
                            place = re.search(r"crash at \(([^)]*)\)", text)[1]
                            x, y, z = (float(value) for value in place.split(","))
                            self.assertLess(abs(x), length)
                            self.assertEqual(y, 0)
                            self.assertAlmostEqual(z, 20 + length / 2, delta=length / 10)
                            refused.append((bend, length, mode))
        self.assertTrue(refused)

    def testFrenetFoldAdvisesAnotherMode(self):
        """Up 30, a 30 degree corner, then a B-spline waving ever wider to the side: Frenet mode
        turns the tilted square over at each place where the curve's bend reverses (60 degrees
        between two of the sweep's places 0.03 mm apart), and the pipe fails as a fold. The advice
        is another mode: a transition change was advised before, and "Round corner" crashes OCCT
        along such curves after a corner (round 7's verification)."""
        corner = V(0, 0, 30)
        leg = V(math.sin(math.radians(30)), 0, math.cos(math.radians(30)))
        points = [
            corner + leg * (0.5 * i) + V(0, 2 * math.sin(i / 6) * i / 120, 0) for i in range(121)
        ]
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=leg)
        spine = models.feature(
            self.doc, "Path", Part.Wire([Part.makeLine(V(0, 0, 0), corner), curve.toShape()])
        )
        pipe = self.pipe(spine, Transition="Transformed", Mode="Frenet", Refine=False)
        self.assertFails(pipe, "'Frenet' mode folds", "Use 'Standard' or 'Binormal' mode")
        self.assertNotIn("corner'", pipe.getStatusString())

    def testBudgetRunsOutWarns(self):
        """A circle of radius 2, a 60 degree corner, then a B-spline of 100 waves (about 2000
        mm, no tighter than radius 6.1, wavySpine without its bend): more stretches where the
        tilted section could fold than the budget of places covers. The most fold-prone ones are
        looked at first, and none folds: a valid solid, with a warning that counts the stretches
        left unchecked (round 7's verification: 297)."""
        profile = self.profile([models.circle(0, 0, 2)])
        spine = self.wavySpine(100, bend=False)
        pipe = self.pipe(spine, profile, Transition="Transformed", Refine=False)
        self.assertValidSolid(pipe)
        self.assertIn("Warning", pipe.State)
        text = pipe.getStatusString()
        self.assertIn("bends in too many places to check them all for folds", text)
        self.assertRegex(text, r"\d+ stretches where 'Transformed' could fold")

    def testProfileBeyondTheBendsCentre(self):
        """A square of side 2 centred 10 from the spine's start, along a quarter arc of radius 5
        that bends towards it: beyond the arc's centre, the profile moves backwards as the frame
        turns. The pipe's caps tell its orientation (round 8, ops#396) by how the section moves,
        not by the spine's tangent alone, which faces the other way: a valid solid, 4 * 5 * pi / 2
        by Pappus."""
        arc = Part.Arc(V(0, 0, 0), V(5 - 5 * math.sqrt(0.5), 0, 5 * math.sqrt(0.5)), V(5, 0, 5))
        spine = models.feature(self.doc, "Path", Part.Wire([arc.toShape()]))
        pipe = self.pipe(spine, self.profile(models.rectangle(9, -1, 11, 1)))
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, 10 * math.pi, 3)

    def testManySmallCornersAddUp(self):
        """A circle of radius 2, up 10, then 775 corners of 0.0009 rad 0.05 mm apart (40 degrees in
        all), then a B-spline bending 40 degrees more over 1.54 mm: "Transformed" keeps the
        section's orientation at every corner, so it is tilted 40 degrees to the bend and folds
        (0.67 mm), as after one corner of 40 degrees. Round 4 counted the section as tilted only
        after a corner over 1e-3 rad, didn't look for folds and accepted it (588.80)."""
        points = [V(0, 0, 0), V(0, 0, 10)]
        angle = 0
        for _ in range(775):
            angle += 0.0009
            points.append(points[-1] + V(math.sin(angle), 0, math.cos(angle)) * 0.05)
        leg = V(math.sin(angle), 0, math.cos(angle))
        towards = V(math.cos(angle), 0, -math.sin(angle))
        bend = [points[-1]]
        step = 2.2 * math.radians(40) / 8
        for i in range(1, 9):
            turn = math.radians(40 * (i - 0.5) / 8)
            bend.append(bend[-1] + (leg * math.cos(turn) + towards * math.sin(turn)) * step)
        end = leg * math.cos(math.radians(40)) + towards * math.sin(math.radians(40))
        curve = Part.BSplineCurve()
        curve.interpolate(bend, InitialTangent=leg, FinalTangent=end)
        spine = models.feature(
            self.doc, "Path", Part.Wire(Part.makePolygon(points).Edges + [curve.toShape()])
        )
        pipe = self.pipe(spine, self.profile([models.circle(0, 0, 2)]), Transition="Transformed")
        self.assertFails(pipe, "folds", "along the curve from", "Right corner")

    def testBinormalArcFoldsAtItsEnd(self):
        """Binormal mode, binormal (-0.5, 1, 0.3), a square, a 60 degree corner, then an arc of
        radius 3 turning 60 degrees in a plane tilted 90 degrees: the section folds a little
        (about 0.02 mm) near the arc's end. Round 4's 32 samples missed it, and the pipe passed
        silently, though it crosses itself; now it warns."""
        spine = self.arcAfterACorner(60, 90, 3, 60)
        pipe = self.pipe(
            spine,
            Transition="Transformed",
            Mode="Binormal",
            Binormal=V(-0.5, 1, 0.3),
            Refine=False,
        )
        self.assertFoldWarns(pipe, "arc from (0, 0, 30)")

    def testHintsNameTheCorner(self):
        """The hint of an invalid result names the sharpest corner's angle, not "nearly 90" or
        "nearly back on itself" when it isn't. A square, a 50 degree corner, then an arc of radius
        4 turning 20 degrees in a plane tilted 45 degrees: "Transformed" leaves an invalid solid.
        A 30 degree corner, then a waving B-spline, under "Right corner": OCCT gave no solid, and
        the mitre at a kink beside a curve (ops#1098) refuses its trim.
        Round 4 said "a corner of nearly 90 degrees" and "a corner that turns nearly back on
        itself"."""
        pipe = self.pipe(self.arcAfterACorner(50, 45, 4, 20), Transition="Transformed")
        self.assertFails(pipe, "isn't a valid solid", "(0, 0, 30)", "Right corner")
        self.assertNotIn("nearly 90", pipe.getStatusString())

        self.renew()
        corner = V(0, 0, 30)
        leg = V(math.sin(math.radians(30)), 0, math.cos(math.radians(30)))
        points = [
            corner + leg * (0.5 * i) + V(0, 2 * math.sin(i / 6), 0) * (i / 120) for i in range(121)
        ]
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=leg)
        spine = models.feature(
            self.doc, "Path", Part.Wire([Part.makeLine(V(0, 0, 0), corner), curve.toShape()])
        )
        pipe = self.pipe(spine, Transition="Right corner", Refine=False)
        self.assertFails(pipe, "can't join the sweep", "30 degrees", "(0, 0, 30)", "'Transformed'")
        self.assertNotIn("back on itself", pipe.getStatusString())

    def testSeparateWiresPast90Degrees(self):
        """Two squares side by side (x -5..-1 and 1..5) along an L at 120 degrees: the union of
        both squares' extrusions. Round 3 made each piece of the union one solid of both
        squares' shells, which isn't valid, and failed with a fold's message."""
        points = self.lPoints(120)
        profile = self.profile(models.rectangle(-5, -2, -1, 2) + models.rectangle(1, -2, 5, 2))
        pipe = self.transformed(points, profile=profile)
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertTrue(pipe.Shape.isValid())
        pipe.Shape.check(True)
        faces = [
            Part.Face(Part.makePolygon([V(x, y, 0) for x, y in corners]))
            for corners in (
                [(-5, -2), (-1, -2), (-1, 2), (-5, 2), (-5, -2)],
                [(1, -2), (5, -2), (5, 2), (1, 2), (1, -2)],
            )
        ]
        self.assertSameShape(pipe.Shape, extrusions(self.inSpace(points), Part.makeCompound(faces)))

    def testFixedModePast90DegreesFails(self):
        """"Fixed" mode along an L at 120 degrees: the profile keeps its orientation, and the
        second leg runs back through the first. The one sweep is a solid that BRepCheck passes,
        of volume 320 where the legs' extrusions have 621.5, with nothing in common with them.
        The pipe fails, naming the corner, with Refine on or off. Round 5 failed it only with
        Refine on, where refine left an invalid solid; since ops#389 refine keeps the unrefined
        shape then, and the pipe was Up-to-date. At 60 degrees: the legs' extrusions."""
        for transition in ("Right corner", "Transformed"):
            for refine in (False, True):
                with self.subTest(transition=transition, refine=refine):
                    self.renew()
                    spine = self.spine(self.lPoints(120))
                    pipe = self.pipe(spine, Mode="Fixed", Transition=transition, Refine=refine)
                    phrases = ("'Fixed' mode", "at (0, 0, 30)", "run back", "'Standard'")
                    self.assertFails(pipe, *phrases)

        self.renew()
        points = self.lPoints(60)
        pipe = self.pipe(self.spine(points), Mode="Fixed", Refine=False)
        self.assertValidSolid(pipe)
        self.assertSameShape(pipe.Shape, extrusions(self.inSpace(points)))

    def testUnionThatCannotFuseFails(self):
        """A circle, a 120 degree corner, then an arc of radius 10 turning 30 more: the pieces
        are valid, but OCCT can't fuse a round piece along an arc with the first. The pipe fails
        with the advice to use "Right corner", not "Null shape". If a later OCCT fuses it, the
        union must be one valid solid."""
        spine, _ = self.curvedSpine(120, 30)
        pipe = self.pipe(spine, self.profile([models.circle(0, 0, 2)]), Transition="Transformed")
        if pipe.isValid():
            self.assertValidSolid(pipe)
        else:
            self.assertFails(pipe, "can't be fused", "Right corner")
            self.assertNotIn("Null shape", pipe.getStatusString())


def bendPoints(first, second, towards=False, *more, leg=30.0):
    """In an XZ sketch: up `leg` from the square at z = 0, then 20 turned `first` degrees from +Z
    towards +X, then 20 turned `second` degrees more (and 20 more per turn in `more`); drawn
    towards the profile if `towards`."""
    points = [(0.0, 0.0), (0.0, leg)]
    heading = 0.0
    for turn in (first, second) + more:
        heading += turn
        x, z = points[-1]
        a = math.radians(heading)
        points.append((x + 20 * math.sin(a), z + 20 * math.cos(a)))
    return points[::-1] if towards else points


def near(at, radius):
    """Whether a point lies within `radius` of `at`."""
    return lambda p: (p - at).Length < radius


def inSquareAt(at):
    """Whether a point lies in the square's copy at the spine vertex `at` ("Transformed" only
    translates the profile)."""
    return lambda p: abs(p.z - at.z) < 1e-6 and abs(p.x - at.x) < 2 + 1e-6 and abs(p.y) < 2 + 1e-6


class TestJointsWhenABendStraightens(unittest.TestCase):
    """A refined "Transformed" pipe along a U (ops#446): the joint edges and vertices at a bend
    are named after the side faces they lie on (UPP). When the bend is made straight, refine
    merges the two legs' faces into one that keeps both names, and the joint is gone. The other
    bend's joint shares one of those faces, and its sources: tier 1 took it, 20 mm away and
    silently. Each reference at the straightened bend now goes missing, warns, or stays where it
    was, and is in its place again once the bend is turned back. The same with the pipe
    unrefined and a refined feature after it (Fillet, SubShapeBinder)."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestPipeBends")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.InternNames = False
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def setPath(self, path, points):
        """The spine edited to run through `points` as a user would: its lines' ends moved (their
        geometry ids kept, as a drag does), or a line deleted or added at either end. A Pipe's
        legs are named from the lines' ids (ops#415): drawn again, every leg would be renamed."""
        geometry = path.Geometry
        old = [(g.StartPoint.x, g.StartPoint.y) for g in geometry[:1]]
        old += [(g.EndPoint.x, g.EndPoint.y) for g in geometry]

        def same(a, b):
            return len(a) == len(b) and all(math.dist(p, q) < 1e-9 for p, q in zip(a, b))

        if len(points) == len(old):
            models.setLines(path, {i: (p, q) for i, (p, q) in enumerate(zip(points, points[1:]))})
        elif same(points, old[:-1]):
            path.delGeometry(len(geometry) - 1)
        elif same(points, old[1:]):
            path.delGeometry(0)
        elif same(points[:-1], old):
            path.addGeometry(models.polyline(points[-2:]))
        elif same(points[1:], old):
            path.addGeometry(models.polyline(points[:2]))
        else:
            self.fail(f"not an edit of one line: {old} -> {points}")
        self.doc.recompute()

    def pipe(self, points, refine, transition="Transformed", circular=False):
        """A pipe of the square, or of a circle of radius 2 if `circular`, along the points"""
        geometry = [models.circle(0, 0, 2)] if circular else models.rectangle(-2, -2, 2, 2)
        profile = models.sketch(self.doc, "Profile", geometry, self.body)
        path = models.sketch(self.doc, "Path", models.polyline(points), self.body, placement=XZ)
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (path, [])
        pipe.Transition = transition
        pipe.Refine = refine
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        return path, pipe

    def pointsOn(self, target, at, where=None, kinds=("Edge", "Vertex")):
        """A datum point on each edge and vertex of `target` lying wholly in the square at `at`,
        or where `where` holds"""
        points = []
        for kind in kinds:
            for element in elementsWhere(target.Shape, kind, where or inSquareAt(at)):
                point = self.body.newObject("PartDesign::Point", "On" + element)
                point.AttachmentSupport = [(target, element)]
                point.MapMode = "Vertex" if kind == "Vertex" else "CenterOfMass"
                points.append(point)
        self.doc.recompute()
        self.assertEqual([p.Name for p in points if not p.isValid()], [])
        return points

    def assertGoneOrLoud(self, points, before, report):
        """Each point is invalid, warned, or at its place in `before` (where it was, unless the
        pipe moved it): none is elsewhere silently. With `report` False only the places count: a SubShapeBinder updates twice and its report is empty
        afterwards (ops#449)."""
        for point in points:
            if not point.isValid():
                continue
            levels = [e.get("warning_level") for e in App.getReferenceReport(point)]
            if report and "normal" in levels:
                continue
            moved = (point.Placement.Base - before[point.Name]).Length
            self.assertLess(moved, 1e-6, (point.Name, point.AttachmentSupport, levels))

    def assertBackInPlace(self, points, before):
        for point in points:
            self.assertTrue(point.isValid(), (point.Name, point.getStatusString()))
            moved = (point.Placement.Base - before[point.Name]).Length
            self.assertLess(moved, 1e-6, (point.Name, point.AttachmentSupport))

    def straighten(self, downstream=None):
        """For each bend and spine direction: the U at 40 and 20 degrees, the points on that
        bend's joint (on the pipe, or on the refined feature after an unrefined pipe), the bend
        made straight, then turned back."""
        for bend, straight in ((1, (0, 20)), (2, (40, 0))):
            for towards in (False, True):
                with self.subTest(bend=bend, towards=towards):
                    self.tearDown()
                    self.setUp()
                    points = bendPoints(40, 20, towards)
                    path, pipe = self.pipe(points, refine=downstream is None)
                    target = pipe
                    if downstream == "Fillet":
                        # the start cap's y = +2 edge, away from both bends
                        (edge,) = elementsWhere(
                            pipe.Shape, "Edge", lambda p: abs(p.z) < 1e-6 and abs(p.y - 2) < 1e-6
                        )
                        target = self.body.newObject("PartDesign::Fillet", "Fillet")
                        target.Base = (pipe, [edge])
                        target.Radius = 0.5
                        target.Refine = True
                    elif downstream == "Binder":
                        target = self.body.newObject("PartDesign::SubShapeBinder", "Binder")
                        target.Support = [(pipe, "")]
                        target.Refine = True
                    self.doc.recompute()
                    x, z = (points[::-1] if towards else points)[bend]
                    joint = self.pointsOn(target, V(x, 0, z))
                    # refined: the y = +-2 sides are one face each, so the joint is the two
                    # edges at x = +-2 and the four vertices
                    self.assertEqual(len(joint), 6, [p.Name for p in joint])
                    before = {p.Name: V(p.Placement.Base) for p in joint}
                    self.setPath(path, bendPoints(*straight, towards))
                    self.assertGoneOrLoud(joint, before, report=downstream != "Binder")
                    self.setPath(path, points)
                    self.assertBackInPlace(joint, before)

    def testJointOfARefinedPipe(self):
        self.straighten()

    def testJointOfARefinedFilletAfterThePipe(self):
        self.straighten("Fillet")

    def testJointOfARefinedBinderOfThePipe(self):
        self.straighten("Binder")

    def holeAcrossTheJoint(self, redraw=False):
        """For each bend and spine direction: the refined pipe along the U and a refined Pocket
        (through all, midplane) of a circle of radius 0.5 centred on that bend's joint edges
        (ops#454), the points on the Pocket's edges and vertices at the joint; the bend made
        straight, then turned back. With `redraw`, the hole's circle is deleted and drawn again
        at the same place instead."""
        for bend, straight in ((1, (0, 20)), (2, (40, 0))):
            for towards in (False, True):
                with self.subTest(bend=bend, towards=towards):
                    self.tearDown()
                    self.setUp()
                    points = bendPoints(40, 20, towards)
                    path, pipe = self.pipe(points, refine=True)
                    x, z = (points[::-1] if towards else points)[bend]
                    # sketch x -> world y, sketch y -> world z, the sketch plane at world x = x
                    hole = models.sketch(
                        self.doc,
                        "Hole",
                        models.circle(0, z, 0.5),
                        self.body,
                        placement=App.Placement(V(x, 0, 0), App.Rotation(V(1, 1, 1), 120)),
                    )
                    pocket = self.body.newObject("PartDesign::Pocket", "Pocket")
                    pocket.Profile = hole
                    pocket.Type = 1  # through all
                    pocket.Midplane = True
                    pocket.Refine = True
                    self.doc.recompute()
                    self.assertTrue(pocket.isValid(), pocket.getStatusString())
                    joint = self.pointsOn(pocket, V(x, 0, z))
                    # the joint edges' four pieces beside the hole and the hole's seam; the
                    # four corners, and the hole's and the seam's vertices on the joint edges
                    self.assertEqual(len(joint), 13, [p.Name for p in joint])
                    before = {p.Name: V(p.Placement.Base) for p in joint}
                    if redraw:
                        hole.deleteAllGeometry()
                        hole.addGeometry(models.circle(0, z, 0.5), False)
                        self.doc.recompute()
                        self.assertBackInPlace(joint, before)
                        continue
                    self.setPath(path, bendPoints(*straight, towards))
                    self.assertGoneOrLoud(joint, before, report=True)
                    self.setPath(path, points)
                    self.assertBackInPlace(joint, before)

    def testHoleAcrossTheJointOfARefinedPipe(self):
        """The hole's vertices on a joint edge are named after the joint edge (a GEN section
        linking its UPP name). When the bend is made straight the joint is gone, and the seam
        vertex on the merged face shares most of their ancestry: tier 1 took it, 1 mm away and
        silently. Now they go missing or warn."""
        self.holeAcrossTheJoint()

    def testHoleAcrossTheJointStaysWhenItsCircleIsRedrawn(self):
        """The control: the hole's circle drawn again renames the cylinder and its seam, but the
        joint is there. Every point stays valid and in place."""
        self.holeAcrossTheJoint(redraw=True)

    def holeVerticesOnTheJoint(self, above, edit, strict, longLeg=False):
        """The refined pipe along the U (its last leg 200 long if `longLeg`, a part past the size
        where d_max is 1 mm) and a refined Pocket (through all, midplane) of a circle of radius
        0.5 centred `above` the first bend's joint edges (ops#468); points on the hole's vertices
        on those edges (two per side, the seam's among them when it lies on the joint); then
        `edit`: ("leg", length) makes the first leg `length` long, ("turn", degrees) turns the
        spine about Y, ("hole", degrees) turns the hole's sketch about the X axis through its
        centre (the circle stays where it is, its seam moves). A point whose old place `strict`
        holds for must keep its name: valid, with no report entry, on its own crossing (a vertex
        of the hole's circle on its side of the pipe and of the hole, the sign of y, not the
        seam's). Any other must be invalid, warned, or on a vertex of the hole's circle on its
        sides: never on the other crossing silently."""

        def spine(leg):
            points = bendPoints(40, 20, leg=leg)
            if longLeg:
                (x0, z0), (x1, z1) = points[-2:]
                points[-1] = (x0 + (x1 - x0) * 10, z0 + (z1 - z0) * 10)
            return points

        path, pipe = self.pipe(spine(30.0), refine=True)
        centre = 30 + above
        hole = models.sketch(
            self.doc,
            "Hole",
            models.circle(0, centre, 0.5),
            self.body,
            placement=App.Placement(V(0, 0, 0), App.Rotation(V(1, 1, 1), 120)),
        )
        pocket = self.body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = hole
        pocket.Type = 1  # through all
        pocket.Midplane = True
        pocket.Refine = True
        self.doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())

        def onHole(p):
            return abs(math.hypot(p.y, p.z - centre) - 0.5) < 1e-6

        crossings = self.pointsOn(
            pocket, None, lambda p: onHole(p) and abs(p.z - 30) < 1e-6, kinds=("Vertex",)
        )
        self.assertEqual(len(crossings), 4, [p.Name for p in crossings])
        before = {p.Name: V(p.Placement.Base) for p in crossings}
        kind, amount = edit
        seam = App.Rotation()  # the turn of the hole's seam, from +Y about X
        joint = V(0, 0, 30)
        if kind == "leg":
            self.setPath(path, spine(amount))
            joint = V(0, 0, amount)
        elif kind == "turn":
            turn = App.Rotation(V(0, 1, 0), amount)
            path.Placement = App.Placement(V(0, 0, 0), turn.multiply(XZ.Rotation))
            self.doc.recompute()
            joint = turn.multVec(V(0, 0, 30))
        else:
            seam = App.Rotation(V(1, 0, 0), amount)
            hole.Placement = App.Placement(V(0, 0, 0), seam, V(0, 0, centre)).multiply(
                hole.Placement
            )
            self.doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        seamAt = seam.multVec(V(0, 0.5, 0)) + V(0, 0, centre)
        holeVertices = [v.Point for v in pocket.Shape.Vertexes if onHole(v.Point)]
        for point in crossings:
            at = point.Placement.Base
            was = before[point.Name]
            report = App.getReferenceReport(point)
            levels = [e.get("warning_level") for e in report]

            def onItsSides(v):
                return (v.x > joint.x) == (was.x > 0) and (v.y > 0) == (was.y > 0)

            context = (point.Name, tuple(was), tuple(at), point.AttachmentSupport, report)
            if strict(was):
                ownCrossing = [
                    v
                    for v in holeVertices
                    if onItsSides(v) and math.hypot(v.y - seamAt.y, v.z - seamAt.z) > 1e-6
                ]
                # A lone crossing that moved while its twin count changed breaks (PR 390 round 2d,
                # the literal stop: a flipped edge gives it its gone twin's side); kept, it is on
                # its own crossing, by its name
                if not point.isValid():
                    continue
                self.assertEqual(report, [], context)
                self.assertEqual(len(ownCrossing), 1, context)
                self.assertLess((at - ownCrossing[0]).Length, 1e-6, context)
                continue
            if not point.isValid() or "normal" in levels:
                continue
            onAHoleVertex = any((at - v).Length < 1e-6 and onItsSides(v) for v in holeVertices)
            self.assertTrue(onAHoleVertex, context)

    def testHoleVerticesOnTheJointWhenTheSeamLeavesIt(self):
        """The hole's seam lies on the joint: one crossing on each side is the seam's vertex, the
        other is the only vertex generated from the joint edge and the hole's face. The first leg
        made longer, or the spine turned, takes the joint off the seam: two vertices are generated
        from that pair. A counter told them apart, numbering them along the joint edge: on one
        side the lone vertex's counter went to the other crossing, 0.949 mm off instead of 0.316,
        by exact name and silently. Named by the side of the hole the joint goes into there, the
        lone vertex keeps its name on its crossing (ops#468). The seam's vertex leaves the joint;
        its points are warned or follow it."""
        for edit in (("leg", 30.2), ("leg", 30.3), ("turn", 2)):
            with self.subTest(edit=edit):
                self.tearDown()
                self.setUp()
                self.holeVerticesOnTheJoint(0, edit, strict=lambda was: was.y < 0)

    def testHoleVerticesOnTheJointWhenTheSeamLeavesItInALongPart(self):
        """As above in a part whose last leg is 200 long: its d_max (1 % of the diagonal) is past
        the 1 mm between the crossings, so a reference re-bound by geometry there would break as
        ambiguous on both sides. Kept by its name, the lone vertex's reference doesn't depend on
        the part's size (ops#468, the review of the counter with the group's size)."""
        self.holeVerticesOnTheJoint(0, ("leg", 30.2), strict=lambda was: was.y < 0, longLeg=True)

    def testHoleVerticesOnTheJointWhenOneReachesTheSeam(self):
        """The reverse: two vertices generated from the joint edge and the hole's face, and the
        edit brings the joint to the hole's centre, where the y > 0 crossing is the seam's vertex.
        With a counter, the other took the counter the first held, whatever it held before. By
        its side it keeps its name (ops#468); the points on the crossing that became the seam's
        vertex are warned or follow it."""
        self.holeVerticesOnTheJoint(0.2, ("leg", 30.2), strict=lambda was: was.y < 0)

    def testHoleVerticesOnTheJointWhenTheSeamTurnsOntoOne(self):
        """Nothing moves: the hole's sketch is turned about the hole's axis until its seam lies on
        the y > 0 crossings. Those become the seam's vertexes, under another name, and the y < 0
        ones keep theirs. The y < 0 points stay where they are, by name. The others' crossings
        were saved as twins, and the seam's vertex is no twin of them: they break (PR 390 round
        2e's literal stop, its intended cost; geometry kept them before, which needed the naming
        solver to keep the seam's vertex among the candidates: ops#468, the review's point 1, the
        held-generator rule of ops#467). A point still valid is never warned at the normal
        level."""
        self.holeVerticesOnTheJoint(
            0.2, ("hole", -math.degrees(math.asin(0.2 / 0.5))), strict=lambda was: was.y < 0
        )
        for point in self.doc.Objects:
            if point.TypeId == "PartDesign::Point" and point.isValid():
                levels = [e.get("warning_level") for e in App.getReferenceReport(point)]
                self.assertNotIn("normal", levels, point.Name)

    def testHoleVerticesOnTheJointStayTwins(self):
        """The control: the hole's seam stays off the joint, two vertices are generated from the
        pair before and after the edit, and each point keeps its name on its own crossing."""
        for above, edit in ((0.1, ("leg", 30.2)), (-0.1, ("leg", 30.2)), (0.1, ("turn", 2))):
            with self.subTest(above=above, edit=edit):
                self.tearDown()
                self.setUp()
                self.holeVerticesOnTheJoint(above, edit, strict=lambda was: True)

    def straightenNear(
        self, transition="Transformed", circular=False, fillet=False, count=None
    ):
        """As straighten(), for the points on the edges and vertices lying wholly within 3 mm of
        the bend's spine vertex (fork PR 361 round 2): a Round corner's round face and the
        joints at both of its ends, or a round profile's joint circle and its seam vertex. With
        `fillet`, the pipe is unrefined and a refined Fillet of the start cap's circle is the
        target."""
        for bend, straight in ((1, (0, 20)), (2, (40, 0))):
            for towards in (False, True):
                with self.subTest(bend=bend, towards=towards):
                    self.tearDown()
                    self.setUp()
                    points = bendPoints(40, 20, towards)
                    path, pipe = self.pipe(points, not fillet, transition, circular)
                    target = pipe
                    if fillet:
                        (edge,) = elementsWhere(pipe.Shape, "Edge", lambda p: abs(p.z) < 1e-6)
                        target = self.body.newObject("PartDesign::Fillet", "Fillet")
                        target.Base = (pipe, [edge])
                        target.Radius = 0.3
                        target.Refine = True
                        self.doc.recompute()
                    x, z = (points[::-1] if towards else points)[bend]
                    joint = self.pointsOn(target, None, near(V(x, 0, z), 3))
                    if count is not None:
                        self.assertEqual(len(joint), count, [p.Name for p in joint])
                    else:
                        self.assertGreater(len(joint), 4, [p.Name for p in joint])
                    before = {p.Name: V(p.Placement.Base) for p in joint}
                    self.setPath(path, bendPoints(*straight, towards))
                    self.assertGoneOrLoud(joint, before, report=True)
                    self.setPath(path, points)
                    self.assertBackInPlace(joint, before)

    def testRoundCornerOfARefinedPipe(self):
        """Round corner: when a bend is made straight, its round face goes, and the round face's
        vertices lay on faces that hold the old ones' names, beside one that doesn't: tier 1
        must not take one of them, 20 mm away. Every reference counts: each round face, its
        edges and its vertices are named from their bend's spine vertex (ops#415), so the other
        bend's can't take their names exactly, as they did when a counter told the round faces
        apart (ops#455)."""
        self.straightenNear("Round corner")

    def testJointOfARefinedRoundPipe(self):
        """A round profile: the legs' cylinders merge into one that keeps one leg's name only.
        The joint circle and its seam vertex (count 2) go missing or warn."""
        self.straightenNear(circular=True, count=2)

    def testJointOfARefinedFilletAfterARoundPipe(self):
        self.straightenNear(circular=True, fillet=True, count=2)

    def testEndOfADroppedLegComesBack(self):
        """A refined Round corner pipe along four legs, the last one dropped and put back. Where
        the second bend's round face ends, at the third leg's start, two vertices stay where they
        are: points on them stay where they are, and are valid and there once the leg is back
        (fork PR 361 round 2; the last bend's own vertices: testLastJointOfADroppedLegStaysInPlace).
        The round faces are named from their bends' spine vertices (ops#415): before, a counter
        told them apart, and their names shifted with the edit and back (ops#455)."""
        points = bendPoints(40, 20, False, 30)
        path, pipe = self.pipe(points, True, "Round corner")
        start = V(points[2][0], 0, points[2][1])
        leg = V(points[3][0], 0, points[3][1]) - start
        leg.normalize()
        corners = self.pointsOn(
            pipe,
            None,
            lambda p: abs((p - start).dot(leg)) < 1e-6 and (p - start).Length < 3,
            kinds=("Vertex",),
        )
        self.assertEqual(len(corners), 2, [p.Name for p in corners])
        before = {p.Name: V(p.Placement.Base) for p in corners}
        self.setPath(path, points[:-1])
        self.assertGoneOrLoud(corners, before, report=True)
        self.setPath(path, points)
        self.assertBackInPlace(corners, before)

    def testLastJointOfADroppedLegStaysInPlace(self):
        """A refined "Transformed" pipe along four legs, the last one dropped and put back
        (ops#452). The last bend's joint vertices are named after the third and fourth legs'
        side faces; without the fourth leg they are the end cap's, in the same place. The fourth
        leg's faces are gone, and tier 1 took the previous bend's joint vertices (they share the
        third leg's faces), 20 mm away and silently. Now they stay where they are, warned at the
        normal level: they lost the fourth leg's sources, and such a pick is never quiet (PLAN
        decision 165; the same-place level before it). Drawn towards the profile, the dropped leg
        is the first: they break.
        The leg put back is a new line, whose leg is named from its new geometry id (ops#415):
        then each point is where it was or breaks loudly (the end cap's name it took has moved
        on with the end), never elsewhere silently."""
        for towards in (False, True):
            with self.subTest(towards=towards):
                self.tearDown()
                self.setUp()
                # the last turn 20 degrees: at 30 the fourth leg would run at 90 degrees to the
                # profile, which "Transformed" refuses (fork PR 344)
                points = bendPoints(40, 20, towards, 20)
                path, pipe = self.pipe(points, True)
                x, z = bendPoints(40, 20, False, 20)[3]
                joint = self.pointsOn(pipe, V(x, 0, z), kinds=("Vertex",))
                self.assertEqual(len(joint), 4, [p.Name for p in joint])
                before = {p.Name: V(p.Placement.Base) for p in joint}
                self.setPath(path, points[1:] if towards else points[:-1])
                if not towards:
                    for point in joint:
                        #   the end cap's corner has other edges than the joint vertex had: it
                        #   breaks, the corner at the place listed first (ops#526 D2, decision 219)
                        [entry] = App.getReferenceReport(point)
                        self.assertEqual(entry["status"], "broken", (point.Name, entry))
                        self.assertIn("sides are not the old element's", entry["evidence"])
                        first = pipe.Shape.getElement(entry["candidates"][0])
                        self.assertLess((first.Point - before[point.Name]).Length, 1e-6, point.Name)
                self.assertGoneOrLoud(joint, before, report=True)
                self.setPath(path, points)
                self.assertGoneOrLoud(joint, before, report=True)

    def testOtherRoundCornerOfARefinedPipe(self):
        """A refined Round corner pipe, one bend made straight: points on the other bend's
        round-face vertices (fork PR 361 round 3). Each point is invalid, warned, or at its place
        moved with the pipe (the legs after the straightened joint turn about it), never elsewhere
        silently; after the turn back none is elsewhere silently, and the broken ones are valid
        and in place. When a counter told the round faces apart, their names shifted with the
        edit and a name couldn't tell the other bend's vertex from the straightened one's: only
        the references the solver re-bound counted (ops#455), and the merged-neighbour test,
        emptying tier 1, broke vertices that would have followed. Along the U, those went to a
        neighbour 0.7 mm off before fork PR 361. Named from their bend's spine vertex (ops#415),
        every reference counts."""
        for turns in ((40, 20), (40, -40)):
            for bend in (1, 2):
                straight = (0, turns[1]) if bend == 1 else (turns[0], 0)
                for towards in (False, True):
                    with self.subTest(turns=turns, bend=bend, towards=towards):
                        self.straightenOther(turns, bend, straight, towards)

    def straightenOther(self, turns, bend, straight, towards):
        """One subtest of testOtherRoundCornerOfARefinedPipe: the pipe along `turns`, `bend`
        made `straight`, the points on the other bend's round-face vertices"""
        self.tearDown()
        self.setUp()
        points = bendPoints(*turns, towards)
        path, pipe = self.pipe(points, True, "Round corner")
        spine = bendPoints(*turns)
        other = 3 - bend
        x, z = spine[other]
        corner = self.pointsOn(pipe, None, near(V(x, 0, z), 3), kinds=("Vertex",))
        self.assertEqual(len(corner), 6, [p.Name for p in corner])
        before = {p.Name: V(p.Placement.Base) for p in corner}
        x, z = spine[bend]
        joint = V(x, 0, z)
        turn = App.Rotation(V(0, 1, 0), straight[bend - 1] - turns[bend - 1])
        moved = {
            name: joint + turn.multVec(at - joint) if other > bend else at
            for name, at in before.items()
        }
        self.setPath(path, bendPoints(*straight, towards))
        broken = [p for p in corner if not p.isValid()]
        self.assertGoneOrLoud(corner, moved, report=True)
        self.setPath(path, points)
        self.assertGoneOrLoud(corner, before, report=True)
        self.assertBackInPlace(broken, before)


class TestBaseAfterAnInvalidPipe(unittest.TestCase):
    """FreeCAD-CH ops#310 (fix C1): a feature's boolean skips checking its base only when the base
    feature's own boolean ran with every input valid. A Pipe with the "Transformed" transition along
    an L path makes an invalid solid at the corner (ops#370); the next feature's boolean must still
    check that base and repair it, also when the Pipe is fused onto a Pad (its sweep was invalid) and
    when a suppressed feature sits in between (it passes the Pipe's result through).

    Designed model (PipeStartCapEdgeCutAway's): a 4x4 profile along (0,0)-(0,30)-(20,30) in XZ, a
    reversed 8 mm Pocket of a 2x2 square at the origin, then the square grown to 10x10. The expected
    result is the Part cut of the Pocket's base by its tool, which checks and repairs every input:
    a valid solid of that volume."""

    XZ = App.Placement(App.Vector(0, 0, 0), App.Rotation(App.Vector(1, 0, 0), 90))

    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestBaseAfterAnInvalidPipe")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def build(self, pad=None, between=None):
        """pad: (z, height) of a 20x20 Pad before the Pipe; between: "Pad" or "Pocket", a feature
        between the Pipe and the Pocket, suppressed after the first recompute"""
        doc = self.Doc
        body = models.body(doc)
        if pad:
            z, height = pad
            first = models.sketch(doc, "FirstSketch", models.rectangle(-10, -10, 10, 10), body, z=z)
            models.pad(body, first, height, name="First")
        path = models.sketch(doc, "Path", models.polyline([(0, 0), (0, 30), (20, 30)]), body, placement=self.XZ)
        profile = models.sketch(doc, "Profile", models.rectangle(-2, -2, 2, 2), body)
        pipe = body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (path, [])
        base = pipe
        if between:
            sketch = models.sketch(doc, "BetweenSketch", models.rectangle(10, 10, 12, 12), body)
            make = models.pad if between == "Pad" else models.pocket
            base = make(body, sketch, 1, name="Between")
        top = pad[0] + pad[1] if pad else 0
        self.recess = models.sketch(doc, "Recess", models.rectangle(-1, -1, 1, 1), body, z=top)
        self.pocket = models.pocket(body, self.recess, 8)
        self.pocket.Reversed = True
        doc.recompute()
        if between:
            base.Suppressed = True
            doc.recompute()
        self.base = base
        return pipe

    def assertCheckedCut(self, state):
        pocket = self.pocket
        # AddSubShape is in the feature's own coordinates: the Pocket's Placement is the first
        # Pad's sketch placement when a Pad comes first
        tool = pocket.AddSubShape.copy()
        tool.Placement = pocket.Placement.multiply(tool.Placement)
        expected = self.base.Shape.cut(tool)
        self.assertTrue(expected.isValid(), state)
        self.assertTrue(pocket.isValid(), (state, pocket.getStatusString()))
        self.assertTrue(pocket.Shape.isValid(), state)
        self.assertAlmostEqual(pocket.Shape.Volume, expected.Volume, places=4, msg=state)

    def requireInvalid(self, feature):
        """The model's premise (ops#370). OCCT's sweep differs by platform: on macOS the Pipe comes
        out valid, and these tests have no invalid base to test. TestBaseAfterAnInvalidBaseFeature
        covers the suppressed feature in between with a base built invalid on purpose."""
        if feature.Shape.isValid():
            self.skipTest("the Transformed-transition Pipe is valid on this platform (ops#370)")

    def checkBeforeAndAfterTheEdit(self):
        self.assertCheckedCut("first recompute")
        models.moveRectangle(self.recess, -5, -5, 5, 5)
        self.Doc.recompute()
        self.assertCheckedCut("after the edit")

    def testPocketOnTheFirstPipe(self):
        pipe = self.build()
        self.requireInvalid(pipe)
        self.checkBeforeAndAfterTheEdit()

    def testPocketOnAPipeFusedOntoAPad(self):
        for pad in ((-5, 3), (-5, 7)):  # disjoint from the Pipe's solid, overlapping it
            with self.subTest(pad=pad):
                self.tearDown()
                self.setUp()
                pipe = self.build(pad=pad)
                self.requireInvalid(pipe)
                self.checkBeforeAndAfterTheEdit()

    def testSuppressedFeatureBetween(self):
        for between in ("Pad", "Pocket"):
            with self.subTest(between=between):
                self.tearDown()
                self.setUp()
                self.build(between=between)
                self.requireInvalid(self.base)  # the Pipe's result, passed through
                self.checkBeforeAndAfterTheEdit()


class TestBaseAfterAnInvalidBaseFeature(unittest.TestCase):
    """FreeCAD-CH ops#310 (fix C1), the same on every platform: a feature's boolean skips checking
    its base only when the base feature's own boolean ran with every input valid. A suppressed
    feature passes its base through without a boolean of its own, so the next feature must still
    check that base and repair it.

    Designed model: the Body's BaseFeature is a 20x20x10 box whose top face is reversed in its shell,
    built that way on purpose (invalid: the shell can't be oriented; fix() repairs it). Then a 2x2
    Pad or Pocket at (5, 5) on the top, suppressed after the first recompute, and a 5 mm Pocket of
    a 2x2 square at the top's centre, then the square grown to 6x6. Unrepaired, the Pocket cuts
    nothing. The expected result is the Part cut of the Pocket's base by its tool, which checks
    and repairs every input."""

    assertCheckedCut = TestBaseAfterAnInvalidPipe.assertCheckedCut

    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestBaseAfterAnInvalidBaseFeature")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    @staticmethod
    def invalidBox():
        faces = list(Part.makeBox(20, 20, 10, App.Vector(-10, -10, 0)).Faces)
        faces[5] = faces[5].reversed()  # the top face (z = 10)
        return Part.Solid(Part.Shell(faces))

    def build(self, between=None):
        doc = self.Doc
        raw = doc.addObject("Part::Feature", "Raw")
        raw.Shape = self.invalidBox()
        body = models.body(doc)
        body.BaseFeature = raw
        base = body.Group[0]
        if between:
            sketch = models.sketch(doc, "BetweenSketch", models.rectangle(5, 5, 7, 7), body, z=10)
            make = models.pad if between == "Pad" else models.pocket
            base = make(body, sketch, 1, name="Between")
        self.recess = models.sketch(doc, "Recess", models.rectangle(-1, -1, 1, 1), body, z=10)
        self.pocket = models.pocket(body, self.recess, 5)
        doc.recompute()
        if between:
            base.Suppressed = True
            doc.recompute()
        self.base = base

    def checkBeforeAndAfterTheEdit(self):
        self.assertFalse(self.base.Shape.isValid())  # the model's premise, by construction
        self.assertCheckedCut("first recompute")
        models.moveRectangle(self.recess, -3, -3, 3, 3)
        self.Doc.recompute()
        self.assertCheckedCut("after the edit")

    def testPocketOnTheBaseFeature(self):
        self.build()
        self.checkBeforeAndAfterTheEdit()

    def testSuppressedFeatureBetween(self):
        for between in ("Pad", "Pocket"):
            with self.subTest(between=between):
                self.tearDown()
                self.setUp()
                self.build(between=between)
                self.checkBeforeAndAfterTheEdit()


def tubeDistance(shape, spine, radius, samples=200):
    """The largest | distance from the spine - radius | over points of the shape's lateral faces"""
    worst = 0.0
    for face in shape.Faces:
        if face.Surface.TypeId != "Part::GeomBSplineSurface":
            continue
        u0, u1, v0, v1 = face.ParameterRange
        for i in range(samples):
            v = v0 + (v1 - v0) * (i + 0.5) / samples
            for j in range(8):
                point = face.valueAt(u0 + (u1 - u0) * j / 8, v)
                worst = max(worst, abs(spine.distToShape(Part.Vertex(point))[0] - radius))
    return worst


class TestPipeAlongTiltedWaves(unittest.TestCase):
    """A Pipe in Standard mode (corrected Frenet) of a circle along ten planar waves (200 spans),
    sketched on a plane turned 45 degrees about X (ops#448). At OCCT's default degree and segments
    the approximation of the swept surface depended on the rounding noise of the orientation: the
    tube came out 1.9e-2 mm off, where the same pipe on the XZ plane is within 1e-4. The circle is
    centred on the spine's start and normal to it, so the pipe is the tube of points 2 mm from the
    spine."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestPipeAlongTiltedWaves")
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def pipe(self, turn):
        """The pipe along the waves, sketched on the XZ plane turned by `turn` about the origin;
        the profile's sketch is normal to the waves' start (Z, turned)"""
        points = [V(1.5 * (1 - math.cos(2 * math.pi * s / 20.0)), s, 0) for s in range(201)]
        waves = Part.BSplineCurve()
        waves.interpolate(points)
        spine = models.sketch(
            self.doc, "Waves", [waves], self.body, placement=App.Placement(V(), turn) * XZ
        )
        profile = models.sketch(
            self.doc, "Circle", [models.circle(0, 0, 2)], self.body, placement=App.Placement(V(), turn)
        )
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (spine, [])
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertTrue(pipe.Shape.isValid())
        self.assertLess(tubeDistance(pipe.Shape, spine.Shape, 2.0), 1e-4)
        return pipe

    def testTiltedWavesGiveTheTube(self):
        """The pipe on the tilted plane is the tube, with the volume of the pipe on the XZ plane
        (Shape.Volume's default integration is itself 0.3 % off on such long pipes, ops#414)"""
        control = self.pipe(App.Rotation()).Shape.Volume
        self.tearDown()
        self.setUp()
        tilted = self.pipe(App.Rotation(V(1, 0, 0), 45.0)).Shape.Volume
        self.assertAlmostEqual(tilted / control, 1.0, delta=1e-5)


class TestLoosePipeWarns(unittest.TestCase):
    """Pipes whose swept surface OCCT approximates poorly, reported only through the result's
    tolerance: the Pipe builds, with a warning naming it (ops#448, fork PR 373's review)."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestLoosePipeWarns")
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def assertWarns(self, pipe):
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertIn("Warning", pipe.getStatusString())
        self.assertIn("pipe's result has a tolerance of", pipe.getStatusString())

    def testLongSpiral(self):
        """A circle of radius 0.5 along a 3D spiral through 1000 points (radius 10 to 30 mm,
        rising 0.05 mm a point; curvature radius at least 10 mm), Standard mode. OCCT's corrected
        Frenet law drifts along it: at degree 14 the sweep was 0.43 mm off the tube with vertex
        tolerances of 2 mm, warned on Windows and refused on macOS (one face failed the shape
        check there, ops#667). A circle about the spine sweeps to the same solid in any frame: the
        loose sweep is built again with the Frenet frame, within 1e-4 of the tube on every
        platform, valid with no warning"""
        points = [
            V((10 + 0.02 * i) * math.cos(i * 0.05), (10 + 0.02 * i) * math.sin(i * 0.05), 0.05 * i)
            for i in range(1000)
        ]
        curve = Part.BSplineCurve()
        curve.interpolate(points)
        spine = models.feature(self.doc, "Spiral", Part.Wire([curve.toShape()]))
        start = curve.value(curve.FirstParameter)
        tangent = curve.tangent(curve.FirstParameter)[0]
        profile = models.sketch(
            self.doc,
            "Circle",
            [models.circle(0, 0, 0.5)],
            self.body,
            placement=App.Placement(start, App.Rotation(V(0, 0, 1), tangent)),
        )
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (spine, ["Edge1"])
        pipe.Mode = "Standard"  # not None's Frenet off a plane (ops#640), which builds it tight
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertNotIn("tolerance of", pipe.getStatusString())
        shape = pipe.Shape
        self.assertLess(shape.getTolerance(1), 1e-3)
        # Pappus: the tube's volume is the circle's area times the spine's length
        volume = math.pi * 0.25 * curve.length()
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-5 * volume)
        # The side within 1e-4 of the tube: its distance from the spine is the radius
        side = [face for face in shape.Faces if face.Surface.TypeId == "Part::GeomBSplineSurface"]
        self.assertEqual(len(side), 1)
        u0, u1, v0, v1 = side[0].ParameterRange
        spineEdge = curve.toShape()
        for i in range(10):
            for j in range(30):
                point = side[0].valueAt(u0 + (u1 - u0) * (i + 0.5) / 10, v0 + (v1 - v0) * (j + 0.5) / 30)
                distance = spineEdge.distToShape(Part.Vertex(point))[0]
                self.assertAlmostEqual(distance, 0.5, delta=1e-4)

    def testTwistedSquareAlongAnAuxiliarySpine(self):
        """A square of side 2 along a 50 mm line up Z, a helix of radius 5 and pitch 50 as
        curvilinear auxiliary spine (Auxiliary mode): at PartDesign's 3D tolerance of 1e-7 the
        sides are 0.11 mm off the turning square, tolerance 0.15 (0.21 at OCCT's default degree).
        Before, the Pipe was "Valid" with no warning"""
        spine = models.feature(
            self.doc, "Line", Part.Wire([Part.LineSegment(V(0, 0, 0), V(0, 0, 50)).toShape()])
        )
        helix = models.feature(self.doc, "Helix", Part.Wire([Part.makeHelix(50, 50, 5)]))
        profile = models.sketch(self.doc, "Square", models.rectangle(-1, -1, 1, 1), self.body)
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (spine, ["Edge1"])
        pipe.Mode = "Auxiliary"
        pipe.AuxiliarySpine = (helix, ["Edge1"])
        pipe.AuxiliaryCurvilinear = True
        self.assertWarns(pipe)


class TestRoundCornerNames(unittest.TestCase):
    """A "Round corner" pipe of the square along a polyline (up 30, then 20 turned 40 degrees,
    then 20 turned 20 more, sometimes a fourth leg turned 30 more), refined and not: datum points
    on each bend's round face, its edges and its vertices, through edits that keep the spine
    lines' geometry ids. A bend is told by the ids of the two lines meeting there. A reference on
    a bend that still turns stays on that bend's round face; one on a bend that went straight or
    away goes missing, warns, or stays where it was; none goes, silently, to another bend's round
    face or to a leg. Named from the profile alone, every face a profile edge sweeps shared its
    sources and was told apart by a counter in OCCT's order (round faces first, then legs): a
    bend made straight, a leg dropped or a leg added before the first shifted the counter, and
    an exact name passed to another bend's round face or to a leg (ops#455). Named from the
    bend's spine vertex too (ops#415), each round face's name is its own."""

    # The first bend, by its lines' geometry ids (a new sketch numbers its lines from 1)
    firstBend = ((1, 2),)

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestPipeRoundCorners")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.InternNames = False
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def pipe(self, points, refine):
        profile = models.sketch(self.doc, "Profile", models.rectangle(-2, -2, 2, 2), self.body)
        path = models.sketch(self.doc, "Path", models.polyline(points), self.body, placement=XZ)
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (path, [])
        pipe.Transition = "Round corner"
        pipe.Refine = refine
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        return path, pipe

    @staticmethod
    def bends(path):
        """{(id of the line before, id of the line after): the spine's vertex there}"""
        geometry = path.Geometry
        result = {}
        for i, before in enumerate(geometry):
            for j, after in enumerate(geometry):
                if i != j and (before.EndPoint - after.StartPoint).Length < 1e-7:
                    key = (path.getGeometryId(i), path.getGeometryId(j))
                    result[key] = path.Placement.multVec(before.EndPoint)
        return result

    def roundFaces(self, pipe, path):
        """{bend: its round faces}, each round face at the bend nearest it"""
        bends = self.bends(path)
        result = {}
        for face in pipe.Shape.Faces:
            if face.Surface.__class__.__name__ in ("SurfaceOfRevolution", "Toroid", "Cylinder"):
                bend = min(bends, key=lambda b: (face.CenterOfMass - bends[b]).Length)
                result.setdefault(bend, []).append(face)
        return result

    def attach(self, pipe, path):
        """A datum point on each round face, its edges and its vertices: [(point, bend)]"""
        shape = pipe.Shape
        names = {}
        for bend, faces in self.roundFaces(pipe, path).items():
            for face in faces:
                for kind in ("Face", "Edge", "Vertex"):
                    for index, element in enumerate(elementsOf(shape, kind), 1):
                        if any(element.isSame(own) for own in elementsOf(face, kind)):
                            names.setdefault(f"{kind}{index}", bend)
        references = []
        for name, bend in names.items():
            point = self.body.newObject("PartDesign::Point", "On" + name)
            point.AttachmentSupport = [(pipe, name)]
            point.MapMode = "Vertex" if name.startswith("Vertex") else "CenterOfMass"
            references.append((point, bend))
        self.doc.recompute()
        self.assertEqual([p.Name for p, _ in references if not p.isValid()], [])
        self.assertGreater(len(references), 0)
        return references

    def assertNoneElsewhere(self, pipe, path, references, before, flipped=()):
        """After an edit: a reference on a bend that still turns (has a round face) is valid and
        on its own bend's round face; one on another bend is invalid, warned, on its own bend's
        round face, or where it was. A bend in `flipped` turns the other way now: its round face
        is swept by the profile's other side, another element, so a reference there may also go
        missing or warn."""
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        faces = self.roundFaces(pipe, path)
        for point, bend in references:
            own = faces.get(bend, [])
            mayBreak = bend not in faces or bend in flipped
            if not mayBreak:
                self.assertTrue(point.isValid(), (point.Name, bend, point.getStatusString()))
            elif not point.isValid():
                continue
            levels = [entry.get("warning_level") for entry in App.getReferenceReport(point)]
            if mayBreak and "normal" in levels:
                continue
            ((_, (element,)),) = point.AttachmentSupport
            shape = pipe.Shape.getElement(element)
            onOwn = any(
                any(shape.isSame(part) for part in elementsOf(face, shape.ShapeType))
                for face in own
            )
            stayed = (point.Placement.Base - before[point.Name]).Length < 1e-6
            self.assertTrue(
                onOwn or (bend not in faces and stayed),
                (point.Name, bend, element, point.Placement.Base, levels),
            )

    def assertBackInPlace(self, references, before):
        for point, _ in references:
            self.assertTrue(point.isValid(), (point.Name, point.getStatusString()))
            moved = (point.Placement.Base - before[point.Name]).Length
            self.assertLess(moved, 1e-6, (point.Name, point.AttachmentSupport))

    def edit(self, points, change, back=False, flipped=()):
        """For the pipe refined and not: references on the round faces along `points`, then
        `change(path)`; with `back`, the lines moved back to `points` after it. `flipped`: the
        bends the change turns the other way (assertNoneElsewhere)."""
        for refine in (False, True):
            self.tearDown()
            self.setUp()
            with self.subTest(refine=refine):
                path, pipe = self.pipe(points, refine)
                references = self.attach(pipe, path)
                before = {p.Name: App.Vector(p.Placement.Base) for p, _ in references}
                change(path)
                self.doc.recompute()
                self.assertNoneElsewhere(pipe, path, references, before, flipped)
                if back:
                    self.moveTo(path, points)
                    self.assertBackInPlace(references, before)

    def moveTo(self, path, points):
        """The lines' ends moved to `points` (their ids kept, as a drag does)"""
        models.setLines(path, {i: (p, q) for i, (p, q) in enumerate(zip(points, points[1:]))})
        self.doc.recompute()

    def testBendStraightened(self):
        """The first bend made straight, then turned back."""
        self.edit(bendPoints(40, 20), lambda path: self.moveTo(path, bendPoints(0, 20)), True)

    def testOtherBendStraightened(self):
        """The second bend made straight, then turned back."""
        self.edit(bendPoints(40, 20), lambda path: self.moveTo(path, bendPoints(40, 0)), True)

    def testMiddleBendStraightened(self):
        """Four legs, the middle bend made straight, then turned back."""
        self.edit(
            bendPoints(40, 20, False, 30),
            lambda path: self.moveTo(path, bendPoints(40, 0, False, 30)),
            True,
        )

    def testLastLegDropped(self):
        """Four legs, the last one deleted: its bend goes away."""
        self.edit(
            bendPoints(40, 20, False, 30),
            lambda path: path.delGeometry(len(path.Geometry) - 1),
        )

    def testLegPrepended(self):
        """A leg added before the first, in line with it and turned: the bends keep their
        round faces."""
        for start in ((0, -10), (-6, -8)):
            with self.subTest(start=start):
                self.edit(
                    bendPoints(40, 20),
                    lambda path: path.addGeometry(
                        Part.LineSegment(App.Vector(*start, 0), App.Vector(0, 0, 0)), False
                    ),
                )

    def testBendSmaller(self):
        """The first bend turned 30 degrees instead of 40: every reference stays on its own
        bend's round face (a guard: this passed before ops#415 too)."""
        self.edit(bendPoints(40, 20), lambda path: self.moveTo(path, bendPoints(30, 20)))

    def testFirstBendOfAnSStraightened(self):
        """An S (40 degrees, then 40 back): the first bend made straight, then turned back. On
        integration the vertices at the ends of the first bend's round face went 18-19 mm to the
        second bend at the solver's tier 1 (fork PR 361 round 3 verification, ops#455)."""
        self.edit(bendPoints(40, -40), lambda path: self.moveTo(path, bendPoints(0, -40)), True)

    def testFirstBendOfAnSFlipped(self):
        """An S: the first bend turned the other way (-40 degrees), then back. Its round face is
        now on the profile's other side: a reference to the first bend stays on its round face or
        goes missing, and none goes to the second bend's (ops#455)."""
        self.edit(
            bendPoints(40, -40),
            lambda path: self.moveTo(path, bendPoints(-40, -40)),
            True,
            self.firstBend,
        )

    def testFirstBendOfAnNStraightened(self):
        """An N (-30 degrees, then 50 more): the first bend made straight, then turned back
        (ops#455, as the S)."""
        self.edit(bendPoints(-30, 50), lambda path: self.moveTo(path, bendPoints(0, 50)), True)

    def testFirstBendFlipped(self):
        """The first bend turned the other way (-40 degrees), then back (ops#455, as the S)."""
        self.edit(
            bendPoints(40, 20),
            lambda path: self.moveTo(path, bendPoints(-40, 20)),
            True,
            self.firstBend,
        )


def unit(vector):
    return V(vector).normalize()


def arcPoints(radius=20, steps=3):
    """A quarter circle of `radius` about (radius, 0, 0) in XZ, from the origin along +Z to
    (radius, 0, radius) along +X: its tangent is (sin s, 0, cos s)."""
    angles = [math.pi / 2 * i / (steps - 1) for i in range(steps)]
    return [V(radius - radius * math.cos(s), 0, radius * math.sin(s)) for s in angles]


def nearBinormal(degrees):
    """(1, 0, 1) turned `degrees` towards +Y: the arc's tangent passes within `degrees` of it."""
    turn = math.radians(degrees)
    return unit(V(1, 0, 1)) * math.cos(turn) + V(0, 1, 0) * math.sin(turn)


def binormalVolume(spine, binormal, normal, area):
    """The volume a profile of `area` centred on the spine's start, in the plane of `normal`
    there, sweeps in Binormal mode where nothing folds. The mode carries the profile rigidly in
    the frame (e, B x e, B), e the spine's tangent made square to the binormal B, so each section
    lies in a plane through B and keeps its normal's parts (alpha, beta, gamma) on that frame: the
    volume is area * (alpha L' + gamma dB), L' the length of the spine's projection on the plane
    square to B and dB its travel along B (Simpson's rule along each edge)."""
    edges = spine.OrderedEdges
    first = edges[0].derivative1At(edges[0].FirstParameter)
    along = first - binormal * first.dot(binormal)
    alpha = normal.dot(unit(along))
    gamma = normal.dot(binormal)
    total = 0.0
    for edge in edges:
        steps = 2000
        u0, u1 = edge.FirstParameter, edge.LastParameter
        for i in range(steps + 1):
            tangent = edge.derivative1At(u0 + (u1 - u0) * i / steps)
            square = tangent - binormal * tangent.dot(binormal)
            speed = alpha * square.Length + gamma * tangent.dot(binormal)
            weight = 1 if i in (0, steps) else (4 if i % 2 else 2)
            total += weight * speed * (u1 - u0) / steps / 3
    return abs(area * total)


def pointAfter(text, before):
    """The point "(x, y, z)" that follows `before` in `text`, none when there is none."""
    number = r"(-?[0-9.]+(?:e-?[0-9]+)?)"
    found = re.search(re.escape(before) + rf"\({number}, {number}, {number}\)", text)
    return V(*(float(found.group(i)) for i in (1, 2, 3))) if found else None


class TestBinormalPipe(unittest.TestCase):
    """ops#406 and ops#458: a Pipe in Binormal mode. Every section lies in a plane through the
    binormal B, the profile carried rigidly in (e, B x e, B) with e the spine's tangent made square
    to B. Where the tangent runs along B the section turns half a turn about B at once (a cusp)
    and the pipe crosses itself; where it passes within a few degrees of B the section turns about
    B faster than the profile's width allows and folds. Both used to build a solid that BRepCheck
    passes, of the wrong volume or crossing itself, silently. Now a cusp fails, a fold fails, and a
    fold under 5 % of the profile's extent warns. The binormal is in the Body's coordinates. The
    spine is a quarter circle of radius 20 from the origin along +Z, unless stated; the profile
    a 16 mm^2 shape on XY at the origin. Expected volumes come from the mode's definition
    (binormalVolume), not from OCCT."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestBinormalPipe")
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    PROFILES = {
        "square": lambda: models.rectangle(-2, -2, 2, 2),
        "circle": lambda: [models.circle(0, 0, 2)],
        "rectY": lambda: models.rectangle(-1, -4, 1, 4),
        "small": lambda: models.rectangle(-0.5, -0.5, 0.5, 0.5),
    }

    def pipe(self, spine, binormal, profile="square", placement=None, turned=None, **properties):
        """`turned`: a rotation for the spine's Part feature, so that its edges carry a location."""
        sketch = models.sketch(
            self.doc, "Profile", self.PROFILES[profile](), self.body, placement=placement
        )
        self.spine = models.feature(self.doc, "Spine", spine)
        if turned is not None:
            self.spine.Placement = App.Placement(V(0, 0, 0), turned)
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = sketch
        pipe.Spine = (self.spine, [])
        pipe.Mode = "Binormal"
        pipe.Binormal = binormal
        for name, value in properties.items():
            setattr(pipe, name, value)
        self.doc.recompute()
        return pipe

    @staticmethod
    def arc():
        return Part.Wire([Part.Arc(*arcPoints()).toShape()])

    def assertFailsAt(self, pipe, at, within, *phrases):
        """Invalid, the status names the point `at` (within `within`) and every phrase."""
        if pipe.isValid():
            shape = pipe.Shape
            self.fail("built: %s" % (shape.Volume if shape.isValid() else "an invalid solid"))
        status = pipe.getStatusString()
        for phrase in phrases:
            self.assertIn(phrase, status)
        point = pointAfter(status, "at ")
        self.assertIsNotNone(point, status)
        self.assertLess(point.distanceToPoint(at), within, status)

    def assertSwept(self, pipe, area, warns=False, normal=V(0, 0, 1)):
        """A valid solid of the mode's volume, with a small fold's warning only if `warns`."""
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(len(pipe.Shape.Solids), 1)
        self.assertTrue(pipe.Shape.isValid())
        expected = binormalVolume(self.spine.Shape, unit(pipe.Binormal), normal, area)
        self.assertAlmostEqual(pipe.Shape.Volume, expected, delta=1e-4 * expected)
        if warns:
            self.assertIn("Warning", pipe.State)
            self.assertIn("folds slightly over itself", pipe.getStatusString())
        else:
            self.assertNotIn("Warning", pipe.State)

    # The tangent along the binormal ---------------------------------------------------------

    def testTangentAlongBinormalFails(self):
        """B = (1, 0, 1): the arc's tangent runs along it halfway, at (5.858, 0, 14.142). Before,
        Valid, 408.325 where the arc without the cusp would give 452.4, crossing itself (BOP
        SelfIntersect, tolerance 1.76 mm)."""
        pipe = self.pipe(self.arc(), unit(V(1, 0, 1)))
        self.assertFailsAt(
            pipe, V(20 - 20 * math.sqrt(0.5), 0, 20 * math.sqrt(0.5)), 1e-3, "runs along the binormal"
        )

    def testTangentAlongBinormalFailsCircle(self):
        """The same arc as a B-spline through 13 points, a circle: the same cusp, for any profile.
        Before, Valid and crossing itself."""
        curve = Part.BSplineCurve()
        curve.interpolate(arcPoints(steps=13), InitialTangent=V(0, 0, 1), FinalTangent=V(1, 0, 0))
        pipe = self.pipe(Part.Wire([curve.toShape()]), unit(V(1, 0, 1)), "circle")
        self.assertFailsAt(
            pipe, V(20 - 20 * math.sqrt(0.5), 0, 20 * math.sqrt(0.5)), 1e-2, "runs along the binormal"
        )

    def testBinormalReachedAtEndFails(self):
        """B = X: the arc's tangent reaches it at the end, (20, 0, 20). Before, Valid, 266.667."""
        pipe = self.pipe(self.arc(), V(1, 0, 0))
        self.assertFailsAt(pipe, V(20, 0, 20), 1e-3, "runs along the binormal")

    def testTangentTouchesBinormal(self):
        """B = Z, a cubic Bezier in XZ with x' = 30 (1 - 2u)^2: its tangent touches +Z halfway
        without passing it, so e stays +X on both sides and the section is the square carried
        straight up, 16 x 60 = 960, crossing nothing. Before, the fix failed it as a cusp: the
        touch falls on one of its samples (review pr380-r1)."""
        curve = Part.BezierCurve()
        curve.setPoles([V(0, 0, 0), V(10, 0, 20), V(0, 0, 40), V(10, 0, 60)])
        pipe = self.pipe(Part.Wire([curve.toShape()]), V(0, 0, 1))
        self.assertSwept(pipe, 16)
        self.assertAlmostEqual(pipe.Shape.Volume, 960, delta=1e-3)
        pipe.Shape.check(True)

    def testCornerFlipFails(self):
        """B = Z, a spine from the origin to (10, 0, 10) and back to (0, 0, 20): e turns from +X
        to -X at the corner. Under Right and Round corner the section takes the law's frame again
        there and turns half a turn: it fails naming the corner (before, with an empty message).
        "Transformed" keeps the section's tilt across the corner: the square carried up, 320."""
        spine = Part.makePolygon([V(0, 0, 0), V(10, 0, 10), V(0, 0, 20)])
        for transition in ("Right corner", "Round corner"):
            with self.subTest(transition=transition):
                pipe = self.pipe(spine, V(0, 0, 1), Transition=transition)
                self.assertFailsAt(
                    pipe, V(10, 0, 10), 1e-6, "turn the section 180 degrees", "half a turn"
                )
                self.tearDown()
                self.setUp()
        pipe = self.pipe(spine, V(0, 0, 1), Transition="Transformed")
        self.assertSwept(pipe, 16)
        self.assertAlmostEqual(pipe.Shape.Volume, 320, delta=1e-3)

    def testPlanarSharpCornerBuilds(self):
        """A spine in XZ, (0, 0, 0) to (0, 0, 20) and 20 further at 91 to 150 degrees from +Z
        towards +X, and B = Y, square to the spine's plane: on each leg e is the leg's own
        direction, so the corner turns the section exactly as much as the spine (no turn about
        the tangent). "Right corner" is the miter join of the two legs, 16 x 40 = 640; "Round
        corner" is OCCT's own sweep of the same profile in the same mode. Before, every corner
        past 90 degrees failed as a half turn, since e turns past 90 degrees there (review
        pr380-r2)."""
        for theta in (91, 120, 150):
            turn = math.radians(theta)
            corner = V(0, 0, 20)
            spine = Part.makePolygon([V(0, 0, 0), corner, corner + V(math.sin(turn), 0, math.cos(turn)) * 20])
            for transition, code in (("Right corner", 1), ("Round corner", 2)):
                with self.subTest(theta=theta, transition=transition):
                    pipe = self.pipe(spine, V(0, 1, 0), Transition=transition)
                    self.assertTrue(pipe.isValid(), pipe.getStatusString())
                    self.assertNotIn("Warning", pipe.State)
                    shape = pipe.Shape
                    self.assertTrue(shape.isValid())
                    if code == 1:
                        expected = 640
                    else:
                        sweep = Part.BRepOffsetAPI.MakePipeShell(spine)
                        sweep.setBiNormalMode(V(0, 1, 0))
                        sweep.setTransitionMode(code)
                        sweep.add(Part.makePolygon([V(-2, -2, 0), V(2, -2, 0), V(2, 2, 0), V(-2, 2, 0), V(-2, -2, 0)]))
                        sweep.build()
                        sweep.makeSolid()
                        expected = sweep.shape().Volume
                        self.assertLess(expected, 640)
                    self.assertAlmostEqual(shape.Volume, expected, delta=1e-4 * expected)
                    shape.check(True)
                    self.tearDown()
                    self.setUp()

    def testOffPlaneCornerTurnsOverFails(self):
        """B = Z, legs 45 degrees off it, the second turned 120 degrees about Z from the first:
        e turns 120 degrees, the tangent 75.5, and the section 101.5 degrees about the tangent
        beyond the corner's turn, nearer half a turn than none. Under Right corner it fails
        naming the corner (OCCT can't join such corners either: integration fails them)."""
        first = V(1, 0, 1) * (20 / math.sqrt(2))
        second = V(math.cos(math.radians(120)), math.sin(math.radians(120)), 1) * (20 / math.sqrt(2))
        rotation = App.Rotation(unit(first), V(0, 0, 1))
        spine = Part.makePolygon(
            [V(0, 0, 0), rotation.multVec(first), rotation.multVec(first + second)]
        )
        pipe = self.pipe(spine, rotation.multVec(V(0, 0, 1)), Transition="Right corner")
        self.assertFailsAt(pipe, V(0, 0, 20), 1e-6, "about the spine's tangent", "half a turn")
        twist = re.search(r"turn the section ([0-9.]+) degrees", pipe.getStatusString())
        self.assertIsNotNone(twist, pipe.getStatusString())
        self.assertAlmostEqual(float(twist.group(1)), 101.5, delta=0.6)

    def testLongHelixBuilds(self):
        """A helix of radius 10 and pitch 3, 60 turns, B = Z (its axis), the 1 x 1 square square
        to the tangent where it starts: e runs round the axis and never near B, so the pipe is
        the square carried along, area x (alpha L' + gamma dB) = 3774.206, no warning. Its
        volume is measured in 10-turn slices: BRepGProp's volume of the whole solid (faces of 64
        spans of degree 10, about one span a turn) comes out 0.7 % short (3748.61), where a
        tessellation gives 3773.98 and its lateral area is right (review pr380-r2, "long_helix";
        on 150 turns 4 %)."""
        turns = 60
        helix = Part.makeHelix(3, 3 * turns, 10)
        spine = helix if isinstance(helix, Part.Wire) else Part.Wire(helix.Edges)
        edge = spine.OrderedEdges[0]
        tangent = unit(edge.derivative1At(edge.FirstParameter))
        placement = App.Placement(edge.valueAt(edge.FirstParameter), App.Rotation(V(0, 0, 1), tangent))
        sketch = models.sketch(
            self.doc, "Profile", models.rectangle(-0.5, -0.5, 0.5, 0.5), self.body, placement=placement
        )
        self.spine = models.feature(self.doc, "Spine", spine)
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = sketch
        pipe.Spine = (self.spine, [])
        pipe.Mode = "Binormal"
        pipe.Binormal = V(0, 0, 1)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertNotIn("Warning", pipe.State)
        shape = pipe.Shape
        self.assertTrue(shape.isValid())
        slope = math.atan2(3, 2 * math.pi * 10)
        expected = turns * (math.cos(slope) * 2 * math.pi * 10 + math.sin(slope) * 3)
        self.assertAlmostEqual(expected, 3774.206, delta=1e-3)
        sliced = 0.0
        for k in range(turns // 10):
            low = -5 if k == 0 else 30 * k
            high = 3 * turns + 5 if k == turns // 10 - 1 else 30 * (k + 1)
            sliced += shape.common(Part.makeBox(40, 40, high - low, V(-20, -20, low))).Volume
        self.assertAlmostEqual(sliced, expected, delta=1e-4 * expected)

    def testThreadHelixBuilds(self):
        """A thread's spine: a helix of radius 10 and pitch 1, 300 turns in one edge, B = Z (its
        axis), a 0.4 x 0.4 square on XY where it starts. The tangent is 89 degrees from B
        everywhere and the section stays level, so every horizontal cut of the pipe is the
        square turned about Z: area 0.16, volume 0.16 x 300 = 48. Before, it failed as a cusp
        at z = 76.8, where the 2^14 halvings ran out and e, still turning steadily, came 105
        degrees round between two places (review pr380-r3, "helix_budget")."""
        turns = 300
        spine = Part.Wire(Part.makeHelix(1, turns, 10).Edges)
        sketch = models.sketch(
            self.doc, "Profile", models.rectangle(9.8, -0.2, 10.2, 0.2), self.body
        )
        self.spine = models.feature(self.doc, "Spine", spine)
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = sketch
        pipe.Spine = (self.spine, [])
        pipe.Mode = "Binormal"
        pipe.Binormal = V(0, 0, 1)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertNotIn("Warning", pipe.State)
        shape = pipe.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 1)
        cut = Part.Face(Part.Wire(shape.slice(V(0, 0, 1), 150.3)[0].Edges))
        self.assertAlmostEqual(cut.Area, 0.16, delta=1e-5)
        self.assertAlmostEqual(shape.Volume, 0.16 * turns, delta=1e-4 * 0.16 * turns)

    def testShortWiggleInLongSplineFolds(self):
        """One interpolated cubic B-spline, 310 mm, in the plane of X and Zt (Z tilted 3 degrees
        about X): the tangent is 60 degrees from Zt, except on a 10 mm stretch from s = 160 where
        it swings to -30 degrees and back (60 - 90 sin^2(pi (s - 160) / 10)). With B = Z it
        passes 3 degrees from B twice there, the section turning about half a turn about B within
        about a millimetre each time, faster than the 1 x 1 square's width allows: a fold. The
        curve is one C2 piece, and both passes lie inside one of its 16 looks, whose ends see e
        alike. Before, it built without a word (review pr380-r4, "wiggle_spline")."""
        tilt = math.radians(3)
        across, up = V(1, 0, 0), V(0, math.sin(tilt), math.cos(tilt))
        start, length, total = 160.0, 10.0, 310.0

        def angle(s):
            if start <= s <= start + length:
                return math.radians(60 - 90 * math.sin(math.pi * (s - start) / length) ** 2)
            return math.radians(60)

        points, x, y, s, last = [V(0, 0, 0)], 0.0, 0.0, 0.0, 0.0
        wiggle = None
        while s < total - 1e-9:
            turn = angle(s + 0.005)
            x, y, s = x + math.sin(turn) * 0.01, y + math.cos(turn) * 0.01, s + 0.01
            if wiggle is None and s >= start + length / 2:
                wiggle = across * x + up * y
            step = 0.25 if start - 3 <= s <= start + length + 3 else 2.0
            if s >= last + step - 1e-9:
                points.append(across * x + up * y)
                last = s
        curve = Part.BSplineCurve()
        curve.interpolate(points)
        edge = curve.toShape()
        tangent = unit(edge.derivative1At(edge.FirstParameter))
        pipe = self.pipe(
            Part.Wire([edge]),
            V(0, 0, 1),
            profile="small",
            placement=App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), tangent)),
        )
        self.assertFailsAt(pipe, wiggle, length / 2, "folds over itself", "within 3")

    @staticmethod
    def nearTouch(drift):
        """B = Z, one cubic Bezier with x' = 120 (u - u0)^2 and z' = 60, u0 = 0.5156 between two of
        the fold check's looks, drifting `drift` in Y over its 60 mm: the tangent touches +Z at u0
        (drift 0) or comes within about drift / 1.05 degrees of it there."""
        curve = Part.BezierCurve()
        xs = (0, 10.633734, 0.643469, 10.029203)
        curve.setPoles([V(xs[i], drift * i / 3, 20 * i) for i in range(4)])
        return Part.Wire([curve.toShape()])

    def testNearTouchBetweenLooksFolds(self):
        """nearTouch(1e-3): e swings a quarter turn to +Y and back within about 3 um of u0, and the
        4 x 4 square square to the start tangent folds by about 1.7 mm there; OCCT's solid differs
        from the touch's (BOP SelfIntersect). e is the same at both ends of the look and at its
        middle, so before it built without a word (cloud review of 9234832ed3, S1)."""
        spine = self.nearTouch(1e-3)
        tangent = unit(spine.Edges[0].derivative1At(0))
        pipe = self.pipe(
            spine, V(0, 0, 1), placement=App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), tangent))
        )
        self.assertFailsAt(pipe, V(5.48, 0, 31), 1.0, "folds over itself", "within 0.00")

    def testTouchBetweenLooksBuilds(self):
        """nearTouch(0), the control: e is +X on both sides of the touch, so the square is carried
        without folding, a valid, quiet solid of the mode's volume (922.970). The check halves
        down to the touch, and finds nothing."""
        spine = self.nearTouch(0)
        tangent = unit(spine.Edges[0].derivative1At(0))
        pipe = self.pipe(
            spine, V(0, 0, 1), placement=App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), tangent))
        )
        self.assertSwept(pipe, 16, normal=tangent)
        self.assertAlmostEqual(pipe.Shape.Volume, 922.970, delta=1e-3)
        pipe.Shape.check(True)

    @staticmethod
    def doubleNearTouch(drift):
        """B = Z, one quintic Bezier with x' = A ((u - m)^2 - c^2)^2, A = 3e5, m = 17/32 (the middle
        of the fold check's look [0.5, 0.5625] before round 8) and c = 1/80, and z' = 60, drifting
        `drift` in Y over its 60 mm: the tangent nears +Z at m - c and m + c, near
        (2534.22, 0, 31.13) and (2534.22, 0, 32.63), and leaves it on the same side both times. It
        touches +Z there (drift 0), or comes within about drift / 60 radians of it."""
        curve = Part.BezierCurve()
        xs = (0, 4773.819672, 556.648132, 4278.954132, 996.206421, 3888.873749)
        curve.setPoles([V(xs[i], drift * i / 5, 12 * i) for i in range(6)])
        return Part.Wire([curve.toShape()])

    def doubleTouchPipe(self, drift, turned):
        """doubleNearTouch(drift), the 4 x 4 square square to its start tangent, the spine's Part
        feature and the profile turned by `turned`, and B with them; and the profile's normal."""
        spine = self.doubleNearTouch(drift)
        tangent = unit(spine.Edges[0].derivative1At(0))
        placement = App.Placement(V(0, 0, 0), turned.multiply(App.Rotation(V(0, 0, 1), tangent)))
        pipe = self.pipe(spine, turned.multVec(V(0, 0, 1)), placement=placement, turned=turned)
        return pipe, turned.multVec(tangent)

    def testDoubleNearTouchAboutLookMiddleFolds(self):
        """doubleNearTouch(1e-4): at each near-touch e swings a quarter turn to +Y and back, and the
        square folds by about 2 mm. e is the same at the look's three places, and q' is 0 at its
        middle, so round 7's rate rule (q' at the middle over |q| at the three) read 0 and it
        built without a word, Valid and crossing itself (BOP SelfIntersect). Also with the spine
        and profile turned, so that the spine's edge carries a location (cloud review of
        828d0d5f28, S1')."""
        for turned in (App.Rotation(), App.Rotation(V(1, 2, 3), 40)):
            with self.subTest(turned=turned.Angle):
                pipe, _ = self.doubleTouchPipe(1e-4, turned)
                self.assertFailsAt(
                    pipe, turned.multVec(V(2534.22, 0, 31.875)), 1.0, "folds over itself"
                )
                self.tearDown()
                self.setUp()

    def testDoubleTouchAboutLookMiddleBuilds(self):
        """doubleNearTouch(0), the control: e stays +X through both touches, so the square is
        carried without folding, a valid, quiet solid of the mode's volume (62224.197), turned or
        not."""
        for turned in (App.Rotation(), App.Rotation(V(1, 2, 3), 40)):
            with self.subTest(turned=turned.Angle):
                pipe, normal = self.doubleTouchPipe(0, turned)
                self.assertSwept(pipe, 16, normal=normal)
                self.assertAlmostEqual(pipe.Shape.Volume, 62224.197, delta=1e-2)
                self.tearDown()
                self.setUp()

    def testClosedSpineSeamFlipFails(self):
        """A closed spine of two smooth halves, (R sin(pi s), W sin(2 pi s) / 2 pi,
        H sin(2 pi s) / 2 pi) with R = 10, W = 8, H = 12, B = Z: e turns half a turn steadily along
        it, and at the seam the tangent turns 131 degrees while e turns back. Under Right corner
        the section takes the law's frame again there, 107 degrees about the tangent: it fails
        before the sweep, naming the seam, as at any other corner. Before, the joint from the last
        edge to the first was never checked; this spine failed only after the sweep, on a 0.61 mm
        fold the 1 x 1 square makes near the seam (cloud review of 9234832ed3, L1)."""
        pipe = self.seamPipe(self.seamSpine(0))
        self.assertFailsAt(pipe, V(0, 0, 0), 1e-6, "can't be joined")

    SEAM = (10.0, 8.0, 12.0)

    @classmethod
    def seamAlong(cls, s):
        radius, wide, high = cls.SEAM
        c = math.cos(2 * math.pi * s)
        return V(math.pi * radius * math.cos(math.pi * s), wide * c, high * c)

    @classmethod
    def seamSpine(cls, gap, tolerance=None):
        """testClosedSpineSeamFlipFails' spine, its end `gap` along X from its start, its edges'
        tolerance raised to `tolerance` before they make the wire."""
        radius, wide, high = cls.SEAM

        def at(s):
            return V(
                radius * math.sin(math.pi * s),
                wide * math.sin(2 * math.pi * s) / (2 * math.pi),
                high * math.sin(2 * math.pi * s) / (2 * math.pi),
            )

        halves = []
        for first in (0.0, 0.5):
            points = [at(first + 0.5 * i / 8) for i in range(9)]
            if first:
                points[-1] = V(gap, 0, 0)
            curve = Part.BSplineCurve()
            curve.interpolate(
                points, InitialTangent=cls.seamAlong(first), FinalTangent=cls.seamAlong(first + 0.5)
            )
            halves.append(curve.toShape())
            if tolerance is not None:
                halves[-1].fixTolerance(tolerance)
        return Part.Wire(halves)

    def seamPipe(self, spine):
        self.assertTrue(spine.isClosed())
        return self.pipe(
            spine,
            V(0, 0, 1),
            profile="small",
            placement=App.Placement(V(0, 0, 0), App.Rotation(V(0, 0, 1), unit(self.seamAlong(0)))),
            Transition="Right corner",
        )

    def testClosedSpineSeamWithinToleranceFails(self):
        """The same spine with its end 5e-5 from its start, its vertices' tolerance 1e-4: the wire
        is closed (its last vertex is its first), and the seam is measured as before. Before, the
        seam counted as closed only within 1e-7, so this one was skipped, and the pipe failed only
        on the 0.61 mm fold near the seam (cloud review of 828d0d5f28, L3)."""
        pipe = self.seamPipe(self.seamSpine(5e-5, tolerance=1e-4))
        self.assertFailsAt(pipe, V(0, 0, 0), 1e-3, "can't be joined")

    def sectionAtArcEnd(self):
        """The square again, at the arc's end, square to its tangent (+X)."""
        return models.sketch(
            self.doc,
            "Section",
            self.PROFILES["square"](),
            self.body,
            placement=App.Placement(V(20, 0, 20), App.Rotation(V(0, 0, 1), V(1, 0, 0))),
        )

    def testSectionsFail(self):
        """testNearBinormalFolds with the square again at the arc's end as a section: every
        section folds there as the one profile does, but OCCT places and blends them in the law's
        frame, which the fold check doesn't follow. So several sections stop with an error.
        Before, Valid and silent (cloud review of 9234832ed3, S2)."""
        section = self.sectionAtArcEnd()
        pipe = self.pipe(
            self.arc(), nearBinormal(2), Transformation="Multisection", Sections=[section]
        )
        self.assertFalse(pipe.isValid())
        self.assertIn("with several sections the pipe can't be checked", pipe.getStatusString())

    def testSectionsLeftOutStillChecked(self):
        """The same Sections with Transformation "Constant": the sweep leaves them out, and the
        one profile folds as in testNearBinormalFolds. Before, the fold check skipped any pipe
        that had Sections."""
        section = self.sectionAtArcEnd()
        pipe = self.pipe(self.arc(), nearBinormal(2), Sections=[section])
        self.assertFailsAt(pipe, arcPoints(steps=3)[1], 1.0, "folds over itself by")

    def testBinormalAlongStartFails(self):
        """B = Z, the spine's tangent where it starts: no section plane there. Before, Valid, 320."""
        pipe = self.pipe(self.arc(), V(0, 0, 1))
        self.assertFailsAt(pipe, V(0, 0, 0), 1e-6, "runs along the binormal", "start")

    def testIssueCaseFails(self):
        """The issue's spine: 30 along Z, a 60 degree corner towards +X, then a B-spline bending
        40 degrees more over 10 mm, B = X: the tangent passes along X in the B-spline, near
        (7.147, 0, 31.92), under every transition. Before, Valid, 403.166 under all three."""
        start = V(0, 0, 30)
        leg = V(math.sin(math.radians(60)), 0, math.cos(math.radians(60)))
        across = V(0, 1, 0).cross(leg).normalize()
        points = [start]
        for i in range(1, 9):
            bend = math.radians(40 * (i - 0.5) / 8)
            points.append(points[-1] + (leg * math.cos(bend) + across * math.sin(bend)) * 1.25)
        end = leg * math.cos(math.radians(40)) + across * math.sin(math.radians(40))
        curve = Part.BSplineCurve()
        curve.interpolate(points, InitialTangent=leg, FinalTangent=end)
        spine = Part.Wire([Part.makeLine(V(0, 0, 0), start), curve.toShape()])
        for transition in ("Transformed", "Right corner", "Round corner"):
            with self.subTest(transition=transition):
                pipe = self.pipe(spine, V(1, 0, 0), Transition=transition)
                self.assertFailsAt(pipe, V(7.147, 0, 31.92), 0.05, "runs along the binormal")
                self.tearDown()
                self.setUp()

    # The tangent near the binormal ----------------------------------------------------------

    def testNearBinormalFolds(self):
        """B within 2 degrees of the arc's tangent at its middle: the square turns about B
        faster than its width allows and folds by about a third of its extent. Before, Valid,
        crossing itself (BOP SelfIntersect)."""
        pipe = self.pipe(self.arc(), nearBinormal(2))
        self.assertFailsAt(pipe, arcPoints(steps=3)[1], 1.0, "folds over itself by")

    def testNearBinormalSmallFoldWarns(self):
        """B within 10 degrees, the 2 x 8 rectangle across the arc's plane: it folds by 0.2 mm of
        its 8.25 mm (2.4 %), under 5 %: the pipe builds with a warning. Before, no warning."""
        pipe = self.pipe(self.arc(), nearBinormal(10), "rectY")
        self.assertSwept(pipe, 16, warns=True)

    def testBinormalTurnsBackFails(self):
        """A 120 degree arc of radius 20 turning from +Z towards -X, B 10 degrees off +Z towards
        +X: the sections stay near-level while the spine turns down, and past 90 degrees they run
        back through the pipe (every point of the profile moves backwards through its plane).
        The status names the first place sampled past it, within a sample's spacing (2.6 mm).
        Before, Valid, a solid that isn't valid."""
        centre = V(-20, 0, 0)
        points = [centre + V(20 * math.cos(a), 0, 20 * math.sin(a)) for a in (0, math.pi / 3, 2 * math.pi / 3)]
        binormal = V(math.sin(math.radians(10)), 0, math.cos(math.radians(10)))
        pipe = self.pipe(Part.Wire([Part.Arc(*points).toShape()]), binormal)
        self.assertFailsAt(pipe, V(-20, 0, 20), 2.7, "edge-on to the section or past")

    # Clear of the binormal: as before -------------------------------------------------------

    def testBinormalClear(self):
        """B within 20 degrees: no fold, the mode's volume, no warning (square and rectangle)."""
        for profile in ("square", "rectY"):
            with self.subTest(profile=profile):
                pipe = self.pipe(self.arc(), nearBinormal(20), profile)
                self.assertSwept(pipe, 16)
                pipe.Shape.check(True)
                self.tearDown()
                self.setUp()

    def testBinormalAxis(self):
        """B = Y, the arc's axis: the profile turns with the arc, 16 x 20 x pi / 2."""
        pipe = self.pipe(self.arc(), V(0, 1, 0))
        self.assertSwept(pipe, 16)
        self.assertAlmostEqual(pipe.Shape.Volume, 16 * 20 * math.pi / 2, delta=1e-3)

    def testOffsetCurveSpineFails(self):
        """The arc offset 1 mm outwards as an offset curve, B = Y (its axis): the fold check bounds
        e's turn only on lines, conics, Bezier curves and B-splines, so the pipe stops with an
        error naming the edge's start, (-1, 0, 0). Before, it was checked by sampling alone (decision
        162)."""
        arc = Part.Arc(*arcPoints())
        edge = Part.OffsetCurve(arc, 1, V(0, 1, 0)).toShape(arc.FirstParameter, arc.LastParameter)
        self.assertLess(edge.Vertexes[0].Point.distanceToPoint(V(-1, 0, 0)), 1e-9)
        pipe = self.pipe(Part.Wire([edge]), V(0, 1, 0))
        self.assertFailsAt(pipe, edge.Vertexes[0].Point, 1e-6, "can't be checked for the section")

    def testZeroBinormalFails(self):
        """A zero binormal: a clear message, not OCCT's "gp_Dir() - input vector has zero norm"."""
        pipe = self.pipe(self.arc(), V(0, 0, 0))
        self.assertFalse(pipe.isValid())
        self.assertIn("needs a non-zero binormal", pipe.getStatusString())

    # ops#458: the binormal in the Body's coordinates ----------------------------------------

    def testBinormalInBodyCoordinates(self):
        """An arc of radius 20 about the origin over a hilltop, from 135 to 45 degrees in XZ, the
        square's sketch at its start square to it (its Placement turned 45 degrees about Y), and
        B = (1, 1, 0) in the Body: the mode's volume, 493.917. Before, the Pipe read B in its own
        placement, the sketch's, and swept another pipe (432.206)."""
        angles = [math.radians(a) for a in (135, 90, 45)]
        spine = Part.Wire([Part.Arc(*[V(20 * math.cos(a), 0, 20 * math.sin(a)) for a in angles]).toShape()])
        edge = spine.Edges[0]
        start = edge.valueAt(edge.FirstParameter)
        tangent = unit(edge.derivative1At(edge.FirstParameter))
        placement = App.Placement(start, App.Rotation(V(0, 0, 1), tangent))
        pipe = self.pipe(spine, unit(V(1, 1, 0)), placement=placement)
        self.assertFalse(pipe.Placement.isIdentity())
        self.assertSwept(pipe, 16, normal=tangent)
        self.assertAlmostEqual(pipe.Shape.Volume, 493.917, delta=1e-2)


def reversedBSpline(curve):
    """The B-spline `curve` running the other way, its geometry the same."""
    knots = list(curve.getKnots())
    curve.buildFromPolesMultsKnots(
        list(curve.getPoles())[::-1],
        list(curve.getMultiplicities())[::-1],
        [knots[0] + knots[-1] - k for k in knots[::-1]],
        False,
        curve.Degree,
        list(curve.getWeights())[::-1],
    )
    return curve


def drawnTheOtherWay(sketch, indices):
    """The sketch's lines and B-splines at `indices` drawn the other way, their ids kept."""
    geometry = sketch.Geometry
    for index in indices:
        curve = geometry[index]
        if curve.TypeId == "Part::GeomLineSegment":
            start, end = V(curve.StartPoint), V(curve.EndPoint)
            curve.StartPoint, curve.EndPoint = V(1e4, 1e4, 0), V(2e4, 2e4, 0)
            curve.StartPoint, curve.EndPoint = end, start
        else:
            reversedBSpline(curve)
    sketch.Geometry = geometry


class TestPipeNamesUnderSpineEdits(unittest.TestCase):
    """Edits of a pipe's spine that leave the solid the same: datum points on every edge and
    vertex of the pipe, then the edit. Each point goes missing, warns, or stays where it was;
    none moves silently."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestPipeSpineEdits")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.InternNames = False
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def pipe(self, profile, path, transition, refine=False):
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (path, [])
        pipe.Transition = transition
        pipe.Refine = refine
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        return pipe

    def attach(self, pipe):
        """A datum point on each edge (its centre) and vertex of the pipe: {point: its place}"""
        points = []
        for kind in ("Edge", "Vertex"):
            for index in range(1, len(elementsOf(pipe.Shape, kind)) + 1):
                point = self.body.newObject("PartDesign::Point", f"On{kind}{index}")
                point.AttachmentSupport = [(pipe, f"{kind}{index}")]
                point.MapMode = "Vertex" if kind == "Vertex" else "CenterOfMass"
                points.append(point)
        self.doc.recompute()
        self.assertEqual([p.Name for p in points if not p.isValid()], [])
        return {point: V(point.Placement.Base) for point in points}

    def assertNoneMovedSilently(
        self, pipe, volume, points, quiet=lambda place: False, skip=lambda place: False
    ):
        """After the edit: the same solid, and no point moved silently; those whose place
        `quiet` holds stayed where they were, valid and without a warning; those whose place
        `skip` holds aren't checked."""
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertAlmostEqual(pipe.Shape.Volume, volume, 4)
        for point, before in points.items():
            if skip(before):
                continue
            levels = [e.get("warning_level") for e in App.getReferenceReport(point)]
            if quiet(before):
                self.assertTrue(point.isValid(), (point.Name, before))
                self.assertFalse(any(levels), (point.Name, before, levels))
            if point.isValid() and not any(levels):
                moved = (point.Placement.Base - before).Length
                self.assertLess(moved, 1e-6, (point.Name, before, point.Placement.Base))

    def closedSpine(self, kind):
        """A closed spine of two edges in the XZ plane, both corners between them:
        - "D": a line up 10 along Z, then a 300-degree arc back to its start;
        - "DBS": the same with the arc a B-spline;
        - "lens": two B-spline arcs up 30 and back."""
        if kind in ("D", "DBS"):
            arc = Part.ArcOfCircle(V(0, 10, 0), V(-18.66025, 5, 0), V(0, 0, 0))
            geometry = [
                Part.LineSegment(V(0, 0, 0), V(0, 10, 0)),
                arc.toBSpline() if kind == "DBS" else arc,
            ]
        else:
            geometry = [
                Part.ArcOfCircle(V(0, 0, 0), V(11.51, 15, 0), V(0, 30, 0)).toBSpline(),
                Part.ArcOfCircle(V(0, 30, 0), V(-11.51, 15, 0), V(0, 0, 0)).toBSpline(),
            ]
        return models.sketch(self.doc, "Path", geometry, self.body, placement=XZ)

    def square(self):
        return models.sketch(self.doc, "Profile", models.rectangle(-1, -1, 1, 1), self.body)

    @staticmethod
    def profileNamed(pipe, profile):
        """The places of the pipe's edges named as the profile's, rounded"""
        own = {
            firstName(profile.Shape, f"Edge{index}")
            for index in range(1, len(profile.Shape.Edges) + 1)
        }
        return sorted(
            tuple(round(c, 6) + 0.0 for c in edge.CenterOfMass)
            for index, edge in enumerate(pipe.Shape.Edges, 1)
            if firstName(pipe.Shape, f"Edge{index}") in own
        )

    def assertProfileNamesAtTheProfile(self, pipe, profile):
        """The square's names are on the square itself, where it lies at the spine's vertex (not
        on a copy turned to an edge's tangent there)."""
        own = sorted(
            tuple(round(c, 6) + 0.0 for c in edge.CenterOfMass) for edge in profile.Shape.Edges
        )
        self.assertEqual(self.profileNamed(pipe, profile), own)

    def testClosedSpineOfTwoEdgesStartsAtTheProfile(self):
        """A closed spine starts at its vertex nearest the profile, whichever way its lines are
        drawn and in whatever order the sketch lists them (ops#469). The square lies at the
        spine's lower vertex. Before, the spine started where the sketch's first line does: drawn
        the other way, the line moved the start, the profile's names and the seam 10 mm to the top
        vertex, and 12 references with them, silently (`work\\pr369-r1v\\closedD_Tr2.out`).
        "Transformed" (the D can't be swept with "Right corner" or "Round corner"), refined and
        not; edits: the line drawn the other way, the arc listed first."""

        def flipLine(path):
            drawnTheOtherWay(path, [0])

        def reorder(path):
            geometry = path.Geometry
            path.Geometry = [geometry[1], geometry[0]]

        for edit in (flipLine, reorder):
            for refine in (False, True):
                self.tearDown()
                self.setUp()
                with self.subTest(edit=edit.__name__, refine=refine):
                    profile = self.square()
                    path = self.closedSpine("D")
                    pipe = self.pipe(profile, path, "Transformed", refine)
                    self.assertProfileNamesAtTheProfile(pipe, profile)
                    volume = pipe.Shape.Volume
                    points = self.attach(pipe)
                    edit(path)
                    self.doc.recompute()
                    self.assertProfileNamesAtTheProfile(pipe, profile)
                    self.assertNoneMovedSilently(pipe, volume, points, lambda place: True)

    def testClosedSpineOfTwoEdgesDrawnTheOtherWay(self):
        """Both edges of a closed spine of two drawn the other way (B-splines, which a sketch can
        reverse): the corners swap ends, which no name of the edges tells from the corners trading
        places. The joint's corner is the one that isn't the spine's start, which lies at the
        profile, so nothing moves (decision 122 (3)). Before, each corner was told by which end of
        each edge it was: all 24 references of the two B-spline arcs with "Right corner" moved 30
        mm, silently, and the joints of the line and B-spline swept "Transformed" broke or moved
        (`work\\pr369-r2v\\lensBS_both_R.out`, `closedBS_both_Tr.out`). Also one edge drawn the
        other way, which broke the joint's references."""
        cases = [
            ("lens", "Right corner", [0, 1]),
            ("lens", "Right corner", [0]),
            ("lens", "Transformed", [0, 1]),
            ("lens", "Transformed", [1]),
            ("DBS", "Transformed", [0, 1]),
            ("DBS", "Transformed", [1]),
        ]
        for kind, transition, flipped in cases:
            self.tearDown()
            self.setUp()
            with self.subTest(spine=kind, transition=transition, flipped=flipped):
                profile = self.square()
                path = self.closedSpine(kind)
                pipe = self.pipe(profile, path, transition)
                named = self.profileNamed(pipe, profile)
                volume = pipe.Shape.Volume
                points = self.attach(pipe)
                stored = [V(v) for v in pipe.SpineStart]
                drawnTheOtherWay(path, flipped)
                self.doc.recompute()
                self.assertEqual(self.profileNamed(pipe, profile), named)
                self.assertNoneMovedSilently(pipe, volume, points, lambda place: True)
                # The stored start, way, end, the other vertex and middle, the profile's two
                # frames and the spine's frame stay as they were
                self.assertEqual(len(pipe.SpineStart), 14)
                for before, after in zip(stored, pipe.SpineStart):
                    self.assertLess((V(after) - before).Length, 1e-6, (stored, pipe.SpineStart))

    def testClosedLensRunsTheStoredWayWhereBothWaysTie(self):
        """The lens's two arcs leave the profile at mirror angles to its normal, so neither way
        leaves more nearly along it: inside a band of 1e-6 the stored way decides (a point of the
        first edge, SpineStart), not the rounding of the two cosines, which an arc drawn the other
        way changes. "Transformed"; each arc and both drawn the other way, and back."""
        for flipped in ([0], [1], [0, 1]):
            self.tearDown()
            self.setUp()
            with self.subTest(flipped=flipped):
                profile = self.square()
                path = self.closedSpine("lens")
                pipe = self.pipe(profile, path, "Transformed")
                named = self.profileNamed(pipe, profile)
                volume = pipe.Shape.Volume
                stored = [V(v) for v in pipe.SpineStart]
                self.assertEqual(len(stored), 14)
                self.assertGreater((stored[1] - stored[0]).Length, 1, stored)
                points = self.attach(pipe)
                for _ in range(2):
                    drawnTheOtherWay(path, flipped)
                    self.doc.recompute()
                    self.assertEqual(self.profileNamed(pipe, profile), named)
                    self.assertNoneMovedSilently(pipe, volume, points, lambda place: True)
                    for before, after in zip(stored, pipe.SpineStart):
                        self.assertLess((V(after) - before).Length, 1e-6, (stored, pipe.SpineStart))

    def testClosedLensArcsTradedWithProfileReparameterisedStops(self):
        """The lens's two arcs trade places (their IDs kept: arc 0 is now the left arc, drawn from
        the bottom vertex up), the lens widens (11.51 to 14) and the profile is reparameterised
        (its placement turned 90 or 180 degrees about its normal, its lines turned back: the same
        square in the body), in one recompute. The turn is about the first arc's chord, so a frame
        of the profile carries the stored start and the other vertex onto themselves, and with two
        edges both ways from the start reach that vertex: the carry took the names' way along the
        left arc, and every reference on the legs followed it there, silently (the review of fork
        PR 383 round 6's third fix, F-1; integration is wrong too). With a frame turned, a spine of
        two edges stops (decision 190)."""
        for degrees in (90, 180):
            self.tearDown()
            self.setUp()
            with self.subTest(degrees=degrees):
                profile = self.square()
                path = self.closedSpine("lens")
                pipe = self.pipe(profile, path, "Transformed")
                back = App.Rotation(V(0, 0, 1), -degrees)
                geometry = profile.Geometry
                for line in geometry:
                    s, e = back.multVec(V(line.StartPoint)), back.multVec(V(line.EndPoint))
                    line.StartPoint, line.EndPoint = V(1e3, 1e3, 0), V(2e3, 2e3, 0)
                    line.StartPoint, line.EndPoint = s, e
                profile.Geometry = geometry
                profile.Placement = App.Placement(V(), App.Rotation(V(0, 0, 1), degrees))
                traded = (
                    Part.ArcOfCircle(V(0, 0, 0), V(-14, 15, 0), V(0, 30, 0)).toBSpline(),
                    Part.ArcOfCircle(V(0, 30, 0), V(14, 15, 0), V(0, 0, 0)).toBSpline(),
                )
                geometry = path.Geometry
                for curve, new in zip(geometry, traded):
                    # Rebuilt in place: the geometry's ID kept
                    curve.buildFromPolesMultsKnots(
                        new.getPoles(),
                        new.getMultiplicities(),
                        new.getKnots(),
                        new.isPeriodic(),
                        new.Degree,
                        new.getWeights(),
                    )
                path.Geometry = geometry
                self.doc.recompute()
                self.assertFalse(pipe.isValid())
                self.assertIn("can't be matched", pipe.getStatusString())

    def testClosedDScaledKeepsItsStartAndWay(self):
        """The D scaled about its start from 10 to 20 (the line lengthened, the arc's radius with
        it), one edit: the fit isn't clear, so the start is taken by the lines' names, and with two
        edges both cyclic orders fit them; the fit's reading tells them apart and keeps the stored
        start and way. Required to agree with one order alone, the pipe stopped (the review of
        fork PR 383 round 6's second fix, T-1; integration is right). From 10 to 11 the fit is
        clear."""
        for length in (20, 11):
            self.tearDown()
            self.setUp()
            with self.subTest(length=length):
                profile = self.square()
                # closedSpine's D, its arc's middle exact: scaled, its ends stay on the line's
                arc = Part.ArcOfCircle(V(0, 10, 0), V(-18.660254037844386, 5, 0), V(0, 0, 0))
                path = models.sketch(
                    self.doc,
                    "Path",
                    [Part.LineSegment(V(0, 0, 0), V(0, 10, 0)), arc],
                    self.body,
                    placement=XZ,
                )
                pipe = self.pipe(profile, path, "Transformed")
                start, way = V(pipe.SpineStart[0]), V(pipe.SpineStart[1])
                self.assertLess(start.Length, 1e-6)
                geometry = path.Geometry
                geometry[0].EndPoint = V(0, length, 0)
                geometry[1].Center = V(-0.8660254037844386 * length, length / 2, 0)
                geometry[1].Radius = length
                path.Geometry = geometry
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertProfileNamesAtTheProfile(pipe, profile)
                self.assertLess(V(pipe.SpineStart[0]).Length, 1e-6)
                # Scaled about the start, the way leaves it in the same direction
                after = V(pipe.SpineStart[1]) - V(pipe.SpineStart[0])
                self.assertLess((after.normalize() - (way - start).normalize()).Length, 1e-6)

    @staticmethod
    def cornerKeysAt(pipe, vertices):
        """{each corner key the pipe's names hold (the hashed key of CornerSource): the indices
        of `vertices` nearest the elements that hold it}"""
        shape = pipe.Shape
        result = {}
        for kind in ("Face", "Edge", "Vertex"):
            for index, element in enumerate(elementsOf(shape, kind), 1):
                name = firstName(shape, f"{kind}{index}")
                keys = set(re.findall(r"(?<![0-9a-f])[0-9a-f]{16}(?![0-9a-f])", name))
                if not keys:
                    continue
                place = element.Point if kind == "Vertex" else element.CenterOfMass
                nearest = min(range(len(vertices)), key=lambda i: (place - vertices[i]).Length)
                for key in keys:
                    result.setdefault(key, set()).add(nearest)
        return result

    def testClosedSpineProfileSlidToTheOtherVertex(self):
        """The D's profile moved from one vertex of the spine to the other, and back. The sweep
        keeps its stored start (SpineStart), so the profile's end names and the corners' keys stay
        where they were, and no reference moves silently. Keyed from the profile's place each
        time, the start's key and the other corner's traded vertices, and the references to the
        joints there went loud (the review of `notes\\naming-class-B.md` round 1, CC1). From
        z = 0 and from z = 10; with the square and with a round hole in it."""
        corners = [V(0, 0, 0), V(0, 0, 10)]
        hole = models.rectangle(-1, -1, 1, 1) + [Part.Circle(V(0, 0, 0), V(0, 0, 1), 0.4)]
        for start in (0, 1):
            for holed in (False, True):
                self.tearDown()
                self.setUp()
                with self.subTest(start=corners[start], hole=holed):
                    profile = models.sketch(
                        self.doc, "Profile", hole if holed else models.rectangle(-1, -1, 1, 1), self.body
                    )
                    profile.Placement = App.Placement(corners[start], App.Rotation())
                    path = self.closedSpine("D")
                    pipe = self.pipe(profile, path, "Transformed")
                    volume = pipe.Shape.Volume
                    named = self.profileNamed(pipe, profile)
                    keys = self.cornerKeysAt(pipe, corners)
                    self.assertTrue(keys)
                    points = self.attach(pipe)
                    at = start
                    for _ in range(2):
                        at = 1 - at
                        profile.Placement = App.Placement(corners[at], App.Rotation())
                        self.doc.recompute()
                        self.assertEqual(self.profileNamed(pipe, profile), named)
                        for key, where in self.cornerKeysAt(pipe, corners).items():
                            if key in keys:
                                self.assertLessEqual(where, keys[key], key)
                        self.assertNoneMovedSilently(pipe, volume, points)

    def ring(self, start, profileZ, link=None):
        """A Right corner pipe of a 2 x 2 square, at height `profileZ` on the left leg of a closed
        ring of four lines (a 30 x 20 rectangle in the XZ plane), the ring drawn from its corner
        `start` (0 bottom left, then counterclockwise as drawn: top left, top right, bottom
        right). With `link`, that is the pipe's Profile (the square is returned as built)."""
        corners = [(0, 0), (0, 20), (30, 20), (30, 0)]
        corners = corners[start:] + corners[:start]
        lines = [
            Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in zip(corners, corners[1:] + corners[:1])
        ]
        path = models.sketch(self.doc, "Path", lines, self.body, placement=XZ)
        if link is not None:
            return None, self.pipe(link, path, "Right corner")
        profile = self.square()
        profile.Placement = App.Placement(V(0, 0, profileZ), App.Rotation())
        return profile, self.pipe(profile, path, "Right corner")

    def testClosedRingProfileSlidAlongALeg(self):
        """The ring's profile moved along its leg past the leg's middle (from 4 to 16, from 9 to
        11): the solid is the same, and no reference moves. The sweep starts where it was
        stored; started each time at the vertex nearest the profile, it moved to the leg's other
        vertex, and the profile's names went from the elements at the first to those at the
        second, silently (the review of fork PR 383, round 1:
        `work\\pr383-r1\\cases\\pr383_closed_ring.py`)."""
        for before, after in ((4, 16), (9, 11)):
            self.tearDown()
            self.setUp()
            with self.subTest(before=before, after=after):
                profile, pipe = self.ring(0, before)
                volume = pipe.Shape.Volume
                points = self.attach(pipe)
                profile.Placement = App.Placement(V(0, 0, after), App.Rotation())
                self.doc.recompute()
                self.assertNoneMovedSilently(pipe, volume, points)

    def testClosedRingTiedStartIsKept(self):
        """The ring drawn from its top right corner, the profile at the middle of its left leg, so
        both left corners lie equally near: the start chosen is stored, and recomputed with
        nothing changed, the pipe keeps it, and every reference stays where it was, valid and
        without a warning. The drawn start, no tied vertex, was stored, and the next recompute
        moved the start to a tied one: 4 references broke (the review of fork PR 383, round 1)."""
        profile, pipe = self.ring(2, 10)
        volume = pipe.Shape.Volume
        stored = list(pipe.SpineStart)
        points = self.attach(pipe)
        pipe.touch()
        self.doc.recompute()
        self.assertEqual(list(pipe.SpineStart), stored)
        self.assertNoneMovedSilently(pipe, volume, points, lambda place: True)

    def testClosedRingStartKeptThroughAnOpenSpine(self):
        """The ring's profile moved along its leg past the leg's middle (4 to 16), then the spine
        opened for one recompute and closed again: the bottom line's end moved off the bottom left
        corner and back, or the Spine's bottom edge left out and picked again (as the task panel
        does it). The solid is as built, and no reference moves: the closed spine's start is
        stored apart (SpineStart), for its input, and the open spine's recompute leaves it. Stored
        in SpineEnds, the open spine's ends replaced it, the start was taken from the profile
        again, and 6 references at the bottom left went to the top left, silently (the review of
        fork PR 383, round 2: `work\\pr383-r2\\cases\\pr383r2_closed.py`). The same for a
        recompute in Multisection mode and back, and for the same spine picked anew: its four
        edges listed, or an equal copy of the sketch, where a new input's start was taken from the
        profile (the cloud reading review of round 2, N1, N2)."""

        def moveTheLine(pipe, path):
            for end in (V(5, -5, 0), V(0, 0, 0)):
                geometry = path.Geometry
                geometry[3].EndPoint = end
                path.Geometry = geometry
                self.doc.recompute()

        def leaveTheEdgeOut(pipe, path):
            for edges in (["Edge1", "Edge2", "Edge3"], ["Edge1", "Edge2", "Edge3", "Edge4"]):
                pipe.Spine = (path, edges)
                self.doc.recompute()

        def multisectionAndBack(pipe, path):
            section = models.sketch(self.doc, "Section", models.rectangle(-1, -1, 1, 1), self.body)
            section.Placement = App.Placement(V(0, 0, 18), App.Rotation())
            pipe.Transformation = "Multisection"
            pipe.Sections = [section]
            self.doc.recompute()
            pipe.Sections = []
            pipe.Transformation = "Constant"
            self.doc.recompute()

        def pickTheEdges(pipe, path):
            pipe.Spine = (path, ["Edge1", "Edge2", "Edge3", "Edge4"])
            self.doc.recompute()

        def relinkToACopy(pipe, path):
            copy = models.sketch(self.doc, "Copy", path.Geometry, self.body, placement=XZ)
            pipe.Spine = (copy, [])
            self.doc.recompute()

        for edit in (moveTheLine, leaveTheEdgeOut, multisectionAndBack, pickTheEdges, relinkToACopy):
            self.tearDown()
            self.setUp()
            with self.subTest(edit=edit.__name__):
                profile, pipe = self.ring(0, 4)
                path = pipe.Spine[0]
                if edit is leaveTheEdgeOut:
                    pipe.Spine = (path, ["Edge1", "Edge2", "Edge3", "Edge4"])
                    self.doc.recompute()
                volume = pipe.Shape.Volume
                points = self.attach(pipe)
                profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
                self.doc.recompute()
                edit(pipe, path)
                self.assertNoneMovedSilently(pipe, volume, points)

    RING_CORNERS = [V(0, 0, 0), V(0, 0, 20), V(30, 0, 20), V(30, 0, 0)]

    def testClosedRingStartKeptThroughAnotherSpine(self):
        """The ring's profile moved along its leg past the leg's middle (4 to 16), then the Spine
        set to another closed ring elsewhere (the profile moved onto it) and back (the profile
        too): the solid is as before, the corners' keys are where they were, and no reference
        moves. With one stored start, the other ring's replaced the first's, the start came back
        from the profile, at the top left, and the 4 references at the bottom left went there,
        silently (the cloud reading review of fork PR 383 round 3, F1). The other ring: a copy of
        the sketch 50 along y; a second ring in the same sketch, 50 along x (Edge1-4, then
        Edge5-8); the copy, the change undone after its recompute, which the undo doesn't record.
        Set to the other ring, which has no start stored, the pipe decides as a new one does, and
        warns."""

        def otherSketch(path):
            other = models.sketch(
                self.doc,
                "Other",
                path.Geometry,
                self.body,
                placement=App.Placement(V(0, 50, 0), XZ.Rotation),
            )
            return (other, []), V(0, 50, 0)

        def otherLoop(path):
            return (path, ["Edge5", "Edge6", "Edge7", "Edge8"]), V(50, 0, 0)

        for other, undone in ((otherSketch, False), (otherLoop, False), (otherSketch, True)):
            self.tearDown()
            self.setUp()
            with self.subTest(other=other.__name__, undone=undone):
                profile, pipe = self.ring(0, 4)
                path = pipe.Spine[0]
                spine = (path, [])
                if other is otherLoop:
                    for line in path.Geometry:
                        shift = V(50, 0, 0)
                        path.addGeometry(
                            Part.LineSegment(line.StartPoint + shift, line.EndPoint + shift)
                        )
                    spine = (path, ["Edge1", "Edge2", "Edge3", "Edge4"])
                    pipe.Spine = spine
                    self.doc.recompute()
                volume = pipe.Shape.Volume
                points = self.attach(pipe)
                profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
                self.doc.recompute()
                keys = self.cornerKeysAt(pipe, self.RING_CORNERS)
                self.assertTrue(keys)
                elsewhere, shift = other(path)
                if undone:
                    self.doc.UndoMode = 1
                    self.doc.openTransaction("Other")
                pipe.Spine = elsewhere
                profile.Placement = App.Placement(V(0, 0, 16) + shift, App.Rotation())
                if undone:
                    self.doc.commitTransaction()
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertIn("Warning", pipe.State)
                if undone:
                    self.doc.undo()
                    self.assertEqual(pipe.Spine[0], path)
                else:
                    pipe.Spine = spine
                    profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
                self.doc.recompute()
                self.assertNotIn("Warning", pipe.State)
                self.assertEqual(self.cornerKeysAt(pipe, self.RING_CORNERS), keys)
                self.assertNoneMovedSilently(pipe, volume, points)

    def testClosedRingStartKeptWhenTheSpineIsRenumberedAndMoved(self):
        """The ring's profile moved along its leg past the leg's middle (4 to 16), then in one
        recompute the Spine's edges renumbered and the ring's right leg moved from x = 30 to 32:
        the left leg and its corners don't move, so neither do their keys nor the references
        there. The input was told by the indices the naming refresh writes in the link: it changed
        with the renumber, the moved leg kept the stored start from lying in place, the start came
        back from the profile, at the top left, and the references at the bottom left went there,
        silently (the cloud reading review of fork PR 383 round 3, F2). Renumbered: a line before
        the ring deleted (the Spine lists the ring's edges); the Spine's whole sketch set to its
        edges listed."""

        def ring(extra):
            corners = [(0, 0), (0, 20), (30, 20), (30, 0)]
            lines = [
                Part.LineSegment(V(*a, 0), V(*b, 0))
                for a, b in zip(corners, corners[1:] + corners[:1])
            ]
            if extra:
                lines.insert(0, Part.LineSegment(V(-20, 0, 0), V(-20, 10, 0)))
            return models.sketch(self.doc, "Path", lines, self.body, placement=XZ)

        def moveTheRightLeg(path, first):
            geometry = path.Geometry
            geometry[first].EndPoint = V(32, 20, 0)
            geometry[first + 1].StartPoint = V(32, 20, 0)
            geometry[first + 1].EndPoint = V(32, 0, 0)
            geometry[first + 2].StartPoint = V(32, 0, 0)
            path.Geometry = geometry

        for listed in (False, True):
            self.tearDown()
            self.setUp()
            with self.subTest(edit="spine listed" if listed else "line deleted"):
                path = ring(not listed)
                profile = self.square()
                profile.Placement = App.Placement(V(0, 0, 4), App.Rotation())
                pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
                pipe.Profile = profile
                pipe.Spine = (path, []) if listed else (path, ["Edge2", "Edge3", "Edge4", "Edge5"])
                pipe.Transition = "Right corner"
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                points = self.attach(pipe)
                profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
                self.doc.recompute()
                keys = self.cornerKeysAt(pipe, self.RING_CORNERS)
                self.assertTrue(keys)
                if listed:
                    pipe.Spine = (path, ["Edge1", "Edge2", "Edge3", "Edge4"])
                    moveTheRightLeg(path, 1)
                else:
                    path.delGeometry(0)
                    moveTheRightLeg(path, 1)
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertEqual(sorted(pipe.Spine[1]), ["Edge1", "Edge2", "Edge3", "Edge4"])
                self.assertNotIn("Warning", pipe.State)
                moved = self.RING_CORNERS[:2] + [V(32, 0, 20), V(32, 0, 0)]
                self.assertEqual(self.cornerKeysAt(pipe, moved), keys)
                # The vertices on the left, which didn't move
                for point, before in points.items():
                    levels = [e.get("warning_level") for e in App.getReferenceReport(point)]
                    if before.x > 1 or not point.Name.startswith("OnVertex"):
                        continue
                    self.assertTrue(point.isValid() and not any(levels), (point.Name, before))
                    distance = (point.Placement.Base - before).Length
                    self.assertLess(distance, 1e-6, (point.Name, before))

    def testClosedRingWithALineDrawnAnewWarns(self):
        """The ring's edges listed in the Spine, its profile moved along its leg past the leg's
        middle (4 to 16), then in one recompute its top line deleted and drawn again (a new line
        of the sketch), its right leg moved from x = 30 to 32, and the Spine's edges picked again:
        another input, whose stored start doesn't lie on the spine, so the start isn't known for
        certain. The record of the same sketch, which shares three of the ring's lines, is read,
        and the pipe warns (decision 150): the keys of the bottom corners, between lines kept,
        stay where they were (the top corners' keys hold the new line's name). The whole sketch
        as the Spine is one input whatever its lines (ops#379), and keeps its start quietly."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        pipe.Spine = (path, ["Edge1", "Edge2", "Edge3", "Edge4"])
        profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
        self.doc.recompute()
        keys = self.cornerKeysAt(pipe, self.RING_CORNERS)
        self.assertTrue(keys)
        # Drawn before the old one is deleted, the new line takes a new ID (after, it takes the
        # deleted one's, the lowest free, and is the same input)
        path.addGeometry(Part.LineSegment(V(0, 20, 0), V(32, 20, 0)))
        path.delGeometry(1)
        geometry = path.Geometry
        geometry[1].StartPoint = V(32, 20, 0)
        geometry[1].EndPoint = V(32, 0, 0)
        geometry[2].StartPoint = V(32, 0, 0)
        path.Geometry = geometry
        pipe.Spine = (path, ["Edge1", "Edge2", "Edge3", "Edge4"])
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertIn("Warning", pipe.State)
        moved = self.RING_CORNERS[:2] + [V(32, 0, 20), V(32, 0, 0)]
        after = self.cornerKeysAt(pipe, moved)
        bottom = {key: where for key, where in keys.items() if where & {0, 3}}
        self.assertTrue(bottom)
        self.assertEqual({key: after.get(key) for key in bottom}, bottom)

    LEGS = {"left": V(0, 0, 10), "top": V(15, 0, 20), "right": V(30, 0, 10), "bottom": V(15, 0, 0)}

    def ringNames(self, pipe):
        """The names of the ring's faces and edges, by where they lie: {leg or corner index: set}"""
        result = {}
        shape = pipe.Shape
        for kind in ("Face", "Edge"):
            for index, element in enumerate(elementsOf(shape, kind), 1):
                place = element.CenterOfMass
                corner = min(range(4), key=lambda i: (place - self.RING_CORNERS[i]).Length)
                if (place - self.RING_CORNERS[corner]).Length < 2:
                    where = corner
                else:
                    where = min(self.LEGS, key=lambda leg: (place - self.LEGS[leg]).Length)
                result.setdefault(where, set()).add(firstName(shape, f"{kind}{index}"))
        return result

    def redrawRing(self, path, corners):
        """The ring's four lines (IDs kept) moved onto the loop through `corners` (sketch
        coordinates), line i from corners[i] to the next: first out of the way, so no end lands on
        another line's end"""
        geometry = path.Geometry
        for i in range(4):
            geometry[i].StartPoint = V(100 + 10 * i, 100, 0)
            geometry[i].EndPoint = V(105 + 10 * i, 105, 0)
        for i in range(4):
            geometry[i].StartPoint = V(*corners[i], 0)
            geometry[i].EndPoint = V(*corners[(i + 1) % 4], 0)
        path.Geometry = geometry

    def assertLegsRenamed(self, before, after, legs):
        """`legs` named anew (no name they had, a `PLM` source), the other legs as they were"""
        for leg in self.LEGS:
            if leg in legs:
                self.assertFalse(after[leg] & before[leg], (leg, after[leg] & before[leg]))
                self.assertTrue(all("PLM" in name for name in after[leg]), (leg, after[leg]))
            else:
                self.assertEqual(after[leg], before[leg], leg)

    RING = [(0, 0), (0, 20), (30, 20), (30, 0)]

    def testClosedRingLineMovedToAnotherLegRenamesBothLegs(self):
        """The ring's top and bottom lines traded places (each line's points moved onto the other
        leg, IDs kept): the solid is the same, and each of the two legs is its place named by
        another line. Their faces and lateral edges, and their corners' joints, are named anew
        (a `PLM` source of the stored and the current line), the left and right legs as built,
        and the record keeps the lines it stored. Named by their lines, the top leg's references
        went to the bottom leg and back, silently (K4b's `RingLinesSwapped` and ring cases,
        `notes\\naming-class-B.md` 9). The right leg then lengthened keeps the renamed names; the
        lines traded back give the names as built."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        volume = pipe.Shape.Volume
        before = self.ringNames(pipe)
        stored = list(pipe.SpineStartNames)
        self.assertEqual(len(stored), 4)
        geometry = path.Geometry
        geometry[1].StartPoint, geometry[1].EndPoint = V(300, 0, 0), V(300, 5, 0)
        geometry[3].StartPoint, geometry[3].EndPoint = V(400, 0, 0), V(400, 5, 0)
        geometry[1].StartPoint, geometry[1].EndPoint = V(30, 0, 0), V(0, 0, 0)
        geometry[3].StartPoint, geometry[3].EndPoint = V(0, 20, 0), V(30, 20, 0)
        path.Geometry = geometry
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertAlmostEqual(pipe.Shape.Volume, volume, 6)
        swapped = self.ringNames(pipe)
        self.assertLegsRenamed(before, swapped, ("top", "bottom"))
        # The joints at the four corners, each a corner of the top or bottom leg (the profile's
        # own names, on the start's section, stay)
        own = {firstName(profile.Shape, f"Edge{i}") for i in range(1, 5)}
        for corner in range(4):
            self.assertFalse((swapped[corner] & before[corner]) - own, corner)
        self.assertEqual(list(pipe.SpineStartNames), stored)
        # The right leg lengthened: the renamed names stay
        geometry = path.Geometry
        geometry[1].StartPoint = V(32, 0, 0)
        geometry[2].StartPoint, geometry[2].EndPoint = V(32, 20, 0), V(32, 0, 0)
        geometry[3].EndPoint = V(32, 20, 0)
        path.Geometry = geometry
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        lengthened = self.ringNames(pipe)
        for leg in ("top", "bottom", "left"):
            self.assertEqual(lengthened[leg], swapped[leg], leg)
        # Traded back, the right leg as built: the names as built
        geometry = path.Geometry
        geometry[1].StartPoint, geometry[1].EndPoint = V(300, 0, 0), V(300, 5, 0)
        geometry[3].StartPoint, geometry[3].EndPoint = V(400, 0, 0), V(400, 5, 0)
        geometry[2].StartPoint, geometry[2].EndPoint = V(30, 20, 0), V(30, 0, 0)
        geometry[1].StartPoint, geometry[1].EndPoint = V(0, 20, 0), V(30, 20, 0)
        geometry[3].StartPoint, geometry[3].EndPoint = V(30, 0, 0), V(0, 0, 0)
        path.Geometry = geometry
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(self.ringNames(pipe), before)
        self.assertEqual(list(pipe.SpineStartNames), stored)

    def testClosedRingRedrawnFromAnotherStart(self):
        """The ring redrawn from its top left corner, each line on the next leg (IDs kept: K4b's
        `RingStartMoved`), and the profile slid along its leg (4 to 16): the solid is the same,
        the stored start is kept, and every leg is renamed, since each place now holds another
        place's line. Named by their lines, every reference went one leg on, silently."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        volume = pipe.Shape.Volume
        before = self.ringNames(pipe)
        start = V(pipe.SpineStart[0])
        self.redrawRing(path, self.RING[1:] + self.RING[:1])
        profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertAlmostEqual(pipe.Shape.Volume, volume, 6)
        self.assertLess((V(pipe.SpineStart[0]) - start).Length, 1e-9)
        self.assertLegsRenamed(before, self.ringNames(pipe), tuple(self.LEGS))

    def testClosedRingTurnedByItsSymmetryRenames(self):
        """The ring redrawn from its opposite corner, each line on the opposite leg (K4b's
        `RingStartMovedTwice`): the loop as drawn is the ring turned by its symmetry. Every leg
        is renamed: the names don't follow the lines across (the symmetry's reading), nor stay
        silently (the place's), since the two readings can't be told apart (decision 150)."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        before = self.ringNames(pipe)
        self.redrawRing(path, self.RING[2:] + self.RING[:2])
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertLegsRenamed(before, self.ringNames(pipe), tuple(self.LEGS))

    def testClosedRingLineRedrawnIsNew(self):
        """The ring's top line deleted and drawn again (drawn first, so it takes a new ID): the
        top leg is named from the new line, without a `PLM` source; the record takes the new
        line's name at the top's place; the other legs keep their names."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        before = self.ringNames(pipe)
        stored = list(pipe.SpineStartNames)
        path.addGeometry(Part.LineSegment(V(0, 20, 0), V(30, 20, 0)))
        path.delGeometry(1)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        after = self.ringNames(pipe)
        self.assertFalse(after["top"] & before["top"])
        self.assertFalse(any("PLM" in name for name in after["top"]), after["top"])
        for leg in ("left", "right", "bottom"):
            self.assertEqual(after[leg], before[leg], leg)
        names = list(pipe.SpineStartNames)
        self.assertEqual([i for i in range(4) if names[i] != stored[i]], [1])

    def testClosedRingRenamedLegStableAfterAnotherLegsLineIsRedrawn(self):
        """The ring's top and bottom lines traded places, then the line now on top deleted and
        drawn again (a new ID): the bottom leg keeps its renamed names on a recompute with no
        edit. The record took the new line's name at the top's place, so the line stored there,
        still at the bottom, was no longer stored anywhere, and the bottom leg went back to the
        plain names the top leg had as built (the pre-push review of round 4, T1)."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        geometry = path.Geometry
        geometry[1].StartPoint, geometry[1].EndPoint = V(300, 0, 0), V(300, 5, 0)
        geometry[3].StartPoint, geometry[3].EndPoint = V(400, 0, 0), V(400, 5, 0)
        geometry[1].StartPoint, geometry[1].EndPoint = V(30, 0, 0), V(0, 0, 0)
        geometry[3].StartPoint, geometry[3].EndPoint = V(0, 20, 0), V(30, 20, 0)
        path.Geometry = geometry
        self.doc.recompute()
        path.addGeometry(Part.LineSegment(V(0, 20, 0), V(30, 20, 0)))
        path.delGeometry(3)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        redrawn = self.ringNames(pipe)
        self.assertTrue(all("PLM" in name for name in redrawn["bottom"]), redrawn["bottom"])
        pipe.touch()
        self.doc.recompute()
        self.assertEqual(self.ringNames(pipe), redrawn)

    def placesByName(self, pipe):
        """Where the pipe's faces, edges and vertices lie, by name: {name: [places]}"""
        result = {}
        shape = pipe.Shape
        for kind in ("Face", "Edge", "Vertex"):
            for index, element in enumerate(elementsOf(shape, kind), 1):
                result.setdefault(firstName(shape, f"{kind}{index}"), []).append(V(place(element)))
        return result

    def assertNamesFollow(self, before, after, motion):
        """Each name of `before` (placesByName) lies at its places moved by `motion`, and the pipe
        has no other name"""
        self.assertEqual(set(after), set(before))
        for name, places in before.items():
            self.assertEqual(len(after[name]), len(places), name)
            for at in places:
                moved = motion.multVec(at)
                self.assertTrue(
                    any((p - moved).Length < 1e-6 for p in after[name]), (name, at, after[name])
                )

    def testClosedRingTurnedWithAttachedProfileKeepsTheStart(self):
        """The ring and its profile (at the bottom left corner) turned about Z, 120 and 150
        degrees: with the profile sketch attached to the XY plane (its offset turned), after a
        base feature (a Pad of a circle about Z, which the turn leaves as it was), or with the
        profile a face of a Pad of the square (its sketch attached, its offset turned). The
        pipe's own frame (its base's placement, or the profile's support's) doesn't turn, nor
        does the Pad's; the profile's geometry does. Read in the body, the start went to the
        vertex a translation fit picked (the bottom right), and the profile's names at the start
        with it, silently (the review of fork PR 383 round 4, R1; the face, its pre-push review
        of round 5, T1); read in the profile's turned frame alone, the loop in place there stood
        for other reasons than its motion too (R6J-1), and fork PR 383 stopped. The whole model
        turned as one piece (decision 212): the profile's geometry frame, the spine's frame and
        the stored points on the spine all moved by one turn, and the lines at the turned places
        are those stored, so the start and every name follow the turn (ops#546,
        `notes\\naming-class-D.md` 11.2's Pipe rung)."""
        for kind, turn in (("attached", 120), ("attached", 150), ("base", 120), ("face", 120)):
            self.tearDown()
            self.setUp()
            with self.subTest(kind=kind, turn=turn):
                xy = [
                    f
                    for f in self.body.Origin.OriginFeatures
                    if "XY_Plane" in (getattr(f, "Role", ""), f.Name)
                ][0]
                if kind == "base":
                    circle = [Part.Circle(V(0, 0, 0), V(0, 0, 1), 3)]
                    pad = models.pad(self.body, models.sketch(self.doc, "Base", circle, self.body), 3)
                    self.doc.recompute()
                    self.assertTrue(pad.isValid(), pad.getStatusString())
                if kind == "face":
                    # A Pad of the square, 1 down from the XY plane, inside the pipe's corner:
                    # the pipe sweeps its top face
                    profile = self.square()
                    profile.AttachmentSupport = [(xy, "")]
                    profile.MapMode = "FlatFace"
                    pad = models.pad(self.body, profile, 1)
                    pad.Reversed = True
                    self.doc.recompute()
                    self.assertTrue(pad.isValid(), pad.getStatusString())
                    top = [
                        f"Face{i}"
                        for i, f in enumerate(pad.Shape.Faces, 1)
                        if abs(f.CenterOfMass.z) < 1e-9 and abs(f.normalAt(0, 0).z) > 0.99
                    ]
                    _, pipe = self.ring(0, 0, (pad, top))
                else:
                    profile, pipe = self.ring(0, 0)
                path = pipe.Spine[0]
                offset = App.Placement(profile.Placement)
                if kind == "attached":
                    profile.AttachmentSupport = [(xy, "")]
                    profile.MapMode = "FlatFace"
                    profile.AttachmentOffset = offset
                    self.doc.recompute()
                    self.assertTrue(pipe.isValid(), pipe.getStatusString())
                before = self.placesByName(pipe)
                start, following = V(pipe.SpineStart[0]), V(pipe.SpineStart[3])
                rotation = App.Rotation(V(0, 0, 1), turn)
                path.Placement = App.Placement(V(), rotation.multiply(XZ.Rotation))
                turned = App.Placement(V(), rotation).multiply(offset)
                if kind in ("attached", "face"):
                    profile.AttachmentOffset = turned
                else:
                    profile.Placement = turned
                self.doc.recompute()
                if kind == "face" and not pipe.isValid():
                    # A face profile's own reference may break first: its Pad moved as one piece,
                    # a twin where its face was (ops#557, decisions 211, 236 and 237)
                    self.assertRegex(
                        pipe.getStatusString(), "can't be matched|Missing face reference"
                    )
                    continue
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertNotIn("Warning", pipe.State)
                self.assertLess((V(pipe.SpineStart[0]) - rotation.multVec(start)).Length, 1e-6)
                self.assertLess(
                    (V(pipe.SpineStart[3]) - rotation.multVec(following)).Length, 1e-6
                )
                # The base's cylinder doesn't turn; everything else turned as one piece
                if kind != "base":
                    self.assertNamesFollow(
                        before, self.placesByName(pipe), App.Placement(V(), rotation)
                    )

    def testClosedRingTurnedWithItsProfileResizedKeepsTheStart(self):
        """The ring and its profile turned 120 degrees about Z while the profile's square grows
        about its centre (2 x 2 to 3 x 3, its lines' IDs kept): the profile a sketch, or a face of
        a Pad of the sketch (its offset turned). A frame at the profile's first point and towards
        its next one moved with the resize, the ring was read in the body, and the start went to
        the bottom right corner silently (the second pre-push review of fork PR 383 round 5, F1);
        fork PR 383 stopped. The profile's geometry frame (at its middle, towards its first point)
        turns with the ring as the square grows about it, the spine's frame and the stored points
        on the spine moved by the same turn: the start follows, and the pipe computes on the
        bigger square (ops#546, `notes\\naming-class-D.md` 11.5)."""
        for kind in ("sketch", "face"):
            self.tearDown()
            self.setUp()
            with self.subTest(kind=kind):
                if kind == "face":
                    xy = [
                        f
                        for f in self.body.Origin.OriginFeatures
                        if "XY_Plane" in (getattr(f, "Role", ""), f.Name)
                    ][0]
                    profile = self.square()
                    profile.AttachmentSupport = [(xy, "")]
                    profile.MapMode = "FlatFace"
                    pad = models.pad(self.body, profile, 0.5)
                    pad.Reversed = True
                    self.doc.recompute()
                    top = [
                        f"Face{i}"
                        for i, f in enumerate(pad.Shape.Faces, 1)
                        if abs(f.CenterOfMass.z) < 1e-9 and abs(f.normalAt(0, 0).z) > 0.99
                    ]
                    _, pipe = self.ring(0, 0, (pad, top))
                else:
                    profile, pipe = self.ring(0, 0)
                volume = pipe.Shape.Volume
                start, following = V(pipe.SpineStart[0]), V(pipe.SpineStart[3])
                rotation = App.Rotation(V(0, 0, 1), 120)
                geometry = profile.Geometry
                for line in geometry:
                    line.StartPoint, line.EndPoint = line.StartPoint * 1.5, line.EndPoint * 1.5
                profile.Geometry = geometry
                pipe.Spine[0].Placement = App.Placement(V(), rotation.multiply(XZ.Rotation))
                turned = App.Placement(V(), rotation)
                if kind == "face":
                    profile.AttachmentOffset = turned
                else:
                    profile.Placement = turned
                self.doc.recompute()
                if kind == "face" and not pipe.isValid():
                    # The face profile's own reference may break first: the Pad's face turned in
                    # place, where it was (ops#557's frame rule, decisions 211, 236 and 237)
                    self.assertRegex(
                        pipe.getStatusString(), "can't be matched|Missing face reference"
                    )
                    continue
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertNotIn("Warning", pipe.State)
                self.assertGreater(pipe.Shape.Volume, volume)
                self.assertLess((V(pipe.SpineStart[0]) - rotation.multVec(start)).Length, 1e-6)
                self.assertLess(
                    (V(pipe.SpineStart[3]) - rotation.multVec(following)).Length, 1e-6
                )

    def testClosedRingTurnedAboutItsCentreKeepsTheStart(self):
        """The ring and its profile turned half a turn about the ring's centre, normal to its
        plane: the ring lies on itself, each line on the opposite leg. In place in the body, the
        record was read there and every leg renamed through the PLM sections, and the start
        stayed at the bottom left corner, now the top right line's place (`RingTurned180AboutCentre`,
        `notes\\naming-class-D.md` 11.9 F3). The spine's frame tells the whole model turned from
        the profile turned alone: the start and every name follow the turn (ops#546)."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        before = self.placesByName(pipe)
        start, following = V(pipe.SpineStart[0]), V(pipe.SpineStart[3])
        motion = App.Placement(V(), App.Rotation(V(0, 1, 0), 180), V(15, 0, 10))
        path.Placement = motion.multiply(path.Placement)
        profile.Placement = motion.multiply(profile.Placement)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertNotIn("Warning", pipe.State)
        self.assertLess((V(pipe.SpineStart[0]) - motion.multVec(start)).Length, 1e-6)
        self.assertLess((V(pipe.SpineStart[3]) - motion.multVec(following)).Length, 1e-6)
        self.assertNamesFollow(before, self.placesByName(pipe), motion)
        # The next recompute reads the record it stored, in place, and changes nothing
        after = self.placesByName(pipe)
        stored = list(pipe.SpineStart)
        pipe.touch()
        self.doc.recompute()
        self.assertEqual(list(pipe.SpineStart), stored)
        self.assertNamesFollow(after, self.placesByName(pipe), App.Placement())

    def testClosedRingTurnedWithItsLinesTradedStopsOrRenames(self):
        """The ring's top and bottom lines traded (each line's points moved onto the other leg,
        IDs kept) and the whole model turned in the same recompute: 120 degrees about Z, or half a
        turn about the ring's centre (onto itself). At the turned places, two of the four lines
        aren't those stored (`RingTurnedAndSwapped`): not a turn of the whole model, and the rung
        doesn't read it. Turned 120 degrees, the pipe stops (decision 195); onto itself, the ring
        is in place in the body, read there, and the legs whose line changed are renamed. Neither
        follows the names silently."""
        for angle in (120, 180):
            self.tearDown()
            self.setUp()
            with self.subTest(angle=angle):
                profile, pipe = self.ring(0, 4)
                path = pipe.Spine[0]
                before = self.ringNames(pipe)
                geometry = path.Geometry
                geometry[1].StartPoint, geometry[1].EndPoint = V(300, 0, 0), V(300, 5, 0)
                geometry[3].StartPoint, geometry[3].EndPoint = V(400, 0, 0), V(400, 5, 0)
                geometry[1].StartPoint, geometry[1].EndPoint = V(30, 0, 0), V(0, 0, 0)
                geometry[3].StartPoint, geometry[3].EndPoint = V(0, 20, 0), V(30, 20, 0)
                path.Geometry = geometry
                if angle == 180:
                    motion = App.Placement(V(), App.Rotation(V(0, 1, 0), 180), V(15, 0, 10))
                else:
                    motion = App.Placement(V(), App.Rotation(V(0, 0, 1), angle))
                path.Placement = motion.multiply(path.Placement)
                profile.Placement = motion.multiply(profile.Placement)
                self.doc.recompute()
                if angle != 180:
                    self.assertFalse(pipe.isValid())
                    self.assertIn("can't be matched", pipe.getStatusString())
                    continue
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                # The top and bottom places hold their stored lines again (traded, then turned
                # half a turn); the left and right each hold the other's
                self.assertLegsRenamed(before, self.ringNames(pipe), ("left", "right"))

    def testClosedRingTurnedInTwoRecomputesKeepsTheStart(self):
        """The ring's spine turned 120 degrees about Z alone (the pipe stops: the profile didn't
        turn), then its profile by the same turn. The record is written only when the pipe
        computes, so the second recompute reads the record from before the stop: the whole model
        turned, and the start follows without a reset (`notes\\naming-class-D.md` 11.9 F3)."""
        profile, pipe = self.ring(0, 0)
        path = pipe.Spine[0]
        before = self.placesByName(pipe)
        start = V(pipe.SpineStart[0])
        motion = App.Placement(V(), App.Rotation(V(0, 0, 1), 120))
        path.Placement = motion.multiply(path.Placement)
        self.doc.recompute()
        self.assertFalse(pipe.isValid())
        profile.Placement = motion.multiply(profile.Placement)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertNotIn("Warning", pipe.State)
        self.assertLess((V(pipe.SpineStart[0]) - motion.multVec(start)).Length, 1e-6)
        self.assertNamesFollow(before, self.placesByName(pipe), motion)

    def testClosedRingTurnedWithAnotherEditStops(self):
        """The ring and its profile (at the bottom left corner) turned about Z while something
        else changes in the same recompute: the ring's right line moved out (x = 30 to 34), with
        the profile a sketch or a face of a Pad of the square (its offset turned), or that face
        stretched (its square 2 x 3); turned 120 degrees, or 180 (the ring's own symmetry: turned
        by half a turn, it lies on its mirror image, a translated copy from the opposite corner),
        or with the face profile slid up the left leg past its middle first (to z = 14: the stored
        start stays at the bottom left). No stored frame puts the ring in place, and a frame of
        the profile turned: the pipe stops (decision 195). The translation fit picked the bottom
        right (the post-push review of fork PR 383 round 5, T-A), the fit's bound passed the
        half-turned ring's twin corner (the pre-push reviews of round 6, T-1 and T-C), and the
        start taken at the profile went to the slid profile's top left (T-B): the profile's names
        at the start with it, silently; every later reading in a turned frame made another silent
        family (decisions 187, 190, 192 and 195). Without the turn, a leg moved by 4 keeps the
        stored start by the fit."""
        kinds = (
            ("widened", 120),
            ("face widened", 120),
            ("face stretched", 120),
            ("widened", 180),
            ("face widened", 180),
            ("face stretched", 180),
            ("slid face widened", 120),
            ("widened", 0),
        )
        for kind, angle in kinds:
            self.tearDown()
            self.setUp()
            with self.subTest(kind=kind, angle=angle):
                slide = 14 if kind.startswith("slid") else 0
                if "face" in kind:
                    xy = [
                        f
                        for f in self.body.Origin.OriginFeatures
                        if "XY_Plane" in (getattr(f, "Role", ""), f.Name)
                    ][0]
                    profile = self.square()
                    profile.AttachmentSupport = [(xy, "")]
                    profile.MapMode = "FlatFace"
                    pad = models.pad(self.body, profile, 1)
                    pad.Reversed = True
                    self.doc.recompute()
                    top = [
                        f"Face{i}"
                        for i, f in enumerate(pad.Shape.Faces, 1)
                        if abs(f.CenterOfMass.z) < 1e-9 and abs(f.normalAt(0, 0).z) > 0.99
                    ]
                    _, pipe = self.ring(0, 0, (pad, top))
                else:
                    profile, pipe = self.ring(0, 0)
                path = pipe.Spine[0]
                if slide:
                    profile.AttachmentOffset = App.Placement(V(0, 0, slide), App.Rotation())
                    self.doc.recompute()
                    pipe.Profile = (
                        pad,
                        [
                            f"Face{i}"
                            for i, f in enumerate(pad.Shape.Faces, 1)
                            if abs(f.CenterOfMass.z - slide) < 1e-9
                            and abs(f.normalAt(0, 0).z) > 0.99
                        ],
                    )
                    self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertNotIn("Warning", pipe.State)
                start = V(pipe.SpineStart[0])
                self.assertLess(start.Length, 1e-6)
                if "widened" in kind:
                    geometry = path.Geometry
                    geometry[1].EndPoint = V(34, 20, 0)
                    geometry[2].StartPoint, geometry[2].EndPoint = V(34, 20, 0), V(34, 0, 0)
                    geometry[3].StartPoint = V(34, 0, 0)
                    path.Geometry = geometry
                else:
                    geometry = profile.Geometry
                    for line in geometry:
                        s, e = line.StartPoint, line.EndPoint
                        line.StartPoint, line.EndPoint = V(s.x, s.y * 1.5, 0), V(e.x, e.y * 1.5, 0)
                    profile.Geometry = geometry
                rotation = App.Rotation(V(0, 0, 1), angle)
                path.Placement = App.Placement(V(), rotation.multiply(XZ.Rotation))
                turned = App.Placement(rotation.multVec(V(0, 0, slide)), rotation)
                if "face" in kind:
                    profile.AttachmentOffset = turned
                else:
                    profile.Placement = turned
                self.doc.recompute()
                if angle:
                    self.assertFalse(pipe.isValid())
                    # A face profile's own reference breaks first (ops#557, decisions 231, 234, 236)
                    self.assertRegex(
                        pipe.getStatusString(), "can't be matched|Missing face reference"
                    )
                    continue
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertLess((V(pipe.SpineStart[0]) - rotation.multVec(start)).Length, 1e-6)
                # The bottom left corner's place along the ring is kept: the start's next vertex
                # is the turned top left
                self.assertLess(
                    (V(pipe.SpineStart[3]) - rotation.multVec(V(0, 0, 20))).Length, 1e-6
                )
                self.assertNotIn("Warning", pipe.State)
                # The next recompute reads the record it stored, in place, without a warning
                pipe.touch()
                self.doc.recompute()
                self.assertNotIn("Warning", pipe.State)
                self.assertLess((V(pipe.SpineStart[0]) - rotation.multVec(start)).Length, 1e-6)

    def testClosedRingTurnedRedrawnAndWidenedStops(self):
        """The ring's lines redrawn from the top left corner (their IDs kept: line 0 is now the
        top leg), its right line moved out (x = 30 to 34) and the whole model turned 120 degrees
        about Z, in one recompute. No frame holds and the fit isn't clear; the lines' names keep
        their cyclic order, but taken by them the start goes to the top left, which no frame of the
        profile carries the stored start to: the pipe stops (decision 180). By the names alone,
        the start and the legs' names followed the lines to other places, silently, as on
        integration (`RingTurnedRedrawnAndWidened`). Undone, it recomputes; the redraw and the
        widening alone recompute too, and the turn after them stops (with a frame of the profile
        turned the pipe stops: decision 195's bound)."""
        profile, pipe = self.ring(0, 0)
        path = pipe.Spine[0]
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        drawn = [(line.StartPoint, line.EndPoint) for line in path.Geometry]

        def redraw():
            points = [(0, 20), (34, 20), (34, 0), (0, 0)]
            geometry = path.Geometry
            for i in range(4):
                # Away first, so that no line has both ends at one point on the way
                geometry[i].StartPoint = V(100 + 10 * i, 100, 0)
                geometry[i].EndPoint = V(105 + 10 * i, 105, 0)
            for i in range(4):
                geometry[i].StartPoint = V(*points[i], 0)
                geometry[i].EndPoint = V(*points[(i + 1) % 4], 0)
            path.Geometry = geometry

        def turn(angle):
            rotation = App.Rotation(V(0, 0, 1), angle)
            path.Placement = App.Placement(V(), rotation.multiply(XZ.Rotation))
            profile.Placement = App.Placement(V(), rotation)

        redraw()
        turn(120)
        self.doc.recompute()
        self.assertFalse(pipe.isValid())
        self.assertIn("can't be matched", pipe.getStatusString())
        # Undone (the lines and the placements as they were)
        geometry = path.Geometry
        for i, line in enumerate(geometry):
            line.StartPoint, line.EndPoint = V(100 + 10 * i, 100, 0), V(105 + 10 * i, 105, 0)
        for line, (s, e) in zip(geometry, drawn):
            line.StartPoint, line.EndPoint = s, e
        path.Geometry = geometry
        turn(0)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        # One at a time: the redraw and the widening, then the turn
        redraw()
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        turn(120)
        self.doc.recompute()
        self.assertFalse(pipe.isValid())
        self.assertIn("can't be matched", pipe.getStatusString())

    def testClosedRingStartCornerMovedKeepsTheStartOrStops(self):
        """The ring's bottom line moved down (lines 0 and 2 lengthened, IDs kept), so the start
        corner moves down the left leg away from the profile, which stays at z = 0: by 15 alone,
        by 4 with the whole model turned 120 degrees about Z, by 4 with the profile stretched to
        2 x 3 (which turns its geometry frame: its x axis points at the first vertex). The fit
        isn't clear, so the start is taken by the lines' names. With no frame turned, the body's
        fit reads the same start: the moved corner, valid (an exact carry of the stored start by a
        frame stopped the pipe: the review of fork PR 383 round 6's fix, L-2; integration is
        right). With a frame turned, no frame carries the stored start to the moved corner, and the
        pipe stops: the fit read in a turned frame made two silent families in turn (decision 187
        (2); L-1 and L-2b, integration right, are accepted loud)."""
        for kind, drop in (("far", -15), ("turned", -4), ("stretched", -4)):
            self.tearDown()
            self.setUp()
            with self.subTest(kind=kind):
                profile, pipe = self.ring(0, 0)
                path = pipe.Spine[0]
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                geometry = path.Geometry
                geometry[0].StartPoint = V(0, drop, 0)
                geometry[2].EndPoint = V(30, drop, 0)
                geometry[3].StartPoint, geometry[3].EndPoint = V(30, drop, 0), V(0, drop, 0)
                path.Geometry = geometry
                rotation = App.Rotation(V(0, 0, 1), 120 if kind == "turned" else 0)
                if kind == "turned":
                    path.Placement = App.Placement(V(), rotation.multiply(XZ.Rotation))
                    profile.Placement = App.Placement(V(), rotation)
                if kind == "stretched":
                    geometry = profile.Geometry
                    for line in geometry:
                        s, e = line.StartPoint, line.EndPoint
                        line.StartPoint, line.EndPoint = V(s.x, s.y * 1.5, 0), V(e.x, e.y * 1.5, 0)
                    profile.Geometry = geometry
                self.doc.recompute()
                if kind != "far":
                    self.assertFalse(pipe.isValid())
                    self.assertIn("can't be matched", pipe.getStatusString())
                    continue
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                corner = rotation.multVec(V(0, 0, drop))
                self.assertLess((V(pipe.SpineStart[0]) - corner).Length, 1e-6)
                self.assertLess(
                    (V(pipe.SpineStart[3]) - rotation.multVec(V(0, 0, 20))).Length, 1e-6
                )

    def testClosedRingLegDrawnAnewFarKeepsTheStart(self):
        """The ring's right leg deleted and drawn anew 20 further out (x = 50), the top and bottom
        lines lengthened to meet it, one edit: the fit isn't clear, so the start is taken by the
        lines' names; the new line's place is left to the order of the three stored names still
        on the spine, and the fit reads the same start: the stored one, valid. Requiring every
        stored name stopped the pipe (the review of fork PR 383 round 6's fix, S-1; integration
        is right). With a second line drawn anew too, two names are left, which still place it."""
        for anew in (1, 2):
            self.tearDown()
            self.setUp()
            with self.subTest(anew=anew):
                profile, pipe = self.ring(0, 0)
                path = pipe.Spine[0]
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                left, top, right, bottom = path.Geometry
                top.EndPoint = V(50, 20, 0)
                bottom.StartPoint = V(50, 0, 0)
                lines = [left, bottom, Part.LineSegment(V(50, 20, 0), V(50, 0, 0))]
                if anew == 2:
                    lines.append(Part.LineSegment(V(0, 20, 0), V(50, 20, 0)))
                else:
                    lines.append(top)
                path.Geometry = lines
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertLess(V(pipe.SpineStart[0]).Length, 1e-6)
                self.assertLess((V(pipe.SpineStart[3]) - V(0, 0, 20)).Length, 1e-6)

    def testClosedRingMirroredWithItsProfileTurnedHalfATurnStops(self):
        """The profile's sketch turned half a turn about its normal (the square the same in the
        body), the ring's lines mirrored about its middle line (IDs kept: line 0 is the right leg
        drawn upward) and the right leg moved out to x = 34, in one recompute. Both profile frames
        turned half a turn about the left leg's line, which carries the stored ring onto its mirror
        image: read without its translation there, the fit agreed with the names' start, the
        bottom right corner, and every leg followed its line to the mirrored place, silently
        (the review of fork PR 383 round 6's second fix, R-1; integration is loud). Read where the
        stored loop lies, the fit keeps the bottom left and the names don't: the pipe stops
        (decision 187). Without the profile's turn, the fit in the body keeps the stored start."""
        for turned in (True, False):
            self.tearDown()
            self.setUp()
            with self.subTest(turned=turned):
                profile, pipe = self.ring(0, 0)
                path = pipe.Spine[0]
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                corners = [(34, 0), (34, 20), (0, 20), (0, 0)]
                geometry = path.Geometry
                for i, line in enumerate(geometry):
                    # Away first, so that no line has both ends at one point on the way
                    line.StartPoint = V(100 + 10 * i, 100, 0)
                    line.EndPoint = V(105 + 10 * i, 105, 0)
                for i, line in enumerate(geometry):
                    line.StartPoint = V(*corners[i], 0)
                    line.EndPoint = V(*corners[(i + 1) % 4], 0)
                path.Geometry = geometry
                if turned:
                    profile.Placement = App.Placement(V(), App.Rotation(V(0, 0, 1), 180))
                self.doc.recompute()
                if turned:
                    self.assertFalse(pipe.isValid())
                    self.assertIn("can't be matched", pipe.getStatusString())
                    continue
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                self.assertLess(V(pipe.SpineStart[0]).Length, 1e-6)
                self.assertLess((V(pipe.SpineStart[3]) - V(0, 0, 20)).Length, 1e-6)

    def testClosedRingTwoOppositeNamesWithTheProfileTurnedStops(self):
        """The ring's top and bottom lines drawn anew (the left and right legs keep their names),
        the right leg moved out to x = 50, and the profile's sketch moved to the top of the left
        leg, placed half a turn about Y with its lines at x negated (the same square in the body),
        in one recompute. The two names left lie at opposite places, so both cyclic orders fit
        them, and the profile's frames turned: the placement frame carried the stored start to the
        top left corner, which chose the other order, and the start corner's key went there
        quietly (the review of fork PR 383 round 6's third fix, F-A; integration is right). A
        frame's carry never chooses between two orders of the names: the pipe stops."""
        profile, pipe = self.ring(0, 0)
        path = pipe.Spine[0]
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        left, top, right, bottom = path.Geometry
        right.StartPoint, right.EndPoint = V(50, 20, 0), V(50, 0, 0)
        path.Geometry = [
            left,
            right,
            Part.LineSegment(V(0, 20, 0), V(50, 20, 0)),
            Part.LineSegment(V(50, 0, 0), V(0, 0, 0)),
        ]
        geometry = profile.Geometry
        for line in geometry:
            s, e = V(line.StartPoint), V(line.EndPoint)
            line.StartPoint, line.EndPoint = V(1e3, 1e3, 0), V(2e3, 2e3, 0)
            line.StartPoint, line.EndPoint = V(-s.x, s.y, 0), V(-e.x, e.y, 0)
        profile.Geometry = geometry
        profile.Placement = App.Placement(V(0, 0, 20), App.Rotation(V(0, 1, 0), 180))
        self.doc.recompute()
        self.assertFalse(pipe.isValid())
        self.assertIn("can't be matched", pipe.getStatusString())

    def testClosedTriangleMirroredWithTheProfileTurnedStops(self):
        """An isosceles triangle A (0, 0), B (10, 30), C (-10, 30) in the XZ plane, the profile at
        A, grown 1.25 about A, its lines redrawn as their mirror images (IDs kept: line 0 now runs
        from A to C) and the profile turned half a turn on itself (reparameterised: its lines
        turned back, the same square in the body; or flipped: its placement alone), in one
        recompute. The profile's geometry frame carries the stored next vertex to B, its
        placement frame to C: only the order the names fit was taken, through the frame that
        agreed, and the two legs traded places quietly (the review of fork PR 383 round 6's fourth
        fix; integration is wrong too). With a frame turned, the frames' carries must agree:
        the pipe stops (decision 195)."""
        for kind in ("reparameterised", "flipped"):
            self.tearDown()
            self.setUp()
            with self.subTest(kind=kind):
                a, b, c = V(0, 0, 0), V(10, 30, 0), V(-10, 30, 0)
                lines = [Part.LineSegment(a, b), Part.LineSegment(b, c), Part.LineSegment(c, a)]
                path = models.sketch(self.doc, "Path", lines, self.body, placement=XZ)
                profile = self.square()
                pipe = self.pipe(profile, path, "Right corner")
                a, b, c = a * 1.25, b * 1.25, c * 1.25
                geometry = path.Geometry
                for i, line in enumerate(geometry):
                    line.StartPoint, line.EndPoint = V(100 + 10 * i, 100, 0), V(105 + 10 * i, 105, 0)
                for line, (p, q) in zip(geometry, ((a, c), (c, b), (b, a))):
                    line.StartPoint, line.EndPoint = p, q
                path.Geometry = geometry
                if kind == "reparameterised":
                    back = App.Rotation(V(0, 0, 1), -180)
                    square = profile.Geometry
                    for line in square:
                        s, e = back.multVec(V(line.StartPoint)), back.multVec(V(line.EndPoint))
                        line.StartPoint, line.EndPoint = V(1e3, 1e3, 0), V(2e3, 2e3, 0)
                        line.StartPoint, line.EndPoint = s, e
                    profile.Geometry = square
                profile.Placement = App.Placement(V(), App.Rotation(V(0, 0, 1), 180))
                self.doc.recompute()
                self.assertFalse(pipe.isValid())
                self.assertIn("can't be matched", pipe.getStatusString())

    def testClosedScaleneMirroredWithTheProfileReparameterisedStops(self):
        """A scalene triangle A (0, 0), R (10, 30), L (-16, 24) in the XZ plane, the profile at A,
        mirrored about Z with each line keeping its side (line 0 runs from A to R' (16, 24)), and
        the profile reparameterised half a turn (its lines turned back, the same square in the
        body), in one recompute. The placement frame's half turn carries the stored triangle
        exactly onto the mirrored one: read in that frame, the start's next vertex went to L'
        while line 0 lies at the right, and the right and left legs' faces went to the mirror
        places, silently (the review of fork PR 383 round 6's fifth fix, R6J-1; integration is
        right). With a frame of the profile turned, the pipe stops (decisions 195 and 198), also
        mirrored under the lines' IDs (line 0 runs from A to L'), where names and places agree, and
        with every line drawn anew, where no name is left to check (the pre-push review of round
        6's sixth fix: there the legs' references went to their back faces quietly, where
        integration breaks)."""
        for drawn in ("sides kept", "ids follow", "all anew"):
            self.tearDown()
            self.setUp()
            with self.subTest(drawn=drawn):
                a, r, l = V(0, 0, 0), V(10, 30, 0), V(-16, 24, 0)
                lines = [Part.LineSegment(a, r), Part.LineSegment(r, l), Part.LineSegment(l, a)]
                path = models.sketch(self.doc, "Path", lines, self.body, placement=XZ)
                profile = self.square()
                pipe = self.pipe(profile, path, "Right corner")
                r, l = V(-l.x, l.y, 0), V(-r.x, r.y, 0)
                ends = ((a, r), (r, l), (l, a))
                if drawn == "ids follow":
                    ends = ((a, l), (l, r), (r, a))
                if drawn == "all anew":
                    path.Geometry = [Part.LineSegment(p, q) for p, q in ends]
                else:
                    geometry = path.Geometry
                    for i, line in enumerate(geometry):
                        line.StartPoint = V(100 + 10 * i, 100, 0)
                        line.EndPoint = V(105 + 10 * i, 105, 0)
                    for line, (p, q) in zip(geometry, ends):
                        line.StartPoint, line.EndPoint = p, q
                    path.Geometry = geometry
                back = App.Rotation(V(0, 0, 1), -180)
                square = profile.Geometry
                for line in square:
                    s, e = back.multVec(V(line.StartPoint)), back.multVec(V(line.EndPoint))
                    line.StartPoint, line.EndPoint = V(1e3, 1e3, 0), V(2e3, 2e3, 0)
                    line.StartPoint, line.EndPoint = s, e
                profile.Geometry = square
                profile.Placement = App.Placement(V(), App.Rotation(V(0, 0, 1), 180))
                self.doc.recompute()
                self.assertFalse(pipe.isValid())
                self.assertIn("can't be matched", pipe.getStatusString())

    def testClosedRingReorderedAndReversedRenamesNothing(self):
        """The profile slid along its leg (4 to 16), then the lines listed from the top right
        and the left one drawn the other way (round 2's `RingSlidThenReorderedAndReversed`):
        every place keeps its line, so no leg is renamed."""
        profile, pipe = self.ring(0, 4)
        path = pipe.Spine[0]
        profile.Placement = App.Placement(V(0, 0, 16), App.Rotation())
        self.doc.recompute()
        before = self.ringNames(pipe)
        geometry = path.Geometry
        path.Geometry = geometry[2:] + geometry[:2]
        drawnTheOtherWay(path, [2])
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        after = self.ringNames(pipe)
        for leg in self.LEGS:
            self.assertEqual(after[leg], before[leg], leg)
        self.assertFalse(any("PLM" in name for names in after.values() for name in names))

    def testClosedSpineMovedKeepsItsStart(self):
        """The D moved down along Z (its sketch's placement), the profile left at z = 0: by 8, so
        its far vertex comes nearer the stored start than its own start, and by 12, past the
        distance between its vertices. The spine's vertices and edges' middles are paired with
        the stored ones as a whole, so the start stays the vertex that moved from z = 0, and no
        corner's key passes to the other: a quiet reference stays or moves with the spine. Paired
        by the start alone, the far vertex became the start and the two corners' keys traded (the
        cloud reading review of fork PR 383, F1). Moved by 12, the D no longer passes through the
        profile, and only the corners' keys are checked."""
        corners = [V(0, 0, 0), V(0, 0, 10)]
        for down in (8, 12):
            self.tearDown()
            self.setUp()
            with self.subTest(down=down):
                profile = self.square()
                path = self.closedSpine("D")
                pipe = self.pipe(profile, path, "Transformed")
                keys = self.cornerKeysAt(pipe, corners)
                self.assertTrue(keys)
                points = self.attach(pipe)
                shift = V(0, 0, -down)
                path.Placement = App.Placement(shift, XZ.Rotation)
                self.doc.recompute()
                self.assertTrue(pipe.isValid(), pipe.getStatusString())
                moved = [corner + shift for corner in corners]
                for key, where in self.cornerKeysAt(pipe, moved).items():
                    if key in keys:
                        self.assertLessEqual(where, keys[key], key)
                # Moved by 12, the D no longer passes through the profile, and the sweep's
                # shape changes: only the keys are checked
                for point, before in points.items() if down < 10 else ():
                    levels = [e.get("warning_level") for e in App.getReferenceReport(point)]
                    if not point.isValid() or any(levels):
                        continue
                    now = point.Placement.Base
                    self.assertLess(
                        min((now - before).Length, (now - before - shift).Length),
                        1e-6,
                        (point.Name, before, now),
                    )

    def testStoredEndsKeptWhenTheSpinesEdgesAreRenumbered(self):
        """A pipe on the second L of a sketch (Edge3, Edge4): a line of the first L deleted, so
        the naming refresh renumbers the Spine's edges while the document recomputes, and the
        file saved and opened again, whose refresh runs at the end of the open. Neither is
        another input: the stored ends stay as they were."""
        path = self.twoPaths()
        profile = self.holedSquare()
        profile.Placement = App.Placement(V(120, 0, 30), App.Rotation(V(0, 1, 0), -90))
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (path, ["Edge3", "Edge4"])
        pipe.Transition = "Right corner"
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        stored = [V(v) for v in pipe.SpineEnds]
        self.assertEqual(len(stored), 2)
        path.delGeometry(0)
        self.doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(sorted(pipe.Spine[1]), ["Edge2", "Edge3"])
        self.assertEqual([V(v) for v in pipe.SpineEnds], stored)
        name = self.doc.Name
        fileName = os.path.join(tempfile.mkdtemp(), name + ".FCStd")
        self.doc.saveAs(fileName)
        App.closeDocument(name)
        self.doc = App.openDocument(fileName)
        pipe = self.doc.getObject("Pipe")
        self.assertEqual([V(v) for v in pipe.SpineEnds], stored)
        self.doc.recompute()
        self.assertEqual([V(v) for v in pipe.SpineEnds], stored)

    def twoPaths(self):
        """One sketch in the XZ plane with two L paths: up 30 from (0, 0) and right 20, and the
        same moved 100 along x and drawn the other way, from (120, 30) left 20 and down 30."""
        geometry = models.polyline([(0, 0), (0, 30), (20, 30)]) + models.polyline(
            [(120, 30), (100, 30), (100, 0)]
        )
        return models.sketch(self.doc, "Path", geometry, self.body, placement=XZ)

    def holedSquare(self):
        geometry = models.rectangle(-2, -2, 2, 2) + [Part.Circle(V(0, 0, 0), V(0, 0, 1), 0.8)]
        return models.sketch(self.doc, "Profile", geometry, self.body)

    def assertDecidesAsANewPipe(self, pipe, profile, end):
        """The profile's names on the profile, and the end stored as the profile's `end`"""
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertProfileNamesAtTheProfile(pipe, profile)
        self.assertLess((V(pipe.SpineEnds[0]) - end).Length, 1e-6, pipe.SpineEnds)

    def testSpineRepickedDecidesAsANewPipe(self):
        """A pipe on one L of a sketch, its Spine re-picked to the other L of the same sketch
        (drawn the other way, 100 mm along x), the profile moved to that L's drawn start: the
        pipe decides which end carries the profile's names as a new pipe does, at the profile.
        The stored ends (SpineEnds) are for edits of one spine's geometry: kept, they paired
        with the new L's ends by distance, and 22 of the 56 names went to the end 36 mm from the
        profile, silently (ops#435, the review of `notes\\naming-class-B.md` round 1, CC2). Set
        to the same edges again, the Spine keeps them."""
        path = self.twoPaths()
        profile = self.holedSquare()
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (path, ["Edge1", "Edge2"])
        pipe.Transition = "Right corner"
        pipe.Refine = False
        self.doc.recompute()
        self.assertDecidesAsANewPipe(pipe, profile, V(0, 0, 0))
        stored = list(pipe.SpineEnds)
        pipe.Spine = (path, ["Edge2", "Edge1"])
        self.assertEqual(list(pipe.SpineEnds), stored)
        pipe.Spine = (path, ["Edge3", "Edge4"])
        profile.Placement = App.Placement(V(120, 0, 30), App.Rotation(V(0, 1, 0), -90))
        self.doc.recompute()
        self.assertDecidesAsANewPipe(pipe, profile, V(120, 0, 30))

    def testSpineRelinkedDecidesAsANewPipe(self):
        """The same with the Spine linked to another sketch holding the other L (ops#435)."""
        path = models.sketch(
            self.doc, "Path", models.polyline([(0, 0), (0, 30), (20, 30)]), self.body, placement=XZ
        )
        other = models.sketch(
            self.doc,
            "Other",
            models.polyline([(120, 30), (100, 30), (100, 0)]),
            self.body,
            placement=XZ,
        )
        profile = self.holedSquare()
        pipe = self.pipe(profile, path, "Right corner")
        self.assertDecidesAsANewPipe(pipe, profile, V(0, 0, 0))
        pipe.Spine = (other, [])
        profile.Placement = App.Placement(V(120, 0, 30), App.Rotation(V(0, 1, 0), -90))
        self.doc.recompute()
        self.assertDecidesAsANewPipe(pipe, profile, V(120, 0, 30))

    def testClosedWireKeepsItsSolidWhenDrawnTheOtherWay(self):
        """The closed D as a wire without names (a Part::Feature through a SubShapeBinder), its
        line and arc both run the other way, then also listed in the other order: "Transformed"
        sweeps the same solid, and no reference moves silently. A closed spine is run the way
        whose first edge leaves the profile most nearly along its normal; run the way the wire is
        drawn, the sweep sheared the section at the corners in the other order and the solid came
        out 201.38 instead of 221.38 (ops#469, `work\\469\\r2v\\closedPF_bothswap_Tr.out` on
        integration). The legs of a wire without names are told apart by their order, so the
        listed-the-other-way edit may break or warn."""
        top, side = V(0, 0, 10), V(-18.66025, 0, 5)

        def wire(runBack, listBack):
            line = Part.LineSegment(top, V()) if runBack else Part.LineSegment(V(), top)
            arc = Part.Arc(V(), side, top) if runBack else Part.Arc(top, side, V())
            edges = [line.toShape(), arc.toShape()]
            return Part.Wire(edges[::-1] if listBack else edges)

        for listBack in (False, True):
            self.tearDown()
            self.setUp()
            with self.subTest(listedTheOtherWay=listBack):
                feature = self.doc.addObject("Part::Feature", "Wire")
                feature.Shape = wire(False, False)
                path = self.body.newObject("PartDesign::SubShapeBinder", "Binder")
                path.Support = [(feature, ())]
                path.MakeFace = False
                self.doc.recompute()
                pipe = self.pipe(self.square(), path, "Transformed")
                volume = pipe.Shape.Volume
                points = self.attach(pipe)
                feature.Shape = wire(True, listBack)
                self.doc.recompute()
                self.assertNoneMovedSilently(pipe, volume, points)

    def testCornerAfterASplitLineIsLoudNotSilent(self):
        """A square with a round hole along a polyline with several corners: a point inserted in
        the middle of the line between the first two corners (the line shortened to it, a new
        collinear line after it). The second corner lies between the new line and the next, and
        its key holds both edges' names, so its joints are renamed: with "Right corner" some of
        their references warn or break (ops#486, `work\\pr369-r5v\\k_ZZ_hole_ins_R.out`), and
        none moves silently. A key of the one edge a corner leads into, counted from the
        profile's end, kept them, but handed each corner's key to its neighbour when the end
        carrying the profile's names changed (`notes\\naming-class-B.md` 3, M1 (b)); the
        elements there don't move, and the solver's exact place (fork PR 379) is to re-bind
        them quietly. The split line's own elements away from the corners (its sides, now in two
        pieces) aren't checked. "Right corner" and "Round corner"; a Z of two corners up and
        right, the same turning left, and an S of two corners."""
        hole = models.rectangle(-1, -1, 1, 1) + [Part.Circle(V(0, 0, 0), V(0, 0, 1), 0.4)]
        paths = {
            "ZZ": [(0, 0), (0, 30), (20, 30), (20, 60), (40, 60), (40, 90)],
            "ZZleft": [(0, 0), (0, 30), (-20, 30), (-20, 60), (-40, 60), (-40, 90)],
            "S3": [(0, 0), (0, 30), (20, 30), (20, 60)],
        }
        for name, points in paths.items():
            for transition in ("Right corner", "Round corner"):
                self.tearDown()
                self.setUp()
                with self.subTest(path=name, transition=transition):
                    profile = models.sketch(self.doc, "Profile", hole, self.body)
                    path = models.sketch(
                        self.doc, "Path", models.polyline(points), self.body, placement=XZ
                    )
                    pipe = self.pipe(profile, path, transition)
                    volume = pipe.Shape.Volume
                    attached = self.attach(pipe)
                    (ax, az), (bx, bz) = points[1], points[2]
                    middle = ((ax + bx) / 2, (az + bz) / 2)
                    models.setLines(path, {1: ((ax, az), middle)})
                    path.addGeometry(Part.LineSegment(V(*middle, 0), V(bx, bz, 0)), False)
                    self.doc.recompute()
                    first, second = V(ax, 0, az), V(bx, 0, bz)

                    def nearCorner(place):
                        return min((place - first).Length, (place - second).Length) < 3

                    def onTheSplitLine(place):
                        along = (place - first).dot((second - first).normalize())
                        across = (place - first - (second - first).normalize() * along).Length
                        return 0 < along < (second - first).Length and across < 2

                    self.assertNoneMovedSilently(
                        pipe,
                        volume,
                        attached,
                        skip=lambda place: onTheSplitLine(place) and not nearCorner(place),
                    )
                    if transition == "Right corner":
                        loud = [
                            point.Name
                            for point, before in attached.items()
                            if (before - second).Length < 3
                            and (
                                not point.isValid()
                                or any(
                                    e.get("warning_level")
                                    for e in App.getReferenceReport(point)
                                )
                            )
                        ]
                        self.assertTrue(loud, "the second corner's joints were renamed")


class TestPipeSeveralFaces(unittest.TestCase):
    """FreeCAD-CH, ops#939: a profile of several faces of another feature sweeps every face, as
    Onshape's sweep does; before, the first face alone was swept and the others were dropped
    without a word. Designed: a 60 x 20 x 10 block with two blind round pockets (r 4, depth 5) at
    x = -15 and x = 15, so two floors in the plane z = 5; a second Body binds them and sweeps them
    along one straight line that rises 4 in z (and 4 in x). Each floor sweeps to an oblique
    cylinder of base 16 pi and height 4: 64 pi each."""

    def setUp(self):
        V = FreeCAD.Vector
        self.Doc = FreeCAD.newDocument("PartDesignTestPipeSeveralFaces")
        a = self.Doc.addObject("PartDesign::Body", "A")
        block = a.newObject("Sketcher::SketchObject", "Block")
        block.AttachmentSupport = [(a.Origin.OriginFeatures[3], "")]
        block.MapMode = "FlatFace"
        corners = [V(-30, -10, 0), V(30, -10, 0), V(30, 10, 0), V(-30, 10, 0)]
        for k in range(4):
            block.addGeometry(Part.LineSegment(corners[k], corners[(k + 1) % 4]))
        pad = a.newObject("PartDesign::Pad", "Pad")
        pad.Profile = block
        pad.Length = 10
        holes = a.newObject("Sketcher::SketchObject", "Holes")
        holes.AttachmentSupport = [(a.Origin.OriginFeatures[3], "")]
        holes.MapMode = "FlatFace"
        holes.AttachmentOffset = FreeCAD.Placement(V(0, 0, 10), FreeCAD.Rotation())
        for x in (-15, 15):
            holes.addGeometry(Part.Circle(V(x, 0, 0), V(0, 0, 1), 4))
        self.pocket = a.newObject("PartDesign::Pocket", "Pocket")
        self.pocket.Profile = holes
        self.pocket.Length = 5
        self.Doc.recompute()
        self.floors = sorted(
            (
                "Face%d" % (i + 1)
                for i, f in enumerate(self.pocket.Shape.Faces)
                if abs(f.CenterOfMass.z - 5) < 1e-6 and abs(f.Area - 16 * math.pi) < 1e-6
            ),
            key=lambda n: self.pocket.Shape.getElement(n).CenterOfMass.x,
        )
        self.assertEqual(len(self.floors), 2)
        self.top = next(
            "Face%d" % (i + 1)
            for i, f in enumerate(self.pocket.Shape.Faces)
            if abs(f.CenterOfMass.z - 10) < 1e-6
        )
        self.b = self.Doc.addObject("PartDesign::Body", "B")
        path = self.b.newObject("Sketcher::SketchObject", "Path")
        path.AttachmentSupport = [(self.b.Origin.OriginFeatures[4], "")]  # XZ: local y is z
        path.MapMode = "FlatFace"
        path.addGeometry(Part.LineSegment(V(15, 5, 0), V(19, 9, 0)))
        self.path = path

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def pipe(self, faces, thin=False):
        binder = self.b.newObject("PartDesign::SubShapeBinder", "Floors")
        binder.Support = [(self.pocket, tuple(faces))]
        self.Doc.recompute()
        names = sorted(
            ("Face%d" % (i + 1) for i in range(len(binder.Shape.Faces))),
            key=lambda n: binder.Shape.getElement(n).CenterOfMass.x,
        )
        pipe = self.b.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = (binder, names)
        pipe.Spine = (self.path, [])
        if thin:
            pipe.BodyType = 1
            pipe.Thickness1 = 0.5
        self.Doc.recompute()
        return pipe

    def testTwoFloorsSweepBoth(self):
        pipe = self.pipe(self.floors)
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        shape = pipe.Shape
        self.assertTrue(shape.isValid())
        self.assertEqual(len(shape.Solids), 2)
        self.assertAlmostEqual(shape.Volume, 2 * 64 * math.pi, places=6)
        # one solid per floor, each the floor moved by up to (4, 0, 4)
        for solid, x in zip(sorted(shape.Solids, key=lambda s: s.BoundBox.XMin), (-15, 15)):
            box = solid.BoundBox
            self.assertAlmostEqual(solid.Volume, 64 * math.pi, places=6)
            self.assertAlmostEqual(box.XMin, x - 4, places=6)
            self.assertAlmostEqual(box.XMax, x + 8, places=6)
            self.assertAlmostEqual(box.ZMin, 5, places=6)
            self.assertAlmostEqual(box.ZMax, 9, places=6)

    def testOneFloorSweepsOne(self):
        pipe = self.pipe(self.floors[1:])
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(len(pipe.Shape.Solids), 1)
        self.assertAlmostEqual(pipe.Shape.Volume, 64 * math.pi, places=6)

    def testFacesInTwoPlanesStop(self):
        pipe = self.pipe([self.floors[0], self.top])
        self.assertFalse(pipe.isValid())
        self.assertIn("one plane", pipe.getStatusString())

    def testAFacePickedTwiceIsOneFace(self):
        pipe = self.pipe(self.floors[1:])
        pipe.Profile = (pipe.Profile[0], [pipe.Profile[1][0]] * 2)
        self.Doc.recompute()
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(len(pipe.Shape.Solids), 1)
        self.assertAlmostEqual(pipe.Shape.Volume, 64 * math.pi, places=6)

    def testThinOfTwoFacesStops(self):
        pipe = self.pipe(self.floors, thin=True)
        self.assertFalse(pipe.isValid())
        self.assertIn("thin profile takes one face", pipe.getStatusString())


# Onshape's arc face beside a kink is a B-spline fit, not the torus (RB236-RB240): its volume falls
# short of the exact sweep by at most this share of the arc's torus volume times (sweep angle / 90
# degrees) to this power (measured 4.1e-5 to 5.0e-5 over four rows; Ward, 12-02, "Keep exact": the
# fork builds the torus, and the gap is a named difference)
KINK_SPLINE_SHORTFALL = 6e-5
KINK_SPLINE_POWER = 4
# What the mitre's walked seams may miss the exact sweep by (sk1098: 2e-6 between routes)
KINK_JOIN_TOLERANCE = 5e-6

ARC_R20 = Part.Arc(
    V(0, 0, 0), V(20 - 20 * math.cos(math.pi / 4), 0, 20 * math.sin(math.pi / 4)), V(20, 0, 20)
)


def _endOf(wire):
    edge = wire.OrderedEdges[-1]
    forward = edge.Orientation == "Forward"
    tangent = edge.tangentAt(edge.LastParameter if forward else edge.FirstParameter)
    return wire.OrderedVertexes[-1].Point, tangent if forward else tangent * -1


def _startOf(wire):
    edge = wire.OrderedEdges[0]
    forward = edge.Orientation == "Forward"
    tangent = edge.tangentAt(edge.FirstParameter if forward else edge.LastParameter)
    return wire.OrderedVertexes[0].Point, tangent if forward else tangent * -1


def mitreReference(legs, profile, margin=1.0):
    """Onshape's "Right corner" at kinks (`notes/pipe-kink-corner-1098.md` 1), built another way than
    the Pipe builds it: each leg (a wire) swept alone, from the section where the one before ends
    turned by the minimal rotation at the kink; each extended past its kinks by its end section's
    face extruded along the tangent; the extended legs trim each other (the largest piece of each
    side, plus their common part)."""
    section = profile
    extended = []
    previous = None
    for index, leg in enumerate(legs):
        shell = Part.BRepOffsetAPI.MakePipeShell(leg)
        shell.setTransitionMode(1)
        if index == 0:
            shell.add(section, False, False)
        else:
            shell.add(section, leg.OrderedVertexes[0], False, False)
        shell.build()
        shell.makeSolid()
        solid = shell.shape()
        end = Part.Wire(shell.lastShape().Edges)
        parts = []
        if previous:
            parts.append(Part.Face(section).extrude(previous[0] * -previous[1]))
        if index + 1 < len(legs):
            at, before = _endOf(leg)
            after = _startOf(legs[index + 1])[1]
            axis = before.cross(after)
            turn = math.atan2(axis.Length, before.dot(after))
            axis.normalize()
            far = max(
                ((p - at) - axis * (p - at).dot(axis)).Length
                for e in end.Edges
                for p in e.discretize(64)
            )
            length = far * math.tan(turn / 2) + margin
            parts.append(Part.Face(end).extrude(before * length))
            section = end.copy()
            section.rotate(at, axis, math.degrees(turn))
            previous = (after, length)
        extended.append(solid.fuse(parts).removeSplitter() if parts else solid)
    joined = extended[0]
    for other in extended[1:]:
        mine = max(joined.cut(other).Solids, key=lambda s: s.Volume)
        theirs = max(other.cut(joined).Solids, key=lambda s: s.Volume)
        joined = mine.fuse([theirs] + joined.common(other).Solids).Solids[0]
    return joined


def kinkDirection(kind, degrees):
    """A unit vector turned `degrees` from +X (ARC_R20's end tangent): "in" in the arc's plane
    toward its centre, "out" away from it, "across" out of its plane."""
    a = math.radians(degrees)
    if kind == "in":
        return V(math.cos(a), 0, -math.sin(a))
    if kind == "out":
        return V(math.cos(a), 0, math.sin(a))
    return V(math.cos(a), math.sin(a), 0)


class TestPipeKinkCorner(unittest.TestCase):
    """ops#1098: "Right corner" at a kink beside a curved leg is Onshape's mitre (RB141, RB236-RB240):
    each leg swept alone, extended straight past the kink, the two trimmed by each other. OCCT's
    corner there was invalid, or valid and wrong (an arc, then a line turned toward its centre).
    Kinks between lines keep OCCT's corner. A circle of radius 2 at the origin unless stated; the
    spines are wires through a SubShapeBinder."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestPipeKinkCorner")
        self.doc.HistoryAlgorithm = "V2"
        self.body = models.body(self.doc)

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def renew(self):
        self.tearDown()
        self.setUp()

    def pipe(self, edges, radius=2, centre=0.0, at=None, geometry=None, **properties):
        feature = self.doc.addObject("Part::Feature", "Wire")
        feature.Shape = Part.Wire([e if isinstance(e, Part.Edge) else e.toShape() for e in edges])
        path = self.body.newObject("PartDesign::SubShapeBinder", "Binder")
        path.Support = [(feature, ())]
        path.MakeFace = False
        geometry = geometry or models.circle(centre, 0, radius)
        profile = models.sketch(self.doc, "Profile", geometry, self.body)
        if at:
            profile.Placement = at if isinstance(at, App.Placement) else App.Placement(at, App.Rotation())
        pipe = self.body.newObject("PartDesign::AdditivePipe", "Pipe")
        pipe.Profile = profile
        pipe.Spine = (path, [])
        pipe.Transition = "Right corner"
        for name, value in properties.items():
            setattr(pipe, name, value)
        self.doc.recompute()
        return pipe

    def assertValidSolid(self, pipe):
        self.assertTrue(pipe.isValid(), pipe.getStatusString())
        self.assertEqual(len(pipe.Shape.Solids), 1)
        self.assertTrue(pipe.Shape.isValid())

    def assertRefuses(self, pipe, phrase):
        self.assertFalse(pipe.isValid())
        status = pipe.getStatusString()
        self.assertIn("'Right corner' can't join the sweep", status)
        self.assertIn(phrase, status)

    def assertReference(self, pipe, legs, radius=2, centre=0.0):
        """The same solid as mitreReference's, to a few times the join's tolerance, both ways."""
        profile = Part.Wire(Part.makeCircle(radius, V(centre, 0, 0), V(0, 0, 1)))
        reference = mitreReference([Part.Wire(leg) for leg in legs], profile)
        delta = 4 * KINK_JOIN_TOLERANCE * reference.Volume
        self.assertAlmostEqual(pipe.Shape.Volume, reference.Volume, delta=delta)
        self.assertAlmostEqual(pipe.Shape.common(reference, 1e-6).Volume, reference.Volume, delta=delta)

    def assertOnshape(self, volume, exact, onshape, torus, degrees):
        """`volume` is the exact sweep's (Onshape's own exact build of it, EXACT) within the join's
        tolerance, and above Onshape's B-spline sweep by no more than the named bound."""
        self.assertAlmostEqual(volume, exact, delta=KINK_JOIN_TOLERANCE * exact)
        bound = KINK_SPLINE_SHORTFALL * (degrees / 90) ** KINK_SPLINE_POWER * torus
        self.assertGreaterEqual(volume - onshape, 0)
        self.assertLessEqual(volume - onshape, bound)

    def testArcThenLineAcrossIsOnshapes(self):
        """RB236: arc A (R 20, 90 degrees), then a line of 20 along (0, -0.5, 0.866). OCCT's
        corner was an invalid solid; now the exact sweep (EXACT 646.237689), 0.0198 above Onshape's
        B-spline build (646.217839), and the reference's solid."""
        line = Part.LineSegment(V(20, 0, 20), V(20, -10, 37.320508075688775))
        pipe = self.pipe([ARC_R20, line])
        self.assertValidSolid(pipe)
        self.assertOnshape(pipe.Shape.Volume, 646.237689285, 646.217839359, 394.784176044, 90)
        self.assertReference(pipe, [[ARC_R20.toShape()], [line.toShape()]])

    def testFatCircleOnTwoArcsInCrossingPlanes(self):
        """ops#1098: a quarter arc of R 10 in the YZ plane, a kink of 45 or 60 degrees out of its
        plane, an arc of R 12 in the horizontal plane turning to +X, then a line of 5; a circle of
        r 6 to 9, near the arcs' axes. The trim's reach check boxed a stub by its torus's control
        poles, 1.3 times its size, and refused every row; measured by its extent, each builds the
        reference's solid, below the sum of the legs' tubes (Pappus, pi r^2 times the spine's length)
        by their overlap at the kink."""
        for degrees, radius in ((45, 6), (45, 8), (45, 9), (60, 7)):
            with self.subTest(degrees=degrees, radius=radius):
                self.renew()
                a = math.radians(degrees)
                corner = V(0, -10, 10)
                first = Part.Arc(V(0, 0, 0), V(0, -10 + 10 * math.cos(math.pi / 4), 10 * math.sin(math.pi / 4)), corner)
                centre = corner + V(math.cos(a), math.sin(a), 0) * 12
                turn = math.pi / 2 - a
                end = centre + V(0, -12, 0)
                middle = centre + ((corner - centre) + (end - centre)).normalize() * 12
                second = Part.Arc(corner, middle, end)
                line = Part.LineSegment(end, end + V(5, 0, 0))
                pipe = self.pipe([first, second, line], radius=radius)
                self.assertValidSolid(pipe)
                self.assertReference(
                    pipe, [[first.toShape()], [second.toShape(), line.toShape()]], radius=radius
                )
                tubes = math.pi * radius**2 * (10 * math.pi / 2 + 12 * turn + 5)
                self.assertLess(pipe.Shape.Volume, tubes)
                self.assertGreater(pipe.Shape.Volume, 0.99 * tubes)

    def testFatCircleOnArcsInPerpendicularPlanesRetried(self):
        """ops#1098, ops#1366: a quarter arc of R 10 in the plane x = 0 to a corner at (0, 0, 20), a kink of
        about 32 degrees, an arc of R 10.6 in the plane y = 0 to (9, 0, 25), then a line of 7 along +X; a
        circle of r 5 or 9. OCCT's booleans between the two fat tubes came back wrong on the exact legs
        and the trim refused; it runs once more on B-spline copies, which pass every check. The result is
        one valid solid, below the legs' tubes (Pappus, pi r^2 times the spine's length) by their
        overlap at the kink, and by at most 0.2 percent of them (RP 5: 0.016 percent, RP 9, where the
        circle almost reaches the second arc's axis: 0.094 percent). The reference mitre can't be
        built here (its booleans are the ones that fail), so membership is arithmetic instead: Halton
        points well inside a leg's own tube (nearest the leg's inner points) are in the solid, and
        points well outside every leg's tube and both straight tubes through the corner are not.
        Each row also runs on the spine read back from BRep, as a saved file holds it: on macOS arm64
        that sweep's torus came out trimmed to 2 pi plus a rounding step around its circle, OCCT's
        B-spline converter threw on it, and the retry never ran (ops#1380). Where the sweep's trim is
        exactly 2 pi (Windows), the read-back rows take the same path as the live ones."""
        c1, r1 = V(0, -10, 20), 10.0
        start, corner = V(0, -10, 10), V(0, 0, 20)
        m1 = c1 + V(0, r1 * math.cos(-math.pi / 4), r1 * math.sin(-math.pi / 4))
        c2, end = V(9, 0, 14.4), V(9, 0, 25)
        r2 = (corner - c2).Length
        a0 = math.atan2(corner.z - c2.z, corner.x - c2.x)
        am = (a0 + math.pi / 2) / 2
        m2 = c2 + V(r2 * math.cos(am), 0, r2 * math.sin(am))
        first = Part.Arc(start, m1, corner)
        second = Part.Arc(corner, m2, end)
        line = Part.LineSegment(end, end + V(7, 0, 0))
        readBack = Part.Shape()
        readBack.importBrepFromString(
            Part.Wire([first.toShape(), second.toShape(), line.toShape()]).exportBrepToString()
        )
        for radius, spine in itertools.product((5, 9), ("live", "read back")):
            with self.subTest(radius=radius, spine=spine):
                self.renew()
                # The circle normal to the spine at its start (the arc's tangent there is +Y)
                at = App.Placement(start, App.Rotation(V(0, 0, 1), V(0, 1, 0)))
                edges = [first, second, line] if spine == "live" else readBack.Edges
                pipe = self.pipe(edges, radius=radius, at=at)
                self.assertValidSolid(pipe)
                shape = pipe.Shape
                legs = [Part.Wire([first.toShape()]), Part.Wire([second.toShape(), line.toShape()])]
                ends = [[start, corner], [corner, end + V(7, 0, 0)]]
                # The two legs' straight tubes through the corner, along each leg's tangent there
                tangent = V(corner.z - c2.z, 0, -(corner.x - c2.x)).normalize()
                if tangent.z < 0:
                    tangent = -tangent
                straight = [
                    Part.LineSegment(corner - along * 2 * radius, corner + along * 2 * radius).toShape()
                    for along in (V(0, 0, 1), tangent)
                ]
                box = shape.BoundBox
                box.enlarge(1)
                margin = 0.05
                held = clear = 0

                def halton(i, base):
                    f, x = 1.0, 0.0
                    while i:
                        f /= base
                        x += f * (i % base)
                        i //= base
                    return x

                for i in range(1, 1201):
                    at = V(
                        box.XMin + halton(i, 2) * box.XLength,
                        box.YMin + halton(i, 3) * box.YLength,
                        box.ZMin + halton(i, 5) * box.ZLength,
                    )
                    point = Part.Vertex(at)
                    near = [leg.distToShape(point)[0] for leg in legs]
                    for leg, d, (a, b) in zip(legs, near, ends):
                        if d < radius - margin and min((at - a).Length, (at - b).Length) > d + margin:
                            held += 1
                            self.assertTrue(shape.isInside(at, 1e-6, True), (radius, tuple(at)))
                            break
                    else:
                        if min(near + [axis.distToShape(point)[0] for axis in straight]) > radius + margin:
                            clear += 1
                            self.assertFalse(shape.isInside(at, 1e-6, True), (radius, tuple(at)))
                self.assertGreater(held, 50)
                self.assertGreater(clear, 50)
                tubes = math.pi * radius**2 * (r1 * math.pi / 2 + r2 * (a0 - math.pi / 2) + 7)
                self.assertLess(pipe.Shape.Volume, tubes)
                self.assertGreater(pipe.Shape.Volume, 0.998 * tubes)

    def testFatCircleWhoseStubNeverComesLooseIsRefused(self):
        """ops#1303 (New 90 deg Bend #16's kind): the spine of testFatCircleOnArcsInPerpendicularPlanesRetried,
        with no line after the second arc, swept from either end. With a circle of r 9.5 the first leg's
        straight extension (radius 9.5 about the Z axis) reaches past the second arc's end plane x = 9,
        where nothing of the other leg is: a channel at 9 < x < 9.5 keeps the stub attached to its leg.
        Onshape fails this sweep in both directions for every circle wider than 9 (ora-e, ops#1098), so
        the mitre refuses it, loudly, as Onshape does. r 9 (no channel) builds Onshape's corner rule
        (notes/pipe-kink-corner-1098.md section 1), built without the pipe from exact tori (revolved discs),
        the straight tubes and booleans: A u B u (A's tube n B') u (B's tube n A'), within 1e-5."""
        c1, r1 = V(0, -10, 20), 10.0
        start, corner = V(0, -10, 10), V(0, 0, 20)
        m1 = c1 + V(0, r1 * math.cos(-math.pi / 4), r1 * math.sin(-math.pi / 4))
        c2, end = V(9, 0, 14.4), V(9, 0, 25)
        r2 = (corner - c2).Length
        a0 = math.atan2(corner.z - c2.z, corner.x - c2.x)
        am = (a0 + math.pi / 2) / 2
        m2 = c2 + V(r2 * math.cos(am), 0, r2 * math.sin(am))
        tangent = V(corner.z - c2.z, 0, -(corner.x - c2.x)).normalize()
        if tangent.z < 0:
            tangent = -tangent

        def leg(at, normal, radius, centre, axis, degrees, far):
            disc = Part.Face(Part.Wire(Part.makeCircle(radius, at, normal)))
            for sign in (1, -1):
                solid = disc.revolve(centre, axis * sign, degrees)
                if any(
                    (f.CenterOfMass - far).Length < 1e-6 for f in solid.Faces if f.Surface.isPlanar()
                ):
                    return solid
            self.fail("revolve")

        def reference(radius):
            a = leg(start, V(0, 1, 0), radius, c1, V(1, 0, 0), 90.0, corner)
            b = leg(corner, tangent, radius, c2, V(0, 1, 0), math.degrees(a0 - math.pi / 2), end)
            aTube = Part.makeCylinder(radius, 30, corner, V(0, 0, 1))
            bTube = Part.makeCylinder(radius, 30, corner, -tangent)
            return a.fuse([b, aTube.common(b.fuse(bTube)), bTube.common(a.fuse(aTube))]).Volume

        for radius, reverse in itertools.product((9, 9.5), (False, True)):
            with self.subTest(radius=radius, reverse=reverse):
                self.renew()
                if reverse:
                    edges = [Part.Arc(end, m2, corner), Part.Arc(corner, m1, start)]
                    at = App.Placement(end, App.Rotation(V(0, 0, 1), V(-1, 0, 0)))
                else:
                    edges = [Part.Arc(start, m1, corner), Part.Arc(corner, m2, end)]
                    at = App.Placement(start, App.Rotation(V(0, 0, 1), V(0, 1, 0)))
                pipe = self.pipe(edges, radius=radius, at=at)
                if radius > 9:
                    self.assertFalse(pipe.isValid())
                    self.assertIn("trimmed against each other", pipe.getStatusString())
                    continue
                self.assertValidSolid(pipe)
                expected = reference(radius)
                self.assertAlmostEqual(pipe.Shape.Volume, expected, delta=1e-5 * expected)

    def testArcsOfOtherSizesAgainstOnshape(self):
        """RB238 (R 5 through 180 degrees), RB239 (R 10 through 90) and RB240 (R 10 through 135),
        each then a 90 degree kink and a line of 20: the exact sweep, above Onshape's B-spline
        build by at most the named bound, which grows with the arc's angle."""
        s3 = math.sqrt(3) / 2
        c45, c225 = math.cos(math.pi / 4), math.cos(3 * math.pi / 8)
        rows = (
            (
                Part.Arc(V(0, 0, 0), V(5, 0, 5), V(10, 0, 0)),
                V(s3, -0.5, 0),
                180,
                449.135922675,
                449.135922675 - 0.149621752,
            ),
            (
                Part.Arc(V(0, 0, 0), V(10 - 10 * c45, 0, 10 * c45), V(10, 0, 10)),
                V(0, -0.5, s3),
                90,
                448.954864605,
                448.946759436,
            ),
            (
                Part.Arc(V(0, 0, 0), V(10 - 10 * c225, 0, 10 * math.sin(3 * math.pi / 8)), V(10 + 10 * c45, 0, 10 * c45)),
                V(0.612372, -0.5, 0.612372),
                135,
                547.650894507,
                547.578045072,
            ),
        )
        for arc, direction, degrees, exact, onshape in rows:
            with self.subTest(degrees=degrees):
                self.renew()
                end = arc.toShape().Vertexes[-1].Point
                line = Part.LineSegment(end, end + direction.normalize() * 20)
                pipe = self.pipe([arc, line])
                self.assertValidSolid(pipe)
                torus = math.pi * 4 * arc.toShape().Length
                self.assertOnshape(pipe.Shape.Volume, exact, onshape, torus, degrees)

    def testArcThenLineTowardTheCentre(self):
        """An arc, then a line of 10 in its plane turned toward its centre: OCCT built a valid solid
        with material missing (482.046 at 90 degrees, below the plain union of the legs, 509.608).
        Now the mitre: 520.27482 at 90 degrees, and the reference's solid at 45 and 90."""
        for degrees in (45, 90):
            with self.subTest(degrees=degrees):
                self.renew()
                line = Part.LineSegment(V(20, 0, 20), V(20, 0, 20) + kinkDirection("in", degrees) * 10)
                pipe = self.pipe([ARC_R20, line])
                self.assertValidSolid(pipe)
                self.assertReference(pipe, [[ARC_R20.toShape()], [line.toShape()]])
                if degrees == 90:
                    self.assertAlmostEqual(pipe.Shape.Volume, 520.27482, delta=1e-3)

    def testKinksAtAndAboveTheFloor(self):
        """In, out and across at 5 and 10 degrees: the mitre, the reference's solid, near the legs'
        own volume (the corner adds little): 520.448 to 1e-3. Before, across 10 built 3e-5 under,
        and "out" 5 stopped."""
        for kind in ("in", "out", "across"):
            for degrees in (5, 10):
                with self.subTest(kind=kind, degrees=degrees):
                    self.renew()
                    end = V(20, 0, 20) + kinkDirection(kind, degrees) * 10
                    line = Part.LineSegment(V(20, 0, 20), end)
                    pipe = self.pipe([ARC_R20, line])
                    self.assertValidSolid(pipe)
                    self.assertAlmostEqual(pipe.Shape.Volume, 520.448, delta=1e-3)
                    self.assertReference(pipe, [[ARC_R20.toShape()], [line.toShape()]])

    def testUnderTheFloorNeverLosesALeg(self):
        """Under 5 degrees the mitre's booleans lose a leg ("out" 2 and 3: 407.7); OCCT's corner
        is kept there: a valid solid of the legs' volume, or today's stop, never a lost leg."""
        for kind in ("in", "out", "across"):
            for degrees in (2, 3):
                with self.subTest(kind=kind, degrees=degrees):
                    self.renew()
                    end = V(20, 0, 20) + kinkDirection(kind, degrees) * 10
                    pipe = self.pipe([ARC_R20, Part.LineSegment(V(20, 0, 20), end)])
                    if pipe.isValid():
                        self.assertAlmostEqual(pipe.Shape.Volume, 520.448, delta=0.01)
                    else:
                        self.assertIn("isn't a valid solid", pipe.getStatusString())

    def testTwoArcsAcrossPlanes(self):
        """RB141: arc A, then arc B (R 20, 90 degrees) across planes at a 90 degree kink, then a
        tangent line of 10. A circle of r 2 centred: 915.358 (Onshape 915.3156, its spline faces);
        a circle of r 1 off the path by 1: 231.782 at 90 degrees, end cap centred at (20.866,
        15.7308, 52.7535), and 230.256 at 30 degrees. OCCT's corner was invalid on all three."""
        s3 = math.sqrt(3) / 2
        corner = V(20, 0, 20)

        def spine(tangent, towards):
            tangent = V(tangent).normalize()
            centre = corner + V(towards).normalize() * 20
            u, w = corner - centre, tangent * 20

            def at(a):
                return centre + u * math.cos(a) + w * math.sin(a)

            arc = Part.Arc(at(0), at(math.pi / 4), at(math.pi / 2))
            return arc, Part.LineSegment(at(math.pi / 2), at(math.pi / 2) - u.normalize() * 10)

        across = V(s3, -0.25, 0.433012702)
        toward30 = (V(0, 0, 1) - across * across.z).normalize()
        rows = (
            ((0, -0.5, s3), (0, s3, 0.5), 2, 0, 915.358, None),
            ((0, -0.5, s3), (0, s3, 0.5), 1, 1, 231.782, V(20.866, 15.7308, 52.7535)),
            (across, toward30, 1, 1, 230.256, None),
        )
        for tangent, towards, radius, centre, volume, cap in rows:
            with self.subTest(radius=radius, volume=volume):
                self.renew()
                arc, line = spine(tangent, towards)
                pipe = self.pipe([ARC_R20, arc, line], radius, centre)
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, volume, delta=2e-3)
                self.assertReference(
                    pipe, [[ARC_R20.toShape()], [arc.toShape(), line.toShape()]], radius, centre
                )
                if cap:
                    end = line.toShape().Vertexes[-1].Point
                    caps = [
                        f
                        for f in pipe.Shape.Faces
                        if f.Surface.isPlanar() and f.CenterOfMass.distanceToPoint(end) < 3
                    ]
                    self.assertEqual(len(caps), 1)
                    self.assertLess(caps[0].CenterOfMass.distanceToPoint(cap), 1e-3)

    def testTheArcStaysATorus(self):
        """RB236 refined: the exact faces, five (Onshape has four: its arc face is one B-spline
        through the kink, the fork's is the torus plus a sliver of its extension's cylinder, a
        named difference): the torus 386.778686 and the sliver 8.0, the line's cylinder and two
        caps."""
        line = Part.LineSegment(V(20, 0, 20), V(20, -10, 37.320508075688775))
        pipe = self.pipe([ARC_R20, line], Refine=True)
        self.assertValidSolid(pipe)
        kinds = sorted(f.Surface.__class__.__name__ for f in pipe.Shape.Faces)
        self.assertEqual(kinds, ["Cylinder", "Cylinder", "Plane", "Plane", "Toroid"])
        torus = [f for f in pipe.Shape.Faces if isinstance(f.Surface, Part.Toroid)][0]
        self.assertAlmostEqual(torus.Area, 386.778686, delta=1e-3)
        cylinders = [f for f in pipe.Shape.Faces if isinstance(f.Surface, Part.Cylinder)]
        self.assertAlmostEqual(min(f.Area for f in cylinders), 8.0, delta=1e-3)

    def testKinksBetweenLinesKeepOcctsCorner(self):
        """Two lines of 10 at 90 degrees, and up 10, across 1, up 10: OCCT's corner, unchanged,
        pi * 4 * 20 and pi * 4 * 21, four faces on the first."""
        pipe = self.pipe(
            [Part.LineSegment(V(0, 0, 0), V(0, 0, 10)), Part.LineSegment(V(0, 0, 10), V(10, 0, 10))]
        )
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, math.pi * 80, 5)
        self.assertEqual(len(pipe.Shape.Faces), 4)
        self.renew()
        points = [V(0, 0, 0), V(0, 0, 10), V(1, 0, 10), V(1, 0, 20)]
        pipe = self.pipe([Part.LineSegment(a, b) for a, b in zip(points, points[1:])])
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, math.pi * 84, 5)

    def assertRefusesOrHolds(self, pipe, holds, xmax):
        """Refused, or a valid solid holding each point of `holds` and reaching no further than
        `xmax` along X (no spur past the legs)."""
        if not pipe.isValid():
            self.assertIn("'Right corner' can't join the sweep", pipe.getStatusString())
            return
        self.assertValidSolid(pipe)
        for point in holds:
            self.assertTrue(pipe.Shape.isInside(point, 1e-6, True), point)
        self.assertLessEqual(pipe.Shape.BoundBox.XMax, xmax + 1e-4)

    def testShortArcNeverLosesItsLeg(self):
        """An arc of R 20 only 3 long (ending at (20, 0, 20) along +X), then a line of 10 turned
        90 degrees across: the arc's extension past the kink (3) is larger than the arc's own
        remainder past the line's tube. Picked by size, the remainder was dropped and a spur to
        x = 23 kept (review r1, ShortArcAcross). Now refused, or the arc kept and nothing past
        x = 22 (the line's tube)."""
        alpha = 3.0 / 20

        def onArc(t):
            return V(20 - 20 * math.sin(t), 0, 20 * math.cos(t))

        arc = Part.Arc(onArc(alpha), onArc(alpha / 2), onArc(0))
        line = Part.LineSegment(V(20, 0, 20), V(20, 10, 20))
        start = onArc(alpha)
        tangent = V(math.cos(alpha), 0, math.sin(alpha))
        pipe = self.pipe([arc, line], at=App.Placement(start, App.Rotation(V(0, 0, 1), tangent)))
        self.assertRefusesOrHolds(pipe, [onArc(alpha / 2), start + tangent * 0.01], 22)

    def testOffsetProfileInwardNeverKeepsTheExtension(self):
        """An arc of R 4 from (16, 0, 16) to (20, 0, 20), then a line of 10 turned 90 degrees
        toward the arc's centre; a circle of r 1 set 1 inside the spine. The two extended legs
        don't cut each other through: a whole extension stayed with its leg, a spur to x = 23
        whose size followed the extension's margin (review r1, SpurInward). Then refused (ops#1289).
        Now Onshape's build (RB273): 38.829875438, nothing past x = 20, the arc's middle section
        held. Onshape too leaves out the line's tube corners above the torus, which the trim drops
        (stubs holding the extension). Faces refined: Onshape's 4. The fork built a fifth, a sliver
        of the torus's extension; no build since integration dfb44a96f4 keeps it (ops#1303)."""
        start = V(16, 0, 16)
        c45 = math.cos(math.pi / 4)
        arc = Part.Arc(start, start + V(4 - 4 * c45, 0, 4 * c45), V(20, 0, 20))
        line = Part.LineSegment(V(20, 0, 20), V(20, 0, 10))
        pipe = self.pipe([arc, line], radius=1, centre=1, at=start, Refine=True)
        middle = start + V(4 - 4 * c45, 0, 4 * c45) + V(c45, 0, -c45)
        self.assertRefusesOrHolds(pipe, [middle], 20)
        self.assertAlmostEqual(pipe.Shape.Volume, 38.829875438, delta=KINK_JOIN_TOLERANCE * 38.829875438)
        self.assertEqual(len(pipe.Shape.Faces), 4)

    def kinkPipe(self, case, geometry):
        """RB270-RB275's paths, a circle of r 0.5 unless `geometry` says otherwise, Refine on:
        "LA" with offSpinePipe's line and arc; "AL" an arc of R 4 from the origin (along +Z) to
        (4, 0, 4) (along +X), then a line of 10 turned `degrees` "in" (toward the arc's centre) or
        "out"; "TK" LA "out" `degrees`, then from the arc's end (the origin, along -Z) a line of 10 turned
        10 degrees toward -X."""
        shape, kind, degrees = case
        c45 = math.cos(math.pi / 4)
        if shape == "AL":
            a = math.radians(degrees)
            arc = Part.Arc(V(0, 0, 0), V(4 - 4 * c45, 0, 4 * c45), V(4, 0, 4))
            d = V(math.cos(a), 0, -math.sin(a) if kind == "in" else math.sin(a))
            return self.pipe([arc, Part.LineSegment(V(4, 0, 4), V(4, 0, 4) + d * 10)], geometry=geometry, Refine=True)
        kink, a = V(4, 0, 4), math.radians(degrees)
        d = V(math.cos(a), 0, math.sin(a))
        arc = Part.Arc(kink, V(4 - 4 * c45, 0, 4 * c45), V(0, 0, 0))
        edges = [Part.LineSegment(kink + d * 10, kink), arc]
        if shape == "TK":
            b = math.radians(10)
            edges.append(Part.LineSegment(V(0, 0, 0), V(-math.sin(b), 0, -math.cos(b)) * 10))
        at = App.Placement(kink + d * 10, App.Rotation(V(0, 0, 1), d * -1))
        return self.pipe(edges, at=at, geometry=geometry, Refine=True)

    def testOnshapesKinkedSweepsBuild(self):
        """ops#1289, RB270-RB275: kinked sweeps Onshape builds, which the check that each plain leg's
        own side of the bisector plane is held (review r4) refused: its booleans of the plain leg
        with the result, which share the legs' surfaces, came back all lost. The trim builds
        Onshape's solid: its volume within the join's tolerance, and its faces refined, Onshape's
        count. The fork used to add the curved legs' extension slivers (1 per profile wire at a
        curved leg end, 2 at "AL out 15"); no build since integration dfb44a96f4 keeps them
        (ops#1303). The annulus row lies between the bisector mitre (10.086168) and Onshape, which
        keeps 6.9e-5 over that mitre at the kink (RB271); with the slivers gone the fork keeps
        1.6e-5 of it, 5.3e-6 under Onshape: that row takes a tolerance of 6e-6, the rest the join's."""
        rows = (
            (("LA", "out", 10), models.circle(0.5, 0, 0.5), 13.336942137, 4, KINK_JOIN_TOLERANCE),
            (("LA", "out", 10), models.circle(0.51, 0, 0.5), 13.347905447, 4, KINK_JOIN_TOLERANCE),
            (("AL", "in", 5), models.circle(0.5, 0, 0.5), 12.137634527, 4, KINK_JOIN_TOLERANCE),
            (("AL", "in", 5), [models.circle(0.6, 0, 0.5), models.circle(0.6, 0, 0.2)], 10.086237007, 6, 6e-6),
            (("AL", "in", 5), models.circle(0.5, 0.7, 0.5), 12.137634527, 4, KINK_JOIN_TOLERANCE),
            (("TK", "out", 15), models.circle(0.5, 0, 0.5), 21.087597253, 5, KINK_JOIN_TOLERANCE),
            (("AL", "out", 15), models.circle(-0.5, 0, 0.5), 13.302296872, 4, KINK_JOIN_TOLERANCE),
            (("AL", "out", 15), models.circle(-0.5, 0.7, 0.5), 13.302296872, 4, KINK_JOIN_TOLERANCE),
        )
        for case, geometry, onshape, faces, tolerance in rows:
            with self.subTest(case=case, geometry=geometry):
                self.renew()
                pipe = self.kinkPipe(case, geometry if isinstance(geometry, list) else [geometry])
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, onshape, delta=tolerance * onshape)
                self.assertEqual(len(pipe.Shape.Faces), faces)

    def testOnshapesByPlaneKinksKeepTheSeamStubsShortfall(self):
        """ops#1289, RB283-RB285 and RB288 (f): LA "out" with the section wholly inside the turn. The
        trim drops the seam stubs, which hold some of their leg's extension and, where the seam
        leaves the bisector plane, some of the plain leg on its own side; Onshape drops the same, so
        these build up to 0.105 under the bisector mitre (out 89, 2.8 off), at Onshape's volume
        within the join's tolerance. PR 635's measure of that shortfall refused out 89 at 1.5 and
        2.8 off (notes/pipe-kink-corner-1098.md section 12). Also r5's slivers at out 75 / 2.0 and
        out 60 / 2.8 (not measured in Onshape): the same stubs, built."""
        circle = models.circle
        rows = (
            (45, [circle(0.9, 0, 0.5)], 13.318465941),
            (60, [circle(0.9, 0, 0.5)], 13.096068567),
            (89, [circle(0.9, 0, 0.5)], 12.571086018),
            (45, [circle(1.5, 0, 0.5)], 13.675255184),
            (60, [circle(1.5, 0, 0.5)], 13.310488682),
            (89, [circle(1.5, 0, 0.5)], 12.467383937),
            (89, [circle(2.8, 0, 0.5)], 12.309739337),
            (60, models.rectangle(0.6, -1.5, 1.0, 1.5), 19.954920536),
            (60, models.rectangle(0.6, -0.4, 1.4, 0.4), 10.700314073),
            (75, [circle(2.0, 0, 0.5)], None),
            (60, [circle(2.8, 0, 0.5)], None),
        )
        for degrees, geometry, onshape in rows:
            with self.subTest(degrees=degrees, onshape=onshape):
                self.renew()
                pipe = self.kinkPipe(("LA", "out", degrees), geometry)
                self.assertValidSolid(pipe)
                if onshape:
                    self.assertAlmostEqual(pipe.Shape.Volume, onshape, delta=KINK_JOIN_TOLERANCE * onshape)

    def testALoosePieceOfALegIsKept(self):
        """ops#1289, RB286-RB288: at a small "out" turn with the circle well clear of the turn's axis
        the line's extension crosses the arc's tube a second time and cuts a piece of the plain arc
        leg loose, which holds none of the arc's extension. Dropped, the arc leg lost 0.008 to
        0.014 (review r4); Onshape holds it (RB286), and so does the trim now: Onshape's volume
        within the join's tolerance. The controls beside them (RB287) make no loose piece. TK
        (the same kink, then a line turned 10 degrees at the arc's end; RB288 (e)) at 0.7 off: the
        measure refused it. With a tangent line of 300 after the arc (review r4b, p9) the pipe is
        the same plus the line's cylinder. At "out" 6, 1.2 off the build is 7.2e-5 over Onshape's
        (5.1e-6 of it): a sliver at the seam the trim keeps over the bisector mitre, which Onshape
        doesn't there (ops#1294's extra material, not the loose piece): 1e-4 for that row."""
        rows = (
            (5, 0.9, 13.837399369, None),
            (5, 1.0, 13.953912433, None),
            (5, 1.2, 14.186938833, None),
            (6, 1.2, 14.170459089, 1e-4),
            (5, 0.8, 13.720886404, None),
            (6, 1.0, 13.940178631, None),
        )
        for degrees, offset, onshape, delta in rows:
            with self.subTest(degrees=degrees, offset=offset):
                self.renew()
                pipe = self.kinkPipe(("LA", "out", degrees), [models.circle(offset, 0, 0.5)])
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, onshape, delta=delta or KINK_JOIN_TOLERANCE * onshape)
        self.renew()
        pipe = self.kinkPipe(("TK", "out", 5), [models.circle(0.7, 0, 0.5)])
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, 21.362209233, delta=KINK_JOIN_TOLERANCE * 21.362209233)
        self.renew()
        kink, a, c45 = V(4, 0, 4), math.radians(5), math.cos(math.pi / 4)
        d = V(math.cos(a), 0, math.sin(a))
        edges = [
            Part.LineSegment(kink + d * 10, kink),
            Part.Arc(kink, V(4 - 4 * c45, 0, 4 * c45), V(0, 0, 0)),
            Part.LineSegment(V(0, 0, 0), V(0, 0, -300)),
        ]
        at = App.Placement(kink + d * 10, App.Rotation(V(0, 0, 1), d * -1))
        pipe = self.pipe(edges, radius=0.5, centre=0.9, at=at)
        self.assertValidSolid(pipe)
        expected = 13.837399369 + math.pi * 0.25 * 300
        self.assertAlmostEqual(pipe.Shape.Volume, expected, delta=KINK_JOIN_TOLERANCE * expected)

    def testAPieceOfALegWithASliverOfItsExtensionIsNeverDropped(self):
        """Review r7, OutsideCircleOut5 and OutsideCircleOut10Far: the circle set off on the outside
        of the turn (toward the arc's centre). The piece the line's extension cuts loose from the
        arc leg starts just past the arc's own normal plane, so it holds a sliver of the arc's
        extension (0.3 % of it at "out" 5, 0.9 off; 4 % at "out" 10, 2.0 off) and read as a stub:
        dropped, the arc leg lost 0.0066 and 0.044 against the bisector mitre (11.740177,
        10.596236; Onshape unmeasured). A stub holds at least half extension (the kink tests' stubs
        67 % or more): such a piece refuses. The control at 0.6 off makes no such piece: the mitre."""
        for degrees, offset, mitre in ((5, -0.9, 11.740177), (10, -2.0, 10.596236), (5, -0.6, None)):
            with self.subTest(degrees=degrees, offset=offset):
                self.renew()
                pipe = self.kinkPipe(("LA", "out", degrees), [models.circle(offset, 0, 0.5)])
                if mitre is None:
                    self.assertValidSolid(pipe)
                else:
                    self.assertRefuses(pipe, "couldn't be trimmed")

    def testTouchingTheAxisAtTheFloorIsPinned(self):
        """Review r7, TouchingCircleOut5 (debt, ops#1300; ruling c888 (a)): line of 10 "out"
        exactly 5 degrees (the mitre's floor) into the arc of R 4, then a tangent line of 10; a
        circle of r 1 centred 1.0 off, touching the turn's axis. The build is 0.0025 under the
        bisector mitre (87.231554; 2.9e-5 of the pipe), and no boolean near the kink reads it
        reliably there. Onshape unmeasured (RB249, r 0.5 touching at 5, is the mitre). Pinned to
        today's value so a change shows; the oracle row in the issue decides what is right."""
        kink, a, c45 = V(4, 0, 4), math.radians(5), math.cos(math.pi / 4)
        d = V(math.cos(a), 0, math.sin(a))
        edges = [
            Part.LineSegment(kink + d * 10, kink),
            Part.Arc(kink, V(4 - 4 * c45, 0, 4 * c45), V(0, 0, 0)),
            Part.LineSegment(V(0, 0, 0), V(0, 0, -10)),
        ]
        at = App.Placement(kink + d * 10, App.Rotation(V(0, 0, 1), d * -1))
        pipe = self.pipe(edges, radius=1, centre=1.0, at=at)
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, 87.229068, delta=1e-5)

    def testAHollowProfileNeverPlugsTheOtherLegsBore(self):
        """Review r7b, AnnulusInsideIn75BorePlugged and ...Out85: a line of 10 into the arc of R 4,
        turned "in" 75 or "out" 85; an annulus r 0.5 / bore 0.2 set 0.6 off on the inside of the turn.
        Where the legs overlap, the arc leg's wall crosses the line leg's bore; the trim leaves that
        crossing as a piece of about 0.04 past the bisector plane, in the line's bore. It read as
        loose (no extension, wholly in its plain leg) and was kept: one solid with two shells, the
        bore sealed (the bisector mitre leaves it open). A loose piece lies wholly on its own leg's
        side of the plane (RB286's does); this one lies wholly on the other leg's side: dropped, as
        the mitre drops it. Onshape builds "in" 45 and 75 with the bore open, one shell, six faces
        (RB297, RB298; ops#1304). "in" 30 makes no such piece."""
        c45 = math.cos(math.pi / 4)
        kink = V(4, 0, 4)
        onshape = {("in", 45): 9.789746901, ("in", 75): 9.492258659}
        for kind, degrees in (("in", 75), ("in", 45), ("out", 85), ("in", 30)):
            with self.subTest(kind=kind, degrees=degrees):
                self.renew()
                a = math.radians(degrees)
                d = V(math.cos(a), 0, math.sin(a) if kind == "out" else -math.sin(a))
                edges = [
                    Part.LineSegment(kink + d * 10, kink),
                    Part.Arc(kink, V(4 - 4 * c45, 0, 4 * c45), V(0, 0, 0)),
                ]
                at = App.Placement(kink + d * 10, App.Rotation(V(0, 0, 1), d * -1))
                x = 0.6 if kind == "out" else -0.6
                pipe = self.pipe(edges, at=at, geometry=[models.circle(x, 0, 0.5), models.circle(x, 0, 0.2)])
                self.assertValidSolid(pipe)
                # The bore open: one shell, and the line leg's bore axis, from its far end to 0.02
                # short of where the bisector plane first meets the bore, holds no material
                self.assertEqual(len(pipe.Shape.Shells), 1)
                along = d * -1
                start = kink + d * 10 + at.Rotation.multVec(V(x, 0, 0))
                normal = (along + V(-1, 0, 0)).normalize()
                v = along.cross(V(0, 1, 0)).normalize()
                reach = min(
                    (kink - (start + (V(0, 1, 0) * math.cos(t) + v * math.sin(t)) * 0.2)).dot(normal)
                    / along.dot(normal)
                    for t in (math.radians(i) for i in range(360))
                ) - 0.02
                for i in range(41):
                    point = start + along * (reach * i / 40)
                    self.assertFalse(pipe.Shape.isInside(point, 1e-7, True), (i, point))
                if (kind, degrees) in onshape:
                    self.assertAlmostEqual(pipe.Shape.Volume, onshape[(kind, degrees)], delta=1e-5)

    def testAHollowProfileOutsideTheTurnKeepsItsWall(self):
        """Review r8, AnnulusOutsideOut75WallHole: the annulus r 0.5 / bore 0.2 of the test above set
        0.6 off on the outside of the turn. One leg's extension wall inside the other leg's extended
        bore, on its own side of the bisector plane, read as a stub and was dropped: a hole through
        the corner's outer wall, 0.08 to 0.09 short, one valid shell. Onshape closes the wall (RB303):
        "out" 75 10.726557477, "out" 60 10.576161608, "in" 60 11.819159743, each 0.0017 to 0.0023
        under the bisector mitre on the arc's side; the fork builds the mitre (10.728272, 10.577871,
        11.821441), so within 0.0025 of Onshape, never the hole's 0.08."""
        c45 = math.cos(math.pi / 4)
        kink = V(4, 0, 4)
        onshape = {("out", 75): 10.726557477, ("out", 60): 10.576161608, ("in", 60): 11.819159743}
        for (kind, degrees), volume in onshape.items():
            with self.subTest(kind=kind, degrees=degrees):
                self.renew()
                a = math.radians(degrees)
                d = V(math.cos(a), 0, math.sin(a) if kind == "out" else -math.sin(a))
                edges = [
                    Part.LineSegment(kink + d * 10, kink),
                    Part.Arc(kink, V(4 - 4 * c45, 0, 4 * c45), V(0, 0, 0)),
                ]
                at = App.Placement(kink + d * 10, App.Rotation(V(0, 0, 1), d * -1))
                x = -0.6 if kind == "out" else 0.6
                pipe = self.pipe(edges, at=at, geometry=[models.circle(x, 0, 0.5), models.circle(x, 0, 0.2)])
                self.assertValidSolid(pipe)
                self.assertEqual(len(pipe.Shape.Shells), 1)
                self.assertAlmostEqual(pipe.Shape.Volume, volume, delta=0.0025)

    def testNoWedgeOfTheExtensionPastTheCorner(self):
        """Review r2, RectObliqueSliver: arc R 4 (0, 0, 0) to (4, 0, 4), a rectangle 1.6 x 1.0. A line
        of 10 turned 10 degrees in builds; turned 10 degrees oblique (in and +Y at once), the line's
        tube didn't cut the arc's extension through, and a wedge of 0.04 of it stayed with the arc
        past the corner, which the sampled tip check missed. Now the part of each main piece in its
        extension past the bisector plane, outside the other leg's straight tube, is measured: it
        refuses. Onshape's result there isn't measured; before the fix OCCT's corner was invalid."""
        c45, a = math.cos(math.pi / 4), math.radians(10)
        arc = Part.Arc(V(0, 0, 0), V(4 - 4 * c45, 0, 4 * c45), V(4, 0, 4))
        rectangle = models.rectangle(-0.8, -0.5, 0.8, 0.5)
        for side, refused in ((V(0, 0, -1), False), (V(0, c45, -c45), True)):
            with self.subTest(side=side):
                self.renew()
                end = V(4, 0, 4) + (V(math.cos(a), 0, 0) + side * math.sin(a)) * 10
                pipe = self.pipe([arc, Part.LineSegment(V(4, 0, 4), end)], geometry=rectangle)
                if refused:
                    self.assertRefuses(pipe, "couldn't be trimmed")
                else:
                    self.assertValidSolid(pipe)

    def testThinProfileFindsItsCaps(self):
        """Review r2, ThinAngleIn45: an L angle 2 x 2 with legs 0.2 thick along an arc of R 6 through
        60 degrees, then a line of 10 turned 45 degrees in. The cap's points came from a 7 x 7 grid
        over its parameters, and none fell in a 0.2 leg: refused. Now from its triangulation: the
        mitre, 12.9825 (the two legs trimmed at the bisector plane, as OCCT's own corner gives)."""
        span = math.pi / 3
        start = V(6 - 6 * math.cos(span), 0, 6 * math.sin(span))
        half = span / 2
        arc = Part.Arc(V(0, 0, 0), V(6 - 6 * math.cos(half), 0, 6 * math.sin(half)), start)
        tangent = V(math.sin(span), 0, math.cos(span))
        inward = (V(6, 0, 0) - start).normalize()
        a = math.radians(45)
        line = Part.LineSegment(start, start + (tangent * math.cos(a) + inward * math.sin(a)) * 10)
        angle = models.polygon([(-1, -1), (1, -1), (1, -0.8), (-0.8, -0.8), (-0.8, 1), (-1, 1)])
        pipe = self.pipe([arc, line], geometry=angle)
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, 12.9825, delta=1e-3)

    def offSpinePipe(self, kind, degrees, offset):
        """Review r3's model: a line of 10 into an arc of R 4 from (4, 0, 4) (centre (4, 0, 0), along
        -X there), the line turned `degrees` "out" (the kink turns toward +Z, the arc bends away
        to -Z) or "in"; a circle of r 0.5 centred `offset` off the spine, along the line's start
        frame's X, which is +Z-ward (toward the turn's inside at "out", its outside at "in")."""
        kink, a = V(4, 0, 4), math.radians(degrees)
        d = V(math.cos(a), 0, math.sin(a) if kind == "out" else -math.sin(a))
        c45 = math.cos(math.pi / 4)
        arc = Part.Arc(kink, V(4 - 4 * c45, 0, 4 * c45), V(0, 0, 0))
        line = Part.LineSegment(kink + d * 10, kink)
        at = App.Placement(kink + d * 10, App.Rotation(V(0, 0, 1), d * -1))
        return self.pipe([line, arc], radius=0.5, centre=offset, at=at), line, arc, d * -1

    def bisectorMitre(self, line, arc, before, offset):
        """The legs meeting in the bisector plane: the line's tube run on past the kink, on its side
        of the plane, and the arc's own sweep with its straight tube back from the kink, on the
        other (`notes/pipe-kink-corner-1098.md` section 7; Onshape's build there, RB249-RB251)."""
        kink, after = V(4, 0, 4), V(-1, 0, 0)
        frame = App.Rotation(V(0, 0, 1), before)
        start = line.toShape().Vertexes[0].Point
        circle = Part.Wire(Part.makeCircle(0.5, start + frame.multVec(V(offset, 0, 0)), before))
        tube = Part.Face(circle).extrude(before * 12)
        turned = circle.copy()
        turned.translate(before * 10)
        turned.rotate(kink, before.cross(after), math.degrees(before.getAngle(after)))
        sweep = Part.BRepOffsetAPI.MakePipeShell(Part.Wire([arc.toShape()]))
        sweep.add(turned, Part.Vertex(kink), False, False)
        sweep.build()
        sweep.makeSolid()
        back = Part.Face(turned).extrude(after * -2)
        normal = (before + after).normalize()

        def side(direction):
            box = Part.makeBox(80, 80, 40, V(-40, -40, 0))
            box.Placement = App.Placement(kink, App.Rotation(V(0, 0, 1), direction))
            return box

        return tube.common(side(normal * -1)).fuse(sweep.shape().fuse(back).common(side(normal)))

    def testOffSpineCircleIsOnshapesBisectorMitre(self):
        """Review r3, LineArcOffCircleOut: with the circle set 0.5 off the spine it touches the turn's
        axis, wholly on the inside of the turn. Trimmed against each other, the line's extension
        kept a wedge past the bisector plane where the arc bends away (13.37760 at "out" 5,
        13.37351 at 6); Onshape builds the bisector mitre (RB249-RB251): 13.371348146 at "out" 5,
        13.364480462 at 6, 13.357607056 at 7, within the join's tolerance (its exact faces, a TORUS).
        "In" 5, the circle then outside the turn, keeps the trim: the exact mitre 13.439925, which
        Onshape's B-spline arc face (RB251) builds 0.00273 under."""
        rows = (("out", 5, 13.371348146), ("out", 6, 13.364480462), ("out", 7, 13.357607056))
        for kind, degrees, onshape in rows:
            with self.subTest(kind=kind, degrees=degrees):
                self.renew()
                pipe, *_ = self.offSpinePipe(kind, degrees, 0.5)
                self.assertValidSolid(pipe)
                self.assertAlmostEqual(pipe.Shape.Volume, onshape, delta=KINK_JOIN_TOLERANCE * onshape)
        self.renew()
        pipe, *_ = self.offSpinePipe("in", 5, 0.5)
        self.assertValidSolid(pipe)
        self.assertAlmostEqual(pipe.Shape.Volume, 13.439925, delta=KINK_JOIN_TOLERANCE * 13.439925)
        self.assertGreater(pipe.Shape.Volume - 13.437194561, 0)
        self.assertLess(pipe.Shape.Volume - 13.437194561, 0.003)

    def testCircleClearOfTheAxisIsTheBisectorMitre(self):
        """The circle set 0.6 and 0.8 off the spine, clear of the turn's axis on its inside: the
        bisector mitre built here, where the trim kept the same wedge (+0.0068 at "out" 5, 0.6 off)
        or was refused; and the circle 0.4 off, across the axis, where the trim is already the
        mitre. Onshape isn't measured off 0.5; the reference is RB249-RB251's construction."""
        for kind, degrees, offset in (("out", 5, 0.6), ("out", 6, 0.8), ("out", 5, 0.4)):
            with self.subTest(kind=kind, degrees=degrees, offset=offset):
                self.renew()
                pipe, line, arc, before = self.offSpinePipe(kind, degrees, offset)
                self.assertValidSolid(pipe)
                reference = self.bisectorMitre(line, arc, before, offset)
                delta = 4 * KINK_JOIN_TOLERANCE * reference.Volume
                self.assertAlmostEqual(pipe.Shape.Volume, reference.Volume, delta=delta)

    def testBisectorCutNeverTakesTheArcLeg(self):
        """Review r4's LineArcClearCircleOut and LineArcClearCircleOut09: the circle 1.0 and 0.9 off
        the spine, "out" 5. The bisector cut took a piece of the arc leg itself (0.0082 under the
        bisector mitre, unseen by the bookkeeping). Refused, or the bisector mitre: never less."""
        for offset in (1.0, 0.9):
            with self.subTest(offset=offset):
                self.renew()
                pipe, line, arc, before = self.offSpinePipe("out", 5, offset)
                if not pipe.isValid():
                    self.assertIn("'Right corner' can't join the sweep", pipe.getStatusString())
                    continue
                self.assertValidSolid(pipe)
                reference = self.bisectorMitre(line, arc, before, offset)
                delta = 4 * KINK_JOIN_TOLERANCE * reference.Volume
                self.assertAlmostEqual(pipe.Shape.Volume, reference.Volume, delta=delta)

    def testRefusals(self):
        """Loud stops, never a silent solid: a kink past 90 degrees beside the arc; a leg shorter
        than the mitres at its ends reach. (A closed spine keeps OCCT's corner, as before.)"""
        line = Part.LineSegment(V(20, 0, 20), V(20, 0, 20) + kinkDirection("in", 120) * 10)
        self.assertRefuses(self.pipe([ARC_R20, line]), "at most 90 degrees")
        self.renew()
        short = Part.LineSegment(V(20, 0, 20), V(20, 1, 20))
        self.assertRefuses(
            self.pipe([ARC_R20, short, Part.LineSegment(V(20, 1, 20), V(30, 1, 20))]), "shorter"
        )
        self.renew()
        line = Part.LineSegment(V(20, 0, 20), V(20, -10, 37.320508075688775))
        # Fixed mode: stopped loudly before the mitre (the spine turns edge-on to the profile)
        self.assertFalse(self.pipe([ARC_R20, line], Mode="Fixed").isValid())
