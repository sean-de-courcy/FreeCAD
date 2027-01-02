# SPDX-License-Identifier: LGPL-2.1-or-later
# ***************************************************************************
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************
"""The difference check at the open of a file saved by an older fork release (FreeCAD-CH ops#323
PR E1; notes/beta-compatibility.md 2.6 and notes/upgrade-check-e1.md in the ops repo).

A file whose `ForkRelease` is below this build's is recomputed at its open, and its results are
compared with the ones it was saved with (the shapes, properties and placements the file holds). If
they differ, a copy of the file as it was is kept in `legacy-before-<build>` beside it, the report
says what changed, and the document's `Meta` records it. `Application::openDocuments` calls the
three hooks below; `checkDocument(doc)` is the same check on a document already open (the gate's
pass 5).

The comparison is `CompatRecord`'s, the gate's own, at the gate's cross-platform tolerance, over the
results: shapes, references by geometry, sketch geometry, validity and placements. Names, the
reference solver's guess records and a sketch's degrees of freedom are left out (a naming migration
changes those by design), and so are other saved properties (a recompute changes no input). Objects touched for a reason other than the migration (saved
touched, a link stamp, an expression run at the restore, a shape that failed to restore, an edit by
`onDocumentRestored`), objects depending on another document's unsaved change or on a partially
loaded older document, and their dependants are listed as not compared. A frozen object is not
recomputed: it is listed too, and what depends on it is compared (ops#1528).

`FREECAD_COMPAT_CHECK=0` turns the check off (the gate's passes 1-4 set it)."""

import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import zipfile

import FreeCAD as App
import Part

import CompatLater
import CompatRecord

# What snapshot() answers Application::openDocuments
SKIP, CHECK, LEGACY = 0, 1, 2

# The beta, fork-0.7.0: files of earlier releases are not checked (decision 58)
BETA_RELEASE = 8

# The tag of each release number (ForkRelease.h), appended by the release routine (WORKFLOW 6). A
# number whose release was never tagged has the name of the release that brought its changes
RELEASE_TAGS = {
    8: "fork-0.7.0",
    9: "fork-0.8.1",
    10: "fork-0.9.0",
    11: "fork-0.10.0",
    12: "fork-1.0.0",
    13: "fork-1.0.1 to fork-1.0.3",
    14: "fork-1.0.4 to fork-1.0.10",
    15: "fork-2.0.0",
    16: "fork-2.1.0 to fork-2.2.0",
    17: "fork-2.3.0",
    18: "fork-2.4.0",
    19: "fork-2.4.1",
    20: "fork-2.4.2",
    21: "fork-2.4.5",
    22: "fork-2.4.5",
    23: "fork-2.4.5",
    24: "fork-2.4.6",
    25: "fork-2.4.7",
    26: "fork-2.4.8",
    27: "fork-2.4.9",
    28: "fork-2.4.10",
    29: "fork-2.4.11",
    30: "fork-2.4.12",
    31: "fork-2.4.13",
}

# Every type that refines its result: a change of refine itself can show in each of them, not only in
# those of the corpus models (testRefineChangesNameEveryRefiningType)
_REFINING = (
    "Part::Common",
    "Part::Cut",
    "Part::Fuse",
    "Part::MultiCommon",
    "Part::MultiFuse",
    "Part::Refine",
    "Part::Section",
    "PartDesign::AdditiveBox",
    "PartDesign::AdditiveCone",
    "PartDesign::AdditiveCylinder",
    "PartDesign::AdditiveEllipsoid",
    "PartDesign::AdditiveHelix",
    "PartDesign::AdditiveLoft",
    "PartDesign::AdditivePipe",
    "PartDesign::AdditivePrism",
    "PartDesign::AdditiveSphere",
    "PartDesign::AdditiveTorus",
    "PartDesign::AdditiveWedge",
    "PartDesign::Boolean",
    "PartDesign::Box",
    "PartDesign::Chamfer",
    "PartDesign::Cone",
    "PartDesign::CurvePattern",
    "PartDesign::Cylinder",
    "PartDesign::Defeaturing",
    "PartDesign::Draft",
    "PartDesign::DressUp",
    "PartDesign::Ellipsoid",
    "PartDesign::FaceLinearPattern",
    "PartDesign::FaceMirrored",
    "PartDesign::FacePattern",
    "PartDesign::FacePolarPattern",
    "PartDesign::FeatureAddSub",
    "PartDesign::FeatureAddSubPython",
    "PartDesign::FeatureAdditivePython",
    "PartDesign::FeatureApply",
    "PartDesign::FeatureExtrude",
    "PartDesign::FeaturePrimitive",
    "PartDesign::FeatureRefine",
    "PartDesign::FeatureRefinePython",
    "PartDesign::FeatureSubtractivePython",
    "PartDesign::Fillet",
    "PartDesign::Groove",
    "PartDesign::Helix",
    "PartDesign::Hole",
    "PartDesign::LinearPattern",
    "PartDesign::Loft",
    "PartDesign::Mirrored",
    "PartDesign::MultiTransform",
    "PartDesign::Pad",
    "PartDesign::Pipe",
    "PartDesign::Pocket",
    "PartDesign::PolarPattern",
    "PartDesign::Prism",
    "PartDesign::ProfileBased",
    "PartDesign::Revolution",
    "PartDesign::Scaled",
    "PartDesign::Sphere",
    "PartDesign::Split",
    "PartDesign::SubShapeBinder",
    "PartDesign::SubShapeBinderPython",
    "PartDesign::SubtractiveBox",
    "PartDesign::SubtractiveCone",
    "PartDesign::SubtractiveCylinder",
    "PartDesign::SubtractiveEllipsoid",
    "PartDesign::SubtractiveHelix",
    "PartDesign::SubtractiveLoft",
    "PartDesign::SubtractivePipe",
    "PartDesign::SubtractivePrism",
    "PartDesign::SubtractiveSphere",
    "PartDesign::SubtractiveTorus",
    "PartDesign::SubtractiveWedge",
    "PartDesign::Thickness",
    "PartDesign::Torus",
    "PartDesign::Transformed",
    "PartDesign::Wedge",
)

