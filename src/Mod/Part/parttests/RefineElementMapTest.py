# SPDX-License-Identifier: LGPL-2.1-or-later

"""Part::Refine, Part::Reverse and Part::Scale keep the element map of their source (FreeCAD-CH
ops#453).

Designed model: two 10 mm boxes side by side, A at the origin and B at x = 10, fused into one
20 x 10 x 10 block (6 faces, 12 edges): by a Part::Refine of the unrefined fuse, or by the fuse's own
Refine under a Part::Reverse or a Part::Scale (uniform by 2, or by 2 along X only). A
Part::DatumPoint sits at the centre of each of the result's edges, and a Part::Fillet rounds the
bottom edge at the block's far end in X (radius 1; not on the Reverse, whose solid is inside out).

Each edit below leaves seven of the block's twelve edges exactly where they were, listed by their
midpoints in the block (a Scale's result has them scaled). A reference to one of those must stay on
it; a reference to any other edge must stay on an edge of its own direction or break loudly, and
never land on one of the seven unchanged edges. Without the map (a bare shape from
removeSplitter(), Reversed() or BRepBuilderAPI_Transform in their execute()) the references went by
index: all twelve points on a Refine moved to other edges silently, by 2.5 to 20 mm.

A Scale's or a Reverse's result is a copy of its source, and its names are the source's with a
copy section of the feature's own (CPY;1). A shape that holds the source and the copy, or two
copies of one source, tells them apart by that section: with the source's names verbatim their
twins differed only by the duplicate counter, which follows the inputs' order, so a reorder moved
references to the other twin (loudly where the solver saw the move, silently onto a Reverse's twin
in the same place)."""

import math
import unittest
from collections import Counter

import FreeCAD as App
import Part

V = App.Vector
TOL = 1e-6

# The bottom edge at the block's far end the fillet rounds; it is unchanged by every edit
FILLET_EDGE = (20, 5, 0)

EDITS = {
    # B lower: the top faces no longer merge
    "B.Height 10 -> 5": (
        lambda a, b: setattr(b, "Height", 5),
        [(0, 5, 0), (0, 0, 5), (0, 10, 5), (0, 5, 10), (10, 0, 0), (10, 10, 0), (20, 5, 0)],
    ),
    # A taller: the top faces no longer merge, B's end stays
    "A.Height 10 -> 15": (
        lambda a, b: setattr(a, "Height", 15),
        [(20, 5, 0), (20, 0, 5), (20, 10, 5), (20, 5, 10), (0, 5, 0), (10, 0, 0), (10, 10, 0)],
    ),
}

# How each feature puts the block into its result: (its setup, the block's point -> the result's)
TARGETS = {
    "Refine": (None, lambda p: V(*p)),
    "Reverse": (None, lambda p: V(*p)),
    "Scale": ({"Uniform": True, "UniformScale": 2}, lambda p: V(*p) * 2),
    "Scale along X": (
        {"Uniform": False, "XScale": 2, "YScale": 1, "ZScale": 1},
        lambda p: V(2 * p[0], p[1], p[2]),
    ),
}


def midpoint(edge):
    return edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)


def direction(edge):
    return (edge.Vertexes[-1].Point - edge.Vertexes[0].Point).normalize()


def edgeAt(shape, point):
    """The index of the edge of `shape` whose midpoint is `point`, or None."""
    for i, edge in enumerate(shape.Edges, 1):
        if (midpoint(edge) - point).Length < TOL:
            return i
    return None


