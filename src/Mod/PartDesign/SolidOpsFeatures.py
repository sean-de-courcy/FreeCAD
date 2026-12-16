# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (lane solid-ops): Thicken, Scale and Offset surface as PartDesign Body features.
#
# Python proxies on PartDesign::FeatureAdditivePython (Thicken: Union / Subtraction / Common) and
# PartDesign::FeaturePython (Scale, Offset surface). Element names hold: Thicken and Offset
# surface go through TopoShape.makeOffsetShape (mapped names, op OFS); Scale re-maps the
# transformed shape's elements onto the source's names (TopoShape.mapShapes).
#
# New / Add / Remove: a Thicken is a New part when the Body has nothing before it, an Add
# (Union) or a Remove (Subtraction) otherwise; the command moves a New one into a new part with
# PartDesign.newPartFrom, as a native Pad's dialog does.

import math

import FreeCAD as App
import Part

TOL = 1e-6
SCALE_MIN, SCALE_MAX = 1e-5, 1e5  # Onshape's range


class SolidOpsError(Exception):
    """A loud failure: the feature goes Invalid with this text (Onshape shows an error)."""


# ---------------------------------------------------------------- helpers


def _container_placement(obj):
    """The global placement of the Body (or other group) that holds obj; identity if none."""
    group = obj.getParentGeoFeatureGroup() if hasattr(obj, "getParentGeoFeatureGroup") else None
    return group.getGlobalPlacement() if group is not None else App.Placement()


def _resolve_faces(obj):
    """The faces (Part.Face) and surfaces the Base links name, in the coordinates of obj's Body.

    Part.getShape puts a face in its own Body's frame; a face of another Body moves by the two Bodies'
    placements, so the result lies where the face is (Onshape has no Body placement: SO3)."""
    to_here = _container_placement(obj).inverse()
    faces = []
    for link, subs in obj.Base or []:
        if link is None:
            continue
        move = to_here.multiply(_container_placement(link))
        names = [s for s in subs if s]
        if not names:
            # A whole sheet or face body: take its faces
            shape = Part.getShape(link)
            if shape.isNull():
                continue
            found = shape.Faces
        else:
            found = []
            for sub in names:
                shape = Part.getShape(link, sub, needSubElement=True)
                if shape.isNull() or shape.ShapeType != "Face":
                    raise SolidOpsError(
                        "%s.%s is not a face" % (link.Label, sub)
                    )
                found.append(shape)
        if not move.isIdentity():
            for f in found:
                f.Placement = move.multiply(f.Placement)
        faces.extend(found)
    if not faces:
        raise SolidOpsError("Select a face or surface")
    return faces


def _components(faces):
    """Group faces that share an edge (connected pieces of surface)."""
    groups = []
    for f in faces:
        touching = [g for g in groups if any(_share_edge(f, h) for h in g)]
        merged = [f]
        for g in touching:
            merged.extend(g)
            groups.remove(g)
        groups.append(merged)
    return groups


def _share_edge(a, b):
    for ea in a.Edges:
        for eb in b.Edges:
            if ea.isSame(eb):
                return True
    return False


def _as_surface(group):
    if len(group) == 1:
        return group[0]
    shell = Part.Shell(group)
    return shell


def _check_offset(src, res, what):
    if res.isNull():
        raise SolidOpsError("%s failed: no result" % what)
    if not res.isValid():
        raise SolidOpsError("%s failed: the result is not valid (it folds over itself)" % what)
    if len(res.Faces) < len(src.Faces):
        raise SolidOpsError(
            "%s failed: %d of %d faces collapsed" % (what, len(src.Faces) - len(res.Faces), len(src.Faces))
        )


def _revolved_circle(face):
    """A face on a surface of revolution whose meridian is a circle (a bent tube's bend): its frame,
    or None. The face must be the whole (u, v) patch of its surface (u the revolution angle)."""
    surf = face.Surface
    kind = surf.__class__.__name__
    if kind == "Toroid":
        base, axis = surf.Center, surf.Axis
    elif kind == "SurfaceOfRevolution":
        base, axis = surf.Location, surf.Direction
    else:
        return None
    u0, u1, v0, v1 = face.ParameterRange
    if u1 - u0 <= TOL:
        return None
    try:
        merid = surf.uIso(u0)
        patch = surf.toShape(u0, u1, v0, v1)
    except Exception:
        return None
    circ = merid.Circle if isinstance(merid, Part.ArcOfCircle) else merid
    if not isinstance(circ, Part.Circle):
        return None
    if abs(patch.Area - face.Area) > 1e-6 * max(1.0, face.Area):
        return None  # trimmed inside its patch: not a plain bend
    axis = App.Vector(axis).normalize()
    centre = circ.Center
    foot = base + axis * (centre - base).dot(axis)
    out = centre - foot
    d = out.Length
    if d <= TOL or abs(circ.Axis.dot(out)) > 1e-7 * d or abs(circ.Axis.dot(axis)) > 1e-7:
        return None  # the meridian circle does not lie in a plane through the axis
    # the axis must turn u0's meridian toward u1's: a Reversed face's torus can be parametrised the other
    # way round (Axis -y for a sweep about +y), and the ring revolved about it would be mirrored (review r3)
    vs = max((v0 + (v1 - v0) * k / 8.0 for k in range(9)),
             key=lambda v: _axis_distance(surf.value(u0, v), base, axis))
    du = min(0.1, 0.5 * (u1 - u0))
    p0, p1 = surf.value(u0, vs) - foot, surf.value(u0 + du, vs)
    ahead = lambda s: (foot + App.Rotation(axis * s, math.degrees(du)).multVec(p0) - p1).Length
    if ahead(-1.0) < ahead(1.0):
        axis = -axis
    elif not ahead(1.0) <= 1e-6 * max(1.0, d + circ.Radius):
        return None  # u is not the revolution angle about this axis
    # sample the face where it is farthest from the axis: a horn torus has no normal at its apex
    um = 0.5 * (u0 + u1)
    vm = max((v0 + (v1 - v0) * k / 8.0 for k in range(1, 8)),
             key=lambda v: _axis_distance(face.valueAt(um, v), base, axis))
    p, n = face.valueAt(um, vm), face.normalAt(um, vm)
    radial = p - surf.uIso(um).Center
    return {
        "circle": circ, "u0": u0, "u1": u1, "v0": v0, "v1": v1, "full": v1 - v0 >= 2 * math.pi - 1e-9,
        "axis": axis, "foot": foot, "out": out.normalize(), "d": d, "r": circ.Radius,
        "outward": n.dot(radial) > 0,  # the face normal points away from the meridian circle's centre
        "mid": p,
    }


def _axis_distance(p, base, axis):
    q = p - base
    return (q - axis * q.dot(axis)).Length


def _bend_radii(info, t1, t2):
    """The thick ring's inner and outer radius about the meridian circle's centre."""
    t_out, t_in = (t1, t2) if info["outward"] else (t2, t1)
    return info["r"] - t_in, info["r"] + t_out


def _reaches_axis(info, t1, t2):
    return _bend_radii(info, t1, t2)[1] >= info["d"] - TOL


def _bend_solids(face, info, t1, t2, at_axis=True):
    """The bend thickened: the ring between the two radii in the meridian plane at u0, revolved
    through the face's angle. Where the ring crosses the axis, its two sides are revolved apart (each is
    a valid revolve; the whole ring would fold over itself): their union is the swept ring, filled up to
    the axis (Onshape TK1-TK4). With at_axis, a full ring's circles that reach the axis start where they
    cross or touch it, so the cut at the axis leaves no vertex inside an arc a side keeps and each skin
    is one face, as Onshape's (ops#1043)."""
    r_in, r_out = _bend_radii(info, t1, t2)
    if r_in < -TOL:
        raise SolidOpsError("Thicken failed: the thickness toward the bend's centre exceeds its radius")
    circ = info["circle"]

    def arc(radius):
        c = circ.copy()
        c.Radius = radius
        if not info["full"]:
            return Part.ArcOfCircle(c, info["v0"], info["v1"])  # the sheet's own parametrisation
        if at_axis and radius >= info["d"] - TOL:
            k = min(1.0, info["d"] / radius)
            c.XAxis = -info["out"] * k + info["axis"] * math.sqrt(1.0 - k * k)
        return c

    if info["full"]:
        ring = Part.Face(Part.Wire(arc(r_out).toShape()))
        if r_in > TOL:
            ring = ring.cut(Part.Face(Part.Wire(arc(r_in).toShape()))).Faces[0]
    else:
        outer = arc(r_out).toShape()
        if r_in > TOL:
            inner = arc(r_in).toShape()
            ends = [Part.LineSegment(inner.Vertexes[0].Point, outer.Vertexes[0].Point).toShape(),
                    Part.LineSegment(inner.Vertexes[-1].Point, outer.Vertexes[-1].Point).toShape()]
            ring = Part.Face(Part.Wire(Part.__sortEdges__([outer, inner] + ends)))
        else:
            c = circ.Center
            ends = [Part.LineSegment(c, outer.Vertexes[0].Point).toShape(),
                    Part.LineSegment(c, outer.Vertexes[-1].Point).toShape()]
            ring = Part.Face(Part.Wire(Part.__sortEdges__([outer] + ends)))
    regions = [ring]
    if r_out > info["d"] - TOL:
        # split at the axis: a rectangle in the meridian plane on each side of it
        size = 2.0 * (info["d"] + r_out) + 1.0
        a, foot = info["axis"], info["foot"]
        regions = []
        for e in (info["out"], -info["out"]):
            pts = [foot - a * size, foot + a * size, foot + a * size + e * size, foot - a * size + e * size]
            part = ring.common(Part.Face(Part.makePolygon(pts + [pts[0]])))
            regions.extend(f for f in part.Faces if f.Area > TOL)
        if not regions:
            raise SolidOpsError("Thicken failed: the bend could not be thickened")
    angle = math.degrees(info["u1"] - info["u0"])
    half = App.Rotation(info["axis"], 0.5 * angle)
    solids, probes = [], []
    for region in regions:
        solid = region.revolve(info["foot"], info["axis"], angle)
        # each region lies on one side of the axis, so its sweep's volume is exact (Pappus): OCC's revolve
        # of a region touching an oblique axis gave a valid wrong solid (654.0505 for 461.4811, review r4)
        exact = math.radians(angle) * region.Area * _axis_distance(region.CenterOfMass, info["foot"], info["axis"])
        if not solid.isValid() or solid.Volume <= TOL or abs(solid.Volume - exact) > 1e-6 * max(1.0, exact):
            raise SolidOpsError("Thicken failed: the bend could not be thickened")
        solids.append(solid)
        # points inside the piece: the region's inner points, turned through half the angle
        probes.extend(info["foot"] + half.multVec(q - info["foot"]) for q in _inner_points(region))
    # every face the bend stands for (two where _joined_bends joined them) lies in a piece
    for mid in info.get("mids", [info["mid"]]):
        if not any(s.isInside(mid, 1e-5, True) for s in solids):
            raise SolidOpsError("Thicken failed: the bend could not be thickened")
    return solids, probes


