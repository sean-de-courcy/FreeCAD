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
saved by fork-2.0.0 into the partial generations gen8 and gen9 (both halves; gen9's before-states
may be recorded refusals: notes/compat-refusal-before-state.md). Each docstring names the PR,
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


def stored(doc, name, shape):
    """A Part::Feature holding `shape` as its saved BRep reads back: a restored shape can differ
    from the live one (pcurves, tolerances), and a feature built on it then computes differently
    at the reopen than before the save. So the live document starts from what the file holds."""
    restored = Part.Shape()
    restored.importBrepFromString(shape.exportBrepToString())
    return m.feature(doc, name, restored)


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
        face = stored(doc, name, sectorFace(start, end))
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
    left = V(10 - SLIVER_R, SLIVER_R - SLIVER_GAP, 0)
    right = V(10 + SLIVER_R, SLIVER_R - SLIVER_GAP, 0)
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
    tube = attachedSketch(
        body, "TubeSketch", plane(body, "XY_Plane"), [m.circle(0, 0, 30), m.circle(0, 0, 26)]
    )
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


def convexSolid(facePoints):
    """A convex polyhedron from its faces' vertex lists, each face turned away from the centroid."""
    points = [p for face in facePoints for p in face]
    centre = sum(points, V()) * (1.0 / len(points))
    faces = []
    for pts in facePoints:
        normal = V()
        for i, a in enumerate(pts):
            b = pts[(i + 1) % len(pts)]
            normal += V(
                (a.y - b.y) * (a.z + b.z), (a.z - b.z) * (a.x + b.x), (a.x - b.x) * (a.y + b.y)
            )
        faceCentre = sum(pts, V()) * (1.0 / len(pts))
        if normal.dot(faceCentre - centre) < 0:
            pts = pts[::-1]
        faces.append(Part.Face(Part.makePolygon(list(pts) + [pts[0]])))
    return Part.Solid(Part.Shell(faces))


def ngon(radius, z, n=12):
    return [
        V(radius * math.cos(2 * math.pi * k / n), radius * math.sin(2 * math.pi * k / n), z)
        for k in range(n)
    ]


def prism(points, height):
    return Part.Face(Part.makePolygon(list(points) + [points[0]])).extrude(V(0, 0, height))


def filletOf(doc, base, radius, test):
    """A Part Fillet of `base`, radius `radius`, on the edges whose ends all pass `test`."""
    fillet = doc.addObject("Part::Fillet", "Fillet")
    fillet.Base = base
    edges = [
        i + 1
        for i, edge in enumerate(base.Shape.Edges)
        if all(test(v.Point) for v in edge.Vertexes)
    ]
    fillet.Edges = [(i, radius, radius) for i in edges]
    return fillet, len(edges)


def FilletNotchCrease(make):
    """A Part Fillet, radius 5, of the 4 edges where a square peg meets a gable roof (fork PR 646,
    ops#1136: a mitre at vertices where two picked edges meet).

    Notch: a gable slab x, y -50..50, z -20 up to the eaves z 0 at y = +-50 and the ridge along x
    at z 2.5, fused with the square peg |x| + |y| <= 10, z -5..40, refined (12 faces, volume
    220033 1/3). Two of the peg's corners sit on the ridge: 4-edge vertices where two picked
    edges meet.

    Before: OCCT's corner blends at those vertices (18 faces, tolerance about 3.3, the round's
    volume 335.4). After: a crease (16 faces, tolerance about 1e-6, the round's volume 321.93,
    Onshape's)."""
    doc = make("FilletNotchCrease")

    def profile(x):
        return [V(x, -50, -20), V(x, 50, -20), V(x, 50, 0), V(x, 0, 2.5), V(x, -50, 0)]

    a, b = profile(-50.0), profile(50.0)
    slab = convexSolid([a, b] + [[a[k], a[(k + 1) % 5], b[(k + 1) % 5], b[k]] for k in range(5)])
    peg = prism([V(10, 0, -5), V(0, 10, -5), V(-10, 0, -5), V(0, -10, -5)], 45.0)
    notch = stored(doc, "Notch", slab.fuse(peg).removeSplitter())
    _, picked = filletOf(
        doc, notch, 5.0, lambda p: abs(p.x) + abs(p.y) <= 10 + 1e-6 and -1e-6 <= p.z < 39
    )
    doc.recompute()
    if picked != 4 or len(notch.Shape.Faces) != 12:
        raise AssertionError(f"Notch: {len(notch.Shape.Faces)} faces, {picked} picks")
    return {"volumes": {"Notch": 220033.0 + 1.0 / 3.0}}