class RefineElementMapTest(unittest.TestCase):
    def setUp(self):
        self.doc = None

    def tearDown(self):
        if self.doc:
            App.closeDocument(self.doc.Name)
            self.doc = None

    def model(self, target):
        """The block as `target` makes it, recomputed; the fuse and the target."""
        self.tearDown()
        self.doc = doc = App.newDocument("RefineElementMapTest")
        self.a = doc.addObject("Part::Box", "A")
        self.b = doc.addObject("Part::Box", "B")
        self.b.Placement = App.Placement(V(10, 0, 0), App.Rotation())
        fuse = doc.addObject("Part::Fuse", "Fuse")
        fuse.Base, fuse.Tool = self.a, self.b
        fuse.Refine = target != "Refine"
        setup = TARGETS[target][0]
        if target == "Refine":
            result = doc.addObject("Part::Refine", "Refine")
            result.Source = fuse
        elif target == "Reverse":
            result = doc.addObject("Part::Reverse", "Reverse")
            result.Source = fuse
        else:
            result = doc.addObject("Part::Scale", "Scale")
            result.Base = fuse
            for name, value in setup.items():
                setattr(result, name, value)
        doc.recompute()
        self.assertTrue(result.isValid(), result.getStatusString())
        return fuse, result

    def testResultNamesEveryElement(self):
        """Each result has an element map that names each of its faces, edges and vertexes.
        Their execute() dropped it: ElementMapSize 0, no edge named."""
        for target in TARGETS:
            with self.subTest(target=target):
                fuse, result = self.model(target)
                if target == "Refine":
                    # The Refine merges the fuse's split faces
                    self.assertEqual(len(fuse.Shape.Faces), 10)
                shape = result.Shape
                self.assertEqual(
                    (len(shape.Faces), len(shape.Edges), len(shape.Vertexes)), (6, 12, 8)
                )
                self.assertGreater(shape.ElementMapSize, 0)
                for kind, elements in (("Face", shape.Faces), ("Edge", shape.Edges),
                                       ("Vertex", shape.Vertexes)):
                    for i in range(1, len(elements) + 1):
                        name = "%s%d" % (kind, i)
                        self.assertTrue(shape.ElementReverseMap.get(name), name)

    def warned(self, obj):
        return any(
            entry.get("warning_level") not in (None, "", "none")
            for entry in App.getReferenceReport(obj)
        )

    def testReferencesStayOnTheirEdges(self):
        for target in TARGETS:
            for name, (edit, unchanged) in EDITS.items():
                with self.subTest(target=target, edit=name):
                    self.referencesStayOnTheirEdges(target, edit, unchanged)

    def referencesStayOnTheirEdges(self, target, edit, unchanged):
        _, result = self.model(target)
        doc, place = self.doc, TARGETS[target][1]
        points = []
        for i, edge in enumerate(result.Shape.Edges, 1):
            point = doc.addObject("Part::DatumPoint", "P%d" % i)
            point.AttachmentSupport = [(result, "Edge%d" % i)]
            point.MapMode = "CenterOfMass"
            points.append((point, midpoint(edge), direction(edge)))
        fillet = None
        if target != "Reverse":  # a reversed solid is inside out: nothing to round
            fillet = doc.addObject("Part::Fillet", "Fillet")
            fillet.Base = result
            fillet.Edges = [(edgeAt(result.Shape, place(FILLET_EDGE)), 1.0, 1.0)]
        doc.recompute()
        for point, at, _ in points:
            self.assertLess((point.Placement.Base - at).Length, TOL, point.Name)

        edit(self.a, self.b)
        doc.recompute()
        shape = result.Shape
        self.assertTrue(result.isValid(), result.getStatusString())
        unchangedPoints = [place(m) for m in unchanged]
        # The model: the unchanged edges are still there, as they were
        for m in unchangedPoints:
            self.assertIsNotNone(edgeAt(shape, m), m)

        for point, at, along in points:
            if any((at - m).Length < TOL for m in unchangedPoints):
                # The edge is unchanged: the reference stays on it
                self.assertTrue(point.isValid(), "%s: %s" % (point.Name, point.getStatusString()))
                self.assertLess(
                    (point.Placement.Base - at).Length, TOL,
                    "%s on the unchanged edge at %s moved to %s" % (point.Name, at, point.Placement.Base),
                )
                continue
            if not point.isValid() or self.warned(point):
                continue  # broken or warned: loud
            now = point.Placement.Base
            self.assertFalse(
                any((now - m).Length < TOL for m in unchangedPoints),
                "%s on the edge at %s moved silently onto another edge, at %s" % (point.Name, at, now),
            )
            index = int(point.AttachmentSupport[0][1][0][len("Edge"):])
            self.assertLess(
                abs(abs(direction(shape.Edges[index - 1]).dot(along)) - 1), TOL,
                "%s on the edge at %s moved silently to an edge across it, at %s" % (point.Name, at, now),
            )

        if fillet is None:
            return
        # The fillet rounds the same edge: the corner at the far end is cut away (a point 0.1 in
        # from both faces lies 1.27 from the round's axis, outside its radius 1), the one at x = 0
        # isn't. Under a Scale along X the round is a B-spline, so it is found by these points.
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        far = place(FILLET_EDGE)
        self.assertFalse(fillet.Shape.isInside(V(far.x - 0.1, far.y, 0.1), 0, True))
        self.assertTrue(fillet.Shape.isInside(V(0.1, far.y, 0.1), 0, True))

    def copies(self, kind):
        """Box A (10 mm, at x = 20) in one shape with copies of it, recomputed: the shape's
        feature, A and the copies.

        "Scale": a Part::MultiFuse of A and two uniform Part::Scales of it, by 3 and by 0.4.
        Part::Scale scales A's placement offset too, so they lie at x = 40..70 and x = -12..-8,
        apart from A and from each other. "Reverse": a Part::Compound of A and a Part::Reverse of
        A, a copy in A's place with its faces reversed."""
        self.tearDown()
        self.doc = doc = App.newDocument("RefineElementMapTest")
        a = doc.addObject("Part::Box", "A")
        a.Placement.Base = V(20, 0, 0)
        if kind == "Scale":
            copies = []
            for factor in (3, 0.4):
                scale = doc.addObject("Part::Scale", "Scale")
                scale.Base = a
                scale.Uniform = True
                scale.UniformScale = factor
                copies.append(scale)
            whole = doc.addObject("Part::MultiFuse", "Fuse")
            whole.Shapes = [a] + copies
        else:
            reverse = doc.addObject("Part::Reverse", "Reverse")
            reverse.Source = a
            copies = [reverse]
            whole = doc.addObject("Part::Compound", "Compound")
            whole.Links = [a, reverse]
        doc.recompute()
        self.assertTrue(whole.isValid(), whole.getStatusString())
        return whole, a, copies

    def faceNames(self, shape):
        names = shape.ElementReverseMap
        result = []
        for i in range(1, len(shape.Faces) + 1):
            name = names.get("Face%d" % i)
            self.assertTrue(name, "Face%d" % i)
            if isinstance(name, (list, tuple)):
                name = name[0]
            result.append(App.expandMappedName(name))
        return result

    def assertToldApart(self, shape, copyOf):
        """Every face of `shape` has a name of its own with no duplicate count, and the faces of a
        copy (copyOf(index, face): the copy's feature, or None for A) end in its copy section."""
        names = self.faceNames(shape)
        self.assertEqual(len(set(names)), len(names))
        for index, (face, name) in enumerate(zip(shape.Faces, names), 1):
            with self.subTest(name=name):
                decoded = App.getDecodedMappedName(name)
                self.assertEqual(decoded[-1]["duplicateCount"], "0")
                copy = copyOf(index, face)
                sections = [(s["iterationTag"], s["opCode"]) for s in decoded]
                if copy is None:
                    self.assertNotIn("CPY", [op for _, op in sections])
                else:
                    self.assertEqual(sections[-1], (str(copy.ID), "CPY"))

    @staticmethod
    def faceOnPlaneX(shape, x, faces=None):
        """The index of the face of `shape` on the plane at x, among `faces`."""
        for i, face in enumerate(shape.Faces, 1):
            bound = face.BoundBox
            if (faces is None or i in faces) and abs(bound.XMin - x) < TOL and abs(bound.XMax - x) < TOL:
                return i
        return None

    def testScaleCopiesAreToldApart(self):
        """A Part::MultiFuse of a box and two Scales of it: the copies' faces are named apart from
        the box's, and a point on each of the box's and a copy's far +X faces stays when the
        Shapes are reordered. With the source's names verbatim the copies' faces had duplicate
        counts 1 and 2, and after the reorder both points broke (each named the other's face)."""
        fuse, a, (big, small) = self.copies("Scale")
        self.assertEqual(len(fuse.Shape.Faces), 18)

        def copyOf(_, face):
            if face.BoundBox.XMin > 40 - TOL:
                return big
            if face.BoundBox.XMax < -8 + TOL:
                return small
            return None

        self.assertToldApart(fuse.Shape, copyOf)

        doc = self.doc
        points = []
        for x, at in ((70, V(70, 15, 15)), (30, V(30, 5, 5))):
            point = doc.addObject("Part::DatumPoint", "P%d" % x)
            point.AttachmentSupport = [(fuse, "Face%d" % self.faceOnPlaneX(fuse.Shape, x))]
            point.MapMode = "CenterOfMass"
            points.append((point, at))
        doc.recompute()
        for point, at in points:
            self.assertLess((point.Placement.Base - at).Length, TOL, point.Name)

        fuse.Shapes = [big, a, small]
        doc.recompute()
        for point, at in points:
            self.assertTrue(point.isValid(), "%s: %s" % (point.Name, point.getStatusString()))
            self.assertFalse(self.warned(point), point.Name)
            self.assertLess((point.Placement.Base - at).Length, TOL, point.Name)

    def testReverseCopyIsToldApart(self):
        """A Part::Compound of a box and a Reverse of it, the twin in the box's place: the twin's
        faces are named apart from the box's, and a point on the twin's +X face stays on the twin
        when the Links are reordered. With the source's names verbatim the twin's faces had
        duplicate count 1, and the point moved to the box's face silently (same place)."""
        compound, a, (reverse,) = self.copies("Reverse")
        self.assertEqual(len(compound.Shape.Faces), 12)
        # A compound's faces follow its children: A's first, then the twin's
        self.assertToldApart(compound.Shape, lambda index, _: reverse if index > 6 else None)

        doc = self.doc
        twinFace = self.faceOnPlaneX(compound.Shape, 30, range(7, 13))
        self.assertIsNotNone(twinFace)
        point = doc.addObject("Part::DatumPoint", "P")
        point.AttachmentSupport = [(compound, "Face%d" % twinFace)]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.assertLess((point.Placement.Base - V(30, 5, 5)).Length, TOL)

        compound.Links = [reverse, a]
        doc.recompute()
        self.assertTrue(point.isValid(), point.getStatusString())
        self.assertFalse(self.warned(point))
        index = int(point.AttachmentSupport[0][1][0][len("Face"):])
        self.assertIn(index, range(1, 7), "the point moved from the twin to the box's face")


