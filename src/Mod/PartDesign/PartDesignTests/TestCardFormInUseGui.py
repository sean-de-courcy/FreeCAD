# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, review finding I4)

"""Features that already use their options, in the card's forms (chshell/forms.py and
chshell/formspecs): a form opened on such a feature writes nothing the user did not touch.

The other tests of the forms open a feature at its default values. Here every feature is set, by
its properties, to use the options its dialog offers, and for each one:

1. open, OK without a touch: nothing is written;
2. each option the form offers (a gate, a check box, a direction arrow, a radio button), alone,
   clicked twice (tick and untick, or untick and tick one that opened ticked), OK: nothing is
   written;
3. each option clicked once, OK: only the properties that option owns are written (OWNS);
4. "More" clicked twice (open and fold, or fold and open one that opened open), OK: nothing is
   written.

"Nothing is written" compares a dump of the document: every property of every object as text
(`formcheck.snapshot`: shapes and materials left out) but `Label2` and `Visibility`, whether each
object is valid (or its error), and every solid's volume. The options are found on the open form itself (what it
shows and a user can click), not from a list: an option this file has no entry for in OWNS fails
the test, so a new one is not passed over. A failure's message ends with what the same steps
change on the dialog without its form (`formcheck.without_forms`), which tells a defect of the
form from one of the dialog's own code.

Designed model. One Body per feature, each 60 apart along X (the sketches are attached to the
Body's own planes and moved by their attachment offset; the coordinates below are the sketch's
own). "The block" is a 20 x 20 square centred on the sketch's origin, padded 10: 4000. As the
commands leave them, the profiles are hidden and an Extrude's direction is its sketch's normal
(`ReferenceAxis`: the dialog writes it on OK, with or without its form).

- PadSymmetricDraft: the square, Symmetric 16, draft 3 degrees (a draft widens away from the
  profile). Each half is a frustum 8 high from 20 x 20 to a square of side s = 20 + 16 tan(3):
  2 x 8 / 3 x (400 + s^2 + 20 s).
- PadStartOffset: the square, 8 from a start offset of 2: 3200.
- PadTwoSides: the square, Two sides 7 and 4, the second end with a draft of 2 degrees: 2800 and
  a frustum 4 high from 20 x 20 to a square of side 20 + 8 tan(2).
- PadDirection: the square, 10 (measured along the sketch's normal) along the custom direction
  (0.3, 0, 1): a sheared block, 4000.
- PocketSymmetricDraft: the block, pocketed by an 8 x 8 square on its top, Symmetric 6 with a
  draft of 2 degrees. 3 of the 6 are in the block: a frustum 3 high from 8 x 8 to a square of
  side 8 + 6 tan(2) is taken away.
- RevolveSymmetric: on the XZ plane, x 4..9, z 0..8 turned about the sketch's vertical axis,
  Symmetric 120 degrees: pi (81 - 16) 8 / 3.
- RevolveFull: the same profile, a full turn: pi (81 - 16) 8.
- GrooveTwoSides: the block, grooved by x 5..8, z 6..10 on the XZ plane about the sketch's
  vertical axis, Two sides 60 and 40 degrees: 4000 - pi (64 - 25) 4 x 100 / 360.
- Fillet: the block, two opposite vertical edges rounded 2.5, tangent propagation off:
  4000 - 2 (2.5^2 - pi 2.5^2 / 4) 10.
- Chamfer: the block, one vertical edge, two distances 1.5 and 3, flipped: 4000 - 1.5 x 3 / 2 x 10.
- Draft: the block, its front (y = -10) drafted 5 degrees about the bottom, reversed: a wedge of
  10 x 10 tan(5) / 2 x 20 = 1000 tan(5) more.
- Thickness: the block shelled 1.5 inwards with the top removed, mode Pipe, join Intersection:
  4000 - 17 x 17 x 8.5.
- HoleCounterbore: the block, a hole at the middle of its top: diameter 6, 6 deep, a counterbore
  10 wide and 2 deep, a 90 degree tip (a cone as high as the hole's radius, below the depth):
  4000 - pi (25 x 2 + 9 x 4 + 9). (With the tip counted in the depth, 1 of drilled length is
  left between the counterbore and the tip; with none left the Hole fails, by design.)
- LinearPattern: a 40 x 20 base padded 10 (8000) and a 4 x 4 boss at x -18..-14, y -8..-4 padded
  15 (80 above the base); 3 along the sketch's horizontal axis 10 apart, 2 along its vertical
  axis 8 apart: 8000 + 6 x 80.
- PolarPattern: a 40 x 40 base padded 10 (16000) and a 4 x 4 boss at x 12..16, y -2..2 padded 15;
  4 around the sketch's normal axis in a full turn, the third one skipped: 16000 + 3 x 80.
- Loft: a 20 x 20 square on the XY plane and a 10 x 10 square 12 above it, ruled: a square
  frustum, 12 / 3 (400 + 100 + 200) = 2800. Its dialog shows the profile and the section while
  it is open (the bug check's X3, the rest of it)."""

