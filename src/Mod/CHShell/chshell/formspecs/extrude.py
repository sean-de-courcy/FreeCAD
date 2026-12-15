# SPDX-License-Identifier: LGPL-2.1-or-later
"""Extrude (Pad and Pocket share one form), as Onshape's Extrude dialog reads top to bottom."""

from ..forms import block, choice, drop, gate, more, rest, row, spec

spec(
    "PartDesignGui__TaskPadPocketParameters",
    choice("", "resultCombo"),
    rest("resultCombo"),
    block("fieldProfile"),
    # the arrow beside the end type, as Onshape's: every end type has a direction
    row("textLabel1", "changeMode", "flip:checkBoxReversed"),
    row("labelLength", "lengthEdit"),
    row("labelOffset", "offsetEdit"),
    block("upToFaceOrVertex"),
    block("upToShapeList"),
    block("checkBoxSymmetric"),
    gate("checkBoxDraft", row("labelTaperAngle", "taperEdit")),
    gate(
        "checkBoxSecondEnd",
        row("typeLabel2", "changeMode2"),
        row("labelLength2", "lengthEdit2"),
        row("labelOffset2", "offsetEdit2"),
        block("upToFaceOrVertex2"),
        block("upToShapeList2"),
        row("labelTaperAngle2", "taperEdit2"),
    ),
    # a start from a reference (older files) has no check box: the dialog hides it and shows these
    row("labelStart", "startMode"),
    block("fieldStartReference"),
    gate("checkBoxStartingOffset", row("labelStartOffset", "startOffsetEdit")),
    more(
        row("labelEdge", "directionCB"),
        block("fieldReferenceAxis"),
        block("checkBoxAlongDirection"),
        row("labelXSkew", "XDirectionEdit"),
        row("labelYSkew", "YDirectionEdit"),
        row("labelZSkew", "ZDirectionEdit"),
        row("sidesLabel", "sidesMode"),
        block("checkBoxUpdateView"),
        block("showTransparentPreviewCheckBox"),
        # an option in use is never folded away: these are the values of the options at rest
        unless={"directionCB": 0},
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
    drop("line", "line1", "line2", "side1Label", "side2Label"),
)
