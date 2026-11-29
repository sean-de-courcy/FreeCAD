# SPDX-License-Identifier: LGPL-2.1-or-later
"""Makes the fixtures of FreeCAD-CH ops#1188 (the ops repo's notes/naming-migration-join-1188.md):
JoinRev23.FCStd (model M and loft L) and the pair JoinRev23Producer.FCStd, JoinRev23Consumer.FCStd,
saved by a build of ForkNamingRevision 23, before the profile join of revision 24 and the circle
loft's one side face of 26, so that their picks name what those revisions joined.

Run once with a revision-23 build (integration 96e64e083e), never with a later one:
JOIN_REV23_DIR=<output folder> FreeCADCmd make_join_rev23.py

Designed geometry, all in mm. Each body of M is a block 40 x 40 x 10 centred on the origin (Pad)
with a blind Pocket 4 deep from its top, unrefined but for BodyRefined's. The Pocket's profile is
two arcs on the circle of radius 8 about the origin, A1 from 0 to 90 degrees and A2 from 90 to
180, and the chord from (-8, 0) to (8, 0). At revision 23 the pocket has two walls W1 and W2
(cylinder pieces), two top rims R1 and R2, two bottom rims, a seam edge S between the walls and
two joint vertices at (0, 8, 6) and (0, 8, 10).
- BodyRims: Fillet "FilletRims" (radius 1) on R1 and R2 (case 4).
- BodyOuter: Fillet "FilletOuter" (radius 1) on the block's top edge at y = -20 (case 1).
- BodyCut (case 12): a second Pocket "Notch", a 4 x 4 square through all about (5.657, 5.657), cuts
  R1; Fillet "FilletCut" (radius 0.5) on the rest of R1 from 0 to the notch.
- BodyRefined: its Pocket refined (one wall already at 23, the top rim still in two); Fillet
  "FilletRefined" (radius 1) on both rim pieces.
- BodyApart (case 8): A2 drawn on the circle of radius 7.5 about (0, 0.5) instead (tangent to A1 at
  (0, 8), apart from its circle), closed by the line from (-7.5, 0.5) to (8, 0). Binder
  "BinderApartR1" on R1.
- Binders (PartDesign::SubShapeBinder, outside the bodies) on BodyRims' Pocket: "BinderR1" (R1,
  case 3), "BinderW1" (W1, case 5), "BinderFloor" (the pocket floor, case 1), "BinderSeam" (S, case
  6), "BinderJoint" (the top joint vertex, case 6), "BinderHigh" (the edge of the highest index
  that is neither on the circle nor S, case 2).
- BodyLoft (L, case 10): an AdditiveLoft from the circle of radius 10 at z = 0 to the circle of
  radius 6 at z = 10, its sketch turned 90 degrees about z (the seams start apart: two side faces
  at 23). Binders "BinderLoftSide" (the side face holding the point at angle 45 degrees),
  "BinderLoftCircle" (the top circle edge, or its piece there), "BinderLoftSeam" (a side edge).
- The pair (case 11): JoinRev23Producer holds BodyRims' block and Pocket only ("Pocket");
  JoinRev23Consumer holds the binders "XBinderR1" (R1) and "XBinderFloor" (the floor) on it.
"""

import math
import os

import FreeCAD as App
import Part

V = App.Vector
R = 8.0
TOP = 10.0
DEPTH = 4.0
TOL = 1e-6


def arc(center, radius, a, b):
    return Part.ArcOfCircle(Part.Circle(V(*center, 0), V(0, 0, 1), radius), a, b)


def joinedProfile():
    """A1, A2 on the one circle and the chord."""
    return [arc((0, 0), R, 0, math.pi / 2), arc((0, 0), R, math.pi / 2, math.pi),
            Part.LineSegment(V(-R, 0, 0), V(R, 0, 0))]


def apartProfile():
    """A1 on the circle; A2 on a smaller circle tangent to it at (0, 8); a closing line."""
    return [arc((0, 0), R, 0, math.pi / 2), arc((0, 0.5), 7.5, math.pi / 2, math.pi),
            Part.LineSegment(V(-7.5, 0.5, 0), V(R, 0, 0))]


def sketch(body, name, geometry, z, turn=0.0):
    sk = body.newObject("Sketcher::SketchObject", name)
    sk.Placement = App.Placement(V(0, 0, z), App.Rotation(V(0, 0, 1), turn))
    sk.addGeometry(geometry, False)
    return sk


