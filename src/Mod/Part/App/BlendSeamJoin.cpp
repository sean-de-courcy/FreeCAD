// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <string>
#include <utility>
#include <vector>

#include <BRepCheck_Analyzer.hxx>
#include <BRepLib.hxx>
#include <BRepTools.hxx>
#include <BRepTools_Modification.hxx>
#include <BRepTools_Modifier.hxx>
#include <BRep_Tool.hxx>
#include <Geom2d_BSplineCurve.hxx>
#include <Geom2d_BezierCurve.hxx>
#include <Geom2d_Line.hxx>
#include <Geom2d_TrimmedCurve.hxx>
#include <Geom2dConvert.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <Precision.hxx>
#include <Standard_Failure.hxx>
#include <TColStd_Array1OfInteger.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <TColStd_Array2OfReal.hxx>
#include <TColgp_Array1OfPnt2d.hxx>
#include <TColgp_Array2OfPnt.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Vertex.hxx>

#include "BlendSeamJoin.h"

namespace Part::BlendSeamJoin
{
namespace
{

// The joint's end rows must meet in homogeneous coordinates within this
constexpr double rowGap = Precision::Confusion();
// The derivatives across the joint (homogeneous): parallel within this angle (radians), their ratio constant
// across the section within this relative spread
// (OCCT's walked pieces meet with a spread of 1e-13 to 2e-4: the deviation check below is the bound that counts)
constexpr double derivativeAngle = 1e-4;
constexpr double ratioSpread = 1e-3;
// The knot removal to C1 at the joint: the pole tolerances tried, in order
constexpr std::array<double, 3> removalTolerances {1e-5, 1e-4, 3e-4};
// The joined surface against every one of OCCT's faces, at the mapped parameters (so a drift along the surface
// counts too): within this, or within the tolerance OCCT gave the group's faces where that is larger (its walked
// blend faces carry 1e-6 to 5e-5; a knot removal at 1e-4 drifts about 2e-5)
constexpr double deviationBound = 1e-6;
constexpr int samples = 9;

struct Declined
{
    std::string why;
};

/// x -> scale * x + offset
struct Affine
{
    double scale = 1.0;
    double offset = 0.0;
    double operator()(double x) const
    {
        return scale * x + offset;
    }
};

/// A B-spline surface with the cross direction first and the blend's direction second
struct Net
{
    int degC = 0;
    int degA = 0;
    std::vector<std::vector<gp_Pnt>> poles;  // [cross][along]
    std::vector<std::vector<double>> weights;
    std::vector<double> kc, ka;
    std::vector<int> mc, ma;