def _joined_range(fa, a, fb, b):
    """The v range, in a's meridian circle's parameter, of the bend faces fa and fb joined, or None: they
    must lie on one surface of revolution (the same axis, meridian circle and angle), face the same way,
    share an edge, and b's arc must continue a's at one end. Each info's v comes from its own surface,
    so b's arc is placed on a's circle by its points, not by its numbers."""
    tol = 1e-7 * max(1.0, a["d"] + a["r"])
    if ((a["foot"] - b["foot"]).Length > tol or a["axis"].dot(b["axis"]) < 1.0 - 1e-9
            or abs(a["d"] - b["d"]) > tol or abs(a["r"] - b["r"]) > tol or a["outward"] != b["outward"]
            or abs((a["u1"] - a["u0"]) - (b["u1"] - b["u0"])) > 1e-9):
        return None
    ca, cb = a["circle"], b["circle"]
    if (ca.Center - cb.Center).Length > tol:
        return None  # the u0 meridians differ
    try:
        ea = fa.Surface.uIso(a["u1"])
        eb = fb.Surface.uIso(b["u1"])
        if (ea.Center - eb.Center).Length > tol:
            return None  # the u1 meridians differ
    except Exception:
        return None
    if not any(x.isSame(y) for x in fa.Edges for y in fb.Edges):
        return None
    span_a, span_b = a["v1"] - a["v0"], b["v1"] - b["v0"]
    if span_a + span_b > 2 * math.pi + 1e-9:
        return None
    turned = cb.Axis.dot(ca.Axis) < 0  # b's circle runs the other way round
    start = ca.parameter(cb.value(b["v1"] if turned else b["v0"]))
    near = lambda x, y: abs(math.remainder(x - y, 2 * math.pi)) <= 1e-7
    if near(start, a["v1"]):
        return a["v0"], a["v1"] + span_b
    if near(start + span_b, a["v0"]):
        return a["v0"] - span_b, a["v1"]
    return None


def _joined_bends(group, infos, t1, t2):
    """The group's bend faces that reach their axis and continue each other on one surface of revolution,
    joined into one bend (ops#1043): a horn bend revolved from a circle that does not start where it
    touches its axis comes as two faces in the sheet, and one ring thickened from both makes one skin
    face, as Onshape's TORUS (TK1). (faces, infos)."""
    faces, out = list(group), list(infos)
    joined = True
    while joined:
        joined = False
        for i in range(len(faces)):
            a = out[i]
            if a is None or not _reaches_axis(a, t1, t2):
                continue
            for j in range(len(faces)):
                b = out[j]
                if j == i or b is None:
                    continue
                span = _joined_range(faces[i], a, faces[j], b)
                if span is None:
                    continue
                merged = dict(a)
                merged["v0"], merged["v1"] = span
                merged["full"] = span[1] - span[0] >= 2 * math.pi - 1e-9
                merged["mids"] = a.get("mids", [a["mid"]]) + b.get("mids", [b["mid"]])
                out[i] = merged
                del faces[j], out[j]
                joined = True
                break
            if joined:
                break
    return faces, out


def _inner_points(face, offset=0.0):
    """Points of the face's interior on a 3 x 3 parameter grid, moved by offset along its normal."""
    u0, u1, v0, v1 = face.ParameterRange
    pts = []
    for a in (0.25, 0.5, 0.75):
        for b in (0.25, 0.5, 0.75):
            u, v = u0 + a * (u1 - u0), v0 + b * (v1 - v0)
            if not face.isPartOfDomain(u, v):
                continue
            try:
                pts.append(face.valueAt(u, v) + face.normalAt(u, v) * offset)
            except Exception:
                continue  # no normal there (a horn's apex)
    return pts


def _tangent_joins(group):
    """True when every edge two faces of the group share is smooth (the normals agree along it)."""
    for i, a in enumerate(group):
        for b in group[i + 1:]:
            for ea in a.Edges:
                if not any(ea.isSame(eb) for eb in b.Edges):
                    continue
                p0, p1 = ea.ParameterRange
                for k in (0.1, 0.5, 0.9):
                    p = ea.valueAt(p0 + k * (p1 - p0))
                    na = a.normalAt(*a.Surface.parameter(p))
                    nb = b.normalAt(*b.Surface.parameter(p))
                    if na.dot(nb) < 1.0 - 1e-6:
                        return False
    return True


def _cylinder_piece_volume(face, t1, t2):
    """The exact volume of a cylinder face thickened t1 along its normal and t2 against it: the layer at
    signed distance s from the face (s > 0 away from the axis) has the face's area times (R + s) / R."""
    surf = face.Surface
    u0, u1, v0, v1 = face.ParameterRange
    um, vm = 0.5 * (u0 + u1), 0.5 * (v0 + v1)
    out = 1.0 if face.normalAt(um, vm).dot(face.valueAt(um, vm) - _axis_foot(face.valueAt(um, vm), surf)) > 0 else -1.0
    lo, hi = (-t2, t1) if out > 0 else (-t1, t2)  # the piece's signed radial extent
    return face.Area * ((hi - lo) + (hi * hi - lo * lo) / (2.0 * surf.Radius)), out


def _axis_foot(p, surf):
    a = App.Vector(surf.Axis).normalize()
    return surf.Center + a * (p - surf.Center).dot(a)


def _radial_scale(surf, k):
    """The affine map that scales distances from the cylinder's axis by k and keeps the axial
    coordinate: it takes the cylinder of radius R to the coaxial one of radius k R."""
    a = App.Vector(surf.Axis).normalize()
    av = (a.x, a.y, a.z)
    p = [[k * (i == j) + (1.0 - k) * av[i] * av[j] for j in range(3)] for i in range(3)]
    c = surf.Center
    cv = (c.x, c.y, c.z)
    m = App.Matrix()
    m.A11, m.A12, m.A13 = p[0]
    m.A21, m.A22, m.A23 = p[1]
    m.A31, m.A32, m.A33 = p[2]
    m.A14, m.A24, m.A34 = (cv[i] - sum(p[i][j] * cv[j] for j in range(3)) for i in range(3))
    return m


def _ruled_cylinder_piece(face, t1, t2, out):
    """A cylinder face's thick piece built directly: the face's offsets to the two radii (exact cylinders),
    closed by ruled faces between their boundary edges (the rulings are the face's normals, as an offset's
    caps; _radial_scale maps an edge to its image). Used where OCC's offset of the face comes out wrong
    (#90: a leg whose free end is two edges meeting at its seam gave twisted caps, 763.83 for 279.17)."""
    R = face.Surface.Radius
    k_hi, k_lo = (R + t1) / R, (R - t2) / R
    if out < 0:
        k_hi, k_lo = (R + t2) / R, (R - t1) / R
    if k_lo < TOL:
        raise SolidOpsError("Thicken failed: the thickness toward the axis exceeds the radius")
    m_hi, m_lo = _radial_scale(face.Surface, k_hi), _radial_scale(face.Surface, k_lo)
    # The radius faces are the face's own offsets, exact cylinders: transformGeometry copies are C0 NURBS
    # with pcurves off their edges (BOPAlgo GeomAbs_C0, InvalidCurveOnSurface), and refining a later cut
    # on them merged faces wrongly (ops#640, rb 93: the volume moved by 0.016). The ruled faces join the
    # offsets' own edges, so that the sewing has nothing to reconcile
    m_a, m_b = (m_hi, m_lo) if out > 0 else (m_lo, m_hi)  # the offset by t1 lies at the radius m_a gives

    def moved(d):
        if abs(d) <= TOL:
            return face.copy()
        try:
            got = face.makeOffsetShape(d, TOL)
        except Exception:
            return None
        if len(got.Faces) != 1 or not isinstance(got.Faces[0].Surface, Part.Cylinder):
            return None
        return got.Faces[0]

    def image(e, f, m):
        """f's edge that is the radial image of the face's edge e, its curve's parameter running as e's
        (else None)"""
        mid = m.multVec(e.valueAt(0.5 * (e.FirstParameter + e.LastParameter)))
        best = min(f.Edges, key=lambda x: x.distToShape(Part.Vertex(mid))[0])
        if best.distToShape(Part.Vertex(mid))[0] > 1e-6 * max(1.0, R):
            return None
        start = m.multVec(e.valueAt(e.FirstParameter))
        if (best.valueAt(best.FirstParameter) - start).Length > (best.valueAt(best.LastParameter) - start).Length:
            c = best.Curve.copy()  # reversed: the ruling joins the same ends
            c.reverse()
            a, b = best.ParameterRange
            best = Part.Edge(c, c.reversedParameter(b), c.reversedParameter(a))
        return best

    edges = [e for e in face.Edges if not e.isSeam(face)]
    f_a, f_b, pairs = moved(t1), moved(-t2), None
    if f_a is not None and f_b is not None:
        pairs = [(image(e, f_a, m_a), image(e, f_b, m_b)) for e in edges]
        if any(a is None or b is None for a, b in pairs):
            pairs = None
    if pairs is None:  # no exact offsets here: the scaled copies, which _leg_piece checks as any piece
        f_a, f_b = face.transformGeometry(m_a), face.transformGeometry(m_b)
        pairs = [(e.transformGeometry(m_a), e.transformGeometry(m_b)) for e in edges]
    def build(loops):
        faces = [f_a, f_b]
        done = set()
        for chain, flips in loops:
            ea = _joined_edge([pairs[k][0] for k in chain], flips)
            eb = _joined_edge([pairs[k][1] for k in chain], flips)
            faces.extend(Part.makeRuledSurface(ea, eb).Faces)
            done.update(chain)
        for k, (ea, eb) in enumerate(pairs):
            if k not in done:
                faces.extend(Part.makeRuledSurface(ea, eb).Faces)
        sewn = Part.Compound(faces)
        sewn.sewShape(1e-6)
        solid = Part.Solid(Part.Shell(sewn.Faces))
        if solid.Volume < 0:
            solid.reverse()
        return solid

    loops = _closed_loops(edges)
    if loops:
        # one cap per end loop, as Onshape (ops#1223 K): a loop of several edges (an oblique end in two arcs
        # meeting at the seam) is ruled once, between its images on the two offsets joined into one curve each
        # (each image runs as its edge: the rulings stay the face's normals, and _leg_piece checks the volume)
        try:
            solid = build(loops)
            if solid.isValid() and len(solid.Faces) == 2 + len(pairs) - sum(len(c) - 1 for c, _ in loops):
                return solid
        except Exception:
            pass
    return build([])


