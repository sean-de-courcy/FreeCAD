# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The datums, the Boolean, the primitives and the shape binder in the card
(chshell/formspecs/datums.py): each form is whole in every mode, its rows come in the order
written here, each field still drives its property, the form writes nothing by itself and Cancel
restores every property.

Designed geometry. "Base" is a box 20 x 20 x 10 with a corner at the origin (x 0..20, y 0..20,
z 0..10; volume 4000) in the part "Part1". Its top face is the plane z = 10, its top front edge
runs from (0, 0, 10) to (20, 0, 10), its far top corner is (20, 20, 10); the face x = 20 is
20 x 10 = 200, the top face 20 x 20 = 400.

- A datum plane on the top face lies at z = 10, normal +Z; 5 along its normal: z = 15; flipped
  ("Flip side of attachment and offset"): normal -Z and the 5 goes down, z = 5; turned 90 degrees
  about its X axis the normal +Z becomes -Y.
- A datum line through the top front edge is parallel to X through (0, 0, 10); moved 3 and 4
  across itself it is 5 away from the edge (3-4-5) and still parallel to X; moved along itself
  it is the same line.
- A datum point on the far top corner is at (20, 20, 10); moved 1, 2, 3 it is sqrt(14) away.
- A coordinate system on the top face has its origin at z = 10 and its Z axis +Z; moved 5 along
  Z: z = 15; turned 90 degrees about Z its X axis is square to where it was.
- Primitives: see TestCardFormPrimitiveGui.
- Boolean: see TestCardFormBooleanGui.
"""

import math
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtWidgets

from chshell import formcheck as fc
from chshell import forms, util

V = App.Vector
ATTACHER = "PartGui__TaskAttacher"
PRIMITIVE = "PartDesignGui__DlgPrimitives+PartGui__TaskAttacher"
BOOLEAN = "PartDesignGui__TaskBooleanParameters"
BINDER = "PartDesignGui__TaskShapeBinder"
PARAM = "User parameter:BaseApp/Preferences/Mod/PartDesign"

# the attachment box, top to bottom: what it came to, the four references (button and line),
# the modes, the offset (its group box, whole), the flip
ATTACH_ROWS = [
    ("message",),
    ("buttonRef1", "lineRef1"),
    ("buttonRef2", "lineRef2"),
    ("buttonRef3", "lineRef3"),
    ("buttonRef4", "lineRef4"),
    ("listOfModes",),
    ("groupBox_AttachmentOffset",),
    ("checkBoxFlip",),
]
OFFSETS = (
    ("attachmentOffsetX", "x"),
    ("attachmentOffsetY", "y"),
    ("attachmentOffsetZ", "z"),
)
REF_BUTTONS = ("buttonRef1", "buttonRef2", "buttonRef3", "buttonRef4")


def axis(obj, direction):
    """Where the object's placement turns a direction of its own."""
    return obj.Placement.Rotation.multVec(direction)


class Case(unittest.TestCase):
    """The designed model and what the tests of every dialog here share."""

    def setUp(self):
        self.more = {}
        self.doc = App.newDocument("CardFormDatums")
        Gui.Selection.clearSelection()
        Gui.activateWorkbench("PartDesignWorkbench")
        self.model()
        fc.pump(0.2)

    def model(self):
        """Part1 with Base, and the names of the face, edge and corner the tests pick"""
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.base = self.body.newObject("PartDesign::AdditiveBox", "Base")
        self.base.Length, self.base.Width, self.base.Height = 20, 20, 10
        self.doc.recompute()
        self.activate(self.body)
        self.top = self.sub("Face", lambda f: abs(f.CenterOfMass.z - 10) < 1e-6)
        self.side = self.sub("Face", lambda f: abs(f.CenterOfMass.x - 20) < 1e-6)
        self.edge = self.sub("Edge", lambda e: (e.CenterOfMass - V(10, 0, 10)).Length < 1e-6)
        self.corner = self.sub("Vertex", lambda v: (v.Point - V(20, 20, 10)).Length < 1e-6)

    def watched(self):
        """The model's objects a dialog must leave alone"""
        return [self.base, self.body]

    def tearDown(self):
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        Gui.Selection.clearSelection()
        for key, was in self.more.items():
            util.prefs("CardMore").SetBool(key, was)
        App.closeDocument(self.doc.Name)
        fc.pump()

    def again(self):
        """A fresh model of the same design."""
        self.tearDown()
        self.setUp()

    def activate(self, body):
        Gui.getDocument(self.doc.Name).ActiveView.setActiveObject("pdbody", body)

    def sub(self, kind, test):
        """The name of the one face, edge or vertex of Base the test is true for."""
        shapes = getattr(self.base.Shape, "Vertexes" if kind == "Vertex" else kind + "s")
        [name] = [kind + str(i + 1) for i, s in enumerate(shapes) if test(s)]
        return name

    def pick(self, sub):
        """A click on Base's face, edge or vertex in the 3D view."""
        Gui.Selection.addSelection(self.doc.Name, self.body.Name, "Base." + sub)
        fc.pump(0.5)

    def command(self, name, *args):
        """Run a command and wait for its dialog. Returns what the command made."""
        before = {o.Name for o in self.doc.Objects}
        Gui.runCommand(name, *args)
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None, 10.0), "no dialog after " + name)
        fc.pump(0.5)
        return [o for o in self.doc.Objects if o.Name not in before]

    def open(self, obj, key):
        form = fc.edit(obj)
        self.assertIsNotNone(form, "the dialog of %s has no form" % obj.Name)
        self.assertEqual(form.key, key)
        return form

    def fold(self, form, unfolded):
        """Fold or unfold More as a click on it does (the fold is a preference: tearDown puts
        it back)."""
        self.more.setdefault(form.key, util.prefs("CardMore").GetBool(form.key, False))
        if form.more_button is None or not form.more_button.isVisible():
            self.assertFalse(unfolded, "no More to click")
            return
        if form.more_open() != unfolded:
            self.assertTrue(form.more_button.isVisible(), "no More to click")
            form.more_button.click()
            fc.pump(0.3)
        self.assertEqual(form.more_open(), unfolded)

    def modes(self):
        """The entries of the mode list that can be chosen, as (text, chosen)."""
        entries = fc.widget("listOfModes")
        return [
            (entries.item(i).text(), entries.item(i).isSelected())
            for i in range(entries.count())
            if entries.item(i).flags() & QtCore.Qt.ItemIsEnabled
        ]

    def mode(self, text):
        """A click on an entry of the mode list, which the card must show."""
        self.assertTrue(fc.shown("listOfModes"), "the mode list is not on the card")
        entries = fc.widget("listOfModes")
        for i in range(entries.count()):
            if entries.item(i).text() == text:
                self.assertTrue(entries.item(i).flags() & QtCore.Qt.ItemIsEnabled, text + " is greyed")
                entries.setCurrentRow(i)
                fc.pump(0.3)
                return
        self.fail("no mode '%s' among %s" % (text, self.modes()))

    def written(self, make, key, ticks=()):
        """What open, (tick and untick,) OK writes to a fresh model's object: the properties
        that differ."""
        self.again()
        obj = make()
        watched = [obj] + self.watched()
        before = fc.snapshot(*watched)
        fc.edit(obj)
        if forms.enabled:
            self.assertEqual(fc.form().key, key)
        for name in ticks:
            was = fc.get(name)
            fc.put(name, not was, unseen=not forms.enabled)
            fc.put(name, was, unseen=not forms.enabled)
        self.assertTrue(fc.accept())
        self.assertIsNone(fc.panel(), "the dialog stays after OK")
        return fc.differences(before, fc.snapshot(*watched))


