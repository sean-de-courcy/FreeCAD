# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH ops#1463: a Boolean of many-faced tools under the time limit
#
# A: the refine's spoiled check (a face that holds a newly fused whole circle) by
#    Part::KernelBudget::checkValid, BRepCheck_Analyzer's verdict by kernel-9's parts.
# B: the result check skips the faces of a Boolean's inputs that its input check found valid in the
#    same recompute (notes/boolean-speed-1463-design.md in the ops repo). Never where an input was
#    repaired, or where the sliver merge ran.
# C1: a factor-1 Part::Scale (an Onshape Part Pattern's copy) is an exact copy that carries its
#    source's evidence through its tool Body: the Boolean doesn't check it again (TestPatternCopies).
#
# Designed geometry only. Under FREECAD_CH_CHECK_BY_EDGES=verify (A) and
# FREECAD_CH_VALID_INPUT_FACES=verify (B) the suites log any difference ("check by faces:",
# "valid input faces:"); T4 asserts the verify run itself where that variable is set.

import math
import os
import unittest

import FreeCAD as App
import Part
import Sketcher  # noqa: F401  (registers Sketcher::SketchObject)

TEETH = 48


def ring(doc, name, dx):
    """A Body at x = dx: a padded toothed ring, z 0 to 10, its outer side between r 28.5 and 30 and
    its inner between 20 and 21.5 at 2 * TEETH corners each: 4 * TEETH + 2 faces, each side face
    local (a revolved ring's bands go all the way round, so an overlap splits every one)."""
    body = doc.addObject("PartDesign::Body", name)
    body.Placement = App.Placement(App.Vector(dx, 0, 0), App.Rotation())
    sketch = body.newObject("Sketcher::SketchObject", name + "S")
    sketch.MapMode = "Deactivated"
    corners = 2 * TEETH

    def polygon(radii):
        pts = [App.Vector(radii[k % 2] * math.cos(2 * math.pi * k / corners),
                          radii[k % 2] * math.sin(2 * math.pi * k / corners), 0)
               for k in range(corners)]
        return [Part.LineSegment(pts[k], pts[(k + 1) % corners]) for k in range(corners)]

    sketch.addGeometry(polygon((30, 28.5)) + polygon((20, 21.5)))
    pad = body.newObject("PartDesign::Pad", name + "P")
    pad.Profile = sketch
    pad.Length = 10
    pad.Refine = True
    return body


def rings(doc):
    """B0 the base; B1 overlaps it, B2 overlaps only B1, B3 overlaps it from the other side."""
    base = ring(doc, "B0", 0)
    tools = [ring(doc, "B1", 25), ring(doc, "B2", 50), ring(doc, "B3", -25)]
    return base, tools


def fuse(base, tools, refine=True, name="Fuse"):
    boolean = base.newObject("PartDesign::Boolean", name)
    boolean.Type = "Fuse"
    boolean.addObjects(tools)
    boolean.Refine = refine
    return boolean


def steps(doc):
    """The step counts of one recompute: {step: calls}"""
    Part.stepTimes(True)
    doc.recompute()
    return {name: calls for name, (seconds, calls) in Part.stepTimes(True).items()}


