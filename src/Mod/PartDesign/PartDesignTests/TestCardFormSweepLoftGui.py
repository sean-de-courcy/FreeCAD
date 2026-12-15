# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The Sweep (Pipe), Loft and Helix dialogs in the card (chshell/formspecs/sweeploft.py): each
form is whole in every mode, each field still drives its property, and the form writes nothing by
itself. Each dialog's additive and subtractive feature share one form.

Designed geometry, one part per test:

Sweep. "SweepProfile" is a 4 x 4 square centred on the origin of the XY plane; "SweepPath" a line
on the XZ plane from the origin 20 up the part's Z. The sweep is a 4 x 4 x 20 bar: 320.
- Scale factor 2: the far end is 8 x 8, a frustum 20 / 3 x (16 + 64 + 32) = 746.667.
- A twist turns the square about its own centre: still 320.
- Thin, thickness 0.5: the wall lies outside the square, (25 - 16) x 20 = 180; flipped, inside,
  (16 - 9) x 20 = 140; flipped with a second thickness 0.25 (outside), (20.25 - 9) x 20 = 225;
  midplane, a quarter each side, (20.25 - 12.25) x 20 = 160.
- "SweepSection", a 2 x 2 square at z 20, as the end of a multisection sweep: a frustum
  20 / 3 x (16 + 4 + 8) = 186.667.
- "SweepPathMore" continues the path from z 20 to z 30: the bar is 30 long, 480.
The cutting twin has "Base" first, a 10 x 10 square padded 20 (2000): the bar cut out leaves 1680.

Loft. "Bottom" is a 20 x 20 square at z 0, "Top" a 10 x 10 square at z 30, both centred on Z: a
frustum 30 / 3 x (400 + 100 + 200) = 7000 (ruled or not: the faces are planes).
- The corner (10, 10) of Bottom connected to the corner (-5, 5) of Top turns the top a quarter
  turn: the section at height t x 30 is a square with half diagonal squared
  (10 - 15 t)^2 + (10 - 5 t)^2, of area 2 x (200 - 400 t + 250 t^2); integrated, 30 x 2 x 250 / 3 =
  5000.
- "Extra", a 10 x 10 square at z 60, as a second section of a ruled loft adds a 10 x 10 x 30
  prism: 10000.
The cutting twin has "Base" first, a 30 x 30 square padded 30 (27000): 20000 left.

Helix. "Ring" is a 2 x 2 square on the XZ plane, 4 to 6 from the part's Z and 0 to 2 up. About
the sketch's vertical axis its centre runs at radius 5, and the square stays in the plane of the
axis, so each turn sweeps 4 x 2 pi x 5 = 40 pi whatever the pitch: pitch 5 and height 10 (2 turns)
give 80 pi = 251.327; pitch 4 (2.5 turns) 100 pi; height 12 at pitch 4 (3 turns) 120 pi.
- "AxisLine" is a line on the same plane at x 3, 1 from the ring: about it the centre runs at
  radius 2, and 2 turns are 4 x 2 pi x 2 x 2 = 32 pi = 100.531.
The cutting twin has "Base" first, a 20 x 20 square padded 12 (4800): 4800 - 80 pi left."""

import math
import re
import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide6 import QtWidgets

from chshell import formcheck as fc
from chshell import util
from PartDesignTests.TestStudio import pad, sketch, xyPlane

V = App.Vector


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


def entries(name):
    """The lines of a pick field's list."""
    listing = fc.widget(name).findChild(QtWidgets.QListWidget, "entries")
    return [listing.item(i).text() for i in range(listing.count())]


def plane(body, role):
    return [(next(f for f in body.Origin.OriginFeatures if f.Role == role), "")]


def line(body, name, start, end):
    """A sketch on the part's XZ plane with one line (sketch y is the part's Z)."""
    s = body.newObject("Sketcher::SketchObject", name)
    s.AttachmentSupport = plane(body, "XZ_Plane")
    s.MapMode = "FlatFace"
    s.addGeometry(Part.LineSegment(V(start[0], start[1], 0), V(end[0], end[1], 0)))
    return s


def vertex(obj, x, y, z):
    [name] = [
        "Vertex%d" % (i + 1) for i, v in enumerate(obj.Shape.Vertexes) if v.Point.distanceToPoint(V(x, y, z)) < 1e-6
    ]
    return name


def edge(obj, x, y, z):
    """The edge of obj whose middle is the point."""
    [name] = [
        "Edge%d" % (i + 1) for i, e in enumerate(obj.Shape.Edges) if e.CenterOfMass.distanceToPoint(V(x, y, z)) < 1e-6
    ]
    return name


def face(obj, x, y, z):
    [name] = [
        "Face%d" % (i + 1) for i, f in enumerate(obj.Shape.Faces) if f.CenterOfMass.distanceToPoint(V(x, y, z)) < 1e-6
    ]
    return name


