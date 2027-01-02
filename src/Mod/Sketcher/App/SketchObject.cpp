// SPDX-License-Identifier: LGPL-2.1-or-later

/****************************************************************************
 *                                                                          *
 *   Copyright (c) 2008 Jürgen Riegel <juergen.riegel@web.de>               *
 *                                                                          *
 *   This file is part of FreeCAD.                                          *
 *                                                                          *
 *   FreeCAD is free software: you can redistribute it and/or modify it     *
 *   under the terms of the GNU Lesser General Public License as            *
 *   published by the Free Software Foundation, either version 2.1 of the   *
 *   License, or (at your option) any later version.                        *
 *                                                                          *
 *   FreeCAD is distributed in the hope that it will be useful, but         *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of             *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU       *
 *   Lesser General Public License for more details.                        *
 *                                                                          *
 *   You should have received a copy of the GNU Lesser General Public       *
 *   License along with FreeCAD. If not, see                                *
 *   <https://www.gnu.org/licenses/>.                                       *
 *                                                                          *
 ***************************************************************************/

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstring>
#include <iterator>
#include <limits>
#include <map>
#include <numbers>
#include <numeric>
#include <optional>
#include <set>
#include <string_view>

#include <BRep_Tool.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_Copy.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <Bnd_Box.hxx>
#include <GCPnts_AbscissaPoint.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Shape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>

#include <boost/algorithm/string/predicate.hpp>
#include <boost/geometry/geometries/register/point.hpp>
#include <boost/iostreams/device/array.hpp>
#include <boost/iostreams/stream.hpp>
#include <boost/geometry.hpp>

#include <App/Application.h>
#include <App/Document.h>
#include <App/ElementNamingUtils.h>
#include <App/Expression.h>
#include <App/FeaturePythonPyImp.h>
#include <App/ForkRelease.h>
#include <App/IndexedName.h>
#include <App/MappedName.h>
#include <Mod/Part/App/TopoShapeOpCode.h>
#include <App/ObjectIdentifier.h>
#include <App/ReferenceReport.h>
#include <Base/Console.h>
#include <Base/ProgramVersion.h>
#include <Base/Reader.h>
#include <Base/TimeInfo.h>
#include <Base/Tools.h>
#include <Base/Vector3D.h>
#include <Base/Profiler.h>
#include <Mod/Part/App/KernelBudget.h>
#include <Mod/Part/App/NamingHash.h>
#include <Mod/Part/App/PartPyCXX.h>
#include <Mod/Part/App/GeometryMigrationExtension.h>
#include <Mod/Part/App/TopoShapeOpCode.h>
#include <Mod/Part/App/WireJoiner.h>
#include <Mod/Part/App/FaceMakerBuildFace.h>

#include <memory>
#include <unordered_map>

#include "GeoEnum.h"
#include "SketchObject.h"
#include "SketchImprint.h"
#include "Constraint.h"
#include "SketchObjectPy.h"
#include "ExternalGeometryFacade.h"


#undef DEBUG
// #define DEBUG

// clang-format off
using namespace Sketcher;
using namespace Base;
namespace sp = std::placeholders;
namespace bio = boost::iostreams;

FC_LOG_LEVEL_INIT("Sketch", true, true)

namespace bg = boost::geometry;
namespace bgi = boost::geometry::index;

// NOLINTNEXTLINE
BOOST_GEOMETRY_REGISTER_POINT_3D(Base::Vector3d, double, bg::cs::cartesian, x, y, z)

namespace Sketcher
{
// in SketchObjectExternal.cpp (PR 277 round 8)
std::set<std::string> waitingTypeRefs(const std::vector<Part::Geometry*>& geos);
}

class SketchObject::GeoHistory
{
private:
    static constexpr int bgiMaxElements = 16;

    using Parameters = bgi::linear<bgiMaxElements>;
    using IdSet = std::set<long>;
    using IdSets = std::pair<IdSet, IdSet>;
    using AdjList = std::list<IdSet>;

    // associate a geo with connected ones on both points
    using AdjMap = std::map<long, IdSets>;

    // maps start/end points to all existing geo to query and update adjacencies
    using Value = std::pair<Base::Vector3d, AdjList::iterator>;

    AdjList adjlist;
    AdjMap adjmap;
    bgi::rtree<Value,Parameters> rtree;

public:
    AdjList::iterator find(const Base::Vector3d &pt,bool strict=true){
        std::vector<Value> ret;
        rtree.query(bgi::nearest(pt, 1), std::back_inserter(ret));
        if (!ret.empty()) {
            // NOTE: we are using square distance here, the 1e-6 threshold is
            // very forgiving. We should have used Precision::SquareConfisuion(),
            // which is 1e-14. However, there is a problem with current
            // commandGeoCreate. They create new geometry with initial point of
            // the exact mouse position, instead of the preselected point
            // position, and rely on auto constraint to snap in the new
            // geometry. So, we cannot use a very strict threshold here.
            double tol = strict?Precision::SquareConfusion()*10:1e-6;
            double d = Base::DistanceP2(ret[0].first,pt);
            if(d<tol) {
                return ret[0].second;
            }
        }
        return adjlist.end();
    }

    void clear() {
        rtree.clear();
        adjlist.clear();
    }

    void update(const Base::Vector3d &pt, long id) {
        FC_TRACE("update " << id << ", " << FC_xyz(pt));
        auto it = find(pt);
        if(it==adjlist.end()) {
            adjlist.emplace_back();
            it = adjlist.end();
            --it;
            rtree.insert(std::make_pair(pt,it));
        }
        it->insert(id);
    }

    void finishUpdate(const std::map<long,int> &geomap) {
        IdSet oldset;
        for(auto &idset : adjlist) {
            oldset.clear();
            for(long _id : idset) {
                long id = abs(_id);
                auto& v = adjmap[id];
                auto& adj = _id > 0 ? v.first : v.second;
                for (auto it = adj.begin(); it != adj.end(); /* don't advance here */) {
                    long other = *it;
                    auto removeId = it++;  // grab ID we might erase, and advance
                    if (geomap.find(other) == geomap.end()) {
                        // remember those deleted IDs to swap in below
                        oldset.insert(other);
                    }
                    else if (idset.find(other) == idset.end()) {
                        // delete any existing IDs that are no longer in the adj list
                        adj.erase(removeId);
                    }
                }
                // now merge the current ones
                for(long _id2 : idset) {
                    long id2 = abs(_id2);
                    if(id!=id2) {
                        adj.insert(id2);
                    }
                }
            }
            // now reset the adjacency list with only those deleted id's,
            // because the whole purpose of this history is to try to reuse
            // deleted id.
            idset.swap(oldset);
        }
    }

    AdjList::iterator end() {
        return adjlist.end();
    }

    size_t size() {
        return rtree.size();
    }
};

PROPERTY_SOURCE(Sketcher::SketchObject, Part::Part2DObject)

SketchObject::SketchObject() : geoLastId(0)
{
    ADD_PROPERTY_TYPE(
        Geometry, (nullptr), "Sketch", (App::PropertyType)(App::Prop_None), "Sketch geometry");
    ADD_PROPERTY_TYPE(Constraints,
                      (nullptr),
                      "Sketch",
                      (App::PropertyType)(App::Prop_None),
                      "Sketch constraints");
    ADD_PROPERTY_TYPE(ExternalGeometry,
                      (nullptr, nullptr),
                      "Sketch",
                      (App::PropertyType)(App::Prop_None | App::Prop_ReadOnly),
                      "Sketch external geometry");
    // A missing external reference keeps its frozen geometry (ops#72), and the sketch computes
    // on it with a warning, every reference missing too, as Onshape's Use does (ops#656 D4 row 2;
    // in a reference solver document the recompute check words it, ops#127).
    ExternalGeometry.setPartialAllowed(true);
    App::ReferenceReport::setKeepsFrozenCopies(&ExternalGeometry, true);
    ADD_PROPERTY_TYPE(ExternalTypes,
                      ({}),
                      "Sketch",
                      (App::PropertyType)(App::Prop_None | App::Prop_Hidden),
                      "Sketch external geometry type: 0 = projection, 1 = intersection, 2 = both.");
    ADD_PROPERTY_TYPE(ExternalFrames,
                      (),
                      "Sketch",
                      (App::PropertyType)(App::Prop_Output | App::Prop_ReadOnly | App::Prop_Hidden),
                      "The frames of the external geometry's sources, where any is in another "
                      "container (FreeCAD-CH ops#331)");
    ADD_PROPERTY_TYPE(ExternalLineage,
                      (),
                      "Sketch",
                      (App::PropertyType)(App::Prop_Output | App::Prop_ReadOnly | App::Prop_Hidden),
                      "What the last rebuild read for each external link whose sides its frame "
                      "may decide (FreeCAD-CH ops#1455)");
    ADD_PROPERTY_TYPE(FullyConstrained,
                      (false),
                      "Sketch",
                      (App::PropertyType)(App::Prop_Output | App::Prop_ReadOnly | App::Prop_Hidden),
                      "Sketch is fully constrained");
    ADD_PROPERTY_TYPE(Exports,
                      (nullptr),
                      "Sketch",
                      (App::PropertyType)(App::Prop_Hidden),"Sketch export geometry");
    ADD_PROPERTY_TYPE(ExternalGeo,
                      (nullptr),
                      "Sketch",
                      (App::PropertyType)(App::Prop_Hidden),"Sketch external geometry");
    ADD_PROPERTY_TYPE(ArcFitTolerance,
                      (0.0),
                      "Sketch",
                      (App::PropertyType)(App::Prop_None),
                      "Tolerance for fitting arcs of projected external geometry");
    ADD_PROPERTY(InternalShape,
                 (makeTopoShape()));
    ADD_PROPERTY_TYPE(MakeInternals,
                      (false),
                      "Internal Geometry",
                      App::Prop_None,
                      "Enables selection of closed profiles within a sketch as input for operations");
    ADD_PROPERTY_TYPE(DisableImprinting,
                      (false),
                      "Internal Geometry",
                      App::Prop_None,
                      "The edges of the face the sketch lies on don't split its regions (Onshape's "
                      "Disable imprinting)");
    ADD_PROPERTY_TYPE(_InternalFaceVersion,
                      (0),
                      "Base",
                      (App::PropertyType)(App::Prop_Hidden | App::Prop_ReadOnly),
                      "");
    ADD_PROPERTY_TYPE(_GeoLastId,
                      (0),
                      "Base",
                      (App::PropertyType)(App::Prop_Hidden | App::Prop_ReadOnly
                                          | App::Prop_Output | App::Prop_NoRecompute),
                      "The highest geometry ID given so far");

    Geometry.setOrderRelevant(true);

    allowOtherBody = true;
    allowUnaligned = true;

    initExternalGeo();

    rebuildVertexIndex();

    lastDoF = 0;
    lastHasConflict = false;
    lastHasRedundancies = false;
    lastHasPartialRedundancies = false;
    lastHasMalformedConstraints = false;
    lastSolverStatus = 0;
    lastSolveTime = 0;

    solverNeedsUpdate = false;

    noRecomputes = false;

    //NOLINTBEGIN
    ExpressionEngine.setValidator(
        std::bind(&Sketcher::SketchObject::validateExpression, this, sp::_1, sp::_2));

    constraintsRemovedConn = Constraints.signalConstraintsRemoved.connect(
        std::bind(&Sketcher::SketchObject::constraintsRemoved, this, sp::_1));
    constraintsRenamedConn = Constraints.signalConstraintsRenamed.connect(
        std::bind(&Sketcher::SketchObject::constraintsRenamed, this, sp::_1));
    //NOLINTEND

    analyser = new SketchAnalysis(this);

    internaltransaction = false;
    managedoperation = false;

    registerElementCache(internalPrefix(), &InternalShape);
}

SketchObject::~SketchObject() {
    App::ReferenceReport::setKeepsFrozenCopies(&ExternalGeometry, false);
    delete analyser;
}

void SketchObject::setupObject()
{
    ParameterGrp::handle hGrpp = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher");
    ArcFitTolerance.setValue(hGrpp->GetFloat("ArcFitTolerance", Precision::Confusion()*10.0));
    MakeInternals.setValue(hGrpp->GetBool("MakeInternals", true));
    // New sketches build internal faces with FaceMakerBuildFace, and take the model edges lying
    // in their plane into their regions (Onshape's imprint, FreeCAD-CH feat/profile-regions).
    _InternalFaceVersion.setValue(ImprintInternalFaceVersion);
    inherited::setupObject();
}

short SketchObject::mustExecute() const
{
    if (Geometry.isTouched())
        return 1;
    if (Constraints.isTouched())
        return 1;
    if (ExternalGeometry.isTouched())
        return 1;
    if (ExternalGeo.isTouched())
        return 1;
    // Moving a source's container, or moving the source or this sketch into another one, touches
    // neither this sketch nor its links: run when a link's frame has changed since (ops#331, as
    // ops#318's attachments). A moved container is itself touched, so the next recompute asks
    if (externalFramesChanged())
        return 1;
    return Part2DObject::mustExecute();
}

// FreeCAD-CH (ops#1509, the carried start; notes/sketcher-carried-start-1455.md): when every reference
// a sketch is held to moved by one rigid motion, the solve starts from the sketch as drawn with only
// the tied points moved, and can land on a mirrored solution that no constraint tells apart (an arc of
// given radius from a point to a line it is tangent to has two centres), or on none. The sketch as
// drawn, carried by that motion, is the solution Onshape keeps. These helpers find the motion and
// test the carried sketch; execute() takes it only where the plain solve ended elsewhere.
namespace
{
using GeometryCopies = std::vector<std::unique_ptr<Part::Geometry>>;

GeometryCopies copiesOf(const std::vector<Part::Geometry*>& geometry)
{
    GeometryCopies copies;
    copies.reserve(geometry.size());
    for (const Part::Geometry* geo : geometry) {
        copies.emplace_back(geo->clone());
    }
    return copies;
}

/// the points that say where a curve lies: its ends and its centre
std::vector<Base::Vector3d> placeOf(const Part::Geometry* geo)
{
    if (const auto* point = freecad_cast<const Part::GeomPoint*>(geo)) {
        return {point->getPoint()};
    }
    if (const auto* arc = freecad_cast<const Part::GeomArcOfConic*>(geo)) {
        return {arc->getStartPoint(/*emulateCCW=*/true),
                arc->getEndPoint(/*emulateCCW=*/true),
                arc->getCenter()};
    }
    if (const auto* conic = freecad_cast<const Part::GeomConic*>(geo)) {
        return {conic->getCenter()};
    }
    if (const auto* curve = freecad_cast<const Part::GeomBoundedCurve*>(geo)) {
        return {curve->getStartPoint(), curve->getEndPoint()};
    }
    return {};
}

bool samePlaces(const std::vector<Part::Geometry*>& now, const GeometryCopies& image, double tolerance)
{
    if (now.size() != image.size()) {
        return false;
    }
    for (std::size_t i = 0; i < now.size(); ++i) {
        const std::vector<Base::Vector3d> a = placeOf(now[i]);
        const std::vector<Base::Vector3d> b = placeOf(image[i].get());
        if (a.size() != b.size()) {
            return false;
        }
        for (std::size_t k = 0; k < a.size(); ++k) {
            if (!((a[k] - b[k]).Length() < tolerance)) {
                return false;
            }
        }
        const auto* circle = freecad_cast<const Part::GeomCircle*>(now[i]);
        const auto* other = freecad_cast<const Part::GeomCircle*>(image[i].get());
        if (circle && other && !(std::abs(circle->getRadius() - other->getRadius()) < tolerance)) {
            return false;
        }
    }
    return true;
}

/// The turn and shift in the plane that takes the first of each pair to the second, read from two
/// points far apart (points all in one place give a shift only); nothing when it misses any point by
/// \a bar, as for a mirror image
std::optional<Base::Placement> rigidMotion(
    const std::vector<std::pair<Base::Vector3d, Base::Vector3d>>& points, double bar)
{
    if (points.empty()) {
        return std::nullopt;
    }
    auto farthestFrom = [&](const Base::Vector3d& at) {
        return *std::max_element(points.begin(), points.end(), [&](const auto& a, const auto& b) {
            return (a.first - at).Sqr() < (b.first - at).Sqr();
        });
    };
    const auto one = farthestFrom(points.front().first);
    const auto two = farthestFrom(one.first);
    const Base::Vector3d from = two.first - one.first;
    const Base::Vector3d to = two.second - one.second;
    double angle = from.Length() < bar
        ? 0.0
        : std::atan2(from.x * to.y - from.y * to.x, from.x * to.x + from.y * to.y);
    if (std::abs(angle) * from.Length() < 0.1 * bar) {
        angle = 0.0;
    }
    const Base::Rotation rotation(Base::Vector3d(0, 0, 1), angle);
    const Base::Placement motion(one.second - rotation.multVec(one.first), rotation);
    if (!std::all_of(points.begin(), points.end(), [&](const auto& p) {
            Base::Vector3d carried;
            motion.multVec(p.first, carried);
            return (carried - p.second).Length() < bar;
        })) {
        return std::nullopt;
    }
    return motion;
}

/// Whether a turn read from the points may be none: they lie on one line, so turning them over fits a
/// turn too, or look the same when turned about their middle by part of a full turn, so that it may
/// only be their names exchanged
bool isAmbiguous(const std::vector<std::pair<Base::Vector3d, Base::Vector3d>>& pairs)
{
    constexpr double bar = 1e-6;
    std::vector<Base::Vector3d> points;
    auto isThere = [&](const Base::Vector3d& at) {
        return std::any_of(points.begin(), points.end(), [&](const Base::Vector3d& p) {
            return (p - at).Length() < bar;
        });
    };
    Base::Vector3d sum;
    for (const auto& p : pairs) {
        if (!isThere(p.first)) {
            points.push_back(p.first);
            sum += p.first;
        }
    }
    const Base::Vector3d middle = sum / static_cast<double>(points.size());
    const Base::Vector3d end =
        *std::max_element(points.begin(), points.end(), [&](const auto& a, const auto& b) {
            return (a - middle).Sqr() < (b - middle).Sqr();
        });
    const Base::Vector3d along = end - middle;
    if (std::all_of(points.begin(), points.end(), [&](const Base::Vector3d& p) {
            const Base::Vector3d at = p - middle;
            return std::abs(along.x * at.y - along.y * at.x) <= bar * along.Length();
        })) {
        return true;
    }
    // (a symmetry of any order holds one of a prime order: these reach every one below seven)
    for (int parts : {2, 3, 5}) {
        const Base::Rotation turn(Base::Vector3d(0, 0, 1), 2 * std::numbers::pi / parts);
        if (std::all_of(points.begin(), points.end(), [&](const Base::Vector3d& p) {
                return isThere(middle + turn.multVec(p - middle));
            })) {
            return true;
        }
    }
    return false;
}

/// the turn of a rigidMotion(), in radians, -pi to pi
double turnOf(const Base::Placement& motion)
{
    const Base::Vector3d x = motion.getRotation().multVec(Base::Vector3d(1, 0, 0));
    return std::atan2(x.y, x.x);
}

/// Whether \a now is the drawn sketch itself, turned and shifted as a whole and not mirrored
bool isRigidCopy(const std::vector<Part::Geometry*>& now, const GeometryCopies& drawn)
{
    std::vector<std::pair<Base::Vector3d, Base::Vector3d>> points;
    for (std::size_t i = 0; i < now.size() && i < drawn.size(); ++i) {
        const std::vector<Base::Vector3d> from = placeOf(drawn[i].get());
        const std::vector<Base::Vector3d> to = placeOf(now[i]);
        if (from.size() != to.size()) {
            return false;
        }
        for (std::size_t k = 0; k < from.size(); ++k) {
            points.emplace_back(from[k], to[k]);
        }
    }
    return now.size() == drawn.size() && rigidMotion(points, 1e-5).has_value();
}

/// The one rigid motion in the sketch's plane that took every reference the driving constraints use
/// from \a before (the external geometry before its rebuild) to where it is now; nothing when they
/// did not move, moved apart or changed size, and where the carried sketch is not the one to take.
/// \a sourceMoves: how each link's source moved, for those that kept their shape. \a toCarry: only where
/// Onshape carries the sketch; false asks for the motion alone. \a earlierMoves: the same from one step
/// earlier, for a source whose last place is not the one the old points came from (after an undo)
std::optional<Base::Placement> motionOfReferences(
    const SketchObject& sketch, const GeometryCopies& before,
    const std::map<std::string, Base::Placement>& sourceMoves, bool toCarry = true,
    const std::map<std::string, Base::Placement>& earlierMoves = {})
{
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    std::set<int> used;
    bool origin = false;
    bool ownDirection = false;
    for (const Constraint* c : constraints) {
        if (!c->isActive) {
            continue;
        }
        // a blocked curve, and what a Group or a Text holds, stay in the sketch's own frame
        if (c->Type == Block || c->Type == Group || c->Type == Text) {
            return std::nullopt;
        }
        if (!c->isDriving) {
            continue;
        }
        // at a distance straight from a reference's point or the origin a figure is not carried:
        // Onshape takes the place nearest the drawing (ops#1512 xl1-6, cc1-2, xl2-6). A distance
        // from the sketch's own line on a reference is (ops#1509 rows A, B)
        if (c->Type == Sketcher::Distance && c->FirstPos != PointPos::none
            && c->SecondPos != PointPos::none && (c->First < 0 || c->Second < 0)) {
            return std::nullopt;
        }
        ownDirection = ownDirection || c->Type == Horizontal || c->Type == Vertical
            || c->Type == DistanceX || c->Type == DistanceY;
        for (int i = 0; c->hasElement(i); ++i) {
            const int geoId = c->getGeoId(i);
            if (geoId == GeoEnum::GeoUndef || geoId >= 0) {
                continue;
            }
            if (geoId <= GeoEnum::RefExt) {
                used.insert(geoId);
            }
            else if (geoId == GeoEnum::RtPnt && c->getPosId(i) == PointPos::start) {
                origin = true;
            }
            else {
                return std::nullopt;  // on one of the sketch's own axes, which don't move
            }
        }
    }
    if (used.empty()) {
        return std::nullopt;
    }

    std::map<long, const Part::Geometry*> old;
    for (const auto& geo : before) {
        old.emplace(GeometryFacade::getId(geo.get()), geo.get());
    }
    auto oldOf = [&](int geoId) -> const Part::Geometry* {
        const Part::Geometry* now = sketch.getGeometry(geoId);
        const auto found = now ? old.find(GeometryFacade::getId(now)) : old.end();
        return found != old.end() && found->second->getTypeId() == now->getTypeId() ? found->second
                                                                                    : nullptr;
    };
    std::vector<std::pair<Base::Vector3d, Base::Vector3d>> points;  // before, now
    for (int geoId : used) {
        const Part::Geometry* was = oldOf(geoId);
        if (!was) {
            return std::nullopt;
        }
        const std::vector<Base::Vector3d> from = placeOf(was);
        const std::vector<Base::Vector3d> to = placeOf(sketch.getGeometry(geoId));
        if (from.empty() || from.size() != to.size()) {
            return std::nullopt;
        }
        for (std::size_t i = 0; i < from.size(); ++i) {
            points.emplace_back(from[i], to[i]);
        }
    }
    if (origin) {
        points.emplace_back();
    }
    constexpr double bar = 1e-7;
    if (std::all_of(points.begin(), points.end(), [](const auto& p) {
            return (p.second - p.first).Length() < bar;
        })) {
        return std::nullopt;  // nothing moved
    }

    const std::optional<Base::Placement> motion = rigidMotion(points, bar);
    if (!motion) {
        return std::nullopt;
    }
    const double angle = turnOf(*motion);
    if (ownDirection && angle != 0.0) {
        return std::nullopt;
    }

    // A turn read from the points alone can be none: a lone edge re-made in place with its ends
    // exchanged, or turned over about its middle, reads as turned half round. A source known to have
    // moved must have made the same turn; one re-made tells nothing, so where the points can't tell
    // either, a large turn is not believed
    constexpr double rightAngle = std::numbers::pi / 2;
    if (angle != 0.0) {
        const bool believed = std::abs(angle) < rightAngle - 1e-6 || !isAmbiguous(points);
        const Base::Vector3d turned = motion->getRotation().multVec(Base::Vector3d(1, 0, 0));
        for (int geoId : used) {
            const auto facade = ExternalGeometryFacade::getFacade(sketch.getGeometry(geoId));
            const std::vector<Base::Vector3d> from = placeOf(oldOf(geoId));
            const std::vector<Base::Vector3d> to = placeOf(sketch.getGeometry(geoId));
            // (after an undo the source's last place is not the one the old points came from)
            auto explaining = [&](const std::map<std::string, Base::Placement>& moves) {
                const auto move = moves.find(facade->getRef());
                bool explains = move != moves.end();
                for (std::size_t i = 0; explains && i < from.size(); ++i) {
                    Base::Vector3d at;
                    move->second.multVec(from[i], at);
                    explains = std::hypot(at.x - to[i].x, at.y - to[i].y) < 1e-6;
                }
                return explains ? &move->second : nullptr;
            };
            const Base::Placement* move = explaining(sourceMoves);
            if (!move) {
                move = explaining(earlierMoves);
            }
            bool known = move != nullptr;
            if (known) {
                const Base::Rotation rotation = move->getRotation();
                if (rotation.multVec(Base::Vector3d(0, 0, 1)).z < 1.0 - 1e-9) {
                    return std::nullopt;
                }
                if ((rotation.multVec(Base::Vector3d(1, 0, 0)) - turned).Length() > 1e-6) {
                    if (from.size() > 1) {
                        return std::nullopt;
                    }
                    known = false;  // a point or a circle, which may shift with the turn and not spin
                }
            }
            // (a mark also stays where the source moved, but not by a move that is known: two undo steps)
            const bool unexplained = !toCarry && !move
                && (sourceMoves.contains(facade->getRef()) || earlierMoves.contains(facade->getRef()));
            if (!known && (unexplained || !believed)) {
                return std::nullopt;
            }
        }
    }

    // Past a right angle Onshape takes the smaller turn from the drawn direction for what lies along a
    // reference or slides on it (ops#1509 T4, T5); at the right angle itself a line takes the edge's
    // own direction, which retryFromTurnedStart() decides where it is known. So from there on only a
    // sketch held in these ways is carried: points on points, at an angle, of equal length,
    // and a curve tangent to an edge with an end tied to a reference (T1 to T3), also with a point of
    // it on that edge
    if (toCarry && std::abs(angle) > rightAngle - 1e-6) {
        auto isExternal = [](int geoId) {
            return geoId <= GeoEnum::RefExt && geoId != GeoEnum::GeoUndef;
        };
        auto isCurve = [&](int geoId) {
            return geoId >= 0 && !freecad_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId));
        };
        auto anyDriving = [&](auto&& test) {
            return std::any_of(constraints.begin(), constraints.end(), [&](const Constraint* c) {
                return c->isActive && c->isDriving && test(*c);
            });
        };
        auto isTangentTo = [](const Constraint& c, int curve, int edge) {
            return c.Type == Tangent
                && ((c.First == curve && c.Second == edge) || (c.First == edge && c.Second == curve));
        };
        auto isEnd = [](PointPos pos) {
            return pos == PointPos::start || pos == PointPos::end;
        };
        auto isTied = [&](int curve) {
            return anyDriving([&](const Constraint& c) {
                return (c.Type == Coincident || c.Type == Tangent) && isEnd(c.FirstPos)
                    && c.SecondPos != PointPos::none
                    && ((c.First == curve && isExternal(c.Second))
                        || (c.Second == curve && isExternal(c.First) && isEnd(c.SecondPos)));
            });
        };
        auto isCarried = [&](const Constraint& c) {
            const bool points = c.FirstPos != PointPos::none && c.SecondPos != PointPos::none;
            switch (c.Type) {
                case Angle:
                case Equal:
                    return true;
                case Coincident:
                    return points;
                case Tangent:
                case PointOnObject: {
                    const int edge = isExternal(c.First) ? c.First : c.Second;
                    const int curve = isExternal(c.First) ? c.Second : c.First;
                    return isCurve(curve) && isTied(curve)
                        && (c.Type == Tangent
                            || (c.First == curve && anyDriving([&](const Constraint& other) {
                                    return isTangentTo(other, curve, edge);
                                })));
                }
                default:
                    return false;
            }
        };
        if (anyDriving([&](const Constraint& c) {
                bool held = false;
                for (int i = 0; c.hasElement(i); ++i) {
                    held = held || isExternal(c.getGeoId(i));
                }
                return held && !isCarried(c);
            })) {
            return std::nullopt;
        }
    }
    return motion;
}

