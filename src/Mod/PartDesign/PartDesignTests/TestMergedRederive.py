# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1378): a naming migration's re-derive binds a reference to an element that the
# new build merged into a larger one, with a lasting `merged` record and a Warning, instead of
# breaking it. Designed models only: two pads side by side whose seam a pending Refine removes.

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import FreeCAD as App
import Part
import Sketcher  # noqa: F401  (registers Sketcher::SketchObject)

V = App.Vector
TOL = 1e-6

# The child FreeCADCmd: opens MR_FILE, recomputes every object (with
# FREECAD_TEST_NAMING_REVISION_OFFSET=1 this is the naming migration), records each datum point's
# and dress-up's state; optionally re-picks MR_REPICK and records again, and saves to MR_SAVE
_CHILD = """\
import json, os, traceback
import FreeCAD
out = os.environ["MR_OUT"]

def subOf(link):
    if not link:
        return ""
    obj, subs = link[0] if isinstance(link, list) else link
    if isinstance(subs, (list, tuple)):
        return subs[0] if subs else ""
    return subs

def state(doc):
    res = {}
    for obj in doc.Objects:
        if obj.TypeId == "PartDesign::Point":
            sub = subOf(obj.AttachmentSupport)
        elif obj.TypeId == "PartDesign::Chamfer":
            sub = subOf(obj.Base)
        else:
            continue
        res[obj.Name] = {
            "sub": sub,
            "valid": obj.isValid(),
            "pos": list(obj.Placement.Base),
            "volume": obj.Shape.Volume if obj.TypeId == "PartDesign::Chamfer" else 0,
            "warning": "Warning" in obj.State,
            "status": obj.getStatusString(),
            "kinds": [e["guess_kind"] for e in FreeCAD.getReferenceReport(obj)],
        }
    return res

try:
    doc = FreeCAD.openDocument(os.environ["MR_FILE"])
    for obj in doc.Objects:
        obj.touch()
    doc.recompute()
    result = {"opened": state(doc)}
    repick = os.environ.get("MR_REPICK")
    if repick:
        name, sub = repick.split(".")
        point = doc.getObject(name)
        # a re-pick: the support cleared, then picked again (setting the same value is a
        # rewrite, which keeps the records)
        point.AttachmentSupport = []
        point.AttachmentSupport = [(doc.getObject("Pad2"), sub)]
        doc.recompute()
        result["repicked"] = state(doc)
    save = os.environ.get("MR_SAVE")
    if save:
        doc.saveAs(save)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
except Exception:
    with open(out + ".error", "w", encoding="utf-8") as fh:
        fh.write(traceback.format_exc())
os._exit(0)
"""

SUMMARY = re.compile(
    r"(\d+) element references re-derived from their geometry after a naming change: "
    r"(\d+) moved back to their element, (\d+) broken"
)


def rectangle(sketch, x0, y0, x1, y1):
    corners = [V(x0, y0), V(x1, y0), V(x1, y1), V(x0, y1)]
    sketch.addGeometry(
        [Part.LineSegment(a, b) for a, b in zip(corners, corners[1:] + corners[:1])], False
    )


def elementWhere(shape, kind, predicate):
    """The name of the one `kind` ("Face" or "Edge") of `shape` whose bound box satisfies
    `predicate`"""
    elements = shape.Faces if kind == "Face" else shape.Edges
    hits = [f"{kind}{i}" for i, e in enumerate(elements, 1) if predicate(e.BoundBox)]
    assert len(hits) == 1, (kind, hits)
    return hits[0]


def same(a, b):
    return abs(a - b) < 1e-7