# The registry of result changes: one entry per change, added by the PR that makes it (a
# `compat-change` PR): {"release": the first release with it, "issue": "ops#n", "types": the object
# types whose results it changes, "text": what changed, for the user, "records": the names of the
# change's PartDesignTests/Compat/designed/<name>.delta.json, if it has any}. TestCompatCorpus's
# testDesignedChangesAreRegistered fails for a designed record no entry names (ops#1303)
# The types are those of the objects the PR's delta.json files record as changed, read from the
# corpus models (a Body is left out: its result is its tip's, and with it every difference in a
# Body would be explained); a change of refine has all of _REFINING
RESULT_CHANGES = [
    {
        "release": 17,
        "issue": "ops#1428",
        "types": _REFINING,
        "text": "refine joins a whole circle left in pieces into one edge, so chamfers and "
        "fillets on it are one exact face (fork PR 722)",
    },
    {
        "release": 17,
        "issue": "ops#1431",
        "types": ("Part::Fillet",),
        "text": "a fillet around a ring of lofts or planes that meet at hips is built as one round "
        "per edge with Onshape's creases, where OCCT's corner blends were loose or failed "
        "(Corner2Part on by default, fork PR 727)",
    },
    {
        "release": 16,
        "issue": "ops#1488",
        "types": _REFINING,
        "text": "refine merges the pieces of one elliptic-cylinder wall (an ellipse extruded off "
        "its normal) into one face, with fewer edges and vertices on it (fork PR 671)",
    },
    {
        "release": 18,
        "issue": "ops#1303",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::Fillet",
            "PartDesign::Pad",
            "PartDesign::Plane",
            "PartDesign::Pocket",
            "Sketcher::SketchObject",
        ),
        "text": "a reference to a planar face that a coplanar face split no longer counts a face "
        "whose outline only touches the old one as one of its pieces (fork PR 728)",
    },
    {
        "release": 18,
        "issue": "ops#1303",
        "types": ("PartDesign::FeatureAdditivePython",),
        "text": "Thicken makes one end wall per smooth boundary curve, as Onshape does, instead of "
        "one wall per piece of it (fork PR 730)",
    },
    {
        "release": 18,
        "issue": "ops#1385",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::Fillet",
            "PartDesign::Pad",
            "PartDesign::Plane",
            "PartDesign::Pocket",
            "Sketcher::SketchObject",
        ),
        "records": ("ExpressionEditVeto",),
        "text": "under a naming migration, a reference to a feature that an expression moved "
        "after the open breaks, as on a normal open, instead of binding to whatever now sits at "
        "its old place: pick it again (fork PR 731)",
    },
    {
        "release": 18,
        "issue": "ops#1464",
        "types": ("Sketcher::SketchObject",),
        "records": ("ArcToCircle",),
        "text": "a sketch that projected one arc of a circle, which a refine now fuses into the "
        "whole circle, builds again: the arc continues as the circle; a constraint on the arc's "
        "ends, middle, length or span still breaks the sketch (fork PR 732)",
    },
    {
        "release": 18,
        "issue": "ops#1464",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::Fillet",
            "PartDesign::Groove",
            "PartDesign::Revolution",
            "Sketcher::SketchObject",
        ),
        "records": ("OrderedTwinRejoin",),
        "text": "an edge reference to one piece of an edge that a refine now joins back into one "
        "resolves, with a warning, to the whole edge, where it was broken (fork PR 736)",
    },
    {
        "release": 18,
        "issue": "ops#1470",
        "types": (
            "PartDesign::CurvePattern",
            "PartDesign::FeatureApply",
            "PartDesign::LinearPattern",
            "PartDesign::Mirrored",
            "PartDesign::MultiTransform",
            "PartDesign::PolarPattern",
            "PartDesign::Scaled",
        ),
        "records": ("PiecesAncestry",),
        "text": "a split whose piece lost every name that told it from its siblings (a sketch edit "
        "renamed them) keeps its pieces instead of failing them all; a file saved in the failing "
        "state recomputes into its pieces (fork PR 739)",
    },
    {
        "release": 18,
        "issue": "ops#1471",
        "types": ("Part::Chamfer", "Part::Fillet", "PartDesign::Chamfer", "PartDesign::Fillet"),
        "records": ("FilletTouchSplit",),
        "text": "where a fillet's or chamfer's band edge touches another edge of a planar face "
        "within the modelling tolerance, the result always has the touch's vertex (both edges "
        "split there), so the features after it no longer renumber with last-bit noise; a saved "
        "reference to the whole edge there becomes a missing reference: pick one of the two "
        "pieces (fork PR 741)",
    },
    {
        "release": 18,
        "issue": "ops#1453",
        "types": ("Sketcher::SketchObject",),
        "records": ("TangentHeldPoint",),
        "text": "a tangency at a point the two curves already share is no longer counted as "
        "redundant: the sketch's degrees of freedom and redundant list change, and its edits "
        "solve exactly instead of drifting (fork PR 742)",
    },
    {
        "release": 18,
        "issue": "ops#1472",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::Fillet",
            "PartDesign::Groove",
            "PartDesign::Revolution",
            "Sketcher::SketchObject",
        ),
        "records": ("RimTwinEnds",),
        "text": "an edge reference to one piece of a split edge whose pieces a refine named anew "
        "resolves, with a warning, to the piece at the saved place between the same end faces, "
        "where it was broken (fork PR 745)",
    },
    {
        "release": 18,
        "issue": "ops#1471",
        "types": ("Part::Chamfer", "Part::Fillet", "PartDesign::Chamfer", "PartDesign::Fillet"),
        "records": ("FilletTouchCanonicalNames",),
        "text": "a fillet's or chamfer's touch is cut before the result is named, so the touch's "
        "vertex and edge pieces get one set of names; a feature saved on a half-edge the earlier "
        "repair named there opens Invalid (\"Ambiguous edge reference\"): pick its edge again. "
        "Also: a raw result that was invalid can now fail, or switch silently from the "
        "construction to the cut shape, where a refusal check now runs; a PartDesign Chamfer "
        "whose touch is 1e-9 mm off now builds where it failed; makeFillet and makeChamfer "
        "number their edges and vertices differently for touches up to 1e-7 mm apart; a touch "
        "may be two crossings up to 1e-5 mm apart, its vertex tolerance up to 100 times the "
        "modelling tolerance. Silent to a user: where the kernel splits the touch itself the "
        "band's two pieces can carry each other's names, and the rolling-ball correction is not "
        "applied at a touch (a report-view warning only) (fork PR 749)",
    },
    {
        "release": 18,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "records": ("ExternalSideFromFrame",),
        "text": "a signed distance or tangency to projected geometry keeps its side when the "
        "source only moved (turned past 90 degrees or over, or the sketch turned over), where "
        "it could mirror across the edge or fail to solve; only for links added since the file "
        "was opened: saved links keep the earlier rule until added again (fork PR 752)",
    },
    {
        "release": 18,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "records": ("ExternalLineageSaved",),
        "text": "a sketch saves, per trusted projected edge, what it last read of the source "
        "(ExternalLineage), so a signed dimension keeps its side after the file is reopened "
        "too; files saved before keep the earlier rule until the link is added again (fork PR "
        "753)",
    },
    {
        "release": 18,
        "issue": "ops#1479",
        "types": (
            "Part::Extrusion",
            "Part::Revolution",
            "PartDesign::FeaturePython",
            "Sketcher::SketchObject",
        ),
        "records": ("DatumElementShape",),
        "text": "a datum line read as a shape (an extrusion's direction, a revolution's axis) "
        "gives its own direction; before, the first line read in a session gave its direction "
        "to the later ones until a restart (fork PR 760)",
    },
    {
        "release": 18,
        "issue": "ops#1471",
        "types": ("Part::Chamfer", "Part::Fillet", "PartDesign::Chamfer", "PartDesign::Fillet"),
        "records": ("FilletTouchBand",),
        "text": "a fillet or chamfer whose band edge touches a hole's circle on the same face "
        "within the modelling tolerance builds, in the form of an exact touch, where it failed "
        "(\"Resulting shape is invalid\" or \"not at the limit\") (fork PR 769)",
    },
    {
        "release": 19,
        "issue": "ops#1355",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::Fillet",
            "PartDesign::Groove",
            "PartDesign::Line",
            "PartDesign::Pad",
            "PartDesign::Plane",
            "PartDesign::Pocket",
            "PartDesign::Point",
            "PartDesign::Revolution",
            "Sketcher::SketchObject",
        ),
        "records": ("SiblingPicks",),
        "text": "a reference to a face or edge whose sketch entity was deleted breaks and lists "
        "the candidates, as in Onshape, instead of moving to another entity of the same sketch "
        "that was there before: pick it again (fork PR 672)",
    },
    {
        "release": 19,
        "issue": "ops#1381",
        "types": ("App::FeaturePython",),
        "text": "a joint picked on a face's circle or edge keeps that edge when the part's faces "
        "and edges renumber; a joint saved before returns to the edge it was picked on, and its "
        "part moves there (fork PR 750)",
    },
    {
        "release": 19,
        "issue": "ops#1303",
        "types": ("PartDesign::AdditivePipe", "PartDesign::SubtractivePipe"),
        "records": ("PipeSlidProfileBehind",),
        "text": "a sweep whose profile sits a little before the start of a curved path is "
        "carried rigidly, as Onshape does, where it failed (fork PR 772)",
    },
    {
        "release": 19,
        "issue": "ops#1385",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::Fillet",
            "PartDesign::Pad",
            "PartDesign::Plane",
            "PartDesign::Pocket",
            "Sketcher::SketchObject",
        ),
        "text": "when an older file's element names are updated at its open, references to the "
        "corners and rounds of a fillet that didn't change are kept, where they were reported "
        "broken (fork PR 774)",
    },
    {
        "release": 19,
        "issue": "ops#1303",
        "types": ("PartDesign::AdditivePipe", "PartDesign::SubtractivePipe"),
        "records": ("PipeSlidProfileAhead",),
        "text": "a 'Right corner' sweep whose profile sits a little past the start of a curved "
        "path builds through the corner, up to Onshape's size limit, where it refused (fork PR "
        "776)",
    },
    {
        "release": 19,
        "issue": "ops#1471",
        "types": ("PartDesign::Chamfer", "PartDesign::Fillet"),
        "records": ("FilletToldApartPieces",),
        "text": "a fillet or chamfer on a generated edge that an edit split into pieces told "
        "apart only by their ends takes every piece, with a warning, where it lost the edge; an "
        "edge split so and later both moved and made whole again breaks, where it was followed "
        "(fork PR 781)",
    },
    {
        "release": 19,
        "issue": "ops#1471",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("FilletOverAnEarlierRound",),
        "text": "a fillet whose round runs over an earlier round's face, past their tangent "
        "edge, builds as one fillet on both edges does, where it was refused (fork PR 781)",
    },
    {
        "release": 19,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "text": "two of a sketch's own lines held Parallel (or Perpendicular) but drawn at exactly "
        "the other right angle are turned and solved, where the constraint was left out with a "
        "warning and the lines stayed as drawn; a sketch with such a pair that has a projected "
        "line is not changed (fork PRs 782 and 811)",
    },
    {
        "release": 19,
        "issue": "ops#1471",
        "types": ("PartDesign::Fillet",),
        "records": ("FilletNudgedRunOn",),
        "text": "a fillet with tangent propagation off on a hollow arc that crosses its straight "
        "neighbour by a hair runs on along the arc, where it failed (\"Tangent propagation "
        "off\") (fork PR 786)",
    },
    {
        "release": 19,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "text": "a sketch with a partly dependent constraint (a two-row Coincident at a tangent or "
        "along the axes) is no longer called conflicting when it solves: it keeps every "
        "constraint, and an edited dimension moves the geometry instead of being left out "
        "(fork PR 801)",
    },
    {
        "release": 19,
        "issue": "ops#1497",
        "types": (
            "PartDesign::CoordinateSystem",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "Sketcher::SketchObject",
        ),
        "records": ("LoneCrossingMoved",),
        "text": "a reference to the vertex where an edge goes through a face follows that vertex "
        "when it moved, with a warning, where it broke and its sketch kept the old place; a file "
        "saved with it broken resolves it when opened (fork PR 805)",
    },
    {
        "release": 22,
        "issue": "ops#1497",
        "types": ("Sketcher::SketchObject",),
        "records": ("LoneCrossingQuiet",),
        "text": "in a PartDesign Body, a sketch's reference to the vertex where a straight edge goes "
        "through a flat face follows that vertex without a warning when it moved by less than the "
        "edges at it are long: only one such vertex can exist (ops#1497)",
    },
    {
        "release": 22,
        "issue": "ops#1455",
        "types": (
            "PartDesign::CoordinateSystem",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "Sketcher::SketchObject",
        ),
        "records": ("LoneCrossingCorner",),
        "text": "a reference to the vertex where an edge goes through a round face, or to a binder of "
        "such a vertex alone, follows that vertex when it moved, with a warning, where it broke and "
        "its sketch kept the old place; the edge's other crossing under the same name still breaks "
        "it (ops#1455)",
    },
    {
        "release": 23,
        "issue": "ops#1552",
        "types": (
            "PartDesign::Boolean",
            "PartDesign::Chamfer",
            "PartDesign::Draft",
            "PartDesign::Fillet",
            "PartDesign::Thickness",
            "Sketcher::SketchObject",
        ),
        "records": ("RepairedToolNames",),
        "text": "a boolean that has to repair a tool keeps the names of the faces the repair leaves "
        "as they were, so a value typed back brings the old names back; a reference saved on a "
        "name the repair had changed stays on the same edge or face, with a warning until the "
        "guess is accepted or the reference picked again; a lost reference to a B-spline face can "
        "be found again by its surface",
    },
    {
        "release": 22,
        "issue": "ops#1546",
        "types": (
            "PartDesign::CoordinateSystem",
            "PartDesign::Draft",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::Thickness",
            "Sketcher::SketchObject",
        ),
        "records": ("EdgeMadeFaceTurned",),
        "text": "a reference to a face that a boolean named from its edges no longer goes "
        "silently to the neighbouring face when an edit gives that one the name: it goes "
        "to the flat face that covers the old one, with a warning; a face that turned or "
        "became another kind of surface keeps the reference, with a warning",
    },
    {
        "release": 19,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "text": "a sketch whose repeated constraint (a Coincident that repeats a circle) left a "
        "corner a hair off is no longer solved around with a warning: it keeps every "
        "constraint, and an edited dimension moves the geometry (fork PR 807)",
    },
    {
        "release": 20,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "text": "an edit no longer opens a profile corner that met without a constraint when the "
        "matching corner of the mirrored side has one, if the sizes allow a closed profile "
        "(fork PR 814)",
    },
    {
        "release": 20,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "text": "a sketch with repeated constraints whose solve failed after a larger edit, though a "
        "solution exists, is no longer solved around with a warning: it keeps every constraint "
        "and follows the edit (fork PR 818)",
    },
    {
        "release": 20,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "text": "two lines drawn at exactly the wrong right angle for their Parallel or Perpendicular "
        "are turned to the side Onshape takes and keep their lengths, and a line held to a Pad's or "
        "Pocket's edge that turned exactly 90 or 270 degrees follows it instead of staying as drawn "
        "with a warning, except on the sides of a rectangle drawn as a loop (fork PR 817)",
    },
    {
        "release": 20,
        "issue": "ops#1254",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("UnderOverhangRemovalSolids",),
        "text": "a fillet along a free-form edge that ends under an overhang builds where it "
        "failed by numerical chance, because the cut that finds what the round removes "
        "also gave back the part itself (fork PR 810)",
    },
    {
        "release": 20,
        "issue": "ops#1254",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("UnderOverhangFuzzyRemoval",),
        "text": "a fillet along a free-form edge that ends under an overhang builds where it "
        "failed because the exact cut missed part of what the round removes: that cut "
        "runs again with a fuzzy value of at most 1e-5 mm (fork PR 810)",
    },
    {
        "release": 20,
        "issue": "ops#1471",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("FilletLensEnd",),
        "text": "a fillet on an arc whose circle bulges past a wall by a hair, as an edited "
        "clearance makes, ends on the overhang beside that wall, as Onshape's, where it "
        "failed or, in Part, ended on the wall (fork PR 808)",
    },
    {
        "release": 21,
        "issue": "ops#1471",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("FilletFlushEndOverSlightCorner",),
        "text": "a fillet at a wall's foot that ends flush on the border of the floor also builds "
        "where the picked edges bend slightly (under 5.7 degrees), where it was refused "
        "(\"an end face parallel to the edge\") (fork PR 848)",
    },
    {
        "release": 20,
        "issue": "ops#1455",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "Part::Sweep",
            "PartDesign::AdditivePipe",
            "PartDesign::Chamfer",
            "PartDesign::CoordinateSystem",
            "PartDesign::Fillet",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::SubShapeBinder",
            "PartDesign::SubtractivePipe",
            "Sketcher::SketchObject",
        ),
        "records": ("CutEdgeRejoined",),
        "text": "a reference to one piece of an edge that a cut had split takes the whole edge, "
        "with a warning, when the cut is moved away and the edge is in one piece again, where it "
        "broke; the piece comes back with the cut (fork PR 820)",
    },
    {
        "release": 20,
        "issue": "ops#1523",
        "types": ("Sketcher::SketchObject",),
        "records": ("EdgeThroughZero",),
        "text": "an edited dimension that would turn round an edge with an Angle keeps that edge's "
        "length and moves what is free, where the edge collapsed to almost nothing or the edit was "
        "refused (ops#1523)",
    },
    {
        "release": 21,
        "issue": "ops#1471",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("LipRoundPastLedgeSeam",),
        "text": "a fillet on a lip lower than its radius, whose piece past the lip meets the next "
        "face's edge at their common corner only, builds where it was refused as cut off in front "
        "of another wall; and a fillet beside a free-form face is no longer refused as filling a "
        "recess when both cuts that check it failed (fork PR 848)",
    },
    {
        "release": 21,
        "issue": "ops#1471",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("OverhangCutSurplus",),
        "text": "a fillet along a free-form edge that ends under an overhang builds where it still "
        "failed after the part its cut gave back was left out: every Boolean of that round runs "
        "again with a fuzzy value of 1e-5 or 1e-4 mm (fork PR 848)",
    },
    {
        "release": 21,
        "issue": "ops#1455",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "Part::Sweep",
            "PartDesign::AdditivePipe",
            "PartDesign::Chamfer",
            "PartDesign::CoordinateSystem",
            "PartDesign::Fillet",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::SubShapeBinder",
            "PartDesign::SubtractivePipe",
            "Sketcher::SketchObject",
        ),
        "records": ("RegionGrownPick",),
        "text": "a reference to an edge between a body's face and a pad's cap keeps that edge when "
        "the pad's sketch region gains an edge (a line split in two), where it broke or was found "
        "by its place with a warning (fork PR 828)",
    },
    {
        "release": 21,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "records": ("PieceBorderMoved",),
        "text": "a sketch's reference to one piece of an edge that a cut left in pieces keeps the "
        "piece, with a warning, when the border to the next piece moves into it, where it broke "
        "(fork PR 847)",
    },
    {
        "release": 21,
        "issue": "ops#1509",
        "types": ("Sketcher::SketchObject",),
        "text": "a fully constrained sketch whose references all turn together, by 60 degrees or more "
        "in one edit, turns with them; an arc or a line could land on the mirrored side of its "
        "reference with no message. One whose solve failed after any common turn or shift is carried "
        "too. Not carried: a sketch with a figure at a distance straight from a reference's point "
        "(ops#1509, fork PR 819)",
    },
    {
        "release": 23,
        "issue": "ops#1531",
        "types": ("Sketcher::SketchObject",),
        "records": ("RedrawnLineSide",),
        "text": "a dimension or tangency to a projected line keeps its side when the line's own sketch "
        "or solid turns it by 90 degrees or more, or the plate it bounds is turned over by its "
        "sketch; the figure went to the other side of the line with no message. It needs the "
        "names of the line's ends, which a sketch saves from its next recompute on; without "
        "them it is solved as before (ops#1531)",
    },
    {
        "release": 21,
        "issue": "ops#1471",
        "types": ("Sketcher::SketchObject",),
        "records": ("TangentAtHeldPoint",),
        "text": "a circle or arc held through a point that lies on the line or circle it is tangent "
        "to touches it at that point after an edit, where it came back up to some micrometres "
        "across it with a warning; the tangency is no longer listed as redundant, and one that is met "
        "as saved, though not at the point, is solved as before (ops#1471)",
    },
    {
        "release": 23,
        "issue": "ops#1557",
        "types": ("Sketcher::SketchObject",),
        "records": ("HeldAsSaved",),
        "text": "a sketch saved with constraints left out keeps its drawing, with a warning that says "
        "how to apply them, until something it depends on is changed (ops#1557)",
    },
    {
        "release": 21,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "records": ("WidestPoint",),
        "text": "a sketch whose lines end where an arc or circle is widest follows that circle when it "
        "moves along the lines, or grows past them, where the sketch was called a conflict and "
        "solved around with a warning (ops#1455, train 12)",
    },
    {
        "release": 22,
        "issue": "ops#1523",
        "types": ("Sketcher::SketchObject",),
        "records": ("TurnedEdge",),
        "text": "an edited dimension that takes the ends of an edge with an Angle past each other turns "
        "that edge round and leaves the rest where it is, as Onshape does, where the edge kept its "
        "length and something else moved; the Angle keeps its value. An older build doesn't know "
        "the turned Angle (ops#1523)",
    },
    {
        "release": 22,
        "issue": "ops#1547",
        "types": ("Sketcher::SketchObject",),
        "records": ("LongArcEdgeOn",),
        "text": "the used line of an arc over half a turn, seen edge-on, spans the arc, where it lay "
        "at the arc's opening; what is tied to either end of that line moves with it (ops#1547)",
    },
    {
        "release": 23,
        "issue": "ops#1539",
        "types": ("Sketcher::SketchObject",),
        "records": ("ShrunkCircle",),
        "text": "a circle that touches a line keeps its size and its side when an edit moves the line past "
        "its centre and nothing decides its radius; it shrank to a point, or nearly, with no "
        "message (ops#1539)",
    },
    {
        "release": 23,
        "issue": "ops#1486",
        "types": ("Sketcher::SketchObject",),
        "records": ("TurnedLineAtUsedEdge",),
        "text": "a sketch line held parallel or perpendicular to a used edge that an edit turns by "
        "a right angle goes along with the edge where the edge's direction is known; where "
        "it is not, the line keeps its direction, that constraint is left out and the "
        "sketch says so, or the sketch says which line may have turned the wrong way. "
        "Before, the line could turn to either side with no message (ops#1486)",
    },
    {
        "release": 23,
        "issue": "ops#1549",
        "types": (
            "PartDesign::CoordinateSystem",
            "PartDesign::Draft",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::Thickness",
            "Sketcher::SketchObject",
        ),
        "records": ("TurnedPartReferences",),
        "text": "references to faces and edges of a symmetric part that an edit turns are judged "
        "the same in every session. Before, when a reference to a Part shape had been made "
        "or read before PartDesign was loaded, they could stay at the old place on the "
        "turned part with no message, until FreeCAD was started again (ops#1549)",
    },
    {
        "release": 24,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "records": ("EndsPass",),
        "text": "an edited dimension that takes the ends of a line past each other turns that "
        "line round also where only a distance to the line fixes its side; the dimension was left out "
        "with a warning and the figure stayed as it was (ops#1455)",
    },
    {
        "release": 24,
        "issue": "ops#1557",
        "types": ("Sketcher::SketchObject",),
        "records": ("TouchingEnds",),
        "text": "an end held where a circle or arc only touches a line or another arc lies on the touching "
        "point after an edit, where it came out up to about 0.0005 mm beside it: a profile whose "
        "ends meet there without being joined stays closed, and a fillet as wide as the face "
        "beside it builds (ops#1557, ops#1561)",
    },
    {
        "release": 24,
        "issue": "ops#1570",
        "types": ("Sketcher::SketchObject",),
        "records": ("TurnedOverAfterUndo",),
        "text": "a sketch figure dimensioned to a projected edge goes along when the edge's part is "
        "turned over after an undo, a redo or a cancelled step, where it could end up on the "
        "other side of the edge with no message (ops#1570)",
    },
    {
        "release": 24,
        "issue": "ops#1560",
        "types": (
            "PartDesign::Fillet",
            "PartDesign::Point",
            "PartDesign::SubShapeBinder",
            "Sketcher::SketchObject",
        ),
        "records": ("SoleRimPiece",),
        "text": "a reference to a piece of a cut circle's edge is kept when an edit changes "
        "the circle's size or place, if the piece is the only edge between its two "
        "faces, or the only edge of its shape, and still covers about the same stretch "
        "of the circle. It can still break, with a message, where another step splits "
        "one of those faces, or where the edit changes which faces it was merged from. "
        "Before, the reference broke with an error, or in a sketch with a warning. In "
        "an older file this holds once it has been opened in this release and nothing "
        "in it is left to recompute (ops#1560)",
    },
    {
        "release": 24,
        "issue": "ops#1551",
        "types": ("Sketcher::SketchObject",),
        "records": ("ValueBack",),
        "text": "a dimension changed and set back while the file is open, or a used line turned and "
        "turned back, gives the sketch the figure it had, and so the features after it, "
        "unless a curve or a constraint was added, deleted or moved by hand in between. "
        "Before, a free part could stay moved, or the figure end on the other side of a point "
        "or a line. Opening or recomputing a file changes nothing, and a sketch saved on the "
        "wrong side stays as it is (ops#1551)",
    },
    {
        "release": 25,
        "issue": "ops#1545",
        "types": (
            "PartDesign::CoordinateSystem",
            "PartDesign::Draft",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::Thickness",
            "Sketcher::SketchObject",
        ),
        "records": ("FaceBySource",),
        "text": "a cut can leave a trimmed face without saying which face it came from; its name is "
        "then made from its edges, and a reference to it broke as soon as an edit trimmed "
        "the face or no longer did. A reference to a flat face that would break is now also "
        "looked for by the name of the face it came from, and stays when exactly one face "
        "on the same plane and sharing a part with the old face has it (ops#1545)",
    },
    {
        "release": 25,
        "issue": "ops#1545",
        "types": (
            "PartDesign::CoordinateSystem",
            "PartDesign::Draft",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::Thickness",
            "Sketcher::SketchObject",
        ),
        "records": ("ConfirmedGuess",),
        "text": "a reference to a flat face that was found by its geometry after an edit has no "
        "warning any more where the face is also the only one with the name of the face the "
        "reference was made on, or of its source, on the same plane and at the same place "
        "(ops#1545)",
    },
    {
        "release": 25,
        "issue": "ops#1568",
        "types": (
            "PartDesign::CoordinateSystem",
            "PartDesign::Draft",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::Thickness",
            "Sketcher::SketchObject",
        ),
        "records": ("SplitFacePiece",),
        "text": "when a cut had split a face and an edit leaves only one of the pieces, a reference "
        "to that piece stays on it, and one to a piece that is gone breaks: before, both "
        "broke, or on an imported solid the second went to the other piece without a "
        "message. Where flat pieces join, a reference stays on the joined face and returns "
        "to its piece when they part again; a warning shows only where the face left can be "
        "another piece. On a curved face, such as the wall of a bore that a Part boolean had "
        "cut in two, a reference to a piece breaks with a message where the pieces join, also "
        "where an earlier version kept one of them on the whole wall, and comes back when they "
        "part again (ops#1568)",
    },
    {
        "release": 25,
        "issue": "ops#1565",
        "types": ("PartDesign::Revolution",),
        "records": ("ThreadEndFuse",),
        "text": "a revolution that adds material and failed because its fuse with the body lost "
        "volume or was given up by the geometry kernel is built, where the same fuse "
        "without a tolerance gives one sound solid: the rounded end of a thread on a large "
        "ring, for instance. A revolution that was built before does not change (ops#1565)",
    },
    {
        "release": 25,
        "issue": "ops#1563",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "Part::Sweep",
            "PartDesign::AdditivePipe",
            "PartDesign::Chamfer",
            "PartDesign::CoordinateSystem",
            "PartDesign::Fillet",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::SubShapeBinder",
            "PartDesign::SubtractivePipe",
            "Sketcher::SketchObject",
        ),
        "records": ("FlushPocketCorner",),
        "text": "when a pocket that ended exactly at the part's far side is made deeper, a "
        "reference to a corner or edge of its far end stays on it; before, it broke "
        "(ops#1563)",
    },
    {
        "release": 25,
        "issue": "ops#1576",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "Part::Sweep",
            "PartDesign::AdditivePipe",
            "PartDesign::Chamfer",
            "PartDesign::CoordinateSystem",
            "PartDesign::Fillet",
            "PartDesign::Line",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::SubShapeBinder",
            "PartDesign::SubtractivePipe",
            "Sketcher::SketchObject",
        ),
        "records": ("JoinedHalvesInSketch",),
        "text": "a reference to one piece of a cut edge comes back to its piece when an edit joins "
        "the pieces and a later one parts them, also at another size, where it broke. "
        "Where the new piece can't be told by its name, the reference is a guess with a "
        "warning, or it breaks with a message. A sketch that uses several of the pieces "
        "keeps the lines and constraints of each; before, they were lost for good. Opening "
        "or recomputing a file changes nothing, and lines saved as lost stay lost (ops#1576)",
    },
    {
        "release": 25,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "records": ("TurnBesideTouchingEnd",),
        "text": "an edited dimension that takes the ends of a line past each other turns that line "
        "round also in a sketch where another line or arc ends on the point where two curves "
        "only touch; the dimension was left out with a warning and the figure stayed as it "
        "was. Opening a file changes nothing, and neither does a recompute, unless it gives a"
        " dimension a new value, as an expression can (ops#1455)",
    },
    {
        "release": 25,
        "issue": "ops#1574",
        "types": ("Sketcher::SketchObject",),
        "records": ("ExternalSideAfterResize",),
        "text": "a sketch figure dimensioned to a projected edge goes along when the edge's "
        "part is turned over after, or together with, a change of its size, where it "
        "could end up on the other side of the edge; where the side can't be told, "
        "its constraint gets a mark and the sketch a warning (ops#1574)",
    },
    {
        "release": 26,
        "issue": "ops#1455",
        "types": ("Sketcher::SketchObject",),
        "records": ("LoosePoint",),
        "text": "an edited dimension that takes a corner past a point where the line was split "
        "now moves that point along the line; the dimension was left out with a warning and "
        "the figure stayed as it was (ops#1455)",
    },
    {
        "release": 26,
        "issue": "ops#1584",
        "types": ("PartDesign::Chamfer", "PartDesign::Fillet"),
        "records": ("PickComesBack",),
        "text": "a fillet or chamfer has a straight or arc edge again that another feature made a little "
        "longer at an edit, when the value is set back; the edge was lost (Missing edge "
        "reference). It stays lost where another edge now lies wholly in the longer edge's place. In a "
        "file saved with such an edge lost, the feature has it again once it is recomputed "
        "(ops#1584)",
    },
    {
        "release": 26,
        "issue": "ops#1540",
        "types": (
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::Chamfer",
            "PartDesign::CoordinateSystem",
            "PartDesign::Fillet",
            "PartDesign::Groove",
            "PartDesign::Line",
            "PartDesign::Pad",
            "PartDesign::Plane",
            "PartDesign::Pocket",
            "PartDesign::Point",
            "PartDesign::Revolution",
            "Sketcher::SketchObject",
        ),
        "records": ("RenamedFaceEdge",),
        "text": "a reference to a straight edge between two flat faces at an angle, or two of "
        "different kinds (a flat and a round one) that run smoothly into each other, is kept when a cut is moved so that one of the two faces gets "
        "a new name, if the edge still covers all of its old stretch. Before, the reference broke with an error. An edge that got shorter still "
        "breaks. Opening a file changes nothing but a reference saved broken this way, which can "
        "come back at its next recompute (ops#1540)",
    },
    {
        "release": 26,
        "issue": "ops#1586",
        "types": ("Sketcher::SketchObject",),
        "records": ("SplitArc",),
        "text": "an edited dimension that takes an arc's end past a point where the arc was split "
        "now moves that point along the arc; the pieces lay over each other, without a message. "
        "Where the point can't move, the dimension is left out with a warning (ops#1586)",
    },
    {
        "release": 26,
        "issue": "ops#1586",
        "types": ("Sketcher::SketchObject",),
        "records": ("LineCrossing",),
        "text": "a line that ends on a circle or an arc stays on its side of it when an edited "
        "dimension resizes or moves the curve past that end; the end could jump to the far side, "
        "without a message. The first edit after opening a file can still do that (ops#1586)",
    },
    {
        "release": 26,
        "issue": "ops#1590",
        "types": ("Sketcher::SketchObject",),
        "records": ("SideTurns",),
        "text": "a level or upright line with a fixed length keeps its drawn direction when a "
        "dimension is edited, where the sketch has a figure like that; it could come out turned "
        "round, without a message (ops#1590)",
    },
    {
        "release": 26,
        "issue": "ops#1579",
        "types": ("App::FeaturePython", "App::Link", "App::Part", "Assembly::AssemblyLink"),
        "records": ("JointHoldsInWindow",),
        "text": "in a file saved without a window, such as a transferred assembly, the joints hold "
        "their parts again once it is opened in the window; before, they turned invalid there and "
        "held nothing. Parts that were left out of place can move to where their joints hold them "
        "(ops#1579)",
    },
    {
        "release": 27,
        "issue": "ops#1606",
        "types": (
            "App::FeaturePython",
            "PartDesign::Draft",
            "PartDesign::Mirrored",
            "PartDesign::SubShapeBinder",
            "Sketcher::SketchObject",
        ),
        "records": ("PieceSplitAgain",),
        "text": "a binder, a joint, a mirror plane or another reference to one face that is a piece of a "
        "split face, and had gone over to the one face left when the other pieces went or joined it, "
        "looks for its own piece when an edit splits that face again, and has a warning where that is "
        "not surely the old one. Before, it broke, or went to the piece at the old place with a "
        "warning; it still does where its own piece is not found. What is attached to such a face, and "
        "a face picked for a draft or a thickness, does not change. Opening a file changes nothing, but "
        "a reference saved broken this way can come back at its next recompute (ops#1606)",
    },
    {
        "release": 27,
        "issue": "ops#1601",
        "types": ("Sketcher::SketchObject",),
        "records": ("FollowingConstraint",),
        "text": "in some sketches where a constraint already follows from the others, as Trim and "
        "Split can leave, a dimension edited by hand or by a formula now moves the figure, "
        "where it was left out as a conflict with a warning; in others it is still left out, "
        "as before. A true contradiction is refused and named as before. Opening or "
        "recomputing a file changes nothing, and a sketch saved with such an edit left out "
        "stays as it is, also when the same value is typed again (ops#1612; ops#1601)",
    },
    {
        "release": 28,
        "issue": "ops#1605",
        "types": (
            "App::FeaturePython",
            "Part::Chamfer",
            "Part::Fillet",
            "PartDesign::AdditivePipe",
            "PartDesign::Chamfer",
            "PartDesign::CoordinateSystem",
            "PartDesign::Draft",
            "PartDesign::Fillet",
            "PartDesign::Line",
            "PartDesign::Mirrored",
            "PartDesign::Plane",
            "PartDesign::Point",
            "PartDesign::SubShapeBinder",
            "PartDesign::SubtractivePipe",
            "PartDesign::Thickness",
            "Sketcher::SketchObject",
        ),
        "records": ("MergedEdgeOwnName",),
        "text": "a reference to an edge or a face that an edit merges with another feature's along the same "
        "line or plane stays with its own feature's when the two separate again. Before, it could be "
        "lost with 'moved and ... sits where it was', or go along with the other feature's. Opening a "
        "file changes nothing; a reference already saved under the other feature's name stays as it is "
        "(ops#1605)",
    },
    {
        "release": 28,
        "issue": "ops#1602",
        "types": ("Sketcher::SketchObject",),
        "records": ("EditAfterRefusal",),
        "text": "a large change of a dimension right after a refused edit is reached in steps, as without "
        "that refusal, in most sketches; it was left out with a warning, too (ops#1602)",
    },
    {
        "release": 28,
        "issue": "ops#1604",
        "types": ("Sketcher::SketchObject",),
        "records": ("EditJumps",),
        "text": "when a dimension of a fully constrained sketch is changed, a part of the sketch that the "
        "change need not move, such as the joint of two arcs or a tooth drawn close to its mirror "
        "image, stays where it is. It could end up at its mirror image without a message, with "
        "every dimension met. A file opens as it was saved: a part that has already gone to its "
        "mirror image stays there (ops#1604)",
    },
    {
        "release": 28,
        "issue": "ops#1554",
        "types": ("Sketcher::SketchObject",),
        "records": ("FirstEditAfterOpening",),
        "text": "the first dimension edited after opening a file gives what the same edit gives in the "
        "session that saved it; it could be left out with a warning, or put a line's end on the "
        "other side of its circle. That holds for the edits of ops#1601 too, whose first one after opening was "
        "still left out in release 27. Not where geometry the sketch uses moves in the same recompute: that "
        "goes as before (ops#1554)",
    },
    {
        "release": 29,
        "issue": "ops#1595",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("FullRoundFillet",),
        "text": "a fillet of constant radius on a wall twice the radius wide to within rounding, where "
        "two rounds meet along one line on a face, could fail at one position and build at "
        "another a last digit away, because the one cut by all its rounds left a round's "
        "material or face behind. Where OCCT fails and every other route refuses, that cut is "
        "now made once more with a tolerance of 1e-5 mm, and its result is taken only if it is "
        "one valid solid that removes the rounds' volume by hand calculation. A fillet that "
        "builds today takes the same route as before. In a studio step over several parts, a "
        "part whose fillet failed this way and was passed through unrounded is now rounded "
        "(ops#1595)",
    },
    {
        "release": 29,
        "issue": "ops#1553",
        "types": ("Part::Fillet", "PartDesign::Fillet"),
        "records": ("LooseEdgeUnderOverhang",),
        "text": "a fillet along a free-form edge that ends under an overhang no longer leaves loose "
        "edges inside its round's face, edges that bound nothing. At some sizes it did, beside "
        "the line where the round meets the wall. The solid is the same, but its edges can be "
        "numbered differently (ops#1553)",
    },
    {
        "release": 30,
        "issue": "ops#1601",
        "types": ("Sketcher::SketchObject",),
        "records": ("LineEndPastPoints",),
        "text": "in a sketch where a constraint already follows from the others, an edited dimension "
        "is also taken when it makes a line so short that points lying on it end up past its "
        "end. It was left out with a warning, and the figure stayed as it was (ops#1601)",
    },
    {
        "release": 30,
        "issue": "ops#1612",
        "types": ("Sketcher::SketchObject",),
        "records": ("LeftOutTypedAgain",),
        "text": "a length, radius or diameter that was left out, in the file or by the edit before, "
        "is taken when it is set again, also as the first edit after opening, where a figure "
        "is found and the drawing meets every other constraint. It was left out again each "
        "time. Opening or recomputing a file changes nothing (ops#1612)",
    },
    {
        "release": 30,
        "issue": "ops#1617",
        "types": ("Sketcher::SketchObject",),
        "records": ("SameAfterRefusal",),
        "text": "after a value that no figure fits was refused with a warning, the next value of a "
        "dimension gives the same figure as without that refusal. Without a message it could "
        "give another one, with every dimension met: a point went to its mirror place, a step "
        "turned the other way, a line ended on the far side of its circle, or a free height "
        "moved where a line should have turned round. Some such values were refused. A file "
        "opens as it was saved: a figure that has already changed this way stays (ops#1617)",
    },
    {
        "release": 31,
        "issue": "ops#1585",
        "types": ("Sketcher::SketchObject",),
        "records": ("FailedLastSolve",),
        "text": "a sketch that could not be solved after more than 64 of its dimensions changed at "
        "once is marked as failed. It stayed as drawn with a message, but counted as solved, "
        "and could be called fully constrained; the next recompute marked it as failed. Its "
        "figure is the same (ops#1585)",
    },
    {
        "release": 31,
        "issue": "ops#1555",
        "types": ("Sketcher::SketchObject",),
        "records": ("LeftOutThenFreed",),
        "text": "a length, radius or diameter that was left out as conflicting is solved as a value "
        "typed now once a constraint in its way is deleted, switched off or made a reference. "
        "It could stay left out with a warning, or shrink a line to almost nothing and move "
        "free sizes without a message, where the typed value turns the line round. Opening or "
        "recomputing a file changes nothing (ops#1555)",
    },
    {
        "release": 31,
        "issue": "ops#1616",
        "types": ("Sketcher::SketchObject",),
        "records": ("FirstEditOutsideMoves",),
        "text": "the first edit after opening a file is also taken when it changes an angle by much "
        "and, in the same recompute, moves outside geometry that the sketch uses, as the same "
        "edit is in the session that saved the file. It was left out with a warning, and the "
        "figure stayed as it was. A file opens as it was saved (ops#1616)",
    },
    {
        "release": 32,
        "issue": "ops#1625",
        "types": ("Sketcher::SketchObject",),
        "records": ("LineBesideRoundTurns",),
        "text": "a changed dimension that takes the ends of a line past each other is also taken "
        "where the line is tied by a Tangent at a point to a circle or an arc: the line turns "
        "round and the round stays as it is, as in Onshape. The value was refused with a "
        "warning or, where a direction was free, the round became a longer or a shorter arc "
        "without a message. A file opens as it was saved (ops#1625, ops#1627)",
    },
]

