# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH: the dress-up contract on every route, step 9 (ops#1303,
# notes/fillet-contract-design.md section 15). Designed geometry only: each expected change in
# volume is a closed form of the round of radius r, A = r^2 (1 - pi/4) per unit length.

import json
import math
import os
import shutil
import subprocess
import tempfile
import unittest

import FreeCAD
import Part

from PartDesignTests.Scenarios import models

App = FreeCAD
V = App.Vector
A1 = 1 - math.pi / 4  # the round's section, r 1


def boxEdges(shape, test):
    return ["Edge%d" % (i + 1) for i, e in enumerate(shape.Edges) if test(e.BoundBox)]


class TestFilletContractRoutes(unittest.TestCase):
    """Must pass with the contract on (the default): the verdict finds nothing on rounds whose
    change in volume is the closed form."""

    def setUp(self):
        self.doc = models.newDocument("PartDesignTestFilletContractRoutes")
        self.body = models.body(self.doc)
        box = self.doc.addObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 10
        self.body.addObject(box)
        self.doc.recompute()
        self.box = box

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def fillet(self, edges, radius=1.0):
        fillet = self.body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (self.box, edges)
        fillet.Radius = radius
        self.doc.recompute()
        self.assertTrue(fillet.isValid(), fillet.getStatusString())
        self.assertTrue(fillet.Shape.isValid())
        return fillet

    def testOneEdge(self):
        top = lambda b: b.ZMin > 9.999 and b.YMin > 9.999  # noqa: E731
        fillet = self.fillet(boxEdges(self.box.Shape, top))
        self.assertAlmostEqual(fillet.Shape.Volume, 1000 - A1 * 10, delta=1e-4)

    def testTopLoop(self):
        top = lambda b: b.ZMin > 9.999  # noqa: E731
        edges = boxEdges(self.box.Shape, top)
        self.assertEqual(len(edges), 4)
        fillet = self.fillet(edges)
        # four rounds of 10, less what two rounds meeting at each corner remove twice
        removed = 40 * A1 - 4 * 2 * (5 / 6 - math.pi / 4)
        self.assertAlmostEqual(fillet.Shape.Volume, 1000 - removed, delta=1e-4)

    def testThreeEdgesAtAVertex(self):
        corner = lambda b: (  # noqa: E731
            (b.XMax > 9.999 and b.YMax > 9.999 and b.ZMin < 1e-3 and b.ZMax > 9.999)
            or (b.XMin > 9.999 and b.ZMin > 9.999)
            or (b.YMin > 9.999 and b.ZMin > 9.999)
        )
        edges = boxEdges(self.box.Shape, corner)
        self.assertEqual(len(edges), 3)
        fillet = self.fillet(edges)
        removed = 3 * A1 * 10 - (2 - 7 * math.pi / 12)
        self.assertAlmostEqual(fillet.Shape.Volume, 1000 - removed, delta=1e-4)


CHILD = r'''
import json, math, os, sys
import FreeCAD as App
import Part
from PartDesignTests.Scenarios import models
V = App.Vector
out = os.environ["FC_OUT"]
rows = {}
try:
    doc = models.newDocument("ContractChild")
    body = models.body(doc)
    # GB13's slot (TestFilletPropagation) on a 40 x 20 x 10 block: the slot's top line rounded
    # with propagation off runs out through the round ends (ops#655), a run-out cut after the
    # block's bottom front edge is rounded by OCCT (the verdict), then the run-out's own verdict
    block = [
        Part.LineSegment(V(-20, -10, 0), V(20, -10, 0)),
        Part.LineSegment(V(20, -10, 0), V(20, 10, 0)),
        Part.LineSegment(V(20, 10, 0), V(-20, 10, 0)),
        Part.LineSegment(V(-20, 10, 0), V(-20, -10, 0)),
    ]
    base = models.pad(body, models.sketch(doc, "Block", block, body, z=-10), 10, "Block")
    slot = [
        Part.LineSegment(V(-10, 5, 0), V(10, 5, 0)),
        Part.ArcOfCircle(Part.Circle(V(10, 0, 0), V(0, 0, 1), 5), -math.pi / 2, math.pi / 2),
        Part.LineSegment(V(10, -5, 0), V(-10, -5, 0)),
        Part.ArcOfCircle(Part.Circle(V(-10, 0, 0), V(0, 0, 1), 5), math.pi / 2, 3 * math.pi / 2),
    ]
    pad = models.pad(body, models.sketch(doc, "Slot", slot, body), 10)
    doc.recompute()
    def line(e, z, y):
        b = e.BoundBox
        return (isinstance(e.Curve, Part.Line) and abs(b.ZMin - z) < 1e-6 and abs(b.ZMax - z) < 1e-6
                and abs(b.YMin - y) < 1e-6 and abs(b.YMax - y) < 1e-6)
    names = ["Edge%d" % (i + 1) for i, e in enumerate(pad.Shape.Edges)
             if line(e, 10, 5) or line(e, -10, -10)]
    rows["names"] = len(names)
    fillet = body.newObject("PartDesign::Fillet", "RunOut")
    fillet.Base = (pad, names)
    fillet.Radius = 2
    fillet.TangentPropagation = False
    doc.recompute()
    rows["runout"] = [fillet.isValid(), fillet.Shape.Volume, len(fillet.Shape.Faces)]
except Exception as e:
    rows["error"] = repr(e)
with open(out, "w") as fh:
    json.dump(rows, fh)
'''