    int nc() const
    {
        return static_cast<int>(poles.size());
    }
    int na() const
    {
        return static_cast<int>(poles.front().size());
    }
};

Net netOf(const Handle(Geom_BSplineSurface)& surface, bool alongU)
{
    Net net;
    const int nu = surface->NbUPoles();
    const int nv = surface->NbVPoles();
    TColgp_Array2OfPnt poles(1, nu, 1, nv);
    TColStd_Array2OfReal weights(1, nu, 1, nv);
    surface->Poles(poles);
    surface->Weights(weights);
    const int nc = alongU ? nv : nu;
    const int na = alongU ? nu : nv;
    net.poles.assign(nc, std::vector<gp_Pnt>(na));
    net.weights.assign(nc, std::vector<double>(na));
    for (int i = 0; i < nc; ++i) {
        for (int j = 0; j < na; ++j) {
            const int u = alongU ? j + 1 : i + 1;
            const int v = alongU ? i + 1 : j + 1;
            net.poles[i][j] = poles(u, v);
            net.weights[i][j] = weights(u, v);
        }
    }
    auto knots = [](int count, auto knot, auto mult, std::vector<double>& k, std::vector<int>& m) {
        for (int i = 1; i <= count; ++i) {
            k.push_back(knot(i));
            m.push_back(mult(i));
        }
    };
    const Handle(Geom_BSplineSurface)& s = surface;
    if (alongU) {
        net.degC = s->VDegree();
        net.degA = s->UDegree();
        knots(s->NbVKnots(), [&](int i) { return s->VKnot(i); }, [&](int i) { return s->VMultiplicity(i); },
              net.kc, net.mc);
        knots(s->NbUKnots(), [&](int i) { return s->UKnot(i); }, [&](int i) { return s->UMultiplicity(i); },
              net.ka, net.ma);
    }
    else {
        net.degC = s->UDegree();
        net.degA = s->VDegree();
        knots(s->NbUKnots(), [&](int i) { return s->UKnot(i); }, [&](int i) { return s->UMultiplicity(i); },
              net.kc, net.mc);
        knots(s->NbVKnots(), [&](int i) { return s->VKnot(i); }, [&](int i) { return s->VMultiplicity(i); },
              net.ka, net.ma);
    }
    return net;
}

/// U = cross, V = along
Handle(Geom_BSplineSurface) surfaceOf(const Net& net, bool periodicAlong = false)
{
    const int nc = net.nc();
    const int na = net.na();
    TColgp_Array2OfPnt poles(1, nc, 1, na);
    TColStd_Array2OfReal weights(1, nc, 1, na);
    for (int i = 0; i < nc; ++i) {
        for (int j = 0; j < na; ++j) {
            poles(i + 1, j + 1) = net.poles[i][j];
            weights(i + 1, j + 1) = net.weights[i][j];
        }
    }
    auto array = [](const auto& values, auto& out) {
        for (std::size_t i = 0; i < values.size(); ++i) {
            out(static_cast<int>(i) + 1) = values[i];
        }
    };
    TColStd_Array1OfReal kc(1, static_cast<int>(net.kc.size()));
    TColStd_Array1OfReal ka(1, static_cast<int>(net.ka.size()));
    TColStd_Array1OfInteger mc(1, static_cast<int>(net.mc.size()));
    TColStd_Array1OfInteger ma(1, static_cast<int>(net.ma.size()));
    array(net.kc, kc);
    array(net.ka, ka);
    array(net.mc, mc);
    array(net.ma, ma);
    Handle(Geom_BSplineSurface) surface
        = new Geom_BSplineSurface(poles, weights, kc, ka, mc, ma, net.degC, net.degA, false, false);
    if (periodicAlong) {
        surface->SetVPeriodic();
    }
    return surface;
}

/// The net mapped: knots through the maps, poles reversed where a map reverses
Net mapped(const Net& net, const Affine& cross, const Affine& along)
{
    Net out = net;
    auto remap = [](std::vector<double>& k, std::vector<int>& m, const Affine& map) {
        for (double& x : k) {
            x = map(x);
        }
        if (map.scale < 0.0) {
            std::reverse(k.begin(), k.end());
            std::reverse(m.begin(), m.end());
        }
    };
    remap(out.kc, out.mc, cross);
    remap(out.ka, out.ma, along);
    if (cross.scale < 0.0) {
        std::reverse(out.poles.begin(), out.poles.end());
        std::reverse(out.weights.begin(), out.weights.end());
    }
    if (along.scale < 0.0) {
        for (auto& row : out.poles) {
            std::reverse(row.begin(), row.end());
        }
        for (auto& row : out.weights) {
            std::reverse(row.begin(), row.end());
        }
    }
    return out;
}

Net elevated(const Net& net, int degC, int degA)
{
    if (net.degC == degC && net.degA == degA) {
        return net;
    }
    Handle(Geom_BSplineSurface) surface = surfaceOf(net);
    surface->IncreaseDegree(degC, degA);
    return netOf(surface, false);
}

using Point4 = std::array<double, 4>;

Point4 homogeneous(const gp_Pnt& p, double w)
{
    return {p.X() * w, p.Y() * w, p.Z() * w, w};
}

Point4 difference(const Point4& a, const Point4& b, double over)
{
    return {(a[0] - b[0]) / over, (a[1] - b[1]) / over, (a[2] - b[2]) / over, (a[3] - b[3]) / over};
}

double norm(const Point4& a)
{
    return std::sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2] + a[3] * a[3]);
}

double dot(const Point4& a, const Point4& b)
{
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
}

/// The largest homogeneous distance between `a`'s last row and `b`'s first
double rowsApart(const Net& a, const Net& b)
{
    double worst = 0.0;
    const int last = a.na() - 1;
    for (int i = 0; i < a.nc(); ++i) {
        worst = std::max(
            worst,
            norm(difference(
                homogeneous(a.poles[i][last], a.weights[i][last]),
                homogeneous(b.poles[i][0], b.weights[i][0]),
                1.0
            ))
        );
    }
    return worst;
}

/// The derivative ratio across the joint of `a`'s end and `b`'s start (b's / a's), or throws
double derivativeRatio(const Net& a, const Net& b)
{
    const int last = a.na() - 1;
    const double hA = a.ka[a.ka.size() - 1] - a.ka[a.ka.size() - 2];
    const double hB = b.ka[1] - b.ka[0];
    double low = 1e300;
    double high = 0.0;
    double sum = 0.0;
    for (int i = 0; i < a.nc(); ++i) {
        const Point4 dA = difference(
            homogeneous(a.poles[i][last], a.weights[i][last]),
            homogeneous(a.poles[i][last - 1], a.weights[i][last - 1]),
            hA
        );
        const Point4 dB = difference(
            homogeneous(b.poles[i][1], b.weights[i][1]),
            homogeneous(b.poles[i][0], b.weights[i][0]),
            hB
        );
        const double nA = norm(dA);
        const double nB = norm(dB);
        if (nA < 1e-300 || nB < 1e-300) {
            throw Declined {"a joint with a vanishing derivative"};
        }
        const double cosine = std::clamp(dot(dA, dB) / (nA * nB), -1.0, 1.0);
        if (std::acos(cosine) > derivativeAngle) {
            throw Declined {"a joint whose derivatives are not parallel"};
        }
        const double ratio = nB / nA;
        low = std::min(low, ratio);
        high = std::max(high, ratio);
        sum += ratio;
    }
    const double mean = sum / a.nc();
    if ((high - low) > ratioSpread * mean) {
        throw Declined {"a joint whose derivative ratio varies across the section by "
                        + std::to_string((high - low) / mean)};
    }
    return mean;
}

