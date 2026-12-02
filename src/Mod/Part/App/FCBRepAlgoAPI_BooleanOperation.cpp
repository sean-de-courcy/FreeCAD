// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2024 Eric Price (CorvusCorax)                           *
 *                      <eric.price[at]tuebingen.mpg.de>                   *
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Lesser General Public      *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 **************************************************************************/

/**
 * FCBRepAlgoAPI provides a wrapper for various OCCT functions.
 */

#include <algorithm>
#include <memory>

#include <FCBRepAlgoAPI_BooleanOperation.h>
#include <BRepAlgoAPI_Common.hxx>
#include <BRepBndLib.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <Bnd_Box.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepTools.hxx>
#include <GeomAdaptor_Surface.hxx>
#include <Message_ProgressScope.hxx>
#include <Geom_Surface.hxx>
#include <Standard_ConstructionError.hxx>
#include <TopLoc_Location.hxx>
#include <TopoDS_Face.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Shape.hxx>
#include <TopoDS_Iterator.hxx>
#include <Precision.hxx>
#include <FuzzyHelper.h>
#include <MassProperties.h>
#include <SignalException.h>
#include <Base/Console.h>
#include <Base/Exception.h>

#include <BOPAlgo_PaveFiller.hxx>
#include <BOPAlgo_Tools.hxx>
#include <BOPDS_DS.hxx>
#include <BOPDS_Interf.hxx>
#include <BOPDS_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepTools_Modification.hxx>
#include <BRepTools_Modifier.hxx>
#include <Geom2d_BSplineCurve.hxx>
#include <Geom2d_Line.hxx>
#include <Geom2d_TrimmedCurve.hxx>
#include <GeomLib.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_SurfaceOfRevolution.hxx>
#include <TColStd_Array1OfInteger.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <TColgp_Array1OfPnt.hxx>
#include <TColgp_Array1OfPnt2d.hxx>
#include <gp_Ax1.hxx>
#include <gp_Ax2d.hxx>
#include <gp_GTrsf2d.hxx>
#include <Extrema_GenLocateExtPS.hxx>
#include <Geom2d_Curve.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <gp_Ax2.hxx>
#include <gp_Vec.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <IntSurf_PntOn2S.hxx>
#include <IntTools_Context.hxx>
#include <IntTools_FClass2d.hxx>
#include <IntTools_FaceFace.hxx>
#include <IntTools_Tools.hxx>
#include <NCollection_List.hxx>
#include <Standard_ErrorHandler.hxx>
#include <TopoDS_Edge.hxx>
#include <gp_Pnt2d.hxx>

#include <atomic>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace
{

/* FreeCAD-CH ops#901: the face/face crossings OCCT 8.0.1 misses (notes/polar-pattern-901.md
 * section 9). Two near-tangent B-spline faces can cross along a short curve that OCCT's
 * surface/surface intersection never finds: its search for a start point lays a grid over the
 * whole of each surface (IntPatch_PrmPrmIntersection::PointDepart), as dense as the surface's
 * knots, and a crossing one or two grid cells wide falls between its points. The Boolean then
 * leaves an open shell, or a closed one with the wrong material.
 *
 * CrossingFiller runs OCCT's face/face step, then, for each face pair that got no curve and no
 * point, isn't marked tangent, has a freeform face and no periodic, closed or seamed one:
 * 1. restricts both faces to the parameter rectangles where they can meet (tiles of sampled
 *    boxes, a few levels), padded by their own size; nothing meets, or both still over half
 *    their face: left as OCCT found it;
 * 2. intersects the two rectangles of the same surfaces again (fuzzy 0), moved near the origin
 *    as OCCT moves a pair far from it;
 * 3. failing that, gives the intersector start points of its own: where the signed distance from
 *    a grid on the first rectangle to the second surface changes sign, bisected onto both
 *    surfaces, those on a rectangle's border first;
 * 4. keeps a curve only when a point of it lies strictly inside both faces (a curve along a
 *    boundary within tolerance is a graze, not a crossing);
 * and appends the curves kept to the pair the way PerformFF does. The rest of the Boolean
 * (MakeBlocks, the splits, the history) is OCCT's own.
 * Its numbers decide a saved result once a file holds a recovered feature (R3): they don't
 * change without a compat-change. That holds for the named constants below and for the unnamed
 * ones in the code: the 0.1 box margin, the half-face rule, the seed thresholds 1e-9 and 1e-8,
 * the three sample parameters of the curve filter. OCCT's own edge/face start points
 * (GetEFPnts) are not passed: the seeds of step 3 stand in, which only limits what is
 * recovered. */
constexpr int TileCount = 8;        // tiles per direction and level
constexpr int TileSamples = 4;      // sample intervals per tile edge
constexpr int TileLevels = 4;
constexpr double TilePad = 1.0;     // the rectangle grows by its own size on each side
constexpr int SeedGrid = 12;        // sign-change grid on the first rectangle
constexpr int MaxSeeds = 16;
constexpr int BisectSteps = 50;

struct Rect
{
    double u0, u1, v0, v1;
    double area() const
    {
        return (u1 - u0) * (v1 - v0);
    }
};

std::vector<Bnd_Box> tileBoxes(const Handle(Geom_Surface)& surface, const Rect& r)
{
    const int n = TileCount * TileSamples + 1;
    std::vector<gp_Pnt> points(static_cast<std::size_t>(n) * n);
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j < n; ++j) {
            points[static_cast<std::size_t>(i) * n + j] = surface->Value(
                r.u0 + (r.u1 - r.u0) * i / (n - 1),
                r.v0 + (r.v1 - r.v0) * j / (n - 1)
            );
        }
    }
    std::vector<Bnd_Box> boxes(static_cast<std::size_t>(TileCount) * TileCount);
    for (int a = 0; a < TileCount; ++a) {
        for (int b = 0; b < TileCount; ++b) {
            Bnd_Box box;
            for (int i = a * TileSamples; i <= (a + 1) * TileSamples; ++i) {
                for (int j = b * TileSamples; j <= (b + 1) * TileSamples; ++j) {
                    box.Add(points[static_cast<std::size_t>(i) * n + j]);
                }
            }
            box.Enlarge(0.1 * std::sqrt(box.SquareExtent()) + 1e-6);
            boxes[static_cast<std::size_t>(a) * TileCount + b] = box;
        }
    }
    return boxes;
}

/// Narrows \a r1 and \a r2 to where the two surfaces can meet; false: nowhere
bool restrictToMeeting(
    const Handle(Geom_Surface)& s1,
    Rect& r1,
    const Handle(Geom_Surface)& s2,
    Rect& r2
)
{
    const int k = TileCount;
    for (int level = 0; level < TileLevels; ++level) {
        const auto t1 = tileBoxes(s1, r1);
        const auto t2 = tileBoxes(s2, r2);
        int a0 = k, a1 = -1, b0 = k, b1 = -1, c0 = k, c1 = -1, d0 = k, d1 = -1;
        for (int i = 0; i < k * k; ++i) {
            for (int j = 0; j < k * k; ++j) {
                if (!t1[i].IsOut(t2[j])) {
                    a0 = std::min(a0, i / k);
                    a1 = std::max(a1, i / k);
                    b0 = std::min(b0, i % k);
                    b1 = std::max(b1, i % k);
                    c0 = std::min(c0, j / k);
                    c1 = std::max(c1, j / k);
                    d0 = std::min(d0, j % k);
                    d1 = std::max(d1, j % k);
                }
            }
        }
        if (a1 < 0) {
            return false;
        }
        const double du1 = (r1.u1 - r1.u0) / k;
        const double dv1 = (r1.v1 - r1.v0) / k;
        const double du2 = (r2.u1 - r2.u0) / k;
        const double dv2 = (r2.v1 - r2.v0) / k;
        r1 = {r1.u0 + a0 * du1, r1.u0 + (a1 + 1) * du1, r1.v0 + b0 * dv1, r1.v0 + (b1 + 1) * dv1};
        r2 = {r2.u0 + c0 * du2, r2.u0 + (c1 + 1) * du2, r2.v0 + d0 * dv2, r2.v0 + (d1 + 1) * dv2};
        const int kept = (a1 - a0 + 1) * (b1 - b0 + 1) + (c1 - c0 + 1) * (d1 - d0 + 1);
        if (kept > k * k) {
            break;  // little left to gain from another level
        }
    }
    return true;
}

void pad(Rect& r, const Rect& face)
{
    const double w = TilePad * (r.u1 - r.u0);
    const double h = TilePad * (r.v1 - r.v0);
    r = {std::max(face.u0, r.u0 - w),
         std::min(face.u1, r.u1 + w),
         std::max(face.v0, r.v0 - h),
         std::min(face.v1, r.v1 + h)};
}

bool analytic(GeomAbs_SurfaceType type)
{
    return type == GeomAbs_Plane || type == GeomAbs_Cylinder || type == GeomAbs_Cone
        || type == GeomAbs_Sphere || type == GeomAbs_Torus;
}

