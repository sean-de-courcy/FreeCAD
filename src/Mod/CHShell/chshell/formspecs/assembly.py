# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Assembly dialogs: the mate (joint) dialog, Insert, the instance patterns, and the three
tools (Exploded view, Bill of materials, Simulation).

They are Python panels; each spec is keyed by the object name of the panel's own form widget
(the `.ui` file's, or the name `AssemblyPattern.py` gives its hand-made form).

The mate dialog is one class for every mate type, as Onshape's: the type on top (thirteen
entries: a combo box, not a strip), the two mate connectors, the type's own values, then the
options as check boxes that open their rows (Offset, the four limits), the two axis buttons, and
under "More" what is seldom used (the two placement editors, how the mated parts are isolated in
the view). What the dialog does to its controls, and what that means for the rows:

- `adaptUi` shows and hides every label and field by the mate type, one by one: each field is a
  row of its own and the rows follow the fields.
- The Offset check box is the dialog's own gate: it shows X, Y and Z while ticked and clears the
  offset when unticked. Rotation shows for Fastened and Slider whether Offset is ticked or not,
  so it is a row of its own after the gate.
- A limit's check box enables its field (the dialog shows both whenever the type has the limit):
  each is a gate, the field under its check box.
- "Show advanced offsets" hides the Offset check box and Rotation and shows the two placement
  buttons instead: a gate under "More"; while it is ticked the fold counts as in use.
