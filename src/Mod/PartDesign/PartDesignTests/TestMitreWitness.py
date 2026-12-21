# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1385): a naming migration of a file saved before fork PR 646 mitred a fillet's
# corners. The references that the mitre leaves with nothing at their place (the corner blend, its
# vertices, the rounds whose ends moved to the crease) are the fillet's own change, recorded in its
# map: they no longer veto the migration's place picks, so the crease vertices bind as they do in
# a normal open. Designed model only: FilletNotchCreaseRefs's gable roof and square peg (the compat
# corpus's model), saved with FREECAD_TEST_FILLET_NO_VERTEX_MITRE (OCCT's corner blends).

import json
import os
import shutil
import subprocess
import tempfile
import unittest

# The child FreeCADCmd. MM_BUILD: builds the model and saves it there. MM_FILE: opens it (with
# FREECAD_TEST_NAMING_REVISION_OFFSET=1 the open's recompute is the naming migration; without it,
# the fillet is recomputed) and writes each datum's state and each reference's report status to
# MM_OUT.
_CHILD = """\
import json, os, traceback
import FreeCAD
import Part
V = FreeCAD.Vector
out = os.environ["MM_OUT"]
CORNERS = (V(10, 0, 2.5), V(-10, 0, 2.5))

def build(path):
    doc = FreeCAD.newDocument("MitreMigration")
    def profile(x):
        return [V(x, -50, -20), V(x, 50, -20), V(x, 50, 0), V(x, 0, 2.5), V(x, -50, 0)]
    a, b = profile(-50.0), profile(50.0)
    faces = [Part.Face(Part.makePolygon(p + [p[0]])) for p in (a, b)]
    for k in range(5):
        q = [a[k], a[(k + 1) % 5], b[(k + 1) % 5], b[k]]
        faces.append(Part.Face(Part.makePolygon(q + [q[0]])))
    slab = Part.Solid(Part.Shell(faces))
    if slab.Volume < 0:
        slab.reverse()
    square = [V(10, 0, -5), V(0, 10, -5), V(-10, 0, -5), V(0, -10, -5)]
    peg = Part.Face(Part.makePolygon(square + [square[0]])).extrude(V(0, 0, 45))
    notch = doc.addObject("Part::Feature", "Notch")
    notch.Shape = slab.fuse(peg).removeSplitter()
    body = doc.addObject("PartDesign::Body", "Body")
    body.BaseFeature = notch
    doc.recompute()
    tip = [o for o in body.Group if o.isDerivedFrom("PartDesign::FeatureBase")][0]
    edges = ["Edge%d" % (i + 1) for i, e in enumerate(tip.Shape.Edges)
             if all(abs(v.Point.x) + abs(v.Point.y) <= 10 + 1e-6 and -1e-6 <= v.Point.z < 39
                    for v in e.Vertexes)]
    fillet = body.newObject("PartDesign::Fillet", "Fillet")
    fillet.Base = (tip, edges)
    fillet.Radius = 5.0
    doc.recompute()
    shape = fillet.Shape
    for k, vertex in enumerate(shape.Vertexes):
        if min((vertex.Point - c).Length for c in CORNERS) > 8.0:
            continue
        point = body.newObject("PartDesign::Point", "Point%d" % (k + 1))
        point.AttachmentSupport = [(fillet, "Vertex%d" % (k + 1))]
        point.MapMode = "Vertex"
        for j, face in enumerate(shape.Faces):
            if isinstance(face.Surface, Part.Plane) or face.distToShape(vertex)[0] > 1e-7:
                continue
            plane = body.newObject("PartDesign::Plane", "PlT%d_%d" % (k + 1, j + 1))
            plane.AttachmentSupport = [(fillet, "Face%d" % (j + 1)), (fillet, "Vertex%d" % (k + 1))]
            plane.MapMode = "TangentPlane"
    doc.recompute()
    doc.saveAs(path)
    if os.environ.get("MM_STALE"):
        # G6/G15: the fillet's radius rewritten after its result was saved: the file holds the
        # result of 5 with a radius of 5.5 (the witness rebuilds at 5.5 and differs)
        fillet.Radius = 5.5
        doc.save()
    return {"edges": len(edges), "faces": len(shape.Faces), "valid": fillet.isValid(),
            "datums": sorted(o.Name for o in doc.Objects if o.Name.startswith(("Point", "PlT")))}

def reopen(path):
    doc = FreeCAD.openDocument(path)
    # The migration recomputes at the open; a normal open, which doesn't, has its fillet rebuilt
    # (mitred now) with what depends on it. A second recompute after the migration would solve
    # the references it broke again, outside the migration.
    if not os.environ.get("FREECAD_TEST_NAMING_REVISION_OFFSET"):
        doc.getObject("Fillet").touch()
        doc.recompute()
    fillet = doc.getObject("Fillet")
    res = {"faces": len(fillet.Shape.Faces), "datums": {}, "refs": {}}
    for obj in doc.Objects:
        if not obj.Name.startswith(("Point", "PlT")):
            continue
        res["datums"][obj.Name] = obj.isValid()
        for row in FreeCAD.getReferenceReport(obj):
            res["refs"]["%s[%d]" % (obj.Name, row["index"])] = row["status"] == "broken"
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


class TestMitreWitness(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="mitre-veto-")
        self.addCleanup(shutil.rmtree, self.work, True)

    def child(self, tag, env):
        from PartDesignTests.TestNamingDump import _freecadCmd

        script = os.path.join(self.work, "child.py")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write(_CHILD)
        out = os.path.join(self.work, tag + ".json")
        full = dict(os.environ)
        for key in (
            "FREECAD_TEST_NAMING_REVISION_OFFSET",
            "FREECAD_TEST_FILLET_NO_VERTEX_MITRE",
            "MM_BUILD",
            "MM_FILE",
            "MM_STALE",
        ):
            full.pop(key, None)
        full.update(env)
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
            result = json.load(fh)
        result["_log"] = log
        return result

    def testForcedMigrationKeepsTheCreaseVertices(self):
        path = os.path.join(self.work, "blended.FCStd")
        built = self.child(
            "build", {"MM_BUILD": path, "FREECAD_TEST_FILLET_NO_VERTEX_MITRE": "1"}
        )
        self.assertEqual(built["edges"], 4, built)
        self.assertTrue(built["valid"], built)
        normal = self.child("normal", {"MM_FILE": path})
        forced = self.child(
            "forced", {"MM_FILE": path, "FREECAD_TEST_NAMING_REVISION_OFFSET": "1"}
        )
        # Saved blended, reopened mitred: the corner blends are gone (fewer faces)
        self.assertGreater(built["faces"], normal["faces"], (built, normal))
        self.assertEqual(normal["faces"], forced["faces"])
        # The normal open binds some vertex datums (the crease vertices, PlaceVerdict::
        # MitreReplaced) and breaks others (the blends' own): the model shows both
        kept = [n for n, ok in normal["datums"].items() if ok and n.startswith("Point")]
        lost = [n for n, ok in normal["datums"].items() if not ok]
        self.assertTrue(kept, normal)
        self.assertTrue(lost, normal)
        # The forced migration: the mitre's losses don't veto the place picks, so every vertex
        # datum and every reference the solver re-derives comes out as in the normal open (before
        # ops#1385 the crease vertices broke too). A TangentPlane on a round is not compared: the
        # normal open keeps the round by its name, which the migration's rule 3 doesn't trust
        # where the mitre moved its index (both before and after ops#1385)
        points = lambda result: {n: ok for n, ok in result["datums"].items() if n.startswith("Point")}
        self.assertEqual(points(forced), points(normal))
        keptRefs = sorted(r for r, broken in normal["refs"].items() if not broken)
        self.assertEqual(
            sorted(r for r, broken in forced["refs"].items() if not broken), keptRefs
        )

    def testStaleFilletKeepsTheVeto(self):
        # G6/G15 (ops#1385 rule G-c): the radius in the file is not the one its saved result was
        # built with, so the build without the mitres differs from that result: no witness, and
        # the mitre's losses veto the migration's place picks as before
        path = os.path.join(self.work, "stale.FCStd")
        built = self.child(
            "build",
            {"MM_BUILD": path, "MM_STALE": "1", "FREECAD_TEST_FILLET_NO_VERTEX_MITRE": "1"},
        )
        self.assertTrue(built["valid"], built)
        forced = self.child(
            "forced", {"MM_FILE": path, "FREECAD_TEST_NAMING_REVISION_OFFSET": "1"}
        )
        # Every vertex datum broken, the crease vertices the witness would have kept included
        points = {n: ok for n, ok in forced["datums"].items() if n.startswith("Point")}
        self.assertTrue(points, forced)
        self.assertFalse(any(points.values()), points)


if __name__ == "__main__":
    unittest.main()
