// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <limits>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <thread>
#include <unordered_map>

#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_Copy.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepGProp.hxx>
#include <BRepMesh_IncrementalMesh.hxx>
#include <BRepTools.hxx>
#include <BRepTopAdaptor_FClass2d.hxx>
#include <BRep_Tool.hxx>
#include <Bnd_Box.hxx>
#include <ElSLib.hxx>
#include <Extrema_ExtPC.hxx>
#include <GProp_GProps.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_BezierCurve.hxx>
#include <Geom_Circle.hxx>
#include <Geom_ConicalSurface.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_Ellipse.hxx>
#include <Geom_Line.hxx>
#include <Geom_Plane.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <Geom_SphericalSurface.hxx>
#include <Geom_SurfaceOfLinearExtrusion.hxx>
#include <Geom_SurfaceOfRevolution.hxx>
#include <Geom_ToroidalSurface.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <Poly_Triangulation.hxx>
#include <Precision.hxx>
#include <ShapeAnalysis_Edge.hxx>
#include <ShapeAnalysis_Surface.hxx>
#include <Standard_Failure.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Shape.hxx>
#include <TopoDS_Vertex.hxx>
#include <gp_Ax3.hxx>
#include <gp_Pnt.hxx>
#include <gp_Vec.hxx>
#include <gp_XYZ.hxx>

#include <Base/DocFileWorkers.h>

#include "MassProperties.h"
#include "SameBody.h"

using namespace Part;

namespace
{

using Clock = std::chrono::steady_clock;

// Positions with no common step, so that a regular wave can't hide between them
constexpr std::array<double, 7> curveAt
    {0.0, 0.1127016654, 0.2928932188, 0.4831596913, 0.7320508076, 0.9341640786, 1.0};
constexpr std::array<double, 5> faceAt
    {0.0729490169, 0.3090169944, 0.4912372435, 0.6619037897, 0.9114378278};
constexpr double spanAt = 0.3819660113;

// ---------------------------------------------------------------------------------------------
// The elements both shapes have alike. What is missed here is only sampled, so a doubt counts as
// "not alike"; what is called alike is not looked at again, so it has to be so: the same surface,
// looking the same way, inside the same directed edges.

enum class CurveKind
{
    Unknown,
    Degenerate,
    Line,
    Arc,  // of a circle or an ellipse: five points at even parameters determine it
    Spline
};

struct EdgeRecord
{
    TopoDS_Edge edge;
    CurveKind kind = CurveKind::Unknown;
    bool simple = false;
    TopAbs_Orientation orientation = TopAbs_FORWARD;
    std::array<gp_XYZ, 5> points;
    Handle(Geom_BSplineCurve) spline;
    double first = 0.0;
    double last = 0.0;
};

struct FaceRecord
{
    TopoDS_Face face;
    Handle(Geom_Surface) surface;
    std::vector<EdgeRecord> edges;
    bool comparable = true;
};

Handle(Geom_Surface) untrimmed(Handle(Geom_Surface) surface)
{
    while (!surface.IsNull() && surface->IsKind(STANDARD_TYPE(Geom_RectangularTrimmedSurface))) {
        surface = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface)->BasisSurface();
    }
    return surface;
}

Handle(Geom_Curve) untrimmed(Handle(Geom_Curve) curve)
{
    while (!curve.IsNull() && curve->IsKind(STANDARD_TYPE(Geom_TrimmedCurve))) {
        curve = Handle(Geom_TrimmedCurve)::DownCast(curve)->BasisCurve();
    }
    return curve;
}

EdgeRecord recordOf(const TopoDS_Edge& edge)
{
    EdgeRecord r;
    r.edge = edge;
    r.orientation = edge.Orientation();
    if (BRep_Tool::Degenerated(edge)) {
        const TopoDS_Vertex vertex = TopExp::FirstVertex(edge);
        if (!vertex.IsNull()) {
            r.points.fill(BRep_Tool::Pnt(vertex).XYZ());
            r.kind = CurveKind::Degenerate;
        }
        return r;
    }
    const Handle(Geom_Curve) curve = untrimmed(BRep_Tool::Curve(edge, r.first, r.last));
    if (curve.IsNull() || Precision::IsInfinite(r.first) || Precision::IsInfinite(r.last)) {
        return r;
    }
    if (curve->IsKind(STANDARD_TYPE(Geom_Line))) {
        r.kind = CurveKind::Line;
        r.simple = true;
    }
    else if (curve->IsKind(STANDARD_TYPE(Geom_Circle)) || curve->IsKind(STANDARD_TYPE(Geom_Ellipse))) {
        r.kind = CurveKind::Arc;
        r.simple = true;
    }
    else if (curve->IsKind(STANDARD_TYPE(Geom_BSplineCurve))) {
        r.kind = CurveKind::Spline;
        r.spline = Handle(Geom_BSplineCurve)::DownCast(curve);
    }
    for (size_t i = 0; i < r.points.size(); ++i) {
        r.points[i] = curve->Value(r.first + 0.25 * double(i) * (r.last - r.first)).XYZ();
    }
    return r;
}

bool close(double a, double b, double eps)
{
    return std::abs(a - b) <= eps;
}

bool close(const gp_XYZ& a, const gp_XYZ& b, double eps)
{
    return close(a.X(), b.X(), eps) && close(a.Y(), b.Y(), eps) && close(a.Z(), b.Z(), eps);
}

// Parameters, directions and weights have no length: they are compared far below any tolerance
constexpr double numberEps = 1e-11;

bool sameNumber(double a, double b)
{
    return close(a, b, numberEps * std::max({1.0, std::abs(a), std::abs(b)}));
}

bool sameSpline(const Handle(Geom_BSplineCurve) & a, const Handle(Geom_BSplineCurve) & b, double eps)
{
    if (a->Degree() != b->Degree() || a->NbPoles() != b->NbPoles() || a->NbKnots() != b->NbKnots()
        || a->IsPeriodic() != b->IsPeriodic()) {
        return false;
    }
    for (int i = 1; i <= a->NbKnots(); ++i) {
        if (a->Multiplicity(i) != b->Multiplicity(i) || !sameNumber(a->Knot(i), b->Knot(i))) {
            return false;
        }
    }
    for (int i = 1; i <= a->NbPoles(); ++i) {
        if (!close(a->Pole(i).XYZ(), b->Pole(i).XYZ(), eps) || !sameNumber(a->Weight(i), b->Weight(i))) {
            return false;
        }
    }
    return true;
}