def halfPlate(doc, name, x0, x1, notchRight, holes, polygon=0):
    """A Body: a 3 mm plate x0..x1 by 40, with a half-circle notch of r 2 at (50, 35) on its side at
    x = 50, holes of r 0.5 on a 3 mm grid (holes = (columns, rows)), and optionally a hole that is
    a regular polygon of that many sides at (x0 + 25, 20)."""
    body = doc.addObject("PartDesign::Body", name)
    sketch = body.newObject("Sketcher::SketchObject", name + "S")
    sketch.MapMode = "Deactivated"
    c = App.Vector(50, 35, 0)
    geometry = []
    if notchRight:  # the plate is left of x = 50
        corners = [App.Vector(50, 37, 0), App.Vector(50, 40, 0), App.Vector(x0, 40, 0),
                   App.Vector(x0, 0, 0), App.Vector(50, 0, 0), App.Vector(50, 33, 0)]
        arc = Part.ArcOfCircle(Part.Circle(c, App.Vector(0, 0, 1), 2), math.pi / 2, 3 * math.pi / 2)
    else:
        corners = [App.Vector(50, 33, 0), App.Vector(50, 0, 0), App.Vector(x1, 0, 0),
                   App.Vector(x1, 40, 0), App.Vector(50, 40, 0), App.Vector(50, 37, 0)]
        arc = Part.ArcOfCircle(Part.Circle(c, App.Vector(0, 0, 1), 2), -math.pi / 2, math.pi / 2)
    for i in range(len(corners) - 1):
        geometry.append(Part.LineSegment(corners[i], corners[i + 1]))
    geometry.append(arc)
    columns, rows = holes
    first = x0 + 2 if notchRight else 53
    for i in range(columns):
        for j in range(rows):
            geometry.append(Part.Circle(App.Vector(first + 3 * i, 2 + 3 * j, 0), App.Vector(0, 0, 1), 0.5))
    if polygon:
        centre = App.Vector(x0 + 25, 20, 0)
        pts = [centre + App.Vector(4 * math.cos(2 * math.pi * k / polygon),
                                   4 * math.sin(2 * math.pi * k / polygon), 0) for k in range(polygon)]
        geometry += [Part.LineSegment(pts[k], pts[(k + 1) % polygon]) for k in range(polygon)]
    sketch.addGeometry(geometry)
    pad = body.newObject("PartDesign::Pad", name + "P")
    pad.Profile = sketch
    pad.Length = 3
    return body


def polygonArea(sides, radius):
    return 0.5 * sides * radius * radius * math.sin(2 * math.pi / sides)


