# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1385, design Q): a naming migration of a file whose saved values its expressions
# disagree with (a VarSet rewritten in the file, then opened under a forced migration). The
# expression's first run since the open moves a restored value: an edit, so the migration's place
# picks are vetoed and the references break instead of being kept on the wrong peg. Designed model
# only: FilletNotchCreaseRefs's gable roof with square pegs, saved with
# FREECAD_TEST_FILLET_NO_VERTEX_MITRE (OCCT's corner blends, as before fork PR 646).

import json
import os
import shutil
import subprocess
import tempfile
import unittest

# ops#1385 review r1 (the slide): two pegs from one sketch whose Placement.Base.x is a VarSet's
# Shift, Points on peg B's crease vertices and, as voters, on two of peg A's blend vertices. The
# file is saved blended with Shift 0 and brought back with Shift 60 written into Document.xml (an
# edit no restore touch shows: the expression first runs in the recompute), so the migration's
# recompute moves both pegs by 60, peg A onto peg B's old place. MM_BUILD saves it; MM_FILE reopens it and
# writes each Point's reference status.
_SLIDE_CHILD = """\
import json, os, traceback
import FreeCAD
import Part
V = FreeCAD.Vector
out = os.environ["MM_OUT"]
# MM_LAYOUT (json): the slab's half length, the pegs of a sketch that never moves and of the one
# Shift moves, and the Points (name: vertex); by default two moving pegs, A and B
LAYOUT = json.loads(os.environ.get("MM_LAYOUT") or "null") or {
    "half": 120.0,
    "static": [],
    "moving": [-30.0, 30.0],
    "points": {
        "B1": (46.82138, 0.0, 2.5),
        "B2": (13.17862, 0.0, 2.5),
        "B3": (40.0, 0.0, 7.329469),
        "B4": (20.0, 0.0, 7.329469),
        "A1": (-42.12792, -4.69346, 2.265327),
        "A2": (-17.87208, -4.69346, 2.265327),
    },
}
POINTS = LAYOUT["points"]
ALLX = list(LAYOUT["static"]) + list(LAYOUT["moving"])

def pegSketch(body, name, xs):
    sk = body.newObject("Sketcher::SketchObject", name)
    sk.Placement = FreeCAD.Placement(V(0, 0, -5), FreeCAD.Rotation())
    for xc in xs:
        pts = [V(xc + 10, 0, 0), V(xc, 10, 0), V(xc - 10, 0, 0), V(xc, -10, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
    return sk

def build(path):
    doc = FreeCAD.newDocument("MitreSlide")
    params = doc.addObject("App::VarSet", "Params")
    params.addProperty("App::PropertyFloat", "Shift", "Base")
    params.Shift = 0.0
    def profile(x):
        return [V(x, -50, -20), V(x, 50, -20), V(x, 50, 0), V(x, 0, 2.5), V(x, -50, 0)]
    a, b = profile(-LAYOUT["half"]), profile(LAYOUT["half"])
    faces = [Part.Face(Part.makePolygon(p + [p[0]])) for p in (a, b)]
    for k in range(5):
        q = [a[k], a[(k + 1) % 5], b[(k + 1) % 5], b[k]]
        faces.append(Part.Face(Part.makePolygon(q + [q[0]])))
    slab = Part.Solid(Part.Shell(faces))
    if slab.Volume < 0:
        slab.reverse()
    base = doc.addObject("Part::Feature", "Slab")
    base.Shape = slab
    body = doc.addObject("PartDesign::Body", "Body")
    body.BaseFeature = base
    if LAYOUT["static"]:
        pad0 = body.newObject("PartDesign::Pad", "PadStatic")
        pad0.Profile = pegSketch(body, "Static", LAYOUT["static"])
        pad0.Length = 45
        doc.recompute()
    sk = pegSketch(body, "Pegs", LAYOUT["moving"])
    sk.setExpression(".Placement.Base.x", "Params.Shift")
    pad = body.newObject("PartDesign::Pad", "Pad")
    pad.Profile = sk
    pad.Length = 45
    doc.recompute()
    edges = ["Edge%d" % (i + 1) for i, e in enumerate(pad.Shape.Edges)
             if all(min(abs(v.Point.x - xc) for xc in ALLX) + abs(v.Point.y) <= 10 + 1e-6
                    and -1e-6 <= v.Point.z < 39 for v in e.Vertexes)]
    fillet = body.newObject("PartDesign::Fillet", "Fillet")
    fillet.Base = (pad, edges)
    fillet.Radius = 5.0
    doc.recompute()
    found = {}
    for name, at in POINTS.items():
        hits = [i for i, v in enumerate(fillet.Shape.Vertexes) if (v.Point - V(*at)).Length < 1e-4]
        found[name] = len(hits)
        if len(hits) != 1:
            continue
        point = body.newObject("PartDesign::Point", name)
        point.AttachmentSupport = [(fillet, "Vertex%d" % (hits[0] + 1))]
        point.MapMode = "Vertex"
    doc.recompute()
    doc.saveAs(path)
    return {"edges": len(edges), "found": found, "valid": fillet.isValid()}

def reopen(path):
    doc = FreeCAD.openDocument(path)
    res = {"datums": {}, "broken": {}}
    for name in POINTS:
        obj = doc.getObject(name)
        res["datums"][name] = obj.isValid()
        res["broken"][name] = any(row["status"] == "broken"
                                  for row in FreeCAD.getReferenceReport(obj))
    return res

try:
    if os.environ.get("MM_BUILD"):
        result = build(os.environ["MM_BUILD"])
    else:
        result = reopen(os.environ["MM_FILE"])
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
except Exception:
    with open(out + ".error", "w", encoding="utf-8") as fh:
        fh.write(traceback.format_exc())
os._exit(0)
"""