- New Part's dialog (`TaskAssemblyNewPart`, the second entry of the Insert button) is this same
  form in a group box, under a name field and a check box: its two rows come first (`?`: only
  that dialog has them), then the line that says what the mate is for there ("Joint new part
  origin"), then the mate that places the new part's origin.
"""

from ..forms import block, gate, more, row, spec

# ----------------------------------------------------------------------- the mate (joint) dialog
spec(
    "TaskAssemblyCreateJoint",
    # New Part only: the part's name, and whether it gets a file of its own
    row("?newPartNameLabel", "?newPartName"),
    block("?newPartInNewFile"),
    # what the mate below is for, there: it places the new part's origin
    block("?newPartOriginLabel"),
    row("", "jointType"),
    # the two picks; Onshape's field is named for what it holds
    block("featureList", label="=Mate connectors"),
    # the type's own values: Angle; Distance (Planar: "Offset"; a rack's "Pitch radius", a
    # screw's "Thread pitch", "Radius 1" of gears and belts) and "Radius 2"; gears turn against
    # each other, a belt's pulleys the same way
    row("angleLabel", "angleSpinbox"),
    row("distanceLabel", "distanceSpinbox"),
    row("distanceLabel2", "distanceSpinbox2"),
    block("reverseRotCheckbox"),
    gate(
        "offsetCheckbox",
        row("offsetXLabel", "offsetXSpinbox"),
        row("offsetYLabel", "offsetYSpinbox"),
        row("offsetLabel", "offsetSpinbox"),
    ),
    row("rotationLabel", "rotationSpinbox"),
    # Onshape's Limits: the dialog has one check box per bound (the group box hides with the
    # type; its title says nothing the check boxes do not)
    gate("limitCheckbox1", block("limitLenMinSpinbox")),
    gate("limitCheckbox2", block("limitLenMaxSpinbox")),
    gate("limitCheckbox3", block("limitRotMinSpinbox")),
    gate("limitCheckbox4", block("limitRotMaxSpinbox")),
    # Flip primary axis, Reorient secondary axis
    row("", "PushButtonReverse", "PushButtonRotate90"),
    more(
        gate(
            "advancedOffsetCheckbox",
            row("offset1Label", "offset1Button"),
            row("offset2Label", "offset2Button"),
        ),
        # the view only: how the two mated parts stand out while the dialog is open
        row("isolateLabel2", "isolateType"),
        unless={"advancedOffsetCheckbox": False},
    ),
)

# ---------------------------------------------------------------------------------------- Insert
# Onshape's Insert: the search field, the list (this document's Part Studios first), and below
# it the way out for a part that is not listed. The two filters are preferences kept from one
# insert to the next: under "More", which opens by itself while one of them is not at its
# default (a list that hides what is not a part; sub-assemblies inserted flexible).
spec(
    "TaskAssemblyInsertLink",
    row("", "filterPartList"),
    block("partList"),
    row("label1", "openFileButton"),
    more(
        block("CheckBox_ShowOnlyParts"),
        block("CheckBox_RigidSubAsm"),
        unless={"CheckBox_ShowOnlyParts": False, "CheckBox_RigidSubAsm": True},
    ),
)

# ---------------------------------------------------- Linear pattern, Circular pattern (instances)
# Onshape's order: the instances, the direction (the axis) with its arrow, the distance (the
# angle), the count, Equal spacing (circular), Second direction (linear) with the same three
# rows. The names are given in AssemblyPattern.py; a circular pattern has no second direction and
# a linear one no Equal spacing (`?`).
spec(
    "TaskInstancePattern",
    # the button that makes the next picks instances, and the instances picked
    block("patternSeeds"),
    block("patternSeedsList"),
    # the button that makes the next pick the direction, what was picked, and Flip as the arrow
    row("", "patternDirection", "patternDirectionLabel", "flip:patternReversed"),
    row("patternAmountLabel", "patternAmount"),
    row("patternCountLabel", "patternCount"),
    block("?patternEqual"),
    # the dialog shows the second direction's box while its check box is ticked; the box is
    # never rebuilt, so its fields are rows like the first direction's
    gate(
        "?patternSecondDirection",
        row("", "?patternDirection2", "?patternDirection2Label", "flip:?patternReversed2"),
        row("?patternAmount2Label", "?patternAmount2"),
        row("?patternCount2Label", "?patternCount2"),
    ),
    # what is missing or failed, in red; empty while the pattern is whole
    block("patternMessage"),
)

# --------------------------------------------------------------------------------- Exploded view
spec(
    "TaskAssemblyCreateView",
    # the steps, each with its own field: the dialog builds the list's rows as steps are made
    block("stepList", label="=Explode steps"),
    # "Select a part" until a part is picked, then "Align Dragger" with its menu; the line
    # under it shows while the dialog waits for the feature to align to
    block("btnAlignDragger"),
    block("LabelAlignDragger"),
    block("btnRadialExplosion"),
    more(
        # a preference: a pick takes the whole part (on) or one solid of it
        block("CheckBox_PartsAsSingleSolid"),
        unless={"CheckBox_PartsAsSingleSolid": True},
    ),
)

# ----------------------------------------------------------------------------- Bill of materials
spec(
    "TaskAssemblyCreateBom",
    block("CheckBox_detailSubAssemblies"),
    block("CheckBox_detailParts"),
    block("CheckBox_onlyParts"),
    block("columnList", label="=Columns"),
    row("", "btnAddColumn", "btnExport", "helpButton"),
)

# ------------------------------------------------------------------------------------ Simulation
spec(
    "TaskAssemblyCreateSimulation",
    # the prescribed motions, with their add and remove buttons beside the caption
    row("=Motions", "AddButton", "RemoveButton"),
    block("motionList"),
    row("TimeStartLabel", "TimeStartSpinBox"),
    row("TimeEndLabel", "TimeEndSpinBox"),
    row("TimeStepOutputLabel", "TimeStepOutputSpinBox"),
    # Generate; saving the animation is offered once there is one
    row("", "RunKinematicsButton", "SaveAnimationButton"),
    # the player: the dialog shows its box once the simulation was generated
    row("FrameLabel", "frameSlider", "FrameTimeLabel"),
    row("", "StepBackwardButton", "PlayBackwardButton", "StopButton", "PlayForwardButton", "StepForwardButton"),
    row("FramesPerSecondLabel", "FramesPerSecondSpinBox"),
    more(
        row("GlobalErrorToleranceLabel", "GlobalErrorToleranceSpinBox"),
        unless={"GlobalErrorToleranceSpinBox": 1.0e-6},
    ),
)
