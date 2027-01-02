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

"""A generic record of a document's saved state and results, and the comparison of two records
(FreeCAD-CH ops#323, notes/beta-compatibility.md 3.2).

The CI reopen gate (PartDesignTests/TestCompatCorpus.py) compares a file's record saved with it
against the record of the same file reopened, recomputed, and saved and reopened again. The
difference check at open (PR E) will compare a file's restored results with its recompute. Both
use this module, so one comparison serves both.

`record(doc)` works on a live document and on a restored one alike: it reads only what the
document holds now. One entry per object:

- `type`, `id` (the object id: creation order, 5.1), `invalid`, `touched` (still to recompute);
- `props`: every saved property (not transient, not a shape) as `[type, value]`, the value in a
  plain form (numbers, strings, vectors, placements, lists, links by object name, a material by
  its UUID). A link-sub property holds its targets only: its sub-elements are compared by
  geometry, in `refs`. A value with no plain form is recorded as `{"py": <type>}`, which
  make_generation refuses (`opaqueValues`);
- `refs`: every sub-element reference, from every link-sub property and from
  `Part::PropertyFilletEdges` (edge indices into the base's shape): the target, the sub as saved,
  and the element's geometric key (kind, centre, mass; a planar face's normal; a line's ends; a
  circle's centre, axis and radius; a vertex's point). Compared by key, never by name or index;
- `shape`: the shape's type, volume, area, exact bounding box, element counts and centre;
- `geometry`: a sketch's geometry, one entry per geometry with its key points and construction
  flag (the generic property value can't be compared: `Part.Geometry` has no plain form);
- `names`: the element names, one sorted line per element and name, "kind centre mass : name",
  the name expanded (interned names) and its tags (object ids) masked to object names;
- `guesses`: the reference solver's guess records (`App.getReferenceReport`);
- `dof`: a sketch's degrees of freedom (meaningful after a recompute only).

`compare(expected, actual, stage, tolerance)` returns the differences as readable lines and the
largest float deviations seen (for calibrating the tolerances). The stages:
- "open": everything but `dof`, at the tight tolerance (values from the same BRep);
- "recompute": everything, at the recompute tolerance;
- "rehearsal": a forced naming migration, so no names (guess records are compared).

`delta(base, other)` and `applyDelta(base, delta)` keep one record as a small overlay of another
(a generation's records as reopened, over its records as saved).

From the command line, without FreeCAD: `python CompatRecord.py diff a.json b.json [stage]`
prints the differences of two record files.
"""

import collections
import itertools
import json
import math
import os
import re
import sys

FORMAT = 1

# Tolerances (relative, absolute floor in mm), by stage: about ten times the largest drift both
# CI platforms showed on gen0 (fork PR 295, run 38327969727: macOS 9.1e-13 abs / 2.8e-16 rel,
# Windows 4.5e-13 / 1.6e-16, the same in every stage; the design note started at 1e-9 for the
# open and 1e-6 / 1e-5 mm after a recompute). B2's BSpline models (Loft, Pipe) recalibrate them
# from the COMPAT-DRIFT lines; a looser bound is a `compat-neutral` change.
TOLERANCE = {
    "open": (1e-14, 1e-11),
    "recompute": (1e-14, 1e-11),
    "rehearsal": (1e-14, 1e-11),
}

# A file saved on the other platform, after a recompute (ops#855, ops#883): free-form shapes differ
# by platform up to 4.0e-9 relative, and an approximated surface's centre near 0 by 1.3e-6 mm. The
# gate's other-platform passes and the difference check at an open (CompatCheck, ops#323 PR E1)
# compare at it.
CROSS_PLATFORM_TOLERANCE = (1e-8, 1e-5)

# Properties left out of the record: derived, not content.
SKIPPED_PROPERTIES = {
    # the element map's version: the reading build's own (the names are compared instead)
    "_ElementMapVersion",
    # an App::Link's shape cache, added when the link's shape is first asked for
    "_Part_ShapeCache",
}

_LINK_SUB_TYPES = ("LinkSub",)  # PropertyLinkSub*, PropertyXLinkSub*
_FILLET_EDGES = "Part::PropertyFilletEdges"


# ---------------------------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------------------------


def record(doc, names=True, shapes=None, only=None, failed=None):
    """The record of `doc` as it is now: a dict that `json.dump` writes.

    With `shapes` (a dict), each object's shape is not measured: it is put in `shapes` by object
    name and its entry's "shape" is None, for the caller to fill (`shapeEntry`), as the difference
    check at an open does for the shapes that changed (CompatCheck, ops#1449). `only`: the names of
    the objects to record, all by default. An object that can't be read raises; with `failed` (a
    dict) it is left out instead, and `failed` gets why by its name (ops#1520)."""
    masker = _Masker(doc)
    objects = {}
    for obj in doc.Objects:
        if only is not None and obj.Name not in only:
            continue
        try:
            objects[obj.Name] = _object(obj, doc, masker, names, shapes)
        except Exception as e:
            if failed is None:
                raise
            failed[obj.Name] = f"{type(e).__name__}: {e}"
            if shapes is not None:
                shapes.pop(obj.Name, None)
    return {"format": FORMAT, "objects": objects}


def _object(obj, doc, masker, names, shapes=None):
    entry = {
        "type": obj.TypeId,
        "id": obj.ID,
        "invalid": "Invalid" in obj.State,
        # still to recompute: after a touch-all recompute, only what the saving build left so
        "touched": "Touched" in obj.State,
    }
    props = {}
    refs = {}
    for name in obj.PropertiesList:
        if name in SKIPPED_PROPERTIES or "Transient" in obj.getPropertyStatus(name):
            continue
        kind = obj.getTypeIdOfProperty(name)
        if kind.startswith("Part::PropertyPartShape") or kind == "Part::PropertyShapeHistory":
            continue
        try:
            value = getattr(obj, name)
        except Exception as e:
            props[name] = [kind, {"error": type(e).__name__}]
            continue
        if any(t in kind for t in _LINK_SUB_TYPES):
            props[name] = [kind, _targets(value, doc)]
            pairs = _pairs(value)
            within = _edgeWithinFace(obj, name, pairs)
            for index, (target, sub) in enumerate(pairs):
                refs[f"{name}[{index}]"] = _reference(target, sub, doc, within if index == 1 else None)
        elif kind == _FILLET_EDGES:
            props[name] = [kind, _plain(value, doc)]
            base = getattr(obj, "Base", None)
            for index, item in enumerate(value or []):
                refs[f"{name}[{index}]"] = _filletEdge(base, item[0], doc)
        elif kind == "Part::PropertyGeometryList":
            props[name] = [kind, len(value)]
            if name == "Geometry":
                entry["geometry"] = _sketchGeometry(obj, value)
        elif kind == "App::PropertyPythonObject":
            props[name] = [kind, _pythonObject(value)]
        else:
            props[name] = [kind, _plain(value, doc)]
    entry["props"] = props
    if refs:
        entry["refs"] = refs
    shape = _shapeOf(obj)
    if shape is not None:
        if shapes is not None:
            shapes[obj.Name] = shape
            entry["shape"] = None
        else:
            entry["shape"] = _shapeEntry(shape)
        if names and not shape.isNull() and not _infinite(shape):
            entry["names"] = _names(shape, masker)
    guesses = _guesses(obj)
    if guesses:
        entry["guesses"] = guesses
    if obj.isDerivedFrom("Sketcher::SketchObject"):
        try:
            entry["dof"] = obj.DoF
        except Exception:
            pass
    return entry


def _pythonObject(value):
    """A Python feature's proxy (an Assembly joint's, a VarSet-free FeaturePython's): its class,
    as the file names it (module and class), which a restore needs to find; its state too, when
    the class saves one in a plain form. Plain data (a dict, a list) by its content."""
    if value is None:
        return None
    kind = type(value)
    if kind.__module__ == "builtins":
        # plain data (a dict, a list, a string), compared by its content: a dict's __getstate__()
        # is None on Python 3.11+
        return _plainState(value)
    entry = {"proxy": f"{kind.__module__}.{kind.__qualname__}"}
    dumps = getattr(value, "dumps", None) or getattr(value, "__getstate__", None)
    if dumps is not None:
        try:
            state = dumps()
        except Exception as e:
            state = {"error": type(e).__name__}
        if state is not None:
            entry["state"] = _plainState(state)
    return entry


def _plainState(value, depth=0):
    if depth > 20:
        return {"py": "deep"}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_plainState(v, depth + 1) for v in value]
    if isinstance(value, dict):
        return {str(k): _plainState(v, depth + 1) for k, v in sorted(value.items())}
    return {"py": type(value).__name__}


def _shapeOf(obj):
    if "Shape" not in obj.PropertiesList:
        return None
    if not obj.getTypeIdOfProperty("Shape").startswith("Part::PropertyPartShape"):
        return None
    return obj.Shape


def _number(value):
    return float(value)


def _vector(v):
    return [float(v.x), float(v.y), float(v.z)]


def _rotation(r):
    """The quaternion, with the sign that makes its first non-zero component positive (q and -q
    are the same rotation)."""
    q = [float(c) for c in r.Q]
    for c in q:
        if abs(c) > 1e-12:
            if c < 0:
                q = [-x for x in q]
            break
    return q


def _linkName(obj, doc):
    if obj.Document is doc:
        return obj.Name
    import os

    fileName = os.path.basename(obj.Document.FileName) or obj.Document.Name
    return f"{fileName}#{obj.Name}"


def _plain(value, doc, depth=0):
    """A JSON form of a property value: numbers, strings, lists; anything else as its type."""
    import FreeCAD as App

    if depth > 20:
        return {"py": "deep"}
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, App.Units.Quantity):
        return float(value.Value)
    if isinstance(value, App.Vector):
        return _vector(value)
    if isinstance(value, App.Placement):
        return {"base": _vector(value.Base), "rotation": _rotation(value.Rotation)}
    if isinstance(value, App.Rotation):
        return {"rotation": _rotation(value)}
    if isinstance(value, App.Matrix):
        return [float(c) for c in value.A]
    if isinstance(value, App.DocumentObject):
        return {"link": _linkName(value, doc)}
    if isinstance(value, (list, tuple)):
        return [_plain(v, doc, depth + 1) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v, doc, depth + 1) for k, v in sorted(value.items())}
    if isinstance(value, bytes):
        return {"bytes": len(value)}
    constraint = _constraint(value)
    if constraint is not None:
        return constraint
    if type(value).__name__ == "Material" and hasattr(value, "UUID"):
        return {"material": value.UUID}
    # A value with no plain form: compared by its type alone, so make_generation refuses a record
    # holding one (`opaqueValues`) unless OPAQUE_ALLOWED lists it.
    return {"py": type(value).__name__}


# (object type, property) whose value may be recorded by its type alone. Empty: every saved value
# has a plain form.
OPAQUE_ALLOWED = set()


def opaqueValues(rec):
    """ "object.property" of each value recorded by its type alone ({"py": <type>}) or not read
    at all ({"error": <exception>}), and not in OPAQUE_ALLOWED."""
    found = []

    def opaque(value):
        if isinstance(value, dict):
            if set(value) in ({"py"}, {"error"}):  # no plain form, or unreadable
                return True
            return any(opaque(v) for v in value.values())
        if isinstance(value, list):
            return any(opaque(v) for v in value)
        return False

    for name, entry in rec.get("objects", {}).items():
        for prop, (kind, value) in entry.get("props", {}).items():
            if (entry["type"], prop) not in OPAQUE_ALLOWED and opaque(value):
                found.append(f"{name}.{prop}")
    return found


def _constraint(value):
    if type(value).__name__ != "Constraint" or not hasattr(value, "FirstPos"):
        return None
    out = {}
    for field in (
        "Type",
        "Name",
        "First",
        "FirstPos",
        "Second",
        "SecondPos",
        "Third",
        "ThirdPos",
        "Value",
        "Driving",
        "IsActive",
        "InVirtualSpace",
    ):
        if hasattr(value, field):
            v = getattr(value, field)
            out[field] = float(v) if isinstance(v, float) else v
    return out


def _pairs(value):
    """The (target, sub) pairs of a link-sub property's value, empty subs left out."""
    import FreeCAD as App

    if value is None:
        return []
    if isinstance(value, tuple) and value and isinstance(value[0], App.DocumentObject):
        items = [value]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        return []
    pairs = []
    for item in items:
        if not isinstance(item, tuple) or len(item) < 2:
            continue
        target, subs = item[0], item[1]
        if not isinstance(target, App.DocumentObject):
            continue
        if isinstance(subs, str):
            subs = [subs]
        for sub in subs or ():
            if sub:
                pairs.append((target, sub))
    return pairs


def _targets(value, doc):
    import FreeCAD as App

    if value is None:
        return None
    if isinstance(value, App.DocumentObject):
        return _linkName(value, doc)
    if isinstance(value, tuple) and value and isinstance(value[0], App.DocumentObject):
        return [_linkName(value[0], doc)]
    out = []
    for item in value if isinstance(value, (list, tuple)) else ():
        if isinstance(item, App.DocumentObject):
            out.append(_linkName(item, doc))
        elif isinstance(item, tuple) and item and isinstance(item[0], App.DocumentObject):
            out.append(_linkName(item[0], doc))
    return out


_JOINT_PICK = re.compile(r"Reference([12])")
_FACE_SUB = re.compile(r"(?:.*\.)?Face\d+")
_EDGE_SUB = re.compile(r"(?:.*\.)?(Edge\d+)")


