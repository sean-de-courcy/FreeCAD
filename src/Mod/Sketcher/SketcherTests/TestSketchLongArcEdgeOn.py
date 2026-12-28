# SPDX-License-Identifier: LGPL-2.1-or-later
"""The used line of an arc over half a turn, seen edge-on, spans the arc (FreeCAD-CH ops#1547).

A round part with a slot cut in from its rim, used in a sketch at a right angle to it. Where the
slot pointed along the sketch, the line lay at the slot, where the arc is not. An older file holds
such a line: the upgrade check names its sketch. Designed geometry; every expected end is computed
here."""

import math
import os
import re
import tempfile
import unittest
import zipfile

import FreeCAD as App
import Part
import Sketcher

import CompatCheck

V = App.Vector
XZ = App.Rotation(V(1, 0, 0), 90)
YZ = App.Rotation(V(1, 1, 1), 120)
BACK = App.Rotation(V(0, 0, 1), 180)
R = 10.0
END = R * math.cos(math.radians(10))  # where an arc with a 20 degree opening at 0 ends


class TestSketchLongArcEdgeOn(unittest.TestCase):
    PLANES = (("XZ", XZ, 0), ("XZ back", BACK * XZ, 0), ("YZ", YZ, 1), ("YZ back", BACK * YZ, 1))

    def setUp(self):
        self.Doc = App.newDocument("LongArcEdgeOn")

    def tearDown(self):
        App.closeDocument(self.Doc.Name)

    def restart(self):
        self.tearDown()
        self.setUp()

    def assertSpans(self, first, last, rotation, axis):
        """the used line of the arc from `first` to `last` degrees runs as far as the arc does"""
        arc = self.Doc.addObject("Part::Feature", "Arc")
        circle = Part.Circle(V(), V(0, 0, 1), R)
        arc.Shape = Part.ArcOfCircle(circle, math.radians(first), math.radians(last)).toShape()
        sketch = self.Doc.addObject("Sketcher::SketchObject", "User")
        sketch.Placement = App.Placement(V(), rotation)
        sketch.addExternal("Arc", "Edge1")
        line = sketch.ExternalGeo[2]
        f = math.sin if axis else math.cos
        turns = [first, last] + [t for t in range(0, 721, 90) if first < t < last]
        on = [R * f(math.radians(t)) for t in turns]
        ends = (line.StartPoint, line.EndPoint)
        got = sorted(sketch.Placement.multVec(p)[axis] for p in ends)
        self.assertAlmostEqual(got[0], min(on), 5)
        self.assertAlmostEqual(got[1], max(on), 5)

    def testTheUsedLineSpansTheArc(self):
        for name, rotation, axis in self.PLANES:
            for middle in (0, 90, 180, 270, 30, 200):
                for half in (5, 20, 30, 60):
                    with self.subTest(plane=name, opening=middle, half=half):
                        self.restart()
                        self.assertSpans(middle + half, middle - half + 360, rotation, axis)

    def testAnOpeningThatEndsAtTheFarthestPoint(self):
        """the line had almost no length there; with none, the link is refused"""
        for name, rotation, axis in self.PLANES:
            for middle in (0, 90, 180, 270):
                with self.subTest(plane=name, opening=middle):
                    self.restart()
                    self.assertSpans(middle + 20, middle + 360 - 1e-6, rotation, axis)

    def testAShortArcStays(self):
        for name, rotation, axis in self.PLANES:
            for first in range(0, 360, 30):
                with self.subTest(plane=name, first=first):
                    self.restart()
                    self.assertSpans(first, first + 100, rotation, axis)