import math
import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide6 import QtWidgets

from chshell import formcheck as fc
from chshell import util
from PartDesignTests.TestStudio import rect

V = App.Vector
PI = math.pi
BLOCK = 4000.0
SPACING = 60.0
XY, XZ = 3, 4  # the Body's origin features: its XY and XZ planes

EXTRUDE = "PartDesignGui__TaskPadPocketParameters"
REVOLVE = "PartDesignGui__TaskRevolutionParameters"
FILLET = "PartDesignGui__TaskFilletParameters"
CHAMFER = "PartDesignGui__TaskChamferParameters"
DRAFT = "PartDesignGui__TaskDraftParameters"
THICKNESS = "PartDesignGui__TaskThicknessParameters"
HOLE = "TaskHoleParameters"
PATTERN = "parametersWidgetPlaceholder"
LOFT = "PartDesignGui__TaskLoftParameters"

# the features, in the order of their Bodies, each with its form
MODEL = (
    ("PadSymmetricDraft", EXTRUDE),
    ("PadStartOffset", EXTRUDE),
    ("PadTwoSides", EXTRUDE),
    ("PadDirection", EXTRUDE),
    ("PocketSymmetricDraft", EXTRUDE),
    ("RevolveSymmetric", REVOLVE),
    ("RevolveFull", REVOLVE),
    ("GrooveTwoSides", REVOLVE),
    ("Fillet", FILLET),
    ("Chamfer", CHAMFER),
    ("Draft", DRAFT),
    ("Thickness", THICKNESS),
    ("HoleCounterbore", HOLE),
    ("LinearPattern", PATTERN),
    ("PolarPattern", PATTERN),
    ("Loft", LOFT),
)
FORM = dict(MODEL)

# What each option owns: the properties of the edited feature that one click on it, accepted, may
# write. Anything else changed anywhere in the document fails test 3. A key is the option's
# object name; `flip_<check box>` is the form's arrow for that check box; an option inside one
# of a pattern's two direction groups is written `<the group's placeholder>/<name>`.
SHOW = {
    # how the dialog shows its work: no property of the model
    "showTransparentPreviewCheckBox": set(),
    "showFinalCheckBox": set(),
    "checkBoxUpdateView": set(),
}
MERGE = {
    # the Result box of a feature that adds. Unticked on its part's first solid, the feature
    # keeps its empty scope (TaskResultParameters::onMergeWithAll)
    "mergeWithAll": {"MergeWithAll", "EmptyMergeScope"},
}
OWNS = {
    EXTRUDE: {
        "flip_checkBoxReversed": {"Reversed"},
        "checkBoxSymmetric": {"SideType"},
        "checkBoxSecondEnd": {"SideType"},
        # unticked, there is no draft on either end (TaskExtrudeParameters: the draft box)
        "checkBoxDraft": {"TaperAngle", "TaperAngle2"},
        # the check box stands for the Offset start (StartType); the offset itself stays
        "checkBoxStartingOffset": {"StartType"},
        "checkBoxAlongDirection": {"AlongSketchNormal"},
        # the form's Direction gate (Onshape's): unticked is the profile's normal
        "gate_Direction": {"ReferenceAxis", "UseCustomVector", "Direction"},
        **MERGE,
    },
    REVOLVE: {
        "flip_checkBoxReversed": {"Reversed"},
        # ticked: one side, by an angle, 360; unticked from a full turn: Onshape's Blind default
        # of 30 (TaskRevolutionParameters::onFullRevolveToggled)
        "checkBoxFullRevolve": {"SideType", "Type", "Angle"},
        "checkBoxSymmetric": {"SideType"},
        # ticked with no second angle yet: its default of 30 (onSecondEndToggled)
        "checkBoxSecondEnd": {"SideType", "Angle2"},
        **MERGE,
    },
    FILLET: {
        "checkBoxUseAllEdges": {"UseAllEdges"},
        "checkBoxTangentPropagation": {"TangentPropagation"},
    },
    CHAMFER: {
        "checkBoxUseAllEdges": {"UseAllEdges"},
        "flip_flipDirection": {"FlipDirection"},
        "checkBoxTangentPropagation": {"TangentPropagation"},
    },
    DRAFT: {
        "flip_checkReverse": {"Reversed"},
    },
    THICKNESS: {
        "flip_checkReverse": {"Reversed"},
        "checkIntersection": {"Intersection"},
    },
    HOLE: {
        "flip_Reversed": {"Reversed"},
        "DrillPointAngled": {"DrillPoint"},
        "DrillForDepth": {"DrillForDepth"},
        "Tapered": {"Tapered"},
        "HoleCutCustomValues": {"HoleCutCustomValues"},
        "ModelThread": {"ModelThread"},
        "UseCustomThreadClearance": {"UseCustomThreadClearance"},
        "UpdateView": set(),
        "directionRightHand": {"ThreadDirection"},
        "directionLeftHand": {"ThreadDirection"},
    },
    PATTERN: {
        "radioTransformBody": {"TransformMode"},
        "radioTransformToolShapes": {"TransformMode"},
        "checkCentered": {"Centered"},
        "checkBoxReapply": {"Reapply"},
        # unticked, nothing is skipped (TaskPatternParameters::addOnshapeOptions)
        "checkSkip": {"SkippedInstances"},
        "parametersWidgetPlaceholder/PushButtonReverse": {"Reversed"},
        "parametersWidgetPlaceholder2/PushButtonReverse": {"Reversed2"},
        # the second direction is in use while its count is above 1 (PatternParametersWidget);
        # Spacings2 holds one entry per gap and follows the count
        # (Part::LinearPatternExtension::updateSpacings)
        "parametersWidgetPlaceholder2/groupBox": {"Occurrences2", "Spacings2"},
        "parametersWidgetPlaceholder2/enableCheckbox": {"Occurrences2", "Spacings2"},
        "parametersWidgetPlaceholder2/checkCentered2": {"Centered2"},
    },
    LOFT: {
        "checkBoxClosed": {"Closed"},
        "checkBoxRuled": {"Ruled"},
        **MERGE,
    },
}
for _own in OWNS.values():
    _own.update(SHOW)