class TestMitreVeto(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="mitre-veto-")
        self.addCleanup(shutil.rmtree, self.work, True)

    def child(self, tag, env, source, layout=None):
        from PartDesignTests.TestNamingDump import _freecadCmd

        script = os.path.join(self.work, "child.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(source)
        out = os.path.join(self.work, tag + ".json")
        full = dict(os.environ)
        for key in (
            "FREECAD_TEST_NAMING_REVISION_OFFSET",
            "FREECAD_TEST_FILLET_NO_VERTEX_MITRE",
            "MM_BUILD",
            "MM_FILE",
            "MM_LAYOUT",
        ):
            full.pop(key, None)
        full.update(env)
        if layout:
            full["MM_LAYOUT"] = json.dumps(layout)
        full["MM_OUT"] = out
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

    def testAnEditThatMovesTheCornerKeepsTheVeto(self):
        # Review r1's ReviewSlide: the slide moves peg A onto peg B's old place. The sketch's
        # expression moves its restored x in the migration's recompute: an edit (design Q), so
        # peg B's crease Points break instead of being kept on peg A's crease vertices there
        forced = self.slide("slide")
        for name in ("B1", "B2", "B3", "B4"):
            self.assertTrue(forced["broken"][name], (name, forced))

    def slide(self, tag, layout=None, edges=9):
        """Saves the slide model blended with Shift 0, writes Shift 60 into the file and reopens it
        under a forced migration with the mitre: the Points' reference status."""
        import re
        import zipfile

        path = os.path.join(self.work, tag + ".FCStd")
        built = self.child(
            tag + "-build",
            {"MM_BUILD": path, "FREECAD_TEST_FILLET_NO_VERTEX_MITRE": "1"},
            _SLIDE_CHILD,
            layout,
        )
        # Each peg's four roof edges and the ridge between the pegs
        if edges is not None:
            self.assertEqual(built["edges"], edges, built)
        self.assertTrue(built["valid"], built)
        self.assertEqual(set(built["found"].values()), {1}, built)
        with zipfile.ZipFile(path) as archive:
            files = {i.filename: archive.read(i.filename) for i in archive.infolist()}
        xml, n = re.subn(
            r'(<Property name="Shift" type="App::PropertyFloat"[^>]*>\s*<Float value=")[^"]*(")',
            r"\g<1>60.0\g<2>",
            files["Document.xml"].decode("utf-8"),
        )
        self.assertEqual(n, 1)
        files["Document.xml"] = xml.encode("utf-8")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        return self.child(
            tag + "-forced",
            {"MM_FILE": path, "FREECAD_TEST_NAMING_REVISION_OFFSET": "1"},
            _SLIDE_CHILD,
            layout,
        )

    def testASavedValueAnExpressionMovesIsAnEdit(self):
        # Review r2's R2StaticVoters and R2StaticNoVoters (design Q, ops#1385): peg A (x -100, its
        # own sketch) never moves; Shift moves pegs B and C (x -20, +40) by 60, B onto C's old
        # place. No restore touch shows it: the sketch's expression first runs in the migration's
        # recompute, against the saved x it disagrees with, which is an edit. C's crease Points
        # break (C, now at x 100, has no rounds) instead of being kept on B's crease vertices at C's
        # old place, with or without voters on A's blend vertices
        crease = {
            "C1": (56.82138, 0.0, 2.5),
            "C2": (23.17862, 0.0, 2.5),
            "C3": (50.0, 0.0, 7.329469),
            "C4": (30.0, 0.0, 7.329469),
        }
        voters = {"A1": (-112.12792, -4.69346, 2.265327), "A2": (-87.87208, -4.69346, 2.265327)}
        for tag, points in (("static-voters", dict(crease, **voters)), ("static", crease)):
            layout = {"half": 160.0, "static": [-100.0], "moving": [-20.0, 40.0], "points": points}
            # The three pegs' roof edges and the ridge between them
            forced = self.slide(tag, layout, edges=None)
            for name in crease:
                self.assertTrue(forced["broken"][name], (tag, name, forced))

if __name__ == "__main__":
    unittest.main()
