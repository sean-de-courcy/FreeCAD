# SPDX-License-Identifier: LGPL-2.1-or-later

"""The time limit for a feature's geometry (FreeCAD-CH kernel safety S1).

A fillet or a boolean on a face with many edges runs for seconds to minutes in OCCT, and nothing
could stop it. Now it runs on a worker under the time limit ("GeometryTimeLimit" in
Mod/Part/General), and a call over it fails its feature with a clear error; the document stays
consistent (undo, a recompute with a longer limit). Designed models: a plate whose top carries a
wavy cut of n segments, and a cut of a plate by the wavy prism of 800 segments (about 2.5 s on the
reference machine, 2026-11). OCCT's fillet of the plate's outer edges takes about 1.3 s for
n = 2400 and 3 s for n = 4000, and the feature's work before it about 0.1 s and 0.2 s; the limits
in the tests sit between the two, with room for a machine twice as fast or slow.
"""

import math
import os
import time
import unittest

import FreeCAD
import Part

V = FreeCAD.Vector
PARAMS = "User parameter:BaseApp/Preferences/Mod/Part/General"


def wavy(n, cx, cy, z, r0=8.0, amp=1.0, lobes=12):
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        r = r0 + amp * math.sin(lobes * a)
        pts.append(V(cx + r * math.cos(a), cy + r * math.sin(a), z))
    pts.append(pts[0])
    return Part.Face(Part.makePolygon(pts))


def mid(edge):
    return edge.valueAt(0.5 * (edge.FirstParameter + edge.LastParameter))


def outer_top_edges(shape):
    names = []
    for i, e in enumerate(shape.Edges):
        m = mid(e)
        if abs(m.z - 5) < 1e-6 and (
            abs(m.x) < 1e-6 or abs(m.x - 60) < 1e-6 or abs(m.y) < 1e-6 or abs(m.y - 60) < 1e-6
        ):
            names.append("Edge%d" % (i + 1))
    return names


class LateBox:
    """A PartDesign Python feature whose execute computes for 0.6 s on the calling thread (CPU time,
    which is what the limit counts where ops#743 is in; a sleep would not be), then adds a cube"""

    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        start = time.thread_time()
        while time.thread_time() - start < 0.6:
            pass
        box = Part.makeBox(4, 4, 4)
        obj.AddSubShape = box
        obj.Shape = box

    def dumps(self):
        return None

    def loads(self, state):
        return None