def _edgeWithinFace(obj, name, pairs):
    """FreeCAD-CH (ops#1578): how to read the second name of a joint's pick on a face and one of its
    edges: (the face's sub, the edge's name within the face), or None where the name is the part's,
    as in any other reference. A joint saved before ops#1381 names the edge by its number within
    the face. The same rule as the Assembly's (JointObject.Joint.onDocumentRestored): such a joint
    has no FaceEdgeNames yet, or, once it is restored, keeps that name in FaceLocalEdge1/2 until
    it is converted ("=" before it: checked)."""
    pick = _JOINT_PICK.fullmatch(name)
    if pick is None or len(pairs) != 2:
        return None
    proxy = type(getattr(obj, "Proxy", None))
    if (proxy.__module__, proxy.__name__) != ("JointObject", "Joint"):
        return None
    face, edge = pairs[0][1], _EDGE_SUB.fullmatch(pairs[1][1])
    if edge is None or _FACE_SUB.fullmatch(face) is None:
        return None
    if not hasattr(obj, "FaceEdgeNames"):
        return face, edge[1]
    kept = getattr(obj, f"FaceLocalEdge{pick[1]}", "").removeprefix("=")
    return (face, kept) if kept else None


def _reference(target, sub, doc, within=None):
    """`within`: `_edgeWithinFace`'s answer for this sub."""
    entry = {"target": _linkName(target, doc), "sub": sub}
    if sub.startswith("?") or ".?" in sub:
        entry["key"] = {"broken": True}
        return entry
    try:
        if within is None:
            element = target.getSubObject(sub)
        else:
            element = target.getSubObject(within[0]).getElement(within[1])
    except Exception as e:
        element = None
        entry["error"] = type(e).__name__
    if element is None or not hasattr(element, "isNull"):
        entry["key"] = {"broken": True}
    elif element.isNull():
        # A name that leads to no geometry: a joint's "PartOrigin", which only the Assembly reads,
        # or an element that is gone (ops#1520). Kept apart from one marked broken ("?"). Asked
        # first: a null shape has no ShapeType to read, it raises
        entry["key"] = {"null": True}
    else:
        entry["key"] = elementKey(element)
    return entry


def _filletEdge(base, index, doc):
    entry = {"target": _linkName(base, doc) if base else None, "sub": f"Edge{index}"}
    try:
        edge = base.Shape.Edges[index - 1]
        entry["key"] = elementKey(edge)
    except Exception:
        entry["key"] = {"broken": True}
    return entry


# An edge shorter than this (OCCT's Precision::Confusion) has no defined centre of mass: a
# degenerate edge, e.g. the zero-radius circle at a cone's apex. Its CenterOfMass is then whatever
# OCCT returns for zero mass, which differs by platform for the same file (ops#538: a macOS-saved
# Hole's apex edge reads as length 2.8e-15 there and exactly 0 on Windows, centre (10,10,10)).
# Such an edge is keyed by its vertexes' mean, which equals its centre of mass wherever that is
# defined, so records saved before keep matching.
DEGENERATE_LENGTH = 1e-7


def _degeneratePoint(shape):
    """The vertexes' mean of a zero-length edge, else None."""
    if shape.ShapeType != "Edge" or not shape.Vertexes or shape.Length >= DEGENERATE_LENGTH:
        return None
    points = [v.Point for v in shape.Vertexes]
    mean = points[0]
    for point in points[1:]:
        mean = mean + point
    return mean * (1.0 / len(points))


def _centre(shape):
    point = _degeneratePoint(shape)
    if point is not None:
        return _vector(point)
    for attribute in ("CenterOfMass", "CenterOfGravity"):
        try:
            return _vector(getattr(shape, attribute))
        except Exception:
            pass
    return None


def _endpoints(edge):
    points = [_vector(v.Point) for v in edge.Vertexes]
    return sorted(points, key=lambda p: [round(c, 6) for c in p])


def elementKey(shape):
    """The geometric key of an element (or of a whole shape)."""
    import Part

    kind = shape.ShapeType
    key = {"kind": kind}
    if kind == "Vertex":
        key["point"] = _vector(shape.Point)
        return key
    if _infinite(shape):
        # a datum plane's face: its surface's type, and a plane by normal and distance from the
        # origin
        key["infinite"] = True
        if len(shape.Faces) == 1:
            key["surface"] = type(shape.Faces[0].Surface).__name__
        elif len(shape.Edges) == 1:
            key["curve"] = type(shape.Edges[0].Curve).__name__
        key.update(_plane(shape) or {})
        return key
    centre = _centre(shape)
    if centre is not None:
        key["centre"] = centre
    if kind == "Edge":
        key["length"] = float(shape.Length)
        key["ends"] = _endpoints(shape)
        curve = shape.Curve
        if isinstance(curve, Part.Circle):
            key["circle"] = _vector(curve.Center) + _vector(curve.Axis) + [float(curve.Radius)]
    elif kind == "Face":
        key["area"] = float(shape.Area)
        if isinstance(shape.Surface, Part.Plane):
            u0, u1, v0, v1 = shape.ParameterRange
            key["normal"] = _vector(shape.normalAt((u0 + u1) / 2, (v0 + v1) / 2))
    else:
        key["volume"] = float(shape.Volume) if shape.Solids else 0.0
        key["area"] = float(shape.Area)
    return key


# Beyond this a bounding box coordinate is OCCT's stand-in for infinity (1e100).
_INFINITE = 1e50


def _unbounded(shape):
    """Whether the shape reaches OCCT's stand-in for infinity somewhere (a datum plane's face, or
    a compound holding one)."""
    box = shape.BoundBox
    return max(abs(v) for v in (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax)) > (
        _INFINITE
    )


def _infinite(shape):
    """Whether the shape is unbounded as a whole (a datum plane's face, a binder of one): no
    solid, and every face (with no faces, every edge) unbounded. Its area and centre are then
    noise at the scale of infinity, not values."""
    if shape.isNull() or shape.countElement("Solid") or not _unbounded(shape):
        return False
    elements = shape.Faces or shape.Edges
    return bool(elements) and all(_unbounded(e) for e in elements)


def _bounded(shape):
    """The shape's bounded part, or None, and how many unbounded parts it holds beside it: a
    compound of a solid and a datum plane's face is the solid and one."""
    if not _unbounded(shape):
        return shape, 0
    children = [] if _infinite(shape) else shape.childShapes()
    if not children:
        return None, 1
    parts = []
    count = 0
    for child in children:
        part, n = _bounded(child)
        count += n
        if part is not None:
            parts.append(part)
    if not parts:
        return None, count
    if len(parts) == 1:
        return parts[0], count
    import Part

    return Part.Compound(parts), count


def _plane(shape):
    """A single planar face's plane: its normal and its distance from the origin."""
    import Part

    faces = shape.Faces
    if len(faces) != 1 or not isinstance(faces[0].Surface, Part.Plane):
        return None
    normal = faces[0].Surface.Axis
    return {"normal": _vector(normal), "offset": float(normal.dot(faces[0].Surface.Position))}


def shapeEntry(shape, explain=True):
    """A shape's entry in a record (`_shapeEntry`); without `explain`, without its `boxExact`
    (`boxExactOf` adds it)."""
    return _shapeEntry(shape, explain)


def boxExactOf(shape, entry):
    """Adds `boxExact` to `entry`, the entry of `shape` made without it (`shapeEntry(shape,
    False)`): the entry `_shapeEntry` makes."""
    if isinstance(entry, dict) and isinstance(entry.get("box"), list):
        bounded, _unboundedCount = _bounded(shape)
        if bounded is not None:
            entry.update(_boxExplanation(bounded, entry["box"]))
    return entry


# A digest of a shape's BRep text, with a zero's sign left out ("-0" reads as "0") and without the
# state flags of its sub-shapes (`_STATE_FLAGS`): two shapes with one digest have the same topology,
# in the same order, and the same geometry to the 17 significant digits the text holds, which give
# back each double exactly. The difference check at an open measures only the shapes whose digest a
# recompute changed (ops#1449): a recompute of unchanged code writes the saved text again, but for
# the sign of some zero components of a direction.
_SIGNED_ZERO = re.compile(r"(?<![0-9.eE+-])-0(?![0-9.eE])")
# The line of a sub-shape's flags: Free, Modified, Checked, then Orientable, Closed, Infinite and
# Convex. The first three are OCCT's own bookkeeping and change in a shape in use: drawing it writes
# its mesh into the faces it shares, which clears Checked, so that every shape drawn between the
# check's two digests seemed changed and its difference was not reported (ops#1527)
_STATE_FLAGS = re.compile(r"^[01]{3}(?=[01]{4}$)", re.MULTILINE)


def shapeDigest(shape):
    """The digest of `shape` (`_SIGNED_ZERO`, `_STATE_FLAGS`), or None for a null shape or one that
    can't be written."""
    import hashlib

    if shape is None or shape.isNull():
        return None
    try:
        text = shape.exportBrepToString()
    except Exception:
        return None
    text = _STATE_FLAGS.sub("000", _SIGNED_ZERO.sub("0", text))
    return hashlib.sha1(text.encode()).hexdigest()


def shapeDigests(shapes):
    """[`shapeDigest(s)` for s in shapes], written in parallel by `Part.shapeDigests` where the
    build has it."""
    import Part

    if hasattr(Part, "shapeDigests"):
        return Part.shapeDigests(list(shapes))
    return [shapeDigest(s) for s in shapes]


def _shapeEntry(shape, explain=True):
    """The shape's type, volume, area, exact bounding box, element counts and centre. An unbounded
    shape by its type, counts and, for a plane, the plane (a binder of a datum plane: its placement
    is another object's). A shape holding unbounded parts beside bounded ones (a compound of a
    solid and a datum plane) records the bounded ones in full and counts the others."""
    start, bounded = _entryStart(shape)
    if bounded is None:
        return start
    entry = _entryOf(start, _measures(bounded))
    if explain:
        entry.update(_boxExplanation(bounded, entry["box"]))
    return entry


def _entryStart(shape):
    """What of `shape`'s entry needs no measuring: (the whole entry, None) for a null or an
    unbounded shape; else ((type, counts, unbounded parts), the bounded part to measure).
    `countElement` counts what `len(shape.Solids)` etc. count, without a list of sub-shapes."""
    if shape.isNull():
        return None, None
    counts = [shape.countElement(t) for t in ("Solid", "Face", "Edge", "Vertex")]
    if _infinite(shape):
        entry = {"type": shape.ShapeType, "infinite": True, "counts": counts}
        plane = _plane(shape)
        if plane:
            entry["plane"] = plane
        return entry, None
    bounded, unbounded = _bounded(shape)
    if bounded is None:
        return {"type": shape.ShapeType, "infinite": True, "counts": counts}, None
    return (shape.ShapeType, counts, unbounded), bounded


def _measures(bounded):
    """(volume, area, optimal box, centre) of a shape's bounded part, as an entry holds them."""
    box = bounded.optimalBoundingBox(False, False)
    return (
        float(bounded.Volume) if bounded.countElement("Solid") else 0.0,
        float(bounded.Area),
        [box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax],
        _centre(bounded),
    )


def _entryOf(start, measures):
    shapeType, counts, unbounded = start
    volume, area, box, centre = measures
    entry = {
        "type": shapeType,
        "volume": volume,
        "area": area,
        "box": box,
        "counts": counts,
        "centre": centre,
    }
    if unbounded:
        entry["unbounded"] = unbounded
    return entry


def _centreKind(shape):
    """Which centre `_centre` reads for `shape`, as `Part.shapeMeasures` takes it: -1 a
    degenerate edge's point (not measured), 1 a solid's CenterOfMass, 2 a shell's or face's, 3 an
    edge's or wire's, 0 CenterOfGravity (the other types have no CenterOfMass)."""
    import Part

    if _degeneratePoint(shape) is not None:
        return -1
    if isinstance(shape, Part.Solid):
        return 1
    if isinstance(shape, (Part.Shell, Part.Face)):
        return 2
    if isinstance(shape, (Part.Edge, Part.Wire)):
        return 3
    return 0


def shapeEntries(shapes):
    """[`shapeEntry(s, False)` for s in shapes], their volumes, areas, boxes and centres measured
    in parallel by `Part.shapeMeasures` where the build has it (the same calls as the shape's
    properties, so the same values; ops#1449). A shape it can't measure is measured here."""
    import Part

    starts = [_entryStart(s) for s in shapes]
    todo = [i for i, (_start, bounded) in enumerate(starts) if bounded is not None]
    measured = {}
    if todo and hasattr(Part, "shapeMeasures"):
        kinds = [_centreKind(starts[i][1]) for i in todo]
        try:
            results = Part.shapeMeasures([(starts[i][1], k) for i, k in zip(todo, kinds)])
        except Exception:
            results = [None] * len(todo)
        for i, kind, result in zip(todo, kinds, results):
            if result is None:
                continue
            volume, area, box, centre = result
            if kind == -1:
                centre = _vector(_degeneratePoint(starts[i][1]))
            elif centre is not None:
                centre = [float(c) for c in centre]
            measured[i] = (float(volume), float(area), [float(x) for x in box], centre)
    out = []
    for i, (start, bounded) in enumerate(starts):
        if bounded is None:
            out.append(start)
        else:
            out.append(_entryOf(start, measured[i] if i in measured else _measures(bounded)))
    return out


# FreeCAD-CH (ops#855, ops#785): OCCT's optimal box (`box` above) of a curved face lands, on some
# sides, exactly OPTIMAL_BOX_GAP (Precision::Confusion, 1e-7 mm, whatever the face's tolerance)
# beyond the surface, and which sides do depends on the platform and on how the same shape is
# held: macOS reads gen5's Windows-saved RevolveFreeFormProfile with the Revolution's xmax at 7
# where Windows reads 7.0000001 from the same BRep. So a live record also carries each side's exact
# extremum (`boxExact`); `compare` takes a box coordinate that differs as the same only when both
# values are that exact extremum, or it plus exactly the gap outward, at the stage's tolerance. The
# key explains the box and is never compared itself (records without it, every saved one until
# gen5, compare as before).
BOX_EXPLANATION = ("boxExact",)
OPTIMAL_BOX_GAP = 1e-7
_SIDES = ((0, -1), (1, -1), (2, -1), (0, 1), (1, 1), (2, 1))
# Edges whose optimal box is exact (no gap): other curves' boxes (a B-spline's, a degenerated
# edge's) can carry the gap themselves, so a side only those reach is measured on the faces
_EXACT_CURVES = ("Line", "LineSegment", "Circle", "ArcOfCircle", "Ellipse", "ArcOfEllipse")


