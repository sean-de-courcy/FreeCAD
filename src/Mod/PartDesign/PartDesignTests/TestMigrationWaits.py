# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1385, rule F'): a naming migration waits for its target to build. A file of an
# older naming revision whose feature fails in the migrating recompute (here past the geometry time
# limit, as a studio's pattern did) keeps every reference into it and into the features built on
# its pass-through by name, and owes the migration until a recompute in which the feature and its
# shape-input chain build; then it runs whole. Designed model only.

import json
import os
import shutil
import subprocess
import tempfile
import unittest

# The model: a 40 x 40 x 10 base box; Late, a Python feature that computes for MW_LATE s of CPU
# time on the calling thread before it adds a 4 mm cube on the base's top (18..22, 18..22, 10..14):
# past the limit it fails after its own Shape write (F7) and passes the base through; Next, a
# 5 mm additive box at the base's corner, which builds on the pass-through (F3); Points on the
# cube's top corner in Late and in Next (references into the failed feature and into one built on
# its pass-through); a sketch attached to the cube's top face and its pad (F11, a consumer of a
# waiting target).
_MODULE = '''\
import os
import time
import FreeCAD
import Part


class LateCube:
    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        start = time.thread_time()
        late = float(os.environ.get("MW_LATE") or "0")
        while time.thread_time() - start < late:
            pass
        cube = Part.makeBox(4, 4, 4, FreeCAD.Vector(18, 18, 10))
        obj.AddSubShape = cube
        obj.Shape = obj.BaseFeature.Shape.fuse(cube).removeSplitter()

    def dumps(self):
        return None

    def loads(self, state):
        return None
'''

_CHILD = """\
import json, os, sys, traceback
sys.path.insert(0, os.environ["MW_DIR"])
import FreeCAD
import Part
import Sketcher
V = FreeCAD.Vector
out = os.environ["MW_OUT"]
PARAMS = "User parameter:BaseApp/Preferences/Mod/Part/General"
CORNER = V(22, 22, 14)
POINTS = {"PLate": "Late", "PNext": "Next", "PBase": "Next"}
AT = {"PLate": CORNER, "PNext": CORNER, "PBase": V(0, 0, 15)}

def vertexAt(feature, at):
    hits = [i for i, v in enumerate(feature.Shape.Vertexes) if (v.Point - at).Length < 1e-6]
    assert len(hits) == 1, (feature.Name, at, hits)
    return "Vertex%d" % (hits[0] + 1)

def build(path):
    import mwlate
    doc = FreeCAD.newDocument("MigrationWaits")
    base = doc.addObject("Part::Feature", "Base")
    base.Shape = Part.makeBox(40, 40, 10)
    body = doc.addObject("PartDesign::Body", "Body")
    body.BaseFeature = base
    late = doc.addObject("PartDesign::FeatureAdditivePython", "Late")
    mwlate.LateCube(late)
    body.addObject(late)
    nxt = body.newObject("PartDesign::AdditiveBox", "Next")
    nxt.Length = nxt.Width = nxt.Height = 5
    nxt.Placement = FreeCAD.Placement(V(0, 0, 10), FreeCAD.Rotation())
    doc.recompute()
    for name, target in POINTS.items():
        feature = doc.getObject(target)
        point = body.newObject("PartDesign::Point", name)
        point.AttachmentSupport = [(feature, vertexAt(feature, AT[name]))]
        point.MapMode = "Vertex"
    faces = [i for i, f in enumerate(late.Shape.Faces)
             if abs(f.CenterOfMass.z - 14) < 1e-6 and abs(f.Area - 16) < 1e-6]
    assert len(faces) == 1, faces
    sk = body.newObject("Sketcher::SketchObject", "Top")
    sk.AttachmentSupport = [(late, "Face%d" % (faces[0] + 1))]
    sk.MapMode = "FlatFace"
    sk.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 1.0))
    pin = body.newObject("PartDesign::Pad", "Pin")
    pin.Profile = sk
    pin.Length = 3
    if os.environ.get("MW_SHEET"):
        # F10: a Spreadsheet in error that an expression of the sketch reads, outside the shape's
        # inputs
        sheet = doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "0")
        sheet.set("B1", "=Nope.Length")
        sheet.setAlias("A1", "angle")
        sk.setExpression(".AttachmentOffset.Rotation.Angle", "Sheet.angle")
    doc.recompute()
    doc.saveAs(path)
    return state(doc)

def state(doc):
    res = {"objects": {}, "points": {}, "pin": None}
    for obj in doc.Objects:
        row = {"valid": obj.isValid(), "status": obj.getStatusString()}
        if hasattr(obj, "_ElementMapVersion"):
            row["stamp"] = obj._ElementMapVersion
            row["current"] = (not obj._ElementMapVersion
                              or obj._ElementMapVersion == obj.getCorrectElementMapVersion())
        if hasattr(obj, "AttachmentSupport"):
            row["support"] = [[o.Name, list(s)] for o, s in obj.AttachmentSupport]
        if doc.ReferenceSolver and hasattr(FreeCAD, "getReferenceReport"):
            row["report"] = [r["status"] for r in FreeCAD.getReferenceReport(obj)]
        res["objects"][obj.Name] = row
    for name in POINTS:
        point = doc.getObject(name)
        res["points"][name] = [point.isValid(), (point.Placement.Base - AT[name]).Length]
    pin = doc.getObject("Pin")
    if pin.isValid():
        res["pin"] = [pin.Shape.BoundBox.ZMax, pin.Shape.Volume]
    return res

def setLimit(seconds):
    if seconds is None:
        FreeCAD.ParamGet(PARAMS).RemFloat("GeometryTimeLimit")
    else:
        FreeCAD.ParamGet(PARAMS).SetFloat("GeometryTimeLimit", float(seconds))

def run():
    import mwlate
    res = {}
    setLimit(os.environ.get("MW_LIMIT"))
    doc = FreeCAD.openDocument(os.environ["MW_FILE"])
    res["open"] = state(doc)
    then = os.environ.get("MW_THEN", "")
    if "fix" in then:
        # The cause removed without an edit (F4): the limit raised, the feature run again
        os.environ["MW_LATE"] = "0"
        setLimit(None)
        doc.getObject("Late").touch()
        doc.recompute()
        res["fixed"] = state(doc)
    if "edit" in then:
        # The cause removed with an edit (F5)
        os.environ["MW_LATE"] = "0"
        setLimit(None)
        doc.getObject("Next").Length = 6
        doc.recompute()
        res["edited"] = state(doc)
    if "save" in then:
        doc.saveAs(os.environ["MW_SAVE"])
    setLimit(None)
    return res

try:
    if os.environ.get("MW_BUILD"):
        result = build(os.environ["MW_BUILD"])
    else:
        result = run()
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
except Exception:
    with open(out + ".error", "w", encoding="utf-8") as fh:
        fh.write(traceback.format_exc())
os._exit(0)
"""