class TestMergedRederive(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("MergedRederive")
        self.work = tempfile.mkdtemp(prefix="merged-rederive-")
        self.addCleanup(shutil.rmtree, self.work, True)

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    # Models

    def twoPads(self, solver):
        """Pad1 x 0..10 and Pad2 x 10..20, both 10 x 10 x 10, Pad2 unrefined, with datum points
        on the y = 0 face of Pad1's part (PtSide), the seam edge x = 10 (PtSeam) and the low
        front edge x 0..10 (PtLow)"""
        doc = self.Doc
        doc.ReferenceSolver = solver
        body = doc.addObject("PartDesign::Body", "Body")
        s1 = body.newObject("Sketcher::SketchObject", "S1")
        rectangle(s1, 0, 0, 10, 10)
        p1 = body.newObject("PartDesign::Pad", "Pad1")
        p1.Profile = s1
        p1.Length = 10
        s2 = body.newObject("Sketcher::SketchObject", "S2")
        rectangle(s2, 10, 0, 20, 10)
        p2 = body.newObject("PartDesign::Pad", "Pad2")
        p2.Profile = s2
        p2.Length = 10
        p2.Refine = False
        doc.recompute()
        shape = p2.Shape
        side = elementWhere(
            shape,
            "Face",
            lambda b: same(b.YMin, 0) and same(b.YMax, 0) and same(b.XMin, 0) and same(b.XMax, 10),
        )
        seam = elementWhere(
            shape,
            "Edge",
            lambda b: same(b.XMin, 10) and same(b.XMax, 10) and same(b.YMax, 0) and b.ZLength > 9,
        )
        low = elementWhere(
            shape,
            "Edge",
            lambda b: same(b.XMin, 0) and same(b.XMax, 10) and same(b.YMax, 0) and same(b.ZMax, 0),
        )
        for name, sub in (("PtSide", side), ("PtSeam", seam), ("PtLow", low)):
            point = body.newObject("PartDesign::Point", name)
            point.AttachmentSupport = [(p2, sub)]
            point.MapMode = "CenterOfMass"
        doc.recompute()
        for name in ("PtSide", "PtSeam", "PtLow"):
            self.assertTrue(doc.getObject(name).isValid(), name)
        return p1, p2, low

    def oneDrilledPad(self, solver):
        """One pad x 0..20, y 0..10, z 0..10 with a through-all pocket x 2..18, y 5..12 (clear of
        y = 0), and PtFront on the pocket's y = 0 face"""
        doc = self.Doc
        doc.ReferenceSolver = solver
        body = doc.addObject("PartDesign::Body", "Body")
        s1 = body.newObject("Sketcher::SketchObject", "S1")
        rectangle(s1, 0, 0, 20, 10)
        pad = body.newObject("PartDesign::Pad", "Pad2")
        pad.Profile = s1
        pad.Length = 10
        s2 = body.newObject("Sketcher::SketchObject", "S2")
        rectangle(s2, 2, 5, 18, 12)
        pocket = body.newObject("PartDesign::Pocket", "Pocket")
        pocket.Profile = s2
        pocket.Type = "ThroughAll"
        pocket.Midplane = True
        doc.recompute()
        self.assertAlmostEqual(pocket.Shape.Volume, 2000 - 16 * 5 * 10, places=6)
        front = elementWhere(
            pocket.Shape, "Face", lambda b: same(b.YMin, 0) and same(b.YMax, 0) and b.XLength > 19
        )
        point = body.newObject("PartDesign::Point", "PtFront")
        point.AttachmentSupport = [(pocket, front)]
        point.MapMode = "CenterOfMass"
        doc.recompute()
        self.assertTrue(point.isValid())
        return s2

    # The child runs

    def reopen(self, path, offset, repick=None, save=None):
        """Reopens `path` in a child FreeCADCmd (at naming revision offset `offset`), returns its
        result and the migration summaries it printed as (moved, broken) pairs"""
        from PartDesignTests.TestNamingDump import _freecadCmd

        script = os.path.join(self.work, "child.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(_CHILD)
        out = os.path.join(self.work, "child.json")
        for stale in (out, out + ".error"):
            if os.path.isfile(stale):
                os.remove(stale)
        env = dict(os.environ)
        env.pop("FREECAD_TEST_NAMING_REVISION_OFFSET", None)
        if offset:
            env["FREECAD_TEST_NAMING_REVISION_OFFSET"] = str(offset)
        env["MR_FILE"] = path
        env["MR_OUT"] = out
        for key, value in (("MR_REPICK", repick), ("MR_SAVE", save)):
            if value:
                env[key] = value
        run = subprocess.run(
            [_freecadCmd(), script],
            env=env,
            cwd=self.work,
            timeout=600,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log = run.stdout.decode("utf-8", "replace")
        if os.path.isfile(out + ".error"):
            with open(out + ".error", encoding="utf-8") as fh:
                self.fail(fh.read() + "\n" + log)
        self.assertTrue(os.path.isfile(out), log)
        with open(out, encoding="utf-8") as fh:
            result = json.load(fh)
        summaries = [(int(m), int(b)) for _, m, b in SUMMARY.findall(log)]
        return result, summaries, log

    def save(self, name="model.FCStd"):
        path = os.path.join(self.work, name)
        self.Doc.saveAs(path)
        return path

    # Checks

    def assertMerged(self, entry, at, log):
        self.assertTrue(entry["valid"], (entry, log))
        self.assertNotIn("?", entry["sub"], entry)
        self.assertIn("merged", entry["kinds"], (entry, log))
        self.assertTrue(entry["warning"], entry)
        if at is not None:
            self.assertLess((V(*entry["pos"]) - at).Length, TOL, entry)

    def assertBroken(self, entry, log=""):
        self.assertFalse(entry["valid"], (entry, log))
        self.assertNotIn("merged", entry["kinds"], entry)

    def assertQuiet(self, entry):
        self.assertTrue(entry["valid"], entry)
        self.assertEqual(entry["kinds"], [], entry)
        self.assertFalse(entry["warning"], entry)

    # Scenarios

    def merge(self, solver):
        # Pad2's pending Refine merges Pad1's front face and low edge into the 20 mm ones; the
        # seam edge is gone. A chamfer on the low edge (OCCT carries it along the tangent
        # continuation, all 20 mm, before and after) binds to the merged edge and stays whole
        _, p2, low = self.twoPads(solver)
        body = self.Doc.getObject("Body")
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (p2, [low])
        chamfer.Size = 1
        self.Doc.recompute()
        self.assertAlmostEqual(chamfer.Shape.Volume, 2000 - 0.5 * 20, places=6)
        p2.Refine = True  # the 'build change': takes effect at the next recompute
        path = self.save()

        migrated = os.path.join(self.work, "migrated.FCStd")
        result, summaries, log = self.reopen(path, 1, save=migrated)
        opened = result["opened"]
        self.assertMerged(opened["PtSide"], V(10, 0, 5), log)
        self.assertMerged(opened["PtLow"], V(10, 0, 0), log)
        self.assertMerged(opened["Chamfer"], None, log)
        self.assertAlmostEqual(opened["Chamfer"]["volume"], 2000 - 0.5 * 20, places=6)
        self.assertBroken(opened["PtSeam"])
        self.assertTrue(opened["PtSeam"]["sub"].startswith("?"), opened["PtSeam"])
        # PtSide, PtLow and the chamfer moved; the seam broke
        self.assertTrue(summaries, log)
        self.assertEqual(sum(b for _, b in summaries), 1, log)
        self.assertGreaterEqual(sum(m for m, _ in summaries), 3, log)

        # Saved and reopened without a migration: the record and the Warning last; a re-pick
        # clears them
        side = opened["PtSide"]["sub"]
        again, summaries, log = self.reopen(migrated, 0, repick=f"PtSide.{side}")
        self.assertEqual(summaries, [], log)
        self.assertMerged(again["opened"]["PtSide"], V(10, 0, 5), log)
        self.assertMerged(again["opened"]["PtLow"], V(10, 0, 0), log)
        self.assertQuiet(again["repicked"]["PtSide"])
        self.assertLess((V(*again["repicked"]["PtSide"]["pos"]) - V(10, 0, 5)).Length, TOL)
        self.assertMerged(again["repicked"]["PtLow"], V(10, 0, 0), log)

    def notch(self, solver, length=5):
        # Pad1 drops to `length` high with the refine: Pad1's old front face (z 0..10) doesn't lie on
        # the merged L-shaped front. Solver off, the point test refuses it; solver on (no
        # snapshot: case 2's box test) it binds, warned, never silently (design section 6, 4).
        # At 9.5 the lost strip lies within the sample grid's margin: the face's area test
        # refuses it (review round 1, F1)
        p1, p2, _ = self.twoPads(solver)
        p1.Length = length
        p2.Refine = True
        path = self.save()
        result, summaries, log = self.reopen(path, 1)
        side = result["opened"]["PtSide"]
        if solver:
            self.assertMerged(side, None, log)
        else:
            self.assertBroken(side)
        self.assertTrue(summaries, log)

    def remnant(self, solver):
        # The pocket grows to x 1..20, y -1..12: the front keeps only a 1 mm strip at x 0..1.
        # The migration's geometry match keeps the reference on it (0 moved, 0 broken; a 7.5 um
        # strip too): the merged rule, which only acts where the reference would break, leaves
        # it alone. No record, no Warning
        s2 = self.oneDrilledPad(solver)
        s2.deleteAllGeometry()
        rectangle(s2, 1, -1, 20, 12)
        path = self.save()
        result, summaries, log = self.reopen(path, 1)
        front = result["opened"]["PtFront"]
        self.assertQuiet(front)
        self.assertLess((V(*front["pos"]) - V(0.5, 0, 5)).Length, TOL, front)
        self.assertTrue(summaries, log)
        self.assertEqual([s[1] for s in summaries], [0] * len(summaries), log)
        self.assertEqual(sum(m for m, _ in summaries), 0, log)

    def testMergeSolverOn(self):
        self.merge(True)

    def testMergeSolverOff(self):
        self.merge(False)

    def testNotchSolverOn(self):
        self.notch(True)

    def testNotchSolverOff(self):
        self.notch(False)

    def testNotchStripSolverOn(self):
        self.notch(True, 9.5)

    def testNotchStripSolverOff(self):
        self.notch(False, 9.5)

    def testRemnantSolverOn(self):
        self.remnant(True)

    def testRemnantSolverOff(self):
        self.remnant(False)