class KernelBudgetTest(unittest.TestCase):
    def setUp(self):
        self.params = FreeCAD.ParamGet(PARAMS)
        self.had = self.params.GetFloat("GeometryTimeLimit", -12345.0)
        self.docs = []
        # Workers that earlier tests abandoned and that still run (in a whole-suite run, e.g. a
        # PartDesign fuse stopped at its limit whose OCCT call never reads the cancel): this test
        # waits only for its own. Waiting for all made every tearDown here wait 400 s and fail,
        # which looked like a hang (lx8's macOS CLI tests, ops#640)
        budget = Part.kernelBudget()
        self.runningBefore = budget["abandonedRunning"]
        self.totalBefore = budget["abandonedTotal"]

    def tearDown(self):
        if self.had == -12345.0:
            self.params.RemFloat("GeometryTimeLimit")
        else:
            self.params.SetFloat("GeometryTimeLimit", self.had)
        for doc in self.docs:
            FreeCAD.closeDocument(doc.Name)
        # The abandoned workers end on their own (the fillet in about 1.6 s): none may be left. On a
        # machine run at full load by other programs (a run queue of 50) a worker gets about 5% of a
        # core, and took over 120 s on the clock (ops#743). The longest computes for 70 s after its
        # stop (testAStoppedFilletEndsItsWorker): 1500 s let it end at that share too
        deadline = time.time() + 1500
        while (
            Part.kernelBudget()["abandonedRunning"] > self.runningBefore
            and time.time() < deadline
        ):
            time.sleep(0.2)
        self.assertLessEqual(Part.kernelBudget()["abandonedRunning"], self.runningBefore)

    def setLimit(self, seconds):
        self.params.SetFloat("GeometryTimeLimit", seconds)

    def lid(self, n):
        doc = FreeCAD.newDocument("KernelBudgetLid")
        self.docs.append(doc)
        base = doc.addObject("Part::Feature", "Lid")
        base.Shape = Part.makeBox(60, 60, 5).cut(wavy(n, 30, 30, 4.0).extrude(V(0, 0, 2)))
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        doc.recompute()
        return doc, body

    def testDefaultLimit(self):
        self.params.RemFloat("GeometryTimeLimit")
        self.assertEqual(Part.kernelBudget()["limit"], 300.0)

    def testComputingPastTheLimitStops(self):
        """ops#743 (ruling c758): the limit is CPU time. A call that computes for 20 s under a
        0.5 s limit stops at about the limit, saying it was computing time"""
        self.setLimit(0.5)
        start = time.perf_counter()
        error = Part.kernelBudgetTrial(20.0, True)
        elapsed = time.perf_counter() - start
        self.assertIn("took longer than 0.5 s of computing time", error)
        self.assertIn("GeometryTimeLimit", error)
        self.assertLess(elapsed, 10.0)

    def testWaitingPastTheLimitIsNotRefused(self):
        """ops#743 (ruling c758): a call whose time on the clock passes the limit while its own
        CPU time stays under it (a machine busy with other work: here the call sleeps) ends, and
        the feature isn't refused"""
        self.setLimit(0.5)
        start = time.perf_counter()
        error = Part.kernelBudgetTrial(1.2, False)
        elapsed = time.perf_counter() - start
        self.assertEqual(error, "")
        self.assertGreaterEqual(elapsed, 1.2)

    def testComputingPastTheLimitNamesComputingTime(self):
        """ops#743 (review N1): a call that computes past the limit and past the clock's backstop
        too (a 0.05 s limit: the backstop is 0.2 s, and the stop takes longer) names the computing
        time"""
        self.setLimit(0.05)
        error = Part.kernelBudgetTrial(20.0, True)
        if "on the clock" in error and "s of computing time)" in error:
            # A machine so loaded that the worker got under 0.05 s of CPU in 0.2 s: the clock
            # rightly fired first, and this case isn't reached
            self.skipTest("the worker was starved: the clock's backstop fired first")
        self.assertIn("of computing time, the time limit", error)
        self.assertNotIn("on the clock", error)

    def testWaitingPastTheBackstopStops(self):
        """ops#743: a call that waits (as a worker does for OCCT's thread pool, whose CPU time isn't
        counted) stops at four times the limit on the clock"""
        self.setLimit(0.25)
        start = time.perf_counter()
        error = Part.kernelBudgetTrial(20.0, False)
        elapsed = time.perf_counter() - start
        self.assertIn("1 s on the clock, 4 times the time limit", error)
        self.assertGreaterEqual(elapsed, 1.0)
        self.assertLess(elapsed, 10.0)

    def testFilletOverTheLimitFails(self):
        doc, body = self.lid(2400)
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (body.BaseFeature, outer_top_edges(body.BaseFeature.Shape))
        fillet.Radius = 1.0
        self.setLimit(0.5)
        start = time.perf_counter()
        doc.recompute()
        elapsed = time.perf_counter() - start
        self.assertFalse(fillet.isValid())
        self.assertIn("took longer than 0.5 s", fillet.getStatusString())
        self.assertIn("the feature is not built", fillet.getStatusString())
        # The failed feature passes its base through
        self.assertAlmostEqual(body.Shape.Volume, body.BaseFeature.Shape.Volume, places=6)
        # A longer limit builds it, and undo works around it
        self.setLimit(60)
        fillet.touch()
        start = time.perf_counter()
        doc.recompute()
        built = time.perf_counter() - start
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        # It returned at the limit, not when OCCT finished: well before the whole build's time on
        # this machine, under its load now (an absolute 1.2 s failed by 0.03 s during a build)
        self.assertLess(elapsed, 0.6 * built, (elapsed, built))
        self.assertLess(fillet.Shape.Volume, body.BaseFeature.Shape.Volume)

    def testAStoppedFilletEndsItsWorker(self):
        # ops#1496: the round under ops#640's lip with the model's origin at (100/3, 0, 0), where
        # the route under the overhang's Booleans take minutes on every try. Stopped at its limit,
        # its abandoned worker ran every remaining try and route to its end (about 20 min); now the
        # route reads the cancel and the worker ends (70 s of computing; 236 s on the clock on the
        # desktop under full load). tearDown waits for it. Where the round is built within the limit (macOS), nothing is
        # left to stop, and the test checks that the round is the right one
        from parttests.FilletFallbackTest import RoundUnderALipTest

        lip = RoundUnderALipTest()
        shape, edges, _, _ = lip.model(V(100 / 3, 0, 0))
        doc = FreeCAD.newDocument("KernelBudgetLip")
        self.docs.append(doc)
        base = doc.addObject("Part::Feature", "Base")
        base.Shape = shape
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = base
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (
            body.BaseFeature,
            ["Edge%d" % next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(x)) for x in edges],
        )
        fillet.Radius = lip.R
        self.setLimit(5)
        start = time.process_time()
        doc.recompute()
        computed = time.process_time() - start
        if fillet.isValid():
            # Built within the limit, not past a limit that did not fire: nothing was abandoned, and
            # the whole recompute (its uncounted checks too) computed for less than twice the limit
            self.assertEqual(Part.kernelBudget()["abandonedTotal"], self.totalBefore)
            self.assertLess(computed, 10)
            self.checkRoundUnderTheLip(shape, fillet.Shape)
            return
        self.assertIn("took longer than 5 s", fillet.getStatusString())

    def checkRoundUnderTheLip(self, base, result):
        """What RoundUnderALipTest asks of the round of the lip's two edges, at any origin: one
        valid solid of small tolerances that adds nothing to the base and removes what the round
        removes at the origin"""
        self.assertTrue(result.isValid())
        self.assertEqual(len(result.Solids), 1)
        self.assertLessEqual(max(x.Tolerance for x in result.Vertexes + result.Edges), 1e-2)
        self.assertLess(result.cut(base).Volume, 1e-3)
        self.assertAlmostEqual(base.Volume - result.Volume, 16.665, delta=2e-3)

    def tool(self, doc):
        prof = doc.addObject("Part::Feature", "Profile")
        prof.Shape = wavy(800, 30, 30, -1.0)
        ext = doc.addObject("Part::Extrusion", "Tool")
        ext.Base = prof
        ext.DirMode = "Custom"
        ext.Dir = V(0, 0, 1)
        ext.LengthFwd = 7
        ext.Solid = True
        return prof, ext

    def testACheckPastTheLimitFailsTheFeature(self):
        """Kernel layer step 2 (notes/kernel-layer.md, P4 and P5): the check of a feature's result is
        never skipped past the limit. A feature whose own work ends past it (here a Python
        feature's execute, on the calling thread, which the limit can't stop) fails, where it
        passed its result unchecked, "Valid", with a warning."""
        doc = FreeCAD.newDocument("KernelBudgetLate")
        self.docs.append(doc)
        body = doc.addObject("PartDesign::Body", "Body")
        late = doc.addObject("PartDesign::FeatureAdditivePython", "Late")
        LateBox(late)
        body.addObject(late)
        self.setLimit(0.3)
        doc.recompute()
        self.assertFalse(late.isValid())
        self.assertIn("took longer than 0.3 s", late.getStatusString())
        self.assertIn("the feature is not built", late.getStatusString())
        # Within the limit it builds and its result is checked
        self.setLimit(60)
        late.touch()
        doc.recompute()
        self.assertTrue(late.isValid(), late.getStatusString())
        self.assertAlmostEqual(late.Shape.Volume, 64, places=6)

    def testACheckStoppedByTheLimitSaysWhereTheTimeWent(self):
        """ops#1516: the error of a check the limit stopped was "The check of the result did not finish:
        the feature took longer than ...", also where the check never started or the clock's backstop
        stopped it. It says now which, and how much of the time was the check's. Here the check of a
        plate with 900 square holes, made before the recompute, under a 0.3 s limit"""

        def square(x, y, a):
            return Part.makePolygon(
                [V(x, y, 0), V(x + a, y, 0), V(x + a, y + a, 0), V(x, y + a, 0), V(x, y, 0)]
            )

        holes = [square(4 * i + 1, 4 * j + 1, 2).reversed() for i in range(30) for j in range(30)]
        plate = Part.Face([square(0, 0, 120)] + holes).extrude(V(0, 0, 2))

        class Ready:
            def __init__(self, obj):
                obj.Proxy = self

            def execute(self, obj):
                obj.AddSubShape = plate
                obj.Shape = plate

            def dumps(self):
                return None

            def loads(self, state):
                return None

        doc = FreeCAD.newDocument("KernelBudgetCheck")
        self.docs.append(doc)
        body = doc.addObject("PartDesign::Body", "Body")
        ready = doc.addObject("PartDesign::FeatureAdditivePython", "Ready")
        Ready(ready)
        body.addObject(ready)
        self.setLimit(0.3)
        doc.recompute()
        self.assertFalse(ready.isValid())
        error = ready.getStatusString()
        self.assertIn("the feature's geometry took longer than", error)
        self.assertIn("GeometryTimeLimit", error)
        self.assertIn("the feature is not built", error)
        self.assertNotIn("did not finish", error)
        if "The check of the result was stopped" in error:
            self.assertIn("s of computing time in this step", error)
        else:
            # The steps before it had used the limit up
            self.assertIn("could not start", error)
        self.setLimit(60)
        ready.touch()
        doc.recompute()
        self.assertTrue(ready.isValid(), ready.getStatusString())
        self.assertAlmostEqual(ready.Shape.Volume, (120 * 120 - 900 * 4) * 2, delta=1e-4)

    def testOnlyPartDesignFeaturesHaveTheLimit(self):
        """The limit is PartDesign features' (the ruling of 11-11): a Part::Cut over it, as an
        Arch/BIM object's boolean (bimtests.TestArchCovering), runs to its end; a Pocket of the
        same profile into the same plate stops at it."""
        doc = FreeCAD.newDocument("KernelBudgetCut")
        self.docs.append(doc)
        box = doc.addObject("Part::Box", "Plate")
        box.Length = box.Width = 60
        box.Height = 5
        prof, ext = self.tool(doc)
        doc.recompute()
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base = box
        cut.Tool = ext
        # A limit no machine meets, so the Pocket's stop doesn't depend on its speed: at 0.3 s a
        # macOS runner finished the Pocket in time (ops#681). The Cut runs to its end under it
        self.setLimit(1e-6)
        doc.recompute()
        self.assertTrue(cut.isValid(), cut.getStatusString())
        self.assertLess(cut.Shape.Volume, 60 * 60 * 5 - 100)

        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = box
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = (prof, ["Face1"])
        # Length, not ThroughAll: about as long as the cut (testSymmetricThroughAllPocket times
        # the through-all one)
        pocket.Type = "Length"
        pocket.Length = 20
        pocket.Midplane = True
        start = time.perf_counter()
        doc.recompute()
        elapsed = time.perf_counter() - start
        self.assertFalse(pocket.isValid())
        self.assertIn("took longer than", pocket.getStatusString())
        # A boolean reads the document's shapes: it is waited for until OCCT reads the cancel
        # (it is not abandoned), so it returns after the limit but before the cut would end alone
        self.assertLess(elapsed, 10)
        # The rest of the document goes on: a new box computes
        other = doc.addObject("Part::Box", "Other")
        doc.recompute()
        self.assertTrue(other.isValid())
        self.setLimit(60)
        pocket.touch()
        doc.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertAlmostEqual(pocket.Shape.Volume, cut.Shape.Volume, delta=1e-6 * cut.Shape.Volume)

    def testSymmetricThroughAllPocket(self):
        """A symmetric through-all Pocket of an 800-edge profile, refined, in seconds (168 s
        before: the refine's face mapper fetched every face of the two sides' prism with its
        element map for each merged face). The result is the plate less the profile's prism:
        the volume from the polygon's area, the faces the plate's six plus one per edge."""
        n = 800
        doc = FreeCAD.newDocument("KernelBudgetSymmetric")
        self.docs.append(doc)
        box = doc.addObject("Part::Box", "Plate")
        box.Length = box.Width = 60
        box.Height = 5
        prof = doc.addObject("Part::Feature", "Profile")
        prof.Shape = wavy(n, 30, 30, -1.0)
        body = doc.addObject("PartDesign::Body", "Body")
        body.BaseFeature = box
        doc.recompute()
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = (prof, ["Face1"])
        pocket.Type = "ThroughAll"
        pocket.Midplane = True
        pocket.Refine = True
        self.setLimit(120)
        start = time.perf_counter()
        doc.recompute()
        elapsed = time.perf_counter() - start
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        pts = [v.Point for v in prof.Shape.Wires[0].OrderedVertexes]
        area = 0.5 * abs(
            sum(a.x * b.y - b.x * a.y for a, b in zip(pts, pts[1:] + pts[:1]))
        )
        self.assertAlmostEqual(pocket.Shape.Volume, (60 * 60 - area) * 5, delta=1e-6 * 60 * 60 * 5)
        self.assertEqual(len(pocket.Shape.Faces), 6 + n)
        self.assertLess(elapsed, 30, elapsed)

    def testShortCallsUnderTheLimit(self):
        # Ordinary features are unaffected by a short limit
        self.setLimit(5)
        doc = FreeCAD.newDocument("KernelBudgetShort")
        self.docs.append(doc)
        box = doc.addObject("Part::Box", "Box")
        cyl = doc.addObject("Part::Cylinder", "Cyl")
        cut = doc.addObject("Part::Cut", "Cut")
        cut.Base, cut.Tool = box, cyl
        doc.recompute()
        self.assertTrue(cut.isValid(), cut.getStatusString())
        self.assertAlmostEqual(cut.Shape.Volume, 1000 - math.pi * 4 * 10 / 4, places=6)

    def testAbandonedWorkersDoNotDisturbLaterWork(self):
        # A worker that never reads the cancel, abandoned at its stop and still running, then five
        # fillets stopped at the limit, then ordinary modelling in the same process. The fillets
        # alone don't make an abandoned worker on every machine: on a fast one each reads the
        # cancel within the 0.3 s grace and ends, so abandonedTotal stayed 0 (macOS CI, ops#855).
        # The deaf trial sleeps, so it stops by the clock's backstop (4 x 0.3 s) whatever the load,
        # 1.5 s before it would end. The fillets' limits climb so that on a slow machine the later
        # ones still start
        self.setLimit(0.3)
        error = Part.kernelBudgetTrial(3.0, False, True)
        self.assertIn("took longer than", error)
        # (Only the total: a worker an earlier test abandoned may end meanwhile, so the running
        # count can stay where it was)
        self.assertGreaterEqual(Part.kernelBudget()["abandonedTotal"], self.totalBefore + 1)
        doc, body = self.lid(4000)
        names = outer_top_edges(body.BaseFeature.Shape)
        fillets = []
        for k in range(5):
            self.setLimit(0.4 + 0.3 * k)
            f = body.newObject("PartDesign::Fillet", "Fillet%d" % k)
            f.Base = (body.BaseFeature, names)
            f.Radius = 1.0
            doc.recompute()
            self.assertFalse(f.isValid())
            self.assertIn("took longer than", f.getStatusString())
            fillets.append(f)
        self.setLimit(60)
        doc2 = FreeCAD.newDocument("KernelBudgetAfter")
        self.docs.append(doc2)
        b2 = doc2.addObject("PartDesign::Body", "Body")
        plate = doc2.addObject("Part::Feature", "Plate")
        plate.Shape = Part.makeBox(40, 30, 10)
        b2.BaseFeature = plate
        prof = doc2.addObject("Part::Feature", "Hole")
        prof.Shape = Part.Face(Part.Wire(Part.makeCircle(4, V(20, 15, 10))))
        pocket = b2.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = (prof, ["Face1"])
        pocket.Type = "ThroughAll"
        doc2.recompute()
        self.assertTrue(pocket.isValid(), pocket.getStatusString())
        self.assertAlmostEqual(pocket.Shape.Volume, 12000 - math.pi * 16 * 10, places=6)

    def testACutByACompoundReadsItsCancel(self):
        """ops#773 (2): a cut by a compound of tools (a Part::Cut of a Part::Compound) fuses the
        tools and then cuts, and a cut of a compound cuts each piece. Every part of it now reads
        the cancel of the time limit and Esc. Before, those parts got no progress range: the cut
        read its cancel only before and after the whole (twice) and ran to its end whatever the
        cancel. OCCT 8.0.1's boolean itself reads none (measured: a plain cut reads exactly the
        two), so a cancel stops a boolean only between OCCT's calls"""
        plate = Part.makeBox(20, 20, 5)
        a = Part.makeCylinder(3, 9, V(7, 10, -2))
        b = Part.makeCylinder(3, 9, V(11, 10, -2))
        outer = 2  # the checks before and after the whole cut
        self.assertGreaterEqual(Part.kernelBudgetCutPolls(plate, a), outer)
        # the fuse of the tools and the cut each read it before and after
        self.assertGreater(Part.kernelBudgetCutPolls(plate, Part.Compound([a, b])), outer)
        pieces = Part.Compound([plate, plate.translated(V(30, 0, 0))])
        self.assertGreater(Part.kernelBudgetCutPolls(pieces, a), outer)

    def testFaceWithoutWidthIsRefusedAtOnce(self):
        """ops#773: a face with no width in its parameters (no area) on a surface with a singular
        line made OCCT 8.0.1's face-face intersection loop forever, where no cancel reaches
        (IntPatch_Intersection::CheckSingularPoints). A boolean now refuses it before OCCT starts.
        Designed: a line from a point on the z axis, revolved about it; the face is the strip
        u in [1, 1 + w], its v side at the axis singular; a sliver (w = 1e-3) still fuses"""
        V2 = FreeCAD.Base.Vector2d
        length = 3.0 * math.sqrt(2.0)
        surf = Part.SurfaceOfRevolution(
            Part.LineSegment(V(0, 0, 1), V(3, 0, 4)), V(0, 0, 0), V(0, 0, 1)
        )

        def strip(w):
            pts = [V2(1.0, 0.0), V2(1.0 + w, 0.0), V2(1.0 + w, length), V2(1.0, length)]
            edges = [
                Part.Geom2d.Line2dSegment(a, b).toShape(surf)
                for a, b in zip(pts, pts[1:] + pts[:1])
                if a.distance(b) > 0
            ]
            return Part.Face(surf, Part.Wire(edges))

        wall = Part.makeCylinder(2, 5).Faces[0]
        sliver = strip(1e-3)
        self.assertGreater(sliver.Area, 0.0)
        self.assertEqual(len(wall.fuse(sliver).Faces), 3)
        flat = strip(0.0)
        u0, u1 = flat.ParameterRange[:2]
        self.assertEqual(u0, u1)
        self.assertEqual(flat.Area, 0.0)
        before = Part.kernelBudget()["abandonedTotal"]
        start = time.perf_counter()
        for build in (lambda: wall.fuse(flat), lambda: flat.cut(wall), lambda: wall.generalFuse([flat])):
            with self.assertRaises(Exception) as caught:
                build()
            self.assertIn("no width", str(caught.exception))
        self.assertLess(time.perf_counter() - start, 5.0)
        self.assertEqual(Part.kernelBudget()["abandonedTotal"], before)

    def testSectionOfFaceWithoutWidthIsRefused(self):
        """ops#773's follow-up: the hang designed, through the paths that the guard missed
        (Shape.section, slice of a non-solid, Part::Section, check(True)'s self-interference).
        The circle of radius 4.75 about (-4, 0, 0) turned about the y axis is a spindle torus;
        its arc between the two points on the axis, turned by no angle, is a face whose UV box
        has no width and both v ends singular. Sectioned with a cylinder, OCCT 8.0.1 looped in CheckSingularPoints with no end
        (on lx9 72a672dfab, killed after 40 s); a sliver 1e-3 wide sections at once."""
        V2 = FreeCAD.Base.Vector2d
        t0 = math.acos(4.0 / 4.75)
        arc = Part.ArcOfCircle(Part.Circle(V(-4, 0, 0), V(0, 0, 1), 4.75), t0, 2 * math.pi - t0)
        surf = Part.SurfaceOfRevolution(arc, V(0, 0, 0), V(0, -1, 0))

        def strip(w):
            pts = [V2(0.0, t0), V2(w, t0), V2(w, 2 * math.pi - t0), V2(0.0, 2 * math.pi - t0)]
            edges = [
                Part.Geom2d.Line2dSegment(a, b).toShape(surf)
                for a, b in zip(pts, pts[1:] + pts[:1])
                if a.distance(b) > 0
            ]
            return Part.Face(surf, Part.Wire(edges))

        wall = Part.makeCylinder(2, 10, V(0, -5, 0), V(0, 1, 0)).Faces[0]
        sliver = strip(1e-3)
        self.assertGreater(len(sliver.section(wall).Edges), 0)
        flat = strip(0.0)
        self.assertEqual(flat.ParameterRange[0], flat.ParameterRange[1])
        before = Part.kernelBudget()["abandonedTotal"]
        start = time.perf_counter()
        for build in (
            lambda: flat.section(wall),
            lambda: wall.section(flat),
            lambda: flat.slice(V(0, 0, 1), 0.5),
            lambda: Part.Compound([flat, wall]).check(True),
        ):
            with self.assertRaises(Exception) as caught:
                build()
            self.assertIn("no width", str(caught.exception))
        doc = FreeCAD.newDocument("SectionWithoutWidth")
        try:
            a = doc.addObject("Part::Feature", "Flat")
            a.Shape = flat
            b = doc.addObject("Part::Feature", "Wall")
            b.Shape = wall
            sec = doc.addObject("Part::Section", "Section")
            sec.Base = a
            sec.Tool = b
            doc.recompute()
            self.assertFalse(sec.isValid())
        finally:
            FreeCAD.closeDocument(doc.Name)
        self.assertLess(time.perf_counter() - start, 5.0)
        self.assertEqual(Part.kernelBudget()["abandonedTotal"], before)

    def testScriptThatSwallowsTheStopFails(self):
        """A PartDesign Python feature whose execute() catches the stopped cut and goes on
        (BIM-style: skip a subtraction that fails) would pass the plate without its hole as a
        valid result. The stop fails the feature, whatever its code does with the error
        (kernel-4). A Part::FeaturePython has no limit (only PartDesign features do): the same
        code builds the hole."""

        class Holes:
            def __init__(self, obj):
                obj.Proxy = self
                self.caught = []

            def execute(self, obj):
                shape = Part.makeBox(60, 60, 5)
                try:
                    shape = shape.cut(wavy(800, 30, 30, -1.0).extrude(V(0, 0, 7)))
                except Exception as e:
                    self.caught.append(str(e))
                obj.Shape = shape

        doc = FreeCAD.newDocument("KernelBudgetSwallow")
        self.docs.append(doc)
        body = doc.addObject("PartDesign::Body", "Body")
        holes = body.newObject("PartDesign::FeaturePython", "Holes")
        proxy = Holes(holes)
        loose = doc.addObject("Part::FeaturePython", "LooseHoles")
        Holes(loose)
        # A limit no machine meets, so the stop doesn't depend on its speed: at 0.3 s a macOS
        # runner finished the cut in time (ops#669). The cut's first call under it stops
        self.setLimit(1e-6)
        doc.recompute()
        self.assertEqual(len(proxy.caught), 1, proxy.caught)  # the script swallowed the stop
        self.assertIn("took longer than", proxy.caught[0])
        self.assertFalse(holes.isValid())
        self.assertIn("took longer than", holes.getStatusString())
        self.assertTrue(loose.isValid(), loose.getStatusString())
        self.assertLess(loose.Shape.Volume, 60 * 60 * 5 - 100)
        self.setLimit(60)
        holes.touch()
        doc.recompute()
        self.assertTrue(holes.isValid(), holes.getStatusString())
        self.assertLess(holes.Shape.Volume, 60 * 60 * 5 - 100)