def _joined_edge(edges, flips):
    """The edges, in order (each reversed where flips says), as one B-spline edge (GeomConvert's join)."""
    curve = None
    for e, flip in zip(edges, flips):
        c = e.Curve.toBSpline(e.FirstParameter, e.LastParameter)
        if flip:
            c.reverse()
        if curve is None:
            curve = c
        else:
            curve.join(c)
    return Part.Edge(curve)


def _closed_loops(edges):
    """[(indices into edges, reversed flags)], in loop order, for each closed loop of two or more edges whose
    curves join into one closed curve (exact for conics)."""
    out = []
    for group in Part.sortEdges(list(edges)):
        if len(group) < 2:
            continue
        try:
            wire = Part.Wire(group)
            if not wire.isClosed():
                continue
            ordered = wire.OrderedEdges
            idx = [next(i for i, x in enumerate(edges) if x.isSame(e)) for e in ordered]
            flips = [e.Orientation == "Reversed" for e in ordered]
            joined = _joined_edge([edges[k] for k in idx], flips)
            if abs(joined.Length - wire.Length) > 1e-6 * max(1.0, wire.Length) or not joined.isClosed():
                continue
            out.append((idx, flips))
        except Exception:
            continue
    return out


def _offset_piece(face, t1, t2):
    """OCC's thick piece of one face: offset by -t2, then filled through t1 + t2."""
    start = face.makeOffsetShape(-t2, TOL) if t2 > TOL else face
    return start.makeOffsetShape(t1 + t2, TOL, False, False, 0, 0, True)


def _leg_piece(face, t1, t2):
    """One non-bend face of a sheet thickened alone: OCC's offset, checked. A cylinder face's piece must
    also hold its exact volume (_cylinder_piece_volume); where the offset misses it, the piece is built
    directly (_ruled_cylinder_piece) and checked the same way, else Thicken fails loudly."""
    try:
        piece, error = _offset_piece(face, t1, t2), None
    except Exception as e:
        piece, error = None, SolidOpsError("Thicken failed: %s" % e)
    if not isinstance(face.Surface, Part.Cylinder):
        if error is not None:
            raise error
        _check_offset(face, piece, "Thicken")
        if not piece.Solids:
            raise SolidOpsError("Thicken failed: the result has no solid")
        return piece
    exact, out = _cylinder_piece_volume(face, t1, t2)

    def right(p):
        return (p is not None and not p.isNull() and p.isValid() and len(p.Solids) == 1
                and abs(p.Volume - exact) <= 1e-6 * max(1.0, exact))

    if right(piece):
        return piece
    try:
        piece = _ruled_cylinder_piece(face, t1, t2, out)
    except SolidOpsError:
        raise
    except Exception as e:
        raise SolidOpsError("Thicken failed: %s" % e)
    if not right(piece):
        raise SolidOpsError("Thicken failed: the result is not valid (it folds over itself)")
    return piece


_per_face_fallbacks = [0]  # how often _thicken_per_face fell back to the union as before ops#1043 (tests read it)


def _per_face_union(group, infos, t1, t2, onshape_skin):
    pieces, probes = [], []
    for f, info in zip(group, infos):
        if info is not None:
            solids, inner = _bend_solids(f, info, t1, t2, at_axis=onshape_skin)
            pieces.extend(solids)
            probes.extend(inner)
            continue
        probes.extend(_inner_points(f, 0.5 * (t1 - t2)))  # the face's middle layer
        pieces.append(_leg_piece(f, t1, t2))
    reaching = [i for i in infos if i is not None and _reaches_axis(i, t1, t2)]
    pinched = bool(reaching) and all(abs(_bend_radii(i, t1, t2)[1] - i["d"]) <= TOL for i in reaching)
    # with no bend filled to its axis the pieces only touch: their union holds their sum, and an overlap (legs
    # that collide) stays loud (review r6)
    return _fused(pieces, probes, pinched, disjoint=not reaching)


def _thicken_per_face(group, infos, t1, t2):
    """The union of each face's own thick piece, for a smooth sheet with a bend whose ring reaches the
    bend's axis (the whole-sheet offset folds over itself or fails there). Each bend's skin is one face,
    as Onshape's (ops#1043: its circles start at the axis, a bend split in two faces is joined). OCC's
    fuse of these tangent pieces depends on where their arcs start, so where that union fails in any way
    the pieces are built once more as before, and that result or error stands."""
    if not _tangent_joins(group):
        raise SolidOpsError("Thicken failed: a bend's thickness reaches its axis where the sheet has a sharp edge")
    try:
        faces, joined = _joined_bends(group, infos, t1, t2)
        return _per_face_union(faces, joined, t1, t2, True)
    except Exception:
        _per_face_fallbacks[0] += 1
        return _per_face_union(group, infos, t1, t2, False)


def _self_intersects(shape, pinched):
    """BOPAlgo's self-intersection check. A fuse of tangent pieces can self-intersect yet pass isValid
    (a U-turn bend whose legs' rings collide: 179 degrees, 457.6406 for 457.6189, review r2). Where
    each ring only touches its bend's axis, the pieces meet at a pinch point, which BOPAlgo reports
    as a vertex or edge self-intersection on a right result (Onshape TK2): those count only when no
    ring merely touches. Tolerance reports (InvalidCurveOnSurface, TooSmallEdge) are left to the
    volume and probe checks. A check that could not run (no BOPAlgo report, OperationAborted,
    CheckUnknown) counts as a self-intersection (review r3). The report names no sub-shape
    (TopoShape::analyze), so the pinch allowance can't be limited to the axis."""
    try:
        shape.check(True)
        return False
    except Exception as e:
        report = str(e).splitlines()
    if not any("BOPAlgo" in l for l in report) or any("OperationAborted" in l or "CheckUnknown" in l for l in report):
        return True
    lines = [l for l in report if "SelfIntersect" in l]
    if pinched:
        lines = [l for l in lines if not ("Vertex" in l or "Edge" in l)]
    return bool(lines)


def _fused(pieces, probes, pinched=False, disjoint=False):
    """The pieces' union as one checked solid. The pieces meet along tangent faces, where OCC's fuse
    depends on the order (the horn bore's three pieces fused one by one gave two solids; a 150 degree
    bend's list fuse collapsed into a smaller valid solid). So try a list fuse, then one piece at a time
    in each order, and take the first result that is one valid solid, no smaller than its largest piece
    and no larger than their sum, with every probe point (inside each piece) inside it; else fail
    loudly. The result must also pass BOPAlgo's self-intersection check. A ring crossing its axis with
    no neighbour beside it (a lone bend) gives two solids that meet along the axis: that fails too."""
    if len(pieces) == 1:
        return pieces[0]

    def one_by_one(ps):
        res = ps[0]
        for p in ps[1:]:
            res = res.fuse(p)
        return res

    total = sum(p.Volume for p in pieces)
    tol = 1e-6 * max(1.0, total)

    def candidates(raw):
        # ops#1244: OCC's fuse of the tangent pieces can leave an edge whose geometry is exact with a vertex
        # tolerance of up to the ring's width (6.5 on the horn at phase 315, macOS), which the
        # self-intersection check then reads as a collision. A copy with its tolerances back at 1e-7 is
        # tried first, under the same checks (isValid at that tolerance included); then the result as it is
        if raw.Vertexes and max(v.Tolerance for v in raw.Vertexes) > 1e-3:
            tight = raw.copy()
            tight.fixTolerance(1e-7)
            yield tight
        yield raw

    for build in (lambda ps: ps[0].fuse(ps[1:]), one_by_one, lambda ps: one_by_one(ps[::-1])):
        try:
            raw = build(pieces).removeSplitter()
            if raw.isNull():
                continue
            for res in candidates(raw):
                if not res.isValid() or len(res.Solids) != 1:
                    continue
                if not max(p.Volume for p in pieces) - tol <= res.Volume <= total + tol:
                    continue
                # a fuse of tangent pieces loses up to ~1e-6 of the sum (review r6, a B-spline seam leg); a real
                # overlap is orders larger
                if disjoint and abs(res.Volume - total) > 1e-5 * max(1.0, total):
                    continue
                if not all(res.isInside(q, 1e-6, True) for q in probes):
                    continue
                if _self_intersects(res, pinched):
                    continue
                return res
        except Exception:
            continue  # past the geometry time limit, the next try stops at once
    raise SolidOpsError("Thicken failed: the thickened bend is not one valid solid")


def _sheet_join(surf):
    """OCC's offset join for a sheet: 2 (intersection: the offset faces extended to meet, a mitre, as Onshape)
    when two of its faces meet at a sharp edge, else 0 (arc). The arc join puts a round face at a sharp edge's
    convex side, and the fill's cap wire is then open ("ThruSections failed", ops#889)."""
    if len(surf.Faces) < 2:
        return 0
    try:
        return 0 if _tangent_joins(surf.Faces) else 2
    except Exception:
        return 0


def _filled_offset(surf, t1, t2, join):
    """The sheet offset by -t2 (start), then filled through t1 + t2 (solid), checked: (solid, start)."""
    try:
        start = surf.makeOffsetShape(-t2, TOL, False, False, 0, join) if t2 > TOL else surf
        solid = start.makeOffsetShape(t1 + t2, TOL, False, False, 0, join, True)
    except Exception as e:
        raise SolidOpsError("Thicken failed: %s" % e)
    _check_offset(surf, solid, "Thicken")
    if solid.ShapeType != "Solid" and not solid.Solids:
        raise SolidOpsError("Thicken failed: the result has no solid")
    if solid.Volume <= TOL:
        raise SolidOpsError("Thicken failed: the result has no volume")
    return solid, start