bool sameKnots(const Net& a, const Net& b)
{
    if (a.kc.size() != b.kc.size() || a.mc != b.mc || a.degC != b.degC || a.nc() != b.nc()) {
        return false;
    }
    const double range = a.kc.back() - a.kc.front();
    for (std::size_t i = 0; i < a.kc.size(); ++i) {
        if (std::fabs(a.kc[i] - b.kc[i]) > 1e-9 * range) {
            return false;
        }
    }
    return true;
}

/// Knot removal at the along knot `index` (1-based) to C1; false where no tolerance gets there
bool toC1(Handle(Geom_BSplineSurface)& surface, int index)
{
    for (double tolerance : removalTolerances) {
        Handle(Geom_BSplineSurface) copy = Handle(Geom_BSplineSurface)::DownCast(surface->Copy());
        try {
            if (copy->RemoveVKnot(index, copy->VDegree() - 1, tolerance)) {
                surface = copy;
                return true;
            }
        }
        catch (const Standard_Failure&) {
        }
    }
    return false;
}

/// One blend face
struct Piece
{
    TopoDS_Face face;
    Handle(Geom_BSplineSurface) surface;
    bool alongU = false;
    std::array<int, 2> joints {-1, -1};  // the joint at each along end
    bool bad = false;
    // Set when joined: the face's (cross, along) parameters to the joined surface's
    Affine cross;
    Affine along;
};

struct Joint
{
    TopoDS_Edge edge;
    std::array<int, 2> pieces {-1, -1};
    std::array<int, 2> ends {-1, -1};
};

/// Which along end of the piece's surface the edge's pcurve lies on: 0 first, 1 last, -1 neither
int endOf(const Piece& piece, const TopoDS_Edge& edge, bool alongU)
{
    double first {}, last {};
    const Handle(Geom2d_Curve) pcurve = BRep_Tool::CurveOnSurface(edge, piece.face, first, last);
    if (pcurve.IsNull()) {
        return -1;
    }
    double a1 {}, a2 {}, b1 {}, b2 {};
    piece.surface->Bounds(a1, a2, b1, b2);
    const double lo = alongU ? a1 : b1;
    const double hi = alongU ? a2 : b2;
    const double tolerance = 1e-7 * (hi - lo);
    const gp_Pnt2d p = pcurve->Value(first);
    const gp_Pnt2d q = pcurve->Value(last);
    const gp_Pnt2d m = pcurve->Value(0.5 * (first + last));
    for (int end = 0; end < 2; ++end) {
        const double at = end == 0 ? lo : hi;
        auto on = [&](const gp_Pnt2d& x) {
            return std::fabs((alongU ? x.X() : x.Y()) - at) <= tolerance;
        };
        if (on(p) && on(q) && on(m)) {
            return end;
        }
    }
    return -1;
}

std::vector<TopoDS_Face> facesOf(const TopTools_IndexedDataMapOfShapeListOfShape& map, const TopoDS_Shape& edge)
{
    std::vector<TopoDS_Face> out;
    if (!map.Contains(edge)) {
        return out;
    }
    for (TopTools_ListIteratorOfListOfShape it(map.FindFromKey(edge)); it.More(); it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Value());
        if (std::none_of(out.begin(), out.end(), [&](const TopoDS_Face& f) { return f.IsSame(face); })) {
            out.push_back(face);
        }
    }
    return out;
}