def circle_wire(cx, cy, r, reverse=True):
    w = Part.Wire([Part.makeCircle(r, V(cx, cy, 0), V(0, 0, 1))])
    return w.reversed() if reverse else w


def holed_face(holes, side=100.0):
    """A square plate face with the given hole wires: Part.Face(surface, wires) keeps them as given"""
    outer = Part.makePolygon([V(0, 0, 0), V(side, 0, 0), V(side, side, 0), V(0, side, 0), V(0, 0, 0)])
    return Part.Face(Part.Plane(), [outer] + holes)


def grid_holes(n, side=100.0, r=1.0):
    step = side / n
    return [circle_wire(step * (i + 0.5), step * (j + 0.5), r) for i in range(n) for j in range(n)]


STAGGER_PITCH = 10.0
STAGGER_COLS = 36
STAGGER_ROWS = 25


def staggered_centres(cols=STAGGER_COLS, rows=STAGGER_ROWS, pitch=STAGGER_PITCH):
    """Rows 0.8 pitch apart, every other one shifted half a pitch: with a radius of 0.45 pitch the
    holes stay apart (diagonal neighbours 0.94 pitch apart) while their boxes overlap, and a row
    of 36 holes spans two batches of 30, so neighbours in other batches make pair parts"""
    return [
        (pitch * (i + 1 + 0.5 * (j % 2)), pitch * (0.8 * j + 1))
        for j in range(rows)
        for i in range(cols)
    ]