# The cache's size: the entries used least recently go first
CACHE_LIMIT = 4000

# The folder of a legacy copy, and its record
LEGACY_FOLDER = re.compile(r"^legacy-before-(fork-[0-9][0-9.]*|release-[0-9]+)$")
LEGACY_RECORD = "LEGACY.txt"

# A test may change a document between the snapshot and the recompute (a stand-in for a result
# change, as probe P3 did): beforeRecompute(doc) is called once per checked document
beforeRecompute = None

# The reasons for leaving an object out that the file itself holds: a "same" with only these is
# cached
OWN_REASONS = ("saved touched",)

# The reasons for leaving an object out after which the check's recompute still ran it on inputs this
# file and this build give it, so that its result says something: the saved one again, it counts as
# compared; another one, it is named (ops#1528). Document.cpp records them. Not a missing link target
LOOKED_AT_REASONS = OWN_REASONS + (
    "an expression run at the restore changed a value",
    "a link's target changed",
)

# How many of those with another result the report names
CHANGED_SHOWN = 8

# Why a frozen object is not compared: it keeps its saved result, so nothing is known of this
# build's. Unlike the reasons above it says nothing against what depends on the object, which is
# recomputed from the same input as in the older release (ops#1528)
FROZEN = "frozen, not recomputed"

# PropertyComplexGeoData::afterRestore()'s reason (PropertyGeo.cpp: the same text) for a shape this
# build couldn't read from the file: not the file's own state, so its object is named as not checked,
# as one that couldn't be read (ops#1527)
RESTORE_FAILED = "its shape failed to restore"

# The cache's verdict for a file found the same but for some objects it couldn't compare, which
# the entry's "partial" lists (ops#1449): its next open checks only those, and not even them when
# they are all left out again (an expression run at the restore, a link stamp still there, a
# roll-back bar still holding them). Not "same", which vouches for every object
SAME_IN_PART = "same in part"

# How many objects that couldn't be read the report names (ops#1520)
UNREAD_SHOWN = 8

# How long a document's tests of whole shapes may take (_onlyDivided, then _movedUnseen)
SAME_BODY_SECONDS = 10.0

# From where on a shape whose counts, volume, area, centre and box all agree counts as changed: of its
# size, and in mm (ops#1543). Ten times the check's tolerance: a recompute alone moves the walls of real
# models by up to 0.00002 mm where these values stay within it, and nobody is to be told of that
MOVED_TOLERANCE = tuple(10 * t for t in CompatRecord.CROSS_PLATFORM_TOLERANCE)

_state = {}  # document name -> what the hooks found, for one openDocuments call

# The files of an older release opened here whose check has not been carried through (ops#1517), by
# canonical path: {"path", "release", "key", "files"}. Entered before anything of the check can
# fail, taken out only by a verdict for every object of the file, or by a legacy copy. A save would
# replace such a file by results nobody compared, under this release's stamp, so keepBeforeSave()
# copies it first. "files" is the open's list of older files, for the copy's set; "left" (_leftOut):
# the check came to its end, but left objects out (ops#1527)
_pending = {}
_opened = []

# For the open under way (ops#1556): {document name: whether it is left as saved, its check being too
# long to wait for}, and the keys of the files read for that, by path
_notWaitedFor = {}
_keys = {}

# When the recompute at the open under way began (time.monotonic())
_started = None

# False in the second process that only reports (CompatChild.py, ops#1556): no copy is made
keepCopies = True

# Of the documents that show an older release's results (ops#1556): {name: the file it was opened
# from}, {name: (the older file, the folder it was last seen kept beside)}, and the observer
_places = {}
_keptBeside = {}
_watch = None

# The older files a comparison was started for in this session
_tried = set()

# The check's report of each document since this session started, by document name: "verdict"
# ("same", "same in part", "differ", "differ, warned before", "legacy", "not checked"), "lines"
# (what the report view showed), and for a difference "objects" {name: summary line}, "copy" and "explained" (the
# registry's texts). E2's dialog and the tests read it. "folded": the objects that are the same
# shape, only divided or stored differently, which "objects" leaves out; "quiet":
# nothing else differs and every object was compared, so the user is told nothing (ops#1530).
reports = {}
_PREFIX = "Compatibility check: "


# ---------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------


def _enabled():
    return os.environ.get("FREECAD_COMPAT_CHECK", "1") != "0"


def releaseName(release):
    """A release number as the user knows it."""
    if release in RELEASE_TAGS:
        return RELEASE_TAGS[release]
    return f"release {release}"


def savedBy(release):
    """The release that saved a file, as the user knows it. An earlier build under this build's own
    name (its number was never tagged) is called that, or a difference would be one between
    fork-2.4.5 and fork-2.4.5."""
    build = App.getForkRelease()
    name = releaseName(release)
    return f"an earlier build of {name}" if release < build and name == releaseName(build) else name


def buildName():
    """This build's release as the user knows it: its tag, or its number and commit."""
    release = App.getForkRelease()
    if release in RELEASE_TAGS:
        return RELEASE_TAGS[release]
    version = App.Version()
    commit = version[-1][:10] if version and len(version[-1]) >= 10 else ""
    return f"release {release} ({commit})" if commit else f"release {release}"


def _folderTag():
    """The build's tag in a legacy folder's name: `fork-2.1.0`, or `release-16` before its tag."""
    release = App.getForkRelease()
    tag = RELEASE_TAGS.get(release)
    if tag and re.fullmatch(r"fork-[0-9][0-9.]*", tag):
        return tag
    return f"release-{release}"


def _report(name, **fields):
    entry = reports.setdefault(name, {"lines": []})
    entry.update(fields)
    return entry


def _say(text, name=None):
    App.Console.PrintMessage(_PREFIX + text + "\n")
    if name:
        _report(name)["lines"].append(text)


def _warn(text, name=None, alone=False):
    """A warning; with `name` also a line of that document's report. In the GUI such a line goes to
    the report view only: CompatCheckGui tells the report in one message (ops#1599). Not a line that
    stands `alone`, of a report without a verdict, which has no message."""
    if name and App.GuiUp and not alone:
        App.Console.PrintDeveloperWarning(_PREFIX + text + "\n")
    else:
        App.Console.PrintWarning(_PREFIX + text + "\n")
    if name:
        _report(name)["lines"].append(text)


def _tell(text, name=None, quiet=False):
    """A line of the report; of a quiet one (ops#1530) only the log gets it in the GUI."""
    if not (quiet and App.GuiUp):
        _warn(text, name)
        return
    App.Console.PrintLog(_PREFIX + text + "\n")
    if name:
        _report(name)["lines"].append(text)


def _canonical(path):
    return os.path.normcase(os.path.realpath(path))


def fileKey(path):
    """The file's identity for the cache: canonical path, size, mtime and SHA-256 of its bytes."""
    st = os.stat(path)
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return {
        "path": _canonical(path),
        "size": st.st_size,
        "mtime": st.st_mtime_ns,
        "sha256": digest.hexdigest(),
    }


def isLegacyCopy(path):
    """Whether `path` lies in a legacy folder that holds its record."""
    folder = os.path.dirname(os.path.abspath(path))
    return bool(LEGACY_FOLDER.match(os.path.basename(folder))) and os.path.isfile(
        os.path.join(folder, LEGACY_RECORD)
    )


def _underHome(path):
    """A file of the build itself (examples, test data) is not the user's: not checked."""
    try:
        home = _canonical(App.getHomePath())
        return os.path.commonpath([home, _canonical(path)]) == home
    except (ValueError, OSError):
        return False


# The saved properties the check compares: placements (an attachment's or a solved assembly's
# result). A recompute changes no input, and the other properties it writes are its own state (a
# pattern's spacing list, a split's anchors), which the file may hold in another form than a
# recompute leaves; the results are the shapes, references, sketch geometry and validity.
RESULT_PROPERTY_TYPES = ("App::PropertyPlacement",)


def _reduced(rec):
    """The record's results only: without what a naming migration changes by design (names,
    guess records, a sketch's degrees of freedom), the touched flag (the restore touches every
    object), and saved properties other than placements."""
    for entry in rec.get("objects", {}).values():
        for key in ("names", "guesses", "dof", "touched"):
            entry.pop(key, None)
        props = entry.get("props")
        if props:
            entry["props"] = {
                name: value
                for name, value in props.items()
                if value and value[0] in RESULT_PROPERTY_TYPES
            }
    return rec


def edited(doc):
    """The names of `doc`'s objects edited since it was opened (ops#475's record, which a recompute
    doesn't clear)."""
    try:
        return set(App.getEditsSinceOpen(doc))
    except Exception:
        return set()