/// The face across the blend's one other edge at `vertex`: a wall; null where there isn't exactly one
TopoDS_Face wallAt(
    const TopoDS_Face& blend,
    const TopoDS_Edge& joint,
    const TopoDS_Vertex& vertex,
    const TopTools_IndexedDataMapOfShapeListOfShape& edgeFaces
)
{
    TopoDS_Edge contact;
    int count = 0;
    TopTools_IndexedMapOfShape seen;
    for (TopExp_Explorer it(blend, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (edge.IsSame(joint) || seen.Contains(edge)) {
            continue;
        }
        seen.Add(edge);
        TopoDS_Vertex v1, v2;
        TopExp::Vertices(edge, v1, v2);
        if (v1.IsSame(vertex) || v2.IsSame(vertex)) {
            contact = edge;
            ++count;
        }
    }
    if (count != 1) {
        return {};
    }
    TopoDS_Face wall;
    for (const TopoDS_Face& face : facesOf(edgeFaces, contact)) {
        if (!face.IsSame(blend)) {
            if (!wall.IsNull()) {
                return {};
            }
            wall = face;
        }
    }
    return wall;
}

/// The topological test: the same wall at each end of the joint on both sides, the two walls different, and a
/// seam of one of them (an edge closed on it) ending at one of the joint's vertices
bool cutAtSeam(
    const TopoDS_Edge& edge,
    const TopoDS_Face& a,
    const TopoDS_Face& b,
    const TopTools_IndexedDataMapOfShapeListOfShape& edgeFaces,
    const TopTools_IndexedDataMapOfShapeListOfShape& vertexEdges
)
{
    TopoDS_Vertex v[2];
    TopExp::Vertices(edge, v[0], v[1]);
    if (v[0].IsNull() || v[1].IsNull() || v[0].IsSame(v[1])) {
        return false;
    }
    TopoDS_Face walls[2];
    for (int i = 0; i < 2; ++i) {
        const TopoDS_Face wa = wallAt(a, edge, v[i], edgeFaces);
        const TopoDS_Face wb = wallAt(b, edge, v[i], edgeFaces);
        if (wa.IsNull() || wb.IsNull() || !wa.IsSame(wb)) {
            return false;
        }
        walls[i] = wa;
    }
    if (walls[0].IsSame(walls[1])) {
        return false;
    }
    for (const auto& vertex : v) {
        if (!vertexEdges.Contains(vertex)) {
            continue;
        }
        for (TopTools_ListIteratorOfListOfShape it(vertexEdges.FindFromKey(vertex)); it.More(); it.Next()) {
            const TopoDS_Edge& other = TopoDS::Edge(it.Value());
            if (other.IsSame(edge)) {
                continue;
            }
            for (const auto& wall : walls) {
                if (BRep_Tool::IsClosed(other, wall)) {
                    return true;
                }
            }
        }
    }
    return false;
}

/// A pcurve under the map (u, v) -> the joined surface's parameters, as a B-spline with the same parameter
Handle(Geom2d_Curve) mappedPcurve(
    const Handle(Geom2d_Curve)& pcurve,
    double first,
    double last,
    const Piece& piece
)
{
    Handle(Geom2d_Curve) basis = pcurve;
    while (basis->IsKind(STANDARD_TYPE(Geom2d_TrimmedCurve))) {
        basis = Handle(Geom2d_TrimmedCurve)::DownCast(basis)->BasisCurve();
    }
    Handle(Geom2d_BSplineCurve) curve;
    if (basis->IsKind(STANDARD_TYPE(Geom2d_Line))) {
        TColgp_Array1OfPnt2d poles(1, 2);
        poles(1) = basis->Value(first);
        poles(2) = basis->Value(last);
        TColStd_Array1OfReal knots(1, 2);
        knots(1) = first;
        knots(2) = last;
        TColStd_Array1OfInteger mults(1, 2);
        mults(1) = 2;
        mults(2) = 2;
        curve = new Geom2d_BSplineCurve(poles, knots, mults, 1);
    }
    else if (basis->IsKind(STANDARD_TYPE(Geom2d_BSplineCurve))) {
        curve = Handle(Geom2d_BSplineCurve)::DownCast(basis->Copy());
    }
    else if (basis->IsKind(STANDARD_TYPE(Geom2d_BezierCurve))) {
        curve = Geom2dConvert::CurveToBSplineCurve(basis);
    }
    else {
        // a conic's conversion changes its parameter
        throw Declined {"a blend edge whose pcurve is neither a line nor a B-spline"};
    }
    for (int i = 1; i <= curve->NbPoles(); ++i) {
        const gp_Pnt2d p = curve->Pole(i);
        const double c = piece.cross(piece.alongU ? p.Y() : p.X());
        const double a = piece.along(piece.alongU ? p.X() : p.Y());
        // the joined surface is U = cross, V = along, turned back where the pieces' blend direction is U
        curve->SetPole(i, piece.alongU ? gp_Pnt2d(a, c) : gp_Pnt2d(c, a));
    }
    return curve;
}

class Modification: public BRepTools_Modification
{
public:
    std::map<const TopoDS_TShape*, std::pair<Handle(Geom_Surface), double>> surfaces;
    std::map<std::pair<const TopoDS_TShape*, const TopoDS_TShape*>, Handle(Geom2d_Curve)> pcurves;
    double tolerance = 0.0;

    Standard_Boolean NewSurface(
        const TopoDS_Face& face,
        Handle(Geom_Surface)& surface,
        TopLoc_Location& location,
        Standard_Real& faceTolerance,
        Standard_Boolean& reverseWires,
        Standard_Boolean& reverseFace
    ) override
    {
        const auto found = surfaces.find(face.TShape().get());
        if (found == surfaces.end()) {
            return Standard_False;
        }
        surface = found->second.first;
        location = TopLoc_Location();
        faceTolerance = found->second.second;
        // every piece's map keeps the orientation of its parameters (the group is declined otherwise)
        reverseWires = Standard_False;
        reverseFace = Standard_False;
        return Standard_True;
    }

    Standard_Boolean NewCurve(const TopoDS_Edge&, Handle(Geom_Curve)&, TopLoc_Location&, Standard_Real&) override
    {
        return Standard_False;
    }

    Standard_Boolean NewPoint(const TopoDS_Vertex&, gp_Pnt&, Standard_Real&) override
    {
        return Standard_False;
    }

    Standard_Boolean NewCurve2d(
        const TopoDS_Edge& edge,
        const TopoDS_Face& face,
        const TopoDS_Edge& /*newEdge*/,
        const TopoDS_Face& /*newFace*/,
        Handle(Geom2d_Curve)& curve,
        Standard_Real& curveTolerance
    ) override
    {
        const auto found = pcurves.find({edge.TShape().get(), face.TShape().get()});
        if (found == pcurves.end()) {
            return Standard_False;
        }
        curve = found->second;
        curveTolerance = std::max(BRep_Tool::Tolerance(edge), tolerance);
        return Standard_True;
    }

    Standard_Boolean NewParameter(const TopoDS_Vertex&, const TopoDS_Edge&, Standard_Real&, Standard_Real&) override
    {
        return Standard_False;
    }

    GeomAbs_Shape Continuity(
        const TopoDS_Edge& edge,
        const TopoDS_Face& face1,
        const TopoDS_Face& face2,
        const TopoDS_Edge& /*newEdge*/,
        const TopoDS_Face& /*newFace1*/,
        const TopoDS_Face& /*newFace2*/
    ) override
    {
        return BRep_Tool::Continuity(edge, face1, face2);
    }
};

/// The joined surface of `order` (pieces in their order along the blend, each entered at `entries`), C1 across
/// every joint; a ring is closed and made periodic. Sets every piece's maps. Throws Declined at the first joint
/// that fails, naming its position in `failedAt`
Handle(Geom_BSplineSurface) joinSequence(
    std::vector<Piece>& pieces,
    const std::vector<int>& order,
    const std::vector<int>& entries,
    bool ring,
    int& failedAt
)
{
    failedAt = -1;
    Piece& head = pieces[order[0]];
    const Net headNet = netOf(head.surface, head.alongU);
    // The joined surface's frame is the first piece's, run so that it leaves through its exit end
    // (a head run backwards is turned over across too, so that no face's parameters change orientation)
    head.cross = entries[0] == 0 ? Affine {} : Affine {-1.0, headNet.kc.front() + headNet.kc.back()};
    head.along = entries[0] == 0 ? Affine {} : Affine {-1.0, headNet.ka.front() + headNet.ka.back()};
    Net joined = mapped(headNet, head.cross, head.along);
    const double c0 = joined.kc.front();
    const double c1 = joined.kc.back();
    std::vector<int> jointKnots;
    for (std::size_t n = 1; n < order.size(); ++n) {
        failedAt = static_cast<int>(n) - 1;
        Piece& piece = pieces[order[n]];
        const Net own = netOf(piece.surface, piece.alongU);
        const double end = joined.ka.back();
        const double lo = own.ka.front();
        const double hi = own.ka.back();
        Affine along = entries[n] == 0 ? Affine {1.0, end - lo} : Affine {-1.0, end + hi};
        // The cross direction in the order whose rows meet
        Affine bestCross;
        Net best;
        double gap = 1e300;
        for (int reversed = 0; reversed < 2; ++reversed) {
            const double scale = (c1 - c0) / (own.kc.back() - own.kc.front());
            const Affine cross = reversed == 0 ? Affine {scale, c0 - scale * own.kc.front()}
                                               : Affine {-scale, c0 + scale * own.kc.back()};
            Net candidate = mapped(own, cross, along);
            const int degC = std::max(joined.degC, candidate.degC);
            const int degA = std::max(joined.degA, candidate.degA);
            candidate = elevated(candidate, degC, degA);
            if (candidate.nc() != elevated(joined, degC, degA).nc()) {
                continue;
            }
            const double apart = rowsApart(elevated(joined, degC, degA), candidate);
            if (apart < gap) {
                gap = apart;
                best = candidate;
                bestCross = cross;
            }
        }
        if (gap > rowGap) {
            throw Declined {"a joint whose end rows don't meet"};
        }
        joined = elevated(joined, best.degC, best.degA);
        if (!sameKnots(joined, best)) {
            throw Declined {"a joint between sections of other knots"};
        }
        // The orientation of each piece's parameters is kept: a piece the joined frame would turn over is a gap
        if (bestCross.scale * along.scale < 0.0) {
            throw Declined {"a joint to a piece whose parameters run the other way"};
        }
        const double ratio = derivativeRatio(joined, best);
        // The piece's blend span scaled by the ratio: its derivative then matches the joined surface's
        along.scale *= ratio;
        along.offset = end - along.scale * (entries[n] == 0 ? lo : hi);
        for (double& k : best.ka) {
            k = end + (k - end) * ratio;
        }
        piece.cross = bestCross;
        piece.along = along;
        // Concatenated: the shared row averaged, full multiplicity at the joint
        const int last = joined.na() - 1;
        for (int i = 0; i < joined.nc(); ++i) {
            joined.poles[i][last].SetXYZ(0.5 * (joined.poles[i][last].XYZ() + best.poles[i][0].XYZ()));
            joined.weights[i][last] = 0.5 * (joined.weights[i][last] + best.weights[i][0]);
            joined.poles[i].insert(joined.poles[i].end(), best.poles[i].begin() + 1, best.poles[i].end());
            joined.weights[i].insert(joined.weights[i].end(), best.weights[i].begin() + 1, best.weights[i].end());
        }
        joined.ma.back() = joined.degA;
        joined.ka.insert(joined.ka.end(), best.ka.begin() + 1, best.ka.end());
        joined.ma.insert(joined.ma.end(), best.ma.begin() + 1, best.ma.end());
        Handle(Geom_BSplineSurface) surface = surfaceOf(joined);
        // the joint's knot index, 1-based
        const int index = static_cast<int>(joined.ka.size() - best.ka.size()) + 1;
        if (!toC1(surface, index)) {
            throw Declined {"a joint that doesn't reach C1"};
        }
        joined = netOf(surface, false);
    }
    failedAt = -1;
    if (!ring) {
        return surfaceOf(joined);
    }
    // The ring's closing joint: the last row on the first, with matching derivatives at the same scale
    failedAt = static_cast<int>(order.size()) - 1;
    Net first = joined;
    for (auto& row : first.poles) {
        row = {row.front(), row[1]};
    }
    for (auto& row : first.weights) {
        row = {row.front(), row[1]};
    }
    first.ka = {joined.ka[0], joined.ka[1]};
    first.ma = {joined.degA + 1, joined.degA + 1};
    if (rowsApart(joined, first) > rowGap) {
        throw Declined {"a ring whose closing rows don't meet"};
    }
    if (std::fabs(derivativeRatio(joined, first) - 1.0) > ratioSpread) {
        throw Declined {"a ring whose closing derivatives differ in length"};
    }
    const int last = joined.na() - 1;
    for (int i = 0; i < joined.nc(); ++i) {
        joined.poles[i][last] = joined.poles[i][0];
        joined.weights[i][last] = joined.weights[i][0];
    }
    Handle(Geom_BSplineSurface) surface = surfaceOf(joined, true);
    if (!surface->IsVPeriodic() || !toC1(surface, 1)) {
        throw Declined {"a ring that doesn't close C1"};
    }
    failedAt = -1;
    return surface;
}

/// The largest distance between the piece's face and the joined surface at mapped parameters
double deviationOf(const Piece& piece, const Handle(Geom_BSplineSurface)& joined)
{
    double u1 {}, u2 {}, v1 {}, v2 {};
    BRepTools::UVBounds(piece.face, u1, u2, v1, v2);
    double worst = 0.0;
    for (int i = 0; i < samples; ++i) {
        for (int j = 0; j < samples; ++j) {
            const double u = u1 + (u2 - u1) * i / (samples - 1);
            const double v = v1 + (v2 - v1) * j / (samples - 1);
            const double c = piece.cross(piece.alongU ? v : u);
            const double a = piece.along(piece.alongU ? u : v);
            worst = std::max(worst, piece.surface->Value(u, v).Distance(joined->Value(c, a)));
        }
    }
    return worst;
}

struct Group
{
    std::vector<int> order;
    std::vector<int> entries;
    bool ring = false;
};

}  // namespace