/// A face whose surface closes on itself, or that has a seam: not taken (the rectangle face and
/// the in-face test are not checked there)
bool closedOrSeamed(const TopoDS_Face& face, const BRepAdaptor_Surface& surface)
{
    if (surface.IsUClosed() || surface.IsVClosed() || surface.IsUPeriodic()
        || surface.IsVPeriodic()) {
        return true;
    }
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        if (BRep_Tool::IsClosed(TopoDS::Edge(it.Current()), face)) {
            return true;
        }
    }
    return false;
}

/// OCCT's ToleranceFF (BOPAlgo_PaveFiller_6.cxx): the pair's tolerance
double toleranceFF(const BRepAdaptor_Surface& a1, const BRepAdaptor_Surface& a2)
{
    double tol = std::max(a1.Tolerance(), a2.Tolerance());
    if (!analytic(a1.GetType()) || !analytic(a2.GetType())) {
        tol = std::max(tol, 5.e-6);
    }
    return tol;
}

/// Start points: where the signed distance from a grid on \a r1 of \a s1 to \a s2 (on \a r2)
/// changes sign, bisected onto both surfaces; border points first
NCollection_List<IntSurf_PntOn2S> startPoints(
    const Handle(Geom_Surface)& s1,
    const Rect& r1,
    const Handle(Geom_Surface)& s2,
    const Rect& r2,
    const gp_Trsf& toOrigin
)
{
    GeomAdaptor_Surface adaptor2(s2, r2.u0, r2.u1, r2.v0, r2.v1);
    double guessU = (r2.u0 + r2.u1) / 2;
    double guessV = (r2.v0 + r2.v1) / 2;
    bool haveGuess = false;
    double gap = 0;
    auto signedDistance = [&](double u, double v, double& u2, double& v2, double& distance) {
        const gp_Pnt p = s1->Value(u, v);
        bool found = false;
        if (haveGuess) {
            Extrema_GenLocateExtPS locate(adaptor2, 1e-10, 1e-10);
            locate.Perform(p, guessU, guessV);
            if (locate.IsDone()) {
                locate.Point().Parameter(u2, v2);
                found = u2 >= r2.u0 - 1e-12 && u2 <= r2.u1 + 1e-12 && v2 >= r2.v0 - 1e-12
                    && v2 <= r2.v1 + 1e-12;
            }
        }
        if (!found) {
            GeomAPI_ProjectPointOnSurf projection(p, s2, r2.u0, r2.u1, r2.v0, r2.v1);
            if (projection.NbPoints() == 0) {
                return false;
            }
            projection.LowerDistanceParameters(u2, v2);
        }
        guessU = u2;
        guessV = v2;
        haveGuess = true;
        gp_Pnt q;
        gp_Vec du;
        gp_Vec dv;
        s2->D1(u2, v2, q, du, dv);
        const gp_Vec normal = du.Crossed(dv);
        if (normal.Magnitude() < 1e-12) {
            return false;
        }
        gap = gp_Vec(q, p).Magnitude();
        distance = gp_Vec(q, p).Dot(normal.Normalized());
        return true;
    };
    const int n = SeedGrid;
    const std::size_t count = static_cast<std::size_t>(n + 1) * (n + 1);
    std::vector<double> distances(count, 0.0);
    std::vector<double> pu(count);
    std::vector<double> pv(count);
    std::vector<char> ok(count, 0);
    auto at = [&](int i, int j) {
        return static_cast<std::size_t>(i) * (n + 1) + j;
    };
    for (int i = 0; i <= n; ++i) {
        for (int j = 0; j <= n; ++j) {
            const std::size_t k = at(i, j);
            ok[k] = signedDistance(
                r1.u0 + (r1.u1 - r1.u0) * i / n,
                r1.v0 + (r1.v1 - r1.v0) * j / n,
                pu[k],
                pv[k],
                distances[k]
            );
        }
    }
    NCollection_List<IntSurf_PntOn2S> border;
    NCollection_List<IntSurf_PntOn2S> inner;
    auto seed = [&](int ia, int ja, int ib, int jb) {
        const std::size_t ka = at(ia, ja);
        const std::size_t kb = at(ib, jb);
        if (!ok[ka] || !ok[kb] || distances[ka] * distances[kb] >= 0
            || border.Extent() + inner.Extent() >= 4 * MaxSeeds) {
            return;
        }
        double ua = r1.u0 + (r1.u1 - r1.u0) * ia / n;
        double va = r1.v0 + (r1.v1 - r1.v0) * ja / n;
        double ub = r1.u0 + (r1.u1 - r1.u0) * ib / n;
        double vb = r1.v0 + (r1.v1 - r1.v0) * jb / n;
        double da = distances[ka];
        double u2 = 0;
        double v2 = 0;
        double dm = 0;
        double um = ua;
        double vm = va;
        for (int step = 0; step < BisectSteps; ++step) {
            um = (ua + ub) / 2;
            vm = (va + vb) / 2;
            if (!signedDistance(um, vm, u2, v2, dm)) {
                return;
            }
            if (dm == 0) {
                break;
            }
            if (dm * da > 0) {
                ua = um;
                va = vm;
                da = dm;
            }
            else {
                ub = um;
                vb = vm;
            }
        }
        if (std::fabs(dm) > 1e-9 || gap > 1e-8) {
            return;
        }
        IntSurf_PntOn2S point;
        point.SetValue(s1->Value(um, vm).Transformed(toOrigin), um, vm, u2, v2);
        auto onEdge = [](double x, double lo, double hi) {
            return std::fabs(x - lo) < 1e-9 * (hi - lo) || std::fabs(x - hi) < 1e-9 * (hi - lo);
        };
        const bool onBorder = onEdge(um, r1.u0, r1.u1) || onEdge(vm, r1.v0, r1.v1)
            || onEdge(u2, r2.u0, r2.u1) || onEdge(v2, r2.v0, r2.v1);
        (onBorder ? border : inner).Append(point);
    };
    for (int i = 0; i <= n; ++i) {
        for (int j = 0; j <= n; ++j) {
            if (i < n) {
                seed(i, j, i + 1, j);
            }
            if (j < n) {
                seed(i, j, i, j + 1);
            }
        }
    }
    for (const auto& point : inner) {
        if (border.Extent() >= MaxSeeds) {
            break;
        }
        border.Append(point);
    }
    return border;
}

/* FreeCAD-CH ops#1082 (notes/gasket-volume-class-v.md section 7.8): OCCT's analytic
 * cylinder/cylinder intersection (the quadric/quadric path of IntPatch) misses or misplaces the
 * curves of two cylinders whose axes are a few degrees apart (measured up to 15 deg), silently:
 * the result is valid and the BOP check passes, but material is lost or kept. The
 * implicit/parametric intersection of the same pair is right. So for each face pair of two
 * cylinders whose axes are neither parallel nor more than WrapAngleMax apart, the filler
 * intersects the pair again with the smaller cylinder's surface replaced by a
 * Geom_SurfaceOfRevolution of one of its rulings, and the curves and points found replace OCCT's.
 * The wrapper has the cylinder's own u, and its v in units of the radius (wrapperOf), so the
 * pcurves found, their v multiplied by the radius, are pcurves on the original face:
 * the faces, edges and history the Boolean builds from them stay on the cylinders. Parallel axes
 * never failed and stay on OCCT's path, as do near-equal radii with meeting axes and pairs near
 * external tangency (isWrapPair).
 * The backstop checks each curve set's tolerances (wrapCheckBound): a pair the wrapper fails on,
 * finds nothing in where OCCT found curves, or whose curves fail the check keeps OCCT's curves
 * with a console warning when those pass the same check; when they don't either, the Boolean
 * fails with a message naming the pairs (Build), never returning a set that failed. Its numbers
 * (the band, the near-equal bounds, the check's bound) decide a saved result (R3): they don't
 * change without a compat-change. */
/// ops#1082, tests only: every Boolean's pairs in the band and failures, since the start
/// (Part.__cylinderWrapCounts__)
std::atomic<int> WrapPairsTotal {0};
std::atomic<int> WrapFailedTotal {0};

/// ops#1082, tests only: FREECAD_CH_WRAP_FAIL = "on" makes every pair in the band fail, to test
/// the warning and the fallback to OCCT's curves
/// An environment variable's value, empty when unset
std::string envValue(const char* name)
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, name) != 0 || !value) {
        return {};
    }
    std::string result(value);
    std::free(value);
    return result;
#else
    const char* value = std::getenv(name);
    return value ? std::string(value) : std::string();
#endif
}

bool wrapFailForced()
{
    return envValue("FREECAD_CH_WRAP_FAIL") == "on";
}

/// ops#1082, sweeps only: FREECAD_CH_WRAP_LOG = "on" prints each wrapped pair's curve tolerances
/// and the backstop's decision
bool wrapLog()
{
    return envValue("FREECAD_CH_WRAP_LOG") == "on";
}