class FormCase(unittest.TestCase):
    """What the three dialogs' tests share. A subclass gives KEY (the spec), COMMAND (the
    command that makes the additive feature), `model` (the part without the feature; returns the
    objects a snapshot covers) and `feature` (adds the feature of that type)."""

    KEY = ""
    COMMAND = ""
    KIND = ""  # the feature's type without "Additive" or "Subtractive"

    def setUp(self):
        self.doc = None
        self.more = None
        self.made = None
        Gui.Selection.clearSelection()

    def tearDown(self):
        if fc.panel() is not None:
            fc.cancel()
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        Gui.Selection.clearSelection()
        if self.more is not None:
            util.prefs("CardMore").SetBool(self.KEY, self.more)
        if self.doc is not None:
            App.closeDocument(self.doc.Name)
        fc.pump()

    def build(self, cutting=False, feature=True):
        """The designed part; `cutting`: with its Base and the subtractive feature."""
        self.doc = App.newDocument("CardForm" + self.KIND)
        self.body = self.doc.addObject("PartDesign::Body", "Part1")
        self.cutting = cutting
        self.model()
        self.made = self.feature(("Subtractive" if cutting else "Additive") + self.KIND) if feature else None
        self.doc.recompute()
        fc.pump()
        return self.made

    def again(self, cutting=False):
        """A fresh model of the same design."""
        self.tearDown()
        self.setUp()
        return self.build(cutting)

    def objects(self):
        return [o for o in self.doc.Objects if o.TypeId != "App::Origin" and not o.TypeId.startswith("App::")]

    def snapshot(self):
        return fc.snapshot(*self.objects())

    def open(self, unfold=True):
        form = fc.edit(self.made)
        self.assertIsNotNone(form, "the dialog has no form")
        self.assertEqual(form.key, self.KEY)
        if unfold:
            self.unfold(form)
        return form

    def unfold(self, form):
        """Show the rows under More (the fold is a preference: tearDown puts it back)."""
        if self.more is None:
            self.more = form.more_open()
        if not form.more_open():
            form.toggle_more()
            fc.pump()

    def fold(self, form):
        if self.more is None:
            self.more = form.more_open()
        if form.more_open():
            form.toggle_more()
            fc.pump()

    def atRest(self):
        """The fold's preference off (tearDown puts it back): the dialog opens folded unless an
        option under More is in use."""
        prefs = util.prefs("CardMore")
        if self.more is None:
            self.more = prefs.GetBool(self.KEY, False)
        prefs.SetBool(self.KEY, False)

    def mainRows(self):
        """The rows the folded card shows, top to bottom, without the result strips."""
        strips = {s.combo.objectName() for s in fc.form()._strips}
        return [r for r in fc.rows() if r[0] and r[0] not in strips]

    def opensFolded(self, what):
        """Opens the feature with the fold's preference off. Returns whether More is open."""
        self.atRest()
        form = fc.edit(self.made)
        self.assertIsNotNone(form, "the dialog has no form")
        state = (form.more_open(), form.more_in_use())
        self.assertEqual(state[0], state[1], what)
        fc.cancel()
        return state[0]

    def arm(self, name):
        field = fc.widget(name)
        self.assertTrue(shown(name), "the field '%s' does not show" % name)
        field.setProperty("armed", True)
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed"))), "'%s' is not armed" % name)
        return field

    def pick(self, obj, sub=""):
        Gui.Selection.addSelection(self.doc.Name, obj.Name, sub)
        fc.pump(0.4)

    def flip(self, check):
        fc.widget("flip_" + check).click()
        fc.pump(0.3)

    def volume(self, expected, places=3):
        self.doc.recompute()
        self.assertTrue(self.made.isValid(), self.made.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, expected, places=places)

    def written(self, toggles=()):
        """What open, (tick and untick the boxes,) OK writes on a fresh model: the properties
        that differ."""
        self.again()
        before = self.snapshot()
        fc.edit(self.made)
        fc.unfold()  # some of the boxes are under "More" (a no-op without the form)
        for name in toggles:
            state = fc.get(name)
            fc.put(name, not state)
            fc.put(name, state)
        self.assertTrue(fc.accept())
        return fc.differences(before, self.snapshot())

    def assertTheFormWritesNothingOfItsOwn(self, toggles):
        with fc.without_forms():
            alone = self.written()
            toggled = self.written(toggles)
        self.assertEqual(self.written(), alone)
        self.assertEqual(self.written(toggles), toggled)
        # what the dialog writes by itself is what it shows and hides, never the feature
        for name in alone + toggled:
            self.assertTrue(name.endswith(".Visibility"), "the dialog's own write on OK changed: " + name)

    def assertTheStripIsTheResultBox(self):
        combo, strip = fc.widget("resultCombo"), fc.widget("strip_resultCombo")
        self.assertEqual(
            [b.text() for b in strip.buttons if not b.isHidden()],
            [combo.itemText(i) for i in range(combo.count())],
        )
        self.assertEqual([b.isChecked() for b in strip.buttons].index(True), combo.currentIndex())
        self.assertFalse(fc.shown("resultCombo"), "the combo box shows beside its strip")

    def create(self, profile):
        """The profile selected, then the command: the feature it makes."""
        Gui.activateWorkbench("PartDesignWorkbench")
        fc.pump(0.3)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", self.body)
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(self.doc.Name, profile.Name)
        Gui.runCommand(self.COMMAND)
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None), "no dialog")
        fc.pump(0.5)
        [self.made] = [o for o in self.doc.Objects if o.TypeId == "PartDesign::Additive" + self.KIND]
        form = fc.form()
        self.assertIsNotNone(form, "the creation dialog has no form")
        self.assertEqual(form.key, self.KEY)
        self.unfold(form)
        self.assertEqual(problems(), [])
        return self.made


