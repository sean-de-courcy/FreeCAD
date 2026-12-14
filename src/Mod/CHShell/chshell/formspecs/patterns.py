# SPDX-License-Identifier: LGPL-2.1-or-later
"""The patterns: Linear and Circular pattern, Mirror, Curve pattern, MultiTransform, the face
patterns and the mirror of a Part Studio's part, each as Onshape's dialog reads top to bottom:
what is patterned (whole part or features), the picks, the direction with its values, Centered,
the second direction, Reapply features, Skip instances, then what is seldom used under "More".

Five of these dialogs share one form widget (`PartDesignGui__TaskTransformedParameters`: the
radio buttons, the features to transform, "Reapply features", "Recompute on change") and put
their own controls into its `featureUI`, which keeps that name. So their specs are keyed by a
widget only the one dialog has: `parametersWidgetPlaceholder` (Linear and Circular pattern, one
dialog class), `comboPlane` (Mirror), `fieldPath` (Curve pattern), `subFeatureWidget`
(MultiTransform; Scaled exists only as one of its steps).

What stays as its dialog made it, and why:

- `groupFeatureList`, not the `fieldOriginals` in it: the dialog disables the group while the
  whole body is transformed, and the field must grey with it.
- A direction's group (`PartGui::PatternParametersWidget`, placed whole in its placeholder): it
  shows and hides Length and Spacing through its form layout (`formLayout->labelForField(field)`),
  which gives nothing for a field that left the layout; it adds rows to that layout as it goes,
  and the second direction's group is its own gate (a check box that turns into a checkable
  group).
- MultiTransform's `subFeatureWidget`: the dialog builds the edited step's panel in it.
- The face patterns and the studio mirror: controls and labels without object names, two
  direction groups of the same name side by side. Their boxes come whole (`rest`).
"""

from ..forms import block, choice, gate, more, rest, row, spec

PREVIEW = (
    # the dialogs hide it today; placed so that one that shows it has it
    block("showTransparentPreviewCheckBox"),
)
# Onshape's pattern type, as far as the fork has it: the whole body, or picked features
KIND = block("PartDesignGui__TaskTransformedParameters/widget")
ORIGINALS = block("groupFeatureList")
# Onshape's "Reapply features" (the dialog disables it while the whole body is transformed)
REAPPLY = block("checkBoxReapply")
TAIL = (
    more(block("checkBoxUpdateView"), *PREVIEW),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
)

# Linear pattern and Circular pattern (PartDesignGui::TaskPatternParameters)
spec(
    "parametersWidgetPlaceholder",
    KIND,
    ORIGINALS,
    # Direction (Axis) with its arrow, Mode, Length or Spacing, Occurrences
    block("parametersWidgetPlaceholder"),
    block("checkCentered"),
    # shown by the dialog while the two directions are parallel (a linear pattern's)
    block("?parallelBanner"),
    # "Second direction": a check box, and once ticked a checkable group with its own Centered
    # (a circular pattern leaves the placeholder empty)
    block("parametersWidgetPlaceholder2"),
    REAPPLY,
    gate("checkSkip", block("editSkipped")),
    *TAIL,
)

# Mirror (PartDesignGui::TaskMirroredParameters)
spec(
    "comboPlane",
    KIND,
    ORIGINALS,
    row("labelPlane", "comboPlane"),
    REAPPLY,
    *TAIL,
)

# Curve pattern (PartDesignGui::TaskCurvePatternParameters)
spec(
    "fieldPath",
    KIND,
    ORIGINALS,
    block("fieldPath"),
    row("labelOccurrences", "featureUI/spinOccurrences"),
    # Equal: the instances share the path's length; Distance: one after the other, that far apart
    choice("labelSpacing", "comboSpacing"),
    row("labelDistance", "spinDistance"),
    row("labelOrientation", "comboOrientation"),
    REAPPLY,
    gate("checkSkip", block("editSkipped")),
    *TAIL,
)

# MultiTransform (PartDesignGui::TaskMultiTransformParameters): the list of steps, then the
# panel of the step being edited (a pattern's, a mirror's or a scale's) with its own OK
spec(
    "subFeatureWidget",
    KIND,
    ORIGINALS,
    block("listTransformFeatures", label="featureUI/label"),
    block("subFeatureWidget"),
    block("buttonOK"),
    REAPPLY,
    *TAIL,
)

# Face linear pattern, Face circular pattern, Face mirror (PartDesignGui::TaskFacePatternParameters)
spec(
    "PartDesignGui__TaskFacePatternParameters",
    rest("fieldBase"),
    more(*PREVIEW),
    block("showFinalCheckBox"),  # offered while a later feature exists: Onshape's "Final"
    row("opacityLabel", "opacitySlider"),
)

# The mirror of a part of a Part Studio (TaskStudioPartMirror, with the Result box)
spec(
    "studioPartMirror",
    choice("", "resultCombo"),
    rest("resultCombo"),
    rest("studioMirrorSourceButton"),
)