# ============================================================================== the datums
class DatumTests:
    """What the four datums share: their dialog is the attachment box alone."""

    TYPE = COMMAND = SUB = MODE = MODE_TEXT = ""
    MODES = []  # what the list offers for the designed reference, in its order
    OTHER = ("", "")  # another of them, and the MapMode it sets
    OFFSET = {}  # the offset of the shared tests

    def reference(self):
        return getattr(self, self.SUB)

    def datum(self):
        """The datum on its designed reference, made as a script makes it."""
        datum = self.body.newObject(self.TYPE, "Datum")
        datum.AttachmentSupport = [(self.base, (self.reference(),))]
        datum.MapMode = self.MODE
        self.doc.recompute()
        fc.pump(0.2)
        return datum

    def support(self, datum):
        return [(o.Name, tuple(s)) for o, s in datum.AttachmentSupport]

    # -- (a) whole, (b) in order ---------------------------------------------------------------
    def testTheRowsComeInOrder(self):
        """The references, the modes, the offset, the flip: the attachment box's order, which is
        Onshape's Plane order (entities, type, offset). No More: nothing is folded away."""
        form = self.open(self.datum(), ATTACHER)
        self.assertEqual(fc.rows(), ATTACH_ROWS)
        self.assertEqual(fc.labels(), {"listOfModes": "Attachment Mode"})
        self.assertEqual(fc.problems(), [])
        self.assertFalse(form.more_button is not None and form.more_button.isVisible(), "a More with nothing under it")
        self.assertEqual(fc.widget("lineRef1").text(), "Base:" + self.reference())
        self.assertEqual([text for text, chosen in self.modes() if chosen], [self.MODE_TEXT])
        fc.cancel()

    def testTheFormIsWholeInEveryMode(self):
        """Every mode the list offers for the reference, a reference button armed, the flip: no
        control is lost, and the rows stay (the box greys its controls, it hides none)"""
        datum = self.datum()
        self.open(datum, ATTACHER)
        self.assertEqual([text for text, _chosen in self.modes()], self.MODES)
        seen = set()
        for text in self.MODES:
            self.mode(text)
            seen.add(datum.MapMode)
            self.assertEqual(fc.problems(), [], text)
            self.assertEqual(fc.rows(), ATTACH_ROWS, text)
        self.assertEqual(len(seen), len(self.MODES), "two entries set the same mode")
        self.mode(self.OTHER[0])
        self.assertEqual(datum.MapMode, self.OTHER[1])
        self.mode(self.MODE_TEXT)
        self.assertEqual(datum.MapMode, self.MODE)
        # the second reference can be picked next: its button arms and says so
        second = fc.widget("buttonRef2")
        self.assertTrue(second.isEnabled())
        idle = second.text()
        fc.put("buttonRef2", True)
        self.assertNotEqual(second.text(), idle, "an armed reference button keeps its idle text")
        self.assertEqual(fc.problems(), [], "a reference armed")
        self.assertEqual(fc.rows(), ATTACH_ROWS)
        fc.put("checkBoxFlip", True)
        self.assertTrue(datum.MapReversed)
        self.assertEqual(fc.problems(), [], "flipped")
        fc.cancel()
        self.assertFalse(datum.MapReversed)

    def testNotAttachedGreysTheOffset(self):
        """Deactivated: the offset means nothing and the box greys its six fields through their
        group box, whose title says why. That is why the form places the group box whole: a
        field taken out of it would stay live."""
        datum = self.datum()
        self.open(datum, ATTACHER)
        group = fc.widget("groupBox_AttachmentOffset")
        attached = group.title()
        self.assertTrue(group.isEnabled())
        self.mode("Deactivated")
        self.assertEqual(datum.MapMode, "Deactivated")
        self.assertFalse(group.isEnabled())
        self.assertNotEqual(group.title(), attached)
        for name in ("attachmentOffsetX", "attachmentOffsetZ", "attachmentOffsetYaw"):
            self.assertTrue(fc.shown(name), name)
            self.assertFalse(fc.widget(name).isEnabled(), name + " is live while not attached")
        self.assertEqual(fc.problems(), [])
        self.mode(self.MODE_TEXT)
        self.assertTrue(fc.widget("attachmentOffsetZ").isEnabled())
        self.assertEqual(group.title(), attached)
        fc.cancel()
        self.assertEqual(datum.MapMode, self.MODE)

    # -- (c) the fields drive --------------------------------------------------------------------
    def testEachOffsetFieldDrivesItsNumber(self):
        """The six offset fields write the six numbers of AttachmentOffset, each its own"""
        datum = self.datum()
        self.open(datum, ATTACHER)
        for value, (name, part) in enumerate(OFFSETS, 2):
            fc.put(name, float(value))
            self.assertAlmostEqual(getattr(datum.AttachmentOffset.Base, part), value, msg=name)
        self.assertEqual(tuple(datum.AttachmentOffset.Base), (2.0, 3.0, 4.0))
        for index, name in enumerate(("attachmentOffsetYaw", "attachmentOffsetPitch", "attachmentOffsetRoll")):
            fc.put(name, 30.0)
            angles = datum.AttachmentOffset.Rotation.getYawPitchRoll()
            self.assertAlmostEqual(angles[index], 30.0, places=6, msg=name)
            fc.put(name, 0.0)
        self.assertTrue(fc.accept())
        self.assertEqual(tuple(datum.AttachmentOffset.Base), (2.0, 3.0, 4.0))

    def testAPickSetsTheReference(self):
        """The command with nothing picked: the first reference is armed. A pick of the designed
        reference fills it, the box chooses the mode, arms the second reference and re-labels
        the first button; the offset, OK: the datum is where the design says."""
        Gui.Selection.clearSelection()
        [datum] = [o for o in self.command(self.COMMAND) if o.TypeId == self.TYPE]
        self.assertEqual(fc.form().key, ATTACHER)
        self.assertEqual(fc.rows(), ATTACH_ROWS)
        self.assertEqual(self.support(datum), [])
        self.assertEqual([fc.widget(b).isChecked() for b in REF_BUTTONS], [True, False, False, False])
        self.assertEqual([fc.widget(b).isEnabled() for b in REF_BUTTONS], [True, False, False, False])
        armed = fc.widget("buttonRef1").text()
        self.pick(self.reference())
        self.assertEqual(self.support(datum), [("Base", (self.reference(),))])
        self.assertEqual(datum.MapMode, self.MODE)
        self.assertEqual(fc.widget("lineRef1").text(), "Base:" + self.reference())
        self.assertNotEqual(fc.widget("buttonRef1").text(), armed)
        self.assertEqual(fc.widget("buttonRef2").text(), armed)
        self.assertEqual([fc.widget(b).isChecked() for b in REF_BUTTONS], [False, True, False, False])
        self.assertEqual([text for text, chosen in self.modes() if chosen], [self.MODE_TEXT])
        self.assertEqual(fc.problems(), [])
        self.assertAttached(datum)
        for name, value in self.OFFSET.items():
            fc.put(name, value)
        self.assertTrue(fc.accept())
        self.assertIsNone(fc.panel())
        self.assertIn(datum, self.body.Group)
        self.assertOffset(datum)

    # -- creation ----------------------------------------------------------------------------------
    def testTheFormAttachesToANewDatum(self):
        """The reference picked first, then the command: the creation dialog has the form, whole
        and in order, already attached; the offset, OK: the datum is where the design says"""
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.body.Name, "Base." + self.reference())
        [datum] = [o for o in self.command(self.COMMAND) if o.TypeId == self.TYPE]
        form = fc.form()
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, ATTACHER)
        self.assertEqual(fc.rows(), ATTACH_ROWS)
        self.assertEqual(fc.problems(), [])
        self.assertEqual(self.support(datum), [("Base", (self.reference(),))])
        self.assertEqual(datum.MapMode, self.MODE)
        self.assertAttached(datum)
        for name, value in self.OFFSET.items():
            fc.put(name, value)
        self.assertTrue(fc.accept())
        self.assertOffset(datum)

    def testCancelOfANewDatumLeavesNothing(self):
        """The command, a pick, an offset, Cancel: no datum, and the model as it was"""
        before = fc.snapshot(self.base, self.body)
        Gui.Selection.clearSelection()
        [datum] = [o for o in self.command(self.COMMAND) if o.TypeId == self.TYPE]
        name = datum.Name
        self.pick(self.reference())
        fc.put("attachmentOffsetZ", 3.0)
        fc.cancel()
        self.assertIsNone(fc.panel())
        self.assertIsNone(self.doc.getObject(name))
        self.assertEqual(fc.differences(before, fc.snapshot(self.base, self.body)), [])

    # -- (d) nothing of its own, (e) cancel ------------------------------------------------------
    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; so does ticking and
        unticking the flip on the way"""
        with fc.without_forms():
            alone = self.written(self.datum, ATTACHER)
            flipped = self.written(self.datum, ATTACHER, ticks=("checkBoxFlip",))
        self.assertEqual(self.written(self.datum, ATTACHER), alone)
        self.assertEqual(self.written(self.datum, ATTACHER, ticks=("checkBoxFlip",)), flipped)

    def testCancelRestoresEveryProperty(self):
        """Every field changed, then Cancel: no property of the datum, of Base or of the part
        differs, and the form is released"""
        datum = self.datum()
        before = fc.snapshot(datum, self.base, self.body)
        self.open(datum, ATTACHER)
        self.assertEqual(len(forms._live), 1)
        for name, _part in OFFSETS:
            fc.put(name, 7.0)
        for name in ("attachmentOffsetYaw", "attachmentOffsetPitch", "attachmentOffsetRoll"):
            fc.put(name, 20.0)
        fc.put("checkBoxFlip", True)
        self.mode(self.OTHER[0])
        fc.put("buttonRef2", True)
        self.assertNotEqual(fc.differences(before, fc.snapshot(datum, self.base, self.body)), [])
        fc.cancel()
        self.assertIsNone(fc.panel())
        self.assertEqual(fc.differences(before, fc.snapshot(datum, self.base, self.body)), [])
        self.assertEqual(len(forms._live), 0)


class TestCardFormDatumPlaneGui(DatumTests, Case):
    TYPE, COMMAND, SUB = "PartDesign::Plane", "PartDesign_Plane", "top"
    MODE, MODE_TEXT = "FlatFace", "Plane face"
    MODES = ["Deactivated", "Plane face", "Inertia 2-3"]
    OTHER = ("Inertia 2-3", "InertialCS")
    OFFSET = {"attachmentOffsetZ": 5.0}

    def height(self, plane):
        """The plane's height, read off its shape (a face: flat in z or it is not level)"""
        box = plane.Shape.BoundBox
        self.assertAlmostEqual(box.ZMin, box.ZMax, places=6, msg="the plane is not level")
        return box.ZMin

    def assertAttached(self, plane):
        self.assertAlmostEqual(self.height(plane), 10.0, places=6)
        self.assertAlmostEqual(axis(plane, V(0, 0, 1)).z, 1.0, places=6)

    def assertOffset(self, plane):
        self.assertAlmostEqual(self.height(plane), 15.0, places=6)
        self.assertAlmostEqual(axis(plane, V(0, 0, 1)).z, 1.0, places=6)

    def testPartsOwnAttachmentDialogHasTheForm(self):
        """Part's Attachment dialog on a box outside any part (a Python dialog with the same
        controls, in a form widget of another name): the same rows under the same caption,
        nothing lost, the offset greyed while the box is not attached; Cancel leaves the box"""
        loose = self.doc.addObject("Part::Box", "Loose")
        self.doc.recompute()
        before = fc.snapshot(loose)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, loose.Name)
        self.command("Part_EditAttachment")
        form = fc.form()
        self.assertIsNotNone(form, "Part's Attachment dialog has no form")
        self.assertEqual(form.key, "PartDesignGui::TaskDatumParameters")
        self.assertEqual(fc.rows(), ATTACH_ROWS)
        self.assertEqual(fc.labels(), {"listOfModes": "Attachment Mode"})
        self.assertEqual(fc.problems(), [])
        self.assertEqual((form.unplaced, form.missing, form.faults), ([], [], []))
        self.assertTrue(fc.widget("buttonRef1").isEnabled())
        self.assertFalse(fc.widget("groupBox_AttachmentOffset").isEnabled())
        fc.cancel()
        self.assertIsNone(fc.panel())
        self.assertEqual(fc.differences(before, fc.snapshot(loose)), [])

    def testTheOffsetAndTheFlipMoveThePlane(self):
        """5 along the normal: z = 15. Flipped: the normal is -Z and the 5 goes down, z = 5.
        Unflipped and turned 90 degrees about its X axis: the normal +Z becomes -Y. OK keeps
        the offset plane, level at z = 15 again once the turn is taken back."""
        plane = self.datum()
        self.open(plane, ATTACHER)
        self.assertAttached(plane)
        fc.put("attachmentOffsetZ", 5.0)
        self.assertOffset(plane)
        fc.put("checkBoxFlip", True)
        self.assertTrue(plane.MapReversed)
        self.assertAlmostEqual(self.height(plane), 5.0, places=6)
        self.assertAlmostEqual(axis(plane, V(0, 0, 1)).z, -1.0, places=6)
        fc.put("checkBoxFlip", False)
        self.assertFalse(plane.MapReversed)
        fc.put("attachmentOffsetRoll", 90.0)
        normal = axis(plane, V(0, 0, 1))
        self.assertLess((normal - V(0, -1, 0)).Length, 1e-6, str(normal))
        fc.put("attachmentOffsetRoll", 0.0)
        self.assertTrue(fc.accept())
        self.assertOffset(plane)
        self.assertEqual(plane.MapMode, "FlatFace")