class TestBooleanSpeed(unittest.TestCase):
    def setUp(self):
        self.doc = App.newDocument("TestBooleanSpeed")
        self.params = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
        self.sliverMerge = self.params.GetBool("MergeTolerantSlivers", False)

    def tearDown(self):
        self.params.SetBool("MergeTolerantSlivers", self.sliverMerge)
        App.closeDocument(self.doc.Name)

    def assertSound(self, feature):
        self.assertNotIn("Invalid", feature.State, feature.getStatusString())
        self.assertNotIn("Error", feature.State, feature.getStatusString())
        self.assertTrue(feature.Shape.isValid())
        self.assertEqual(len(feature.Shape.Solids), 1)

    # ----------------------------------------------------------------------------- B
    def testT1RingsSkipCheckedToolFaces(self):
        """T1: the fused rings are sound, as Part's own fuse and refine make them, and the result
        check skipped tool faces that the input check found valid (counted as checked)."""
        base, tools = rings(self.doc)
        self.doc.recompute()
        expected = base.Shape.fuse([tool.Shape for tool in tools]).removeSplitter()
        boolean = fuse(base, tools)
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(len(boolean.Shape.Faces), len(expected.Faces))
        self.assertAlmostEqual(boolean.Shape.Volume, expected.Volume, delta=1e-6 * expected.Volume)
        if os.environ.get("FREECAD_CH_VALID_INPUT_FACES") != "off":
            self.assertGreater(counts.get("validFaces.noted", 0), 0, counts)
            self.assertGreater(counts.get("check.facesSkipped", 0), 0, counts)
        # A later recompute of another feature finds no note left (the scope cleared them)
        boolean.touch()
        counts = steps(self.doc)
        self.assertSound(boolean)

    def testT1NamesUnchanged(self):
        """T1: the skip changes no name: the unmerged faces' names are those a second recompute,
        with nothing noted from the first, gives."""
        base, tools = rings(self.doc)
        boolean = fuse(base, tools)
        self.doc.recompute()
        first = sorted(boolean.Shape.ElementReverseMap.items())
        for tool in tools:
            tool.touch()
        self.doc.recompute()
        self.assertSound(boolean)
        self.assertEqual(sorted(boolean.Shape.ElementReverseMap.items()), first)

    def testT3InvalidToolIsNotNoted(self):
        """T3: a tool the input check finds invalid (a box with one face reversed, repaired by the
        Boolean) notes nothing: every tool face is checked."""
        base, tools = rings(self.doc)
        box = Part.makeBox(10, 10, 10, App.Vector(25, -5, 8))
        faces = list(box.Faces)
        faces[0] = faces[0].reversed()
        bad = Part.Solid(Part.Shell(faces))
        self.assertFalse(bad.isValid())
        holder = self.doc.addObject("Part::Feature", "Bad")
        holder.Shape = bad
        tool = self.doc.addObject("PartDesign::Body", "BadBody")
        tool.BaseFeature = holder
        boolean = fuse(base, tools[:1] + [tool])
        counts = steps(self.doc)
        # the Boolean ran its input check and its fuse
        self.assertGreater(counts.get("boolean.make.build", 0), 0, counts)
        self.assertEqual(counts.get("validFaces.noted", 0), 0, counts)
        self.assertEqual(counts.get("check.facesSkipped", 0), 0, counts)

    def testT3bInvalidToolSharingAValidOnesFaces(self):
        """T3b: an invalid tool made of a valid tool's own faces (shared TShapes): no face of either
        is skipped."""
        base, tools = rings(self.doc)
        self.doc.recompute()
        good = tools[0].Shape
        faces = [face for face in good.Faces]
        faces[0] = faces[0].reversed()
        bad = Part.Solid(Part.Shell(faces))
        self.assertFalse(bad.isValid())
        self.assertTrue(bad.Faces[1].isSame(good.Faces[1]))
        holder = self.doc.addObject("Part::Feature", "Bad")
        holder.Shape = bad
        tool = self.doc.addObject("PartDesign::Body", "BadBody")
        tool.BaseFeature = holder
        boolean = fuse(base, [tools[0], tool])
        counts = steps(self.doc)
        # the Boolean ran its input check and its fuse
        self.assertGreater(counts.get("boolean.make.build", 0), 0, counts)
        self.assertEqual(counts.get("validFaces.noted", 0), 0, counts)
        self.assertEqual(counts.get("check.facesSkipped", 0), 0, counts)

    def testT5SliverMergeNotesNothing(self):
        """T5: with the sliver merge on, which grows the inputs' vertices' tolerances in place,
        nothing is noted and nothing skipped."""
        if os.environ.get("FREECAD_CH_MERGE_TOLERANT_SLIVERS") in ("off", "0"):
            self.skipTest("the sliver merge is off by FREECAD_CH_MERGE_TOLERANT_SLIVERS")
        self.params.SetBool("MergeTolerantSlivers", True)
        base, tools = rings(self.doc)
        boolean = fuse(base, tools)
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertGreater(counts.get("boolean.make.build", 0), 0, counts)
        self.assertEqual(counts.get("validFaces.noted", 0), 0, counts)
        self.assertEqual(counts.get("check.facesSkipped", 0), 0, counts)

    def testT4VerifyAgrees(self):
        """T4: under FREECAD_CH_VALID_INPUT_FACES=verify the skipped faces are checked anyway, and
        the check's own verdict, which counts them, passes T1's fuse."""
        if os.environ.get("FREECAD_CH_VALID_INPUT_FACES") != "verify":
            self.skipTest("FREECAD_CH_VALID_INPUT_FACES is not verify")
        base, tools = rings(self.doc)
        boolean = fuse(base, tools)
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertGreater(counts.get("check.facesSkippedVerify", 0), 0, counts)

    # ----------------------------------------------------------------------------- A
    def plates(self, holes, polygon=0):
        left = halfPlate(self.doc, "L", 0, 50, True, holes, polygon)
        right = halfPlate(self.doc, "R", 50, 100, False, holes)
        boolean = fuse(left, [right])
        self.doc.recompute()
        return boolean

    def testT2ManyHolesWholeCircle(self):
        """T2: two plates of 160 holes each, joined at x = 50 where their notches close a hole of
        r 2: the refine merges the top faces into one of 322 wires and fuses the notch's arcs into
        a whole circle. One plate with 321 holes, as Onshape's Boolean gives it."""
        boolean = self.plates((16, 10))
        self.assertSound(boolean)
        shape = boolean.Shape
        # top, bottom, 4 sides, 320 holes and the closed notch
        self.assertEqual(len(shape.Faces), 6 + 320 + 1)
        top = [f for f in shape.Faces if f.Surface.__class__.__name__ == "Plane"
               and abs(f.CenterOfMass.z - 3) < 1e-9]
        self.assertEqual(len(top), 1)
        self.assertEqual(len(top[0].Wires), 322)
        volume = 3 * (100 * 40 - 320 * math.pi * 0.25 - math.pi * 4)
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * volume)

    def testT2bManyEdgesFewWires(self):
        """T2b: as T2 with 2 holes and a 240-sided polygon hole in the left plate: the merged top
        face has 4 wires and over 200 edges (the check edge by edge, ops#796)."""
        boolean = self.plates((1, 2), polygon=240)
        self.assertSound(boolean)
        shape = boolean.Shape
        self.assertEqual(len(shape.Faces), 6 + 4 + 1 + 240)
        top = [f for f in shape.Faces if f.Surface.__class__.__name__ == "Plane"
               and abs(f.CenterOfMass.z - 3) < 1e-9]
        self.assertEqual(len(top), 1)
        self.assertEqual(len(top[0].Wires), 1 + 4 + 1 + 1)
        self.assertGreater(len(top[0].Edges), 200)
        volume = 3 * (100 * 40 - 4 * math.pi * 0.25 - math.pi * 4 - polygonArea(240, 4))
        self.assertAlmostEqual(shape.Volume, volume, delta=1e-6 * volume)


