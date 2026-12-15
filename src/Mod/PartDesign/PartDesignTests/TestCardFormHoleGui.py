# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The Hole dialog in the card (chshell/formspecs/hole.py): the form is whole in every mode, each
field still drives its property, and the form writes nothing by itself.

Designed geometry: one part, a 40 x 20 rectangle on its XY plane padded 10 (volume 8000, top at
z 10). "HoleSk" lies on the top, one circle at (10, 10). The hole there is plain: no standard,
diameter 6, blind 5 deep, flat bottom, no head. It removes pi x 3^2 x 5 = 45 pi = 141.372; the
part is 7858.628. The other volumes, each worked out where it is asserted, are cylinders (pi r^2
h), a cone for a 90 degree tip (as high as the hole's radius: pi r^2 r / 3) and a cone's frustum
for a 90 degree countersink (pi h (R^2 + R r + r^2) / 3 with h = R - r).

The studio models are two such parts side by side in one Part Studio: A at x 0..20 and B at x
30..50, both 20 deep and 10 high."""

import math
import re
import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
import PartDesign
from PySide6 import QtWidgets

from chshell import formcheck as fc
from chshell import util
from PartDesignTests.TestStudio import pad, sketch, xyPlane

KEY = "TaskHoleParameters"
V = App.Vector
PI = math.pi


def shown(name):
    """`fc.shown`, after scrolling the card to the widget: in a short window the card scrolls,
    and a row scrolled out of sight is still a row the form shows."""
    if fc.shown(name):
        return True
    w = fc.widget(name)
    if w is None or not w.isVisible():
        return False
    for area in fc.panel().findChildren(QtWidgets.QScrollArea):
        if area.widget() is not None and area.widget().isAncestorOf(w):
            area.ensureWidgetVisible(w, 0, 20)
    fc.pump(0.1)
    return fc.shown(name)


def problems():
    """`fc.problems`, less the controls a short window has only scrolled out of sight (each is
    scrolled to and must then be seen)."""
    out = []
    for problem in fc.problems():
        found = re.match(r"'(.+)' is shown by the form but cannot be seen$", problem)
        if not (found and shown(found.group(1))):
            out.append(problem)
    return out


def circleOnTop(body, name, centre, radius=2):
    """A sketch on the plane z = 10 (the top of a 10 high pad), one circle."""
    s = body.newObject("Sketcher::SketchObject", name)
    s.AttachmentSupport = xyPlane(body)
    s.MapMode = "FlatFace"
    s.AttachmentOffset = App.Placement(V(0, 0, 10), App.Rotation())
    s.addGeometry(Part.Circle(V(centre[0], centre[1], 0), V(0, 0, 1), radius))
    return s


def plainHole(body, profile):
    hole = body.newObject("PartDesign::Hole", "Hole")
    hole.Profile = profile
    hole.ThreadType = "None"
    hole.Diameter = 6
    hole.DepthType = "Dimension"
    hole.Depth = 5
    hole.DrillPoint = "Flat"
    return hole


class TestCardFormHoleGui(unittest.TestCase):
    def setUp(self):
        self.more = None
        self.doc = App.newDocument("CardFormHole")
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (0, 0, 40, 20)), 10)
        self.sketch = circleOnTop(self.body, "HoleSk", (10, 10))
        self.hole = plainHole(self.body, self.sketch)
        self.doc.recompute()
        fc.pump()
        Gui.Selection.clearSelection()

    def tearDown(self):
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        Gui.Selection.clearSelection()
        if self.more is not None:
            util.prefs("CardMore").SetBool(KEY, self.more)
        for name in ("CardFormHole", "CardFormHoleStudio"):
            if name in App.listDocuments():
                App.closeDocument(name)
        fc.pump()

    def again(self):
        """A fresh model of the same design."""
        self.tearDown()
        self.setUp()

    def objects(self):
        return (self.hole, self.sketch, self.base, self.body)

    def open(self):
        form = fc.edit(self.hole)
        self.assertIsNotNone(form, "the Hole dialog has no form")
        self.assertEqual(form.key, KEY)
        return form

    def fold(self, form, unfolded):
        """Show or fold the rows under More (the fold is a preference: tearDown puts it back)."""
        if self.more is None:
            self.more = form.more_open()
        if form.more_open() != unfolded:
            form.toggle_more()
            fc.pump()

    def threaded(self):
        """The standard set to ISO metric regular, M6x1.0, the hole type to Threaded."""
        fc.put("ThreadType", "ISO metric regular")
        fc.put("ThreadSize", "M6x1.0")
        fc.put("HoleType", "Threaded")

    # -- (a) whole in every mode -----------------------------------------------------------------
    def testTheFormIsWholeInEveryMode(self):
        """No control is lost or unplaced, whatever the head, the depth type, the standard, the
        hole type, the thread's depth type and its options, the tip, the taper and the start"""
        form = self.open()
        self.fold(form, False)
        self.assertEqual((form.missing, form.unplaced, form.faults), ([], [], []))
        self.assertEqual(problems(), [])
        for name in ("HoleCutType", "DepthType"):
            for index in range(fc.widget(name).count()):
                fc.put(name, index)
                self.assertEqual(problems(), [], "%s %d (no standard)" % (name, index))
            fc.put(name, 0)
        for index in range(1, fc.widget("ThreadType").count()):
            fc.put("ThreadType", index)
            self.assertEqual(problems(), [], "standard %d" % index)
        fc.put("ThreadType", "ISO metric regular")
        fc.put("ThreadSize", "M6x1.0")
        heads = fc.widget("HoleCutType").count()
        self.assertGreater(heads, 4, "a standard has its screws' heads")
        for index in range(heads):
            fc.put("HoleCutType", index)
            self.assertEqual(problems(), [], "head %d" % index)
        fc.put("HoleCutCustomValues", True)
        self.assertEqual(problems(), [], "custom head values")
        fc.put("HoleCutType", 0)
        for index in range(fc.widget("HoleType").count()):
            fc.put("HoleType", index)
            self.assertEqual(problems(), [], "hole type %d" % index)
        for index in range(fc.widget("ThreadDepthType").count()):
            fc.put("ThreadDepthType", index)
            self.assertEqual(problems(), [], "thread depth type %d" % index)
        fc.put("ModelThread", True)
        self.assertEqual(problems(), [], "a modelled thread")
        fc.put("UseCustomThreadClearance", True)
        self.assertEqual(problems(), [], "a custom clearance")
        fc.put("UseCustomThreadClearance", False)
        fc.put("ModelThread", False)
        fc.put("ThreadDepthType", 0)
        for on in (True, False):
            fc.put("DrillPointAngled", on)
            self.assertEqual(problems(), [], "tip %s" % on)
        # the rows under More, on the plain hole (the short form: every row fits a small window)
        fc.put("ThreadType", "None")
        self.fold(form, True)
        self.assertEqual(problems(), [], "More")
        fc.put("Tapered", True)
        self.assertEqual(problems(), [], "tapered")
        fc.put("Tapered", False)
        for name in ("StartType", "BaseProfileType"):
            for index in range(fc.widget(name).count()):
                fc.put(name, index)
                self.assertEqual(problems(), [], "%s %d" % (name, index))
        self.assertEqual((form.missing, form.unplaced, form.faults), ([], [], []))
        fc.cancel()

    # -- (b) rows follow the mode ----------------------------------------------------------------
    def testRowsFollowTheHead(self):
        """No head: no head values. Counterbore: diameter and depth. Countersink and
        counterdrill: the angle too. A screw's head (ISO 4762 on M6): the check box Custom head
        values, and its standard values greyed until it is ticked."""
        self.open()
        values = ("HoleCutDiameter", "HoleCutDepth", "HoleCutCountersinkAngle")
        for head, expected in (
            ("None", (False, False, False)),
            ("Counterbore", (True, True, False)),
            ("Countersink", (True, True, True)),
            ("Counterdrill", (True, True, True)),
        ):
            fc.put("HoleCutType", head)
            self.assertEqual(self.hole.HoleCutType, head)
            self.assertEqual(tuple(shown(v) for v in values), expected, head)
            self.assertFalse(shown("HoleCutCustomValues"), head)
        fc.put("ThreadType", "ISO metric regular")
        fc.put("ThreadSize", "M6x1.0")
        fc.put("HoleCutType", "ISO 4762")
        self.assertEqual(self.hole.HoleCutType, "ISO 4762")
        self.assertTrue(shown("HoleCutCustomValues"))
        self.assertFalse(fc.get("HoleCutCustomValues"))
        self.assertTrue(shown("HoleCutDiameter"))
        self.assertFalse(fc.widget("HoleCutDiameter").isEnabled())
        self.assertFalse(fc.widget("HoleCutDepth").isEnabled())
        standard = fc.get("HoleCutDiameter")
        self.assertAlmostEqual(self.hole.HoleCutDiameter.Value, standard)
        fc.put("HoleCutCustomValues", True)
        self.assertTrue(self.hole.HoleCutCustomValues)
        self.assertTrue(fc.widget("HoleCutDiameter").isEnabled())
        fc.put("HoleCutDiameter", standard + 1)
        self.assertAlmostEqual(self.hole.HoleCutDiameter.Value, standard + 1)
        fc.put("HoleCutCustomValues", False)
        self.assertFalse(self.hole.HoleCutCustomValues)
        self.assertFalse(fc.widget("HoleCutDiameter").isEnabled())
        fc.cancel()
        self.assertEqual(self.hole.HoleCutType, "None")

    def testRowsFollowTheDepthType(self):
        """Blind: the depth and the tip can be set. Through all and Up to next: both greyed. Up
        to entity: its pick field shows. The property follows every entry."""
        self.open()
        for index, name in enumerate(("Dimension", "ThroughAll", "UpToFirst", "UpToFace")):
            fc.put("DepthType", index)
            self.assertEqual(self.hole.DepthType, name)
            self.assertEqual(shown("fieldUpToFace"), name == "UpToFace", name)
            self.assertTrue(shown("Depth"), name)
            self.assertEqual(fc.widget("DrillPointAngled").isEnabled(), name == "Dimension", name)
            self.assertTrue(shown("flip_Reversed"), name)
        fc.cancel()
        self.assertEqual(self.hole.DepthType, "Dimension")

    def testRowsFollowTheStandardAndTheHoleType(self):
        """No standard: the diameter is free and there is no hole type, size or fit. A standard:
        the three show and the diameter is the standard's. Tap drill: no fit. Threaded: the
        thread's depth type and Model Thread; ticked, its two options; Custom Clearance ticked,
        the clearance."""
        form = self.open()
        self.fold(form, False)
        thread = ("ThreadDepthType", "ModelThread", "UpdateView", "UseCustomThreadClearance", "CustomThreadClearance")
        for name in ("HoleType", "ThreadSize", "ThreadFit") + thread:
            self.assertFalse(shown(name), name)
        self.assertTrue(fc.widget("Diameter").isEnabled())
        fc.put("ThreadType", "ISO metric regular")
        self.assertEqual(self.hole.ThreadType, "ISOMetricProfile")
        for name in ("HoleType", "ThreadSize", "ThreadFit"):
            self.assertTrue(shown(name), name)
        self.assertFalse(fc.widget("Diameter").isEnabled())
        fc.put("HoleType", "Tap drill")
        self.assertFalse(shown("ThreadFit"))
        fc.put("HoleType", "Threaded")
        self.assertFalse(shown("ThreadFit"))
        self.assertEqual([shown(n) for n in thread], [True, True, False, False, False])
        self.assertFalse(shown("ThreadDepth"))
        fc.put("ThreadDepthType", "Dimension")
        self.assertTrue(shown("ThreadDepth"))
        fc.put("ModelThread", True)
        self.assertEqual([shown(n) for n in thread], [True, True, True, True, False])
        fc.put("UseCustomThreadClearance", True)
        self.assertEqual([shown(n) for n in thread], [True, True, True, True, True])
        fc.put("UseCustomThreadClearance", False)
        fc.put("ModelThread", False)
        self.assertEqual([shown(n) for n in thread], [True, True, False, False, False])
        # the thread's class and hand are under More
        self.assertFalse(shown("ThreadClass"))
        self.fold(form, True)
        for name in ("ThreadClass", "directionRightHand", "directionLeftHand"):
            self.assertTrue(shown(name), name)
        fc.put("HoleType", 0)
        for name in ("ThreadClass", "directionRightHand", "ThreadDepthType", "ModelThread"):
            self.assertFalse(shown(name), name)
        self.assertTrue(shown("ThreadFit"))
        fc.cancel()
        self.assertEqual(self.hole.ThreadType, "None")

    def testTheGatesAndTheRowsUnderMore(self):
        """Drill angle shows the angle and Include in depth while ticked; under More, Tapered
        shows its angle while ticked, the start shows its offset for Offset and Reference and its
        pick field for Reference"""
        form = self.open()
        self.fold(form, False)
        self.assertFalse(fc.get("DrillPointAngled"))
        self.assertFalse(shown("DrillPointAngle"))
        self.assertFalse(shown("DrillForDepth"))
        fc.put("DrillPointAngled", True)
        self.assertEqual(self.hole.DrillPoint, "Angled")
        self.assertTrue(shown("DrillPointAngle"))
        self.assertTrue(shown("DrillForDepth"))
        fc.put("DrillPointAngled", False)
        self.assertEqual(self.hole.DrillPoint, "Flat")
        self.assertFalse(shown("DrillPointAngle"))
        for name in ("Tapered", "BaseProfileType", "StartType"):
            self.assertFalse(shown(name), name)
        self.fold(form, True)
        for name in ("Tapered", "BaseProfileType", "StartType"):
            self.assertTrue(shown(name), name)
        self.assertFalse(shown("TaperedAngle"))
        fc.put("Tapered", True)
        self.assertTrue(self.hole.Tapered)
        self.assertTrue(shown("TaperedAngle"))
        fc.put("Tapered", False)
        self.assertFalse(self.hole.Tapered)
        self.assertFalse(shown("TaperedAngle"))
        for index, (name, offset, reference) in enumerate(
            (
                ("Profile plane", False, False),
                ("Offset", True, False),
                ("Reference", True, True),
                ("Part", False, False),
            )
        ):
            fc.put("StartType", index)
            self.assertEqual(self.hole.StartType, name)
            self.assertEqual(shown("StartOffset"), offset, name)
            self.assertEqual(shown("fieldStartReference"), reference, name)
        fc.cancel()
        self.assertEqual(self.hole.StartType, "Part")

    # -- (c) every field drives its property -----------------------------------------------------
    def testDiameterDepthAndDirection(self):
        """Diameter 4 and depth 8: pi x 2^2 x 8 = 32 pi out of the part (7899.469). The arrow is
        Switch direction."""
        self.open()
        fc.put("Diameter", 4.0)
        self.assertAlmostEqual(self.hole.Diameter.Value, 4.0)
        fc.put("Depth", 8.0)
        self.assertAlmostEqual(self.hole.Depth.Value, 8.0)
        self.assertFalse(self.hole.Reversed)
        fc.widget("flip_Reversed").click()
        fc.pump()
        self.assertTrue(self.hole.Reversed)
        fc.widget("flip_Reversed").click()
        fc.pump()
        self.assertFalse(self.hole.Reversed)
        self.assertTrue(fc.accept())
        self.assertTrue(self.hole.isValid(), self.hole.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 32 * PI, places=3)

    def testThroughAllAndUpToEntity(self):
        """Through all takes the whole height: 90 pi (7717.257). Up to entity with the part's
        bottom face picked does the same."""
        self.open()
        fc.put("DepthType", "Through all")
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 90 * PI, places=3)
        self.again()
        self.open()
        fc.put("DepthType", "Up to entity")
        field = fc.widget("fieldUpToFace")
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed"))), "the entity's field is not armed")
        [bottom] = [
            "Face%d" % (i + 1)
            for i, f in enumerate(self.base.Shape.Faces)
            if abs(f.CenterOfMass.z) < 1e-7 and abs(f.normalAt(0, 0).z) > 0.99
        ]
        Gui.Selection.addSelection(self.doc.Name, self.base.Name, bottom)
        fc.pump(0.4)
        self.assertIsNotNone(self.hole.UpToFace, "the pick was not taken")
        self.assertEqual(self.hole.UpToFace[0].Name, self.base.Name)
        self.assertEqual([s for s in self.hole.UpToFace[1] if s], [bottom])
        entries = field.findChild(QtWidgets.QListWidget, "entries")
        self.assertEqual(entries.count(), 1)
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.assertTrue(self.hole.isValid(), self.hole.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 90 * PI, places=3)

    def testTheHeadValues(self):
        """Counterbore 10 wide and 2 deep on the 6 hole, 5 deep in all: pi x 25 x 2 + pi x 9 x 3
        = 77 pi (7758.097). Countersink 10 wide at 90 degrees: a frustum from radius 5 to 3, 2
        high, pi x 2 x 49 / 3, and the hole's last 3, 27 pi: 59.667 pi (7812.551)."""
        self.open()
        fc.put("HoleCutType", "Counterbore")
        fc.put("HoleCutDiameter", 10.0)
        fc.put("HoleCutDepth", 2.0)
        self.assertAlmostEqual(self.hole.HoleCutDiameter.Value, 10.0)
        self.assertAlmostEqual(self.hole.HoleCutDepth.Value, 2.0)
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 77 * PI, places=3)
        self.again()
        self.open()
        fc.put("HoleCutType", "Countersink")
        fc.put("HoleCutCountersinkAngle", 100.0)
        self.assertAlmostEqual(self.hole.HoleCutCountersinkAngle.Value, 100.0)
        fc.put("HoleCutCountersinkAngle", 90.0)
        fc.put("HoleCutDiameter", 10.0)
        self.assertAlmostEqual(self.hole.HoleCutDiameter.Value, 10.0)
        self.assertTrue(fc.accept())
        self.assertEqual(self.hole.HoleCutType, "Countersink")
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - (2 * 49 / 3 + 27) * PI, places=3)

    def testTheTip(self):
        """A 90 degree tip under the 6 hole is a cone 3 high, 9 pi. Past the depth of 5: 45 pi +
        9 pi = 54 pi (7830.354). Included in the depth: 2 of hole and the cone, 18 pi + 9 pi =
        27 pi (7915.177)."""
        self.open()
        fc.put("DrillPointAngled", True)
        fc.put("DrillPointAngle", 90.0)
        self.assertAlmostEqual(self.hole.DrillPointAngle.Value, 90.0)
        self.assertFalse(self.hole.DrillForDepth)
        self.assertTrue(fc.accept())
        self.assertEqual(self.hole.DrillPoint, "Angled")
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 54 * PI, places=3)
        self.open()
        fc.put("DrillForDepth", True)
        self.assertTrue(self.hole.DrillForDepth)
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 27 * PI, places=3)

    def testTheStandardRows(self):
        """ISO metric regular M6: the clearance hole is 6.6 (medium), 6.4 (fine), 7.0 (coarse),
        ISO 273; the tap drill 5.0. Threaded, with the thread drawn not modelled, 5 deep: the tap
        drill's hole, pi x 2.5^2 x 5 = 31.25 pi (7901.825)."""
        self.open()
        fc.put("ThreadType", "ISO metric regular")
        self.assertEqual(self.hole.ThreadType, "ISOMetricProfile")
        fc.put("ThreadSize", "M6x1.0")
        self.assertEqual(self.hole.ThreadSize, "M6x1.0")
        self.assertFalse(self.hole.Threaded)
        for index, diameter in enumerate((6.6, 6.4, 7.0)):
            fc.put("ThreadFit", index)
            self.assertEqual(self.hole.getEnumerationsOfProperty("ThreadFit").index(self.hole.ThreadFit), index)
            self.assertAlmostEqual(self.hole.Diameter.Value, diameter, places=6)
        fc.put("HoleType", "Tap drill")
        self.assertEqual((self.hole.Threaded, self.hole.ModelThread, self.hole.CosmeticThread), (True, False, False))
        self.assertAlmostEqual(self.hole.Diameter.Value, 5.0, places=6)
        fc.put("HoleType", "Clearance / Passthrough")
        self.assertFalse(self.hole.Threaded)
        fc.put("HoleType", "Threaded")
        self.assertEqual((self.hole.Threaded, self.hole.ModelThread, self.hole.CosmeticThread), (True, False, True))
        self.assertAlmostEqual(self.hole.Diameter.Value, 5.0, places=6)
        self.assertTrue(fc.accept())
        self.assertTrue(self.hole.isValid(), self.hole.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 31.25 * PI, places=3)

    def testTheThreadRows(self):
        """The thread's depth type and depth, Model Thread, Custom Clearance and its value, the
        class and the hand: each writes its property"""
        form = self.open()
        self.fold(form, True)
        self.threaded()
        for index, name in enumerate(("Hole Depth", "Dimension", "Tapped (DIN76)")):
            fc.put("ThreadDepthType", index)
            self.assertEqual(self.hole.ThreadDepthType, name)
        fc.put("ThreadDepthType", "Dimension")
        fc.put("ThreadDepth", 4.0)
        self.assertAlmostEqual(self.hole.ThreadDepth.Value, 4.0)
        fc.put("ThreadClass", "5H")
        self.assertEqual(self.hole.ThreadClass, "5H")
        self.assertEqual(self.hole.ThreadDirection, "Right")
        self.assertTrue(fc.get("directionRightHand"))
        fc.put("directionLeftHand", True)
        self.assertEqual(self.hole.ThreadDirection, "Left")
        self.assertFalse(fc.get("directionRightHand"), "the two hands are both chosen")
        fc.put("directionRightHand", True)
        self.assertEqual(self.hole.ThreadDirection, "Right")
        self.assertFalse(fc.get("directionLeftHand"), "the two hands are both chosen")
        fc.put("ModelThread", True)
        self.assertEqual((self.hole.ModelThread, self.hole.CosmeticThread), (True, False))
        fc.put("UseCustomThreadClearance", True)
        self.assertTrue(self.hole.UseCustomThreadClearance)
        self.assertFalse(fc.widget("ThreadClass").isEnabled())
        fc.put("CustomThreadClearance", 0.2)
        self.assertAlmostEqual(self.hole.CustomThreadClearance.Value, 0.2)
        fc.put("UseCustomThreadClearance", False)
        self.assertFalse(self.hole.UseCustomThreadClearance)
        self.assertTrue(fc.widget("ThreadClass").isEnabled())
        fc.put("ModelThread", False)
        self.assertEqual((self.hole.ModelThread, self.hole.CosmeticThread), (False, True))
        fc.cancel()
        self.assertFalse(self.hole.Threaded)

    def testTheRowsUnderMoreDriveTheirProperties(self):
        """The taper's angle, the base profile types (circles and arcs 6, with points 7, points
        only 1) and the start's offset"""
        form = self.open()
        self.fold(form, True)
        fc.put("Tapered", True)
        fc.put("TaperedAngle", 80.0)
        self.assertAlmostEqual(self.hole.TaperedAngle.Value, 80.0)
        fc.put("Tapered", False)
        for index, mask in enumerate((6, 7, 1)):
            fc.put("BaseProfileType", index)
            self.assertEqual(self.hole.BaseProfileType, mask)
        fc.put("StartType", "Offset")
        fc.put("StartOffset", 1.5)
        self.assertAlmostEqual(self.hole.StartOffset.Value, 1.5)
        fc.cancel()
        self.assertAlmostEqual(self.hole.StartOffset.Value, 0.0)
        self.assertEqual(self.hole.BaseProfileType, 7)

    def testThePositionsListShowsTheSketch(self):
        """The Positions list names the hole's sketch"""
        self.open()
        entries = fc.widget("fieldProfile").findChild(QtWidgets.QListWidget, "entries")
        self.assertEqual([entries.item(i).text() for i in range(entries.count())], ["HoleSk (whole)"])
        self.assertTrue(shown("fieldProfile"))
        # a part's hole with no part beside it has no Result box: no strip, and nothing missing
        self.assertIsNone(fc.widget("strip_resultCombo"))
        fc.cancel()

    # -- (d) the form writes nothing of its own --------------------------------------------------
    def written(self, boxes=(), threaded=False):
        """What open, (tick and untick the check boxes,) OK writes: the properties that differ"""
        self.again()
        if threaded:
            self.hole.ThreadType = "ISOMetricProfile"
            self.hole.ThreadSize = "M6x1.0"
            self.hole.Threaded = True
            self.hole.CosmeticThread = True
            self.doc.recompute()
            fc.pump()
        before = fc.snapshot(*self.objects())
        fc.edit(self.hole)
        fc.unfold()  # Tapered is under "More" (a no-op without the form)
        for box in boxes:
            outer, _, box = box.rpartition(">")  # "A>B": B shows while A is ticked
            if outer:
                outerWas = fc.get(outer)
                fc.put(outer, True)
            was = fc.get(box)
            fc.put(box, not was)
            fc.put(box, was)
            if outer:
                fc.put(outer, outerWas)
        self.assertTrue(fc.accept())
        return fc.differences(before, fc.snapshot(*self.objects()))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; so does ticking and
        unticking every gate on the way, on the plain hole and on a threaded one"""
        plain = ("DrillPointAngled", "Tapered")
        thread = ("ModelThread", "ModelThread>UseCustomThreadClearance", "DrillPointAngled", "Tapered")
        with fc.without_forms():
            alone = self.written()
            toggled = self.written(plain)
            threaded = self.written(threaded=True)
            threadedToggled = self.written(thread, threaded=True)
        self.assertEqual(self.written(), alone)
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 45 * PI, places=3)
        self.assertEqual(self.written(plain), toggled)
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 45 * PI, places=3)
        self.assertEqual(self.written(threaded=True), threaded)
        self.assertEqual(self.written(thread, threaded=True), threadedToggled)

    # -- (e) cancel restores ---------------------------------------------------------------------
    def testCancelRestoresEveryProperty(self):
        """Every kind of field changed, then Cancel: no property of the hole, its sketch, the
        base or the part differs, and the form is released"""
        from chshell import forms

        before = fc.snapshot(*self.objects())
        form = self.open()
        self.assertEqual(len(forms._live), 1)
        self.fold(form, True)
        self.threaded()
        fc.put("HoleCutType", "ISO 4762")
        fc.put("HoleCutCustomValues", True)
        fc.put("HoleCutDiameter", 12.0)
        fc.put("DepthType", "Through all")
        fc.widget("flip_Reversed").click()
        fc.put("ThreadDepthType", "Dimension")
        fc.put("ThreadDepth", 3.0)
        fc.put("ThreadClass", "5H")
        fc.put("directionLeftHand", True)
        fc.put("Tapered", True)
        fc.put("TaperedAngle", 80.0)
        fc.put("BaseProfileType", 0)
        fc.put("StartType", "Offset")
        fc.put("StartOffset", 1.0)
        self.assertNotEqual(fc.differences(before, fc.snapshot(*self.objects())), [])
        fc.cancel()
        self.assertEqual(fc.differences(before, fc.snapshot(*self.objects())), [])
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 45 * PI, places=3)

    def testCancelRestoresWhatTheAbortRewrites(self):
        """The head type restored last by the abort writes the cut's diameter and depth again (the
        order of the restore differs by platform: on macOS they stayed): Cancel still leaves every
        property as before the dialog"""
        before = fc.snapshot(*self.objects())
        self.fold(self.open(), True)
        self.threaded()
        fc.put("HoleCutType", "ISO 4762")
        with fc.written_after_restore(self.hole, HoleCutDiameter=13.0, HoleCutDepth=6.4):
            fc.cancel()
        self.assertEqual(fc.differences(before, fc.snapshot(*self.objects())), [])
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 45 * PI, places=3)

    # -- the creation dialog and the Result box --------------------------------------------------
    def testTheFormAttachesToANewHole(self):
        """A second sketch selected, then Hole: the creation dialog has the form, whole. Its
        defaults (diameter 6, blind 25) go through the 10 high part: with the first hole's 45 pi,
        90 pi more (7575.885)."""
        second = circleOnTop(self.body, "HoleSk2", (30, 10))
        self.doc.recompute()
        Gui.activateWorkbench("PartDesignWorkbench")
        fc.pump(0.3)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", self.body)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, second.Name)
        Gui.runCommand("PartDesign_Hole")
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None), "no dialog")
        fc.pump(0.5)
        [made] = [o for o in self.doc.Objects if o.TypeId == "PartDesign::Hole" and o is not self.hole]
        form = fc.form()
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, KEY)
        self.assertEqual(problems(), [])
        self.assertIs(made.Profile[0], second)
        entries = fc.widget("fieldProfile").findChild(QtWidgets.QListWidget, "entries")
        self.assertEqual([entries.item(i).text() for i in range(entries.count())], ["HoleSk2 (whole)"])
        self.assertAlmostEqual(fc.get("Diameter"), 6.0)
        self.assertAlmostEqual(fc.get("Depth"), 25.0)
        self.assertTrue(fc.accept())
        self.assertTrue(made.isValid(), made.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 8000 - 45 * PI - 90 * PI, places=3)

    def studio(self):
        doc = App.newDocument("CardFormHoleStudio")
        studio = doc.addObject("App::Part", "S")
        bodies = {}
        for name, x in (("A", 0), ("B", 30)):
            bodies[name] = doc.addObject("PartDesign::Body", name)
            studio.addObject(bodies[name])
            under = sketch(bodies[name], name + "Sk", xyPlane(bodies[name]), (x, 0, x + 20, 20))
            pad(bodies[name], name + "Pad", under, 10)
        doc.recompute()
        return doc, studio, bodies

    def testAHoleBesideAnotherPartHasTheResultBox(self):
        """A part's hole with another part beside it: the Result strip (Remove, Intersect) on
        top and the list of parts under it, the form whole"""
        doc, _studio, bodies = self.studio()
        self.hole = plainHole(bodies["A"], circleOnTop(bodies["A"], "HoleSk", (10, 10)))
        doc.recompute()
        fc.pump()
        self.open()
        self.assertEqual(problems(), [])
        combo, strip = fc.widget("resultCombo"), fc.widget("strip_resultCombo")
        self.assertIsNotNone(strip, "no Result strip")
        buttons = [b for b in strip.buttons if not b.isHidden()]
        self.assertEqual([b.text() for b in buttons], [combo.itemText(i) for i in range(combo.count())])
        self.assertEqual([b.text() for b in buttons if b.isChecked()], [combo.currentText()])
        self.assertFalse(shown("resultCombo"), "the combo box shows beside its strip")
        parts = fc.widget("partsList")
        self.assertTrue(shown("partsList"))
        self.assertEqual(parts.item(0).text(), "A")
        self.assertTrue(parts.item(1).text().startswith("B"))
        self.assertLess(strip.mapToGlobal(strip.rect().topLeft()).y(), parts.mapToGlobal(parts.rect().topLeft()).y())
        field = fc.widget("fieldProfile")
        self.assertLess(parts.mapToGlobal(parts.rect().topLeft()).y(), field.mapToGlobal(field.rect().topLeft()).y())
        fc.cancel()

    def testAStudioHoleHasTheResultBox(self):
        """A hole made as a studio's feature (a sketch in A over B, no part active): the creation
        dialog has the form, whole, with the studio's Result strip, Merge with all and its parts"""
        doc, studio, bodies = self.studio()
        PartDesign.studioList(studio, True)
        over = circleOnTop(bodies["A"], "HoleSk", (40, 10))
        doc.recompute()
        fc.pump()
        Gui.activateWorkbench("PartDesignWorkbench")
        fc.pump(0.3)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", None)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(doc.Name, over.Name)
        Gui.runCommand("PartDesign_Hole")
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None), "no dialog")
        fc.pump(0.6)
        form = fc.form()
        self.assertIsNotNone(form, "the studio hole's dialog has no form")
        self.assertEqual(form.key, KEY)
        self.assertEqual(problems(), [])
        strip = fc.widget("strip_resultCombo")
        self.assertIsNotNone(strip, "no Result strip")
        self.assertEqual([b.text() for b in strip.buttons if b.isChecked()], ["Remove"])
        for name in ("strip_resultCombo", "studioMergeAll", "studioScopeList", "fieldProfile", "Diameter"):
            self.assertTrue(shown(name), name)
        self.assertFalse(shown("resultCombo"), "the combo box shows beside its strip")
        fc.cancel()


if __name__ == "__main__":
    unittest.main()