def block(doc, prefix, profile=joinedProfile, refine=False, pocketName=None):
    body = doc.addObject("PartDesign::Body", "Body" + prefix)
    corners = ((-20, -20), (20, -20), (20, 20), (-20, 20))
    base = sketch(body, prefix + "Base",
                  [Part.LineSegment(V(*p, 0), V(*q, 0)) for p, q in zip(corners, corners[1:] + corners[:1])], 0)
    pad = body.newObject("PartDesign::Pad", prefix + "Pad")
    pad.Profile = base
    pad.Length = TOP
    pad.Refine = False
    prof = sketch(body, prefix + "Profile", profile(), TOP)
    pocket = body.newObject("PartDesign::Pocket", pocketName or prefix + "Pocket")
    pocket.Profile = prof
    pocket.Length = DEPTH
    pocket.Refine = refine
    doc.recompute()
    assert pocket.isValid(), pocket.getStatusString()
    return body, pocket


def name(kind, shape, test):
    """The one element of `kind` ("Edge", "Face", "Vertex") of `shape` passing `test`."""
    items = {"Edge": shape.Edges, "Face": shape.Faces, "Vertex": shape.Vertexes}[kind]
    found = [i for i, item in enumerate(items, 1) if test(item)]
    if len(found) != 1:
        raise RuntimeError("%s: %d found: %s" % (kind, len(found), found))
    return "%s%d" % (kind, found[0])


def middle(edge):
    return edge.valueAt((edge.FirstParameter + edge.LastParameter) / 2)


def onCircle(edge, z, quadrant):
    """A circular edge of radius 8 about the axis at height z whose middle is in the quadrant
    (+1: x > 0, -1: x < 0)."""
    if not isinstance(edge.Curve, Part.Circle) or abs(edge.Curve.Radius - R) > TOL:
        return False
    mid = middle(edge)
    return abs(mid.z - z) < TOL and mid.x * quadrant > 0 and abs(mid.x) > 1


def R1(edge):
    return onCircle(edge, TOP, +1)


def R2(edge):
    return onCircle(edge, TOP, -1)


def W1(face):
    return isinstance(face.Surface, Part.Cylinder) and face.CenterOfMass.x > 1


def floor(face):
    return face.Surface.TypeId == "Part::GeomPlane" and abs(face.CenterOfMass.z - (TOP - DEPTH)) < TOL


def seam(edge):
    a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
    return (abs(a.x) < TOL and abs(b.x) < TOL and abs(a.y - R) < TOL and abs(b.y - R) < TOL
            and abs(abs(a.z - b.z) - DEPTH) < TOL)


def joint(vertex):
    return (vertex.Point - V(0, R, TOP)).Length < TOL


def outer(edge):
    return all(abs(v.Point.y + 20) < TOL and abs(v.Point.z - TOP) < TOL for v in edge.Vertexes)


def highest(shape):
    """The edge of the highest index neither on the circle nor the seam."""
    for i in range(len(shape.Edges), 0, -1):
        edge = shape.Edges[i - 1]
        if not isinstance(edge.Curve, Part.Circle) and not seam(edge):
            return "Edge%d" % i
    raise RuntimeError("no such edge")


def dressUp(body, kind, featureName, base, elements, radius):
    feature = body.newObject("PartDesign::" + kind, featureName)
    feature.Base = (base, elements)
    feature.Radius = radius
    return feature


def binder(doc, binderName, feature, element):
    b = doc.addObject("PartDesign::SubShapeBinder", binderName)
    b.Support = [(feature, (element,))]
    return b


def check(doc):
    doc.recompute()
    for obj in doc.Objects:
        if not obj.isValid():
            raise RuntimeError("%s: %s" % (obj.Name, obj.getStatusString()))