# --------------------------------------------------------------------------------- C1
def plate(doc, name, holes=(20, 15), placement=None):
    """A Body: a 3 mm plate 64 by 49 whose sketch is offset and turned, with columns x rows holes
    of r 0.6 on a 3 mm grid pocketed through it (a Pocket's own boolean, of valid inputs, vouches
    for its shape). The Body has its own Placement."""
    body = doc.addObject("PartDesign::Body", name)
    body.Placement = placement or App.Placement(App.Vector(7, -3, 2), App.Rotation(App.Vector(0, 0, 1), 20))
    sketch = body.newObject("Sketcher::SketchObject", name + "S")
    sketch.MapMode = "Deactivated"
    sketch.Placement = App.Placement(App.Vector(3, 4, 0), App.Rotation(App.Vector(0, 0, 1), 15))
    c = [App.Vector(0, 0, 0), App.Vector(64, 0, 0), App.Vector(64, 49, 0), App.Vector(0, 49, 0)]
    sketch.addGeometry([Part.LineSegment(c[k], c[(k + 1) % 4]) for k in range(4)])
    pad = body.newObject("PartDesign::Pad", name + "P")
    pad.Profile = sketch
    pad.Length = 3
    holeSketch = body.newObject("Sketcher::SketchObject", name + "H")
    holeSketch.MapMode = "Deactivated"
    holeSketch.Placement = App.Placement(App.Vector(3, 4, 3), App.Rotation(App.Vector(0, 0, 1), 15))
    columns, rows = holes
    holeSketch.addGeometry([Part.Circle(App.Vector(3 + 3 * i, 3 + 3 * j, 0), App.Vector(0, 0, 1), 0.6)
                            for i in range(columns) for j in range(rows)])
    pocket = body.newObject("PartDesign::Pocket", name + "K")
    pocket.Profile = holeSketch
    pocket.Type = "ThroughAll"
    pocket.Refine = False
    return body, pocket


def patternCopy(doc, name, source, placement, factor=1.0):
    """What the rebuild writes for an Onshape Part Pattern copy: a uniform Part::Scale of the
    source as a tool Body's BaseFeature."""
    scale = doc.addObject("Part::Scale", name + "Sc")
    scale.Base = source
    scale.Uniform = True
    scale.UniformScale = factor
    scale.Placement = placement
    body = doc.addObject("PartDesign::Body", name)
    body.BaseFeature = scale
    return scale, body


TURN = App.Placement(App.Vector(30, 10, 0), App.Rotation(App.Vector(0, 0, 1), 90))
SHIFT = App.Placement(App.Vector(12, 6, 1), App.Rotation(App.Vector(1, 1, 0), 30))


