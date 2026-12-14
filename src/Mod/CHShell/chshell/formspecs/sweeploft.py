# SPDX-License-Identifier: LGPL-2.1-or-later
"""Sweep (PartDesign's Pipe), Loft and Helix, each as Onshape's dialog reads top to bottom: the
result, what is picked, the options as gates, and what Onshape does not have under "More"."""

from ..forms import block, choice, drop, gate, more, rest, row, spec

PREVIEW = (
    block("showTransparentPreviewCheckBox"),
)

# The Sweep dialog has three boxes (the sweep, the profile's orientation, its transformation):
# one form for the three, since Onshape's Sweep has only what the first one holds. The other two
# are FreeCAD's own modes and sit under "More".
spec(
    "PartDesignGui__TaskPipeParameters",
    # Onshape's tabs (Solid, Thin), then the result
    choice("", "comboBoxBodyType"),
    choice("", "resultCombo"),
    rest("resultCombo"),
    block("fieldProfile"),
    # a thin wall's rows, which the dialog shows for "Thin" (Onshape's order; the arrow puts the
    # wall on the other side of the profile's curves)
    block("checkBoxMidplane"),
    row("labelThickness", "quantitySpinBoxThickness", "flip:checkBoxFlipWall"),
    row("labelThickness2", "quantitySpinBoxThickness2"),
    # the arrow beside the path, as Onshape's: it sweeps the other way from the profile (the
    # dialog disables it while the sweep is extended to the full path)
    row("", "fieldSpine", "flip:checkBoxOppositeDirection"),
    block("fieldSpineMore"),
    block("checkBoxExtendToFullPath"),
    # five long entries: a combo box, as Onshape's "Profile control"
    row("labelProfileControl", "comboBoxProfileControl"),
    block("fieldLockFaces"),  # shows for "Lock faces"
    block("fieldLockDirection"),  # shows for "Lock direction"
    # the dialog hides the Twist box for the controls that have no twist, and its rows with it
    gate(
        "checkBoxTwist",
        row("labelTwistType", "comboBoxTwistType"),
        # one of three fields by the twist type, in the dialog's own holder (it relabels the row)
        row("labelTwistValue", "widgetTwistValue"),
        block("checkBoxTwistCCW"),
    ),
    gate("checkBoxScale", row("labelScaleFactor", "doubleSpinBoxScaleFactor")),
    block("checkBoxTrimEnds"),  # thin only
    more(
        row("PartDesignGui__TaskPipeParameters/label_2", "comboBoxTransition"),
        # the orientation box: its mode ("Advanced" above lets it decide) and the page of the mode
        row("PartDesignGui__TaskPipeOrientation/label_2", "comboBoxMode"),
        block("curvilinear"),
        row("", "fieldAuxiliarySpine", "buttonProfileClear"),
        block("label_5"),
        row("binormal/label", "doubleSpinBoxX"),
        row("binormal/label_3", "doubleSpinBoxY"),
        row("binormal/label_4", "doubleSpinBoxZ"),
        # the transformation box: its mode and, for "Multisection", the sections
        row("PartDesignGui__TaskPipeScaling/label_2", "comboBoxScaling"),
        block("fieldSections"),
        *PREVIEW,
        # the options at rest: the property's own transition ("Right corner"), an orientation
        # the profile control decides (every entry but "Advanced") and no transformation
        unless={"comboBoxTransition": 1, "comboBoxProfileControl": (0, 1, 3, 4), "comboBoxScaling": 0},
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
    drop("labelBodyType"),  # the strip's entries say it (Onshape's tabs have no label either)
)

spec(
    "PartDesignGui__TaskLoftParameters",
    choice("", "resultCombo"),
    rest("resultCombo"),
    # Onshape's "Profiles" is one list; here the first profile and the sections after it
    block("fieldProfile"),
    block("fieldSections"),
    # a magnitude shows while its condition is set (the dialog's own show and hide)
    row("labelStartCondition", "comboStartCondition"),
    row("labelStartMagnitude", "spinStartMagnitude"),
    row("labelEndCondition", "comboEndCondition"),
    row("labelEndMagnitude", "spinEndMagnitude"),
    block("checkBoxClosed"),  # Onshape's "Make periodic"
    more(
        # the dialog fills the list and shows its hint as vertices are picked: the group whole
        block("groupConnections"),
        block("checkBoxRuled"),
        block("checkBoxUpdateView"),
        *PREVIEW,
        unless={"checkBoxRuled": False, "listConnections": 0},  # (a list's value is its count)
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
    drop("line"),
)

spec(
    "PartDesignGui__TaskHelixParameters",
    choice("", "resultCombo"),
    rest("resultCombo"),
    block("fieldProfile"),
    # "Reversed" turns the helix to the other way along its axis: the arrow beside the axis
    row("labelAxis", "axis", "flip:checkBoxReversed"),
    block("fieldReferenceAxis"),  # shows for an axis picked in the model
    # four long entries: a combo box; the dialog shows three of the five values per mode
    row("labelInputMode", "inputMode"),
    row("labelPitch", "pitch"),
    row("labelHeight", "height"),
    row("labelTurns", "turns"),
    row("labelConeAngle", "coneAngle"),
    row("labelGrowth", "growth"),
    block("checkBoxLeftHanded"),
    # the dialog's warning or error (empty for a valid helix), on a line of its own
    block("labelMessage"),
    more(
        block("checkBoxOutside"),  # hidden by the dialog on every helix (the result's Intersect)
        block("checkBoxUpdateView"),
        *PREVIEW,
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
    drop("line", "labelStatus"),  # the message itself starts with "Warning:" or "Error:"
)