/// An environment variable's value as a number, or \a fallback when unset or not a number (tests
/// and sweeps only)
double envNumber(const char* name, double fallback)
{
    const std::string value = envValue(name);
    if (value.empty()) {
        return fallback;
    }
    char* end = nullptr;
    const double number = std::strtod(value.c_str(), &end);
    return end != value.c_str() ? number : fallback;
}

constexpr double WrapAngleMin = 1e-9;                // rad: below it, the axes count as parallel
constexpr double WrapAngleMax = 0.5235987755982988;  // rad, 30 deg
/// Near-equal radii with meeting axes stay on OCCT's path (isWrapPair): radius difference and
/// axis gap each at most this fraction of the larger radius. Measured (ops#1082 V1 PR, r 10-1000,
/// 0.3-25 deg): the wrapper's walk went wrong near that saddle up to a difference of 3e-4 r (axes
/// meeting) and a gap of 1e-4 r, where OCCT was right; it was right from 5e-4 r and 1e-3 r.
/// FREECAD_CH_WRAP_EQUAL_DR and FREECAD_CH_WRAP_EQUAL_GAP override them (tests and sweeps only)
constexpr double WrapEqualDr = 1e-3;
constexpr double WrapEqualGap = 1e-3;
/// Pairs near external tangency stay on OCCT's path too (isWrapPair): |g - (r1 + r2)| at most this
/// fraction of the smaller radius, g the axis gap. There the common region is a sliver of depth
/// r1 + r2 - g, and the wrapper's B-spline curves, well inside the backstop's bound, moved its volume
/// by 1e-4 to 5e-2 where OCCT's exact quadric path was right (ops#1082 V1 r3 review; c884).
/// Measured (r 0.75-2000, radii 1:1 to 1:13, 1-25 deg, depth 1e-3 to 0.3 of the smaller radius):
/// the wrapper went wrong up to a depth of 0.02 r and was right from 0.03 r; OCCT was right there
/// but for two rows near 1 deg (to 5.9e-4). Internal tangency stays wrapped (OCCT lost 6e-3 there).
/// FREECAD_CH_WRAP_TANGENT overrides it (tests and sweeps only; 0 switches the gate off)
constexpr double WrapTangentDepth = 0.05;
/// The backstop (CrossingFiller::wrapCylinders): a curve set passes when each curve's tolerance is
/// at most WrapCheckRel x the smaller radius, and at least WrapCheckFloor. Measured (ops#1082 V1
/// PR): wrong sets carried 6.4e-3 r (OCCT, near-parallel axes) to 0.56 r (OCCT's small-tilt miss),
/// the wrapper's off-surface chords 1.5e-2 r and more; right sets up to 4e-4 r (near tangency).
/// It sees off-surface curves only, not missing ones. WrapCheckOn false switches the backstop off
/// (every set passes).
/// FREECAD_CH_WRAP_CHECK_REL and FREECAD_CH_WRAP_CHECK_FLOOR override the bound (tests only)
constexpr bool WrapCheckOn = true;
constexpr double WrapCheckRel = 1e-3;
constexpr double WrapCheckFloor = 1e-6;

/// The cylinder under \a surface (itself or a trimmed one), or null
Handle(Geom_CylindricalSurface) cylinderOf(const Handle(Geom_Surface)& surface)
{
    Handle(Geom_Surface) basis = surface;
    if (auto trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(basis)) {
        basis = trimmed->BasisSurface();
    }
    return Handle(Geom_CylindricalSurface)::DownCast(basis);
}

/// Whether two axes are in the wrapper's band; the angle from the cross product, so that axes
/// parallel up to rounding stay out
bool inWrapBand(const gp_Dir& a, const gp_Dir& b)
{
    const double angle = std::atan2(gp_Vec(a).Crossed(gp_Vec(b)).Magnitude(), std::fabs(a.Dot(b)));
    return angle > WrapAngleMin && angle <= WrapAngleMax;
}

/// Whether two cylinders (locations applied) are a pair the wrapper takes: axes in the band, and
/// not of near-equal radius with meeting axes (WrapEqualDr, WrapEqualGap), and not near external
/// tangency (WrapTangentDepth). Exactly equal and meeting, OCCT intersects them in two ellipses (a
/// mitred or crossing pipe); near-equal, the wrapper's walk goes wrong near the saddle where OCCT is
/// right; near external tangency, the wrapper's curves misplace the thin sliver (ops#1082 V1)
bool isWrapPair(const Handle(Geom_CylindricalSurface)& c1, const Handle(Geom_CylindricalSurface)& c2)
{
    const gp_Ax1& a1 = c1->Axis();
    const gp_Ax1& a2 = c2->Axis();
    if (!inWrapBand(a1.Direction(), a2.Direction())) {
        return false;
    }
    const double r1 = c1->Radius();
    const double r2 = c2->Radius();
    const gp_Vec normal = gp_Vec(a1.Direction()).Crossed(gp_Vec(a2.Direction()));
    const double axisGap = std::fabs(gp_Vec(a1.Location(), a2.Location()).Dot(normal))
        / normal.Magnitude();
    const double tangent = envNumber("FREECAD_CH_WRAP_TANGENT", WrapTangentDepth)
        * std::min(r1, r2);
    if (tangent > 0.0 && std::fabs(axisGap - (r1 + r2)) <= tangent) {
        return false;
    }
    const double larger = std::max(r1, r2);
    const double dr = std::max(
        Precision::Confusion(),
        envNumber("FREECAD_CH_WRAP_EQUAL_DR", WrapEqualDr) * larger
    );
    if (std::fabs(r1 - r2) > dr) {
        return true;
    }
    const double gap = std::max(
        Precision::Confusion(),
        envNumber("FREECAD_CH_WRAP_EQUAL_GAP", WrapEqualGap) * larger
    );
    return axisGap > gap;
}

/// The backstop's bound on a curve's tolerance for a pair whose smaller radius is \a radius
double wrapCheckBound(double radius)
{
    return std::max(
        envNumber("FREECAD_CH_WRAP_CHECK_REL", WrapCheckRel) * radius,
        envNumber("FREECAD_CH_WRAP_CHECK_FLOOR", WrapCheckFloor)
    );
}

/// \a pcurve with its v multiplied by \a factor, its parameter kept; null when it can't be done
Handle(Geom2d_Curve) vScaled(const Handle(Geom2d_Curve)& pcurve, double factor)
{
    if (pcurve.IsNull()) {
        return pcurve;
    }
    gp_GTrsf2d stretch;
    stretch.SetAffinity(gp_Ax2d(gp_Pnt2d(0, 0), gp_Dir2d(1, 0)), factor);
    return GeomLib::GTransform(pcurve, stretch);
}

/// \a surface (a cylinder or a trimmed one) as the revolution of one of its rulings about its
/// axis, with the cylinder's u and with v in units of \a unit (the radius): v = unit * v'. The
/// intersection's walk steps and tests in the wrapper's (u, v) plane as if it were Euclidean
/// (a step is 1/1000 of each range); with v a length, as on the cylinder and on the extrusion of
/// its circle, that plane is stretched by the radius, and from a radius of some hundreds, or a
/// face some metres long, the walk joined far points and walked branches twice (ops#1082 V1).
/// The ruling is a degree 1 B-spline over the face's v range \a v0 to \a v1 and a margin (a
/// line's parameter is its length). u is the same angle for a right- or left-handed position
Handle(Geom_Surface) wrapperOf(const Handle(Geom_Surface)& surface, double unit, double v0, double v1)
{
    const Handle(Geom_CylindricalSurface) cylinder = cylinderOf(surface);
    if (cylinder.IsNull() || !(unit > 0.0) || !(v1 >= v0)) {
        return {};
    }
    double tu0 = 0, tu1 = 0, tv0 = 0, tv1 = 0;
    bool uTrimmed = false;
    bool vTrimmed = false;
    if (auto trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface)) {
        trimmed->Bounds(tu0, tu1, tv0, tv1);
        // A trim in one direction only leaves the other infinite: trim the wrapper the same way
        uTrimmed = !Precision::IsInfinite(tu0) && !Precision::IsInfinite(tu1);
        vTrimmed = !Precision::IsInfinite(tv0) && !Precision::IsInfinite(tv1);
        if (vTrimmed) {
            v0 = std::min(v0, tv0);
            v1 = std::max(v1, tv1);
        }
    }
    const gp_Ax3& position = cylinder->Position();
    const gp_Dir normal = position.XDirection().Crossed(position.YDirection());
    const double margin = 0.1 * (v1 - v0) + unit;
    const double a = (v0 - margin) / unit;
    const double b = (v1 + margin) / unit;
    const gp_Pnt foot =
        position.Location().Translated(gp_Vec(position.XDirection()) * cylinder->Radius());
    TColgp_Array1OfPnt poles(1, 2);
    poles(1) = foot.Translated(gp_Vec(position.Direction()) * (a * unit));
    poles(2) = foot.Translated(gp_Vec(position.Direction()) * (b * unit));
    TColStd_Array1OfReal knots(1, 2);
    knots(1) = a;
    knots(2) = b;
    TColStd_Array1OfInteger multiplicities(1, 2);
    multiplicities(1) = 2;
    multiplicities(2) = 2;
    Handle(Geom_Curve) ruling = new Geom_BSplineCurve(poles, knots, multiplicities, 1);
    Handle(Geom_Surface) wrapper =
        new Geom_SurfaceOfRevolution(ruling, gp_Ax1(position.Location(), normal));
    if (uTrimmed && vTrimmed) {
        wrapper = new Geom_RectangularTrimmedSurface(wrapper, tu0, tu1, tv0 / unit, tv1 / unit);
    }
    else if (uTrimmed) {
        wrapper = new Geom_RectangularTrimmedSurface(wrapper, tu0, tu1, true);
    }
    else if (vTrimmed) {
        wrapper = new Geom_RectangularTrimmedSurface(wrapper, tv0 / unit, tv1 / unit, false);
    }
    return wrapper;
}