# Refine merges two adjacent faces on one cone, torus or sphere (FreeCAD-CH ops#931).
#
# The face uniter had plane, cylinder and B-spline types only: two faces on one cone, torus or sphere
# stayed two faces after a boolean, a mirror fuse or a dress-up, where Onshape has one face (props-only
# face-count differences in 8 team studios).
#
# Designed models: a primitive cut in two by the plane x = 0 through its axis, the halves fused back
# unrefined (each primitive's seam lies in the x > 0 half, so the fuse holds three faces of its
# surface), then refined. Expected, geometrically: the primitive's own faces (one face of its surface),
# the same volume, a valid solid. A 1 mm chamfer on the top rim of a disc, halved, the half mirrored
# and fused: the chamfered disc's 4 faces. Controls that must stay apart: two coaxial cones with
# different half angles meeting on a circle, and two equal tori with different centres fused across
# each other. A torus whose halves sit on surfaces with opposite axes (as a full round's two rounds
# do) is one torus too. A reference to the merged cone face resolves to the whole cone face, before
# and after an edit of the cone.


def kinds(shape):
    return dict(Counter(type(f.Surface).__name__ for f in shape.Faces))


def halfBox():
    return Part.makeBox(200, 200, 200, V(0, -100, -100))


def halvesFused(first, second=None):
    """`first`'s x >= 0 half and `second`'s (else `first`'s) x <= 0 half, fused unrefined."""
    box = halfBox()
    a = first.common(box)
    b = (second if second is not None else first).cut(box)
    return a.fuse(b)


