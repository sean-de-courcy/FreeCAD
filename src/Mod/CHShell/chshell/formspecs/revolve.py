# SPDX-License-Identifier: LGPL-2.1-or-later
"""Revolve (Revolution and Groove share one form), as Onshape's Revolve dialog reads top to
bottom: the result, what is revolved, the axis, how far."""

from ..forms import block, choice, drop, gate, more, rest, row, spec

spec(
    "PartDesignGui__TaskRevolutionParameters",
    choice("", "resultCombo"),
    rest("resultCombo"),
    block("fieldProfile"),
    row("textLabel1", "axis"),
    block("fieldReferenceAxis"),  # shows for an axis picked in the model
    # not a gate: ticked, the dialog hides the rows below (a full turn has no end and no side)
    block("checkBoxFullRevolve"),
    row("=End type", "changeMode", "flip:checkBoxReversed"),  # Extrude's word for it
    row("labelAngle", "revolveAngle"),
    block("upToFaceVertexOrPart"),
    block("checkBoxSymmetric"),
    gate(
        "checkBoxSecondEnd",
        row("typeLabel2", "changeMode2"),
        row("labelAngle2", "revolveAngle2"),
        block("upToFaceVertexOrPart2"),
    ),
    more(
        # Onshape's Revolve has no start: the three rows stay together here
        row("labelStart", "startMode"),
        block("fieldStartReference"),
        row("labelStartOffset", "startOffsetEdit"),
        # the dialog keeps these two hidden (its check boxes above stand for them)
        row("sidesLabel", "sidesMode"),
        block("checkBoxMidplane"),
        block("checkBoxUpdateView"),
        block("showTransparentPreviewCheckBox"),
        # an option in use is never folded away: these are the values of the options at rest
        unless={"startMode": 0},
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
    # (the dialog's "Type" label: the row says "End type")
    drop("line", "line1", "line2", "side1Label", "side2Label", "textLabelMode"),
)