# the gates and check boxes of an Extrude or a Revolve of which each feature must offer two
# (a full turn has no end and no side: its form offers Full revolve alone)
GATES = {
    "checkBoxSymmetric",
    "checkBoxDraft",
    "checkBoxSecondEnd",
    "checkBoxStartingOffset",
    "gate_Direction",
    "checkBoxFullRevolve",
}
LEAST = {"RevolveFull": 1}
# an arrow that is a plain button: the property is its state
PUSHES = ("PushButtonReverse",)
HOLDERS = ("parametersWidgetPlaceholder", "parametersWidgetPlaceholder2")
# a control that hides itself when clicked and shows another in its place: the way back
TWINS = {"groupBox": "enableCheckbox", "enableCheckbox": "groupBox"}
LEFT_OUT = ("Label2", "Visibility")


# ------------------------------------------------------------------------------- the model
def sketch(body, name, plane, x0, *rects, z=0.0):
    s = body.newObject("Sketcher::SketchObject", name)
    s.AttachmentSupport = [(body.Origin.OriginFeatures[plane], "")]
    s.MapMode = "FlatFace"
    s.AttachmentOffset = App.Placement(V(x0, 0, z), App.Rotation())
    for r in rects:
        rect(s, *r)
    return s


def vertical(shape, x, y):
    """The name of the shape's vertical edge at (x, y)"""
    for i, edge in enumerate(shape.Edges, 1):
        a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
        if all(abs(p.x - x) < 1e-6 and abs(p.y - y) < 1e-6 for p in (a, b)) and abs(a.z - b.z) > 1e-6:
            return "Edge%d" % i
    raise AssertionError("no vertical edge at (%g, %g)" % (x, y))


def facing(shape, normal):
    """The name of the shape's planar face whose outward normal is `normal`"""
    for i, face in enumerate(shape.Faces, 1):
        if face.Surface.__class__.__name__ == "Plane" and face.normalAt(0, 0).isEqual(V(*normal), 1e-9):
            return "Face%d" % i
    raise AssertionError("no face facing %r" % (normal,))


def frustum(height, side0, side1):
    """A square frustum's volume"""
    return height / 3.0 * (side0**2 + side1**2 + side0 * side1)


def tan(degrees):
    return math.tan(math.radians(degrees))