RIDGE_CORNERS = (V(10, 0, 2.5), V(-10, 0, 2.5))


def FilletNotchCreaseRefs(make):
    """A Body on FilletNotchCrease's notch (see there): a PartDesign Fillet, radius 5, of the 4
    peg|roof edges, with a datum point on each of the fillet's vertices within 8 of a ridge corner
    and a TangentPlane on each such vertex and each curved face through it (fork PR 698, ops#1374:
    the migration of 2.0.0's vertex references on a corner that fork PR 646 mitres).

    Before (fork-2.0.0): OCCT's corner blends; the datums sit on the blends' vertices, some named
    by a corner blend face. After 646 alone, such a vertex reference breaks (its blend is gone);
    after 698 it binds again to the crease's vertex at the saved point, with a Warning. A vertex
    datum's placement is unchanged; a TangentPlane keeps its origin and normal, and its x axis
    may be reversed (the 646 round's parametrization)."""
    doc = make("FilletNotchCreaseRefs")

    def profile(x):
        return [V(x, -50, -20), V(x, 50, -20), V(x, 50, 0), V(x, 0, 2.5), V(x, -50, 0)]

    a, b = profile(-50.0), profile(50.0)
    slab = convexSolid([a, b] + [[a[k], a[(k + 1) % 5], b[(k + 1) % 5], b[k]] for k in range(5)])
    peg = prism([V(10, 0, -5), V(0, 10, -5), V(-10, 0, -5), V(0, -10, -5)], 45.0)
    notch = stored(doc, "Notch", slab.fuse(peg).removeSplitter())
    body = newBody(doc, "Body")
    body.BaseFeature = notch
    doc.recompute()
    bases = [o for o in body.Group if o.isDerivedFrom("PartDesign::FeatureBase")]
    tip = bases[0] if bases else notch
    edges = [
        "Edge%d" % (i + 1)
        for i, edge in enumerate(tip.Shape.Edges)
        if all(
            abs(v.Point.x) + abs(v.Point.y) <= 10 + 1e-6 and -1e-6 <= v.Point.z < 39
            for v in edge.Vertexes
        )
    ]
    if len(edges) != 4:
        raise AssertionError(f"Notch: {len(edges)} picks")
    fillet = body.newObject("PartDesign::Fillet", "Fillet")
    fillet.Base = (tip, edges)
    fillet.Radius = 5.0
    doc.recompute()
    shape = fillet.Shape
    count = 0
    for k, vertex in enumerate(shape.Vertexes):
        if min((vertex.Point - c).Length for c in RIDGE_CORNERS) > 8.0:
            continue
        point = body.newObject("PartDesign::Point", "Point%d" % (k + 1))
        point.AttachmentSupport = [(fillet, "Vertex%d" % (k + 1))]
        point.MapMode = "Vertex"
        count += 1
        for j, face in enumerate(shape.Faces):
            if isinstance(face.Surface, Part.Plane):
                continue
            if face.distToShape(vertex)[0] > 1e-7:
                continue
            tangent = body.newObject("PartDesign::Plane", "PlT%d_%d" % (k + 1, j + 1))
            tangent.AttachmentSupport = [(fillet, "Face%d" % (j + 1)), (fillet, "Vertex%d" % (k + 1))]
            tangent.MapMode = "TangentPlane"
    doc.recompute()
    if not count or not fillet.isValid():
        raise AssertionError(f"FilletNotchCreaseRefs: {count} vertices, {fillet.getStatusString()}")
    return {"volumes": {"Notch": 220033.0 + 1.0 / 3.0}}


H6B_RAISED = (2, 5, 8, 11)
H6B_LOFTS = (1, 2, 4, 5, 7, 8, 10, 11)


def bilinear(p00, p10, p01, p11):
    """The bilinear patch with corners p(u, v): a degree 1 x 1 B-spline surface, 2 x 2 poles."""
    surface = Part.BSplineSurface()
    surface.buildFromPolesMultsKnots(
        [[p00, p01], [p10, p11]], [2, 2], [2, 2], [0.0, 1.0], [0.0, 1.0], False, False, 1, 1
    )
    return surface