def _no_join_faces(surf, solid, start):
    """True when the filled offset has only the sheet's two offsets and one cap strip per free boundary edge:
    no round face was put at a sharp edge (the arc join's, where Onshape mitres)."""
    if len(start.Faces) != len(surf.Faces):
        return False
    free = Part.Shell(start.Faces).getFreeEdges()
    return len(solid.Faces) == 2 * len(start.Faces) + len(free.Edges)


def _sheet_piece(surf, t1, t2):
    """OCC's thick piece of a whole sheet: offset by -t2, then filled through t1 + t2, checked; its planar
    caps rebuilt on planes and merged (_merge_caps). A sheet with a sharp edge takes the arc join where that
    gives the mitred solid anyway (no round join face: today's result and names), else the intersection join."""
    join = _sheet_join(surf)
    if join == 0:
        solid, start = _filled_offset(surf, t1, t2, 0)
    else:
        try:
            solid, start = _filled_offset(surf, t1, t2, 0)
            ok = _no_join_faces(surf, solid, start)
        except Exception:
            ok = False
        if ok:
            join = 0
        else:
            solid, start = _filled_offset(surf, t1, t2, 2)
    return _merge_caps(_plane_caps(solid), start, t1 + t2, join)


def _same_face(f, g):
    """f and g are the same face as geometry: area and centre of mass (two offsets of one sheet give
    bitwise-close faces; a merged face differs in area and centre). Not the surface kind: _plane_caps
    rebuilds a planar B-spline lateral on a Plane (ops#889 skeptic 2, finding 1)."""
    size = max(1.0, f.Area)
    return abs(f.Area - g.Area) <= 1e-6 * size and (f.CenterOfMass - g.CenterOfMass).Length <= 1e-6 * max(1.0, math.sqrt(size))


def _lateral_match(laterals, shape):
    """For each lateral face, the edge count of the one face of the shape it matches (each a different
    face), or None when one matches none or several."""
    used, counts = set(), []
    for f in laterals:
        hits = [k for k, g in enumerate(shape.Faces) if _same_face(f, g)]
        if len(hits) != 1 or hits[0] in used:
            return None
        used.add(hits[0])
        counts.append(len(shape.Faces[hits[0]].Edges))
    return counts


def _laterals_kept(laterals, piece, res):
    """Every lateral face is in the piece and in the merged result, with the same edges count in both: the
    merge touched only the caps (a lateral whose collinear rim edges merge keeps the piece: skeptic 2, 4)."""
    before = _lateral_match(laterals, piece)
    return before is not None and before == _lateral_match(laterals, res)


def _merge_caps(piece, start, t, join):
    """The piece with its cap strips merged into one face per planar end (the fill lofts one strip per
    boundary edge; Onshape has one cap), whatever Refine says. Taken only when the merge leaves every
    lateral face untouched (the faces of start and of its unfilled offset by t, found by geometry: isSame
    does not survive removeSplitter), keeps one valid solid of the same volume; else the piece as it was.
    A sheet whose own faces lie on one surface (a circle drawn as two arcs) keeps split caps, since the
    merge would join its laterals too and a later rim fillet fails there (ops#889 skeptic finding 1)."""
    try:
        res = piece.removeSplitter()
        if len(res.Faces) >= len(piece.Faces):
            return piece
        if (res.isNull() or not res.isValid() or len(res.Solids) != len(piece.Solids)
                or abs(res.Volume - piece.Volume) > TOL * max(1.0, abs(piece.Volume))):
            return piece
        far = start.makeOffsetShape(t, TOL, False, False, 0, join)
        laterals = list(start.Faces) + list(far.Faces)
        if len(far.Faces) != len(start.Faces) or not _laterals_kept(laterals, piece, res):
            return piece
    except Exception:
        return piece
    return res


def _has_full_cylinder(group):
    """True when a face of the group is a cylinder face that goes all the way round its axis."""
    for f in group:
        if isinstance(f.Surface, Part.Cylinder):
            u0, u1 = f.ParameterRange[:2]
            if u1 - u0 >= 2 * math.pi - 1e-9:
                return True
    return False


def _oriented_normal(face):
    """The face's normal at the middle of its parameter range, its orientation included."""
    u0, u1, v0, v1 = face.ParameterRange
    return face.normalAt(0.5 * (u0 + u1), 0.5 * (v0 + v1))


def _plane_caps(shape):
    """The shape with every face that lies in a plane but is built on another surface (OCC's offset gives a
    thick sheet's end caps as planar B-splines) rebuilt on a real Plane with the same boundary and side, so
    the caps are planes, as in Onshape (ops#640, #69). The replaced faces keep their element names. Where a
    rebuild or its checks fail (validity, volume, names), the shape is returned unchanged."""
    pairs, names = [], []
    for k, f in enumerate(shape.Faces):
        if isinstance(f.Surface, Part.Plane):
            continue
        try:
            pl = f.findPlane(TOL)
        except Exception:
            pl = None
        if pl is None:
            continue
        try:
            n = _oriented_normal(f)
            axis = App.Vector(pl.Axis)
            if axis.dot(n) < 0:
                axis = -axis
            # A ring cap on a periodic surface holds its seam edge twice; on a plane that edge is a slit,
            # and every later boolean on the solid comes back empty (ops#640, rb 93). The plane's face has
            # no seam: its boundary is the face's other edges, regrouped into wires
            kept = [e for e in f.Edges if not e.isSeam(f)]
            if len(kept) < len(f.Edges):
                wires = [Part.Wire(es) for es in Part.sortEdges(kept)]
                if not wires or any(not w.isClosed() for w in wires):
                    continue
                wires.sort(key=lambda w: -Part.Face(w).Area)
                outer, holes = wires[0], wires[1:]
            else:
                outer = f.OuterWire
                holes = [w for w in f.Wires if not w.isSame(outer)]
            nf = Part.Face(Part.Plane(pl.Position, axis), outer)
            if holes:
                nf.cutHoles(holes)
            if _oriented_normal(nf).dot(n) < 0:
                nf.reverse()
            if not nf.isValid() or abs(nf.Area - f.Area) > TOL * max(1.0, f.Area):
                continue
        except Exception:
            continue
        pairs.append((f, nf))
        names.append("Face%d" % (k + 1))
    if not pairs:
        return shape
    try:
        names = [shape.getElementMappedName(n) for n in names]
        res = shape.replaceShape(pairs)
        if (res.isNull() or not res.isValid() or len(res.Solids) != len(shape.Solids)
                or len(res.Faces) != len(shape.Faces)
                or abs(res.Volume - shape.Volume) > TOL * max(1.0, abs(shape.Volume))):
            return shape
        for (_, nf), name in zip(pairs, names):
            if not name:
                continue
            k = next(i for i, g in enumerate(res.Faces) if g.isSame(nf) or g.isPartner(nf))
            res.setElementName(element="Face%d" % (k + 1), name=name, overwrite=True)
    except Exception:
        return shape
    return res


def _sheet_free_edges(faces):
    """(midpoint, the sheet's normal there) for every free boundary edge of the sheets."""
    out = []
    for group in _components(faces):
        surf = _as_surface(group)
        for e in surf.getFreeEdges().Edges:
            if e.Degenerated or e.Length <= TOL:
                continue
            p = e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))
            owner = [f for f in group if any(e.isSame(x) for x in f.Edges)]
            if not owner:
                owner = sorted(group, key=lambda f: f.distToShape(Part.Vertex(p))[0])[:1]
            f = owner[0]
            u, v = f.Surface.parameter(p)
            out.append((p, f.normalAt(u, v)))
    return out


def _cap_faces(shape, free):
    """Indices of the shape's plane faces that are end caps: each holds a free boundary point of the sheet and
    stands square to the sheet there (a lateral face lies along the sheet's offset, its normal along the sheet's)."""
    caps = []
    for k, f in enumerate(shape.Faces):
        if not isinstance(f.Surface, Part.Plane):
            continue
        axis = App.Vector(f.Surface.Axis)
        for p, n in free:
            if abs(axis.dot(n)) <= 1e-6 and f.distToShape(Part.Vertex(p))[0] <= 1e-6:
                caps.append(k)
                break
    return caps


def _same_plane(f, g):
    a, b = App.Vector(f.Surface.Axis), App.Vector(g.Surface.Axis)
    return a.cross(b).Length <= 1e-9 and abs((App.Vector(g.Surface.Position) - App.Vector(f.Surface.Position)).dot(a)) <= TOL