def outline(edges, width, height, z=0.0):
    """A width x height rectangle at z, each side in edges / 4 collinear segments"""
    per = edges // 4
    corners = [V(0, 0, z), V(width, 0, z), V(width, height, z), V(0, height, z)]
    points = []
    for k in range(4):
        a, b = corners[k], corners[(k + 1) % 4]
        points += [a + (b - a) * (s / per) for s in range(per)]
    return Part.makePolygon(points + [points[0]])


class PairPartsChecks:
    """ops#1103: a face checked by parts (300 wires or more) checks each two holes of different
    batches whose boxes overlap in a part of their own. That part held the face's outer wire too,
    which OCCT checked again from nothing in every part, so the time went as (pairs) x (outline
    edges): a plate of 900 staggered holes in a 1000-edge outline took 190 s. On a plane the pair
    part now takes a rectangle around the two holes as its outer wire. Designed plates: 36 x 25
    staggered holes (radius 0.45 pitch) in a rectangle drawn with 300 edges. The verdicts must stay
    BRepCheck_Analyzer's. Mixed into KernelCheckTest, a class TestPartApp already runs."""

    pair_width = STAGGER_PITCH * (STAGGER_COLS + 1.5)
    pair_height = STAGGER_PITCH * (0.8 * (STAGGER_ROWS - 1) + 2)


    def pair_plate(self, holes=None, z=0.0, edges=300):
        if holes is None:
            holes = [circle_wire(x, y, 0.45 * STAGGER_PITCH) for x, y in staggered_centres()]
        if z:
            holes = [h.translated(V(0, 0, z)) for h in holes]
        surface = Part.Plane(V(0, 0, z), V(0, 0, 1))
        return Part.Face(surface, [outline(edges, self.pair_width, self.pair_height, z)] + holes)

    def pair_holes(self):
        return [circle_wire(x, y, 0.45 * STAGGER_PITCH) for x, y in staggered_centres()]

    def testPairPartsValidPlate(self):
        self.assertEqual(self.verdicts(self.pair_plate()), (True, True))

    def testPairPartsValidPlateAwayFromTheOrigin(self):
        self.assertEqual(self.verdicts(self.pair_plate(z=7.0)), (True, True))

    def testPairPartsValidSolidInSeconds(self):
        """Its bottom plate face is reversed. Before: about 90 s for the two plate faces"""
        solid = self.pair_plate().extrude(V(0, 0, 5))
        start = time.time()
        self.assertTrue(Part.kernelCheck(solid))
        self.assertLess(time.time() - start, 20.0)

    def testPairPartsValidSolidMovedAndTilted(self):
        solid = self.pair_plate().extrude(V(0, 0, 5))
        solid.Placement = FreeCAD.Placement(V(30, -20, 12), FreeCAD.Rotation(V(1, 2, 0), 35))
        self.assertTrue(Part.kernelCheck(solid))

    def testPairPartsCrossingHolesInOtherBatchesFail(self):
        holes = self.pair_holes()
        x, y = staggered_centres()[0]
        # crosses the first hole and its diagonal neighbour in the next row; checked last, in
        # the last batch
        holes.append(circle_wire(x + 0.3 * STAGGER_PITCH, y + 0.5 * STAGGER_PITCH, 0.3 * STAGGER_PITCH))
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))

    def testPairPartsCrossingDiagonalNeighboursFail(self):
        holes = self.pair_holes()
        # hole 29 (the first batch's last) grown until it crosses its diagonal neighbours in the
        # next row (holes 65 and 66, the third batch)
        x, y = staggered_centres()[29]
        holes[29] = circle_wire(x, y, 0.49 * STAGGER_PITCH)
        x, y = staggered_centres()[65]
        holes[65] = circle_wire(x, y, 0.49 * STAGGER_PITCH)
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))

    def testPairPartsNestedHoleInAnotherBatchFails(self):
        holes = self.pair_holes()
        x, y = staggered_centres()[0]
        holes.append(circle_wire(x, y, 0.1 * STAGGER_PITCH))  # inside the first hole
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))

    def testPairPartsHoleOutsideFails(self):
        holes = self.pair_holes()
        holes.append(circle_wire(self.pair_width + 20.0, self.pair_height / 2, 2.0))
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))

    def testPairPartsHoleCrossingTheOutlineFails(self):
        holes = self.pair_holes()
        holes.append(circle_wire(self.pair_width, self.pair_height / 2, 2.0))
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))

    def testPairPartsHoleTurnedTheWrongWayFails(self):
        holes = self.pair_holes()
        holes[500] = holes[500].reversed()
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))