/// Puts the wrapper surface under one face and keeps everything else: the face's pcurves are
/// valid on it once their v is in the wrapper's unit
class WrapFace: public BRepTools_Modification
{
public:
    WrapFace(const TopoDS_Face& face, const Handle(Geom_Surface)& wrapper, double unit)
        : face(face)
        , wrapper(wrapper)
        , unit(unit)
    {}

    bool failed = false;  ///< a pcurve could not be put in the wrapper's unit

    bool NewSurface(
        const TopoDS_Face& f,
        Handle(Geom_Surface)& s,
        TopLoc_Location& location,
        double& tolerance,
        bool& reverseWires,
        bool& reverseFace
    ) override
    {
        if (!f.IsSame(face)) {
            return false;
        }
        BRep_Tool::Surface(f, location);
        s = wrapper;
        tolerance = BRep_Tool::Tolerance(f);
        reverseWires = false;
        reverseFace = false;
        return true;
    }
    bool NewCurve(const TopoDS_Edge&, Handle(Geom_Curve)&, TopLoc_Location&, double&) override
    {
        return false;
    }
    bool NewPoint(const TopoDS_Vertex&, gp_Pnt&, double&) override
    {
        return false;
    }
    bool NewCurve2d(
        const TopoDS_Edge& e,
        const TopoDS_Face& f,
        const TopoDS_Edge&,
        const TopoDS_Face&,
        Handle(Geom2d_Curve)& c,
        double& tolerance
    ) override
    {
        if (!f.IsSame(face)) {
            return false;
        }
        double first = 0;
        double last = 0;
        c = BRep_Tool::CurveOnSurface(e, f, first, last);
        tolerance = BRep_Tool::Tolerance(e);
        if (c.IsNull()) {
            return false;
        }
        Handle(Geom2d_Curve) basis = c;
        if (auto trimmed = Handle(Geom2d_TrimmedCurve)::DownCast(basis)) {
            basis = trimmed->BasisCurve();
        }
        if (!Handle(Geom2d_Line)::DownCast(basis).IsNull()) {
            // A line's parameter is its length: a degree 1 B-spline keeps the edge's parameter
            const gp_Pnt2d p0 = c->Value(first);
            const gp_Pnt2d p1 = c->Value(last);
            TColgp_Array1OfPnt2d poles(1, 2);
            poles(1) = gp_Pnt2d(p0.X(), p0.Y() / unit);
            poles(2) = gp_Pnt2d(p1.X(), p1.Y() / unit);
            TColStd_Array1OfReal knots(1, 2);
            knots(1) = first;
            knots(2) = last;
            TColStd_Array1OfInteger multiplicities(1, 2);
            multiplicities(1) = 2;
            multiplicities(2) = 2;
            c = new Geom2d_BSplineCurve(poles, knots, multiplicities, 1);
        }
        else {
            c = vScaled(new Geom2d_TrimmedCurve(c, first, last), 1.0 / unit);
        }
        if (c.IsNull()) {
            failed = true;
            return false;
        }
        return true;
    }
    bool NewParameter(const TopoDS_Vertex&, const TopoDS_Edge&, double&, double&) override
    {
        return false;
    }
    GeomAbs_Shape Continuity(
        const TopoDS_Edge& e,
        const TopoDS_Face& f1,
        const TopoDS_Face& f2,
        const TopoDS_Edge&,
        const TopoDS_Face&,
        const TopoDS_Face&
    ) override
    {
        return BRep_Tool::Continuity(e, f1, f2);
    }

private:
    TopoDS_Face face;
    Handle(Geom_Surface) wrapper;
    double unit;
};

class CrossingFiller: public BOPAlgo_PaveFiller
{
public:
    explicit CrossingFiller(const Handle(NCollection_BaseAllocator)& allocator)
        : BOPAlgo_PaveFiller(allocator)
    {}