def h6bRing(doc):
    """FilletLoftRing's Ring (see there), stored as its BRep reads back."""
    eave, ring = ngon(60.0, 0.0), ngon(10.0, 5.0)
    for k in H6B_RAISED:
        eave[k] = V(eave[k].x, eave[k].y, 0.5)
    bottom = ngon(60.0, -20.0)
    faces = [
        Part.Face(Part.makePolygon(bottom + [bottom[0]])),
        Part.Face(Part.makePolygon(ring + [ring[0]])),
    ]
    for k in range(12):
        j = (k + 1) % 12
        wall = [bottom[k], bottom[j], eave[j], eave[k], bottom[k]]
        faces.append(Part.Face(Part.makePolygon(wall)))
        if k in H6B_LOFTS:
            faces.append(Part.Face(bilinear(eave[k], eave[j], ring[k], ring[j])))
        else:
            faces.append(Part.Face(Part.makePolygon([eave[k], eave[j], ring[j], ring[k], eave[k]])))
    shell = Part.Shell(faces)
    shell.sewShape()
    slab = Part.Solid(shell)
    if slab.Volume < 0:
        slab.reverse()
    peg = prism(ngon(10.0, -5.0), 45.0)
    return stored(doc, "Ring", slab.fuse(peg).removeSplitter())


def h6bPicked(p):
    """The 12 edges where FilletLoftRing's peg meets its roof."""
    return math.hypot(p.x, p.y) < 30 and -1e-6 <= p.z < 39


def FilletLoftRing(make):
    """A Part Fillet, radius 20, of the 12 edges where a 12-gon peg meets a 12-gon roof, 8 of
    whose sectors are bilinear lofts (fork PR 648, ops#1136: Corner2Part, rings of parting
    vertices and bilinear lofts).

    Ring: a 12-gon slab, radius 60, z -20 up to its eaves at z 0 (the eave corners 2, 5, 8 and
    11 raised to 0.5), roofed up to a 12-gon of radius 10 at z 5; the roof sectors beside a
    raised corner are the bilinear patches between their eave and ring edges, the others planes.
    Fused with the 12-gon peg, radius 10, z -5..40, refined (38 faces, volume 249083 1/3).

    Before: OCCT's corner blends (62 faces, tolerance about 5.6, the round's volume 5427.9, 8.6 %
    under Onshape's). After: 50 faces, Onshape's round (5937.36). (At radius 5, 648's other
    tested radius, fork-2.0.0 refuses the fillet on the Ring as the file holds it.)"""
    doc = make("FilletLoftRing")
    base = h6bRing(doc)
    _, picked = filletOf(doc, base, 20.0, h6bPicked)
    doc.recompute()
    if picked != 12 or len(base.Shape.Faces) != 38:
        raise AssertionError(f"Ring: {len(base.Shape.Faces)} faces, {picked} picks")
    return {"volumes": {"Ring": 249083.0 + 1.0 / 3.0}}


def PipeKinkCorner(make):
    """A Body: an AdditivePipe, Transition "Right corner", of a circle, radius 2, at the origin
    (XY), along a SubShapeBinder of a wire: the arc from the origin through
    (20 - 20 cos 45, 0, 20 sin 45) to (20, 0, 20), centre (20, 0, 0), then 10 along -z, toward
    the arc's centre: a 90 degree kink beside a curved leg (fork PR 635, ops#1098).

    Before: OCCT's corner, valid but wrong (volume 482.05, under the plain union of the legs,
    509.61). After: Onshape's mitre (volume 520.275)."""
    doc = make("PipeKinkCorner")
    body = newBody(doc, "Body")
    mid = V(20 - 20 * math.cos(math.pi / 4), 0, 20 * math.sin(math.pi / 4))
    arc = Part.Arc(V(0, 0, 0), mid, V(20, 0, 20))
    line = Part.LineSegment(V(20, 0, 20), V(20, 0, 10))
    wire = stored(doc, "Wire", Part.Wire([arc.toShape(), line.toShape()]))
    binder = body.newObject("PartDesign::SubShapeBinder", "Binder")
    binder.Support = [(wire, ())]
    binder.MakeFace = False
    profile = m.sketch(doc, "Profile", m.circle(0.0, 0.0, 2.0), body)
    pipe = body.newObject("PartDesign::AdditivePipe", "Pipe")
    pipe.Profile = profile
    pipe.Spine = (binder, [])
    pipe.Transition = "Right corner"
    doc.recompute()
    return {"volumes": {}}


TEE_R = 60.0