class Model:
    """The designed document: `Model(doc).build(names)` makes the Bodies of those features."""

    def __init__(self, doc):
        self.doc = doc
        self.volumes = {}  # feature name: its Body's volume, where it has a simple closed form

    def build(self, names):
        for index, (name, _key) in enumerate(MODEL):
            if name in names:
                body = self.doc.addObject("PartDesign::Body", name + "Body")
                feature = getattr(self, name)(body, name, SPACING * index)
                if body.Tip != feature:
                    body.Tip = feature  # (a feature made by code is not always at its part's end)
        self.doc.recompute()
        for obj in self.doc.Objects:  # as the commands leave them: the profiles hidden
            if obj.isDerivedFrom("Sketcher::SketchObject"):
                obj.Visibility = False
        self.doc.recompute()

    # -- what the Bodies share
    def square(self, body, name, x0):
        return sketch(body, name, XY, x0, (-10, -10, 10, 10))

    def extrude(self, body, name, profile, length, kind="Pad"):
        f = body.newObject("PartDesign::" + kind, name)
        f.Profile = profile
        f.Length = length
        # as the dialog leaves an Extrude: along its sketch's normal
        f.ReferenceAxis = (profile, ["N_Axis"])
        return f

    def block(self, body, name, x0, wide=20, deep=20):
        profile = sketch(body, name + "BaseSk", XY, x0, (-wide / 2, -deep / 2, wide / 2, deep / 2))
        base = self.extrude(body, name + "Base", profile, 10)
        self.doc.recompute()
        return base

    # -- Extrude
    def PadSymmetricDraft(self, body, name, x0):
        f = self.extrude(body, name, self.square(body, name + "Sk", x0), 16)
        f.SideType = "Symmetric"
        f.TaperAngle = 3
        self.volumes[name] = 2 * frustum(8, 20, 20 + 16 * tan(3))
        return f

    def PadStartOffset(self, body, name, x0):
        f = self.extrude(body, name, self.square(body, name + "Sk", x0), 8)
        f.StartType = "Offset"
        f.StartOffset = 2
        self.volumes[name] = 3200.0
        return f

    def PadTwoSides(self, body, name, x0):
        f = self.extrude(body, name, self.square(body, name + "Sk", x0), 7)
        f.SideType = "Two sides"
        f.Length2 = 4
        f.TaperAngle2 = 2
        self.volumes[name] = 2800 + frustum(4, 20, 20 + 8 * tan(2))
        return f

    def PadDirection(self, body, name, x0):
        f = self.extrude(body, name, self.square(body, name + "Sk", x0), 10)
        f.UseCustomVector = True
        f.Direction = V(0.3, 0, 1)
        self.volumes[name] = 4000.0
        return f

    def PocketSymmetricDraft(self, body, name, x0):
        self.block(body, name, x0)
        profile = sketch(body, name + "Sk", XY, x0, (-4, -4, 4, 4), z=10)
        f = self.extrude(body, name, profile, 6, "Pocket")
        f.SideType = "Symmetric"
        f.TaperAngle = 2
        self.volumes[name] = BLOCK - frustum(3, 8, 8 + 6 * tan(2))
        return f

    # -- Revolve
    def revolve(self, body, name, x0, box, kind="Revolution"):
        profile = sketch(body, name + "Sk", XZ, x0, box)  # (before its feature, as a user's)
        f = body.newObject("PartDesign::" + kind, name)
        f.Profile = profile
        f.ReferenceAxis = (profile, ["V_Axis"])
        return f

    def RevolveSymmetric(self, body, name, x0):
        f = self.revolve(body, name, x0, (4, 0, 9, 8))
        f.SideType = "Symmetric"
        f.Angle = 120
        self.volumes[name] = PI * (81 - 16) * 8 / 3
        return f

    def RevolveFull(self, body, name, x0):
        f = self.revolve(body, name, x0, (4, 0, 9, 8))
        f.Angle = 360
        self.volumes[name] = PI * (81 - 16) * 8
        return f

    def GrooveTwoSides(self, body, name, x0):
        self.block(body, name, x0)
        f = self.revolve(body, name, x0, (5, 6, 8, 10), "Groove")
        f.SideType = "Two sides"
        f.Angle = 60
        f.Angle2 = 40
        self.volumes[name] = BLOCK - PI * (64 - 25) * 4 * 100 / 360
        return f

    # -- the dress-ups
    def Fillet(self, body, name, x0):
        base = self.block(body, name, x0)
        f = body.newObject("PartDesign::Fillet", name)
        f.Base = (base, [vertical(base.Shape, x0 + 10, 10), vertical(base.Shape, x0 - 10, -10)])
        f.Radius = 2.5
        f.TangentPropagation = False
        self.volumes[name] = BLOCK - 2 * (2.5**2 - PI * 2.5**2 / 4) * 10
        return f

    def Chamfer(self, body, name, x0):
        base = self.block(body, name, x0)
        f = body.newObject("PartDesign::Chamfer", name)
        f.Base = (base, [vertical(base.Shape, x0 + 10, 10)])
        f.ChamferType = "Two distances"
        f.Size = 1.5
        f.Size2 = 3
        f.FlipDirection = True
        self.volumes[name] = BLOCK - 1.5 * 3 / 2 * 10
        return f

    def Draft(self, body, name, x0):
        base = self.block(body, name, x0)
        f = body.newObject("PartDesign::Draft", name)
        f.Base = (base, [facing(base.Shape, (0, -1, 0))])
        f.NeutralPlane = (base, [facing(base.Shape, (0, 0, -1))])
        f.Angle = 5
        f.Reversed = True
        self.volumes[name] = BLOCK + 1000 * tan(5)
        return f

    def Thickness(self, body, name, x0):
        base = self.block(body, name, x0)
        f = body.newObject("PartDesign::Thickness", name)
        f.Base = (base, [facing(base.Shape, (0, 0, 1))])
        f.Value = 1.5
        f.Reversed = True  # the walls inwards, as the command makes a shell
        f.Mode = "Pipe"
        f.Join = "Intersection"
        self.volumes[name] = BLOCK - 17 * 17 * 8.5
        return f

    # -- Hole
    def HoleCounterbore(self, body, name, x0):
        self.block(body, name, x0)
        profile = sketch(body, name + "Sk", XY, x0, z=10)
        profile.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), 2))
        f = body.newObject("PartDesign::Hole", name)
        f.Profile = profile
        f.ThreadType = "None"
        f.Diameter = 6
        f.DepthType = "Dimension"
        f.Depth = 6
        f.HoleCutType = "Counterbore"
        f.HoleCutDiameter = 10
        f.HoleCutDepth = 2
        f.DrillPoint = "Angled"
        f.DrillPointAngle = 90
        self.volumes[name] = BLOCK - PI * (25 * 2 + 9 * 4 + 9)
        return f

    # -- the patterns
    def boss(self, body, name, x0, box):
        profile = sketch(body, name + "BossSk", XY, x0, box)
        boss = self.extrude(body, name + "Boss", profile, 15)
        self.doc.recompute()
        return profile, boss

    def LinearPattern(self, body, name, x0):
        self.block(body, name, x0, wide=40)
        profile, boss = self.boss(body, name, x0, (-18, -8, -14, -4))
        f = body.newObject("PartDesign::LinearPattern", name)
        f.Originals = [boss]
        f.Direction = (profile, ["H_Axis"])
        f.Mode = "Spacing"
        f.Offset = 10
        f.Occurrences = 3
        f.Direction2 = (profile, ["V_Axis"])
        f.Mode2 = "Spacing"
        f.Offset2 = 8
        f.Occurrences2 = 2
        self.volumes[name] = 8000.0 + 6 * 80
        return f

    def PolarPattern(self, body, name, x0):
        self.block(body, name, x0, wide=40, deep=40)
        profile, boss = self.boss(body, name, x0, (12, -2, 16, 2))
        f = body.newObject("PartDesign::PolarPattern", name)
        f.Originals = [boss]
        f.Axis = (profile, ["N_Axis"])
        f.Mode = "Extent"
        f.Angle = 360
        f.Occurrences = 4
        f.SkippedInstances = [2]
        self.volumes[name] = 16000.0 + 3 * 80
        return f

    # -- Loft
    def Loft(self, body, name, x0):
        bottom = sketch(body, name + "Sk", XY, x0, (-10, -10, 10, 10))
        top = sketch(body, name + "TopSk", XY, x0, (-5, -5, 5, 5), z=12)
        f = body.newObject("PartDesign::AdditiveLoft", name)
        f.Profile = bottom
        f.Sections = [top]
        f.Ruled = True
        self.volumes[name] = frustum(12, 20, 10)
        return f