def _merge_split_caps(shape, faces):
    """One cap per planar end, on every path (ops#1223 K): where a sheet's end loop is several edges, the
    pieces' fill gives a cap strip per edge, and on the per-face path (_thicken_per_face) or where the sheet's
    own faces lie on one surface nothing merges them (_merge_caps needs removeSplitter, which would merge
    those laterals too). Each group of adjacent cap faces in one plane is rebuilt as one plane face on the
    group's outer boundary; no other face is touched. Taken only when the result is valid, has the same solids
    and volume, and every other face is still there with its edge count; else the shape as it was."""
    try:
        free = _sheet_free_edges(faces)
        caps = _cap_faces(shape, free)
    except Exception:
        return shape
    if len(caps) < 2:
        return shape
    F = shape.Faces
    parent = {k: k for k in caps}

    def root(k):
        while parent[k] != k:
            k = parent[k]
        return k

    for i, a in enumerate(caps):
        for b in caps[i + 1:]:
            if _same_plane(F[a], F[b]) and any(e.isSame(x) for e in F[a].Edges for x in F[b].Edges):
                parent[root(b)] = root(a)
    groups = {}
    for k in caps:
        groups.setdefault(root(k), []).append(k)
    groups = [sorted(g) for g in groups.values() if len(g) > 1]
    if not groups:
        return shape
    pairs, removed, names = [], [], []
    try:
        for g in groups:
            edges = []
            for k in g:
                for e in F[k].Edges:
                    hit = [x for x in edges if x[0].isSame(e)]
                    if hit:
                        hit[0][1] += 1
                    else:
                        edges.append([e, 1])
            rim = [e for e, c in edges if c == 1]
            wires = [Part.Wire(es) for es in Part.sortEdges(rim)]
            if not wires or any(not w.isClosed() for w in wires):
                return shape
            wires.sort(key=lambda w: -Part.Face(w).Area)
            first = F[g[0]]
            n = _oriented_normal(first)
            nf = Part.Face(Part.Plane(App.Vector(first.Surface.Position), App.Vector(first.Surface.Axis)), wires[0])
            if len(wires) > 1:
                nf.cutHoles(wires[1:])
            if _oriented_normal(nf).dot(n) < 0:
                nf.reverse()
            area = sum(F[k].Area for k in g)
            if not nf.isValid() or abs(nf.Area - area) > TOL * max(1.0, area):
                return shape
            pairs.append((first, nf))
            # every strip's name, so a reference to any of them finds the cap whichever strip comes first in the
            # fuse's face order (a redrawn end edge reorders them; review pr1223k-r1, L1-L3)
            names.append([n for n in (shape.getElementMappedName("Face%d" % (k + 1)) for k in g) if n])
            removed.extend(F[k] for k in g[1:])
        res = shape.replaceShape(pairs)
        gone = [g for f in removed for g in res.Faces if g.isSame(f) or g.isPartner(f)]
        if len(gone) != len(removed):
            return shape
        res = res.removeShape(gone)
        if (res.isNull() or not res.isValid() or len(res.Solids) != len(shape.Solids)
                or len(res.Faces) != len(F) - len(removed)
                or abs(res.Volume - shape.Volume) > TOL * max(1.0, abs(shape.Volume))):
            return shape
        merged = set(k for g in groups for k in g)
        others = [f for k, f in enumerate(F) if k not in merged]
        if _lateral_match(others, shape) != _lateral_match(others, res) or _lateral_match(others, res) is None:
            return shape
        for (_, nf), group_names in zip(pairs, names):
            k = next(i for i, g in enumerate(res.Faces) if g.isSame(nf) or g.isPartner(nf))
            for j, name in enumerate(group_names):
                res.setElementName(element="Face%d" % (k + 1), name=name, overwrite=(j == 0))
    except Exception:
        return shape
    return res


def _mid(e):
    return e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))


def _normal_on(face, p):
    u, v = face.Surface.parameter(p)
    return face.normalAt(u, v)


def _free_edge_owners(faces):
    """(edge, the sheet face it bounds) for every free boundary edge of the sheets."""
    out = []
    for group in _components(faces):
        surf = _as_surface(group)
        if surf.ShapeType == "Face":
            surf = Part.Shell([surf])
        for e in surf.getFreeEdges().Edges:
            if e.Degenerated or e.Length <= TOL:
                continue
            owner = [f for f in group if any(e.isSame(x) for x in f.Edges)]
            if not owner:
                p = _mid(e)
                owner = sorted(group, key=lambda f: f.distToShape(Part.Vertex(p))[0])[:1]
            out.append((e, owner[0]))
    return out


def _same_conic(a, b):
    """a and b are pieces of one circle or ellipse (centre, axis, radii and x axis within 1e-7), so their
    images join into one smooth curve."""
    ca, cb = a.Curve, b.Curve
    if type(ca) is not type(cb) or not isinstance(ca, (Part.Circle, Part.Ellipse)):
        return False
    if (ca.Center - cb.Center).Length > 1e-7 or App.Vector(ca.Axis).cross(App.Vector(cb.Axis)).Length > 1e-7:
        return False
    if isinstance(ca, Part.Circle):
        return abs(ca.Radius - cb.Radius) <= 1e-7
    return (abs(ca.MajorRadius - cb.MajorRadius) <= 1e-7 and abs(ca.MinorRadius - cb.MinorRadius) <= 1e-7
            and App.Vector(ca.XAxis).cross(App.Vector(cb.XAxis)).Length <= 1e-7)


def _tangent_at_shared(a, b):
    """True when a and b share a vertex and are tangent at every vertex they share (G1)."""
    shared = [v for v in a.Vertexes if any(v.isSame(w) for w in b.Vertexes)]
    if not shared:
        return False
    for v in shared:
        ta = a.tangentAt(a.Curve.parameter(v.Point))
        tb = b.tangentAt(b.Curve.parameter(v.Point))
        if ta.Length <= TOL or tb.Length <= TOL or ta.cross(tb).Length > 1e-6 * ta.Length * tb.Length:
            return False
    return True


def _one_analytic_surface(walls):
    """True when every wall lies on one cylinder or one cone (the same axis line, radius or apex and angle,
    within 1e-7): Refine joins such walls itself, on the exact surface; a ruled rebuild would replace that
    surface by a B-spline that later Refines can't join to its neighbours (review prthk-r1 T1: a plate whose
    hole is two arcs of one circle, thickened and fused)."""
    first = walls[0].Surface
    if not isinstance(first, (Part.Cylinder, Part.Cone)):
        return False
    ax = App.Vector(first.Axis)
    for w in walls[1:]:
        s = w.Surface
        if type(s) is not type(first) or App.Vector(s.Axis).cross(ax).Length > 1e-7:
            return False
        if isinstance(first, Part.Cylinder):
            d = App.Vector(s.Center) - App.Vector(first.Center)
            if abs(s.Radius - first.Radius) > 1e-7 or d.cross(ax).Length > 1e-7 * max(1.0, d.Length):
                return False
        elif ((App.Vector(s.Apex) - App.Vector(first.Apex)).Length > 1e-7
              or abs(abs(s.SemiAngle) - abs(first.SemiAngle)) > 1e-9):
            return False
    return True


def _end_wall(shape, e, owner):
    """Index of the shape's one non-planar face that is the end wall along the sheet's free edge e: it holds
    e's midpoint and stands square to the sheet there (a lateral face lies along the sheet). None when there
    is no such face or several."""
    p = _mid(e)
    n = _normal_on(owner, p)
    hits = []
    for k, f in enumerate(shape.Faces):
        if isinstance(f.Surface, Part.Plane):
            continue
        bb = f.BoundBox
        bb.enlarge(1e-3)
        if not bb.isInside(p):
            continue
        d, pts, _ = f.distToShape(Part.Vertex(p))
        if d > max(TOL, 1e-6 * e.Length):
            continue
        if abs(_normal_on(f, pts[0][0]).dot(n)) <= 1e-3:
            hits.append(k)
    return hits[0] if len(hits) == 1 else None


def _wall_rims(wall, e, owner):
    """The wall's two edges along e (its images on the two offsets: their ends lie by e's two different
    vertices, a ruling's by one), the one along the sheet's normal first; None when it has not two."""
    v1, v2 = e.Vertexes[0].Point, e.Vertexes[-1].Point
    if (v1 - v2).Length <= TOL:
        return None
    rims = []
    for x in wall.Edges:
        if x.Degenerated:
            continue
        ends = [x.valueAt(x.FirstParameter), x.valueAt(x.LastParameter)]
        near = [(q - v1).Length <= (q - v2).Length for q in ends]
        if near[0] != near[1]:
            rims.append(x)
    if len(rims) != 2:
        return None
    p = _mid(e)
    n = _normal_on(owner, p)
    rims.sort(key=lambda x: -(_mid(x) - p).dot(n))
    return rims


def _chain_curve(curves):
    """The B-spline curves, each starting where the one before ends, as one B-spline whose k-th piece is
    curves[k] exactly, on the parameters [k, k+1] (a knot of full multiplicity between)."""
    d = max(c.Degree for c in curves)
    poles, weights, knots, mults = [], [], [], []
    for k, c in enumerate(curves):
        c = c.copy()
        if c.isPeriodic():
            c.setNotPeriodic()
        if c.Degree < d:
            c.increaseDegree(d)
        ks = c.getKnots()
        a, b = ks[0], ks[-1]
        ks = [k + (x - a) / (b - a) for x in ks]
        ms, ps, ws = list(c.getMultiplicities()), list(c.getPoles()), list(c.getWeights())
        if k == 0:
            poles, weights, knots, mults = ps, ws, ks, ms
            continue
        s = weights[-1] / ws[0]
        ws = [w * s for w in ws]
        poles[-1] = (poles[-1] + ps[0]) * 0.5
        poles += ps[1:]
        weights += ws[1:]
        mults[-1] = d
        knots += ks[1:]
        mults += ms[1:]
    out = Part.BSplineCurve()
    out.buildFromPolesMultsKnots(poles, mults, knots, False, d, weights)
    return out


def _joined_wall(walls, chain, rims):
    """One face for a chain of end walls (walls[k] along the free edge chain[k], in order, running as its
    flag says): the ruled face between the chain's images on the two offsets (each wall's two rims), each
    side joined into one curve that is the rims exactly (_chain_curve), facing as the walls do. None when the
    rims don't run on from each other or the face doesn't hold the walls' area."""
    curves = []
    for side in (0, 1):
        cs = []
        for k, (e, flip) in enumerate(chain):
            start = e.valueAt(e.LastParameter if flip else e.FirstParameter)
            x = rims[k][side]
            c = x.Curve.toBSpline(x.FirstParameter, x.LastParameter)
            if (x.valueAt(x.FirstParameter) - start).Length > (x.valueAt(x.LastParameter) - start).Length:
                c.reverse()
            cs.append(c)
        for c0, c1 in zip(cs, cs[1:]):
            if (c0.EndPoint - c1.StartPoint).Length > TOL:
                return None
        curves.append(_chain_curve(cs))
    ruled = Part.makeRuledSurface(Part.Edge(curves[0]), Part.Edge(curves[1]))
    area = sum(w.Area for w in walls)
    if len(ruled.Faces) != 1 or not ruled.isValid() or abs(ruled.Area - area) > TOL * max(1.0, area):
        return None
    face = ruled.Faces[0]
    q = walls[0].distToShape(Part.Vertex(walls[0].CenterOfMass))[1][0][0]
    if _normal_on(face, q).dot(_normal_on(walls[0], q)) < 0:
        face.reverse()
    return face


def _same_edge(a, b):
    """a and b are the same edge as geometry: length, midpoint and ends (a sewing keeps one of two)."""
    size = max(1.0, a.Length)
    if abs(a.Length - b.Length) > 1e-7 * size or (_mid(a) - _mid(b)).Length > 1e-7 * size:
        return False
    ea = sorted((tuple(v.Point) for v in a.Vertexes))
    eb = sorted((tuple(v.Point) for v in b.Vertexes))
    return len(ea) == len(eb) and all((App.Vector(*p) - App.Vector(*q)).Length <= 1e-7 * size for p, q in zip(ea, eb))