bool sameAxes(const gp_Ax2& a, const gp_Ax2& b, double eps)
{
    return close(a.Location().XYZ(), b.Location().XYZ(), eps)
        && close(a.Direction().XYZ(), b.Direction().XYZ(), numberEps)
        && close(a.XDirection().XYZ(), b.XDirection().XYZ(), numberEps);
}

// The basis curve of an extrusion or a revolution: the same curve with the same parameters
bool sameBasis(const Handle(Geom_Curve) & one, const Handle(Geom_Curve) & other, double eps)
{
    const Handle(Geom_Curve) a = untrimmed(one);
    const Handle(Geom_Curve) b = untrimmed(other);
    if (a.IsNull() || b.IsNull() || a->DynamicType() != b->DynamicType()) {
        return false;
    }
    if (const auto line = Handle(Geom_Line)::DownCast(a)) {
        const gp_Ax1 p = line->Position();
        const gp_Ax1 q = Handle(Geom_Line)::DownCast(b)->Position();
        return close(p.Location().XYZ(), q.Location().XYZ(), eps)
            && close(p.Direction().XYZ(), q.Direction().XYZ(), numberEps);
    }
    if (const auto circle = Handle(Geom_Circle)::DownCast(a)) {
        const auto second = Handle(Geom_Circle)::DownCast(b);
        return close(circle->Radius(), second->Radius(), eps)
            && sameAxes(circle->Position(), second->Position(), eps);
    }
    if (const auto ellipse = Handle(Geom_Ellipse)::DownCast(a)) {
        const auto second = Handle(Geom_Ellipse)::DownCast(b);
        return close(ellipse->MajorRadius(), second->MajorRadius(), eps)
            && close(ellipse->MinorRadius(), second->MinorRadius(), eps)
            && sameAxes(ellipse->Position(), second->Position(), eps);
    }
    if (const auto spline = Handle(Geom_BSplineCurve)::DownCast(a)) {
        return sameSpline(spline, Handle(Geom_BSplineCurve)::DownCast(b), eps);
    }
    return false;
}

bool sameEdge(const EdgeRecord& a, const EdgeRecord& b, double eps, bool directed)
{
    if (a.kind != b.kind || a.kind == CurveKind::Unknown) {
        return false;
    }
    const bool along = a.orientation == b.orientation;
    if (directed) {
        const auto twoSided = [](TopAbs_Orientation o) {
            return o == TopAbs_INTERNAL || o == TopAbs_EXTERNAL;
        };
        if ((twoSided(a.orientation) || twoSided(b.orientation)) && !along) {
            return false;
        }
    }
    const auto points = [&](bool forward) {
        for (size_t i = 0; i < a.points.size(); ++i) {
            if (!close(a.points[i], b.points[forward ? i : a.points.size() - 1 - i], eps)) {
                return false;
            }
        }
        return true;
    };
    if (a.kind == CurveKind::Degenerate) {
        return points(true);
    }
    if (a.kind == CurveKind::Spline) {
        return (along || !directed) && points(true) && sameNumber(a.first, b.first)
            && sameNumber(a.last, b.last) && sameSpline(a.spline, b.spline, eps);
    }
    return directed ? points(along) : points(true) || points(false);
}

// Two surfaces that carry the same points and look the same way (outward, with the face's side)
bool sameSurface(const FaceRecord& a, const FaceRecord& b, double eps)
{
    if (a.surface->DynamicType() != b.surface->DynamicType()) {
        return false;
    }
    const bool ra = a.face.Orientation() == TopAbs_REVERSED;
    const bool rb = b.face.Orientation() == TopAbs_REVERSED;
    if (const auto one = Handle(Geom_ElementarySurface)::DownCast(a.surface)) {
        const auto two = Handle(Geom_ElementarySurface)::DownCast(b.surface);
        const gp_Ax3 p = one->Position();
        const gp_Ax3 q = two->Position();
        const gp_XYZ between = q.Location().XYZ() - p.Location().XYZ();
        const gp_XYZ dir = p.Direction().XYZ();
        const bool sense = (p.Direct() != ra) == (q.Direct() != rb);
        const bool sameWay = close(dir, q.Direction().XYZ(), numberEps);
        const bool parallel = sameWay || close(dir, q.Direction().Reversed().XYZ(), numberEps);
        if (!parallel) {
            // A sphere has no direction
            if (!a.surface->IsKind(STANDARD_TYPE(Geom_SphericalSurface))) {
                return false;
            }
        }
        const auto onAxis = [&] {
            return close(between - dir * between.Dot(dir), gp_XYZ(0, 0, 0), eps);
        };
        if (a.surface->IsKind(STANDARD_TYPE(Geom_Plane))) {
            return close(between.Dot(dir), 0.0, eps) && (sameWay ? sense : !sense);
        }
        if (!sense) {
            return false;
        }
        if (const auto cylinder = Handle(Geom_CylindricalSurface)::DownCast(a.surface)) {
            return onAxis()
                && close(cylinder->Radius(), Handle(Geom_CylindricalSurface)::DownCast(b.surface)->Radius(), eps);
        }
        if (const auto cone = Handle(Geom_ConicalSurface)::DownCast(a.surface)) {
            const auto second = Handle(Geom_ConicalSurface)::DownCast(b.surface);
            return sameWay && onAxis() && sameNumber(cone->SemiAngle(), second->SemiAngle())
                && close(
                       cone->RefRadius() + between.Dot(dir) * std::tan(cone->SemiAngle()),
                       second->RefRadius(),
                       eps
                );
        }
        if (const auto sphere = Handle(Geom_SphericalSurface)::DownCast(a.surface)) {
            return close(between, gp_XYZ(0, 0, 0), eps)
                && close(sphere->Radius(), Handle(Geom_SphericalSurface)::DownCast(b.surface)->Radius(), eps);
        }
        if (const auto torus = Handle(Geom_ToroidalSurface)::DownCast(a.surface)) {
            const auto second = Handle(Geom_ToroidalSurface)::DownCast(b.surface);
            return close(between, gp_XYZ(0, 0, 0), eps)
                && close(torus->MajorRadius(), second->MajorRadius(), eps)
                && close(torus->MinorRadius(), second->MinorRadius(), eps);
        }
        return false;
    }
    if (ra != rb) {
        return false;
    }
    if (const auto one = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(a.surface)) {
        const auto two = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(b.surface);
        return close(one->Direction().XYZ(), two->Direction().XYZ(), numberEps)
            && sameBasis(one->BasisCurve(), two->BasisCurve(), eps);
    }
    if (const auto one = Handle(Geom_SurfaceOfRevolution)::DownCast(a.surface)) {
        const auto two = Handle(Geom_SurfaceOfRevolution)::DownCast(b.surface);
        return close(one->Axis().Location().XYZ(), two->Axis().Location().XYZ(), eps)
            && close(one->Axis().Direction().XYZ(), two->Axis().Direction().XYZ(), numberEps)
            && sameBasis(one->BasisCurve(), two->BasisCurve(), eps);
    }
    if (const auto one = Handle(Geom_BSplineSurface)::DownCast(a.surface)) {
        const auto two = Handle(Geom_BSplineSurface)::DownCast(b.surface);
        if (one->UDegree() != two->UDegree() || one->VDegree() != two->VDegree()
            || one->NbUPoles() != two->NbUPoles() || one->NbVPoles() != two->NbVPoles()
            || one->NbUKnots() != two->NbUKnots() || one->NbVKnots() != two->NbVKnots()
            || one->IsUPeriodic() != two->IsUPeriodic() || one->IsVPeriodic() != two->IsVPeriodic()) {
            return false;
        }
        for (int i = 1; i <= one->NbUKnots(); ++i) {
            if (one->UMultiplicity(i) != two->UMultiplicity(i) || !sameNumber(one->UKnot(i), two->UKnot(i))) {
                return false;
            }
        }
        for (int i = 1; i <= one->NbVKnots(); ++i) {
            if (one->VMultiplicity(i) != two->VMultiplicity(i) || !sameNumber(one->VKnot(i), two->VKnot(i))) {
                return false;
            }
        }
        for (int i = 1; i <= one->NbUPoles(); ++i) {
            for (int j = 1; j <= one->NbVPoles(); ++j) {
                if (!close(one->Pole(i, j).XYZ(), two->Pole(i, j).XYZ(), eps)
                    || !sameNumber(one->Weight(i, j), two->Weight(i, j))) {
                    return false;
                }
            }
        }
        return true;
    }
    return false;
}