class RefineConeTorusSphereTest(unittest.TestCase):
    def checkMerged(self, whole, fused, expected):
        refined = fused.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(kinds(refined), expected, kinds(fused))
        self.assertAlmostEqual(refined.Volume, whole.Volume, places=6)
        self.assertAlmostEqual(refined.Area, whole.Area, places=6)
        return refined

    def testCylinderHalvesMerge(self):
        # the control: what the uniter did before for cylinders
        whole = Part.makeCylinder(10, 10)
        self.checkMerged(whole, halvesFused(whole), {"Cylinder": 1, "Plane": 2})

    def testConeHalvesMerge(self):
        whole = Part.makeCone(10, 5, 10)
        fused = halvesFused(whole)
        self.assertEqual(kinds(fused)["Cone"], 3)
        refined = self.checkMerged(whole, fused, {"Cone": 1, "Plane": 2})
        cone = [f for f in refined.Faces if type(f.Surface).__name__ == "Cone"][0]
        self.assertAlmostEqual(cone.Area, math.pi * 15 * math.hypot(5, 10), places=6)

    def testTorusHalvesMerge(self):
        whole = Part.makeTorus(20, 5)
        fused = halvesFused(whole)
        self.assertEqual(kinds(fused)["Toroid"], 3)
        self.checkMerged(whole, fused, {"Toroid": 1})

    def testSphereHalvesMerge(self):
        whole = Part.makeSphere(10)
        fused = halvesFused(whole)
        self.assertEqual(kinds(fused)["Sphere"], 3)
        refined = self.checkMerged(whole, fused, {"Sphere": 1})
        self.assertAlmostEqual(refined.Faces[0].Area, 4 * math.pi * 100, places=6)

    def testTorusHalvesWithOppositeAxesMerge(self):
        up = Part.makeTorus(20, 5, V(0, 0, 0), V(0, 0, 1))
        down = Part.makeTorus(20, 5, V(0, 0, 0), V(0, 0, -1))
        fused = halvesFused(up, down)
        axes = {round(f.Surface.Axis.z) for f in fused.Faces}
        self.assertEqual(axes, {1, -1})
        self.checkMerged(up, fused, {"Toroid": 1})

    def testPartialPiecesMerge(self):
        # pieces that do not go round the axis: a 270 degree cone frustum (the x = 0 plane cuts
        # it across its seam side) and a quarter of a torus cut at 45 degrees, as a fillet's
        # torus in two pieces round a corner
        cone = Part.makeCone(10, 5, 10, V(0, 0, 0), V(0, 0, 1), 270)
        self.checkMerged(cone, halvesFused(cone), {"Cone": 1, "Plane": 4})
        quarter = Part.makeTorus(20, 5).common(Part.makeBox(100, 100, 100, V(0, 0, -50)))
        self.assertEqual(kinds(quarter), {"Toroid": 1, "Plane": 2})
        wedge = Part.makeBox(200, 200, 200, V(0, -100, -100))
        wedge.rotate(V(0, 0, 0), V(0, 0, 1), 135)  # the half x <= y
        fused = quarter.common(wedge).fuse(quarter.cut(wedge))
        self.assertEqual(kinds(fused)["Toroid"], 2)
        refined = self.checkMerged(quarter, fused, {"Toroid": 1, "Plane": 2})
        torus = [f for f in refined.Faces if type(f.Surface).__name__ == "Toroid"][0]
        self.assertAlmostEqual(torus.Area, (2 * math.pi * 5) * (2 * math.pi * 20) / 4, places=6)

    def testForwardPiecesOfOneTorusOrSphereMerge(self):
        # ops#1122 (NS88 Labyrinth #18): two patches of one surface sewn along a line of it, as
        # one face Forward or Reversed. On a torus or a sphere the merged face was built on the
        # complement for a Forward pair and refused, so only Reversed pairs merged
        for kind in ("torus", "sphere", "cone", "cylinder"):
            for flip in (False, True):
                with self.subTest(kind=kind, flip=flip):
                    if kind == "torus":
                        surface = Part.Toroid()
                        surface.MajorRadius, surface.MinorRadius = 20, 2
                        a, b = surface.toShape(0.3, 1.0, 2, 3), surface.toShape(1.0, 1.5, 2, 3)
                    elif kind == "sphere":
                        surface = Part.Sphere()
                        surface.Radius = 5
                        a, b = surface.toShape(0.3, 1.0, 0.2, 0.9), surface.toShape(1.0, 1.5, 0.2, 0.9)
                    else:
                        surface = Part.Cone() if kind == "cone" else Part.Cylinder()
                        if kind == "cone":
                            surface.SemiAngle = 0.3
                        surface.Radius = 5
                        a, b = surface.toShape(0.3, 1.0, 2, 6), surface.toShape(1.0, 1.5, 2, 6)
                    shell = Part.Shell([a, b]).copy()
                    shell.sewShape()
                    if flip:
                        shell = shell.reversed()
                    self.assertEqual(shell.Faces[0].Orientation, "Reversed" if flip else "Forward")
                    refined = shell.removeSplitter()
                    self.assertEqual(len(refined.Faces), 1)
                    self.assertAlmostEqual(refined.Area, a.Area + b.Area, places=9)

    def testRoundAlongAFloorCircleInTwoEdgesIsOneTorus(self):
        # ops#1122: a boss whose wall was built as two halves: its foot circle keeps a vertex where
        # the halves met, so OCCT's round along it is two Forward faces of one torus, which the
        # refine makes one (Onshape: one face per smooth round). Since ops#1428 the refine also
        # makes the foot one circle, so the halves are rounded unrefined (the foot in arcs, the
        # round in pieces); rounded after the refine, the round is one torus at once
        half = Part.makeBox(40, 40, 10, V(0, -20, 0))
        post = Part.makeCylinder(10, 5, V(0, 0, 5))
        plate = Part.makeBox(40, 40, 5, V(-20, -20, 0))
        unrefined = plate.fuse(post.common(half)).fuse(post.cut(half))
        volumes = []
        for refineFirst in (False, True):
            with self.subTest(refineFirst=refineFirst):
                body = unrefined.removeSplitter() if refineFirst else unrefined
                foot = [
                    e
                    for e in body.Edges
                    if e.Curve.TypeId == "Part::GeomCircle"
                    and abs(e.BoundBox.ZMin - 5) < 1e-9
                    and abs(e.BoundBox.ZMax - 5) < 1e-9
                ]
                # unrefined, the halves' vertices and the cylinder's seam split the foot
                if refineFirst:
                    self.assertEqual(len(foot), 1)
                else:
                    self.assertGreater(len(foot), 1)
                rounded = body.makeFillet(1.0, foot)
                tori = [f for f in rounded.Faces if type(f.Surface).__name__ == "Toroid"]
                if refineFirst:
                    self.assertEqual(len(tori), 1)
                else:
                    self.assertGreater(len(tori), 1)
                self.assertEqual({f.Orientation for f in tori}, {"Forward"})
                refined = rounded.removeSplitter()
                self.assertTrue(refined.isValid())
                self.assertEqual(kinds(refined)["Toroid"], 1)
                self.assertAlmostEqual(refined.Volume, rounded.Volume, delta=1e-6)
                self.assertAlmostEqual(refined.Area, rounded.Area, delta=1e-6)
                volumes.append(refined.Volume)
        self.assertAlmostEqual(volumes[0], volumes[1], delta=1e-6)

    def testChamferedDiscMirrored(self):
        disc = Part.makeCylinder(10, 5)
        rim = [e for e in disc.Edges if e.BoundBox.ZMin > 4.999 and e.Length > 60]
        self.assertEqual(len(rim), 1)
        chamfered = disc.makeChamfer(1.0, rim)
        self.assertEqual(kinds(chamfered), {"Cylinder": 1, "Cone": 1, "Plane": 2})
        half = chamfered.common(halfBox())
        fused = half.fuse(half.mirror(V(0, 0, 0), V(1, 0, 0)))
        self.assertGreater(len(fused.Faces), 4)
        self.checkMerged(chamfered, fused, {"Cylinder": 1, "Cone": 1, "Plane": 2})

    def testCoaxialConesWithOtherAnglesStayApart(self):
        lower = Part.makeCone(10, 8, 5)
        upper = Part.makeCone(8, 3, 5, V(0, 0, 5))
        fused = lower.fuse(upper)
        refined = fused.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(kinds(refined)["Cone"], 2)
        self.assertAlmostEqual(refined.Volume, lower.Volume + upper.Volume, places=6)

    def testEqualToriWithOtherCentresStayApart(self):
        # the two tori never merge with each other; each one's pieces that meet merge (ops#1223:
        # 9 faces to 4, two per torus, each torus's area kept), and the merged faces' curves lie on
        # them within their edges' tolerances (BRepAlgoAPI_Check)
        one = Part.makeTorus(20, 5)
        two = Part.makeTorus(20, 5, V(8, 0, 0))
        fused = one.fuse(two)
        refined = fused.removeSplitter()
        self.assertTrue(refined.isValid())
        refined.check(True)
        for centre in (0.0, 8.0):
            mine = lambda shape: [
                f for f in shape.Faces if abs(f.Surface.Center.x - centre) < 1e-6
            ]
            self.assertEqual(len(mine(refined)), 2)
            area = sum(f.Area for f in mine(fused))
            self.assertAlmostEqual(sum(f.Area for f in mine(refined)), area, delta=1e-8 * area)
        self.assertEqual(len(refined.Faces), 4)
        self.assertAlmostEqual(refined.Volume, fused.Volume, delta=1e-6 * fused.Volume)


