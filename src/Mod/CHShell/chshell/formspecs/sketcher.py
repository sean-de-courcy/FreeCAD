# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Sketcher's dialogs in the card: the sketch dialog and Validate Sketch.

The Sketcher has no other task dialog: a dimension's value, Text, Mirror, the rectangular array,
the polygon's sides and Reorient are windows of their own or fields at the cursor, and Attach
Sketch arms the sketch dialog's own Sketch plane field.

**The sketch dialog** is on screen for most of a day, so it stays as small as Onshape's: the
sketch's plane, one status line, the four check boxes in Onshape's order, and nothing folded
(every row is in daily use; a "More" button would be one more line than what it hides).

What stays as its dialog made it, and why:

- The tool's options (`SketcherGui::TaskSketcherTool`): the box is empty until a tool with
  options runs, and each tool fills it anew with its own widget, whose rows the tool's
  controller shows and hides. It stays below the form, hidden until its dialog shows it.
  (The box has no object name, so `keep` names it by its class. An engine that finds widgets
  by object name only folds the box away and, once a tool fills it, reports its controls as
  not placed: SketcherTests/TestCardFormSketcherGui.py, testAToolsOptionsShowUnderTheForm.)
- Under FreeCAD's keymap the Constraints and Elements lists and the advanced solver's box are in
  the dialog (Onshape's keymap opens them from the "..." button, in windows of their own): each
  is a list with a header of small controls, or a box of preferences, with a header that folds
  it. They stay below the form with their headers.
- The Sketch plane box (`rest`, at the top): its three widgets come in the order the form
  wants, and Attach Sketch finds the field by looking for it inside its box.
- What is left of the status box once its rows are out (`rest`): its menus. A menu is a window
  that is a child of the box, and a box the form had folded away would be taken for one that
  got new controls when its menu opens.
"""

from ..forms import block, drop, keep, more, rest, row, spec

# The sketch dialog (SketcherGui::TaskDlgEditSketch), keyed by a check box only it has
spec(
    "disableImprinting",
    # Onshape's keymap only (PartDesignGui::TaskSketchPlane): the plane, the red line of a plane
    # that is lost, the blue banner of a new sketch that waits for its plane. The box whole:
    # Attach Sketch arms the field by looking for it inside its box (armSketchPlaneField)
    rest("?fieldAttachmentSupport"),
    # the solver's message (empty while only freedoms are left), its link ("4 degrees of freedom",
    # which selects what is free), the link to the repeats that hold (Onshape's keymap, only while
    # there are any), then FreeCAD's keymap's Update and Settings buttons, or Onshape's keymap's
    # "..." (the lists, Update, the settings)
    row(
        "",
        "labelStatus",
        "labelStatusLink",
        "repeatedConstraintsLink",
        "manualUpdate",
        "TaskSolverMessages/settingsButton",
        "?sketchMoreButton",
    ),
    block("disableImprinting"),
    block("showConstraints"),
    block("showExpressions"),
    block("showErrors"),
    # the line the status widgets came from, empty now
    drop("TaskSolverMessages"),
    # below the form, as the dialog made them: the tool's options, then FreeCAD's keymap's boxes.
    # The tool's box has no name and nothing in it when the dialog opens: it is written as its
    # class, the way uic writes one.
    keep("?SketcherGui__TaskSketcherTool", "?comboBoxDefaultSolver", "?listWidgetConstraints", "?listWidgetElements"),
)

# Validate Sketch (SketcherGui::TaskSketcherValidation; Onshape has no such dialog): each check
# as one line, what it looks for and its Find and Fix, the most common trouble first. The
# dialog's group boxes carry these captions as their titles, which a row cannot take.
spec(
    "SketcherGui__TaskSketcherValidation",
    row("=Missing coincidences", "findButton", "fixButton"),
    row("SketcherGui__TaskSketcherValidation/label", "comboBoxTolerance"),
    block("checkBoxIgnoreConstruction"),
    row("=Invalid constraints", "findConstraint", "fixConstraint"),
    row("=Degenerate geometry", "findDegenerated", "fixDegenerated"),
    # "Highlight Troublesome Vertices": the open and the non-manifold ones
    block("highlightButton"),
    more(
        # a rescue for a sketch whose external links broke: it deletes constraints
        block("delConstrExtr"),
        # sketches from before FreeCAD 0.15
        row("=Reversed external geometry", "findReversed"),
        block("swapReversed"),
        row("=Orientation locking", "orientLockEnable", "orientLockDisable"),
    ),
)