bool sameFace(const FaceRecord& a, const FaceRecord& b, double eps)
{
    const size_t n = a.edges.size();
    if (!a.comparable || !b.comparable || n != b.edges.size() || !sameSurface(a, b, eps)) {
        return false;
    }
    std::vector<char> used(n, 0);
    size_t shift = 0;  // the wires mostly run in the same order, perhaps from another edge
    for (size_t i = 0; i < n; ++i) {
        bool found = false;
        for (size_t k = 0; k < n && !found; ++k) {
            const size_t j = (i + shift + k) % n;
            if (!used[j] && sameEdge(a.edges[i], b.edges[j], eps, true)) {
                used[j] = 1;
                shift += k;
                found = true;
            }
        }
        if (!found) {
            return false;
        }
    }
    return true;
}

// Equal elements get the same key, but for a coordinate on a cell's rim: such a pair is sampled
uint64_t keyOf(uint64_t seed, const gp_XYZ& sum)
{
    constexpr double cell = 1.0471975512e-5;  // no round number: sizes are
    uint64_t key = seed;
    for (const double c : {sum.X(), sum.Y(), sum.Z()}) {
        key = (key ^ static_cast<uint64_t>(std::llround(c / cell))) * 1099511628211ULL;
        key ^= key >> 29;
    }
    return key;
}

gp_XYZ sumOf(const EdgeRecord& edge)
{
    gp_XYZ sum(0, 0, 0);
    for (const auto& p : edge.points) {
        sum += p;
    }
    return sum;
}

uint64_t keyOf(const EdgeRecord& edge)
{
    return keyOf(static_cast<uint64_t>(edge.kind), sumOf(edge));
}

uint64_t keyOf(const FaceRecord& face)
{
    gp_XYZ sum(0, 0, 0);
    for (const auto& edge : face.edges) {
        sum += sumOf(edge);
    }
    return keyOf(1000 + face.edges.size(), sum);
}

template<class Record, class Same>
std::pair<std::vector<Record>, std::vector<Record>> leftOver(
    std::vector<Record> a,
    std::vector<Record> b,
    const Same& same
)
{
    std::unordered_map<uint64_t, std::vector<size_t>> index;
    index.reserve(b.size());
    for (size_t j = 0; j < b.size(); ++j) {
        index[keyOf(b[j])].push_back(j);
    }
    std::vector<char> matched(b.size(), 0);
    std::pair<std::vector<Record>, std::vector<Record>> rest;
    for (auto& mine : a) {
        const auto at = index.find(keyOf(mine));
        bool found = false;
        if (at != index.end()) {
            for (const size_t j : at->second) {
                if (!matched[j] && same(mine, b[j])) {
                    matched[j] = 1;
                    found = true;
                    break;
                }
            }
        }
        if (!found) {
            rest.first.push_back(std::move(mine));
        }
    }
    for (size_t j = 0; j < b.size(); ++j) {
        if (!matched[j]) {
            rest.second.push_back(std::move(b[j]));
        }
    }
    return rest;
}

// ---------------------------------------------------------------------------------------------
// The sample points of what is left

struct Sample
{
    gp_Pnt point;
    gp_Vec normal;  // outward; null: not known or not asked for
};

std::vector<double> perSpan(const std::vector<double>& knots, double a, double b)
{
    std::vector<double> at {a, b};
    for (const double k : knots) {
        at.push_back(std::clamp(k, a, b));
    }
    std::sort(at.begin(), at.end());
    std::vector<double> out;
    for (size_t i = 0; i + 1 < at.size(); ++i) {
        if (at[i + 1] - at[i] > 1e-12) {
            out.push_back(at[i] + spanAt * (at[i + 1] - at[i]));
        }
    }
    return out;
}

std::vector<double> knotsOf(const Handle(Geom_Curve) & curve)
{
    std::vector<double> knots;
    if (const auto spline = Handle(Geom_BSplineCurve)::DownCast(untrimmed(curve))) {
        for (int i = 1; i <= spline->NbKnots(); ++i) {
            knots.push_back(spline->Knot(i));
        }
    }
    return knots;
}