def _copy_names(src, dst, skip):
    """Every face, edge and vertex of dst that is one of src's (the same, or the same as geometry) gets that
    element's mapped name; src faces whose indices are in skip are not matched."""
    kinds = (("Face", src.Faces, dst.Faces, lambda f, g: f.isSame(g) or _same_face(f, g)),
             ("Edge", src.Edges, dst.Edges, lambda f, g: f.isSame(g) or _same_edge(f, g)),
             ("Vertex", src.Vertexes, dst.Vertexes,
              lambda f, g: f.isSame(g) or (f.Point - g.Point).Length <= max(1e-7, min(f.Tolerance, g.Tolerance))))
    for kind, old, new, same in kinds:
        for j, x in enumerate(new):
            hits = [i for i, y in enumerate(old) if not (kind == "Face" and i in skip) and same(y, x)]
            if len(hits) != 1:
                continue
            name = src.getElementMappedName("%s%d" % (kind, hits[0] + 1))
            if name:
                dst.setElementName(element="%s%d" % (kind, j + 1), name=name, overwrite=True)


def _merge_split_walls(shape, faces):
    """One end wall per smooth boundary curve, on every path (ops#1303, ops#1432 lane): where a sheet's free
    end is several edges of one circle or ellipse (an oblique end in two half-ellipses meeting at the seam),
    OCC's offset gives a wall per edge, different surfaces that Refine never joins; Onshape has one. Each chain
    of such walls along consecutive free edges that are pieces of one conic and tangent where they meet is
    rebuilt as one ruled face between the chain's joined images on the two offsets (_joined_wall), sewn in
    the walls' place; planar walls are _merge_split_caps's. No other face changes. Taken only when the
    result is valid with the same solids, keeps volume, area and centre of mass within 1e-6, and every other
    face is still there with its edge count; else the shape as it was. The sewing makes new elements, so
    every element that is still there gets its name back (_copy_names) and the new face carries every
    replaced wall's name."""
    if len(shape.Solids) != 1 or not shape.Placement.isIdentity():
        return shape
    try:
        free = _free_edge_owners(faces)
    except Exception:
        return shape
    if len(free) < 2:
        return shape
    try:
        F = shape.Faces
        walls = [_end_wall(shape, e, o) for e, o in free]
    except Exception:
        return shape
    counts = {}
    for w in walls:
        if w is not None:
            counts[w] = counts.get(w, 0) + 1
    ok = [w is not None and counts[w] == 1 for w in walls]
    parent = list(range(len(free)))

    def root(k):
        while parent[k] != k:
            k = parent[k]
        return k

    try:
        for i in range(len(free)):
            for j in range(i + 1, len(free)):
                if not (ok[i] and ok[j]):
                    continue
                a, b = free[i][0], free[j][0]
                if (_same_conic(a, b) and _tangent_at_shared(a, b)
                        and any(x.isSame(y) for x in F[walls[i]].Edges for y in F[walls[j]].Edges)):
                    parent[root(j)] = root(i)
    except Exception:
        return shape
    groups = {}
    for k in range(len(free)):
        if ok[k]:
            groups.setdefault(root(k), []).append(k)
    groups = [g for g in groups.values() if len(g) > 1]
    if not groups:
        return shape
    new_faces, names, merged, placed = [], [], set(), []
    try:
        for g in groups:
            wire = Part.Wire([free[k][0] for k in g])
            ordered = wire.OrderedEdges
            idx = [next(k for k in g if free[k][0].isSame(x)) for x in ordered]
            chain = [(free[k][0], x.Orientation == "Reversed") for k, x in zip(idx, ordered)]
            ws = [F[walls[k]] for k in idx]
            rims = [_wall_rims(F[walls[k]], free[k][0], free[k][1]) for k in idx]
            if (any(r is None for r in rims) or any(isinstance(w.Surface, Part.Plane) for w in ws)
                    or _one_analytic_surface(ws)):
                continue
            nf = _joined_wall(ws, chain, rims)
            if nf is None:
                continue
            new_faces.append(nf)
            placed.append(g)
            # the primary name is the wall first in the shape's own face order, not in the wire's edge order
            # (review prthk-r1 T2: an edit that redraws an arc can reorder the free edges)
            names.append([n for n in (shape.getElementMappedName("Face%d" % (walls[k] + 1))
                                      for k in sorted(idx, key=lambda k: walls[k])) if n])
            merged.update(walls[k] for k in idx)
        if not new_faces:
            return shape
        # each joined wall where its chain's first wall was: the faces keep their order (a later Refine's
        # result can depend on it)
        at = {min(walls[k] for k in g): nf for g, nf in zip(placed, new_faces)}
        sewn = Part.Compound([at[k] if k in at else f.copy() for k, f in enumerate(F) if k not in merged or k in at])
        sewn.sewShape(TOL)
        if len(sewn.Shells) != 1 or sewn.Shells[0].getFreeEdges().Edges:
            return shape
        res = Part.Solid(sewn.Shells[0])
        if res.Volume < 0:
            res.reverse()
        ref = shape.Solids[0]
        size = max(1.0, abs(ref.Volume))
        if (res.isNull() or not res.isValid() or len(res.Faces) != len(F) - len(merged) + len(new_faces)
                or abs(res.Volume - ref.Volume) > TOL * size
                or abs(res.Area - ref.Area) > TOL * max(1.0, ref.Area)
                or (res.CenterOfMass - ref.CenterOfMass).Length > TOL * max(1.0, size ** (1.0 / 3.0))):
            return shape
        others = [f for k, f in enumerate(F) if k not in merged]
        kept = _lateral_match(others, res)
        if kept is None or kept != _lateral_match(others, shape):
            return shape
        if shape.ShapeType == "Compound":
            res = Part.Compound([res])
        if hasattr(shape, "Hasher"):
            res.Hasher = shape.Hasher
        _copy_names(shape, res, merged)
        for nf, group_names in zip(new_faces, names):
            k = [i for i, g in enumerate(res.Faces) if _same_face(g, nf)]
            if len(k) != 1:
                return shape
            for j, name in enumerate(group_names):
                res.setElementName(element="Face%d" % (k[0] + 1), name=name, overwrite=(j == 0))
    except Exception:
        return shape
    return res


def _check_edges(tool):
    """Every edge of the tool valid, and its box computable from the exact geometry (a copy without
    triangulation). An edge whose range lies outside its curve's, or reversed, makes the box fail
    (Geom_BSplineCurve::Segment) in PartDesign's result check after a later feature, while the volume can
    still be right (ops#675 remote brief 3, replica #92): Thicken refuses it here instead."""
    bad = sum(1 for e in tool.Edges if not e.isValid())
    if bad:
        raise SolidOpsError("Thicken failed: %d edge(s) of the result are not valid" % bad)
    if not tool.copy().BoundBox.isValid():
        raise SolidOpsError("Thicken failed: the result's box can't be computed (an edge's range lies outside its curve)")


def _bend_end(face, info, u):
    """The bend's end circle at u: (its centre, the direction a tube leaves the bend along there)."""
    merid = face.Surface.uIso(u)
    centre = (merid.Circle if isinstance(merid, Part.ArcOfCircle) else merid).Center
    tangent = info["axis"].cross(centre - info["foot"])
    tangent.normalize()
    return centre, tangent if u == info["u1"] else -tangent


def _tube_at(group, bend, centre, direction, radius):
    """The face of the group joined to the bend along its end circle (centre, direction), or None."""
    for g in group:
        if g.isSame(bend):
            continue
        for e in g.Edges:
            if not any(e.isSame(x) for x in bend.Edges):
                continue
            m = e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))
            q = m - centre
            if abs(q.dot(direction)) <= 1e-7 * max(1.0, radius) and abs(q.Length - radius) <= 1e-7 * max(1.0, radius):
                return g
    return None


def _inner_length(tube, centre, direction, info, r):
    """How far the tube's wall runs from the bend (its end circle at centre, leaving along direction) along its
    inner line, the generatrix on the bend's axis side: (the farthest point of the tube face's section by the
    plane through the tube's axis and that line, whether that section runs unbroken from the bend to there).
    None when the tube has no wall on that line (or the bend's axis meets the tube's)."""
    scale = max(1.0, r)
    w = info["foot"] - centre
    w = w - direction * w.dot(direction)
    w = w - info["axis"] * w.dot(info["axis"])
    if w.Length <= 1e-9 * scale:
        return None
    w.normalize()
    n = w.cross(direction)
    n.normalize()
    size = 4.0 * tube.BoundBox.DiagonalLength + 4.0 * r
    plane = Part.Plane(centre, n).toShape(-size, size, -size, size)
    line = centre + w * r
    spans = []
    for e in tube.section(plane).Edges:
        if e.Degenerated:
            continue
        ends = [e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)]
        pts = ends + [e.valueAt(0.5 * (e.FirstParameter + e.LastParameter))]
        if all(((q - line) - direction * (q - line).dot(direction)).Length <= 1e-6 * scale for q in pts):
            spans.append(sorted((q - centre).dot(direction) for q in ends))
    if not spans:
        return None
    # the farthest wall on the line: a window across it is no end (review pr1223otw-r4 T1); a notch into the
    # end gives its floor. Whether the wall runs unbroken from the bend to there: a clip is made only then
    # (r5: a clip on a leg with a window across its inner line left slivers at the window's edge)
    far = max(b for _, b in spans)
    reach, grown = 0.0, True
    while grown:
        grown = False
        for a, b in spans:
            if a <= reach + 1e-6 * scale and b > reach + 1e-9 * scale:
                reach, grown = b, True
    return far, far - reach <= 1e-6 * scale