# Refine merges a torus or sphere group on the side the group lies (FreeCAD-CH ops#1051).
#
# Two forms where refine left pieces on one surface after a dress-up, where Onshape shows one face:
# a floor fillet round a wall end whose half cylinder is in two quarters gives two pieces of one
# torus, which the uniter built as a face from the boundary wires as they run, invalid there (the
# wire's sense depends on the first face's orientation); and a hemisphere rounded over a rim in arcs
# gives lunes meeting at the pole, a cap the uniter did not build. The uniter now builds the face
# from the wires reversed when the face as they run fails its guards, and builds a sphere cap round
# one pole. On a closed surface the face from the wires run either way can be the complement of the
# group, of the same area where the group is half the surface: the merged face must also have the
# group's centre of mass and hold a point inside each face of the group, and faces as the group
# faces (a half torus cut out of a box came out as its complement before, an invalid solid).
#
# Designed models; the expected results are geometric, worked out per case: a torus band's area by
# its integral, a hemisphere's 2 pi R^2 with its centre of mass R / 2 from its rim's plane, a
# spherical zone's centre of mass midway between its planes (Archimedes), a cap of height h 2 pi R h.
# Volumes are the unrefined solid's.


def sector(a0, a1):
    """The wedge a0 <= angle <= a1 (degrees) about the z axis, 100 around and 100 tall."""
    wedge = Part.makeCylinder(100, 100, V(0, 0, -50), V(0, 0, 1), a1 - a0)
    wedge.rotate(V(0, 0, 0), V(0, 0, 1), a0)
    return wedge


def facesOf(shape, kind):
    return [f for f in shape.Faces if type(f.Surface).__name__ == kind]


