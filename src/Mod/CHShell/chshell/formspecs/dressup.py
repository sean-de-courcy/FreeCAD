# SPDX-License-Identifier: LGPL-2.1-or-later
"""The dress-ups (Fillet, Chamfer, Thickness as Onshape's Shell, Draft), each as Onshape's dialog
reads top to bottom: what is picked, then the values, then what is seldom used under "More".

The picks are the dialog's own field (`fieldBase`: its label, its list, its hint and its status
line), placed whole. A fillet or chamfer that belongs to a Part Studio has its list of picks of
any part (`studioPicks`) instead, and the dialog hides `fieldBase`: that list comes as the dialog
makes it, under a caption of the form."""

from ..forms import block, more, row, spec

# "Recompute Object", in view only while the feature refuses on shapes read from the file (ops#1491)
RETRY = block("?recomputeObjectButton")

PREVIEW = (
    # the dialog hides it for a dress-up; placed so that a dialog that shows it has it
    block("showTransparentPreviewCheckBox"),
)

spec(
    "PartDesignGui__TaskFilletParameters",
    RETRY,
    block("fieldBase"),
    block("?studioPicks", label="=Edges, faces"),
    # Onshape's order (onshape-facts ora20): the picks, Tangent propagation, the radius
    block("checkBoxTangentPropagation"),
    row("PartDesignGui__TaskFilletParameters/label", "filletRadius"),
    # instead of picking, which Onshape has not: under "More", open while it is on (it
    # disables the list of picks)
    more(block("checkBoxUseAllEdges"), *PREVIEW, unless={"checkBoxUseAllEdges": False}),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
)

spec(
    "PartDesignGui__TaskChamferParameters",
    RETRY,
    block("fieldBase"),
    block("?studioPicks", label="=Edges, faces"),
    # three long entries: a combo box, as Onshape's "Chamfer type"
    row("typeLabel", "chamferType"),
    # the arrow swaps the two sides; the dialog disables it for "Equal distance"
    row("sizeLabel", "chamferSize", "flip:flipDirection"),
    # the dialog's stack shows one of these two, or neither, by the type
    row("size2Label", "chamferSize2"),
    row("angleLabel", "chamferAngle"),
    block("checkBoxTangentPropagation"),
    # Onshape has no "Use all edges": under "More", open while it is on
    more(block("checkBoxUseAllEdges"), *PREVIEW, unless={"checkBoxUseAllEdges": False}),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
)

spec(
    "PartDesignGui__TaskThicknessParameters",
    RETRY,
    block("fieldBase"),
    row("PartDesignGui__TaskThicknessParameters/label", "Value", "flip:checkReverse"),
    more(
        # OCCT's offset options, which Onshape's Shell does not have
        row("label_2", "modeComboBox"),
        row("label_3", "joinComboBox"),
        block("checkIntersection"),
        *PREVIEW,
        unless={"modeComboBox": 0, "joinComboBox": 0, "checkIntersection": False},
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
)

spec(
    "PartDesignGui__TaskDraftParameters",
    RETRY,
    # the dialog's own order (what its users and its tests know): the faces to draft, the
    # neutral plane, the angle with its arrow
    block("fieldBase"),
    block("fieldNeutralPlane"),
    row("PartDesignGui__TaskDraftParameters/label", "draftAngle", "flip:checkReverse"),
    more(
        # optional: without it the faces are pulled along the neutral plane's normal
        block("fieldPullDirection"),
        *PREVIEW,
        unless={"fieldPullDirection": 0},  # a pull direction picked
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
)