class TestPatternCopies(unittest.TestCase):
    """C1 (ops#1463): a factor-1 Part::Scale is an exact copy that carries its source's evidence
    through its tool Body, so a Boolean does not check it again."""

    def setUp(self):
        self.doc = App.newDocument("TestPatternCopies")

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def assertSound(self, feature):
        self.assertNotIn("Invalid", feature.State, feature.getStatusString())
        self.assertNotIn("Error", feature.State, feature.getStatusString())
        self.assertTrue(feature.Shape.isValid())
        self.assertEqual(len(feature.Shape.Solids), 1)

    def pattern(self, factor=1.0, second=None):
        body, pocket = plate(self.doc, "S")
        self.doc.recompute()
        scales, tools = [], []
        for k, placement in enumerate([TURN, second or SHIFT]):
            scale, tool = patternCopy(self.doc, "T%d" % k, pocket, placement, factor)
            scales.append(scale)
            tools.append(tool)
        boolean = fuse(body, tools, name="F")
        return body, pocket, scales, tools, boolean

    def testT1CopiesVouched(self):
        """T1: the fuse is sound, neither copy is checked again, and the result check skips their
        faces; each copy is its source moved: same faces in the same order, same names."""
        body, pocket, scales, tools, boolean = self.pattern()
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 2, counts)
        self.assertGreater(counts.get("check.facesSkipped", 0), 0, counts)
        source = pocket.Shape
        self.assertGreater(len(source.Faces), 300)
        for scale in scales:
            copy = scale.Shape
            self.assertTrue(copy.isValid())
            self.assertEqual(len(copy.Faces), len(source.Faces))
            moved = source.transformGeometry(scale.Placement.toMatrix())
            self.assertAlmostEqual(copy.Volume, source.Volume, delta=1e-9 * source.Volume)
            for a, b in ((copy.BoundBox.XMin, moved.BoundBox.XMin), (copy.BoundBox.YMax, moved.BoundBox.YMax),
                         (copy.BoundBox.ZMin, moved.BoundBox.ZMin)):
                self.assertAlmostEqual(a, b, delta=1e-7)
            for a, b in zip(copy.Faces, moved.Faces):
                self.assertLess(a.CenterOfMass.distanceToPoint(b.CenterOfMass), 1e-7)
            # transformGeometry() rebuilds the surfaces, so the integration differs a little
            self.assertLess((copy.Solids[0].CenterOfMass - moved.Solids[0].CenterOfMass).Length, 1e-4)
            names = [n for n in copy.ElementReverseMap if n.startswith("Face")]
            self.assertEqual(len(names), len(source.Faces))
        # both copies overlap the source
        self.assertGreater(boolean.Shape.Volume, source.Volume)

    def testT2NotExactlyOne(self):
        """T2: at a factor of 1.0000001 the copy carries no evidence, and is checked."""
        body, pocket, scales, tools, boolean = self.pattern(factor=1.0000001)
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 0, counts)

    def testT3NotPassedThrough(self):
        """T3: a tool Body with a feature after its BaseFeature, and a copy of a mirror of the
        source, are checked."""
        body, pocket = plate(self.doc, "S")
        self.doc.recompute()
        scale, extra = patternCopy(self.doc, "T0", pocket, TURN)
        boss = extra.newObject("Sketcher::SketchObject", "T0B")
        boss.MapMode = "Deactivated"
        boss.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 2))
        pad = extra.newObject("PartDesign::Pad", "T0P")
        pad.Profile = boss
        pad.Length = 8
        mirror = self.doc.addObject("Part::Mirroring", "M")
        mirror.Source = pocket
        mirror.Normal = App.Vector(1, 0, 0)
        mirror.Base = App.Vector(0, 0, 0)
        mirrored = patternCopy(self.doc, "T1", mirror, TURN)[1]
        boolean = fuse(body, [extra, mirrored], name="F")
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 0, counts)

    def testT4SourceNotVouched(self):
        """T4: a copy of a source with no evidence (a Part box) is checked."""
        body, pocket = plate(self.doc, "S")
        box = self.doc.addObject("Part::Box", "Box")
        box.Length, box.Width, box.Height = 20, 20, 20
        tool = patternCopy(self.doc, "T0", box, TURN)[1]
        boolean = fuse(body, [tool], name="F")
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 0, counts)

    def testT5Chain(self):
        """T5: a copy of a copy carries the evidence through the chain."""
        body, pocket = plate(self.doc, "S")
        self.doc.recompute()
        first = patternCopy(self.doc, "T0", pocket, TURN)[0]
        tool = patternCopy(self.doc, "T1", first, App.Placement(App.Vector(5, 0, 0), App.Rotation()))[1]
        boolean = fuse(body, [tool], name="F")
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 1, counts)

    def testT6VerifyAgrees(self):
        """T6: under FREECAD_CH_VALID_INPUT_FACES=verify the vouched copies are checked anyway; the
        fuse is as T1's (a disagreement is logged as an error)."""
        if os.environ.get("FREECAD_CH_VALID_INPUT_FACES") != "verify":
            self.skipTest("FREECAD_CH_VALID_INPUT_FACES is not verify")
        body, pocket, scales, tools, boolean = self.pattern()
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 2, counts)

    def testT7Reopen(self):
        """T7: after a reopen there is no evidence until the source recomputes: the Boolean alone
        checks the copies, with the same result; a recompute from the source vouches again."""
        body, pocket, scales, tools, boolean = self.pattern()
        self.doc.recompute()
        volume, faces = boolean.Shape.Volume, len(boolean.Shape.Faces)
        names = sorted(n for n in boolean.Shape.ElementReverseMap if n.startswith("Face"))
        path = os.path.join(App.getUserCachePath() if hasattr(App, "getUserCachePath")
                            else App.getTempPath(), "TestPatternCopies.FCStd")
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        self.doc = App.openDocument(path)
        boolean = self.doc.getObject("F")
        boolean.touch()
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 0, counts)
        self.assertAlmostEqual(boolean.Shape.Volume, volume, delta=1e-9 * volume)
        self.assertEqual(len(boolean.Shape.Faces), faces)
        self.assertEqual(sorted(n for n in boolean.Shape.ElementReverseMap if n.startswith("Face")), names)
        self.doc.getObject("SK").touch()
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 2, counts)
        self.assertAlmostEqual(boolean.Shape.Volume, volume, delta=1e-9 * volume)
        os.remove(path)

    def testT9UndoRedo(self):
        """T9: undo and redo give back shapes that are not the recorded ones: checked again."""
        self.doc.UndoMode = 1
        body, pocket, scales, tools, boolean = self.pattern()
        self.doc.recompute()
        self.doc.openTransaction("move")
        scales[0].Placement = App.Placement(App.Vector(31, 10, 0), TURN.Rotation)
        self.doc.commitTransaction()
        self.doc.recompute()
        self.doc.undo()
        boolean.touch()
        counts = steps(self.doc)
        self.assertSound(boolean)
        self.assertLessEqual(counts.get("boolean.make.vouchedTools", 0), 2, counts)

    def testT10ShapeSetFromPython(self):
        """T10: a tool Body's Shape set from Python is not its record: the Boolean, recomputed
        alone, checks it."""
        body, pocket, scales, tools, boolean = self.pattern()
        self.doc.recompute()
        tools[0].Shape = tools[0].Shape.copy()
        Part.stepTimes(True)
        boolean.recompute()
        counts = {name: calls for name, (seconds, calls) in Part.stepTimes(True).items()}
        self.assertSound(boolean)
        self.assertEqual(counts.get("boolean.make.vouchedTools", 0), 1, counts)

    def testT11Link(self):
        """T11: a copy of a Link to the source vouches at the Link's scale 1, not at 2."""
        body, pocket = plate(self.doc, "S")
        self.doc.recompute()
        results = []
        for scaleFactor in (1, 2):
            link = self.doc.addObject("App::Link", "L%d" % scaleFactor)
            link.LinkedObject = pocket
            link.ScaleVector = App.Vector(scaleFactor, scaleFactor, scaleFactor)
            tool = patternCopy(self.doc, "T%d" % scaleFactor, link, TURN)[1]
            boolean = fuse(body, [tool], name="F%d" % scaleFactor)
            counts = steps(self.doc)
            self.assertSound(boolean)
            results.append(counts.get("boolean.make.vouchedTools", 0))
            body.removeObject(boolean)
            self.doc.removeObject(boolean.Name)
        self.assertEqual(results, [1, 0])


if __name__ == "__main__":
    unittest.main()