    bool recoverCrossings = false;  ///< ops#901's retries (the wrapper of ops#1082 always runs)
    int retried = 0;                ///< pairs intersected again
    int recovered = 0;              ///< pairs that got a curve
    int curves = 0;                 ///< curves added
    int wrapped = 0;                ///< ops#1082: cylinder pairs intersected through the wrapper
    int wrapFailed = 0;             ///< of those, pairs left as OCCT found them
    int wrapRefused = 0;            ///< of those, pairs where neither curve set passed the check
    std::string refusedPairs;       ///< the refused pairs, for the message

protected:
    void PerformFF(const Message_ProgressRange& range) override
    {
        Message_ProgressScope scope(range, nullptr, 10);
        BOPAlgo_PaveFiller::PerformFF(scope.Next(9));
        if (HasErrors()) {
            return;
        }
        auto& pairs = myDS->InterfFF();
        Message_ProgressScope retries(scope.Next(), nullptr, std::max(pairs.Length(), 1));
        for (int k = 0; k < pairs.Length(); ++k, retries.Next()) {
            if (UserBreak(retries)) {
                return;
            }
            BOPDS_InterfFF& pair = pairs.ChangeValue(k);
            {
                int n1 = 0;
                int n2 = 0;
                pair.Indices(n1, n2);
                bool done = false;
                try {
                    OCC_CATCH_SIGNALS
                    done = wrapCylinders(pair, n1, n2);
                }
                catch (const Standard_Failure&) {
                    keepOcct(pair, n1, n2, false);  // left as OCCT found it, if it passes
                    done = true;
                }
                if (done || !recoverCrossings) {
                    continue;
                }
            }
            if (pair.Curves().Length() > 0 || pair.Points().Length() > 0 || pair.TangentFaces()) {
                continue;
            }
            int n1 = 0;
            int n2 = 0;
            pair.Indices(n1, n2);
            try {
                OCC_CATCH_SIGNALS
                recover(pair, n1, n2);
            }
            catch (const Standard_Failure&) {
                // left as OCCT found it
            }
        }
    }

private:
    /// ops#1082: a pair of two cylinders in the band intersected again through the wrapper of the
    /// smaller one, its curves and points replacing OCCT's; true for every pair in the band
    bool wrapCylinders(BOPDS_InterfFF& pair, int n1, int n2)
    {
        const TopoDS_Face f1 = TopoDS::Face(myDS->Shape(n1));
        const TopoDS_Face f2 = TopoDS::Face(myDS->Shape(n2));
        // With the faces' locations applied, for the axes
        const Handle(Geom_CylindricalSurface) c1 = cylinderOf(BRep_Tool::Surface(f1));
        const Handle(Geom_CylindricalSurface) c2 = cylinderOf(BRep_Tool::Surface(f2));
        if (c1.IsNull() || c2.IsNull() || !isWrapPair(c1, c2)) {
            return false;
        }
        ++wrapped;
        if (wrapFailForced()) {
            throw Standard_Failure("ops#1082: wrapper failure forced (FREECAD_CH_WRAP_FAIL)");
        }
        const bool wrapFirst = c1->Radius() <= c2->Radius();
        const TopoDS_Face& smaller = wrapFirst ? f1 : f2;
        // The wrapper's v is in units of the radius (wrapperOf)
        const double unit = std::min(c1->Radius(), c2->Radius());
        double faceU0 = 0, faceU1 = 0, faceV0 = 0, faceV1 = 0;
        BRepTools::UVBounds(smaller, faceU0, faceU1, faceV0, faceV1);
        TopLoc_Location location;
        const Handle(Geom_Surface) wrapper =
            wrapperOf(BRep_Tool::Surface(smaller, location), unit, faceV0, faceV1);
        if (wrapper.IsNull()) {
            keepOcct(pair, n1, n2, false);
            return true;
        }
        Handle(WrapFace) wrapFace = new WrapFace(smaller, wrapper, unit);
        BRepTools_Modifier modifier(smaller, wrapFace);
        if (!modifier.IsDone() || wrapFace->failed
            || modifier.ModifiedShape(smaller).ShapeType() != TopAbs_FACE) {
            keepOcct(pair, n1, n2, false);
            return true;
        }
        const TopoDS_Face w = TopoDS::Face(modifier.ModifiedShape(smaller));
        TopoDS_Face g1 = wrapFirst ? w : f1;
        TopoDS_Face g2 = wrapFirst ? f2 : w;
        // Far from the origin, intersect near it, as PerformFF does (BOPAlgo_FaceFace::Perform)
        gp_Trsf toOrigin;
        const bool moved = BOPAlgo_Tools::TrsfToPoint(
            myDS->ShapeInfo(n1).Box(),
            myDS->ShapeInfo(n2).Box(),
            toOrigin
        );
        if (moved) {
            g1.Move(TopLoc_Location(toOrigin));
            g2.Move(TopLoc_Location(toOrigin));
        }
        IntTools_FaceFace intersector;
        intersector.SetParameters(
            mySectionAttribute.Approximation(),
            mySectionAttribute.PCurveOnS1(),
            mySectionAttribute.PCurveOnS2(),
            1.e-7
        );
        intersector.SetFuzzyValue(myFuzzyValue);
        intersector.Perform(g1, g2, false);
        if (!intersector.IsDone()) {
            keepOcct(pair, n1, n2, false);
            return true;
        }
        intersector.PrepareLines3D(false);
        // OCCT's tolerances for the pair, of the original (analytic) faces
        const double tolFF =
            toleranceFF(BRepAdaptor_Surface(f1, false), BRepAdaptor_Surface(f2, false));
        const double boxExpand = tolFF
            + std::max(BRep_Tool::MaxTolerance(f1, TopAbs_VERTEX),
                       BRep_Tool::MaxTolerance(f2, TopAbs_VERTEX));
        // Everything that can throw first: a failure leaves OCCT's curves in place
        const gp_Trsf back = toOrigin.Inverted();
        const double bound = wrapCheckBound(unit);
        bool passed = true;    // the backstop: every curve's tolerance within the bound
        double worst = 0.0;    // the largest curve tolerance, for the log
        std::vector<std::pair<IntTools_Curve, Bnd_Box>> newCurves;
        const auto& lines = intersector.Lines();
        for (int i = 1; i <= lines.Length(); ++i) {
            IntTools_Curve curve = lines(i);
            if (moved) {
                curve.Curve()->Transform(back);
            }
            // The wrapped face's pcurve back in the cylinder's v; one that can't be is left out,
            // and the filler projects the curve itself
            if (wrapFirst) {
                curve.SetFirstCurve2d(vScaled(curve.FirstCurve2d(), unit));
            }
            else {
                curve.SetSecondCurve2d(vScaled(curve.SecondCurve2d(), unit));
            }
            worst = std::max(worst, curve.Tolerance());
            if (WrapCheckOn && !(curve.Tolerance() <= bound)) {
                passed = false;
            }
            Bnd_Box box;
            if (!IntTools_Tools::CheckCurve(curve, box)) {
                // Degenerate (OCCT drops these too); one over the bound has failed above
                continue;
            }
            box.Enlarge(boxExpand);
            newCurves.emplace_back(curve, box);
        }
        struct NewPoint
        {
            gp_Pnt p;
            gp_Pnt2d p1, p2;
        };
        std::vector<NewPoint> newPoints;
        const auto& points = intersector.Points();
        for (int i = 1; i <= points.Length(); ++i) {
            gp_Pnt p = points(i).P1().Pnt();
            if (moved) {
                p.Transform(back);
            }
            double u1 = 0, v1 = 0, u2 = 0, v2 = 0;
            points(i).P1().Parameters(u1, v1);
            points(i).P2().Parameters(u2, v2);
            (wrapFirst ? v1 : v2) *= unit;
            newPoints.push_back({p, gp_Pnt2d(u1, v1), gp_Pnt2d(u2, v2)});
        }
        if (wrapLog()) {
            Base::Console().message(
                "ops#1082 wrap: faces %d %d, r %.17g, wrapper curves %d, worst tolerance/r %.3g, "
                "%s\n",
                n1,
                n2,
                unit,
                lines.Length(),
                worst / unit,
                passed ? "passed" : "failed"
            );
        }
        if (!passed) {
            // Off-surface curves: OCCT's when they pass the same check, else a refusal
            keepOcct(pair, n1, n2, true);
            return true;
        }
        if ((newCurves.empty() && pair.Curves().Length() > 0)
            || (newCurves.empty() && newPoints.empty() && pair.Points().Length() > 0)) {
            // The wrapper found no curve where OCCT found curves, or nothing where OCCT found
            // points: keep OCCT's if they pass, and say so
            keepOcct(pair, n1, n2, false);
            return true;
        }
        auto& curvesOut = pair.ChangeCurves();
        auto& pointsOut = pair.ChangePoints();
        curvesOut.Clear();
        pointsOut.Clear();
        for (const auto& [curve, box] : newCurves) {
            BOPDS_Curve& kept = curvesOut.Appended();
            kept.SetCurve(curve);
            kept.SetBox(box);
            kept.SetTolerance(std::max(curve.Tolerance(), tolFF));
        }
        for (const NewPoint& point : newPoints) {
            BOPDS_Point& kept = pointsOut.Appended();
            kept.SetPnt(point.p);
            kept.SetPnt2D1(point.p1);
            kept.SetPnt2D2(point.p2);
        }
        pair.SetTangentFaces(intersector.TangentFaces());
        if (curvesOut.Length() > 0 || pointsOut.Length() > 0) {
            myDS->AddInterf(n1, n2);
        }
        return true;
    }

    /// ops#1082: a wrapped pair left with OCCT's curves, when they pass the backstop's check
    /// (counted in wrapFailed, warned); otherwise counted in wrapRefused and named, and the
    /// Boolean fails (Build). With \a wrapperFoundCurves, the wrapper found curves that failed the
    /// check, so OCCT finding none fails too
    void keepOcct(const BOPDS_InterfFF& pair, int n1, int n2, bool wrapperFoundCurves)
    {
        bool passed = true;
        double worst = 0.0;
        double radius = 0.0;
        if (WrapCheckOn) {
            const Handle(Geom_CylindricalSurface) c1 =
                cylinderOf(BRep_Tool::Surface(TopoDS::Face(myDS->Shape(n1))));
            const Handle(Geom_CylindricalSurface) c2 =
                cylinderOf(BRep_Tool::Surface(TopoDS::Face(myDS->Shape(n2))));
            radius = (c1.IsNull() || c2.IsNull()) ? 0.0 : std::min(c1->Radius(), c2->Radius());
            const double bound = wrapCheckBound(radius);
            const auto& curvesIn = pair.Curves();
            for (int i = 0; i < curvesIn.Length(); ++i) {
                worst = std::max(worst, curvesIn(i).Tolerance());
                if (!(curvesIn(i).Tolerance() <= bound)) {
                    passed = false;
                }
            }
            if (wrapperFoundCurves && curvesIn.Length() == 0 && pair.Points().Length() == 0) {
                passed = false;
            }
        }
        if (wrapLog()) {
            Base::Console().message(
                "ops#1082 wrap: faces %d %d, OCCT's curves %d, worst tolerance %.3g, %s\n",
                n1,
                n2,
                pair.Curves().Length(),
                worst,
                passed ? "kept" : "refused"
            );
        }
        if (passed) {
            ++wrapFailed;
            return;
        }
        ++wrapRefused;
        refusedPairs += (refusedPairs.empty() ? "" : ", ") + std::to_string(n1) + "/"
            + std::to_string(n2) + " (r " + std::to_string(radius) + ")";
    }