class TestCardFormSweepGui(FormCase):
    KEY = "PartDesignGui__TaskPipeParameters"
    COMMAND = "PartDesign_AdditivePipe"
    KIND = "Pipe"
    CONTROLS = ["None", "Keep orientation", "Advanced", "Lock faces", "Lock direction"]
    LABELS = {"comboBoxProfileControl": "Profile control", "opacitySlider": "Preview"}
    ORDER = [
        ("fieldProfile",),
        ("fieldSpine", "checkBoxOppositeDirection"),
        ("fieldSpineMore",),
        ("checkBoxExtendToFullPath",),
        ("comboBoxProfileControl",),
        ("checkBoxTwist",),
        ("checkBoxScale",),
        ("opacitySlider",),
    ]
    THIN = [
        ("fieldProfile",),
        ("checkBoxMidplane",),
        ("quantitySpinBoxThickness", "checkBoxFlipWall"),
        ("quantitySpinBoxThickness2",),
        ("fieldSpine", "checkBoxOppositeDirection"),
        ("fieldSpineMore",),
        ("checkBoxExtendToFullPath",),
        ("comboBoxProfileControl",),
        ("checkBoxTwist",),
        ("checkBoxScale",),
        ("checkBoxTrimEnds",),
        ("opacitySlider",),
    ]
    MODES = ["Standard", "Fixed", "Frenet", "Auxiliary", "Binormal"]

    def model(self):
        if self.cutting:
            self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (-5, -5, 5, 5)), 20)
        self.profile = sketch(self.body, "SweepProfile", xyPlane(self.body), (-2, -2, 2, 2))
        self.path = line(self.body, "SweepPath", (0, 0), (0, 20))
        self.pathMore = line(self.body, "SweepPathMore", (0, 20), (0, 30))
        self.section = sketch(self.body, "SweepSection", xyPlane(self.body), (-1, -1, 1, 1), z=20)

    def feature(self, kind):
        pipe = self.body.newObject("PartDesign::" + kind, "Sweep")
        pipe.Profile = self.profile
        pipe.Spine = self.path
        return pipe

    # -- (a) whole in every mode -----------------------------------------------------------------
    def testTheFormIsWholeInEveryMode(self):
        """No control is lost or unplaced: solid and thin, every profile control, every twist
        type, the scale, every orientation mode and both transformations"""
        self.build()
        form = self.open()
        self.assertEqual(problems(), [])
        self.assertEqual((form.unplaced, form.missing, form.faults), ([], [], []))
        fc.put("strip_comboBoxBodyType", "Thin")
        self.assertEqual(problems(), [], "thin")
        fc.put("checkBoxMidplane", True)
        self.assertEqual(problems(), [], "thin, midplane")
        fc.put("checkBoxMidplane", False)
        fc.put("strip_comboBoxBodyType", "Solid")
        self.assertEqual(fc.widget("comboBoxProfileControl").count(), len(self.CONTROLS))
        for index, name in enumerate(self.CONTROLS):
            fc.put("comboBoxProfileControl", index)
            self.assertEqual(problems(), [], "profile control " + name)
        fc.put("comboBoxProfileControl", 0)
        fc.put("checkBoxTwist", True)
        for index in range(fc.widget("comboBoxTwistType").count()):
            fc.put("comboBoxTwistType", index)
            self.assertEqual(problems(), [], "twist type %d" % index)
        fc.put("checkBoxScale", True)
        self.assertEqual(problems(), [], "twist and scale")
        fc.put("checkBoxExtendToFullPath", True)
        self.assertEqual(problems(), [], "extended")
        self.assertEqual(fc.widget("comboBoxMode").count(), len(self.MODES))
        for index, name in enumerate(self.MODES):
            fc.put("comboBoxMode", index)
            self.assertEqual(problems(), [], "orientation mode " + name)
        for index in range(fc.widget("comboBoxScaling").count()):
            fc.put("comboBoxScaling", index)
            self.assertEqual(problems(), [], "transform mode %d" % index)
        self.fold(form)
        self.assertEqual(problems(), [], "folded")
        self.assertEqual((form.unplaced, form.missing, form.faults), ([], [], []))
        fc.cancel()

    # -- (b) rows follow the mode ----------------------------------------------------------------
    def testRowsFollowTheBodyType(self):
        """Solid shows no wall; Thin shows Midplane, the thickness with its arrow, the second
        thickness and Trim ends; Midplane takes the second thickness away"""
        pipe = self.build()
        self.open()
        strip = fc.widget("strip_comboBoxBodyType")
        self.assertEqual([b.text() for b in strip.buttons if not b.isHidden()], ["Solid", "Thin"])
        self.assertFalse(fc.shown("comboBoxBodyType"), "the combo box shows beside its strip")
        thin = ("checkBoxMidplane", "quantitySpinBoxThickness", "flip_checkBoxFlipWall", "checkBoxTrimEnds")
        for name in thin + ("quantitySpinBoxThickness2",):
            self.assertFalse(shown(name), name)
        fc.put("strip_comboBoxBodyType", "Thin")
        self.assertEqual(pipe.BodyType, "Thin")
        self.assertEqual(fc.get("comboBoxBodyType"), 1)
        for name in thin + ("quantitySpinBoxThickness2",):
            self.assertTrue(shown(name), name)
        fc.put("checkBoxMidplane", True)
        self.assertFalse(shown("quantitySpinBoxThickness2"))
        for name in thin:
            self.assertTrue(shown(name), name)
        fc.cancel()
        self.assertEqual(pipe.BodyType, "Solid")

    def testRowsFollowTheProfileControl(self):
        """The Twist box shows for None and Keep orientation only; Lock faces and Lock direction
        each show their pick list"""
        pipe = self.build()
        self.open()
        for index, name in enumerate(self.CONTROLS):
            fc.put("comboBoxProfileControl", index)
            self.assertEqual(pipe.ProfileControl, name)
            self.assertEqual(shown("checkBoxTwist"), index in (0, 1), name)
            self.assertEqual(shown("fieldLockFaces"), index == 3, name)
            self.assertEqual(shown("fieldLockDirection"), index == 4, name)
            # the orientation box shows the mode the control chose
            self.assertEqual(fc.widget("comboBoxMode").currentText(), pipe.Mode, name)
        fc.cancel()
        self.assertEqual(pipe.ProfileControl, "None")

    def testTheGatesShowTheirRows(self):
        """Twist shows its type, its value and Counterclockwise; the value's field follows the
        type; Scale shows its factor. A control without a twist hides the ticked gate's rows."""
        self.build()
        self.open()
        twist = ("comboBoxTwistType", "widgetTwistValue", "checkBoxTwistCCW")
        for name in twist + ("doubleSpinBoxScaleFactor",):
            self.assertFalse(shown(name), name)
        fc.put("checkBoxTwist", True)
        for name in twist:
            self.assertTrue(shown(name), name)
        values = ("doubleSpinBoxTurns", "quantitySpinBoxTwistAngle", "quantitySpinBoxTwistPitch")
        for index, label in enumerate(("Turns", "Angle", "Pitch")):
            fc.put("comboBoxTwistType", index)
            self.assertEqual([shown(v) for v in values], [i == index for i in range(3)], label)
            self.assertEqual(fc.widget("labelTwistValue").text(), label)
            self.assertTrue(shown("labelTwistValue"))
        fc.put("comboBoxProfileControl", 3)
        for name in twist:
            self.assertFalse(shown(name), name + " (Lock faces)")
        fc.put("comboBoxProfileControl", 0)
        for name in twist:
            self.assertTrue(shown(name), name)
        fc.put("checkBoxTwist", False)
        for name in twist:
            self.assertFalse(shown(name), name)
        fc.put("checkBoxScale", True)
        self.assertTrue(shown("doubleSpinBoxScaleFactor"))
        fc.put("checkBoxScale", False)
        self.assertFalse(shown("doubleSpinBoxScaleFactor"))
        fc.cancel()

    def testTheOrientationAndTransformationAreUnderMore(self):
        """Folded, the corner transition and the two modes do not show; unfolded, Auxiliary
        shows its path, Binormal its vector, Multisection its sections"""
        self.build()
        form = self.open(unfold=False)
        self.fold(form)
        for name in ("comboBoxTransition", "comboBoxMode", "comboBoxScaling"):
            self.assertFalse(shown(name), name)
        self.unfold(form)
        for name in ("comboBoxTransition", "comboBoxMode", "comboBoxScaling"):
            self.assertTrue(shown(name), name)
        auxiliary = ("curvilinear", "fieldAuxiliarySpine", "buttonProfileClear")
        binormal = ("label_5", "doubleSpinBoxX", "doubleSpinBoxY", "doubleSpinBoxZ")
        for index, name in enumerate(self.MODES):
            fc.put("comboBoxMode", index)
            for w in auxiliary:
                self.assertEqual(shown(w), name == "Auxiliary", "%s (%s)" % (w, name))
            for w in binormal:
                self.assertEqual(shown(w), name == "Binormal", "%s (%s)" % (w, name))
        self.assertFalse(shown("fieldSections"))
        fc.put("comboBoxScaling", "Multisection")
        self.assertTrue(shown("fieldSections"))
        fc.put("comboBoxScaling", "Constant")
        self.assertFalse(shown("fieldSections"))
        fc.cancel()

    # -- (c) each field drives its property -----------------------------------------------------
    def testThePathOptionsDriveTheirProperties(self):
        """The arrow beside the path, Extend to full path (which disables the arrow), the
        profile control and the corner transition"""
        pipe = self.build()
        self.open()
        arrow = fc.widget("flip_checkBoxOppositeDirection")
        self.assertTrue(arrow.isEnabled())
        self.assertFalse(pipe.PathReversed)
        self.flip("checkBoxOppositeDirection")
        self.assertTrue(pipe.PathReversed)
        self.flip("checkBoxOppositeDirection")
        self.assertFalse(pipe.PathReversed)
        fc.put("checkBoxExtendToFullPath", True)
        self.assertTrue(pipe.ExtendToFullPath)
        self.assertFalse(arrow.isEnabled(), "the arrow stays enabled on an extended sweep")
        fc.put("checkBoxExtendToFullPath", False)
        self.assertFalse(pipe.ExtendToFullPath)
        self.assertTrue(arrow.isEnabled())
        for index, name in enumerate(self.CONTROLS):
            fc.put("comboBoxProfileControl", index)
            self.assertEqual(pipe.ProfileControl, name)
        fc.put("comboBoxProfileControl", 0)
        for index, name in enumerate(("Transformed", "Right corner", "Round corner")):
            fc.put("comboBoxTransition", index)
            self.assertEqual(pipe.Transition, name)
        self.assertTrue(fc.accept())
        self.assertEqual(pipe.Transition, "Round corner")
        self.volume(320)

    def testTwistAndScaleDriveTheirProperties(self):
        """The Twist gate, each twist type with its value, Counterclockwise; the Scale gate and
        its factor: scale 2 makes the frustum 746.667, a twisted square bar stays 320"""
        pipe = self.build()
        self.open()
        fc.put("checkBoxTwist", True)
        self.assertTrue(pipe.HasTwist)
        fc.put("comboBoxTwistType", "Turns")
        self.assertEqual(pipe.TwistType, "Turns")
        fc.put("doubleSpinBoxTurns", 0.25)
        self.assertAlmostEqual(pipe.Turns, 0.25)
        self.volume(320, places=2)
        fc.put("comboBoxTwistType", "Angle")
        self.assertEqual(pipe.TwistType, "Angle")
        fc.put("quantitySpinBoxTwistAngle", 45.0)
        self.assertAlmostEqual(pipe.TwistAngle.Value, 45.0)
        fc.put("comboBoxTwistType", "Pitch")
        self.assertEqual(pipe.TwistType, "Pitch")
        fc.put("quantitySpinBoxTwistPitch", 40.0)
        self.assertAlmostEqual(pipe.TwistPitch.Value, 40.0)
        self.assertFalse(pipe.TwistCCW)
        fc.put("checkBoxTwistCCW", True)
        self.assertTrue(pipe.TwistCCW)
        fc.put("checkBoxTwist", False)
        self.assertFalse(pipe.HasTwist)
        # the gate is the dialog's: unticked, the values stay for the next tick
        self.assertAlmostEqual(pipe.TwistPitch.Value, 40.0)
        self.assertTrue(pipe.TwistCCW)
        fc.put("checkBoxScale", True)
        self.assertTrue(pipe.HasScale)
        fc.put("doubleSpinBoxScaleFactor", 2.0)
        self.assertAlmostEqual(pipe.ScaleFactor, 2.0)
        self.volume(20 / 3 * (16 + 64 + 32))
        fc.put("checkBoxScale", False)
        self.assertFalse(pipe.HasScale)
        self.assertAlmostEqual(pipe.ScaleFactor, 2.0)
        fc.put("checkBoxScale", True)
        self.assertTrue(fc.accept())
        self.volume(20 / 3 * (16 + 64 + 32))

    def testAThinWallFollowsItsFields(self):
        """Thin: the thickness (outside: 180), the arrow (inside: 140), the second thickness
        (225), Midplane (160), Trim ends"""
        pipe = self.build()
        self.open()
        fc.put("strip_comboBoxBodyType", "Thin")
        self.assertEqual(pipe.BodyType, "Thin")
        fc.put("quantitySpinBoxThickness", 0.5)
        self.assertAlmostEqual(pipe.Thickness1.Value, 0.5)
        self.volume((25 - 16) * 20)
        self.assertFalse(pipe.FlipWall)
        self.flip("checkBoxFlipWall")
        self.assertTrue(pipe.FlipWall)
        self.volume((16 - 9) * 20)
        fc.put("quantitySpinBoxThickness2", 0.25)
        self.assertAlmostEqual(pipe.Thickness2.Value, 0.25)
        self.volume((20.25 - 9) * 20)
        fc.put("checkBoxMidplane", True)
        self.assertTrue(pipe.Midplane)
        self.volume((20.25 - 12.25) * 20)
        state = pipe.TrimEnds
        fc.put("checkBoxTrimEnds", not state)
        self.assertEqual(pipe.TrimEnds, not state)
        self.assertTrue(fc.accept())
        self.assertEqual(pipe.BodyType, "Thin")
        self.volume((20.25 - 12.25) * 20)

    def testTheOrientationBoxDrivesItsProperties(self):
        """Each orientation mode (which makes the profile control "Advanced"), Curvilinear
        equivalence, the auxiliary path picked and cleared, the binormal's three numbers"""
        pipe = self.build()
        self.open()
        for index, name in list(enumerate(self.MODES))[1:]:
            fc.put("comboBoxMode", index)
            self.assertEqual(pipe.Mode, name)
            self.assertEqual(pipe.ProfileControl, "Advanced")
            self.assertEqual(fc.widget("comboBoxProfileControl").currentText(), "Advanced")
        fc.put("comboBoxMode", "Auxiliary")
        state = pipe.AuxiliaryCurvilinear
        fc.put("curvilinear", not state)
        self.assertEqual(pipe.AuxiliaryCurvilinear, not state)
        self.assertIsNone(pipe.AuxiliarySpine)
        self.arm("fieldAuxiliarySpine")
        self.pick(self.pathMore, "Edge1")
        self.assertEqual(pipe.AuxiliarySpine[0].Name, "SweepPathMore")
        self.assertEqual(entries("fieldAuxiliarySpine"), ["SweepPathMore:Edge1"])
        fc.widget("buttonProfileClear").click()
        fc.pump(0.3)
        self.assertIsNone(pipe.AuxiliarySpine)
        self.assertEqual(entries("fieldAuxiliarySpine"), [])
        fc.put("comboBoxMode", "Binormal")
        fc.put("doubleSpinBoxX", 1.0)
        fc.put("doubleSpinBoxY", 2.0)
        fc.put("doubleSpinBoxZ", 3.0)
        self.assertEqual(tuple(pipe.Binormal), (1.0, 2.0, 3.0))
        fc.put("comboBoxMode", "Standard")
        self.assertEqual(pipe.Mode, "Standard")
        self.assertEqual(problems(), [])
        fc.cancel()
        self.assertEqual(pipe.ProfileControl, "None")
        self.assertEqual(tuple(pipe.Binormal), (0.0, 0.0, 0.0))

    def testThePickListsShowAndTakeTheModel(self):
        """The profile's and the path's lists name the sketches; "More path edges" takes the
        second line (the bar is 30 long: 480); Multisection's list takes the small square at the
        end (with the first path alone: the frustum 186.667)"""
        pipe = self.build()
        self.open()
        self.assertEqual(entries("fieldProfile"), ["SweepProfile"])
        self.assertEqual(entries("fieldSpine"), ["SweepPath (whole)"])
        self.assertEqual(entries("fieldSpineMore"), [])
        self.arm("fieldSpineMore")
        self.pick(self.pathMore, "Edge1")
        self.assertEqual([o.Name for o, _s in pipe.SpineMore], ["SweepPathMore"])
        self.assertEqual(len(entries("fieldSpineMore")), 1)
        self.volume(16 * 30)
        self.assertEqual(problems(), [])
        fc.cancel()
        self.assertEqual(pipe.SpineMore, [])
        self.open()
        fc.put("comboBoxScaling", "Multisection")
        self.assertEqual(pipe.Transformation, "Multisection")
        self.arm("fieldSections")
        self.pick(self.section)
        self.assertEqual([o.Name for o, _s in pipe.Sections], ["SweepSection"])
        self.assertEqual(entries("fieldSections"), ["1. SweepSection"])
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.volume(20 / 3 * (16 + 4 + 8))

    def testTheCuttingTwinSharesTheFormAndItsLocks(self):
        """A subtractive sweep has the same form (its result strip on Remove); Lock faces takes
        a face of the base and Lock direction its top edge along Y; OK without the locks leaves
        2000 - 320 = 1680"""
        cut = self.build(cutting=True)
        self.volume(2000 - 320)
        self.open()
        self.assertEqual(problems(), [])
        self.assertTheStripIsTheResultBox()
        self.assertEqual(fc.widget("resultCombo").currentText(), "Remove")
        fc.put("comboBoxProfileControl", "Lock faces")
        self.arm("fieldLockFaces")
        side = face(self.base, 5, 0, 10)
        self.pick(self.base, side)
        self.assertEqual([(o.Name, tuple(s)) for o, s in cut.LockFaces], [("Base", (side,))])
        self.assertEqual(entries("fieldLockFaces"), [side])
        self.assertEqual(problems(), [])
        fc.put("comboBoxProfileControl", "Lock direction")
        self.arm("fieldLockDirection")
        top = edge(self.base, 5, 0, 20)
        self.pick(self.base, top)
        self.assertEqual((cut.LockDirection[0].Name, list(cut.LockDirection[1])), ("Base", [top]))
        self.assertEqual(entries("fieldLockDirection"), ["Base:" + top])
        self.assertEqual(problems(), [])
        fc.cancel()
        self.assertEqual(cut.ProfileControl, "None")
        self.assertEqual(cut.LockFaces, [])
        self.assertIsNone(cut.LockDirection)
        self.open()
        self.assertTrue(fc.accept())
        self.volume(2000 - 320)

    # -- (d) the form writes nothing -------------------------------------------------------------
    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; so does ticking and
        unticking the Twist and Scale gates and the two path boxes on the way"""
        self.build()
        boxes = ("checkBoxTwist", "checkBoxScale", "checkBoxExtendToFullPath", "checkBoxOppositeDirection")
        self.assertTheFormWritesNothingOfItsOwn(boxes)
        self.volume(320)

    # -- (e) cancel restores ---------------------------------------------------------------------
    def testCancelRestoresEveryProperty(self):
        """Fields of all three boxes changed, then Cancel: no property of the sweep, its
        sketches or the part differs, and the form is released"""
        from chshell import forms

        self.build()
        before = self.snapshot()
        self.open()
        self.assertEqual(len(forms._live), 1)
        fc.put("strip_comboBoxBodyType", "Thin")
        fc.put("quantitySpinBoxThickness", 0.5)
        self.flip("checkBoxFlipWall")
        fc.put("checkBoxMidplane", True)
        fc.put("strip_comboBoxBodyType", "Solid")
        self.flip("checkBoxOppositeDirection")
        fc.put("checkBoxTwist", True)
        fc.put("comboBoxTwistType", "Pitch")
        fc.put("quantitySpinBoxTwistPitch", 40.0)
        fc.put("checkBoxTwistCCW", True)
        fc.put("checkBoxScale", True)
        fc.put("doubleSpinBoxScaleFactor", 2.0)
        fc.put("comboBoxTransition", "Round corner")
        fc.put("comboBoxMode", "Binormal")
        fc.put("doubleSpinBoxZ", 3.0)
        fc.put("comboBoxScaling", "Multisection")
        self.arm("fieldSections")
        self.pick(self.section)
        self.assertNotEqual(fc.differences(before, self.snapshot()), [])
        fc.cancel()
        self.assertEqual(fc.differences(before, self.snapshot()), [])
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())

    # -- the order, and the fold ------------------------------------------------------------------
    def testTheRowsReadTopToBottom(self):
        """Folded: the profile, the path with its arrow, the path's other edges, Extend, the
        profile control, the two gates, then More and the preview's opacity; thin adds the wall's
        rows between the profile and the path, and Trim ends after Scale"""
        self.build()
        self.atRest()
        form = self.open(unfold=False)
        self.assertFalse(form.more_open())
        self.assertEqual(self.mainRows(), self.ORDER)
        self.assertEqual(fc.labels(), self.LABELS)  # what each row reads on its left
        fc.put("strip_comboBoxBodyType", "Thin")
        self.assertEqual(self.mainRows(), self.THIN)
        labels = fc.labels()
        self.assertEqual(labels.get("quantitySpinBoxThickness"), "Thickness")
        self.assertEqual(labels.get("quantitySpinBoxThickness2"), "Second thickness")
        fc.cancel()

    def testAnOptionInUseUnderMoreOpensIt(self):
        """A sweep as the command makes it opens folded (its transition is the property's own
        "Right corner"); a transition changed, an orientation mode set by hand (the profile
        control reads "Advanced") or sections to sweep through: More opens with the dialog"""
        self.build()
        self.assertEqual(self.made.Transition, "Right corner")
        self.assertFalse(self.opensFolded("a new sweep"))
        self.made.Transition = "Transformed"
        self.doc.recompute()
        self.assertTrue(self.opensFolded("transition"))
        pipe = self.again()
        pipe.Mode = "Frenet"
        self.doc.recompute()
        self.assertEqual(pipe.ProfileControl, "Advanced")
        self.assertTrue(self.opensFolded("orientation mode"))
        pipe = self.again()
        pipe.ProfileControl = "Keep orientation"
        self.doc.recompute()
        self.assertFalse(self.opensFolded("a profile control that decides the mode"))
        pipe = self.again()
        pipe.Transformation = "Multisection"
        pipe.Sections = [self.section]
        self.doc.recompute()
        self.assertTrue(self.opensFolded("sections"))

    # -- the creation dialog ---------------------------------------------------------------------
    def testTheFormAttachesToANewSweep(self):
        """The profile selected, then Sweep: the creation dialog has the form, whole, with the
        path's list waiting for its pick; the line picked and OK: the bar, 320"""
        self.build(feature=False)
        pipe = self.create(self.profile)
        self.assertIs(pipe.Profile[0], self.profile)
        self.assertIsNone(pipe.Spine)
        self.assertEqual(entries("fieldProfile"), ["SweepProfile"])
        field = fc.widget("fieldSpine")
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed"))), "the path's list is not armed")
        self.pick(self.path, "Edge1")
        self.assertEqual((pipe.Spine[0].Name, list(pipe.Spine[1])), ("SweepPath", ["Edge1"]))
        self.assertEqual(entries("fieldSpine"), ["SweepPath:Edge1"])
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.volume(320)