# ------------------------------------------------------------------------------- the options
def changes(before, after):
    """What differs between two dumps: {key: (before, after)}"""
    out = {}
    for key in sorted(set(before) | set(after)):
        a, b = before.get(key, "(nothing)"), after.get(key, "(nothing)")
        if isinstance(a, float) and isinstance(b, float):
            if abs(a - b) <= 1e-6:
                continue
        elif a == b:
            continue
        out[key] = (a, b)
    return out


def told(diff):
    return "\n".join("    %s: %s -> %s" % (key, a, b) for key, (a, b) in diff.items()) or "    nothing"


def kind_of(w):
    """What kind of two-state control a widget is, or None"""
    if isinstance(w, QtWidgets.QAbstractButton) and w.objectName().startswith("flip_"):
        return "flip"
    if isinstance(w, QtWidgets.QCheckBox):
        return "check"
    if isinstance(w, QtWidgets.QRadioButton):
        return "radio"
    if isinstance(w, QtWidgets.QGroupBox):
        return "group" if w.isCheckable() else None
    if isinstance(w, QtWidgets.QAbstractButton) and w.objectName() in PUSHES:
        return "push"
    return None


def holder_of(w):
    a = w.parentWidget()
    while a is not None:
        if a.objectName() in HOLDERS:
            return a
        a = a.parentWidget()
    return None