std::vector<Sample> samplesOf(const EdgeRecord& edge)
{
    std::vector<Sample> out;
    if (edge.kind == CurveKind::Degenerate) {
        return out;
    }
    const BRepAdaptor_Curve curve(edge.edge);  // on a surface where the edge has no 3D curve
    const double a = curve.FirstParameter();
    const double b = curve.LastParameter();
    for (const double t : curveAt) {
        out.push_back({curve.Value(a + t * (b - a)), {}});
    }
    if (!edge.simple) {
        std::vector<double> more;
        if (!edge.spline.IsNull()) {
            more = perSpan(knotsOf(edge.spline), a, b);
        }
        else {
            constexpr int parts = 20;
            for (int i = 0; i < parts; ++i) {
                more.push_back(a + (i + 0.38) * (b - a) / parts);
            }
        }
        for (const double t : more) {
            out.push_back({curve.Value(t), {}});
        }
    }
    return out;
}

/// One face to test points against, or to take points from. Used by one thread only.
class FaceTool
{
public:
    FaceTool(const TopoDS_Face& face, double limit)
        : face(face)
        , surface(untrimmed(BRep_Tool::Surface(face)))
        , elementary(Handle(Geom_ElementarySurface)::DownCast(surface))
    {
        const BRepAdaptor_Surface adaptor(face, false);
        const double tolerance = std::min(adaptor.UResolution(limit), adaptor.VResolution(limit));
        outline = std::make_unique<BRepTopAdaptor_FClass2d>(
            face,
            std::clamp(tolerance, Precision::PConfusion(), Precision::Confusion())
        );
    }

    bool inside(const gp_Pnt2d& uv) const
    {
        const TopAbs_State state = outline->Perform(uv);
        return state == TopAbs_IN || state == TopAbs_ON;
    }

    gp_Vec normalAt(const gp_Pnt2d& uv) const
    {
        gp_Pnt point;
        gp_Vec du;
        gp_Vec dv;
        surface->D1(uv.X(), uv.Y(), point, du, dv);
        gp_Vec normal = du.Crossed(dv);
        const double size = du.Magnitude() * dv.Magnitude();
        if (size <= gp::Resolution() || normal.Magnitude() <= 1e-9 * size) {
            return {};
        }
        normal.Normalize();
        return face.Orientation() == TopAbs_REVERSED ? normal.Reversed() : normal;
    }

    gp_Pnt2d parameters(const gp_Pnt& p)
    {
        double u = 0.0;
        double v = 0.0;
        if (const auto plane = Handle(Geom_Plane)::DownCast(elementary)) {
            ElSLib::Parameters(plane->Pln(), p, u, v);
        }
        else if (const auto cylinder = Handle(Geom_CylindricalSurface)::DownCast(elementary)) {
            ElSLib::Parameters(cylinder->Cylinder(), p, u, v);
        }
        else if (const auto cone = Handle(Geom_ConicalSurface)::DownCast(elementary)) {
            ElSLib::Parameters(cone->Cone(), p, u, v);
        }
        else if (const auto sphere = Handle(Geom_SphericalSurface)::DownCast(elementary)) {
            ElSLib::Parameters(sphere->Sphere(), p, u, v);
        }
        else if (const auto torus = Handle(Geom_ToroidalSurface)::DownCast(elementary)) {
            ElSLib::Parameters(torus->Torus(), p, u, v);
        }
        else {
            if (!analysis) {
                analysis = std::make_unique<ShapeAnalysis_Surface>(surface);
            }
            return analysis->ValueOfUV(p, Precision::Confusion());
        }
        return {u, v};
    }

    /// The distance where the point lies on the face by its surface and outline; turned: it does,
    /// but the face looks the other way there
    std::optional<double> on(const Sample& sample, double limit, bool& turned)
    {
        const gp_Pnt2d uv = parameters(sample.point);
        const double distance = surface->Value(uv.X(), uv.Y()).Distance(sample.point);
        if (!(distance <= limit) || !inside(uv)) {
            return {};
        }
        if (sample.normal.SquareMagnitude() > 0.0 && normalAt(uv).Dot(sample.normal) < 0.0) {
            turned = true;
            return {};
        }
        return distance;
    }

    std::vector<Sample> samples()
    {
        double u0 = 0.0;
        double u1 = 0.0;
        double v0 = 0.0;
        double v1 = 0.0;
        BRepTools::UVBounds(face, u0, u1, v0, v1);
        std::vector<gp_Pnt2d> at;
        const auto grid = [&at](const std::vector<double>& us, const std::vector<double>& vs) {
            for (const double u : us) {
                for (const double v : vs) {
                    at.emplace_back(u, v);
                }
            }
        };
        const auto spread = [](double a, double b, const auto& parts) {
            std::vector<double> out;
            for (const double t : parts) {
                out.push_back(a + t * (b - a));
            }
            return out;
        };
        grid(spread(u0, u1, faceAt), spread(v0, v1, faceAt));
        bool meshed = false;
        if (elementary.IsNull()) {
            // So that a change inside one face can't sit between the points
            if (const auto spline = Handle(Geom_BSplineSurface)::DownCast(surface)) {
                std::vector<double> us;
                std::vector<double> vs;
                for (int i = 1; i <= spline->NbUKnots(); ++i) {
                    us.push_back(spline->UKnot(i));
                }
                for (int i = 1; i <= spline->NbVKnots(); ++i) {
                    vs.push_back(spline->VKnot(i));
                }
                grid(perSpan(us, u0, u1), perSpan(vs, v0, v1));
            }
            else if (const auto extrusion = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(surface)) {
                constexpr std::array<double, 2> two {0.2763932023, 0.7236067977};
                const auto knots = knotsOf(extrusion->BasisCurve());
                meshed = knots.empty();
                grid(perSpan(knots, u0, u1), spread(v0, v1, two));
            }
            else if (const auto revolution = Handle(Geom_SurfaceOfRevolution)::DownCast(surface)) {
                const auto knots = knotsOf(revolution->BasisCurve());
                meshed = knots.empty();
                grid(spread(u0, u1, faceAt), perSpan(knots, v0, v1));
            }
            else {
                meshed = true;
            }
        }
        std::vector<Sample> out;
        for (const auto& uv : at) {
            if (inside(uv)) {
                out.push_back({surface->Value(uv.X(), uv.Y()), normalAt(uv)});
            }
        }
        if (out.empty() || meshed) {
            // A thin face can have no point of the grid inside
            fromMesh(meshed, out);
        }
        return out;
    }

private:
    void fromMesh(bool all, std::vector<Sample>& out)
    {
        double deflection = 0.1;
        if (all) {
            Bnd_Box box;
            BRepBndLib::Add(face, box, false);
            deflection = box.IsVoid() ? deflection : std::max(0.002 * std::sqrt(box.SquareExtent()), 1e-4);
        }
        // On a narrow curved face the middle of a coarse triangle can lie beside the face
        constexpr int tries = 5;
        for (int i = 0; i < tries && !fromMesh(deflection, all, out); ++i) {
            deflection /= 10.0;
        }
    }