def _leg_end_plan(group, infos, t1, t2):
    """Onshape's rule for a straight tube between a bend whose thick ring reaches its axis and a free end
    (ops#1223, notes/otw-ridge-clip-1223.md; RB186, RB202-RB204). With d = r + t_out - R (how far the
    thick ring crosses the bend's axis) and a the bend's angle, Onshape builds iff the tube's length
    L >= d tan(a / 2), where the two tubes' outer walls meet (the mitre), and then nothing lies past
    the tube's end plane; else THICKEN_FAILED. Below 90 degrees the other tube's wall reaches
    d sin(a) - L past that plane: the clips to make, [(end point, direction, inner and outer radius,
    depth past the plane, d)]; from 90 degrees on, the rule leaves none. Raises where Onshape
    refuses, at a bend radius above the bore's at 90 degrees with L up to 2 (RB204), and where a
    clip is needed but the tube is not a plain cylinder with a plane end normal to it (no row)."""
    clips = []
    sheet_free = None
    for bend, info in zip(group, infos):
        if info is None or not _reaches_axis(info, t1, t2):
            continue
        if sheet_free is None:
            sheet_free = [e for e in Part.Shell(list(group)).getFreeEdges().Edges if not e.Degenerated]
        r_in, r_out = _bend_radii(info, t1, t2)
        d = r_out - info["d"]
        angle = math.degrees(info["u1"] - info["u0"])
        r = info["r"]
        ends = []
        for u in (info["u0"], info["u1"]):
            centre, direction = _bend_end(bend, info, u)
            ends.append((centre, direction, _tube_at(group, bend, centre, direction, r)))
        if all(tube is None for _, _, tube in ends):
            continue  # a lone bend: no tube's wall to meet at a mitre (TestThickenPipe's lone bends build)
        for centre, direction, tube in ends:
            if tube is not None:
                # the sheet's free edges on the tube (a seam is no free edge)
                free = [e for e in sheet_free if any(e.isSame(x) for x in tube.Edges)]
                if not free:
                    continue  # the tube runs on into the sheet: no free end here
                tol = 1e-7 * max(1.0, r)
                # the tube's length is measured along its inner line (the wall on the bend's axis side, where the
                # two walls meet at the mitre and the lip stands): exact, blind to openings and side lines
                # elsewhere, and a slanted or stepped end is judged at that side (reviews pr1223otw-r1 R1, r2 R4
                # and R5, r3's slanted-end windows and D3-D5)
                inner_line = _inner_length(tube, centre, direction, info, r)
                length, unbroken = inner_line if inner_line is not None else (None, True)
                if length is None:
                    # no wall on the inner line (another tube's bore takes it, as past 90 degrees at R = r): the
                    # end is the free edges' farthest plane normal to the tube, else (a slanted end) the nearest
                    # point of the free edges that do not start at the bend
                    spans = [[(q - centre).dot(direction) for q in e.discretize(16)] for e in free]
                    planar = [min(al) for al in spans if max(al) - min(al) <= tol and min(al) > tol]
                    if planar:
                        length = max(planar)
                    else:
                        length = min(min(al) for al in ([al for al in spans if min(al) > tol] or spans))
                far = length
                # the end's rim: free edges in the plane normal to the tube at that length; a clip is made only on
                # a whole end circle
                rims = []
                for e in free:
                    pts = e.discretize(16)
                    al = [(q - centre).dot(direction) for q in pts]
                    if max(al) - min(al) <= tol and abs(min(al) - length) <= tol:
                        rims.append((e, pts))
                points = [q for _, pts in rims for q in pts]
                whole = (unbroken and bool(rims)
                         and abs(sum(e.Length for e, _ in rims) - 2.0 * math.pi * r) <= 1e-6 * max(1.0, r))
            else:
                length, far, points, whole = 0.0, 0.0, [], False
            if angle >= 180.0 - 1e-9:
                raise SolidOpsError("Thicken failed: a bend of half a turn or more reaches its axis next to a tube's end")
            mitre = d * math.tan(math.radians(angle) / 2.0)
            if abs(angle - 90.0) <= 1e-6 and info["d"] - r > TOL and length <= 2.0 + TOL:
                # RB204: refused at every L tried, 0.2 to 2 (cause unknown); longer tubes build (TestThickenBend)
                raise SolidOpsError(
                    "Thicken failed: at a right-angle bend whose radius exceeds the bore's, the tube's end is too close"
                )
            if length < mitre - TOL:
                raise SolidOpsError(
                    "Thicken failed: the tube's end is %.4g from the bend, closer than its wall's mitre (%.4g)"
                    % (length, mitre)
                )
            depth = (d * math.sin(math.radians(angle)) if angle < 90.0 else d) - length
            if depth <= TOL:
                continue
            axis_ok = tube is not None and tube.Surface.__class__.__name__ == "Cylinder" and abs(
                abs(App.Vector(tube.Surface.Axis).normalize().dot(direction)) - 1.0) <= 1e-9
            plain = (axis_ok and whole and abs(tube.Surface.Radius - r) <= 1e-7 * max(1.0, r) and far - length <= 1e-7
                     and all(abs(((p - centre) - direction * (p - centre).dot(direction)).Length - r) <= 1e-7
                             for p in points))
            if not plain:
                raise SolidOpsError(
                    "Thicken failed: the bend's wall reaches past a tube's end that is not a plain end"
                )
            clips.append((centre + direction * length, direction, r_in, r_out, depth, d))
    return clips


def _clip_leg_ends(piece, clips):
    """The piece with the lip past each tube's end plane cut off (_leg_end_plan). The cut is the end's
    ring (the free circle offset to the thick wall's two radii) swept past the plane, bounded by d plus as
    much again; everything of the piece past the plane near the end must lie in it, else this refuses.
    Then the cut face and the tube's end cap become one plane face (_merge_end_plane)."""
    for point, direction, r_in, r_out, depth, d in clips:
        reach = 2.0 * d
        ring = _end_ring(piece, point, direction, r_in, r_out, reach)
        slab = Part.makeCylinder(r_out + 2.0 * d, reach, point, direction)
        lip = piece.common(ring).Volume
        near = piece.common(slab).Volume
        if near - lip > 1e-6 * max(1.0, near):
            raise SolidOpsError("Thicken failed: material past a tube's end that is not the bend's wall")
        if lip <= 1e-9:
            continue
        res = piece.cut(ring)
        if res.isNull() or not res.isValid() or len(res.Solids) != 1 \
                or abs(res.Volume - (piece.Volume - lip)) > 1e-6 * max(1.0, piece.Volume):
            raise SolidOpsError("Thicken failed: the bend's wall past a tube's end could not be cut off")
        piece = res
        piece = _merge_end_plane(piece, point, direction, r_out)
    return piece


def _end_ring(piece, point, direction, r_in, r_out, reach):
    """The ring r_in..r_out swept `reach` past the end plane, its seam in the half-plane of the tube's own seam
    vertex on the end circle (else the cut splits the end's circles at the ring's seam: two edges and two
    vertices Onshape doesn't have, RB186 8 9 3)."""
    def radial(q):
        w = q - point
        return w - direction * w.dot(direction)

    seam = [v.Point for v in piece.Vertexes
            if abs((v.Point - point).dot(direction)) <= 1e-7 and abs(radial(v.Point).Length - r_out) <= 1e-6]
    if seam:
        x = radial(seam[0])
        x.normalize()
        corners = [point + x * r_in, point + x * r_out, point + x * r_out + direction * reach,
                   point + x * r_in + direction * reach, point + x * r_in]
        ring = Part.Face(Part.makePolygon(corners)).revolve(point, direction, 360)
        if ring.isValid() and len(ring.Solids) == 1:
            return ring.Solids[0]
    return Part.makeCylinder(r_out, reach, point, direction).cut(Part.makeCylinder(r_in, reach, point, direction))


def _merge_end_plane(piece, point, direction, r_out):
    """The piece with its faces that lie in the tube's end plane P (through point, normal to direction) and
    near the end (within r_out of point) rebuilt as one plane face on their outer boundary. The lip's root
    cuts the tube's end cap across its width before the clip, so the clip leaves the cap a C of OCC's planar
    B-spline and the cut face the plane notch that closes it: one face in Onshape. Taken only when the result
    is one valid solid of the same volume with every other face still there; else refused (never a face too
    many in silence)."""
    F = piece.Faces

    def in_p(f, tol=1e-7):
        pts = [v.Point for v in f.Vertexes] + [q for e in f.Edges if not e.Degenerated for q in e.discretize(8)]
        try:
            u0, u1, v0, v1 = f.ParameterRange
            pts.append(f.valueAt(0.5 * (u0 + u1), 0.5 * (v0 + v1)))
        except Exception:
            pass
        return all(abs((q - point).dot(direction)) <= tol and (q - point).Length <= r_out + 1e-6 for q in pts)

    group = [k for k, f in enumerate(F) if in_p(f)]
    loose = [k for k, f in enumerate(F) if in_p(f, 1e-4 * max(1.0, r_out))]
    if loose != group:
        # a face nearly in P that the exact test misses would stay a face too many in silence (review
        # pr1223otw-r1, I-S1)
        raise SolidOpsError("Thicken failed: a tube's end cap could not be made one face after the cut")
    if len(group) < 2:
        return piece
    edges = []
    for k in group:
        for e in F[k].Edges:
            if e.isSeam(F[k]):
                continue
            hit = [x for x in edges if x[0].isSame(e)]
            if hit:
                hit[0][1] += 1
            else:
                edges.append([e, 1])
    rim = [e for e, c in edges if c == 1]
    try:
        wires = [Part.Wire(es) for es in Part.sortEdges(rim)]
        if not wires or any(not w.isClosed() for w in wires):
            raise ValueError("open rim")
        wires.sort(key=lambda w: -Part.Face(w).Area)
        first = F[group[0]]
        n = _oriented_normal(first)
        axis = App.Vector(direction)
        if axis.dot(n) < 0:
            axis = -axis
        nf = Part.Face(Part.Plane(point, axis), wires[0])
        if len(wires) > 1:
            nf.cutHoles(wires[1:])
        if _oriented_normal(nf).dot(n) < 0:
            nf.reverse()
        area = sum(F[k].Area for k in group)
        if not nf.isValid() or abs(nf.Area - area) > TOL * max(1.0, area):
            raise ValueError("face")
        names = [m for m in (piece.getElementMappedName("Face%d" % (k + 1)) for k in group) if m]
        res = piece.replaceShape([(first, nf)])
        removed = [F[k] for k in group[1:]]
        gone = [g for f in removed for g in res.Faces if g.isSame(f) or g.isPartner(f)]
        if len(gone) != len(removed):
            raise ValueError("removal")
        res = res.removeShape(gone)
        if (res.isNull() or not res.isValid() or len(res.Solids) != 1
                or len(res.Faces) != len(F) - len(removed)
                or abs(res.Volume - piece.Volume) > 1e-6 * max(1.0, piece.Volume)):
            raise ValueError("result")
        k = next(i for i, g in enumerate(res.Faces) if in_p(g) and abs(g.Area - area) <= TOL * max(1.0, area))
        for j, name in enumerate(names):
            res.setElementName(element="Face%d" % (k + 1), name=name, overwrite=(j == 0))
    except Exception:
        raise SolidOpsError("Thicken failed: the tube's end could not be made one face after its lip was cut off")
    return res