class TestCardFormDatumLineGui(DatumTests, Case):
    TYPE, COMMAND, SUB = "PartDesign::Line", "PartDesign_Line", "edge"
    MODE, MODE_TEXT = "TwoPointLine", "Through two points"
    MODES = [
        "Deactivated",
        "Tangent",
        "Through two points",
        "1st principal axis",
        "2nd principal axis",
        "3rd principal axis",
    ]
    OTHER = ("Tangent", "Tangent")
    OFFSET = {"attachmentOffsetX": 3.0, "attachmentOffsetY": 4.0}

    def away(self, line):
        """How far the line is from the edge it was made on (both parallel to X)"""
        along = axis(line, V(0, 0, 1))
        self.assertAlmostEqual(abs(along.x), 1.0, places=6, msg="the line is not parallel to X")
        to = line.Placement.Base - V(0, 0, 10)
        return (to - along * to.dot(along)).Length

    def assertAttached(self, line):
        self.assertAlmostEqual(self.away(line), 0.0, places=6)

    def assertOffset(self, line):
        self.assertAlmostEqual(self.away(line), 5.0, places=6)

    def testAnOffsetAlongTheLineIsTheSameLine(self):
        """Moved 9 along itself the line is the line it was; 3 and 4 across: 5 from the edge"""
        line = self.datum()
        self.open(line, ATTACHER)
        fc.put("attachmentOffsetZ", 9.0)
        self.assertAttached(line)
        fc.put("attachmentOffsetX", 3.0)
        fc.put("attachmentOffsetY", 4.0)
        self.assertOffset(line)
        self.assertTrue(fc.accept())
        self.assertOffset(line)


class TestCardFormDatumPointGui(DatumTests, Case):
    TYPE, COMMAND, SUB = "PartDesign::Point", "PartDesign_Point", "corner"
    MODE, MODE_TEXT = "CenterOfMass", "Center of mass"
    MODES = ["Deactivated", "Center of mass", "Vertex"]
    OTHER = ("Vertex", "Vertex")
    OFFSET = {"attachmentOffsetX": 1.0, "attachmentOffsetY": 2.0, "attachmentOffsetZ": 3.0}

    def away(self, point):
        return (point.Placement.Base - V(20, 20, 10)).Length

    def assertAttached(self, point):
        self.assertAlmostEqual(self.away(point), 0.0, places=6)

    def assertOffset(self, point):
        self.assertAlmostEqual(self.away(point), math.sqrt(14), places=6)
        [vertex] = point.Shape.Vertexes
        self.assertLess((vertex.Point - point.Placement.Base).Length, 1e-6)


class TestCardFormDatumCSGui(DatumTests, Case):
    TYPE, COMMAND, SUB = "PartDesign::CoordinateSystem", "PartDesign_CoordinateSystem", "top"
    MODE, MODE_TEXT = "FlatFace", "XY on plane"
    MODES = ["Deactivated", "XY on plane", "Inertial CS"]
    OTHER = ("Inertial CS", "InertialCS")
    OFFSET = {"attachmentOffsetZ": 5.0}

    def assertAttached(self, system):
        self.assertAlmostEqual(system.Placement.Base.z, 10.0, places=6)
        self.assertAlmostEqual(axis(system, V(0, 0, 1)).z, 1.0, places=6)

    def assertOffset(self, system):
        self.assertAlmostEqual(system.Placement.Base.z, 15.0, places=6)
        self.assertAlmostEqual(axis(system, V(0, 0, 1)).z, 1.0, places=6)

    def testATurnAboutZKeepsZ(self):
        """Turned 90 degrees about its Z axis the system's X axis is square to where it was, and
        its Z axis is still +Z"""
        system = self.datum()
        self.open(system, ATTACHER)
        was = axis(system, V(1, 0, 0))
        fc.put("attachmentOffsetYaw", 90.0)
        now = axis(system, V(1, 0, 0))
        self.assertAlmostEqual(was.dot(now), 0.0, places=6)
        self.assertAlmostEqual(axis(system, V(0, 0, 1)).z, 1.0, places=6)
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(was.dot(axis(system, V(1, 0, 0))), 0.0, places=6)


# ================================================================================== Boolean
TYPE_BUTTONS = ("buttonUnion", "buttonSubtract", "buttonIntersect")
# a Boolean of a studio: the three operations (the dialog's own box, kept for them), its two
# lists of ticks, Keep tools, the preview slider
STUDIO_ROWS = [("",), ("studioBooleanBox",), ("checkKeepTools",), ("opacitySlider",)]
# a Boolean inside a part (older files): the operations, Add/Remove part, the tools, (Subtract:
# the target and Offset,) Keep tools, the preview slider
BODY_ROWS = [
    ("",),
    ("buttonBodyAdd", "buttonBodyRemove"),
    ("listWidgetBodies",),
    ("checkKeepTools",),
    ("opacitySlider",),
]
BODY_SUBTRACT_ROWS = BODY_ROWS[:3] + [("targetsField",), ("checkOffset",)] + BODY_ROWS[3:]