    bool fromMesh(double deflection, bool all, std::vector<Sample>& out)
    {
        // On a copy: the shape itself must not get another mesh
        const TopoDS_Shape copy = BRepBuilderAPI_Copy(face, false, false).Shape();
        BRepMesh_IncrementalMesh(copy, deflection);
        TopLoc_Location location;
        const auto mesh = BRep_Tool::Triangulation(TopoDS::Face(copy), location);
        if (mesh.IsNull()) {
            return false;
        }
        constexpr int few = 5;
        const int step = all ? 1 : std::max(mesh->NbTriangles() / few, 1);
        int found = 0;
        for (int first = 1; first <= step; ++first) {
            for (int i = first; i <= mesh->NbTriangles() && (all || found < few); i += step) {
                int a = 0;
                int b = 0;
                int c = 0;
                mesh->Triangle(i).Get(a, b, c);
                gp_XYZ middle = mesh->Node(a).XYZ() + mesh->Node(b).XYZ() + mesh->Node(c).XYZ();
                middle /= 3.0;
                const gp_Pnt2d uv = parameters(gp_Pnt(middle).Transformed(location.Transformation()));
                if (inside(uv)) {
                    out.push_back({surface->Value(uv.X(), uv.Y()), normalAt(uv)});
                    ++found;
                }
            }
        }
        return found > 0;
    }

    TopoDS_Face face;
    Handle(Geom_Surface) surface;
    Handle(Geom_ElementarySurface) elementary;
    std::unique_ptr<BRepTopAdaptor_FClass2d> outline;
    std::unique_ptr<ShapeAnalysis_Surface> analysis;
};

double distanceTo(const TopoDS_Shape& target, const gp_Pnt& p)
{
    BRepExtrema_DistShapeShape extrema(BRepBuilderAPI_MakeVertex(p).Vertex(), target);
    return extrema.IsDone() ? extrema.Value() : std::numeric_limits<double>::infinity();
}

double distanceToEdge(const TopoDS_Edge& edge, const gp_Pnt& p)
{
    const BRepAdaptor_Curve curve(edge);
    double best = std::min(
        p.Distance(curve.Value(curve.FirstParameter())),
        p.Distance(curve.Value(curve.LastParameter()))
    );
    const Extrema_ExtPC extrema(p, curve);
    if (!extrema.IsDone()) {
        return std::min(best, distanceTo(edge, p));
    }
    for (int i = 1; i <= extrema.NbExt(); ++i) {
        best = std::min(best, std::sqrt(extrema.SquareDistance(i)));
    }
    return best;
}

// ---------------------------------------------------------------------------------------------
// One pair of shapes

struct Box
{
    std::array<double, 6> at {};

    explicit Box(const TopoDS_Shape& shape, double margin)
    {
        Bnd_Box box;
        BRepBndLib::Add(shape, box, false);
        if (!box.IsVoid()) {
            box.Enlarge(margin);
            box.Get(at[0], at[1], at[2], at[3], at[4], at[5]);
        }
    }
    double unlike(const Box& other) const
    {
        double sum = 0.0;
        for (size_t i = 0; i < at.size(); ++i) {
            sum += std::abs(at[i] - other.at[i]);
        }
        return sum;
    }
    double distance(const gp_Pnt& p) const
    {
        double sum = 0.0;
        for (int i = 0; i < 3; ++i) {
            const double c = p.Coord(i + 1);
            const double d = std::max({at[i] - c, c - at[i + 3], 0.0});
            sum += d * d;
        }
        return std::sqrt(sum);
    }
};

/// Elements of both shapes that have to cover each other
struct Group
{
    const char* name = "";
    bool faces = false;
    std::array<std::vector<FaceRecord>, 2> face;
    std::array<std::vector<EdgeRecord>, 2> edge;
    std::array<std::vector<Box>, 2> box;
    std::array<std::vector<double>, 2> measure;

    size_t size(int side) const
    {
        return faces ? face[side].size() : edge[side].size();
    }
};

struct Pair
{
    std::array<TopoDS_Shape, 2> shape;
    double absolute = 0.0;
    double relative = 0.0;
    double limit = 0.0;
    std::vector<Group> groups;
    size_t cost = 0;

    std::atomic<size_t> firstFailure {std::numeric_limits<size_t>::max()};
    std::atomic<bool> unsettled {false};
    std::mutex mutex;
    double worst = 0.0;
    std::string why;
    std::string trouble;
    bool turned = false;
    std::optional<gp_Pnt> off;
    int offSide = 0;
    bool offFaces = false;

    void fail(size_t job, const std::string& reason)
    {
        const std::lock_guard<std::mutex> lock(mutex);
        if (job < firstFailure) {
            firstFailure = job;
            why = reason;
            off.reset();
        }
    }
    void fail(size_t job, const Group& group, int side, const gp_Pnt& p, bool turnedOver)
    {
        const std::lock_guard<std::mutex> lock(mutex);
        if (job < firstFailure) {
            firstFailure = job;
            turned = turnedOver;
            why = std::string(group.name) + (turnedOver ? " turned over" : " off the other shape's");
            offSide = side;
            offFaces = group.faces;
            off = turnedOver ? std::optional<gp_Pnt>() : p;
        }
    }
    void giveUp(const std::string& reason)
    {
        const std::lock_guard<std::mutex> lock(mutex);
        unsettled = true;
        if (trouble.empty()) {
            trouble = reason;
        }
    }
};

std::vector<FaceRecord> facesOf(const TopoDS_Shape& shape)
{
    TopTools_IndexedMapOfShape map;
    TopExp::MapShapes(shape, TopAbs_FACE, map);
    std::vector<FaceRecord> out;
    out.reserve(map.Extent());
    for (int i = 1; i <= map.Extent(); ++i) {
        FaceRecord r;
        r.face = TopoDS::Face(map(i));
        r.surface = untrimmed(BRep_Tool::Surface(r.face));
        r.comparable = !r.surface.IsNull();
        for (TopExp_Explorer it(r.face, TopAbs_EDGE); it.More(); it.Next()) {
            r.edges.push_back(recordOf(TopoDS::Edge(it.Current())));
            r.comparable = r.comparable && r.edges.back().kind != CurveKind::Unknown;
        }
        out.push_back(std::move(r));
    }
    return out;
}