def _withUsedLines(rec, doc):
    """`rec` with the ends of each sketch's used lines, for `_lineAtTheOpening` (ops#1547)."""
    for name, entry in rec.get("objects", {}).items():
        obj = doc.getObject(name)
        if obj is None or not obj.isDerivedFrom("Sketcher::SketchObject"):
            continue
        try:
            entry["usedLines"] = [
                (tuple(g.StartPoint), tuple(g.EndPoint)) if g.TypeId == "Part::GeomLineSegment" else None
                for g in obj.ExternalGeo[2:]
            ]
        except Exception:
            pass
    return rec


def _lineAtTheOpening(before, after):
    """Whether a used line lay at the opening of an arc seen edge-on and now spans the arc (ops#1547):
    it keeps the one end where the arc ends, goes the other way from there and is longer. No other
    change of a used line counts, such as its ends the other way round: what it moves is in the
    sketch's own geometry."""
    tolerance = CompatRecord.CROSS_PLATFORM_TOLERANCE[1]
    old, new = ([App.Vector(*p) for p in ends] for ends in (before, after))
    for i in range(2):
        for j in range(2):
            if old[i].distanceToPoint(new[j]) > tolerance:
                continue
            one, two = old[1 - i] - old[i], new[1 - j] - new[j]
            if two.Length <= one.Length + tolerance:
                continue
            # an opening that ends next to the arc's farthest point left a line of almost no length
            if one.Length <= tolerance or one.normalize().distanceToPoint(-two.normalize()) < 1e-6:
                return True
    return False


def _linesAtTheOpening(before, after):
    """The indexes of the used lines of one sketch's two entries that `_lineAtTheOpening` finds."""
    old, new = before.get("usedLines") or [], after.get("usedLines") or []
    if len(old) != len(new):
        return []
    return [i for i, (a, b) in enumerate(zip(old, new)) if a and b and _lineAtTheOpening(a, b)]


def _record(doc, failed=None):
    return _withUsedLines(_reduced(CompatRecord.record(doc, names=False, failed=failed)), doc)


# The open's records (ops#1449): measuring every shape twice cost several times the recompute
# itself, each feature's shape being its Body's whole solid so far. The hooks' records hold the
# shapes instead, with each one's digest (`CompatRecord.shapeDigest`); a shape whose digest the
# recompute keeps is the same, both entries then holding only the digest, and only the others are
# measured, as `_record` measures them. The comparison reads a shape's `boxExact` only from the
# recompute's entry and only where a box side moved beyond the tolerance (`_Comparison.box`), so
# it is computed only then.


def _recordHeld(doc, only=None, failed=None):
    """`_record(doc)` without its shapes measured: (record, {object name: shape}), each recorded
    object with a shape holding "shape": None until `_measure` fills it. `only`: the objects to
    record. `failed` (a dict) gets the objects that couldn't be read, and why (ops#1520)."""
    shapes = {}
    rec = _reduced(CompatRecord.record(doc, names=False, shapes=shapes, only=only, failed=failed))
    return _withUsedLines(rec, doc), shapes


def _remakeLines(doc, shapes):
    """The endless edge of a datum line that a release before fork-1.0.5 wrote can't be read
    (ops#956). The open makes it anew from the line's placement (`Line::onDocumentRestored`), but
    only after the snapshot: made here the same way, or every such line counts as changed. The
    placement is the shape's own, since the saved shapes can be shown again (`_showSavedResults`)."""
    for name, shape in shapes.items():
        obj = doc.getObject(name)
        if shape.isNull() and obj.TypeId == "PartDesign::Line":
            edge = Part.Line(App.Vector(), App.Vector(0, 0, 1)).toShape()
            edge.Placement = obj.Placement
            shapes[name] = edge


def _digests(shapes):
    """{object name: digest} of `shapes`; a shape shared by several objects (a Body's and its
    Tip's) is written once."""
    first = {}  # object name -> the index of its shape in `distinct`
    distinct = []
    seen = {}  # hashCode -> [index in distinct]
    for name, shape in shapes.items():
        try:
            key = shape.hashCode()
            for index in seen.get(key, ()):
                if distinct[index].isEqual(shape):
                    first[name] = index
                    break
            else:
                first[name] = len(distinct)
                seen.setdefault(key, []).append(len(distinct))
                distinct.append(shape)
        except Exception:
            first[name] = None
    try:
        digests = CompatRecord.shapeDigests(distinct)
    except Exception:
        digests = [None] * len(distinct)
    return {name: (digests[i] if i is not None else None) for name, i in first.items()}


def _boxMoved(before, after):
    """Whether a side of two box lists differs beyond the check's tolerance (`_Comparison.box`'s
    first test)."""
    if not (isinstance(before, list) and isinstance(after, list)) or len(before) != len(after):
        return False
    rel, tol = CompatRecord.CROSS_PLATFORM_TOLERANCE
    for e, a in zip(before, after):
        if isinstance(e, bool) or isinstance(a, bool):
            continue
        if not isinstance(e, (int, float)) or not isinstance(a, (int, float)):
            continue
        if abs(float(e) - float(a)) > max(tol, rel * max(abs(e), abs(a))):
            return True
    return False


def _measure(before, beforeShapes, beforeDigests, after, afterShapes, failed=None):
    """Fills the "shape" entries `_recordHeld` left None: the digest alone, on both sides, where the
    recompute kept it; otherwise each side measured as `_record` does (the recompute's `boxExact`
    only where a box side moved). Returns (the names measured, the names whose saved shape changed
    in place since the snapshot: not compared, since what was read is gone). `failed` (a dict) gets
    the objects whose shape couldn't be measured, and why; without it that raises (ops#1520)."""
    measured = []
    bobjs, aobjs = before.get("objects", {}), after.get("objects", {})
    afterDigests = _digests({n: s for n, s in afterShapes.items() if beforeDigests.get(n)})
    for name in sorted(set(beforeShapes) | set(afterShapes)):
        be, ae = bobjs.get(name), aobjs.get(name)
        digest = beforeDigests.get(name)
        if be is not None and ae is not None and digest is not None and afterDigests.get(name) == digest:
            be["shape"] = {"digest": digest}
            ae["shape"] = {"digest": digest}
            continue
        measured.append(name)
    # A saved shape held since the snapshot and changed in place since: the shape as read can't be
    # measured any more (skeptic, ops#1449). No case known: drawing it changes only what the digest
    # leaves out (ops#1527)
    again = _digests(
        {
            n: beforeShapes[n]
            for n in measured
            if bobjs.get(n) is not None and n in beforeShapes and beforeDigests.get(n) is not None
        }
    )
    changed = [n for n in measured if n in again and again[n] != beforeDigests[n]]
    # Every shape to measure, each distinct one once (a Body's and its Tip's), in one batch
    jobs = []  # (the entry to fill, the shape, the object's name)
    for name in measured:
        be, ae = bobjs.get(name), aobjs.get(name)
        if be is not None and name in beforeShapes:
            jobs.append((be, beforeShapes[name], name))
        if ae is not None and name in afterShapes:
            jobs.append((ae, afterShapes[name], name))
    try:
        for (entry, _s, _n), shapeEntry in zip(jobs, _shapeEntries([s for _e, s, _n in jobs])):
            entry["shape"] = shapeEntry
    except Exception:
        if failed is None:
            raise
        for entry, shape, name in jobs:  # one by one: a bad shape costs its own object only
            try:
                entry["shape"] = _shapeEntries([shape])[0]
            except Exception as e:
                failed.setdefault(name, f"{type(e).__name__}: {e}")
    for name in measured:
        be, ae = bobjs.get(name), aobjs.get(name)
        if ae is not None and name in afterShapes:
            eb = (be or {}).get("shape") or {}
            ab = ae["shape"] or {}
            if isinstance(eb, dict) and isinstance(ab, dict) and _boxMoved(eb.get("box"), ab.get("box")):
                try:
                    CompatRecord.boxExactOf(afterShapes[name], ae["shape"])
                except Exception as e:
                    if failed is None:
                        raise
                    failed.setdefault(name, f"{type(e).__name__}: {e}")
    return measured, changed


def _shapeEntries(shapes):
    """`CompatRecord.shapeEntries(shapes)`, a shape that is in the list several times measured
    once (each entry its own dict)."""
    distinct = []
    index = []
    seen = {}  # hashCode -> [index in distinct]
    for shape in shapes:
        try:
            key = shape.hashCode()
        except Exception:  # measured on its own
            index.append(len(distinct))
            distinct.append(shape)
            continue
        for i in seen.get(key, ()):
            if distinct[i].isEqual(shape):
                index.append(i)
                break
        else:
            index.append(len(distinct))
            seen.setdefault(key, []).append(len(distinct))
            distinct.append(shape)
    entries = CompatRecord.shapeEntries(distinct)
    return [copy.deepcopy(entries[i]) for i in index]


# ---------------------------------------------------------------------------------------------
# The cache (one file per user, notes/beta-compatibility.md 2.6 "The per-user cache")
# ---------------------------------------------------------------------------------------------


def cachePath():
    return os.path.join(App.getUserAppDataDir(), "CompatCheck", "cache.json")