def _sides(b):
    return [b.XMin, b.YMin, b.ZMin, b.XMax, b.YMax, b.ZMax]


def _boxExplanation(shape, box):
    """{"boxExact": the six exact extrema, None where unknown}, or {} for a shape without faces. A
    side a line, circle or ellipse edge reaches takes that edge's optimal box, which has no gap; any
    other side the distance to a slab 10 mm beyond it of the faces whose box comes near it
    (BRepExtrema). A failure leaves the side None, which compares strictly."""
    import Part

    faces = shape.Faces
    if not faces:
        return {}
    reach = None
    try:
        for edge in shape.Edges:
            if edge.Degenerated or type(edge.Curve).__name__ not in _EXACT_CURVES:
                continue
            b = _sides(edge.optimalBoundingBox(False, False))
            reach = b if reach is None else [min(x, y) if k < 3 else max(x, y)
                                             for k, (x, y) in enumerate(zip(reach, b))]
    except Exception:
        reach = None
    try:
        faceBoxes = [_sides(f.optimalBoundingBox(False, False)) for f in faces]
    except Exception:
        faceBoxes = None
    size = max(box[3] - box[0], box[4] - box[1], box[5] - box[2]) + 40.0
    exact = []
    for i, (axis, side) in enumerate(_SIDES):
        if reach is not None and abs(reach[i] - box[i]) <= 2.0 * OPTIMAL_BOX_GAP:
            exact.append(float(reach[i]))
            continue
        try:
            close = [f for f, b in zip(faces, faceBoxes) if abs(b[i] - box[i]) <= 2.0 * OPTIMAL_BOX_GAP]
            corner = [box[k] - 20.0 for k in range(3)]
            corner[axis] = box[i] + 10.0 if side > 0 else box[i] - 11.0
            extent = [size if k != axis else 1.0 for k in range(3)]
            slab = Part.makeBox(extent[0], extent[1], extent[2], _Vector(*corner))
            d = min(f.distToShape(slab)[0] for f in close)
            exact.append(float(box[i] + side * (10.0 - d)))
        except Exception:
            exact.append(None)
    return {"boxExact": exact}


def _Vector(x, y, z):
    import FreeCAD

    return FreeCAD.Vector(x, y, z)


def _sketchGeometry(sketch, geometry):
    out = []
    for index, g in enumerate(geometry):
        entry = {"type": type(g).__name__}
        try:
            entry["construction"] = bool(sketch.getConstruction(index))
        except Exception:
            pass
        for field in ("StartPoint", "EndPoint", "Center", "Axis", "XAxis"):
            if hasattr(g, field):
                try:
                    entry[field] = _vector(getattr(g, field))
                except Exception:
                    pass
        for field in ("Radius", "MajorRadius", "MinorRadius", "X", "Y", "Z"):
            if hasattr(g, field):
                try:
                    entry[field] = float(getattr(g, field))
                except Exception:
                    pass
        if hasattr(g, "getPoles"):
            entry["poles"] = [_vector(p) for p in g.getPoles()]
            entry["knots"] = [float(k) for k in g.getKnots()]
            entry["multiplicities"] = list(g.getMultiplicities())
            entry["degree"] = g.Degree
        out.append(entry)
    return out


def _guesses(obj):
    import FreeCAD as App

    if not hasattr(App, "getReferenceReport"):
        return []
    try:
        rows = App.getReferenceReport(obj)
    except Exception:
        return []
    out = []
    for row in rows:
        if not row.get("guess_kind"):
            continue
        original = row.get("original") or {}
        out.append(
            {
                "property": row.get("property"),
                "index": row.get("index"),
                "kind": row.get("guess_kind"),
                "original": original.get("index"),
                "alternatives": sorted(a.get("index") for a in row.get("alternatives") or []),
            }
        )
    return sorted(out, key=lambda g: (g["property"] or "", g["index"] or 0))


# ---------------------------------------------------------------------------------------------
# Element names
# ---------------------------------------------------------------------------------------------


def _format(value):
    text = f"{value:.4f}"
    return "0.0000" if text == "-0.0000" else text


def _nameKey(kind, element):
    if kind != "Vertex" and _unbounded(element):
        # a datum plane's face beside a solid: its centre and area are noise
        plane = _plane(element)
        if plane is None:
            return f"{kind} infinite"
        normal = ",".join(_format(c) for c in plane["normal"])
        return f"{kind} infinite n=({normal}) d={_format(plane['offset'])}"
    if kind == "Vertex":
        point, mass = element.Point, 0.0
    else:
        point = _degeneratePoint(element)
        try:
            point = point if point is not None else element.CenterOfMass
        except Exception:
            point = element.BoundBox.Center
        mass = element.Area if kind == "Face" else element.Length
    return (
        f"{kind} c=({','.join(_format(c) for c in (point.x, point.y, point.z))}) m={_format(mass)}"
    )


class _Masker:
    """V2 names with their tags (object ids) written as `{ObjectName}`, recursing into Linked and
    Connected Names (sorted again after masking), as the NamingGolden dumps do."""

    def __init__(self, doc):
        import os

        # A link or binder across documents names its elements with the other document's tags:
        # those as `{stem#Name}`. Each document starts its ids at a random offset, so ids can
        # collide: the document's own win
        self.names = {}
        for other in doc.getDependentDocuments():
            if other is doc:
                continue
            stem = os.path.splitext(os.path.basename(other.FileName))[0] or other.Name
            for obj in other.Objects:
                self.names.setdefault(str(obj.ID), f"{stem}#{obj.Name}")
        self.names.update({str(obj.ID): obj.Name for obj in doc.Objects})

    def tag(self, tag):
        if tag in ("", "0"):
            return tag
        sign = "-" if tag.startswith("-") else ""
        name = self.names.get(tag.lstrip("-"))
        return "{" + sign + name + "}" if name else "#" + tag

    def mask(self, name):
        import FreeCAD as App

        if not hasattr(App, "getDecodedMappedName"):
            return name
        sections = App.getDecodedMappedName(name)
        if not sections:
            return name
        encoded = []
        for section in sections:
            section = dict(section)
            for field in ("linkedNames", "connectedElements"):
                section[field] = sorted(self.mask(n) for n in section[field])
            section["iterationTag"] = self.tag(section["iterationTag"])
            encoded.append(App.makeEncodedSection(**section))
        return "|".join(encoded)


def _names(shape, masker):
    import FreeCAD as App

    expand = getattr(App, "expandMappedName", None)
    reverse = shape.ElementReverseMap
    lines = []
    for kind, elements in (
        ("Face", shape.Faces),
        ("Edge", shape.Edges),
        ("Vertex", shape.Vertexes),
    ):
        for index, element in enumerate(elements, 1):
            key = _nameKey(kind, element)
            found = reverse.get(f"{kind}{index}")
            if found is None:
                found = []
            elif isinstance(found, str):
                found = [found]
            if not found:
                lines.append(f"{key} : -")
            for name in found:
                if expand:
                    try:
                        name = expand(name)
                    except Exception:
                        pass
                try:
                    name = masker.mask(name)
                except Exception:
                    pass
                lines.append(f"{key} : {name}")
    return sorted(lines)


# ---------------------------------------------------------------------------------------------
# The comparison
# ---------------------------------------------------------------------------------------------


class _Drift:
    """The largest float deviations seen, absolute and relative."""

    def __init__(self):
        self.absolute = 0.0
        self.relative = 0.0
        self.where = ""

    def add(self, a, b, where):
        d = abs(a - b)
        scale = max(abs(a), abs(b))
        if d > self.absolute:
            self.absolute = d
            self.where = where
        if scale > 1e-6:
            self.relative = max(self.relative, d / scale)

    def asDict(self):
        return {"abs": self.absolute, "rel": self.relative, "where": self.where}


class _Comparison:
    def __init__(self, tolerance, deltas=None):
        self.rel, self.abs = tolerance
        self.lines = []
        self.found = []
        self.drift = _Drift()
        self.deltas = deltas or {}
        self.used = set()
        self.borrowed = {}  # {a row's key relabelled: the row's own key} (`borrow`)

    def borrow(self, slot, old, new):
        """FreeCAD-CH (ops#1367, ops#1216; notes/compat-platform-order.md, rule 1): the delta rows
        of the reference `slot` ("<Object>.<ref>") from the sub-element `old`, recorded where the
        build numbered the new element otherwise, serve it as `new`: when no row holds this very
        label, the rows hold one other new sub-element, and that is the same kind of element on
        the same path (`sameKindOfSub`; never a broken one). A row then compares as if its key held
        `new`, and counts as compared where it does."""
        prefix = f"{slot} ({old} -> "
        found = {}
        for key in self.deltas:
            if not key.startswith(prefix):
                continue
            other, closed, rest = key[len(prefix):].partition(")")
            if closed:
                found.setdefault(other, []).append((key, rest))
        if new in found or len(found) != 1:
            return  # its own rows, none, or two candidates (which stay "nothing compared")
        (other, rows), = found.items()
        if not sameKindOfSub(other, new):
            return
        self.deltas = dict(self.deltas)
        for key, rest in rows:
            alias = f"{slot} ({old} -> {new}){rest}"
            self.deltas[alias] = self.deltas[key]
            self.borrowed[alias] = key

    def stale(self):
        """The delta keys that nothing compared (a borrowed row by its own key)."""
        used = self.used | {key for alias, key in self.borrowed.items() if alias in self.used}
        return sorted(set(self.deltas) - used - set(self.borrowed))

    def differ(self, where, expected, actual):
        self.lines.append(f"{where}: expected {_shown(expected)}, got {_shown(actual)}")
        self.found.append((where, expected, actual))

    def exact(self, where, expected, actual, entry):
        """An intended change of a value that isn't a float (an exact entry, `exactEntry`): the
        record must hold the entry's old value and the build give its new one, exactly, an
        absent field matching only an absent side. An entry no exact entry may hold (a string,
        name or list changed into another) is a difference, as without it."""
        self.used.add(where)
        old = entry.get("old", ABSENT)
        new = entry.get("new", ABSENT)
        if not (exactRecordable(old, new) or shapeTypeRecordable(where, old, new)
                or guessesRecordable(where, old, new)):
            self.differ(where + " (a delta can't hold this change)", expected, actual)
        elif not sameValue(expected, old):
            self.differ(where + " (the delta's old value)", old, expected)
        elif not sameValue(actual, new):
            self.differ(where + " (the delta's new value)", new, actual)

    def namesReplaced(self, where, lines, entry):
        """FreeCAD-CH (ops#1377): a names entry {"exact": true, "gone": [...], "new": [...]} applied
        to the record's names lines: each gone line must be one of them, character for character
        (counted), and is taken out; the new lines are put in. The result is compared with the
        build's lines as any record's are (`unmatchedNameLines`), so a line outside the entry, a
        gone line still there or a new line that doesn't come out stays red."""
        self.used.add(where)
        gone = entry.get("gone") if isinstance(entry, dict) else None
        new = entry.get("new") if isinstance(entry, dict) else None
        if (not isinstance(entry, dict) or set(entry) - {"exact", "gone", "new", "passes"}
                or entry.get("exact") is not True or not isinstance(gone, list)
                or not isinstance(new, list) or any(not isinstance(line, str) for line in gone + new)
                or unmatchedNameLines(gone, new) == ([], [])):
            # a names entry is exact and changes something (an empty or no-op one is a stale delta)
            self.differ(where + " (a delta can't hold this change)", gone, new)
            return lines
        out = list(lines)
        for line in gone:
            if line in out:
                out.remove(line)
            else:
                self.differ(where + " (the delta's gone line not in the record)", line, ABSENT)
        return sorted(out + new)

    def delta(self, where, expected, actual, entry):
        """An intended change of one float (a generation's delta file): the record must hold the
        entry's old value and the build give its new one, each within the entry's tolerance."""
        self.used.add(where)
        rel, floor = entry.get("rel", DELTA_TOLERANCE[0]), entry.get("abs", DELTA_TOLERANCE[1])

        def close(a, b):
            return abs(a - b) <= max(floor, rel * max(abs(a), abs(b)))

        if not isinstance(expected, (int, float)) or not close(float(expected), entry["old"]):
            self.differ(where + " (the delta's old value)", entry["old"], expected)
        elif not isinstance(actual, (int, float)) or not close(float(actual), entry["new"]):
            self.differ(where + " (the delta's new value)", entry["new"], actual)

    def value(self, where, expected, actual):
        """Compares two plain values, floats with the tolerance."""
        entry = self.deltas.get(where)
        if entry is not None and entry.get("exact") is True:
            self.exact(where, expected, actual, entry)
            return
        if expected is ABSENT or actual is ABSENT:
            self.differ(where, expected, actual)
            return
        if entry is not None and not isinstance(expected, (bool, list, dict)):
            self.delta(where, expected, actual, entry)
            return
        if isinstance(expected, bool) or isinstance(actual, bool):
            if type(expected) is not type(actual) or expected != actual:
                self.differ(where, expected, actual)
            return
        if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
            if isinstance(expected, int) and isinstance(actual, int):
                if expected != actual:
                    self.differ(where, expected, actual)
                return
            a, b = float(expected), float(actual)
            if math.isnan(a) or math.isnan(b):
                if not (math.isnan(a) and math.isnan(b)):
                    self.differ(where, expected, actual)
                return
            self.drift.add(a, b, where)
            if abs(a - b) > max(self.abs, self.rel * max(abs(a), abs(b))):
                self.differ(where, expected, actual)
            return
        if isinstance(expected, list) and isinstance(actual, list):
            if len(expected) != len(actual):
                self.differ(where + " (length)", len(expected), len(actual))
                return
            for i, (e, a) in enumerate(zip(expected, actual)):
                self.value(f"{where}[{i}]", e, a)
            return
        if isinstance(expected, dict) and isinstance(actual, dict):
            explained = "box" in expected and "box" in actual and "boxExact" in actual
            for k in sorted(set(expected) | set(actual)):
                if k in BOX_EXPLANATION:
                    continue
                if k == "box" and explained:
                    self.box(f"{where}.box", expected["box"], actual["box"], actual)
                    continue
                if k not in actual or k not in expected:
                    self.value(f"{where}.{k}", expected.get(k, ABSENT), actual.get(k, ABSENT))
                else:
                    self.value(f"{where}.{k}", expected[k], actual[k])
            return
        if expected != actual:
            self.differ(where, expected, actual)


    def box(self, where, expected, actual, entry):
        """A box (BOX_EXPLANATION): a coordinate that differs is the same when both values are the
        side's exact extremum, or it plus exactly OPTIMAL_BOX_GAP outward, at this tolerance."""
        exact = entry.get("boxExact")
        if not (isinstance(expected, list) and isinstance(actual, list)) or len(expected) != len(actual):
            self.value(where, expected, actual)
            return
        if not isinstance(exact, list) or len(exact) != len(actual):
            self.value(where, expected, actual)
            return
        for i, (e, a) in enumerate(zip(expected, actual)):
            w = f"{where}[{i}]"
            if (
                w in self.deltas
                or not isinstance(e, (int, float))
                or isinstance(e, bool)
                or not isinstance(a, (int, float))
                or isinstance(a, bool)
                or abs(float(e) - float(a)) <= max(self.abs, self.rel * max(abs(e), abs(a)))
                or exact[i] is None
                or i >= len(_SIDES)
            ):
                self.value(w, e, a)
                continue
            side = _SIDES[i][1]

            def onSide(v):
                return any(
                    abs(float(v) - (exact[i] + side * g))
                    <= max(self.abs, self.rel * max(abs(v), abs(exact[i])))
                    for g in (0.0, OPTIMAL_BOX_GAP)
                )

            if not (onSide(e) and onSide(a)):
                self.differ(w, e, a)