class TestCardFormBooleanGui(Case):
    """Designed geometry: three parts A, B, C, each a 10 mm cube (1000), A at x 0..10, B at
    x 6..16 (it overlaps A in 4 x 10 x 10 = 400), C at x 30..40 (apart). A with B: Union
    1000 + 1000 - 400 = 1600, Subtract 1000 - 400 = 600, Intersect 400."""

    VOLUME = {"Fuse": 1600.0, "Cut": 600.0, "Common": 400.0}
    BUTTON = {"Fuse": "buttonUnion", "Cut": "buttonSubtract", "Common": "buttonIntersect"}

    def setUp(self):
        self.param = App.ParamGet(PARAM)
        self.keep = self.param.GetBool("BooleanKeepTools", False)
        self.param.SetBool("BooleanKeepTools", False)
        super().setUp()

    def model(self):
        self.parts = []
        for name, x in (("A", 0), ("B", 6), ("C", 30)):
            part = self.doc.addObject("PartDesign::Body", name)
            part.newObject("PartDesign::AdditiveBox", name + "Cube")
            part.Placement = App.Placement(V(x, 0, 0), App.Rotation())
            self.parts.append(part)
        self.doc.recompute()
        self.a, self.b, self.c = self.parts

    def watched(self):
        return list(self.parts)

    def tearDown(self):
        super().tearDown()
        self.param.SetBool("BooleanKeepTools", self.keep)

    def new(self):
        """The Boolean command with A active and B picked: a Boolean of the studio"""
        self.activate(self.a)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, "B")
        [boolean] = [o for o in self.command("PartDesign_Boolean") if o.TypeId == "PartDesign::Boolean"]
        return boolean

    def inside(self, kind="Cut"):
        """A Boolean inside part A with the tool B, as older files have it: made by a script"""
        boolean = self.a.newObject("PartDesign::Boolean", "Bool")
        boolean.Group = [self.b]
        boolean.Type = kind
        self.doc.recompute()
        fc.pump(0.2)
        self.assertTrue(boolean.isValid(), boolean.getStatusString())
        return boolean

    def down(self):
        return [name for name in TYPE_BUTTONS if fc.widget(name).isChecked()]

    def ticks(self, name):
        entries = fc.widget(name)
        return [
            (entries.item(i).text(), entries.item(i).checkState() == QtCore.Qt.Checked)
            for i in range(entries.count())
        ]

    def tools(self):
        entries = fc.widget("listWidgetBodies")
        return [entries.item(i).text() for i in range(entries.count()) if not entries.item(i).isHidden()]

    # -- the studio Boolean (what the command makes) ----------------------------------------------
    def testANewBooleanHasTheFormInOrder(self):
        """The command: a Union of A and B, the form on its dialog, whole, its rows in order:
        the operations, the ticks, Keep tools, the preview. The part list, Add/Remove part, the
        target line and Offset are the other kind's and do not show. OK: A is 1600 and B, used
        up, is hidden."""
        boolean = self.new()
        form = fc.form()
        self.assertIsNotNone(form, "the Boolean's creation dialog has no form")
        self.assertEqual(form.key, BOOLEAN)
        self.assertEqual(fc.rows(), STUDIO_ROWS)
        self.assertEqual(fc.problems(), [])
        self.assertEqual(boolean.Type, "Fuse")
        self.assertEqual(self.down(), ["buttonUnion"])
        self.assertEqual(self.ticks("studioToolList"), [("A", True), ("B", True), ("C", False)])
        for name in ("buttonUnion", "studioToolList", "checkKeepTools", "opacitySlider"):
            self.assertTrue(fc.shown(name), name)
        for name in ("studioTargetList", "listWidgetBodies", "buttonBodyAdd", "targetsField", "checkOffset"):
            self.assertFalse(fc.shown(name), name)
        self.assertTrue(fc.accept())
        self.assertTrue(boolean.isValid(), boolean.getStatusString())
        self.assertAlmostEqual(self.a.Shape.Volume, 1600.0, places=3)
        self.assertFalse(self.b.Visibility)

    def testEachOperationOfANewBoolean(self):
        """Union, Subtract, Intersect: the button sets the type and is the only one down (the
        three are exclusive, which is why their box is kept); Subtract and Intersect show the
        targets too. OK: A is 1600 for the Union, 600 for the Subtract. An Intersect between
        parts is not made yet: the dialog's own note says so, on the card (the Intersect's 400
        is tested inside a part, below)."""
        for kind in ("Cut", "Fuse"):
            if kind != "Cut":
                self.again()
            boolean = self.new()
            for other in ("Common", "Cut", "Fuse", kind):
                fc.put(self.BUTTON[other], True)
                self.assertEqual(boolean.Type, other)
                self.assertEqual(self.down(), [self.BUTTON[other]])
                self.assertEqual(fc.problems(), [], other)
                self.assertEqual(fc.rows(), STUDIO_ROWS, other)
                self.assertEqual(fc.shown("studioTargetList"), other != "Fuse", other)
                if other == "Common":
                    self.assertTrue(fc.shown("studioBooleanNote"), "the Intersect's note is not on the card")
                    self.assertIn("Intersect", fc.widget("studioBooleanNote").text())
            if kind != "Fuse":
                self.assertEqual(self.ticks("studioTargetList"), [("A", True), ("B", False), ("C", False)])
                self.assertEqual(self.ticks("studioToolList"), [("A", False), ("B", True), ("C", False)])
            self.assertTrue(fc.accept())
            self.assertTrue(boolean.isValid(), boolean.getStatusString())
            self.assertAlmostEqual(self.a.Shape.Volume, self.VOLUME[kind], places=3, msg=kind)

    def testTicksAndKeepTools(self):
        """A tick in the tools adds the part to the Boolean's tools, unticked it is out again;
        Keep tools: after OK the tool B is still a part to see"""
        boolean = self.new()
        fc.put("buttonSubtract", True)
        self.assertEqual(list(boolean.StudioTools), ["B"])
        entries = fc.widget("studioToolList")
        self.assertTrue(fc.shown("studioToolList"))
        entries.item(2).setCheckState(QtCore.Qt.Checked)
        fc.pump(0.4)
        self.assertEqual(list(boolean.StudioTools), ["B", "C"])
        fc.widget("studioToolList").item(2).setCheckState(QtCore.Qt.Unchecked)
        fc.pump(0.4)
        self.assertEqual(list(boolean.StudioTools), ["B"])
        self.assertEqual(fc.problems(), [])
        fc.put("checkKeepTools", True)
        self.assertTrue(fc.accept())
        self.assertTrue(boolean.KeepTools)
        self.assertAlmostEqual(self.a.Shape.Volume, 600.0, places=3)
        self.assertTrue(self.b.Visibility)
        self.assertAlmostEqual(self.b.Shape.Volume, 1000.0, places=3)

    def testCancelOfANewBooleanLeavesNothing(self):
        """The command, Subtract, Keep tools, Cancel: no Boolean, the three parts as they were"""
        before = fc.snapshot(*self.parts)
        boolean = self.new()
        name = boolean.Name
        fc.put("buttonSubtract", True)
        fc.put("checkKeepTools", True)
        fc.cancel()
        self.assertIsNone(fc.panel())
        self.assertIsNone(self.doc.getObject(name))
        self.assertEqual(fc.differences(before, fc.snapshot(*self.parts)), [])
        self.assertEqual(len(forms._live), 0)

    def testCancelRestoresAStudioBoolean(self):
        """An accepted Subtract opened again, changed to an Intersect that keeps its tools,
        Cancel: no property of the Boolean or of the parts differs; A is still 600"""
        boolean = self.new()
        fc.put("buttonSubtract", True)
        self.assertTrue(fc.accept())
        before = fc.snapshot(boolean, *self.parts)
        form = self.open(boolean, BOOLEAN)
        self.assertEqual(fc.rows(), STUDIO_ROWS)
        self.assertEqual(self.down(), ["buttonSubtract"])
        self.assertEqual(form.unplaced, [])
        fc.put("buttonIntersect", True)
        fc.put("checkKeepTools", True)
        self.assertNotEqual(fc.differences(before, fc.snapshot(boolean, *self.parts)), [])
        fc.cancel()
        self.assertEqual(fc.differences(before, fc.snapshot(boolean, *self.parts)), [])
        self.assertAlmostEqual(self.a.Shape.Volume, 600.0, places=3)

    # -- a Boolean inside a part (older files): set up before the dialog opens --------------------
    def testABooleanInsideAPartHasItsRowsInOrder(self):
        """A Subtract inside part A (a file from before the studios): the operations, Add and
        Remove part, the tools (B), the target (A), Offset (greyed: not available yet), Keep
        tools, the preview. A Union or an Intersect has no target and no Offset, and lists A
        itself among its tools."""
        boolean = self.inside("Cut")
        self.open(boolean, BOOLEAN)
        self.assertEqual(fc.rows(), BODY_SUBTRACT_ROWS)
        self.assertEqual(fc.labels(), {"buttonBodyAdd": "Tools", "targetsField": "Targets", "opacitySlider": "Preview"})
        self.assertEqual(fc.problems(), [])
        self.assertEqual(self.down(), ["buttonSubtract"])
        self.assertEqual(self.tools(), ["B"])
        self.assertEqual(fc.widget("targetsField").text(), "A")
        self.assertFalse(fc.widget("checkOffset").isEnabled())
        self.assertFalse(fc.shown("studioBooleanBox"))
        for kind in ("Fuse", "Common"):
            fc.put(self.BUTTON[kind], True)
            self.assertEqual(boolean.Type, kind)
            self.assertEqual(self.down(), [self.BUTTON[kind]])
            self.assertEqual(fc.rows(), BODY_ROWS, kind)
            self.assertEqual(fc.problems(), [], kind)
            self.assertEqual(self.tools(), ["A (this part)", "B"])
            self.assertAlmostEqual(boolean.Shape.Volume, self.VOLUME[kind], places=3, msg=kind)
        fc.put("buttonSubtract", True)
        self.assertEqual(fc.rows(), BODY_SUBTRACT_ROWS)
        fc.cancel()
        self.assertEqual(boolean.Type, "Cut")

    def testEachOperationInsideAPart(self):
        """Each kind set by a script before the dialog opens: its button is down, its rows
        show. Changed to each other kind and OK: A is 1600, 600, 400."""
        for start, end in (("Cut", "Fuse"), ("Fuse", "Common"), ("Common", "Cut")):
            if start != "Cut":
                self.again()
            boolean = self.inside(start)
            self.assertAlmostEqual(self.a.Shape.Volume, self.VOLUME[start], places=3)
            self.open(boolean, BOOLEAN)
            self.assertEqual(self.down(), [self.BUTTON[start]])
            self.assertEqual(fc.rows(), BODY_SUBTRACT_ROWS if start == "Cut" else BODY_ROWS, start)
            fc.put(self.BUTTON[end], True)
            self.assertEqual(self.down(), [self.BUTTON[end]])
            self.assertTrue(fc.accept())
            self.assertEqual(boolean.Type, end)
            self.assertAlmostEqual(self.a.Shape.Volume, self.VOLUME[end], places=3, msg=end)

    def testAddAndRemoveAPart(self):
        """Add part, a pick of C: C is a tool and in the list; Remove part, the same pick: out
        again. Keep tools writes its property. OK: A less B is 600 and B, kept, shows."""
        boolean = self.inside("Cut")
        self.open(boolean, BOOLEAN)
        fc.put("buttonBodyAdd", True)
        Gui.Selection.addSelection(self.doc.Name, "C")
        fc.pump(0.5)
        self.assertEqual([o.Name for o in boolean.Group], ["B", "C"])
        self.assertEqual(self.tools(), ["B", "C"])
        fc.put("buttonBodyRemove", True)
        self.assertFalse(fc.widget("buttonBodyAdd").isChecked())
        Gui.Selection.addSelection(self.doc.Name, "C")
        fc.pump(0.5)
        self.assertEqual([o.Name for o in boolean.Group], ["B"])
        self.assertEqual(self.tools(), ["B"])
        self.assertEqual(fc.problems(), [])
        fc.put("checkKeepTools", True)
        self.assertTrue(boolean.KeepTools)
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.a.Shape.Volume, 600.0, places=3)
        self.assertTrue(self.b.Visibility)

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form, for each kind inside a
        part; so does ticking and unticking Keep tools on the way"""
        for kind in ("Cut", "Fuse"):
            with fc.without_forms():
                alone = self.written(lambda: self.inside(kind), BOOLEAN)
                ticked = self.written(lambda: self.inside(kind), BOOLEAN, ticks=("checkKeepTools",))
            self.assertEqual(self.written(lambda: self.inside(kind), BOOLEAN), alone, kind)
            self.assertEqual(self.written(lambda: self.inside(kind), BOOLEAN, ticks=("checkKeepTools",)), ticked, kind)
            self.assertAlmostEqual(self.a.Shape.Volume, self.VOLUME[kind], places=3)

    def testCancelRestoresABooleanInsideAPart(self):
        """Every field changed, then Cancel: no property of the Boolean or of the parts differs"""
        boolean = self.inside("Cut")
        before = fc.snapshot(boolean, *self.parts)
        self.open(boolean, BOOLEAN)
        fc.put("buttonUnion", True)
        fc.put("checkKeepTools", True)
        fc.put("buttonBodyAdd", True)
        Gui.Selection.addSelection(self.doc.Name, "C")
        fc.pump(0.5)
        self.assertNotEqual(fc.differences(before, fc.snapshot(boolean, *self.parts)), [])
        fc.cancel()
        self.assertIsNone(fc.panel())
        self.assertEqual(fc.differences(before, fc.snapshot(boolean, *self.parts)), [])
        self.assertEqual(len(forms._live), 0)


# ============================================================================== the primitives
def prismatoid(xmin, xmax, ymin, ymax, zmin, zmax, x2min, x2max, z2min, z2max):
    """A wedge's volume: a rectangle at ymin, another at ymax, flat sides between. The section
    grows linearly, so Simpson's rule over the height is exact: h / 6 x (A1 + 4 Am + A2)."""
    first = (xmax - xmin) * (zmax - zmin)
    second = (x2max - x2min) * (z2max - z2min)
    middle = ((xmax + x2max) / 2 - (xmin + x2min) / 2) * ((zmax + z2max) / 2 - (zmin + z2min) / 2)
    return (ymax - ymin) / 6 * (first + 4 * middle + second)


