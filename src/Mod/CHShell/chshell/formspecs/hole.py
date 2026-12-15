# SPDX-License-Identifier: LGPL-2.1-or-later
"""Hole, as Onshape's Hole dialog reads top to bottom: the head (its style), how far, the
standard with the hole type, size and fit, the diameters, the depth and the tip. What only a
threaded hole has follows; the thread's class and hand, a taper and the start are under More."""

from ..forms import block, choice, drop, gate, more, rest, row, spec

spec(
    "TaskHoleParameters",
    # the Result box, when the dialog has one: a hole that is a studio's feature (the strip,
    # Merge with all, the parts) or a part's hole with other parts beside it (the strip, the parts)
    choice("", "?resultCombo"),
    rest("?resultCombo"),
    block("fieldProfile"),
    row("labelHeadType", "HoleCutType"),
    # the arrow beside the depth type, as Onshape's and as Extrude's end type
    row("labelDepthType", "DepthType", "flip:Reversed"),
    block("fieldUpToFace"),
    row("labelThreadType", "ThreadType"),
    row("labelHoleType", "HoleType"),
    row("labelSize", "ThreadSize"),
    row("labelThreadClearance", "ThreadFit"),
    row("labelDiameter", "Diameter"),
    # not a gate: the dialog hides the check box for the plain heads (their values are always
    # free) and shows a screw's standard values, greyed, while it is unticked
    block("HoleCutCustomValues"),
    row("labelHoleCutDiameter", "HoleCutDiameter"),
    row("labelHoleCutDepth", "HoleCutDepth"),
    row("labelHoleCutCountersinkAngle", "HoleCutCountersinkAngle"),
    row("labelDepth", "Depth"),
    gate("DrillPointAngled", row("=Angle", "DrillPointAngle"), block("DrillForDepth")),
    # a threaded hole only (the dialog hides its Thread box otherwise)
    row("labelThreadDepthType", "ThreadDepthType"),
    row("labelThreadDepth", "ThreadDepth"),
    gate(
        "ModelThread",
        block("UpdateView"),
        gate("UseCustomThreadClearance", row("=Clearance", "CustomThreadClearance")),
    ),
    more(
        row("labelThreadClass", "ThreadClass"),
        # the two say what they are; beside a label they would not fit ("Direction" is dropped)
        row("", "directionRightHand", "directionLeftHand"),
        gate("Tapered", row("=Angle", "TaperedAngle")),
        row("labelProfileType", "BaseProfileType"),
        row("labelStart", "StartType"),
        block("fieldStartReference"),
        row("labelStartOffset", "StartOffset"),
        block("showTransparentPreviewCheckBox"),
        # an option in use is never folded away: these are the values of the options at rest
        unless={"StartType": 0, "Tapered": False, "directionLeftHand": False},
    ),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
    # the picture of the head and the tip is as tall as six rows; Onshape's dialog has none
    drop("labelThreadDirection", "cutDiagram"),
)