# Seconds of CPU time Late computes for, and the limit it passes
_LATE = "1.5"
_LIMIT = "0.3"


class TestMigrationWaits(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="migration-waits-")
        self.addCleanup(shutil.rmtree, self.work, True)
        with open(os.path.join(self.work, "mwlate.py"), "w", encoding="utf-8") as fh:
            fh.write(_MODULE)

    def child(self, tag, env):
        from PartDesignTests.TestNamingDump import _freecadCmd

        script = os.path.join(self.work, "child.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(_CHILD)
        out = os.path.join(self.work, tag + ".json")
        full = dict(os.environ)
        for key in list(full):
            if key.startswith("MW_") or key == "FREECAD_TEST_NAMING_REVISION_OFFSET":
                full.pop(key)
        full.update(env)
        full["MW_OUT"] = out
        full["MW_DIR"] = self.work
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
        if os.path.isfile(out + ".error"):
            with open(out + ".error", encoding="utf-8") as fh:
                self.fail(fh.read() + "\n" + log)
        self.assertTrue(os.path.isfile(out), log)
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)

    def saved(self, tag, sheet=False):
        path = os.path.join(self.work, tag + ".FCStd")
        env = {"MW_BUILD": path}
        if sheet:
            env["MW_SHEET"] = "1"
        built = self.child(tag + "-build", env)
        for name, (valid, off) in built["points"].items():
            self.assertTrue(valid, (name, built))
            self.assertLess(off, 1e-6, (name, built))
        self.assertIsNotNone(built["pin"], built)
        return path

    def open(self, tag, path, forced, late, then="", save=None):
        env = {"MW_FILE": path}
        if forced:
            env["FREECAD_TEST_NAMING_REVISION_OFFSET"] = "1"
        if late:
            env["MW_LATE"] = _LATE
            env["MW_LIMIT"] = _LIMIT
        if then:
            env["MW_THEN"] = then
        if save:
            env["MW_SAVE"] = save
        return self.child(tag, env)

    def assertBuilt(self, state, what):
        for name, (valid, off) in state["points"].items():
            self.assertTrue(valid, (what, name, state["points"], state["objects"][name]))
            self.assertLess(off, 1e-6, (what, name, state["points"]))
        self.assertIsNotNone(state["pin"], (what, state["objects"]["Pin"]))
        self.assertAlmostEqual(state["pin"][0], 17.0, places=6)
        for name, row in state["objects"].items():
            self.assertTrue(row["valid"], (what, name, row))
            self.assertNotIn("broken", row.get("report", []), (what, name, row))
            if "current" in row:
                self.assertTrue(row["current"], (what, name, row))

    def assertOwed(self, state, what):
        # Late failed, Next built on its pass-through: both owe the migration (F3, F7, F8), and the
        # references into them keep their names (nothing broken by the migration)
        objects = state["objects"]
        self.assertFalse(objects["Late"]["valid"], (what, objects["Late"]))
        self.assertIn("took longer than", objects["Late"]["status"])
        for name in ("Late", "Next"):
            self.assertFalse(objects[name]["current"], (what, name, objects[name]))
        for name in ("PLate", "PNext", "Top"):
            self.assertNotIn("broken", objects[name].get("report", []), (what, name, objects[name]))

    def testCleanMigratingOpen(self):
        # The control: a forced migration with nothing failing builds everything at its place
        path = self.saved("clean")
        self.assertBuilt(self.open("clean-open", path, True, False)["open"], "clean")

    def testAFailedTargetOwesItsMigration(self):
        # F1, F3, F7, F8, F11: Late passes the limit in the migrating recompute. Nothing is
        # migrated against the pass-through: the stamps stay the file's, no reference breaks, and
        # the sketch attached to Late's cube waits (not run) with its support as saved
        path = self.saved("owed")
        res = self.open("owed-open", path, True, True)["open"]
        self.assertOwed(res, "owed")
        top = res["objects"]["Top"]
        self.assertFalse(top["valid"], top)
        self.assertIn("Late", top["status"])
        self.assertEqual(top["support"][0][0], "Late", top)

    def testTheMigrationRunsOnceTheTargetBuilds(self):
        # F4: the limit raised and Late run again, no edit: the migration runs whole, and the
        # model is the one a clean migrating open gives
        path = self.saved("fixed")
        res = self.open("fixed-open", path, True, True, then="fix")
        self.assertOwed(res["open"], "fixed: at the open")
        self.assertBuilt(res["fixed"], "fixed: after the recompute")

    def testSavedWhileOwedStillOwes(self):
        # F6, F9: saved while the migration is owed, the file still owes it: reopened under the
        # same revision with nothing failing, the migration runs and everything is at its place
        path = self.saved("save")
        again = os.path.join(self.work, "save-again.FCStd")
        res = self.open("save-open", path, True, True, then="save", save=again)
        self.assertOwed(res["open"], "save: at the open")
        self.assertBuilt(self.open("save-reopen", again, True, False)["open"], "save: reopened")

    def testAnEditAfterTheFailureMigratesTheExactNames(self):
        # F5: the cause removed and Next edited: the migration runs then; the references whose
        # names this revision keeps resolve (the model's names don't move in the test revision)
        path = self.saved("edit")
        res = self.open("edit-open", path, True, True, then="edit")
        self.assertOwed(res["open"], "edit: at the open")
        edited = res["edited"]
        for name in ("Late", "Next"):
            self.assertTrue(edited["objects"][name]["current"], (name, edited["objects"][name]))
        self.assertEqual(edited["points"]["PLate"], [True, 0.0], edited["points"])
        self.assertIsNotNone(edited["pin"], edited["objects"]["Pin"])

    def testAFailedSpreadsheetOutsideTheShapeDoesNotWait(self):
        # F10: a Spreadsheet in error that the sketch's expression reads is no input of any shape:
        # with nothing else failing, the migration runs at the open as in the clean case
        path = self.saved("sheet", sheet=True)
        res = self.open("sheet-open", path, True, False)["open"]
        for name in ("Late", "Next"):
            self.assertTrue(res["objects"][name]["current"], (name, res["objects"][name]))
        for name in ("PLate", "PNext", "PBase"):
            self.assertEqual(res["points"][name], [True, 0.0], res["points"])


if __name__ == "__main__":
    unittest.main()