def subdivided_polygon(corners, per, z=0.0):
    """A closed polygon through corners, each side in per collinear segments (per: a number, or
    one per side)"""
    points = []
    for k in range(len(corners)):
        a, b = V(*corners[k], z), V(*corners[(k + 1) % len(corners)], z)
        n = per[k] if isinstance(per, (list, tuple)) else per
        points += [a + (b - a) * (s / n) for s in range(n)]
    return Part.makePolygon(points + [points[0]])


class InteriorHoleChecks:
    """ops#1463 cut C2: on a plane, a batch of holes clear of the outer wire (their boxes meet no
    outline edge's box, and a point of each classifies inside the outline) is checked inside a
    rectangle instead of the outer wire: with an outline of 300 edges a batch took 0.13-0.16 s
    with it and 0.016 s without. Holes near the outline keep it. The verdicts must stay
    BRepCheck_Analyzer's; check.interiorHoles counts the holes batched in rectangles. Mixed into
    KernelCheckTest (needs verdicts, pair_plate, pair_holes)."""

    def interior_count(self, shape):
        Part.stepTimes(True)
        verdict = Part.kernelCheck(shape)
        return verdict, Part.stepTimes(False).get("check.interiorHoles", (0.0, 0))[1]

    def notch_plate(self, holes):
        """The pair plate's rectangle with a notch cut down from its top side, between x 100 and
        140 and down to y 120: a concave outline of 280 edges"""
        w, h = self.pair_width, self.pair_height
        corners = [(0, 0), (w, 0), (w, h), (140, h), (140, 120), (100, 120), (100, h), (0, h)]
        return Part.Face(Part.Plane(), [subdivided_polygon(corners, 35)] + holes)

    def chamfer_plate(self, holes):
        """The pair plate's rectangle with its lower left corner cut by a long slanted side, whose
        box covers the holes near that corner"""
        w, h = self.pair_width, self.pair_height
        corners = [(60, 0), (w, 0), (w, h), (0, h), (0, 60)]
        return Part.Face(Part.Plane(), [subdivided_polygon(corners, [75, 75, 75, 74, 1])] + holes)

    def chamfer_holes(self):
        """The pair holes clear of the slanted side (centre at least a radius and a margin inside)"""
        r = 0.45 * STAGGER_PITCH
        return [circle_wire(x, y, r) for x, y in staggered_centres() if x + y > 60 + 1.5 * r * 1.42]

    def testInteriorValidPlateBatchesEveryHoleInRectangles(self):
        self.assertEqual(self.verdicts(self.pair_plate()), (True, True))
        self.assertEqual(self.interior_count(self.pair_plate()), (True, len(staggered_centres())))

    def testInteriorHoleInTheNotchFails(self):
        """Inside the outline's box, clear of every outline edge's box, outside the outline"""
        holes = [h for h, (x, y) in zip(self.pair_holes(), staggered_centres()) if not (90 < x < 150 and y > 110)]
        self.assertEqual(self.verdicts(self.notch_plate(holes)), (True, True))
        holes.append(circle_wire(120.0, self.pair_height - 20.0, 5.0))
        self.assertEqual(self.verdicts(self.notch_plate(holes)), (False, False))
        solid = self.notch_plate(holes).extrude(V(0, 0, 5))  # its bottom face reversed
        self.assertEqual(self.verdicts(solid), (False, False))

    def testHoleWhoseBoxHoldsTheOutlineFails(self):
        holes = self.pair_holes()
        holes.append(circle_wire(self.pair_width / 2, self.pair_height / 2, self.pair_width))
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))

    def testHoleTouchingTheOutlineReadsAsTheAnalyzer(self):
        r = 3.0
        for gap in (1e-8, 1e-6, -1e-8):
            holes = self.pair_holes()
            holes.append(circle_wire(self.pair_width / 2 + 1.0, r + gap, r))
            kernel, analyzer = self.verdicts(self.pair_plate(holes))
            self.assertEqual(kernel, analyzer, "gap %g" % gap)

    def testHolesNearASlantedSideKeepTheOutline(self):
        """Holes inside the slanted side's box are checked with the real outline, and valid"""
        holes = self.chamfer_holes()
        self.assertEqual(self.verdicts(self.chamfer_plate(holes)), (True, True))
        verdict, interior = self.interior_count(self.chamfer_plate(holes))
        self.assertTrue(verdict)
        self.assertGreater(interior, 0)
        self.assertLess(interior, len(holes))
        solid = self.chamfer_plate(holes).extrude(V(0, 0, 5))
        self.assertEqual(self.verdicts(solid), (True, True))

    def testInteriorHoleCrossingAHoleNearTheOutlineFails(self):
        """One of the two in a batch with the outline, the other in a rectangle batch"""
        holes = self.chamfer_holes()
        near = min(range(len(holes)), key=lambda k: holes[k].BoundBox.XMin + holes[k].BoundBox.YMin)
        c = holes[near].BoundBox.Center
        holes.append(circle_wire(c.x + 0.6 * STAGGER_PITCH, c.y + 0.3 * STAGGER_PITCH, 0.3 * STAGGER_PITCH))
        self.assertEqual(self.verdicts(self.chamfer_plate(holes)), (False, False))

    def testCrossingInteriorHolesFailInOneAndInTwoBatches(self):
        x, y = staggered_centres()[400]
        extra = circle_wire(x + 0.3 * STAGGER_PITCH, y, 0.3 * STAGGER_PITCH)
        holes = self.pair_holes()
        holes.insert(401, extra)  # in the crossed hole's batch, as the holes are given
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))
        holes = self.pair_holes()
        holes.append(extra)  # given last: batched by position, it may land in another batch
        self.assertEqual(self.verdicts(self.pair_plate(holes)), (False, False))
        solid = self.pair_plate(holes).extrude(V(0, 0, 5))
        self.assertEqual(self.verdicts(solid), (False, False))

    def testCrossingHolesAtEveryGapNearABatchEdgeFail(self):
        """One row of 320 holes: batched by position, consecutive holes share a batch except at
        its edges. A small hole crossing two neighbours, at each gap from the 20th to the 40th:
        some of them straddle two batches, where only the pairs find them"""
        pitch, r = 10.0, 3.0
        row = [circle_wire(pitch * (i + 1), 10.0, r) for i in range(320)]
        rect = subdivided_polygon([(0, 0), (pitch * 321, 0), (pitch * 321, 20), (0, 20)], 75)
        self.assertEqual(self.verdicts(Part.Face(Part.Plane(), [rect] + row)), (True, True))
        for gap in range(20, 41):
            cross = circle_wire(pitch * (gap + 1.5), 10.0, 0.5 * pitch - r + 0.5)
            face = Part.Face(Part.Plane(), [rect] + row + [cross])
            self.assertEqual(self.verdicts(face), (False, False), "gap %d" % gap)


    def shared_edge_face(self, outline, marked, squares_first=False):
        """ops#1303: 4 x 100 staggered holes of r 4.5 (col 3 row 5 left out), a hole of r 0.3 at
        (44, 80) whose box meets no other hole's, and in the gap two 3 mm square holes that share
        their middle edge (forward in one, reversed in the other), last in the face or first.
        With marked, the small hole's edge has SameParameter false (written in the BRep text)."""
        import re

        p = [V(41, 63.5, 0), V(44, 63.5, 0), V(47, 63.5, 0), V(47, 66.5, 0), V(44, 66.5, 0), V(41, 66.5, 0)]
        vx = [Part.Vertex(q) for q in p]

        def edge(i, j):
            return Part.Edge(vx[i], vx[j])

        mid = edge(1, 4)
        squares = [Part.Wire([edge(0, 1), mid, edge(4, 5), edge(5, 0)]).reversed(),
                   Part.Wire([edge(1, 2), edge(2, 3), edge(3, 4), mid.reversed()]).reversed()]
        holes = [circle_wire(20.0 + 8.0 * i, 10.0 + 10.0 * j + 5.0 * (i % 2), 4.5)
                 for i in range(4) for j in range(100) if (i, j) != (3, 5)]
        small = circle_wire(44.0, 80.0, 0.3)
        if marked:
            small.fixTolerance(2.5e-7, Part.Edge)
        holes = squares + holes + [small] if squares_first else holes + [small] + squares
        face = Part.Face(Part.Plane(), [outline] + holes)
        if not marked:
            return face
        text, count = re.subn(r"(Ed\s*\n\s*2\.5e-0?7) 1 1 0", r"\1 0 1 0", face.exportBrepToString())
        self.assertEqual(count, 1)
        shape = Part.Shape()
        shape.importBrepFromString(text)
        return shape.Faces[0]

    def testSharedEdgeHolesDoNotHideALaterHolesStatus(self):
        """ops#1303 (review F1): BRepCheck_Analyzer stops reading a face's edge statuses at an edge
        it met before, here the squares' shared edge. A batch that put the squares before a hole
        the face has before them would not read that hole's status: batches keep the face's
        order. With a one-edge outline no hole is interior (batches with the outline); with a
        rectangle every hole is (batches in rectangles)."""
        outlines = {
            "circle": lambda: Part.Wire([Part.makeCircle(600.0, V(32, 507.5, 0), V(0, 0, 1))]),
            "rectangle": lambda: Part.makePolygon(
                [V(0, 0, 0), V(70, 0, 0), V(70, 1030, 0), V(0, 1030, 0), V(0, 0, 0)]),
        }
        for name, outline in outlines.items():
            with self.subTest(outline=name):
                self.assertEqual(self.verdicts(self.shared_edge_face(outline(), False)), (True, True))
                # the marked hole before the squares in the face: read, invalid
                self.assertEqual(self.verdicts(self.shared_edge_face(outline(), True)), (False, False))
                solid = self.shared_edge_face(outline(), True).extrude(V(0, 0, 5))
                self.assertEqual(self.verdicts(solid), (False, False))
        # the squares first in the face: the analyzer does not read the marked hole's status
        # (valid); the check may read it in another part, which is the loud side
        self.assertTrue(self.verdicts(self.shared_edge_face(outlines["circle"](), True, True))[1])


