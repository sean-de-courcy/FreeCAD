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

"""The corpus's models of declared result changes (FreeCAD-CH ops#1367). Same conventions as
`models.py`.

Each model is the smallest designed shape on which one `compat-change` PR changes what a saved
file computes at its recompute, so that PR can record its `delta.json` rows against it. They are
saved by fork-2.0.0 into the partial generation gen8 (both halves). Each docstring names the PR,
the shape, and the result before and after it. The builders check only what both sides agree on
(validity and the exact volumes), since the generation's build is the one before the change.
"""

import math

import FreeCAD as App
import Part

from PartDesignTests.Compat.models import attachedSketch, plane
from PartDesignTests.Compat.models_partdesign import newBody
from PartDesignTests.Scenarios import models as m

V = App.Vector


def straightCubic(a, b):
    """A cubic B-spline from a to b whose poles lie on the line ab (a straight spline)."""
    curve = Part.BSplineCurve()
    poles = [a + (b - a) * (k / 3.0) for k in range(4)]
    curve.buildFromPolesMultsKnots(poles, [4, 4], [0.0, 1.0], False, 3)
    return curve


def RefineStraightSplineWall(make):
    """A Pad of a 10 mm square whose y = 0 side is two straight cubic B-splines (0..5, 5..10),
    2 high, Refine on (fork PR 673, ops#1303 site L).

    Before: the y = 0 wall stays two SurfaceOfExtrusion faces (7 faces). After: one plane
    (6 faces, all planes), as Onshape. Volume 200 either way."""
    doc = make("RefineStraightSplineWall")
    body = newBody(doc, "Body")
    geometry = [
        straightCubic(V(0, 0, 0), V(5, 0, 0)),
        straightCubic(V(5, 0, 0), V(10, 0, 0)),
    ] + m.polyline([(10, 0), (10, 10), (0, 10), (0, 0)])
    sketch = attachedSketch(body, "Sketch", plane(body, "XY_Plane"), geometry)
    pad = m.pad(body, sketch, 2, "Pad")
    pad.Refine = True
    doc.recompute()
    return {"volumes": {"Pad": 200}}


R_ELLIPTIC = 5.0
LENGTH_ELLIPTIC = 10.0
TILT_ELLIPTIC = math.radians(35.0)


def sectorFace(start, end):
    """The sector of the circle about the origin, radius R_ELLIPTIC, start..end degrees."""
    circle = Part.Circle(V(), V(0, 0, 1), R_ELLIPTIC)
    arc = Part.ArcOfCircle(circle, math.radians(start), math.radians(end)).toShape()
    a, b = arc.Vertexes[0].Point, arc.Vertexes[-1].Point
    return Part.Face(Part.Wire([Part.makeLine(V(), a), arc, Part.makeLine(b, V())]))


def RefineEllipticWall(make):
    """A Part Fuse, Refine on, of two oblique extrusions of the sectors 0..100 and 100..360
    degrees of a circle, radius 5, along (0, sin 35, cos 35) x 10: an elliptic cylinder's
    wall in two pieces (fork PR 671, ops#1303 site U).

    Before: the wall stays two SurfaceOfExtrusion faces. After: one, with one seam edge.
    Volume pi 25 x 10 cos 35 either way."""
    doc = make("RefineEllipticWall")
    direction = V(0, math.sin(TILT_ELLIPTIC), math.cos(TILT_ELLIPTIC))
    pieces = []
    for name, (start, end) in (("SectorA", (0, 100)), ("SectorB", (100, 360))):
        face = m.feature(doc, name, sectorFace(start, end))
        extrusion = doc.addObject("Part::Extrusion", name + "Prism")
        extrusion.Base = face
        extrusion.DirMode = "Custom"
        extrusion.Dir = direction
        extrusion.LengthFwd = LENGTH_ELLIPTIC
        extrusion.Solid = True
        pieces.append(extrusion)
    fuse = doc.addObject("Part::Fuse", "Fuse")
    fuse.Base, fuse.Tool = pieces
    fuse.Refine = True
    doc.recompute()
    height = LENGTH_ELLIPTIC * math.cos(TILT_ELLIPTIC)
    return {"volumes": {"Fuse": math.pi * R_ELLIPTIC**2 * height}}


SLIVER_GAP = 0.005
SLIVER_R = 5.0


def SliverCrossingCap(make):
    """A Body: a 20 x 10 x 10 box Pad, then a half-disk Pad 0.2 high on its top (centre
    (10, 4.995), radius 5, the arc's half below the centre), whose arc passes the y = 0 wall by
    0.005 (fork PR 680, ops#1082: the sliver merge on by default).

    Before: the half-disk's overhang leaves a crossing cap, a planar face 0.005 wide at z = 10
    outside the wall. After: the cap is dropped into a tolerant joint edge (one face fewer),
    as Onshape. Volume 2000 + 25 pi / 2 x 0.2 (within the props tolerance after)."""
    doc = make("SliverCrossingCap")
    body = newBody(doc, "Body")
    box = attachedSketch(body, "BoxSketch", plane(body, "XY_Plane"), m.rectangle(0, 0, 20, 10))
    m.pad(body, box, 10, "Box")
    centre = V(10, SLIVER_R - SLIVER_GAP, 0)
    arc = Part.ArcOfCircle(Part.Circle(centre, V(0, 0, 1), SLIVER_R), math.pi, 2 * math.pi)
    left, right = V(10 - SLIVER_R, SLIVER_R - SLIVER_GAP, 0), V(10 + SLIVER_R, SLIVER_R - SLIVER_GAP, 0)
    boss = m.sketch(doc, "BossSketch", [arc, Part.LineSegment(right, left)], body, z=10)
    m.pad(body, boss, 0.2, "Boss")
    doc.recompute()
    return {"volumes": {"Boss": 2000 + math.pi * SLIVER_R**2 / 2 * 0.2}}


def HelixOnTubeWall(make):
    """A Body: a tube Pad (circles radius 30 and 26, 7 high), then an AdditiveHelix of the XZ
    rectangle x 29..30, z 6.5..7.5 about the Z axis, pitch 16, height 1.12, right-handed,
    Refine on (fork PR 675, ops#1303 site C1).

    Before: the helix's outer side, on radius 30, stays a B-spline face about 3e-5 off the
    cylinder beside the tube's wall. After: it is that cylinder and merges into the wall (one
    Cylinder face on radius 30), as Onshape."""
    doc = make("HelixOnTubeWall")
    body = newBody(doc, "Body")
    tube = attachedSketch(body, "TubeSketch", plane(body, "XY_Plane"), [m.circle(0, 0, 30), m.circle(0, 0, 26)])
    m.pad(body, tube, 7, "Tube")
    profile = attachedSketch(
        body, "Profile", plane(body, "XZ_Plane"), m.rectangle(29, 6.5, 30, 7.5)
    )
    helix = body.newObject("PartDesign::AdditiveHelix", "Helix")
    helix.Profile = profile
    helix.ReferenceAxis = (plane(body, "Z_Axis"), [""])
    helix.Mode = "pitch-height-angle"
    helix.Pitch = 16.0
    helix.Height = 1.12
    helix.LeftHanded = False
    helix.Refine = True
    doc.recompute()
    return {"volumes": {"Tube": math.pi * (30**2 - 26**2) * 7}}


MODELS = [
    RefineStraightSplineWall,
    RefineEllipticWall,
    SliverCrossingCap,
    HelixOnTubeWall,
]