std::vector<EdgeRecord> edgesOf(const TopoDS_Shape& shape)
{
    TopTools_IndexedMapOfShape map;
    TopExp::MapShapes(shape, TopAbs_EDGE, map);
    std::vector<EdgeRecord> out;
    for (int i = 1; i <= map.Extent(); ++i) {
        out.push_back(recordOf(TopoDS::Edge(map(i))));
    }
    return out;
}

// The sub-shapes of one type that no sub-shape of the other type holds
std::vector<TopoDS_Shape> looseOnes(const TopoDS_Shape& shape, TopAbs_ShapeEnum what, TopAbs_ShapeEnum in)
{
    TopTools_IndexedMapOfShape loose;
    for (TopExp_Explorer it(shape, what, in); it.More(); it.Next()) {
        loose.Add(it.Current());
    }
    std::vector<TopoDS_Shape> out;
    if (loose.IsEmpty()) {
        return out;
    }
    TopTools_IndexedMapOfShape held;
    for (TopExp_Explorer it(shape, in); it.More(); it.Next()) {
        TopExp::MapShapes(it.Current(), what, held);
    }
    for (int i = 1; i <= loose.Extent(); ++i) {
        if (!held.Contains(loose(i))) {
            out.push_back(loose(i));
        }
    }
    return out;
}

std::vector<EdgeRecord> recordsOf(const std::vector<TopoDS_Shape>& edges)
{
    std::vector<EdgeRecord> out;
    for (const auto& edge : edges) {
        out.push_back(recordOf(TopoDS::Edge(edge)));
    }
    return out;
}

// The edges with one face, of the faces outside every solid: a hole in a sheet has no wall
std::vector<EdgeRecord> rimOf(const TopoDS_Shape& shape)
{
    const auto sheets = looseOnes(shape, TopAbs_FACE, TopAbs_SOLID);
    TopTools_IndexedMapOfShape edges;
    std::vector<int> count;
    std::vector<TopoDS_Face> owner;
    for (const auto& sheet : sheets) {
        TopTools_IndexedMapOfShape own;
        TopExp::MapShapes(sheet, TopAbs_EDGE, own);
        for (int i = 1; i <= own.Extent(); ++i) {
            const int at = edges.Add(own(i));
            if (at > int(count.size())) {
                count.push_back(0);
                owner.push_back(TopoDS::Face(sheet));
            }
            ++count[at - 1];
        }
    }
    std::vector<EdgeRecord> out;
    ShapeAnalysis_Edge analysis;
    for (int i = 1; i <= edges.Extent(); ++i) {
        const TopoDS_Edge edge = TopoDS::Edge(edges(i));
        if (count[i - 1] == 1 && !BRep_Tool::Degenerated(edge) && !analysis.IsSeam(edge, owner[i - 1])) {
            out.push_back(recordOf(edge));
        }
    }
    return out;
}

double sizeOf(const TopoDS_Shape& shape, const std::vector<FaceRecord>& faces, const std::vector<EdgeRecord>& edges)
{
    Bnd_Box box;
    const auto add = [&box](const EdgeRecord& edge) {
        for (const auto& p : edge.points) {
            box.Add(gp_Pnt(p));
        }
    };
    for (const auto& face : faces) {
        for (const auto& edge : face.edges) {
            add(edge);
        }
    }
    for (const auto& edge : edges) {
        add(edge);
    }
    if (box.IsVoid()) {
        BRepBndLib::Add(shape, box, false);
    }
    return box.IsVoid() || box.IsOpen() ? 0.0 : std::sqrt(box.SquareExtent());
}

bool holdsNothing(const TopoDS_Shape& shape)
{
    const auto has = [&shape](TopAbs_ShapeEnum type) {
        return TopExp_Explorer(shape, type).More();
    };
    return shape.IsNull() || !(has(TopAbs_VERTEX) || has(TopAbs_EDGE) || has(TopAbs_FACE));
}