def _short(value, limit=160):
    text = json.dumps(value, sort_keys=True) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[:limit] + "..."


# FreeCAD-CH (ops#1223 E2, coordinator c882 under R3): an intended change of a value that isn't a
# float. A count (an int), a flag (a bool) or a field that appears or goes (a reference that broke
# and lost its geometry) is recorded as an exact entry {"exact": true, "old": v, "new": v}, a side
# that is absent leaving its key out. Anything else (a string, name, type or list changed into
# another) still can't be a delta: make_delta stops on it and the gate stays red.
class _Absent:
    def __repr__(self):
        return "(missing)"


ABSENT = _Absent()  # a field one side of a comparison doesn't have


def _shown(value):
    return "(missing)" if value is ABSENT else _short(value)


def _exactKind(value):
    return isinstance(value, (bool, int))  # a bool is an int too


def exactRecordable(old, new):
    """Whether an exact entry may hold the change old -> new: both bools or ints (no float), or one
    side absent."""
    if old is ABSENT or new is ABSENT:
        return old is not new
    return _exactKind(old) and _exactKind(new) and type(old) is type(new)


# FreeCAD-CH (ops#1377): a shape's type may change as an intended result (a fillet's compound that
# becomes the solid Onshape builds), recorded as an exact entry at its `.shape.type` key only
SHAPE_TYPES = ("Compound", "CompSolid", "Solid", "Shell", "Face", "Wire", "Edge", "Vertex")
SHAPE_TYPE_KEY = re.compile(r"[^.\s]+\.shape\.type")  # an object's own shape, never deeper


def shapeTypeRecordable(where, old, new):
    """Whether an exact entry at `where` may hold old -> new as a shape type change: the key ends
    `.shape.type` and both are different OCCT shape types."""
    return (SHAPE_TYPE_KEY.fullmatch(where) is not None and isinstance(old, str)
            and isinstance(new, str) and old in SHAPE_TYPES and new in SHAPE_TYPES and old != new)


# FreeCAD-CH (ops#1374): an object's guess records (`App.getReferenceReport`) may change as an
# intended result (a reference a release broke that a migration binds again, warned), recorded as an
# exact entry at its `.guesses` key only: no other list-valued field may change through one
GUESSES_KEY = re.compile(r"\w+\.guesses")  # an object's own guess records, never deeper


# The flag an older generation's reduced record carries (TestCompatCorpus.olderForm): its guess
# records are the saved ones' keys only, so no guesses entry applies to it
OLDER_GUESSES = "olderGuesses"


def guessesRecordable(where, old, new):
    """Whether an exact entry at `where` may hold old -> new as a change of an object's guess
    records: the key is `<Obj>.guesses`, both sides are lists of guess records (dicts) and differ.
    A record without guesses holds none (`entry` leaves the key out), which reads as []."""
    return (GUESSES_KEY.fullmatch(where) is not None and isinstance(old, list)
            and isinstance(new, list) and all(isinstance(g, dict) for g in old + new)
            and not sameValue(old, new))


def exactEntry(old, new):
    """The exact delta entry of old -> new (an absent side leaves its key out)."""
    entry = {"exact": True}
    if old is not ABSENT:
        entry["old"] = old
    if new is not ABSENT:
        entry["new"] = new
    return entry


def sameValue(a, b):
    """Exact equality, a bool never equal to an int, ABSENT only to ABSENT."""
    if a is ABSENT or b is ABSENT:
        return a is b
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


# FreeCAD-CH (ops#1367, ops#1216; notes/compat-platform-order.md): a sub-element name as a
# reference records it: its path (with the dots), the kind of element and its index
SUB_ELEMENT = re.compile(r"(?P<path>(?:.*\.)?)(?P<kind>Face|Edge|Vertex)(?P<index>\d+)", re.S)


def sameKindOfSub(a, b):
    """Whether two sub-element names are the same kind of element on the same path, whatever
    their indexes ("Face6" and "Face5"); never a broken one ("?Face4"), nor a whole object ("", "Pad001")."""
    if not isinstance(a, str) or not isinstance(b, str) or "?" in a or "?" in b:
        return False
    x, y = SUB_ELEMENT.fullmatch(a), SUB_ELEMENT.fullmatch(b)
    return bool(x and y and x["path"] == y["path"] and x["kind"] == y["kind"])


# The rows of an object's element counts past its solids (faces, edges, vertices)
COUNTS_ROW = re.compile(r"[^.\s]+\.shape\.counts\[[123]\]")


def orderLocalForm(record):
    """A record as an order-marked model's other-platform half is compared after the open
    (notes/compat-platform-order.md, rule 2): each shape's counts reduced to its solids, the rest
    in full (names are left out by the caller: `compare(names=False)`)."""
    record = json.loads(json.dumps(record))
    for entry in record.get("objects", {}).values():
        shape = entry.get("shape")
        if isinstance(shape, dict) and isinstance(shape.get("counts"), list):
            shape["counts"] = shape["counts"][:1]
    return record


def orderLocalDeltas(deltas):
    """One pass's delta entries (`deltasFor`) for that comparison: no row on a face, edge or vertex
    count (the other platform's), and a `built` entry's shape counts reduced as `orderLocalForm`
    reduces a record's. A names entry stays: a pass that compares no names line checks none."""
    if not deltas:
        return deltas
    out = {}
    for where, entry in deltas.items():
        if COUNTS_ROW.fullmatch(where):
            continue
        built = entry.get("built") if where.endswith(".built") and isinstance(entry, dict) else None
        if isinstance(built, dict) and isinstance(built.get("shape"), dict) \
                and isinstance(built["shape"].get("counts"), list):
            entry = json.loads(json.dumps(entry))
            entry["built"]["shape"]["counts"] = entry["built"]["shape"]["counts"][:1]
        out[where] = entry
    return out


def compare(expected, actual, stage, tolerance=None, names=None, touched=True, deltas=None,
            allDeltas=True, anySub=False):
    """The differences between two records as lines, and the drift (largest float deviations).

    Objects, their types and ids must match. A saved property that is gone or whose type
    changed is a difference; a property that only the actual record has (a later build added
    it) is not. Names are compared unless `names` is False (by default, in every stage but
    "rehearsal"); a caller turns them off when the file's naming revision isn't the build's.
    Guess records are compared in every stage. `touched=False` leaves out which objects are
    Touched (a forced naming migration touches every migrated object at the open).

    `deltas` {where: {"old", "new", "rel", "abs"}}: a generation's intended changes for this
    record (`loadDeltas`), each a float the record holds as old and the build must give as new;
    with `allDeltas`, an entry nothing compared is a difference too (a stale delta)."""
    c = _Comparison(tolerance or TOLERANCE[stage], deltas)
    if names is None:
        names = stage != "rehearsal"
    eobjs, aobjs = expected.get("objects", {}), actual.get("objects", {})
    for name in sorted(set(eobjs) - set(aobjs)):
        c.lines.append(f"{name}: missing")
    for name in sorted(set(aobjs) - set(eobjs)):
        c.lines.append(f"{name}: new object ({aobjs[name].get('type')})")
    for name in sorted(set(eobjs) & set(aobjs)):
        e, a = eobjs[name], aobjs[name]
        e = _withBuilt(c, name, e)
        for field in ("type", "id", "invalid") + (("touched",) if touched else ()):
            # an object's validity, and whether a recompute leaves it Touched (a feature that now
            # fails: ops#1216), may be an intended change (an exact entry); its type and id never
            entry = c.deltas.get(f"{name}.{field}") if field in ("invalid", "touched") else None
            if entry is not None and isRefusal(e):
                # a refusal changes only through a `built` entry (review gen9a-r1 T1)
                c.used.add(f"{name}.{field}")
                c.lines.append(f"{name}.{field}: a refusal changes only through a built entry")
                if e.get(field) != a.get(field):
                    c.differ(f"{name}.{field}", e.get(field), a.get(field))
            elif entry is not None and entry.get("exact") is True:
                c.exact(f"{name}.{field}", e.get(field, ABSENT), a.get(field, ABSENT), entry)
            elif e.get(field) != a.get(field):
                c.differ(f"{name}.{field}", e.get(field), a.get(field))
        eprops, aprops = e.get("props", {}), a.get("props", {})
        for prop in sorted(eprops):
            if prop not in aprops:
                c.lines.append(f"{name}.{prop}: property gone")
                continue
            if eprops[prop][0] != aprops[prop][0]:
                c.differ(f"{name}.{prop} (type)", eprops[prop][0], aprops[prop][0])
                continue
            c.value(f"{name}.{prop}", eprops[prop][1], aprops[prop][1])
        erefs, arefs = e.get("refs", {}), a.get("refs", {})
        for ref in sorted(set(erefs) | set(arefs)):
            if ref not in arefs or ref not in erefs:
                c.differ(f"{name}.{ref}", erefs.get(ref, "(none)"), arefs.get(ref, "(none)"))
                continue
            er, ar = erefs[ref], arefs[ref]
            where = f"{name}.{ref} ({er.get('sub')} -> {ar.get('sub')})"
            if anySub:
                # an order-marked model (notes/compat-platform-order.md, rule 1)
                c.borrow(f"{name}.{ref}", er.get("sub"), ar.get("sub"))
            if er.get("target") != ar.get("target"):
                c.differ(where + " target", er.get("target"), ar.get("target"))
            c.value(where, er.get("key"), ar.get("key"))
        c.value(f"{name}.shape", e.get("shape"), a.get("shape"))
        c.value(f"{name}.geometry", e.get("geometry"), a.get("geometry"))
        namesKey = f"{name}.names"
        if names:
            lines = _namesMoved(e, a, name, c.deltas)
            entry = c.deltas.get(namesKey)
            if isGoneNewEntry(entry):
                # FreeCAD-CH (ops#1377): names lines that went and came, held exactly
                if any(k in entry for k in NAMES_GROUP_KEYS):
                    # one object's names entry is of one kind: the two can't share its lines
                    c.used.add(namesKey)
                    c.differ(namesKey + " (a delta can't hold this change)", _short(entry), "one kind of names entry")
                elif lines is not None:
                    if lines is not e.get("names"):
                        # moved centres are this platform's arithmetic, so a gone line can't be held
                        # exactly against them (the skeptic of ops#1377): an entry here stays red
                        c.used.add(namesKey)
                        c.differ(namesKey + " (a names entry beside a placement move)", "names entry",
                                 "placement moved")
                    else:
                        lines = c.namesReplaced(namesKey, lines, entry)
            else:
                # FreeCAD-CH (ops#1216, ops#1367): pairs, merges and carried renames
                lines = _namesDelta(c, name, lines, e, a, eobjs)
            _compareNames(c, name, lines, a.get("names"))
        elif namesKey in c.deltas:
            # FreeCAD-CH (ops#1377): a pass that compares no names line checks no names entry. Names
            # are off for a whole generation (an older naming revision) or for the rehearsal child;
            # a generation that ages past a naming bump keeps its names entries unchecked until its
            # files are read at their own revision again
            c.used.add(namesKey)
        guessesEntry = c.deltas.get(f"{name}.guesses")
        if guessesEntry is not None and guessesEntry.get("exact") is True and not e.get(OLDER_GUESSES):
            # FreeCAD-CH (ops#1374): an intended change of the guess records (guessesRecordable)
            c.exact(f"{name}.guesses", e.get("guesses", []), a.get("guesses", []), guessesEntry)
            guessesChecked = True
        else:
            guessesChecked = False
        if guessesEntry is not None and e.get(OLDER_GUESSES):
            # an older generation's records keep only the saved guesses' keys (the corpus's
            # olderForm), which the migration's added records never reach: the entry checks
            # nothing there, as a names entry where names aren't compared (skeptic, ops#1374)
            c.used.add(f"{name}.guesses")
        if not guessesChecked and e.get("guesses", []) != a.get("guesses", []):
            c.differ(f"{name}.guesses", e.get("guesses", []), a.get("guesses", []))
        if stage != "open" and e.get("dof") != a.get("dof"):
            c.differ(f"{name}.dof", e.get("dof"), a.get("dof"))
    if allDeltas:
        for where in c.stale():
            c.lines.append(f"{where}: a delta entry that nothing compared")
    return c.lines, c.drift.asDict()