def key_of(w):
    name = w.objectName() or "(a %s without a name)" % w.metaObject().className()
    holder = holder_of(w)
    return holder.objectName() + "/" + name if holder is not None else name


class Option:
    """One two-state control of the open dialog, clicked as its user clicks it."""

    def __init__(self, key, widget, kind):
        self.key, self.widget, self.kind = key, widget, kind
        self.before = None  # a radio button: the one that was on

    def offered(self):
        """Can the user click it now: shown (a row scrolled out of sight counts) and enabled"""
        w = self.widget
        if not util.alive(w) or not w.isVisible() or not w.isEnabled():
            return False
        if self.kind == "radio" and w.isChecked():
            return False  # a click on the one that is on changes nothing
        fc.reveal(w)
        return not w.visibleRegion().isEmpty()

    def state(self):
        if self.kind == "push":
            return None
        w = getattr(self.widget, "check", self.widget) if self.kind == "flip" else self.widget
        return bool(w.isChecked())

    def press(self):
        w = self.widget
        if self.kind == "radio":
            group = w.group()
            others = group.buttons() if group is not None else util.descendants(
                w.parentWidget(), QtWidgets.QRadioButton, direct=True
            )
            self.before = next((b for b in others if b is not w and b.isChecked()), None)
        if self.kind == "group":
            w.setChecked(not w.isChecked())  # (its handler listens to `toggled`)
        else:
            w.click()
        fc.pump(0.3)


def options_under(root):
    """The two-state controls under a widget, in its order: [Option]"""
    return [Option(key_of(w), w, kind_of(w)) for w in util.descendants(root, QtWidgets.QWidget) if kind_of(w)]