// What of the two shapes has to be sampled; false where the answer is known already
bool prepare(Pair& pair, const std::function<bool()>& late)
{
    const TopoDS_Shape& a = pair.shape[0];
    const TopoDS_Shape& b = pair.shape[1];
    if (holdsNothing(a) || holdsNothing(b)) {
        // No shape and an empty compound are the same nothing
        if (!holdsNothing(a) || !holdsNothing(b)) {
            pair.fail(0, "no shape on one side");
        }
        return false;
    }
    const bool faces = TopExp_Explorer(a, TopAbs_FACE).More();
    if (faces != TopExp_Explorer(b, TopAbs_FACE).More()) {
        pair.fail(0, "faces on one side only");
        return false;
    }
    std::array<std::vector<FaceRecord>, 2> face;
    std::array<std::vector<EdgeRecord>, 2> edge;
    for (int side = 0; side < 2; ++side) {
        if (faces) {
            face[side] = facesOf(pair.shape[side]);
        }
        else {
            edge[side] = edgesOf(pair.shape[side]);
        }
        if (late()) {
            pair.giveUp("no time left");
            return false;
        }
    }
    pair.limit = std::max(pair.absolute, pair.relative * std::max(sizeOf(a, face[0], edge[0]), 1.0));
    const double eps = 1e-4 * pair.limit;

    // Vertices of no edge
    std::array<std::vector<gp_Pnt>, 2> points;
    for (int side = 0; side < 2; ++side) {
        for (const auto& vertex : looseOnes(pair.shape[side], TopAbs_VERTEX, TopAbs_EDGE)) {
            points[side].push_back(BRep_Tool::Pnt(TopoDS::Vertex(vertex)));
        }
    }
    for (int side = 0; side < 2; ++side) {
        for (const auto& p : points[side]) {
            const auto& others = points[1 - side];
            if (std::none_of(others.begin(), others.end(), [&](const gp_Pnt& q) {
                    return p.Distance(q) <= pair.limit;
                })) {
                pair.fail(0, "loose points differ");
                return false;
            }
        }
    }

    const auto addEdges = [&](const char* name, std::vector<EdgeRecord> one, std::vector<EdgeRecord> two) {
        auto rest = leftOver(std::move(one), std::move(two), [eps](const auto& x, const auto& y) {
            return sameEdge(x, y, eps, false);
        });
        Group group;
        group.name = name;
        group.edge = {std::move(rest.first), std::move(rest.second)};
        pair.groups.push_back(std::move(group));
    };
    if (faces) {
        auto rest = leftOver(std::move(face[0]), std::move(face[1]), [eps](const auto& x, const auto& y) {
            return sameFace(x, y, eps);
        });
        Group group;
        group.name = "faces";
        group.faces = true;
        group.face = {std::move(rest.first), std::move(rest.second)};
        // The bounding edges: once each, and not those that bound left faces of both shapes
        std::array<std::vector<EdgeRecord>, 2> bounds;
        for (int side = 0; side < 2; ++side) {
            TopTools_IndexedMapOfShape seen;
            for (const auto& f : group.face[side]) {
                for (const auto& e : f.edges) {
                    const int known = seen.Extent();
                    if (seen.Add(e.edge) > known) {
                        bounds[side].push_back(e);
                    }
                }
            }
        }
        auto left = leftOver(std::move(bounds[0]), std::move(bounds[1]), [eps](const auto& x, const auto& y) {
            return sameEdge(x, y, eps, false);
        });
        group.edge = {std::move(left.first), std::move(left.second)};
        pair.groups.push_back(std::move(group));
        addEdges(
            "loose edges",
            recordsOf(looseOnes(a, TopAbs_EDGE, TopAbs_FACE)),
            recordsOf(looseOnes(b, TopAbs_EDGE, TopAbs_FACE))
        );
        addEdges("the rim", rimOf(a), rimOf(b));
    }
    else {
        addEdges("edges", std::move(edge[0]), std::move(edge[1]));
    }
    for (auto& group : pair.groups) {
        if ((group.size(0) == 0) != (group.size(1) == 0)) {
            pair.fail(0, std::string(group.name) + " on one side only");
            return false;
        }
        for (int side = 0; side < 2; ++side) {
            group.measure[side].assign(group.size(side), 0.0);
            pair.cost += group.size(side);
            const double margin = std::max(pair.limit, 1e-4);
            for (size_t i = 0; i < group.size(side); ++i) {
                group.box[side].emplace_back(
                    group.faces ? TopoDS_Shape(group.face[side][i].face) : TopoDS_Shape(group.edge[side][i].edge),
                    margin
                );
            }
        }
    }
    return pair.cost > 0;
}

struct Job
{
    enum class What
    {
        Points,       // of an element: a face's inside, or an edge of a group of edges
        BoundPoints,  // of a bounding edge of the group of faces
        Measure
    };
    Pair* pair;
    size_t group;
    int side;
    What what;
    size_t item;
};

/// What one thread keeps of the pair it works on
struct Bench
{
    const Pair* pair = nullptr;
    std::map<std::pair<int, size_t>, std::unique_ptr<FaceTool>> tools;

    FaceTool& tool(Pair& of, const Group& group, int side, size_t item)
    {
        if (pair != &of) {
            tools.clear();
            pair = &of;
        }
        auto& entry = tools[{side, item}];
        if (!entry) {
            entry = std::make_unique<FaceTool>(group.face[side][item].face, of.limit);
        }
        return *entry;
    }
};

void run(const Job& job, size_t number, Bench& bench, const std::function<bool()>& late)
{
    Pair& pair = *job.pair;
    Group& group = pair.groups[job.group];
    const int side = job.side;
    if (job.what == Job::What::Measure) {
        if (group.faces) {
            group.measure[side][job.item] = MassProperties::readoutArea(group.face[side][job.item].face);
        }
        else {
            GProp_GProps props;
            BRepGProp::LinearProperties(group.edge[side][job.item].edge, props);
            group.measure[side][job.item] = props.Mass();
        }
        return;
    }
    const bool inside = group.faces && job.what == Job::What::Points;
    const std::vector<Sample> samples = inside ? bench.tool(pair, group, side, job.item).samples()
                                               : samplesOf(group.edge[side][job.item]);
    if (samples.empty()) {
        if (inside) {
            pair.giveUp("a face too thin to examine");
        }
        return;  // else an edge without length
    }
    // The likeliest first: the most similar box. A box can be a little smaller than its face on a
    // curved surface, so it only orders the search and never rules a face out
    const int other = 1 - side;
    const Box own = inside || !group.faces ? group.box[side][job.item]
                                           : Box(group.edge[side][job.item].edge, pair.limit);
    const auto& boxes = group.box[other];
    std::vector<std::pair<double, size_t>> order;
    order.reserve(boxes.size());
    for (size_t i = 0; i < boxes.size(); ++i) {
        order.emplace_back(own.unlike(boxes[i]), i);
    }
    std::sort(order.begin(), order.end());

    double worst = 0.0;
    size_t last = order.front().second;
    for (const auto& sample : samples) {
        if (number > pair.firstFailure) {
            return;
        }
        bool turned = false;
        double best = std::numeric_limits<double>::infinity();
        const auto quick = [&](size_t i) {
            const auto d = bench.tool(pair, group, other, i).on(sample, pair.limit, turned);
            if (d) {
                best = *d;
            }
            return d.has_value();
        };
        bool found = false;
        if (group.faces) {
            found = boxes[last].distance(sample.point) <= 0.0 && quick(last);
            for (size_t k = 0; k < order.size() && !found; ++k) {
                const size_t i = order[k].second;
                if (boxes[i].distance(sample.point) <= 0.0 && quick(i)) {
                    found = true;
                    last = i;
                }
            }
        }
        if (!found) {
            std::vector<std::pair<double, size_t>> all;
            for (const auto& entry : order) {
                all.emplace_back(boxes[entry.second].distance(sample.point), entry.second);
            }
            std::stable_sort(all.begin(), all.end(), [](const auto& x, const auto& y) {
                return x.first < y.first;
            });
            for (const auto& [distance, i] : all) {
                if (late()) {
                    pair.giveUp("no time left");
                    return;
                }
                if (group.faces) {
                    bool wrong = false;
                    const auto d = bench.tool(pair, group, other, i).on(sample, pair.limit, wrong);
                    if (wrong) {
                        turned = true;
                        continue;
                    }
                    best = std::min(best, d ? *d : distanceTo(group.face[other][i].face, sample.point));
                }
                else {
                    best = std::min(best, distanceToEdge(group.edge[other][i].edge, sample.point));
                }
                if (best <= pair.limit) {
                    last = i;
                    break;
                }
            }
        }
        if (!(best <= pair.limit)) {
            pair.fail(number, group, side, sample.point, turned);
            return;
        }
        worst = std::max(worst, best);
        if (late()) {
            pair.giveUp("no time left");
            return;
        }
    }
    const std::lock_guard<std::mutex> lock(pair.mutex);
    pair.worst = std::max(pair.worst, worst);
}