# FreeCAD-CH (ops#1367 gen9, notes/compat-refusal-before-state.md): a refusal turned into a result.
# A delta entry "<Object>.built": {"built": {field: value}} holds the object's result fields as the
# changing build records them; it applies only to a recorded refusal (Invalid, no shape), so the one
# change it can record is R3's failure -> solid. Everything else of the object is compared with the
# saved record as usual, with one exception (ops#1367, train B1's PR 677): a list property the
# refusal left empty and the result fills (a Pipe's SpineEnds) is part of the result, so the entry
# holds it too, under "props" ({prop: [type, value]}); no other entry may cover it. Only the lists
# named here, by object type, are a result's: any other property is an input, and a change to it
# needs its own entry (skeptic, s2314).
BUILT_FIELDS = ("invalid", "touched", "shape", "names")
BUILT_LIST_PROPS = {
    "PartDesign::AdditivePipe": ("SpineEnds", "SpineEndsOf"),
    "PartDesign::SubtractivePipe": ("SpineEnds", "SpineEndsOf"),
}


def _isEmptyList(value):
    return isinstance(value, list) and not value


def builtProps(expected, actual):
    """{prop: [type, value]}: the result lists (`BUILT_LIST_PROPS`) of a refusal's saved record
    (`expected`) that hold an empty list there and a non-empty list of the same type in `actual`."""
    eprops, aprops = expected.get("props", {}), actual.get("props", {})
    allowed = BUILT_LIST_PROPS.get(expected.get("type"), ())
    out = {}
    for prop in sorted(set(eprops) & set(aprops) & set(allowed)):
        e, a = eprops[prop], aprops[prop]
        if e[0] == a[0] and _isEmptyList(e[1]) and isinstance(a[1], list) and a[1]:
            out[prop] = a
    return out


def _builtPropsProblem(entry, props):
    """Why a `built` entry's "props" can't apply to a refusal's saved record `entry`, or None."""
    if not isinstance(props, dict):
        return "its props are no {property: [type, value]}"
    eprops = entry.get("props", {})
    allowed = BUILT_LIST_PROPS.get(entry.get("type"), ())
    for prop in sorted(props):
        new = props[prop]
        if prop not in allowed:
            return f"its {prop} is no result list of a {entry.get('type')} (BUILT_LIST_PROPS)"
        if not (isinstance(new, list) and len(new) == 2 and isinstance(new[1], list) and new[1]):
            return f"its {prop} is no [type, non-empty list]"
        if prop not in eprops:
            return f"its {prop} isn't a saved property"
        if eprops[prop][0] != new[0] or not _isEmptyList(eprops[prop][1]):
            return (f"its {prop} isn't a list property the refusal left empty; "
                    "only those are part of a refusal's result")
    return None


def _coveredBy(where, name, props):
    """Whether a record path `where` lies in one of object `name`'s properties `props`."""
    for prop in props:
        base = f"{name}.{prop}"
        if where == base or where.startswith(base + "[") or where.startswith(base + " "):
            return True
    return False


def isRefusal(entry):
    """Whether an object's record is a refusal: Invalid, with a shape property that holds no
    shape (an object with no shape property records no "shape" at all)."""
    return entry.get("invalid") is True and "shape" in entry and entry["shape"] is None


def _onRefusalResult(where, refused):
    """Whether a record path `where` is a result field (validity, shape, names) of an object in
    `refused`."""
    name, _, rest = where.partition(".")
    return name in refused and rest.split(".")[0].split(" ")[0] in ("invalid", "touched", "shape", "names")


def isSolidResult(entry):
    """Whether an object's record (or a `built` entry's fields) is a result R3 lets a refusal
    become: valid, a shape holding one solid (counts[0], `_shapeEntry`). That every face and edge is
    the solid's, and its BRep's validity, are the gate's to check on the live object
    (TestCompatCorpus.invalidShapes)."""
    shape = entry.get("shape")
    return (
        entry.get("invalid") is False
        and isinstance(shape, dict)
        and shape.get("type") in ("Solid", "CompSolid", "Compound")
        and (shape.get("counts") or [0])[0] == 1
    )


def builtEntry(actual, expected=None):
    """The `built` delta entry of an object's actual record; with the saved record `expected` (a
    refusal), also the list properties the refusal left empty and the result fills (`builtProps`)."""
    built = {k: actual[k] for k in BUILT_FIELDS if k in actual}
    props = builtProps(expected, actual) if expected is not None else {}
    if props:
        built["props"] = props
    return {"built": built}


def builtObjects(deltas):
    """The names of the objects that `deltas` (one pass's, `deltasFor`) holds `built` entries for."""
    return {where[: -len(".built")] for where in (deltas or {}) if where.endswith(".built")}


def applyBuilt(entry, built):
    """The object's expected record with a `built` entry's fields in place of its own."""
    entry = dict(entry)
    for field in BUILT_FIELDS:
        entry.pop(field, None)
    entry.update({k: v for k, v in built["built"].items() if k in BUILT_FIELDS})
    props = built["built"].get("props")
    if props:
        entry["props"] = dict(entry.get("props", {}), **props)
    return entry


def _withBuilt(c, name, entry):
    """The expected record of object `name` with its `built` delta entry applied (none: as it is).
    An entry on a record that isn't a refusal is a difference and isn't applied."""
    where = f"{name}.built"
    built = c.deltas.get(where)
    if built is None:
        return entry
    c.used.add(where)
    if not isinstance(built.get("built"), dict):
        c.lines.append(f"{where}: not a built entry")
        return entry
    problem = builtProblem(entry, built)
    if problem:
        c.lines.append(f"{where}: {problem}")
        return entry
    props = built["built"].get("props") or {}
    for other in sorted(c.deltas):
        if other != where and _coveredBy(other, name, props):
            # the built entry is the only one on a refusal's result (review gen9a-r1 T1)
            c.used.add(other)
            c.lines.append(f"{other}: the property is part of {where}; no other entry may cover it")
    return applyBuilt(entry, built)


def builtProblem(entry, built):
    """Why a `built` entry can't apply to an object's saved record, or None."""
    if not isRefusal(entry):
        return "the saved record is no refusal (Invalid, with no shape); only a refusal may become a result"
    if not isSolidResult(built["built"]):
        return "the entry's result is no solid; a refusal may become only a solid (R3)"
    unknown = sorted(set(built["built"]) - set(BUILT_FIELDS) - {"props"})
    if unknown:
        return f"the entry holds {', '.join(unknown)}, which no built entry may"
    if "props" in built["built"]:
        return _builtPropsProblem(entry, built["built"]["props"])
    return None


def recordWithBuilt(record, deltas):
    """(record, problems): a whole record with the `built` entries of `deltas` applied where they
    apply, and a line for each entry that applies nowhere (the gate's platform-local form, which
    compares without the entries, reduces the expected record after this: TestCompatCorpus)."""
    if not deltas:
        return record, []
    objects, problems = {}, []
    for name, entry in record.get("objects", {}).items():
        built = deltas.get(f"{name}.built")
        if built is None:
            objects[name] = entry
            continue
        problem = builtProblem(entry, built) if isinstance(built.get("built"), dict) else "not a built entry"
        if problem:
            problems.append(f"{name}.built: {problem}")
        objects[name] = entry if problem else applyBuilt(entry, built)
    for name in sorted(builtObjects(deltas) - set(record.get("objects", {}))):
        problems.append(f"{name}.built: a delta entry that nothing compared")
    return dict(record, objects=objects), problems


def differences(expected, actual, stage, touched=False):
    """[(where, expected, actual)] of the leaves that differ, as `compare` finds them: what a
    delta file's entries are made from (`deltaEntries`). `touched`: an object's Touched state too,
    where the pass compares it."""
    c = _Comparison(TOLERANCE[stage])
    for name in sorted(set(expected.get("objects", {})) & set(actual.get("objects", {}))):
        e, a = expected["objects"][name], actual["objects"][name]
        if e.get("invalid") != a.get("invalid"):
            c.differ(f"{name}.invalid", e.get("invalid", ABSENT), a.get("invalid", ABSENT))
        if touched and e.get("touched") != a.get("touched"):
            c.differ(f"{name}.touched", e.get("touched", ABSENT), a.get("touched", ABSENT))
        for prop in sorted(set(e.get("props", {})) & set(a.get("props", {}))):
            c.value(f"{name}.{prop}", e["props"][prop][1], a["props"][prop][1])
        # FreeCAD-CH (ops#683): a reference's geometry too, as `compare` walks it (an angle mate
        # that turns its part moves the face it references)
        erefs, arefs = e.get("refs", {}), a.get("refs", {})
        for ref in sorted(set(erefs) & set(arefs)):
            er, ar = erefs[ref], arefs[ref]
            if er.get("target") != ar.get("target"):
                continue
            c.value(f"{name}.{ref} ({er.get('sub')} -> {ar.get('sub')})", er.get("key"), ar.get("key"))
        c.value(f"{name}.shape", e.get("shape"), a.get("shape"))
        c.value(f"{name}.geometry", e.get("geometry"), a.get("geometry"))
        # FreeCAD-CH (ops#1374): the guess records as one leaf, as `compare` holds them
        if e.get("guesses", []) != a.get("guesses", []):
            c.differ(f"{name}.guesses", e.get("guesses", []), a.get("guesses", []))
    return c.found


# An intended change's tolerance (relative, absolute floor in mm): far above both platforms'
# spread of an adaptive integration (about 1e-12), far below the changes a delta records (SC7's
# readouts: 1e-8 to 1e-3), so one delta holds on Windows and on macOS
DELTA_TOLERANCE = (1e-9, 1e-12)


def deltaEntries(expected, actual, stage, rel=DELTA_TOLERANCE[0], touched=True):
    """{where: entry} for every float leaf that differs, old from `expected`, new from `actual`,
    and an exact entry (`exactEntry`) for every count, flag or field present on one side only;
    and, as lines, every difference those entries don't cover: whatever `compare` (names, refs,
    guesses, objects, types included) still reports with the entries as the record's deltas. A
    delta can't hold those, and a caller that writes delta files must stop on them (ops#640:
    make_delta skipped a names change and the corpus failed after it)."""
    entries = {}
    # FreeCAD-CH (ops#1367 gen9): a recorded refusal the build turns into a result is one `built`
    # entry; the rest of the object is diffed against the saved record with the entry applied
    eobjs, aobjs = expected.get("objects", {}), actual.get("objects", {})
    for name in sorted(set(eobjs) & set(aobjs)):
        # only a solid: a refusal that became anything else stays a difference (in `others`)
        if isRefusal(eobjs[name]) and isSolidResult(aobjs[name]):
            entries[f"{name}.built"] = builtEntry(aobjs[name], eobjs[name])
    builtDiffed, _ = recordWithBuilt(expected, entries)
    # a refusal's result changes only through `built` (review gen9a-r1 T1): no float or exact entry
    # on its result fields, so a refusal that became anything but a solid stays in `others`
    refused = {n for n, o in builtDiffed.get("objects", {}).items() if isRefusal(o)}
    for where, e, a in differences(builtDiffed, actual, stage, touched=touched):
        if _onRefusalResult(where, refused):
            continue
        if isinstance(e, float) and isinstance(a, (int, float)) and not isinstance(a, bool):
            if PLACEMENT_FIELD.search(where):
                # FreeCAD-CH (ops#683, c768): a placement's base or quaternion component holds to
                # the absolute floor, so a 1e-9 slip in a unit quaternion is red
                entries[where] = {"old": e, "new": float(a), "rel": PLACEMENT_TOLERANCE[0],
                                  "abs": PLACEMENT_TOLERANCE[1]}
            else:
                entries[where] = {"old": e, "new": float(a), "rel": rel}
        elif exactRecordable(e, a) and not where.endswith(" (length)"):
            # FreeCAD-CH (ops#1223 E2, c882): a count, a flag, or a field that appeared or went
            # (a list's length is a comparison's, not a field: it stays red)
            entries[where] = exactEntry(e, a)
        elif shapeTypeRecordable(where, e, a):
            entries[where] = exactEntry(e, a)  # FreeCAD-CH (ops#1377)
        elif guessesRecordable(where, e, a):
            entries[where] = exactEntry(e, a)  # FreeCAD-CH (ops#1374)
    # names as the gate compares them: a pass that skipped them (a generation of another naming
    # revision) recorded none for the build
    names = _hasNames(expected) and _hasNames(actual)
    if names:
        # FreeCAD-CH (ops#1216): an object's elements that kept their names at another centre or
        # measure, each line paired with its partner by the name (`namesEntry`); FreeCAD-CH
        # (ops#1367, c909): a refine merge and the renames it carries downstream (`namesEntries`)
        refusedNames = set()
        held = namesEntries(expected, actual, entries, refusedNames)
        # FreeCAD-CH (ops#1377): the names lines that went and came, as the gate pairs them (after
        # an intended placement move), an exact entry per object, where the entries above don't hold
        # all of the object's changed lines; none when the lines match, and none for an object whose
        # merge or carried group failed its checks (ops#1367's refusals stay red)
        # An object whose carried groups traced to an upstream merge that is now held as gone/new
        # instead loses its reason too (the skeptic of the 688/692 merge): it is held verbatim as
        # well, until no entry changes (a chain of features on a refine).
        eobjsAll, aobjs = expected.get("objects", {}), actual.get("objects", {})
        changed = {}
        for name, e in sorted(eobjsAll.items()):
            a = aobjs.get(name)
            if a is None or e.get("names") is None or a.get("names") is None:
                continue
            moved = _namesMoved(e, a, name, entries)
            gone, new = unmatchedNameLines(moved, a["names"])
            if gone or new:
                changed[name] = (moved is not e["names"], gone, new)

        def carriedStale(name, entry):
            carried = (entry or {}).get("carried")
            if not carried:
                return False
            upstream = upstreamMerges(eobjsAll, name, held)
            if upstream is None:
                return True
            names = mergeNames(upstream)
            return any(carriedProblem(group, names) for group in carried)

        again = True
        while again:
            again = False
            for name, (placementMoved, gone, new) in sorted(changed.items()):
                key = f"{name}.names"
                entry = held.get(key)
                if isGoneNewEntry(entry) or name in refusedNames:
                    continue
                if namesEntryHolds(entry, gone, new) and not carriedStale(name, entry):
                    continue
                if placementMoved:
                    continue  # a placement move: no gone/new entry (`compare` keeps the lines red)
                held[key] = {"exact": True, "gone": gone, "new": new}
                again = True
        entries.update(held)
    # `touched` as the gate compares it: its open pass leaves it out for a generation of an older
    # naming revision, which the open migrates (ops#1265)
    others, _ = compare(
        expected, actual, stage, names=names, touched=touched, deltas=entries, allDeltas=False
    )
    return entries, others