def makeM(doc):
    body, pocket = block(doc, "Rims")
    shape = pocket.Shape
    dressUp(body, "Fillet", "FilletRims", pocket, [name("Edge", shape, R1), name("Edge", shape, R2)], 1.0)
    binder(doc, "BinderR1", pocket, name("Edge", shape, R1))
    binder(doc, "BinderW1", pocket, name("Face", shape, W1))
    binder(doc, "BinderFloor", pocket, name("Face", shape, floor))
    binder(doc, "BinderSeam", pocket, name("Edge", shape, seam))
    binder(doc, "BinderJoint", pocket, name("Vertex", shape, joint))
    binder(doc, "BinderHigh", pocket, highest(shape))

    body, pocket = block(doc, "Outer")
    dressUp(body, "Fillet", "FilletOuter", pocket, [name("Edge", pocket.Shape, outer)], 1.0)

    body, pocket = block(doc, "Cut")
    c = R * math.cos(math.pi / 4)
    corners = ((c - 2, c - 2), (c + 2, c - 2), (c + 2, c + 2), (c - 2, c + 2))
    square = [Part.LineSegment(V(*p, 0), V(*q, 0)) for p, q in zip(corners, corners[1:] + corners[:1])]
    notch = body.newObject("PartDesign::Pocket", "Notch")
    notch.Profile = sketch(body, "CutNotchProfile", square, TOP)
    notch.Type = "ThroughAll"
    doc.recompute()
    assert notch.isValid(), notch.getStatusString()
    rest = name("Edge", notch.Shape, lambda e: onCircle(e, TOP, +1) and middle(e).y < c - 2)
    dressUp(body, "Fillet", "FilletCut", notch, [rest], 0.5)

    body, pocket = block(doc, "Refined", refine=True)
    dressUp(body, "Fillet", "FilletRefined", pocket,
            [name("Edge", pocket.Shape, R1), name("Edge", pocket.Shape, R2)], 1.0)

    body, pocket = block(doc, "Apart", apartProfile)
    binder(doc, "BinderApartR1", pocket, name("Edge", pocket.Shape, R1))


def makeL(doc):
    body = doc.addObject("PartDesign::Body", "BodyLoft")
    bottom = sketch(body, "LoftBottom", [Part.Circle(V(0, 0, 0), V(0, 0, 1), 10.0)], 0)
    top = sketch(body, "LoftTop", [Part.Circle(V(0, 0, 0), V(0, 0, 1), 6.0)], 10.0, turn=90.0)
    loft = body.newObject("PartDesign::AdditiveLoft", "Loft")
    loft.Profile = bottom
    loft.Sections = [top]
    doc.recompute()
    assert loft.isValid(), loft.getStatusString()
    shape = loft.Shape
    sides = [f for f in shape.Faces if f.Surface.TypeId != "Part::GeomPlane"]
    if len(sides) != 2:
        raise RuntimeError("the loft has %d side faces at 23, not 2" % len(sides))
    at45 = V(8 * math.cos(math.pi / 4), 8 * math.sin(math.pi / 4), 5)
    binder(doc, "BinderLoftSide", loft,
           name("Face", shape, lambda f: f.Surface.TypeId != "Part::GeomPlane"
                and f.distToShape(Part.Vertex(at45))[0] < 0.5))
    tops = [i for i, e in enumerate(shape.Edges, 1)
            if isinstance(e.Curve, Part.Circle) and abs(e.Curve.Radius - 6) < TOL]
    pick = min(tops, key=lambda i: shape.Edges[i - 1].distToShape(Part.Vertex(V(0, 6, 10)))[0])
    binder(doc, "BinderLoftCircle", loft, "Edge%d" % pick)
    sideEdges = [i for i, e in enumerate(shape.Edges, 1)
                 if abs(e.Vertexes[0].Point.z - e.Vertexes[-1].Point.z) > 1]
    binder(doc, "BinderLoftSeam", loft, "Edge%d" % sideEdges[0])


def make(folder):
    doc = App.newDocument("JoinRev23")
    makeM(doc)
    makeL(doc)
    check(doc)
    doc.saveAs(os.path.join(folder, "JoinRev23.FCStd"))
    App.closeDocument(doc.Name)

    producer = App.newDocument("JoinRev23Producer")
    _, pocket = block(producer, "Rims", pocketName="Pocket")
    check(producer)
    producer.saveAs(os.path.join(folder, "JoinRev23Producer.FCStd"))
    consumer = App.newDocument("JoinRev23Consumer")
    consumer.saveAs(os.path.join(folder, "JoinRev23Consumer.FCStd"))  # a link to another file needs its own
    binder(consumer, "XBinderR1", pocket, name("Edge", pocket.Shape, R1))
    binder(consumer, "XBinderFloor", pocket, name("Face", pocket.Shape, floor))
    check(consumer)
    consumer.save()
    App.closeDocument(consumer.Name)
    App.closeDocument(producer.Name)


make(os.environ["JOIN_REV23_DIR"])