// How far the deciding point lies off the whole other shape, not only off what was left of it
double offBy(const Pair& pair)
{
    const TopoDS_Shape& other = pair.shape[1 - pair.offSide];
    std::vector<std::pair<double, TopoDS_Shape>> near_;
    for (TopExp_Explorer it(other, pair.offFaces ? TopAbs_FACE : TopAbs_EDGE); it.More(); it.Next()) {
        near_.emplace_back(Box(it.Current(), 0.0).distance(*pair.off), it.Current());
    }
    std::sort(near_.begin(), near_.end(), [](const auto& x, const auto& y) { return x.first < y.first; });
    double best = std::numeric_limits<double>::infinity();
    for (const auto& [distance, shape] : near_) {
        if (distance > best) {
            break;
        }
        best = std::min(best, distanceTo(shape, *pair.off));
    }
    return best;
}

SameBodyResult finish(Pair& pair)
{
    SameBodyResult result;
    if (!pair.groups.empty()) {
        result.before = int(pair.groups[0].size(0));
        result.after = int(pair.groups[0].size(1));
    }
    const auto failed = [&] {
        return pair.firstFailure != std::numeric_limits<size_t>::max();
    };
    if (!failed() && !pair.unsettled) {
        for (const auto& group : pair.groups) {
            std::array<double, 2> total {};
            for (int side = 0; side < 2; ++side) {
                for (const double m : group.measure[side]) {
                    total[side] += m;
                }
            }
            const double difference = std::abs(total[0] - total[1]);
            const auto over = [&](double whole) {
                return difference > std::max(pair.absolute, pair.relative * whole);
            };
            // Of the whole shape, not of what was left: a mere division moves a free-form face's area
            if (over(std::max(total[0], total[1]))
                && (!group.faces
                    || over(std::max(
                        MassProperties::readoutArea(pair.shape[0]),
                        MassProperties::readoutArea(pair.shape[1])
                    )))) {
                pair.fail(0, std::string(group.name) + (group.faces ? ": area differs" : ": length differs"));
                break;
            }
        }
    }
    if (failed()) {
        result.state = SameBodyResult::State::Changed;
        result.why = pair.why;
        if (pair.off) {
            result.distance = offBy(pair);
        }
    }
    else if (pair.unsettled) {
        result.why = pair.trouble;
    }
    else {
        result.state = SameBodyResult::State::Same;
        result.distance = pair.worst;
    }
    return result;
}

}  // namespace

std::vector<SameBodyResult> Part::sameBodies(
    const std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>>& shapes,
    double seconds,
    double absolute,
    double relative
)
{
    const auto end = Clock::now()
        + std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(seconds));
    const std::function<bool()> late = [end] {
        return Clock::now() >= end;
    };
    std::vector<std::unique_ptr<Pair>> pairs;
    for (const auto& [before, after] : shapes) {
        auto pair = std::make_unique<Pair>();
        pair->shape = {before, after};
        pair->absolute = absolute;
        pair->relative = relative;
        pairs.push_back(std::move(pair));
    }
    // An OCCT failure in the test leaves its pair unsettled, never "the same"
    const auto guarded = [](Pair& pair, const auto& work) {
        try {
            work();
        }
        catch (const Standard_Failure& e) {
            pair.giveUp(std::string("the test failed: ") + e.what());
        }
        catch (const std::exception& e) {
            pair.giveUp(std::string("the test failed: ") + e.what());
        }
        catch (...) {
            pair.giveUp("the test failed");
        }
    };
    const auto inParallel = [](size_t items, const std::function<void(size_t, Bench&)>& work) {
        std::atomic<size_t> next {0};
        const size_t threads
            = std::min<size_t>(items, std::clamp<unsigned>(std::thread::hardware_concurrency(), 1U, 8U));
        Base::runOnWorkerThreads(threads, [&] {
            Bench bench;
            for (size_t i = next++; i < items; i = next++) {
                work(i, bench);
            }
        });
    };

    inParallel(pairs.size(), [&](size_t i, Bench&) {
        Pair& pair = *pairs[i];
        guarded(pair, [&] {
            if (late()) {
                pair.giveUp("no time left");
            }
            else if (!prepare(pair, late)) {
                pair.groups.resize(std::min<size_t>(pair.groups.size(), 1));
            }
        });
    });

    // The small ones first: what the time does not reach is then as few pairs as can be
    std::vector<Pair*> order;
    for (const auto& pair : pairs) {
        if (pair->cost > 0 && !pair->unsettled && pair->firstFailure != 0) {
            order.push_back(pair.get());
        }
    }
    std::stable_sort(order.begin(), order.end(), [](const Pair* x, const Pair* y) {
        return x->cost < y->cost;
    });
    std::vector<Job> jobs;
    for (Pair* pair : order) {
        for (const auto what : {Job::What::BoundPoints, Job::What::Points, Job::What::Measure}) {
            for (size_t g = 0; g < pair->groups.size(); ++g) {
                const Group& group = pair->groups[g];
                for (int side = 0; side < 2; ++side) {
                    const size_t count = what != Job::What::BoundPoints ? group.size(side)
                        : group.faces                                  ? group.edge[side].size()
                                                                       : 0;
                    for (size_t i = 0; i < count; ++i) {
                        jobs.push_back({pair, g, side, what, i});
                    }
                }
            }
        }
    }
    inParallel(jobs.size(), [&](size_t i, Bench& bench) {
        Pair& pair = *jobs[i].pair;
        if (pair.unsettled || i > pair.firstFailure) {
            return;
        }
        guarded(pair, [&] {
            if (late()) {
                pair.giveUp("no time left");
            }
            else {
                run(jobs[i], i, bench, late);
            }
        });
    });

    std::vector<SameBodyResult> results(pairs.size());
    inParallel(pairs.size(), [&](size_t i, Bench&) {
        guarded(*pairs[i], [&] { results[i] = finish(*pairs[i]); });
        if (results[i].state == SameBodyResult::State::Unsettled && results[i].why.empty()) {
            results[i].why = pairs[i]->trouble;
        }
    });
    return results;
}