# FreeCAD-CH (ops#683, c768): a placement property's fields in a record ("X.Placement.base[0]",
# "J.Placement2.rotation[3]", "J.Offset1.rotation[0]"): relative 1e-13 with an absolute floor of
# 1e-12 (mm, or a unit quaternion's component), far below a real change, above both platforms'
# spread (about 1e-13 on gen0)
PLACEMENT_FIELD = re.compile(r"\.(base|rotation)\[\d\]$")
PLACEMENT_TOLERANCE = (1e-13, 1e-12)


def _hasNames(rec):
    return any("names" in obj for obj in rec.get("objects", {}).values())


def _placementOf(entry):
    """The object's own Placement from its record, or None."""
    import FreeCAD as App

    value = entry.get("props", {}).get("Placement", [None, None])[1]
    if not isinstance(value, dict) or "base" not in value or "rotation" not in value:
        return None
    x, y, z, w = value["rotation"]
    return App.Placement(App.Vector(*value["base"]), App.Rotation(x, y, z, w))


_NAME_CENTRE = re.compile(r"^(\w+ c=\()(-?\d+\.\d+),(-?\d+\.\d+),(-?\d+\.\d+)(\).*)$", re.S)


def _namesMoved(expected, actual, name, deltas):
    """The expected record's names lines, their centres moved as the object's placement moved,
    when that placement change is an intended one (a delta entry on the object's Placement);
    otherwise the lines as they are. A body a mate moves keeps its element names, at new centres
    (ops#683, c768). The moved centres are printed as the record prints them; a line on the
    rounding edge matches within NAMES_CENTRE_ABS (`unmatchedNameLines`)."""
    lines = expected.get("names")
    if not lines or not deltas:
        return lines
    prefix = f"{name}.Placement."
    if not any(where.startswith(prefix) for where in deltas):
        return lines
    old, new = _placementOf(expected), _placementOf(actual)
    if old is None or new is None:
        return lines
    move = new.multiply(old.inverse())
    out = []
    for line in lines:
        m = _NAME_CENTRE.match(line)
        if not m:
            out.append(line)
            continue
        import FreeCAD as App

        p = move.multVec(App.Vector(float(m.group(2)), float(m.group(3)), float(m.group(4))))
        out.append(f"{m.group(1)}{_format(p.x)},{_format(p.y)},{_format(p.z)}{m.group(5)}")
    return sorted(out)


def loadDeltas(folder, model, forced=False):
    """{stem: {where: entry}} of `<folder>/<model>.delta.json`, or {} when there is none. The
    file (beta-compatibility 3.5): {"format": 1, "issue", "label", "approved", "why", "changes":
    {stem: {where: {"old", "new", "rel", "abs"}}}}, or an exact entry {where: {"exact": true,
    "old", "new"}} (`exactEntry`), or a names entry {"<object>.names": {"lines": [[old, new],
    ...]}} (`namesEntry`) or {"<object>.names": {"exact": true, "gone": [...], "new": [...]}}
    (ops#1377, `isGoneNewEntry`); an entry may hold in some passes only ("passes", or a key
    "<where> @<pass>": `deltasFor`).

    `forced` (FreeCAD-CH ops#1374, the corpus rehearsal): the entries of the file's
    "forcedMigration" section instead, when it has one: {"why", "changes"}, the results of the
    forced naming migration (FREECAD_TEST_NAMING_REVISION_OFFSET), never the normal path's. They
    replace "changes" whole: the rehearsal compares with them alone."""
    path = os.path.join(folder, model + ".delta.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    for key in ("format", "issue", "label", "approved", "why", "changes"):
        if key not in data:
            raise ValueError(f"{path}: no {key!r}")
    if data["label"] not in ("compat-change", "compat-neutral"):
        raise ValueError(f"{path}: label {data['label']!r}")
    if forced and FORCED in data:
        for key in ("why", "changes"):
            if key not in data[FORCED]:
                raise ValueError(f"{path}: {FORCED} has no {key!r}")
        return data[FORCED]["changes"]
    return data["changes"]


# FreeCAD-CH (ops#1374): a delta file's section for the forced naming migration's results
FORCED = "forcedMigration"
def forcedCounts(folder, model):
    """{document: (moved, broken)}: the counts of the forced naming migration's console line
    (ElementSolverBatch) that the delta file's forcedMigration section pins, {} without one. The
    rehearsal requires them exactly (gate rule (a), c909 on ops#1374; the skeptic's fix: a
    reference's record holds no element name, so a move to another name at the same place shows
    only in the count, and an allowance above it would let such a move through)."""
    if not hasForced(folder, model):
        return {}
    path = os.path.join(folder, model + ".delta.json")
    with open(path, encoding="utf-8") as fh:
        counts = json.load(fh)[FORCED].get("counts")
    if not isinstance(counts, dict) or not counts:
        raise ValueError(f"{path}: {FORCED} pins no counts")
    out = {}
    for doc, c in counts.items():
        if not (isinstance(c, dict) and set(c) == {"moved", "broken"}
                and all(type(c[k]) is int and c[k] >= 0 for k in c)):
            raise ValueError(f"{path}: {FORCED} counts of {doc!r}: {c!r}")
        out[doc] = (c["moved"], c["broken"])
    return out


def hasForced(folder, model):
    """Whether `<folder>/<model>.delta.json` has a forcedMigration section."""
    path = os.path.join(folder, model + ".delta.json")
    if not os.path.isfile(path):
        return False
    with open(path, encoding="utf-8") as fh:
        return FORCED in json.load(fh)


# FreeCAD-CH (ops#1223 E2): a delta key "<where> @<pass>" is an entry for `where` in that one pass.
# FreeCAD-CH (ops#1216, c909): "<where> @rehearsal-<pass>" is one for the rehearsal's pass alone
PASS_KEY = re.compile(
    r"^(?P<where>.+) @(?P<rehearsal>rehearsal-)?(?P<pass>open|recompute|roundtrip)$", re.S
)


def hasRehearsalKeys(deltas):
    """Whether a stem's delta entries hold a rehearsal key ("<where> @rehearsal-<pass>")."""
    return any((m := PASS_KEY.fullmatch(key)) and m["rehearsal"] for key in deltas or {})


def deltasFor(deltas, passName, rehearsal=False):
    """The entries of `deltas` that hold in the gate's pass `passName`: an entry with "passes"
    holds only in those (a change in what a recompute builds leaves the saved shape that the open
    pass reads as it was: ops#640, a loft's planes); one without holds in every pass.

    A key "<where> @<pass>" holds only in that pass, as `where` (ops#1223 E2: the open pass reads
    the saved shape with one change, a recompute builds it with another, so one field has two new
    values). Two entries for one field in one pass are an error, not a choice.

    `rehearsal` (ops#1216, c909): the rehearsal's pass `passName` holds only the keys
    "<where> @rehearsal-<pass>", and those hold nowhere else. Its forced naming migration re-finds
    every reference at its saved place, so a change that moves a referenced element breaks the
    reference there (and only there: the gate's pass keeps it by its name). The gate's entries
    don't hold in it: make_delta writes the rehearsal's own from its report dumps.

    A stem whose entries hold no rehearsal key keeps its gate entries in the rehearsal (ops#1217,
    c909 A1): its change moves no referenced element, so the rehearsal sees the gate's change, as
    it did before rehearsal keys (train B2's rows, which were recorded that way)."""
    if not deltas:
        return deltas
    if rehearsal and not hasRehearsalKeys(deltas):
        rehearsal = False
    out = {}
    for key, entry in deltas.items():
        found = PASS_KEY.fullmatch(key)
        if found:
            if "passes" in entry:
                raise ValueError(f"delta {key!r}: a pass key and \"passes\" both")
            if found["pass"] != passName or bool(found["rehearsal"]) != rehearsal:
                continue
            where = found["where"]
        elif rehearsal:
            continue
        elif passName in entry.get("passes", (passName,)):
            where = key
        else:
            continue
        if passName == "open" and where.endswith(".built"):
            # FreeCAD-CH (ops#1367 gen9): the open reads the file, which holds the refusal
            continue
        if where in out:
            raise ValueError(f"delta {where!r}: two entries in the {passName} pass")
        out[where] = entry
    return out


def delta(base, other, stage="open"):
    """What `other` holds that `base` doesn't, within the stage's tolerance: {object: {field:
    value}}, a property field as {"props": {name: value}}, a gone object as None. With
    `applyDelta`, a record kept as a small overlay of another (a generation's reopened records
    over its saved ones)."""
    tolerance = TOLERANCE[stage]
    out = {}
    bobjs, oobjs = base.get("objects", {}), other.get("objects", {})
    for name in sorted(set(bobjs) - set(oobjs)):
        out[name] = None
    for name, o in sorted(oobjs.items()):
        b = bobjs.get(name)
        if b is None:
            out[name] = {"new": o}
            continue
        changed = {}
        for field in sorted(set(b) | set(o)):
            if field == "props":
                props = {}
                for prop in sorted(set(b["props"]) | set(o.get("props", {}))):
                    if prop not in o["props"]:
                        props[prop] = None
                        continue
                    c = _Comparison(tolerance)
                    c.value(prop, b["props"].get(prop), o["props"][prop])
                    if c.lines or prop not in b["props"]:
                        props[prop] = o["props"][prop]
                if props:
                    changed["props"] = props
                continue
            c = _Comparison(tolerance)
            c.value(field, b.get(field), o.get(field))
            if c.lines:
                changed[field] = o.get(field)
        if changed:
            out[name] = changed
    return out


def applyDelta(base, changes):
    """`base` with `delta`'s changes applied (a new record; `base` is left as it is)."""
    out = json.loads(json.dumps(base))
    objs = out.setdefault("objects", {})
    for name, changed in (changes or {}).items():
        if changed is None:
            objs.pop(name, None)
        elif "new" in changed:
            objs[name] = changed["new"]
        else:
            for field, value in changed.items():
                if field == "props":
                    props = objs[name].setdefault("props", {})
                    for prop, v in value.items():
                        if v is None:
                            props.pop(prop, None)
                        else:
                            props[prop] = v
                elif value is None:
                    objs[name].pop(field, None)
                else:
                    objs[name][field] = value
    return out


# A names line's `m=` field (the element's area or length) is a measure printed beside the name,
# not the area record: the float records and their deltas own areas, volumes and centres at their
# own tolerance. Names lines compare their `m=` within this relative tolerance, the rest of the
# line exactly (the coordinator's ruling c742, ops#640).
NAMES_MEASURE_REL = 1e-3
_MEASURE = re.compile(r"(.*? m=)(-?\d+(?:\.\d+)?)( : .*)", re.S)


def unmatchedNameLines(expected, actual, rel=NAMES_MEASURE_REL):
    """(gone, new): the lines of `expected` with no partner in `actual`, and the reverse, sorted.
    A partner is the same line except for its `m=` value, which may differ by `rel` relative;
    each line partners at most one (equal lines counted differently don't match)."""
    def groups(lines):
        out = {}
        for line in lines:
            m = _MEASURE.fullmatch(line)
            key = (m.group(1), m.group(3)) if m else (line, None)
            out.setdefault(key, []).append((float(m.group(2)) if m else 0.0, line))
        return out

    eg, ag = groups(expected), groups(actual)
    gone, new = [], []
    _pairOnRoundingEdge(eg, ag)
    for key in set(eg) | set(ag):
        es, acts = sorted(eg.get(key, [])), sorted(ag.get(key, []))
        for i in range(max(len(es), len(acts))):
            if i < len(es) and i < len(acts):
                e, a = es[i][0], acts[i][0]
                if abs(e - a) <= rel * max(abs(e), abs(a)):
                    continue
            if i < len(es):
                gone.append(es[i][1])
            if i < len(acts):
                new.append(acts[i][1])
    return sorted(gone), sorted(new)


# A moved centre is printed again from the 4-decimal centre it was recorded at: it may land one
# unit of the last decimal off the build's own print (ops#683)
NAMES_CENTRE_ABS = 2.5e-4


def _pairOnRoundingEdge(eg, ag):
    """Moves the lines of `ag` whose centre is within NAMES_CENTRE_ABS of an unpartnered line of
    `eg` (the same kind, the rest of the line equal) under that line's key, in place."""
    def split(key):
        m = _NAME_CENTRE.match(key[0] + "0" + key[1]) if key[1] is not None else None
        if not m:
            return None
        return m.group(1), m.group(5), tuple(float(m.group(i)) for i in (2, 3, 4))

    def count(groups, key):
        return len(groups.get(key, []))

    for ekey in list(eg):
        if count(eg, ekey) <= count(ag, ekey):
            continue
        es = split(ekey)
        if es is None:
            continue
        for akey in list(ag):
            if akey == ekey or count(ag, akey) <= count(eg, akey):
                continue
            a = split(akey)
            if a is None or a[0] != es[0] or a[1] != es[1]:
                continue
            if all(abs(x - y) <= NAMES_CENTRE_ABS for x, y in zip(a[2], es[2])):
                while ag.get(akey) and count(eg, ekey) > count(ag, ekey) and count(ag, akey) > count(eg, akey):
                    ag.setdefault(ekey, []).append(ag[akey].pop())
                if not ag[akey]:
                    del ag[akey]


# FreeCAD-CH (ops#1216, c909 under R3): an intended change of where named elements lie. A names
# entry {"lines": [[old, new], ...]} keyed "<object>.names" replaces each old line of the record
# with its new one before the names compare: the same element name at another centre or measure
# (a chamfer that cuts a little deeper keeps its faces' names). The name text of each pair is the
# same; a name that appears, goes or changes still can't be a delta.
def nameText(line):
    """A names line's name, the text after its " : " (None for a line without one)."""
    parts = line.split(" : ", 1) if isinstance(line, str) else []
    return parts[1] if len(parts) == 2 else None


def namesRecordable(pairs):
    """Whether a names entry's "lines" may hold: a non-empty list of distinct [old, new] pairs,
    two different lines with the same name text, each old and each new line once."""
    if not isinstance(pairs, list) or not pairs:
        return False
    olds, news = set(), set()
    for pair in pairs:
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair)):
            return False
        old, new = pair
        if old == new or nameText(old) is None or nameText(old) != nameText(new):
            return False
        if old in olds or new in news:
            return False
        olds.add(old)
        news.add(new)
    return True