class KernelCheckTest(PairPartsChecks, InteriorHoleChecks, unittest.TestCase):
    """Part.kernelCheck, the shape check of kernel safety (kernel-9, ops#640): BRepCheck_Analyzer's
    verdict, in time that grows with a face's holes and not with their square. OCCT 8.0.1 compares
    each two wires of a face: a plate with 3600 holes took about 25 s per face, and a Pocket of 25
    squares into it passed the 60 s limit, where Onshape builds such cuts in seconds. Designed
    faces with many holes, each wrong in one
    way the face check finds: the verdicts must be BRepCheck_Analyzer's. 18 x 18 = 324 holes, past the
    300 wires where the check goes by parts (batches of 30 holes, then pairs of batches)."""

    def verdicts(self, shape):
        """kernelCheck's and BRepCheck_Analyzer's (Shape.check: isValid uses kernelCheck now)"""
        try:
            shape.check()
            analyzer = True
        except ValueError:
            analyzer = False
        return Part.kernelCheck(shape), analyzer

    def testValidFaceWithManyHoles(self):
        face = holed_face(grid_holes(18))
        self.assertEqual(self.verdicts(face), (True, True))

    def testCrossingHolesFail(self):
        c = 100.0 / 18 / 2
        holes = grid_holes(18)
        holes.append(circle_wire(c + 1.5, c, 1.0))  # crosses the first hole, in another batch
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))
        holes = grid_holes(18)
        holes.insert(1, circle_wire(c + 1.5, c, 1.0))  # the same, in the first hole's batch
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testNestedHoleFails(self):
        c = 100.0 / 18 / 2
        holes = grid_holes(18, r=2.0)
        holes.append(circle_wire(c, c, 0.5))  # inside the first hole
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testHoleOutsideFails(self):
        holes = grid_holes(18)
        holes.append(circle_wire(150.0, 50.0, 1.0))
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testHoleTurnedTheWrongWayFails(self):
        holes = grid_holes(18)
        holes[200] = holes[200].reversed()
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testValidSolidWithManyHoles(self):
        solid = holed_face(grid_holes(18)).extrude(V(0, 0, 5))
        self.assertEqual(self.verdicts(solid), (True, True))
        self.assertEqual(self.verdicts(Part.makeCompound([solid])), (True, True))

    def testPlaneCurvesAreStoredOnACopyOnly(self):
        """ops#1303 (notes/boolean-040-speed-1303.md 2g): the check by parts reads a private copy of
        a planar face whose edges carry their curve on the plane, projected once; the face's own
        edges keep none"""
        face = holed_face(grid_holes(18))
        self.assertTrue(all(e.curveOnSurface(0) is None for e in face.Edges))
        Part.stepTimes(True)
        self.assertEqual(self.verdicts(face), (True, True))
        counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
        if os.environ.get("FREECAD_CH_CHECK_PCURVES", "") != "off":
            self.assertGreaterEqual(counts.get("check.planeCurvesStored", 0), 18 * 18)
        self.assertTrue(all(e.curveOnSurface(0) is None for e in face.Edges))

    def testPlaneCurveKeptWhereAVertexIsOffItsEnd(self):
        """ops#1303 2g: a hole lifted 0.7 of its tolerance off the plane keeps its curve projected
        at each read (a stored curve's end would be past half the vertex tolerance), and the
        verdict stays the analyzer's"""
        holes = grid_holes(18)
        tol = 1e-4
        odd = holes[100].copy()
        odd.translate(V(0, 0, 0.7 * tol))
        odd.fixTolerance(tol, Part.Edge)
        odd.fixTolerance(tol, Part.Vertex)
        holes[100] = odd
        face = holed_face(holes)
        Part.stepTimes(True)
        kernel, analyzer = self.verdicts(face)
        self.assertEqual(kernel, analyzer)
        counts = {k: v[1] for k, v in Part.stepTimes(True).items()}
        if os.environ.get("FREECAD_CH_CHECK_PCURVES", "") != "off":
            self.assertGreaterEqual(counts.get("check.planeCurvesKept", 0), 1)

    def testSolidWithAFaceTurnedFails(self):
        solid = holed_face(grid_holes(18)).extrude(V(0, 0, 5))
        faces = solid.Faces
        faces[0] = faces[0].reversed()
        broken = Part.Solid(Part.Shell(faces))
        self.assertEqual(self.verdicts(broken), (False, False))

    def testThousandsOfHolesInSeconds(self):
        """2500 holes: by parts a few seconds on the reference machine (2026-11), where
        BRepCheck_Analyzer took minutes"""
        solid = holed_face(grid_holes(50, r=0.5)).extrude(V(0, 0, 5))
        start = time.time()
        self.assertTrue(Part.kernelCheck(solid))
        self.assertLess(time.time() - start, 20.0)

    def testBullseyeFaceOfThousandsOfHolesInSeconds(self):
        """kernel-9 (a): the bull's-eye face maker (a sketch's faces) classified each circle against
        the face with every earlier hole, quadratic: 40 x 40 circles took 15.6 s, 60 x 60 63.5 s
        (a Pad of a 3600-circle sketch 89 s). Now against the outer wire and the holes near the
        point. One circle holds an island with a hole: two faces"""
        n = 40
        side = 10 * n + 10
        outer = Part.makePolygon(
            [V(0, 0, 0), V(side, 0, 0), V(side, side, 0), V(0, side, 0), V(0, 0, 0)]
        )
        circles = [
            Part.Wire(Part.makeCircle(4, V(10 + 10 * i, 10 + 10 * j, 0)))
            for i in range(n)
            for j in range(n)
        ]
        island = [Part.Wire(Part.makeCircle(r, V(10, 10, 0))) for r in (2, 1)]
        start = time.time()
        faces = Part.makeFace([outer] + circles + island, "Part::FaceMakerBullseye")
        elapsed = time.time() - start
        self.assertEqual(len(faces.Faces), 2)
        self.assertEqual(sorted(len(f.Wires) for f in faces.Faces), [2, 1 + n * n])
        area = side**2 - n * n * math.pi * 16 + math.pi * (4 - 1)
        self.assertAlmostEqual(faces.Area, area, delta=1e-9 * area)
        self.assertTrue(faces.isValid())
        self.assertLess(elapsed, 5.0)

    @staticmethod
    def squareHoledPlate(n):
        """A plate with n x n square through-holes: 4 n n + 4 edges on its top and bottom faces"""
        squares = [
            Part.makePolygon(
                [V(5 * i + 1, 5 * j + 1, 0), V(5 * i + 2, 5 * j + 1, 0), V(5 * i + 2, 5 * j + 2, 0),
                 V(5 * i + 1, 5 * j + 2, 0), V(5 * i + 1, 5 * j + 1, 0)]
            )
            for i in range(n)
            for j in range(n)
        ]
        side = 5.0 * n
        outer = Part.makePolygon([V(0, 0, 0), V(side, 0, 0), V(side, side, 0), V(0, side, 0), V(0, 0, 0)])
        return Part.makeFace([outer] + squares, "Part::FaceMakerBullseye").extrude(V(0, 0, 5))

    def testShellOrientationOfThousandsOfHolesInSeconds(self):
        """perf profile 3 (ops#640): OCCT's shell orientation check finds each edge again in its
        other face by going through that face's edges, the square of the plate face's 14 400 edges
        for 60 x 60 square holes. The fast check takes the same verdict in linear time"""
        if os.environ.get("FREECAD_CH_FAST_ORIENTATION") or os.environ.get("FREECAD_CH_NARROW_CHECK"):
            self.skipTest("a check's switch is set: it times or tests the default checks")
        solid = self.squareHoledPlate(60)
        start = time.time()
        self.assertTrue(Part.kernelCheck(solid))
        self.assertLess(time.time() - start, 20.0)

    def testShellWithAHoleSideTurnedFails(self):
        """A hole's side face turned the wrong way (18 x 18 holes, the faces checked by parts): the
        fast orientation check leaves it to OCCT's, which fails it"""
        faces = self.squareHoledPlate(18).Faces
        side = [k for k, f in enumerate(faces) if len(f.Wires) == 1 and f.Area < 6][0]
        faces[side] = faces[side].reversed()
        broken = Part.Solid(Part.Shell(faces))
        self.assertEqual(self.verdicts(broken), (False, False))

    def plateWithAnInternalEdge(self, n):
        """squareHoledPlate(n)'s faces, its top face holding an internal edge near its outer
        edge, as a cut's section edge is held before the refine"""
        faces = list(self.squareHoledPlate(n).Faces)
        top = [k for k, f in enumerate(faces) if len(f.Wires) > 1 and f.CenterOfMass.z > 4.9][0]
        # the edge internal in a forward wire, as a section edge is held (an internal wire is a
        # bad orientation to BRepCheck_Face)
        edge = Part.LineSegment(V(1, 0.5, 5), V(2, 0.5, 5)).toShape()
        edge.Orientation = "Internal"
        wire = Part.Wire([edge])
        # made again on the same wires (its neighbours share their edges), with the edge added
        face = Part.Face(faces[top].Surface, faces[top].Wires)
        face.addWire(wire)
        if faces[top].Orientation != face.Orientation:
            face = face.reversed()
        faces[top] = face
        self.assertEqual(len(face.Wires), n * n + 2)
        self.assertTrue(any(e.Orientation == "Internal" for w in face.Wires for e in w.Edges))
        self.assertTrue(face.isValid())
        return faces

    def testShellWithAnInternalEdgeInSeconds(self):
        """ops#1564: an internal edge use, which OCCT's orientation check leaves out, is left out
        by the fast check too, so a valid shell holding one isn't sent to OCCT's slow check"""
        if os.environ.get("FREECAD_CH_FAST_ORIENTATION") or os.environ.get("FREECAD_CH_NARROW_CHECK"):
            self.skipTest("a check's switch is set: it times or tests the default checks")
        solid = Part.Solid(Part.Shell(self.plateWithAnInternalEdge(60)))
        start = time.time()
        self.assertTrue(Part.kernelCheck(solid))
        self.assertLess(time.time() - start, 20.0)
        small = Part.Solid(Part.Shell(self.plateWithAnInternalEdge(3)))
        self.assertEqual(self.verdicts(small), (True, True))

    def testShellWithAFaceUsingAnEdgeInternallyTooAsOcct(self):
        """A face that holds one of its own bounding edges a second time, internal: OCCT takes the
        face's first use of it, so the fast check leaves the shell to OCCT, sound or turned"""
        faces = list(self.squareHoledPlate(3).Faces)
        top = [k for k, f in enumerate(faces) if len(f.Wires) > 1 and f.CenterOfMass.z > 4.9][0]
        edge = faces[top].OuterWire.Edges[0]
        edge.Orientation = "Internal"
        face = Part.Face(faces[top].Surface, faces[top].Wires)
        face.addWire(Part.Wire([edge]))
        if faces[top].Orientation != face.Orientation:
            face = face.reversed()
        faces[top] = face
        uses = [e.Orientation for w in face.Wires for e in w.Edges if e.isSame(edge)]
        self.assertEqual(len(uses), 2)
        self.assertEqual(uses.count("Internal"), 1)
        kernel, analyzer = self.verdicts(Part.Solid(Part.Shell(faces)))
        self.assertEqual(kernel, analyzer)
        side = [k for k, f in enumerate(faces) if len(f.Wires) == 1 and f.Area < 6][0]
        faces[side] = faces[side].reversed()
        self.assertEqual(self.verdicts(Part.Solid(Part.Shell(faces))), (False, False))

    def testShellWithAnInternalEdgeAndASideTurnedFails(self):
        """The same with a hole's side face turned the wrong way: still failed"""
        faces = self.plateWithAnInternalEdge(3)
        side = [k for k, f in enumerate(faces) if len(f.Wires) == 1 and f.Area < 6][0]
        faces[side] = faces[side].reversed()
        self.assertEqual(self.verdicts(Part.Solid(Part.Shell(faces))), (False, False))


