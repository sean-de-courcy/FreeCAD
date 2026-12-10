# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

"""Units of Part's CompatRecord (FreeCAD-CH ops#343): what the record must see in shapes, values
and names that no corpus model holds yet, so that the reopen gate can't miss a change there.
Designed shapes only."""

import json
import math
import os
import shutil
import tempfile
import unittest

import FreeCAD as App
import Part
from FreeCAD import Vector as V

import CompatRecord


class TestCompatRecord(unittest.TestCase):
    def setUp(self):
        self.docs = []
        self.folder = None

    def tearDown(self):
        for doc in reversed(self.docs):
            App.closeDocument(doc.Name)
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)

    def newDocument(self, name):
        doc = App.newDocument(name)
        self.docs.append(doc)
        return doc

    def recordOf(self, shape):
        """The record of a document holding the shape in a Part::Feature named Shape"""
        doc = self.newDocument("CompatRecordShape")
        doc.addObject("Part::Feature", "Shape").Shape = shape
        doc.recompute()
        rec = CompatRecord.record(doc)
        App.closeDocument(doc.Name)
        self.docs.remove(doc)
        return rec

    def differences(self, a, b):
        lines, _ = CompatRecord.compare(a, b, "recompute")
        return [line for line in lines if not line.startswith("Shape.id")]

    def testSolidBesideAnInfinitePlaneIsRecordedInFull(self):
        # A compound of a box and an infinite plane (a Part::Compound holding a datum plane, a
        # binder of a datum and a solid): the box's volume, area, box, centre and names are
        # recorded, the plane counted. Recorded as an infinite shape, the box's move was unseen
        plane = Part.Face(Part.Plane(V(0, 0, 5), V(0, 0, 1)))
        rec = self.recordOf(Part.Compound([Part.makeBox(10, 20, 30), plane]))
        shape = rec["objects"]["Shape"]["shape"]
        self.assertNotIn("infinite", shape)
        self.assertEqual(shape["unbounded"], 1)
        self.assertAlmostEqual(shape["volume"], 6000)
        self.assertAlmostEqual(shape["area"], 2200)
        for value, expected in zip(shape["box"] + shape["centre"], [0, 0, 0, 10, 20, 30, 5, 10, 15]):
            self.assertAlmostEqual(value, expected)
        names = rec["objects"]["Shape"]["names"]
        plane = "Face infinite n=(0.0000,0.0000,1.0000) d=5.0000 : "
        self.assertTrue([line for line in names if line.startswith(plane)])
        self.assertFalse([line for line in names if "e+" in line])
        moved = self.recordOf(Part.Compound([Part.makeBox(10, 20, 30, V(1, 0, 0)), plane]))
        self.assertTrue(self.differences(rec, moved))

    def testDegenerateEdgeIsKeyedByItsVertex(self):
        # ops#538: a cone's apex edge has zero length, so no defined centre of mass: OCCT gives
        # (0, 0, 0) for it here, and gen0-macos/HoleFeature's apex edge read as (10, 10, 10) on
        # Windows and as its vertex on macOS. It is keyed (and named) at its vertex, the apex at
        # (3, 4, 15), away from the origin so an undefined centre can't match it by chance.
        cone = Part.makeCone(5, 0, 10, V(3, 4, 5))
        apex = [e for e in cone.Edges if e.Length < 1e-7]
        self.assertEqual(len(apex), 1)
        for actual, expected in zip(CompatRecord.elementKey(apex[0])["centre"], (3, 4, 15)):
            self.assertAlmostEqual(actual, expected, places=9)
        names = self.recordOf(cone)["objects"]["Shape"]["names"]
        apexLine = "Edge c=(3.0000,4.0000,15.0000) m=0.0000"
        self.assertTrue(any(line.startswith(apexLine) for line in names), names)
        # an edge with a length keeps its centre of mass
        rim = [e for e in cone.Edges if abs(e.Length - 10 * 3.141592653589793) < 1e-9]
        self.assertEqual(len(rim), 1)
        for actual, expected in zip(CompatRecord.elementKey(rim[0])["centre"], (3, 4, 5)):
            self.assertAlmostEqual(actual, expected, places=9)

    def testInfinitePlaneIsRecordedWithItsPlane(self):
        # An infinite plane on an object other than a datum (a binder of a datum plane): its
        # position is in no property of its own, so the record keeps the plane
        rec = self.recordOf(Part.Face(Part.Plane(V(0, 0, 5), V(0, 0, 1))))
        shape = rec["objects"]["Shape"]["shape"]
        self.assertTrue(shape["infinite"])
        self.assertEqual(shape["plane"], {"normal": [0.0, 0.0, 1.0], "offset": 5.0})
        moved = self.recordOf(Part.Face(Part.Plane(V(0, 0, 6), V(0, 0, 1))))
        self.assertTrue(self.differences(rec, moved))

    def testPlainPythonDataIsRecordedByItsContent(self):
        # A PropertyPythonObject holding plain data: its content, not "builtins.dict" (a dict's
        # __getstate__() is None on Python 3.11+, so its content went unseen)
        def recorded(data):
            doc = self.newDocument("CompatRecordData")
            obj = doc.addObject("App::FeaturePython", "Holder")
            obj.addProperty("App::PropertyPythonObject", "Data")
            obj.Data = data
            rec = CompatRecord.record(doc)
            App.closeDocument(doc.Name)
            self.docs.remove(doc)
            return rec

        rec = recorded({"b": [1, 2.5], "a": "x"})
        kind, value = rec["objects"]["Holder"]["props"]["Data"]
        self.assertEqual(kind, "App::PropertyPythonObject")
        self.assertEqual(value, {"a": "x", "b": [1, 2.5]})
        self.assertEqual(CompatRecord.opaqueValues(rec), [])
        lines, _ = CompatRecord.compare(rec, recorded({"b": [1, 2.5], "a": "y"}), "recompute")
        self.assertTrue([line for line in lines if line.startswith("Holder.Data")])

    def testReferenceToAnInfiniteFace(self):
        # A reference to a datum plane's face (DatumPlane:Face1), and to an infinite cylinder:
        # keyed by the surface's type, and a plane by its normal and offset
        doc = self.newDocument("CompatRecordRefs")
        body = doc.addObject("PartDesign::Body", "Body")
        datum = body.newObject("PartDesign::Plane", "DatumPlane")
        datum.MapMode = "Deactivated"
        datum.Placement = App.Placement(V(0, 0, 7), App.Rotation())
        cylinder = doc.addObject("Part::Feature", "Cylinder")
        cylinder.Shape = Part.Face(Part.Cylinder())
        holder = doc.addObject("App::FeaturePython", "Holder")
        holder.addProperty("App::PropertyLinkSubList", "Refs")
        holder.Refs = [(datum, ["Face1"]), (cylinder, ["Face1"])]
        doc.recompute()
        refs = CompatRecord.record(doc)["objects"]["Holder"]["refs"]
        plane = refs["Refs[0]"]["key"]
        self.assertEqual(plane["kind"], "Face")
        self.assertTrue(plane["infinite"])
        self.assertEqual(plane["surface"], "Plane")
        self.assertAlmostEqual(abs(plane["normal"][2]), 1.0)
        self.assertAlmostEqual(abs(plane["offset"]), 7.0)
        tube = refs["Refs[1]"]["key"]
        self.assertTrue(tube["infinite"])
        self.assertEqual(tube["surface"], "Cylinder")

    def testOtherDocumentsTagsAreMasked(self):
        # A link across documents names its elements with the other document's object ids: masked
        # as `{stem#Name}`, as the document's own are as `{Name}`, so a regeneration (new ids)
        # doesn't rewrite them
        self.folder = tempfile.mkdtemp(prefix="CompatRecord")
        part = self.newDocument("CompatRecordPart")
        box = part.addObject("Part::Box", "Box")
        part.recompute()
        part.saveAs(os.path.join(self.folder, "PartFile.FCStd"))
        assembly = self.newDocument("CompatRecordAssembly")
        assembly.saveAs(os.path.join(self.folder, "AssemblyFile.FCStd"))
        link = assembly.addObject("App::Link", "Link")
        link.LinkedObject = box
        assembly.recompute()
        masker = CompatRecord._Masker(assembly)
        if str(box.ID) not in {str(obj.ID) for obj in assembly.Objects}:
            self.assertEqual(masker.tag(str(box.ID)), "{PartFile#Box}")
            self.assertEqual(masker.tag("-" + str(box.ID)), "{-PartFile#Box}")
        self.assertEqual(masker.tag(str(link.ID)), "{Link}")


class TestCompatDeltas(unittest.TestCase):
    """A generation's delta file (beta-compatibility 3.5, ops#640 SC7): an intended change of a
    float, the record's old value and the build's new one, each within the entry's tolerance;
    anything else still a difference. Records of a designed box, scaled by hand."""

    def setUp(self):
        doc = App.newDocument("CompatDeltaBox")
        try:
            doc.addObject("Part::Feature", "Shape").Shape = Part.makeBox(2, 3, 4)
            doc.recompute()
            self.old = CompatRecord.record(doc)
        finally:
            App.closeDocument(doc.Name)
        self.new = json.loads(
            json.dumps(self.old)
        )
        self.volume = self.old["objects"]["Shape"]["shape"]["volume"]  # 24 within 1e-15
        self.new["objects"]["Shape"]["shape"]["volume"] = self.volume * (1 + 1e-6)

    def lines(self, deltas, actual=None, allDeltas=True):
        lines, _ = CompatRecord.compare(
            self.old, actual or self.new, "recompute", deltas=deltas, allDeltas=allDeltas
        )
        return lines

    def testWithoutADeltaTheChangeIsRed(self):
        self.assertEqual(
            [line.split(":")[0] for line in self.lines(None)], ["Shape.shape.volume"]
        )

    def testTheDeltaMadeOfTheChangeHoldsIt(self):
        entries, others = CompatRecord.deltaEntries(self.old, self.new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(list(entries), ["Shape.shape.volume"])
        self.assertEqual(entries["Shape.shape.volume"]["old"], self.volume)
        self.assertEqual(self.lines(entries), [])

    def testANewValueOffTheDeltaIsRed(self):
        entries, _ = CompatRecord.deltaEntries(self.old, self.new, "recompute")
        wrong = json.loads(
            json.dumps(self.new)
        )
        wrong["objects"]["Shape"]["shape"]["volume"] = self.volume * (1 + 2e-6)
        self.assertEqual(len(self.lines(entries, wrong)), 1)
        self.assertIn("the delta's new value", self.lines(entries, wrong)[0])
        # within the entry's own tolerance it holds (another platform's spread)
        wrong["objects"]["Shape"]["shape"]["volume"] = self.volume * (1 + 1e-6) * (1 + 1e-11)
        self.assertEqual(self.lines(entries, wrong), [])

    def testADeltaOnAnotherOldValueIsRed(self):
        entries = {"Shape.shape.volume": {"old": 25.0, "new": self.volume * (1 + 1e-6), "rel": 1e-9}}
        self.assertIn("the delta's old value", self.lines(entries)[0])

    def testAStaleDeltaIsRedUnlessNotAllAreCompared(self):
        entries, _ = CompatRecord.deltaEntries(self.old, self.new, "recompute")
        entries["Gone.shape.area"] = {"old": 1.0, "new": 2.0, "rel": 1e-9}
        self.assertEqual(self.lines(entries), ["Gone.shape.area: a delta entry that nothing compared"])
        self.assertEqual(self.lines(entries, allDeltas=False), [])

    def testADeltaFileReads(self):
        folder = tempfile.mkdtemp(prefix="compat-delta-")
        try:
            path = os.path.join(folder, "Model.delta.json")
            body = {
                "format": 1,
                "issue": "ops#640",
                "label": "compat-change",
                "approved": "test",
                "why": "test",
                "changes": {"Model": {"Shape.shape.volume": {"old": 24.0, "new": 24.1}}},
            }
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(body))
            self.assertEqual(
                CompatRecord.loadDeltas(folder, "Model"), body["changes"]
            )
            self.assertEqual(CompatRecord.loadDeltas(folder, "Other"), {})
            body["label"] = "accepted"
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(body))
            with self.assertRaises(ValueError):
                CompatRecord.loadDeltas(folder, "Model")
        finally:
            shutil.rmtree(folder, ignore_errors=True)


def assertHeldVerbatim(tc, entries, others, name):
    """FreeCAD-CH (ops#1377, c909): the object's names change is held by a gone/new entry only (no
    lines, merges or carried group), and no names line of the object stays red with it."""
    entry = entries.get(f"{name}.names")
    tc.assertIsNotNone(entry, entries)
    tc.assertEqual(set(entry) & set(CompatRecord.NAMES_GROUP_KEYS), set(), entry)
    tc.assertIs(entry.get("exact"), True)
    tc.assertTrue(entry["gone"] or entry["new"], entry)
    tc.assertFalse([l for l in others if l.startswith(f"{name}.names")], others)
    return entry