# FreeCAD-CH (ops#1377 with ops#1216/ops#1367): an object's names entry is of one of two kinds. The
# pairs kind holds "lines", "merges" and "carried" groups, each with its geometric reason checked
# (`_namesDelta`); the gone/new kind {"exact": true, "gone": [...], "new": [...]} holds the lines
# that went and came verbatim (`Comparison.namesReplaced`). make_delta writes the pairs kind when it
# holds all of the object's changed lines, the gone/new kind otherwise (`deltaEntries`).
NAMES_GROUP_KEYS = ("lines", "merges", "carried")


def isGoneNewEntry(entry):
    """Whether a names entry is of the gone/new kind (ops#1377)."""
    return isinstance(entry, dict) and any(k in entry for k in ("exact", "gone", "new"))


def namesEntryHolds(entry, gone, new):
    """Whether a pairs-kind names entry (`namesEntries`) holds every line in `gone` and `new`."""
    if not entry:
        return False
    g, n = list(gone), list(new)
    olds = [p[0] for p in entry.get("lines", [])] + [x for k in ("merges", "carried") for grp in entry.get(k, []) for x in grp["old"]]
    news = [p[1] for p in entry.get("lines", [])] + [x for k in ("merges", "carried") for grp in entry.get(k, []) for x in grp["new"]]
    for line in olds:
        if line in g:
            g.remove(line)
    for line in news:
        if line in n:
            n.remove(line)
    return not g and not n


def namesEntry(gone, new):
    """The names entry that pairs the lines `gone` and `new` (`unmatchedNameLines`) by their name
    text, or None when they don't pair one to one (a name that appears, goes, changes or is on
    several lines of one side: no delta holds those)."""
    def byName(lines):
        out = {}
        for line in lines:
            out.setdefault(nameText(line), []).append(line)
        return out

    g, n = byName(gone), byName(new)
    if not g or set(g) != set(n) or None in g:
        return None
    if any(len(v) != 1 for v in g.values()) or any(len(v) != 1 for v in n.values()):
        return None
    pairs = [[g[text][0], n[text][0]] for text in sorted(g)]
    return {"lines": pairs} if namesRecordable(pairs) else None


def _namesDelta(c, name, lines, expected=None, actual=None, eobjs=None):
    """`lines` (the expected record's names) with the object's names entry applied: each pair's
    old line, which the record must hold exactly, replaced by its new one; each merge or carried
    group's old lines replaced by its new lines (ops#1367, `mergeProblem`, `carriedProblem`). A
    wrong or stale entry is a difference, and the record's lines are compared as they are.
    `expected`/`actual` are the object's records and `eobjs` the expected record's objects: what
    a merge or carried group's object checks need (`namesGroupsProblem`)."""
    where = f"{name}.names"
    entry = c.deltas.get(where)
    if entry is None:
        return lines
    c.used.add(where)
    # "passes" is the pass scope `deltasFor` already applied (make_delta writes it on names entries)
    if not isinstance(entry, dict) or set(entry) - {"lines", "merges", "carried", "passes"} or not any(
        entry.get(k) for k in ("lines", "merges", "carried")
    ):
        c.lines.append(f"{where} (a delta can't hold this change): {_short(entry)}")
        return lines
    pairs = entry.get("lines")
    if pairs is not None and not namesRecordable(pairs):
        c.lines.append(f"{where} (a delta can't hold this change): {_short(pairs)}")
        return lines
    if entry.get("merges") or entry.get("carried"):
        problem = namesGroupsProblem(name, entry, expected, actual, c.deltas, eobjs)
        if problem:
            c.lines.append(f"{where} (a delta can't hold this change): {problem}")
            return lines
    out = list(lines or [])
    for group in list(entry.get("merges") or []) + list(entry.get("carried") or []):
        for old in group["old"]:
            if old not in out:
                c.lines.append(f"{where} (the delta's old line): not in the record: {old}")
                return lines
            out.remove(old)
        out.extend(group["new"])
    for old, new in pairs or []:
        if old not in out:
            c.lines.append(f"{where} (the delta's old line): not in the record: {old}")
            return lines
        out.remove(old)
        out.append(new)
    return sorted(out)


# FreeCAD-CH (ops#1367, c909; notes/merge-names-entry-1367.md): a refine merge joins faces of one
# region into one face, and the features built on it carry the merged face's history in their own
# names. A names entry may hold both, each group listed verbatim with the geometric reason checked
# from its own lines and the object's record: "merges" [{"old": [...], "new": [...]}] (several
# faces, and the edges and vertexes between them, become one face of the same area and centre)
# and "carried" (one element, its geometry unchanged, whose changed names refer to an upstream
# merge). Anything else still stops make_delta.
MERGE_AREA_REL = 1e-6  # the merged area and centre against the pieces', relative
MERGE_PRINT = 5e-5  # half a unit of a names line's fourth decimal
MERGE_MIN_FACE = 1e-3  # a piece's smallest area
MERGE_SAME_SOLID_REL = 1e-7  # the object's area and volume across a merge, relative: a merged face's
# own integration drift (RefineEllipticWall's area 2.5e-8, RefineSphereLune's volume 2.4e-8; c909 12-07,
# ops#1217); a real change of the region past it is refused (ops#1367). The print check (MERGE_PRINT)
# bounds each face on its own
MERGE_MAX_CANDIDATES = 12  # vanished faces a merge's subset search takes
_NAMES_LINE = re.compile(
    r"^(Face|Edge|Vertex) c=\((-?\d+\.\d+),(-?\d+\.\d+),(-?\d+\.\d+)\) m=(-?\d+\.\d+) : (.+)$", re.S
)


def _parsedLine(line):
    """(kind, centre, measure, name) of a names line, or None."""
    m = _NAMES_LINE.match(line) if isinstance(line, str) else None
    if not m:
        return None
    centre = (float(m.group(2)), float(m.group(3)), float(m.group(4)))
    return m.group(1), centre, float(m.group(5)), m.group(6)


def _elementKey(line):
    """A names line's element: its text before " : " (kind, centre and measure as printed)."""
    return line.split(" : ", 1)[0]


def _byElement(lines):
    out = {}
    for line in lines or []:
        out.setdefault(_elementKey(line), []).append(line)
    return out


def _groupLines(group):
    """(old, new) of a group, or None when it isn't {"old": [str...], "new": [str...]}, both
    non-empty, each line once on its side."""
    if not isinstance(group, dict) or set(group) != {"old", "new"}:
        return None
    old, new = group["old"], group["new"]
    if not (isinstance(old, list) and isinstance(new, list) and old and new):
        return None
    if not all(isinstance(s, str) for s in old + new):
        return None
    if len(set(old)) != len(old) or len(set(new)) != len(new):
        return None
    return old, new


def _regionProblem(faces, newCentre, newArea):
    """Why faces {key: (centre, area)} aren't the region of one face (`mergeProblem` 3, 4, 7)."""
    k = len(faces)
    if k < 2:
        return "fewer than two old faces"
    if any(m < MERGE_MIN_FACE for _, m in faces.values()) or newArea < 0.5 * (k + 1):
        return "a face too small for the names lines' four decimals"
    total = sum(m for _, m in faces.values())
    if abs(total - newArea) > MERGE_AREA_REL * newArea + (k + 1) * MERGE_PRINT:
        return f"the old faces' areas add up to {_format(total)}, the new face's is {_format(newArea)}"
    spread = max(math.dist(c, newCentre) for c, _ in faces.values())
    for i in range(3):
        mean = sum(m * c[i] for c, m in faces.values()) / total
        tol = MERGE_AREA_REL * max(1.0, abs(newCentre[i])) + 2 * MERGE_PRINT + k * MERGE_PRINT * spread / newArea
        if abs(mean - newCentre[i]) > tol:
            return f"the new face's centre is off the old faces' area-weighted mean ({_format(mean)}, axis {i})"
    return None


def mergeProblem(group):
    """Why a merge group can't hold, from its own lines (notes/merge-names-entry-1367.md,
    conditions 1-7), or None: one new face whose area is the old faces' sum and whose centre is
    their area-weighted mean, every old face name kept on it, each extra name a shorter history
    (a "|"-section prefix) of an old one, and the edges and vertexes between the pieces in the
    Euler balance of joining them (E - V = k - 1)."""
    lines = _groupLines(group)
    if lines is None:
        return "not a merge group"
    old, new = lines
    po, pn = [_parsedLine(s) for s in old], [_parsedLine(s) for s in new]
    if None in po or None in pn:
        return "a line that isn't a names line"
    if len({_elementKey(s) for s in new}) != 1 or pn[0][0] != "Face":
        return "the new side isn't one face"
    if {_elementKey(s) for s in new} & {_elementKey(s) for s in old}:
        return "the new face is one of the old elements"
    faces, texts = {}, set()
    for line, (kind, centre, measure, text) in zip(old, po):
        if kind == "Face":
            faces[_elementKey(line)] = (centre, measure)
            texts.add(text)
    problem = _regionProblem(faces, pn[0][1], pn[0][2])
    if problem:
        return problem
    newTexts = {p[3] for p in pn}
    if texts - newTexts:
        return f"an old face's name isn't on the new face: {_short(sorted(texts - newTexts)[0])}"
    for text in sorted(newTexts - texts):
        if not any(o.startswith(text + "|") for o in texts):
            return f"a new name that is no shorter history of an old face's: {_short(text)}"
    edges = {_elementKey(s) for s, p in zip(old, po) if p[0] == "Edge"}
    vertexes = {_elementKey(s) for s, p in zip(old, po) if p[0] == "Vertex"}
    if len(edges) - len(vertexes) != len(faces) - 1:
        return f"{len(edges)} edges and {len(vertexes)} vertexes vanish joining {len(faces)} faces"
    return None


def _atDepth(text, depth):
    """A name as it reads nested `depth` levels inside another (one "^" more after each token)."""
    if depth == 0:
        return text
    return re.sub(r"([^;,|]+)", lambda m: m.group(1) + "^" * depth, text)


def mergeNames(merges):
    """(pieces, merged): the name texts of merge groups' old faces' lines (the pieces; the
    vanished edges' and vertexes' names aren't pieces) and of their new lines."""
    pieces, merged = set(), set()
    for group in merges or []:
        for side, out in (("old", pieces), ("new", merged)):
            for line in group[side]:
                parsed = _parsedLine(line)
                if parsed and parsed[0] == "Face":
                    out.add(parsed[3])
    return pieces, merged


CARRIED_MAX_DEPTH = 12


def _substituted(text, pieces, merged):
    """The texts made from `text` by replacing every whole-token occurrence of one piece's name,
    at one nesting depth, with one merged face's name at that depth."""
    out = set()
    for piece in pieces:
        for depth in range(CARRIED_MAX_DEPTH + 1):
            p = _atDepth(piece, depth)
            if p not in text:
                continue
            spans = [
                m.start()
                for m in re.finditer(re.escape(p), text)
                if (m.start() == 0 or text[m.start() - 1] in ";,|")
                and (m.end() == len(text) or text[m.end()] in ";,|")
            ]
            if not spans:
                continue
            for name in merged:
                if name == piece:
                    continue
                q = _atDepth(name, depth)
                parts, last = [], 0
                for start in spans:
                    parts += [text[last:start], q]
                    last = start + len(p)
                out.add("".join(parts) + text[last:])
    return out


def carriedProblem(group, names):
    """Why a carried group can't hold, or None (notes/merge-names-entry-1367.md, carried 1-4):
    one element on both sides, its lines changed, and each new line one old line's text with an
    upstream merge's piece name replaced, at its nesting depth, by a name of the merged face
    (`names` = `mergeNames`: (pieces, merged)), every old line making at least one new line."""
    lines = _groupLines(group)
    if lines is None:
        return "not a carried group"
    old, new = lines
    if set(old) & set(new):
        return "a line on both sides"
    parsed = [_parsedLine(s) for s in old + new]
    if None in parsed:
        return "a line that isn't a names line"
    if len({_elementKey(s) for s in old + new}) != 1:
        return "the lines aren't one element"
    pieces, merged = names if names else (set(), set())
    if not pieces or not merged:
        return "no upstream merge"
    made = {line: _substituted(_parsedLine(line)[3], pieces, merged) for line in old}
    newTexts = {_parsedLine(s)[3]: s for s in new}
    for line, texts in made.items():
        if not texts & set(newTexts):
            return f"an old line that no merge name replacement turns into a new one: {_short(line)}"
    allMade = set().union(*made.values())
    for text, line in newTexts.items():
        if text not in allMade:
            return f"a new line that isn't an old one with a merge name replaced: {_short(line)}"
    # a line that appears or goes is refused: each old line makes exactly one new line, one to one
    if len(old) != len(new) or not _perfectMatching(
        {i: {t for t in made[line] if t in newTexts} for i, line in enumerate(old)}
    ):
        return "the old and new lines don't pair one to one"
    return None


