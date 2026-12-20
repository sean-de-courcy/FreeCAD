# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1385 (b), notes\keep-the-name-1385.md): a naming migration that judges a
# reference on a failure's pass-through keeps its name. A file of an older naming revision whose
# feature fails in the migrating recompute breaks the references into it, and into a feature built
# on its pass-through, as a failure without a migration does: by name, so that they come back once
# the feature builds. Designed model only; the expected results are geometric.

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

# The model: a 40 x 40 x 10 base box; Late, a Python additive feature that adds a 4 mm cube on the
# base's top (18..22, 18..22, 10..14), raises when MW_FAIL is set (no Shape write: its pass-through
# is the migration, as a studio's pattern past the time limit) and adds nothing when MW_NOCUBE is
# set (the target genuinely gone); Next, a 5 mm additive box at the base's corner, which builds on
# the pass-through; Points on the cube's top corner (22, 22, 14) in Late and in Next, and on Next's
# own corner (0, 0, 15); a sketch attached to the cube's top face and its pad Pin (top at z 17).
_MODULE = '''\
import os
import FreeCAD
import Part


def _faceAt(shape, z, area):
    hits = [i for i, f in enumerate(shape.Faces)
            if abs(f.CenterOfMass.z - z) < 1e-6 and abs(f.Area - area) < 1e-6]
    assert len(hits) == 1, (z, area, hits)
    return "Face%d" % (hits[0] + 1)


class LateCube:
    def __init__(self, obj):
        obj.Proxy = self

    def execute(self, obj):
        if os.environ.get("MW_FAIL"):
            raise RuntimeError("Late fails (designed)")
        base = obj.BaseFeature.Shape
        if os.environ.get("MW_NOCUBE"):
            obj.AddSubShape = Part.Shape()
            obj.Shape = base.copy()
            return
        cube = Part.makeBox(4, 4, 4, FreeCAD.Vector(18, 18, 10))
        obj.AddSubShape = cube
        shape = base.fuse(cube).removeSplitter()
        if os.environ.get("MW_COLLIDE"):
            # The cube's top face takes the name of the base's top face (z 10), which the fuse
            # changed: the pass-through carries that name at another place (rule PT's C1)
            name = base.getElementMappedName(_faceAt(base, 10, 1600))
            shape.setElementName(element=_faceAt(shape, 14, 16),
                                 name=name[0] if isinstance(name, (list, tuple)) else name,
                                 overwrite=True)
        obj.Shape = shape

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
CORNER = V(22, 22, 14)
OTHER = V(18, 18, 14)
POINTS = {"PLate": "Late", "PNext": "Next", "PBase": "Next"}
AT = {"PLate": CORNER, "PNext": CORNER, "PBase": V(0, 0, 15)}

def vertexAt(feature, at):
    hits = [i for i, v in enumerate(feature.Shape.Vertexes) if (v.Point - at).Length < 1e-6]
    assert len(hits) == 1, (feature.Name, at, hits)
    return "Vertex%d" % (hits[0] + 1)

def mappedName(feature, element):
    for name, index in feature.Shape.ElementMap.items():
        if index == element:
            return name
    return ""

def build(path):
    import mwlate
    doc = FreeCAD.newDocument("KeepTheName")
    if os.environ.get("MW_PLAIN"):
        doc.InternNames = False  # the rename case edits a saved name as text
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
        # A Spreadsheet in error that an expression of the sketch reads, outside the shape's inputs
        sheet = doc.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "0")
        sheet.set("B1", "=Nope.Length")
        sheet.setAlias("A1", "angle")
        sk.setExpression(".AttachmentOffset.Rotation.Angle", "Sheet.angle")
    doc.recompute()
    doc.saveAs(path)
    res = state(doc)
    res["names"] = {"corner": mappedName(late, vertexAt(late, CORNER)),
                    "other": mappedName(late, vertexAt(late, OTHER))}
    return res

def state(doc):
    res = {"objects": {}, "points": {}, "pin": None}
    for obj in doc.Objects:
        row = {"valid": obj.isValid(), "status": obj.getStatusString()}
        if hasattr(obj, "_ElementMapVersion"):
            row["current"] = (not obj._ElementMapVersion
                              or obj._ElementMapVersion == obj.getCorrectElementMapVersion())
        if hasattr(obj, "AttachmentSupport"):
            row["support"] = [[o.Name, list(s)] for o, s in obj.AttachmentSupport]
        if doc.ReferenceSolver and hasattr(FreeCAD, "getReferenceReport"):
            row["report"] = [r["status"] for r in FreeCAD.getReferenceReport(obj)]
        res["objects"][obj.Name] = row
    for name in POINTS:
        point = doc.getObject(name)
        res["points"][name] = [point.isValid(), (point.Placement.Base - AT[name]).Length,
                               (point.Placement.Base - OTHER).Length]
    pin = doc.getObject("Pin")
    if pin.isValid():
        res["pin"] = [pin.Shape.BoundBox.ZMax, pin.Shape.Volume]
    return res

def run():
    import mwlate
    res = {}
    doc = FreeCAD.openDocument(os.environ["MW_FILE"])
    res["open"] = state(doc)
    if os.environ.get("MW_SAVE"):
        doc.saveAs(os.environ["MW_SAVE"])
    then = os.environ.get("MW_THEN", "")
    if "still" in then:
        # A forward recompute while the cause is still there
        doc.getObject("Late").touch()
        doc.recompute()
        res["still"] = state(doc)
        then = then.replace("still", "").strip()
    os.environ.pop("MW_FAIL", None)
    if "gone" in then:
        os.environ["MW_NOCUBE"] = "1"
    if "edit" in then:
        doc.getObject("Next").Length = 6
    if then:
        doc.getObject("Late").touch()
        doc.recompute()
        res["then"] = state(doc)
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


def _subsOf(path, objectName, propertyName):
    """The saved element subs of a link property, as attribute dicts (Document.xml)."""
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read("Document.xml"))
    for obj in root.iter("Object"):
        if obj.get("name") != objectName:
            continue
        for prop in obj.iter("Property"):
            if prop.get("name") == propertyName:
                # PropertyLinkSubList::Save: <Link obj= sub= [shadowed=|shadow=] [fp=] .../>
                return [dict(e.attrib) for e in prop.iter("Link") if "sub" in e.attrib]
    return []


def _nameKept(path, objectName, propertyName="AttachmentSupport"):
    """Whether every saved sub of the property is broken (`?`) and still carries a mapped name."""
    subs = _subsOf(path, objectName, propertyName)
    if not subs:
        return None
    return all(sub["sub"].startswith("?")
               and any(";" in sub.get(k, "") for k in ("shadow", "shadowed"))
               for sub in subs)


def _nameDropped(path, objectName, propertyName="AttachmentSupport"):
    """Whether every saved sub of the property is broken (`?`) with no mapped name left."""
    subs = _subsOf(path, objectName, propertyName)
    if not subs:
        return None
    return all(sub["sub"].startswith("?")
               and not any(";" in sub.get(k, "") for k in ("shadow", "shadowed"))
               for sub in subs)


def _editObject(path, objectName, edit):
    """Rewrites the saved data block of `objectName` in Document.xml with `edit(block)`."""
    work = path + ".tmp"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(work, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "Document.xml":
                text = data.decode("utf-8")
                start = text.index('<Object name="%s"' % objectName, text.index("<ObjectData"))
                end = text.index("</Object>", start)
                block = edit(text[start:end])
                text = text[:start] + block + text[end:]
                data = text.encode("utf-8")
            dst.writestr(item, data)
    os.replace(work, path)


def _suppress(path, objectName):
    """Saves `objectName` suppressed, as if suppressed after its references were taken."""
    import re

    def edit(block):
        prop = re.search(r'<Property name="Suppressed"[^>]*>\s*<Bool value="false"\s*/>', block)
        assert prop, (objectName, "Suppressed")
        return (block[:prop.start()] + prop.group(0).replace('"false"', '"true"')
                + block[prop.end():])

    _editObject(path, objectName, edit)


def _rewrite(path, old, new, objectName):
    """Gives the reference of `objectName` the saved name `new` in place of `old` (a revision that
    hands an element's old name to another element)."""
    import html

    work = path + ".tmp"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(work, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "Document.xml":
                text = data.decode("utf-8")
                start = text.index('<Object name="%s"' % objectName, text.index("<ObjectData"))
                end = text.index("</Object>", start)
                block = text[start:end]
                encOld, encNew = html.escape(old, quote=True), html.escape(new, quote=True)
                assert encOld in block, (objectName, old)
                text = text[:start] + block.replace(encOld, encNew) + text[end:]
                data = text.encode("utf-8")
            dst.writestr(item, data)
    os.replace(work, path)


class TestKeepTheName(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="keep-the-name-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.always = {}  # set in every child run of the test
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
        full.update(self.always)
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

    def saved(self, tag, sheet=False, plain=False):
        path = os.path.join(self.work, tag + ".FCStd")
        env = {"MW_BUILD": path}
        if sheet:
            env["MW_SHEET"] = "1"
        if plain:
            env["MW_PLAIN"] = "1"
        built = self.child(tag + "-build", env)
        for name, (valid, off, _) in built["points"].items():
            self.assertTrue(valid, (name, built))
            self.assertLess(off, 1e-6, (name, built))
        if not sheet:  # the sheet in error fails the sketch that reads it, and so the pad
            self.assertIsNotNone(built["pin"], built)
        return path, built

    def open(self, tag, path, forced=True, fail=False, then="", save=None):
        env = {"MW_FILE": path}
        if forced:
            env["FREECAD_TEST_NAMING_REVISION_OFFSET"] = "1"
        if fail:
            env["MW_FAIL"] = "1"
        if then:
            env["MW_THEN"] = then
        if save:
            env["MW_SAVE"] = save
        return self.child(tag, env)

    def assertBuilt(self, state, what):
        for name, (valid, off, _) in state["points"].items():
            self.assertTrue(valid, (what, name, state["points"], state["objects"][name]))
            self.assertLess(off, 1e-6, (what, name, state["points"]))
        self.assertIsNotNone(state["pin"], (what, state["objects"]["Pin"]))
        self.assertAlmostEqual(state["pin"][0], 17.0, places=6)
        for name, row in state["objects"].items():
            self.assertTrue(row["valid"], (what, name, row))
            self.assertNotIn("broken", row.get("report", []), (what, name, row))
            self.assertNotIn("guessed", row.get("report", []), (what, name, row))
            if "current" in row:
                self.assertTrue(row["current"], (what, name, row))

    def failedOpen(self, tag, path, then=""):
        """Late fails in the migrating recompute; the open is saved so its references can be read."""
        after = os.path.join(self.work, tag + "-after.FCStd")
        res = self.open(tag, path, fail=True, then=then, save=after)
        objects = res["open"]["objects"]
        self.assertFalse(objects["Late"]["valid"], objects["Late"])
        # The migration is done (as today): the stamps are current
        for name in ("Late", "Next"):
            self.assertTrue(objects[name]["current"], (name, objects[name]))
        # Next's own corner is at its place on the pass-through: kept
        self.assertTrue(res["open"]["points"]["PBase"][0], res["open"]["points"])
        self.assertLess(res["open"]["points"]["PBase"][1], 1e-6, res["open"]["points"])
        return res, after

    def testCleanMigratingOpen(self):
        # The control: a forced migration with nothing failing builds everything at its place
        path, _ = self.saved("clean")
        self.assertBuilt(self.open("clean-open", path)["open"], "clean")

    def testAFailedTargetKeepsTheNames(self):
        # K-a, K-b, K-d: Late fails in the migrating recompute. The references into it and into
        # Next (built on its pass-through) that the pass-through can't hold break with their names;
        # with the cause removed and no edit, every one is back at its place, unguessed (= clean)
        path, _ = self.saved("keep")
        res, after = self.failedOpen("keep-open", path, then="fix")
        for name in ("PLate", "PNext", "Top"):
            self.assertTrue(_nameKept(after, name), (name, _subsOf(after, name, "AttachmentSupport")))
        self.assertBuilt(res["then"], "keep: after the fix")

    def testANameThePassThroughCarriesElsewhere(self):
        # K-a at site S1 (rule PT): Top's face has a name that the pass-through gives the base's
        # top face, 4 mm below. The migration judges that hit on the pass-through and refuses it;
        # the name is kept (without the rule it is dropped), so once Late builds Top resolves by
        # its name at its place, as in a clean migrating open: not by an index retry
        self.always = {"MW_COLLIDE": "1"}
        path, _ = self.saved("collide")
        clean = self.open("collide-clean", path)["open"]
        self.assertBuilt(clean, "collide: clean")
        res, after = self.failedOpen("collide-open", path, then="fix")
        self.assertFalse(res["open"]["objects"]["Top"]["valid"], res["open"]["objects"]["Top"])
        self.assertTrue(_nameKept(after, "Top"), _subsOf(after, "Top", "AttachmentSupport"))
        self.assertBuilt(res["then"], "collide: after the fix")
        self.assertEqual(res["then"]["objects"]["Top"]["report"], clean["objects"]["Top"]["report"],
                         res["then"]["objects"]["Top"])

    def testASuppressionSwitchDropsTheName(self):
        # Not K: Late saved suppressed (its references were taken unsuppressed). Rule PT refuses
        # Top's name, which the pass-through gives the base's top face 4 mm below, under the
        # suppression switch, not a failure: the name is dropped, as before ops#1385 (b)
        self.always = {"MW_COLLIDE": "1"}
        path, _ = self.saved("switch")
        _suppress(path, "Late")
        after = os.path.join(self.work, "switch-after.FCStd")
        res = self.open("switch-open", path, save=after)["open"]
        self.assertTrue(res["objects"]["Late"]["valid"], res["objects"]["Late"])
        self.assertFalse(res["objects"]["Top"]["valid"], res["objects"]["Top"])
        self.assertIn("broken", res["objects"]["Top"].get("report", []), res["objects"]["Top"])
        self.assertTrue(_nameDropped(after, "Top"), _subsOf(after, "Top", "AttachmentSupport"))

    def testAKeptNameWhileTheCauseStays(self):
        # The kept name is one the pass-through gives the base's top face: while Late still fails,
        # neither a forward recompute nor a reopen may attach Top there; once Late builds, Top is
        # back at its place by its name
        self.always = {"MW_COLLIDE": "1"}
        path, _ = self.saved("stay")
        clean = self.open("stay-clean", path)["open"]
        res, after = self.failedOpen("stay-open", path, then="still fix")
        self.assertFalse(res["still"]["objects"]["Top"]["valid"], res["still"]["objects"]["Top"])
        self.assertNotEqual(res["still"]["objects"]["Top"]["report"], [], res["still"]["objects"]["Top"])
        self.assertBuilt(res["then"], "stay: after the fix")
        self.assertEqual(res["then"]["objects"]["Top"]["report"], clean["objects"]["Top"]["report"],
                         res["then"]["objects"]["Top"])
        again = self.open("stay-reopen", after, fail=True, then="still")
        for at in ("open", "still"):
            self.assertFalse(again[at]["objects"]["Top"]["valid"], (at, again[at]["objects"]["Top"]))

    def testAnEditAfterTheFailure(self):
        # K-e: the cause removed and Next edited (its corner is not one the points use)
        path, _ = self.saved("edit")
        res, _ = self.failedOpen("edit-open", path, then="fix edit")
        self.assertBuilt(res["then"], "edit: after the fix")

    def testSavedWhileFailedAndReopened(self):
        # K-g: saved after the failed open, reopened by this build (no migration owed: the stamps
        # are current) with nothing failing, and recomputed: everything at its place
        path, _ = self.saved("save")
        _, after = self.failedOpen("save-open", path)
        res = self.open("save-reopen", after, forced=True, then="fix")
        self.assertBuilt(res["then"], "save: reopened")

    def testAGoneTargetStaysBroken(self):
        # K-f: Late fixed but without its cube: the corner and the face are gone. The references
        # stay broken, loudly; none lands on another vertex
        path, _ = self.saved("gone")
        res, _ = self.failedOpen("gone-open", path, then="gone")
        then = res["then"]
        for name in ("PLate", "PNext"):
            valid, off, other = then["points"][name]
            self.assertFalse(valid and off > 1e-6, (name, then["points"], then["objects"][name]))
            self.assertIn("broken", then["objects"][name].get("report", []),
                          (name, then["objects"][name]))
        self.assertIn("broken", then["objects"]["Top"].get("report", []), then["objects"]["Top"])

    def testANameHandedToAnotherElement(self):
        # R1 with no edit: PLate's saved name is another vertex's (18, 18, 14), as a revision that
        # gives an old name to another element. After the failure and the fix, PLate is at its
        # place, or broken or guessed with a warning: never silently at the other vertex
        path, built = self.saved("rename", plain=True)
        self.assertTrue(built["names"]["corner"] and built["names"]["other"], built["names"])
        _rewrite(path, built["names"]["corner"], built["names"]["other"], "PLate")
        res, _ = self.failedOpen("rename-open", path, then="fix")
        then = res["then"]
        valid, off, other = then["points"]["PLate"]
        report = then["objects"]["PLate"].get("report", [])
        silent = valid and other < 1e-6 and not ({"broken", "guessed"} & set(report))
        self.assertFalse(silent, (then["points"]["PLate"], then["objects"]["PLate"]))

    def testAFailedSpreadsheetOutsideTheShape(self):
        # K-j: a Spreadsheet in error that the sketch's expression reads is no input of any shape:
        # the migration runs as in the clean case
        path, _ = self.saved("sheet", sheet=True)
        res = self.open("sheet-open", path)["open"]
        for name in ("PLate", "PNext", "PBase"):
            self.assertEqual(res["points"][name][:2], [True, 0.0], res["points"])


if __name__ == "__main__":
    unittest.main()