/// Whether the sketch, fully defined, is solved where \a image has it: every constraint holds there
bool isSolvedAt(const SketchObject& sketch, const GeometryCopies& image)
{
    std::vector<Part::Geometry*> geometry = sketch.getCompleteGeometry();
    if (geometry.size() < image.size()) {
        return false;
    }
    for (std::size_t i = 0; i < image.size(); ++i) {
        geometry[i] = image[i].get();
    }
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    Sketch trial;
    if (trial.setUpSketch(geometry, constraints, sketch.getExternalGeometryCount()) != 0
        || trial.hasConflicts() || trial.hasMalformedConstraints()) {
        return false;
    }
    // read before the solve too: it could pull a missed constraint in by less than samePlaces sees
    auto everyConstraintHolds = [&]() {
        for (std::size_t i = 0; i < constraints.size(); ++i) {
            // (a constraint with no equation of its own has no error to read: NaN)
            if (constraints[i]->isActive && constraints[i]->isDriving
                && std::abs(trial.calculateConstraintError(static_cast<int>(i) + 1)) >= 1e-7) {
                return false;
            }
        }
        return true;
    };
    if (!everyConstraintHolds() || trial.solve() != 0 || !everyConstraintHolds()) {
        return false;
    }
    std::vector<Part::Geometry*> solved = trial.extractGeometry();
    const GeometryCopies owned(solved.begin(), solved.end());
    return samePlaces(solved, image, 1e-6);
}
}  // namespace

App::DocumentObjectExecReturn* SketchObject::execute()
{
    // FreeCAD-CH (ops#1551): before the used geometry is rebuilt, which can turn sides
    Base::StateLocker running(executing, true);
    if (standing) {
        FigureState now;
        readDrawing(now);
        forgetFiguresIfEdited(now);
    }
    // The sketch's normal before the attachment places it again (FreeCAD-CH ops#640 rank 7)
    const Base::Vector3d normalBefore =
        Placement.getValue().getRotation().multVec(Base::Vector3d(0, 0, 1));
    try {
        App::DocumentObjectExecReturn* rtn = Part2DObject::execute();// to positionBySupport
        if (rtn != App::DocumentObject::StdReturn)
            // error
            return rtn;
    }
    catch (const Base::Exception& e) {
        return new App::DocumentObjectExecReturn(e.what());
    }

    // FreeCAD-CH (ops#640 rank 7, hands-on B3-2): the attachment turned the sketch over, as a flip
    // of the extrude whose end cap it sits on does (the normal reversed, X kept, Y reversed). The
    // model's geometry is then mirrored in the sketch's coordinates, so a side recorded against a
    // projection of it (a distance or a tangency to a projected edge) is mirrored too: geometry
    // dimensioned to the face's edges keeps its place on the part, as in Onshape, while geometry
    // placed by the sketch's own coordinates mirrors with the frame. ops#1455 1b revision 3: the
    // rebuild decides each link from its source's frame (a turn-over seen there, even one made
    // before this recompute by MapReversed or AttachmentOffset); this test only gives today's
    // inversion to the constraints the frames don't decide.
    const bool turnedOver =
        normalBefore * Placement.getValue().getRotation().multVec(Base::Vector3d(0, 0, 1)) < 0.0;
    bool oriented = false;

    // setup and diagnose the sketch
    const GeometryCopies referencesBefore = copiesOf(ExternalGeo.getValues());
    const auto sourcesBefore = externalFramesSeen;
    if (getDocument()->getAvailableRedos() == 0) {
        trustedByUndo.clear();  // a new step since: the one that lost the trust can't come back
    }
    // (withheld constraints read as none: their old marks would look new)
    const bool marksKnown = !Constraints.isWithheld();
    const std::vector<int> markedBefore = getTurnedConstraints();
    std::string externalError;
    try {
        rebuildExternalGeometry(std::nullopt, false, turnedOver, &oriented);
        Constraints.acceptGeometry(getCompleteGeometry());
    }
    catch (const Base::Exception& e) {
        // 9/16/24: We used to clear the constraints here, but we no longer want to do that
        // as missing reference geometry is not considered an error while we sort out sketcher UI.
        // Base::Console().error("%s\nClear constraints to external geometry\n", e.what());
        // we cannot trust the constraints of external geometries, so remove them
        //  delConstraintsToExternal();
        //
        // ops#72: the constraints stay, and the sketch is solved and built on the frozen geometry
        // so it still shows, but the recompute fails with the error (it names the missing
        // reference), so nothing built on the sketch goes on silently with stale geometry.
        externalError = e.what();
        Constraints.acceptGeometry(getCompleteGeometry());
    }
    // A rebuild that stopped before orienting (an early return or a throw before it): the
    // turn-over inversion as before ops#1455, once
    if (turnedOver && !oriented) {
        std::vector<Constraint*> constraints;
        bool flipped = false;
        for (const Constraint* constr : Constraints.getValues()) {
            Constraint* copy = constr->clone();
            if (invertSignedSide(copy)) {
                flipped = true;
                distrustLinksOf(*copy);
            }
            constraints.push_back(copy);
        }
        if (flipped) {
            Constraints.setValues(std::move(constraints));
            // ops#1455 option B: the links it distrusted lose their entries (a rebuild that
            // did not reach its write emptied the property: it stays so)
            if (ExternalLineage.getSize() != 0) {
                writeExternalLineage();
            }
        }
        else {
            for (Constraint* copy : constraints) {
                delete copy;
            }
        }
    }
    auto withExternalError = [this, &externalError](std::string msg) {
        // FreeCAD-CH (ops#1455): an external line that turned may be why the solve fails, and a sketch
        // in error shows its error only
        if (const std::string notes = turnedSideNotes(); !notes.empty()) {
            msg += (msg.ends_with('\n') ? "" : "\n") + notes;
        }
        return externalError.empty() ? msg : externalError + "\n" + msg;
    };

    // This includes a regular solve including full geometry update, except when an error
    // ensues
    std::optional<Base::Placement> motion;
    GeometryCopies drawn;
    // FreeCAD-CH (ops#1455): the constraints the rebuild just marked, since it read their sides again,
    // and the motion that would make those sides right
    std::vector<int> justMarked;
    std::optional<Base::Placement> turn;
    if (externalError.empty() && !turnedOver) {
        auto movesFrom = [this](const std::map<std::string, ExternalFrameSeen>& before) {
            std::map<std::string, Base::Placement> sourceMoves;
            for (const auto& [ref, now] : externalFramesSeen) {
                const auto was = before.find(ref);
                if (was != before.end()
                    && ((!now.sub.IsNull() && !was->second.sub.IsNull()
                         && now.sub.TShape() == was->second.sub.TShape())
                        || (now.digests && was->second.digests
                            && *now.digests == *was->second.digests))) {
                    sourceMoves.emplace(ref, now.frame * was->second.frame.inverse());
                }
            }
            return sourceMoves;
        };
        const std::map<std::string, Base::Placement> sourceMoves = movesFrom(sourcesBefore);
        motion = motionOfReferences(*this, referencesBefore, sourceMoves);
        if (marksKnown) {
            std::ranges::set_difference(
                getTurnedConstraints(), markedBefore, std::back_inserter(justMarked));
            // (ops#1574: a source turned over whose line keeps its direction looks like one shifted)
            std::erase_if(justMarked, [this](int index) {
                return Constraints.getValues()[static_cast<std::size_t>(index)]->turned.left;
            });
        }
        if (!justMarked.empty()) {
            // (not motion itself: after an undo only the earlier places tell of a source turned over)
            turn = motionOfReferences(
                *this, referencesBefore, sourceMoves, false, movesFrom(externalFramesEarlier));
        }
        if (motion || turn) {
            drawn = copiesOf(Geometry.getValues());
        }
    }
    for (const auto& [ref, was] : sourcesBefore) {
        const auto now = externalFramesSeen.find(ref);
        if (now == externalFramesSeen.end() || !(now->second.frame == was.frame)) {
            ExternalFrameSeen& earlier = externalFramesEarlier[ref];
            earlier = was;
            earlier.whole.Nullify();  // not read, and it would keep the source's old shape alive
        }
    }
    std::erase_if(externalFramesEarlier, [&](const auto& entry) {  // of links that are gone
        return !externalFramesSeen.contains(entry.first) && !sourcesBefore.contains(entry.first);
    });
    // the references' old places, for the solve to see what they moved past (ops#1455). Not for a
    // sketch turned over: its references are mirrored, which is no way they went
    auto lendReferences = [&]() {
        if (externalError.empty() && !turnedOver) {
            externalsBeforeRebuild.clear();
            for (const auto& geo : referencesBefore) {
                externalsBeforeRebuild.emplace_back(geo->clone());
            }
        }
    };
    lendReferences();
    Base::StateLocker noting(notingEdgeSides, true);  // ops#1486
    turnedNow.clear();
    int err = this->solve(true);

    // FreeCAD-CH (ops#1509): the references all moved by one rigid motion. A solve that failed, was
    // solved around or ended elsewhere than the drawn sketch carried by that motion takes the
    // carried one, when it is a solution of a fully defined sketch
    // (ops#1551: not over a figure put back, which is this sketch's own for these references)
    if (motion && !figureReturned) {
        Base::StateLocker pausing(figuresPaused, true);
        GeometryCopies image;
        for (const auto& geo : drawn) {
            image.emplace_back(geo->clone());
            image.back()->transform(motion->toMatrix());
        }
        // (a solution that is the drawn sketch turned as a whole stays: a slot whose second centre is
        // on the turned edge keeps its place at 180 degrees, as in Onshape, T5)
        // A clean result is replaced from a turn of 60 degrees on: there the plain solve was seen to
        // take the mirrored place where Onshape carries the figure (T1 to T3 at -60, -89, -90). For a
        // shift and the smaller turns read (30, 45, -45) both agree; whatever else moves less was
        // not read and stays as the releases have it
        const bool failed = err != 0 || lastSolvedAroundConflict;
        const bool turnedFar = std::abs(turnOf(*motion)) > std::numbers::pi / 3 - 1e-6;
        if ((failed
             || (turnedFar && !samePlaces(Geometry.getValues(), image, 1e-5)
                 && !isRigidCopy(Geometry.getValues(), drawn)))
            && isSolvedAt(*this, image)) {
            auto solveFrom = [this](const GeometryCopies& start) {
                std::vector<Part::Geometry*> values;
                for (const auto& geo : start) {
                    values.push_back(geo.get());
                }
                {
                    Base::StateLocker lock(managedoperation, true);
                    Geometry.setValues(values);  // copies them
                }
                turnedNow.clear();  // of the solution this one replaces
                return this->solve(true);
            };
            err = solveFrom(image);
            if (err != 0 || lastSolvedAroundConflict
                || !samePlaces(Geometry.getValues(), image, 1e-5)) {
                // not expected, the trial solved there: the plain solve again. It ends as before: the
                // image meets every constraint, so no dimension changed for solve() to ramp
                lendReferences();
                err = solveFrom(drawn);
            }
            else {
                Base::Console().log("%s: carried along with its references, turned %g degrees\n",
                                    getFullLabel().c_str(),
                                    Base::toDegrees(turnOf(*motion)));
            }
            noteSolvedFigure();
        }
    }

    // FreeCAD-CH (ops#1455): a sketch that ended as drawn, carried along with its references, is right:
    // its sides were read again as they were, and there is nothing to check
    if (turn && err == 0 && !lastSolvedAroundConflict) {
        GeometryCopies image;
        for (const auto& geo : drawn) {
            image.emplace_back(geo->clone());
            image.back()->transform(turn->toMatrix());
        }
        if (samePlaces(Geometry.getValues(), image, 1e-5)) {
            acceptTurnedConstraints(justMarked);
        }
    }

    if (err == -4) {// over-constrained sketch
        std::string msg = "Over-constrained sketch\n";
        appendConflictMsg(lastConflicting, msg);
        return new App::DocumentObjectExecReturn(withExternalError(msg), this);
    }
    else if (err == -3) {// conflicting constraints
        std::string msg = "Sketch with conflicting constraints\n";
        appendConflictMsg(lastConflicting, msg);
        return new App::DocumentObjectExecReturn(withExternalError(msg), this);
    }
    else if (err == -2) {// redundant constraints that do not hold at the solution (ops#656)
        std::string msg = "Sketch with redundant constraints\n";
        appendRedundantMsg(lastRedundant, msg);
        return new App::DocumentObjectExecReturn(withExternalError(msg), this);
    }
    else if (err == -5) {
        std::string msg = "Sketch with malformed constraints\n";
        appendMalformedConstraintsMsg(lastMalformedConstraints, msg);
        return new App::DocumentObjectExecReturn(withExternalError(msg), this);
    }
    else if (err == -1) {// Solver failed
        return new App::DocumentObjectExecReturn(withExternalError("Solving the sketch failed"),
                                               this);
    }

    // FreeCAD-CH (ops#640): a conflict solved around (solve() left its constraints out and
    // solved the rest): the sketch goes on as a warning, as Onshape's SKETCH_SOLVE_FAILED does
    std::string conflictWarning;
    if (lastSolvedAroundConflict) {
        conflictWarning = "Sketch could not be solved: the constraints in conflict are left out, "
                          "the rest is solved\n";
        if (lastHasConflict) {
            appendConflictMsg(lastConflicting, conflictWarning);
        }
        else {
            appendRedundantMsg(lastRedundant, conflictWarning);
        }
        if (lastSolveHeld) {
            // FreeCAD-CH (ops#1557)
            conflictWarning += "This was so before, and nothing it depends on has changed: the sketch "
                               "stays as it is. Change a dimension or a constraint of the sketch, or "
                               "switch a constraint off and on, to try again to apply them\n";
        }
    }
    // FreeCAD-CH (ops#656): repeated constraints that agree with the others solved (solve()
    // returned 0): the sketch goes on, as in Onshape, and says nothing: the panel links them
    // quietly, the log names them (ops#1455: a warning at every recompute told of no fault)
    else if (lastHasRedundancies) {
        std::string msg = "Sketch with redundant constraints (they agree, the sketch is solved)\n";
        appendRedundantMsg(lastRedundant, msg);
        Base::Console().log(this->getFullLabel(), "%s", msg.c_str());
    }

    // FreeCAD-CH (ops#1486): before anything below can end the recompute: the geometry is written
    std::string turnedNotes = settleTurnedMarks();
    if (standing) {
        standing->turned.clear();  // ops#1551: the marks as this recompute leaves them
        for (const Constraint* c : Constraints.getValues()) {
            standing->turned.push_back(c->turned);
        }
    }

    // this is not necessary for sketch representation in edit mode, unless we want to trigger an
    // update of the objects that depend on this sketch (like pads)
    buildShape();

    // FreeCAD-CH (ops#656 D4 row 2): a missing external reference, every one of them missing
    // too, leaves the sketch computed on the frozen geometry with a warning, and the features
    // after it build, as Onshape's Use does (facts GB33 (b), GB22: "Some external references are
    // missing.", the used entity stays where it was). It was an error before (ops#72).
    std::string externalWarning;
    if (!externalError.empty()) {
        // FreeCAD-CH (ops#264 e2): a geometry its link no longer gives while the link still gives
        // other geometry (a link whose build failed has all of its geometry missing): the
        // recompute check can't see it, since the link resolves. It still fails the sketch: the
        // reference holds and the constraints on that geometry have lost their place on it, a
        // case Onshape's facts (GB33 (b), GB22: a missing source) don't cover (decision 150: stop
        // with an error at the boundary)
        const auto& geos = ExternalGeo.getValues();
        auto missing = [](const Part::Geometry* geo) {
            return ExternalGeometryFacade::getFacade(geo)->testFlag(
                ExternalGeometryExtension::Missing);
        };
        const bool lost = std::any_of(geos.begin(), geos.end(), [&](const Part::Geometry* geo) {
            if (!missing(geo)) {
                return false;
            }
            const std::string& ref = ExternalGeometryFacade::getFacade(geo)->getRef();
            return !ref.empty()
                && std::any_of(geos.begin(), geos.end(), [&](const Part::Geometry* other) {
                       return !missing(other)
                           && ExternalGeometryFacade::getFacade(other)->getRef() == ref;
                   });
        });
        // A geometry no link holds any more (its source object deleted: the link went with it,
        // even when another object took its name since) keeps the error too: no link is left to
        // report or repair, and the text can only name the stored reference (reviews rows656-r1
        // T1 and r2 F1; decision 150). A link whose element is missing keeps its key, which is
        // its geometry's ref.
        const std::set<std::string> keys(externalGeoRef.begin(), externalGeoRef.end());
        const bool orphaned = std::any_of(geos.begin(), geos.end(), [&](const Part::Geometry* geo) {
            if (!missing(geo)) {
                return false;
            }
            // FreeCAD-CH (ops#656 D4 row 2 x ops#131 RO11f, ruled by c771: the park wins): a
            // parked projection whose object was deleted while parked took no part in the compute;
            // dropped from its park, it warns as a missing reference
            if (ExternalGeometryFacade::getFacade(geo)->testFlag(
                    ExternalGeometryExtension::ParkDropped)) {
                return false;
            }
            const std::string& ref = ExternalGeometryFacade::getFacade(geo)->getRef();
            return !ref.empty() && !keys.contains(ref);
        });
        if (lost || orphaned) {
            return new App::DocumentObjectExecReturn(externalError, this);
        }
        // In a reference solver document the recompute check has worded the missing references
        // as the warning (ops#127); otherwise the sketch words them
        // (its words for them: a warning about something else says nothing of these)
        const char* said = isWarning() && ExternalGeometry.inSolverDocument() && getDocument()
            ? getDocument()->getWarningDescription(this)
            : nullptr;
        if (!said || std::string(said).find("computed on ") == std::string::npos) {
            externalWarning = "Some external references are missing: " + externalError;
            if (externalWarning.back() != '\n') {
                externalWarning += '\n';
            }
        }
        FC_LOG(getFullName() << ": " << externalError);
    }

    for (const std::string* warning : {&externalWarning, &conflictWarning, &turnedNotes}) {
        if (warning->empty()) {
            continue;
        }
        if (App::Document* doc = getDocument()) {
            const char* previous = isWarning() ? doc->getWarningDescription(this) : nullptr;
            doc->setWarning(this,
                            previous && *previous ? std::string(previous) + "\n" + *warning
                                                  : *warning);
            // The document's recompute reports it, once and again only when its text changes (after
            // a recompute of the sketch alone: the next one does): a second copy from here came at
            // every recompute (ops#1455)
            Base::Console().log(this->getFullLabel(), "%s", warning->c_str());
        }
        else {
            Base::Console().warning(this->getFullLabel(), "%s", warning->c_str());
        }
    }

    return App::DocumentObject::StdReturn;
}