def analyzer_valid(shape):
    try:
        shape.check()
        return True
    except ValueError:
        return False


def rebuilt(faces, index, shift=0.0):
    """Face index of a box's faces (all of them, as the box has them) made again on its own edges, a face of its own: on its plane,
    or on the plane moved by shift along its normal (every edge then lies off the surface, a face
    BRepCheck_Analyzer fails with its shell still closed and oriented). Of the ways to make it, the
    one that keeps the box valid on the plane itself"""
    face = faces[index]
    surface = face.Surface
    makers = [
        lambda p: Part.Face(p, [face.OuterWire.reversed()]).reversed(),
        lambda p: Part.Face(p, [face.OuterWire]),
    ]
    for make in makers:
        trial = list(faces)
        trial[index] = make(Part.Plane(surface.Position, surface.Axis))
        if analyzer_valid(Part.Solid(Part.Shell(trial))):
            return make(Part.Plane(surface.Position + surface.Axis * shift, surface.Axis))
    raise RuntimeError("no valid rebuild of face %d" % index)


class NarrowCheckTest(unittest.TestCase):
    """Part.kernelCheckChanged, a fillet's or chamfer's check of what its maker built (perf
    profile 3, ruling c753, ops#640): the faces the result doesn't share with the maker's input and
    every face with a vertex of one of them, as kernelCheck checks faces; its shells and solids
    whole. A box whose bottom (Face5) is made again on the same edges stands for the result, the box
    before for the input"""

    def verdicts(self, shape, base):
        """kernelCheckChanged's, and BRepCheck_Analyzer's of the whole"""
        return Part.kernelCheckChanged(shape, base), analyzer_valid(shape)

    def result(self, bad=None):
        """The input box (face bad made invalid, off its plane) and the result, the same with its
        bottom made again"""
        box = list(Part.makeBox(10, 10, 10).Faces)
        faces = list(box)
        if bad is not None:
            faces[bad] = rebuilt(box, bad, 0.5)
        changed = list(faces)
        changed[4] = rebuilt(box, 4)
        base = Part.Solid(Part.Shell(faces))
        result = Part.Solid(Part.Shell(changed))
        self.assertEqual(sum(1 for f in result.Faces if any(f.isEqual(b) for b in base.Faces)), 5)
        return result, base

    def testValidResultPasses(self):
        self.assertEqual(self.verdicts(*self.result()), (True, True))

    def testInvalidNeighbourIsCaught(self):
        """An invalid face next to the changed one (it shares an edge): checked, and failed"""
        self.assertEqual(self.verdicts(*self.result(bad=0)), (False, False))

    def testInvalidChangedFaceIsCaught(self):
        faces = list(Part.makeBox(10, 10, 10).Faces)
        changed = list(faces)
        changed[4] = rebuilt(faces, 4, 0.5)
        base = Part.Solid(Part.Shell(faces))
        self.assertEqual(self.verdicts(Part.Solid(Part.Shell(changed)), base), (False, False))

    def testShellsAndSolidsAreCheckedWhole(self):
        """Nothing changed: no face is checked again, the shell and the solid are"""
        if os.environ.get("FREECAD_CH_FAST_ORIENTATION") or os.environ.get("FREECAD_CH_NARROW_CHECK"):
            self.skipTest("a check's switch is set: it times or tests the default checks")
        result, base = self.result(bad=5)
        self.assertTrue(Part.kernelCheckChanged(base, base))
        faces = list(Part.makeBox(10, 10, 10).Faces)
        faces[2] = faces[2].reversed()  # nothing changed, but the shell's orientation fails
        turned = Part.Solid(Part.Shell(faces))
        self.assertFalse(Part.kernelCheckChanged(turned, turned))

    def testInvalidFaceApartIsNotCheckedAgain(self):
        """The ruling's rule: the top, opposite the changed bottom and sharing no vertex with it, is
        the input's own face, not checked again (the feature's whole check, checkDressUp, still
        reads it)"""
        if os.environ.get("FREECAD_CH_FAST_ORIENTATION") or os.environ.get("FREECAD_CH_NARROW_CHECK"):
            self.skipTest("a check's switch is set: it times or tests the default checks")
        self.assertEqual(self.verdicts(*self.result(bad=5)), (True, False))

    def testFacesCheckedLeavesTheShellAndTheSolid(self):
        """With facesChecked, for a shape whose whole check has just passed (ops#1303): no face is
        read again, not even the invalid changed one here; a shell with a face turned round, and
        one that is not closed, still fail"""
        if os.environ.get("FREECAD_CH_FAST_ORIENTATION") or os.environ.get("FREECAD_CH_NARROW_CHECK"):
            self.skipTest("a check's switch is set: it times or tests the default checks")
        faces = list(Part.makeBox(10, 10, 10).Faces)
        base = Part.Solid(Part.Shell(faces))
        changed = list(faces)
        changed[4] = rebuilt(faces, 4, 0.5)
        result = Part.Solid(Part.Shell(changed))
        self.assertFalse(Part.kernelCheckChanged(result, base))
        self.assertTrue(Part.kernelCheckChanged(result, base, True))
        turned = list(faces)
        turned[2] = turned[2].reversed()
        self.assertFalse(Part.kernelCheckChanged(Part.Solid(Part.Shell(turned)), base, True))
        opened = Part.Solid(Part.Shell(faces[:5]))
        self.assertFalse(Part.kernelCheckChanged(opened, base))
        self.assertFalse(Part.kernelCheckChanged(opened, base, True))

    def testWithoutBaseTheWholeIsChecked(self):
        result, _ = self.result(bad=5)
        self.assertEqual(self.verdicts(result, Part.Shape()), (False, False))

    def testFilletOnAPlateWithThousandsOfHolesInSeconds(self):
        """A fillet on a corner of a plate with 40 x 40 square holes (6400 edges on its top and
        bottom faces), checked in seconds. Every face here: the fillet's maker runs on a copy of
        the plate (ops#345), so the result shares no face with it"""
        if os.environ.get("FREECAD_CH_FAST_ORIENTATION") or os.environ.get("FREECAD_CH_NARROW_CHECK"):
            self.skipTest("a check's switch is set: it times or tests the default checks")
        n = 40
        squares = [
            Part.makePolygon(
                [V(5 * i + 1, 5 * j + 1, 0), V(5 * i + 2, 5 * j + 1, 0), V(5 * i + 2, 5 * j + 2, 0),
                 V(5 * i + 1, 5 * j + 2, 0), V(5 * i + 1, 5 * j + 1, 0)]
            )
            for i in range(n)
            for j in range(n)
        ]
        side = 5.0 * n
        outer = Part.makePolygon([V(0, 0, 0), V(side, 0, 0), V(side, side, 0), V(0, side, 0), V(0, 0, 0)])
        plate = Part.makeFace([outer] + squares, "Part::FaceMakerBullseye").extrude(V(0, 0, 5))
        corner = [
            e for e in plate.Edges
            if e.BoundBox.XMax < 1e-9 and e.BoundBox.YMax < 1e-9 and e.BoundBox.ZLength > 4
        ][0]
        filleted = plate.makeFillet(1.0, [corner])
        start = time.time()
        self.assertTrue(Part.kernelCheckChanged(filleted, plate))
        self.assertLess(time.time() - start, 10.0)
        self.assertTrue(Part.kernelCheck(filleted))


