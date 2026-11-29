# SPDX-License-Identifier: LGPL-2.1-or-later
"""Cases for ops#1152 (profile edges on one curve joined before a revolution): the ops#1149 review's
front-rim cases (i1149_join_switch), revolved.

The same plate profile 20 x 10 (at scale 1), its front side (y = 0) drawn as two lines meeting at
J = (10, jy), and the same edits. It is turned 90 degrees about a line parallel to the sketch's y
axis through (-5, 0), in place of the pad. The Fillet (radius 1) is on the front side's edge on the
start face (the sketch plane): the profile's edge kept as is, the pad's bottom rim's
counterpart (the generated end-face rim is i1152_revolve_ends' `EndRim*`); the three cases that start at a
corner (BentRimStraightened*) take a Chamfer (size 1) there instead."""

import FreeCAD as App
import Part

from PartDesignTests.Scenarios.cases import i1149_join_switch as js
from PartDesignTests.Scenarios.harness import Chamfered, Filleted, edge, pieces
from PartDesignTests.Scenarios import models as m

V = App.Vector


class _Revolved:
    """Mixed in before an i1149 front-rim case: a revolution in place of the pad, the rim on the
    start face."""

    ISSUE = "ops#1152"
    FOUND_BY = "design ops#1152 (fx1122 6)"
    dress = "fillet"

    def rimTest(self, side="all"):
        depth, mid = self.s(10), self.s(10)

        def test(e):
            if abs(e.BoundBox.ZMin) > 1e-6 or abs(e.BoundBox.ZMax) > 1e-6:
                return False
            if e.BoundBox.YMax > 0.25 * depth:
                return False
            if side == "left":
                return e.BoundBox.XMax < mid + 1e-6
            if side == "right":
                return e.BoundBox.XMin > mid - 1e-6
            return True

        return test

    def build(self, doc):
        body = m.body(doc)
        geometry = [Part.LineSegment(V(*a, 0), V(*b, 0)) for a, b in self.lines()]
        profile = m.sketch(doc, "Profile", geometry, body)
        axis = body.newObject("PartDesign::Line", "Axis")
        axis.MapMode = "Deactivated"
        axis.Placement = App.Placement(V(-self.s(5), 0, 0), App.Rotation(V(1, 0, 0), -90))
        revolution = body.newObject("PartDesign::Revolution", "Revolution")
        revolution.Profile = profile
        revolution.ReferenceAxis = (axis, [""])
        revolution.Angle = 90.0
        revolution.Refine = self.refine
        doc.recompute()
        picked = pieces(edge("line", where=self.rimTest(self.pick)))
        if self.dress == "chamfer":
            chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
            chamfer.Base = (revolution, picked.select(revolution.Shape))
            chamfer.Size = self.s(1)
            self.ref("chamfer_rim", chamfer, "Base", self.rim, Chamfered(self.s(1)))
            return
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (revolution, picked.select(revolution.Shape))
        fillet.Radius = self.s(1)
        self.ref("fillet_rim", fillet, "Base", self.rim, Filleted(self.s(1)))


class RevJoinedRimBent(_Revolved, js.JoinedRimBent):
    """Straight, then the joint is dragged to (10, -3): the round belongs on both pieces."""


class RevJoinedRimBentYoungerLeft(_Revolved, js.JoinedRimBentYoungerLeft):
    """The same with the right piece drawn first."""


class RevJoinedRimBentRefined(_Revolved, js.JoinedRimBentRefined):
    """The same with Refine on."""


class RevJoinedRimBentAndBack(_Revolved, js.JoinedRimBentAndBack):
    """Straight, bent, straight again: the round is on the whole rim after each step."""


class RevBentRimStraightenedYounger(_Revolved, js.BentRimStraightenedYounger):
    """A corner; a Chamfer (size 1) on the younger piece's rim; the joint dragged onto the line:
    the chamfer runs along the one edge, or breaks loudly. A Chamfer, not the round: a round
    ending at the corner on the revolved walls fails the rolling-ball check at build."""

    dress = "chamfer"
    REFS = ("chamfer_rim",)


class RevBentRimStraightenedOlder(_Revolved, js.BentRimStraightenedOlder):
    """The same with the chamfer on the older piece's rim."""

    dress = "chamfer"
    REFS = ("chamfer_rim",)


class RevBentRimStraightenedAndBackYounger(_Revolved, js.BentRimStraightenedAndBackYounger):
    """Corner, straight, corner again: the chamfer is back on the younger piece's rim only."""

    dress = "chamfer"
    REFS = ("chamfer_rim",)


class RevRimLineSplitInSketch(_Revolved, js.RimLineSplitInSketch):
    """The front side one line, split in the Sketcher at x = 7: the rim is the same edge."""

    ISSUE = "ops#1152"


class RevJoinedRimOlderRedrawn(_Revolved, js.JoinedRimOlderRedrawn):
    """Straight; the older piece deleted and drawn again in place: the same rim edge."""


class RevJoinedRimOlderGoneYoungerExtended(_Revolved, js.JoinedRimOlderGoneYoungerExtended):
    """Straight; the older piece deleted, the younger pulled over the whole side."""


class RevJoinedRimJointMoved(_Revolved, js.JoinedRimJointMoved):
    """Straight; the joint slides along the line to x = 4: the same rim edge."""


class RevJoinedRimPieceSplit(_Revolved, js.JoinedRimPieceSplit):
    """Straight; the right piece split in the Sketcher at x = 15: one rim edge still."""