PI = math.pi
# per kind: the rows of its sizes, the rows under More, the sizes a test types as (field,
# property, value) and the volume they make, the same for the options under More
KINDS = {
    # 4 x 5 x 6 = 120
    "Box": {
        "rows": [("boxLength",), ("boxWidth",), ("boxHeight",)],
        "more": [],
        "sizes": [("boxLength", "Length", 4.0), ("boxWidth", "Width", 5.0), ("boxHeight", "Height", 6.0)],
        "volume": 120.0,
        "options": [],
        "cut": 120.0,
    },
    # pi 3^2 x 7 = 63 pi; half a turn: 31.5 pi; leaning it is a shear, which keeps the volume
    "Cylinder": {
        "rows": [("cylinderRadius",), ("cylinderHeight",)],
        "more": [("cylinderXSkew",), ("cylinderYSkew",), ("cylinderAngle",)],
        "sizes": [("cylinderRadius", "Radius", 3.0), ("cylinderHeight", "Height", 7.0)],
        "volume": 63 * PI,
        "options": [
            ("cylinderAngle", "Angle", 180.0),
            ("cylinderXSkew", "FirstAngle", 20.0),
            ("cylinderYSkew", "SecondAngle", 10.0),
        ],
        "cut": 31.5 * PI,
    },
    # 4/3 pi 3^3 = 36 pi; half a turn about its axis: 18 pi; of that the upper half (from the
    # equator, 0, to the pole, 90): 9 pi
    "Sphere": {
        "rows": [("sphereRadius",)],
        "more": [("sphereAngle3",), ("sphereAngle1",), ("sphereAngle2",)],
        "sizes": [("sphereRadius", "Radius", 3.0)],
        "volume": 36 * PI,
        "options": [("sphereAngle3", "Angle3", 180.0), ("sphereAngle1", "Angle1", 0.0)],
        "cut": 9 * PI,
    },
    # a frustum: pi h / 3 x (r1^2 + r1 r2 + r2^2) = pi 6 / 3 x (9 + 15 + 25) = 98 pi; half: 49 pi
    "Cone": {
        "rows": [("coneRadius1",), ("coneRadius2",), ("coneHeight",)],
        "more": [("coneAngle",)],
        "sizes": [("coneRadius1", "Radius1", 3.0), ("coneRadius2", "Radius2", 5.0), ("coneHeight", "Height", 6.0)],
        "volume": 98 * PI,
        "options": [("coneAngle", "Angle", 180.0)],
        "cut": 49 * PI,
    },
    # 4/3 pi x 2 x 3 x 5 = 40 pi; half a turn: 20 pi; its upper half: 10 pi
    "Ellipsoid": {
        "rows": [("ellipsoidRadius1",), ("ellipsoidRadius2",), ("ellipsoidRadius3",)],
        "more": [("ellipsoidAngle3",), ("ellipsoidAngle1",), ("ellipsoidAngle2",)],
        "sizes": [
            ("ellipsoidRadius1", "Radius1", 2.0),
            ("ellipsoidRadius2", "Radius2", 3.0),
            ("ellipsoidRadius3", "Radius3", 5.0),
        ],
        "volume": 40 * PI,
        "options": [("ellipsoidAngle3", "Angle3", 180.0), ("ellipsoidAngle1", "Angle1", 0.0)],
        "cut": 10 * PI,
    },
    # Pappus: the tube's section pi 3^2 round a circle of radius 12: 2 pi 12 x 9 pi = 216 pi^2;
    # half a turn: 108 pi^2
    "Torus": {
        "rows": [("torusRadius1",), ("torusRadius2",)],
        "more": [("torusAngle3",), ("torusAngle1",), ("torusAngle2",)],
        "sizes": [("torusRadius1", "Radius1", 12.0), ("torusRadius2", "Radius2", 3.0)],
        "volume": 216 * PI * PI,
        "options": [("torusAngle3", "Angle3", 180.0)],
        "cut": 108 * PI * PI,
    },
    # a square of circumradius 3 (its diagonal 6: area 6 x 6 / 2 = 18), 5 high: 90; leaning is a
    # shear: still 90
    "Prism": {
        "rows": [("prismPolygon",), ("prismCircumradius",), ("prismHeight",)],
        "more": [("prismXSkew",), ("prismYSkew",)],
        "sizes": [
            ("prismPolygon", "Polygon", 4),
            ("prismCircumradius", "Circumradius", 3.0),
            ("prismHeight", "Height", 5.0),
        ],
        "volume": 90.0,
        "options": [("prismXSkew", "FirstAngle", 20.0), ("prismYSkew", "SecondAngle", 10.0)],
        "cut": 90.0,
    },
    # 20 x 10 at y 2, 4 x 4 at y 14, 12 x 7 half way: 12 / 6 x (200 + 4 x 84 + 16) = 1104
    "Wedge": {
        "rows": [
            ("wedgeXmin",),
            ("wedgeXmax",),
            ("wedgeYmin",),
            ("wedgeYmax",),
            ("wedgeZmin",),
            ("wedgeZmax",),
            ("wedgeX2min",),
            ("wedgeX2max",),
            ("wedgeZ2min",),
            ("wedgeZ2max",),
        ],
        "more": [],
        "sizes": [
            ("wedgeXmax", "Xmax", 21.0),
            ("wedgeXmin", "Xmin", 1.0),
            ("wedgeYmax", "Ymax", 14.0),
            ("wedgeYmin", "Ymin", 2.0),
            ("wedgeZmax", "Zmax", 11.0),
            ("wedgeZmin", "Zmin", 1.0),
            ("wedgeX2max", "X2max", 9.0),
            ("wedgeX2min", "X2min", 5.0),
            ("wedgeZ2max", "Z2max", 7.0),
            ("wedgeZ2min", "Z2min", 3.0),
        ],
        "volume": prismatoid(1, 21, 2, 14, 1, 11, 5, 9, 3, 7),
        "options": [],
        "cut": 1104.0,
    },
}
# What the dialog's own page reads beside each field (TaskPrimitiveParameters.ui): a row keeps
# the label its field had. The second bound of a pair stands under the first, with no label.
LABELS = {
    "Box": {"boxLength": "Length", "boxWidth": "Width", "boxHeight": "Height"},
    "Cylinder": {
        "cylinderRadius": "Radius",
        "cylinderHeight": "Height",
        "cylinderXSkew": "Angle in first direction",
        "cylinderYSkew": "Angle in second direction",
        "cylinderAngle": "Rotation angle",
    },
    "Sphere": {"sphereRadius": "Radius", "sphereAngle3": "U parameter", "sphereAngle1": "V parameters"},
    "Cone": {"coneRadius1": "Radius 1", "coneRadius2": "Radius 2", "coneHeight": "Height", "coneAngle": "Angle"},
    "Ellipsoid": {
        "ellipsoidRadius1": "Radius 1",
        "ellipsoidRadius2": "Radius 2",
        "ellipsoidRadius3": "Radius 3",
        "ellipsoidAngle3": "U parameter",
        "ellipsoidAngle1": "V parameter",
    },
    "Torus": {
        "torusRadius1": "Radius 1",
        "torusRadius2": "Radius 2",
        "torusAngle3": "U parameter",
        "torusAngle1": "V parameter",
    },
    "Prism": {
        "prismPolygon": "Polygon",
        "prismCircumradius": "Circumradius",
        "prismHeight": "Height",
        "prismXSkew": "Angle in first direction",
        "prismYSkew": "Angle in second direction",
    },
    "Wedge": {
        "wedgeXmin": "X min/max",
        "wedgeYmin": "Y min/max",
        "wedgeZmin": "Z min/max",
        "wedgeX2min": "X2 min/max",
        "wedgeZ2min": "Z2 min/max",
    },
}
RESULT_ROWS = [("resultCombo",), ("",)]  # the result strip, then what is left of the result box
# the one preview option the dialog shows, above the preview slider: "Final", offered while the
# feature has later features to show the end of
PREVIEW = [("showFinalCheckBox",)]