def outline_points(cx, cy, r, segments):
    """A closed gear-like outline of straight segments, counter-clockwise"""
    points = []
    for m in range(segments):
        a = 2 * math.pi * m / segments
        rr = r * (1.0 if m % 2 else 0.8)
        points.append(V(cx + rr * math.cos(a), cy + rr * math.sin(a), 0))
    return points


def outline_wire(cx, cy, r, segments=120, points=None):
    """The outline as a hole's wire (clockwise)"""
    points = points or outline_points(cx, cy, r, segments)
    return Part.makePolygon(points + [points[0]]).reversed()


def logo_holes(n, side=100.0, segments=120):
    """n x n outlines of `segments` straight edges each"""
    step = side / n
    return [
        outline_wire(step * (i + 0.5), step * (j + 0.5), 0.4 * step, segments)
        for i in range(n)
        for j in range(n)
    ]


class KernelCheckByEdgesTest(unittest.TestCase):
    """Part.kernelCheck of a face with many edges in few wires (ops#796): a logo's outlines, a few
    dozen closed polylines of about a hundred segments each, cut into one side of a part.
    BRepCheck_Analyzer checks each vertex and each edge of a face "in the face", and each such
    check first walks the whole face to find its shape: edges squared. On the designed logo (two
    Pockets of 30 outlines x 120 segments, and their pattern) the check was most of 26 s, 64 s and
    126 s. From 200 edges on a face is checked edge by edge, each on a copy of the face with that
    edge alone; the wires' checks and the face's own are OCCT's on the whole face. Designed faces
    of 4 outlines x 120 segments (484 edges, 5 wires: under the 300 wires of the check by parts),
    each wrong in one way: the verdicts must be BRepCheck_Analyzer's."""

    def verdicts(self, shape):
        """kernelCheck's and BRepCheck_Analyzer's (Shape.check)"""
        try:
            shape.check()
            analyzer = True
        except ValueError:
            analyzer = False
        return Part.kernelCheck(shape), analyzer

    def testValidFace(self):
        face = holed_face(logo_holes(2))
        self.assertEqual(len(face.Edges), 484)
        self.assertEqual(self.verdicts(face), (True, True))

    def testValidSolid(self):
        solid = holed_face(logo_holes(2)).extrude(V(0, 0, 5))
        self.assertEqual(self.verdicts(solid), (True, True))
        self.assertEqual(self.verdicts(Part.makeCompound([solid])), (True, True))

    def testCrossingOutlinesFail(self):
        holes = logo_holes(2)
        holes.append(outline_wire(50.0, 25.0, 12.0))  # across the first two
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testNestedOutlineFails(self):
        holes = logo_holes(2)
        holes.append(outline_wire(25.0, 25.0, 5.0))  # inside the first
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testOutlineOutsideFails(self):
        holes = logo_holes(2)
        holes.append(outline_wire(150.0, 50.0, 10.0))
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testOutlineTurnedTheWrongWayFails(self):
        holes = logo_holes(2)
        holes[3] = holes[3].reversed()
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testOutlineCrossingItselfFails(self):
        holes = logo_holes(2)
        points = outline_points(25.0, 25.0, 20.0, 120)
        points[10], points[40] = points[40], points[10]  # two corners exchanged: a bow tie
        holes[0] = outline_wire(0, 0, 0, points=points)
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testOpenOutlineFails(self):
        holes = logo_holes(2)
        points = outline_points(25.0, 25.0, 20.0, 120)
        holes[0] = Part.makePolygon(points).reversed()  # the last segment is missing
        self.assertEqual(self.verdicts(holed_face(holes)), (False, False))

    def testVertexOffItsEdgeFails(self):
        """A corner moved off its two segments: the vertex's check in its edges"""
        face = holed_face(logo_holes(2))
        moved = face.copy()
        vertex = moved.Wires[1].Vertexes[7]
        moved = moved.replaceShape([(vertex, Part.Vertex(vertex.Point + V(0.5, 0.3, 0)))])
        self.assertEqual(self.verdicts(moved), (False, False))

    def testSolidWithAFaceTurnedFails(self):
        solid = holed_face(logo_holes(2)).extrude(V(0, 0, 5))
        faces = solid.Faces
        faces[0] = faces[0].reversed()
        self.assertEqual(self.verdicts(Part.Solid(Part.Shell(faces))), (False, False))

    def testThousandsOfSegmentsInSeconds(self):
        """36 outlines x 120 segments on one face, as a solid: under a second by edges on the
        reference machine (2026-11), where BRepCheck_Analyzer took about 10 s. CPU time: a loaded
        machine must not fail it"""
        solid = holed_face(logo_holes(6)).extrude(V(0, 0, 5))
        start = time.process_time()
        self.assertTrue(Part.kernelCheck(solid))
        self.assertLess(time.process_time() - start, 6.0)


if __name__ == "__main__":
    unittest.main()