class TestCardFormInUseGui(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        # the forms are the Onshape keymap's (the default): clear a Keymap left set
        group = App.ParamGet("User parameter:BaseApp/Preferences/General")
        had = group.GetString("Keymap") if "Keymap" in group.GetStrings() else None
        group.RemString("Keymap")
        self.addCleanup(lambda: group.SetString("Keymap", had) if had is not None else group.RemString("Keymap"))
        self.doc = None
        self.page = None
        self.addCleanup(self.close)

    def close(self):
        """No dialog, no document"""
        if fc.panel() is not None:
            fc.cancel()
        if fc.panel() is not None:
            Gui.Control.closeDialog()
            fc.pump()
        self.page = None
        Gui.Selection.clearSelection()
        if self.doc is not None:
            App.closeDocument(self.doc.Name)
            self.doc = None
            fc.pump()

    # -- the model and its dump ------------------------------------------------------------------
    def build(self, name=None, whole=False):
        """A new document: the Body of the named feature, or the whole model. The named feature's
        Body is the active one, as it is for a user who opens the feature."""
        self.close()
        self.doc = App.newDocument("CardFormInUse")
        self.model = Model(self.doc)
        names = [n for n, _key in MODEL] if whole or not name else [name]
        self.model.build(names)
        for n in names:
            feature = self.doc.getObject(n)
            self.assertTrue(feature.isValid(), "%s: %s" % (n, feature.getStatusString()))
        if name:
            body = self.doc.getObject(name + "Body")
            Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
        fc.pump(0.3)
        return self.doc.getObject(name) if name else None

    def dump(self):
        """Every property of every object as text, whether it is valid, every solid's volume"""
        out = {
            key: text
            for key, text in fc.snapshot(*self.doc.Objects).items()
            if key.split(".", 1)[1] not in LEFT_OUT
        }
        for obj in self.doc.Objects:
            out[obj.Name + " (valid)"] = True if obj.isValid() else "no: " + obj.getStatusString()
            shape = getattr(obj, "Shape", None)
            if shape is not None and not shape.isNull() and shape.Solids:
                out[obj.Name + " (volume)"] = float(shape.Volume)
        return out

    # -- the dialog ------------------------------------------------------------------------------
    def open(self, name, form=True):
        feature = self.doc.getObject(name)
        Gui.Selection.clearSelection()
        found = fc.edit(feature)
        self.page = fc.panel()  # (held: the wrappers of its widgets are its children)
        self.assertIsNotNone(self.page, "%s: no dialog" % name)
        if form:
            self.assertIsNotNone(found, "%s: the dialog has no form" % name)
            self.assertEqual(found.key, FORM[name])
            self.assertEqual(fc.problems(), [], name)
        return found

    def accept(self, name):
        self.assertTrue(fc.accept(), "%s: no OK on the card" % name)
        fc.pump(0.3)
        self.assertIsNone(fc.panel(), "%s: OK did not close the dialog" % name)
        self.page = None

    def offered(self):
        """The options the open form shows and a user can click now"""
        return [o for o in options_under(fc.form().host) if o.offered()]

    def option(self, key):
        """The open dialog's option of that key, or None. Without a form the dialog's own
        control: the check box an arrow of the form stands for."""
        form = fc.form()
        if form is not None:
            found = [o for o in options_under(form.host) if o.key == key]
            shown = [o for o in found if o.offered()]
            return (shown or found or [None])[0]
        holder, _, name = key.rpartition("/")
        scope = util.descendant(self.page, QtWidgets.QWidget, holder) if holder else self.page
        if name.startswith("flip_"):
            name = name[5:]
        found = [
            w
            for w in util.descendants(scope, QtWidgets.QWidget, name)
            if isinstance(w, (QtWidgets.QAbstractButton, QtWidgets.QGroupBox))
        ]
        found = [w for w in found if w.isVisible()] or found
        if not found:
            return None
        return Option(key, found[0], kind_of(found[0]) or "check")

    def click(self, name, key, times):
        """Click the feature's option once, or twice: there and back"""
        option = self.option(key)
        if option is None or not option.offered():
            fc.unfold()  # an option under "More"
            option = self.option(key)
        self.assertTrue(option is not None and option.offered(), "'%s' is not offered" % key)
        feature = self.doc.getObject(name)

        def state():
            if option.kind != "push":
                return option.state()
            # a plain button has no state of its own: what it owns is its state
            return [repr(getattr(feature, prop)) for prop in sorted(OWNS[FORM[name]].get(key, ()))]

        was = state()
        option.press()
        self.assertNotEqual(state(), was, "'%s' did not change" % key)
        if times < 2:
            return
        back = option
        if option.kind == "radio":
            back = Option(key_of(option.before), option.before, "radio") if option.before is not None else None
        elif not option.offered():
            # it hid itself and shows another control in its place
            holder, _, short = key.rpartition("/")
            back = self.option((holder + "/" if holder else "") + TWINS.get(short, ""))
        self.assertTrue(
            back is not None and back.offered(), "after one click on '%s' nothing puts it back" % key
        )
        back.press()
        self.assertEqual(state(), was, "'%s' did not come back" % key)

    def fold(self):
        """Click "More" twice. False when the form shows no "More"."""
        form = fc.form()
        button = form.more_button if form.more_group is not None else None
        if button is None or not button.isVisible():
            return False
        prefs, was = util.prefs("CardMore"), form.more_open()
        saved = prefs.GetBool(form.key, False)
        self.addCleanup(lambda: prefs.SetBool(form.key, saved))  # (the fold is a setting)
        for turn in (1, 2):
            button.click()
            fc.pump(0.3)
            self.assertEqual(form.more_open(), was if turn == 2 else not was, '"More" did not turn')
        return True

    # -- the scenarios ---------------------------------------------------------------------------
    def play(self, name, key=None, times=0, fold=False, form=True, whole=False):
        """A new model; open the feature; the steps; OK. Returns the dumps before and after, or
        None when a fold was asked of a form without one."""
        self.build(name, whole)
        before = self.dump()
        self.open(name, form)
        if key is not None:
            self.click(name, key, times)
        if fold and not self.fold():
            fc.cancel()
            return None
        self.accept(name)
        return before, self.dump()

    def alone(self, name, key=None, times=0, whole=False):
        """What the same steps change on the dialog without its form, as a sentence"""
        try:
            with fc.without_forms():
                before, after = self.play(name, key, times, form=False, whole=whole)
            return "Without the form the same steps change:\n" + told(changes(before, after))
        except Exception as error:  # (an AssertionError too: the dialog alone may not offer it)
            return "Without the form the same steps cannot be played: %s" % error

    def discover(self, name):
        """The keys of the options the feature's form offers: as it opens, then those that only
        show with "More" unfolded"""
        self.build(name)
        self.open(name)
        first = [o.key for o in self.offered()]
        fc.unfold()
        fc.pump(0.2)
        second = [key for key in (o.key for o in self.offered()) if key not in first]
        fc.cancel()
        self.assertEqual(len(set(first + second)), len(first + second), "two options of one key")
        self.assertNotEqual(first + second, [], "the form of %s offers no option: nothing to test" % name)
        return first + second

    # -- the tests (one of each per feature: see the end of the file) ----------------------------
    def okUntouched(self, name):
        """Open the feature and press OK: nothing in the whole model changes, and no undo step
        is left (the bug check's X3: the profile's Visibility, written though it was hidden)"""
        self.build(name, True)
        self.doc.UndoMode = 1
        steps = list(self.doc.UndoNames)
        before = self.dump()
        self.open(name)
        self.accept(name)
        after = self.dump()
        self.assertEqual(list(self.doc.UndoNames), steps, "%s: OK without a touch left an undo step" % name)
        diff = changes(before, after)
        if diff:
            self.fail(
                "%s: opened and accepted without a touch, changed:\n%s\n%s"
                % (name, told(diff), self.alone(name, whole=True))
            )

    def eachOptionTwice(self, name):
        """Each option alone, clicked there and back, OK: nothing changes"""
        keys = self.discover(name)
        reached = []
        for key in keys:
            with self.subTest(option=key):
                before, after = self.play(name, key, 2)
                reached.append(key)
                diff = changes(before, after)
                if diff:
                    self.fail(
                        "%s: '%s' clicked twice and accepted, changed:\n%s\n%s"
                        % (name, key, told(diff), self.alone(name, key, 2))
                    )
        if FORM[name] in (EXTRUDE, REVOLVE):
            gates = [key for key in reached if key in GATES]
            self.assertGreaterEqual(len(gates), LEAST.get(name, 2), "%s offers %r" % (name, gates))

    def eachOptionOnce(self, name):
        """Each option alone, clicked once, OK: only what it owns changes"""
        keys = self.discover(name)
        for key in keys:
            with self.subTest(option=key):
                owned = OWNS[FORM[name]].get(key)
                self.assertIsNotNone(owned, "%s: no expected set is written for the option '%s'" % (name, key))
                before, after = self.play(name, key, 1)
                # its own properties; the shapes they make: the feature's and its Body's volume
                allowed = {"%s.%s" % (name, prop) for prop in owned}
                allowed |= {name + " (volume)", name + "Body (volume)"}
                diff = {k: v for k, v in changes(before, after).items() if k not in allowed}
                if diff:
                    self.fail(
                        "%s: '%s' clicked once and accepted, changed more than %s:\n%s\n%s"
                        % (name, key, sorted(owned), told(diff), self.alone(name, key, 1))
                    )

    def moreFolded(self, name):
        """"More" clicked twice, OK: nothing changes"""
        played = self.play(name, fold=True)
        if played is None:
            self.skipTest('the form of %s shows no "More"' % name)
        diff = changes(*played)
        if diff:
            self.fail('%s: "More" clicked twice and accepted, changed:\n%s' % (name, told(diff)))

    def testOkUntouchedOnARevolveWaitingForItsAxis(self):
        """A Revolve without its axis, as its command leaves one whose axis was never picked: the
        empty axis field arms and shows the profile. OK without a touch hides the profile again
        and leaves no undo step (the bug check's X3, the rest of it)"""
        name = "RevolveSymmetric"
        feature = self.build(name)
        feature.ReferenceAxis = None
        self.doc.recompute()
        self.assertFalse(feature.isValid(), "a Revolve without an axis is valid")
        profile = self.doc.getObject(name + "Sk")
        self.assertFalse(profile.Visibility)
        fc.pump(0.3)
        self.doc.UndoMode = 1
        steps = list(self.doc.UndoNames)
        self.open(name)
        self.assertTrue(profile.ViewObject.Visibility, "the waiting axis field does not show the profile")
        self.accept(name)
        self.assertFalse(profile.ViewObject.Visibility, "OK left the profile shown")
        self.assertFalse(profile.Visibility)
        self.assertEqual(list(self.doc.UndoNames), steps, "OK without a touch left an undo step")

    def testTheModel(self):
        """Every feature is valid and has the volume its design gives"""
        self.build(whole=True)
        got = {name: self.doc.getObject(name + "Body").Shape.Volume for name, _key in MODEL}
        wrong = {
            name: (got[name], volume)
            for name, volume in self.model.volumes.items()
            if abs(got[name] - volume) > 1e-6
        }
        self.assertEqual(wrong, {}, "volumes (built, designed); all built: %r" % got)
        self.assertEqual(sorted(self.model.volumes), sorted(got), "a feature without a designed volume")


def _tests():
    kinds = (
        ("testOkUntouched", TestCardFormInUseGui.okUntouched),
        ("testEachOptionTwice", TestCardFormInUseGui.eachOptionTwice),
        ("testEachOptionOnce", TestCardFormInUseGui.eachOptionOnce),
        ("testMoreFolded", TestCardFormInUseGui.moreFolded),
    )
    for name, _key in MODEL:
        for prefix, body in kinds:

            def test(self, name=name, body=body):
                body(self, name)

            test.__name__ = "%s_%s" % (prefix, name)
            test.__doc__ = "%s: %s" % (name, body.__doc__)
            setattr(TestCardFormInUseGui, test.__name__, test)


_tests()

if __name__ == "__main__":
    unittest.main()