class RefineRevolvedSideTest(unittest.TestCase):
    def refined(self, fused, expected, volume=1e-7):
        refined = fused.removeSplitter()
        self.assertTrue(refined.isValid())
        self.assertEqual(len(refined.Solids), 1)
        self.assertEqual(kinds(refined), expected, kinds(fused))
        self.assertAlmostEqual(refined.Volume, fused.Volume, delta=volume * fused.Volume)
        return refined

    def assertFace(self, face, area, centre):
        self.assertAlmostEqual(face.Area, area, delta=1e-7 * area)
        self.assertLess((face.CenterOfMass - centre).Length, 1e-6, face.CenterOfMass)

    def wallEndFillet(self):
        # a wall on a plate, its end a half cylinder R 3 in two quarters, the floor edges round it
        # filleted r 1
        plate = Part.makeBox(60, 40, 5, V(-30, -20, -5))
        wall = Part.makeBox(20, 6, 10, V(-20, -3, 0))
        q1 = Part.makeCylinder(3, 10, V(0, 0, 0), V(0, 0, 1), 90)
        q2 = Part.makeCylinder(3, 10, V(0, 0, 0), V(0, 0, 1), 90)
        q2.rotate(V(0, 0, 0), V(0, 0, 1), -90)
        base = plate.fuse(wall.fuse(q1).fuse(q2)).removeSplitter()
        floor = [
            e
            for e in base.Edges
            if abs(e.BoundBox.ZMin) < 1e-9
            and abs(e.BoundBox.ZMax) < 1e-9
            and abs(e.BoundBox.YMax) <= 3 + 1e-6
            and abs(e.BoundBox.YMin) <= 3 + 1e-6
            and e.BoundBox.XMin > -20 - 1e-6
        ]
        self.assertEqual(len(floor), 5)
        return base.makeFillet(1.0, floor)

    # the concave quarter tube of the fillet, tube centre at R 4 and z 1, the half turn about the
    # axis: pi * integral over phi in [pi/2, pi] of (4 + cos phi) = pi (2 pi - 1)
    TORUS_AREA = math.pi * (2 * math.pi - 1)

    def testFloorFilletRoundWallEndInQuartersMerges(self):
        filleted = self.wallEndFillet()
        self.assertEqual(kinds(filleted)["Toroid"], 2)
        refined = self.refined(filleted, {"Plane": 10, "Cylinder": 4, "Toroid": 1})
        torus = facesOf(refined, "Toroid")[0]
        self.assertAlmostEqual(torus.Area, self.TORUS_AREA, delta=1e-7)
        self.assertAlmostEqual(torus.CenterOfMass.y, 0.0, delta=1e-6)

    def testTorusPiecesMergeInEveryOrder(self):
        pieces = facesOf(self.wallEndFillet(), "Toroid")
        for name, faces in (
            ("as built", pieces),
            ("the other first", pieces[::-1]),
            ("flipped", [f.reversed() for f in pieces]),
            ("flipped, the other first", [f.reversed() for f in pieces[::-1]]),
        ):
            refined = Part.Shell(faces).removeSplitter()
            self.assertEqual(len(refined.Faces), 1, name)
            self.assertAlmostEqual(refined.Faces[0].Area, self.TORUS_AREA, delta=1e-7, msg=name)
            self.assertEqual(refined.Faces[0].Orientation, faces[0].Orientation, name)

    def testHemisphereTipOverRimInArcsMerges(self):
        # a leg R 2.5 whose wall and rim are three 120 degree sectors, its tip rounded r 2.5.
        # Unrefined, the rim is three arcs and the round three pieces of one sphere, which the
        # refine merges; refined first (as a body's base), the rim is one circle since ops#1428
        plate = Part.makeBox(20, 20, 2, V(-10, -10, -2))
        legs = [Part.makeCylinder(2.5, 10, V(0, 0, 0), V(0, 0, 1), 120) for _ in range(3)]
        for k, leg in enumerate(legs):
            leg.rotate(V(0, 0, 0), V(0, 0, 1), 120 * k)
        unrefined = plate.fuse(legs[0].fuse(legs[1]).fuse(legs[2]))
        exact = 20 * 20 * 2 + math.pi * 2.5**2 * 7.5 + 2 / 3 * math.pi * 2.5**3
        for refineFirst in (False, True):
            with self.subTest(refineFirst=refineFirst):
                solid = unrefined.removeSplitter() if refineFirst else unrefined
                rim = [
                    e
                    for e in solid.Edges
                    if abs(e.BoundBox.ZMin - 10) < 1e-9
                    and abs(e.BoundBox.ZMax - 10) < 1e-9
                    and e.Curve.TypeId == "Part::GeomCircle"
                ]
                self.assertEqual(len(rim), 1 if refineFirst else 3)
                filleted = solid.makeFillet(2.5, rim)
                if not refineFirst:
                    self.assertEqual(kinds(filleted)["Sphere"], 3)
                refined = self.refined(filleted, {"Plane": 6, "Cylinder": 1, "Sphere": 1})
                self.assertAlmostEqual(refined.Volume, exact, delta=1e-7 * exact)
                self.assertFace(facesOf(refined, "Sphere")[0], 2 * math.pi * 2.5**2, V(0, 0, 8.75))

    def lunes(self, solid, offset=15):
        pieces = [solid.common(sector(120 * k + offset, 120 * k + offset + 120)) for k in range(3)]
        return pieces[0].fuse(pieces[1]).fuse(pieces[2])

    def testHemispheresInLunesMergeOnTheirSide(self):
        # the sphere's seam cuts one lune, so four pieces; the upper half has the north pole, the
        # lower the south pole. Each half's complement is the other: the same area
        for z0, centre in ((0, 5), (-10, -5)):
            half = Part.makeSphere(10).common(Part.makeBox(30, 30, 10, V(-15, -15, z0)))
            fused = self.lunes(half)
            self.assertEqual(kinds(fused)["Sphere"], 4)
            refined = self.refined(fused, {"Plane": 1, "Sphere": 1})
            self.assertFace(facesOf(refined, "Sphere")[0], 200 * math.pi, V(0, 0, centre))

    def testLargeCapInLunesMerges(self):
        # the part of a sphere R 2.5 below z = 1.5, in lunes at the south pole: a zone from -2.5 to
        # 1.5 round the pole, its centre of mass at z = -0.5
        low = Part.makeSphere(2.5).cut(Part.makeBox(10, 10, 10, V(-5, -5, 1.5)))
        refined = self.refined(self.lunes(low, 10), {"Plane": 1, "Sphere": 1})
        area = 4 * math.pi * 2.5**2 - 2 * math.pi * 2.5 * 1.0
        self.assertFace(facesOf(refined, "Sphere")[0], area, V(0, 0, -0.5))

    def testTiltedCapInThirdsMerges(self):
        # a cap of height 1.5 off a plane tilted 15 degrees, holding the pole, in thirds
        box = Part.makeBox(20, 20, 20, V(-10, -10, 1.0))
        box.rotate(V(0, 0, 0), V(1, 0, 0), 15)
        cap = Part.makeSphere(2.5).common(box)
        # the rim's curve on the sphere is approximated: Shape.Volume, not adaptive, moves by
        # about 2e-7 of itself; the area (adaptive) is exact to 1e-8 of itself
        refined = self.refined(self.lunes(cap, 5), {"Plane": 1, "Sphere": 1}, volume=1e-6)
        sphere = facesOf(refined, "Sphere")[0]
        self.assertAlmostEqual(sphere.Area, 2 * math.pi * 2.5 * 1.5, delta=1e-8 * sphere.Area)

    def testHalfTorusCutFromBoxStaysOnItsSide(self):
        # a half torus (y >= 0) in two quarters, cut out of a box: the groove's faces are reversed.
        # The face from the wires as they run was the other half, and the solid invalid
        torus = Part.makeTorus(10, 2).common(sector(0, 180))
        pieces = torus.common(sector(0, 90)).fuse(torus.common(sector(90, 180)))
        box = Part.makeBox(40, 40, 10, V(-20, -20, -5))
        for solid in (pieces, box.cut(pieces)):
            refined = self.refined(solid, {"Plane": len(facesOf(solid, "Plane")), "Toroid": 1})
            # the half torus' surface centre: y = (2 R^2 + r^2) / (pi R)
            self.assertFace(
                facesOf(refined, "Toroid")[0], 2 * math.pi**2 * 10 * 2, V(0, 204 / (10 * math.pi), 0)
            )

    def testVoidOfMergedFacesKeepsItsSide(self):
        # a void inside a box whose every face merges (a sphere cap with its disc, a torus band
        # with its cylinder, a cylinder with its discs), the solid in three 120 degree sectors: the
        # void's shell, sewn from merged faces only, came back turned outward, an invalid solid
        # with the void's volume added (review pr1051-r1 V1)
        box = Part.makeBox(48, 48, 16, V(-24, -24, -8))
        cap = Part.makeSphere(5).cut(Part.makeBox(20, 20, 10, V(-10, -10, 2)))
        band = Part.makeTorus(10, 2).common(Part.makeCylinder(10, 8, V(0, 0, -4)))
        cyl = Part.makeCylinder(5, 4, V(0, 0, -2))
        for name, void, start, expected in (
            ("cap", cap, 15, {"Plane": 7, "Sphere": 1}),
            ("band", band, 15, {"Plane": 6, "Cylinder": 1, "Toroid": 1}),
            ("cyl", cyl, 0, {"Plane": 8, "Cylinder": 1}),
        ):
            solid = box.cut(void)
            parts = [solid.common(sector(start + 120 * k, start + 120 * (k + 1))) for k in range(3)]
            fused = parts[0].fuse(parts[1:])
            self.assertAlmostEqual(fused.Volume, box.Volume - void.Volume, delta=1e-7 * box.Volume)
            refined = self.refined(fused, expected)
            shells = refined.Solids[0].Shells
            self.assertEqual(len(shells), 2, name)
            self.assertEqual(sorted(s.Volume < 0 for s in shells), [False, True], name)

    def testOpenShellAllMergedKeepsItsSide(self):
        # an open shell of two coplanar squares, tilted, merged into one face: an open shell's
        # volume is noise, and its sign turned the face over (review pr1051-r2 R1)
        def normal(face):
            u0, u1, v0, v1 = face.ParameterRange
            return face.normalAt((u0 + u1) / 2, (v0 + v1) / 2)

        for axis, angle in ((V(0, 0, 1), 0), (V(1, 1, 0), 30), (V(1, -2, 0.3), 47), (V(0.2, 1, 0), 61),
                            (V(3, 1, 0), 13), (V(0, 0, 1), 90), (V(1, 0, 0), 180), (V(1, 2, 3), 111)):
            for s in (1.0, 30.0, 200.0):
                line = Part.makePolygon([V(0, 0, 0), V(10 * s, 0, 0), V(20 * s, 0, 0)])
                shell = line.extrude(V(0, 10 * s, 0))
                shell.rotate(V(0, 0, 0), axis, angle)
                n0 = normal(shell.Faces[0])
                for refined in (shell.removeSplitter(), Part.Compound([shell]).removeSplitter()):
                    self.assertEqual(len(refined.Faces), 1)
                    self.assertGreater(normal(refined.Faces[0]).dot(n0), 0.999, (axis, angle, s))

    def testConvexRimFilletOnHalvesMerges(self):
        # a cylinder R 5 in two halves, its top rim filleted r 1: a convex quarter tube at R 4
        halves = [Part.makeCylinder(5, 10, V(0, 0, 0), V(0, 0, 1), 180) for _ in range(2)]
        halves[1].rotate(V(0, 0, 0), V(0, 0, 1), 180)
        solid = halves[0].fuse(halves[1])
        rim = [
            e
            for e in solid.Edges
            if abs(e.BoundBox.ZMin - 10) < 1e-9 and abs(e.BoundBox.ZMax - 10) < 1e-9
        ]
        refined = self.refined(solid.makeFillet(1.0, rim), {"Plane": 2, "Cylinder": 1, "Toroid": 1})
        torus = facesOf(refined, "Toroid")[0]
        self.assertAlmostEqual(torus.Area, 2 * math.pi * (4 * math.pi / 2 + 1), delta=1e-7)

    def testLunesThroughBothPolesStayApart(self):
        # a half sphere x >= 0 in two quarter lunes: each piece runs from pole to pole, no cap
        half = Part.makeSphere(2.5).common(Part.makeBox(10, 10, 10, V(0, -5, -5)))
        fused = half.common(Part.makeBox(10, 10, 10, V(0, 0, -5))).fuse(
            half.common(Part.makeBox(10, 10, 10, V(0, -10, -5)))
        )
        refined = self.refined(fused, {"Plane": 1, "Sphere": 2})
        for sphere in facesOf(refined, "Sphere"):
            self.assertAlmostEqual(sphere.CenterOfMass.x, 1.25, delta=1e-6)

    def testCapWithHoleMergesWithItsHole(self):
        # two wires besides the pole: not a cap the sphere's own frame builds. Within 80 degrees of
        # its centre of mass it is built on a frame square to it (ops#1223, class R): one face with
        # the hole, as Onshape has it. The hole's sphere-cylinder edges, fused once the pieces
        # merge, lie on both faces within their tolerances (BRepAlgoAPI_Check)
        cap = (
            Part.makeSphere(2.5)
            .common(Part.makeBox(10, 10, 10, V(-5, -5, 0.5)))
            .cut(Part.makeCylinder(0.3, 10, V(1.0, 0, -1)))
        )
        sphereArea = sum(f.Area for f in facesOf(cap, "Sphere"))
        for offset in (5, 15):
            with self.subTest(offset=offset):
                fused = self.lunes(cap, offset)
                refined = fused.removeSplitter()
                self.assertTrue(refined.isValid())
                refined.check(True)  # raises on BOPAlgo_InvalidCurveOnSurface
                spheres = facesOf(refined, "Sphere")
                self.assertEqual(len(spheres), 1)
                self.assertEqual(len(spheres[0].Wires), 2)
                self.assertAlmostEqual(spheres[0].Area, sphereArea, delta=1e-9 * sphereArea)
                self.assertAlmostEqual(refined.Volume, cap.Volume, delta=1e-7 * cap.Volume)