def PocketRefinedTee(make):
    """A Body (R = 60): a block x -3R..3R, y -2R..2R, z -2R..2R; subtractive primitives cutting
    T-shaped passages (a stem cylinder along +y from y = -2R, radius R, 1.5R long; a
    chamber cylinder along +x at y = R/2, radius R, 2R long; two quarter-torus elbows, radii R
    and R, at (-R, -R/2) and (R, -R/2)); then a Pocket, Refine on, "UpToFirst", of a circle,
    radius R, in the plane y = -R/2 facing -y (fork PR 669, ops#1275: a refined pocket's re-cut).

    Before: the refined tool's cut keeps a second, invalid shell (a closed 4-face void,
    +0.00102 R^3). After: one shell, 16 faces (Onshape's), volume 84.4490688 R^3."""
    doc = make("PocketRefinedTee")
    R = TEE_R
    y0 = -0.5 * R
    body = newBody(doc, "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Block")
    box.Length, box.Width, box.Height = 6 * R, 4 * R, 4 * R
    box.Placement = App.Placement(V(-3 * R, -2 * R, -2 * R), App.Rotation())
    stem = body.newObject("PartDesign::SubtractiveCylinder", "Stem")
    stem.Radius, stem.Height = R, 1.5 * R
    stem.Placement = App.Placement(V(0, -2 * R, 0), App.Rotation(V(1, 0, 0), -90))
    chamber = body.newObject("PartDesign::SubtractiveCylinder", "Chamber")
    chamber.Radius, chamber.Height = R, 2 * R
    chamber.Placement = App.Placement(V(-R, y0 + R, 0), App.Rotation(V(0, 1, 0), 90))
    left = body.newObject("PartDesign::SubtractiveTorus", "ElbowL")
    left.Radius1, left.Radius2, left.Angle3 = R, R, 90
    left.Placement = App.Placement(V(-R, y0, 0), App.Rotation())
    right = body.newObject("PartDesign::SubtractiveTorus", "ElbowR")
    right.Radius1, right.Radius2, right.Angle3 = R, R, 90
    right.Placement = App.Placement(V(R, y0, 0), App.Rotation(V(0, 0, 1), 90))
    sketch = body.newObject("Sketcher::SketchObject", "Profile")
    sketch.Placement = App.Placement(V(0, y0, 0), App.Rotation(V(1, 0, 0), 90))
    sketch.addGeometry(Part.Circle(V(0, 0, 0), V(0, 0, 1), R))
    pocket = body.newObject("PartDesign::Pocket", "Cut")
    pocket.Profile = sketch
    pocket.Type = "UpToFirst"
    pocket.Refine = True
    doc.recompute()
    return {"volumes": {"Block": 96 * R**3}}


# gen9 (ops#1367): models whose fork-2.0.0 state is a recorded refusal
# (notes/compat-refusal-before-state.md). Each builder declares its refused objects ("refused");
# the refusal held in every equivalent form fork-2.0.0 was given (turned, both platforms' Ring BRep,
# lengths x (1 +- 1e-9)).


def FilletHipWedge(make):
    """FilletLoftRing's Ring with a Part Fillet of the same 12 edges at radius 6 (fork PR 676,
    ops#1136: Corner2Part's hip wedge, a loft needle swapped onto its plane).

    Before: refused (fork-2.0.0's corner blends, and PRs 648 and 674: the needle, F51). After:
    50 faces, one valid solid, the round's volume Onshape's 425.472521660 (RB308)."""
    doc = make("FilletHipWedge")
    base = h6bRing(doc)
    _, picked = filletOf(doc, base, 6.0, h6bPicked)
    doc.recompute()
    if picked != 12 or len(base.Shape.Faces) != 38:
        raise AssertionError(f"Ring: {len(base.Shape.Faces)} faces, {picked} picks")
    return {
        "volumes": {"Ring": 249083.0 + 1.0 / 3.0},
        "refused": {"Fillet": "ops#1136: the h6b fillet at r 6, refused before PR 676"},
    }


def bendPipe(doc, suffix, edges, radius, at=None):
    """A Body: a 'Right corner' AdditivePipe of a circle of `radius` (at `at`) along a
    SubShapeBinder of the stored wire of `edges`."""
    body = newBody(doc, "Body" + suffix)
    wire = stored(doc, "Wire" + suffix, Part.Wire([e.toShape() for e in edges]))
    binder = body.newObject("PartDesign::SubShapeBinder", "Binder" + suffix)
    binder.Support = [(wire, ())]
    binder.MakeFace = False
    profile = m.sketch(doc, "Profile" + suffix, m.circle(0.0, 0.0, radius), body)
    if at is not None:
        profile.Placement = at
    pipe = body.newObject("PartDesign::AdditivePipe", "Pipe" + suffix)
    pipe.Profile = profile
    pipe.Spine = (binder, [])
    pipe.Transition = "Right corner"
    return pipe