STALE = r'''
import json, math, os
import FreeCAD as App
import Part
from PartDesignTests.Scenarios import models
V = App.Vector
out = os.environ["FC_OUT"]
rows = {}
try:
    doc = models.newDocument("ContractStale")
    # first an ordinary fillet (its verdict keeps a context), then GB13's slot alone: every
    # picked edge runs out, no OCCT fillet, so no verdict of its own and none of the first's
    first = models.body(doc)
    box = first.newObject("PartDesign::AdditiveBox", "Box")
    box.Length = box.Width = box.Height = 10
    doc.recompute()
    edge = models.edgesWhere(box.Shape, lambda c: abs(c.z - 10) < 1e-6 and abs(c.y) < 1e-6)
    plain = first.newObject("PartDesign::Fillet", "Plain")
    plain.Base = (box, ["Edge%d" % edge[0]])
    plain.Radius = 1
    doc.recompute()
    second = doc.addObject("PartDesign::Body", "Body001")
    slot = [
        Part.LineSegment(V(-10, 5, 0), V(10, 5, 0)),
        Part.ArcOfCircle(Part.Circle(V(10, 0, 0), V(0, 0, 1), 5), -math.pi / 2, math.pi / 2),
        Part.LineSegment(V(10, -5, 0), V(-10, -5, 0)),
        Part.ArcOfCircle(Part.Circle(V(-10, 0, 0), V(0, 0, 1), 5), math.pi / 2, 3 * math.pi / 2),
    ]
    pad = models.pad(second, models.sketch(doc, "Slot", slot, second), 10)
    doc.recompute()
    names = ["Edge%d" % (i + 1) for i, e in enumerate(pad.Shape.Edges)
             if isinstance(e.Curve, Part.Line) and abs(e.BoundBox.ZMin - 10) < 1e-6
             and abs(e.BoundBox.ZMax - 10) < 1e-6 and abs(e.BoundBox.YMin - 5) < 1e-6]
    runout = second.newObject("PartDesign::Fillet", "RunOut")
    runout.Base = (pad, names)
    runout.Radius = 2
    runout.TangentPropagation = False
    doc.recompute()
    rows["plain"] = [plain.isValid(), plain.Shape.Volume]
    rows["runout"] = [runout.isValid(), runout.Shape.Volume]
except Exception as e:
    rows["error"] = repr(e)
with open(out, "w") as fh:
    json.dump(rows, fh)
'''

# GB13's run-out slot (V 2765.061, TestFilletPropagation) on the block (8000), less the
# block edge's round: 40 long, r 2, so 40 * 4 * (1 - pi/4)
VOLUME = 2765.061 + 8000 - 160 * (1 - math.pi / 4)