def _loadCache():
    try:
        with open(cachePath(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and isinstance(data.get("entries"), dict) else None
    except (OSError, ValueError):
        return None


def _cacheEntry(key):
    """The cache's entry for this file's key and this build's release, or None."""
    data = _loadCache()
    if not data:
        return None
    entry = data["entries"].get(key["path"])
    if not isinstance(entry, dict):
        return None
    for field in ("size", "mtime", "sha256"):
        if entry.get(field) != key[field]:
            return None
    if entry.get("release") != App.getForkRelease():
        return None
    return entry


def _leftSome(entry):
    """Whether a cache entry's "same" left objects out: its "left", or, in an entry from before that
    field, that it does not vouch for every object (ops#1527)."""
    return bool(entry.get("left", entry.get("complete") is False))


def _build():
    """This build's revision, which tells builds of one release apart ("" when it has none), as
    Document::restore compares a file's ProgramVersion (ops#1491)."""
    revision = App.ConfigGet("BuildRevision")
    return "" if revision == "Unknown" else revision


def _storeCache(
    key, verdict, copy=None, partial=None, objects=None, complete=None, limited=(), build=None,
    left=None, folded=(), quiet=False,
):
    data = _loadCache() or {"format": 1, "entries": {}}
    entry = dict(key)
    entry.update(
        {
            "release": App.getForkRelease(),
            "verdict": verdict,
            "used": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        }
    )
    if copy:
        entry["copy"] = copy
    if partial is not None:
        entry["partial"] = sorted(partial)
    if limited:
        entry["limited"] = sorted(limited)
    if left is not None:
        entry["left"] = left  # "same", but for objects the file itself leaves out (OWN_REASONS, FROZEN)
    if objects is not None:
        entry["objects"] = sorted(objects)
    if folded:
        entry["folded"] = sorted(folded)
    if quiet:
        entry["quiet"] = True  # "differ", but only in how the shapes are divided (ops#1530)
    if complete is not None:
        # "same" for every object, none left out (ops#1491: the cache then vouches for every
        # result the file holds, and a refusal on them may be retried after recomputing them)
        entry["complete"] = bool(complete)
        entry["build"] = _build()
    elif build:
        entry["build"] = build  # which compared every object but the "partial" ones
    entries = data["entries"]
    entries[key["path"]] = entry
    if len(entries) > CACHE_LIMIT:
        for path in sorted(entries, key=lambda p: str(entries[p].get("used", "")))[
            : len(entries) - CACHE_LIMIT
        ]:
            del entries[path]
    _writeCache(data)


def _writeCache(data):
    path = cachePath()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, temp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
        os.replace(temp, path)
    except OSError as e:
        _warn(f"the record of checked files could not be written ({e})")


def _noteCopies(copies):
    """Tells the cache's quiet entries that their file is kept now, so that a later save makes no
    second copy (ops#1530). `copies`: {source path: copy path}."""
    data = _loadCache()
    noted = False
    for source, copy in copies.items():
        entry = data["entries"].get(_canonical(source)) if data else None
        if not isinstance(entry, dict) or entry.get("quiet") is not True:
            continue
        try:  # the entry may be of another version of the file
            alike = fileKey(copy)["sha256"] == entry.get("sha256")
        except OSError:
            continue
        if alike:
            entry["copy"] = copy
            noted = True
    if noted:
        _writeCache(data)


# ---------------------------------------------------------------------------------------------
# The hooks Application::openDocuments calls
# ---------------------------------------------------------------------------------------------


def _keyOf(path):
    if path not in _keys:
        _keys[path] = fileKey(path)
    return _keys[path]


def _mayCheck(doc):
    """Whether the check looks at `doc` at all: a file of the user's own, not a newer build's"""
    if not _enabled() or getattr(doc, "Temporary", False) or App.getNewerFormat(doc):
        return False
    return not _underHome(doc.FileName)


def _checkable(doc):
    """Whether the open checks `doc`: an older fork release's file of the user's own."""
    return _mayCheck(doc) and BETA_RELEASE <= App.getForkRelease(doc) < App.getForkRelease()


def _olderResults(doc):
    """(release, file) of the older release whose results `doc` holds (App.getOlderResults), or None"""
    get = getattr(App, "getOlderResults", None)  # not in a build before ops#1556
    return get(doc) if get else None


def _heldResults(doc):
    """[(release, file)]: the older results `doc` holds, and those it was opened with where a recompute
    of everything has replaced them since (Watch.ended): the user still wants to know what changed"""
    ended = _watch.ended.get(doc.Name) if _watch is not None else None
    held = [_olderResults(doc), ended if ended and ended[1] else None]
    return [marked for marked in held if marked]


def heldFile(doc):
    """The older file ("<SHA-256>:<size>") `doc` was opened from with older results, or None"""
    return next((file for _release, file in _heldResults(doc) if file), None)


def _limitSeconds():
    """How long the check at an open may take (ops#1556). Without a GUI nobody waits for the
    window, and the rebuilds count on the check: always, unless the parameter says otherwise"""
    params = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Part/General")
    return params.GetInt("CheckAtOpenSeconds", CompatLater.LIMIT_SECONDS if App.GuiUp else -1)


def _staleNames(doc):
    """Whether the open recomputes `doc` for its names anyway (Application.cpp, touchStale())"""
    for obj in doc.Objects:
        version = getattr(obj, "_ElementMapVersion", "")
        if version and version != obj.getCorrectElementMapVersion():
            return True
    return False


def _leftAsSaved(doc):
    """Whether `doc` is shown as saved, its check not made (ops#1556). Decided once for all the
    documents of the open, read by now but not yet restored to the end: checking a small part alone
    would recompute the large assembly that reads it. A document whose names need the update at
    the open is recomputed there whatever is decided, and then the check costs little more."""
    if not hasattr(App, "setOlderResults"):
        return False
    if doc.Name not in _notWaitedFor:
        files = []
        names = [doc.Name]
        stale = False
        for other in App.listDocuments().values():
            if other.Name != doc.Name and not other.Restoring:
                continue
            names.append(other.Name)
            path = other.FileName
            if not path or getattr(other, "Partial", False) or isLegacyCopy(path):
                continue
            if not _checkable(other):
                continue
            try:
                if _cacheEntry(_keyOf(path)) is not None:
                    continue  # its verdict is known: no check, or of a few objects
            except OSError:
                continue
            files.append(_canonical(path))
            stale = stale or _staleNames(other)
        later = not stale and CompatLater.takesTooLong(files, _limitSeconds(), _speed(_loadCache()))
        _notWaitedFor.update((name, later) for name in names)
    return _notWaitedFor[doc.Name]


def _speed(data):
    """The checks made on this computer (CompatLater.noteCheck), from the cache's `data`"""
    speed = (data or {}).get("speed")
    return speed if isinstance(speed, dict) else {}


def _noteSpeed(checked):
    """How long this open's check took, once every document of it was checked whole"""
    states = [_state.get(name) for name in checked]
    if _started is None or not states:
        return
    if any(not s or s.get("halted") or s.get("partial") is not None for s in states):
        return
    seconds = time.monotonic() - _started
    try:
        sizes = {_canonical(s["path"]): CompatLater.shapesMB(s["path"]) for s in states}
        if sum(sizes.values()) < 1:
            return  # too small to tell anything
        data = _loadCache() or {"format": 1, "entries": {}}
        speed = _speed(data)
        CompatLater.noteCheck(speed, seconds, sizes)
        data["speed"] = speed
        _writeCache(data)
    except (OSError, zipfile.BadZipFile):
        pass


def _comparedBefore(file):
    """The cache's entry on an older file ("<SHA-256>:<size>") that was compared with this release
    beside the program (adopt()), or None"""
    data = _loadCache() if file else None
    entries = (data or {}).get("compared")
    entry = entries.get(file.split(":")[0]) if isinstance(entries, dict) else None
    if not isinstance(entry, dict) or entry.get("release") != App.getForkRelease():
        return None
    return entry


def _endMark(doc, entry, recomputed=False):
    """`doc`'s older results were compared: are they this build's too? Then the document stops
    telling of them. Its first save still keeps the file as it was where today's check would.
    `recomputed`: the mark had ended before, and an undo doesn't bring it back any more"""
    quiet = entry.get("quiet") is True
    if entry.get("verdict") != "same" and not quiet:
        return False
    _flag(doc, "OlderResults", "")
    if recomputed:
        _watch.ended.pop(doc.Name, None)
    elif _watch is not None and doc.Name in _watch.left:
        _watch.endAsCompared(doc)
    else:
        App.setOlderResults(doc, 0)
    if quiet or _leftSome(entry):
        _leftOut(doc.FileName, quiet=quiet)
    else:
        _carriedThrough(doc.FileName)
    return True


def _keepBeside(doc, path):
    """After a save of a document with older results: a file saved to another folder gets the older
    file beside it, which is found there on every computer the folder is synced to"""
    _release, file = _olderResults(doc)
    folder = os.path.dirname(os.path.abspath(path))
    if not file or not doc.FileName or _canonical(doc.FileName) != _canonical(path):
        return  # none to keep, or a copy written elsewhere (saveCopy)
    if _keptBeside.get(doc.Name) == (file, folder):
        return
    try:
        sha256, size = file.split(":")
        if CompatLater.findOldFile(path, sha256, int(size)) is None:
            old = _oldFile(doc)
            if old is None:
                return
            _copySet(os.path.join(folder, f"legacy-before-{_folderTag()}"), [(old, _release)])
        _keptBeside[doc.Name] = (file, folder)
    except (OSError, ValueError) as e:
        _warn(f"the file with the older results could not be kept beside '{path}' ({e})")


def _oldFile(doc, file=None):
    """The file with the older results `doc` holds, wherever it is, or None. `file`: what tells it,
    where the document itself doesn't any more"""
    file = file or _olderResults(doc)[1]
    if not file:
        return None
    sha256, size = file.split(":")
    kept = os.path.join(App.getUserAppDataDir(), "CompatCheck", "legacy")
    return CompatLater.findOldFile(
        doc.FileName, sha256, int(size), kept, _places.get(doc.Name)
    )


def _watchOver(doc):
    """From now on `doc` is watched for the end of its older results"""
    global _watch
    if _watch is None:
        _watch = CompatLater.Watch(_olderResults, App.setOlderResults, _keepBeside, _isFrozen)
        App.addDocumentObserver(_watch)
    _watch.begin(doc)
    _places[doc.Name] = doc.FileName
    _keptBeside.pop(doc.Name, None)


PARTLY = "could compare only a part of its objects"


def _noteNotCompared(doc, state, known=None):
    """Shows `doc` as saved and says so, once: the document and every file saved from it tell whose
    results it holds (App.setOlderResults), and the first save keeps the file as it was. `known`:
    the cache's entry, when they were compared since and differ, or were in part only."""
    release = state["release"]
    if "key" in state:
        file = f"{state['key']['sha256']}:{state['key']['size']}"
        App.setOlderResults(doc, release, file)
        _flag(doc, "OlderResults", file)  # a Revert of this file brings the mark back
    pending = _pending.get(_canonical(state["path"]))
    if pending is not None:
        pending.update(left=True, quiet=True, later=True)
    _watchOver(doc)
    if known and known.get("verdict") == "differ":
        _report(doc.Name, verdict="differ, warned before")
        _warn(
            f"'{doc.Label}' shows {releaseName(release)}'s results: "
            f"{len(known.get('objects') or ())} objects compute differently in {buildName()} "
            f"(warned before; recompute the whole document to get {buildName()}'s)",
            doc.Name,
        )
        return
    if known:
        _report(doc.Name, verdict="not compared")
        _warn(
            f"'{doc.Label}' is shown as {releaseName(release)} saved it. {buildName()} computed it "
            f"beside FreeCAD, but {PARTLY}",
            doc.Name,
        )
        return
    _report(doc.Name, verdict="not compared")
    _warn(
        f"'{doc.Label}' is shown as {releaseName(release)} saved it: checking a document this large "
        f"takes too long to wait for. It has not been compared with {buildName()}'s results, which "
        f"the features you edit get",
        doc.Name,
    )


def snapshot(doc):
    """Before `doc`'s afterRestore(): whether it is checked (CHECK), a legacy copy (LEGACY, which
    the naming migration at the open leaves as saved too) or neither (SKIP). A checked document's
    record is taken now, from the file as read."""
    try:
        # A report is of one open: a document of the same name opened before (and closed) has
        # nothing to say about this one
        reports.pop(doc.Name, None)
        path = doc.FileName
        if not path:
            return SKIP
        asSaved = _takeAsSaved(path)
        if asSaved or isLegacyCopy(path):
            release = App.getForkRelease(doc)
            what = "shown as saved (reopened without the check)" if asSaved else "a legacy copy"
            message = (
                f"{what}: it shows the file as {savedBy(release)} saved it, and recomputes "
                f"in this build's code. To edit it with the old results, open it in "
                f"{savedBy(release)}; Save As to another folder makes it a file of "
                f"its own, checked at its next open"
            )
            reports[doc.Name] = {
                "lines": [],
                "verdict": "legacy",
                "asSaved": asSaved,
                "path": _canonical(path),
            }
            _say(f"'{doc.Label}' is {message}", doc.Name)
            # A legacy folder's file is one whatever version is there; "reopened as saved"
            # describes the version read
            _flag(doc, "LegacyCopy", message, bound=not asSaved)
            return LEGACY
        marked = _olderResults(doc) if _mayCheck(doc) else None
        if marked and not _checkable(doc):
            # Saved by this release, with the results of one before it (ops#1556)
            reports[doc.Name] = {"lines": [], "path": _canonical(path)}
            known = _comparedBefore(marked[1])
            if not (known and _endMark(doc, known)):
                _noteNotCompared(doc, {"path": path, "release": marked[0]}, known)
            return SKIP
        if not _checkable(doc):
            return SKIP
        release = App.getForkRelease(doc)
        pending = {"path": path, "release": release, "key": None, "files": _opened}
        _pending[_canonical(path)] = pending
        key = _keyOf(path)
        pending["key"] = key
        _opened.append({"path": path, "release": release, "key": key})
        state = {"path": path, "release": release, "key": key, "label": doc.Label}
        _state[doc.Name] = state
        reports[doc.Name] = {"lines": [], "verdict": "not checked", "path": _canonical(path)}
        if marked:
            # Saved by a release that hadn't compared them either, with its own results where it was
            # edited there: from now on this file is the one to compare, like any older file
            App.setOlderResults(doc, 0)
        cached = _cacheEntry(key)
        only = None
        if cached is None and _leftAsSaved(doc):
            known = _comparedBefore(f"{key['sha256']}:{key['size']}")  # this file, elsewhere
            if not (known and _endMark(doc, known)):
                _noteNotCompared(doc, state, known)
            return SKIP
        if cached is not None:
            state["cached"] = cached.get("verdict")
            state["copy"] = cached.get("copy")
            if state["cached"] == "same":
                if _leftSome(cached):
                    _leftOut(path)
                else:
                    _carriedThrough(path)
                if cached.get("complete") is True and _build() and cached.get("build") == _build():
                    # Every result the file holds is what this build computes (ops#1491); an
                    # entry from before the fields, one with objects left out, or one of another
                    # build of this release vouches for less
                    _flag(doc, "ResultsCurrent", "the check's cache vouches for every object")
                return SKIP
            if state["cached"] == "differ":
                # warned at an earlier open of this release: reported again in one line, not
                # recomputed (ops#1449); the naming migration at the open still runs
                objects = cached.get("objects")
                objects = objects if isinstance(objects, list) else []
                if cached.get("quiet") is True:
                    _quietBefore(doc, state, objects)
                    return SKIP
                folded = cached.get("folded")
                state["folded"] = folded if isinstance(folded, list) else []
                _warnedBefore(doc, state, objects)
                return SKIP
            if state["cached"] == SAME_IN_PART and isinstance(cached.get("partial"), list):
                # "same" but for these objects, not compared then: only they are checked now, and
                # not even they if restored() finds them all left out again (ops#1449)
                only = set(cached["partial"])
                state["limitedBefore"] = set(cached.get("limited") or ())
                state["partial"] = only
                state["partialBuild"] = cached.get("build")
        state["unread"] = {}
        state["before"], state["beforeShapes"] = _recordHeld(doc, only, state["unread"])
        _remakeLines(doc, state["beforeShapes"])
        state["beforeDigests"] = _digests(state["beforeShapes"])
        return CHECK
    except Exception as e:  # never "same" on a failure: not checked
        _state.pop(getattr(doc, "Name", None), None)
        _warn(f"'{getattr(doc, 'Label', '?')}' not checked ({type(e).__name__}: {e})")
        return SKIP


def restored(checked, migrated):
    """After the open's reference pass, before the recompute at the open: which objects of each
    checked document are not compared, and why. `checked` and `migrated` are the names of the
    documents the open recomputes (C and M). Returns the names still checked: a document whose
    hook failed is not."""
    global _started
    _started = None
    recomputed = set(checked) | set(migrated)
    build = App.getForkRelease()
    still = []
    others = {}  # another document's name -> {object name: why its dependants aren't compared}

    def outside(other):
        """Why each object of `other` that a checked document may depend on leaves its
        dependants out: a restore touch of its own (and what depends on it there), an unsaved
        change in a document this open doesn't recompute, a partial older document."""
        if other.Name in others:
            return others[other.Name]
        found = {}
        if other.Partial and App.getForkRelease(other) < build:
            found = {o.Name: f"'{other.Label}' was loaded partially" for o in other.Objects}
        elif _state.get(other.Name, {}).get("warned") or (
            other.Name not in recomputed and _showsSaved(other)
        ):
            # Its objects hold an older build's results, not recomputed: what depends on them is
            # never "same" from them (review prucf-r1 R1-1). A file warned before in this open
            # counts even when a naming migration recomputes part of it (R3-1); one warned at an
            # earlier open is left touched (finish()), which the touched rule below covers
            found = {
                o.Name: f"'{other.Label}' shows the results an older build saved" for o in other.Objects
            }
        else:
            touches = notComparedOf(other)
            for objName, why in touches.items():
                if why == FROZEN:
                    continue
                found[objName] = f"'{other.Label}': {why}"
            if other.Name not in recomputed:
                for objName in edited(other):
                    found.setdefault(objName, f"depends on an unsaved change in '{other.Label}'")
                for o in other.Objects:
                    if "Touched" in o.State:
                        found.setdefault(o.Name, f"depends on an unsaved change in '{other.Label}'")
        others[other.Name] = found
        return found

    for name in list(checked):
        state = _state.get(name)
        doc = App.getDocument(name) if name in App.listDocuments() else None
        if not state or doc is None or "before" not in state:
            continue
        try:
            reasons = dict(App.getRestoreTouches(doc))
            frozen = [obj.Name for obj in doc.Objects if _isFrozen(obj)]

            def readsOutside(objName):
                """Why what the object reads in another document leaves it out, or None"""
                obj = doc.getObject(objName)
                for dep in obj.OutListRecursive if obj is not None else ():
                    other = dep.Document
                    if other is None or other.Name == name:
                        continue
                    why = outside(other).get(dep.Name)
                    if why:
                        return why
                return None

            for obj in doc.Objects:
                if obj.Name in reasons or obj.Name in frozen:
                    continue
                why = readsOutside(obj.Name)
                if why:
                    reasons[obj.Name] = why
            notCompared = dict(reasons)
            for objName, why in reasons.items():
                obj = doc.getObject(objName)
                if obj is None:
                    continue
                for dependant in obj.InListRecursive:
                    if dependant.Document is doc and dependant.Name not in notCompared:
                        notCompared[dependant.Name] = f"depends on {obj.Label} ({why})"
            for objName in frozen:
                notCompared.setdefault(objName, FROZEN)
            state["notCompared"] = notCompared
            own = {n for n, why in reasons.items() if why in LOOKED_AT_REASONS and not readsOutside(n)}
            state["lookedAt"] = _withDependants(doc, own, {}, "")
            state["lookedAt"] -= _withDependants(doc, set(reasons) - own, {}, "")
            state["lookedAt"] -= set(frozen)  # never run; what depends on them is
            state["inputsChanged"] = own
            state["invalidBefore"] = invalidNow(doc)
            # "same" is cached only when every exclusion is the file's own: one that comes from
            # another file, or that the next open may not repeat, leaves the file checked again
            state["cacheable"] = all(why in OWN_REASONS for why in reasons.values())
            # What a roll-back bar holds, which the recompute leaves unrun (ops#1449), and what
            # was touched before the pass touches everything (a plain open leaves it so)
            state["barHeld"], state["barClosure"] = heldByBar(doc)
            state["recomputedDocs"] = recomputed
            partial = state.get("partial")
            unread = state.get("unread") or {}
            if partial is not None and partial <= set(notCompared) | state["barClosure"] | set(unread):
                # Every object the last check couldn't compare is left out again, and the rest
                # were compared then: nothing to check, and no recompute for the check. What the
                # time limit stopped then, or what can't be read, is still unchecked, whatever
                # leaves it out now (ops#1517, ops#1520)
                left = set(notCompared) | state["barClosure"]
                unread = {n: why for n, why in unread.items() if n not in left}
                unread.update({n: w for n, w in notCompared.items() if w == RESTORE_FAILED})
                if unread:
                    _warnUnread(doc, unread)
                    _warn(  # the GUI's notification shows this line alone
                        f"'{doc.Label}': {len(unread)} objects not checked (could not be read); a "
                        f"save keeps the file as it was first",
                        doc.Name,
                        alone=True,
                    )
                if not state.get("limitedBefore") and not unread:
                    _leftOut(doc.FileName)
                continue
            if beforeRecompute is not None:
                beforeRecompute(doc)
            _started = _started or time.monotonic()
            state["touchedBefore"] = {o.Name for o in doc.Objects if "Touched" in o.State}
            still.append(name)
        except Exception as e:
            _state.pop(name, None)
            _warn(f"'{state.get('label', name)}' not checked ({type(e).__name__}: {e})")
    return still


def finish(checked, migrated, stoppedDocs=()):
    """After the recompute at the open: compare and report each checked document; reset the
    modified flag of a migrated document the cache vouches for. `stoppedDocs`: the names of the
    documents whose recompute was not carried through (an Esc, an error); one that reads from such
    a document is no more checked than it (ops#1517)."""
    global _opened
    try:
        halted = set(stoppedDocs)
        for name in checked:
            if name in _state and name in App.listDocuments():
                if stopped(App.getDocument(name), _state[name].get("notCompared", ())):
                    halted.add(name)
        for name in checked:
            if name in _state and name in App.listDocuments():
                _state[name]["halted"] = name in halted or bool(halted) and any(
                    dep.Document is not None and dep.Document.Name in halted
                    for obj in App.getDocument(name).Objects
                    for dep in obj.OutListRecursive
                )
        # What the time limit stopped in each checked document, before any is judged: a dependant
        # in another document is left out with it (review nc1493 1)
        limitedAll = set()
        for name in checked:
            state = _state.get(name)
            if not state or "before" not in state or name not in App.listDocuments():
                continue
            try:
                found = timeLimited(
                    App.getDocument(name),
                    state.get("notCompared", {}),
                    state.get("invalidBefore", ()),
                )
                state["limited"] = found
                limitedAll.update((name, objName) for objName in found)
            except Exception:
                pass
        for name in checked:
            state = _state.get(name)
            if not state or "before" not in state or name not in App.listDocuments():
                continue
            state["limitedAll"] = limitedAll
            try:
                _finishOne(App.getDocument(name), state)
            except Exception as e:
                _warn(f"'{state.get('label', name)}' not checked ({type(e).__name__}: {e})")
        for name in checked:
            # After every document is judged: a copy made for another one may be of this file too
            state = _state.get(name)
            if state and state.get("quiet") and name in App.listDocuments():
                try:
                    _closeQuiet(App.getDocument(name), state)
                except Exception as e:
                    _warn(f"'{state.get('label', name)}': no record ({type(e).__name__}: {e})")
        for name in migrated:
            state = _state.get(name)
            if state and state.get("cached") == "same" and name in App.listDocuments():
                _resetModified(App.getDocument(name))
        for name, state in list(_state.items()):
            if not state.get("warned") or name not in App.listDocuments():
                continue
            doc = App.getDocument(name)
            # Shown as saved, not recomputed (ops#1449): every object is left touched, as the
            # check's touch-all would, so a save keeps it touched (and so the dependants of the
            # saved file leave it out) and a recompute brings this build's results (review
            # prucf-r1 R2-1). After the recompute at the open, which a naming migration of it
            # keeps to what it touched
            _touchAll(doc)
            if "recopy" in state:
                try:
                    _recopy(doc, state)
                except Exception as e:
                    _warn(f"'{state.get('label', name)}': no copy ({type(e).__name__}: {e})")
            try:
                if state.get("quiet"):
                    _closeQuiet(doc, state)
                elif state.get("warnedOf"):
                    copy = reports.get(name, {}).get("copy")
                    _writeRecord(doc, state, copy, _labels(doc, state["warnedOf"]))
            except Exception as e:
                _warn(f"'{state.get('label', name)}': no record ({type(e).__name__}: {e})")
        _noteSpeed(checked)
    finally:
        _state.clear()
        _notWaitedFor.clear()
        _keys.clear()
        _opened = []  # the pending files of this open keep its list
        if App.GuiUp and checked:
            import CompatCheckGui

            CompatCheckGui.tellSoon()


# ---------------------------------------------------------------------------------------------
# The comparison and its report
# ---------------------------------------------------------------------------------------------


def _isFrozen(obj):
    """Whether `obj` is frozen (left out of every recompute). `State` never lists it, only the
    status text does. An error or a warning takes that text's place: such a frozen object isn't
    recognized, and counts as any other (its result still can't change in a recompute)."""
    return obj.getStatusString() == "Freezed"


def _solveAssemblies(doc):
    for obj in doc.Objects:
        if obj.TypeId == "Assembly::AssemblyObject" and not _isFrozen(obj):
            try:
                obj.solve()
            except Exception as e:
                _warn(f"'{doc.Label}': {obj.Label} could not be solved ({e})")


def compareRecords(before, after, notCompared=()):
    """{object name: [difference lines]} between two reduced records, leaving out `notCompared`."""
    skip = set(notCompared)
    b = {"objects": {k: v for k, v in before.get("objects", {}).items() if k not in skip}}
    a = {"objects": {k: v for k, v in after.get("objects", {}).items() if k not in skip}}
    lines, _drift = CompatRecord.compare(
        b,
        a,
        "recompute",
        tolerance=CompatRecord.CROSS_PLATFORM_TOLERANCE,
        names=False,
        touched=False,
        allDeltas=False,
    )
    found = {}
    for line in lines:
        objName = re.split(r"[.:\s\[]", line, maxsplit=1)[0]
        found.setdefault(objName, []).append(line)
    for name in sorted(set(b["objects"]) & set(a["objects"])):
        for index in _linesAtTheOpening(b["objects"][name], a["objects"][name]):
            # first: the log shows only an object's first lines
            found.setdefault(name, []).insert(
                0, f"{name}.usedLines[{index}]: lay at the opening of the used arc, now spans the arc"
            )
    return found


# How the text on an object ends that Part.sameBodies didn't settle in time
NOT_EXAMINED = "not examined further"

_PLACEMENT_ROW = re.compile(r"[^.\s]+\.Placement\.(base|rotation)\[\d\]")


def _storedOnly(obj, lines):
    """Whether an object's difference lines are only counts of its own shape's faces, edges or
    vertices, and, for a PartDesign feature, its own Placement: the recompute takes that from its
    sketch or base, so it may change while the shape stays where it is (another origin of the same
    sketch plane). Not a primitive, whose Placement is the user's or its attachment's, nor a feature
    read by anything without a shape the check compares: a Link puts its own Placement in place of
    the feature's and a spreadsheet cell may show it, and neither's record says that it changed."""
    rows = [line.split(": ", 1)[0] for line in lines]
    if (
        obj is not None
        and obj.isDerivedFrom("PartDesign::Feature")
        and not obj.hasExtension("Part::AttachExtension")
        and all(
            reader.isDerivedFrom("Part::Feature")
            and not reader.hasExtension("App::LinkBaseExtension")
            for reader in obj.InList
        )
    ):
        rows = [row for row in rows if not _PLACEMENT_ROW.fullmatch(row)]
    return bool(lines) and all(CompatRecord.COUNTS_ROW.fullmatch(row) for row in rows)


_VOLUME_LINE = re.compile(r"[^.\s]+\.shape\.volume: expected (\S+), got (\S+)")


def _withoutVolumeShift(lines, shape):
    """An object's difference lines without the one on its volume, when its counts changed too and
    the volume moved by no more than a surface that stays within the check's tolerance (a length)
    can move it: that length times the area (of the bounded part, as recorded). Joining the pieces of an edge moves the computed volume
    a little on the same body (ops#1575). Part.sameBodies still has to find the shapes alike."""
    if shape is None or not any(".shape.counts[" in line for line in lines):
        return lines
    kept = []
    most = None
    for line in lines:
        values = _VOLUME_LINE.fullmatch(line)
        try:
            if values:
                if most is None:
                    bounded = CompatRecord._bounded(shape)[0]
                    most = CompatRecord.CROSS_PLATFORM_TOLERANCE[1] * bounded.Area if bounded else 0.0
                if abs(float(values[2]) - float(values[1])) <= most:
                    continue
        except Exception:
            pass  # not a number, or no area: the line stays
        kept.append(line)
    return kept


def _onlyDivided(doc, found, beforeShapes, afterShapes, seconds=None):
    """Of the objects that differ (`found`) those that are the same shape in the same place, only
    divided into other faces, edges or vertices or stored at another Placement, and what is known of
    the others `_storedOnly` picks: (set of names, {name: text}). Equal counts, volume, area, centre
    and box don't prove it (four holes turned on their circle keep them all), so Part.sameBodies
    compares the shapes (ops#1530)."""
    divided = set()
    known = {}
    left = {n: _withoutVolumeShift(lines, beforeShapes.get(n)) for n, lines in found.items()}
    names = [n for n, lines in left.items() if _storedOnly(doc.getObject(n), lines)]
    seconds = SAME_BODY_SECONDS if seconds is None else seconds
    results = _sameBodies(doc, names, beforeShapes, afterShapes, seconds)
    for name, (same, why, distance) in results.items():
        if same:
            divided.add(name)
            continue
        if left[name] != found[name]:
            continue  # its volume differs: listed with that, as any object with a changed value
        if same is None:
            counts = any(".shape.counts[" in line for line in found[name])
            text = f"{'counts differ' if counts else 'Placement changed'}, {NOT_EXAMINED}"
        elif distance is not None and distance > CompatRecord.CROSS_PLATFORM_TOLERANCE[1]:
            text = f"shape changed, at least {distance:.2g} mm off; volume and area equal"
        else:
            text = f"shape changed ({why})"
        known[name] = text
    return divided, known


def _movedUnseen(doc, names, beforeShapes, afterShapes, seconds):
    """Of the objects `names`, whose shape the recompute changed though its counts, volume, area,
    centre and box agree: those that did move ({name: text}) and the names of those the time didn't
    reach. Four holes turned on their circle keep all these values (ops#1543)."""
    results = _sameBodies(doc, names, beforeShapes, afterShapes, seconds, MOVED_TOLERANCE)
    moved = {}
    unknown = set()
    for name, (same, why, distance) in results.items():
        if same is False:
            far = distance is not None and distance > MOVED_TOLERANCE[1]
            what = f"at least {distance:.2g} mm off" if far else why
            moved[name] = f"shape changed, {what}; counts, volume and area equal"
        elif same is None:
            unknown.add(name)
            App.Console.PrintLog(f"{_PREFIX}'{doc.Label}': {name}: shape not examined ({why})\n")
    return moved, unknown


def _lookAt(doc, state, before, after, shapes, seconds, unread):
    """Of the objects left out because their inputs changed since the file was saved (`lookedAt`),
    those the recompute gave their saved result again, and those it gave another: (same, changed).
    In neither: one it did not carry through (behind a roll-back bar, stopped, time limited), one
    that was invalid, could not be read, is only divided differently or took too long, and one with
    nothing recorded that would show a change, such as a Link (ops#1528)."""
    leftOut = state.get("notCompared", {})
    invalid = state.get("invalidBefore", ())
    recorded = set(before.get("objects", {})) | set(after.get("objects", {}))
    names = state.get("lookedAt", set()) & set(before.get("objects", {})) & set(after.get("objects", {}))
    names = names - state.get("barClosure", set()) - set(invalid) - set(unread)
    # finish() asked these three only of the objects the check compares
    others = set(leftOut) - names
    if not names or stopped(doc, others):
        return set(), set()
    names -= set(stillTouched(doc, others, invalid))
    limited = set(timeLimited(doc, others, invalid))
    limited |= set(_readsLimited(doc, state.get("limitedAll", ()), others))
    names -= _withDependants(doc, limited, {}, "")
    start = time.monotonic()
    found = compareRecords(before, after, recorded - names)
    divided, known = _onlyDivided(doc, found, *shapes, seconds)
    unsettled = {n for n, text in known.items() if text.endswith(NOT_EXAMINED)}
    unseen = [n for n in state["measured"] if n in names and n not in found]
    moved, unknown = _movedUnseen(doc, unseen, *shapes, seconds - (time.monotonic() - start))
    changed = (set(found) & names) - divided - unsettled | set(moved)
    same = names - changed - divided - unsettled - unknown
    # The record of an object without a shape (a Link, a spreadsheet, a group) doesn't show that what
    # it reads changed: the same only if its own inputs didn't, nor any left out object it reads
    shapeless = {n for n in same if not after["objects"][n].get("shape")}
    same -= shapeless & state.get("inputsChanged", set())
    while True:
        misled = {
            n
            for n in shapeless & same
            if any(dep.Document is doc and dep.Name in set(leftOut) - same for dep in doc.getObject(n).OutList)
        }
        if not misled:
            return same, changed
        same -= misled


def _sameBodies(doc, names, beforeShapes, afterShapes, seconds, tolerance=None):
    """{name: (same, why not, distance)} by Part.sameBodies for those of `names` it can judge: not a
    sketch, whose geometry the check compares, and no unbounded shape, which can't be sampled."""
    pairs = []  # [before, after, [names]]: a Body and its tip share their shape
    for name in sorted(names):
        obj = doc.getObject(name)
        before, after = beforeShapes.get(name), afterShapes.get(name)
        if obj is None or before is None or after is None:
            continue
        if obj.isDerivedFrom("Sketcher::SketchObject"):
            continue
        try:
            if CompatRecord._infinite(before) or CompatRecord._infinite(after):
                continue  # can't be sampled
            for one, other, alike in pairs:
                if one.isEqual(before) and other.isEqual(after):
                    alike.append(name)
                    break
            else:
                pairs.append([before, after, [name]])
        except Exception:
            continue
    if not pairs:
        return {}
    rel, tol = tolerance or CompatRecord.CROSS_PLATFORM_TOLERANCE
    try:
        results = Part.sameBodies([(b, a) for b, a, _names in pairs], max(seconds, 0.0), tol, rel)
    except Exception as e:
        App.Console.PrintLog(f"{_PREFIX}'{doc.Label}': shapes not examined ({e})\n")
        results = [(None, str(e), None, 0, 0)] * len(pairs)
    return {
        name: (same, why, distance)
        for (_before, _after, alike), (same, why, distance, _nb, _na) in zip(pairs, results)
        for name in alike
    }


def _percent(old, new):
    if not isinstance(old, (int, float)) or not isinstance(new, (int, float)):
        return None
    if abs(old) < 1e-12:
        return None if abs(new) < 1e-12 else float("inf")
    return 100.0 * (new - old) / abs(old)


def _differs(old, new):
    """Whether two recorded values differ by more than the check's tolerance."""
    comparison = CompatRecord._Comparison(CompatRecord.CROSS_PLATFORM_TOLERANCE)
    comparison.value("", old, new)
    return bool(comparison.lines)


def summary(objName, before, after):
    """One line for an object that differs: label; volume and area in %; counts before -> after;
    the largest box shift; references whose element moved; valid -> invalid; without any of these,
    the properties. Nothing within the check's tolerance: it isn't why the object is listed."""
    e = before.get("objects", {}).get(objName, {})
    a = after.get("objects", {}).get(objName, {})
    parts = []
    es, as_ = e.get("shape") or {}, a.get("shape") or {}
    for field, label in (("volume", "volume"), ("area", "area")):
        p = _percent(es.get(field), as_.get(field))
        if p is not None and _differs(es.get(field), as_.get(field)):
            parts.append(f"{label} {p:+.4g} %")
    if es.get("counts") != as_.get("counts") and (es.get("counts") or as_.get("counts")):
        parts.append(f"solids/faces/edges/vertices {es.get('counts')} -> {as_.get('counts')}")
    eb, ab = es.get("box"), as_.get("box")
    if isinstance(eb, list) and isinstance(ab, list) and len(eb) == len(ab):
        shift = max(abs(x - y) for x, y in zip(eb, ab))
        if shift > CompatRecord.CROSS_PLATFORM_TOLERANCE[1]:
            parts.append(f"bounding box moved up to {shift:.4g} mm")
    moved = []
    for ref, er in (e.get("refs") or {}).items():
        ar = (a.get("refs") or {}).get(ref)
        if ar is None or _differs(er.get("key"), ar.get("key")):
            moved.append(f"{ref} ({er.get('sub')})")
    if moved:
        parts.append("references moved: " + ", ".join(moved[:5]) + (" ..." if len(moved) > 5 else ""))
    if e.get("invalid") is False and a.get("invalid") is True:
        parts.append("valid -> invalid")
    if _linesAtTheOpening(e, a):
        parts.append("the line of a used arc now spans the arc, where it lay at the arc's opening")
    if not parts:
        ep, ap = e.get("props") or {}, a.get("props") or {}
        changed = [p for p in sorted(ep) if p not in ap or _differs(ep[p], ap[p])]
        if changed:
            more = " ..." if len(changed) > 5 else ""
            parts.append("properties changed: " + ", ".join(changed[:5]) + more)
    return "; ".join(parts) if parts else "properties changed"


def explanations(types, release):
    """The registry's texts for the changes after `release` that touch any of `types`."""
    build = App.getForkRelease()
    return [
        f"{releaseName(c['release'])}: {c['text']} ({c['issue']})"
        for c in RESULT_CHANGES
        if release < c["release"] <= build and set(c.get("types", ())) & set(types)
    ]


def _warnedBefore(doc, state, objects):
    """A file found to compute differently at an earlier open of this release, unchanged since (the
    cache key matched): one line, no recompute and no comparison (ops#1449: a large file took
    20 minutes at every open until it was saved). The first open's dialog and copy are not
    repeated; the copy is made again only when it is gone, at finish() (with every file of the
    open, as the first copy was). The line names the objects, and finish() writes the record in the
    document again, which was lost if the first open was closed without saving (ops#1550)."""
    old = savedBy(state["release"])
    new = buildName()
    state["warned"] = True
    state["warnedOf"] = sorted({*objects, *state.get("folded", ())})
    names = ", ".join(_labels(doc, objects[:CHANGED_SHOWN]))
    if len(objects) > CHANGED_SHOWN:
        names += f" and {len(objects) - CHANGED_SHOWN} more"
    _report(
        doc.Name,
        verdict="differ, warned before",
        objects={n: "" for n in objects},
        folded=list(state.get("folded", ())),
    )
    _warn(
        f"'{doc.Label}' (saved by {old}) computes differently in {new}: "
        f"{len(objects) if objects else 'some'} objects{': ' + names if names else ''} (warned "
        f"before; shown as saved, not "
        f"recomputed: recompute and save it once to keep {new}'s results; the file as it was: "
        f"{state.get('copy') or 'none'})",
        doc.Name,
    )
    copy = state.get("copy")
    if not (copy and os.path.isfile(copy)):
        state["recopy"] = list(objects)
    else:
        _report(doc.Name, copy=copy)
        _carriedThrough(state["path"])


def _quietBefore(doc, state, objects):
    """`_warnedBefore` for a file whose shapes were only divided differently (ops#1530): shown as
    saved and left touched like it, but the user was told nothing then and is told nothing now. The
    first open's record in the document was lost if it was closed without saving, so finish()
    writes it again."""
    state["warned"] = True
    state["quiet"] = list(objects)
    if not os.path.isfile(state.get("copy") or ""):
        state["copy"] = None
        _leftOut(state["path"], quiet=True)
    else:
        _carriedThrough(state["path"])
    _report(
        doc.Name,
        verdict="differ, warned before",
        quiet=True,
        objects={},
        folded=list(objects),
        copy=state["copy"],
    )
    _tell(
        f"'{doc.Label}' (saved by {savedBy(state['release'])}): {len(objects)} objects are the "
        f"same shape in {buildName()}, only divided or stored differently (found at an "
        f"earlier open; shown as saved, not recomputed)",
        doc.Name,
        quiet=True,
    )


def _closeQuiet(doc, state):
    """The end of an open for a file whose shapes are only divided differently (ops#1530): the
    cache's entry at its first open, the record in the document, and no "Save changes?" for it."""
    copy = state.get("copy")
    copy = copy if os.path.isfile(copy or "") else None
    objects = state["quiet"]
    _report(doc.Name, copy=copy)
    if not state.get("warned"):
        _storeCache(state["key"], "differ", copy, objects=objects, quiet=True)
    _writeRecord(doc, state, copy, _labels(doc, objects), quiet=True)
    _resetModified(doc)


def _labels(doc, names):
    """The objects' labels; the name of one that isn't there."""
    objects = [(n, doc.getObject(n)) for n in names]
    return [obj.Label if obj is not None else n for n, obj in objects]


def _writeRecord(doc, state, copy, labels, quiet=False):
    """The record in the document of what an upgrade changed."""
    what = "only divided or stored differently; " if quiet else ""
    kept = copy or ("kept beside the file at the first save" if quiet else "none")
    try:
        meta = dict(doc.Meta)
        meta[f"ForkCH.Upgrade.{releaseName(state['release'])}"] = (
            f"to {buildName()}; {what}legacy copy {kept}; features: {', '.join(labels)}"
        )
        doc.Meta = meta
    except Exception as e:
        _warn(f"  the record in the document could not be written ({e})")


def _touchAll(doc):
    for obj in doc.Objects:
        if not _isFrozen(obj):
            try:
                obj.touch()
            except Exception as e:
                App.Console.PrintLog(f"{_PREFIX}{obj.Name}: not touched ({e})\n")


def _recopy(doc, state):
    """The legacy copy of a file warned before whose copy was never made or is gone (a deleted
    folder): the file on disk is still as it was (the cache key matched), so it is copied now."""
    objects = state["recopy"]
    copy, where = _legacyCopy(doc, state)
    _carriedThrough(state["path"])
    _report(doc.Name, copy=copy)
    if copy:
        _warn(f"  the file as it was is kept as {copy}", doc.Name)
        _storeCache(
            state["key"], "differ", copy, objects=objects, folded=state.get("folded", ())
        )
    else:
        _warn(f"  no copy of the file as it was could be made ({where})", doc.Name)
        _flag(doc, "NoLegacyCopy", f"no copy of the file as it was could be made ({where})")


def _warnUnread(doc, unread):
    """Names the objects that couldn't be read ({name: why}) in the report (ops#1520)."""
    _report(doc.Name, unread=unread)
    for objName, why in sorted(unread.items())[:UNREAD_SHOWN]:
        obj = doc.getObject(objName)
        label = obj.Label if obj is not None else objName
        _warn(f"'{doc.Label}': {label} not checked: it could not be read ({why})", doc.Name)
    if len(unread) > UNREAD_SHOWN:
        _warn(f"  and {len(unread) - UNREAD_SHOWN} more that could not be read", doc.Name)


def _finishOne(doc, state):
    # Before anything is solved or measured: nothing of it would be used, and after an Esc the
    # window doesn't react until it is done (ops#1556)
    if state.get("halted"):
        _report(doc.Name, verdict="not checked")
        _warn(
            f"'{doc.Label}' not checked: its recompute was stopped. Closed without saving, it is "
            f"checked again at its next open; a save keeps the file as it was first",
            doc.Name,
        )
        return
    _solveAssemblies(doc)
    before = state["before"]
    unread = dict(state.get("unread", {}))
    after, afterShapes = _recordHeld(doc, state.get("partial"), unread)
    state["measured"], changedInPlace = _measure(
        before,
        state.get("beforeShapes", {}),
        state.get("beforeDigests", {}),
        after,
        afterShapes,
        unread,
    )
    # how many shapes the recompute changed (measured): the tests read it
    _report(doc.Name, measured=len(state["measured"]))
    notCompared = dict(state.get("notCompared", {}))
    limited = state.get("limited")
    if limited is None:
        limited = timeLimited(doc, notCompared, state.get("invalidBefore", ()))
    limitedClosure = _withDependants(doc, limited, notCompared, LIMIT_REASON)
    foreign = _readsLimited(doc, state.get("limitedAll", ()), notCompared)
    for objName, why in foreign.items():
        limitedClosure |= _withDependants(doc, [objName], notCompared, f"{why}: {LIMIT_REASON}")
    if limitedClosure:
        state["cacheable"] = False
    # Nothing is known of the saved result of these: what was read is gone, or the shape could not be
    # read from the file. Named as not checked, and the file is kept at the first save, as for an
    # object that couldn't be read (ops#1527)
    lost = {
        n: "its saved shape changed while the file was opened"
        for n in changedInPlace
        if n not in notCompared
    }
    for objName in [n for n, why in notCompared.items() if why == RESTORE_FAILED]:
        lost[objName] = notCompared.pop(objName)
    held = stillTouched(doc, set(notCompared) | set(lost), state.get("invalidBefore", ()))
    if held:
        notCompared.update(held)
        state["cacheable"] = False
    unread.update(lost)
    notRead = set(unread) | set(changedInPlace)
    # An object that couldn't be read costs its own comparison, not the document's; what depends on
    # it has results of its own, which are compared (ops#1520)
    unread = {n: why for n, why in unread.items() if n not in notCompared}
    if unread:
        notCompared.update({n: f"could not be read ({why})" for n, why in unread.items()})
        state["cacheable"] = False
        _warnUnread(doc, unread)
    found = compareRecords(before, after, notCompared)
    # Before the saved results are put back below: the shapes held here stay as they were
    start = time.monotonic()
    shapes = (state.get("beforeShapes", {}), afterShapes)
    folded, known = _onlyDivided(doc, found, *shapes)
    unseen = [n for n in state["measured"] if n not in found and n not in notCompared]
    left = SAME_BODY_SECONDS - (time.monotonic() - start)
    moved, unknown = _movedUnseen(doc, unseen, *shapes, left)
    # Not known to be the same: no window for it, but the file is kept at the first save
    notCompared.update({n: "its shape changed, and could not be examined in time" for n in unknown})
    known.update(moved)
    found.update({n: [f"{n}.shape: {text}"] for n, text in moved.items()})
    # Those left out for their changed inputs: one with its saved result again counts as compared,
    # and those with another are named, since nobody can tell the edit from the build (ops#1528)
    left = SAME_BODY_SECONDS - (time.monotonic() - start)
    again, otherwise = _lookAt(doc, state, before, after, shapes, left, notRead)
    leftOut = set(notCompared)  # what the next open checks again when nothing vouches for the file
    for objName in again:
        notCompared.pop(objName, None)
    _report(doc.Name, changedLeftOut=sorted(otherwise))
    if limitedClosure:
        _showSavedResults(doc, state, limited, limitedClosure, foreign)
    if not found:
        _purgeHeld(
            doc,
            state,
            {n for n, why in state.get("notCompared", {}).items() if why != FROZEN}
            | set(changedInPlace)
            | set(state["measured"])
            | limitedClosure
            | set(unread),
        )
    # Still unchecked: what the limit stopped or couldn't be read now, or then and is left out now
    unchecked = limitedClosure | set(unread) | (state.get("limitedBefore", set()) & set(notCompared))
    old = savedBy(state["release"])
    new = buildName()
    matters = [n for n in sorted(found) if n not in folded]
    # Nothing to tell the user: none of the objects compared differs in more than how its shape is
    # divided (ops#1530); the file is kept at the first save, whatever was left out
    quiet = bool(found) and not matters and state.get("cacheable", True) and not unchecked
    for objName, why in sorted(notCompared.items()):
        App.Console.PrintLog(f"{_PREFIX}'{doc.Label}': {objName} not compared: {why}\n")
    if len(notCompared) > len(unread):
        text = (
            f"'{doc.Label}': {len(notCompared) - len(unread)} objects not compared (inputs changed since saved, "
            f"not recomputed, or not examined in time)"
        )
        if otherwise:
            objs = [doc.getObject(n) for n in sorted(otherwise)]
            names = ", ".join(obj.Label for obj in objs[:CHANGED_SHOWN] if obj is not None)
            more = len(objs) - CHANGED_SHOWN
            text += (
                f"; {len(objs)} of them came out differently, by those inputs or by {new}: {names}"
                + (f" and {more} more" if more > 0 else "")
            )
        if quiet and not otherwise:
            _tell(text, doc.Name, quiet=True)
        else:
            _say(text, doc.Name)
    if not found:
        if unchecked:
            _report(doc.Name, verdict=SAME_IN_PART, notCompared=notCompared)
            why, before = [], ""
            if limitedClosure:
                why.append("the time limit for one feature's geometry")
                before = f": raise {TIME_LIMIT_MARK} before"
            if unread:
                why.append("could not be read")
            if unchecked - limitedClosure - set(unread):
                why.append("nor at its last open")
            _warn(
                f"Checked '{doc.Label}' (saved by {old}) against {new}: same, but for "
                f"{len(unchecked)} objects not checked ({'; '.join(why)}). Closed without saving, "
                f"it tries them again at its next open{before}; a save keeps the file as it was "
                f"first",
                doc.Name,
            )
        else:
            but = ""
            if notCompared:
                # A changed result may be among them, which nobody was told of (ops#1527)
                _leftOut(state["path"])
                but = ", but for the objects not compared; a save keeps the file as it was first"
            else:
                _carriedThrough(state["path"])
            _report(doc.Name, verdict="same", notCompared=notCompared)
            _say(f"Checked '{doc.Label}' (saved by {old}) against {new}: same{but}", doc.Name)
        # The build that compared every object but the ones left out: none, when another build of
        # this release compared the rest at an earlier open (ops#1520)
        build = _build()
        if state.get("partial") is not None and state.get("partialBuild") != build:
            build = None
        if state.get("cacheable", True) and not unchecked:
            _storeCache(
                state["key"],
                "same",
                complete=bool(build) and not notCompared,
                left=bool(notCompared),
            )
        else:
            # Not "same" for every object: the ones neither this check nor the last (a check of
            # the objects in "partial") compared are checked at the next open (ops#1449)
            partial = state.get("partial")
            uncovered = {n for n in leftOut if partial is None or n in partial}
            # What the time limit stopped is checked at the next open even outside "partial"
            uncovered |= unchecked
            if uncovered:
                _storeCache(
                    state["key"], SAME_IN_PART, partial=uncovered, limited=unchecked, build=build
                )
            else:
                _storeCache(state["key"], "same")
        _resetModified(doc)
        return
    if not matters:
        # The old file is kept at the first save, not at a mere look at it
        _report(
            doc.Name,
            verdict="differ",
            quiet=quiet,
            objects={},
            folded=sorted(folded),
            notCompared=notCompared,
            edits=documentState(doc),
        )
        if quiet:
            _leftOut(state["path"], quiet=True)
            state["quiet"] = sorted(folded)  # finish() ends it, once every document is judged
        _tell(
            f"'{doc.Label}' (saved by {old}): {len(folded)} objects are the same shape in {new}, "
            f"only divided or stored differently",
            doc.Name,
            quiet=quiet,
        )
        for objName in sorted(folded):
            obj = doc.getObject(objName)
            line = f"  {obj.Label if obj is not None else objName}: {summary(objName, before, after)}"
            App.Console.PrintLog(f"{_PREFIX}{line}\n") if App.GuiUp else _warn(line)
        if not quiet:
            # Not in the cache: the next open checks the whole file again
            count = len(unchecked)
            left = f"{count} objects not checked" if count else "some objects not compared"
            _warn(
                f"Checked '{doc.Label}' (saved by {old}) against {new}: the same shapes, but for "
                f"{left}. Closed without saving, it is checked again at its next open; a save "
                f"keeps the file as it was first",
                doc.Name,
            )
            _resetModified(doc)
        return
    copy, where = _legacyCopy(doc, state)
    _carriedThrough(state["path"])  # copied, or flagged NoLegacyCopy below
    labels = []
    types = set()
    objects = {}
    _report(
        doc.Name,
        verdict="differ",
        objects=objects,
        folded=sorted(folded),
        notCompared=notCompared,
        copy=copy,
        edits=documentState(doc),
    )
    headline = f"'{doc.Label}' (saved by {old}) computes differently in {new}: {len(matters)} objects"
    _report(doc.Name, headline=headline)  # the GUI's first sentence: other lines may come before
    _warn(headline, doc.Name)
    for objName in sorted(found):
        obj = doc.getObject(objName)
        label = obj.Label if obj is not None else objName
        labels.append(label)
        if objName in folded:
            continue
        if obj is not None:
            types.add(obj.TypeId)
        objects[objName] = known.get(objName) or summary(objName, before, after)
        _warn(f"  {label}: {objects[objName]}", doc.Name)
        for line in found[objName][:8]:
            App.Console.PrintLog(f"{_PREFIX}    {line}\n")
    if folded:
        _warn(
            f"  {len(folded)} more are the same shape, only divided or stored differently",
            doc.Name,
        )
    texts = explanations(types, state["release"])
    _report(doc.Name, explained=texts)
    for text in texts:
        _warn(f"  {text}", doc.Name)
    if not texts:
        _warn("  not explained by a listed change: report it", doc.Name)
    if copy:
        _warn(f"  the file as it was is kept as {copy}", doc.Name)
    elif keepCopies:
        _warn(f"  no copy of the file as it was could be made ({where})", doc.Name)
        _flag(doc, "NoLegacyCopy", f"no copy of the file as it was could be made ({where})")
    _writeRecord(doc, state, copy, labels)
    _storeCache(state["key"], "differ", copy, objects=matters, folded=folded)


def documentState(doc):
    """What the GUI compares to tell a later change (the user's) from the document as the check
    leaves it: the objects edited since the open (CompatCheck's own stand-in, the recompute's
    tail), the object names (a deletion, an object added with its defaults) and the undo count (a
    GUI command's transaction)."""
    state = {"names": sorted(o.Name for o in doc.Objects)}
    try:
        state["edits"] = sorted(App.getEditsSinceOpen(doc))
    except Exception:
        state["edits"] = []
    state["undo"] = getattr(doc, "UndoCount", 0)
    return state


def _flag(doc, name, message, bound=False):
    """Sets the document flag `name` (App.setCompatFlag, ops#323 PR E2): `LegacyCopy` refuses a
    save in place, `NoLegacyCopy` makes the GUI ask first."""
    try:
        App.setCompatFlag(doc, name, message, bound)
    except Exception as e:  # a build without the flags
        App.Console.PrintLog(f"{_PREFIX}no {name} flag ({e})\n")


# Files to open once without the check, shown as saved ("Reopen as saved"): canonical paths
_asSaved = set()


def _takeAsSaved(path):
    """Whether `path` was asked to be reopened as saved; the request is used up."""
    key = _canonical(path)
    if key in _asSaved:
        _asSaved.discard(key)
        return True
    return False


def reopenAsSaved(name):
    """Closes the document `name` without saving (its file is unchanged) and opens its file again
    as saved: no check and no naming migration, flagged `LegacyCopy` (notes/upgrade-check-e2.md 4).
    Returns the new document, or None when it has no file."""
    doc = App.getDocument(name)
    path = doc.FileName
    if not path:
        return None
    key = _canonical(path)
    _asSaved.add(key)
    try:
        App.closeDocument(name)
        reports.pop(name, None)
        return App.openDocument(path)
    finally:
        _asSaved.discard(key)  # used by the open, or dropped if it failed


def _resetModified(doc):
    if not App.GuiUp:
        return
    try:
        import FreeCADGui

        guiDoc = FreeCADGui.getDocument(doc.Name)
        if guiDoc is not None:
            guiDoc.Modified = False
    except Exception:
        pass


# ---------------------------------------------------------------------------------------------
# The legacy copy
# ---------------------------------------------------------------------------------------------


def _unchanged(path, key):
    try:
        st = os.stat(path)
    except OSError:
        return False
    return st.st_size == key["size"] and st.st_mtime_ns == key["mtime"]


def _freeName(folder, base):
    stem, ext = os.path.splitext(base)
    candidate = os.path.join(folder, base)
    n = 2
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{stem}.{n}{ext}")
        n += 1
    return candidate


def _copySet(folder, files):
    """Copies `files` [(path, release)] into `folder` (made if needed), never overwriting, and
    appends LEGACY.txt. Returns {source path: copy path}."""
    os.makedirs(folder, exist_ok=True)
    copies = {}
    for path, _release in files:
        target = _freeName(folder, os.path.basename(path))
        shutil.copy2(path, target)
        copies[path] = target
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with open(os.path.join(folder, LEGACY_RECORD), "a", encoding="utf-8") as fh:
        for path, release in files:
            fh.write(
                f"{os.path.basename(copies[path])}\tsaved by {savedBy(release)}\t"
                f"copied {stamp} by {buildName()}\n"
            )
    return copies


def _carriedThrough(path):
    """The check of the file `path` came to its end: a save needs no copy of it any more"""
    _pending.pop(_canonical(path), None)


def _leftOut(path, quiet=False):
    """The check of the file `path` came to its end, but some objects were not compared (ops#1527),
    or, `quiet`, their shapes are only divided differently (ops#1530): a save still keeps the file
    as it was first"""
    pending = _pending.get(_canonical(path))
    if pending is not None:
        pending["left"] = True
        pending["quiet"] = quiet


def notCarriedThrough(path):
    """Whether the file `path` was opened here and its check did not come to its end (ops#1517)"""
    pending = _pending.get(_canonical(path)) if path else None
    return pending is not None and not pending.get("left")


def noteRecovered(path):
    """A crash's recovery opened a document in the place of the file `path` (DocumentRecovery). The
    file is pending, like one whose check was stopped, when an older release saved it and the cache
    holds no verdict for it: the list of pending files died with the crashed session."""
    if not path or not _enabled() or not os.path.isfile(path) or isLegacyCopy(path):
        return
    try:
        with zipfile.ZipFile(path) as archive, archive.open("Document.xml") as fh:
            found = re.search(rb'<Document\b[^>]*\bForkRelease="(\d+)"', fh.read(1 << 16))
        release = int(found.group(1)) if found else 0
        if release < BETA_RELEASE or release >= App.getForkRelease() or _underHome(path):
            return
        key = fileKey(path)
        cached = _cacheEntry(key) or {}
        if cached.get("verdict") == "same" and not _leftSome(cached):
            return
        if cached.get("verdict") == "differ" and os.path.isfile(cached.get("copy") or ""):
            return
        _pending[_canonical(path)] = {"path": path, "release": release, "key": key, "files": []}
        if cached.get("verdict") in ("same", SAME_IN_PART) and not cached.get("limited"):
            _leftOut(path)
        elif cached.get("verdict") == "differ" and cached.get("quiet") is True:
            _leftOut(path, quiet=True)
    except Exception as e:
        _warn(f"'{path}': not read ({type(e).__name__}: {e})")


def keepBeforeSave(path):
    """Document::saveToFile() calls this before it writes to `path`, for any document: a file whose
    check was not carried through, or left objects out (ops#1527), is first kept as a legacy copy
    (ops#1517). Returns "" when the save
    may go on, else why it is refused: no copy could be made. Refused once: the document is then
    flagged NoLegacyCopy, so that the GUI asks at the next save and a script's goes on; the copy is
    tried again at each."""
    if not _pending:
        return ""
    place = _canonical(path)
    pending = _pending.get(place)
    if pending is None:
        return ""
    if not os.path.isfile(path):
        return ""  # nothing to keep now; still pending, a drive can come back
    try:
        key = pending["key"]
        if key is None or not _unchanged(path, key):
            now = fileKey(path)
            if key is not None and key["sha256"] != now["sha256"]:
                # Another version by now, not the file opened: the save guard has its own copies
                del _pending[place]
                return ""
            pending["key"] = now
        copy, where = _legacyCopy(None, pending, pending["files"])
    except Exception as e:
        copy, where = None, f"{type(e).__name__}: {e}"
    quiet = bool(pending.get("quiet"))
    if quiet and copy:
        _tell(f"'{os.path.basename(path)}' as it was is kept as {copy}", quiet=True)
        return ""
    what = "did not compare every object" if pending.get("left") else "was not carried through"
    if copy:
        _warn(
            f"the check of '{os.path.basename(path)}' (saved by {savedBy(pending['release'])}) "
            f"{what}: the file as it was is kept as {copy}"
        )
        return ""
    if pending.get("refused"):
        _warn(f"'{os.path.basename(path)}' is replaced, and no copy of it as it was could be made ({where})")
        if pending["key"] is None:
            del _pending[place]  # never read: the file saved now could not be told from it
        return ""
    pending["refused"] = True
    why = f"no copy of the file as it was could be made ({where})"
    for doc in App.listDocuments().values():
        if doc.FileName and _canonical(doc.FileName) == place:
            _flag(doc, "NoLegacyCopy", why)
    if pending.get("later"):
        return (
            f"it holds {releaseName(pending['release'])}'s results, not compared with "
            f"{buildName()}'s, and {why}. Save again to replace it"
        )
    if quiet:
        return (
            f"{buildName()} divides or stores its shapes differently than "
            f"{savedBy(pending['release'])}, which saved it, and {why}. Save again to replace it"
        )
    return f"its check against {buildName()} {what}, and {why}. Save again to replace it"


def _copied(copies, path, state):
    """_legacyCopy()'s result: every file of the set is kept now, so no later save copies it"""
    for source in copies:
        _carriedThrough(source)
    for other in _state.values():
        if other.get("path") in copies:
            other["copy"] = copies[other["path"]]
    _noteCopies(copies)
    state["copy"] = copies[path]
    return copies[path], ""


def _legacyCopy(doc, state, others=None):
    """The file as it was, with every other older-release document of the open from its folder
    (their relative links resolve among the copies; `others`, or those of the open under way).
    Beside the file first, in the user's FreeCAD folder if that fails. Returns (copy path or None,
    why not)."""
    if not keepCopies:
        return None, "only compared"
    path = state["path"]
    if not _unchanged(path, state["key"]):
        return None, "the file changed on disk since it was read"
    folder = os.path.dirname(os.path.abspath(path))
    files = [(path, state["release"])]
    for other in _state.values() if others is None else others:
        p = other.get("path")
        if (
            p
            and p != path
            and os.path.dirname(os.path.abspath(p)) == folder
            and _unchanged(p, other["key"])
        ):
            files.append((p, other["release"]))
    reasons = []
    beside = os.path.join(folder, f"legacy-before-{_folderTag()}")
    try:
        return _copied(_copySet(beside, files), path, state)
    except OSError as e:
        reasons.append(f"beside the file: {e}")
    fallback = os.path.join(
        App.getUserAppDataDir(),
        "CompatCheck",
        "legacy",
        state["key"]["sha256"][:12],
        f"legacy-before-{_folderTag()}",
    )
    try:
        return _copied(_copySet(fallback, files), path, state)
    except OSError as e:
        reasons.append(f"in the FreeCAD folder: {e}")
    return None, "; ".join(reasons)


# ---------------------------------------------------------------------------------------------
# The check beside the program (ops#1556): a second process compares the older file, not the
# document, which holds new results as soon as it is edited
# ---------------------------------------------------------------------------------------------


# What the second process computes with: these groups as they are, and of the documents' settings
# those that decide a result
SETTINGS = tuple(f"User parameter:BaseApp/Preferences/Mod/{m}" for m in ("Part", "PartDesign", "Sketcher", "Assembly"))


def _settings():
    """{group: [(type, name, value)]} for CompatChild.py"""
    found = {}

    def read(path):
        group = App.ParamGet(path)
        found[path] = [list(entry) for entry in group.GetContents() or ()]
        for name in group.GetGroups():
            read(f"{path}/{name}")

    for path in SETTINGS:
        read(path)
    path = "User parameter:BaseApp/Preferences/Document"
    group = App.ParamGet(path)
    found[path] = [
        ["Boolean", "MigrateNamingOnOpen", group.GetBool("MigrateNamingOnOpen", True)],
        # its default is another one without a window (Document::fileInputRetryPolicy)
        ["Integer", "RetryOnFileInputs", group.GetInt("RetryOnFileInputs", 1 if App.GuiUp else 2)],
        [
            "Boolean",
            "RetryOnFileInputsEveryFeature",
            group.GetBool("RetryOnFileInputsEveryFeature", False),
        ],
        ["Boolean", "NoPartialLoading", True],  # what is loaded in part is not compared
    ]
    return found


def _filesToCompare(doc):
    """{canonical place: {"place", "source", "sha256"}} for `doc` and the documents it reads from, as
    they were before this release. Raises OSError with the reason when one isn't known."""
    files = {}
    asOpened = True
    plain = []
    for other in CompatLater.readBy(doc):
        if not other.FileName:
            raise OSError(f"'{other.Label}', which it reads, is in no file")
        held = _heldResults(other)
        if not held:
            plain.append(other)
            continue
        marked = next((m for m in held if m[1]), held[0])
        source = _oldFile(other, marked[1])
        if source is None:
            raise OSError(
                f"the file with the older results of '{other.Label}' was not found"
                if marked[1]
                else f"objects of an older release were pasted into '{other.Label}'"
            )
        asOpened = asOpened and _canonical(source) == _canonical(other.FileName)
        files[_canonical(other.FileName)] = {
            "place": other.FileName,
            "source": source,
            "sha256": marked[1].split(":")[0],
        }
    for other in plain:
        # Its file on disk is the one the older results were computed from only as long as nothing
        # was saved since the open
        if not asOpened:
            raise OSError(f"'{other.Label}', which it reads, may have changed since")
        files[_canonical(other.FileName)] = {
            "place": other.FileName,
            "source": other.FileName,
            "sha256": None,
        }
    return files


def _tryKey(doc):
    """What _tried holds for it: pasted objects bring no file, and are refused once per document"""
    return heldFile(doc) or doc.Name


def _toCompare(doc):
    """The document's older results (_heldResults()) if they are still to be compared by themselves:
    not tried in this session, not compared before"""
    if getattr(doc, "Temporary", False):
        return None
    held = _heldResults(doc)
    # with objects pasted since, the older file is still the one to compare, and once
    marked = next((m for m in held if m[1]), held[0] if held else None)
    if marked and _tryKey(doc) not in _tried and not _comparedBefore(marked[1]):
        return marked
    return None


def waitingToCompare():
    """The open documents that the next compareLater() takes, for the note while another one runs"""
    found = {name: _toCompare(doc) for name, doc in App.listDocuments().items()}
    return [name for name, marked in found.items() if marked and marked[1]]


def compareLater(asked=False):
    """Starts the comparison of the open documents that show an older release's results and were not
    compared yet: by itself once a session for each, with enough memory free. `asked`: the active
    document's and those it reads from, in any case. Returns (the CompatLater.Comparison or None,
    {document name: None, or why it is not compared}); its poll() ends in adopt()."""
    answers = {}
    files = {}
    main = []
    active = App.ActiveDocument if asked else None
    for doc in CompatLater.readBy(active) if active else App.listDocuments().values():
        if asked:
            marked = None if getattr(doc, "Temporary", False) else _olderResults(doc)
        else:
            marked = _toCompare(doc)
        if not marked:
            continue
        _tried.add(_tryKey(doc))
        try:
            files.update(_filesToCompare(doc))
            main.append(doc.FileName)
            answers[doc.Name] = None
        except (OSError, ValueError) as e:
            answers[doc.Name] = str(e)
    if not main:
        return None, answers
    why = None
    program = CompatLater.consoleProgram(App.getHomePath())
    if program is None:
        why = "FreeCADCmd was not found"
    else:
        size = 0.0
        for entry in files.values():
            try:
                size += CompatLater.shapesMB(entry["source"])
            except (OSError, zipfile.BadZipFile):
                pass
        needed = CompatLater.neededMemoryGB(size)
        free = CompatLater.freeMemoryGB()
        if free is None or free < needed:
            why = f"it needs about {needed:.0f} GB of free memory"
            if asked:
                _warn(f"the comparison goes on, but {why}: the computer can get very slow")
                why = None
    if why is None:
        comparison = CompatLater.Comparison(program, list(files.values()), main, _settings())
        try:
            comparison.start()
            return comparison, answers
        except OSError as e:
            why = str(e)
    return None, {name: before or why for name, before in answers.items()}


def adopt(documents):
    """The second process's reports (CompatLater.Comparison.poll()): remembers them, and ends the
    mark of a document whose older results are this build's too. One with others gets its report
    in `reports`, as after a check at the open, with "later", also where it was recomputed since.
    A difference nobody was told, its document closed meanwhile, is not remembered: the next open
    compares it again. Returns the names of these, and {name: why} of the documents that were not
    compared, or not in full."""
    data = _loadCache() or {"format": 1, "entries": {}}
    compared = data.setdefault("compared", {})
    speed = _speed(data)
    entries = {}
    for found in documents:
        entry = found.get("entry")
        if isinstance(found.get("check"), list):
            place = _canonical(found["place"])
            speed.pop(place, None)
            speed[place] = found["check"]
        if not isinstance(entry, dict) or entry.get("release") != App.getForkRelease():
            continue
        entry = {k: v for k, v in entry.items() if k not in ("path", "size", "mtime", "copy")}
        compared.pop(found["sha256"], None)
        entries[found["sha256"]] = entry
    untold = {s for s, e in entries.items() if e.get("verdict") == "differ" and e.get("quiet") is not True}
    _remember(data, {s: e for s, e in entries.items() if s not in untold}, speed)
    differ = []
    missed = {}
    seen = set()
    told = {}
    reported = {found["sha256"]: found.get("report") or {} for found in documents}
    for doc in App.listDocuments().values():
        held = [(m, m[1].split(":")[0]) for m in _heldResults(doc)]
        marked, sha256 = next(((m, s) for m, s in held if s in reported), (None, None))
        if marked is None:
            continue
        seen.add(sha256)
        entry = entries.get(sha256)
        if entry is None:
            missed[doc.Name] = "the second process could not check it"
            continue
        try:
            _adoptOne(doc, marked, entry, reported[sha256])
        except Exception as e:
            missed[doc.Name] = f"{type(e).__name__}: {e}"
            continue
        if entry.get("verdict") not in ("same", "differ"):
            missed[doc.Name] = f"{buildName()} {PARTLY}"
        if reports.get(doc.Name, {}).get("later"):
            differ.append(doc.Name)
            told[sha256] = entry
    if told:
        _remember(_loadCache() or {"format": 1, "entries": {}}, told, speed)
    closed = untold - seen
    _tried.difference_update([file for file in _tried if file.split(":")[0] in closed])
    return differ, missed


def _remember(data, entries, speed):
    """Writes `entries` {SHA-256 of an older file: what it was compared with} into the cache's `data`"""
    compared = data.setdefault("compared", {})
    compared.update(entries)
    for sha256 in list(compared)[: max(0, len(compared) - CACHE_LIMIT)]:
        del compared[sha256]
    data["speed"] = speed
    _writeCache(data)


def _adoptOne(doc, marked, entry, report):
    release, file = marked
    recomputed = marked != _olderResults(doc)
    path = doc.FileName
    old = _oldFile(doc, file)
    onDisk = bool(old and path) and _canonical(old) == _canonical(path)
    key = fileKey(path) if onDisk else None
    if _endMark(doc, entry, recomputed):
        copy = None
        App.Console.PrintLog(f"{_PREFIX}'{doc.Label}': compared, {buildName()}'s results are the same\n")
    elif entry.get("verdict") == "differ":
        copy = old
        if onDisk:
            pending = _pending.get(_canonical(path))
            copy, _where = _legacyCopy(
                None,
                {"path": path, "release": release, "key": key},
                pending["files"] if pending else [],
            )
        reports[doc.Name] = {
            **report,
            "path": _canonical(path),
            "copy": copy,
            "later": True,
            "recomputed": recomputed,
            "lines": [],
            "edits": documentState(doc),
        }
        for line in report.get("lines") or ():
            _warn(line, doc.Name)
        if copy:
            _warn(f"  the file as it was is kept as {copy}", doc.Name)
    else:
        return  # in part only
    if key is not None:
        # The file as it was is still the one on disk: its next open knows the verdict
        data = _loadCache()
        if data:
            data["entries"][key["path"]] = {**entry, **key, **({"copy": copy} if copy else {})}
            _writeCache(data)


# ---------------------------------------------------------------------------------------------
# The check on a document already open (the gate's pass 5, scripts)
# ---------------------------------------------------------------------------------------------


# The status a stopped recompute leaves on the feature it stopped: Document::_recomputeFeature's
# catch of Base::AbortException (an Esc on the progress bar), and what a geometry call that Esc
# stopped says, somewhere in the feature's error (KernelBudget's, the booleans')
ABORT_STATUSES = ("User abort",)
ABORT_MARKS = ("User aborted", " was stopped with Esc after ")


def stopped(doc, already=()):
    """The objects of `doc` whose recompute the user stopped, by their status, but those in
    `already` (not run, so their status is the file's): a stopped recompute checks nothing (review
    pr323e-r3 R3-1). The open also counts the stops, which not every feature reports (finish())."""
    found = []
    for obj in doc.Objects:
        if obj.Name in already:
            continue
        try:
            status = obj.getStatusString()
            if status in ABORT_STATUSES or any(mark in status for mark in ABORT_MARKS):
                found.append(obj.Name)
        except Exception:
            pass
    return found


# The time limit for one feature's geometry (Part preference GeometryTimeLimit) counts CPU time, so
# whether a feature reaches it depends on the machine: a feature it stops at the check is not a
# result change, and is not checked (ops#1493, option b). Every error of the limit names the
# preference (KernelBudget's `limitText`, PartDesign's check of the result); the memory limit's
# name GeometryMemoryLimit instead and keep today's comparison
TIME_LIMIT_MARK = "GeometryTimeLimit"
LIMIT_REASON = "not checked: the time limit for one feature's geometry stopped it, which depends on the machine"


def timeLimited(doc, already=(), invalidBefore=()):
    """{object name: status} of `doc`'s objects the recompute left invalid with the time limit's
    error, that were valid in the file (one invalid in it says nothing of this build) and are
    compared otherwise."""
    found = {}
    for obj in doc.Objects:
        if obj.Name in already or obj.Name in invalidBefore or "Invalid" not in obj.State:
            continue
        try:
            status = obj.getStatusString()
        except Exception:
            continue
        if TIME_LIMIT_MARK in status:
            found[obj.Name] = status
    return found


def _withDependants(doc, names, notCompared, why):
    """Puts `names` and what depends on them in `doc` into `notCompared` (`why`, and "depends on
    ..." for a dependant), keeping a reason already there. Returns the set of them all."""
    closure = set()
    for objName in names:
        notCompared.setdefault(objName, why)
        closure.add(objName)
        obj = doc.getObject(objName)
        for dependant in obj.InListRecursive if obj is not None else ():
            if dependant.Document is doc:
                notCompared.setdefault(dependant.Name, f"depends on {obj.Label} ({why})")
                closure.add(dependant.Name)
    return closure


def _readsLimited(doc, limitedAll, already=()):
    """{object name: why} of `doc`'s objects that read an object of another document the time
    limit stopped at this open's check (`limitedAll`: (document name, object name) pairs)."""
    found = {}
    if not limitedAll:
        return found
    for obj in doc.Objects:
        if obj.Name in already:
            continue
        for dep in obj.OutListRecursive:
            other = dep.Document
            if other is not None and other is not doc and (other.Name, dep.Name) in limitedAll:
                found[obj.Name] = f"reads {other.Label}'s {dep.Label}"
                break
    return found


def _showSavedResults(doc, state, limited, closure, foreign=()):
    """The saved shapes of the objects the time limit stopped at the check and of what depends on
    them (here or through another document), put back: the file's results stay shown (ops#1493).
    Each is left touched, so the next recompute runs it again in this build's code. Frozen objects
    are left as they are. A shape the open's record doesn't hold (a check of part of the file)
    stays as the recompute left it, and the warning says so."""
    saved = state.get("beforeShapes", {})
    notBack = []
    for objName in sorted(closure):
        obj = doc.getObject(objName)
        if obj is None or _isFrozen(obj):
            continue
        shape = saved.get(objName)
        back = False
        if shape is not None:
            try:
                obj.Shape = shape
                back = True
            except Exception as e:
                App.Console.PrintLog(f"{_PREFIX}{objName}: saved shape not put back ({e})\n")
        elif objName not in saved and _shapeless(obj):
            back = True  # nothing to put back
        if not back:
            notBack.append(obj.Label)
        obj.touch()
    _report(doc.Name, timeLimited=dict(limited), notShownAsSaved=notBack)
    shown = (
        "Its saved result is shown (and what depends on it)"
        if not notBack
        else f"Its saved result is shown, but for {', '.join(notBack[:5])}"
    )
    # The objects the limit stopped, or those that read one in another file
    for objName in sorted(limited) or sorted(foreign):
        obj = doc.getObject(objName)
        label = obj.Label if obj is not None else objName
        what = (
            "the time limit for one feature's geometry (Part preference GeometryTimeLimit) "
            "stopped it"
            if objName in limited
            else "it depends on a feature of another file that the time limit for one feature's "
            "geometry (Part preference GeometryTimeLimit) stopped"
        )
        _warn(
            f"'{doc.Label}': {label} not checked: {what}, which depends on the machine. "
            f"{shown}, and the next recompute runs it again",
            doc.Name,
        )


def _shapeless(obj):
    """Whether `obj` has no shape the record would hold."""
    try:
        return CompatRecord._shapeOf(obj) is None
    except Exception:
        return False


def invalidNow(doc):
    """The names of `doc`'s objects that are invalid now."""
    return {obj.Name for obj in doc.Objects if "Invalid" in obj.State}


def stillTouched(doc, already=(), invalidBefore=()):
    """{object name: why} of the objects of `doc` a recompute left touched, and what depends on
    them: features after a Body's roll-back bar, or a recompute stopped part way (review
    pr323e-r1 R1-1). Their saved results were not recomputed, so they can't be compared, and a
    "same" isn't cached."""
    held = {}
    unrun = set()
    for obj in doc.Objects:
        # An invalid object ran and failed (a failure stays touched): it is compared, valid ->
        # invalid being a result change (review pr323e-r2 R2-1); unless it was invalid already
        # before the recompute, when its state says nothing about this one (R3-2)
        if obj.Name in already or "Touched" not in obj.State:
            continue
        if "Invalid" not in obj.State:
            held[obj.Name] = "not recomputed (after a roll-back bar, or the recompute stopped)"
            unrun.add(obj.Name)
        elif obj.Name in invalidBefore:
            held[obj.Name] = "invalid in the file and after the recompute"
    for objName in list(held):
        obj = doc.getObject(objName)
        for dependant in obj.InListRecursive:
            if dependant.Document is not doc or dependant.Name in already:
                continue
            # An object that may have run and failed again passes the hold on only to what the
            # recompute left touched: a dependant that ran is compared, its valid -> invalid
            # being a result change (review pr323e-r4 R4-1)
            if objName in unrun or "Touched" in dependant.State:
                held.setdefault(dependant.Name, f"depends on {obj.Label} ({held[objName]})")
    return held


def heldByBar(doc):
    """(held, closure): the names of `doc`'s objects a Body's roll-back bar holds
    (`PartDesign.Body.holds`: a solid feature after the bar, the rolled-back Body itself), which a
    recompute leaves unrun, and those with what depends on them in `doc`. The file decides them:
    an unchanged file holds them again at every open."""
    held = set()
    for body in doc.Objects:
        try:
            if not body.isDerivedFrom("PartDesign::Body") or not hasattr(body, "holds"):
                continue
            for obj in [body] + list(body.Group):
                if body.holds(obj):
                    held.add(obj.Name)
        except Exception:
            continue
    closure = set(held)
    for name in held:
        obj = doc.getObject(name)
        for dependant in obj.InListRecursive if obj is not None else ():
            if dependant.Document is doc:
                closure.add(dependant.Name)
    return held, closure


def _purgeHeld(doc, state, uncompared=()):
    """Clears the Touched flag the check's touch-all left on what a roll-back bar held: not run, as
    at a plain open, which leaves them as saved (ops#1449). Only objects that were not touched
    before the pass, and only when the check found no difference (a difference may change what
    they read). Not an object whose saved result may be stale against what the recompute just
    computed (review prucf-r1 R1-2): one that is itself in `uncompared` (left out of the
    comparison before the recompute, changed in place, or a shape the recompute changed at all,
    within the tolerance or not) or depends on one, or that depends on another document this
    open recomputed. Rolling the bar forward must run those. A frozen object alone makes nothing
    stale: it keeps its saved result, which is what those after it read (ops#1528)."""
    before = state.get("touchedBefore")
    if before is None:
        return
    uncompared = set(uncompared)
    recomputed = set(state.get("recomputedDocs", ())) - {doc.Name}
    for name in sorted(state.get("barHeld", ())):
        obj = doc.getObject(name)
        if obj is None or name in before or "Touched" not in obj.State or "Invalid" in obj.State:
            continue
        if name in uncompared or any(
            (dep.Document is doc and dep.Name in uncompared)
            or (dep.Document is not None and dep.Document.Name in recomputed)
            for dep in obj.OutListRecursive
        ):
            continue
        try:
            obj.purgeTouched()
        except Exception as e:
            App.Console.PrintLog(f"{_PREFIX}{name}: left touched ({e})\n")


def _showsSaved(doc):
    """Whether `doc`, open now, shows the results an older build saved and this open doesn't
    recompute: a legacy copy or a file reopened as saved (its LegacyCopy flag, which holds while
    the document has that file), a file warned before in this open (touched at finish()), or one
    whose results nobody has compared yet (ops#1556)."""
    if _state.get(doc.Name, {}).get("warned") or _olderResults(doc):
        return True
    try:
        return bool(App.getCompatFlag(doc, "LegacyCopy"))
    except Exception:  # a build without the flags
        return False


def notComparedOf(doc):
    """{object name: why} of what a check of `doc` leaves out, from what its restore recorded
    alone: objects touched at the restore for a reason other than a naming migration, what
    depends on them in `doc`, and frozen objects (alone: FROZEN)."""
    reasons = dict(App.getRestoreTouches(doc))
    notCompared = dict(reasons)
    for objName, why in reasons.items():
        obj = doc.getObject(objName)
        for dependant in obj.InListRecursive if obj is not None else ():
            if dependant.Document is doc:
                notCompared.setdefault(dependant.Name, f"depends on {obj.Label} ({why})")
    for obj in doc.Objects:
        if _isFrozen(obj):
            notCompared.setdefault(obj.Name, FROZEN)
    return notCompared


def checkDocument(doc):
    """Checks `doc`, opened and not yet recomputed, against its recompute: records it now, touches
    every object but frozen ones, recomputes, solves its assemblies, records again and compares.
    Makes no copy, writes no cache and no `Meta`. Returns {"before", "after", "differences":
    {object: lines}, "notCompared": {object: why}, "timeLimited": {object: status}}: what the time
    limit for one feature's geometry stopped is in "notCompared" too (ops#1493), and so is what
    couldn't be read (ops#1520)."""
    unread = {}
    before = _record(doc, unread)
    notCompared = notComparedOf(doc)
    invalidBefore = invalidNow(doc)
    for obj in doc.Objects:
        if not _isFrozen(obj):
            obj.touch()
    doc.recompute()
    _solveAssemblies(doc)
    after = _record(doc, unread)
    limited = timeLimited(doc, notCompared, invalidBefore)
    _withDependants(doc, limited, notCompared, LIMIT_REASON)
    notCompared.update(stillTouched(doc, notCompared, invalidBefore))
    for objName, why in unread.items():
        notCompared.setdefault(objName, f"could not be read ({why})")
    halted = stopped(doc, notCompared)
    if halted:
        notCompared.update({o.Name: "the recompute was stopped" for o in doc.Objects})
    return {
        "before": before,
        "after": after,
        "differences": compareRecords(before, after, notCompared),
        "notCompared": notCompared,
        "timeLimited": limited,
    }