def PipeBendJoin(make):
    """Two Bodies, each a 'Right corner' AdditivePipe of a circle along two arcs in crossing planes
    and a line (fork PR 677, ops#1098, ops#1366; TestPipe's rows):
    - Reach: a quarter arc of R 10 from the origin in x = 0 (centre (0, -10, 0)) to (0, -10, 10),
      a 45 degree kink out of its plane, an arc of R 12 in z = 10 turning to +x, a line of 5;
      circle r 8 in XY. PR 677's first change (the trim's reach check measures a piece's extent).
    - Retry: a quarter arc of R 10 in x = 0 (centre (0, -10, 20)) from (0, -10, 10) to (0, 0, 20),
      a kink of about 32 degrees, an arc in y = 0 (centre (9, 0, 14.4)) to (9, 0, 25), a line of 7
      along +x; circle r 5 normal to the start. PR 677's second change (the B-spline retry).

    Before: both refused, each Body following its Pipe (fork-2.0.0, and PR 635: 'Right corner'
    couldn't join). After: each one valid solid, its volume below the Pappus bound of its legs'
    tubes, by under 1 % (Reach) and 0.2 % (Retry)."""
    doc = make("PipeBendJoin")
    a = math.radians(45)
    corner = V(0, -10, 10)
    quarter = math.pi / 4
    first = Part.Arc(V(0, 0, 0), V(0, -10 + 10 * math.cos(quarter), 10 * math.sin(quarter)), corner)
    centre = corner + V(math.cos(a), math.sin(a), 0) * 12
    end = centre + V(0, -12, 0)
    middle = centre + ((corner - centre) + (end - centre)).normalize() * 12
    second = Part.Arc(corner, middle, end)
    bendPipe(doc, "Reach", [first, second, Part.LineSegment(end, end + V(5, 0, 0))], 8.0)
    c1, start, corner = V(0, -10, 20), V(0, -10, 10), V(0, 0, 20)
    m1 = c1 + V(0, 10 * math.cos(-quarter), 10 * math.sin(-quarter))
    c2, end = V(9, 0, 14.4), V(9, 0, 25)
    r2 = (corner - c2).Length
    am = (math.atan2(corner.z - c2.z, corner.x - c2.x) + math.pi / 2) / 2
    m2 = c2 + V(r2 * math.cos(am), 0, r2 * math.sin(am))
    edges = [Part.Arc(start, m1, corner), Part.Arc(corner, m2, end)]
    edges.append(Part.LineSegment(end, end + V(7, 0, 0)))
    at = App.Placement(start, App.Rotation(V(0, 0, 1), V(0, 1, 0)))
    bendPipe(doc, "Retry", edges, 5.0, at)
    doc.recompute()
    why = "ops#1098: the 'Right corner' join at fat arcs in crossing planes, refused before PR 677"
    follows = "ops#1098: follows its Tip, the refused Pipe"
    return {
        "volumes": {},
        "refused": {
            "PipeReach": why,
            "BodyReach": follows,
            "PipeRetry": why,
            "BodyRetry": follows,
        },
    }


def RefineSplineDanglingEdge(make):
    """A Part Refine of a slab under a B-spline patch, split at x = 12 and fused back, with a
    dangling B-spline edge imprinted on the patch's first piece (fork PR 686, ops#1303 site U-a2).

    The patch is a biquadratic Bezier over 20 x 10 (x = 20 u, y = 10 v), extruded 6 down. The
    edge starts on the patch's boundary y = 0 at x = 4 and ends inside the piece, so it is an
    INTERNAL edge, alone in an open wire.

    Before: the B-spline builder throws on the INTERNAL edge, and the refine takes the
    UnifySameDomain fallback, which keeps the edge (8 faces, 20 edges). After: the uniter merges
    every group and drops the edge (8 faces, 18 edges), as the slab refines without it. Volume
    1200 (the 20 x 10 projection, 6 thick) either way."""
    doc = make("RefineSplineDanglingEdge")
    patch = Part.BSplineSurface()
    poles = [
        [V(x * 10, y * 5, 6 + 0.8 * ((x - 1) ** 2) + 0.3 * y) for y in range(3)] for x in range(3)
    ]
    patch.buildFromPolesMultsKnots(poles, [3, 3], [3, 3], [0, 1], [0, 1], False, False, 2, 2)
    slab = patch.toShape().extrude(V(0, 0, -6))
    cutter = Part.makeBox(30, 30, 30, V(12, -5, -5))
    split = slab.cut(cutter).fuse(slab.common(cutter))
    curve = Part.BSplineCurve()
    curve.interpolate(
        [patch.value((4 + 0.3 * (t / 8.0) ** 2) / 20.0, 0.6 * t / 8.0) for t in range(9)]
    )
    withEdge = split.generalFuse([curve.toShape()])[0].Solids[0]
    source = stored(doc, "Source", withEdge)
    refine = doc.addObject("Part::Refine", "Refined")
    refine.Source = source
    doc.recompute()
    return {"volumes": {"Source": 1200, "Refined": 1200}}