static bool inline checkSmallEdge(const Part::TopoShape &s) {
    if (s.shapeType() != TopAbs_EDGE)
        return false;
    BRepAdaptor_Curve adapt(TopoDS::Edge(s.getShape()));
    return GCPnts_AbscissaPoint::Length(adapt, Precision::Confusion()) <= Precision::Confusion();
}

// clang-format on
// FreeCAD-CH (ops#1557): how many ends of a sketch's curves meet no other (a closed curve has none)
static int looseEndsOf(const Part::TopoShape& shape)
{
    TopTools_IndexedMapOfShape vertices;
    std::vector<int> ends;
    for (TopExp_Explorer it(shape.getShape(), TopAbs_EDGE); it.More(); it.Next()) {
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(TopoDS::Edge(it.Current()), first, last);
        if (first.IsNull() || last.IsNull() || first.IsSame(last)) {
            continue;
        }
        for (const auto& vertex : {first, last}) {
            const auto index = static_cast<std::size_t>(vertices.Add(vertex));
            ends.resize(std::max(ends.size(), index + 1));
            ++ends[index];
        }
    }
    return static_cast<int>(std::ranges::count(ends, 1));
}

void SketchObject::buildShape()
{
    ZoneScoped;
    Part::KernelBudget::PhaseTimer phase(Part::KernelBudget::Phase::BuildShape);
    // We use the following instead to map element names

    // Iterated where vertex names are written, whose Reference IDs are then sorted (ops#19);
    // seeded (Part/App/NamingHash.h) to check that the order doesn't reach the names
    std::unordered_map<gp_Pnt, std::vector<std::string>, Part::NamingHasher<std::hash<gp_Pnt>>>
        vertexHistoryMap;
    std::vector<Part::TopoShape> shapes;
    std::vector<Part::TopoShape> vertices;
    int geoId = 0;

    const App::HistoryAlgorithm& selectedHistoryVersion = getSelectedHistoryAlgorithm();

    // `vertex` comes without the hasher, as upstream's: in V1, copyElementMap() would otherwise
    // add an empty tag section after `SKT` (ops#44)
    auto addVertex = [&vertices, &selectedHistoryVersion](auto vertex, auto name, int tag) {
        if (!vertex.hasElementMap()) {
            vertex.resetElementMap(std::make_shared<Data::ElementMap>());
        }

        Data::MappedName builtName = Data::MappedName();

        if (selectedHistoryVersion == App::HistoryAlgorithm::V1) {
            builtName = name;
        }
        else if (selectedHistoryVersion == App::HistoryAlgorithm::V2) {
            builtName = Data::MappedName::makeEncodedSection(
                {name},
                {},
                tag,
                Part::OpCodes::Sketch,
                0,
                'V',
                0,
                {Data::MAPPER_FLAG_SOURCE}
            );
        }

        vertex.setElementName(Data::IndexedName::fromConst("Vertex", 1), builtName, 0L);
        vertices.push_back(vertex);
        vertices.back().copyElementMap(vertex, Part::OpCodes::Sketch);
    };

    auto addEdge =
        [this, &shapes, &vertexHistoryMap, &selectedHistoryVersion](auto geo, auto indexedName) {
            std::string edgeName = convertSubName(indexedName, false);
            Part::TopoShape edgeShape {getEdge(geo, edgeName.c_str())};
            shapes.push_back(edgeShape);
            if (checkSmallEdge(shapes.back())) {
                FC_WARN("Edge too small: " << indexedName);
            }

            if (selectedHistoryVersion == App::HistoryAlgorithm::V2) {
                TopTools_IndexedMapOfShape vertexMap;
                TopExp::MapShapes(edgeShape.getShape(), TopAbs_VERTEX, vertexMap);

                std::string vertexNamePrefix {edgeName + 'v'};

                for (int vertexIdx = 1; vertexIdx <= vertexMap.Extent(); vertexIdx++) {
                    vertexHistoryMap[BRep_Tool::Pnt(TopoDS::Vertex(vertexMap(vertexIdx)))].push_back(
                        vertexNamePrefix + std::to_string(vertexIdx)
                    );
                }
            }
        };

    // get the geometry after running the solver
    auto geometries = solvedSketch.extractGeometry();
    for (auto geo : geometries) {
        ++geoId;
        if (GeometryFacade::getConstruction(geo)) {
            continue;
        }
        if (geo->isDerivedFrom<Part::GeomPoint>()) {
            int idx = getVertexIndexGeoPos(geoId - 1, Sketcher::PointPos::start);
            addVertex(
                makeTopoShape(TopoDS::Vertex(geo->toShape()), 0, false),
                convertSubName(Data::IndexedName::fromConst("Vertex", idx + 1), false),
                getID()
            );
        }
        else {
            auto indexedName = Data::IndexedName::fromConst("Edge", geoId);
            addEdge(geo, indexedName);
        }
    }

    for (auto geo : geometries) {
        delete geo;
    }

    // FreeCAD-CH (ops#1576): two links on the halves of an edge that has joined each give the whole
    // edge: it goes into the profile once
    std::map<std::string, std::string> joined;  // the reference of such geometry -> its element's
    std::map<std::string, int> onElement;
    for (std::size_t i = 0; i < externalGeoRef.size(); ++i) {
        auto [it, added] = joined.emplace(externalGeoRef[i], elementKeyOf(static_cast<int>(i)));
        if (added) {
            ++onElement[it->second];
        }
    }
    std::erase_if(joined, [&](const auto& link) { return onElement[link.second] < 2; });
    std::vector<std::pair<std::string, const Part::Geometry*>> onceOnly;

    for (int i = 2; i < ExternalGeo.getSize(); ++i) {
        auto geo = ExternalGeo[i];
        auto egf = ExternalGeometryFacade::getFacade(geo);
        if (!egf->testFlag(ExternalGeometryExtension::Defining)) {
            continue;
        }
        const auto twin = joined.find(egf->getRef());
        if (twin != joined.end()) {
            if (std::any_of(onceOnly.begin(), onceOnly.end(), [&](const auto& used) {
                    return used.first == twin->second
                        && used.second->isSame(*geo,
                                               Precision::Confusion(),
                                               Precision::Angular());
                })) {
                continue;
            }
            onceOnly.emplace_back(twin->second, geo);
        }

        auto indexedName = Data::IndexedName::fromConst("ExternalEdge", i - 1);

        if (geo->isDerivedFrom<Part::GeomPoint>()) {
            addVertex(
                makeTopoShape(TopoDS::Vertex(geo->toShape()), 0, false),
                convertSubName(indexedName, false),
                getID()
            );
        }
        else {
            addEdge(geo, indexedName);
        }
    }

    internalElementMap.clear();

    if (shapes.empty() && vertices.empty()) {
        InternalShape.setValue(makeTopoShape());
        Shape.setValue(makeTopoShape());
        return;
    }
    Part::TopoShape result = makeTopoShape();
    if (vertices.empty()) {
        // Notice here we supply op code Part::OpCodes::Sketch to makeElementWires().
        result.makeElementWires(shapes, Part::OpCodes::Sketch);
    }
    else {
        std::vector<Part::TopoShape> results;
        if (!shapes.empty()) {
            // Note, that we HAVE TO add the Part::OpCodes::Sketch op code to all
            // geometry exposed through the Shape property, because
            // SketchObject::getElementName() relies on this op code to
            // differentiate geometries that are exposed with those in edit
            // mode.
            auto wires = makeTopoShape().makeElementWires(shapes, Part::OpCodes::Sketch);
            for (const auto& wire : wires.getSubTopoShapes(TopAbs_WIRE)) {
                results.push_back(wire);
            }
        }
        results.insert(results.end(), vertices.begin(), vertices.end());
        result.makeElementCompound(results);
    }
    result.Tag = getID();

    TopTools_IndexedMapOfShape resultVertexMap;
    TopExp::MapShapes(result.getShape(), TopAbs_VERTEX, resultVertexMap);

    for (int vertexIdx = 1; vertexIdx <= resultVertexMap.Extent(); vertexIdx++) {
        std::vector<std::string> referenceIDs;
        gp_Pnt mainVertexPoint = BRep_Tool::Pnt(TopoDS::Vertex(resultVertexMap(vertexIdx)));

        for (const auto& vertexHistoryEntry : vertexHistoryMap) {
            if (vertexHistoryEntry.second.size()
                && vertexHistoryEntry.first.IsEqual(mainVertexPoint, Precision::Confusion())) {
                referenceIDs.insert(
                    referenceIDs.end(),
                    vertexHistoryEntry.second.begin(),
                    vertexHistoryEntry.second.end()
                );
            }
        }

        // A set of names: sorted by bytes, since the map's order is not defined (ops#19)
        std::sort(referenceIDs.begin(), referenceIDs.end());
        referenceIDs.erase(std::unique(referenceIDs.begin(), referenceIDs.end()), referenceIDs.end());

        if (referenceIDs.size()) {
            result.setElementName(
                Data::IndexedName::fromConst("Vertex", vertexIdx),
                Data::MappedName(
                    Data::MappedName::makeEncodedSection(
                        referenceIDs,
                        {},
                        result.Tag,
                        Part::OpCodes::Sketch,
                        0,
                        'V',
                        0,
                        {Data::MAPPER_FLAG_SOURCE}
                    )
                ),
                0L,
                nullptr,
                true
            );
        }
    }

    Part::TopoShape internals = buildInternals(result.located(TopLoc_Location()));
    // FreeCAD-CH (ops#1557): while the curves have more loose ends than before, the last Shape
    // without them is kept, so that getOpenCorners() can tell which corner an edit opened. Not the
    // number of regions: curves that come apart can cross, and make others
    const int looseNow = looseEndsOf(result);
    if (!joinedShape.isNull()) {
        if (looseNow <= joinedShapeLoose) {
            joinedShape = Part::TopoShape();
        }
    }
    else if (!Shape.getShape().isNull()) {
        if (const int looseBefore = looseEndsOf(Shape.getShape()); looseNow > looseBefore) {
            joinedShape = Shape.getShape();
            joinedShapeLoose = looseBefore;
        }
    }
    InternalShape.setValue(internals);
    // Must set Shape property after InternalShape so that
    // GeoFeature::updateElementReference() can run properly on change of Shape
    // property, because some reference may pointing to the InternalShape
    Shape.setValue(result);
}
// clang-format off

const std::map<std::string,std::string> SketchObject::getInternalElementMap() const
{
    if (!internalElementMap.empty() || !MakeInternals.getValue())
        return internalElementMap;

    const auto& internalShape = InternalShape.getShape();
    auto shape = Shape.getShape().located(TopLoc_Location());
    if (!internalShape.isNull() && !shape.isNull()) {
        std::vector<std::string> names;
        std::string prefix;
        const std::array<TopAbs_ShapeEnum, 2> types = {TopAbs_VERTEX, TopAbs_EDGE};
        for (const auto &type : types) {
            prefix = internalPrefix() + Part::TopoShape::shapeName(type);
            std::size_t len = prefix.size();
            int i=0;
            for (const auto &v : internalShape.getSubTopoShapes(type)) {
                ++i;
                shape.findSubShapesWithSharedVertex(v, &names, Data::SearchOption::CheckGeometry
                                                |Data::SearchOption::SingleResult);
                if (names.empty())
                    continue;
                prefix += std::to_string(i);
                internalElementMap[prefix] = names.front();
                internalElementMap[names.front()] = prefix;
                prefix.resize(len);
                names.clear();
            }
        }
    }
    return internalElementMap;
}

Part::TopoShape SketchObject::buildInternals(const Part::TopoShape &edges) const {
    if (!MakeInternals.getValue())
        return makeTopoShape();

    try {
        // Old sketches keep FaceMakerRing: FaceMakerBuildFace names the internal
        // faces differently, breaking references from downstream features.
        const bool legacy = _InternalFaceVersion.getValue() < 2;

        Part::TopoShape result = makeTopoShape(getID());
        Part::WireJoiner joiner;
        joiner.setTightBound(true);
        joiner.setMergeEdges(true);
        // FaceMakerBuildFace makes the faces of new sketches, so the joiner only has to find
        // the open wires and can skip the tight bound search.
        joiner.setOpenWiresOnly(!legacy);
        joiner.addShape(edges);

        if (legacy) {
            if (!joiner.Shape().IsNull()) {
                joiner.getResultWires(result, "SKF");
                result = result.makeElementFace(result.getSubTopoShapes(TopAbs_WIRE),
                        /*op*/"",
                        /*maker*/"Part::FaceMakerRing",
                        /*pln*/nullptr
                );
            }
        }
        else {
            // The model edges in the sketch's plane bound regions too (Onshape's imprint);
            // they stay out of the open wires below and out of the sketch's Shape
            const auto imprint = imprintEdges(*this);
            // nearOnly: only the model edges that can reach the sketch's regions (perf profile 2b)
            // own: the sketch's edges; model: the imprint's
            auto regions = [&](bool nearOnly,
                               const Part::TopoShape& own,
                               const Part::TopoShape& model) {
                Part::TopoShape made = makeTopoShape(getID());
                try {
                    auto shapes = own.getSubTopoShapes(TopAbs_WIRE);
                    bool leftOutLoop = false;
                    gp_Pln plane;
                    bool fullPlane = false;
                    if (!model.isNull()) {
                        auto all = model.getSubTopoShapes(TopAbs_EDGE);
                        auto kept = nearOnly ? nearImprintEdges(all, own, leftOutLoop)
                                              : all;
                        if (kept.size() != all.size()) {
                            // The face maker fits its plane over every edge it is given: the
                            // whole list's plane keeps the faces (origin, pcurves) the same
                            auto full = shapes;
                            full.insert(full.end(), all.begin(), all.end());
                            fullPlane = Part::FaceMakerBuildFace::planeOf(full, plane);
                            if (!fullPlane) {
                                kept = std::move(all);  // as without the filter
                                leftOutLoop = false;
                            }
                        }
                        for (auto& edge : kept) {
                            shapes.push_back(std::move(edge));
                        }
                    }
                    made = made.makeElementFace(shapes,
                            /*op*/"",
                            /*maker*/"Part::FaceMakerBuildFace",
                            /*pln*/fullPlane ? &plane : nullptr
                    );
                    if (!model.isNull()) {
                        // the model edges split the sketch's regions, and make none of their own
                        made = withinSketchRegions(made, own, leftOutLoop);
                    }
                }
                catch (const Part::NullShapeException&) {
                    // An open-only sketch has no bounded regions, so a null face result is
                    // expected.
                }
                return made;
            };
            if (imprint.isNull() || imprintNearMode() != "verify") {
                result = regions(!imprint.isNull(), edges, imprint);
            }
            else {
                // The face maker adds a pcurve on its own plane to each edge it is given: the near
                // run gets copies, so that the two runs leave each other's edges alone. The copies
                // keep the element maps (BRepBuilderAPI_Copy keeps the sub-shapes' order)
                auto copyOf = [](const Part::TopoShape& shape) {
                    Part::TopoShape copy(shape);
                    if (!shape.isNull()) {
                        copy.setShape(BRepBuilderAPI_Copy(shape.getShape()).Shape(), false);
                    }
                    return copy;
                };
                const auto nearRegions = regions(true, copyOf(edges), copyOf(imprint));
                result = regions(false, edges, imprint);
                if (const std::string difference = regionsDifference(nearRegions, result);
                    !difference.empty()) {
                    FC_ERR(getFullName() << ": imprint near edges: the regions differ: "
                                         << difference);
                }
            }
        }

        // Append open wires (edges not part of any closed face)
        Part::TopoShape openWires = makeTopoShape(getID());
        joiner.getOpenWires(openWires, "SKF");

        if (openWires.isNull()) {
            return result;  // No open wires, return either face or empty toposhape
        }
        if (result.isNull()) {
            return openWires;   // No face, but we have open wires to return as a shape
        }
        return result.makeElementCompound({result, openWires}); // Compound and return both
    } catch (Base::Exception &e) {
        FC_WARN("Failed to make face for sketch: " << e.what());
    } catch (Standard_Failure &e) {
        FC_WARN("Failed to make face for sketch: " << e.GetMessageString());
    }
    return makeTopoShape();
}

static const char *hasSketchMarker(const char *name) {
    static std::string marker(Part::TopoShape::elementMapPrefix()+Part::OpCodes::Sketch);
    if (!name)
        return nullptr;
    return strstr(name,marker.c_str());
}

// The part of a mapped name before its '.' (all of it without one)
static std::string_view mappedNameHead(const char* mapped)
{
    const char* dot = strchr(mapped, '.');
    return std::string_view(mapped, dot ? static_cast<std::size_t>(dot - mapped) : strlen(mapped));
}

static bool isSketchAxisName(std::string_view head)
{
    return head == "RootPoint" || head == "H_Axis" || head == "V_Axis";
}