class TestCardFormPrimitiveGui(Case):
    """A primitive's page holds its own box and the attachment box: one form of both. Designed
    geometry: each primitive's own volume by its formula (the table KINDS above works each out);
    an additive Box 5 x 10 x 10 on Base's top face, sunk 4 into it, stands 6 above: Part1 is
    4000 + 5 x 10 x 6 = 4300 and reaches z = 16; a subtractive Box 10 x 10 x 4 in Base's corner
    leaves 4000 - 400 = 3600."""

    def primitive(self, kind, cut=False):
        feature = self.body.newObject("PartDesign::%s%s" % ("Subtractive" if cut else "Additive", kind), kind)
        self.doc.recompute()
        fc.pump(0.2)
        return feature

    def new_box(self):
        """The Box command (the first of the additive primitives): what it made"""
        made = self.command("PartDesign_CompPrimitiveAdditive", 0)
        return [o for o in made if o.TypeId == "PartDesign::AdditiveBox"]

    def own(self, feature):
        """The primitive's own volume (not the part's)"""
        return feature.AddSubShape.Volume

    def rows(self, kind, unfolded=False, later=False, result=True):
        """The rows of a kind's form. `later`: the primitive has later features (the dialog then
        offers Final and no result). `result`: the dialog has its result box (it has none for a
        subtractive primitive in a document of one part)."""
        more = KINDS[kind]["more"] if unfolded else []
        first = RESULT_ROWS if result and not later else []
        final = PREVIEW if later else []
        return first + KINDS[kind]["rows"] + ATTACH_ROWS + more + final + [("opacitySlider",)]

    # -- (a) whole, (b) in order ---------------------------------------------------------------
    def testEveryKindIsWholeAndInOrder(self):
        """Each of the eight kinds: the result strip, the kind's sizes, the attachment, More,
        the preview slider; under More the kind's angles. Nothing is lost or unplaced, folded
        or unfolded, and the sizes of the other kinds do not show. A box and a wedge have no
        angles: no More."""
        for kind in KINDS:
            feature = self.primitive(kind)
            form = self.open(feature, PRIMITIVE)
            self.fold(form, False)
            self.assertEqual(fc.rows(), self.rows(kind), kind)
            self.assertEqual(fc.problems(), [], kind)
            self.assertEqual(form.more_button.isVisible(), bool(KINDS[kind]["more"]), kind)
            if KINDS[kind]["more"]:
                self.fold(form, True)
                self.assertEqual(fc.rows(), self.rows(kind, True), kind + ", unfolded")
                self.assertEqual(fc.problems(), [], kind + ", unfolded")
                self.fold(form, False)
            for name in ("strip_resultCombo", "listOfModes", "opacitySlider"):
                self.assertTrue(fc.shown(name), kind + ": " + name)
            self.assertFalse(fc.shown("resultCombo"), "the result box shows beside its strip")
            fc.cancel()
            self.assertIsNone(fc.panel())

    def testEveryRowReadsItsOwnLabel(self):
        """Each kind, unfolded: every size and option reads the label the dialog's own page
        gives it (a second bound stands under the first, without one), and the list of modes
        keeps its caption, Attachment Mode"""
        for kind in KINDS:
            form = self.open(self.primitive(kind), PRIMITIVE)
            if KINDS[kind]["more"]:
                self.fold(form, True)
            labels = fc.labels()
            own = {name: text for name, text in labels.items() if name.startswith(kind.lower())}
            self.assertEqual(own, LABELS[kind], kind)
            self.assertEqual(labels.get("listOfModes"), "Attachment Mode", kind)
            if KINDS[kind]["more"]:
                self.fold(form, False)
            fc.cancel()

    def testEveryOptionInUseOpensMore(self):
        """Each kind, each of its options set alone before the dialog opens (a half turn, a
        lean, a bound moved): More is open by itself, though the fold was left closed, and the
        option's field shows the value"""
        form = self.open(self.primitive("Cylinder"), PRIMITIVE)
        self.fold(form, False)
        fc.cancel()
        for kind, table in KINDS.items():
            for field, prop, value in table["options"]:
                feature = self.primitive(kind)
                feature.Label = kind + prop
                setattr(feature, prop, value)
                self.doc.recompute()
                form = self.open(feature, PRIMITIVE)
                self.assertTrue(form.more_open(), "%s: More is folded over %s" % (kind, prop))
                self.assertTrue(fc.shown(field), field)
                self.assertAlmostEqual(fc.get(field), value, msg=field)
                fc.cancel()

    def testASubtractivePrimitiveHasTheSameForm(self):
        """A subtractive cylinder: the cylinder's rows, the same form. With Part1 the only part
        there is no result to choose: the dialog has no result box, and the form no strip."""
        feature = self.primitive("Cylinder", cut=True)
        form = self.open(feature, PRIMITIVE)
        self.fold(form, False)
        self.assertEqual(fc.rows(), self.rows("Cylinder", result=False))
        self.assertIsNone(fc.widget("resultCombo"))
        self.fold(form, True)
        self.assertEqual(fc.rows(), self.rows("Cylinder", True, result=False))
        self.assertEqual(fc.problems(), [])
        fc.cancel()

    def testAnEarlierPrimitiveOffersFinal(self):
        """A box with a later feature after it: the dialog offers "Final" (show the part's end,
        not the part at the box), which the form shows above the preview slider (a box has no
        More: nothing folds it away)"""
        box = self.primitive("Box")
        self.primitive("Cylinder")
        form = self.open(box, PRIMITIVE)
        self.assertFalse(form.more_group is not None and form.more_button.isVisible(), "a More with nothing under it")
        self.assertEqual(fc.rows(), self.rows("Box", later=True))
        self.assertTrue(fc.shown("showFinalCheckBox"))
        self.assertEqual(fc.problems(), [])
        fc.cancel()

    # -- (c) the fields drive --------------------------------------------------------------------
    def testEverySizeOfEveryKindDrivesItsProperty(self):
        """Each size typed: its property follows and the primitive has the volume its formula
        gives. More unfolded and each option typed: the property follows, the volume is the
        formula's for the segment. OK keeps both."""
        for kind, facts in KINDS.items():
            feature = self.primitive(kind)
            form = self.open(feature, PRIMITIVE)
            self.fold(form, False)
            for name, prop, value in facts["sizes"]:
                fc.put(name, value)
                self.assertAlmostEqual(float(getattr(feature, prop)), value, msg=name)
            self.assertAlmostEqual(self.own(feature), facts["volume"], places=3, msg=kind)
            if facts["options"]:
                with self.assertRaises(AssertionError, msg="a field under a folded More was set"):
                    fc.put(facts["options"][0][0], facts["options"][0][2])
                self.fold(form, True)
                for name, prop, value in facts["options"]:
                    fc.put(name, value)
                    self.assertAlmostEqual(float(getattr(feature, prop)), value, msg=name)
                self.assertAlmostEqual(self.own(feature), facts["cut"], places=3, msg=kind + ", options")
            self.assertEqual(fc.problems(), [], kind)
            self.assertTrue(fc.accept())
            self.assertIsNone(fc.panel())
            self.assertTrue(feature.isValid(), feature.getStatusString())
            for name, prop, value in facts["sizes"] + facts["options"]:
                self.assertAlmostEqual(float(getattr(feature, prop)), value, msg=name)
            self.assertAlmostEqual(self.own(feature), facts["cut"], places=3, msg=kind + " after OK")

    def testTheSecondBoundsDriveTheirOwnProperties(self):
        """The fields without a label of their own (the upper bound under the lower one): a
        sphere's and an ellipsoid's upper V bound, a torus' two, each writes its own property"""
        for kind, fields in (
            ("Sphere", [("sphereAngle2", "Angle2", 60.0)]),
            ("Ellipsoid", [("ellipsoidAngle2", "Angle2", 45.0)]),
            ("Torus", [("torusAngle1", "Angle1", -90.0), ("torusAngle2", "Angle2", 120.0)]),
        ):
            feature = self.primitive(kind)
            form = self.open(feature, PRIMITIVE)
            self.fold(form, True)
            for name, prop, value in fields:
                fc.put(name, value)
                self.assertAlmostEqual(float(getattr(feature, prop)), value, msg=name)
            fc.cancel()
            for name, prop, value in fields:
                self.assertNotAlmostEqual(float(getattr(feature, prop)), value, msg=name + " after Cancel")

    def testAnOptionInUseOpensMore(self):
        """A cylinder of half a turn (set before the dialog opens): More is open by itself and
        the angle shows, though the fold was left closed. A full cylinder: More stays folded."""
        full = self.primitive("Cylinder")
        form = self.open(full, PRIMITIVE)
        self.fold(form, False)
        fc.cancel()
        half = self.primitive("Cylinder")
        half.Label = "Half"
        half.Angle = 180
        self.doc.recompute()
        form = self.open(half, PRIMITIVE)
        self.assertTrue(form.more_open(), "More is folded over an option in use")
        self.assertTrue(fc.shown("cylinderAngle"))
        self.assertAlmostEqual(fc.get("cylinderAngle"), 180.0)
        self.assertEqual(fc.rows(), self.rows("Cylinder", True))
        fc.cancel()
        form = self.open(full, PRIMITIVE)
        self.assertFalse(form.more_open())
        self.assertFalse(fc.shown("cylinderAngle"))
        self.assertEqual(fc.rows(), self.rows("Cylinder", later=True))
        self.assertEqual(fc.problems(), [])
        fc.cancel()

    def testASubtractiveBoxCutsThePart(self):
        """A subtractive box in Base's corner, its height typed 4: OK leaves 4000 - 10 x 10 x 4"""
        feature = self.primitive("Box", cut=True)
        self.assertAlmostEqual(self.body.Shape.Volume, 3000.0, places=3)
        self.open(feature, PRIMITIVE)
        fc.put("boxHeight", 4.0)
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.body.Shape.Volume, 3600.0, places=3)

    # -- creation, with its attachment on the same card ------------------------------------------
    def testANewBoxIsSizedAndAttachedOnOneCard(self):
        """The Box command: the creation dialog has the one form, whole and in order, with the
        first reference armed. A pick of Base's top face attaches it; its length 5, sunk 4:
        OK and Part1 is 4000 + 5 x 10 x 6 = 4300, up to z = 16."""
        Gui.Selection.clearSelection()
        [box] = self.new_box()
        form = fc.form()
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, PRIMITIVE)
        self.fold(form, False)
        self.assertEqual(fc.rows(), self.rows("Box"))
        self.assertEqual(fc.problems(), [])
        self.assertEqual([fc.widget(b).isChecked() for b in REF_BUTTONS], [True, False, False, False])
        self.assertFalse(fc.widget("groupBox_AttachmentOffset").isEnabled())
        self.pick(self.top)
        self.assertEqual(box.MapMode, "FlatFace")
        self.assertEqual([(o.Name, tuple(s)) for o, s in box.AttachmentSupport], [("Base", (self.top,))])
        self.assertEqual(fc.widget("lineRef1").text(), "Base:" + self.top)
        self.assertTrue(fc.widget("groupBox_AttachmentOffset").isEnabled())
        fc.put("boxLength", 5.0)
        fc.put("attachmentOffsetZ", -4.0)
        self.assertAlmostEqual(box.Placement.Base.z, 6.0, places=6)
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.accept())
        self.assertTrue(box.isValid(), box.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 4300.0, places=3)
        self.assertAlmostEqual(self.body.Shape.BoundBox.ZMax, 16.0, places=6)

    def testTheResultStripIsTheResultBox(self):
        """The strip's buttons are the result box's entries. "New" makes the box a part of its
        own (the dialog opens again on it, with the form), "Add" brings it back to Part1."""
        Gui.Selection.clearSelection()
        [box] = self.new_box()
        combo, strip = fc.widget("resultCombo"), fc.widget("strip_resultCombo")
        buttons = [b for b in strip.buttons if not b.isHidden()]
        self.assertEqual([b.text() for b in buttons], [combo.itemText(i) for i in range(combo.count())])
        self.assertEqual([b.text() for b in buttons if b.isChecked()], ["Add"])
        self.assertIn(box, self.body.Group)
        fc.put("resultCombo", "New")
        self.assertTrue(fc.wait_for(lambda: box not in self.body.Group, 10.0), "New leaves the box in Part1")
        self.assertTrue(fc.wait_for(lambda: fc.form() is not None, 10.0), "no form after New")
        fc.pump(0.5)
        self.assertEqual(fc.form().key, PRIMITIVE)
        self.assertEqual(fc.problems(), [])
        self.assertEqual(fc.widget("resultCombo").currentText(), "New")
        fc.put("resultCombo", "Add")
        self.assertTrue(fc.wait_for(lambda: box in self.body.Group, 10.0), "Add leaves the box outside Part1")
        self.assertTrue(fc.wait_for(lambda: fc.form() is not None, 10.0), "no form after Add")
        fc.pump(0.5)
        self.assertEqual(fc.problems(), [])
        fc.cancel()

    # -- (d) nothing of its own, (e) cancel ------------------------------------------------------
    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form (a box, a cylinder); so does
        ticking and unticking the flip on the way"""
        for kind in ("Box", "Cylinder"):
            with fc.without_forms():
                alone = self.written(lambda: self.primitive(kind), PRIMITIVE)
                flipped = self.written(lambda: self.primitive(kind), PRIMITIVE, ticks=("checkBoxFlip",))
            self.assertEqual(self.written(lambda: self.primitive(kind), PRIMITIVE), alone, kind)
            again = self.written(lambda: self.primitive(kind), PRIMITIVE, ticks=("checkBoxFlip",))
            self.assertEqual(again, flipped, kind)

    def testCancelRestoresEveryProperty(self):
        """Sizes, options, the attachment and the flip changed, then Cancel: no property of the
        primitive, of Base or of the part differs, and the form is released"""
        for kind in ("Box", "Cylinder", "Wedge"):
            feature = self.primitive(kind)
            before = fc.snapshot(feature, self.base, self.body)
            form = self.open(feature, PRIMITIVE)
            self.assertEqual(len(forms._live), 1)
            for name, _prop, value in KINDS[kind]["sizes"]:
                fc.put(name, value)
            if KINDS[kind]["options"]:
                self.fold(form, True)
                for name, _prop, value in KINDS[kind]["options"]:
                    fc.put(name, value)
            fc.put("buttonRef1", True)
            self.pick(self.top)
            self.assertEqual(feature.MapMode, "FlatFace")
            fc.put("attachmentOffsetZ", 2.0)
            fc.put("checkBoxFlip", True)
            self.assertNotEqual(fc.differences(before, fc.snapshot(feature, self.base, self.body)), [])
            fc.cancel()
            self.assertIsNone(fc.panel())
            self.assertEqual(fc.differences(before, fc.snapshot(feature, self.base, self.body)), [], kind)
            self.assertEqual(len(forms._live), 0)


# ============================================================================== shape binder
# the object bound (button and name), Add and Remove geometry, the bound faces
BINDER_ROWS = [("buttonBase", "baseEdit"), ("buttonRefAdd", "buttonRefRemove"), ("listWidgetReferences",)]
ARM_BUTTONS = ("buttonBase", "buttonRefAdd", "buttonRefRemove")


class TestCardFormShapeBinderGui(Case):
    """Designed geometry: a second part "Part2" (a 10 mm cube "Other", 40 along X) holds a shape
    binder of Base's top face: 20 x 20 = 400. With the face x = 20 added it binds 400 + 200 =
    600; with the top face removed it is that side face alone: 200, flat at x = 20."""

    def model(self):
        super().model()
        self.part2 = self.doc.addObject("PartDesign::Body", "Part2")
        self.other = self.part2.newObject("PartDesign::AdditiveBox", "Other")
        self.part2.Placement = App.Placement(V(40, 0, 0), App.Rotation())
        self.doc.recompute()
        self.activate(self.part2)

    def watched(self):
        return [self.base, self.body, self.other, self.part2]

    def binder(self):
        binder = self.part2.newObject("PartDesign::ShapeBinder", "Binder")
        binder.Support = [(self.base, (self.top,))]
        self.doc.recompute()
        fc.pump(0.2)
        return binder

    def support(self, binder):
        return [(o.Name, tuple(s)) for o, s in binder.Support]

    def listed(self):
        entries = fc.widget("listWidgetReferences")
        return [entries.item(i).text() for i in range(entries.count())]

    def double_click(self, binder):
        """Open the dialog as a double-click on the binder does (it starts the undo step that
        Cancel takes back)"""
        Gui.getDocument(self.doc.Name).getObject(binder.Name).doubleClicked()
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None, 10.0), "no dialog")
        fc.pump(0.4)
        return fc.form()

    def testTheRowsComeInOrder(self):
        """The object, Add/Remove geometry, the list: whole, in order; the list names the bound
        face and the object's field the object; no note while Support is what the list shows"""
        binder = self.binder()
        self.open(binder, BINDER)
        self.assertEqual(fc.rows(), BINDER_ROWS)
        self.assertEqual(fc.problems(), [])
        self.assertEqual(self.listed(), [self.top])
        self.assertEqual(fc.widget("baseEdit").text(), "Base")
        self.assertFalse(fc.shown("droppedNote"))
        fc.cancel()

    def testTheNoteComesFirst(self):
        """A Support of two objects (set by a script before the dialog opens) is more than a
        shape binder binds: the dialog's note says so, as the form's first row"""
        binder = self.part2.newObject("PartDesign::ShapeBinder", "Binder")
        binder.Support = [(self.base, (self.top,)), (self.other, ("Face1",))]
        self.doc.recompute()
        self.open(binder, BINDER)
        self.assertEqual(fc.rows(), [("droppedNote",)] + BINDER_ROWS)
        self.assertTrue(fc.shown("droppedNote"))
        self.assertIn("Other", fc.widget("droppedNote").text())
        self.assertEqual(fc.problems(), [])
        fc.cancel()

    def testAddAndRemoveGeometry(self):
        """Add geometry, a pick of the face x = 20: two faces, 600. Remove geometry, a pick of
        the top face: the side face alone. Arming one button lets the other up. OK: the binder
        is that face, 200, flat at x = 20."""
        binder = self.binder()
        self.open(binder, BINDER)
        self.assertAlmostEqual(binder.Shape.Area, 400.0, places=6)
        fc.put("buttonRefAdd", True)
        self.assertEqual([fc.widget(b).isChecked() for b in ARM_BUTTONS], [False, True, False])
        self.pick(self.side)
        self.assertEqual(self.support(binder), [("Base", (self.top, self.side))])
        self.assertEqual(self.listed(), [self.top, self.side])
        self.assertAlmostEqual(binder.Shape.Area, 600.0, places=6)
        fc.put("buttonRefRemove", True)
        self.assertEqual([fc.widget(b).isChecked() for b in ARM_BUTTONS], [False, False, True])
        self.pick(self.top)
        self.assertEqual(self.support(binder), [("Base", (self.side,))])
        self.assertEqual(self.listed(), [self.side])
        self.assertEqual(fc.problems(), [])
        self.assertEqual(fc.rows(), BINDER_ROWS)
        self.assertTrue(fc.accept())
        self.assertIsNone(fc.panel())
        self.assertAlmostEqual(binder.Shape.Area, 200.0, places=6)
        box = binder.Shape.BoundBox
        self.assertAlmostEqual(box.XMin, 20.0, places=6)
        self.assertAlmostEqual(box.XMax, 20.0, places=6)

    def testTheObjectButtonTakesAnObject(self):
        """Object, a pick of the cube Other: the binder binds the whole cube (six faces of
        10 x 10: 600), its field names it and the list of faces is empty"""
        binder = self.binder()
        self.open(binder, BINDER)
        fc.put("buttonBase", True)
        self.assertEqual([fc.widget(b).isChecked() for b in ARM_BUTTONS], [True, False, False])
        Gui.Selection.addSelection(self.doc.Name, self.part2.Name, "Other.")
        fc.pump(0.5)
        self.assertEqual([o.Name for o, _s in binder.Support], ["Other"])
        self.assertEqual(fc.widget("baseEdit").text(), "Other")
        self.assertEqual(self.listed(), [])
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(binder.Shape.Area, 600.0, places=6)

    def testTheFormAttachesToANewBinder(self):
        """Base's top face picked, then the command: the creation dialog has the form, whole and
        in order, and lists the face. OK: a binder in Part2 of that face, 400."""
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.body.Name, "Base." + self.top)
        [binder] = [o for o in self.command("PartDesign_ShapeBinder") if o.TypeId == "PartDesign::ShapeBinder"]
        form = fc.form()
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, BINDER)
        self.assertEqual(fc.rows(), BINDER_ROWS)
        self.assertEqual(fc.problems(), [])
        self.assertEqual(self.listed(), [self.top])
        self.assertEqual(fc.widget("baseEdit").text(), "Base")
        self.assertTrue(fc.accept())
        self.assertIn(binder, self.part2.Group)
        self.assertEqual(self.support(binder), [("Base", (self.top,))])
        self.assertAlmostEqual(binder.Shape.Area, 400.0, places=6)

    def testASubShapeBinderHasNoDialog(self):
        """The sub-shape binder's command makes it at once, with no dialog: there is nothing to
        lay out (nothing in formspecs/datums.py is for it)"""
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, self.body.Name, "Base." + self.top)
        before = {o.Name for o in self.doc.Objects}
        Gui.runCommand("PartDesign_SubShapeBinder")
        fc.pump(1.0)
        made = [o for o in self.doc.Objects if o.Name not in before]
        self.assertEqual([o.TypeId for o in made], ["PartDesign::SubShapeBinder"])
        self.assertIsNone(fc.panel())

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; so does arming and letting
        up Add geometry on the way"""
        with fc.without_forms():
            alone = self.written(self.binder, BINDER)
            armed = self.written(self.binder, BINDER, ticks=("buttonRefAdd",))
        self.assertEqual(self.written(self.binder, BINDER), alone)
        self.assertEqual(self.written(self.binder, BINDER, ticks=("buttonRefAdd",)), armed)

    def testCancelRestoresEveryProperty(self):
        """Opened by a double-click, a face added, the object changed, then Cancel: no property
        of the binder, of Base or of the parts differs, and the form is released"""
        binder = self.binder()
        watched = (binder, self.base, self.body, self.other, self.part2)
        before = fc.snapshot(*watched)
        form = self.double_click(binder)
        self.assertIsNotNone(form, "the dialog has no form")
        self.assertEqual(form.key, BINDER)
        self.assertEqual(len(forms._live), 1)
        fc.put("buttonRefAdd", True)
        self.pick(self.side)
        self.assertEqual(self.support(binder), [("Base", (self.top, self.side))])
        fc.put("buttonBase", True)
        Gui.Selection.addSelection(self.doc.Name, self.part2.Name, "Other.")
        fc.pump(0.5)
        self.assertNotEqual(fc.differences(before, fc.snapshot(*watched)), [])
        fc.cancel()
        self.assertIsNone(fc.panel())
        self.assertEqual(fc.differences(before, fc.snapshot(*watched)), [])
        self.assertAlmostEqual(binder.Shape.Area, 400.0, places=6)
        self.assertEqual(len(forms._live), 0)


if __name__ == "__main__":
    unittest.main()