LUNE_R = 4.0
LUNE_C = V(1, 2, 3)
LUNE_BOX = 10.0


def RefineSphereLune(make):
    """A Part Fuse, Refine on, of the two octants x, y >= 0 above and below z = 3 of a ball,
    radius 4, about (1, 2, 3) (its frame axis on Z): a quarter sphere, a 90-degree lune whose
    corners lie on the sphere's poles, in two pieces sharing the quarter circle in z = 3 (fork PR
    682, ops#1344 mechanism 5: sphere corners take a frame square to the patch).

    Before: the lune stays two sphere faces (4 faces: 2 quarter spheres, 2 half discs). After:
    one sphere face of area pi r^2 (3 faces), as Onshape. Volume pi r^3 / 3 and area 2 pi r^2
    either way (the merged face's volume within 3e-8 relative)."""
    doc = make("RefineSphereLune")
    ball = Part.makeSphere(LUNE_R, LUNE_C, V(0, 0, 1))
    pieces = []
    for name, corner in (("Upper", LUNE_C), ("Lower", LUNE_C + V(0, 0, -LUNE_BOX))):
        box = Part.makeBox(LUNE_BOX, LUNE_BOX, LUNE_BOX, corner)
        pieces.append(stored(doc, name, ball.common(box)))
    fuse = doc.addObject("Part::Fuse", "Fuse")
    fuse.Base, fuse.Tool = pieces
    fuse.Refine = True
    doc.recompute()
    return {"volumes": {"Fuse": math.pi * LUNE_R**3 / 3}}


# fork-2.0.0's result for these depends on round-off, so each platform recomputes the other's half
# differently (ops#1370); each half is still compared in full on its own platform.
PLATFORM_LOCAL = {
    FilletLoftRing.__name__: "ops#1370: OCCT's corner blends at the ring's parting vertices "
    "move with round-off (volume 1.3e-4, names 2e-4 mm between equivalent inputs)",
    PocketRefinedTee.__name__: "ops#1370: the refined pocket's second shell appears or not "
    "with round-off (R 60 against R x (1 +- 1e-9)), and refine's merge differs by platform",
    PipeBendJoin.__name__: "ops#1370, ops#1380: the Right-corner retry on B-spline copies builds "
    "BodyRetry with 8 faces on macOS and 7 on Windows (round-off; c909 12-07, ops#1217)",
}

# fork-2.0.0's file of these reads a little differently on the other platform, while its recompute
# and round trip pass there at the cross-platform tolerance, names included: only the open of the
# other half compares at that tolerance (notes/compat-platform-local.md, "Open-only mark").
OPEN_CROSS_TOLERANCE = {
    FilletNotchCreaseRefs.__name__: "ops#1370, ops#1374: macOS reads gen10's Windows file with "
    "TangentPlane offsets PlT12/PlT8 6e-11 off (rel 2.5e-11); its recompute and round trip pass "
    "in full",
}

# The same geometry on both platforms, counted by round-off (notes/compat-platform-order.md)
PLATFORM_LOCAL_ORDER = {
    FilletHipWedge.__name__: (("counts",), "ops#1388: the fuse splits one edge by a 2.2e-4 mm "
                              "sliver on Windows (132 edges, 84 vertices) and not on macOS (131, "
                              "83); area and volume agree"),
}

MODELS = [
    RefineStraightSplineWall,
    RefineEllipticWall,
    SliverCrossingCap,
    HelixOnTubeWall,
    FilletNotchCrease,
    FilletNotchCreaseRefs,
    FilletLoftRing,
    PipeKinkCorner,
    PocketRefinedTee,
    FilletHipWedge,
    PipeBendJoin,
    RefineSplineDanglingEdge,
    RefineSphereLune,
]