class TestCardFormLoftGui(FormCase):
    KEY = "PartDesignGui__TaskLoftParameters"
    COMMAND = "PartDesign_AdditiveLoft"
    KIND = "Loft"
    LABELS = {"comboStartCondition": "Start condition", "comboEndCondition": "End condition", "opacitySlider": "Preview"}
    ORDER = [
        ("fieldProfile",),
        ("fieldSections",),
        ("comboStartCondition",),
        ("comboEndCondition",),
        ("checkBoxClosed",),
        ("opacitySlider",),
    ]

    def model(self):
        if self.cutting:
            self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (-15, -15, 15, 15)), 30)
        self.bottom = sketch(self.body, "Bottom", xyPlane(self.body), (-10, -10, 10, 10))
        self.top = sketch(self.body, "Top", xyPlane(self.body), (-5, -5, 5, 5), z=30)
        self.extra = sketch(self.body, "Extra", xyPlane(self.body), (-5, -5, 5, 5), z=60)

    def feature(self, kind):
        loft = self.body.newObject("PartDesign::" + kind, "Loft")
        loft.Profile = self.bottom
        loft.Sections = [self.top]
        return loft

    # -- (a) whole in every mode -----------------------------------------------------------------
    def testTheFormIsWholeInEveryMode(self):
        """No control is lost or unplaced: each start and end condition, Closed, Ruled, and the
        Connections group while it waits for a vertex and shows its hint"""
        self.build()
        form = self.open()
        self.assertEqual(problems(), [])
        self.assertEqual((form.unplaced, form.missing, form.faults), ([], [], []))
        for start in range(fc.widget("comboStartCondition").count()):
            fc.put("comboStartCondition", start)
            for end in range(fc.widget("comboEndCondition").count()):
                fc.put("comboEndCondition", end)
                self.assertEqual(problems(), [], "conditions %d, %d" % (start, end))
        for box in ("checkBoxClosed", "checkBoxRuled"):
            fc.put(box, True)
            self.assertEqual(problems(), [], box)
            fc.put(box, False)
        fc.put("buttonAddConnection", True)
        self.pick(self.bottom, vertex(self.bottom, 10, 10, 0))
        self.assertTrue(shown("labelConnectionHint"), "the hint for the second vertex does not show")
        self.assertEqual(problems(), [], "a connection half picked")
        fc.put("buttonAddConnection", False)
        self.fold(form)
        self.assertEqual(problems(), [], "folded")
        self.assertEqual((form.unplaced, form.missing, form.faults), ([], [], []))
        fc.cancel()

    # -- (b) rows follow the mode ----------------------------------------------------------------
    def testAMagnitudeShowsWithItsCondition(self):
        """Each end's magnitude shows while its condition is set; Connections, Ruled and
        Recompute on change are under More"""
        loft = self.build()
        form = self.open(unfold=False)
        self.fold(form)
        for name in ("fieldProfile", "fieldSections", "comboStartCondition", "comboEndCondition", "checkBoxClosed"):
            self.assertTrue(shown(name), name)
        for name in ("spinStartMagnitude", "spinEndMagnitude", "groupConnections", "checkBoxRuled"):
            self.assertFalse(shown(name), name)
        fc.put("comboStartCondition", "Normal to profile")
        self.assertEqual(loft.StartCondition, "Normal to profile")
        self.assertTrue(shown("spinStartMagnitude"))
        self.assertFalse(shown("spinEndMagnitude"))
        fc.put("comboEndCondition", "Normal to profile")
        self.assertEqual(loft.EndCondition, "Normal to profile")
        self.assertTrue(shown("spinEndMagnitude"))
        fc.put("comboStartCondition", "None")
        self.assertEqual(loft.StartCondition, "None")
        self.assertFalse(shown("spinStartMagnitude"))
        self.assertTrue(shown("spinEndMagnitude"))
        self.unfold(form)
        for name in ("listConnections", "buttonAddConnection", "buttonRemoveConnection", "checkBoxRuled"):
            self.assertTrue(shown(name), name)
        self.assertTrue(shown("checkBoxUpdateView"))
        fc.cancel()
        self.assertEqual(loft.EndCondition, "None")

    # -- (c) each field drives its property -----------------------------------------------------
    def testEachFieldDrivesItsProperty(self):
        """The two conditions and their magnitudes, Closed and Ruled: the property follows; OK
        with the conditions back to None leaves the frustum, 7000"""
        loft = self.build()
        self.open()
        fc.put("comboStartCondition", "Normal to profile")
        self.assertEqual(loft.StartCondition, "Normal to profile")
        fc.put("spinStartMagnitude", 2.0)
        self.assertAlmostEqual(loft.StartMagnitude, 2.0)
        fc.put("comboEndCondition", "Normal to profile")
        self.assertEqual(loft.EndCondition, "Normal to profile")
        fc.put("spinEndMagnitude", 0.5)
        self.assertAlmostEqual(loft.EndMagnitude, 0.5)
        self.doc.recompute()
        # the sides leave the bottom square straight up: more than the frustum
        self.assertGreater(loft.Shape.Volume, 7000 + 100)
        fc.put("comboStartCondition", "None")
        fc.put("comboEndCondition", "None")
        self.assertEqual((loft.StartCondition, loft.EndCondition), ("None", "None"))
        self.assertFalse(loft.Closed)
        fc.put("checkBoxClosed", True)
        self.assertTrue(loft.Closed)
        fc.put("checkBoxClosed", False)
        self.assertFalse(loft.Closed)
        self.assertFalse(loft.Ruled)
        fc.put("checkBoxRuled", True)
        self.assertTrue(loft.Ruled)
        self.assertTrue(fc.accept())
        self.assertTrue(loft.Ruled)
        self.assertAlmostEqual(loft.StartMagnitude, 2.0)
        self.volume(7000)

    def testTheSectionsListTakesASection(self):
        """The lists name the sketches; the sections' list armed takes the square at z 60: ruled,
        the frustum and a 10 x 10 x 30 prism, 10000"""
        loft = self.build()
        self.open()
        self.assertEqual(entries("fieldProfile"), ["Bottom"])
        self.assertEqual(entries("fieldSections"), ["1. Top"])
        self.arm("fieldSections")
        self.pick(self.extra)
        self.assertEqual([o.Name for o, _s in loft.Sections], ["Top", "Extra"])
        self.assertEqual(entries("fieldSections"), ["1. Top", "2. Extra"])
        fc.put("checkBoxRuled", True)
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.volume(7000 + 3000)

    def testTheConnectionsGroupWorksInTheForm(self):
        """Add connection, the corner (10, 10) of Bottom, then (-5, 5) of Top: the pair is in the
        list and the loft turns a quarter turn (5000); Remove takes it out again (7000)"""
        loft = self.build()
        self.open()
        listing = fc.widget("listConnections")
        self.assertEqual(listing.count(), 0)
        fc.put("buttonAddConnection", True)
        low, high = vertex(self.bottom, 10, 10, 0), vertex(self.top, -5, 5, 30)
        self.pick(self.bottom, low)
        self.assertTrue(shown("labelConnectionHint"))
        self.pick(self.top, high)
        self.assertFalse(fc.get("buttonAddConnection"), "the button stays down after a pair")
        self.assertEqual([(o.Name, tuple(s)) for o, s in loft.Connections], [("Bottom", (low,)), ("Top", (high,))])
        self.assertEqual(listing.count(), 1)
        self.assertEqual(problems(), [])
        self.volume(5000)
        listing.setCurrentRow(0)
        fc.widget("buttonRemoveConnection").click()
        fc.pump(0.3)
        self.assertEqual(loft.Connections, [])
        self.assertEqual(listing.count(), 0)
        self.volume(7000)
        fc.cancel()

    def testTheCuttingTwinSharesTheForm(self):
        """A subtractive loft has the same form, whole, its result strip on Remove; OK leaves
        27000 - 7000 = 20000"""
        self.build(cutting=True)
        self.volume(27000 - 7000)
        self.open()
        self.assertEqual(problems(), [])
        self.assertTheStripIsTheResultBox()
        self.assertEqual(fc.widget("resultCombo").currentText(), "Remove")
        self.assertTrue(fc.accept())
        self.volume(27000 - 7000)

    # -- (d) the form writes nothing -------------------------------------------------------------
    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form (it hides the sections); so
        does ticking and unticking Closed, Ruled and Recompute on change on the way"""
        self.build()
        self.assertTheFormWritesNothingOfItsOwn(("checkBoxClosed", "checkBoxRuled", "checkBoxUpdateView"))
        self.volume(7000)

    # -- (e) cancel restores ---------------------------------------------------------------------
    def testCancelRestoresEveryProperty(self):
        """Every field changed, a section and a connection added, then Cancel: no property of
        the loft, its sketches or the part differs, and the form is released"""
        from chshell import forms

        self.build()
        before = self.snapshot()
        self.open()
        self.assertEqual(len(forms._live), 1)
        fc.put("comboStartCondition", "Normal to profile")
        fc.put("spinStartMagnitude", 2.0)
        fc.put("comboEndCondition", "Normal to profile")
        fc.put("spinEndMagnitude", 0.5)
        fc.put("checkBoxRuled", True)
        fc.put("buttonAddConnection", True)
        self.pick(self.bottom, vertex(self.bottom, 10, 10, 0))
        self.pick(self.top, vertex(self.top, -5, 5, 30))
        self.arm("fieldSections")
        self.pick(self.extra)
        self.assertNotEqual(fc.differences(before, self.snapshot()), [])
        fc.cancel()
        self.assertEqual(fc.differences(before, self.snapshot()), [])
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())

    # -- the creation dialog ---------------------------------------------------------------------
    def testTheRowsReadTopToBottom(self):
        """Folded: the profile, the sections, the two conditions, Closed, then More and the
        preview's opacity; a condition set shows its magnitude under it"""
        self.build()
        self.atRest()
        form = self.open(unfold=False)
        self.assertFalse(form.more_open())
        self.assertEqual(self.mainRows(), self.ORDER)
        self.assertEqual(fc.labels(), self.LABELS)  # what each row reads on its left
        fc.put("comboStartCondition", 1)
        rows = self.mainRows()
        self.assertEqual(rows[rows.index(("comboStartCondition",)) + 1], ("spinStartMagnitude",))
        self.assertEqual(fc.labels().get("spinStartMagnitude"), "Magnitude")
        fc.cancel()

    def testAnOptionInUseUnderMoreOpensIt(self):
        """A plain loft opens folded; a ruled one, or one with a connection between two of its
        vertices (the quarter turn, 5000), opens with More open"""
        loft = self.build()
        self.assertFalse(self.opensFolded("a new loft"))
        loft.Ruled = True
        self.doc.recompute()
        self.assertTrue(self.opensFolded("ruled"))
        loft = self.again()
        loft.Connections = [
            (self.bottom, (vertex(self.bottom, 10, 10, 0),)),
            (self.top, (vertex(self.top, -5, 5, 30),)),
        ]
        self.doc.recompute()
        self.volume(5000)
        self.assertTrue(self.opensFolded("a connection"))

    def testTheFormAttachesToANewLoft(self):
        """The first profile selected, then Loft: the creation dialog has the form, whole, with
        the sections' list waiting for its pick; the top square picked and OK: 7000"""
        self.build(feature=False)
        loft = self.create(self.bottom)
        self.assertIs(loft.Profile[0], self.bottom)
        self.assertEqual(loft.Sections, [])
        self.assertEqual(entries("fieldProfile"), ["Bottom"])
        field = fc.widget("fieldSections")
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed"))), "the sections' list is not armed")
        self.pick(self.top)
        self.assertEqual([o.Name for o, _s in loft.Sections], ["Top"])
        self.assertEqual(entries("fieldSections"), ["1. Top"])
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.volume(7000)