class TestFilletContractReport(unittest.TestCase):
    """The report file names each route's verdict once: the feature's, then the run-out's
    (step 9), and the run-out's is judged on its rounds only (its dV is not the round's)."""

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="contract-routes-")
        self.addCleanup(shutil.rmtree, self.work, True)

    def child(self, env, code=CHILD):
        from PartDesignTests.TestNamingDump import _freecadCmd

        script = os.path.join(self.work, "child.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(code)
        out = os.path.join(self.work, "out.json")
        report = os.path.join(self.work, "contract.tsv")
        full = dict(os.environ)
        for key in list(full):
            if key.startswith("FREECAD_CH_FILLET_CONTRACT"):
                full.pop(key)
        full.update(env)
        full["FREECAD_CH_FILLET_CONTRACT"] = report
        full["FC_OUT"] = out
        run = subprocess.run(
            [_freecadCmd(), script],
            env=full,
            cwd=self.work,
            timeout=600,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log = run.stdout.decode("utf-8", "replace")
        self.assertTrue(os.path.isfile(out), log)
        with open(out, encoding="utf-8") as fh:
            rows = json.load(fh)
        self.assertNotIn("error", rows, log)
        verdicts = []
        if os.path.isfile(report):
            with open(report, encoding="utf-8") as fh:
                for line in fh:
                    cells = line.rstrip("\n").split("\t")
                    if len(cells) > 7 and cells[2].startswith("verdict"):
                        verdicts.append((cells[2], cells[7]))
        return rows, verdicts

    def testRunOutWritesItsOwnVerdict(self):
        rows, verdicts = self.child({})
        valid, volume, _faces = rows["runout"]
        self.assertEqual(rows["names"], 2)
        self.assertTrue(valid)
        self.assertAlmostEqual(volume, VOLUME, delta=0.002)
        self.assertEqual([v[0] for v in verdicts], ["verdict", "verdict-runout"], verdicts)
        self.assertEqual(verdicts[1][1], "-", verdicts)

    def testRunOutPassesWithEveryVerdictEnforced(self):
        rows, verdicts = self.child({"FREECAD_CH_FILLET_CONTRACT_ENFORCE": "all"})
        self.assertTrue(rows["runout"][0], verdicts)
        self.assertAlmostEqual(rows["runout"][1], VOLUME, delta=0.002)

    def testNoEarlierFeaturesContextIsJudged(self):
        rows, verdicts = self.child({"FREECAD_CH_FILLET_CONTRACT_ENFORCE": "all"}, STALE)
        self.assertTrue(rows["plain"][0], verdicts)
        self.assertAlmostEqual(rows["plain"][1], 1000 - 10 * (1 - math.pi / 4), delta=1e-4)
        self.assertTrue(rows["runout"][0], verdicts)
        self.assertAlmostEqual(rows["runout"][1], 2765.061, delta=0.002)
        self.assertEqual([v[0] for v in verdicts], ["verdict"], verdicts)


# ops#1303 step 9 PR 2: every caller of a constant-radius fillet enforces the contract. A box
# edge r 1 (V = 1000 - 10 A1) through the Python API, Part::Fillet and PartDesign Fillet, and the
# same edge at radii (1, 2) through the first two, whose verdict is never judged (variable radius)
ENFORCED = r"""
import json, math, os
import FreeCAD as App
import Part
from PartDesignTests.Scenarios import models
out = os.environ["FC_OUT"]
rows = {}
def run(key, build):
    try:
        rows[key] = build()
    except Exception as e:
        rows[key] = ["raised", type(e).__name__, str(e)]
try:
    doc = App.newDocument("ContractEnforced")
    solid = Part.makeBox(10, 10, 10)
    top = [e for e in solid.Edges if e.BoundBox.ZMin > 9.999 and e.BoundBox.YMax < 1e-3]
    index = [i + 1 for i, e in enumerate(solid.Edges) if e.isSame(top[0])][0]
    run("api", lambda: ["ok", solid.makeFillet(1, top).Volume])
    run("api12", lambda: ["ok", solid.makeFillet(1, 2, top).Volume])
    feature = doc.addObject("Part::Box", "Box")
    doc.recompute()
    def partFillet(name, r1, r2):
        f = doc.addObject("Part::Fillet", name)
        f.Base = feature
        f.Edges = [(index, r1, r2)]
        doc.recompute()
        return [f.isValid(), f.Shape.Volume if f.isValid() else f.getStatusString()]
    run("part", lambda: partFillet("Fillet", 1.0, 1.0))
    run("part12", lambda: partFillet("Fillet12", 1.0, 2.0))
    body = models.body(doc)
    box = body.newObject("PartDesign::AdditiveBox", "PDBox")
    box.Length = box.Width = box.Height = 10
    doc.recompute()
    edges = ["Edge%d" % (i + 1) for i, e in enumerate(box.Shape.Edges)
             if e.BoundBox.ZMin > 9.999 and e.BoundBox.YMax < 1e-3]
    def pdFillet():
        f = body.newObject("PartDesign::Fillet", "PDFillet")
        f.Base = (box, edges)
        f.Radius = 1
        doc.recompute()
        return [f.isValid(), f.Shape.Volume if f.isValid() else f.getStatusString()]
    run("pd", pdFillet)
except Exception as e:
    rows["error"] = repr(e)
with open(out, "w") as fh:
    json.dump(rows, fh)
"""

ROUND = 1000 - 10 * A1


class TestFilletContractEnforced(unittest.TestCase):
    """PR 2: Part::Fillet and PartDesign Fillet refuse a result the verdict reads as off the round
    (FREECAD_CH_FILLET_CONTRACT_SCALE 1.05: the verdict judges r 1.05 on a round of r 1, a twin 5 %
    off), and both pass the round itself. The Python API is not judged yet: the measure misreads
    some designed rounds (ops#1303, the API's enforcement follows their fix)"""

    setUp = TestFilletContractReport.setUp
    child = TestFilletContractReport.child

    def testEveryCallerPassesTheRound(self):
        rows, verdicts = self.child({}, ENFORCED)
        self.assertEqual(rows["api"][0], "ok", rows)
        self.assertAlmostEqual(rows["api"][1], ROUND, delta=1e-4)
        self.assertTrue(rows["part"][0], rows)
        self.assertAlmostEqual(rows["part"][1], ROUND, delta=1e-4)
        self.assertTrue(rows["pd"][0], rows)
        self.assertAlmostEqual(rows["pd"][1], ROUND, delta=1e-4)
        # one verdict per constant-radius feature (the API writes none), none unmet
        self.assertEqual([v[0] for v in verdicts], ["verdict"] * 2, verdicts)
        self.assertEqual({v[1] for v in verdicts}, {"-"}, verdicts)

    def testEveryCallerRefusesATwinOffTheRound(self):
        rows, verdicts = self.child({"FREECAD_CH_FILLET_CONTRACT_SCALE": "1.05"}, ENFORCED)
        # the API returns the round it built, unjudged
        self.assertEqual(rows["api"][0], "ok", rows)
        self.assertAlmostEqual(rows["api"][1], ROUND, delta=1e-4)
        self.assertFalse(rows["part"][0], rows)
        self.assertIn("dress-up contract", rows["part"][1])
        self.assertFalse(rows["pd"][0], rows)
        self.assertIn("dress-up contract", rows["pd"][1])

    def testVariableRadiusIsNeverJudged(self):
        # radii (1, 2) leave no context, so the twin's scale changes nothing (skeptic 15.9 2)
        plain, _ = self.child({}, ENFORCED)
        twin, _ = self.child({"FREECAD_CH_FILLET_CONTRACT_SCALE": "1.05"}, ENFORCED)
        self.assertEqual(plain["api12"][0], "ok", plain)
        self.assertEqual(twin["api12"], plain["api12"])
        self.assertTrue(plain["part12"][0], plain)
        self.assertEqual(twin["part12"], plain["part12"])



# ops#1303 B class 3 (notes/fillet-contract-design.md 15.15): an older rim's continuation round a
# mitre corner. MitreRunOnAngleTest's spindle range (rim q 1.5, the corner a revolution of the
# rim's section) through Part::Fillet, and N3: a ridge between two grooves of radius q, rounded
# at r = q along the ridge, whose round has the grooves' radius but is no continuation of them
OLDER = r"""
import json, math, os
import FreeCAD as App
import Part
from parttests.FilletFallbackTest import MitreRunOnAngleTest
V = App.Vector
out = os.environ["FC_OUT"]
rows = {}
def partFillet(doc, name, shape, edges, r):
    base = doc.addObject("Part::Feature", name + "Base")
    base.Shape = shape
    f = doc.addObject("Part::Fillet", name)
    f.Base = base
    f.Edges = [(i + 1, r, r) for i, e in enumerate(shape.Edges) if any(e.isSame(x) for x in edges)]
    doc.recompute()
    return [f.isValid(), f.Shape.Volume if f.isValid() else f.getStatusString()]
try:
    doc = App.newDocument("ContractOlder")
    m = MitreRunOnAngleTest("testSpindleRange")
    for n, r in ((4, 1.8), (6, 1.55)):
        base = m.rimmed(m.prism(m.polygon(n)))
        rows["spindle%d" % n] = partFillet(doc, "Spindle%d" % n, base, m.chain(base), r)
    q, d, top = 3.0, 1.5, 10.0
    block = Part.makeBox(16, top, 10, V(-8, 0, 0))
    for x in (-d, d):
        block = block.cut(Part.makeCylinder(q, 12, V(x, top, -1), V(0, 0, 1)))
    ridge = [e for e in block.Edges if e.Curve.TypeId == "Part::GeomLine"
             and abs(e.BoundBox.XMin) < 1e-7 and abs(e.BoundBox.XMax) < 1e-7]
    rows["ridgeEdges"] = len(ridge)
    rows["ridge"] = partFillet(doc, "Ridge", block, ridge, q)
except Exception as e:
    rows["error"] = repr(e)
with open(out, "w") as fh:
    json.dump(rows, fh)
"""


class TestFilletContractOlderBlend(unittest.TestCase):
    """15.15: the spindle corner is the rim's continuation (not judged at r), and the exemption
    holds only where the round's rails are sections of the older blends"""

    setUp = TestFilletContractReport.setUp
    child = TestFilletContractReport.child

    def testSpindleCornerPasses(self):
        rows, verdicts = self.child({}, OLDER)
        self.assertTrue(rows["spindle4"][0], (rows, verdicts))
        self.assertTrue(rows["spindle6"][0], (rows, verdicts))
        self.assertEqual(rows["ridgeEdges"], 1)
        self.assertTrue(rows["ridge"][0], (rows, verdicts))
        self.assertEqual({v[1] for v in verdicts}, {"-"}, verdicts)

    def testTwinsAreRefused(self):
        # N1: the spindle's cylinders, sampled at 1.05 r, refuse; N3: the ridge's round has the
        # grooves' radius under a 1.05 r judge, and only the section test keeps it sampled
        rows, verdicts = self.child({"FREECAD_CH_FILLET_CONTRACT_SCALE": "1.05"}, OLDER)
        self.assertFalse(rows["spindle6"][0], (rows, verdicts))
        self.assertIn("dress-up contract", rows["spindle6"][1])
        self.assertFalse(rows["ridge"][0], (rows, verdicts))
        self.assertIn("dress-up contract", rows["ridge"][1])


REUSE = r"""
import json, math, os
import FreeCAD as App
import Part
from PartDesignTests.Scenarios import models
V = App.Vector
out = os.environ["FC_OUT"]
rows = {}
def mark(name):
    os.write(2, ("CASE %s\n" % name).encode())
def corner(shape):  # the vertical edge at x = 0, y = 0
    return ["Edge%d" % i for i in models.edgesWhere(
        shape, lambda c: abs(c.x) < 1e-6 and abs(c.y) < 1e-6 and c.z > 0.01)]
def fillet(body, base, radius, name):
    f = body.newObject("PartDesign::Fillet", name)
    f.Base = (base, corner(base.Shape))
    f.Radius = radius
    doc.recompute()
    return [f.isValid(), f.Shape.Volume, base.Shape.Volume]
try:
    doc = models.newDocument("ContractReuse")
    # a 10 mm box: every face small, so the whole check is BRepCheck_Analyzer
    mark("box")
    body = models.body(doc)
    box = body.newObject("PartDesign::AdditiveBox", "Box")
    box.Length = box.Width = box.Height = 10
    doc.recompute()
    rows["box"] = fillet(body, box, 1, "BoxFillet")
    # a 250-segment outline pocket in a 40 x 40 x 10 pad: faces of 200+ edges, checked by faces
    mark("pocket250")
    body = doc.addObject("PartDesign::Body", "Body001")
    pad = models.pad(body, models.sketch(doc, "Square", models.rectangle(0, 0, 40, 40), body), 10)
    points = [(20 + 10 * math.cos(2 * math.pi * k / 250), 20 + 10 * math.sin(2 * math.pi * k / 250))
              for k in range(250)]
    pocket = models.pocket(body, models.sketch(doc, "Outline", models.polygon(points), body, z=10), 3)
    doc.recompute()
    rows["pocketEdges"] = max(len(f.Edges) for f in pocket.Shape.Faces)
    rows["pocket250"] = fillet(body, pocket, 1, "PocketFillet")
    # a 100 x 100 x 2 plate with 300 holes: a face of 301 wires, checked by faces and by parts
    mark("holes300")
    body = doc.addObject("PartDesign::Body", "Body002")
    geometry = models.rectangle(0, 0, 100, 100)
    for i in range(20):
        for j in range(15):
            geometry.append(Part.Circle(V(5 + 4.5 * i, 5 + 6 * j, 0), V(0, 0, 1), 1))
    plate = models.pad(body, models.sketch(doc, "Plate", geometry, body), 2)
    doc.recompute()
    rows["plateWires"] = max(len(f.Wires) for f in plate.Shape.Faces)
    rows["holes300"] = fillet(body, plate, 0.5, "PlateFillet")
    # Part::Fillet on a box: nothing runs between its validity check and the contract's measure
    mark("partBox")
    pbox = doc.addObject("Part::Box", "PartBox")
    doc.recompute()
    pfillet = doc.addObject("Part::Fillet", "PartFillet")
    pfillet.Base = pbox
    pfillet.Edges = [(i, 1.0, 1.0) for i in models.edgesWhere(
        pbox.Shape, lambda c: abs(c.x) < 1e-6 and abs(c.y) < 1e-6)]
    doc.recompute()
    rows["partBox"] = [pfillet.isValid(), pfillet.Shape.Volume, pbox.Shape.Volume]
    mark("end")
except Exception as e:
    rows["error"] = repr(e)
with open(out, "w") as fh:
    json.dump(rows, fh)
"""


REUSE_PART = r"""
import json, os
import FreeCAD as App
import Part
from parttests.FilletFallbackTest import cube_with_fin, cube_beside_loose_parts, edge_between
from parttests.KernelBudgetTest import holed_face, logo_holes
V = App.Vector
out = os.environ["FC_OUT"]
rows = {}
def run(name, shape, a, b, r):
    os.write(2, ("CASE %s\n" % name).encode())
    base = doc.addObject("Part::Feature", name + "Base")
    base.Shape = shape
    fillet = doc.addObject("Part::Fillet", name)
    fillet.Base = base
    edge = edge_between(shape, a, b)
    fillet.Edges = [(next(i for i, e in enumerate(shape.Edges, 1) if e.isSame(edge)), r, r)]
    doc.recompute()
    good = not fillet.Shape.isNull()
    rows[name] = [fillet.isValid(), fillet.Shape.Volume if good else None, fillet.getStatusString()]
try:
    doc = App.newDocument("ContractReusePart")
    # the repair moves the fin into an open shell: the result measured is not the one checked
    run("fin", cube_with_fin(), (0, 0, 10), (10, 0, 10), 1)
    # the loose parts are put back after the check: the same
    run("loose", cube_beside_loose_parts(), (0, 0, 10), (10, 0, 10), 1)
    # a face of 484 edges turned: the base is invalid, the result is repaired
    solid = holed_face(logo_holes(2)).extrude(V(0, 0, 5))
    faces = solid.Faces
    faces[0] = faces[0].reversed()
    turned = Part.Solid(Part.Shell(faces))
    rows["turnedBase"] = [turned.isValid(), max(len(f.Edges) for f in turned.Faces)]
    run("turned", turned, (0, 0, 0), (0, 0, 5), 1)
    # the band would fill the pocket: refused before the contract's measure
    run("filled", Part.makeBox(10, 10, 10).cut(Part.makeBox(4, 2, 1, V(3, 0, 8.5))), (0, 0, 10), (10, 0, 10), 3)
    # the band crosses a through hole: rebuilt across it, and that result checked again
    run("bridged", Part.makeBox(30, 20, 10).cut(Part.makeCylinder(3, 10, V(15, 4, 0))), (0, 0, 10), (30, 0, 10), 2)
    os.write(2, b"CASE end\n")
except Exception as e:
    rows["error"] = repr(e)
with open(out, "w") as fh:
    json.dump(rows, fh)
"""

# A vertical corner edge rounded at r: its length times r^2 (1 - pi/4) comes off
REUSE_CASES = {"box": (10, 1), "pocket250": (10, 1), "holes300": (2, 0.5), "partBox": (10, 1)}
REUSE_ENV = ("FREECAD_CH_FILLET_CONTRACT", "FREECAD_CH_CHECK_BY_EDGES", "FREECAD_CH_NARROW_CHECK")


class TestFilletContractValidReuse(unittest.TestCase):
    """15.20: the contract's measure reuses the feature's own validity verdict by the check's
    branch (the analyzer: the whole check; by faces: both; by faces with parts: the narrow one),
    only under the default check modes; the verify switch finds no reused verdict the checks would
    not give."""

    setUp = TestFilletContractReport.setUp

    def child(self, env, code=REUSE):
        from PartDesignTests.TestNamingDump import _freecadCmd

        script = os.path.join(self.work, "reuse.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(code)
        out = os.path.join(self.work, "reuse.json")
        full = {k: v for k, v in os.environ.items() if not k.startswith(REUSE_ENV)}
        full.update(env)
        full["FREECAD_CH_FILLET_CONTRACT_DEBUG"] = "1"
        full["FREECAD_CH_FILLET_CONTRACT_VERIFY_VALID"] = "1"
        full["FC_OUT"] = out
        run = subprocess.run(
            [_freecadCmd(), script],
            env=full,
            cwd=self.work,
            timeout=600,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log = run.stdout.decode("utf-8", "replace")
        self.assertTrue(os.path.isfile(out), log)
        with open(out, encoding="utf-8") as fh:
            rows = json.load(fh)
        self.assertNotIn("error", rows, log)
        self.assertNotIn("FLDBG-VALID", log)  # no reused verdict that the checks would not give
        known, case = {}, None
        for line in log.splitlines():
            if line.startswith("CASE "):
                case = line[5:].strip()
            elif line.startswith("FLDBG-T4 ") and case:
                known.setdefault(case, []).append(int(line.rsplit(" ", 1)[1]))
        return rows, known

    def designed(self, env):
        rows, known = self.child(env)
        self.assertGreaterEqual(rows["pocketEdges"], 250, rows)
        self.assertEqual(rows["plateWires"], 301, rows)
        for name, (length, r) in REUSE_CASES.items():
            valid, volume, before = rows[name]
            self.assertTrue(valid, (name, rows))
            self.assertAlmostEqual(before - volume, length * r * r * A1, delta=1e-4, msg=name)
        return known

    def testEachBranchReusesItsOwnChecks(self):
        known = self.designed({})
        self.assertEqual(known.get("box"), [2], known)  # the analyzer: the whole check
        self.assertEqual(known.get("pocket250"), [3], known)  # by faces: both
        self.assertEqual(known.get("holes300"), [1], known)  # by faces with parts: the narrow one
        self.assertEqual(known.get("partBox"), [2], known)

    def testOtherCheckModesReuseNothing(self):
        for env in (
            {"FREECAD_CH_CHECK_BY_EDGES": "off"},
            {"FREECAD_CH_CHECK_BY_EDGES": "verify"},
            {"FREECAD_CH_NARROW_CHECK": "off"},
            {"FREECAD_CH_NARROW_CHECK": "verify"},
        ):
            with self.subTest(env=env):
                known = self.designed(env)
                for name in REUSE_CASES:
                    self.assertEqual(known.get(name), [0], (env, known))

    def testOnlyTheCheckedShapeReusesItsVerdict(self):
        rows, known = self.child({}, REUSE_PART)
        # repaired, loose parts put back, a turned face repaired: never the shape checked
        self.assertTrue(rows["fin"][0], rows)
        self.assertAlmostEqual(rows["fin"][1], 1000 - 10 * A1, delta=1e-4)
        self.assertTrue(rows["loose"][0], rows)
        self.assertEqual(rows["turnedBase"], [False, 484], rows)
        self.assertTrue(rows["turned"][0], rows)
        for name in ("fin", "loose", "turned"):
            self.assertTrue(known.get(name), (name, known))
            self.assertEqual(set(known[name]), {0}, (name, known))
        # refused before the measure: nothing measured
        self.assertFalse(rows["filled"][0], rows)
        self.assertIn("fills a recess", rows["filled"][2])
        self.assertNotIn("filled", known)
        # rebuilt across the hole and that very result checked again: the analyzer's verdict
        self.assertTrue(rows["bridged"][0], rows)
        self.assertEqual(known.get("bridged"), [2], known)


if __name__ == "__main__":
    unittest.main()