class TestCompatNamesMeasure(unittest.TestCase):
    """A names line's `m=` (an area or length printed beside the name) compares within
    CompatRecord.NAMES_MEASURE_REL, the rest of the line exactly; and a difference a delta can't
    hold stops make_delta (the coordinator's ruling c742, ops#640)."""

    LINE = "Face c=(1.0000,2.0000,3.0000) m={} : _;_;{{Box}};MLN;26;F;0;_;_"

    def records(self, newMeasure, newName=None):
        old = {"objects": {"Body": {"type": "PartDesign::Body", "names": [
            self.LINE.format("10.0000"), "Vertex c=(0.0000,0.0000,0.0000) m=0.0000 : -"]}}}
        new = json.loads(json.dumps(old))
        line = self.LINE.format(newMeasure)
        new["objects"]["Body"]["names"][0] = newName and line.replace("{Box}", newName) or line
        return old, new

    def lines(self, old, new):
        return CompatRecord.compare(old, new, "recompute")[0]

    def testAMeasureWithinTheToleranceMatches(self):
        self.assertEqual(self.lines(*self.records("10.0020")), [])  # 2e-4 relative

    def testAMeasureBeyondTheToleranceIsRed(self):
        lines = self.lines(*self.records("10.0200"))  # 2e-3 relative
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Body.names: 1 lines gone, 1 new"), lines[0])

    def testTheRestOfTheLineIsExact(self):
        self.assertEqual(len(self.lines(*self.records("10.0000", "Cylinder"))), 1)

    def testEqualLinesCountedDifferentlyAreRed(self):
        old, new = self.records("10.0000")
        new["objects"]["Body"]["names"].append(new["objects"]["Body"]["names"][0])
        self.assertEqual(CompatRecord.unmatchedNameLines(
            old["objects"]["Body"]["names"], new["objects"]["Body"]["names"]),
            ([], [self.LINE.format("10.0000")]))

    def testMakeDeltaWritesANamesChangeAsANamesEntry(self):
        # FreeCAD-CH (ops#1377): it stopped here before; a name that changes is now a gone/new
        # names entry (a measure alone that moves is a pairs entry: TestCompatNamesDelta)
        from PartDesignTests.Compat import make_delta
        import contextlib
        import io

        old, new = self.records("10.0000", "Cylinder")
        folder = tempfile.mkdtemp(prefix="compat_make_delta_")
        try:
            report, corpus = os.path.join(folder, "report"), os.path.join(folder, "corpus")
            os.makedirs(report)
            os.makedirs(os.path.join(corpus, "gen1"))
            stem = "gen1-Model-alone.recompute.Doc"
            for rec, kind in ((old, "expected"), (new, "actual")):
                with open(os.path.join(report, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                    json.dump(rec, fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = make_delta.main([report, corpus, "--issue", "ops#640", "--label",
                                        "compat-neutral", "--approved", "test", "--why", "test"])
            self.assertEqual(code, 0, out.getvalue())
            with open(os.path.join(corpus, "gen1", "Model.delta.json"), encoding="utf-8") as fh:
                entry = json.load(fh)["changes"]["Doc"]["Body.names"]
            self.assertEqual(entry, {"exact": True, "gone": old["objects"]["Body"]["names"][:1],
                                     "new": new["objects"]["Body"]["names"][:1], "passes": ["recompute"]})
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatNamesDelta(unittest.TestCase):
    """A names entry (ops#1216, c909 under R3): elements that keep their names at another centre
    or measure (a chamfer cut deeper) are an intended change line by line, the same name text at
    the new place; a name that appears, goes or changes stays red. Designed records."""

    FACE = "Face c=(1.0000,2.0000,{z}) m={m} : _;_;{{Chamfer}};CHF;0;F;0;GEN;_"
    EDGE = "Edge c=(0.0000,{y},3.0000) m={m} : _;_;{{Chamfer}};CHF;0;E;0;UPP;_"
    KEPT = "Vertex c=(0.0000,0.0000,0.0000) m=0.0000 : _;_;{Box};MLN;1;V;0;_;_"

    def records(self):
        old = {"objects": {"Chamfer": {"type": "PartDesign::Chamfer", "names": sorted([
            self.FACE.format(z="3.0000", m="8.5842"), self.EDGE.format(y="1.0000", m="6.9952"),
            self.KEPT])}}}
        new = json.loads(json.dumps(old))
        new["objects"]["Chamfer"]["names"] = sorted([
            self.FACE.format(z="2.9500", m="8.0771"), self.EDGE.format(y="1.0069", m="7.0146"),
            self.KEPT])
        return old, new

    def lines(self, old, new, deltas=None, names=True, allDeltas=True):
        return CompatRecord.compare(old, new, "recompute", names=names, deltas=deltas,
                                    allDeltas=allDeltas)[0]

    def testWithoutTheEntryTheMoveIsRed(self):
        lines = self.lines(*self.records())
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Chamfer.names: 2 lines gone, 2 new"), lines[0])

    def testTheEntryMadeOfTheMoveHoldsIt(self):
        old, new = self.records()
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(list(entries), ["Chamfer.names"])
        self.assertEqual(entries["Chamfer.names"]["lines"], [
            [self.EDGE.format(y="1.0000", m="6.9952"), self.EDGE.format(y="1.0069", m="7.0146")],
            [self.FACE.format(z="3.0000", m="8.5842"), self.FACE.format(z="2.9500", m="8.0771")]])
        self.assertEqual(self.lines(old, new, entries), [])

    def testTheNewLineComparesAsAnyNamesLine(self):
        # the other platform's build: the same name, its measure within NAMES_MEASURE_REL and its
        # centre on the rounding edge, holds; a new place beyond those is red
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        other = json.loads(json.dumps(new))
        other["objects"]["Chamfer"]["names"] = sorted([
            self.FACE.format(z="2.9501", m="8.0775"), self.EDGE.format(y="1.0069", m="7.0146"),
            self.KEPT])
        self.assertEqual(self.lines(old, other, entries), [])
        other["objects"]["Chamfer"]["names"][1] = self.FACE.format(z="2.9400", m="8.0771")
        self.assertEqual(len(self.lines(old, other, entries)), 1)

    def testAnEntryOnAnotherOldLineIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        old["objects"]["Chamfer"]["names"] = sorted([
            self.FACE.format(z="3.0100", m="8.5842"), self.EDGE.format(y="1.0000", m="6.9952"),
            self.KEPT])
        lines = self.lines(old, new, entries)
        self.assertTrue(any("Chamfer.names (the delta's old line)" in l for l in lines), lines)

    def testAStaleEntryIsRedUnlessNotAllAreCompared(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        same = json.loads(json.dumps(old))
        lines = self.lines(old, same, entries)
        self.assertTrue(any("Chamfer.names: " in l and "lines gone" in l for l in lines), lines)
        entries["Gone.names"] = entries["Chamfer.names"]
        self.assertIn("Gone.names: a delta entry that nothing compared", self.lines(old, new, entries))
        self.assertEqual(self.lines(old, new, entries, allDeltas=False), [])

    def testAPassWithoutNamesSetsTheEntryAside(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(self.lines(old, new, entries, names=False), [])

    def testANameThatChangesIsNoEntry(self):
        old, new = self.records()
        names = new["objects"]["Chamfer"]["names"]
        names[:] = sorted(l.replace("{Chamfer};CHF;0;F", "{Chamfer};CHF;1;F") for l in names)
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        # FreeCAD-CH (ops#1377, c909): no pairs entry holds it; it is held only verbatim
        assertHeldVerbatim(self, entries, others, "Chamfer")

    def testANameThatAppearsOrGoesIsNoEntry(self):
        old, new = self.records()
        appeared = self.EDGE.format(y="9.0000", m="1.0000").replace(";E;0;", ";E;1;")
        new["objects"]["Chamfer"]["names"].append(appeared)
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        entry = assertHeldVerbatim(self, entries, others, "Chamfer")
        self.assertIn(appeared, entry["new"])

    def testAnEntryThatChangesTheNameIsRed(self):
        old, new = self.records()
        f = self.FACE.format(z="3.0000", m="8.5842")
        for pairs in ([[f, f.replace("CHF;0;F", "CHF;1;F")]], [[f, f]], [], [[f]], "x",
                      [[f, self.FACE.format(z="2.9500", m="8.0771")]] * 2):
            lines = self.lines(old, new, {"Chamfer.names": {"lines": pairs}})
            self.assertTrue(any("(a delta can't hold this change)" in l for l in lines), (pairs, lines))

    def testMakeDeltaWritesTheNamesEntry(self):
        from PartDesignTests.Compat import make_delta

        old, new = self.records()
        folder = tempfile.mkdtemp(prefix="compat_make_delta_names_")
        try:
            for passName, after in (("open", old), ("recompute", new), ("roundtrip", new)):
                stem = f"gen1-Model-ordered.{passName}.Doc"
                for rec, kind in ((old, "expected"), (after, "actual")):
                    with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            entry = make_delta.entryOf(found["gen1"]["Model"]["Doc"]["Chamfer.names"])
            self.assertEqual(entry["passes"], ["recompute", "roundtrip"])
            self.assertEqual(len(entry["lines"]), 2)
            # two passes that see the elements at different places stop it
            other = json.loads(json.dumps(new))
            other["objects"]["Chamfer"]["names"][1] = self.FACE.format(z="2.9400", m="8.0771")
            with open(os.path.join(folder, "gen1-Model-ordered.roundtrip.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(other, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("Chamfer.names's lines" in p for p in problems), problems)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatMergeNames(unittest.TestCase):
    """Merge and carried names entries (ops#1367, c909; notes/merge-names-entry-1367.md). Designed
    records, defined geometrically: a half-cylinder wall (r 10, h 20, angles 0 to pi) split at
    pi/3 into two faces, which a refine joins into one face; the split line (length h) vanishes,
    its end vertexes stay (a rib meets each rim there). Each piece's area is r*t*h and its centre
    lies at r*sin(t/2)/(t/2) from the axis on its mid angle, at z = h/2; the merged face's is the
    whole half's. A Hole built on the wall (BaseFeature) keeps its rim edge where it was, and its
    name, which held piece A's name one level down, now holds the merged face's."""

    R, H, SPLIT = 10.0, 20.0, math.pi / 3
    PAD = "_;_;{Pad};XTR;0;F;0;_;_"
    PIECE_A = PAD + "|_;_;{Wall};CUT;0;F;0of2;MOD;_"
    PIECE_B = PAD + "|_;_;{Wall};CUT;0;F;1of2;MOD;_"
    SPLIT_EDGE = "_;_;{Wall};CUT;0;E;0;GEN;_"
    KEPT = "Vertex c=(5.0000,8.6603,0.0000) m=0.0000 : _;_;{Wall};CUT;0;V;0;GEN;_"
    KEPT2 = "Vertex c=(5.0000,8.6603,20.0000) m=0.0000 : _;_;{Wall};CUT;0;V;1;GEN;_"
    RIM = "Edge c=(0.0000,0.0000,25.0000) m=12.5664 : "
    # piece A's name one level down (a "^" after each token), then the Hole's own section
    HOLE_OLD = ("_^;_^;{Pad}^;XTR^;0^;F^;0^;_^;_^|_^;_^;{Wall}^;CUT^;0^;F^;0of2^;MOD^;_^"
                ";_;{Hole};CUT;0;E;0;MOD;_")
    HOLE_NEW = "_^;_^;{Pad}^;XTR^;0^;F^;0^;_^;_^;_;{Hole};CUT;0;E;0;MOD;_"
    HOLE_FACE = "Face c=(0.0000,0.0000,25.0000) m=78.5398 : _;_;{Hole};CUT;0;F;0;GEN;_"

    @staticmethod
    def f(v):
        return CompatRecord._format(v)

    def face(self, a0, a1, name, area=None, dy=0.0):
        t = a1 - a0
        d = self.R * math.sin(t / 2) / (t / 2)
        mid = (a0 + a1) / 2
        m = self.R * t * self.H if area is None else area
        c = f"{self.f(d * math.cos(mid))},{self.f(d * math.sin(mid) + dy)},{self.f(self.H / 2)}"
        return f"Face c=({c}) m={self.f(m)} : {name}"

    def splitEdge(self):
        x, y = self.R * math.cos(self.SPLIT), self.R * math.sin(self.SPLIT)
        return f"Edge c=({self.f(x)},{self.f(y)},{self.f(self.H / 2)}) m={self.f(self.H)} : {self.SPLIT_EDGE}"

    def wallLines(self, merged):
        if merged:
            return [self.face(0, math.pi, n) for n in (self.PIECE_A, self.PIECE_B, self.PAD)]
        return [self.face(0, self.SPLIT, self.PIECE_A), self.face(self.SPLIT, math.pi, self.PIECE_B),
                self.splitEdge()]

    @staticmethod
    def obj(lines, counts, props=None, area=1000.0, volume=5000.0):
        return {"type": "PartDesign::Feature", "props": props or {}, "names": sorted(lines),
                "shape": {"type": "Solid", "counts": counts, "area": area, "volume": volume}}

    def records(self):
        hole = {"BaseFeature": ["App::PropertyLink", {"link": "Wall"}]}
        old = {"objects": {
            "Wall": self.obj(self.wallLines(False) + [self.KEPT, self.KEPT2], [1, 2, 1, 2]),
            "Hole": self.obj([self.RIM + self.HOLE_OLD, self.HOLE_FACE], [1, 1, 1, 0], hole)}}
        new = json.loads(json.dumps(old))
        new["objects"]["Wall"].update(names=sorted(self.wallLines(True) + [self.KEPT, self.KEPT2]),
                                      shape=dict(old["objects"]["Wall"]["shape"], counts=[1, 1, 0, 2]))
        new["objects"]["Hole"]["names"] = sorted([self.RIM + self.HOLE_NEW, self.HOLE_FACE])
        return old, new

    def lines(self, old, new, deltas=None):
        return CompatRecord.compare(old, new, "recompute", deltas=deltas)[0]

    def entries(self, old, new):
        return CompatRecord.deltaEntries(old, new, "recompute")

    def testTheDesignIsAMerge(self):
        # the geometric definition: the pieces' areas add up and their weighted centre is the half's
        old, new = self.records()
        group = {"old": sorted(self.wallLines(False)), "new": sorted(self.wallLines(True))}
        self.assertIsNone(CompatRecord.mergeProblem(group))

    def testAnUpstreamMergeHeldVerbatimTakesTheCarriedRenameWithIt(self):
        # FreeCAD-CH (688/692 merge): the wall's merge plus a renamed vertex no pair holds is
        # written verbatim; the hole's carried rename then has no merge entry upstream to trace to,
        # so it is written verbatim too, and the gate holds both
        old, new = self.records()
        renamed = self.KEPT2.replace(";V;1;GEN;", ";V;7;GEN;")
        new["objects"]["Wall"]["names"] = sorted(
            [l for l in new["objects"]["Wall"]["names"] if l != self.KEPT2] + [renamed])
        entries, others = self.entries(old, new)
        assertHeldVerbatim(self, entries, others, "Wall")
        assertHeldVerbatim(self, entries, others, "Hole")
        self.assertEqual(self.lines(old, new, entries), [])

    def testAGoneNewEntryWithAStrayKeyIsRed(self):
        old, new = self.records()
        renamed = self.KEPT2.replace(";V;1;GEN;", ";V;7;GEN;")
        new["objects"]["Wall"]["names"] = sorted(
            [l for l in new["objects"]["Wall"]["names"] if l != self.KEPT2] + [renamed])
        entries, _ = self.entries(old, new)
        entries["Wall.names"] = dict(entries["Wall.names"], old="x")
        self.assertTrue(any(l.startswith("Wall.names (a delta can't hold this change)")
                            for l in self.lines(old, new, entries)))

    def testWithoutTheEntriesTheMergeIsRed(self):
        lines = self.lines(*self.records())
        self.assertTrue(any(l.startswith("Wall.names") for l in lines), lines)
        self.assertTrue(any(l.startswith("Hole.names") for l in lines), lines)

    def testTheEntriesMadeOfTheMergeHoldIt(self):
        old, new = self.records()
        entries, others = self.entries(old, new)
        self.assertEqual(others, [])
        self.assertEqual(entries["Wall.names"], {"merges": [
            {"old": sorted(self.wallLines(False)), "new": sorted(self.wallLines(True))}]})
        self.assertEqual(entries["Hole.names"], {"carried": [
            {"old": [self.RIM + self.HOLE_OLD], "new": [self.RIM + self.HOLE_NEW]}]})
        self.assertEqual(self.lines(old, new, entries), [])

    def refused(self, old, new):
        entries, others = self.entries(old, new)
        self.assertTrue(others, entries)
        return entries, others

    def testAreasThatDontAddUpAreRefused(self):
        old, new = self.records()
        names = new["objects"]["Wall"]["names"]
        bigger = [self.face(0, math.pi, n, area=self.R * math.pi * self.H + 0.01)
                  for n in (self.PIECE_A, self.PIECE_B, self.PAD)]
        new["objects"]["Wall"]["names"] = sorted([s for s in names if not s.startswith("Face")] + bigger)
        entries, others = self.entries(old, new)
        assertHeldVerbatim(self, entries, others, "Wall")  # no merge group; verbatim (ops#1377)
        group = {"old": sorted(self.wallLines(False)), "new": sorted(bigger)}
        self.assertIn("add up", CompatRecord.mergeProblem(group))

    def testACentreOffTheWeightedMeanIsRefused(self):
        moved = [self.face(0, math.pi, n, dy=0.01) for n in (self.PIECE_A, self.PIECE_B, self.PAD)]
        group = {"old": sorted(self.wallLines(False)), "new": sorted(moved)}
        self.assertIn("centre", CompatRecord.mergeProblem(group))

    def testAPieceNameLostOrAStrayNameIsRefused(self):
        old, new = self.records()
        lost = {"old": sorted(self.wallLines(False)),
                "new": sorted(self.face(0, math.pi, n) for n in (self.PIECE_A, self.PAD))}
        self.assertIn("isn't on the new face", CompatRecord.mergeProblem(lost))
        stray = {"old": sorted(self.wallLines(False)),
                 "new": sorted(self.wallLines(True) + [self.face(0, math.pi, "_;_;{Other};XTR;0;F;0;_;_")])}
        self.assertIn("no shorter history", CompatRecord.mergeProblem(stray))

    def testAStrayVanishedEdgeIsRefused(self):
        # another edge that vanishes breaks the Euler balance of joining two faces
        old, new = self.records()
        stray = "Edge c=(-10.0000,0.0000,10.0000) m=20.0000 : _;_;{Wall};CUT;0;E;1;GEN;_"
        old["objects"]["Wall"]["names"] = sorted(old["objects"]["Wall"]["names"] + [stray])
        old["objects"]["Wall"]["shape"]["counts"] = [1, 2, 2, 2]
        entries, others = self.entries(old, new)
        assertHeldVerbatim(self, entries, others, "Wall")  # no merge group; verbatim (ops#1377)
        group = {"old": sorted(self.wallLines(False) + [stray]), "new": sorted(self.wallLines(True))}
        self.assertIn("vanish", CompatRecord.mergeProblem(group))

    def testKeyCollisionsAreRefused(self):
        # a third vertex printed at a kept vertex's key: a vanished twin could hide in its partner
        old, new = self.records()
        old["objects"]["Wall"]["shape"]["counts"] = [1, 2, 1, 3]
        new["objects"]["Wall"]["shape"]["counts"] = [1, 1, 0, 3]
        entries, _ = self.refused(old, new)
        self.assertNotIn("merges", entries.get("Wall.names", {}))

    def testTheShapeCountsMustChangeAsTheMergeSays(self):
        old, new = self.records()
        new["objects"]["Wall"]["shape"]["counts"] = [1, 1, 1, 2]
        self.refused(old, new)

    def testAMovedSolidOrAPlacementDeltaIsRefused(self):
        old, new = self.records()
        new["objects"]["Wall"]["shape"]["volume"] = 5000.001
        entries, _ = self.refused(old, new)
        self.assertNotIn("merges", entries.get("Wall.names", {}))
        old, new = self.records()
        groups = [{"old": sorted(self.wallLines(False)), "new": sorted(self.wallLines(True))}]
        problem = CompatRecord.objectMergeProblem(
            "Wall", groups, [], old["objects"]["Wall"], new["objects"]["Wall"],
            {"Wall.Placement.base[0]": {"old": 0.0, "new": 1.0}})
        self.assertIn("Placement", problem)

    def testAMergedFacesIntegrationDriftIsHeld(self):
        # FreeCAD-CH (ops#1367, c909 12-07): the merged face's own integration moves the solid's
        # area by 2.5e-8 (RefineEllipticWall): the same solid, so the merge holds, with the area
        # as a float entry at the delta tolerance
        old, new = self.records()
        new["objects"]["Wall"]["shape"]["area"] = 1000.0 * (1 + 2.5e-8)
        entries, others = self.entries(old, new)
        self.assertEqual(others, [])
        self.assertIn("merges", entries["Wall.names"])
        self.assertEqual(entries["Wall.shape.area"]["rel"], CompatRecord.DELTA_TOLERANCE[0])
        self.assertEqual(self.lines(old, new, entries), [])

    def testARealAreaChangeAcrossAMergeIsRefused(self):
        # the region itself changed (1e-5 of the solid's area, 1e-6 of its volume), or the area just
        # past the bound (2e-7): no merge entry
        for field, value in (("area", 1000.0 * (1 + 1e-5)), ("volume", 5000.0 * (1 + 1e-6)),
                             ("area", 1000.0 * (1 + 2e-7))):
            old, new = self.records()
            new["objects"]["Wall"]["shape"][field] = value
            entries, _ = self.refused(old, new)
            self.assertNotIn("merges", entries.get("Wall.names", {}), field)
            self.assertIn("goes", CompatRecord.sameSolidProblem(old["objects"]["Wall"], new["objects"]["Wall"]))

    def testASmallFaceIsRefused(self):
        # each check alone: a piece under 1e-3 of a large face, and a new face too small for the print
        piece = {"a": ((0.0, 0.0, 0.0), 0.0004), "b": ((1.0, 0.0, 0.0), 10.0)}
        self.assertIn("too small", CompatRecord._regionProblem(piece, (1.0, 0.0, 0.0), 10.0004))
        tiny = {"a": ((0.0, 0.0, 0.0), 0.002), "b": ((1.0, 0.0, 0.0), 0.002)}
        self.assertIn("too small", CompatRecord._regionProblem(tiny, (0.5, 0.0, 0.0), 0.004))
        fine = {"a": ((0.0, 0.0, 0.0), 1.0), "b": ((1.0, 0.0, 0.0), 1.0)}
        self.assertIsNone(CompatRecord._regionProblem(fine, (0.5, 0.0, 0.0), 2.0))

    def testAMergeThatChangesTheRingCountIsRefused(self):
        # two half-annuli (r 5 to 10, z = 0) join into one annulus: two seams vanish, no vertex, so
        # E - V = 2 where joining two faces needs 1 (the annulus's ring isn't a merged region)
        r1, r2 = 5.0, 10.0
        area = math.pi * (r2 * r2 - r1 * r1) / 2
        y = 4 * (r2 ** 3 - r1 ** 3) / (3 * math.pi * (r2 * r2 - r1 * r1))
        f = self.f
        old = [f"Face c=(0.0000,{f(y)},0.0000) m={f(area)} : _;_;{{Ring}};CUT;0;F;0of2;MOD;_",
               f"Face c=(0.0000,{f(-y)},0.0000) m={f(area)} : _;_;{{Ring}};CUT;0;F;1of2;MOD;_",
               "Edge c=(7.5000,0.0000,0.0000) m=5.0000 : _;_;{Ring};CUT;0;E;0;GEN;_",
               "Edge c=(-7.5000,0.0000,0.0000) m=5.0000 : _;_;{Ring};CUT;0;E;1;GEN;_"]
        merged = f"Face c=(0.0000,0.0000,0.0000) m={f(2 * area)} : "
        new = [merged + "_;_;{Ring};CUT;0;F;0of2;MOD;_", merged + "_;_;{Ring};CUT;0;F;1of2;MOD;_"]
        self.assertIn("2 edges and 0 vertexes", CompatRecord.mergeProblem({"old": sorted(old), "new": sorted(new)}))
        # the control: the region itself fits (area and centre), so the refusal is the balance's
        self.assertIsNone(CompatRecord._regionProblem(
            {k: (_p[1], _p[2]) for k, _p in ((s, CompatRecord._parsedLine(s)) for s in old[:2])},
            (0.0, 0.0, 0.0), 2 * area))

    def testALineInTwoMergeGroupsIsRefused(self):
        old, new = self.records()
        group = {"old": sorted(self.wallLines(False)), "new": sorted(self.wallLines(True))}
        problem = CompatRecord.namesGroupsProblem(
            "Wall", {"merges": [group, json.loads(json.dumps(group))]},
            old["objects"]["Wall"], new["objects"]["Wall"], {}, old["objects"])
        self.assertEqual(problem, "a line in two groups, or in a group and a pair")

    def testAMakeDeltaEntryWithPassesHoldsAtTheGate(self):
        # make_delta's entryOf writes "passes" on names entries; deltasFor applies it, the gate reads the rest
        old, new = self.records()
        entries, _ = self.entries(old, new)
        scoped = {w: dict(e, passes=["recompute", "roundtrip"]) for w, e in entries.items()}
        self.assertEqual(self.lines(old, new, CompatRecord.deltasFor(scoped, "recompute")), [])
        # a pairs entry too: the Hole's face moved (same name, new centre), its Wall unchanged
        plain = json.loads(json.dumps(old))
        moved = self.HOLE_FACE.replace("25.0000", "26.0000")
        plain["objects"]["Hole"]["names"] = sorted([self.RIM + self.HOLE_OLD, moved])
        pairs = {"Hole.names": {"lines": [[self.HOLE_FACE, moved]], "passes": ["recompute", "roundtrip"]}}
        self.assertEqual(self.lines(old, plain, CompatRecord.deltasFor(pairs, "recompute")), [])
        self.assertTrue(self.lines(old, plain, CompatRecord.deltasFor(pairs, "open")))

    def testAHandEditedUpstreamMergeIsRefusedNotRaised(self):
        old, new = self.records()
        entries, _ = self.entries(old, new)
        for bad in ([{"new": ["x"]}], 5, [{"old": sorted(self.wallLines(False))[:1], "new": sorted(self.wallLines(True))}]):
            edited = json.loads(json.dumps(entries))
            edited["Wall.names"]["merges"] = bad
            lines = self.lines(old, new, edited)
            self.assertTrue(any("Hole.names (a delta can't hold this change): carried: an upstream merge group"
                                " that doesn't hold" in l for l in lines), lines)
            self.assertTrue(any(l.startswith("Wall.names (a delta can't hold this change)") for l in lines), lines)

    def testTheSolidsEntryCantWidenItsTolerance(self):
        old, new = self.records()
        groups = [{"old": sorted(self.wallLines(False)), "new": sorted(self.wallLines(True))}]
        ow, nw = old["objects"]["Wall"], new["objects"]["Wall"]
        tight = {"Wall.shape.volume": {"old": 5000.0, "new": 5000.0, "rel": 1e-9}}
        self.assertIsNone(CompatRecord.objectMergeProblem("Wall", groups, [], ow, nw, tight))
        for wide in ({"rel": 0.1}, {"abs": 1.0}, {"rel": "x"}):
            entry = {"Wall.shape.volume": dict({"old": 5000.0, "new": 5000.0}, **wide)}
            self.assertIn("tolerance is wider", CompatRecord.objectMergeProblem("Wall", groups, [], ow, nw, entry))
        # at the gate: a build volume the wide entry would take is refused with the merge
        entries, _ = self.entries(old, new)
        entries["Wall.shape.volume"] = {"old": 5000.0, "new": 5000.0, "rel": 0.1}
        moved = json.loads(json.dumps(new))
        moved["objects"]["Wall"]["shape"]["volume"] = 5400.0
        lines = self.lines(old, moved, entries)
        self.assertTrue(any("Wall.names (a delta can't hold this change)" in l and "tolerance" in l for l in lines), lines)

    def testAVanishedEdgesNameIsNoPiece(self):
        group = {"old": sorted(self.wallLines(False)), "new": sorted(self.wallLines(True))}
        pieces, merged = CompatRecord.mergeNames([group])
        self.assertEqual(pieces, {self.PIECE_A, self.PIECE_B})
        # a downstream name that held the seam edge's name, now the merged face's: no piece, refused
        seam = CompatRecord._atDepth(self.SPLIT_EDGE, 1) + ";_;{Hole};CUT;0;E;0;MOD;_"
        carried = {"old": [self.RIM + seam], "new": [self.RIM + self.HOLE_NEW]}
        self.assertIn("no merge name replacement", CompatRecord.carriedProblem(carried, (pieces, merged)))

    def testACarriedLineThatGoesOrAppearsIsRefused(self):
        group = {"old": sorted(self.wallLines(False)), "new": sorted(self.wallLines(True))}
        names = CompatRecord.mergeNames([group])
        onB = self.HOLE_OLD.replace("0of2", "1of2")  # piece B's name one level down
        # two old lines, one through each piece, both become the merged face's: a line goes
        goes = {"old": sorted([self.RIM + self.HOLE_OLD, self.RIM + onB]), "new": [self.RIM + self.HOLE_NEW]}
        self.assertIn("one to one", CompatRecord.carriedProblem(goes, names))
        # one old line becomes two, through two of the merged face's names: a line appears
        appears = {"old": [self.RIM + self.HOLE_OLD], "new": sorted([self.RIM + self.HOLE_NEW, self.RIM + onB])}
        self.assertIn("one to one", CompatRecord.carriedProblem(appears, names))
        # the control: one to one passes
        self.assertIsNone(CompatRecord.carriedProblem(
            {"old": [self.RIM + self.HOLE_OLD], "new": [self.RIM + self.HOLE_NEW]}, names))

    def testTwoSubsetsThatBothFitAreRefused(self):
        def line(c, n):
            return f"Face c=({c}) m=10.0000 : _;_;{{Wall}};CUT;0;F;{n};MOD;_"
        olds = [line("0.0000,1.0000,0.0000", 0), line("0.0000,-1.0000,0.0000", 1),
                line("1.0000,0.0000,0.0000", 2), line("-1.0000,0.0000,0.0000", 3)]
        new = ["Face c=(0.0000,0.0000,0.0000) m=20.0000 : _;_;{Wall};CUT;0;F;0;MOD;_"]
        gone, made = CompatRecord.unmatchedNameLines(olds, new)
        self.assertEqual(CompatRecord.mergeGroups(olds, new, gone, made), [])
        # the control: without faces 2 and 3 the one subset that fits is the group
        two = olds[:2] + ["Edge c=(0.0000,0.0000,0.0000) m=2.0000 : _;_;{Wall};CUT;0;E;0;GEN;_"]
        both = sorted(f"Face c=(0.0000,0.0000,0.0000) m=20.0000 : _;_;{{Wall}};CUT;0;F;{n};MOD;_" for n in (0, 1))
        gone, made = CompatRecord.unmatchedNameLines(two, both)
        self.assertEqual(CompatRecord.mergeGroups(two, both, gone, made), [{"old": sorted(two), "new": both}])

    def testAPlainRenameIsRefused(self):
        # unchanged geometry, a new name, no upstream merge: no carried group (no reason); held
        # only verbatim (ops#1377, c909)
        old, new = self.records()
        new["objects"]["Wall"]["names"] = list(old["objects"]["Wall"]["names"])
        new["objects"]["Wall"]["shape"] = old["objects"]["Wall"]["shape"]
        entries, others = self.entries(old, new)
        assertHeldVerbatim(self, entries, others, "Hole")
        group = {"old": [self.RIM + self.HOLE_OLD], "new": [self.RIM + self.HOLE_NEW]}
        self.assertEqual(CompatRecord.carriedProblem(group, (set(), set())), "no upstream merge")

    def testACarriedRenameThatDoesntTraceToTheMergeIsRefused(self):
        # the downstream feature's own index renumbered (as PocketRefinedTee's Cut: 0of2 -> 1of4)
        old, new = self.records()
        new["objects"]["Hole"]["names"] = sorted([self.RIM + self.HOLE_OLD.replace("0of2", "1of4"),
                                                  self.HOLE_FACE])
        entries, others = self.entries(old, new)
        assertHeldVerbatim(self, entries, others, "Hole")  # no carried group; verbatim (ops#1377)
        names = CompatRecord.mergeNames(entries["Wall.names"]["merges"])
        group = {"old": [self.RIM + self.HOLE_OLD], "new": [self.RIM + self.HOLE_OLD.replace("0of2", "1of4")]}
        self.assertIn("no merge name replacement", CompatRecord.carriedProblem(group, names))
        # a line that only appears beside an unchanged one: no replacement makes it
        extra = {"old": [self.RIM + self.HOLE_OLD], "new": [self.RIM + self.HOLE_NEW, self.RIM + self.PAD]}
        self.assertIn("isn't an old one", CompatRecord.carriedProblem(extra, names))

    def testACarriedRenameNeedsItsMergeAtTheGate(self):
        old, new = self.records()
        entries, _ = self.entries(old, new)
        del entries["Wall.names"]
        lines = self.lines(old, new, entries)
        self.assertTrue(any("Hole.names (a delta can't hold this change): carried: no upstream merge" in l
                            for l in lines), lines)

    def testUpstreamFollowsShapeInputsOnlyAndRefusesACycle(self):
        old, _ = self.records()
        objs = old["objects"]
        objs["Body"] = self.obj([], [0, 0, 0, 0], {"Group": ["App::PropertyLinkList", [
            {"link": "Wall"}, {"link": "Hole"}]], "Tip": ["App::PropertyLink", {"link": "Hole"}]})
        self.assertEqual(CompatRecord.upstreamObjects(objs, "Hole"), {"Wall"})
        self.assertEqual(CompatRecord.upstreamObjects(objs, "Wall"), set())
        self.assertEqual(CompatRecord.upstreamObjects(objs, "Body"), {"Hole", "Wall"})
        objs["Wall"]["props"] = {"BaseFeature": ["App::PropertyLink", {"link": "Hole"}]}
        self.assertIsNone(CompatRecord.upstreamObjects(objs, "Hole"))

    def testAHandEditedOrOverlappingGroupIsRefusedAtTheGate(self):
        old, new = self.records()
        entries, _ = self.entries(old, new)
        edited = json.loads(json.dumps(entries))
        edited["Wall.names"]["merges"][0]["old"].remove(self.splitEdge())
        self.assertTrue(any("Wall.names (a delta can't hold this change)" in l
                            for l in self.lines(old, new, edited)))
        both = json.loads(json.dumps(entries))
        piece = self.face(0, self.SPLIT, self.PIECE_A)
        both["Wall.names"]["lines"] = [[piece, piece.replace("m=", "m=1")]]
        self.assertTrue(any("Wall.names (a delta can't hold this change)" in l
                            for l in self.lines(old, new, both)))

    def testAnOldLineMissingFromTheRecordIsRed(self):
        old, new = self.records()
        entries, _ = self.entries(old, new)
        other = json.loads(json.dumps(old))
        other["objects"]["Wall"]["names"].remove(self.splitEdge())
        other["objects"]["Wall"]["names"].append(self.splitEdge().replace(self.SPLIT_EDGE, "_;_;{Wall};CUT;0;E;9;GEN;_"))
        lines = self.lines(other, new, entries)
        self.assertTrue(any("Wall.names (the delta's old line)" in l for l in lines), lines)

    def testTheOtherPlatformsBuildComparesAsAnyNamesLine(self):
        old, new = self.records()
        entries, _ = self.entries(old, new)
        other = json.loads(json.dumps(new))
        near = [self.face(0, math.pi, n, area=self.R * math.pi * self.H * (1 + 5e-4))
                for n in (self.PIECE_A, self.PIECE_B, self.PAD)]
        other["objects"]["Wall"]["names"] = sorted([self.KEPT, self.KEPT2] + near)
        self.assertEqual(self.lines(old, other, entries), [])
        beyond = [self.face(0, math.pi, n, area=self.R * math.pi * self.H * (1 + 5e-3))
                  for n in (self.PIECE_A, self.PIECE_B, self.PAD)]
        other["objects"]["Wall"]["names"] = sorted([self.KEPT, self.KEPT2] + beyond)
        self.assertTrue(self.lines(old, other, entries))

    def testMakeDeltaWritesTheGroupsOfEveryPass(self):
        from PartDesignTests.Compat import make_delta

        old, new = self.records()
        folder = tempfile.mkdtemp(prefix="compat_merge_names_")
        try:
            for passName in ("recompute", "roundtrip"):
                stem = f"gen1-Model-ordered.{passName}.Doc"
                for rec, kind in ((old, "expected"), (new, "actual")):
                    with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            held = found["gen1"]["Model"]["Doc"]
            wall, hole = make_delta.entryOf(held["Wall.names"]), make_delta.entryOf(held["Hole.names"])
            self.assertEqual(wall["passes"], ["recompute", "roundtrip"])
            self.assertEqual(len(wall["merges"]), 1)
            self.assertEqual(len(hole["carried"]), 1)
            self.assertNotIn("lines", wall)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatMovedBody(unittest.TestCase):
    """An intended move of a body (ops#683, C2: a mate on a bottom face turns its part 180 degrees
    about x): its Placement's delta entries hold it, its element names follow the placement
    change, and the controls of c768's ruling stay red. A designed box, moved by hand."""

    OLD = App.Placement(V(1, -1, 13), App.Rotation(V(0, 0, 1), 4))
    NEW = App.Placement(V(10, 20, 5), App.Rotation(V(1, 0, 0), 180))

    def setUp(self):
        doc = App.newDocument("CompatMovedBox")
        try:
            box = doc.addObject("Part::Feature", "Box")
            box.Shape = Part.makeBox(20, 20, 5)
            box.Placement = self.OLD
            doc.recompute()
            self.old = CompatRecord.record(doc)
            box.Placement = self.NEW
            doc.recompute()
            self.new = CompatRecord.record(doc)
        finally:
            App.closeDocument(doc.Name)

    def copy(self, rec):
        return json.loads(json.dumps(rec))

    def lines(self, deltas, actual=None):
        return CompatRecord.compare(self.old, actual or self.new, "recompute", deltas=deltas)[0]

    def entries(self):
        entries, others = CompatRecord.deltaEntries(self.old, self.new, "recompute")
        self.assertEqual(others, [])
        return entries

    def testTheMoveIsRedWithoutItsDeltas(self):
        lines = self.lines(None)
        self.assertTrue(any(line.startswith("Box.Placement.") for line in lines), lines)
        self.assertTrue(any(line.startswith("Box.names:") for line in lines), lines)

    def testItsDeltasHoldTheMoveAndTheNamesFollow(self):
        entries = self.entries()
        self.assertTrue(any(where.startswith("Box.Placement.rotation[") for where in entries))
        for where, entry in entries.items():
            if where.startswith("Box.Placement."):
                self.assertEqual((entry["rel"], entry["abs"]), CompatRecord.PLACEMENT_TOLERANCE)
        self.assertEqual(self.lines(entries), [])

    def testNamesThatDontFollowThePlacementAreRed(self):
        entries = self.entries()
        stale = self.copy(self.new)
        stale["objects"]["Box"]["names"] = list(self.old["objects"]["Box"]["names"])
        lines = self.lines(entries, stale)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("Box.names:"), lines[0])

    def testAWrongDeltaPlacementIsRed(self):
        entries = self.entries()
        wrong = self.copy(entries)
        wrong["Box.Placement.base[0]"]["new"] += 1.0
        lines = self.lines(wrong)
        self.assertTrue(any("Box.Placement.base[0] (the delta's new value)" in line for line in lines), lines)

    def testA1e9ChangeInAQuaternionComponentIsRed(self):
        entries = self.entries()
        slipped = self.copy(self.new)
        q = slipped["objects"]["Box"]["props"]["Placement"][1]["rotation"]
        i = max(range(4), key=lambda k: abs(q[k]))
        q[i] += 1e-9
        lines = self.lines(entries, slipped)
        self.assertTrue(any(f"Box.Placement.rotation[{i}]" in line for line in lines), lines)

    def testWithoutNamesInTheBuildsRecordNoNamesAreCompared(self):
        # a generation of another naming revision: the gate records no names for the build
        bare = self.copy(self.new)
        for obj in bare["objects"].values():
            obj.pop("names", None)
        entries, others = CompatRecord.deltaEntries(self.old, bare, "recompute")
        self.assertEqual(others, [])
        self.assertTrue(entries)

    def testMakeDeltaPassesAgreeWithinTheAbsoluteFloor(self):
        from PartDesignTests.Compat import make_delta

        folder = tempfile.mkdtemp(prefix="compat_make_delta_floor_")
        try:
            old = {"objects": {"J": {"type": "App::FeaturePython", "props": {
                "Placement2": ["App::PropertyPlacement", {"base": [0.0, 0.0, 0.0],
                                                          "rotation": [0.0, 0.0, 0.0, 1.0]}]}}}}
            recompute = self.copy(old)
            recompute["objects"]["J"]["props"]["Placement2"][1]["rotation"] = [1.0, 0.0, 0.0, 0.0]
            roundtrip = self.copy(recompute)
            roundtrip["objects"]["J"]["props"]["Placement2"][1]["rotation"] = [1.0, 0.0, 0.0, 6.123e-17]
            for passName, new in (("recompute", recompute), ("roundtrip", roundtrip)):
                stem = f"gen1-Model-alone.{passName}.Doc"
                for rec, kind in ((old, "expected"), (new, "actual")):
                    with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            held = found["gen1"]["Model"]["Doc"]
            self.assertEqual(sorted(held), ["J.Placement2.rotation[0]", "J.Placement2.rotation[3]"])
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testAReferencesMovedFaceIsADeltaToo(self):
        # an angle mate that turns its part moves the face it references (ops#683, AsmMotion)
        def rec(centre, normal):
            return {"objects": {"Angle": {"type": "App::FeaturePython", "props": {}, "refs": {
                "Reference2[0]": {"target": "Tilted", "sub": "Face5",
                                  "key": {"centre": centre, "normal": normal}}}}}}
        old = rec([52.5, 22.165063509461095, 6.25], [0.0, 0.5, -0.8660254037844387])
        new = rec([52.5, 17.8349364905389, 6.25], [0.0, 0.5, 0.8660254037844388])
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        where = "Angle.Reference2[0] (Face5 -> Face5).centre[1]"
        self.assertIn(where, entries)
        self.assertEqual(CompatRecord.compare(old, new, "recompute", deltas=entries)[0], [])
        wrong = json.loads(json.dumps(new))
        wrong["objects"]["Angle"]["refs"]["Reference2[0]"]["key"]["centre"][1] += 1e-3
        self.assertIn(where + " (the delta's new value)",
                      CompatRecord.compare(old, wrong, "recompute", deltas=entries)[0][0])

    # c768's controls (ops#673 6871844284): both must be red

    def angleRecords(self):
        def rec(centre, normal):
            return {"objects": {"Angle": {"type": "App::FeaturePython", "props": {}, "refs": {
                "Reference2[0]": {"target": "Tilted", "sub": "Face5",
                                  "key": {"centre": centre, "normal": normal}}}}}}
        return (rec([52.5, 22.165063509461095, 6.25], [0.0, 0.5, -0.8660254037844387]),
                rec([52.5, 17.8349364905389, 6.25], [0.0, 0.5, 0.8660254037844388]))

    def testAReferencedFaceThatMovesWithoutADeltaIsRed(self):
        old, new = self.angleRecords()
        lines = CompatRecord.compare(old, new, "recompute")[0]
        self.assertIn("Angle.Reference2[0] (Face5 -> Face5).centre[1]", "\n".join(lines))
        self.assertIn("Angle.Reference2[0] (Face5 -> Face5).normal[2]", "\n".join(lines))

    def testADeltaForRecomputeAndRoundtripIsRedWhenTheOpenPassChangesToo(self):
        # 'passes' holds only where the open pass is checked unchanged: the gate's open pass takes
        # the entries `deltasFor(..., "open")` leaves, so a change the open pass sees stays red there
        old, new = self.angleRecords()
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        for entry in entries.values():
            entry["passes"] = ["recompute", "roundtrip"]
        self.assertEqual(
            CompatRecord.compare(old, new, "recompute", deltas=CompatRecord.deltasFor(entries, "recompute"))[0], [])
        lines = CompatRecord.compare(old, new, "open", deltas=CompatRecord.deltasFor(entries, "open"))[0]
        self.assertTrue(any("Angle.Reference2[0] (Face5 -> Face5).centre[1]" in line for line in lines), lines)

    def testMakeDeltaWritesNoPassesForAChangeTheOpenPassSaw(self):
        from PartDesignTests.Compat import make_delta

        old, new = self.angleRecords()
        folder = tempfile.mkdtemp(prefix="compat_make_delta_open_")
        try:
            for passName in ("open", "recompute"):
                stem = f"gen1-Model-alone.{passName}.Doc"
                for rec, kind in ((old, "expected"), (new, "actual")):
                    with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            for entry in found["gen1"]["Model"]["Doc"].values():
                self.assertNotIn("passes", make_delta.entryOf(entry))
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    # ops#1223 E2 with ops#1265: the open pass reads the saved shape with one change (a volume
    # readout), a recompute builds another (a fillet that fails): one field, two new values

    def volumeRecords(self):
        def rec(volume):
            return {"objects": {"Body": {"type": "PartDesign::Body", "props": {},
                                         "shape": {"volume": volume}}}}
        return rec(62993.64576746202), rec(62993.6457694176), rec(62853.98163391325)

    def testAPassKeyHoldsInItsPassOnly(self):
        old, opened, built = self.volumeRecords()
        deltas = {
            "Body.shape.volume @open": {"old": old["objects"]["Body"]["shape"]["volume"],
                                        "new": opened["objects"]["Body"]["shape"]["volume"], "rel": 1e-9},
            "Body.shape.volume": {"old": old["objects"]["Body"]["shape"]["volume"],
                                  "new": built["objects"]["Body"]["shape"]["volume"], "rel": 1e-9,
                                  "passes": ["recompute", "roundtrip"]}}
        for passName, actual in (("open", opened), ("recompute", built), ("roundtrip", built)):
            held = CompatRecord.deltasFor(deltas, passName)
            self.assertEqual(list(held), ["Body.shape.volume"])
            self.assertEqual(CompatRecord.compare(old, actual, passName if passName == "open" else "recompute",
                                                  deltas=held)[0], [], passName)
        # each pass's value is red in the other pass
        self.assertNotEqual(CompatRecord.compare(old, built, "open",
                                                 deltas=CompatRecord.deltasFor(deltas, "open"))[0], [])
        self.assertNotEqual(CompatRecord.compare(old, opened, "recompute",
                                                 deltas=CompatRecord.deltasFor(deltas, "recompute"))[0], [])

    def testTwoEntriesForOneFieldInOnePassAreAnError(self):
        entry = {"old": 1.0, "new": 2.0, "rel": 1e-9}
        with self.assertRaises(ValueError):
            CompatRecord.deltasFor({"X.shape.volume @open": entry, "X.shape.volume": entry}, "open")
        with self.assertRaises(ValueError):
            CompatRecord.deltasFor({"X.shape.volume @open": dict(entry, passes=["open"])}, "open")
        # a bare entry kept out of the open pass beside an @open one is no clash
        held = CompatRecord.deltasFor({"X.shape.volume @open": entry,
                                       "X.shape.volume": dict(entry, passes=["recompute"])}, "recompute")
        self.assertEqual(list(held), ["X.shape.volume"])

    def testMakeDeltaSplitsTheOpenPassValue(self):
        from PartDesignTests.Compat import make_delta

        old, opened, built = self.volumeRecords()
        folder = tempfile.mkdtemp(prefix="compat_make_delta_split_")
        try:
            # both orders, as the gate runs a model of several documents (alone sorts first)
            for order in ("alone", "ordered"):
                for passName, actual in (("open", opened), ("recompute", built), ("roundtrip", built)):
                    stem = f"gen1-Model-{order}.{passName}.Doc"
                    for rec, kind in ((old, "expected"), (actual, "actual")):
                        with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                            json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            held = found["gen1"]["Model"]["Doc"]
            self.assertEqual(sorted(held), ["Body.shape.volume", "Body.shape.volume @open"])
            self.assertEqual(make_delta.entryOf(held["Body.shape.volume @open"])["new"],
                             opened["objects"]["Body"]["shape"]["volume"])
            self.assertNotIn("passes", make_delta.entryOf(held["Body.shape.volume @open"]))
            self.assertEqual(make_delta.entryOf(held["Body.shape.volume"])["passes"], ["recompute", "roundtrip"])
            # the second order's open pass is held to the first's
            moved = json.loads(json.dumps(opened))
            moved["objects"]["Body"]["shape"]["volume"] = 62993.7
            with open(os.path.join(folder, "gen1-Model-ordered.open.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(moved, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("volume's new" in p for p in problems), problems)
            with open(os.path.join(folder, "gen1-Model-ordered.open.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(opened, fh)
            # built passes that disagree with each other still stop it
            other = json.loads(json.dumps(built))
            other["objects"]["Body"]["shape"]["volume"] = 62800.0
            with open(os.path.join(folder, "gen1-Model-ordered.roundtrip.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(other, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("volume's new" in p for p in problems), problems)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatExactDeltas(unittest.TestCase):
    """An intended change of a value that isn't a float (ops#1223 E2, coordinator c882 under R3):
    a count, a flag or a field present on one side only is recordable as an exact entry, held
    exactly; without its entry it is red, and every other non-float change still can't be a
    delta. Hand-made records of a fillet whose two referenced edges became one."""

    def records(self):
        old = {"objects": {"Round": {
            "type": "PartDesign::Fillet", "id": 7, "invalid": False,
            "props": {"Flag": ["App::PropertyBool", False], "Label": ["App::PropertyString", "Round"]},
            "refs": {"Base[0]": {"target": "Boss", "sub": "Edge17",
                                 "key": {"kind": "Edge", "length": 15.707963261788251,
                                         "centre": [27.8661977237039, -5.366197719109437, 5.0]}}},
            "shape": {"counts": [1, 15, 32, 20], "volume": 62993.64576746202}}}}
        new = json.loads(json.dumps(old))
        r = new["objects"]["Round"]
        r["invalid"] = True
        r["props"]["Flag"][1] = True
        r["refs"]["Base[0]"]["sub"] = "?Edge17"
        r["refs"]["Base[0]"]["key"] = {"broken": True}
        r["shape"]["counts"] = [1, 12, 28, 20]
        r["shape"]["volume"] = 62853.98164367756
        return old, new

    def lines(self, old, new, deltas=None, allDeltas=True):
        return CompatRecord.compare(old, new, "recompute", deltas=deltas, allDeltas=allDeltas)[0]

    def testWithoutEntriesEveryChangeIsRed(self):
        text = "\n".join(self.lines(*self.records()))
        for where in ("Round.invalid", "Round.Flag", "Round.shape.counts[1]", "Round.shape.counts[2]",
                      "Round.shape.volume", "(Edge17 -> ?Edge17).broken", "(Edge17 -> ?Edge17).length",
                      "(Edge17 -> ?Edge17).kind", "(Edge17 -> ?Edge17).centre"):
            self.assertIn(where, text)

    def testTheEntriesMadeOfTheChangeHoldIt(self):
        old, new = self.records()
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        ref = "Round.Base[0] (Edge17 -> ?Edge17)"
        self.assertEqual(entries["Round.invalid"], {"exact": True, "old": False, "new": True})
        self.assertEqual(entries["Round.Flag"], {"exact": True, "old": False, "new": True})
        self.assertEqual(entries["Round.shape.counts[1]"], {"exact": True, "old": 15, "new": 12})
        self.assertEqual(entries[ref + ".broken"], {"exact": True, "new": True})
        self.assertEqual(entries[ref + ".kind"], {"exact": True, "old": "Edge"})
        self.assertEqual(entries[ref + ".length"], {"exact": True, "old": 15.707963261788251})
        # the float keeps its float entry and tolerance
        self.assertEqual(entries["Round.shape.volume"]["rel"], CompatRecord.DELTA_TOLERANCE[0])
        self.assertNotIn("exact", entries["Round.shape.volume"])
        self.assertEqual(self.lines(old, new, entries), [])

    def testAnotherNewValueIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        for change, where in (
            (lambda r: r["shape"]["counts"].__setitem__(1, 13), "Round.shape.counts[1] (the delta's new value)"),
            (lambda r: r.__setitem__("invalid", False), "Round.invalid (the delta's new value)"),
            (lambda r: r["props"]["Flag"].__setitem__(1, 1), "Round.Flag (the delta's new value)"),
            (lambda r: r["refs"]["Base[0]"]["key"].__setitem__("kind", "Edge"),
             "(Edge17 -> ?Edge17).kind (the delta's new value)"),
            # absent on both sides: nothing compares the entry
            (lambda r: r["refs"]["Base[0]"]["key"].pop("broken"),
             "(Edge17 -> ?Edge17).broken: a delta entry that nothing compared"),
        ):
            wrong = json.loads(json.dumps(new))
            change(wrong["objects"]["Round"])
            lines = self.lines(old, wrong, entries)
            self.assertEqual(len(lines), 1, lines)
            self.assertIn(where, lines[0])

    def testAnotherOldValueIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entries["Round.shape.counts[1]"]["old"] = 16
        entries["Round.invalid"] = {"exact": True, "new": True}  # the record has it: not absent
        lines = self.lines(old, new, entries)
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(all("the delta's old value" in line for line in lines), lines)

    def testOnlyCountsFlagsAndFieldsThatComeOrGoAreRecordable(self):
        A = CompatRecord.ABSENT
        for old, new in ((15, 12), (False, True), (A, True), (A, "Edge"), (15.7, A), ([1.0], A)):
            self.assertTrue(CompatRecord.exactRecordable(old, new), (old, new))
        for old, new in ((1.0, 2.0), (1, 2.0), (False, 1), ("Edge", "Face"), ([1], [2]), (A, A)):
            self.assertFalse(CompatRecord.exactRecordable(old, new), (old, new))

    def testOtherNonFloatChangesStayRed(self):
        old, new = self.records()
        new["objects"]["Round"]["props"]["Label"][1] = "Rounded"
        new["objects"]["Round"]["type"] = "PartDesign::Chamfer"
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertNotIn("Round.Label", entries)
        self.assertNotIn("Round.type", entries)
        self.assertTrue(any(line.startswith("Round.Label") for line in others), others)
        self.assertTrue(any(line.startswith("Round.type") for line in others), others)
        # a hand-written exact entry can't hold them either
        entries["Round.Label"] = {"exact": True, "old": "Round", "new": "Rounded"}
        entries["Round.type"] = {"exact": True, "old": "PartDesign::Fillet", "new": "PartDesign::Chamfer"}
        lines = self.lines(old, new, entries)
        self.assertTrue(any("Round.Label (a delta can't hold this change)" in line for line in lines), lines)
        self.assertTrue(any(line.startswith("Round.type:") for line in lines), lines)
        self.assertIn("Round.type: a delta entry that nothing compared", lines)

    def testAListThatChangesLengthStaysRed(self):
        old, new = self.records()
        new["objects"]["Round"]["shape"]["counts"].append(4)
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertNotIn("Round.shape.counts (length)", entries)
        self.assertTrue(any(line.startswith("Round.shape.counts (length)") for line in others), others)

    def testAnExactEntryOnAFloatIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entries["Round.shape.volume"] = {"exact": True, "old": 62993.64576746202, "new": 62853.98164367756}
        lines = self.lines(old, new, entries)
        self.assertEqual(lines, ["Round.shape.volume (a delta can't hold this change): expected "
                                 "62993.64576746202, got 62853.98164367756"])

    def testAStaleExactEntryIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entries["Gone.shape.counts[1]"] = {"exact": True, "old": 1, "new": 2}
        self.assertEqual(self.lines(old, new, entries), ["Gone.shape.counts[1]: a delta entry that nothing compared"])

    def rehearsalEntries(self, old, new):
        entries, others = CompatRecord.deltaEntries(old, new, "rehearsal")
        self.assertEqual(others, [])
        return {f"{where} @rehearsal-recompute": e for where, e in entries.items()}

    def testARehearsalKeyHoldsInTheRehearsalAlone(self):
        # ops#1216 (c909): a reference the rehearsal's forced migration breaks, recorded for the
        # rehearsal; the gate's pass, which must keep it, still finds it red
        old, new = self.records()
        deltas = self.rehearsalEntries(old, new)
        held = CompatRecord.deltasFor(deltas, "recompute", rehearsal=True)
        self.assertIn("Round.Base[0] (Edge17 -> ?Edge17).broken", held)
        self.assertEqual(CompatRecord.compare(old, new, "rehearsal", deltas=held)[0], [])
        for passName in ("open", "recompute", "roundtrip"):
            self.assertEqual(CompatRecord.deltasFor(deltas, passName), {}, passName)
        self.assertEqual(CompatRecord.deltasFor(deltas, "open", rehearsal=True), {})
        gate = CompatRecord.compare(old, new, "recompute", deltas=CompatRecord.deltasFor(deltas, "recompute"))[0]
        self.assertTrue(any("(Edge17 -> ?Edge17).broken" in line for line in gate), gate)
        # the gate's own entries don't hold in the rehearsal of a stem that has rehearsal keys
        plain, _ = CompatRecord.deltaEntries(old, new, "recompute")
        both = dict(plain, **deltas)
        self.assertEqual(CompatRecord.deltasFor(both, "recompute", rehearsal=True), held)
        with self.assertRaises(ValueError):
            CompatRecord.deltasFor({"X.invalid @rehearsal-recompute": {"exact": True, "old": False, "new": True,
                                                                       "passes": ["recompute"]}}, "recompute", True)

    def testAStemWithNoRehearsalKeyKeepsItsGateEntriesInTheRehearsal(self):
        # ops#1217 (c909 A1): train B2's rows hold no rehearsal key; its change (a refine merge, a
        # volume) moves no referenced element, so the rehearsal sees the gate's change and must
        # hold it, or every such model goes red in the rehearsal
        old, new = self.records()
        new = json.loads(json.dumps(old))
        new["objects"]["Round"]["shape"]["volume"] += 1.5
        plain, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(sorted(plain), ["Round.shape.volume"])
        held = CompatRecord.deltasFor(plain, "recompute", rehearsal=True)
        self.assertEqual(held, CompatRecord.deltasFor(plain, "recompute"))
        self.assertEqual(CompatRecord.compare(old, new, "rehearsal", deltas=held)[0], [])
        # without the entries the rehearsal finds the change
        self.assertNotEqual(CompatRecord.compare(old, new, "rehearsal")[0], [])
        # a pass-keyed gate entry holds in the rehearsal's same pass only
        keyed = {"Round.shape.volume @recompute": plain["Round.shape.volume"]}
        self.assertIn("Round.shape.volume", CompatRecord.deltasFor(keyed, "recompute", rehearsal=True))
        self.assertEqual(CompatRecord.deltasFor(keyed, "open", rehearsal=True), {})

    def testMakeDeltaKeysTheRehearsalDumps(self):
        from PartDesignTests.Compat import make_delta

        old, new = self.records()
        same = json.loads(json.dumps(old))
        folder = tempfile.mkdtemp(prefix="compat_make_delta_rehearsal_")
        try:
            # the gate's pass keeps everything (no dump); the rehearsal's breaks the reference
            for name, after in (("rehearsal-gen1-Model-ordered.recompute.Doc", new),
                                ("gen1-Model-ordered.roundtrip.Doc", same)):
                for rec, kind in ((old, "expected"), (after, "actual")):
                    with open(os.path.join(folder, f"{name}.{kind}.json"), "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            held = found["gen1"]["Model"]["Doc"]
            self.assertTrue(held and all(k.endswith(" @rehearsal-recompute") for k in held), sorted(held))
            where = "Round.Base[0] (Edge17 -> ?Edge17).broken @rehearsal-recompute"
            self.assertEqual(make_delta.entryOf(held[where], where), {"exact": True, "new": True})
            written = {k: make_delta.entryOf(e, k) for k, e in held.items()}
            self.assertEqual(CompatRecord.compare(
                old, new, "rehearsal", deltas=CompatRecord.deltasFor(written, "recompute", True))[0], [])
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testATouchedStateIsAnExactEntry(self):
        # ops#1216: a feature that now fails stays Touched after the round trip
        old, new = self.records()
        old["objects"]["Round"]["touched"] = False
        new["objects"]["Round"]["touched"] = True
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(entries["Round.touched"], {"exact": True, "old": False, "new": True})
        self.assertEqual(self.lines(old, new, entries), [])
        del entries["Round.touched"]
        self.assertIn("Round.touched: expected false, got true", self.lines(old, new, entries))
        # a pass that leaves Touched out (an older generation's open) records none
        entries, others = CompatRecord.deltaEntries(old, new, "open", touched=False)
        self.assertNotIn("Round.touched", entries)
        self.assertEqual(others, [])

    def testMakeDeltaComparesAnOlderGenerationInItsOlderForm(self):
        # a gate pass without names (an older naming revision): guess records the migration adds
        # are left out, as the gate leaves them (TestCompatCorpus.olderForm)
        from PartDesignTests.Compat import make_delta

        old, new = self.records()
        old["objects"]["Round"]["names"] = ["Face c=(0.0000,0.0000,0.0000) m=1.0000 : n"]
        new["objects"]["Round"]["guesses"] = [{"alternatives": [], "index": 0, "kind": "tier3",
                                               "original": "Edge17", "property": "Base"}]
        folder = tempfile.mkdtemp(prefix="compat_make_delta_older_")
        try:
            for rec, kind in ((old, "expected"), (new, "actual")):
                with open(os.path.join(folder, f"gen1-Model-ordered.roundtrip.Doc.{kind}.json"), "w",
                          encoding="utf-8") as fh:
                    json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            self.assertIn("Round.Base[0] (Edge17 -> ?Edge17).broken", found["gen1"]["Model"]["Doc"])
            # with names on both sides (the build's own revision) the added guess is compared: an
            # exact guesses entry holds it (ops#1374, CompatRecord.guessesRecordable; train C's merge)
            new["objects"]["Round"]["names"] = old["objects"]["Round"]["names"]
            with open(os.path.join(folder, "gen1-Model-ordered.roundtrip.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(new, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            entry = found["gen1"]["Model"]["Doc"]["Round.guesses"]
            self.assertTrue(entry.get("exact"), entry)
            self.assertEqual(entry.get("new"), new["objects"]["Round"]["guesses"])
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testMakeDeltaWritesExactEntries(self):
        from PartDesignTests.Compat import make_delta

        old, new = self.records()
        folder = tempfile.mkdtemp(prefix="compat_make_delta_exact_")
        try:
            for passName in ("recompute", "roundtrip"):
                stem = f"gen1-Model-ordered.{passName}.Doc"
                for rec, kind in ((old, "expected"), (new, "actual")):
                    with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            held = found["gen1"]["Model"]["Doc"]
            self.assertEqual(
                make_delta.entryOf(held["Round.Base[0] (Edge17 -> ?Edge17).broken"]),
                {"exact": True, "new": True, "passes": ["recompute", "roundtrip"]})
            self.assertEqual(
                make_delta.entryOf(held["Round.shape.counts[1]"]),
                {"exact": True, "old": 15, "new": 12, "passes": ["recompute", "roundtrip"]})
            # two passes that disagree on an exact change stop it
            other = json.loads(json.dumps(new))
            other["objects"]["Round"]["shape"]["counts"][1] = 13
            with open(os.path.join(folder, "gen1-Model-ordered.roundtrip.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(other, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("counts[1]'s new" in p for p in problems), problems)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatBuiltDeltas(unittest.TestCase):
    """A recorded refusal turned into a result (ops#1367 gen9, notes/compat-refusal-before-state.md):
    one `built` entry holds the object's new result; only a refusal (Invalid, no shape) takes it,
    and the result it holds is pinned like a saved one. Hand-made records of a Part Fillet that
    fork-2.0.0 refused and a later build makes."""

    NAMES = ["Face c=(1.0000,2.0000,3.0000) m=4.0000 : Face1",
             "Edge c=(0.0000,0.0000,1.0000) m=2.0000 : Edge1"]

    def records(self):
        old = {"objects": {
            "Ring": {"type": "Part::Feature", "id": 1, "invalid": False, "touched": False,
                     "shape": {"counts": [1, 38, 84, 48], "volume": 249083.33333333337}},
            "Fillet": {"type": "Part::Fillet", "id": 2, "invalid": True, "touched": True,
                       "props": {"Base": ["App::PropertyLink", "Ring"]},
                       "shape": None, "names": None}}}
        new = json.loads(json.dumps(old))
        f = new["objects"]["Fillet"]
        f.update(invalid=False, touched=False, names=list(self.NAMES),
                 shape={"type": "Solid", "counts": [1, 50, 120, 72], "volume": 249508.80585499337})
        return old, new

    def lines(self, old, new, deltas=None, allDeltas=True):
        return CompatRecord.compare(old, new, "recompute", deltas=deltas, allDeltas=allDeltas)[0]

    def testWithoutTheEntryTheResultIsRed(self):
        text = "\n".join(self.lines(*self.records()))
        for where in ("Fillet.invalid", "Fillet.touched", "Fillet.shape", "Fillet.names"):
            self.assertIn(where, text)

    def testTheEntryMadeOfTheChangeHoldsIt(self):
        old, new = self.records()
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(list(entries), ["Fillet.built"])
        built = entries["Fillet.built"]["built"]
        self.assertEqual(built["invalid"], False)
        self.assertEqual(built["names"], self.NAMES)
        self.assertEqual(self.lines(old, new, entries), [])

    def testTheResultItHoldsIsPinned(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        for change, where in (
            (lambda r: r["shape"].__setitem__("volume", 249508.9), "Fillet.shape.volume"),
            (lambda r: r["shape"]["counts"].__setitem__(1, 51), "Fillet.shape.counts[1]"),
            (lambda r: r["names"].__setitem__(0, self.NAMES[0].replace("Face1", "Face2")),
             "Fillet.names"),
            (lambda r: r.update(invalid=True, shape=None, names=None), "Fillet.invalid"),
        ):
            wrong = json.loads(json.dumps(new))
            change(wrong["objects"]["Fillet"])
            text = "\n".join(self.lines(old, wrong, entries))
            self.assertIn(where, text)

    def testTheRestOfTheObjectIsTheSavedRecord(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        new["objects"]["Fillet"]["props"]["Base"][1] = "Other"
        self.assertTrue(any(line.startswith("Fillet.Base") for line in self.lines(old, new, entries)))

    def testOnlyARefusalBecomesAResult(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        # the same entry on a saved solid: never applied
        old["objects"]["Fillet"].update(invalid=False, touched=False,
                                        shape={"type": "Solid", "counts": [1, 49, 118, 71], "volume": 249500.0})
        lines = self.lines(old, new, entries)
        self.assertTrue(any("Fillet.built: the saved record is no refusal" in line for line in lines), lines)
        self.assertTrue(any(line.startswith("Fillet.shape") for line in lines), lines)
        # and deltaEntries makes none: a solid changed is float and exact entries, as before
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertNotIn("Fillet.built", entries)

    def testARefusalBecomesOnlyASolid(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        shell = json.loads(json.dumps(new))
        shell["objects"]["Fillet"]["shape"].update(type="Shell", counts=[0, 50, 120, 72])
        made, others = CompatRecord.deltaEntries(old, shell, "recompute")
        self.assertNotIn("Fillet.built", made)
        self.assertTrue(others, "a refusal that became a shell is no delta")
        entries["Fillet.built"]["built"]["shape"] = shell["objects"]["Fillet"]["shape"]
        lines = self.lines(old, shell, entries)
        self.assertTrue(any("Fillet.built: the entry's result is no solid" in line for line in lines), lines)
        # an Invalid object with no shape property is no refusal either
        del old["objects"]["Fillet"]["shape"]
        self.assertFalse(CompatRecord.isRefusal(old["objects"]["Fillet"]))

    def testARefusalBecomesNoEmptyValidObject(self):
        """Review gen9a-r1 T1: a refusal that stops erroring but builds nothing takes no entry."""
        old, new = self.records()
        empty = new["objects"]["Fillet"]
        empty.update(shape=None, names=None)
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(entries, {})
        self.assertTrue(any(line.startswith("Fillet.invalid") for line in others), others)
        # a hand-written exact entry on its validity is a line too
        lines = self.lines(old, new, {"Fillet.invalid": {"exact": True, "old": True, "new": False}})
        self.assertIn("Fillet.invalid: a refusal changes only through a built entry", lines)

    def testARefusalBecomesOneSolid(self):
        """Review gen9a-r1 T2: two solids, or a compound with no solid, are no result for a
        refusal (loose faces beside one solid are the gate's live check, oneCleanSolid)."""
        old, new = self.records()
        for counts in ([2, 12, 24, 16], [0, 7, 16, 12]):
            other = json.loads(json.dumps(new))
            other["objects"]["Fillet"]["shape"].update(type="Compound", counts=counts)
            entries, others = CompatRecord.deltaEntries(old, other, "recompute")
            self.assertNotIn("Fillet.built", entries, counts)
            self.assertTrue(others, counts)

    def testTheGateChecksOneCleanSolid(self):
        from PartDesignTests.Compat.TestCompatCorpus import oneCleanSolid

        box = Part.makeBox(1, 1, 1)
        self.assertTrue(oneCleanSolid(box))
        face = Part.makePlane(1, 1, V(5, 0, 0))
        self.assertFalse(oneCleanSolid(Part.makeCompound([box, face])))
        self.assertFalse(oneCleanSolid(Part.makeCompound([box, Part.makeBox(1, 1, 1, V(3, 0, 0))])))
        self.assertTrue(oneCleanSolid(Part.makeCompound([box])))

    def testThePlatformLocalPathChecksItToo(self):
        """Review gen9a-r1 T2: the other platform's half of a platform-local model reduces shapes
        to type and solid count, so the live check runs there too (notOneCleanSolid)."""
        from PartDesignTests.Compat.TestCompatCorpus import notOneCleanSolid

        doc = App.newDocument("CompatBuiltLocal")
        try:
            box = Part.makeBox(1, 1, 1)
            stray = doc.addObject("Part::Feature", "Fillet")
            stray.Shape = Part.makeCompound([box, Part.makePlane(1, 1, V(5, 0, 0))])
            clean = doc.addObject("Part::Feature", "Clean")
            clean.Shape = box
            self.assertEqual(len(notOneCleanSolid(doc, {"Fillet", "Clean"})), 1)
            self.assertEqual(notOneCleanSolid(doc, {"Clean"}), [])
            self.assertEqual(notOneCleanSolid(doc, set()), [])
        finally:
            App.closeDocument(doc.Name)

    def testAStillRefusedObjectMakesNoEntry(self):
        old, _ = self.records()
        entries, others = CompatRecord.deltaEntries(old, json.loads(json.dumps(old)), "recompute")
        self.assertEqual((entries, others), ({}, []))

    def testAStaleEntryIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entries["Gone.built"] = entries["Fillet.built"]
        self.assertEqual(self.lines(old, new, entries), ["Gone.built: a delta entry that nothing compared"])

    def testTheRecordWithItApplied(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        applied, problems = CompatRecord.recordWithBuilt(old, entries)
        self.assertEqual(problems, [])
        self.assertEqual(applied["objects"]["Fillet"]["shape"], new["objects"]["Fillet"]["shape"])
        self.assertEqual(applied["objects"]["Ring"], old["objects"]["Ring"])
        self.assertIsNone(old["objects"]["Fillet"]["shape"])  # the saved record is left alone
        # an entry that applies nowhere is a problem (the platform-local form compares without it)
        entries["Gone.built"] = entries["Fillet.built"]
        old["objects"]["Ring"]["invalid"] = True
        entries["Ring.built"] = entries["Fillet.built"]
        _, problems = CompatRecord.recordWithBuilt(old, entries)
        self.assertEqual(len(problems), 2, problems)

    def testTheDifferenceCheckMustFindIt(self):
        from PartDesignTests.Compat.TestCompatCorpus import expectedCheckObjects

        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entry = dict(entries["Fillet.built"], passes=["recompute", "roundtrip"])
        self.assertEqual(expectedCheckObjects({"Fillet.built": entry}), {"Fillet"})
        # a built entry never holds at the open, which reads the refusal from the file
        self.assertEqual(expectedCheckObjects({"Fillet.built": entries["Fillet.built"]}), {"Fillet"})
        self.assertEqual(CompatRecord.deltasFor(entries, "open"), {})

    def testMakeDeltaWritesIt(self):
        from PartDesignTests.Compat import make_delta

        import sys

        if sys.platform not in ("win32", "darwin"):
            self.skipTest("no half of a generation is saved on this platform")
        ownGen, otherGen = ("gen9-macos", "gen9") if sys.platform == "darwin" else ("gen9", "gen9-macos")
        old, new = self.records()
        folder = tempfile.mkdtemp(prefix="compat_make_delta_built_")
        try:
            for passName in ("recompute", "roundtrip"):
                stem = f"{ownGen}-Model-ordered.{passName}.Doc"
                for rec, kind in ((old, "expected"), (new, "actual")):
                    with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                        json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            entry = make_delta.entryOf(found[ownGen]["Model"]["Doc"]["Fillet.built"])
            self.assertEqual(entry["passes"], ["recompute", "roundtrip"])
            self.assertEqual(entry["built"]["shape"], new["objects"]["Fillet"]["shape"])
            # two passes that built different results stop it
            other = json.loads(json.dumps(new))
            other["objects"]["Fillet"]["shape"]["volume"] = 249509.5
            with open(os.path.join(folder, f"{ownGen}-Model-ordered.roundtrip.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(other, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("Fillet.built differs" in p for p in problems), problems)
            # the other platform's half takes no built entry from this platform's report
            for rec, kind in ((old, "expected"), (new, "actual")):
                path = os.path.join(folder, f"{otherGen}-Model-ordered.recompute.Doc.{kind}.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(rec, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("own gate report" in p for p in problems), problems)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatBuiltProps(unittest.TestCase):
    """A refusal's list properties in its `built` entry (ops#1367, train B1's PR 677): a Pipe that
    fork-2.0.0 refused leaves its SpineEnds list empty, and the build that makes it fills it. The
    one `built` entry holds such a list (a list property the refusal left empty), and nothing else
    may; a valid object's list change still needs its own entry. Hand-made records."""

    ENDS = [[0.0, 0.0, 0.0], [13.5, -13.5, 10.0]]

    def records(self):
        old = {"objects": {
            "Spine": {"type": "Part::Feature", "id": 1, "invalid": False, "touched": False,
                      "props": {"Labels": ["App::PropertyStringList", []]},
                      "shape": {"type": "Wire", "counts": [0, 0, 3, 4], "length": 40.0}},
            "Pipe": {"type": "PartDesign::AdditivePipe", "id": 2, "invalid": True, "touched": False,
                     "props": {"Spine": ["App::PropertyLink", "Spine"],
                               "Sections": ["App::PropertyLinkSubList", []],
                               "SpineEnds": ["App::PropertyVectorList", []],
                               "SpineEndsOf": ["App::PropertyStringList", []],
                               "StudioScope": ["App::PropertyStringList", []]},
                     "shape": None, "names": None}}}
        new = json.loads(json.dumps(old))
        p = new["objects"]["Pipe"]
        p.update(invalid=False, names=["Face c=(1.0000,2.0000,3.0000) m=4.0000 : Face1"],
                 shape={"type": "Solid", "counts": [1, 5, 9, 6], "volume": 1234.5})
        p["props"]["SpineEnds"][1] = json.loads(json.dumps(self.ENDS))
        p["props"]["SpineEndsOf"][1] = ["Spine", "*", "Edge1"]
        return old, new

    def lines(self, old, new, deltas=None):
        return CompatRecord.compare(old, new, "recompute", deltas=deltas, allDeltas=True)[0]

    def testARefusalThatBuildsWithFilledListsPasses(self):
        old, new = self.records()
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(list(entries), ["Pipe.built"])
        props = entries["Pipe.built"]["built"]["props"]
        # only the result lists that the refusal left empty and the result fills
        self.assertEqual(sorted(props), ["SpineEnds", "SpineEndsOf"])
        self.assertEqual(props["SpineEnds"], ["App::PropertyVectorList", self.ENDS])
        self.assertEqual(self.lines(old, new, entries), [])

    def testWithoutThemTheListsAreRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        del entries["Pipe.built"]["built"]["props"]
        text = "\n".join(self.lines(old, new, entries))
        self.assertIn("Pipe.SpineEnds", text)
        self.assertIn("Pipe.SpineEndsOf", text)

    def testTheListsArePinned(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        moved = json.loads(json.dumps(new))
        moved["objects"]["Pipe"]["props"]["SpineEnds"][1][1][0] = 13.6
        self.assertTrue(any("Pipe.SpineEnds" in l for l in self.lines(old, moved, entries)))
        longer = json.loads(json.dumps(new))
        longer["objects"]["Pipe"]["props"]["SpineEndsOf"][1].append("Edge2")
        self.assertTrue(any("Pipe.SpineEndsOf" in l for l in self.lines(old, longer, entries)))
        # a list the entry doesn't hold, filled by the build, is red too
        more = json.loads(json.dumps(new))
        more["objects"]["Pipe"]["props"]["Sections"][1] = [["Spine", ["Edge1"]]]
        self.assertTrue(any("Pipe.Sections" in l for l in self.lines(old, more, entries)))

    def testAnInputListTheRefusalLeftEmptyStaysRed(self):
        # an empty list that isn't a result list (BUILT_LIST_PROPS) is an input: filled with the
        # solid, it isn't written into the entry and stays red (skeptic, s2314)
        old, new = self.records()
        new["objects"]["Pipe"]["props"]["StudioScope"][1] = ["Spine"]
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertNotIn("StudioScope", entries["Pipe.built"]["built"]["props"])
        self.assertTrue(any("Pipe.StudioScope" in l for l in others), others)
        # nor may a hand-written entry hold it
        entries["Pipe.built"]["built"]["props"]["StudioScope"] = ["App::PropertyStringList", ["Spine"]]
        lines = self.lines(old, new, entries)
        self.assertTrue(any(l.startswith("Pipe.built: its StudioScope is no result list") for l in lines), lines)
        # and another type's lists of the same name aren't a result's
        other = json.loads(json.dumps(old))
        other["objects"]["Pipe"]["type"] = "PartDesign::AdditiveLoft"
        built, _ = CompatRecord.deltaEntries(other, dict(new, objects=dict(
            new["objects"], Pipe=dict(new["objects"]["Pipe"], type="PartDesign::AdditiveLoft"))), "recompute")
        self.assertNotIn("props", built["Pipe.built"]["built"])

    def testAValidObjectsListChangeNeedsItsOwnEntry(self):
        old, new = self.records()
        new["objects"]["Spine"]["props"]["Labels"][1] = ["a", "b"]
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(list(entries), ["Pipe.built"])
        self.assertNotIn("Labels", entries["Pipe.built"]["built"]["props"])
        self.assertTrue(any("Spine.Labels" in l for l in others), others)
        # and no built entry may carry it: a valid object takes no built entry
        entries["Spine.built"] = {"built": dict(entries["Pipe.built"]["built"],
                                                props={"Labels": new["objects"]["Spine"]["props"]["Labels"]})}
        text = "\n".join(self.lines(old, new, entries))
        self.assertIn("Spine.built: the saved record is no refusal", text)
        self.assertIn("Spine.Labels", text)

    def testOnlyListsTheRefusalLeftEmptyJoin(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        cases = {
            "no result list": {"Spine": ["App::PropertyLink", "Other"]},
            "another type": {"SpineEnds": ["App::PropertyStringList", ["x"]]},
            "an empty new list": {"SpineEnds": ["App::PropertyVectorList", []]},
            "no list": {"SpineEnds": ["App::PropertyVectorList", 3]},
            "no saved property": {"Extra": ["App::PropertyStringList", ["x"]]},
        }
        # a result list the saved record holds filled is no refusal's emptied list
        filled = json.loads(json.dumps(old))
        filled["objects"]["Pipe"]["props"]["SpineEnds"][1] = [[1.0, 1.0, 1.0]]
        lines = self.lines(filled, new, entries)
        self.assertTrue(any(l.startswith("Pipe.built: its SpineEnds isn't a list property the refusal left empty")
                            for l in lines), lines)
        for case, props in cases.items():
            bad = json.loads(json.dumps(entries))
            bad["Pipe.built"]["built"]["props"] = props
            lines = self.lines(old, new, bad)
            self.assertTrue(any(l.startswith("Pipe.built: its ") for l in lines), (case, lines))
            _, problems = CompatRecord.recordWithBuilt(old, bad)
            self.assertEqual(len(problems), 1, (case, problems))
        bad = json.loads(json.dumps(entries))
        bad["Pipe.built"]["built"]["refs"] = {}
        self.assertTrue(any("which no built entry may" in l for l in self.lines(old, new, bad)))

    def testNoOtherEntryMayCoverThem(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entries["Pipe.SpineEnds[1][0]"] = {"old": 13.5, "new": 13.5, "rel": 1e-9}
        lines = self.lines(old, new, entries)
        self.assertEqual(
            lines, ["Pipe.SpineEnds[1][0]: the property is part of Pipe.built; no other entry may cover it"]
        )

    def testMakeDeltaWritesThem(self):
        from PartDesignTests.Compat import make_delta

        import sys

        if sys.platform not in ("win32", "darwin"):
            self.skipTest("no half of a generation is saved on this platform")
        ownGen = "gen9-macos" if sys.platform == "darwin" else "gen9"
        old, new = self.records()
        folder = tempfile.mkdtemp(prefix="compat_make_delta_built_props_")
        try:
            def write(passName, rec, kind):
                path = os.path.join(folder, f"{ownGen}-Model-ordered.{passName}.Doc.{kind}.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(rec, fh)

            for passName in ("recompute", "roundtrip"):
                write(passName, old, "expected")
                write(passName, new, "actual")
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            held = found[ownGen]["Model"]["Doc"]
            self.assertEqual(list(held), ["Pipe.built"])
            entry = make_delta.entryOf(held["Pipe.built"])
            self.assertEqual(entry["built"]["props"]["SpineEndsOf"], ["App::PropertyStringList", ["Spine", "*", "Edge1"]])
            # the written entry holds at the gate
            self.assertEqual(self.lines(old, new, {"Pipe.built": entry}), [])
            # two passes that filled a list differently stop it
            other = json.loads(json.dumps(new))
            other["objects"]["Pipe"]["props"]["SpineEnds"][1][1][2] = 11.0
            write("roundtrip", other, "actual")
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("Pipe.built differs" in p and "SpineEnds" in p for p in problems), problems)
            # a pass whose entry holds lists the other's doesn't stops it, whichever comes first
            bare = json.loads(json.dumps(new))
            bare["objects"]["Pipe"]["props"]["SpineEnds"][1] = []
            bare["objects"]["Pipe"]["props"]["SpineEndsOf"][1] = []
            for first, second in ((new, bare), (bare, new)):
                write("recompute", first, "actual")
                write("roundtrip", second, "actual")
                _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
                self.assertTrue(any("holds the lists" in p for p in problems), problems)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatNamesAndTypeEntries(unittest.TestCase):
    """FreeCAD-CH (ops#1377, notes/compat-names-type-entries.md): an object's names lines that went
    and came, and its shape's type, are recordable as exact entries, held exactly; every other line
    and change stays red. Hand-made records: a fillet whose compound became a solid with new
    elements (PR 646's case), and a cap whose sliver face and its edge went (PR 680's)."""

    @staticmethod
    def line(kind, x, m, name):
        return f"{kind} c=({x:.4f},0.0000,0.0000) m={m:.4f} : {name}"

    def records(self):
        L = self.line
        kept = [L("Face", 1, 10, "_;_;{Box};MLN;1;F;0;_;_"), L("Edge", 2, 5, "_;_;{Box};MLN;1;E;0;_;_")]
        old = {"objects": {"Fillet": {
            "type": "PartDesign::Fillet", "id": 3,
            "shape": {"type": "Compound", "counts": [1, 3, 4, 2], "volume": 100.0, "area": 50.0},
            "names": sorted(kept + [L("Face", 3, 7, "_;_;{Fillet};FLT;0;F;0;GEN;_"),
                                    L("Edge", 4, 2, "_;_;{Fillet};FLT;0;E;0;GEN;_")])}}}
        new = json.loads(json.dumps(old))
        f = new["objects"]["Fillet"]
        f["shape"].update(type="Solid", counts=[1, 4, 6, 4], volume=101.0)
        f["names"] = sorted(kept + [L("Face", 3, 6, "_;_;{Fillet};FLT;0;F;0;GEN;_,_;_;{Box};MLN;2;F;0;_;_"),
                                    L("Face", 5, 1, "_;_;{Fillet};FLT;0;F;1;GEN;_"),
                                    L("Edge", 6, 3, "_;_;{Fillet};FLT;0;E;1;GEN;_")])
        return old, new

    def lines(self, old, new, deltas=None, stage="recompute"):
        return CompatRecord.compare(old, new, stage, deltas=deltas)[0]

    def testTheEntriesMadeOfTheChangeHoldIt(self):
        old, new = self.records()
        self.assertTrue(any(l.startswith("Fillet.names: 2 lines gone, 3 new") for l in self.lines(old, new)))
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(entries["Fillet.shape.type"], {"exact": True, "old": "Compound", "new": "Solid"})
        names = entries["Fillet.names"]
        self.assertEqual((len(names["gone"]), len(names["new"])), (2, 3))
        self.assertEqual(names["gone"], sorted(set(old["objects"]["Fillet"]["names"]) - set(new["objects"]["Fillet"]["names"])))
        self.assertEqual(self.lines(old, new, entries), [])

    def testALineOutsideTheEntryIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        extra = json.loads(json.dumps(new))
        extra["objects"]["Fillet"]["names"].remove(self.line("Edge", 2, 5, "_;_;{Box};MLN;1;E;0;_;_"))
        lines = self.lines(old, extra, entries)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("Fillet.names: 1 lines gone, 0 new"), lines)
        missing = json.loads(json.dumps(new))
        missing["objects"]["Fillet"]["names"].remove(entries["Fillet.names"]["new"][0])
        lines = self.lines(old, missing, entries)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("Fillet.names: 1 lines gone, 0 new"), lines)

    def testAGoneLineTheRecordLacksIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entries["Fillet.names"]["gone"].append(self.line("Vertex", 9, 0, "-"))
        lines = self.lines(old, new, entries)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Fillet.names (the delta's gone line not in the record)", lines[0])

    def testTheNewLinesHoldOnTheOtherPlatform(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        other = json.loads(json.dumps(new))
        names = other["objects"]["Fillet"]["names"]
        drifted = self.line("Face", 5, 1.0002, "_;_;{Fillet};FLT;0;F;1;GEN;_")  # m= 2e-4 relative
        names[names.index(self.line("Face", 5, 1, "_;_;{Fillet};FLT;0;F;1;GEN;_"))] = drifted
        edge = self.line("Edge", 6, 3, "_;_;{Fillet};FLT;0;E;1;GEN;_")
        names[names.index(edge)] = edge.replace("c=(6.0000,", "c=(6.0001,")  # one rounding unit
        self.assertEqual(self.lines(old, other, entries), [])
        names[names.index(edge.replace("c=(6.0000,", "c=(6.0001,"))] = edge.replace("c=(6.0000,", "c=(6.0100,")
        self.assertEqual(len(self.lines(old, other, entries)), 1)

    def testAFaceAndItsEdgeGone(self):
        # PR 680's sliver: two lines gone, none new; the area and volume rows, the counts exact
        old, new = self.records()
        new = json.loads(json.dumps(old))
        f = new["objects"]["Fillet"]
        f["names"] = [l for l in f["names"] if "{Fillet}" not in l]
        f["shape"].update(counts=[1, 2, 3, 2], area=49.9985, volume=100.0014)
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual((len(entries["Fillet.names"]["gone"]), entries["Fillet.names"]["new"]), (2, []))
        self.assertNotIn("Fillet.shape.type", entries)
        self.assertEqual(entries["Fillet.shape.counts[1]"], {"exact": True, "old": 3, "new": 2})
        self.assertIn("Fillet.shape.area", entries)
        self.assertEqual(self.lines(old, new, entries), [])

    def testAShapeTypeEntryIsExact(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        entries["Fillet.shape.type"]["new"] = "Shell"
        lines = self.lines(old, new, entries)
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("Fillet.shape.type (the delta's new value)", lines[0])
        for where, a, b in ((".shape.type", "Solid", "Solid"), (".shape.type", "Compound", "Sphere"),
                            (".shape.kind", "Compound", "Solid"), (".Label", "Compound", "Solid")):
            self.assertFalse(CompatRecord.shapeTypeRecordable("Fillet" + where, a, b), (where, a, b))
        self.assertTrue(CompatRecord.shapeTypeRecordable("Fillet.shape.type", "Compound", "Solid"))

    def testWithoutNamesComparedTheEntryChecksNothing(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(CompatRecord.compare(old, new, "recompute", names=False, deltas=entries)[0], [])

    def testAnEmptyOrMalformedNamesEntryIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        good = entries["Fillet.names"]
        line = self.line("Face", 1, 10, "_;_;{Box};MLN;1;F;0;_;_")
        for bad in ({"exact": True, "gone": [], "new": []}, {"gone": good["gone"], "new": good["new"]},
                    [good["gone"], good["new"]], {"exact": True, "gone": [line], "new": [line]}):
            entries["Fillet.names"] = bad
            self.assertTrue(any("Fillet.names (a delta can't hold this change)" in l
                                for l in self.lines(old, new, entries)), bad)

    def testAnEntryOnAnObjectWithoutNamesIsStale(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        del old["objects"]["Fillet"]["names"]
        lines = self.lines(old, new, {"Fillet.names": entries["Fillet.names"]})
        self.assertIn("Fillet.names: a delta entry that nothing compared", lines)

    def testAnEntryWithTheBuildUnchangedIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        lines = self.lines(old, json.loads(json.dumps(old)), {"Fillet.names": entries["Fillet.names"]})
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("Fillet.names: 3 lines gone, 2 new"), lines)

    def testAGoneLineListedTwiceNeedsTwoInTheRecord(self):
        old, new = self.records()
        twice = self.line("Face", 3, 7, "_;_;{Fillet};FLT;0;F;0;GEN;_")
        old["objects"]["Fillet"]["names"] = sorted(old["objects"]["Fillet"]["names"] + [twice])
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(entries["Fillet.names"]["gone"].count(twice), 2)
        self.assertEqual(self.lines(old, new, entries), [])
        single = json.loads(json.dumps(old))
        single["objects"]["Fillet"]["names"].remove(twice)
        lines = self.lines(single, new, entries)
        self.assertTrue(any("the delta's gone line not in the record" in l for l in lines), lines)

    def testANamesEntryBesideAPlacementMoveIsRed(self):
        old, new = self.records()
        for rec, x in ((old, 0.0), (new, 1.0)):
            rec["objects"]["Fillet"]["props"] = {"Placement": ["App::PropertyPlacement",
                                                               {"base": [x, 0.0, 0.0], "rotation": [0.0, 0.0, 0.0, 1.0]}]}
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertNotIn("Fillet.names", entries)
        self.assertTrue(any(l.startswith("Fillet.names:") for l in others), others)
        entries["Fillet.names"] = CompatRecord.deltaEntries(*self.records(), "recompute")[0]["Fillet.names"]
        lines = self.lines(old, new, entries)
        self.assertTrue(any("Fillet.names (a names entry beside a placement move)" in l for l in lines), lines)

    def testTheForcedMigrationSectionIsTheRehearsalsOnly(self):
        # FreeCAD-CH (ops#1374, gate rule (a)): the forced naming migration's own results
        folder = tempfile.mkdtemp()
        try:
            body = {"format": 1, "issue": "ops#1", "label": "compat-change", "approved": "a",
                    "why": "w", "changes": {"D": {"P.x": {"old": 1.0, "new": 2.0}}}}
            path = os.path.join(folder, "M.delta.json")

            def write():
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(body, fh)

            write()
            # Without a section, the rehearsal compares with "changes" and records no reference
            self.assertEqual(CompatRecord.loadDeltas(folder, "M", forced=True), body["changes"])
            self.assertEqual(CompatRecord.forcedCounts(folder, "M"), {})
            guess = {"alternatives": [], "index": 0, "kind": "index", "original": "Vertex1",
                     "property": "AttachmentSupport"}
            forced = {"D": {
                "Pt.AttachmentSupport[0] (Vertex1 -> ?Vertex1).broken":
                    {"exact": True, "old": None, "new": True},
                "Pl.guesses": {"exact": True, "old": [], "new": [guess]},
                "Pl.Placement.rotation[0]": {"old": 0.1, "new": 0.2},
                "Pl.guessesX": {"exact": True, "old": [], "new": [guess]},
            }}
            body["forcedMigration"] = {"why": "the forced path", "changes": forced}
            write()
            # It replaces "changes" whole, in the rehearsal only
            self.assertEqual(CompatRecord.loadDeltas(folder, "M", forced=True), forced)
            self.assertEqual(CompatRecord.loadDeltas(folder, "M"), body["changes"])
            # A section must pin each document's counts, as whole numbers
            with self.assertRaises(ValueError):
                CompatRecord.forcedCounts(folder, "M")
            for bad in ({"D": {"moved": 1}}, {"D": {"moved": -1, "broken": 0}},
                        {"D": {"moved": 1.0, "broken": 0}}, {}):
                body["forcedMigration"]["counts"] = bad
                write()
                with self.assertRaises(ValueError):
                    CompatRecord.forcedCounts(folder, "M")
            body["forcedMigration"]["counts"] = {"D": {"moved": 4, "broken": 28}}
            write()
            self.assertEqual(CompatRecord.forcedCounts(folder, "M"), {"D": (4, 28)})
            del body["forcedMigration"]["why"]
            write()
            with self.assertRaises(ValueError):
                CompatRecord.loadDeltas(folder, "M", forced=True)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def testAGuessesEntryIsExactAndOnlyAtItsKey(self):
        # FreeCAD-CH (ops#1374): a reference a release broke binds again, warned (a tier-3 guess)
        old, new = self.records()
        guess = {"alternatives": [], "index": 0, "kind": "tier3", "original": "Vertex1",
                 "property": "AttachmentSupport"}
        new["objects"]["Fillet"]["guesses"] = [guess]
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(entries["Fillet.guesses"], {"exact": True, "old": [], "new": [guess]})
        self.assertFalse(any("guesses" in l for l in others), others)
        self.assertEqual(self.lines(old, new, entries), [])
        # The build must give the entry's new records exactly
        other = json.loads(json.dumps(new))
        other["objects"]["Fillet"]["guesses"][0]["original"] = "Vertex2"
        lines = self.lines(old, other, entries)
        self.assertTrue(any("Fillet.guesses (the delta's new value)" in l for l in lines), lines)
        # Without the entry it stays red
        lines = self.lines(old, new, {k: v for k, v in entries.items() if k != "Fillet.guesses"})
        self.assertTrue(any(l.startswith("Fillet.guesses:") for l in lines), lines)
        for where, a, b in (("Fillet.guesses", [], []),
                            ("Fillet.names", [], [guess]),
                            ("Fillet.Base", ["Edge1"], ["Edge2"]),
                            ("Fillet.props.guesses", [], [guess]),
                            ("Fillet.Base[0] (Edge1 -> Edge2).guesses", [], [guess]),
                            ("Fillet.shape.counts", [1, 2], [1, 3]),
                            ("Fillet.guesses", [], ["Vertex1"]),
                            ("Fillet.guesses", [], guess)):
            self.assertFalse(CompatRecord.guessesRecordable(where, a, b), (where, a, b))
        self.assertTrue(CompatRecord.guessesRecordable("Fillet.guesses", [], [guess]))
        # An older generation's reduced record (olderForm): the entry checks nothing, and the
        # reduced guesses compare as without it
        aged = json.loads(json.dumps(old))
        aged["objects"]["Fillet"][CompatRecord.OLDER_GUESSES] = True
        only = {"Fillet.guesses": entries["Fillet.guesses"]}
        self.assertEqual(self.lines(aged, old, only), [])
        moved = json.loads(json.dumps(old))
        moved["objects"]["Fillet"]["guesses"] = [["AttachmentSupport", 0, "Vertex1"]]
        lines = self.lines(aged, moved, only)
        self.assertTrue(any(l.startswith("Fillet.guesses:") for l in lines), lines)
        self.assertFalse(CompatRecord.guessesRecordable("Fillet[0].guesses", [], [guess]))
        # A list-valued property can't change through an exact entry at its own key
        entry = CompatRecord.exactEntry(["Edge1"], ["Edge2"])
        c = CompatRecord._Comparison(CompatRecord.TOLERANCE["recompute"], {"Fillet.Base": entry})
        c.exact("Fillet.Base", ["Edge1"], ["Edge2"], entry)
        self.assertTrue(any("a delta can't hold this change" in l for l in c.lines), c.lines)

    def testOnlyAnObjectsOwnShapeTypeFromTheList(self):
        for where, a, b in (("Fillet.shape.type", "Compound", "Compound"),
                            ("Fillet.shape.box.shape.type", "Compound", "Solid"),
                            ("Fillet.Base[0] (Edge1 -> Edge2).shape.type", "Edge", "Face"),
                            ("Fillet.shape.type", "Compound", 3)):
            self.assertFalse(CompatRecord.shapeTypeRecordable(where, a, b), (where, a, b))

    def testTheDifferenceCheckSkipsANamesEntry(self):
        from PartDesignTests.Compat import TestCompatCorpus

        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        names = {"Fillet.names": dict(entries["Fillet.names"], passes=["recompute", "roundtrip"])}
        self.assertEqual(TestCompatCorpus.expectedCheckObjects(names), set())
        typed = dict(names, **{"Fillet.shape.type": dict(entries["Fillet.shape.type"], passes=["recompute"])})
        self.assertEqual(TestCompatCorpus.expectedCheckObjects(typed), {"Fillet"})

    def testMakeDeltaMergesTheEntriesOverPasses(self):
        from PartDesignTests.Compat import make_delta

        old, new = self.records()
        folder = tempfile.mkdtemp(prefix="compat_make_delta_names_")
        try:
            for order in ("ordered", "alone"):
                for passName in ("recompute", "roundtrip"):
                    stem = f"gen1-Model-{order}.{passName}.Doc"
                    for rec, kind in ((old, "expected"), (new, "actual")):
                        with open(os.path.join(folder, f"{stem}.{kind}.json"), "w", encoding="utf-8") as fh:
                            json.dump(rec, fh)
            found, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertEqual(problems, [])
            held = found["gen1"]["Model"]["Doc"]
            names = make_delta.entryOf(held["Fillet.names"])
            self.assertEqual(names["passes"], ["recompute", "roundtrip"])
            self.assertEqual(len(names["gone"]), 2)
            self.assertEqual(make_delta.entryOf(held["Fillet.shape.type"]),
                             {"exact": True, "old": "Compound", "new": "Solid", "passes": ["recompute", "roundtrip"]})
            other = json.loads(json.dumps(new))
            other["objects"]["Fillet"]["names"].pop()
            with open(os.path.join(folder, "gen1-Model-alone.roundtrip.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(other, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("Fillet.names's new" in p for p in problems), problems)
            # a pass whose lines differ in what went only
            other = json.loads(json.dumps(new))
            other["objects"]["Fillet"]["names"].remove(self.line("Edge", 2, 5, "_;_;{Box};MLN;1;E;0;_;_"))
            with open(os.path.join(folder, "gen1-Model-alone.roundtrip.Doc.actual.json"), "w",
                      encoding="utf-8") as fh:
                json.dump(other, fh)
            _, problems = make_delta.collect(folder, CompatRecord.DELTA_TOLERANCE[0])
            self.assertTrue(any("Fillet.names's gone" in p for p in problems), problems)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


class TestCompatNamesBothKinds(unittest.TestCase):
    """FreeCAD-CH (ops#1377 with ops#1216): one record whose objects need both kinds of names
    entry. A line that kept its name at another measure is a pairs entry (`namesEntry`); a line
    whose name changed is a gone/new entry. One object's entry is of one kind: a mixed entry is
    red. Hand-made records."""

    LINE = "Face c=(1.0000,2.0000,3.0000) m={} : _;_;{{{}}};MLN;26;F;0;_;_"
    VERTEX = "Vertex c=(0.0000,0.0000,0.0000) m=0.0000 : -"

    def records(self):
        old = {"objects": {
            "Pad": {"type": "PartDesign::Pad", "names": [self.LINE.format("10.0000", "Box"), self.VERTEX]},
            "Pocket": {"type": "PartDesign::Pocket", "names": [self.LINE.format("10.0000", "Box"), self.VERTEX]}}}
        new = json.loads(json.dumps(old))
        new["objects"]["Pad"]["names"][0] = self.LINE.format("10.0200", "Box")  # measure moved
        new["objects"]["Pocket"]["names"][0] = self.LINE.format("10.0000", "Cylinder")  # renamed
        return old, new

    def lines(self, old, new, deltas=None):
        return CompatRecord.compare(old, new, "recompute", deltas=deltas)[0]

    def testEachObjectGetsItsKind(self):
        old, new = self.records()
        self.assertEqual(len(self.lines(old, new)), 2)
        entries, others = CompatRecord.deltaEntries(old, new, "recompute")
        self.assertEqual(others, [])
        self.assertEqual(entries["Pad.names"],
                         {"lines": [[self.LINE.format("10.0000", "Box"), self.LINE.format("10.0200", "Box")]]})
        self.assertEqual(entries["Pocket.names"],
                         {"exact": True, "gone": [self.LINE.format("10.0000", "Box")],
                          "new": [self.LINE.format("10.0000", "Cylinder")]})
        self.assertEqual(self.lines(old, new, entries), [])

    def testEachKindStaysRedOnTheOtherObjectsChange(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        swapped = {"Pad.names": entries["Pocket.names"], "Pocket.names": entries["Pad.names"]}
        text = "\n".join(self.lines(old, new, swapped))
        self.assertIn("Pad.names", text)
        self.assertIn("Pocket.names", text)

    def testAMixedEntryIsRed(self):
        old, new = self.records()
        entries, _ = CompatRecord.deltaEntries(old, new, "recompute")
        mixed = dict(entries["Pocket.names"], lines=entries["Pad.names"]["lines"])
        deltas = {"Pad.names": entries["Pad.names"], "Pocket.names": mixed}
        text = "\n".join(self.lines(old, new, deltas))
        self.assertIn("Pocket.names (a delta can't hold this change)", text)


class TestCompatReopenBoxGap(unittest.TestCase):
    """make_generation's reopen check (ops#785): a reopened shape that differs from the saved one
    in its optimal box alone, within OPTIMAL_BOX_GAP (OCCT's 1e-7 face-tolerance gap), is the same
    shape; anything else still refuses the model."""

    SAVED = {
        "type": "Solid",
        "volume": 289.54547252708784,
        "area": 392.5099694522687,
        "box": [-7.0000001, -7.0000001, -2.0, 7.0, 7.0000001, 2.0],
        "counts": [1, 3, 5, 3],
        "centre": [0.0, 0.0, -0.13020100612884333],
    }

    def reopened(self, **changes):
        entry = json.loads(json.dumps(self.SAVED))
        entry.update(changes)
        return entry

    def lines(self, reopened):
        from PartDesignTests.Compat import make_generation

        record = {"objects": {"Revolution": {"type": "PartDesign::Revolution", "shape": self.SAVED}}}
        return make_generation.unexpectedDeltas(
            "Model", "Doc", record, {"Revolution": {"shape": reopened}}
        )

    def testTheFaceToleranceGapAloneIsTheSameShape(self):
        """Must pass: ops#785's own delta, xmax 7 -> 7.0000001."""
        box = [-7.0000001, -7.0000001, -2.0, 7.0000001, 7.0000001, 2.0]
        self.assertEqual(self.lines(self.reopened(box=box)), [])

    def testABoxBeyondTheGapIsRed(self):
        """Must fail: a box 1e-6 out."""
        box = [-7.0000001, -7.0000001, -2.0, 7.000001, 7.0000001, 2.0]
        self.assertEqual(len(self.lines(self.reopened(box=box))), 1)

    def testAnotherFieldIsRedEvenWithinTheGap(self):
        """Must fail: the box within the gap, but the volume, the centre or the counts changed."""
        box = [-7.0000001, -7.0000001, -2.0, 7.0000001, 7.0000001, 2.0]
        for changes in (
            {"volume": 289.54547252708784 + 1e-9},
            {"centre": [0.0, 0.0, -0.1302010061]},
            {"counts": [1, 3, 6, 4]},
            {"type": "Shell"},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(len(self.lines(self.reopened(box=box, **changes))), 1)

    def testAnotherShapeKindIsRed(self):
        """Must fail: a key added (`unbounded`), a saved entry with no box (infinite) or none."""
        box = [-7.0000001, -7.0000001, -2.0, 7.0000001, 7.0000001, 2.0]
        from PartDesignTests.Compat import make_generation

        reopened = self.reopened(box=box, unbounded=[1])
        self.assertEqual(len(self.lines(reopened)), 1)
        infinite = {"type": "Face", "infinite": True, "counts": [0, 1, 0, 0]}
        self.assertFalse(make_generation.optimalBoxGapOnly(infinite, self.reopened(box=box)))
        self.assertFalse(make_generation.optimalBoxGapOnly(None, self.reopened(box=box)))


class TestCompatBoxExplained(unittest.TestCase):
    """The optimal box's gap (ops#855, ops#785): a live record carries each side's exact extremum,
    and a box coordinate that differs is the same only when both values are that extremum or it
    plus exactly OPTIMAL_BOX_GAP (1e-7) outward. Designed shapes: a torus (major radius 5, minor 2,
    axis z: x, y in [-7, 7], z in [-2, 2], every side reached by a circle edge) and a sphere of
    radius 3 (its poles are degenerated edges, and y and -x are reached inside the face, so those
    sides are measured with BRepExtrema)."""

    @classmethod
    def setUpClass(cls):
        cls.entry = CompatRecord._shapeEntry(Part.makeTorus(5, 2))

    def compared(self, box, actual=None):
        actual = actual or self.entry
        expected = {k: v for k, v in actual.items() if k not in CompatRecord.BOX_EXPLANATION}
        expected["box"] = box
        lines, _ = CompatRecord.compare(
            {"objects": {"T": {"type": "Part::Feature", "id": 1, "shape": expected}}},
            {"objects": {"T": {"type": "Part::Feature", "id": 1, "shape": actual}}},
            "open",
        )
        return lines

    def assertExact(self, entry, values):
        for i, (value, expected) in enumerate(zip(entry["boxExact"], values)):
            self.assertIsNotNone(value, i)
            self.assertAlmostEqual(value, expected, delta=1e-11, msg=i)

    def testTheExactExtremaAreTheTorusOwn(self):
        self.assertExact(self.entry, [-7, -7, -2, 7, 7, 2])

    def testASphereIsMeasuredOnItsFace(self):
        sphere = CompatRecord._shapeEntry(Part.makeSphere(3))
        self.assertExact(sphere, [-3, -3, -3, 3, 3, 3])
        box = [-3.0, -3.0, -3.0, 3.0, 3.0, 3.0]
        box[4] += 1e-7
        self.assertEqual(self.compared(box, sphere), [])
        box[4] += 1e-7
        self.assertEqual(len(self.compared(box, sphere)), 1)

    def testTheExplanationIsNeverComparedItself(self):
        self.assertEqual(self.compared(list(self.entry["box"])), [])

    def testTheGapOutwardOnAnySideIsTheSameShape(self):
        exact = [-7.0, -7.0, -2.0, 7.0, 7.0, 2.0]
        for i, side in enumerate([-1, -1, -1, 1, 1, 1]):
            box = list(exact)
            box[i] += side * 1e-7
            self.assertEqual(self.compared(box), [], i)

    def testAnythingButTheGapIsRed(self):
        exact = [-7.0, -7.0, -2.0, 7.0, 7.0, 2.0]
        for change in (0.5e-7, 2e-7, -1e-7, 1e-6):
            box = list(exact)
            box[3] += change
            self.assertEqual(len(self.compared(box)), 1, change)
            self.assertIn("shape.box[3]", self.compared(box)[0])

    def testALooseFaceToleranceOpensNoWiderWindow(self):
        """The gap is 1e-7 whatever the face's tolerance: a torus whose faces hold 1e-4 still takes
        the 1e-7 gap, and 1e-4 is red."""
        torus = Part.makeTorus(5, 2)
        torus.fixTolerance(1e-4, Part.Face)
        entry = CompatRecord._shapeEntry(torus)
        exact = [-7.0, -7.0, -2.0, 7.0, 7.0, 2.0]
        box = list(exact)
        box[4] += 1e-7
        self.assertEqual(self.compared(box, entry), [])
        box[4] = 7.0 + 1e-4
        self.assertEqual(len(self.compared(box, entry)), 1)

    def testWithoutTheExplanationTheBoxIsStrict(self):
        plain = {k: v for k, v in self.entry.items() if k not in CompatRecord.BOX_EXPLANATION}
        box = list(plain["box"])
        box[4] += 1e-7
        self.assertEqual(len(self.compared(box, plain)), 1)

    def testAShapeWithoutFacesHasNoExplanation(self):
        entry = CompatRecord._shapeEntry(Part.makeCircle(3))
        self.assertNotIn("boxExact", entry)


class TestCompatOrderMark(unittest.TestCase):
    """The order mark (notes/compat-platform-order.md, ops#1367, ops#1216): a reference's delta
    rows serve it at whatever index the build gives the same kind of element (rule 1), and the
    other-platform half compares no face, edge or vertex count (rule 2). Hand-made records: a
    datum on a chamfer face, face 4 of its feature when saved, which a change moves by 0.007 mm;
    the build that recorded the rows numbers it Face6, this one Face5."""

    SLOT = "Point.AttachmentSupport[0]"

    def records(self, newSub="Face5", oldSub="Face4"):
        def rec(sub, area, centre, counts):
            return {"objects": {
                "Chamfer": {"type": "PartDesign::Chamfer", "id": 1, "invalid": False,
                            "shape": {"type": "Solid", "counts": counts, "volume": 20004.77,
                                      "area": 4000.5}},
                "Point": {"type": "PartDesign::Point", "id": 2, "invalid": False, "props": {},
                          "refs": {"AttachmentSupport[0]": {
                              "target": "Chamfer", "sub": sub,
                              "key": {"kind": "Face", "area": area, "centre": centre}}}}}}
        old = rec(oldSub, 26.315177141236354, [-12.43585441570518, -12.435854414957852, 10.19], [1, 15, 23, 12])
        new = rec(newSub, 25.449597625412387, [-12.442575587290207, -12.442575587912902, 10.19], [1, 15, 23, 12])
        return old, new

    def rows(self, sub="Face6", oldSub="Face4"):
        # as the other platform's build recorded them: its own index, its own round-off
        label = f"{self.SLOT} ({oldSub} -> {sub})"
        return {
            label + ".area": {"old": 26.315177141236354, "new": 25.44959759355138, "rel": 1e-8},
            label + ".centre[0]": {"old": -12.43585441570518, "new": -12.442575585673175, "rel": 1e-8},
            label + ".centre[1]": {"old": -12.435854414957852, "new": -12.442575589521537, "rel": 1e-8},
        }

    def lines(self, old, new, deltas, anySub=True):
        return CompatRecord.compare(old, new, "recompute", deltas=deltas, anySub=anySub)[0]

    def testARenumberedReferenceTakesTheRows(self):
        old, new = self.records()
        self.assertEqual(self.lines(old, new, self.rows()), [])

    def testWithoutTheMarkTheRowsServeTheirIndexOnly(self):
        old, new = self.records()
        text = "\n".join(self.lines(old, new, self.rows(), anySub=False))
        self.assertIn(f"{self.SLOT} (Face4 -> Face5).area: expected", text)
        self.assertIn(f"{self.SLOT} (Face4 -> Face6).area: a delta entry that nothing compared", text)

    def testTheRowsOwnIndexNeedsNoMark(self):
        old, new = self.records(newSub="Face6")
        for anySub in (False, True):
            self.assertEqual(self.lines(old, new, self.rows(), anySub=anySub), [])

    def testAnotherOldSubElementIsRed(self):
        # the saved reference was to Face3: the rows are another reference's
        old, new = self.records(oldSub="Face3")
        text = "\n".join(self.lines(old, new, self.rows()))
        self.assertIn(f"{self.SLOT} (Face3 -> Face5).area: expected", text)
        self.assertIn(f"{self.SLOT} (Face4 -> Face6).area: a delta entry that nothing compared", text)

    def testAnotherSlotOrObjectIsRed(self):
        old, new = self.records()
        for other in ("Point.AttachmentSupport[1]", "Point2.AttachmentSupport[0]"):
            rows = {key.replace(self.SLOT, other): entry for key, entry in self.rows().items()}
            text = "\n".join(self.lines(old, new, rows))
            self.assertIn(f"{self.SLOT} (Face4 -> Face5).area: expected", text)
            self.assertIn("a delta entry that nothing compared", text)

    def testARebindToAnotherElementIsRed(self):
        # the datum lands on the same hole's neighbour: the row's new values don't hold
        old, new = self.records()
        key = new["objects"]["Point"]["refs"]["AttachmentSupport[0]"]["key"]
        key["centre"][0] = 12.442575587290207
        text = "\n".join(self.lines(old, new, self.rows()))
        self.assertIn(f"{self.SLOT} (Face4 -> Face5).centre[0] (the delta's new value)", text)
        # and a field no row covers is compared with the saved record
        old, new = self.records()
        new["objects"]["Point"]["refs"]["AttachmentSupport[0]"]["key"]["centre"][2] = 10.2
        self.assertIn(f"{self.SLOT} (Face4 -> Face5).centre[2]: expected",
                      "\n".join(self.lines(old, new, self.rows())))

    def testAnotherTargetIsRed(self):
        old, new = self.records()
        new["objects"]["Point"]["refs"]["AttachmentSupport[0]"]["target"] = "Pad"
        self.assertIn(f"{self.SLOT} (Face4 -> Face5) target", "\n".join(self.lines(old, new, self.rows())))

    def testABrokenReferenceOrAnotherKindTakesNoRows(self):
        for sub, key in (("?Face4", {"broken": True}),
                         ("Edge5", {"kind": "Edge", "length": 25.4, "centre": [0.0, 0.0, 0.0]}),
                         ("Sub.Face5", None), ("", None)):
            old, new = self.records(newSub=sub)
            if key is not None:
                new["objects"]["Point"]["refs"]["AttachmentSupport[0]"]["key"] = key
            text = "\n".join(self.lines(old, new, self.rows()))
            self.assertIn(f"{self.SLOT} (Face4 -> Face6).area: a delta entry that nothing compared", text, sub)
        # nor do a broken reference's rows serve a whole one (borrowed, the row would be compared)
        old, new = self.records()
        rows = {f"{self.SLOT} (Face4 -> ?Face4).area": {"exact": True, "old": 26.315177141236354}}
        text = "\n".join(self.lines(old, new, rows))
        self.assertIn(f"{self.SLOT} (Face4 -> ?Face4).area: a delta entry that nothing compared", text)
        self.assertIn(f"{self.SLOT} (Face4 -> Face5).area: expected", text)

    def testTwoCandidateIndexesAreRed(self):
        old, new = self.records()
        rows = dict(self.rows("Face6"), **self.rows("Face7"))
        text = "\n".join(self.lines(old, new, rows))
        self.assertIn(f"{self.SLOT} (Face4 -> Face5).area: expected", text)
        self.assertEqual(text.count("a delta entry that nothing compared"), 6)

    def testRowsOfItsOwnIndexLeaveTheOthersStale(self):
        old, new = self.records()
        rows = dict(self.rows("Face5"), **self.rows("Face6"))
        lines = self.lines(old, new, rows)
        self.assertEqual(len(lines), 3, lines)
        self.assertTrue(all("(Face4 -> Face6)" in line and "nothing compared" in line for line in lines))

    def testABorrowedRowNothingVisitsIsStale(self):
        old, new = self.records()
        rows = self.rows()
        rows[f"{self.SLOT} (Face4 -> Face6).normal[0]"] = {"old": 0.0, "new": 1.0}
        self.assertEqual(self.lines(old, new, rows),
                         [f"{self.SLOT} (Face4 -> Face6).normal[0]: a delta entry that nothing compared"])

    def testSameKindOfSub(self):
        same = CompatRecord.sameKindOfSub
        self.assertTrue(same("Face6", "Face5"))
        self.assertTrue(same("Pad.Edge11", "Pad.Edge13"))
        for a, b in (("Face6", "Edge6"), ("Face6", "?Face6"), ("Pad.Face6", "Face6"),
                     ("Pad.Face6", "Pocket.Face6"), ("Face6", ""), ("Face6", None), ("Face", "Face"),
                     ("Pad001", "Pad002"), ("Wire1", "Wire2")):
            self.assertFalse(same(a, b), (a, b))

    # rule 2

    def testACountChangeIsRedOnTheOwnPlatform(self):
        old, new = self.records(newSub="Face4")
        new["objects"]["Point"] = json.loads(json.dumps(old["objects"]["Point"]))
        new["objects"]["Chamfer"]["shape"]["counts"] = [1, 15, 24, 13]
        text = "\n".join(self.lines(old, new, None))
        self.assertIn("Chamfer.shape.counts[2]", text)
        self.assertIn("Chamfer.shape.counts[3]", text)
        # the other platform's half leaves the edge and vertex counts out, and nothing else
        form = CompatRecord.orderLocalForm
        self.assertEqual(self.lines(form(old), form(new), None), [])
        for change, where in (
            (lambda s: s["counts"].__setitem__(0, 2), "Chamfer.shape.counts[0]"),
            (lambda s: s.__setitem__("area", 4000.6), "Chamfer.shape.area"),
            (lambda s: s.__setitem__("volume", 20004.78), "Chamfer.shape.volume"),
            (lambda s: s.__setitem__("type", "Compound"), "Chamfer.shape.type"),
        ):
            wrong = json.loads(json.dumps(new))
            change(wrong["objects"]["Chamfer"]["shape"])
            self.assertIn(where, "\n".join(self.lines(form(old), form(wrong), None)))
        lost = json.loads(json.dumps(new))
        lost["objects"]["Chamfer"]["shape"] = None
        self.assertIn("Chamfer.shape", "\n".join(self.lines(form(old), form(lost), None)))
        self.assertEqual(old["objects"]["Chamfer"]["shape"]["counts"], [1, 15, 23, 12])  # a copy

    def testCountRowsAndABuiltEntryInTheOtherPlatformsForm(self):
        # a refusal the other platform built with 132 edges, this one with 131
        old = {"objects": {"Fillet": {"type": "Part::Fillet", "id": 2, "invalid": True, "touched": True,
                                      "props": {}, "shape": None, "names": None}}}
        theirs = json.loads(json.dumps(old))
        theirs["objects"]["Fillet"].update(
            invalid=False, touched=False, names=["Edge c=(0.0000,0.0000,1.0000) m=2.0000 : Edge1"],
            shape={"type": "Solid", "counts": [1, 50, 132, 84], "volume": 249508.80585499337})
        entries, others = CompatRecord.deltaEntries(old, theirs, "recompute")
        self.assertEqual(others, [])
        ours = json.loads(json.dumps(theirs))
        ours["objects"]["Fillet"]["shape"]["counts"] = [1, 50, 131, 83]
        ours["objects"]["Fillet"]["names"] = []
        self.assertIn("Fillet.shape.counts[2]", "\n".join(self.lines(old, ours, entries, anySub=False)))
        form, rows = CompatRecord.orderLocalForm, CompatRecord.orderLocalDeltas(entries)
        self.assertEqual(entries["Fillet.built"]["built"]["shape"]["counts"], [1, 50, 132, 84])  # a copy

        def lines(actual):
            return CompatRecord.compare(form(old), form(actual), "recompute", names=False, deltas=rows)[0]

        self.assertEqual(lines(ours), [])
        for change, where in (
            (lambda r: r["shape"].__setitem__("volume", 249508.9), "Fillet.shape.volume"),
            (lambda r: r["shape"]["counts"].__setitem__(0, 2), "Fillet.shape.counts[0]"),
            (lambda r: r.update(invalid=True, shape=None, names=None), "Fillet.invalid"),
        ):
            wrong = json.loads(json.dumps(ours))
            change(wrong["objects"]["Fillet"])
            self.assertIn(where, "\n".join(lines(wrong)))
        # a row on a face, edge or vertex count is the other platform's; one on the solids stays
        counted = {"Chamfer.shape.counts[2]": {"exact": True, "old": 23, "new": 24},
                   "Chamfer.shape.counts[0]": {"exact": True, "old": 1, "new": 2},
                   "Chamfer.shape.area": {"old": 4000.5, "new": 4000.6}}
        self.assertEqual(sorted(CompatRecord.orderLocalDeltas(counted)),
                         ["Chamfer.shape.area", "Chamfer.shape.counts[0]"])
        self.assertIsNone(CompatRecord.orderLocalDeltas(None))
        # through `compare`: the other platform's edge count row is neither applied nor stale
        chamfer = {"objects": {"Chamfer": {"type": "PartDesign::Chamfer", "id": 1, "invalid": False,
                                           "shape": {"type": "Solid", "counts": [1, 15, 23, 12],
                                                     "area": 4000.5}}}}
        grown = json.loads(json.dumps(chamfer))
        grown["objects"]["Chamfer"]["shape"]["area"] = 4000.6
        rows = {key: counted[key] for key in ("Chamfer.shape.counts[2]", "Chamfer.shape.area")}
        self.assertEqual(CompatRecord.compare(form(chamfer), form(grown), "recompute",
                                              deltas=CompatRecord.orderLocalDeltas(rows))[0], [])
        self.assertEqual(CompatRecord.compare(form(chamfer), form(grown), "recompute", deltas=rows)[0],
                         ["Chamfer.shape.counts[2]: a delta entry that nothing compared"])