class TestSketchLongArcEdgeOnOlderFile(unittest.TestCase):
    """a file with the line as builds before ops#1547 made it: 10 to END in place of END to -10"""

    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="longarc-"))
        self.cachePath = CompatCheck.cachePath
        CompatCheck.cachePath = lambda: os.path.join(self.dir, "cache.json")
        self.env = os.environ.pop("FREECAD_COMPAT_CHECK", None)

    def tearDown(self):
        CompatCheck.cachePath = self.cachePath
        if self.env is not None:
            os.environ["FREECAD_COMPAT_CHECK"] = self.env
        for name in list(App.listDocuments()):
            if name.startswith("LongArcOlder"):
                App.closeDocument(name)
        # the test's files, and the copies the check kept in a folder beside them
        for entry in list(os.scandir(self.dir)):
            if entry.is_dir(follow_symlinks=False):
                for kept in list(os.scandir(entry.path)):
                    os.remove(kept.path)
                os.rmdir(entry.path)
            else:
                os.remove(entry.path)
        os.rmdir(self.dir)

    def older(self, end, used=(R, END)):
        """saves a sketch with a point tied to the line's `end` (1, 2, or None: nothing tied), its
        line then written as `used`, by the release before this one; returns the path"""
        doc = App.newDocument("LongArcOlder")
        arc = doc.addObject("Part::Feature", "Arc")
        circle = Part.Circle(V(), V(0, 0, 1), R)
        arc.Shape = Part.ArcOfCircle(circle, math.radians(10), math.radians(350)).toShape()
        sketch = doc.addObject("Sketcher::SketchObject", "User")
        sketch.Placement = App.Placement(V(), XZ)
        sketch.addExternal("Arc", "Edge1")
        if end:
            sketch.addGeometry(Part.Point(V(3, 4, 0)))
            sketch.addConstraint(Sketcher.Constraint("Coincident", 0, 1, -3, end))
        doc.recompute()
        path = os.path.join(self.dir, "LongArcOlder.FCStd")
        doc.saveAs(path)
        App.closeDocument(doc.Name)

        def edit(text):
            head, data = text.split("<ObjectData", 1)
            before, block = data.split('<Object name="User"', 1)
            start = block.index('<Property name="ExternalGeo"')
            stop = block.index("</Property>", start)
            lines = list(re.finditer(r"<LineSegment [^>]*>", block[start:stop]))
            self.assertEqual(len(lines), 3, "the axes and the used line")
            segment = lines[2][0]
            for key, value in (("StartX", used[0]), ("EndX", used[1])):
                segment = re.sub(rf'\b{key}="[^"]*"', f'{key}="{value!r}"', segment)
            block = block[: start + lines[2].start()] + segment + block[start + lines[2].end() :]
            if end:
                block, n = re.subn(
                    r'<GeomPoint X="[^"]*"', f'<GeomPoint X="{used[end - 1]!r}"', block, count=1
                )
                self.assertEqual(n, 1)
            text, n = re.subn(
                r'(<Document\b[^>]*\bForkRelease=")\d+',
                rf"\g<1>{App.getForkRelease() - 1}",
                head + "<ObjectData" + before + '<Object name="User"' + block,
                count=1,
            )
            self.assertEqual(n, 1)
            return text

        with zipfile.ZipFile(path) as old, zipfile.ZipFile(path + ".tmp", "w") as new:
            for item in old.infolist():
                data = old.read(item.filename)
                if item.filename == "Document.xml":
                    data = edit(data.decode("utf-8")).encode("utf-8")
                new.writestr(item, data)
        os.replace(path + ".tmp", path)
        return path

    def open(self, path):
        CompatCheck.reports.clear()
        doc = App.openDocument(path)
        report = CompatCheck.reports.get(doc.Name, {})
        self.assertIn("verdict", report, "the check ran")
        return doc.User, report

    def assertMended(self, sketch):
        line = sketch.ExternalGeo[2]
        self.assertAlmostEqual(line.StartPoint.x, END, 6)
        self.assertAlmostEqual(line.EndPoint.x, -R, 6)
        self.assertNotIn("Invalid", sketch.State)

    def testAFigureTiedToAnEndFollowsAndIsNamed(self):
        for end in (1, 2):
            with self.subTest(end=end):
                sketch, report = self.open(self.older(end))
                self.assertMended(sketch)
                line = sketch.ExternalGeo[2]
                place = line.StartPoint if end == 1 else line.EndPoint
                self.assertAlmostEqual(sketch.Geometry[0].X, place.x, 6)
                self.assertIn("User", report.get("objects", {}), report)
                self.assertFalse(report.get("quiet"), report)
                App.closeDocument(sketch.Document.Name)

    def testALineWithNothingTiedIsNamed(self):
        sketch, report = self.open(self.older(None))
        self.assertMended(sketch)
        self.assertIn("now spans the arc", report.get("objects", {}).get("User", ""), report)
        self.assertFalse(report.get("quiet"), report)

    def testWhichChangesOfALineAreNamed(self):
        """the arc's end at 4: from there to 10 before, to -10 now; or almost no length before"""
        for before, after, named in (
            ((10, 4), (4, -10), True),
            ((10, 10 - 1e-6), (10 - 1e-6, -10), True),
            ((4, -10), (-10, 4), False),
            ((0, 10), (0, -10), False),
            ((0, 5), (5, 9), False),
            ((0, 4), (0, 9), False),
        ):
            with self.subTest(before=before, after=after):
                ends = ([(x, 0, 0) for x in pair] for pair in (before, after))
                self.assertEqual(CompatCheck._lineAtTheOpening(*ends), named)

    def testALineThatWasRightIsNotNamed(self):
        """also not where only its ends are the other way round (ops#1455)"""
        for used in ((END, -R), (-R, END)):
            with self.subTest(used=used):
                sketch, report = self.open(self.older(None, used))
                self.assertMended(sketch)
                self.assertNotIn("User", report.get("objects", {}), report)
                App.closeDocument(sketch.Document.Name)