// FreeCAD-CH ops#930: whether a mapped name without the sketch marker is one of the sketch's own
// geometry names, the forms convertSubName() writes: g<id> or e<id> with an optional v<pos>, and
// the axes and the root point. Any other (a name a match gave the public shape before the sketch
// ran, MLN; a stale one) names an element of the public shape, whose index after the '.' counts
// the shape's edges in wire order, not the geometry
static bool isSketchGeometryName(const char* mapped)
{
    std::string_view head = mappedNameHead(mapped);
    if (isSketchAxisName(head)) {
        return true;
    }
    if (head.size() < 2 || (head[0] != 'g' && head[0] != 'e')) {
        return false;
    }
    auto isDigit = [](char c) { return std::isdigit(static_cast<unsigned char>(c)) != 0; };
    std::size_t i = 1;
    if (head[i] == '-') {
        ++i;
    }
    const std::size_t idStart = i;
    while (i < head.size() && isDigit(head[i])) {
        ++i;
    }
    if (i == idStart) {
        return false;
    }
    if (i < head.size() && head[i] == 'v') {
        const std::size_t posStart = ++i;
        while (i < head.size() && isDigit(head[i])) {
            ++i;
        }
        if (i == posStart) {
            return false;
        }
    }
    return i == head.size();
}

void SketchObject::updateGeoHistory() {
    if(!geoHistoryLevel) return;

    if (!geoHistory) {
        geoHistory = std::make_unique<GeoHistory>();
    }

    Base::TimeTracker tracker("updateGeoHistory");
    const auto &geos = getInternalGeometry();
    geoHistory->clear();
    for (auto geo : geos) {
        auto pstart = getPoint(geo, PointPos::start);
        auto pend = getPoint(geo, PointPos::end);
        int id = GeometryFacade::getId(geo);
        geoHistory->update(pstart,id);
        if(pstart!=pend)
            geoHistory->update(pend,-id);
    }
    geoHistory->finishUpdate(geoMap);
}

// clang-format on
void SketchObject::generateId(const Part::Geometry* geo)
{
    auto preReturn = [this, &geo](auto& newId) {
        GeometryFacade::setId(geo, newId);
        geoMap[Sketcher::GeometryFacade::getId(geo)] = (long)Geometry.getSize();
    };

    auto isNotInGeoMap = [this](auto& id) {
        if (geoMap.find(id) == geoMap.end()) {
            return true;
        }
        FC_TRACE("ignore " << id);
        return false;
    };

    if (geoHistoryLevel == 0) {
        preReturn(++geoLastId);
        return;
    }

    if (!geoHistory) {
        updateGeoHistory();
    }

    // Search geo history to see if the start point and end point belongs to
    // some deleted geometries. Prefer matching both start and end point. If
    // can't then try start and then end. Generate new id if none is found.
    auto pstart = getPoint(geo, PointPos::start);
    auto it = geoHistory->find(pstart, false);
    auto pend = getPoint(geo, PointPos::end);
    auto it2 = it;
    if (pstart != pend) {
        it2 = geoHistory->find(pend, false);
        if (it2 == geoHistory->end()) {
            it2 = it;
        }
    }
    std::vector<long> found;

    if (geoHistoryLevel <= 1 && (it == geoHistory->end() || it2 == it)) {
        // level <= 1 means we only reuse id if both start and end matches
        preReturn(++geoLastId);
        return;
    }

    if (it != geoHistory->end()) {
        // `find_if` avoids checking twice
        auto iterOfId = std::ranges::find_if(*it, isNotInGeoMap);
        if (iterOfId != it->end() && it2 == it) {
            preReturn(*iterOfId);
            return;
        }
        std::copy_if(iterOfId, it->end(), std::back_inserter(found), isNotInGeoMap);
    }
    if (found.empty()) {
        // no candidate exists
        if (it2 == it) {
            preReturn(++geoLastId);
            return;
        }
        auto iterOfId = std::ranges::find_if(*it, isNotInGeoMap);
        if (iterOfId != it->end()) {
            preReturn(*iterOfId);
            return;
        }
        preReturn(++geoLastId);
        return;
    }

    auto isInIt2 = [&it2](auto& id) {
        if (it2->find(id) != it2->end()) {
            return true;
        }
        FC_TRACE("ignore " << id);
        return false;
    };

    // already some candidate exists, search for matching of both
    // points
    if (it2 != it) {
        auto iterOfId = std::ranges::find_if(found, isInIt2);
        if (iterOfId != found.end()) {
            preReturn(*iterOfId);
            return;
        }
    }
    FC_TRACE("found " << found.front());
    preReturn(found.front());
}
// clang-format off

int SketchObject::setTextAndFont(int ConstrId, std::string& newText, std::string& newFont, bool isHeight, bool isConstruction)
{
;    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    // set the changed value for the constraint
    if (this->Constraints.hasInvalidGeometry()) {
        return -6;
    }
    const std::vector<Constraint*>& vals = this->Constraints.getValues();
    if (ConstrId < 0 || ConstrId >= int(vals.size())) {
        return -1;
    }

    auto* constr = vals[ConstrId];
    if (constr->Type != Text || !constr->hasElement(0)) {
        return -1;
    }

    // First we replace the old geometries by the new text.
    const std::string oldText = constr->getText();
    const std::string oldFont = constr->getFont();
    const bool oldIsHeight = constr->getIsTextHeight();
    int handleGeoId = constr->getGeoId(0);
    int firstTextGeoId = constr->getGeoId(1);
    bool hasExistingText = firstTextGeoId != GeoEnum::GeoUndef;
    bool handleLast = handleGeoId > firstTextGeoId;

    if (hasExistingText) {
        // Check if text is construction or normal geos
        auto* geo1 = getGeometry(firstTextGeoId);
        isConstruction = GeometryFacade::getConstruction(geo1);

        // Delete all the old text geos. Not the handle!
        std::vector<int> geoIdsToDelete;
        for (int i = 1; constr->hasElement(i); ++i) {
            if (constr->getGeoId(i) == GeoEnum::GeoUndef) {
                continue;
            }
            geoIdsToDelete.push_back(constr->getGeoId(i));
            if (handleLast) {
                --handleGeoId; // handle line is added after all text geos.
            }
        }

        delGeometries(geoIdsToDelete);
    }

    auto* line = dynamic_cast<const Part::GeomLineSegment*>(getGeometry(handleGeoId));
    if (!line) {
        return -1;
    }

    // Generate text geos based on new text/font :
    std::vector<std::unique_ptr<Part::Geometry>> newGeos;
    std::vector<TopoDS_Shape> shapes = Part::makeTextWires(newText, newFont);
    Part::transformAndConvertToGeometry(newGeos,
                                    shapes,
                                    line->getStartPoint(),
                                    line->getEndPoint(),
                                    isHeight);

    // Add the geometries to sketch
    int lastGeoid = getHighestCurveIndex();
    std::vector<Part::Geometry*> newGeosRawPtrs;
    newGeosRawPtrs.reserve(newGeos.size());

    // Populate the raw pointer vector and release ownership from the unique_ptrs.
    for (auto& geo_ptr : newGeos) {
        if (isConstruction) {
            Sketcher::GeometryFacade::setConstruction(geo_ptr.get(), isConstruction);
        }
        // Add the raw pointer to the new vector.
        newGeosRawPtrs.push_back(geo_ptr.get());
        // Release ownership from the unique_ptr. The SketchObject will now manage this memory.
        geo_ptr.release();
    }
    newGeos.clear();
    addGeometry(newGeosRawPtrs);

    int newLastGeoid = getHighestCurveIndex();

    // If there was text geos, they were deleted, which deleted the text constraint.
    // In this case create a new constraint to replace it.
    if (hasExistingText) {
        constr = new Constraint();
        constr->Type = Text;
        constr->truncateElements(0); // remove the First/Second/Third that are created automatically
        constr->addElement(GeoElementId(handleGeoId));
    }
    for (int i = lastGeoid + 1; i <= newLastGeoid; ++i) {
        constr->addElement(GeoElementId(i));
    }
    constr->setText(newText);
    constr->setFont(newFont);
    constr->setIsTextHeight(isHeight);

    if (hasExistingText) {
        addConstraint(constr);
    }

    int err = solve();

    if (err) {
        constr->setText(oldText);
        constr->setFont(oldFont);
        constr->setIsTextHeight(oldIsHeight);
    }

    return err;
}

void SketchObject::acceptGeometry()
{
    Constraints.acceptGeometry(getCompleteGeometry());
    rebuildVertexIndex();
    signalElementsChanged();
}

int SketchObject::setGeometry(int GeoId, const Part::Geometry *geo) {
    std::unique_ptr<Part::Geometry> g(geo->clone());
    if(GeoId>=0 && GeoId <Geometry.getSize()) {
        Geometry.set1Value(GeoId,std::move(g));
    } else if(GeoId <= GeoEnum::RefExt && -GeoId-1 < ExternalGeo.getSize()) {
        ExternalGeo.set1Value(-GeoId-1,std::move(g));
    } else
        return -1;
    return 0;
}

bool SketchObject::evaluateSupport()
{
    // returns false if the shape is broken, null or non-planar
    App::DocumentObject* link = AttachmentSupport.getValue();
    if (!link || !link->isDerivedFrom<Part::Feature>())
        return false;
    return true;
}

bool SketchObject::isInGroup(int geoId, bool includeHandle) const
{
    const std::vector<Sketcher::Constraint*>& vals = Constraints.getValues();

    for (const auto& constr : vals) {
        if (constr->Type == Group || constr->Type == Text) {
            // First is the group construction line. We include it or not in our search.
            int iStart = includeHandle ? 0 : 1;
            for (int i = iStart; constr->hasElement(i); ++i) {
                if (constr->getGeoId(i) == geoId) {
                    return true;
                }
            }
        }
    }
    return false;
}

bool SketchObject::isGroupHandle(int geoId) const
{
    const std::vector<Sketcher::Constraint*>& vals = Constraints.getValues();

    for (const auto& constr : vals) {
        if (constr->Type == Group || constr->Type == Text) {
            if (constr->getGeoId(0) == geoId) {
                return true;
            }
        }
    }
    return false;
}

int SketchObject::getGroupHandleIfInGroup(int geoId)
{
    const std::vector<Sketcher::Constraint*>& vals = Constraints.getValues();

    for (const auto& constr : vals) {
        if (constr->Type == Group || constr->Type == Text) {
            // First is the group construction line.
            int groupHandleGeoId = -1;
            for (int i = 0; constr->hasElement(i); ++i) {
                if (i == 0) {
                    groupHandleGeoId = constr->getGeoId(i);
                }
                else if (constr->getGeoId(i) == geoId) {
                    return groupHandleGeoId;
                }
            }
        }
    }
    return geoId;
}

std::set<int> SketchObject::getGroupGeometries(int handleGeoId) const
{
    std::set<int> geoIds;
    const std::vector<Sketcher::Constraint*>& vals = Constraints.getValues();
    for (const auto& constr : vals) {
        if (constr->Type == Group || constr->Type == Text) {
            if (constr->getGeoId(0) == handleGeoId) {
                for (int i = 1; constr->hasElement(i); ++i) {
                    geoIds.insert(constr->getElement(i).GeoId);
                }
            }
        }
    }
    return geoIds;
}

PyObject* SketchObject::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new SketchObjectPy(this), true);
    }
    return Py::new_reference_to(PythonObject);
}

unsigned int SketchObject::getMemSize() const
{
    return 0;
}

void SketchObject::Save(Writer& writer) const
{
    int index = -1;
    auto &geos = const_cast<Part::PropertyGeometryList&>(ExternalGeo).getValues();
    for(auto geo : geos)
        ExternalGeometryFacade::getFacade(geo)->setRefIndex(-1);

    if(isExporting()) {
        // We cannot export shape with the new topological naming, because it
        // uses hasher indices that are unique only within its owner document.
        // Therefore, we cannot rely on Geometry::Ref as key to map geometry to
        // external object reference. So, before exporting, we pre-calculate
        // the mapping and store them in Geometry::RefIndex. When importing,
        // inside updateGeometryRefs() (called by onDocumentRestore()), we shall
        // regenerate Geometry::Ref based on RefIndex.
        //
        // Note that the regenerated Ref will not be using the new topological
        // naming either, because we didn't export them.  This is exactly the
        // same as if we are opening a legacy file without new names.
        // updateGeometryRefs() will know how to handle the name change thanks
        // to a flag setup in onUpdateElementReference().
        for(auto &key : externalGeoRef) {
            ++index;
            auto iter = externalGeoRefMap.find(key);
            if(iter == externalGeoRefMap.end())
                continue;
            for(auto id : iter->second) {
                auto it = externalGeoMap.find(id);
                if(it != externalGeoMap.end())
                    ExternalGeometryFacade::getFacade(geos[it->second])->setRefIndex(index);
            }
        }
    }

    // save the father classes
    Part::Part2DObject::Save(writer);
}

void SketchObject::Restore(XMLReader& reader)
{
    // read the father classes
    Part::Part2DObject::Restore(reader);
}

void SketchObject::syncGeoLastId()
{
    if (_GeoLastId.getValue() < geoLastId) {
        _GeoLastId.setValue(geoLastId);
    }
}

void SketchObject::handleChangedPropertyType(Base::XMLReader &reader,
        const char *TypeName, App::Property *prop)
{
    if (prop == &Exports) {
        if(strcmp(TypeName, "App::PropertyLinkList") == 0)
            Exports.Restore(reader);
    }
}

static inline bool checkMigration(Part::PropertyGeometryList &prop)
{
    for (auto g : prop.getValues()) {
        if(g->hasExtension(Part::GeometryMigrationExtension::getClassTypeId())
            || !g->hasExtension(SketchGeometryExtension::getClassTypeId()))
            return true;
    }
    return false;
}

void SketchObject::onChanged(const App::Property* prop)
{
    // FreeCAD-CH (ops#1303): the handlers below may set the solver up again
    if (prop == &Geometry || prop == &ExternalGeo || prop == &Constraints) {
        solverSetUpIsCurrent = false;
    }
    if (prop == &Geometry) {
        onGeometryChanged();
    }
    else if (prop == &Constraints) {
        onConstraintsChanged();
    }
    else if (prop == &ExternalGeo && !prop->testStatus(App::Property::User3)) {
        onExternalGeoChanged();
    }
    else if (prop == &ExternalGeometry) {
        onExternalGeometryChanged();
    }
    else if (prop == &Placement) {
        onPlacementChanged();
    }
    else if (prop == &ExpressionEngine) {
        onExpressionEngineChanged();
    }
    else if (prop == &_GeoLastId) {
        // Restored: an ID given before the save is never given again (ops#526 D2)
        geoLastId = std::max<long>(geoLastId, _GeoLastId.getValue());
    }
    if ((prop == &Geometry || prop == &ExternalGeo) && !isRestoring()) {
        syncGeoLastId();
    }
#if 0
    // For now do not delete anything (#0001791). When changing the support
    // face it might be better to check which external geometries can be kept.
    else if (prop == &AttachmentSupport) {
        onAttachmentSupportChanged();
    }
#endif
    Part::Part2DObject::onChanged(prop);
}

void SketchObject::onGeometryChanged()
{
    if (isRestoring() && checkMigration(Geometry)) {
        // Construction migration to extension
        for (auto geometryValue : Geometry.getValues()) {
            if (!geometryValue->hasExtension(
                      Part::GeometryMigrationExtension::getClassTypeId())) {
                continue;
            }

            auto ext = std::static_pointer_cast<Part::GeometryMigrationExtension>(
                geometryValue
                ->getExtension(Part::GeometryMigrationExtension::getClassTypeId())
                .lock());

            // at this point IA geometry is already migrated
            auto gf = GeometryFacade::getFacade(geometryValue);

            if (ext->testMigrationType(Part::GeometryMigrationExtension::Construction)) {
                bool oldconstr = ext->getConstruction()
                    || (geometryValue->is<Part::GeomPoint>() && !gf->isInternalAligned());
                gf->setConstruction(oldconstr);
            }
            if (ext->testMigrationType(Part::GeometryMigrationExtension::GeometryId)) {
                gf->setId(ext->getId());
            }
        }
    }
    geoMap.clear();
    const auto &vals = getInternalGeometry();
    for (long i = 0; i < (long)vals.size(); ++i) {
        auto geo = vals[i];
        auto gf = GeometryFacade::getFacade(geo);
        if (gf->getId() == 0) {
            gf->setId(++geoLastId);
        }
        else if (gf->getId() > geoLastId) {
            geoLastId = gf->getId();
        }
        while (!geoMap.insert(std::make_pair(gf->getId(), i)).second) {
            FC_WARN("duplicate geometry id " << gf->getId() << " -> "
                    << geoLastId + 1);  // NOLINT
            gf->setId(++geoLastId);
        }
    }
    updateGeoHistory();

    auto doc = getDocument();

    if (doc && doc->isPerformingTransaction()) {
        // undo/redo
        setStatus(App::PendingTransactionUpdate, true);
        return;
    }

    if (internaltransaction) {
        return;
    }

    // internal sketchobject operations changing both geometry and constraints will
    // explicitly perform an update

    if (managedoperation || isRestoring()) {
        // if geometry changed, the constraint geometry indices must be updated
        acceptGeometry();
        return;
    }

    // this change was not effect via SketchObject, but using direct access to
    // properties, check input data

    // declares constraint invalid if indices go beyond the geometry and any
    // call to getValues with return an empty list until this is fixed.
    bool invalidinput = Constraints.checkConstraintIndices(
        getHighestCurveIndex(), -getExternalGeometryCount());

    if (!invalidinput) {
        acceptGeometry();
    }
    else if (!doc || !doc->testStatus(App::Document::Restoring)) {
        // (an open names the sketches in one line, reportWithheldConstraints(): ops#1525)
        Base::Console().error(
            this->getFullLabel() + " SketchObject::onChanged ",
            QT_TRANSLATE_NOOP("Notifications", "Unmanaged change of Constraint "
                              "Property results in invalid constraint indices") "\n");
    }
    Base::StateLocker lock(internaltransaction, true);
    setUpSketch();
}

void SketchObject::onConstraintsChanged()
{
    auto doc = getDocument();

    if (doc && doc->isPerformingTransaction()) {
        // undo/redo
        setStatus(App::PendingTransactionUpdate, true);
        return;
    }

    if (internaltransaction) {
        return;
    }

    if (managedoperation || isRestoring()) {
        Constraints.checkGeometry(getCompleteGeometry());
        return;
    }

    // this change was not effect via SketchObject, but using direct access to
    // properties, check input data

    // declares constraint invalid if indices go beyond the geometry and any
    // call to getValues with return an empty list until this is fixed.
    bool invalidinput = Constraints.checkConstraintIndices(
        getHighestCurveIndex(), -getExternalGeometryCount());

    if (!invalidinput) {
        if (Constraints.checkGeometry(getCompleteGeometry())) {
            // if there are invalid geometry indices in the constraints, we need
            // to update them
            acceptGeometry();
        }
    }
    else if (!doc || !doc->testStatus(App::Document::Restoring)) {
        // (an open names the sketches in one line, reportWithheldConstraints(): ops#1525)
        Base::Console().error(
            this->getFullLabel() + " SketchObject::onChanged ",
            QT_TRANSLATE_NOOP("Notifications", "Unmanaged change of Constraint "
                              "Property results in invalid constraint indices") "\n");
    }
    Base::StateLocker lock(internaltransaction, true);
    setUpSketch();
}

/// not to be confused with `onExternalGeometryChanged`. These names may need fixing.
void SketchObject::onExternalGeoChanged()
{
    if (ExternalGeo.testStatus(App::Property::User3)) {
        return;
    }

    auto doc = getDocument();

    if (doc && doc->isPerformingTransaction()) {
        setStatus(App::PendingTransactionUpdate, true);
    }

    if (isRestoring() && checkMigration(ExternalGeo)) {
        for (auto geometryValue : ExternalGeo.getValues()) {
            if (!geometryValue->hasExtension(
                    Part::GeometryMigrationExtension::getClassTypeId())) {
                continue;
            }

            auto ext = std::static_pointer_cast<Part::GeometryMigrationExtension>(
                geometryValue
                ->getExtension(Part::GeometryMigrationExtension::getClassTypeId())
                .lock());
            std::unique_ptr<ExternalGeometryFacade> egf;
            if (ext->testMigrationType(Part::GeometryMigrationExtension::GeometryId)) {
                egf = ExternalGeometryFacade::getFacade(geometryValue);
                egf->setId(ext->getId());
            }

            if (!ext->testMigrationType(Part::GeometryMigrationExtension::ExternalReference)) {
                continue;
            }

            if (!egf) {
                egf = ExternalGeometryFacade::getFacade(geometryValue);
            }
            egf->setRef(ext->getRef());
            egf->setRefIndex(ext->getRefIndex());
            egf->setFlags(ext->getFlags());
        }
    }
    externalGeoRefMap.clear();
    externalGeoMap.clear();
    std::set<std::string> detached;
    for(int i=0; i<ExternalGeo.getSize(); ++i) {
        auto geo = ExternalGeo[i];
        auto egf = ExternalGeometryFacade::getFacade(geo);
        if (egf->testFlag(ExternalGeometryExtension::Detached)) {
            if (!egf->getRef().empty()) {
                detached.insert(egf->getRef());
                egf->setRef(std::string());
                egf->setSource(std::string());  // (ops#264 e2)
            }
            egf->setFlag(ExternalGeometryExtension::Detached,false);
            egf->setFlag(ExternalGeometryExtension::Missing,false);
        }
        if (egf->getId() > geoLastId) {
            geoLastId = egf->getId();
        }
        if (!externalGeoMap.emplace(egf->getId(), i).second) {
            FC_WARN("duplicate geometry id " << egf->getId() << " -> "
                    << geoLastId + 1);  // NOLINT
            egf->setId(++geoLastId);
            externalGeoMap[egf->getId()] = i;
        }
        if (!egf->getRef().empty()) {
            externalGeoRefMap[egf->getRef()].push_back(egf->getId());
        }
    }
    if (detached.empty()) {
        signalElementsChanged();
        return;
    }

    auto objs = ExternalGeometry.getValues();
    if (externalGeoRef.size() != objs.size()) {
        throw Base::RuntimeError("Inconsistency with external geometries");
    }
    auto itObj = objs.begin();
    auto subs = ExternalGeometry.getSubValues();
    auto itSub = subs.begin();
    // keep the other links' shadows, so a missing one keeps its old mapped name (ops#72)
    auto shadows = ExternalGeometry.getShadowSubs();
    auto itShadow = shadows.begin();
    // the types stay parallel to the links (ops#140)
    std::vector<long> types;
    std::vector<int> oldEntries;
    int entry = -1;
    for (const auto& i : externalGeoRef) {
        ++entry;
        if (detached.count(i) == 0U) {
            ++itObj;
            ++itSub;
            ++itShadow;
            types.push_back(externalType(entry));
            oldEntries.push_back(entry);
            continue;
        }

        itObj = objs.erase(itObj);
        itSub = subs.erase(itSub);
        itShadow = shadows.erase(itShadow);
        auto& refs = externalGeoRefMap[i];
        for (long id : refs) {
            auto it = externalGeoMap.find(id);
            if (it!=externalGeoMap.end()) {
                auto geo = ExternalGeo[it->second];
                ExternalGeometryFacade::getFacade(geo)->setRef(std::string());
                ExternalGeometryFacade::getFacade(geo)->setSource(std::string());
            }
        }
        refs.clear();
    }
    auto pending = pendingTypeRepair();
    types.insert(types.end(), pending.begin(), pending.end());
    Base::StateLocker lock(externalLinksWithTypes, true);
    if (ExternalTypes.getValues() != types) {
        ExternalTypes.setValues(types);
    }
    ExternalGeometry.setValues(std::move(objs), std::move(subs), std::move(shadows), oldEntries);
}

