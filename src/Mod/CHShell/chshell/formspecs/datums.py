# SPDX-License-Identifier: LGPL-2.1-or-later
"""The datums (Plane, Line, Point, Coordinate system), the Boolean, the primitives and the shape
binder.

A datum's dialog is Part's attachment box alone, and a primitive's page holds that same box under
the primitive's own: the attachment box has ONE spec here, keyed by its own form widget, and the
engine merges it with the primitive's spec into one form (the primitive's rows, then the
attachment's). Onshape's Plane reads: the entities picked, the plane type, the offset. The
attachment box reads the same way: the references, the mode, the offset.

What the attachment box does to its controls, and what that means for the rows:

- the four reference buttons are re-labelled as it goes ("Plane", "Selecting...", "Reference2")
  and enabled one after the other; no reference line is ever hidden. Each button and its line
  edit sat in a plain layout of their own, so each pair is a row: the label and the enabled state
  are the widgets' own and move with them.
- the list of modes is filled again after every pick: it is placed whole, under its own label.
- the six offset fields are enabled and disabled TOGETHER, through their group box (not
  attached: no offset), and the box's title says why ("inactive - not attached"). A field taken
  out of the box would stay enabled and lose that title: the box is placed whole.
- "Flip sides" is a check box of its own, after the offset as the dialog has it.

Widget names that two boxes of one page share (`label` is the attachment's "Attachment Mode" and
the cylinder's "Rotation angle") are written with their box: `PartGui__TaskAttacher/label`.
"""

from ..forms import block, choice, more, rest, row, spec

# the label of a field that continues the line above it: no text, and the label column's room,
# so that the field stands under the one above
UNDER = "= "

# ------------------------------------------------------------------------------ the primitives
# One page of the dialog's stack shows, by the kind of primitive; the rows of the other pages are
# hidden with their pages. First what the primitive always needs (its sizes), in the dialog's
# order; what cuts a segment out of it or leans it (the angles: full and upright at rest) is
# under "More", which opens by itself when one of them is in use.
spec(
    "PartDesignGui__DlgPrimitives",
    # the result box is on the page only while the result can be chosen (not for a primitive
    # with later features, nor for a subtractive one in a document of one part)
    choice("", "?resultCombo"),
    rest("?resultCombo"),
    # box
    row("textLabel2", "boxLength"),
    row("textLabel3", "boxWidth"),
    row("textLabel4", "boxHeight"),
    # cylinder
    row("textLabel5", "cylinderRadius"),
    row("textLabel6", "cylinderHeight"),
    # sphere
    row("textLabel14", "sphereRadius"),
    # cone
    row("textLabel9", "coneRadius1"),
    row("textLabel10", "coneRadius2"),
    row("textLabel11", "coneHeight"),
    # ellipsoid
    row("textLabel21", "ellipsoidRadius1"),
    row("textLabel22", "ellipsoidRadius2"),
    row("textLabel23", "ellipsoidRadius3"),
    # torus
    row("textLabel19", "torusRadius1"),
    row("textLabel20", "torusRadius2"),
    # prism
    row("labelPrismPolygon", "prismPolygon"),
    row("labelPrismCircumradius", "prismCircumradius"),
    row("labelPrismHeight", "prismHeight"),
    # wedge: each label names a lower and an upper bound ("X min/max"). The dialog writes the two
    # side by side, which the card is too narrow for (a quantity field does not shrink): the
    # upper bound goes on a line of its own under the lower, as the dialog itself writes a
    # sphere's two V bounds
    row("label_10", "wedgeXmin"),
    row(UNDER, "wedgeXmax"),
    row("label_11", "wedgeYmin"),
    row(UNDER, "wedgeYmax"),
    row("label_12", "wedgeZmin"),
    row(UNDER, "wedgeZmax"),
    row("label_13", "wedgeX2min"),
    row(UNDER, "wedgeX2max"),
    row("label_14", "wedgeZ2min"),
    row(UNDER, "wedgeZ2max"),
)