def _perfectMatching(options):
    """Whether every key of {key: set of targets} gets its own target (Kuhn's augmenting paths)."""
    owner = {}

    def place(key, seen):
        for target in options[key]:
            if target not in seen:
                seen.add(target)
                if target not in owner or place(owner[target], seen):
                    owner[target] = key
                    return True
        return False

    return all(place(key, set()) for key in options)


# The props whose links are an object's shape inputs (a Body's back links, Group and Origin aren't)
SHAPE_INPUTS = ("BaseFeature", "Base", "Tool", "Profile", "Sections", "Spine", "Shapes", "Tip")


def upstreamObjects(objects, name):
    """The objects whose shapes the record's object `name` is built from: its SHAPE_INPUTS
    links, transitively. None on a cycle (no order to carry a rename in)."""
    def links(value):
        if isinstance(value, dict):
            if isinstance(value.get("link"), str):
                yield value["link"]
            for v in value.values():
                yield from links(v)
        elif isinstance(value, list):
            for v in value:
                yield from links(v)

    seen, todo = set(), [name]
    while todo:
        props = objects.get(todo.pop(), {}).get("props", {})
        for prop in SHAPE_INPUTS:
            for target in links(props.get(prop, [None, None])[1] if isinstance(props.get(prop), list) else None):
                if target == name:
                    return None
                if target not in seen and target in objects:
                    seen.add(target)
                    todo.append(target)
    return seen


def upstreamMerges(objects, name, deltas):
    """The merge groups of the names entries of the objects upstream of `name` in `deltas`, or
    None when one of them doesn't hold as a merge group (`mergeProblem`: a hand-edited group is
    refused, never read)."""
    out = []
    for other in sorted(upstreamObjects(objects, name) or ()):
        entry = deltas.get(f"{other}.names")
        if not isinstance(entry, dict):
            continue
        merges = entry.get("merges") or []
        if not isinstance(merges, list) or any(mergeProblem(g) for g in merges):
            return None
        out += merges
    return out


def _distinctCounts(lines):
    """[faces, edges, vertexes]: the distinct elements of names lines."""
    keys = {_elementKey(s) for s in lines or []}
    return [sum(1 for k in keys if k.startswith(kind + " ")) for kind in ("Face", "Edge", "Vertex")]


def objectMergeProblem(name, merges, carried, expected, actual, deltas):
    """Why an object's merge and carried groups can't hold against its records, or None
    (notes/merge-names-entry-1367.md, conditions 8-11): its shape counts change by exactly what
    the merges remove and make, no two of its elements share a printed key, no delta entry
    covers its placement, and an area or volume entry stays within MERGE_SAME_SOLID_REL with no
    tolerance above the delta tolerance."""
    if expected is None or actual is None:
        return "the object's records are needed"
    ecounts = (expected.get("shape") or {}).get("counts")
    acounts = (actual.get("shape") or {}).get("counts")
    if not (isinstance(ecounts, list) and isinstance(acounts, list) and len(ecounts) == len(acounts) == 4):
        return "the object has no shape counts"
    change = [0, 0, 0, 0]
    for group in merges:
        old = {_elementKey(s) for s in group["old"]}
        change[1] += 1 - sum(1 for k in old if k.startswith("Face "))
        change[2] -= sum(1 for k in old if k.startswith("Edge "))
        change[3] -= sum(1 for k in old if k.startswith("Vertex "))
    if [a - e for e, a in zip(ecounts, acounts)] != change:
        return f"the shape counts go {ecounts} -> {acounts}, the groups explain {change}"
    for side, lines, counts in (("record", expected.get("names"), ecounts), ("build", actual.get("names"), acounts)):
        if _distinctCounts(lines) != list(counts[1:]):
            return f"two of the {side}'s elements share a names line's key"
    for where, entry in deltas.items():
        if where.startswith(f"{name}.Placement."):
            return f"a delta entry on {where} beside a merge or carried rename"
        if where in (f"{name}.shape.area", f"{name}.shape.volume"):
            # the same solid (condition 10): the readout's own drift, never a real change
            o, n = (entry.get("old"), entry.get("new")) if isinstance(entry, dict) else (None, None)
            if not isinstance(o, (int, float)) or not isinstance(n, (int, float)):
                return f"a delta entry on {where} that isn't a float"
            if abs(n - o) > MERGE_SAME_SOLID_REL * abs(o):
                return f"a delta entry on {where} beyond {MERGE_SAME_SOLID_REL} beside a merge or carried rename"
            # the entry's own tolerance can't widen it either (it applies to the build's value)
            rel, floor = entry.get("rel", DELTA_TOLERANCE[0]), entry.get("abs", DELTA_TOLERANCE[1])
            if not isinstance(rel, (int, float)) or not isinstance(floor, (int, float)) or (
                rel > DELTA_TOLERANCE[0] or floor > DELTA_TOLERANCE[1]
            ):
                return f"a delta entry on {where} whose tolerance is wider than {DELTA_TOLERANCE[0]} beside a merge or carried rename"
    return None


def sameSolidProblem(expected, actual):
    """Why an object's area or volume moved across a merge beyond MERGE_SAME_SOLID_REL, or None."""
    es, a = expected.get("shape") or {}, actual.get("shape") or {}
    for field in ("area", "volume"):
        x, y = es.get(field), a.get(field)
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return f"the object has no shape {field}"
        if abs(x - y) > MERGE_SAME_SOLID_REL * max(abs(x), abs(y)):
            return f"the object's {field} goes {x!r} -> {y!r}"
    return None


def namesGroupsProblem(name, entry, expected, actual, deltas, eobjs):
    """Why a names entry's merge and carried groups can't hold at the gate, or None: each group
    as `mergeProblem` and `carriedProblem` say, no line in two groups or in a group and a pair,
    and the object's checks (`objectMergeProblem`)."""
    merges, carried = entry.get("merges") or [], entry.get("carried") or []
    if not isinstance(merges, list) or not isinstance(carried, list):
        return "merges and carried are lists of groups"
    for group in merges:
        problem = mergeProblem(group)
        if problem:
            return f"merge: {problem}"
    upstream = upstreamMerges(eobjs or {}, name, deltas) if carried else []
    if upstream is None:
        return "carried: an upstream merge group that doesn't hold"
    names = mergeNames(upstream)
    for group in carried:
        problem = carriedProblem(group, names)
        if problem:
            return f"carried: {problem}"
    olds, news = [], []
    for group in merges + carried:
        olds += group["old"]
        news += group["new"]
    for old, new in entry.get("lines") or []:
        olds.append(old)
        news.append(new)
    if len(set(olds)) != len(olds) or len(set(news)) != len(news):
        return "a line in two groups, or in a group and a pair"
    return objectMergeProblem(name, merges, carried, expected, actual, deltas)


def mergeGroups(elines, alines, gone, new):
    """The merge groups that explain `gone` and `new` (`unmatchedNameLines` of an object's record
    and build lines), each found as the one subset of the vanished faces that `_regionProblem`
    passes for a face that appeared; [] when there is none, or no unique one (no choice), or a
    group fails `mergeProblem`."""
    eall, aall, gk, nk = _byElement(elines), _byElement(alines), _byElement(gone), _byElement(new)
    whollyGone = sorted(k for k in gk if len(gk[k]) == len(eall.get(k, [])) and k not in aall)
    whollyNew = sorted(k for k in nk if len(nk[k]) == len(aall.get(k, [])) and k not in eall)
    goneFaces = [k for k in whollyGone if k.startswith("Face ")]
    newFaces = [k for k in whollyNew if k.startswith("Face ")]
    if not newFaces or len(goneFaces) < 2 or len(goneFaces) > MERGE_MAX_CANDIDATES:
        return []
    region = {}
    for key in goneFaces:
        parsed = _parsedLine(eall[key][0])
        if parsed is None:
            return []
        region[key] = (parsed[1], parsed[2])
    groups, claimed = [], set()
    for key in newFaces:
        parsed = _parsedLine(aall[key][0])
        if parsed is None:
            return []
        hits = [
            subset
            for r in range(2, len(goneFaces) + 1)
            for subset in itertools.combinations(goneFaces, r)
            if _regionProblem({k: region[k] for k in subset}, parsed[1], parsed[2]) is None
        ]
        if len(hits) != 1:
            # none, or a choice: no group (the lines stay for the compare to report)
            return []
        if claimed & set(hits[0]):
            return []
        claimed |= set(hits[0])
        groups.append({"old": [s for k in hits[0] for s in eall[k]], "new": list(aall[key])})
    rest = [k for k in whollyGone if not k.startswith("Face ")]
    if rest:
        if len(groups) != 1:
            return []
        groups[0]["old"] += [s for k in rest for s in eall[k]]
    groups = [{"old": sorted(g["old"]), "new": sorted(g["new"])} for g in groups]
    if any(mergeProblem(g) for g in groups):
        return []
    return sorted(groups, key=lambda g: g["new"])


def carriedGroups(elines, alines, gone, new, names):
    """The carried groups among `gone` and `new`: one per element on both sides whose lines
    changed and pass `carriedProblem` against the upstream merges' names `names`."""
    eall, aall, gk, nk = _byElement(elines), _byElement(alines), _byElement(gone), _byElement(new)
    groups = []
    for key in sorted(set(gk) & set(nk)):
        if key in eall and key in aall:
            group = {"old": sorted(gk[key]), "new": sorted(nk[key])}
            if carriedProblem(group, names) is None:
                groups.append(group)
    return groups


def _without(lines, groups):
    out = list(lines)
    for group in groups:
        for side in ("old", "new"):
            for s in group[side]:
                if s in out:
                    out.remove(s)
    return out


def namesEntries(expected, actual, entries, refused=None):
    """{"<object>.names": entry} for every object whose names changed in a way a names entry
    holds: merges (`mergeGroups`), carried renames (`carriedGroups`, upstream merges first) and
    pairs (`namesEntry`). A merge or carried group is written only when the object's checks pass
    (`objectMergeProblem`, `sameSolidProblem`); what no entry holds is left for the compare to
    report. `refused`, a set, gets the objects whose merge or carried group was found and failed
    its checks (ops#1377: no gone/new entry may stand in for a refused one)."""
    eobjs, aobjs = expected.get("objects", {}), actual.get("objects", {})
    found, lines = {}, {}
    refused = set() if refused is None else refused
    for name in sorted(set(eobjs) & set(aobjs)):
        elines, alines = _namesMoved(eobjs[name], aobjs[name], name, entries), aobjs[name].get("names")
        if elines and alines:
            lines[name] = (elines, alines, *unmatchedNameLines(elines, alines))

    def checked(name, merges, carried):
        e, a = eobjs[name], aobjs[name]
        if not merges and not carried:
            return True
        if objectMergeProblem(name, merges, carried, e, a, entries):
            return False
        return sameSolidProblem(e, a) is None

    merges = {}
    for name, (elines, alines, gone, new) in lines.items():
        groups = mergeGroups(elines, alines, gone, new)
        if groups and checked(name, groups, []):
            merges[name] = groups
        elif groups:
            refused.add(name)
    held = {f"{n}.names": {"merges": g} for n, g in merges.items()}
    for name, (elines, alines, gone, new) in lines.items():
        own = merges.get(name, [])
        g, n = _without(gone, own), _without(new, own)
        names = mergeNames(upstreamMerges(eobjs, name, held) or [])
        carried = carriedGroups(elines, alines, g, n, names) if names else []
        if carried and not checked(name, own, carried):
            refused.add(name)
            carried = []
        g, n = _without(g, carried), _without(n, carried)
        entry = {}
        pairs = namesEntry(g, n)
        if pairs is not None:
            entry["lines"] = pairs["lines"]
        if own:
            entry["merges"] = own
        if carried:
            entry["carried"] = carried
        if entry:
            found[f"{name}.names"] = entry
    return found


def _compareNames(c, name, expected, actual, limit=8):
    if expected == actual:
        return
    if expected is None or actual is None:
        c.differ(f"{name}.names", expected is not None, actual is not None)
        return
    gone, new = unmatchedNameLines(expected, actual)
    if not gone and not new:
        return
    lines = [f"{name}.names: {len(gone)} lines gone, {len(new)} new"]
    lines += ["  - " + line for line in gone[:limit]]
    lines += ["  + " + line for line in new[:limit]]
    c.lines.append("\n".join(lines))


def dump(rec, path, compact=False):
    """Writes a record as JSON with LF line ends (the generations' hashes are of the bytes).
    `compact` leaves out the indentation and spaces: a generation's records, a third smaller."""
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        if compact:
            json.dump(rec, fh, sort_keys=True, separators=(",", ":"))
        else:
            json.dump(rec, fh, indent=1, sort_keys=True)
        fh.write("\n")


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _main(argv):
    if len(argv) < 4 or argv[1] != "diff":
        print(
            "usage: CompatRecord.py diff <expected.json> <actual.json> [open|recompute|rehearsal]"
        )
        return 2
    stage = argv[4] if len(argv) > 4 else "recompute"
    expected, actual = load(argv[2]), load(argv[3])
    expected = expected.get("record", expected)
    actual = actual.get("record", actual)
    lines, drift = compare(expected, actual, stage)
    for line in lines:
        print(line)
    print(f"{len(lines)} differences; drift {json.dumps(drift)}")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