void SketchObject::onExternalGeometryChanged()
{
    auto doc = getDocument();

    if (doc && doc->isPerformingTransaction()) {
        setStatus(App::PendingTransactionUpdate, true);
    }

    if(!isRestoring()) {
        const auto oldRefs = externalGeoRef;
        // must wait till onDocumentRestored() when shadow references are
        // fully restored
        updateGeometryRefs();

        // The sketch's own paths set the types with the links (externalLinksWithTypes). A path
        // outside it that drops links (PropertyLinkSubList::breakLink, when a linked object is
        // deleted) leaves their types behind: drop them too, keeping the remaining links' types
        // in order (ops#140). A list shorter than the old links was saved by paths that appended
        // links without types (projections); entries after the old links wait for the repair
        // on open and stay after them.
        auto types = ExternalTypes.getValues();
        if (!externalLinksWithTypes && !(doc && doc->isPerformingTransaction())
            && externalGeoRef.size() < oldRefs.size()) {
            std::vector<long> pending;
            if (externalTypeRepairPending && types.size() > oldRefs.size()) {
                pending.assign(types.begin() + static_cast<std::ptrdiff_t>(oldRefs.size()),
                               types.end());
            }
            types.resize(oldRefs.size(), static_cast<long>(ExtType::Projection));
            std::vector<long> kept;
            std::size_t next = 0;
            for (std::size_t i = 0; i < oldRefs.size() && next < externalGeoRef.size(); ++i) {
                if (oldRefs[i] == externalGeoRef[next]) {
                    kept.push_back(types[i]);
                    ++next;
                }
            }
            if (next == externalGeoRef.size()) {
                kept.insert(kept.end(), pending.begin(), pending.end());
                if (kept != ExternalTypes.getValues()) {
                    ExternalTypes.setValues(kept);
                }
            }
            else {
                FC_WARN("External links of " << getFullName()
                        << " changed beyond a removal; their types are left as they are");
            }
        }
        else if (!externalLinksWithTypes && !(doc && doc->isPerformingTransaction())
                 && externalGeoRef.size() > oldRefs.size() && externalTypeRepairPending
                 && types.size() > oldRefs.size()) {
            if (std::equal(oldRefs.begin(), oldRefs.end(), externalGeoRef.begin())) {
                // links appended outside the sketch while entries wait for the repair: the new
                // links are projections, before those entries, which would otherwise be read as
                // the new links' types (the mark builds nothing) (ops#237)
                types.insert(types.begin() + static_cast<std::ptrdiff_t>(oldRefs.size()),
                             externalGeoRef.size() - oldRefs.size(),
                             static_cast<long>(ExtType::Projection));
                ExternalTypes.setValues(types);
            }
            else {
                FC_WARN("External links of " << getFullName() << " changed beyond an append "
                        << "while their types wait for a repair; their types are left as they "
                        << "are, and links past the old ones can read a pending entry");
            }
        }
        signalElementsChanged();
    }
}

void SketchObject::onPlacementChanged()
{
    if (ExternalGeometry.getSize() > 0) {
        touch();
    }
}

void SketchObject::onExpressionEngineChanged()
{
    auto doc = getDocument();

    if (!isRestoring() && doc && !doc->isPerformingTransaction() && noRecomputes
        && !managedoperation) {
        // if we do not have a recompute, the sketch must be solved to
        // update the DoF of the solver, constraints and UI
        try {
            auto res = ExpressionEngine.execute();
            if (res) {
                FC_ERR("Failed to recompute " << ExpressionEngine.getFullName() << ": "
                       << res->Why);  // NOLINT
                delete res;
            }
        } catch (Base::Exception &e) {
            e.reportException();
            FC_ERR("Failed to recompute " << ExpressionEngine.getFullName() << ": "
                   << e.what());  // NOLINT
        }
        solve();
    }
}

void SketchObject::onAttachmentSupportChanged()
{
    // make sure not to change anything while restoring this object
    if (isRestoring()) {
        return;
    }

    // if support face has changed then clear the external geometry
    delConstraintsToExternal();
    for (int i=0; i < getExternalGeometryCount(); i++) {
        delExternal(0);
    }
    rebuildExternalGeometry();
}

void SketchObject::onUpdateElementReference(const App::Property *prop)
{
    if(prop == &ExternalGeometry) {
        updateGeoRef = true;
        // Must call updateGeometryRefs() now to avoid the case of recursive
        // property change (e.g. temporary object removal in SubShapeBinder)
        // afterwards causing assertion failure, although this may mean extra
        // call of updateGeometryRefs() later in onChange().
        updateGeometryRefs();
        signalElementsChanged();
    }
}

// FreeCAD-CH (ops#1557, notes/sketcher-held-as-saved-1557.md): a sketch whose drawing misses some of its
// constraints, because a release before left them out with a warning, stays as it came until something
// it depends on changes. Without this the first recompute of a saved file applied them, and a figure
// whose corner had lost its tie took the features after it along (MANDATE R3: never silently).
namespace
{
/// where a curve lies and how large it is
std::vector<Base::Vector3d> placeAndSizeOf(const Part::Geometry* geo)
{
    std::vector<Base::Vector3d> place = placeOf(geo);
    if (const auto* circle = freecad_cast<const Part::GeomCircle*>(geo)) {
        place.emplace_back(circle->getRadius(), 0, 0);
    }
    else if (const auto* ellipse = freecad_cast<const Part::GeomEllipse*>(geo)) {
        place.push_back(ellipse->getMajorAxisDir() * ellipse->getMajorRadius());
        place.emplace_back(ellipse->getMinorRadius(), 0, 0);
    }
    else if (const auto* arc = freecad_cast<const Part::GeomArcOfEllipse*>(geo)) {
        place.push_back(arc->getMajorAxisDir() * arc->getMajorRadius());
        place.emplace_back(arc->getMinorRadius(), 0, 0);
    }
    else if (const auto* spline = freecad_cast<const Part::GeomBSplineCurve*>(geo)) {
        const std::vector<Base::Vector3d> poles = spline->getPoles();
        place.insert(place.end(), poles.begin(), poles.end());
        for (const double weight : spline->getWeights()) {
            place.emplace_back(weight, 0, 0);
        }
        for (const double knot : spline->getKnots()) {
            place.emplace_back(knot, 0, 0);
        }
    }
    return place;
}

bool samePoints(const std::vector<Base::Vector3d>& a, const std::vector<Base::Vector3d>& b, double within = 1e-7)
{
    return std::equal(a.begin(), a.end(), b.begin(), b.end(),
                      [within](const Base::Vector3d& p, const Base::Vector3d& q) {
                          return (p - q).Length() < within;  // false for NaN
                      });
}

bool savedTouched(const App::DocumentObject* obj)
{
    const auto touches = App::restoreTouchesOf(obj->getDocument());
    return std::any_of(touches.begin(), touches.end(), [obj](const auto& touch) {
        return touch.second == "saved touched" && touch.first == obj->getNameInDocument();
    });
}
}  // namespace

bool SketchObject::SolveInputs::isSame(const SolveInputs& other) const
{
    // the same value written another way is a double next to it. NaN equals nothing: a change
    const auto sameValue = [](double a, double b) {
        return a == b || std::abs(a - b) <= 1e-9 * std::max({1e-3, std::abs(a), std::abs(b)});
    };
    return what == other.what && texts == other.texts
        && std::equal(values.begin(), values.end(), other.values.begin(), other.values.end(), sameValue)
        && std::equal(outside.begin(), outside.end(), other.outside.begin(), other.outside.end(),
                      [&](const auto& a, const auto& b) {
                          const auto& [kind, place] = a.second;
                          const auto& [otherKind, otherPlace] = b.second;
                          return a.first == b.first && kind == otherKind
                              && samePoints(place, otherPlace);
                      });
}

bool SketchObject::liesTheSame(const std::vector<Part::Geometry*>& a, const std::vector<Part::Geometry*>& b,
                               double within)
{
    return std::equal(a.begin(), a.end(), b.begin(), b.end(),
                      [within](const Part::Geometry* one, const Part::Geometry* other) {
                          return one->getTypeId() == other->getTypeId()
                              && samePoints(placeAndSizeOf(one), placeAndSizeOf(other), within);
                      });
}

SketchObject::SolveInputs SketchObject::solveInputs(bool withSides) const
{
    SolveInputs inputs;
    inputs.what.reserve(12 * Constraints.getSize());
    inputs.values.reserve(Constraints.getSize());
    for (const Constraint* c : Constraints.getValues()) {
        if (!c->isDriving || !c->isActive) {
            continue;  // no rule; one switched on or off changes the list
        }
        const long side = withSides ? static_cast<long>(c->Orientation.toUnderlyingType()) : 0;
        inputs.what.insert(inputs.what.end(),
                           {static_cast<long>(c->Type), side, static_cast<long>(c->AlignmentType),
                            static_cast<long>(c->InternalAlignmentIndex),
                            static_cast<long>(c->getElementsSize())});
        for (std::size_t i = 0; i < c->getElementsSize(); ++i) {
            const int geoId = c->getGeoId(i);
            inputs.what.push_back(geoId);
            inputs.what.push_back(c->getPosIdAsInt(i));
            if (geoId == GeoEnum::GeoUndef || geoId > GeoEnum::RefExt) {
                continue;
            }
            if (const Part::Geometry* geo = getGeometry(geoId)) {
                // the facade throws without them; the GeoId is no Id, those are positive
                const bool hasId = geo->hasExtension(SketchGeometryExtension::getClassTypeId())
                    && geo->hasExtension(ExternalGeometryExtension::getClassTypeId());
                const long id = hasId ? ExternalGeometryFacade::getFacade(geo)->getId() : geoId;
                inputs.what.push_back(id);
                if (!inputs.outside.contains(id)) {
                    inputs.outside.try_emplace(
                        id, geo->getTypeId().getName(), placeAndSizeOf(geo));
                }
            }
        }
        const bool hasValue = c->isDimensional() || c->Type == Tangent || c->Type == Perpendicular;
        const double value = hasValue ? c->getValue() : 0.0;
        inputs.values.push_back(c->Type == Tangent && !withSides ? std::abs(value) : value);
        if (c->Type == Text) {
            inputs.texts.push_back(c->MetaData);
        }
    }
    return inputs;
}

bool SketchObject::inputsAreSettled()
{
    if (!settledInputs) {
        return false;
    }
    if (!settledInputs->isSame(solveInputs())) {
        settledInputs.reset();
        return false;
    }
    return true;
}

// FreeCAD-CH (ops#1551, notes/sketcher-value-typed-back-1551.md): the solver starts from the figure as it
// is and writes its answer over it. So a value changed and typed back starts from the edited figure and
// can end on the other of two answers, or with a free part moved, though every constraint holds: a model
// that differs from the first one, without a message. A sketch remembers the figures it had, with the
// inputs each belongs to. When those return, the solve starts from the figure, and when it is a solution
// it is written back to the bit, for the features after the sketch to get the input they had.
namespace
{
std::vector<Base::Vector3d> pointsOf(const Base::Placement& placement)
{
    std::vector<Base::Vector3d> points;
    for (const Base::Vector3d& at : {Base::Vector3d(), Base::Vector3d(1, 0, 0), Base::Vector3d(0, 1, 0)}) {
        Base::Vector3d moved;
        placement.multVec(at, moved);
        points.push_back(moved);
    }
    return points;
}

/// Whether two records of a used line (getEndNames: "<start>;<end>;+z") say that its source was turned
/// over: seen from another side, or the line's ends exchanged. Unknown names say nothing
bool saysTurnedOver(const std::string& a, const std::string& b)
{
    const auto partsOf = [](const std::string& names) {
        const std::size_t first = names.find(';');
        const std::size_t last = names.rfind(';');
        return first == std::string::npos || first == last
            ? std::array<std::string, 3> {}
            : std::array<std::string, 3> {names.substr(0, first),
                                          names.substr(first + 1, last - first - 1),
                                          names.substr(last + 1)};
    };
    const auto one = partsOf(a);
    const auto other = partsOf(b);
    if (one[2].empty() || other[2].empty()) {
        return false;
    }
    return one[2] != other[2] || (one[0] == other[1] && one[1] == other[0]);
}

/// Whether the same sides are marked as left behind by a source that turned over (ops#1574)
bool sameLeftBehind(const std::vector<TurnedMark>& a, const std::vector<TurnedMark>& b)
{
    return std::ranges::equal(a, b, {}, &TurnedMark::left, &TurnedMark::left);
}

void addToHash(std::uint64_t& hash, double value)
{
    const double plain = value + 0.0;  // -0 is 0
    std::uint64_t bits = 0;
    std::memcpy(&bits, &plain, sizeof(bits));
    hash = (hash ^ bits) * 1099511628211ULL;
    hash ^= hash >> 32;
}

void addToHash(std::uint64_t& hash, const Base::Vector3d& point)
{
    addToHash(hash, point.x);
    addToHash(hash, point.y);
    addToHash(hash, point.z);
}

/// GeometryFacade::getId() without the facade: every solve asks this of every curve
long idOf(const Part::Geometry* geo)
{
    if (!geo->hasExtension(SketchGeometryExtension::getClassTypeId())) {
        return GeometryFacade::getId(geo);
    }
    const auto extension = geo->getExtension(SketchGeometryExtension::getClassTypeId()).lock();
    return static_cast<const SketchGeometryExtension*>(extension.get())->getId();
}
}  // namespace

bool SketchObject::FigureState::hasSameInputs(const FigureState& other) const
{
    return samePoints(frame, other.frame) && inputs.isSame(other.inputs)
        && std::ranges::none_of(seenFrom, [&](const auto& line) {
               const auto it = other.seenFrom.find(line.first);
               return it != other.seenFrom.end() && saysTurnedOver(line.second, it->second);
           })
        && std::ranges::none_of(placedAt, [&](const auto& source) {
               const auto it = other.placedAt.find(source.first);
               return it != other.placedAt.end() && !samePoints(source.second, it->second);
           });
}

SketchObject::FigureState SketchObject::figureStateNow() const
{
    FigureState state;
    readDrawing(state);
    readInputs(state);
    return state;
}

void SketchObject::readInputs(FigureState& state) const
{
    state.inputs = solveInputs(/*withSides*/ false);  // the sides return with the figure
    state.frame = pointsOf(Placement.getValue());
    std::set<std::string> usedLinks;
    for (const Part::Geometry* geo : ExternalGeo.getValues()) {
        const auto facade = ExternalGeometryFacade::getFacade(geo);
        if (!state.inputs.outside.contains(facade->getId())) {
            continue;
        }
        usedLinks.insert(facade->getRef());
        if (!facade->getEndNames().empty()) {
            state.seenFrom.emplace(facade->getId(), facade->getEndNames());
        }
    }
    const std::vector<App::DocumentObject*>& sources = ExternalGeometry.getValues();
    for (std::size_t i = 0; i < sources.size() && i < externalGeoRef.size(); ++i) {
        const auto* source = freecad_cast<const App::GeoFeature*>(sources[i]);
        if (source && usedLinks.contains(externalGeoRef[i])) {
            state.placedAt.emplace(externalGeoRef[i], pointsOf(source->Placement.getValue()));
        }
    }
}

void SketchObject::readDrawing(FigureState& state) const
{
    const std::size_t count = Constraints.getSize();
    state.structure.reserve(12 * count + 2 * Geometry.getSize());
    state.sides.reserve(count);
    state.senses.reserve(count);
    state.turned.reserve(count);
    for (const Constraint* c : Constraints.getValues()) {
        state.structure.insert(state.structure.end(),
                               {static_cast<long>(c->Type), static_cast<long>(c->isDriving),
                                static_cast<long>(c->isActive), static_cast<long>(c->AlignmentType),
                                static_cast<long>(c->InternalAlignmentIndex),
                                static_cast<long>(c->getElementsSize())});
        for (std::size_t i = 0; i < c->getElementsSize(); ++i) {
            state.structure.push_back(c->getGeoId(i));
            state.structure.push_back(c->getPosIdAsInt(i));
        }
        state.sides.push_back(c->Orientation.getFlags());
        state.senses.push_back(c->Type == Tangent ? c->getValue() : 0.0);
        state.turned.push_back(c->turned);
    }
    state.figure = 1469598103934665603ULL;
    for (const Part::Geometry* geo : getInternalGeometry()) {
        state.structure.push_back(idOf(geo));
        state.structure.push_back(static_cast<long>(geo->getTypeId().getKey()));
        if (geo->is<Part::GeomLineSegment>()) {  // most curves: the same points without a list
            const auto* line = static_cast<const Part::GeomLineSegment*>(geo);
            addToHash(state.figure, line->getStartPoint());
            addToHash(state.figure, line->getEndPoint());
            continue;
        }
        for (const Base::Vector3d& point : placeAndSizeOf(geo)) {
            addToHash(state.figure, point);
        }
    }
    state.heldAsSaved = settledInputs.has_value();
}

bool SketchObject::liesAsIn(const RememberedFigure& figure) const
{
    std::vector<Part::Geometry*> curves;
    for (const auto& geo : figure.geometry) {
        curves.push_back(geo.get());
    }
    return liesTheSame(getInternalGeometry(), curves);
}

void SketchObject::writeFigure(const std::vector<std::unique_ptr<Part::Geometry>>& figure,
                               const FigureState& state)
{
    Base::StateLocker lock(managedoperation, true);
    std::vector<Part::Geometry*> curves;
    const std::vector<Part::Geometry*>& now = getInternalGeometry();
    for (std::size_t i = 0; i < figure.size() && i < now.size(); ++i) {
        Part::Geometry* curve = figure[i]->clone();
        for (const auto& kept : now[i]->getExtensions()) {
            if (const auto extension = kept.lock()) {
                curve->setExtension(extension->copy());
            }
        }
        curves.push_back(curve);
    }
    Part::PropertyGeometryList values;
    values.setValues(std::move(curves));
    Geometry.moveValues(std::move(values));

    std::map<const Constraint*, std::size_t> indices;
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    for (std::size_t i = 0; i < constraints.size() && i < state.sides.size(); ++i) {
        indices.emplace(constraints[i], i);
    }
    Constraints.changeOrientations([&](const Constraint& c) {
        const auto it = indices.find(&c);
        return it == indices.end() ? c.Orientation : ConstraintOrientation(state.sides[it->second]);
    }, [&](const Constraint& c) {
        const auto it = indices.find(&c);
        return it == indices.end() || c.Type != Tangent ? c.getValue() : state.senses[it->second];
    });
    Constraints.changeTurned([&](const Constraint& c) {
        const auto it = indices.find(&c);
        return it == indices.end() ? c.turned : state.turned[it->second];
    });
}

void SketchObject::noteFigure(bool clean)
{
    FigureState now = figureStateNow();
    now.returned = figureReturned;
    now.clean = clean && std::ranges::none_of(ExternalGeo.getValues(), [&](const Part::Geometry* geo) {
        const auto facade = ExternalGeometryFacade::getFacade(geo);
        return facade->testFlag(ExternalGeometryExtension::Missing)
            && now.inputs.outside.contains(facade->getId());
    });
    if (now.clean && !now.returned) {
        // the same inputs left another figure: the remembered one is not theirs any more
        std::erase_if(figures, [&](const RememberedFigure& one) {
            return one.state.hasSameInputs(now) && !liesAsIn(one);
        });
    }
    standing = std::move(now);
}

void SketchObject::noteSolvedFigure()
{
    noteFigure(lastSolveAccepted && (!lastSolvedAroundConflict || lastSolveHeld));
}