def thicken_tool(faces, t1, t2):
    """Solid thickened from the faces: t1 along each face's normal, t2 against it."""
    if t1 < 0 or t2 < 0:
        raise SolidOpsError("Thickness must not be negative")
    if t1 + t2 <= TOL:
        raise SolidOpsError("Thickness is zero")
    pieces = []
    for group in _components(faces):
        infos = [_revolved_circle(f) for f in group]
        if any(i is not None and _reaches_axis(i, t1, t2) for i in infos):
            # a bend's ring reaches its axis: the whole-sheet offset is a spindle torus there, which
            # throws or folds over itself while still passing as valid (Onshape TK1-TK4 fill it to the axis)
            clips = _leg_end_plan(group, infos, t1, t2)
            pieces.append(_clip_leg_ends(_thicken_per_face(group, infos, t1, t2), clips))
            continue
        surf = _as_surface(group)
        try:
            pieces.append(_sheet_piece(surf, t1, t2))
        except SolidOpsError:
            # a smooth sheet with a full-turn cylinder face (a bore's leg): OCC's whole-sheet offset can come out
            # invalid on it (brief 2: a leg with a degree-1 B-spline seam and an oblique end). Its pieces built face
            # by face, each checked, fused and checked again (_thicken_per_face) are the same solid; where that
            # path refuses too, its own error stands
            if not (_has_full_cylinder(group) and _tangent_joins(group)):  # else the whole-sheet error stands
                raise
            clips = _leg_end_plan(group, infos, t1, t2)
            pieces.append(_clip_leg_ends(_thicken_per_face(group, infos, t1, t2), clips))
    tool = pieces[0]
    if len(pieces) > 1:
        tool = pieces[0].fuse(pieces[1:])
    tool = _merge_split_walls(_merge_split_caps(_plane_caps(tool), faces), faces)
    _check_edges(tool)
    return tool


def offset_surface(faces, distance):
    """Sheets offset along the face normals; adjacent faces become one sheet, extended to meet
    (a sharp edge, as Onshape); zero is a copy."""
    out = []
    for group in _components(faces):
        surf = _as_surface(group)
        if abs(distance) <= TOL:
            out.append(surf.copy())
            continue
        try:
            res = surf.makeOffsetShape(distance, TOL, False, False, 0, 2 if len(group) > 1 else 0)  # join: intersection
        except Exception as e:
            raise SolidOpsError("Offset surface failed: %s" % e)
        _check_offset(surf, res, "Offset surface")
        if res.Area <= TOL:
            raise SolidOpsError("Offset surface failed: the result has no area")
        out.append(res)
    if len(out) == 1:
        return out[0]
    return Part.makeCompound(out)


def scale_matrix(point, sx, sy, sz):
    return App.Matrix(
        sx, 0, 0, (1 - sx) * point.x,
        0, sy, 0, (1 - sy) * point.y,
        0, 0, sz, (1 - sz) * point.z,
        0, 0, 0, 1,
    )


def scale_shape(shape, point, sx, sy, sz):
    """Scale about point, keeping the source's element names (mapShapes by index)."""
    res = shape.copy()
    res.transformShape(scale_matrix(point, sx, sy, sz), False, True)
    pairs = []
    for kind, prefix in (("Faces", "Face"), ("Edges", "Edge"), ("Vertexes", "Vertex")):
        for i in range(len(getattr(shape, kind))):
            name = "%s%d" % (prefix, i + 1)
            pairs.append((shape.getElement(name), res.getElement(name)))
    mapped = res.copy()
    try:
        mapped.mapShapes([], pairs, "SCL")
    except Exception:
        return res
    return mapped if len(mapped.ElementMap) else res


def _set_shape(obj, shape):
    """Give obj the shape where it lies. During a recompute Part::Feature replaces the shape's own
    location with the feature's Placement (PartFeature.cpp, onChanged), so a copy of a placed shape
    (a Pad on the XZ plane) would move: the location becomes the Placement first (SO1, SO2)."""
    obj.Placement = shape.Placement
    obj.Shape = shape


def _base_shape(obj):
    base = obj.BaseFeature
    if base is None:
        return None
    shape = base.Shape
    if shape is None or shape.isNull():
        return None
    return shape


# ---------------------------------------------------------------- proxies


class _Proxy:
    def __init__(self, obj):
        obj.Proxy = self

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def onDocumentRestored(self, obj):
        pass


class Thicken(_Proxy):
    """Thicken faces or surfaces into a solid, on one or both sides; New / Add / Remove."""

    def __init__(self, obj):
        super().__init__(obj)
        obj.Operation = ["Union", "Subtraction", "Common"]
        obj.Operation = "Union"
        obj.addProperty("App::PropertyLinkSubListGlobal", "Base", "Thicken", "Faces or surfaces to thicken")
        obj.addProperty("App::PropertyLength", "Thickness1", "Thicken", "Thickness along the face normal")
        obj.addProperty("App::PropertyLength", "Thickness2", "Thicken", "Thickness against the face normal")
        obj.addProperty("App::PropertyBool", "Flip", "Thicken", "Opposite direction: Thickness 1 against the face normal")
        obj.addProperty("App::PropertyBool", "Midplane", "Thicken", "Thicken on both sides, half of Thickness each")
        obj.addProperty("App::PropertyLength", "Thickness", "Thicken", "Total thickness for Midplane")
        obj.Thickness1 = 5.0  # Onshape's defaults
        obj.Thickness2 = 0.0
        obj.Thickness = 5.0

    def execute(self, obj):
        faces = _resolve_faces(obj)
        if obj.Midplane:
            t1 = t2 = obj.Thickness.Value / 2
        elif obj.Flip:
            t1, t2 = obj.Thickness2.Value, obj.Thickness1.Value
        else:
            t1, t2 = obj.Thickness1.Value, obj.Thickness2.Value
        tool = thicken_tool(faces, t1, t2)
        obj.AddSubShape = tool
        base = _base_shape(obj)
        op = obj.Operation
        if base is None:
            if op != "Union":
                raise SolidOpsError(
                    "No merge scope selected. Nothing to %s: a Remove needs a part before it"
                    % ("cut" if op == "Subtraction" else "intersect")
                )
            _set_shape(obj, tool)
            return
        if op == "Union":
            res = base.fuse(tool)
        elif op == "Subtraction":
            res = base.cut(tool)
        else:
            res = base.common(tool)
        if res.isNull() or not res.Solids:
            raise SolidOpsError("The result has no solid")
        if obj.Refine and op != "Common":
            res = res.removeSplitter()
        _set_shape(obj, res)


class Scale(_Proxy):
    """Scale the part before it about a point: uniform or per axis."""

    def __init__(self, obj):
        super().__init__(obj)
        obj.addProperty("App::PropertyBool", "Uniform", "Scale", "One factor for all axes")
        obj.addProperty("App::PropertyFloat", "Factor", "Scale", "Scale factor")
        obj.addProperty("App::PropertyFloat", "FactorX", "Scale", "Scale factor along X")
        obj.addProperty("App::PropertyFloat", "FactorY", "Scale", "Scale factor along Y")
        obj.addProperty("App::PropertyFloat", "FactorZ", "Scale", "Scale factor along Z")
        obj.addProperty("App::PropertyVector", "Point", "Scale", "Scale about this point")
        obj.Uniform = True
        obj.Factor = obj.FactorX = obj.FactorY = obj.FactorZ = 1.0

    def execute(self, obj):
        base = _base_shape(obj)
        if base is None:
            raise SolidOpsError("Nothing to scale: Scale needs a part before it in its Body")
        if obj.Uniform:
            sx = sy = sz = obj.Factor
        else:
            sx, sy, sz = obj.FactorX, obj.FactorY, obj.FactorZ
        if min(sx, sy, sz) < SCALE_MIN or max(sx, sy, sz) > SCALE_MAX:
            raise SolidOpsError("Scale factor must be between %g and %g" % (SCALE_MIN, SCALE_MAX))
        _set_shape(obj, scale_shape(base, obj.Point, sx, sy, sz))


class OffsetSurface(_Proxy):
    """Offset faces or surfaces by a distance (a sheet; the faces keep their connections)."""

    def __init__(self, obj):
        super().__init__(obj)
        obj.addProperty("App::PropertyLinkSubListGlobal", "Base", "Offset", "Faces or surfaces to offset")
        obj.addProperty("App::PropertyDistance", "Distance", "Offset", "Offset along the face normal")
        obj.addProperty("App::PropertyBool", "Flip", "Offset", "Offset against the face normal")
        obj.Distance = 5.0  # Onshape's default

    def execute(self, obj):
        faces = _resolve_faces(obj)
        if obj.Distance.Value < 0:
            raise SolidOpsError("Offset distance must not be negative: use Flip to offset the other way")
        d = obj.Distance.Value * (-1 if obj.Flip else 1)
        _set_shape(obj, offset_surface(faces, d))


# ---------------------------------------------------------------- creation (no GUI)


def make_thicken(body, base_links, t1=5.0, t2=0.0, operation="Union", name="Thicken"):
    obj = body.Document.addObject("PartDesign::FeatureAdditivePython", name)
    Thicken(obj)
    obj.Base = base_links
    obj.Thickness1 = t1
    obj.Thickness2 = t2
    obj.Operation = operation
    body.addObject(obj)
    return obj


def make_scale(body, point=None, factor=1.0, factors=None, name="Scale"):
    obj = body.Document.addObject("PartDesign::FeaturePython", name)
    Scale(obj)
    obj.Point = point or App.Vector()
    if factors is None:
        obj.Uniform = True
        obj.Factor = factor
    else:
        obj.Uniform = False
        obj.FactorX, obj.FactorY, obj.FactorZ = factors
    body.addObject(obj)
    return obj


def make_offset_surface(body, base_links, distance=5.0, flip=False, name="OffsetSurface"):
    obj = body.Document.addObject("PartDesign::FeaturePython", name)
    OffsetSurface(obj)
    obj.Base = base_links
    obj.Distance = distance
    obj.Flip = flip
    body.addObject(obj)
    return obj