    void recover(BOPDS_InterfFF& pair, int n1, int n2)
    {
        const TopoDS_Face f1 = TopoDS::Face(myDS->Shape(n1));
        const TopoDS_Face f2 = TopoDS::Face(myDS->Shape(n2));
        BRepAdaptor_Surface a1(f1, false);
        BRepAdaptor_Surface a2(f2, false);
        if (analytic(a1.GetType()) && analytic(a2.GetType())) {
            return;
        }
        if (closedOrSeamed(f1, a1) || closedOrSeamed(f2, a2)) {
            return;
        }
        Rect face1 {};
        Rect face2 {};
        BRepTools::UVBounds(f1, face1.u0, face1.u1, face1.v0, face1.v1);
        BRepTools::UVBounds(f2, face2.u0, face2.u1, face2.v0, face2.v1);
        if (face1.area() <= 0 || face2.area() <= 0) {
            return;
        }
        // BRep_Tool::Surface(face): the surface with the face's location applied
        const Handle(Geom_Surface) s1 = BRep_Tool::Surface(f1);
        const Handle(Geom_Surface) s2 = BRep_Tool::Surface(f2);
        Rect r1 = face1;
        Rect r2 = face2;
        if (!restrictToMeeting(s1, r1, s2, r2)) {
            return;
        }
        if (r1.area() / face1.area() > 0.5 && r2.area() / face2.area() > 0.5) {
            return;  // the same question OCCT answered
        }
        ++retried;
        pad(r1, face1);
        pad(r2, face2);
        // Far from the origin, intersect near it, as PerformFF does (BOPAlgo_FaceFace::Perform)
        gp_Trsf toOrigin;
        const bool moved = BOPAlgo_Tools::TrsfToPoint(
            myDS->ShapeInfo(n1).Box(),
            myDS->ShapeInfo(n2).Box(),
            toOrigin
        );
        TopoDS_Face g1 = BRepBuilderAPI_MakeFace(s1, r1.u0, r1.u1, r1.v0, r1.v1, Precision::Confusion());
        TopoDS_Face g2 = BRepBuilderAPI_MakeFace(s2, r2.u0, r2.u1, r2.v0, r2.v1, Precision::Confusion());
        if (moved) {
            g1.Move(TopLoc_Location(toOrigin));
            g2.Move(TopLoc_Location(toOrigin));
        }
        const double tolFF = toleranceFF(a1, a2);
        const double boxExpand = tolFF
            + std::max(BRep_Tool::MaxTolerance(f1, TopAbs_VERTEX),
                       BRep_Tool::MaxTolerance(f2, TopAbs_VERTEX));
        int added = 0;
        for (int attempt = 0; attempt < 2 && added == 0; ++attempt) {
            IntTools_FaceFace intersector;
            intersector.SetParameters(true, true, true, 1.e-7);
            intersector.SetFuzzyValue(0.0);
            if (attempt == 1) {
                NCollection_List<IntSurf_PntOn2S> seeds =
                    startPoints(s1, r1, s2, r2, moved ? toOrigin : gp_Trsf());
                if (seeds.IsEmpty()) {
                    break;
                }
                intersector.SetList(seeds);
            }
            intersector.Perform(g1, g2, false);
            if (!intersector.IsDone()) {
                continue;
            }
            intersector.PrepareLines3D(false);
            const auto& lines = intersector.Lines();
            for (int i = 1; i <= lines.Length(); ++i) {
                IntTools_Curve curve = lines(i);
                if (moved) {
                    curve.Curve()->Transform(toOrigin.Inverted());
                }
                Bnd_Box box;
                if (!IntTools_Tools::CheckCurve(curve, box)) {
                    continue;
                }
                if (!crossesBoth(curve, f1, f2)) {
                    continue;
                }
                BOPDS_Curve& kept = pair.ChangeCurves().Appended();
                kept.SetCurve(curve);
                box.Enlarge(boxExpand);
                kept.SetBox(box);
                kept.SetTolerance(std::max(curve.Tolerance(), tolFF));
                ++added;
            }
        }
        if (added > 0) {
            myDS->AddInterf(n1, n2);
            ++recovered;
            curves += added;
        }
    }

    /// A point of \a curve lies strictly inside both faces
    bool crossesBoth(const IntTools_Curve& curve, const TopoDS_Face& f1, const TopoDS_Face& f2)
    {
        const Handle(Geom_Curve)& c = curve.Curve();
        const double first = c->FirstParameter();
        const double last = c->LastParameter();
        for (double t : {0.5, 0.25, 0.75}) {
            const gp_Pnt p = c->Value(first + (last - first) * t);
            bool inside = true;
            for (const TopoDS_Face* face : {&f1, &f2}) {
                GeomAPI_ProjectPointOnSurf projection(p, BRep_Tool::Surface(*face));
                if (projection.NbPoints() == 0) {
                    inside = false;
                    break;
                }
                double u = 0;
                double v = 0;
                projection.LowerDistanceParameters(u, v);
                if (myContext->FClass2d(*face).Perform(gp_Pnt2d(u, v)) != TopAbs_IN) {
                    inside = false;
                    break;
                }
            }
            if (inside) {
                return true;
            }
        }
        return false;
    }
};

}  // namespace

FCBRepAlgoAPI_BooleanOperation::FCBRepAlgoAPI_BooleanOperation()
{
    SetRunParallel(Standard_True);
    SetNonDestructive(Standard_True);
}


FCBRepAlgoAPI_BooleanOperation::FCBRepAlgoAPI_BooleanOperation(
    const TopoDS_Shape& theS1,
    const TopoDS_Shape& theS2,
    const BOPAlgo_Operation theOperation
)
    : BRepAlgoAPI_BooleanOperation(theS1, theS2, theOperation)
{
    if (!BRepCheck_Analyzer(theS1).IsValid()) {
        Base::Console().warning("Base shape is not valid for boolean operation");
    }

    if (!BRepCheck_Analyzer(theS2).IsValid()) {
        Base::Console().warning("Tool shape is not valid for boolean operation");
    }

    setAutoFuzzy();
    SetRunParallel(Standard_True);
    SetNonDestructive(Standard_True);
}

void FCBRepAlgoAPI_BooleanOperation::setAutoFuzzy()
{
    FCBRepAlgoAPIHelper::setAutoFuzzy(this);
}


void FCBRepAlgoAPIHelper::setAutoFuzzy(BRepAlgoAPI_BooleanOperation* op)
{
    Bnd_Box bounds;
    for (TopTools_ListOfShape::Iterator it(op->Arguments()); it.More(); it.Next()) {
        BRepBndLib::Add(it.Value(), bounds);
    }
    for (TopTools_ListOfShape::Iterator it(op->Tools()); it.More(); it.Next()) {
        BRepBndLib::Add(it.Value(), bounds);
    }
    op->SetFuzzyValue(
        Part::FuzzyHelper::getBooleanFuzzy() * sqrt(bounds.SquareExtent()) * Precision::Confusion()
    );
}

void FCBRepAlgoAPIHelper::setAutoFuzzy(BRepAlgoAPI_BuilderAlgo* op)
{
    Bnd_Box bounds;
    for (TopTools_ListOfShape::Iterator it(op->Arguments()); it.More(); it.Next()) {
        BRepBndLib::Add(it.Value(), bounds);
    }
    op->SetFuzzyValue(
        Part::FuzzyHelper::getBooleanFuzzy() * sqrt(bounds.SquareExtent()) * Precision::Confusion()
    );
}

void FCBRepAlgoAPIHelper::refuseFacesWithoutWidth(const TopTools_ListOfShape& shapes)
{
    TopTools_IndexedMapOfShape faces;
    for (TopTools_ListOfShape::Iterator it(shapes); it.More(); it.Next()) {
        TopExp::MapShapes(it.Value(), TopAbs_FACE, faces);
    }
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face& face = TopoDS::Face(faces(i));
        TopLoc_Location location;
        const Handle(Geom_Surface)& surface = BRep_Tool::Surface(face, location);
        if (surface.IsNull()) {
            continue;
        }
        const GeomAbs_SurfaceType type = GeomAdaptor_Surface(surface).GetType();
        if (type == GeomAbs_Plane || type == GeomAbs_Cylinder) {
            continue;
        }
        double u0 = 0.0, u1 = 0.0, v0 = 0.0, v1 = 0.0;
        BRepTools::UVBounds(face, u0, u1, v0, v1);
        // Also a range that is NaN or reversed
        if (!(u1 - u0 >= Precision::PConfusion()) || !(v1 - v0 >= Precision::PConfusion())) {
            throw Standard_ConstructionError(
                "an input has a face of no width (no area), on which OCCT's intersection would "
                "not end"
            );
        }
    }
}

namespace
{
/// The solids of the shapes in \a list, also inside compounds and compsolids
std::vector<TopoDS_Shape> solidsOf(const TopTools_ListOfShape& list)
{
    std::vector<TopoDS_Shape> solids;
    for (TopTools_ListOfShape::Iterator it(list); it.More(); it.Next()) {
        for (TopExp_Explorer xp(it.Value(), TopAbs_SOLID); xp.More(); xp.Next()) {
            solids.push_back(xp.Current());
        }
    }
    return solids;
}

/// The shapes that aren't compounds in \a shape's compound tree, as Build's piecewise paths count
/// them (RecursiveCutCompound, RecursiveAddTools)
int leafCount(const TopoDS_Shape& shape)
{
    if (shape.ShapeType() != TopAbs_COMPOUND) {
        return 1;
    }
    int count = 0;
    for (TopoDS_Iterator it(shape); it.More(); it.Next()) {
        count += leafCount(it.Value());
    }
    return count;
}

/// Whether the boolean left no trace of \a tool: every face deleted, as a cut that removed nothing
/// leaves them (a void's faces stay, reversed), or every face kept unchanged, as a fuse that
/// merged nothing leaves them
bool leftNoTrace(BRepAlgoAPI_BooleanOperation* op, const TopoDS_Shape& tool, bool deleted)
{
    TopExp_Explorer xp(tool, TopAbs_FACE);
    if (!xp.More()) {
        return false;
    }
    for (; xp.More(); xp.Next()) {
        if (!op->Modified(xp.Current()).IsEmpty() || op->IsDeleted(xp.Current()) != deleted) {
            return false;
        }
    }
    return true;
}

/// A solid of the lost-tool check, with its box and its classifier, each made when first needed and
/// then kept for every pair it is in. Per pair, a pattern of T separate copies made T x (B + T - 1)
/// classifiers, whose explorer setup was a quarter of the feature (ops#1146 item 0; the same for
/// the boxes, perf profile 4, ops#640: a fuse of 200 separate solids made 40,000 of them)
struct Boxed
{
    TopoDS_Shape shape;
    Bnd_Box box;
    bool made = false;
    std::unique_ptr<BRepClass3d_SolidClassifier> classifier;