void SketchObject::forgetFiguresIfEdited(const FigureState& now)
{
    if (!standing) {
        return;
    }
    if (now.structure == standing->structure && now.sides == standing->sides
        && now.senses == standing->senses && now.figure == standing->figure) {
        for (std::size_t i = 0; i < now.turned.size() && i < standing->turned.size(); ++i) {
            if (standing->turned[i].isSet && !now.turned[i].isSet) {
                for (RememberedFigure& one : figures) {
                    one.state.turned[i] = {};
                }
            }
        }
        standing->turned = now.turned;
        return;
    }
    figures.clear();
    standing.reset();
}

bool SketchObject::returnToFigure(FigureState now)
{
    if (!standing) {
        return false;
    }
    if (now.structure != standing->structure || now.figure != standing->figure) {
        figures.clear();  // changed since execute() asked
        standing.reset();
        return false;
    }
    readInputs(now);
    const auto ofInputs = [this](const FigureState& state) {
        return std::ranges::find_if(figures, [&](const RememberedFigure& one) {
            return one.state.hasSameInputs(state);
        });
    };
    if (standing->clean) {
        if (standing->hasSameInputs(now)) {
            if (now.sides != standing->sides || now.senses != standing->senses) {
                figures.clear();  // the used geometry turned a side: more changed than the inputs say
                return false;
            }
            if (!standing->returned || (standing->heldAsSaved && !settledInputs)) {
                return false;  // nothing returns, or a value set again: an edit (ops#1557)
            }
            if (const auto known = ofInputs(now); known != figures.end()) {
                // it stays, and so do its marks as they are: an undo can have changed them
                known->state.turned = now.turned;
            }
        }
        else if (const auto known = ofInputs(*standing); known != figures.end()) {
            known->state.turned = standing->turned;
        }
        else {
            RememberedFigure left;
            left.state = *standing;
            left.geometry = copiesOf(getInternalGeometry());
            left.values = constraintValues();
            if (figures.size() >= maxFigures) {
                // not the one that is wanted now
                figures.erase(figures.begin() + (figures[1].state.hasSameInputs(now) ? 2 : 1));
            }
            figures.push_back(std::move(left));
        }
    }
    // a constraint just added, or a solve that is told how to go: as drawn
    if (pendingNewcomer >= 0 || pendingHeldTangents != Sketch::HeldTangents::UnlessMet
        || pendingPastHalfTurn || pendingSweepsMayPass) {
        return false;
    }
    const auto found = ofInputs(now);
    if (found == figures.end()) {
        return false;
    }
    // The source turned over since, or back, where the inputs don't tell: the figure's marks would take
    // away a mark the user has not seen to, or bring one back (ops#1574)
    if (!sameLeftBehind(found->state.turned, now.turned)) {
        return false;
    }
    if (solveFromFigure(*found)) {
        return true;
    }
    figures.erase(found);  // no solution any more: not to be tried at every recompute
    return false;
}

std::vector<double> SketchObject::constraintValues() const
{
    std::vector<double> values;
    for (const Constraint* c : Constraints.getValues()) {
        values.push_back(c->getValue());
    }
    return values;
}

void SketchObject::writeReferences(const std::vector<double>& values)
{
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    for (std::size_t i = 0; i < constraints.size() && i < values.size(); ++i) {
        if (!constraints[i]->isDriving) {
            constraints[i]->setValue(values[i]);
        }
    }
}

bool SketchObject::solveFromFigure(const RememberedFigure& figure)
{
    // all that a refused attempt has to leave as it was
    const GeometryCopies drawn = copiesOf(getInternalGeometry());
    const std::vector<double> values = constraintValues();
    const FigureState before = figureStateNow();
    auto externals = std::exchange(externalsBeforeRebuild, {});
    const auto datums = lastSolvedDatums;
    const auto fileDatums = savedDatums;
    const WalkStart walk = walkStart;
    const auto settled = settledInputs;
    const auto notes = turnedNow;
    const bool aroundConflict = lastSolvedAroundConflict;
    const bool held = lastSolveHeld;
    const bool fullyConstrained = FullyConstrained.getValue();

    bool solved = false;
    try {
        writeFigure(figure.geometry, figure.state);
        // no dimension was changed from this figure: nothing to ramp, to keep or to turn
        lastSolvedDatums.clear();
        walkStart = {};
        noteSavedDatums();
        settledInputs = figure.state.heldAsSaved ? std::optional(solveInputs()) : std::nullopt;
        solved = solveAsDrawn(true) == 0
            && (!lastSolvedAroundConflict || (figure.state.heldAsSaved && lastSolveHeld))
            && liesAsIn(figure);
        if (solved) {
            writeFigure(figure.geometry, figure.state);
            writeReferences(figure.values);
        }
    }
    catch (const Base::Exception& e) {
        Base::Console().log("%s: %s\n", getFullLabel().c_str(), e.what());
        solved = false;
    }
    catch (...) {
        solved = false;  // whatever it was: today's path meets it too, from the figure as drawn
    }
    if (solved) {
        Base::Console().log("%s: the values are back, and so is the figure they had\n",
                            getFullLabel().c_str());
        return true;
    }
    writeFigure(drawn, before);
    writeReferences(values);
    externalsBeforeRebuild = std::move(externals);
    lastSolvedDatums = datums;
    savedDatums = fileDatums;
    walkStart = walk;
    settledInputs = settled;
    turnedNow = notes;
    lastSolvedAroundConflict = aroundConflict;
    lastSolveHeld = held;
    FullyConstrained.setValue(fullyConstrained);
    return false;
}

bool SketchObject::isStandingFigure() const
{
    if (!standing) {
        return false;
    }
    const FigureState now = figureStateNow();
    return now.structure == standing->structure && now.sides == standing->sides
        && now.senses == standing->senses && now.figure == standing->figure && sameLeftBehind(now.turned, standing->turned)
        && std::ranges::equal(now.turned, standing->turned, {}, &TurnedMark::isSet, &TurnedMark::isSet)
        && standing->hasSameInputs(now);
}

void SketchObject::onUndoRedoFinished()
{
    // upon undo/redo, PropertyConstraintList does not have updated valid geometry keys, which
    // results in empty constraint lists when using getValues
    //
    // FreeCAD-CH (ops#1576): the links come back before their records, and the geometry in its own
    // turn: which geometry is whose is known only now
    updateGeometryRefs();

    // The sketch will also have invalid vertex indices, requiring a call to rebuildVertexIndex
    //
    // Historically this was "solved" by issuing a recompute, which is absolutely unnecessary and
    // prevents solve() from working before such a recompute in case it is redoing an operation with
    // invalid data.
    Constraints.checkConstraintIndices(getHighestCurveIndex(), -getExternalGeometryCount());
    // An undone mark never lowers the IDs given (ops#526 D2)
    geoLastId = std::max<long>(geoLastId, _GeoLastId.getValue());
    syncGeoLastId();

    // FreeCAD-CH (ops#237 Q5): undo/redo restores ExternalTypes, with the entries after the links'
    // types that wait for a repair, but not which links wait (a deciding rebuild undone left them
    // decided, and the next rebuild with their element back kept the type at the index). Each
    // link whose saved geometry is missing waits again, as on a later open: a full rebuild
    // matches it with that geometry once its element is back. So does one with no saved
    // geometry, which the open can't decide either (PR 253 review L3), and one whose geometry was
    // built from a guess (TypeGuessed, ops#287) or saved geometry an open couldn't tell the type
    // from (TypeUndecided, PR 277 round 7): it still waits, and keeps the flag
    externalTypeRepairPending = ExternalTypes.getSize() > ExternalGeometry.getSize();
    undecidedTypeKeys.clear();
    if (externalTypeRepairPending) {
        for (const auto& key : externalGeoRef) {
            bool saved = false;
            bool missing = false;
            bool guessed = false;
            auto refs = externalGeoRefMap.find(key);
            if (refs != externalGeoRefMap.end()) {
                for (long id : refs->second) {
                    auto it = externalGeoMap.find(id);
                    if (it != externalGeoMap.end()) {
                        saved = true;
                        auto egf = ExternalGeometryFacade::getFacade(ExternalGeo[it->second]);
                        missing = missing || egf->testFlag(ExternalGeometryExtension::Missing);
                        guessed = guessed || egf->testFlag(ExternalGeometryExtension::TypeGuessed)
                            || egf->testFlag(ExternalGeometryExtension::TypeUndecided);
                    }
                }
            }
            if (!saved || missing || guessed) {
                undecidedTypeKeys.insert(key);
            }
        }
    }
    // FreeCAD-CH (PR 277 round 8): and every link whose geometry says it waits, a dropped link's
    // too (its geometry remains), with the mark in the restored list or not: the flags are the
    // truth, and a link that lost its key would be formed again as decided, its flags cleared
    for (const auto& ref : waitingTypeRefs(ExternalGeo.getValues())) {
        undecidedTypeKeys.insert(ref);
        externalTypeRepairPending = true;
    }

    acceptGeometry();
    // FreeCAD-CH (ops#1455): a drag that moved nothing is given up: no source was read in that step
    const bool stands = isStandingFigure();
    const bool idle = stepMovedNothing && stands;
    if (!idle) {
        // FreeCAD-CH (ops#1455 1b): the frames recorded belong to the state undone; an undo can
        // leave ExternalGeo bit-identical (a line on the turn-over's axis), so drop them. The
        // trusted Ids stay: a link distrusted before the undo stays so after it; a frame seen stays
        // evidence only while the sides it was seen with are all still there (the rebuild checks it)
        externalFrameRecords.clear();
        // FreeCAD-CH (ops#1570): the step that lost a link's trust is redone, and its state has none
        std::erase_if(trustedByUndo, [this](const auto& entry) {
            const bool redone = getDocument()->getAvailableRedos() < entry.second;
            if (redone) {
                trustedExternalIds.erase(entry.first);
            }
            return redone;
        });
        settledInputs = solveInputs();  // FreeCAD-CH (ops#1557): this state came back as it was
    }
    synchroniseGeometryState();
    // FreeCAD-CH (ops#1523): the values last solved are of the step undone: this state's own count, as on
    // opening a file, or a width that comes back in conflict looks edited and turns a line
    lastSolvedDatums.clear();
    walkStart = {};
    noteSavedDatums();
    {
        Base::StateLocker pausing(figuresPaused, true);
        solve();
    }
    // FreeCAD-CH (ops#1551): back in a figure that is remembered, or in one without a past. Or still in
    // the one it stood in, the step undone having changed none of it: its past is the same (ops#1455)
    const bool returnedBefore = stands && standing->returned;
    const FigureState now = figureStateNow();
    const bool known = std::ranges::any_of(figures, [&](const RememberedFigure& one) {
        return one.state.structure == now.structure && one.state.sides == now.sides
            && one.state.hasSameInputs(now) && liesAsIn(one);
    });
    if (!known && !stands) {
        figures.clear();
    }
    figureReturned = known || returnedBefore;
    noteSolvedFigure();
    if (idle) {
        return;
    }
    for (auto& [ref, seen] : externalFramesSeen) {
        seen.undone = true;  // what is armed below is of this state
    }
    // FreeCAD-CH (ops#1570): the frames this state was built from, or the next rebuild can't tell a
    // source that turns over from one that turns
    armExternalLineage(/*afterUndo*/ true);
}

void SketchObject::synchroniseGeometryState()
{
    if (Constraints.isWithheld()) {
        // FreeCAD-CH (ops#1525): read as none, they would take the block and the internal
        // alignment off every geometry
        return;
    }
    const std::vector<Part::Geometry*>& vals = getInternalGeometry();

    for (size_t i = 0; i < vals.size(); i++) {
        auto gf = GeometryFacade::getFacade(vals[i]);

        auto facadeInternalAlignment = gf->getInternalType();
        auto facadeBlockedState = gf->getBlocked();

        Sketcher::InternalType::InternalType constraintInternalAlignment = InternalType::None;
        bool constraintBlockedState = false;

        for (auto cstr : Constraints.getValues()) {
            if (cstr->First == int(i)) {
                getInternalTypeState(cstr, constraintInternalAlignment);
                getBlockedState(cstr, constraintBlockedState);
            }
        }

        if (constraintInternalAlignment != facadeInternalAlignment)
            gf->setInternalType(constraintInternalAlignment);

        if (constraintBlockedState != facadeBlockedState)
            gf->setBlocked(constraintBlockedState);
    }
}

namespace
{

// FreeCAD-CH (ops#1525): the sketches whose constraints an open withholds, by document: named in
// one line when its restore ends
std::map<std::string, std::vector<std::string>> withheldAtOpen;

void warnOfWithheldConstraints(const std::string& document, const std::vector<std::string>& sketches)
{
    std::string list;
    for (const auto& sketch : sketches) {
        list += (list.empty() ? "" : ", ") + sketch;
    }
    Base::Console().userWarning(
        document,
        "Constraints on missing geometry in %s: kept, but none of the sketch's constraints apply "
        "until it is repaired (Validate Sketch)\n",
        list.c_str()
    );
}

void reportWithheldConstraints(const SketchObject* sketch)
{
    const auto* doc = sketch->getDocument();
    const std::string label = sketch->Label.getStrValue();
    if (!doc->testStatus(App::Document::Restoring) || doc->testStatus(App::Document::Importing)) {
        warnOfWithheldConstraints(doc->getName(), {label});  // no end of a restore follows
        return;
    }
    static auto started = App::GetApplication().signalStartRestoreDocument.connect(
        [](const App::Document& restoring) { withheldAtOpen.erase(restoring.getName()); }
    );
    static auto finished = App::GetApplication().signalFinishRestoreDocument.connect(
        [](const App::Document& restored) {
            auto it = withheldAtOpen.find(restored.getName());
            if (it != withheldAtOpen.end()) {
                warnOfWithheldConstraints(it->first, it->second);
                withheldAtOpen.erase(it);
            }
        }
    );
    (void)started;
    (void)finished;
    withheldAtOpen[doc->getName()].push_back(label);
}

}  // namespace

void SketchObject::onDocumentRestored()
{
    try {
        onSketchRestore();
        if (Constraints.isWithheld()) {
            reportWithheldConstraints(this);
        }
        geoLastId = std::max<long>(geoLastId, _GeoLastId.getValue());
        // FreeCAD-CH (ops#1455 option B): the links whose saved lineage still holds
        armExternalLineage();
        Part::Part2DObject::onDocumentRestored();
        noteSavedDatums();
        // Built in other frames: saved before ops#331 (the source in another container read as
        // if in this one), or a source moved without a recompute. Queued, so the GUI asks for a
        // recompute (a touch would be purged when the restore ends)
        if (externalFramesChanged(/*restored*/ true)) {
            getDocument()->addRecomputeObject(this);
        }
        // FreeCAD-CH (ops#1557): saved touched or failed, an edit still waits for its recompute
        const bool settled = !isError() && !savedTouched(this);
        if (settled) {
            settledInputs = solveInputs();
        }
        // FreeCAD-CH (ops#1551): the first figure to come back to is the file's
        figures.clear();
        if (!Constraints.isWithheld()) {
            noteFigure(settled);
        }
    }
    catch (...) {
    }
}

void SketchObject::restoreFinished()
{
    App::DocumentObject::restoreFinished();
    onSketchRestore();
}

void SketchObject::onSketchRestore()
{
    try {
        migrateSketch();

        updateGeometryRefs();

        fixMissingAxisInExternalGeo();

        if(ExternalGeo.getSize()<=2) {
            // no saved geometry to repair a type list saved before ops#140 from: each link reads
            // the type at its index
            const auto& types = ExternalTypes.getValues();
            const auto links = static_cast<std::size_t>(ExternalGeometry.getSize());
            if (links > 0 && types.size() > links
                && std::all_of(types.begin() + static_cast<std::ptrdiff_t>(links),
                               types.end(),
                               [](long type) { return type == pendingTypeRepairMark; })) {
                // FreeCAD-CH (ops#237, PR 262 review L1): past the links only the mark of a
                // repair an earlier open left pending. Without saved geometry no link can be
                // told, so each waits, as after an undo (onUndoRedoFinished): the mark stays
                // through edits, and a link appended outside the sketch is a projection
                externalTypeRepairPending = true;
                undecidedTypeKeys.clear();
                undecidedTypeKeys.insert(externalGeoRef.begin(), externalGeoRef.end());
                FC_WARN("External link types of " << getFullName() << " wait for a repair an "
                        << "earlier open left pending, but the file holds no saved geometry to "
                        << "finish it; each link reads the type at its index, which can be "
                        << "another link's");
            }
            else if (links > 0 && types.size() > links) {
                FC_WARN("External link types of " << getFullName() << " were saved before "
                        << "ops#140 without their geometry; they are read by index");
            }
            for(auto &key : externalGeoRef) {
                long id = getDocument()->getStringHasher()->getID(key.c_str()).value();
                if(geoLastId < id)
                    geoLastId = id;
                externalGeoRefMap[key].push_back(id);
            }
            rebuildExternalGeometry();
            if(ExternalGeometry.getSize()+2!=ExternalGeo.getSize())
                FC_WARN("Failed to restore some external geometry in " << getFullName());
        }else {
            acceptGeometry();
            // a type list saved before ops#140 gets each link's own type back, from the saved
            // geometries, before anything reads it by index
            if (ExternalTypes.getSize() > ExternalGeometry.getSize()) {
                // its own try, so the rest of the restore (orientations, geometry state, solve)
                // still runs (ops#237). A failure puts the list back as saved and keeps its extra
                // entries pending, so they survive edits and a save, and the next open repairs
                // again; until then each link reads the type at its index.
                const auto savedTypes = ExternalTypes.getValues();
                auto failed = [&](const std::string& why) {
                    FC_ERR("Failed to repair the external link types of "
                           << getFullName() << " (" << why << "); each link it was to "
                           << "decide waits for its type and reads the type at its index, "
                           << "which can be another link's. Geometry rebuilt meanwhile is "
                           << "marked as built from a guess; the next open repairs the others "
                           << "again");
                    if (ExternalTypes.getValues() != savedTypes) {
                        ExternalTypes.setValues(savedTypes);
                    }
                    // the links the repair would have decided wait: a full rebuild before the
                    // next open builds each from the type at its index and flags it, so the open
                    // doesn't take that geometry as evidence of the type (PR 277 review L2,
                    // verification 2). On a first open (no mark saved) that is every link, as
                    // without saved geometry above; on a later open only those whose saved
                    // geometry is absent, missing or flagged, as after an undo
                    // (onUndoRedoFinished): an earlier open decided the others (verification 2.6)
                    const auto links = static_cast<std::size_t>(ExternalGeometry.getSize());
                    const bool laterOpen = savedTypes.size() > links
                        && std::find(savedTypes.begin() + static_cast<std::ptrdiff_t>(links),
                                     savedTypes.end(), pendingTypeRepairMark)
                            != savedTypes.end();
                    externalTypeRepairPending = true;
                    undecidedTypeKeys.clear();
                    for (const auto& key : externalGeoRef) {
                        bool saved = false;
                        bool missing = false;
                        bool guessed = false;
                        auto refs = externalGeoRefMap.find(key);
                        if (laterOpen && refs != externalGeoRefMap.end()) {
                            for (long id : refs->second) {
                                auto it = externalGeoMap.find(id);
                                if (it != externalGeoMap.end()) {
                                    saved = true;
                                    auto egf = ExternalGeometryFacade::getFacade(
                                        ExternalGeo[it->second]);
                                    missing = missing
                                        || egf->testFlag(ExternalGeometryExtension::Missing);
                                    guessed = guessed
                                        || egf->testFlag(ExternalGeometryExtension::TypeGuessed)
                                        || egf->testFlag(
                                            ExternalGeometryExtension::TypeUndecided);
                                }
                            }
                        }
                        if (!saved || missing || guessed) {
                            undecidedTypeKeys.insert(key);
                        }
                    }
                    // and a dropped link whose geometry waits (PR 277 round 8)
                    for (const auto& ref : waitingTypeRefs(ExternalGeo.getValues())) {
                        undecidedTypeKeys.insert(ref);
                    }
                };
                try {
                    rebuildExternalGeometry(std::nullopt, true);
                }
                catch (const Base::Exception& e) {
                    failed(e.what());
                }
                catch (const Standard_Failure& e) {
                    failed(e.GetMessageString());
                }
                catch (const std::exception& e) {
                    failed(e.what());
                }
                catch (...) {
                    failed("unknown exception");
                }
            }
            else {
                // geometry saved before ops#264 gets its kinds (ops#269); the same pass does it
                // with the repair above
                try {
                    rebuildExternalGeometry(std::nullopt, true);
                }
                catch (...) {
                    FC_WARN("Failed to record which external geometry of " << getFullName()
                            << " is projected and which intersections; at its next rebuild "
                            << "the Ids of geometry saved without it go by position");
                    // the same pass repairs a link whose geometry says it waits (PR 277 round 8):
                    // it still waits
                    const auto waiting = waitingTypeRefs(ExternalGeo.getValues());
                    if (!waiting.empty()) {
                        undecidedTypeKeys = waiting;
                        externalTypeRepairPending = true;
                    }
                }
            }
        }

        // Must run after the external geometry above: the orientations are derived from the
        // geometry the constraints reference, and projected external geometry does not exist
        // before it is rebuilt or accepted.
        migrateConstraintOrientations();

        synchroniseGeometryState();
        // this may happen when saving a sketch directly in edit mode
        // but never performed a recompute before
        if (Shape.getValue().IsNull() && hasConflicts() == 0) {
            if (this->solve(true) == 0)
                Shape.setValue(solvedSketch.toShape());
        }

        // Sanity check on constraints with expression. It is added because the
        // way SketchObject syncs expression and constraints heavily relies on
        // proper setup of undo/redo transactions. The missing transaction in
        // EditDatumDialog may cause stray or worse wrongly bound expressions.
        for (auto &v : ExpressionEngine.getExpressions()) {
            if (v.first.getProperty() != &Constraints)
                continue;
            const Constraint * cstr = nullptr;
            try {
                cstr = Constraints.getConstraint(v.first);
            } catch (Base::Exception &) {
            }
            if (!cstr || !cstr->isDimensional()) {
                FC_WARN((cstr ? "Invalid" : "Orphan")
                        << " constraint expression in "
                        << getFullName() << "."
                        << v.first.toString()
                        << ": " << v.second->toString());
                ExpressionEngine.setValue(v.first, nullptr);
            }
        }
    } catch (Base::Exception &e) {
        e.reportException();
        FC_ERR("Error while restoring " << getFullName());
    } catch (...) {
    }
}