Report join(const TopoDS_Shape& shape, const std::vector<TopoDS_Face>& blendFaces)
{
    Report report;
    report.blendFaces = blendFaces;
    if (shape.IsNull() || blendFaces.size() < 2) {
        return report;
    }
    try {
        std::vector<Piece> pieces;
        for (const auto& face : blendFaces) {
            if (std::any_of(pieces.begin(), pieces.end(), [&](const Piece& p) { return p.face.IsSame(face); })) {
                continue;
            }
            TopLoc_Location location;
            Handle(Geom_Surface) surface = BRep_Tool::Surface(face, location);
            while (!surface.IsNull() && surface->IsKind(STANDARD_TYPE(Geom_RectangularTrimmedSurface))) {
                surface = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface)->BasisSurface();
            }
            Handle(Geom_BSplineSurface) bspline = Handle(Geom_BSplineSurface)::DownCast(surface);
            if (bspline.IsNull() || !location.IsIdentity() || bspline->IsUPeriodic() || bspline->IsVPeriodic()) {
                continue;
            }
            Piece piece;
            piece.face = face;
            piece.surface = bspline;
            pieces.push_back(piece);
        }
        if (pieces.size() < 2) {
            return report;
        }
        TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
        TopTools_IndexedDataMapOfShapeListOfShape vertexEdges;
        TopExp::MapShapesAndAncestors(shape, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
        TopExp::MapShapesAndAncestors(shape, TopAbs_VERTEX, TopAbs_EDGE, vertexEdges);
        auto pieceOf = [&](const TopoDS_Face& face) {
            for (std::size_t i = 0; i < pieces.size(); ++i) {
                if (pieces[i].face.IsSame(face)) {
                    return static_cast<int>(i);
                }
            }
            return -1;
        };
        // The joints: edges between two pieces that are cut at a wall's seam
        std::vector<Joint> joints;
        TopTools_IndexedMapOfShape done;
        for (const auto& piece : pieces) {
            for (TopExp_Explorer it(piece.face, TopAbs_EDGE); it.More(); it.Next()) {
                const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
                if (done.Contains(edge)) {
                    continue;
                }
                done.Add(edge);
                const std::vector<TopoDS_Face> faces = facesOf(edgeFaces, edge);
                if (faces.size() != 2) {
                    continue;
                }
                const int a = pieceOf(faces[0]);
                const int b = pieceOf(faces[1]);
                if (a < 0 || b < 0 || a == b || !cutAtSeam(edge, faces[0], faces[1], edgeFaces, vertexEdges)) {
                    continue;
                }
                Joint joint;
                joint.edge = edge;
                joint.pieces = {a, b};
                bool placed = false;
                for (int alongU = 0; alongU < 2 && !placed; ++alongU) {
                    const int endA = endOf(pieces[a], edge, alongU != 0);
                    const int endB = endOf(pieces[b], edge, alongU != 0);
                    if (endA >= 0 && endB >= 0) {
                        // each piece's blend direction is fixed by its first joint
                        for (int k : {a, b}) {
                            if (pieces[k].joints[0] < 0 && pieces[k].joints[1] < 0) {
                                pieces[k].alongU = alongU != 0;
                            }
                        }
                        if (pieces[a].alongU != (alongU != 0) || pieces[b].alongU != (alongU != 0)) {
                            break;
                        }
                        joint.ends = {endA, endB};
                        placed = true;
                    }
                }
                if (!placed) {
                    ++report.declined;
                    report.reason = "a seam joint that isn't an end section of both faces";
                    continue;
                }
                const int index = static_cast<int>(joints.size());
                for (int s = 0; s < 2; ++s) {
                    Piece& p = pieces[joint.pieces[s]];
                    if (p.joints[joint.ends[s]] >= 0) {
                        p.bad = true;
                    }
                    p.joints[joint.ends[s]] = index;
                }
                joints.push_back(joint);
            }
        }
        if (joints.empty()) {
            return report;
        }
        // Pieces with two joints at one end take no part
        for (auto& piece : pieces) {
            if (piece.bad) {
                piece.joints = {-1, -1};
            }
        }
        for (auto& joint : joints) {
            if (pieces[joint.pieces[0]].bad || pieces[joint.pieces[1]].bad) {
                for (int s = 0; s < 2; ++s) {
                    Piece& p = pieces[joint.pieces[s]];
                    for (int& j : p.joints) {
                        if (j >= 0 && joints[j].edge.IsSame(joint.edge)) {
                            j = -1;
                        }
                    }
                }
            }
        }
        auto other = [&](int jointIndex, int piece) {
            const Joint& joint = joints[jointIndex];
            const int s = joint.pieces[0] == piece ? 1 : 0;
            return std::make_pair(joint.pieces[s], joint.ends[s]);
        };
        // The sequences: chains from an end, rings from any piece
        std::vector<Group> groups;
        std::vector<bool> used(pieces.size(), false);
        for (int pass = 0; pass < 2; ++pass) {
            for (std::size_t start = 0; start < pieces.size(); ++start) {
                const Piece& p = pieces[start];
                const int count = (p.joints[0] >= 0 ? 1 : 0) + (p.joints[1] >= 0 ? 1 : 0);
                if (used[start] || count == 0 || (pass == 0 && count != 1)) {
                    continue;
                }
                Group group;
                int current = static_cast<int>(start);
                int entry = pass == 0 ? (p.joints[0] >= 0 ? 1 : 0) : 0;
                while (true) {
                    group.order.push_back(current);
                    group.entries.push_back(entry);
                    used[current] = true;
                    const int exitJoint = pieces[current].joints[1 - entry];
                    if (exitJoint < 0) {
                        break;
                    }
                    const auto [next, nextEntry] = other(exitJoint, current);
                    if (next == static_cast<int>(start)) {
                        group.ring = nextEntry == group.entries.front();
                        break;
                    }
                    if (used[next]) {
                        break;
                    }
                    current = next;
                    entry = nextEntry;
                }
                if (group.order.size() >= 2) {
                    groups.push_back(group);
                }
            }
        }
        // Each group joined whole or not at all: a part-joined loop maps two old pieces onto one merged face, and a
        // reference to the loop then names that face twice and moves (review r2, T6). A group that fails stays as
        // OCCT made it, as on integration
        std::vector<std::pair<Group, Handle(Geom_BSplineSurface)>> joined;
        for (const Group& group : groups) {
            int failedAt = -1;
            try {
                joined.emplace_back(group, joinSequence(pieces, group.order, group.entries, group.ring, failedAt));
            }
            catch (const Declined& declined) {
                ++report.declined;
                report.reason = declined.why;
            }
            catch (const Standard_Failure& failure) {
                ++report.declined;
                report.reason = std::string("a join that failed in OCCT: ") + failure.GetMessageString();
            }
        }
        if (joined.empty()) {
            return report;
        }
        // Every piece within the bound of its joined surface, else that group is left
        auto modification = new Modification;
        Handle(BRepTools_Modification) handle = modification;
        for (auto& [group, surface] : joined) {
            double worst = 0.0;
            double bound = 1e300;
            for (int k : group.order) {
                worst = std::max(worst, deviationOf(pieces[k], surface));
                bound = std::min(bound, BRep_Tool::Tolerance(pieces[k].face));
            }
            bound = std::max(bound, deviationBound);
            if (worst > bound) {
                ++report.declined;
                report.reason = "a joined surface off OCCT's faces by " + std::to_string(worst) + " mm (pieces:";
                for (int k : group.order) {
                    report.reason += " " + std::to_string(deviationOf(pieces[k], surface));
                }
                report.reason += ")";
                continue;
            }
            std::map<std::pair<const TopoDS_TShape*, const TopoDS_TShape*>, Handle(Geom2d_Curve)> pcurves;
            try {
                for (int k : group.order) {
                    const Piece& piece = pieces[k];
                    for (TopExp_Explorer it(piece.face, TopAbs_EDGE); it.More(); it.Next()) {
                        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
                        if (BRep_Tool::IsClosed(edge, piece.face)) {
                            throw Declined {"a blend face with a seam of its own"};
                        }
                        double first {}, last {};
                        const Handle(Geom2d_Curve) pcurve = BRep_Tool::CurveOnSurface(edge, piece.face, first, last);
                        if (pcurve.IsNull()) {
                            throw Declined {"a blend edge without a pcurve"};
                        }
                        pcurves[{edge.TShape().get(), piece.face.TShape().get()}]
                            = mappedPcurve(pcurve, first, last, piece);
                    }
                }
            }
            catch (const Declined& declined) {
                ++report.declined;
                report.reason = declined.why;
                continue;
            }
            // the joined surface in the pieces' own direction order
            Handle(Geom_BSplineSurface) oriented = Handle(Geom_BSplineSurface)::DownCast(surface->Copy());
            if (pieces[group.order.front()].alongU) {
                oriented->ExchangeUV();
            }
            for (int k : group.order) {
                const Piece& piece = pieces[k];
                const double tolerance = std::max(BRep_Tool::Tolerance(piece.face), worst);
                modification->surfaces[piece.face.TShape().get()]
                    = {Handle(Geom_Surface)::DownCast(oriented->Copy()), tolerance};
            }
            report.surfaces.push_back(oriented);
            modification->pcurves.insert(pcurves.begin(), pcurves.end());
            modification->tolerance = std::max(modification->tolerance, worst);
            report.deviation = std::max(report.deviation, worst);
            ++report.groups;
            report.faces += static_cast<int>(group.order.size());
            report.rings += group.ring ? 1 : 0;
        }
        if (report.groups == 0) {
            return report;
        }
        BRepTools_Modifier modifier(shape);
        modifier.Perform(handle);
        if (!modifier.IsDone()) {
            const int declined = report.declined + 1;
            report = Report {};
            report.declined = declined;
            report.reason = "the modification failed";
            report.blendFaces = blendFaces;
            return report;
        }
        const TopoDS_Shape result = modifier.ModifiedShape(shape);
        // The 3D edges stay where they were while the surface moved by up to the deviation: each edge of a joined face
        // gets the tolerance its curves now need, and its vertices with it (review r1, T3)
        for (const auto& face : blendFaces) {
            if (modification->surfaces.count(face.TShape().get()) == 0) {
                continue;
            }
            for (TopExp_Explorer it(modifier.ModifiedShape(face), TopAbs_EDGE); it.More(); it.Next()) {
                BRepLib::SameParameter(TopoDS::Edge(it.Current()), Precision::Confusion());
            }
        }
        BRepLib::UpdateTolerances(result, Standard_False);
        std::vector<TopoDS_Face> faces;
        for (const auto& face : blendFaces) {
            const TopoDS_Shape modified = modifier.ModifiedShape(face);
            faces.push_back(TopoDS::Face(modified));
            if (modification->surfaces.count(face.TShape().get()) != 0
                && !BRepCheck_Analyzer(modified).IsValid()) {
                const int declined = report.declined + 1;
                report = Report {};
                report.declined = declined;
                report.reason = "a joined face that isn't valid";
                report.blendFaces = blendFaces;
                return report;
            }
        }
        report.shape = result;
        report.blendFaces = faces;
    }
    catch (const Standard_Failure& failure) {
        const int declined = report.declined + 1;
        report = Report {};
        report.declined = declined;
        report.reason = std::string("the join failed in OCCT: ") + failure.GetMessageString();
        report.blendFaces = blendFaces;
    }
    return report;
}