# The fold of a primitive's page. It is written in the attachment's spec below, because the fold
# and the preview slider end the page and the attachment box is the last box with a spec on it;
# every name is optional (`?`): a datum's dialog has none of these, and then no "More" shows.
PRIMITIVE_OPTIONS = (
    row("?labelCylinderXSkew", "?cylinderXSkew"),
    row("?labelCylinderYSkew", "?cylinderYSkew"),
    row("?Page2_cylinder/label", "?cylinderAngle"),
    row("?label_4", "?coneAngle"),
    # the sphere's, the ellipsoid's and the torus' segment: the turn about the axis (U), then the
    # lower and the upper bound of the other angle (V), which the dialog writes on two lines
    # under one label
    row("?label_3", "?sphereAngle3"),
    row("?label_2", "?sphereAngle1"),
    row(UNDER, "?sphereAngle2"),
    row("?label23", "?ellipsoidAngle3"),
    row("?label24", "?ellipsoidAngle1"),
    row(UNDER, "?ellipsoidAngle2"),
    row("?label_5", "?torusAngle3"),
    row("?label_6", "?torusAngle1"),
    row(UNDER, "?torusAngle2"),
    row("?labelPrismXSkew", "?prismXSkew"),
    row("?labelPrismYSkew", "?prismYSkew"),
)
PRIMITIVE_AT_REST = {
    "cylinderXSkew": 0,
    "cylinderYSkew": 0,
    "cylinderAngle": 360,
    "coneAngle": 360,
    "sphereAngle3": 360,
    "sphereAngle1": -90,
    "sphereAngle2": 90,
    "ellipsoidAngle3": 360,
    "ellipsoidAngle1": -90,
    "ellipsoidAngle2": 90,
    "torusAngle3": 360,
    "torusAngle1": -180,
    "torusAngle2": 180,
    "prismXSkew": 0,
    "prismYSkew": 0,
}

# ----------------------------------------------------------- the attachment box (Part's own)
def attachment(box):
    """The rows of an attachment box whose form widget is named `box`."""
    return (
        # what the attachment came to ("Attached with mode Plane face", or why it failed, in red)
        block("message"),
        row("", "buttonRef1", "lineRef1"),
        row("", "buttonRef2", "lineRef2"),
        row("", "buttonRef3", "lineRef3"),
        row("", "buttonRef4", "lineRef4"),
        block("listOfModes", label=box + "/label"),
        block("groupBox_AttachmentOffset"),
        block("checkBoxFlip"),
    )


spec(
    "PartGui__TaskAttacher",
    *attachment("PartGui__TaskAttacher"),
    more(
        *PRIMITIVE_OPTIONS,
        block("?showTransparentPreviewCheckBox"),
        unless=PRIMITIVE_AT_REST,
    ),
    block("?showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("?opacityLabel", "?opacitySlider"),
)

# Part's Attachment dialog (Part_EditAttachment, on an object outside any part) is a Python
# dialog with the same controls under the same names, in a form widget of another name
spec(
    "PartDesignGui::TaskDatumParameters",
    *attachment("PartDesignGui::TaskDatumParameters"),
)

# ---------------------------------------------------------------------------------- Boolean
# Onshape's Boolean: Union, Subtract, Intersect across the top, the tools, the targets (Subtract
# only), Offset, Keep tools.
spec(
    "PartDesignGui__TaskBooleanParameters",
    # three buttons of the dialog (not a combo box): they are its strip already. They are
    # exclusive because they are siblings (Qt's auto-exclusive buttons): a row would give each a
    # cell of its own and all three could be down at once. So the dialog's box stays, placed
    # here, and every other control of it is taken out into the rows below
    rest("buttonUnion"),
    row("labelTools", "buttonBodyAdd", "buttonBodyRemove"),
    block("listWidgetBodies"),
    # a Boolean of a Part Studio has its own two lists of ticks instead (the dialog hides the
    # tools above and the target below), which it fills as the parts change: placed whole
    block("?studioBooleanBox"),
    row("labelTargets", "targetsField"),
    block("checkOffset"),
    block("checkKeepTools"),
    # a Merge says what it merged and can be accepted
    block("?mergeNote"),
    block("?acceptMergeButton"),
    more(
        block("showTransparentPreviewCheckBox"),
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
)

# ------------------------------------------------------------------------------ shape binder
spec(
    "PartDesignGui__TaskShapeBinder",
    # the references the panel could not bind, said when it opens
    block("droppedNote"),
    row("", "buttonBase", "baseEdit"),
    row("", "buttonRefAdd", "buttonRefRemove"),
    block("listWidgetReferences"),
)