// clang-format on
void SketchObject::migrateConstraintOrientations()
{
    // Migrate point-line and circle-line distance and tangency from unsigned to signed. Documents
    // written before signed constraints existed carry no orientation at all, so the side each
    // constraint was solved on has to be read back out of the geometry stored in the file.
    if (Constraints.isWithheld()) {
        // FreeCAD-CH (ops#1525): they read as none, and writing that back deleted them all at an
        // open. They stay as saved, until the sketch is repaired
        return;
    }
    auto constraints = Constraints.getValues();
    bool changed = false;
    for (auto& constr : constraints) {
        const auto before = constr->Orientation.toUnderlyingType();
        setOrientation(constr, false);
        changed = changed || constr->Orientation.toUnderlyingType() != before;
    }

    // FreeCAD-CH (ops#1303): the write sets the solver up again, on the same input when no
    // orientation changed since the set-up that accepting the geometry made
    if (changed || !solverSetUpIsCurrent) {
        Constraints.setValues(std::move(constraints));
    }
}

bool SketchObject::refusesEditOfConstraints()
{
    if (!Constraints.isWithheld()) {
        return false;
    }
    Constraints.checkConstraintIndices(getHighestCurveIndex(), -getExternalGeometryCount());
    if (!Constraints.isWithheld()) {
        // geometry added since has the index that was missing: all of them apply again, and the
        // one that named it now sits on that geometry
        Base::StateLocker lock(managedoperation, true);
        prepareReleasedConstraints();
        Base::Console().warning(
            this->getFullLabel(),
            QT_TRANSLATE_NOOP("Notifications", "The sketch's constraints apply again: the geometry "
                              "that one of them was missing is there now. Check that constraint.")
                "\n");
        return false;
    }
    Base::Console().error(
        this->getFullLabel(),
        QT_TRANSLATE_NOOP("Notifications", "The sketch is not changed: a constraint is on geometry "
                          "that is missing. Repair the sketch with Validate Sketch first.") "\n");
    return true;
}

void SketchObject::prepareReleasedConstraints()
{
    migrateConstraintOrientations();
    synchroniseGeometryState();
    solverNeedsUpdate = true;
}

void SketchObject::migrateSketch()
{
    // Old documents lack _InternalFaceVersion; infer it from the saving version (still the
    // file's original at restore) so pre-1.2 sketches keep the legacy face maker.
    if (_InternalFaceVersion.getValue() == 0) {
        const bool legacy = getDocument()
            && Base::getVersion(getDocument()->getProgramVersion()) <= Base::Version::v1_1;
        _InternalFaceVersion.setValue(legacy ? 1 : 2);
    }

    const auto& allGeoms = getInternalGeometry();
    bool noextensions = std::ranges::any_of(allGeoms, [](const auto& geo) {
        return !geo->hasExtension(SketchGeometryExtension::getClassTypeId());
    });

    if (noextensions) {
        for (const auto& c : Constraints.getValues()) {
            addGeometryState(c);

            // Convert B-Spline controlpoints radius/diameter constraints to Weight constraints
            if (c->Type != InternalAlignment || c->AlignmentType != BSplineControlPoint) {
                continue;
            }

            int circleGeoId = c->First;
            int bSplineGeoId = c->Second;

            auto bsp = static_cast<const Part::GeomBSplineCurve*>(getGeometry(bSplineGeoId));

            std::vector<double> weights = bsp->getWeights();

            if (!(c->InternalAlignmentIndex < int(weights.size()))) {
                continue;
            }

            for (auto& ccp : Constraints.getValues()) {
                if ((ccp->Type == Radius || ccp->Type == Diameter) && ccp->First == circleGeoId) {
                    ccp->Type = Weight;
                    ccp->setValue(weights[c->InternalAlignmentIndex]);
                }
            }
        }

        // Construction migration to extension
        for (auto& g : Geometry.getValues()) {
            if (!g->hasExtension(Part::GeometryMigrationExtension::getClassTypeId())) {
                continue;
            }

            auto ext = std::static_pointer_cast<Part::GeometryMigrationExtension>(
                g->getExtension(Part::GeometryMigrationExtension::getClassTypeId()).lock()
            );

            if (!ext->testMigrationType(Part::GeometryMigrationExtension::Construction)) {
                continue;
            }
            // at this point IA geometry is already migrated
            auto gf = GeometryFacade::getFacade(g);

            bool oldConstr = ext->getConstruction()
                || (g->is<Part::GeomPoint>() && !gf->isInternalAligned());

            GeometryFacade::setConstruction(g, oldConstr);

            g->deleteExtension(Part::GeometryMigrationExtension::getClassTypeId());
        }
    }

    if (Constraints.isWithheld()) {
        return;  // FreeCAD-CH (ops#1525): below, the list read is written back
    }

    /* parabola axis as internal geometry */
    auto constraints = Constraints.getValues();
    auto geometries = getInternalGeometry();

    bool parabolaFound = std::ranges::any_of(geometries, &Part::Geometry::is<Part::GeomArcOfParabola>);

    if (!parabolaFound) {
        return;
    }

    auto focalAxisFound = std::ranges::any_of(constraints, [](auto c) {
        return c->Type == InternalAlignment && c->AlignmentType == ParabolaFocalAxis;
    });

    if (focalAxisFound) {
        return;
    }

    // There are parabolas and there isn't an IA axis. (1) there are no axis or (2) there is a
    // legacy construction line

    // maps parabola geoid to focusGeoId
    std::map<int, int> parabolaGeoId2FocusGeoId;

    // populate parabola and focus geoids
    for (const auto& c : constraints) {
        if (c->Type == InternalAlignment && c->AlignmentType == ParabolaFocus) {
            parabolaGeoId2FocusGeoId[c->Second] = {c->First};
        }
    }

    // maps axis geoid to parabolaGeoId
    std::map<int, int> axisGeoId2ParabolaGeoId;

    // populate axis geoid
    for (const auto& [parabolaGeoId, focusGeoId] : parabolaGeoId2FocusGeoId) {
        // look for a line from focusGeoId:start to Geoid:mid_external
        std::vector<int> focusGeoIdListGeoIdList;
        std::vector<PointPos> focusPosIdList;
        getDirectlyCoincidentPoints(
            focusGeoId,
            Sketcher::PointPos::start,
            focusGeoIdListGeoIdList,
            focusPosIdList
        );

        std::vector<int> parabGeoIdListGeoIdList;
        std::vector<PointPos> parabposidlist;
        getDirectlyCoincidentPoints(
            parabolaGeoId,
            Sketcher::PointPos::mid,
            parabGeoIdListGeoIdList,
            parabposidlist
        );

        for (const auto& parabGeoIdListGeoId : parabGeoIdListGeoIdList) {
            auto iterParabolaGeoId = std::ranges::find(focusGeoIdListGeoIdList, parabGeoIdListGeoId);
            if (iterParabolaGeoId != focusGeoIdListGeoIdList.end()) {
                axisGeoId2ParabolaGeoId[*iterParabolaGeoId] = parabolaGeoId;
            }
        }
    }

    std::vector<Constraint*> newConstraints;
    newConstraints.reserve(constraints.size());

    for (const auto& c : constraints) {
        if (c->Type != Coincident) {
            newConstraints.push_back(c);
            continue;
        }

        auto axisMajorCoincidentFound
            = std::ranges::any_of(axisGeoId2ParabolaGeoId, [&](const auto& pair) {
                  auto parabolaGeoId = pair.second;
                  auto axisgeoid = pair.first;
                  return (c->First == axisgeoid && c->Second == parabolaGeoId
                          && c->SecondPos == PointPos::mid)
                      || (c->Second == axisgeoid && c->First == parabolaGeoId
                          && c->FirstPos == PointPos::mid);
              });

        if (axisMajorCoincidentFound) {
            // we skip this coincident, the other coincident on axis will be substituted
            // by internal geometry constraint
            continue;
        }

        auto focusCoincidentFound = std::ranges::find_if(axisGeoId2ParabolaGeoId, [&](const auto& pair) {
            auto parabolaGeoId = pair.second;
            auto axisgeoid = pair.first;
            auto focusGeoId = parabolaGeoId2FocusGeoId[parabolaGeoId];
            return (c->First == axisgeoid && c->Second == focusGeoId
                    && c->SecondPos == PointPos::start)
                || (c->Second == axisgeoid && c->First == focusGeoId
                    && c->FirstPos == PointPos::start);
        });

        if (focusCoincidentFound != axisGeoId2ParabolaGeoId.end()) {
            auto* newConstr = new Sketcher::Constraint();
            newConstr->Type = Sketcher::InternalAlignment;
            newConstr->AlignmentType = Sketcher::ParabolaFocalAxis;
            newConstr->First = focusCoincidentFound->first;  // axis geoid
            newConstr->FirstPos = Sketcher::PointPos::none;
            newConstr->Second = focusCoincidentFound->second;  // parabola geoid
            newConstr->SecondPos = Sketcher::PointPos::none;
            newConstraints.push_back(newConstr);

            addGeometryState(newConstr);

            // we skip the coincident, as we have substituted it by internal geometry
            // constraint
            continue;
        }

        newConstraints.push_back(c);
    }

    Constraints.setValues(std::move(newConstraints));

    Base::Console().critical(
        this->getFullName(),
        QT_TRANSLATE_NOOP(
            "Notifications",
            "Parabolas were migrated. Migrated files won't open in previous "
            "versions of FreeCAD!!\n"
        )
    );
}
// clang-format off

App::DocumentObject *SketchObject::getSubObject(
        const char *subname, PyObject **pyObj,
        Base::Matrix4D *pmat, bool transform, int depth) const
{
    while(subname && *subname=='.') ++subname; // skip leading .
    std::string sub;
    const char *mapped = Data::isMappedElement(subname);
    if(!subname || !subname[0]) {
        return Part2DObject::getSubObject(subname,pyObj,pmat,transform,depth);
    }
    const char *element = Data::findElementName(subname);
    if(element != subname) {
        const char *dot = strchr(subname,'.');
        if(!dot)
            return 0;
        std::string name(subname,dot-subname);
        auto child = Exports.find(name.c_str());
        if(!child)
            return 0;
        return child->getSubObject(dot+1,pyObj,pmat,true,depth+1);
    }

    Data::IndexedName indexedName = checkSubName(subname);
    int index = indexedName.getIndex();
    const char * shapetype = indexedName.getType();
    const Part::Geometry *geo = 0;
    Part::TopoShape subshape;
    Base::Vector3d point;

    if (auto realType = convertInternalName(indexedName.getType())) {
        if (realType[0] == '\0')
            subshape = InternalShape.getShape();
        else {
            auto shapeType = Part::TopoShape::shapeType(realType, true);
            if (shapeType != TopAbs_SHAPE)
                subshape = InternalShape.getShape().getSubTopoShape(shapeType, indexedName.getIndex(), true);
        }
        if (subshape.isNull())
            return nullptr;
    }
    else if (!pyObj || !mapped) {
        if (!pyObj
            || (index > 0
                && !boost::algorithm::contains(subname, "edge")
                && !boost::algorithm::contains(subname, "vertex")))
            return Part2DObject::getSubObject(subname,pyObj,pmat,transform,depth);
    }
    else {
        subshape = Shape.getShape().getSubTopoShape(subname, true);
        if (!subshape.isNull())
            return Part2DObject::getSubObject(subname,pyObj,pmat,transform,depth);
    }

    if (subshape.isNull()) {
        if (boost::equals(shapetype,"Edge") ||
            boost::equals(shapetype,"edge")) {
            geo = getGeometry(index - 1);
            if (!geo)
                return nullptr;
        }
        else if (boost::equals(shapetype,"ExternalEdge")) {
            int GeoId = index - 1;
            GeoId = -GeoId - 3;
            geo = getGeometry(GeoId);
            if(!geo)
                return nullptr;
        }
        else if (boost::equals(shapetype,"Vertex") ||
                 boost::equals(shapetype,"vertex")) {
            int VtId = index- 1;
            int GeoId;
            PointPos PosId;
            getGeoVertexIndex(VtId,GeoId,PosId);
            if (PosId==PointPos::none)
                return nullptr;
            point = getPoint(GeoId,PosId);
        }
        else if (boost::equals(shapetype,"RootPoint"))
            point = getPoint(Sketcher::GeoEnum::RtPnt,PointPos::start);
        else if (boost::equals(shapetype,"H_Axis"))
            geo = getGeometry(Sketcher::GeoEnum::HAxis);
        else if (boost::equals(shapetype,"V_Axis"))
            geo = getGeometry(Sketcher::GeoEnum::VAxis);
        else if (boost::equals(shapetype,"Constraint")) {
            int ConstrId = PropertyConstraintList::getIndexFromConstraintName(shapetype);
            const std::vector< Constraint * > &vals = this->Constraints.getValues();
            if (ConstrId < 0 || ConstrId >= int(vals.size()))
                return nullptr;
            if(pyObj)
                *pyObj = vals[ConstrId]->getPyObject();
            return const_cast<SketchObject*>(this);
        }
        else {
            return nullptr;
        }
    }

    if (pmat && transform)
        *pmat *= Placement.getValue().toMatrix();

    if (!pyObj) {
        return const_cast<SketchObject*>(this);
    }

    // pyObj exists from here
    Part::TopoShape shape = makeTopoShape();
    std::string name = convertSubName(indexedName,false);
    if (geo) {
        shape = getEdge(geo,name.c_str());
        if(pmat && !shape.isNull()) {
            shape.transformShape(*pmat,false,true);
        }
    }
    else if (!subshape.isNull()) {
        shape = subshape;
        if (pmat) {
            shape.transformShape(*pmat,false,true);
        }
    }
    else {
        if(pmat) {
            point = (*pmat)*point;
        }
        shape = BRepBuilderAPI_MakeVertex(gp_Pnt(point.x,point.y,point.z)).Vertex();
        // Originally in ComplexGeoData::setElementName
        // LinkStable/src/App/ComplexGeoData.cpp#L1631
        // No longer possible after map separated in ElementMap.cpp
        if (!shape.hasElementMap()) {
            shape.resetElementMap(std::make_shared<Data::ElementMap>());
        }
        shape.setElementName(Data::IndexedName::fromConst("Vertex", 1),
                             Data::MappedName::fromRawData(name.c_str()),0);
    }
    shape.Tag = getID();
    *pyObj = Py::new_reference_to(Part::shape2pyshape(shape));

    return const_cast<SketchObject*>(this);
}

std::vector<Data::IndexedName>
SketchObject::getHigherElements(const char *element, bool silent) const
{
    std::vector<Data::IndexedName> res;
    // App::ObjEditing is not in main yet. Only in LinkStage.
    // It is not a problem yet because getHigherElements is still unused.
    // see https://github.com/FreeCAD/FreeCAD/issues/20753
    if (false /*testStatus(App::ObjEditing)*/) {
        if (boost::istarts_with(element, "vertex")) {
            int n = 0;
            int index = atoi(element+6);
            for (auto cstr : Constraints.getValues()) {
                ++n;
                if (cstr->Type != Sketcher::Coincident) {
                    continue;
                }
                for (int i=0; i<2; ++i) {
                    int geoid = i ? cstr->Second : cstr->First;
                    const Sketcher::PointPos &pos = i ? cstr->SecondPos : cstr->FirstPos;
                    if(geoid >= 0 && index == getSolvedSketch().getPointId(geoid, pos) + 1)
                        res.push_back(Data::IndexedName::fromConst("Constraint", n));
                };
            }
        }
        return res;
    }

    auto getNames = [this, &silent, &res](const char *element) {
        bool internal = boost::starts_with(element, internalPrefix());
        const auto &shape = internal ? InternalShape.getShape() : Shape.getShape();
        for (const auto &indexedName : shape.getHigherElements(element+(internal?internalPrefix().size() : 0), silent)) {
            if (!internal) {
                res.push_back(indexedName);
            }
            else if (boost::equals(indexedName.getType(), "Face")
                    || boost::equals(indexedName.getType(), "Edge")
                    || boost::equals(indexedName.getType(), "Wire")) {
                res.emplace_back((internalPrefix() + indexedName.getType()).c_str(), indexedName.getIndex());
            }
        }
    };
    getNames(element);
    const auto &elementMap = getInternalElementMap();
    auto it = elementMap.find(element);
    if (it != elementMap.end()) {
        res.emplace_back(it->second.c_str());
        getNames(it->second.c_str());
    }
    return res;
}

std::vector<const char *> SketchObject::getElementTypes(bool all) const
{
    if (!all)
        return Part::Part2DObject::getElementTypes();
    static std::vector<const char *> res { Part::TopoShape::shapeName(TopAbs_VERTEX).c_str(),
                Part::TopoShape::shapeName(TopAbs_EDGE).c_str(),
                "ExternalEdge",
                "Constraint",
                "InternalEdge",
                "InternalFace",
                "InternalVertex",
              };
    return res;
}

void SketchObject::setExpression(const App::ObjectIdentifier& path,
                                 std::shared_ptr<App::Expression> expr)
{
    DocumentObject::setExpression(path, std::move(expr));

    if (noRecomputes) {
        // if we do not have a recompute, the sketch must be solved to update the DoF of the solver,
        // constraints and UI
        try {
            auto res = ExpressionEngine.execute();
            if (res) {
                FC_ERR("Failed to recompute " << ExpressionEngine.getFullName() << ": "
                                              << res->Why);
                delete res;
            }
        }
        catch (Base::Exception& e) {
            e.reportException();
            FC_ERR("Failed to recompute " << ExpressionEngine.getFullName() << ": " << e.what());
        }
        solve();
    }
}

const std::string &SketchObject::internalPrefix()
{
    static std::string _prefix("Internal");
    return _prefix;
}

const char *SketchObject::convertInternalName(const char *name)
{
    if (name && boost::starts_with(name, internalPrefix()))
        return name + internalPrefix().size();
    return nullptr;
}

std::vector<Data::MappedElement> SketchObject::findSimilarNames(Data::MappedName &searchName)
{
    std::vector<Data::MappedElement> ret;
    bool ambiguous = false;

    const Part::TopoShape &shape = Shape.getShape();
    if (shape.getHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
        ret = Part::Feature::matchSimilarNames(searchName, shape.getElementMap(), ambiguous);
    }

    // An ambiguous name in Shape stays unresolved: a weak match in InternalShape would be
    // another guess.
    if (ret.empty() && !ambiguous
        && getSelectedHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
        const Part::TopoShape &internalShape = InternalShape.getShape();
        const auto matches =
            Part::Feature::matchSimilarNames(searchName, internalShape.getElementMap(), ambiguous);

        for (const Data::MappedElement &loopNamePair : matches) {
            std::string loopNameIndexString = internalPrefix();
            loopNameIndexString += loopNamePair.index.toString();

            Data::IndexedName loopNameIndex = Data::IndexedName(
                loopNameIndexString.c_str()
            );

            ret.emplace_back(loopNamePair.name, loopNameIndex);
        }
    }

    return ret;
}

bool SketchObject::getElementFingerprint(const char* element,
                                         Data::ElementFingerprint& fingerprint) const
{
    if (const char* internal = convertInternalName(element)) {
        return Part::Feature::getElementFingerprint(InternalShape.getShape(), internal, fingerprint);
    }
    return Part::Feature::getElementFingerprint(element, fingerprint);
}