class TestCardFormHelixGui(FormCase):
    KEY = "PartDesignGui__TaskHelixParameters"
    COMMAND = "PartDesign_AdditiveHelix"
    KIND = "Helix"
    LABELS = {
        "axis": "Axis",
        "inputMode": "Mode",
        "pitch": "Pitch",
        "height": "Height",
        "coneAngle": "Cone angle",
        "opacitySlider": "Preview",
    }
    ORDER = [
        ("fieldProfile",),
        ("axis", "checkBoxReversed"),
        ("inputMode",),
        ("pitch",),
        ("height",),
        ("coneAngle",),
        ("checkBoxLeftHanded",),
        ("opacitySlider",),
    ]
    TURN = 40 * math.pi  # one turn about the sketch's vertical axis
    MODES = ["pitch-height-angle", "pitch-turns-angle", "height-turns-angle", "height-turns-growth"]
    # the three values each mode shows, of pitch, height, turns, coneAngle, growth
    SHOWS = [
        ("pitch", "height", "coneAngle"),
        ("pitch", "turns", "coneAngle"),
        ("height", "turns", "coneAngle"),
        ("height", "turns", "growth"),
    ]

    def model(self):
        if self.cutting:
            self.base = pad(self.body, "Base", sketch(self.body, "BaseSk", xyPlane(self.body), (-10, -10, 10, 10)), 12)
        self.ring = sketch(self.body, "Ring", plane(self.body, "XZ_Plane"), (4, 0, 6, 2))
        self.axisLine = line(self.body, "AxisLine", (3, 0), (3, 10))

    def feature(self, kind):
        helix = self.body.newObject("PartDesign::" + kind, "Helix")
        helix.Profile = self.ring
        helix.ReferenceAxis = (self.ring, ["V_Axis"])
        helix.Pitch = 5
        helix.Height = 10
        helix.HasBeenEdited = True  # an unedited helix gets the dialog's proposed pitch and height
        return helix

    def turns(self, count):
        """The part is `count` turns of the ring about the sketch's vertical axis."""
        self.doc.recompute()
        self.assertTrue(self.made.isValid(), self.made.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume / (count * self.TURN), 1, delta=1e-4)

    # -- (a) whole in every mode -----------------------------------------------------------------
    def testTheFormIsWholeInEveryMode(self):
        """No control is lost or unplaced: every mode, every axis (the last entry shows the
        picked axis' list), and with the dialog's warning showing"""
        self.build()
        form = self.open()
        self.assertEqual(problems(), [])
        self.assertEqual((form.unplaced, form.missing, form.faults), ([], [], []))
        self.assertEqual(fc.widget("inputMode").count(), len(self.MODES))
        for index, name in enumerate(self.MODES):
            fc.put("inputMode", index)
            self.assertEqual(problems(), [], name)
        fc.put("inputMode", 0)
        axis = fc.widget("axis")
        for index in range(axis.count()):
            fc.put("axis", index)
            self.assertEqual(problems(), [], "axis " + axis.itemText(index))
        self.assertTrue(shown("fieldReferenceAxis"), "the last entry does not show the picked axis' list")
        fc.put("axis", "Vertical sketch axis")
        self.assertFalse(shown("fieldReferenceAxis"))
        fc.put("pitch", 1.0)  # under the ring's height: the turns run into each other
        self.assertTrue(fc.widget("labelMessage").text().startswith("Warning"), fc.widget("labelMessage").text())
        self.assertTrue(shown("labelMessage"), "the dialog's warning does not show")
        self.assertEqual(problems(), [], "with a warning")
        self.fold(form)
        self.assertEqual(problems(), [], "folded")
        self.assertEqual((form.unplaced, form.missing, form.faults), ([], [], []))
        fc.cancel()

    # -- (b) rows follow the mode ----------------------------------------------------------------
    def testRowsFollowTheMode(self):
        """Each mode shows its three values of the five, and sets the property"""
        helix = self.build()
        self.open()
        for index, name in enumerate(self.MODES):
            fc.put("inputMode", index)
            self.assertEqual(helix.Mode, name)
            for value in ("pitch", "height", "turns", "coneAngle", "growth"):
                self.assertEqual(shown(value), value in self.SHOWS[index], "%s (%s)" % (value, name))
        for name in ("fieldProfile", "axis", "flip_checkBoxReversed", "checkBoxLeftHanded"):
            self.assertTrue(shown(name), name)
        self.assertFalse(shown("checkBoxOutside"), "the box the dialog hides on every helix shows")
        fc.cancel()
        self.assertEqual(helix.Mode, self.MODES[0])

    # -- (c) each field drives its property -----------------------------------------------------
    def testTheValuesDriveTheirProperties(self):
        """Pitch 4 at height 10 is 2.5 turns (100 pi); height 12 is 3 turns (120 pi); 2 turns
        by number; the cone angle and the growth; Left handed and the arrow (Reversed) leave
        the volume"""
        helix = self.build()
        self.open()
        self.turns(2)
        fc.put("pitch", 4.0)
        self.assertAlmostEqual(helix.Pitch.Value, 4.0)
        self.assertAlmostEqual(helix.Turns, 2.5)
        self.turns(2.5)
        fc.put("height", 12.0)
        self.assertAlmostEqual(helix.Height.Value, 12.0)
        self.assertAlmostEqual(helix.Turns, 3.0)
        self.turns(3)
        fc.put("inputMode", 1)
        fc.put("turns", 2.0)
        self.assertAlmostEqual(helix.Turns, 2.0)
        self.assertAlmostEqual(helix.Height.Value, 8.0)
        self.turns(2)
        fc.put("coneAngle", 10.0)
        self.assertAlmostEqual(helix.Angle.Value, 10.0)
        fc.put("coneAngle", 0.0)
        self.assertAlmostEqual(helix.Angle.Value, 0.0)
        fc.put("inputMode", 3)
        fc.put("growth", 1.0)
        self.assertAlmostEqual(helix.Growth.Value, 1.0)
        fc.put("growth", 0.0)
        self.assertAlmostEqual(helix.Growth.Value, 0.0)
        fc.put("inputMode", 0)
        self.assertFalse(helix.LeftHanded)
        fc.put("checkBoxLeftHanded", True)
        self.assertTrue(helix.LeftHanded)
        self.assertFalse(helix.Reversed)
        self.flip("checkBoxReversed")
        self.assertTrue(helix.Reversed)
        self.assertTrue(fc.accept())
        self.assertTrue(helix.LeftHanded and helix.Reversed)
        self.turns(2)
        # reversed, the helix goes down from the ring: the part lies under z 2
        self.assertLess(self.body.Shape.CenterOfMass.z, 0)

    def testTheAxisBoxDrivesTheAxis(self):
        """Each entry of the axis box sets the axis (the sketch's three, the part's three); the
        last arms the picked axis' list, which takes the line at x 3: 2 turns at radius 2,
        32 pi"""
        helix = self.build()
        self.open()
        axis = fc.widget("axis")
        self.assertEqual(axis.currentText(), "Vertical sketch axis")
        for text, sub in (("Normal sketch axis", "N_Axis"), ("Horizontal sketch axis", "H_Axis")):
            fc.put("axis", text)
            self.assertEqual((helix.ReferenceAxis[0].Name, list(helix.ReferenceAxis[1])), ("Ring", [sub]))
        for text, role in (("Base X-axis", "X_Axis"), ("Base Y-axis", "Y_Axis"), ("Base Z-axis", "Z_Axis")):
            fc.put("axis", text)
            self.assertEqual(helix.ReferenceAxis[0].Role, role)
        self.turns(2)  # the part's Z is the sketch's vertical axis
        fc.put("axis", axis.count() - 1)
        field = fc.widget("fieldReferenceAxis")
        self.assertTrue(shown("fieldReferenceAxis"))
        self.assertTrue(fc.wait_for(lambda: bool(field.property("armed"))), "the picked axis' list is not armed")
        self.pick(self.axisLine, "Edge1")
        self.assertEqual((helix.ReferenceAxis[0].Name, list(helix.ReferenceAxis[1])), ("AxisLine", ["Edge1"]))
        self.assertEqual(entries("fieldReferenceAxis"), ["AxisLine:Edge1"])
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.doc.recompute()
        self.assertTrue(helix.isValid(), helix.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume / (32 * math.pi), 1, delta=1e-4)

    def testTheProfileListShowsTheSketch(self):
        """The profile's list names the ring; the result strip is the result box"""
        self.build()
        self.open()
        self.assertEqual(entries("fieldProfile"), ["Ring (whole)"])
        self.assertTheStripIsTheResultBox()
        fc.cancel()

    def testTheCuttingTwinSharesTheForm(self):
        """A subtractive helix has the same form, whole, its result strip on Remove; OK leaves
        4800 - 80 pi"""
        cut = self.build(cutting=True)
        self.assertTrue(cut.isValid(), cut.getStatusString())
        self.assertAlmostEqual(self.body.Shape.Volume, 4800 - 2 * self.TURN, delta=0.05)
        self.open()
        self.assertEqual(problems(), [])
        self.assertTheStripIsTheResultBox()
        self.assertEqual(fc.widget("resultCombo").currentText(), "Remove")
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(self.body.Shape.Volume, 4800 - 2 * self.TURN, delta=0.05)

    # -- (d) the form writes nothing -------------------------------------------------------------
    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; so does ticking and
        unticking Left handed, Reversed (the arrow's box) and Recompute on change on the way"""
        self.build()
        self.assertTheFormWritesNothingOfItsOwn(("checkBoxLeftHanded", "checkBoxReversed", "checkBoxUpdateView"))
        self.turns(2)

    # -- (e) cancel restores ---------------------------------------------------------------------
    def testCancelRestoresEveryProperty(self):
        """Every field changed, then Cancel: no property of the helix, its sketch or the part
        differs, and the form is released"""
        from chshell import forms

        self.build()
        before = self.snapshot()
        self.open()
        self.assertEqual(len(forms._live), 1)
        fc.put("axis", "Base Z-axis")
        fc.put("pitch", 4.0)
        fc.put("height", 12.0)
        fc.put("coneAngle", 10.0)
        fc.put("inputMode", 3)
        fc.put("turns", 1.5)
        fc.put("growth", 1.0)
        fc.put("checkBoxLeftHanded", True)
        self.flip("checkBoxReversed")
        self.assertNotEqual(fc.differences(before, self.snapshot()), [])
        fc.cancel()
        self.assertEqual(fc.differences(before, self.snapshot()), [])
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())

    # -- the creation dialog ---------------------------------------------------------------------
    def testTheRowsReadTopToBottom(self):
        """Folded: the profile, the axis with its arrow, the mode, the mode's three values,
        Left handed, then More and the preview's opacity (the message line shows only with a
        message)"""
        self.build()
        self.atRest()
        form = self.open(unfold=False)
        self.assertFalse(form.more_open())
        self.assertEqual(self.mainRows(), self.ORDER)
        self.assertEqual(fc.labels(), self.LABELS)  # what each row reads on its left
        fc.cancel()

    def testTheFormAttachesToANewHelix(self):
        """The ring selected, then Helix: the creation dialog has the form, whole, on the
        sketch's vertical axis with a pitch and a height the dialog proposes; pitch 5 and height
        10 typed and OK: 2 turns, 80 pi"""
        self.build(feature=False)
        helix = self.create(self.ring)
        self.assertIs(helix.Profile[0], self.ring)
        self.assertEqual(entries("fieldProfile"), ["Ring (whole)"])
        self.assertEqual(fc.widget("axis").currentText(), "Vertical sketch axis")
        self.assertEqual(list(helix.ReferenceAxis[1]), ["V_Axis"])
        for name in ("pitch", "height", "coneAngle"):
            self.assertTrue(shown(name), name)
        fc.put("pitch", 5.0)
        fc.put("height", 10.0)
        self.assertEqual(problems(), [])
        self.assertTrue(fc.accept())
        self.assertAlmostEqual(helix.Pitch.Value, 5.0)
        self.turns(2)


if __name__ == "__main__":
    unittest.main()