    explicit Boxed(const TopoDS_Shape& s)
        : shape(s)
    {}
    const Bnd_Box& bounds()
    {
        if (!made) {
            BRepBndLib::Add(shape, box);
            made = true;
        }
        return box;
    }
    BRepClass3d_SolidClassifier& classify()
    {
        if (!classifier) {
            classifier = std::make_unique<BRepClass3d_SolidClassifier>(shape);
        }
        return *classifier;
    }
};

/// Whether \a tool, which left no trace, overlaps the material of \a solid, by two independent
/// witnesses: a vertex of the tool classifies IN the solid, and the screened volume of their
/// common part is more than a millionth of the tool's (OCCT's Common is right where the solid
/// builder fails, ops#472). The first vertex not ON the solid's boundary decides, as such a tool
/// lies wholly in the material or wholly outside it (a vertex may touch the boundary), and each
/// classification costs about 0.1 s on a 1000-span face
bool overlaps(Boxed& solidBoxed, Boxed& toolBoxed, double fuzzy)
{
    if (solidBoxed.bounds().IsOut(toolBoxed.bounds())) {
        return false;
    }
    const TopoDS_Shape& solid = solidBoxed.shape;
    const TopoDS_Shape& tool = toolBoxed.shape;
    TopTools_IndexedMapOfShape vertices;
    TopExp::MapShapes(tool, TopAbs_VERTEX, vertices);
    BRepClass3d_SolidClassifier& classifier = solidBoxed.classify();
    TopAbs_State state = TopAbs_ON;
    bool faulty = false;
    for (int i = 1; i <= vertices.Extent() && state == TopAbs_ON; ++i) {
        classifier.Perform(BRep_Tool::Pnt(TopoDS::Vertex(vertices(i))), Precision::Confusion());
        state = classifier.State();  // OUT on a faulty pass too
        faulty = classifier.Rejected();
    }
    if (faulty) {
        // A pass that found no ray moved the explorer's ray parameter and rebuilt its face
        // intersectors: drop the classifier, so the next pair starts from a fresh one, as each
        // pair did before it was kept (reviews pri1146-r1 T1, r1fix F1). A wrap of that search
        // that still finds a ray moves them too and can't be seen from outside (r1fix T2); it
        // needs every face to give no ray point, and a vertex's next tool or vertex then aims
        // other rays at the same faces, as the next vertex of one tool always did
        solidBoxed.classifier.reset();
    }
    if (state != TopAbs_IN) {
        return false;
    }
    BRepAlgoAPI_Common common;
    TopTools_ListOfShape arguments, tools;
    arguments.Append(solid);
    tools.Append(tool);
    common.SetArguments(arguments);
    common.SetTools(tools);
    common.SetFuzzyValue(fuzzy);
    common.Build();
    if (!common.IsDone()) {
        return false;
    }
    return Part::MassProperties::volume(common.Shape())
        > 1e-6 * std::abs(Part::MassProperties::volume(tool));
}
}  // namespace

void FCBRepAlgoAPIHelper::checkLostTools(BRepAlgoAPI_BooleanOperation* op)
{
    const bool cut = op->Operation() == BOPAlgo_CUT;
    if ((!cut && op->Operation() != BOPAlgo_FUSE) || !op->IsDone() || !op->HasHistory()) {
        return;
    }
    // FCBRepAlgoAPI_BooleanOperation::Build cuts a lone compound argument one leaf at a time, and
    // fuses the leaves of a lone compound tool before the cut: the history then covers only the
    // last build, so those cuts aren't checked yet (ops#472). A compound of one leaf, which every
    // boolean and PartDesign feature returns, takes one build and is checked
    if (cut && op->Arguments().Size() == 1
        && (leafCount(op->Arguments().First()) > 1
            || (op->Tools().Size() == 1 && leafCount(op->Tools().First()) > 1))) {
        return;
    }
    const std::vector<TopoDS_Shape> bases = solidsOf(op->Arguments());
    const std::vector<TopoDS_Shape> tools = solidsOf(op->Tools());
    if (bases.empty() || tools.empty()) {
        return;
    }
    std::vector<TopoDS_Shape> results;
    for (TopExp_Explorer xp(op->Shape(), TopAbs_SOLID); xp.More(); xp.Next()) {
        results.push_back(xp.Current());
    }
    // A fuse that kept a tool whole has more solids than its base, else it merged nothing
    if (!cut && results.size() <= bases.size()) {
        return;
    }
    // Each solid's box and classifier, made when first needed (Boxed)
    auto boxed = [](const std::vector<TopoDS_Shape>& shapes) {
        std::vector<Boxed> out;
        out.reserve(shapes.size());
        for (const auto& shape : shapes) {
            out.emplace_back(shape);
        }
        return out;
    };
    std::vector<Boxed> boxedTools = boxed(tools);
    std::vector<Boxed> boxedOthers = boxed(cut ? results : bases);
    for (auto& tool : boxedTools) {
        if (!leftNoTrace(op, tool.shape, cut)) {
            continue;
        }
        // A cut that removed nothing lost the tool if the result still has material where the
        // tool is (a tool outside the base, or inside another tool, has none). A fuse that merged
        // nothing lost it if the tool lies in the material of the base or of another tool
        std::vector<Boxed*> others;
        for (auto& other : boxedOthers) {
            others.push_back(&other);
        }
        if (!cut) {
            for (auto& other : boxedTools) {
                if (!other.shape.IsSame(tool.shape)) {
                    others.push_back(&other);
                }
            }
        }
        for (Boxed* other : others) {
            if (overlaps(*other, tool, op->FuzzyValue())) {
                throw Base::CADKernelError(
                    cut ? "Cut failed: a tool solid lies inside the base, but the result lost its "
                          "cavity (OCCT solid builder fault, ops#472)"
                        : "Fuse failed: a tool solid lies inside the base, but the result kept it "
                          "as a separate overlapping solid (OCCT solid builder fault, ops#472)"
                );
            }
        }
    }
}

void FCBRepAlgoAPI_BooleanOperation::Build()
{
    Message_ProgressRange progressRange;
    Build(progressRange);
}

namespace
{
/// Sets a flag back when it leaves its scope, an exception included
struct FlagBack
{
    explicit FlagBack(Standard_Boolean& flag)
        : flag(flag)
    {}
    ~FlagBack()
    {
        flag = Standard_True;
    }
    FlagBack(const FlagBack&) = delete;
    FlagBack& operator=(const FlagBack&) = delete;
    Standard_Boolean& flag;
};

/// ops#1082: whether two of the operation's shapes (an argument or a tool each, two tools
/// included) have cylindrical faces whose axes are in the wrapper's band and whose boxes meet: the
/// pairs CrossingFiller intersects again. A filter only: the filler decides per face pair
bool hasWrapPair(
    const TopTools_ListOfShape& arguments,
    const TopTools_ListOfShape& tools,
    double gap
)
{
    struct Cylinder
    {
        int owner;
        TopoDS_Face face;
        Handle(Geom_CylindricalSurface) cylinder;
        Bnd_Box box;
    };
    std::vector<Cylinder> cylinders;
    int owner = 0;
    for (const TopTools_ListOfShape* list : {&arguments, &tools}) {
        for (TopTools_ListOfShape::Iterator it(*list); it.More(); it.Next(), ++owner) {
            for (TopExp_Explorer xp(it.Value(), TopAbs_FACE); xp.More(); xp.Next()) {
                const TopoDS_Face& face = TopoDS::Face(xp.Current());
                const Handle(Geom_CylindricalSurface) cylinder =
                    cylinderOf(BRep_Tool::Surface(face));
                if (cylinder.IsNull()) {
                    continue;
                }
                Bnd_Box box;
                // Not the triangulation: the same gate with or without a tessellation
                BRepBndLib::Add(face, box, false);
                box.Enlarge(gap + BRep_Tool::Tolerance(face));
                cylinders.push_back({owner, face, cylinder, box});
            }
        }
    }
    for (std::size_t i = 0; i < cylinders.size(); ++i) {
        for (std::size_t j = i + 1; j < cylinders.size(); ++j) {
            if (cylinders[i].owner != cylinders[j].owner
                && !cylinders[i].box.IsOut(cylinders[j].box)
                && isWrapPair(cylinders[i].cylinder, cylinders[j].cylinder)) {
                return true;
            }
        }
    }
    return false;
}
}  // namespace

/** FreeCAD-CH ops#901: this operation built with a CrossingFiller in place of OCCT's own
 * intersection. The filler takes the options OCCT's IntersectShapes gives its own; the base Build
 * then skips the intersection (myIsIntersectionNeeded false) and builds from it. Owned by the
 * operation afterwards: with the flag set back (also when the base Build throws), the next Build's
 * Clear() or the destructor deletes it, as it deletes OCCT's own. A filler that fails falls back to
 * OCCT's path. A lambda in a member, not a member of its own: a change to the header rebuilds
 * Part's precompiled header */