class RefineConeReferenceTest(unittest.TestCase):
    """A Part::Refine of the fused cone halves; a datum point at the centre of mass of its cone face."""

    def setUp(self):
        self.doc = App.newDocument("RefineConeReference")
        doc = self.doc
        self.cone = doc.addObject("Part::Cone", "Cone")
        self.cone.Radius1, self.cone.Radius2, self.cone.Height = 10, 5, 10
        box = doc.addObject("Part::Box", "Box")
        box.Length = box.Width = box.Height = 200
        box.Placement.Base = V(0, -100, -100)
        common = doc.addObject("Part::Common", "Common")
        common.Base, common.Tool = self.cone, box
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = self.cone, box
        fuse = doc.addObject("Part::MultiFuse", "Fuse")
        fuse.Shapes = [common, cut]
        fuse.Refine = False
        self.refine = doc.addObject("Part::Refine", "Refine")
        self.refine.Source = fuse
        doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def coneFace(self):
        faces = [
            (i, f)
            for i, f in enumerate(self.refine.Shape.Faces, 1)
            if type(f.Surface).__name__ == "Cone"
        ]
        self.assertEqual(len(faces), 1, kinds(self.refine.Shape))
        return faces[0]

    def testReferenceOnTheMergedFace(self):
        index, face = self.coneFace()
        point = self.doc.addObject("Part::DatumPoint", "Point")
        point.AttachmentSupport = [(self.refine, "Face%d" % index)]
        point.MapMode = "CenterOfMass"
        self.doc.recompute()
        self.assertLess((point.Placement.Base - face.CenterOfMass).Length, 1e-6)
        self.assertLess(abs(point.Placement.Base.x), 1e-6)  # the whole cone's, on its axis

        self.cone.Radius2 = 3
        self.doc.recompute()
        index, face = self.coneFace()
        self.assertEqual(point.AttachmentSupport[0][1], ("Face%d" % index,))
        self.assertLess((point.Placement.Base - face.CenterOfMass).Length, 1e-6)
        self.assertAlmostEqual(face.Area, math.pi * 13 * math.hypot(7, 10), places=6)


if __name__ == "__main__":
    unittest.main()