App::ElementNamePair SketchObject::getElementName(
        const char *name, ElementNameType type) const
{
    App::ElementNamePair ret;
    if(!name) return ret;

    const char *mapped = Data::isMappedElement(name);
    const char* indexedSubname = mapped;
    bool isInternalElement = false;

    if (mapped) {
        const char* dot = strchr(mapped, '.');

        if (dot) {
            indexedSubname = dot + 1;

            if (indexedSubname == strstr(indexedSubname, internalPrefix().c_str())) {
                isInternalElement = true;
            }
        }
    }

    if(hasSketchMarker(name) && !isInternalElement)
        return Part2DObject::getElementName(name,type);

    // FreeCAD-CH ops#930: a mapped name of the public shape that is not the sketch's (an MLN name a
    // move gave an imported sketch before it ran) is looked up in the shape: one it no longer has
    // reads as missing and the usual search takes over. Read as geometry, its index after the '.'
    // named another line ("Invalid shape name edge4", or a silent wrong edge)
    if (mapped && !isInternalElement && !isSketchGeometryName(mapped))
        return Part2DObject::getElementName(name,type);

    Data::IndexedName index = isInternalElement ? Data::IndexedName(indexedSubname, {"InternalFace", "InternalEdge", "InternalVertex"}, false) : checkSubName(name);
    index.appendToStringBuffer(ret.oldName);
    if (auto realName = convertInternalName(ret.oldName.c_str())) {
        Data::MappedElement mappedElement;
        const Part::TopoShape internalShape = InternalShape.getShape();
        if (mapped) {
            mappedElement = internalShape.getElementName(name);
        }
        else if (type == ElementNameType::Export) {
            ret.newName = getExportElementName(internalShape, realName).newName;
        }
        else {
            mappedElement = internalShape.getElementName(realName);
        }

        if (mapped || type != ElementNameType::Export) {
            if (mappedElement.index) {
                ret.oldName = internalPrefix();
                mappedElement.index.appendToStringBuffer(ret.oldName);
            }
            if (mappedElement.name) {
                ret.newName = Data::ComplexGeoData::elementMapPrefix();
                mappedElement.name.appendToBuffer(ret.newName);
            }
            else if (mapped)
                ret.newName = name;
        }

        if (ret.newName.size()) {
            if (auto dot = strrchr(ret.newName.c_str(), '.'))
                ret.newName.resize(dot + 1 - ret.newName.c_str());
            else
                ret.newName += ".";
            ret.newName += ret.oldName;
        }
        if (mapped && (!mappedElement.index || !mappedElement.name))
            ret.oldName.insert(0, Data::MISSING_PREFIX);
        return ret;
    }

    if(!mapped) {
        auto occindex = Part::TopoShape::shapeTypeAndIndex(name);
        if (occindex.second)
            return Part2DObject::getElementName(name,type);
    }
    if(index && type==ElementNameType::Export) {
        if(boost::starts_with(ret.oldName,"Vertex"))
            ret.oldName[0] = 'v';
        else if(boost::starts_with(ret.oldName,"Edge"))
            ret.oldName[0] = 'e';
    }
    ret.newName = convertSubName(index, true);
    if(!Data::isMappedElement(ret.newName.c_str()))
        ret.newName.clear();
    return ret;
}


Data::IndexedName SketchObject::checkSubName(const char *subname) const
{
    static std::vector<const char *> types = {
        "Edge",
        "Vertex",
        "edge",
        "vertex",
        "ExternalEdge",
        "RootPoint",
        "H_Axis",
        "V_Axis",
        "Constraint",
        "InternalEdge",
        "InternalFace",
        "InternalVertex",
    };

    if(!subname) return Data::IndexedName();
    const char *mappedSubname = Data::isMappedElement(subname);

    // if not a mapped name parse the indexed name directly, uppercasing "edge" and "vertex"
    if(!mappedSubname)  {
        Data::IndexedName result(subname, types, true);
        // IndexedName keeps the index of a name whose type it rejects ("?InternalFace1" gives
        // "1"), and matches the text before the index as a prefix of the types ("1" and "Ed1"
        // give Edge1). Only a name whose whole text before the index is its type is an element
        // (ops#128)
        std::size_t typeLength = std::strlen(subname);
        while (typeLength > 0 && std::isdigit(static_cast<unsigned char>(subname[typeLength - 1]))) {
            --typeLength;
        }
        if (!result || std::strlen(result.getType()) != typeLength) {
            return Data::IndexedName();
        }
        if (boost::equals(result.getType(), "edge"))
            return Data::IndexedName("Edge", result.getIndex());
        if (boost::equals(result.getType(), "vertex"))
            return Data::IndexedName("Vertex", result.getIndex());
        return result;
    }

    bio::stream<bio::array_source> iss(mappedSubname+1, std::strlen(mappedSubname+1));
    int id = -1;
    bool valid = false;
    switch (mappedSubname[0]) {
        case '\0':  // check length != 0
            break;

        case 'g':  // = geometry
        case 'e':  // = external geometry
            if (iss >> id) {
                valid = true;
            }
            break;

        // for RootPoint, H_Axis, V_Axis
        default: {
            // FreeCAD-CH ops#930: only those. Another mapped name is the public shape's, and its
            // index after the '.' is not a geometry's
            if (!isSketchAxisName(mappedNameHead(mappedSubname))) {
                return Data::IndexedName();
            }
            const char* dot = strchr(mappedSubname, '.');
            if (dot) {
                mappedSubname = dot + 1;
            }
            return Data::IndexedName(mappedSubname, types, false);
        }
    }

    if (!valid) {
        FC_ERR("invalid subname " << subname);
        return Data::IndexedName();
    }

    int geoId;
    const Part::Geometry* geo = 0;
    switch (mappedSubname[0]) {
        case 'g': {
            auto it = geoMap.find(id);
            if (it != geoMap.end()) {
                geoId = it->second;
                geo = getGeometry(geoId);
            }
            break;
        }
        case 'e': {
            auto it = externalGeoMap.find(id);
            if (it != externalGeoMap.end()) {
                geoId = -it->second - 1;
                geo = getGeometry(geoId);
            }
            break;
        }
    }
    if (geo && GeometryFacade::getId(geo) == id) {
        char sep;
        int posId = static_cast<int>(PointPos::none);
        if ((iss >> sep >> posId) && sep == 'v') {
            int idx = getVertexIndexGeoPos(geoId, static_cast<PointPos>(posId));

            // Outside edit-mode circles exposes the seam point but not the center, while in edit-mode we expose the center but not the seam.
            // getVertexIndexGeoPos searching for a circle start point (g1v1 for example) (which happens outside of edit mode) will fail.
            // see https://github.com/FreeCAD/FreeCAD/issues/25089
            // The following fix works because circles have always 1 vertex, whether in or out of edit mode.
            if (idx < 0 && (static_cast<PointPos>(posId) == PointPos::start || static_cast<PointPos>(posId) == PointPos::end)) {
                if (geo->is<Part::GeomCircle>() || geo->is<Part::GeomEllipse>()) {
                    idx = getVertexIndexGeoPos(geoId, PointPos::mid);
                }
            }

            if (idx < 0) {
                FC_ERR("invalid subname " << subname);
                return Data::IndexedName();
            }
            return Data::IndexedName::fromConst("Vertex", idx + 1);
        }
        else if (geoId >= 0) {
            return Data::IndexedName::fromConst("Edge", geoId + 1);
        }
        else {
            return Data::IndexedName::fromConst("ExternalEdge", -geoId - 2);
        }
    }
    FC_ERR("cannot find subname " << subname);

    return Data::IndexedName();
}

std::string SketchObject::convertSubName(const char *subname, bool postfix) const {
    return convertSubName(checkSubName(subname), postfix);
}

std::string SketchObject::convertSubName(const Data::IndexedName &indexedName, bool postfix) const {
    std::ostringstream ss;
    if (auto realType = convertInternalName(indexedName.getType())) {
        auto mapped = InternalShape.getShape().getMappedName(
                Data::IndexedName::fromConst(realType, indexedName.getIndex()));
        if (!mapped) {
            if (postfix)
                ss << indexedName;
        } else if (postfix)
            ss << Data::ComplexGeoData::elementMapPrefix() << mapped << '.' << indexedName;
        else
            ss << mapped;
        return ss.str();
    }
    int geoId;
    PointPos posId;
    if (!geoIdFromShapeType(indexedName, geoId, posId)) {
        ss << indexedName;
        return ss.str();
    }
    if (geoId == Sketcher::GeoEnum::HAxis ||
        geoId == Sketcher::GeoEnum::VAxis ||
        geoId == Sketcher::GeoEnum::RtPnt) {
        if (postfix)
            ss << Data::ELEMENT_MAP_PREFIX;
        ss << indexedName;
        if (postfix)
            ss << '.' << indexedName;
        return ss.str();
    }

    auto geo = getGeometry(geoId);
    if (!geo) {
        std::string res = indexedName.toString();
        return res;
    }
    if (postfix)
        ss << Data::ELEMENT_MAP_PREFIX;
    ss << (geoId >= 0 ? 'g' : 'e') << GeometryFacade::getFacade(geo)->getId();
    if (posId != PointPos::none)
        ss << 'v' << static_cast<int>(posId);
    if (postfix) {
        // rename Edge to edge, and Vertex to vertex to avoid ambiguous of
        // element mapping of the public shape and internal geometry.
        if (indexedName.getIndex() <= 0)
            ss << '.' << indexedName;
        else if (boost::starts_with(indexedName.getType(), "Edge"))
            ss << ".e" << (indexedName.getType() + 1) << indexedName.getIndex();
        else if (boost::starts_with(indexedName.getType(), "Vertex"))
            ss << ".v" << (indexedName.getType() + 1) << indexedName.getIndex();
        else
            ss << '.' << indexedName;
    }
    return ss.str();
}

int SketchObject::autoConstraint(double precision, double angleprecision, bool includeconstruction)
{
    return analyser->autoconstraint(precision, angleprecision, includeconstruction);
}

int SketchObject::detectMissingPointOnPointConstraints(double precision, bool includeconstruction)
{
    return analyser->detectMissingPointOnPointConstraints(precision, includeconstruction);
}

void SketchObject::analyseMissingPointOnPointCoincident(double angleprecision)
{
    analyser->analyseMissingPointOnPointCoincident(angleprecision);
}

int SketchObject::detectMissingVerticalHorizontalConstraints(double angleprecision)
{
    return analyser->detectMissingVerticalHorizontalConstraints(angleprecision);
}

int SketchObject::detectMissingEqualityConstraints(double precision)
{
    return analyser->detectMissingEqualityConstraints(precision);
}

std::vector<ConstraintIds>& SketchObject::getMissingPointOnPointConstraints()
{
    return analyser->getMissingPointOnPointConstraints();
}

std::vector<ConstraintIds>& SketchObject::getMissingVerticalHorizontalConstraints()
{
    return analyser->getMissingVerticalHorizontalConstraints();
}

std::vector<ConstraintIds>& SketchObject::getMissingLineEqualityConstraints()
{
    return analyser->getMissingLineEqualityConstraints();
}

std::vector<ConstraintIds>& SketchObject::getMissingRadiusConstraints()
{
    return analyser->getMissingRadiusConstraints();
}

void SketchObject::setMissingRadiusConstraints(std::vector<ConstraintIds>& cl)
{
    if (analyser)
        analyser->setMissingRadiusConstraints(cl);
}

void SketchObject::setMissingLineEqualityConstraints(std::vector<ConstraintIds>& cl)
{
    if (analyser)
        analyser->setMissingLineEqualityConstraints(cl);
}

void SketchObject::setMissingVerticalHorizontalConstraints(std::vector<ConstraintIds>& cl)
{
    if (analyser)
        analyser->setMissingVerticalHorizontalConstraints(cl);
}

void SketchObject::setMissingPointOnPointConstraints(std::vector<ConstraintIds>& cl)
{
    if (analyser)
        analyser->setMissingPointOnPointConstraints(cl);
}

void SketchObject::makeMissingPointOnPointCoincident(bool onebyone)
{
    if (analyser) {
        onebyone ? analyser->makeMissingPointOnPointCoincidentOneByOne()
                 : analyser->makeMissingPointOnPointCoincident();
    }
}

void SketchObject::makeMissingVerticalHorizontal(bool onebyone)
{
    if (analyser) {
        onebyone ? analyser->makeMissingVerticalHorizontalOneByOne()
                 : analyser->makeMissingVerticalHorizontal();
    }
}

void SketchObject::makeMissingEquality(bool onebyone)
{
    if (analyser) {
        onebyone ? analyser->makeMissingEqualityOneByOne()
                 : analyser->makeMissingEquality();
    }
}

int SketchObject::detectDegeneratedGeometries(double tolerance)
{
    return analyser->detectDegeneratedGeometries(tolerance);
}

int SketchObject::removeDegeneratedGeometries(double tolerance)
{
    return analyser->removeDegeneratedGeometries(tolerance);
}

std::vector<Base::Vector3d> SketchObject::getOpenVertices() const
{
    std::vector<Base::Vector3d> points;

    if (analyser)
        points = analyser->getOpenVertices();

    return points;
}

namespace
{
// An end of a curve of the sketch's Shape (ops#1557)
struct CurveEnd
{
    int geoId;
    bool last;
    gp_Pnt point;
    double tolerance;
    double length;
};

// For each end, the number of the place it lies at: ends within their tolerances share one
std::vector<std::size_t> placesOf(const std::vector<CurveEnd>& ends)
{
    std::vector<std::size_t> order(ends.size());
    std::iota(order.begin(), order.end(), std::size_t(0));
    std::ranges::sort(order, [&ends](std::size_t a, std::size_t b) {
        return ends[a].point.X() < ends[b].point.X();
    });
    double widest = 0;
    for (const auto& end : ends) {
        widest = std::max(widest, end.tolerance);
    }
    std::vector<std::size_t> place(ends.size());
    std::iota(place.begin(), place.end(), std::size_t(0));
    const auto root = [&place](std::size_t i) {
        while (place[i] != i) {
            i = place[i] = place[place[i]];
        }
        return i;
    };
    for (std::size_t i = 0; i < order.size(); ++i) {
        const CurveEnd& a = ends[order[i]];
        for (std::size_t j = i + 1; j < order.size(); ++j) {
            const CurveEnd& b = ends[order[j]];
            if (b.point.X() - a.point.X() > 2 * widest) {
                break;
            }
            if (a.point.Distance(b.point) <= a.tolerance + b.tolerance) {
                place[root(order[i])] = root(order[j]);
            }
        }
    }
    for (std::size_t i = 0; i < place.size(); ++i) {
        place[i] = root(i);
    }
    return place;
}
}  // namespace

SketchObject::OpenCorners SketchObject::getOpenCorners() const
{
    OpenCorners result;
    // The curves by the name their edges carry in the Shape, which an edit and a reopen keep
    std::map<std::string, int, std::less<>> geoIds;
    for (int geoId = 0; geoId <= getHighestCurveIndex(); ++geoId) {
        geoIds.emplace(
            convertSubName(Data::IndexedName::fromConst("Edge", geoId + 1), false), geoId);
    }
    for (int i = 2; i < ExternalGeo.getSize(); ++i) {
        geoIds.emplace(
            convertSubName(Data::IndexedName::fromConst("ExternalEdge", i - 1), false), -i - 1);
    }
    const auto endsOf = [&geoIds](const Part::TopoShape& shape) {
        std::vector<CurveEnd> ends;
        const int count = shape.isNull() ? 0 : static_cast<int>(shape.countSubShapes(TopAbs_EDGE));
        for (int i = 1; i <= count; ++i) {
            const std::string name
                = shape.getMappedName(Data::IndexedName::fromConst("Edge", i)).toString();
            const auto found = geoIds.find(std::string_view(name).substr(0, name.find(';')));
            if (found == geoIds.end()) {
                continue;
            }
            const TopoDS_Edge edge = TopoDS::Edge(shape.getSubShape(TopAbs_EDGE, i));
            TopoDS_Vertex first;
            TopoDS_Vertex last;
            TopExp::Vertices(edge, first, last);
            if (first.IsNull() || last.IsNull() || first.IsSame(last)) {
                continue;  // closed in itself
            }
            BRepAdaptor_Curve curve(edge);
            const double length = GCPnts_AbscissaPoint::Length(curve, Precision::Confusion());
            ends.push_back({found->second, false, BRep_Tool::Pnt(first),
                            BRep_Tool::Tolerance(first), length});
            ends.push_back({found->second, true, BRep_Tool::Pnt(last),
                            BRep_Tool::Tolerance(last), length});
        }
        return ends;
    };

    const std::vector<CurveEnd> ends = endsOf(Shape.getShape());
    const std::vector<std::size_t> places = placesOf(ends);
    std::map<std::size_t, int> endsAt;
    for (const std::size_t place : places) {
        ++endsAt[place];
    }
    const auto loose = [&](std::size_t end) { return endsAt[places[end]] == 1; };
    // An end that lies on the middle of another curve closes a region there as a corner does
    std::vector<std::pair<TopoDS_Edge, Bnd_Box>> curves;
    for (TopExp_Explorer it(Shape.getShape().getShape(), TopAbs_EDGE); it.More(); it.Next()) {
        Bnd_Box box;
        BRepBndLib::Add(it.Current(), box);
        curves.emplace_back(TopoDS::Edge(it.Current()), box);
    }
    const auto restsOnACurve = [&](std::size_t end) {
        if (!loose(end)) {
            return false;
        }
        const TopoDS_Vertex vertex = BRepBuilderAPI_MakeVertex(ends[end].point);
        return std::ranges::any_of(curves, [&](const auto& curve) {
            if (curve.second.IsOut(ends[end].point)) {
                return false;
            }
            TopoDS_Vertex first;
            TopoDS_Vertex last;
            TopExp::Vertices(curve.first, first, last);
            const auto isAt = [&](const TopoDS_Vertex& v) {
                return !v.IsNull()
                    && BRep_Tool::Pnt(v).Distance(ends[end].point) <= 2 * ends[end].tolerance;
            };
            if (!first.IsNull() && !first.IsSame(last) && (isAt(first) || isAt(last))) {
                return false;  // its own curve
            }
            const BRepExtrema_DistShapeShape distance(vertex, curve.first);
            return distance.IsDone() && distance.NbSolution() > 0
                && distance.Value() <= 2 * ends[end].tolerance;
        });
    };
    // In the order of the sketch's own numbers, the external curves last
    const auto cornerOf = [&](std::size_t a, std::size_t b) {
        const auto rank = [](int geoId) {
            return std::pair(geoId < 0, std::abs(geoId));
        };
        if (rank(ends[b].geoId) < rank(ends[a].geoId)) {
            std::swap(a, b);
        }
        return OpenCorner {ends[a].geoId, ends[b].geoId, ends[a].point.Distance(ends[b].point)};
    };

    // 1. What met before the edit and lies apart now
    if (!joinedShape.isNull()) {
        std::map<std::pair<int, bool>, std::size_t> now;
        for (std::size_t i = 0; i < ends.size(); ++i) {
            now.emplace(std::pair(ends[i].geoId, ends[i].last), i);
        }
        const std::vector<CurveEnd> before = endsOf(joinedShape);
        // An end joined to a curve drawn since (a fillet's arc) has a new corner, not an open one
        std::set<int> known;
        for (const auto& end : before) {
            known.insert(end.geoId);
        }
        std::set<std::size_t> remade;
        for (std::size_t i = 0; i < ends.size(); ++i) {
            if (!known.contains(ends[i].geoId)) {
                remade.insert(places[i]);
            }
        }
        const std::vector<std::size_t> placesBefore = placesOf(before);
        std::map<std::size_t, std::vector<std::size_t>> corners;  // the ends of today at each
        for (std::size_t i = 0; i < before.size(); ++i) {
            const auto found = now.find({before[i].geoId, before[i].last});
            if (found != now.end()) {
                corners[placesBefore[i]].push_back(found->second);
            }
        }
        // Loops that only part from each other leave no loose end, and lose no region
        for (const auto& [corner, members] : corners) {
            std::vector<std::size_t> apart;  // one end for each place the corner fell into
            for (const std::size_t end : members) {
                if (std::ranges::any_of(apart, [&](auto seen) { return places[seen] == places[end]; })) {
                    continue;
                }
                if (!apart.empty()) {
                    const auto distance = [&](std::size_t other) {
                        return ends[other].point.Distance(ends[end].point);
                    };
                    const std::size_t nearest = *std::ranges::min_element(apart, {}, distance);
                    if ((loose(nearest) || loose(end)) && !remade.contains(places[nearest])
                        && !remade.contains(places[end]) && !restsOnACurve(nearest)
                        && !restsOnACurve(end)) {
                        result.corners.push_back(cornerOf(nearest, end));
                    }
                }
                apart.push_back(end);
            }
        }
        if (!result.corners.empty()) {
            result.opened = true;
            return result;
        }
    }

    // 2. Loose ends that are each other's nearest and much nearer than their curves are long
    std::vector<std::size_t> free;
    for (std::size_t i = 0; i < ends.size(); ++i) {
        if (loose(i)) {
            free.push_back(i);
        }
    }
    constexpr std::size_t most = 2000;  // every pair is measured
    if (free.size() < 2 || free.size() > most) {
        return result;
    }
    const auto nearestTo = [&](std::size_t end) {
        std::size_t best = end;
        double distance = std::numeric_limits<double>::max();
        for (const std::size_t other : free) {
            const double d = ends[other].point.Distance(ends[end].point);
            if (other != end && d < distance) {
                best = other;
                distance = d;
            }
        }
        return best;
    };
    for (const std::size_t end : free) {
        const std::size_t other = nearestTo(end);
        if (other < end || nearestTo(other) != end) {
            continue;
        }
        const double gap = ends[end].point.Distance(ends[other].point);
        if (gap <= 0.1 * std::min(ends[end].length, ends[other].length) && !restsOnACurve(end)
            && !restsOnACurve(other)) {
            result.corners.push_back(cornerOf(end, other));
        }
    }
    return result;
}

// Python Sketcher feature ---------------------------------------------------------

namespace App
{
/// @cond DOXERR
PROPERTY_SOURCE_TEMPLATE(Sketcher::SketchObjectPython, Sketcher::SketchObject)
template<>
const char* Sketcher::SketchObjectPython::getViewProviderName() const
{
    return "SketcherGui::ViewProviderPython";
}
template<>
PyObject* Sketcher::SketchObjectPython::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new FeaturePythonPyT<SketchObjectPy>(this), true);
    }
    return Py::new_reference_to(PythonObject);
}
/// @endcond

// explicit template instantiation
template class SketcherExport FeaturePythonT<Sketcher::SketchObject>;
}// namespace App

// clang-format on