namespace
{
thread_local Scope* currentScope = nullptr;

/// Whether two B-spline surfaces are the same geometry: the join gives each piece its own copy of the group's
/// surface, and the refine builds the merged face on one piece's
bool sameSurface(const Handle(Geom_BSplineSurface)& a, const Handle(Geom_BSplineSurface)& b)
{
    if (a == b) {
        return true;
    }
    if (a->NbUPoles() != b->NbUPoles() || a->NbVPoles() != b->NbVPoles() || a->NbUKnots() != b->NbUKnots()
        || a->NbVKnots() != b->NbVKnots() || a->UDegree() != b->UDegree() || a->VDegree() != b->VDegree()) {
        return false;
    }
    for (int i = 1; i <= a->NbUPoles(); ++i) {
        for (int j = 1; j <= a->NbVPoles(); ++j) {
            if (a->Pole(i, j).SquareDistance(b->Pole(i, j)) > 1e-24) {
                return false;
            }
        }
    }
    return true;
}
}  // namespace

Scope::Scope()
    : previous(currentScope)
{
    currentScope = this;
}

Scope::~Scope()
{
    currentScope = previous;
}

Scope* Scope::current()
{
    return currentScope;
}

void Scope::record(const Report& report)
{
    surfaces.insert(surfaces.end(), report.surfaces.begin(), report.surfaces.end());
}

int Scope::surfaceOf(const TopoDS_Face& face) const
{
    if (surfaces.empty() || face.IsNull()) {
        return -1;
    }
    const Handle(Geom_BSplineSurface) surface = Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(face));
    if (surface.IsNull()) {
        return -1;
    }
    for (std::size_t i = 0; i < surfaces.size(); ++i) {
        if (sameSurface(surfaces[i], surface)) {
            return static_cast<int>(i);
        }
    }
    return -1;
}

bool Scope::unmerged(const TopoDS_Shape& shape) const
{
    if (surfaces.empty() || shape.IsNull()) {
        return false;
    }
    std::vector<int> count(surfaces.size(), 0);
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    for (int i = 1; i <= faces.Extent(); ++i) {
        const int k = surfaceOf(TopoDS::Face(faces(i)));
        if (k >= 0 && ++count[k] > 1) {
            return true;
        }
    }
    return false;
}

}  // namespace Part::BlendSeamJoin