void FCBRepAlgoAPI_BooleanOperation::Build(const Message_ProgressRange& progressRange)
{
    Part::SignalException sig;
    // ops#901, see above
    auto buildRecoveringCrossings = [this](const Message_ProgressRange& range, bool recover) {
        Clear();
        TopTools_ListOfShape all = myArguments;
        for (TopTools_ListOfShape::Iterator it(myTools); it.More(); it.Next()) {
            all.Append(it.Value());
        }
        Message_ProgressScope scope(range, nullptr, 10);
        auto* filler = new CrossingFiller(myAllocator);
        filler->SetArguments(all);
        filler->SetRunParallel(myRunParallel);
        filler->SetFuzzyValue(myFuzzyValue);
        filler->SetNonDestructive(myNonDestructive);
        filler->SetGlue(myGlue);
        filler->SetUseOBB(myUseOBB);
        filler->recoverCrossings = recover;
        try {
            filler->Perform(scope.Next(7));
        }
        catch (...) {
            delete filler;
            throw;
        }
        if (filler->wrapRefused > 0) {
            // ops#1082: neither the wrapper's curves nor OCCT's passed the check on these pairs.
            // No result: a wrong one would be silent (P2). Not OCCT's own path either, which
            // would return the very curves refused
            const std::string message = "Boolean refused: cylinder pairs at a small angle (faces "
                + filler->refusedPairs
                + ") could not be intersected reliably, by the wrapper or by OCCT (ops#1082)";
            WrapPairsTotal += filler->wrapped;
            WrapFailedTotal += filler->wrapped;
            delete filler;
            myDSFiller = nullptr;
            Base::Console().error("%s\n", message.c_str());
            throw Standard_Failure(message.c_str());
        }
        if (filler->HasErrors()) {
            if (filler->wrapped > 0 || hasWrapPair(myArguments, myTools, myFuzzyValue)) {
                // ops#1082: OCCT's own path for pairs it may get wrong: said, not silent
                Base::Console().warning(
                    "Boolean: the intersection with cylinder pairs at a small angle failed; OCCT's "
                    "own result may be wrong there (ops#1082)\n"
                );
            }
            WrapPairsTotal += filler->wrapped;
            WrapFailedTotal += filler->wrapped;
            delete filler;
            myDSFiller = nullptr;
            myIsIntersectionNeeded = Standard_True;
            BRepAlgoAPI_BooleanOperation::Build(scope.Next(3));
            return;
        }
        if (filler->retried > 0) {
            Base::Console().log(
                "Boolean: %d face pairs intersected again, %d with crossings, %d curves (ops#901)\n",
                filler->retried,
                filler->recovered,
                filler->curves
            );
        }
        WrapPairsTotal += filler->wrapped;
        WrapFailedTotal += filler->wrapFailed;
        if (filler->wrapFailed > 0) {
            // A pair in the band left with OCCT's analytic curves, which may be wrong (not seen in
            // the designed sweeps): said, not silent
            Base::Console().warning(
                "Boolean: %d of %d cylinder pairs at a small angle could not be intersected "
                "again; the result may be wrong there (ops#1082)\n",
                filler->wrapFailed,
                filler->wrapped
            );
        }
        else if (filler->wrapped > 0) {
            Base::Console().log(
                "Boolean: %d cylinder pairs at a small angle intersected again (ops#1082)\n",
                filler->wrapped
            );
        }
        myDSFiller = filler;
        myIsIntersectionNeeded = Standard_False;
        {
            FlagBack back(myIsIntersectionNeeded);
            BRepAlgoAPI_BooleanOperation::Build(scope.Next(3));
        }
        GetReport()->Merge(filler->GetReport());
    };
    if (progressRange.UserBreak()) {
        throw Standard_ConstructionError("User aborted");
    }
    if (myOperation == BOPAlgo_CUT && myArguments.Size() == 1 && myTools.Size() == 1
        && myTools.First().ShapeType() == TopAbs_COMPOUND) {
        // cut argument and compound tool
        TopTools_ListOfShape myOriginalArguments = myArguments;
        TopTools_ListOfShape myOriginalTools = myTools;
        RecursiveCutFusedTools(myOriginalArguments, myOriginalTools.First(), progressRange);
        myArguments = myOriginalArguments;
        myTools = myOriginalTools;
    }
    else if (
        myOperation == BOPAlgo_CUT && myArguments.Size() == 1
        && myArguments.First().ShapeType() == TopAbs_COMPOUND
    ) {
        // cut compound argument
        TopTools_ListOfShape myOriginalArguments = myArguments;
        RecursiveCutCompound(myOriginalArguments.First(), progressRange);
        myArguments = myOriginalArguments;
    }
    else {
        // The pieces of the two paths above come here one by one
        FCBRepAlgoAPIHelper::refuseFacesWithoutWidth(myArguments);
        FCBRepAlgoAPIHelper::refuseFacesWithoutWidth(myTools);
        // FreeCAD-CH ops#901: OCCT skips the face/face step under glue on purpose, and a section
        // isn't this class's. ops#1082: the filler also takes every operation with a pair of
        // cylinders at a small angle, the recovery of ops#901 or not
        const bool recover = Part::FuzzyHelper::getCrossingRecovery();
        if (myOperation != BOPAlgo_SECTION && myGlue == BOPAlgo_GlueOff
            && (recover || hasWrapPair(myArguments, myTools, myFuzzyValue))) {
            buildRecoveringCrossings(progressRange, recover);
        }
        else
#if OCC_VERSION_HEX >= 0x070600
        {
            BRepAlgoAPI_BooleanOperation::Build(progressRange);
        }
#else
        BRepAlgoAPI_BooleanOperation::Build();
#endif
    }
    if (progressRange.UserBreak()) {
        throw Standard_ConstructionError("User aborted");
    }
}

void FCBRepAlgoAPI_BooleanOperation::RecursiveAddTools(const TopoDS_Shape& theTool)
{
    TopoDS_Iterator it(theTool);
    for (; it.More(); it.Next()) {
        if (it.Value().ShapeType() == TopAbs_COMPOUND) {
            RecursiveAddTools(it.Value());
        }
        else {
            myTools.Append(it.Value());
        }
    }
}

void FCBRepAlgoAPI_BooleanOperation::RecursiveCutFusedTools(
    const TopTools_ListOfShape& theOriginalArguments,
    const TopoDS_Shape& theTool,
    const Message_ProgressRange& progressRange
)
{
    // The fuse and the cut each get a part of the caller's range, so that a cancel (the kernel
    // budget's time limit, Esc) stops them too (ops#773): a Build() without one never reads it
    Message_ProgressScope scope(progressRange, "Cut by fused tools", 2);
    // get a list of shapes in the tool compound
    myTools.Clear();
    RecursiveAddTools(theTool);

    // if tool consists of two or more shapes, fuse them together
    if (myTools.Size() >= 2) {
        myArguments.Clear();
        myArguments.Append(myTools.First());
        myTools.RemoveFirst();
        myOperation = BOPAlgo_FUSE;
        Build(scope.Next());

        // restore original state
        myOperation = BOPAlgo_CUT;
        myArguments = theOriginalArguments;

        if (!IsDone()) {
            myShape = {};
            return;
        }

        // use fused shape as new tool
        // if the original tools didn't all touch, the fused shape will be a compound
        // which we convert into a list of shapes so we don't attempt to fuse them again
        myTools.Clear();
        RecursiveAddTools(myShape);
    }

    // do the cut
    Build(scope.Next());
}

void FCBRepAlgoAPI_BooleanOperation::RecursiveCutCompound(
    const TopoDS_Shape& theArgument,
    const Message_ProgressRange& progressRange
)
{
    BRep_Builder builder;
    TopoDS_Compound comp;
    builder.MakeCompound(comp);

    // Each piece's cut gets a part of the caller's range, as in RecursiveCutFusedTools (ops#773)
    int pieces = 0;
    for (TopoDS_Iterator count(theArgument); count.More(); count.Next()) {
        ++pieces;
    }
    Message_ProgressScope scope(progressRange, "Cut of a compound", std::max(pieces, 1));
    // iterate through shapes in argument compound and cut each one with the tool
    TopoDS_Iterator it(theArgument);
    for (; it.More(); it.Next()) {
        myArguments.Clear();
        myArguments.Append(it.Value());
        Build(scope.Next());

        if (!IsDone()) {
            myShape = {};
            return;
        }

        builder.Add(comp, myShape);
    }

    // result is a compound of individual cuts
    myShape = comp;
}

namespace Part
{
/// ops#1082, tests only: the totals above, for Part.__cylinderWrapCounts__
void cylinderWrapCounts(int& wrapped, int& failed)
{
    wrapped = WrapPairsTotal.load();
    failed = WrapFailedTotal.load();
}
}  // namespace Part
